"""Optional spoken replies via Windows SAPI (pyttsx3)."""

from __future__ import annotations

import importlib.util
import logging
import queue
import threading

log = logging.getLogger("vela.tts")


def tts_supported() -> bool:
    return importlib.util.find_spec("pyttsx3") is not None


class Speaker:
    """Single background voice so replies never overlap."""

    def __init__(self) -> None:
        self._queue: "queue.Queue[tuple[str, str]]" = queue.Queue()
        self._thread: threading.Thread | None = None
        self._engine = None
        self._busy = threading.Event()

    def _ensure_thread(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._loop, name="vela-tts", daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        try:
            import pyttsx3

            engine = pyttsx3.init()
            engine.setProperty("rate", 190)
            self._engine = engine
        except Exception:  # noqa: BLE001
            log.exception("TTS engine unavailable")
            return
        while True:
            kind, text = self._queue.get()
            if kind == "say":
                try:
                    self._busy.set()
                    self._engine.say(text)
                    self._engine.runAndWait()
                except Exception:  # noqa: BLE001
                    log.exception("TTS failed")
                finally:
                    self._busy.clear()

    def speak(self, text: str) -> None:
        if not tts_supported():
            return
        clean = " ".join(str(text).split())
        if not clean:
            return
        if len(clean) > 600:
            clean = clean[:599].rstrip() + "…"
        # Newest reply wins: drop anything still waiting.
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break
        self._ensure_thread()
        self._queue.put(("say", clean))

    def stop(self) -> None:
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break
        engine = self._engine
        if engine is not None and self._busy.is_set():
            try:
                engine.stop()
            except Exception:
                pass
