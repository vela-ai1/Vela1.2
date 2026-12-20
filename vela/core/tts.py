"""Optional spoken replies via Windows SAPI (pyttsx3)."""

from __future__ import annotations

import collections
import importlib.util
import logging
import threading
import time

log = logging.getLogger("vela.tts")


def tts_supported() -> bool:
    return importlib.util.find_spec("pyttsx3") is not None


class Speaker:
    """Single background voice so replies never overlap."""

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._items: "collections.deque[str]" = collections.deque()
        self._thread: threading.Thread | None = None
        self._engine = None
        self._busy = False
        self._ready = False
        self._failed = False

    @property
    def failed(self) -> bool:
        with self._cond:
            return self._failed

    @property
    def ready(self) -> bool:
        with self._cond:
            return self._ready and not self._failed and self._engine is not None

    def _ensure_thread(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        with self._cond:
            self._ready = False
            self._failed = False
        self._thread = threading.Thread(target=self._loop, name="vela-tts", daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        try:
            import pyttsx3

            engine = pyttsx3.init()
            engine.setProperty("rate", 190)
        except Exception:  # noqa: BLE001
            log.exception("TTS engine unavailable")
            with self._cond:
                self._engine = None
                self._failed = True
                self._ready = True
                self._cond.notify_all()
            return
        with self._cond:
            self._engine = engine
            self._ready = True
            self._cond.notify_all()
        while True:
            with self._cond:
                while not self._items:
                    self._cond.wait()
                text = self._items.popleft()
                self._busy = True
            try:
                engine.say(text)
                engine.runAndWait()
            except Exception:  # noqa: BLE001
                log.exception("TTS failed")
            finally:
                with self._cond:
                    self._busy = False
                    self._cond.notify_all()

    def speak(self, text: str) -> None:
        if not tts_supported():
            return
        clean = " ".join(str(text).split())
        if not clean:
            return
        if len(clean) > 600:
            clean = clean[:599].rstrip() + "…"
        with self._cond:
            # Newest reply wins: drop anything still waiting.
            self._items.clear()
            self._items.append(clean)
            self._cond.notify_all()
        self._ensure_thread()

    def stop(self) -> None:
        with self._cond:
            self._items.clear()
            engine = self._engine
            busy = self._busy
        if engine is not None and busy:
            try:
                engine.stop()
            except Exception:  # noqa: BLE001
                pass

    def wait(self, timeout: float = 10.0) -> bool:
        """Wait for queued speech to finish; True when the engine is healthy."""
        deadline = time.monotonic() + max(0.1, timeout)
        with self._cond:
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                if self._ready and (self._failed or (not self._busy and not self._items)):
                    return not self._failed and self._engine is not None and not self._busy
                self._cond.wait(min(0.05, remaining))
            return bool(
                self._ready and not self._failed and self._engine is not None
                and not self._busy and not self._items
            )
