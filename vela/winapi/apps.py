"""Resolve and launch apps, files, folders, URLs and Windows settings pages."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

_URL_SCHEME = re.compile(r"^[a-z][a-z0-9+.-]*:", re.IGNORECASE)
_DOMAIN = re.compile(r"^[\w-]+(\.[\w-]+)+([/?#].*)?$", re.IGNORECASE)

_KNOWN: dict[str, str] = {
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "calc": "calc.exe",
    "paint": "mspaint.exe",
    "ms paint": "mspaint.exe",
    "wordpad": "write.exe",
    "cmd": "cmd.exe",
    "command prompt": "cmd.exe",
    "powershell": "powershell.exe",
    "terminal": "wt.exe",
    "windows terminal": "wt.exe",
    "explorer": "explorer.exe",
    "file explorer": "explorer.exe",
    "files": "explorer.exe",
    "task manager": "taskmgr.exe",
    "taskmgr": "taskmgr.exe",
    "control panel": "control.exe",
    "control": "control.exe",
    "regedit": "regedit.exe",
    "registry editor": "regedit.exe",
    "device manager": "devmgmt.msc",
    "services": "services.msc",
    "disk management": "diskmgmt.msc",
    "event viewer": "eventvwr.msc",
    "snipping tool": "snippingtool.exe",
    "snip": "snippingtool.exe",
    "character map": "charmap.exe",
    "resource monitor": "resmon.exe",
    "settings": "ms-settings:",
    "windows settings": "ms-settings:",
    "bluetooth": "ms-settings:bluetooth",
    "wifi": "ms-settings:network-wifi",
    "wi-fi": "ms-settings:network-wifi",
    "display": "ms-settings:display",
    "sound": "ms-settings:sound",
    "printer": "ms-settings:printers",
    "printers": "ms-settings:printers",
    "windows update": "ms-settings:windowsupdate",
    "storage": "ms-settings:storagesense",
    "apps": "ms-settings:appsfeatures",
    "default apps": "ms-settings:defaultapps",
    "camera": "microsoft.windows.camera:",
    "photos": "ms-photos:",
    "store": "ms-windows-store:",
    "microsoft store": "ms-windows-store:",
}

_FOLDERS = {
    "downloads": "Downloads",
    "documents": "Documents",
    "pictures": "Pictures",
    "music": "Music",
    "videos": "Videos",
    "desktop": "Desktop",
    "home": "",
}

_THIS_PC = {"this pc", "my computer", "computer", "pc", "explorer", "file explorer", "files"}
_DRIVE_RE = re.compile(r"^(?:drive\s+)?([a-z])(?:\s+drive|\s*:)?$", re.IGNORECASE)


class OpenError(RuntimeError):
    pass


def _start(path: str) -> None:
    os.startfile(path)  # type: ignore[attr-defined]


@lru_cache(maxsize=1)
def _start_menu_index() -> list[tuple[str, str]]:
    roots = [
        Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
        Path(os.environ.get("PROGRAMDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
    ]
    items: list[tuple[str, str]] = []
    for root in roots:
        if not root.is_dir():
            continue
        for p in root.rglob("*"):
            if p.suffix.lower() in (".lnk", ".url") and p.is_file():
                items.append((p.stem.casefold(), str(p)))
    return items


def _best_start_menu_match(query: str) -> str | None:
    q = query.casefold().strip()
    if not q:
        return None
    q_tokens = [t for t in re.split(r"[\s._-]+", q) if t]
    best: tuple[int, str] | None = None
    for name, path in _start_menu_index():
        score = 0
        if name == q:
            score = 100
        elif name.startswith(q):
            score = 82 - min(12, len(name) - len(q))
        elif q in name:
            score = 60 - min(20, name.index(q))
        else:
            n_tokens = set(re.split(r"[\s._-]+", name))
            if q_tokens and all(t in n_tokens for t in q_tokens):
                score = 45
        if score and (best is None or score > best[0]):
            best = (score, path)
    return best[1] if best else None


def _app_paths_registry(target: str) -> str | None:
    try:
        import winreg
    except ImportError:
        return None
    exe = target if target.lower().endswith(".exe") else target + ".exe"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(
                hive, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}"
            ) as key:
                value, _ = winreg.QueryValueEx(key, "")
                if value and os.path.exists(value):
                    return value
        except OSError:
            continue
    return None


def resolve(target: str) -> str:
    """Turn a human target into something os.startfile can launch."""
    raw = target.strip().strip('"').strip("'")
    if not raw:
        raise OpenError("Nothing to open.")
    low = raw.casefold()

    drive = _DRIVE_RE.match(raw)
    if drive:
        root = f"{drive.group(1).upper()}:\\"
        if os.path.exists(root):
            return root
        raise OpenError(f"Drive {drive.group(1).upper()}: wasn't found on this PC.")

    if _URL_SCHEME.match(raw):
        return raw
    if low in _FOLDERS:
        folder = Path.home() / _FOLDERS[low]
        if folder.exists():
            return str(folder)
    if low in _THIS_PC:
        return "explorer.exe"
    if low in _KNOWN:
        return _KNOWN[low]
    expanded = os.path.expandvars(os.path.expanduser(raw))
    if os.path.exists(expanded):
        return expanded
    if _DOMAIN.match(raw) and " " not in raw:
        return "https://" + raw

    reg = _app_paths_registry(low)
    if reg:
        return reg

    menu = _best_start_menu_match(raw)
    if menu:
        return menu

    which = shutil.which(raw) or shutil.which(low + ".exe")
    if which:
        return which

    raise OpenError(f"I couldn't find an app, folder or file called “{raw}”.")


def open_target(target: str) -> str:
    """Launch a target and return a friendly label for the UI."""
    resolved = resolve(target)
    try:
        _start(resolved)
    except OSError as exc:
        # Shell fallback for things like `start chrome`.
        try:
            res = subprocess.run(
                ["cmd", "/c", "start", "", resolved],
                creationflags=0x08000000,  # CREATE_NO_WINDOW
                capture_output=True,
                timeout=10,
            )
        except Exception as exc2:  # pragma: no cover - environment specific
            raise OpenError(f"Couldn't open “{target}”: {exc2}") from exc2
        if res.returncode != 0:
            raise OpenError(f"Couldn't open “{target}”.") from exc
    label = Path(resolved).stem if resolved.lower().endswith((".lnk", ".exe", ".url")) else resolved
    return label
