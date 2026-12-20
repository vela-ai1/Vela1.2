"""Fast, dependency-free mouse & keyboard injection via SendInput.

Uses scan codes (works in games / DirectInput apps) and Unicode events for
typing, so any character — including emoji — is delivered reliably.
"""

from __future__ import annotations

import ctypes
import re
import time
from ctypes import wintypes
from typing import Callable, Iterable

user32 = ctypes.windll.user32

ULONG_PTR = ctypes.c_size_t

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
KEYEVENTF_SCANCODE = 0x0008

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_HWHEEL = 0x1000
WHEEL_DELTA = 120

MAPVK_VK_TO_VSC = 0


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.SendInput.restype = wintypes.UINT
user32.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
user32.MapVirtualKeyW.restype = wintypes.UINT

# --------------------------------------------------------------------------- keys

_MODS = {"ctrl", "control", "shift", "alt", "win", "lctrl", "rctrl", "lshift",
         "rshift", "lalt", "ralt", "super", "meta", "cmd", "windows"}

_ALIASES: dict[str, int] = {
    "ctrl": 0xA2, "control": 0xA2, "lctrl": 0xA2, "rctrl": 0xA3,
    "shift": 0xA0, "lshift": 0xA0, "rshift": 0xA1,
    "alt": 0xA4, "lalt": 0xA4, "ralt": 0xA5, "option": 0xA4,
    "win": 0x5B, "lwin": 0x5B, "rwin": 0x5C, "super": 0x5B, "meta": 0x5B,
    "cmd": 0x5B, "windows": 0x5B,
    "enter": 0x0D, "return": 0x0D, "tab": 0x09, "space": 0x20, "spacebar": 0x20,
    "esc": 0x1B, "escape": 0x1B, "backspace": 0x08, "bksp": 0x08,
    "delete": 0x2E, "del": 0x2E, "insert": 0x2D, "ins": 0x2D,
    "home": 0x24, "end": 0x23,
    "pageup": 0x21, "pgup": 0x21, "pagedown": 0x22, "pgdn": 0x22,
    "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
    "capslock": 0x14, "numlock": 0x90, "scrolllock": 0x91,
    "printscreen": 0x2C, "prtsc": 0x2C, "print": 0x2C, "pause": 0x13,
    "apps": 0x5D, "menu": 0x5D,
    "volumeup": 0xAF, "volume_up": 0xAF, "volup": 0xAF,
    "volumedown": 0xAE, "volume_down": 0xAE, "voldown": 0xAE,
    "mute": 0xAD, "volumemute": 0xAD, "unmute": 0xAD,
    "playpause": 0xB3, "play": 0xB3, "nexttrack": 0xB0, "prevtrack": 0xB1,
    "plus": 0xBB, "equal": 0xBB, "minus": 0xBD, "dash": 0xBD,
    "comma": 0xBC, "period": 0xBE, "dot": 0xBE, "slash": 0xBF,
    "backslash": 0xDC, "semicolon": 0xBA, "quote": 0xDE,
    "backtick": 0xC0, "grave": 0xC0, "tilde": 0xC0,
    "leftbracket": 0xDB, "rightbracket": 0xDD,
}
for _i in range(1, 25):
    _ALIASES[f"f{_i}"] = 0x6F + _i

_EXTENDED = {
    0xA3, 0xA5, 0x2E, 0x2D, 0x24, 0x23, 0x21, 0x22,
    0x25, 0x26, 0x27, 0x28, 0x90, 0x2C, 0x5B, 0x5C, 0x5D,
}
_VK_ONLY = {0xAD, 0xAE, 0xAF, 0xB0, 0xB1, 0xB2, 0xB3}


def _key_events(vk: int, up: bool) -> list[INPUT]:
    scan = user32.MapVirtualKeyW(vk, MAPVK_VK_TO_VSC) & 0xFF
    flags = KEYEVENTF_KEYUP if up else 0
    if vk in _VK_ONLY or not scan:
        wvk, wscan = vk, 0
    else:
        wvk, wscan = 0, scan
        flags |= KEYEVENTF_SCANCODE
        if vk in _EXTENDED:
            flags |= KEYEVENTF_EXTENDEDKEY
    ev = INPUT(type=INPUT_KEYBOARD)
    ev.ki = KEYBDINPUT(wVk=wvk, wScan=wscan, dwFlags=flags, time=0, dwExtraInfo=0)
    return [ev]


def _send(events: Iterable[INPUT]) -> None:
    evs = list(events)
    if not evs:
        return
    arr = (INPUT * len(evs))(*evs)
    user32.SendInput(len(evs), arr, ctypes.sizeof(INPUT))


def _vk_for(char: str) -> tuple[int, bool]:
    """Return (vk, needs_shift) for a printable character."""
    code = user32.VkKeyScanW(ord(char))
    if code == -1:
        return 0, False
    vk = code & 0xFF
    shift = bool((code >> 8) & 1)
    return vk, shift


def _resolve_key(name: str) -> tuple[int, bool]:
    n = name.strip().lower()
    if n in _ALIASES:
        return _ALIASES[n], False
    if len(n) == 1:
        vk, shift = _vk_for(n)
        if vk:
            return vk, shift
    if n.startswith("vk_"):
        try:
            return int(n[3:], 16), False
        except ValueError:
            pass
    raise ValueError(f"Unknown key: {name!r}")


def parse_combo(combo: str) -> tuple[list[int], int, list[bool]]:
    """'ctrl+shift+t' -> ([ctrl, shift], t, [False, False, shift?])."""
    if not combo or not combo.strip():
        raise ValueError("Empty key combo")
    raw = re.sub(r"\s*\+\s*", "+", combo.strip()).replace(" ", "+")
    if not raw or raw.startswith("+") or raw.endswith("+") or "++" in raw:
        raise ValueError(f"Bad key combo: {combo!r}")
    parts = raw.split("+")
    if not parts or any(not p for p in parts):
        raise ValueError(f"Bad key combo: {combo!r}")
    mods: list[int] = []
    for p in parts[:-1]:
        if p.lower() not in _MODS:
            raise ValueError(f"Not a modifier: {p!r}")
        vk, _ = _resolve_key(p)
        mods.append(vk)
    vk, shift = _resolve_key(parts[-1])
    if shift:
        mods.append(0xA0)
    return mods, vk, [False] * len(mods)


def press(combo: str, repeat: int = 1) -> None:
    """Press a key combo such as 'ctrl+t', 'enter' or 'win+d'."""
    mods, vk, _ = parse_combo(combo)
    for _ in range(max(1, min(repeat, 20))):
        events: list[INPUT] = []
        for m in mods:
            events += _key_events(m, up=False)
        _send(events)
        if mods:
            time.sleep(0.012)
        _send(_key_events(vk, up=False))
        time.sleep(0.012)
        _send(_key_events(vk, up=True))
        if mods:
            time.sleep(0.008)
            rel: list[INPUT] = []
            for m in reversed(mods):
                rel += _key_events(m, up=True)
            _send(rel)
        time.sleep(0.015)


def type_text(text: str, cancel: Callable[[], bool] | None = None) -> None:
    """Type arbitrary Unicode text using KEYEVENTF_UNICODE."""
    if not text:
        return
    chunk: list[INPUT] = []

    def flush() -> None:
        nonlocal chunk
        if chunk:
            _send(chunk)
            chunk = []
            time.sleep(0.01)

    for ch in text:
        if cancel and cancel():
            return
        if ch == "\n":
            flush()
            press("enter")
            continue
        if ch == "\t":
            flush()
            press("tab")
            continue
        units = ch.encode("utf-16-le")
        for i in range(0, len(units), 2):
            unit = int.from_bytes(units[i:i + 2], "little")
            down = INPUT(type=INPUT_KEYBOARD)
            down.ki = KEYBDINPUT(0, unit, KEYEVENTF_UNICODE, 0, 0)
            up = INPUT(type=INPUT_KEYBOARD)
            up.ki = KEYBDINPUT(0, unit, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, 0, 0)
            chunk += [down, up]
        if len(chunk) >= 64:
            flush()
    flush()


# --------------------------------------------------------------------------- mouse

def get_cursor_pos() -> tuple[int, int]:
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def move_to(x: int, y: int, duration: float = 0.0) -> None:
    x, y = int(x), int(y)
    if duration <= 0:
        user32.SetCursorPos(x, y)
        return
    sx, sy = get_cursor_pos()
    steps = max(2, min(24, int(duration * 90)))
    for i in range(1, steps + 1):
        t = i / steps
        t = 1 - (1 - t) ** 2  # ease-out
        user32.SetCursorPos(int(sx + (x - sx) * t), int(sy + (y - sy) * t))
        time.sleep(duration / steps)


_BUTTONS = {
    "left": (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
    "right": (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
    "middle": (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP),
}


def _mouse_event(flags: int, data: int = 0) -> None:
    ev = INPUT(type=INPUT_MOUSE)
    ev.mi = MOUSEINPUT(0, 0, data, flags, 0, 0)
    _send([ev])


def click(x: int | None = None, y: int | None = None, button: str = "left",
          count: int = 1, move_duration: float = 0.12) -> None:
    if x is not None and y is not None:
        move_to(x, y, move_duration)
        time.sleep(0.03)
    down, up = _BUTTONS.get(button, _BUTTONS["left"])
    for i in range(max(1, min(count, 4))):
        _mouse_event(down)
        time.sleep(0.025)
        _mouse_event(up)
        if i + 1 < count:
            time.sleep(0.07)


def scroll(amount: int, x: int | None = None, y: int | None = None) -> None:
    """Positive = up, negative = down (in wheel notches)."""
    if x is not None and y is not None:
        move_to(x, y, 0.05)
        time.sleep(0.02)
    remaining = int(amount)
    while remaining != 0:
        step = max(-6, min(6, remaining))
        remaining -= step
        _mouse_event(MOUSEEVENTF_WHEEL, step * WHEEL_DELTA)
        time.sleep(0.03)


def drag(x1: int, y1: int, x2: int, y2: int, duration: float = 0.5) -> None:
    move_to(x1, y1, 0.1)
    time.sleep(0.04)
    _mouse_event(MOUSEEVENTF_LEFTDOWN)
    time.sleep(0.05)
    steps = max(6, min(40, int(duration * 60)))
    for i in range(1, steps + 1):
        t = i / steps
        user32.SetCursorPos(int(x1 + (x2 - x1) * t), int(y1 + (y2 - y1) * t))
        time.sleep(duration / steps)
    time.sleep(0.05)
    _mouse_event(MOUSEEVENTF_LEFTUP)
