"""DPI awareness helpers (call before QApplication is created)."""

from __future__ import annotations

import ctypes

PER_MONITOR_AWARE_V2 = -4


def enable_per_monitor_dpi() -> None:
    """Best-effort per-monitor-v2 awareness so pixels match Win32 coordinates."""
    try:
        user32 = ctypes.windll.user32
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(PER_MONITOR_AWARE_V2))
        return
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass
