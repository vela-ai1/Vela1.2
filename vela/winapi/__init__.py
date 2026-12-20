"""Thin ctypes layer over the Win32 APIs Vela needs."""

from . import apps, dpi, hotkeys, input, screenshot, single_instance, windows

__all__ = ["apps", "dpi", "hotkeys", "input", "screenshot", "single_instance", "windows"]
