"""Voice input (optional): record with sounddevice, transcribe locally or via API."""

from __future__ import annotations

import importlib.util
import io
import logging
import os
import sys
import threading
import time
import wave
from pathlib import Path
from typing import Any

import requests

from .. import paths
from ..config import Config

log = logging.getLogger("vela.voice")

SAMPLE_RATE = 16000
MAX_SECONDS = 55


class VoiceError(RuntimeError):
    pass


# ----------------------------------------------------------------- capabilities

def voice_supported() -> tuple[bool, str]:
    missing = [m for m in ("sounddevice", "numpy") if importlib.util.find_spec(m) is None]
    if missing:
        return False, "Voice needs optional extras: pip install -r requirements-voice.txt"
    return True, ""


def bundled_model_path(name: str = "base.en") -> Path:
    """Location of the offline speech model shipped inside Vela."""
    return paths.bundled_model_path(name)


def resolve_local_model(name: str = "base.en") -> str:
    """Return a folder path for ``name`` when a local model is available.

    Accepts an explicit folder (for custom models), the bundled model shipped
    with an installed Vela, or a model folder next to the executable.  When
    none exists the original Whisper model name is returned so faster-whisper
    can resolve/download it the classic way.
    """
    raw = str(name or "base.en").strip() or "base.en"
    try:
        explicit = Path(os.path.expandvars(os.path.expanduser(raw)))
        if explicit.is_dir() and (explicit / "model.bin").is_file():
            return str(explicit)
    except OSError:
        pass

    candidates: list[Path] = [bundled_model_path(raw)]
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).resolve().parent / "models" / raw)
    for candidate in candidates:
        try:
            if candidate.is_dir() and (candidate / "model.bin").is_file():
                return str(candidate)
        except OSError:
            continue
    return raw


def local_model_available(name: str = "base.en") -> bool:
    resolved = resolve_local_model(name)
    try:
        p = Path(resolved)
        return p.is_dir() and (p / "model.bin").is_file()
    except OSError:
        return False


def stt_supported(cfg: Config) -> tuple[bool, str]:
    engine = cfg.get("voice", "engine", "local")
    if engine == "local" and importlib.util.find_spec("faster_whisper") is None:
        return False, ("Local speech-to-text needs faster-whisper. Run: "
                       "pip install -r requirements-voice.txt — or switch to OpenAI Whisper API in Settings.")
    if engine == "local" and getattr(sys, "frozen", False):
        name = str(cfg.get("voice", "local_model", "base.en") or "base.en").strip()
        if not local_model_available(name) and name == "base.en":
            return False, "The bundled offline speech model is missing. Reinstall Vela to restore it."
    return True, ""


# --------------------------------------------------------------------- recorder

class Recorder:
    """Captures mono 16 kHz float32 audio from the default microphone."""

    def __init__(self) -> None:
        ok, msg = voice_supported()
        if not ok:
            raise VoiceError(msg)
        import sounddevice as sd

        self._sd = sd
        self._stream = None
        self._chunks: list[Any] = []
        self._started = 0.0

    def _callback(self, indata, frames, time_info, status) -> None:  # noqa: ANN001
        if time.monotonic() - self._started <= MAX_SECONDS:
            self._chunks.append(indata[:, 0].copy())

    def start(self) -> None:
        try:
            self._chunks = []
            self._started = time.monotonic()
            self._stream = self._sd.InputStream(
                samplerate=SAMPLE_RATE, channels=1, dtype="float32",
                callback=self._callback, blocksize=1600,
            )
            self._stream.start()
        except Exception as exc:  # noqa: BLE001
            self._close()
            raise VoiceError(f"Couldn't open the microphone: {exc}") from exc

    def _close(self) -> None:
        stream, self._stream = self._stream, None
        if stream is not None:
            try:
                stream.stop()
            except Exception:
                pass
            try:
                stream.close()
            except Exception:
                pass

    def stop(self):
        self._close()
        if not self._chunks:
            return None
        import numpy as np

        return np.concatenate(self._chunks)

    def cancel(self) -> None:
        self._close()
        self._chunks = []


# ----------------------------------------------------------------- transcription

_MODELS: dict[str, Any] = {}
_MODEL_LOCK = threading.Lock()


def _transcribe_local(samples, cfg: Config) -> str:
    try:
        from faster_whisper import WhisperModel
    except Exception as exc:  # noqa: BLE001
        raise VoiceError("faster-whisper isn't installed. Run: pip install -r requirements-voice.txt") from exc

    name = str(cfg.get("voice", "local_model", "base.en") or "base.en").strip() or "base.en"
    model_path = resolve_local_model(name)
    with _MODEL_LOCK:
        model = _MODELS.get(model_path)
        if model is None:
            try:
                # CPU int8 runs offline on every Windows PC (no CUDA/cuBLAS
                # runtime required) and is quick enough for short commands.
                model = WhisperModel(model_path, device="cpu", compute_type="int8")
            except Exception as exc:  # noqa: BLE001
                raise VoiceError(
                    f"Couldn't load the offline speech model “{name}”. {exc} "
                    "If you're offline, keep the default bundled base.en model."
                ) from exc
            _MODELS[model_path] = model
    language = str(cfg.get("voice", "language", "") or "").strip() or None
    try:
        segments, _info = model.transcribe(
            samples, beam_size=1, vad_filter=True, language=language,
            condition_on_previous_text=False,
        )
        return " ".join(seg.text.strip() for seg in segments).strip()
    except Exception as exc:  # noqa: BLE001
        raise VoiceError(f"Local transcription failed: {exc}") from exc


def _api_key(cfg: Config) -> str:
    key = cfg.voice_api_key()
    if key:
        return key
    if cfg.provider_key() == "openai" or "api.openai.com" in str(cfg.get("model", "base_url", "")):
        return cfg.api_key()
    return ""


def _to_wav(samples) -> bytes:
    import numpy as np

    pcm = (np.clip(samples, -1.0, 1.0) * 32767.0).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm.tobytes())
    return buf.getvalue()


def _transcribe_api(samples, cfg: Config) -> str:
    key = _api_key(cfg)
    if not key:
        raise VoiceError("Add an OpenAI API key for speech-to-text in Settings › Voice.")
    try:
        wav = _to_wav(samples)
    except Exception as exc:  # noqa: BLE001
        raise VoiceError(f"Couldn't prepare audio: {exc}") from exc
    data = {"model": "whisper-1", "response_format": "json"}
    language = str(cfg.get("voice", "language", "") or "").strip()
    if language:
        data["language"] = language
    try:
        resp = requests.post(
            "https://api.openai.com/v1/audio/transcriptions",
            headers={"Authorization": f"Bearer {key}"},
            files={"file": ("speech.wav", wav, "audio/wav")},
            data=data,
            timeout=(8, 60),
        )
    except requests.exceptions.RequestException as exc:
        raise VoiceError(f"Couldn't reach the speech service: {exc}") from exc
    if resp.status_code >= 400:
        detail = ""
        try:
            detail = str(resp.json().get("error", {}).get("message", ""))[:160]
        except Exception:
            pass
        raise VoiceError(f"Speech-to-text failed ({resp.status_code}). {detail}".strip())
    try:
        return str(resp.json().get("text", "")).strip()
    except Exception as exc:  # noqa: BLE001
        raise VoiceError("The speech service returned an unreadable reply.") from exc


def transcribe(samples, cfg: Config) -> str:
    if samples is None or len(samples) < int(SAMPLE_RATE * 0.25):
        return ""
    engine = cfg.get("voice", "engine", "local")
    if engine == "local":
        return _transcribe_local(samples, cfg)
    return _transcribe_api(samples, cfg)


# ----------------------------------------------------------------- offline check

def _read_wav_16k(path: Path):
    """Load a PCM wav as mono 16 kHz float32 samples."""
    import numpy as np

    with wave.open(str(path), "rb") as wf:
        sr = wf.getframerate()
        channels = wf.getnchannels()
        width = wf.getsampwidth()
        raw = wf.readframes(wf.getnframes())
    if width != 2:
        raise VoiceError(f"Unsupported test wav sample width: {width}")
    data = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1:
        data = data.reshape(-1, channels).mean(axis=1)
    if sr != SAMPLE_RATE and len(data):
        n = int(round(len(data) * SAMPLE_RATE / float(sr)))
        data = np.interp(
            np.linspace(0, len(data) - 1, n), np.arange(len(data)), data
        ).astype(np.float32)
    return data


def _synthesize_test_wav(text: str, path: Path) -> None:
    """Create a test wav locally with the built-in Windows speech synthesizer."""
    import subprocess

    ps = (Path(os.environ.get("SystemRoot", r"C:\Windows"))
          / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe")
    if not ps.exists():
        import shutil

        found = shutil.which("powershell.exe") or shutil.which("pwsh.exe")
        if not found:
            raise VoiceError("PowerShell is not available to synthesize a test phrase.")
        ps = Path(found)
    safe_path = str(path).replace("'", "''")
    safe_text = text.replace("'", "''")
    script = (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        f"$s.SetOutputToWaveFile('{safe_path}'); "
        f"$s.Speak('{safe_text}'); "
        "$s.Dispose()"
    )
    res = subprocess.run(
        [str(ps), "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True, timeout=40, creationflags=0x08000000,
    )
    if res.returncode != 0 or not path.is_file() or path.stat().st_size < 1000:
        detail = (res.stderr or res.stdout or b"").decode("utf-8", "replace").strip()
        raise VoiceError(f"Couldn't synthesize the test phrase: {detail[:200]}")


def run_voice_check(out_path: str | Path) -> int:
    """End-to-end offline voice check used for installers and QA.

    Synthesizes a phrase with Windows SAPI, transcribes it with the bundled
    faster-whisper model, speaks a reply, and writes a small JSON report.
    """
    import json
    import tempfile

    result: dict[str, Any] = {
        "ok": False,
        "voice_supported": False,
        "tts_supported": False,
        "model_name": "base.en",
        "model_exists": False,
        "model_path": "",
        "transcript": "",
        "stt_ok": False,
        "tts_ok": False,
        "error": "",
    }
    try:
        cfg = Config()
        name = str(cfg.get("voice", "local_model", "base.en") or "base.en").strip()
        result["model_name"] = name
        result["model_path"] = resolve_local_model(name)
        result["model_exists"] = local_model_available(name)
        sup, msg = voice_supported()
        result["voice_supported"] = bool(sup)
        if not sup:
            raise VoiceError(msg)
        ok, msg = stt_supported(cfg)
        if not ok:
            raise VoiceError(msg)
        with tempfile.TemporaryDirectory(prefix="vela_voice_check_") as tmp:
            wav = Path(tmp) / "speech.wav"
            _synthesize_test_wav("Open notepad and take a screenshot", wav)
            samples = _read_wav_16k(wav)
            result["audio_seconds"] = round(len(samples) / float(SAMPLE_RATE), 2)
        transcript = transcribe(samples, cfg)
        result["transcript"] = transcript
        low = transcript.casefold().replace("note pad", "notepad")
        result["stt_ok"] = bool(transcript) and "notepad" in low
        try:
            from . import tts

            result["tts_supported"] = bool(tts.tts_supported())
            speaker = tts.Speaker()
            speaker.speak("Vela voice check complete.")
            result["tts_ok"] = bool(speaker.wait(12.0))
        except Exception as exc:  # noqa: BLE001
            result["error"] = f"TTS: {exc}"
        result["ok"] = bool(result["stt_ok"] and result["tts_ok"])
        if not result["ok"] and not result["error"]:
            result["error"] = "Voice check did not complete cleanly."
    except Exception as exc:  # noqa: BLE001
        result["error"] = str(exc)
    target = Path(out_path)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass
    try:
        print(f"voice-check ok={result['ok']} transcript={result['transcript']!r} error={result['error']!r}")
    except Exception:
        pass
    return 0 if result["ok"] else 1
