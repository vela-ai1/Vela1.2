"""Single-instance guard and graceful-quit signal (named Win32 kernel objects)."""

from __future__ import annotations

import ctypes

_ERROR_ALREADY_EXISTS = 183
_EVENT_MODIFY_STATE = 0x0002
_SYNCHRONIZE = 0x00100000
_WAIT_OBJECT_0 = 0
_QUIT_EVENT_NAME = "Local\\Vela.Quit.v1"


class SingleInstance:
    def __init__(self, name: str = "Vela.Notch.Agent.v1"):
        self._handle = None
        self._name = name

    def acquire(self) -> bool:
        kernel32 = ctypes.windll.kernel32
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
        handle = kernel32.CreateMutexW(None, False, f"Local\\{self._name}")
        self._handle = handle
        return kernel32.GetLastError() != _ERROR_ALREADY_EXISTS

    def release(self) -> None:
        if self._handle:
            try:
                ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(self._handle))
            except Exception:
                pass
            self._handle = None


class QuitSignal:
    """Lets a second process (``Vela.exe --quit``) ask the running app to exit.

    The running instance creates an auto-reset event and polls it from a Qt
    timer; ``request()`` opens that event and sets it.  Works for both the
    source checkout and the packaged ``.exe`` (installer uninstall/upgrade).
    """

    def __init__(self, name: str = _QUIT_EVENT_NAME):
        self._name = name
        self._handle = None

    def create(self) -> bool:
        kernel32 = ctypes.windll.kernel32
        kernel32.CreateEventW.restype = ctypes.c_void_p
        kernel32.CreateEventW.argtypes = [
            ctypes.c_void_p, ctypes.c_bool, ctypes.c_bool, ctypes.c_wchar_p,
        ]
        handle = kernel32.CreateEventW(None, False, False, self._name)
        self._handle = handle or None
        return self._handle is not None

    def poll(self) -> bool:
        if not self._handle:
            return False
        kernel32 = ctypes.windll.kernel32
        kernel32.WaitForSingleObject.restype = ctypes.c_uint
        kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        return kernel32.WaitForSingleObject(ctypes.c_void_p(self._handle), 0) == _WAIT_OBJECT_0

    def close(self) -> None:
        if self._handle:
            try:
                ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(self._handle))
            except Exception:
                pass
            self._handle = None

    @staticmethod
    def request(name: str = _QUIT_EVENT_NAME) -> bool:
        kernel32 = ctypes.windll.kernel32
        kernel32.OpenEventW.restype = ctypes.c_void_p
        kernel32.OpenEventW.argtypes = [ctypes.c_uint, ctypes.c_bool, ctypes.c_wchar_p]
        handle = kernel32.OpenEventW(_EVENT_MODIFY_STATE | _SYNCHRONIZE, False, name)
        if not handle:
            return False
        try:
            kernel32.SetEvent.argtypes = [ctypes.c_void_p]
            return bool(kernel32.SetEvent(ctypes.c_void_p(handle)))
        finally:
            kernel32.CloseHandle(ctypes.c_void_p(handle))
