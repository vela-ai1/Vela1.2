"""Single-instance guard using a named mutex."""

from __future__ import annotations

import ctypes

_ERROR_ALREADY_EXISTS = 183


class SingleInstance:
    def __init__(self, name: str = "Vela.Notch.Agent.v1"):
        self._handle = None
        self._name = name

    def acquire(self) -> bool:
        kernel32 = ctypes.windll.kernel32
        self._handle = kernel32.CreateMutexW(None, False, f"Local\\{self._name}")
        return kernel32.GetLastError() != _ERROR_ALREADY_EXISTS

    def release(self) -> None:
        if self._handle:
            try:
                ctypes.windll.kernel32.CloseHandle(self._handle)
            except Exception:
                pass
            self._handle = None
