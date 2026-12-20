"""Filesystem locations used by Vela (all user-scoped).

With the Microsoft Store build of Python, Windows virtualizes ``%APPDATA%``
into the package's ``LocalCache\\Roaming`` folder.  Explorer (and any other
non-packaged process) cannot see that virtual path, so resolve the real
package folder explicitly when we are running with package identity.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from . import APP_NAME


def resource_dir() -> Path:
    """Folder containing bundled read-only resources (model files, assets).

    In a PyInstaller build this is the extracted bundle directory; in a source
    checkout it is the repository root.
    """
    if getattr(sys, "frozen", False):
        base = getattr(sys, "_MEIPASS", None)
        if base:
            return Path(base)
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def bundled_model_path(name: str = "base.en") -> Path:
    """Path to a speech model shipped with Vela (may not exist)."""
    return resource_dir() / "models" / (name or "base.en")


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


def legacy_store_config() -> Path | None:
    """Config saved by the old Microsoft-Store-Python dev build, if any.

    The packaged .exe runs as a normal Win32 app, so its app-data lives in
    ``%APPDATA%\\Vela``.  On a machine that previously ran the source build we
    adopt that config once (DPAPI keys stay readable for the same user).
    """
    if os.name != "nt":
        return None
    local = os.environ.get("LOCALAPPDATA", "")
    if not local:
        return None
    packages = Path(local) / "Packages"
    if not packages.is_dir():
        return None
    try:
        current = os.path.normcase(str(APP_DIR))
        candidates = sorted(packages.glob("PythonSoftwareFoundation.Python.*"),
                            key=lambda p: p.stat().st_mtime, reverse=True)
        for pkg in candidates:
            cfg = pkg / "LocalCache" / "Roaming" / APP_NAME / "config.json"
            if os.path.normcase(str(cfg.parent)) == current:
                continue
            if cfg.is_file():
                return cfg
    except OSError:
        return None
    return None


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
