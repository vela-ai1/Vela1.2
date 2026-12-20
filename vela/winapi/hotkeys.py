"""Global hotkey (RegisterHotKey) and low-level keyboard hook (hook thread).

* :class:`HotkeyThread`  — system-wide summon shortcut, e.g. Ctrl+Space.
* :class:`KeyboardHook`  — double-Esc to stop everything + hold-to-talk for voice.
"""

from __future__ import annotations

import ctypes
import threading
import time
from ctypes import wintypes

from PySide6.QtCore import QThread, Signal

from . import input as win_input

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

LRESULT = ctypes.c_ssize_t
WPARAM = ctypes.c_size_t
LPARAM = ctypes.c_ssize_t
ULONG_PTR = ctypes.c_size_t
LRESULT = ctypes.c_ssize_t

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

WM_QUIT = 0x0012
WM_HOTKEY = 0x0312
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105

WH_KEYBOARD_LL = 13
HC_ACTION = 0
LLKHF_INJECTED = 0x10
VK_ESCAPE = 0x1B
VK_SPACE = 0x20
VK_CONTROL = 0x11
VK_SHIFT = 0x10
CTRL_VKS = {0x11, 0xA2, 0xA3}
SHIFT_VKS = {0x10, 0xA0, 0xA1}
_MOD_VKS = CTRL_VKS | SHIFT_VKS | {0x12, 0xA4, 0xA5}

HOTKEY_CHOICES = ["Ctrl+Space", "Ctrl+Alt+Space", "Ctrl+Shift+Space", "Alt+Shift+Space"]
PTT_COMBO = "Ctrl+Shift+Space"

HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, WPARAM, LPARAM)


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, ctypes.c_void_p, wintypes.DWORD]
user32.SetWindowsHookExW.restype = ctypes.c_void_p
user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, WPARAM, LPARAM]
user32.CallNextHookEx.restype = LRESULT
user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
user32.UnhookWindowsHookEx.restype = wintypes.BOOL
user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
user32.GetMessageW.restype = ctypes.c_int
user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
user32.RegisterHotKey.restype = wintypes.BOOL
user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
user32.UnregisterHotKey.restype = wintypes.BOOL
user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, WPARAM, LPARAM]
user32.PostThreadMessageW.restype = wintypes.BOOL
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = ctypes.c_void_p


def parse_hotkey(combo: str) -> tuple[int, int]:
    """'Ctrl+Alt+Space' -> (modifier mask, virtual key)."""
    parts = [p.strip() for p in combo.replace(" ", "+").split("+") if p.strip()]
    if len(parts) < 2:
        raise ValueError(f"Hotkey needs a modifier: {combo!r}")
    mods = 0
    for p in parts[:-1]:
        low = p.lower()
        if low in ("ctrl", "control"):
            mods |= MOD_CONTROL
        elif low in ("alt", "option"):
            mods |= MOD_ALT
        elif low == "shift":
            mods |= MOD_SHIFT
        elif low in ("win", "super", "meta", "cmd"):
            mods |= MOD_WIN
        else:
            raise ValueError(f"Unknown modifier: {p!r}")
    vk, _ = win_input._resolve_key(parts[-1])
    return mods, vk


class HotkeyThread(QThread):
    triggered = Signal()
    failed = Signal(str)

    def __init__(self, combo: str, parent=None):
        super().__init__(parent)
        self.combo = combo
        self._tid = 0
        self._ready = threading.Event()
        self._stopping = False
        # Registration result, filled in run() so callers can check synchronously.
        self.result: tuple[bool, str] | None = None
        self.result_evt = threading.Event()

    def run(self) -> None:  # noqa: D401
        self._tid = kernel32.GetCurrentThreadId()
        self._ready.set()
        try:
            mods, vk = parse_hotkey(self.combo)
        except Exception as exc:
            msg = f"Invalid hotkey “{self.combo}”: {exc}"
            self.result = (False, msg)
            self.result_evt.set()
            self.failed.emit(msg)
            return
        if not user32.RegisterHotKey(None, 1, mods | MOD_NOREPEAT, vk):
            msg = f"Hotkey {self.combo} is already in use by another app."
            self.result = (False, msg)
            self.result_evt.set()
            self.failed.emit(msg)
            return
        self.result = (True, "")
        self.result_evt.set()
        msg_struct = wintypes.MSG()
        try:
            while not self._stopping:
                ret = user32.GetMessageW(ctypes.byref(msg_struct), None, 0, 0)
                if ret == 0 or ret == -1:
                    break
                if msg_struct.message == WM_HOTKEY and msg_struct.wParam == 1:
                    self.triggered.emit()
        finally:
            user32.UnregisterHotKey(None, 1)

    def wait_result(self, timeout: float = 1.5) -> tuple[bool, str]:
        if self.result_evt.wait(timeout) and self.result is not None:
            return self.result
        return False, "The hotkey didn't register in time."

    def stop(self) -> None:
        self._stopping = True
        self._ready.wait(1.0)
        if self._tid:
            user32.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)


class KeyboardHook(QThread):
    """Low-level hook: double-Esc stops the agent; Ctrl+Shift+Space is push-to-talk."""

    esc_double = Signal()
    ptt_down = Signal()
    ptt_up = Signal()
    failed = Signal(str)
    ready = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._tid = 0
        self._ready = threading.Event()
        self._stopping = False
        self._proc_ref = None
        self._down: set[int] = set()
        self._last_esc = 0.0
        self._ptt_active = False

    # ------------------------------------------------------------- hook body
    def _proc(self, n_code: int, w_param: int, l_param: int) -> int:
        try:
            if n_code == HC_ACTION:
                kb = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                if not (kb.flags & LLKHF_INJECTED):
                    vk = int(kb.vkCode)
                    if w_param in (WM_KEYDOWN, WM_SYSKEYDOWN):
                        if vk == VK_ESCAPE:
                            if vk not in self._down:
                                now = time.monotonic()
                                if now - self._last_esc < 1.0:
                                    self._last_esc = 0.0
                                    self.esc_double.emit()
                                else:
                                    self._last_esc = now
                        elif vk == VK_SPACE:
                            if vk not in self._down and not self._ptt_active:
                                ctrl = any(k in self._down for k in CTRL_VKS)
                                shift = any(k in self._down for k in SHIFT_VKS)
                                if ctrl and shift:
                                    self._ptt_active = True
                                    self.ptt_down.emit()
                        if vk in (VK_ESCAPE, VK_SPACE) or vk in _MOD_VKS:
                            self._down.add(vk)
                    elif w_param in (WM_KEYUP, WM_SYSKEYUP):
                        self._down.discard(vk)
                        if vk == VK_SPACE and self._ptt_active:
                            self._ptt_active = False
                            self.ptt_up.emit()
        except Exception:
            pass
        return user32.CallNextHookEx(None, n_code, w_param, l_param)

    # ------------------------------------------------------------------ qthread
    def run(self) -> None:
        self._tid = kernel32.GetCurrentThreadId()
        self._ready.set()
        self._proc_ref = HOOKPROC(self._proc)
        hmod = kernel32.GetModuleHandleW(None)
        hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._proc_ref, hmod, 0)
        if not hook:
            self.failed.emit("Couldn't install the keyboard hook (double-Esc / push-to-talk).")
            return
        self.ready.emit()
        msg = wintypes.MSG()
        try:
            while not self._stopping:
                ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret == 0 or ret == -1:
                    break
        finally:
            user32.UnhookWindowsHookEx(hook)

    def stop(self) -> None:
        self._stopping = True
        self._ready.wait(1.0)
        if self._tid:
            user32.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)
