"""Resolve and launch apps, files, folders, URLs and Windows settings pages."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

_URL_SCHEME = re.compile(r"^[a-z][a-z0-9+.-]*:", re.IGNORECASE)
_DOMAIN = re.compile(r"^[\w-]+(\.[\w-]+)+([/?#].*)?$", re.IGNORECASE)
_PS = (Path(os.environ.get("SystemRoot", r"C:\Windows"))
       / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe")
_CREATE_NO_WINDOW = 0x08000000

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


def start_menu_entries() -> list[tuple[str, str]]:
    """(display name, shortcut path) for every Start Menu shortcut."""
    return list(_start_menu_index())


@lru_cache(maxsize=1)
def start_apps_entries() -> list[tuple[str, str]]:
    """Apps shown in the Start menu (Win32 + UWP), via ``Get-StartApps``.

    UWP entries are returned as ``shell:AppsFolder\\<AppUserModelId>`` targets;
    Win32 entries are returned as their executable/folder path when known.
    """
    if not _PS.exists():
        return []
    script = (
        "$OutputEncoding = [Console]::OutputEncoding = "
        "[System.Text.UTF8Encoding]::new($false); "
        "Get-StartApps | Select-Object Name,AppID | ConvertTo-Json -Compress"
    )
    try:
        res = subprocess.run(
            [str(_PS), "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, timeout=15, creationflags=_CREATE_NO_WINDOW,
        )
    except Exception:
        return []
    if res.returncode != 0 or not res.stdout:
        return []
    try:
        data = json.loads(res.stdout.decode("utf-8", "replace") or "[]")
    except Exception:
        return []
    if isinstance(data, dict):
        data = [data]
    out: list[tuple[str, str]] = []
    for item in data or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("Name") or "").strip()
        app_id = str(item.get("AppID") or "").strip()
        if not name or not app_id:
            continue
        if re.match(r"^(?:[a-zA-Z]:\\|\\\\)", app_id):
            target = app_id
        else:
            target = "shell:AppsFolder\\" + app_id
        out.append((name, target))
    return out


def _best_start_menu_match(query: str) -> str | None:
    q = query.casefold().strip()
    if not q:
        return None
    q_tokens = [t for t in re.split(r"[\s._-]+", q) if t]
    q_compact = q.replace(" ", "")
    best: tuple[int, str] | None = None
    for name, path in _start_menu_index():
        name_compact = name.replace(" ", "")
        score = 0
        if name == q or (q_compact and name_compact == q_compact):
            score = 100
        elif name.startswith(q) or (q_compact and name_compact.startswith(q_compact)):
            score = 82 - min(12, max(0, len(name) - len(q)))
        elif q in name or (q_compact and q_compact in name_compact):
            score = 60 - min(20, name.index(q) if q in name else name_compact.index(q_compact))
        else:
            n_tokens = set(re.split(r"[\s._-]+", name))
            if q_tokens and all(t in n_tokens for t in q_tokens):
                score = 45
            elif q_tokens and all(
                any(word.startswith(t) for word in n_tokens) for t in q_tokens
            ):
                score = 55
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


def resolve(target: str, *, min_index_score: float = 430.0, use_index: bool = True) -> str:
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
    alias = re.sub(r"^(?:my|the)\s+", "", low)
    alias = re.sub(r"\s+(?:folder|directory)$", "", alias)
    if alias in _FOLDERS:
        folder = Path.home() / _FOLDERS[alias]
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

    # Last stop: the local system index (Start Menu, UWP apps, and indexed
    # files/folders across fixed drives). Imported lazily to avoid a cycle.
    if use_index:
        try:
            from ..core import indexer

            hit = indexer.resolve_target(raw, min_score=min_index_score)
            if hit is not None:
                return hit.path
        except Exception:
            pass

    raise OpenError(f"I couldn't find an app, folder or file called “{raw}”.")


def open_target(target: str) -> str:
    """Launch a target and return a friendly label for the UI."""
    resolved = resolve(target)
    if resolved.casefold().startswith("shell:"):
        try:
            subprocess.Popen(
                ["explorer.exe", resolved], creationflags=_CREATE_NO_WINDOW,
            )
        except Exception as exc:  # noqa: BLE001
            raise OpenError(f"Couldn't open {target!r}: {exc}") from exc
        return target.strip().strip('"').strip("'")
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
