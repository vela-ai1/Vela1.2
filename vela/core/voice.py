"""Voice input (optional): record with sounddevice, transcribe locally or via API."""

from __future__ import annotations

import importlib.util
import io
import logging
import threading
import time
import wave
from typing import Any

import requests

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


def stt_supported(cfg: Config) -> tuple[bool, str]:
    engine = cfg.get("voice", "engine", "local")
    if engine == "local" and importlib.util.find_spec("faster_whisper") is None:
        return False, ("Local speech-to-text needs faster-whisper. Run: "
                       "pip install -r requirements-voice.txt — or switch to OpenAI Whisper API in Settings.")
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

    name = str(cfg.get("voice", "local_model", "base.en") or "base.en").strip()
    with _MODEL_LOCK:
        model = _MODELS.get(name)
        if model is None:
            try:
                model = WhisperModel(name, device="auto", compute_type="int8")
            except Exception:
                model = WhisperModel(name, device="cpu", compute_type="int8")
            _MODELS[name] = model
    language = str(cfg.get("voice", "language", "") or "").strip() or None
    segments, _info = model.transcribe(
        samples, beam_size=1, vad_filter=True, language=language,
        condition_on_previous_text=False,
    )
    return " ".join(seg.text.strip() for seg in segments).strip()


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
