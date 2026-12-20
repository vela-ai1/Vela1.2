"""Filesystem locations used by Vela (all user-scoped).

With the Microsoft Store build of Python, Windows virtualizes ``%APPDATA%``
into the package's ``LocalCache\\Roaming`` folder.  Explorer (and any other
non-packaged process) cannot see that virtual path, so resolve the real
package folder explicitly when we are running with package identity.
"""

from __future__ import annotations

import os
from pathlib import Path

from . import APP_NAME


def _package_family_name() -> str:
    """Return the MSIX package family name, or ``""`` for a regular process."""
    if os.name != "nt":
        return ""
    try:
        import ctypes
        from ctypes import wintypes

        fn = ctypes.windll.kernel32.GetCurrentPackageFamilyName
        fn.argtypes = [ctypes.POINTER(wintypes.UINT), wintypes.LPWSTR]
        fn.restype = wintypes.LONG
        length = wintypes.UINT(0)
        rc = fn(ctypes.byref(length), None)
        # ERROR_INSUFFICIENT_BUFFER (122) is expected on the sizing call.
        if rc not in (0, 122) or length.value <= 1:
            return ""
        buf = ctypes.create_unicode_buffer(length.value)
        if fn(ctypes.byref(length), buf) != 0:
            return ""
        return buf.value
    except Exception:
        return ""


def _resolve_app_dir(roaming: str, local: str, family: str) -> Path:
    """Pick the Explorer-visible app-data folder for this process."""
    if family and local:
        package_dir = Path(local) / "Packages" / family
        if package_dir.is_dir():
            return package_dir / "LocalCache" / "Roaming" / APP_NAME
    base = Path(roaming) if roaming else Path.home() / "AppData" / "Roaming"
    return base / APP_NAME


APP_DIR = _resolve_app_dir(
    os.environ.get("APPDATA", ""),
    os.environ.get("LOCALAPPDATA", ""),
    _package_family_name(),
)
LOG_DIR = APP_DIR / "logs"


def ensure_dirs() -> None:
    APP_DIR.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)


def config_path() -> Path:
    ensure_dirs()
    return APP_DIR / "config.json"


def log_path() -> Path:
    ensure_dirs()
    return LOG_DIR / "vela.log"


def pictures_dir() -> Path:
    p = Path.home() / "Pictures" / APP_NAME
    p.mkdir(parents=True, exist_ok=True)
    return p
