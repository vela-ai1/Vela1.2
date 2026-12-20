"""Instant commands: zero-latency, model-free parsing of common requests.

These run through the exact same safety gate and executor as model actions.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import quote_plus

from ..winapi import input as win_input

HELP_TEXT = (
    "I can control this PC for you. Instant commands: “open chrome”, “close notepad”, "
    "“type hello”, “press ctrl+s”, “scroll down”, “take a screenshot”, "
    "“search for the weather”, “volume up”, “lock”. For anything else, connect a model in Settings and just ask."
)


SUGGESTION_COMMANDS: tuple[str, ...] = (
    "open notepad",
    "open calculator",
    "open file explorer",
    "open chrome",
    "open edge",
    "open terminal",
    "open settings",
    "open downloads",
    "open c drive",
    "open task manager",
    "close notepad",
    "close file explorer",
    "close calculator",
    "search for ",
    "type ",
    "press ctrl+s",
    "press ctrl+v",
    "press ctrl+c",
    "press alt+tab",
    "take a screenshot",
    "show desktop",
    "lock",
    "volume up",
    "volume down",
    "mute",
    "play",
    "pause",
    "next track",
    "previous track",
    "scroll down",
    "scroll up",
    "click",
    "double click",
    "right click",
    "help",
)


def suggest_commands(text: str, limit: int = 4) -> list[str]:
    """Return instant-command completions for what the user is typing.

    Suggestions ending in a space are templates ("search for ", "type ") meant
    to be completed in the input rather than run directly.
    """
    raw = (text or "").strip()
    if not raw or limit <= 0:
        return []
    q = " ".join(raw.split()).casefold()
    if not q:
        return []
    # Once a free-form payload has started, command completion would only clutter.
    if re.match(r"^(?:type|write|enter)\s+\S", q):
        return []
    if re.match(r"^(?:search(?:\s+the\s+web)?(?:\s+for)?|look\s+up|google)\s+\S", q):
        return []
    q_parts = q.split()
    scored: list[tuple[int, int, str]] = []
    for cmd in SUGGESTION_COMMANDS:
        sc = cmd.casefold()
        if sc == q or sc.rstrip() == q:
            continue
        words = [w for w in sc.split(" ") if w]
        if sc.startswith(q):
            rank = 0
        elif q in sc:
            rank = 1
        elif all(any(w.startswith(part) for w in words) for part in q_parts):
            rank = 2
        else:
            continue
        scored.append((rank, len(sc), cmd))
    scored.sort(key=lambda item: (item[0], item[1], item[2]))
    return [cmd for _rank, _ln, cmd in scored[:limit]]


@dataclass
class Instant:
    actions: list[dict] = field(default_factory=list)
    reply: str | None = None  # spoken/shown answer with no actions (e.g. help)


# ------------------------------------------------------------------ shortcuts
_KEY_ACTIONS: dict[str, tuple[str, str, str]] = {
    # phrase: (title, combo, detail)
    "copy": ("Copy", "ctrl+c", "Ctrl+C"),
    "paste": ("Paste", "ctrl+v", "Ctrl+V"),
    "cut": ("Cut", "ctrl+x", "Ctrl+X"),
    "undo": ("Undo", "ctrl+z", "Ctrl+Z"),
    "redo": ("Redo", "ctrl+y", "Ctrl+Y"),
    "select all": ("Select all", "ctrl+a", "Ctrl+A"),
    "save": ("Save", "ctrl+s", "Ctrl+S"),
    "save as": ("Save as", "ctrl+shift+s", "Ctrl+Shift+S"),
    "print": ("Print", "ctrl+p", "Ctrl+P"),
    "find": ("Find", "ctrl+f", "Ctrl+F"),
    "replace": ("Replace", "ctrl+h", "Ctrl+H"),
    "refresh": ("Refresh", "f5", "F5"),
    "reload": ("Reload", "f5", "F5"),
    "new tab": ("New tab", "ctrl+t", "Ctrl+T"),
    "open new tab": ("New tab", "ctrl+t", "Ctrl+T"),
    "open a new tab": ("New tab", "ctrl+t", "Ctrl+T"),
    "close tab": ("Close tab", "ctrl+w", "Ctrl+W"),
    "reopen tab": ("Reopen tab", "ctrl+shift+t", "Ctrl+Shift+T"),
    "reopen closed tab": ("Reopen tab", "ctrl+shift+t", "Ctrl+Shift+T"),
    "next tab": ("Next tab", "ctrl+tab", "Ctrl+Tab"),
    "previous tab": ("Previous tab", "ctrl+shift+tab", "Ctrl+Shift+Tab"),
    "prev tab": ("Previous tab", "ctrl+shift+tab", "Ctrl+Shift+Tab"),
    "go back": ("Go back", "alt+left", "Alt+Left"),
    "back": ("Go back", "alt+left", "Alt+Left"),
    "go forward": ("Go forward", "alt+right", "Alt+Right"),
    "forward": ("Go forward", "alt+right", "Alt+Right"),
    "zoom in": ("Zoom in", "ctrl+plus", "Ctrl++"),
    "zoom out": ("Zoom out", "ctrl+minus", "Ctrl+-"),
    "reset zoom": ("Reset zoom", "ctrl+0", "Ctrl+0"),
    "full screen": ("Full screen", "f11", "F11"),
    "fullscreen": ("Full screen", "f11", "F11"),
    "close window": ("Close window", "alt+f4", "Alt+F4"),
    "close this window": ("Close window", "alt+f4", "Alt+F4"),
    "minimize all": ("Show desktop", "win+d", "Win+D"),
    "show desktop": ("Show desktop", "win+d", "Win+D"),
    "minimize window": ("Minimize window", "win+down", "Win+Down"),
    "minimize": ("Minimize window", "win+down", "Win+Down"),
    "maximize window": ("Maximize window", "win+up", "Win+Up"),
    "maximize": ("Maximize window", "win+up", "Win+Up"),
    "switch window": ("Switch window", "alt+tab", "Alt+Tab"),
    "next window": ("Switch window", "alt+tab", "Alt+Tab"),
    "switch to previous window": ("Switch window", "alt+shift+tab", "Alt+Shift+Tab"),
    "lock": ("Lock PC", "win+l", "Win+L"),
    "lock screen": ("Lock PC", "win+l", "Win+L"),
    "lock computer": ("Lock PC", "win+l", "Win+L"),
    "lock pc": ("Lock PC", "win+l", "Win+L"),
    "task manager": ("Task Manager", "ctrl+shift+esc", "Ctrl+Shift+Esc"),
    "open task manager": ("Task Manager", "ctrl+shift+esc", "Ctrl+Shift+Esc"),
    "run dialog": ("Run dialog", "win+r", "Win+R"),
    "show clipboard": ("Clipboard history", "win+v", "Win+V"),
    "emoji": ("Emoji panel", "win+.", "Win+."),
    "notifications": ("Notifications", "win+n", "Win+N"),
    "action center": ("Quick settings", "win+a", "Win+A"),
    "quick settings": ("Quick settings", "win+a", "Win+A"),
    "rename": ("Rename", "f2", "F2"),
    "properties": ("Properties", "alt+enter", "Alt+Enter"),
}

_SHORTCUT_KEYS = {
    "enter", "return", "esc", "escape", "tab", "space", "backspace", "delete", "del",
    "insert", "home", "end", "up", "down", "left", "right", "pageup", "pagedown",
    "pgup", "pgdn", "capslock", "printscreen", "prtsc", "pause", "menu", "apps",
    "volumeup", "volumedown", "mute", "playpause", "nexttrack", "prevtrack",
    "plus", "minus", "comma", "period", "slash", "backtick",
    *{f"f{i}" for i in range(1, 25)},
}

_SCROLL_RE = re.compile(
    r"^(?:scroll|page)\s+(up|down)(?:\s+(a bit|a little|a lot))?(?:\s+(?:by\s+)?(\d{1,3}))?$"
)
_TYPE_RE = re.compile(r"^(?:type|write|enter)\s+(.+)$", re.I | re.S)
_PRESS_RE = re.compile(r"^(?:press|hit)\s+(.+)$", re.I)
_OPEN_RE = re.compile(r"^(?:open|launch|start|run|go to)\s+(?:up\s+)?(.+)$", re.I)
_CLOSE_RE = re.compile(r"^(?:close|quit|exit)\s+(.+)$", re.I)
_SEARCH_RE = re.compile(r"^(?:search(?:\s+the\s+web)?(?:\s+for)?|look\s+up|google)\s+(.+)$", re.I)
_SCREENSHOT_RE = re.compile(
    r"^(?:take\s+)?(?:a\s+)?(?:screenshot|screen\s?shot|capture\s+(?:the\s+)?screen)$", re.I
)
_CLICK_RE = re.compile(r"^(left\s+|right\s+|middle\s+|double\s+)?click(?:\s+here)?$", re.I)
_HELP_RE = re.compile(
    r"^(?:help|what can you do(?:\s+for me)?|how do (?:i|you) use (?:this|you)|commands|what are your commands)[?!.]*$",
    re.I,
)


def _clean(text: str) -> str:
    t = text.strip()
    t = re.sub(r"^(?:please|hey|hi|ok|okay|vela|ok vela)[,\s]+", "", t, flags=re.I)
    t = t.strip().rstrip(".!?").strip()
    return t


def _split(text: str) -> list[str]:
    """Split a request into simple sequential commands."""
    coarse = re.split(r"\s+and\s+then\s+|\s+then\s+|;\s*", text, flags=re.I)
    out: list[str] = []
    for part in coarse:
        part = part.strip(" ,")
        if not part:
            continue
        if re.match(r"^(?:type|write|enter)\b", part, re.I):
            out.append(part)
            continue
        for sub in re.split(r",\s*|\s+and\s+", part, flags=re.I):
            sub = sub.strip(" ,")
            if sub:
                out.append(sub)
    return out


def _parse_one(seg: str) -> list[dict] | str | None:
    """Return list of actions, a raw reply string (help), or None if unknown."""
    low = _clean(seg).casefold().strip()
    if not low:
        return []
    if _HELP_RE.match(low):
        return HELP_TEXT

    # Typing keeps the original casing.
    m = _TYPE_RE.match(seg.strip())
    if m:
        text = m.group(1).strip()
        if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'“”":
            text = text[1:-1]
        return [{"type": "type", "text": text}] if text else None

    if _SCREENSHOT_RE.match(low):
        return [{"type": "screenshot"}]

    m = _SCROLL_RE.match(low)
    if m:
        direction, modifier, count = m.group(1), m.group(2), m.group(3)
        amount = 5
        if count:
            amount = max(1, min(60, int(count)))
        elif modifier in ("a bit", "a little"):
            amount = 2
        elif modifier == "a lot":
            amount = 15
        return [{"type": "scroll", "amount": amount if direction == "up" else -amount}]

    m = _PRESS_RE.match(low)
    if m:
        combo = m.group(1).strip()
        if combo in _SHORTCUT_KEYS or "+" in combo:
            combo = re.sub(r"\s*\+\s*", "+", combo)
            try:
                win_input.parse_combo(combo)
            except Exception:
                return None
            return [{"type": "key", "keys": combo}]

    if low in _KEY_ACTIONS:
        _title, combo, _detail = _KEY_ACTIONS[low]
        return [{"type": "key", "keys": combo}]

    m = re.match(r"^volume\s+(up|down)(?:\s+(?:by\s+)?(\d{1,2}))?$", low)
    if m:
        count = max(1, min(15, int(m.group(2) or 4)))
        return [{"type": "key", "keys": "volumeup" if m.group(1) == "up" else "volumedown",
                 "repeat": count}]
    if low in ("mute", "unmute", "mute sound", "mute volume"):
        return [{"type": "key", "keys": "volumemute"}]
    if low in ("play", "pause", "play pause", "play/pause", "play or pause"):
        return [{"type": "key", "keys": "playpause"}]
    if low in ("next track", "next song", "skip track"):
        return [{"type": "key", "keys": "nexttrack"}]
    if low in ("previous track", "previous song", "last track"):
        return [{"type": "key", "keys": "prevtrack"}]

    m = _CLICK_RE.match(low)
    if m:
        prefix = (m.group(1) or "").strip()
        if prefix == "right":
            return [{"type": "click", "button": "right"}]
        if prefix == "middle":
            return [{"type": "click", "button": "middle"}]
        if prefix == "double":
            return [{"type": "click", "button": "left", "count": 2}]
        return [{"type": "click", "button": "left", "count": 1}]

    m = _SEARCH_RE.match(seg.strip())
    if m:
        query = m.group(1).strip().strip("\"'")
        if query and len(query) <= 300:
            return [{"type": "open", "target": "https://www.google.com/search?q=" + quote_plus(query)}]

    m = _OPEN_RE.match(seg.strip())
    if m:
        target = m.group(1).strip().strip("\"'")
        if target and len(target) <= 260 and not re.match(r"^(?:it|this|that|them|me)$", target, re.I):
            return [{"type": "open", "target": target}]

    m = _CLOSE_RE.match(seg.strip())
    if m:
        target = m.group(1).strip().strip("\"'")
        if target and len(target) <= 60 and not re.match(r"^(?:it|this|that|them|me)$", target, re.I):
            return [{"type": "close_app", "target": target}]

    return None


def parse_instant(text: str) -> Instant | None:
    """Parse text into an :class:`Instant`, or ``None`` if a model is needed."""
    if not text or len(text) > 600:
        return None
    lowered = _clean(text).casefold()
    if not lowered:
        return None
    # "type ..." must never be split on the word "and".
    if re.match(r"^(?:type|write|enter)\b", text.strip(), re.I):
        segments = [text.strip()]
    else:
        segments = _split(_clean(text))
    if not segments:
        return None
    actions: list[dict] = []
    for seg in segments:
        parsed = _parse_one(seg)
        if parsed is None:
            return None
        if isinstance(parsed, str):
            if len(segments) == 1:
                return Instant(reply=parsed)
            return None
        actions.extend(parsed)
    if not actions:
        return None
    return Instant(actions=actions)
