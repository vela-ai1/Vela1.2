"""Window enumeration, focusing and foreground helpers."""

from __future__ import annotations

import ctypes
import os
import re
from ctypes import wintypes
from dataclasses import dataclass

user32 = ctypes.windll.user32
dwmapi = ctypes.windll.dwmapi

WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
DWMWA_CLOAKED = 14
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW = 0x00040000
SW_RESTORE = 9

_IGNORE_TITLES = {
    "program manager", "windows input experience", "default ime",
    "msctfime ui", "vela", "settings", "nvidia geforce overlay",
    "search", "start", "action center", "notification center",
}

# Friendly names → executable name (for matching by process, not just title).
_APP_PROCS = {
    "explorer": "explorer.exe", "file explorer": "explorer.exe", "files": "explorer.exe",
    "this pc": "explorer.exe", "file manager": "explorer.exe",
    "notepad": "notepad.exe", "calculator": "calculatorapp.exe", "calc": "calculatorapp.exe",
    "chrome": "chrome.exe", "google chrome": "chrome.exe",
    "edge": "msedge.exe", "microsoft edge": "msedge.exe",
    "firefox": "firefox.exe", "brave": "brave.exe",
    "spotify": "spotify.exe", "discord": "discord.exe", "slack": "slack.exe",
    "word": "winword.exe", "excel": "excel.exe", "powerpoint": "powerpnt.exe",
    "outlook": "outlook.exe", "teams": "ms-teams.exe",
    "cmd": "cmd.exe", "command prompt": "cmd.exe", "terminal": "windowsterminal.exe",
    "windows terminal": "windowsterminal.exe", "powershell": "powershell.exe",
    "code": "code.exe", "vs code": "code.exe", "visual studio code": "code.exe",
    "paint": "mspaint.exe", "task manager": "taskmgr.exe", "vlc": "vlc.exe",
    "steam": "steam.exe", "obs": "obs64.exe", "telegram": "telegram.exe",
    "whatsapp": "whatsapp.exe", "zoom": "zoom.exe",
}
kernel32 = ctypes.windll.kernel32
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
kernel32.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD),
]
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
WM_CLOSE = 0x0010
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


def _proc_name(pid: int) -> str:
    """Executable file name (e.g. ``chrome.exe``) for a process id."""
    if pid <= 0:
        return ""
    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return ""
    try:
        size = wintypes.DWORD(1024)
        buf = ctypes.create_unicode_buffer(size.value)
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return os.path.basename(buf.value)
        return ""
    finally:
        kernel32.CloseHandle(h)


@dataclass
class WindowInfo:
    hwnd: int
    title: str
    rect: tuple[int, int, int, int]
    minimized: bool


def _is_cloaked(hwnd: int) -> bool:
    value = ctypes.c_int(0)
    try:
        res = dwmapi.DwmGetWindowAttribute(
            wintypes.HWND(hwnd), DWMWA_CLOAKED,
            ctypes.byref(value), ctypes.sizeof(value),
        )
        return res == 0 and value.value != 0
    except Exception:
        return False


def _text(hwnd: int) -> str:
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value.strip()


def list_windows(limit: int = 40, include_own: bool = False) -> list[WindowInfo]:
    out: list[WindowInfo] = []
    own_pid = os.getpid()

    def callback(hwnd: int, _lparam: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        title = _text(hwnd)
        if not title or title.casefold() in _IGNORE_TITLES:
            return True
        ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        if (ex & WS_EX_TOOLWINDOW) and not (ex & WS_EX_APPWINDOW):
            return True
        if _is_cloaked(hwnd):
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not include_own and pid.value == own_pid:
            return True
        rect = wintypes.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return True
        if rect.right - rect.left < 40 or rect.bottom - rect.top < 40:
            return True
        out.append(
            WindowInfo(
                hwnd=int(hwnd),
                title=title,
                rect=(rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top),
                minimized=bool(user32.IsIconic(hwnd)),
            )
        )
        return len(out) < limit

    user32.EnumWindows(WNDENUMPROC(callback), 0)
    return out


def foreground_hwnd() -> int:
    """Win32 handle of the current foreground window (0 if none)."""
    try:
        return int(user32.GetForegroundWindow() or 0)
    except Exception:
        return 0


def active_window_title() -> str:
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return ""
    return _text(hwnd)


def force_foreground(hwnd: int) -> None:
    """SetForegroundWindow is restricted; borrow the foreground thread's input."""
    try:
        fg = user32.GetForegroundWindow()
        if fg == hwnd:
            return
        cur_tid = ctypes.windll.kernel32.GetCurrentThreadId()
        fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
        attached = False
        if fg_tid and fg_tid != cur_tid:
            attached = bool(user32.AttachThreadInput(cur_tid, fg_tid, True))
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
        if attached:
            user32.AttachThreadInput(cur_tid, fg_tid, False)
    except Exception:
        pass


def focus_window(query: str) -> str | None:
    q = query.casefold().strip()
    if not q:
        return None
    windows = list_windows(limit=120)
    best: tuple[int, WindowInfo] | None = None
    for w in windows:
        title = w.title.casefold()
        if title == q:
            score = 100
        elif title.startswith(q):
            score = 80 - min(15, len(title) - len(q))
        elif q in title:
            score = 60 - min(20, title.index(q))
        else:
            continue
        if best is None or score > best[0]:
            best = (score, w)
    if not best:
        return None
    win = best[1]
    if win.minimized:
        user32.ShowWindow(win.hwnd, SW_RESTORE)
    force_foreground(win.hwnd)
    return win.title


def _pid_of(hwnd: int) -> int:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


def close_windows(query: str) -> list[str]:
    """Politely ask matching app windows to close (WM_CLOSE). Returns titles.

    Matches by process name for well-known apps (so “close file explorer”
    works even when the window title is a folder name) and otherwise by
    window-title words. Never targets Vela itself.
    """
    q = " ".join(query.casefold().split())
    if not q:
        return []
    q_tokens = [t for t in re.split(r"[\s._-]+", q) if t]
    qn = q[:-4] if q.endswith(".exe") else q
    wanted_proc = _APP_PROCS.get(q, qn + ".exe") if " " not in qn or q in _APP_PROCS else None
    target_proc = (wanted_proc or "").casefold()
    closed: list[str] = []
    for w in list_windows(limit=200):
        proc = _proc_name(_pid_of(w.hwnd)).casefold()
        title = w.title.casefold()
        matched = bool(target_proc and proc == target_proc)
        if not matched and q_tokens:
            title_tokens = {t for t in re.split(r"[\s._\-–—|/()\[\]]+", title) if t}
            matched = all(t in title_tokens or (len(t) > 3 and t in title) for t in q_tokens)
        if not matched:
            continue
        if user32.PostMessageW(w.hwnd, WM_CLOSE, 0, 0):
            closed.append(w.title)
    return closed
