"""Local system index: Start-menu apps, UWP apps, files and folders.

The index is built in a background thread, cached as JSON in Vela's app-data
folder, and refreshed on startup and periodically.  System/developer noise
folders (Windows, Program Files, AppData, node_modules, .git, .venv, ...) are
skipped so searching stays fast while still covering user files on every fixed
drive.

Used by:

- ``vela.winapi.apps.resolve`` as a last stop for ``open <file/folder/app>``
- ``vela.core.commands.suggest_all`` for live typed/spoken suggestions
- ``find <query>`` / ``locate <query>`` / ``search files for <query>``
"""

from __future__ import annotations

import ctypes
import json
import logging
import os
import re
import threading
import time
import uuid
from difflib import SequenceMatcher
from pathlib import Path
from typing import Callable, Iterable, NamedTuple

from .. import paths
from ..winapi import apps

log = logging.getLogger("vela.indexer")

INDEX_VERSION = 4
MAX_ENTRIES = 120_000
SCAN_SECONDS = 45.0
MAX_AGE_SEC = 300.0
RESOLVE_MIN_SCORE = 430.0

# Directories that never contain user-facing files worth suggesting.  All
# names are case-folded.  Hidden/dot folders and reparse points are skipped
# separately during traversal.
SKIP_DIRS = {
    "$recycle.bin", "$windows.~bt", "$windows.~ws", "$winreagent",
    "system volume information", "windows", "program files",
    "program files (x86)", "programdata", "appdata", "windowsapps",
    "node_modules", ".git", ".venv", "venv", "env", "__pycache__",
    "site-packages", "dist-packages", "recovery", "perflogs", "msocache",
    "config.msi", "windows.old", "onedrivetemp", "intelgraphicsprofiles",
    "microsoftedgebackups", "vmlogs", "xblgamesave", "package cache",
    "boot", "efi", "documents and settings", "all users",
    # vendored / build / runtime caches that only add noise to results
    "vendor", "third_party", "thirdparty", "bower_components", "locales",
    "swiftshader", "gpucache", "code cache", "blob_storage", "service worker",
    "obj", "debug", "release", "deps", "staging",
}

_SKIP_FILES = {
    "pagefile.sys", "hiberfil.sys", "swapfile.sys", "dumpstack.log",
    "dumpstack.log.tmp", "ntuser.dat", "ntuser.ini", "desktop.ini",
    "thumbs.db", "ntuser.dat.log1", "ntuser.dat.log2",
}

_KIND_BOOST = {"app": 140.0, "folder": 10.0, "file": 0.0}
_SOURCE_BOOST = {
    "start_menu": 100.0, "start_apps": 96.0, "uwp": 96.0, "user": 34.0, "drive": 0.0,
}

_GUID_STRUCT = None


class Entry(NamedTuple):
    name: str
    path: str
    kind: str          # app | file | folder
    source: str        # start_menu | start_apps | uwp | user | drive
    name_key: str
    path_key: str
    name_compact: str
    words: tuple[str, ...]
    path_compact: str


def normalize(text: str) -> str:
    """Case-fold and flatten separators so ``report_2026.pdf`` matches well."""
    return re.sub(r"[\s._\\/\-]+", " ", str(text).casefold()).strip()


def _make_entry(name: str, path: str, kind: str, source: str) -> Entry:
    name_key = normalize(name)
    path_key = normalize(path)
    return Entry(
        name=str(name),
        path=str(path),
        kind=kind,
        source=source,
        name_key=name_key,
        path_key=path_key,
        name_compact=name_key.replace(" ", ""),
        words=tuple(name_key.split(" ")) if name_key else (),
        path_compact=path_key.replace(" ", ""),
    )


def index_path() -> Path:
    override = os.environ.get("VELA_INDEX_PATH", "").strip()
    if override:
        return Path(override)
    return paths.APP_DIR / "system_index.json"


# ------------------------------------------------------------------ matching

def _score_entry(e: Entry, q: str, qc: str, tokens: list[str]) -> float:
    """Fast relevance score from cheap name checks (no fuzzy diffing here)."""
    name = e.name_key
    if not name:
        return 0.0
    name_compact = e.name_compact
    score = 0.0
    single = len(tokens) <= 1
    if name == q or name_compact == qc:
        score = 1000.0
    elif name.startswith(q) or name_compact.startswith(qc):
        score = 900.0 - min(80.0, (len(name) - len(q)) * 0.6)
    else:
        words = e.words
        word_idx = -1
        for i, word in enumerate(words):
            if word.startswith(qc) or (single and word.startswith(q)):
                word_idx = i
                break
        if word_idx >= 0:
            # Matching a later word is much weaker than a leading word, so
            # "report" still finds the reports folder before an app called
            # "… Error and Usage Reporting".
            score = 835.0 - min(260.0, word_idx * 40.0) - min(30.0, max(0, len(name) - len(q)) * 0.2)
        elif q in name:
            score = 760.0 - min(120.0, name.index(q) * 1.5)
        elif not single and tokens and all(any(w.startswith(t) for w in words) for t in tokens):
            score = 705.0
        elif not single and tokens and all(t in name for t in tokens):
            score = 650.0
        if score <= 0:
            path = e.path_key
            if tokens and all(t in path for t in tokens):
                score = 455.0
            elif len(qc) >= 3 and qc in e.path_compact:
                score = 430.0
            else:
                return 0.0
    score += _KIND_BOOST.get(e.kind, 0.0) + _SOURCE_BOOST.get(e.source, 0.0)
    if len(name) > 90 and name != q:
        score -= 6.0
    return score


def _fuzzy_score(e: Entry, qc: str, q: str) -> float:
    """Typo-tolerant fallback, only run on a narrow shortlist."""
    best = 0.0
    name_compact = e.name_compact
    if (name_compact and abs(len(name_compact) - len(qc)) <= 2
            and name_compact[0] == qc[0]):
        best = SequenceMatcher(None, qc, name_compact).ratio()
    for word in e.words:
        if (len(word) >= 3 and abs(len(word) - len(qc)) <= 2
                and word[0] == qc[0]):
            ratio = SequenceMatcher(None, qc, word).ratio()
            if ratio > best:
                best = ratio
    if best < 0.78:
        return 0.0
    score = 330.0 * best + _KIND_BOOST.get(e.kind, 0.0) + _SOURCE_BOOST.get(e.source, 0.0)
    if len(e.name) > 90 and e.name_key != q:
        score -= 6.0
    return score


def _entry_exists(e: Entry) -> bool:
    low = e.path.casefold()
    if low.startswith("shell:") or re.match(r"^[a-z][a-z0-9+.-]{1,}:", low):
        # shell:AppsFolder\..., ms-settings:, https://...
        if low.startswith(("shell:", "ms-settings:", "ms-", "http:", "https:")):
            return True
    try:
        return os.path.exists(e.path)
    except OSError:
        return False


def _clean_resolve_query(query: str) -> list[str]:
    """Queries to try for ``open ...``, from literal to cleaned-up forms."""
    raw = str(query or "").strip().strip('"').strip("'").strip()
    if not raw:
        return []
    out = [raw]

    def add(value: str) -> None:
        value = value.strip()
        if value and value not in out:
            out.append(value)

    no_lead = re.sub(r"^(?:the|my|a|an)\s+", "", raw, flags=re.I).strip()
    add(no_lead)
    for base in list(out):
        no_kind = re.sub(
            r"^(?:(?:the|my|a|an)\s+)?(?:(?:file|folder|directory|app|application|program)\s+"
            r"(?:named\s+|called\s+)?)(?=\S)",
            "", base, flags=re.I,
        ).strip()
        add(no_kind)
        no_suffix = re.sub(
            r"^(.*\S)\s+(?:file|folder|directory|app|application|program)$",
            r"\1", base, flags=re.I,
        ).strip()
        add(no_suffix)
    return out


# -------------------------------------------------------------------- index

class SystemIndex:
    """Thread-safe in-memory index with JSON persistence."""

    def __init__(self, path: Path | str | None = None):
        self._path = Path(path) if path is not None else None
        self._lock = threading.RLock()
        self._entries: list[Entry] = []
        self._loaded = False
        self._built = 0.0
        self._truncated = False

    def path(self) -> Path:
        return self._path if self._path is not None else index_path()

    @property
    def entry_count(self) -> int:
        self.ensure_loaded()
        with self._lock:
            return len(self._entries)

    @property
    def built_at(self) -> float:
        with self._lock:
            return self._built

    @property
    def truncated(self) -> bool:
        with self._lock:
            return self._truncated

    def is_fresh(self, max_age: float = MAX_AGE_SEC) -> bool:
        with self._lock:
            return bool(self._entries) and self._built > 0 and (time.time() - self._built) < max_age

    def ensure_loaded(self) -> bool:
        with self._lock:
            if self._loaded:
                return bool(self._entries)
            self._loaded = True
            self._read_file_locked()
            return bool(self._entries)

    def _read_file_locked(self) -> bool:
        target = self.path()
        try:
            with open(target, "r", encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            return False
        except Exception as exc:  # noqa: BLE001
            log.warning("could not read system index: %s", exc)
            return False
        if not isinstance(data, dict) or int(data.get("version", 0) or 0) != INDEX_VERSION:
            return False
        entries: list[Entry] = []
        for row in data.get("entries", []) or []:
            try:
                name, path, kind, source = row
            except Exception:
                continue
            if not name or not path:
                continue
            entries.append(_make_entry(str(name), str(path), str(kind), str(source)))
        self._entries = entries
        self._built = float(data.get("built", 0.0) or 0.0)
        self._truncated = bool(data.get("truncated", False))
        return bool(entries)

    def publish(self, entries: Iterable[Entry], *, built: float | None = None,
                truncated: bool | None = None, persist: bool = False) -> None:
        rows = list(entries)
        with self._lock:
            self._entries = rows
            self._loaded = True
            if built is not None:
                self._built = float(built)
            if truncated is not None:
                self._truncated = bool(truncated)
        if persist:
            self._write_file()

    def replace(self, entries: Iterable[Entry], *, persist: bool = False) -> None:
        self.publish(entries, built=time.time(), truncated=False, persist=persist)

    def _write_file(self) -> None:
        target = self.path()
        with self._lock:
            rows = [[e.name, e.path, e.kind, e.source] for e in self._entries]
            data = {
                "version": INDEX_VERSION,
                "built": self._built,
                "truncated": self._truncated,
                "entries": rows,
            }
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_name(target.name + ".tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
            os.replace(tmp, target)
        except Exception as exc:  # noqa: BLE001
            log.warning("could not save system index: %s", exc)

    # ------------------------------------------------------------- querying
    def ranked(self, query: str, limit: int = 8, kinds: Iterable[str] | None = None
               ) -> list[tuple[float, Entry]]:
        q = normalize(query)
        if not q:
            return []
        qc = q.replace(" ", "")
        tokens = [t for t in q.split(" ") if t]
        allowed = set(kinds) if kinds else None
        self.ensure_loaded()
        with self._lock:
            entries = self._entries
        scored: list[tuple[float, Entry]] = []
        for e in entries:
            if allowed is not None and e.kind not in allowed:
                continue
            sc = _score_entry(e, q, qc, tokens)
            if sc > 0:
                scored.append((sc, e))
        # Typo fallback ("reciept" -> receipt): only when cheap matching found
        # nothing strong, and only for similarly-sized names starting alike.
        if len(qc) >= 4 and (not scored or max(item[0] for item in scored) < 560.0):
            seen_paths = {e.path for _s, e in scored}
            for e in entries:
                if allowed is not None and e.kind not in allowed:
                    continue
                if e.path in seen_paths:
                    continue
                fs = _fuzzy_score(e, qc, q)
                if fs > 0:
                    scored.append((fs, e))
        if not scored:
            return []
        scored.sort(key=lambda item: (
            -item[0],
            {"app": 0, "folder": 1, "file": 2}.get(item[1].kind, 3),
            len(item[1].name),
            item[1].name.casefold(),
            item[1].path.casefold(),
        ))
        # Drop stale/deleted local paths only near the top, keeping ranking cheap.
        out: list[tuple[float, Entry]] = []
        for sc, e in scored:
            if not _entry_exists(e):
                continue
            out.append((sc, e))
            if len(out) >= limit:
                break
        return out

    def search(self, query: str, limit: int = 8, kinds: Iterable[str] | None = None
               ) -> list[Entry]:
        return [e for _sc, e in self.ranked(query, limit=limit, kinds=kinds)]

    def resolve(self, query: str, min_score: float = RESOLVE_MIN_SCORE) -> Entry | None:
        for candidate in _clean_resolve_query(query):
            for score, entry in self.ranked(candidate, limit=4):
                if score >= min_score:
                    return entry
        return None


# ------------------------------------------------------------------ building

class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.c_ulong),
        ("Data2", ctypes.c_ushort),
        ("Data3", ctypes.c_ushort),
        ("Data4", ctypes.c_ubyte * 8),
    ]


def _guid_from_str(text: str) -> "_GUID":
    raw = uuid.UUID(text).bytes_le
    guid = _GUID()
    ctypes.memmove(ctypes.byref(guid), raw, 16)
    return guid


def _known_folder(folder_id: str) -> Path | None:
    if os.name != "nt":
        return None
    try:
        guid = _guid_from_str(folder_id)
        shell32 = ctypes.windll.shell32
        ole32 = ctypes.windll.ole32
        shell32.SHGetKnownFolderPath.argtypes = [
            ctypes.POINTER(_GUID), ctypes.c_ulong, ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_wchar_p),
        ]
        shell32.SHGetKnownFolderPath.restype = ctypes.c_long
        ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
        out = ctypes.c_wchar_p()
        rc = shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(out))
        if rc == 0 and out.value:
            value = out.value
            try:
                ole32.CoTaskMemFree(out)
            except Exception:
                pass
            return Path(value)
    except Exception:
        return None
    return None


_SHELL_FOLDERS: tuple[tuple[str, str], ...] = (
    ("Desktop", "B4BFCC3A-DB2C-424C-B029-7FE99A87C641"),
    ("Documents", "FDD39AD0-238F-46AF-ADB4-6C85480369C7"),
    ("Downloads", "374DE290-123F-4565-9164-39C4925E467B"),
    ("Pictures", "33E28130-4E1E-4676-835A-98395C3BC3BB"),
    ("Music", "4BD8D571-6D19-48D3-BE97-422220080E43"),
    ("Videos", "18989B1D-99B5-455B-841C-AB7C74E4DDFC"),
)


def _shell_roots() -> list[tuple[str, Path]]:
    out: list[tuple[str, Path]] = []
    seen: set[str] = set()
    for name, guid in _SHELL_FOLDERS:
        root = _known_folder(guid)
        if root is None or not root.is_dir():
            root = Path.home() / name
        if not root.is_dir():
            continue
        key = os.path.normcase(os.path.abspath(str(root)))
        if key in seen:
            continue
        seen.add(key)
        out.append((name, root))
    return out


def fixed_drive_roots() -> list[str]:
    if os.name != "nt":
        return []
    roots: list[str] = []
    for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
        root = f"{letter}:\\"
        try:
            if os.path.exists(root) and ctypes.windll.kernel32.GetDriveTypeW(root) == 3:
                roots.append(root)
        except Exception:
            continue
    system = os.environ.get("SystemDrive", "C:").upper()
    # User data on secondary drives is usually the most useful to index first.
    roots.sort(key=lambda r: (1 if r.upper().startswith(system) else 0, r))
    return roots


def _is_reparse(de: os.DirEntry) -> bool:
    try:
        is_junction = getattr(de, "is_junction", None)
        if callable(is_junction) and is_junction():
            return True
        if de.is_symlink():
            return True
    except OSError:
        return True
    return False


def _app_entries() -> list[tuple[str, str, str, str]]:
    """(name, path, kind, source) for Start Menu shortcuts + Get-StartApps."""
    out: list[tuple[str, str, str, str]] = []
    try:
        for name, path in apps.start_menu_entries():
            out.append((name, path, "app", "start_menu"))
    except Exception:  # noqa: BLE001
        log.exception("start menu enumeration failed")
    try:
        for name, target in apps.start_apps_entries():
            if re.match(r"^(?:[a-zA-Z]:\\|\\\\)", target):
                if os.path.exists(target):
                    out.append((name, target, "app", "start_apps"))
            else:
                out.append((name, target, "app", "uwp"))
    except Exception:  # noqa: BLE001
        log.exception("Get-StartApps enumeration failed")
    return out


def build_index(
    roots: Iterable[str | Path] | None = None,
    *,
    include_apps: bool = True,
    include_shell: bool = True,
    include_drives: bool = True,
    max_entries: int = MAX_ENTRIES,
    deadline_sec: float = SCAN_SECONDS,
    progress: Callable[[list[Entry], str, bool], None] | None = None,
    stop_event: threading.Event | None = None,
) -> tuple[list[Entry], bool]:
    """Build an index list; returns ``(entries, partial)``.

    ``partial`` is True when the entry cap or deadline was reached.  Progress
    callbacks receive snapshots after apps, user shell folders, and periodically
    while scanning drives.
    """
    entries: list[Entry] = []
    seen: set[str] = set()
    scanned_roots: set[str] = set()
    partial = False
    deadline = time.monotonic() + max(0.5, float(deadline_sec or SCAN_SECONDS))
    last_progress = time.monotonic()

    def norm_key(path: str) -> str:
        return os.path.normcase(os.path.normpath(path))

    def add(name: str, path: str, kind: str, source: str) -> bool:
        nonlocal partial
        if not name or not path or name.startswith("."):
            return False
        key = norm_key(path)
        if key in seen:
            return False
        if len(entries) >= max_entries:
            partial = True
            return False
        seen.add(key)
        entries.append(_make_entry(name, path, kind, source))
        return True

    def out_of_time() -> bool:
        if stop_event is not None and stop_event.is_set():
            return True
        return time.monotonic() >= deadline

    def emit(stage: str, persist: bool = False) -> None:
        if progress is not None:
            progress(list(entries), stage, partial)

    def scan_tree(root_path: str) -> None:
        nonlocal partial, last_progress
        stack = [root_path]
        visited_dirs = 0
        while stack:
            if partial or out_of_time():
                partial = True
                return
            cur = stack.pop()
            visited_dirs += 1
            try:
                with os.scandir(cur) as it:
                    dirs: list[str] = []
                    files: list[tuple[str, str]] = []
                    for de in it:
                        if visited_dirs % 64 == 0 and out_of_time():
                            partial = True
                            return
                        try:
                            nm = de.name
                            if not nm or nm.startswith("."):
                                continue
                            if de.is_dir(follow_symlinks=False):
                                if _is_reparse(de):
                                    continue
                                if nm.casefold() in SKIP_DIRS:
                                    continue
                                full = de.path
                                if norm_key(full) in scanned_roots:
                                    continue
                                dirs.append(full)
                            elif de.is_file(follow_symlinks=False):
                                if nm.casefold() in _SKIP_FILES:
                                    continue
                                files.append((nm, de.path))
                        except OSError:
                            continue
            except OSError:
                continue

            for nm, full in files:
                if not add(nm, full, "file", current_source):
                    if partial:
                        return
            for full in dirs:
                if not add(os.path.basename(full), full, "folder", current_source):
                    if partial:
                        return
            stack.extend(dirs)

            if include_drives and time.monotonic() - last_progress >= 1.2:
                last_progress = time.monotonic()
                emit("drives", persist=False)

    current_source = "user"

    # 1) Apps (Start Menu shortcuts + Get-StartApps).
    if include_apps:
        for name, path, kind, source in _app_entries():
            add(name, path, kind, source)
        emit("apps", persist=True)
        if partial:
            return entries, partial

    # 2) Known user shell folders (Desktop, Documents, Downloads, ...).
    if include_shell:
        current_source = "user"
        for folder_name, root in _shell_roots():
            root_str = str(root)
            scanned_roots.add(norm_key(root_str))
            add(folder_name, root_str, "folder", "user")
            scan_tree(root_str)
            if partial:
                break
        emit("user", persist=True)
        if partial:
            return entries, partial

    # 3) Extra roots explicitly requested (tests, or future custom folders).
    if roots is not None:
        current_source = "user"
        for raw_root in roots:
            root = Path(raw_root)
            root_str = str(root)
            if root.is_file():
                add(root.name, root_str, "file", "user")
                continue
            if not root.is_dir():
                continue
            scanned_roots.add(norm_key(root_str))
            add(root.name, root_str, "folder", "user")
            scan_tree(root_str)
            if partial:
                break
        emit("user", persist=True)
        if partial:
            return entries, partial

    # 4) All fixed drives, skipping already-scanned shell folders + noise dirs.
    if include_drives:
        current_source = "drive"
        last_progress = time.monotonic()
        for root in fixed_drive_roots():
            if norm_key(root) in scanned_roots:
                continue
            # Don't re-enter scanned roots if the drive root itself is one.
            add(f"{root[:2]} drive", root, "folder", "drive")
            scan_tree(root)
            if partial:
                break
        emit("drives", persist=False)

    return entries, partial


# --------------------------------------------------------------- global API

INDEX = SystemIndex()
_refresh_lock = threading.Lock()
_refresh_thread: threading.Thread | None = None
_stop_event = threading.Event()


def get_index() -> SystemIndex:
    return INDEX


def refresh_async(force: bool = False) -> None:
    """Load the cache and refresh it in the background when stale."""
    global _refresh_thread
    with _refresh_lock:
        if _refresh_thread is not None and _refresh_thread.is_alive():
            return
        t = threading.Thread(target=_refresh_worker, args=(bool(force),),
                             name="vela-indexer", daemon=True)
        _refresh_thread = t
        t.start()


def _refresh_worker(force: bool) -> None:
    started = time.monotonic()
    try:
        INDEX.ensure_loaded()
        if not force and INDEX.is_fresh():
            log.debug("system index fresh (%d entries)", INDEX.entry_count)
            return
        log.info("refreshing system index (cached %d entries)", INDEX.entry_count)

        def progress(snapshot: list[Entry], stage: str, partial: bool) -> None:
            if stage in ("apps", "user"):
                # Partial cache has built=0 so the next launch resumes scanning.
                INDEX.publish(snapshot, built=0.0, truncated=partial, persist=True)
            else:
                # Mid-scan progress is for live queries only; don't write it.
                rows = list(snapshot)
                with INDEX._lock:  # noqa: SLF001 - same module's helper
                    INDEX._entries = rows
                    INDEX._loaded = True

        entries, partial = build_index(progress=progress, stop_event=_stop_event)
        if _stop_event.is_set():
            return
        INDEX.publish(entries, built=time.time(), truncated=partial, persist=True)
        log.info("system index ready: %d entries in %.1fs%s", len(entries),
                 time.monotonic() - started, " (partial cap/time)" if partial else "")
        _ = started
    except Exception:  # noqa: BLE001
        log.exception("system index refresh failed")


def search(query: str, limit: int = 8, kinds: Iterable[str] | None = None) -> list[Entry]:
    return INDEX.search(query, limit=limit, kinds=kinds)


def resolve_target(query: str, min_score: float = RESOLVE_MIN_SCORE) -> Entry | None:
    return INDEX.resolve(query, min_score=min_score)


def stop_background(timeout: float = 1.0) -> None:
    """Ask a running refresh to stop (used by tests/shutdown)."""
    global _refresh_thread
    _stop_event.set()
    t = _refresh_thread
    if t is not None and t.is_alive():
        t.join(timeout)
    with _refresh_lock:
        _refresh_thread = None
    _stop_event.clear()
