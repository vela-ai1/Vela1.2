"""Action descriptions and execution (mouse, keyboard, apps, windows)."""

from __future__ import annotations

import re
import time
from typing import Callable

from ..winapi import apps, input as win_input, screenshot, windows

Bounds = tuple[int, int, int, int]  # left, top, width, height in physical pixels


class ActionError(RuntimeError):
    pass


class Cancelled(Exception):
    pass


def _clip_text(text: str, limit: int = 44) -> str:
    one = " ".join(str(text).replace("\r", "").split("\n"))
    one = one.replace("\n", " ⏎ ")
    return one if len(one) <= limit else one[: limit - 1].rstrip() + "…"


def _clip(text: str, limit: int = 160) -> str:
    one = " ".join(str(text).split())
    return one if len(one) <= limit else one[: limit - 1].rstrip() + "…"


def _pretty_combo(keys: str) -> str:
    parts = [p.strip() for p in str(keys).replace(" ", "+").split("+") if p.strip()]
    pretty = []
    for p in parts:
        low = p.lower()
        pretty.append({"ctrl": "Ctrl", "control": "Ctrl", "shift": "Shift", "alt": "Alt",
                       "win": "Win", "enter": "Enter", "esc": "Esc", "tab": "Tab",
                       "space": "Space", "delete": "Delete", "del": "Delete",
                       "volumeup": "Volume +", "volumedown": "Volume −",
                       "volumemute": "Mute", "plus": "+", "minus": "−"}.get(low, p.upper() if len(p) == 1 else p.capitalize()))
    return "+".join(pretty)


def normalize_action(action: dict) -> dict:
    """Canonicalize loosely-shaped model output into Vela's action schema."""
    if not isinstance(action, dict):
        raise ActionError("Action must be a JSON object.")
    a = dict(action)
    atype = str(a.get("type", "")).strip().lower().replace(" ", "_").replace("-", "_")
    aliases = {
        "double_click": "click", "right_click": "click", "middle_click": "click",
        "left_click": "click", "keypress": "key", "hotkey": "key", "keys": "key",
        "text": "type", "typing": "type", "write": "type", "input": "type",
        "launch": "open", "start": "open", "goto": "open", "browse": "open",
        "focus": "focus_window", "switch_window": "focus_window", "window": "focus_window",
        "close": "close_app", "quit": "close_app", "exit": "close_app",
        "close_window": "close_app", "quit_app": "close_app", "terminate_app": "close_app",
        "sleep": "wait", "delay": "wait", "wheel": "scroll", "done": "finish",
        "complete": "finish", "answer": "finish", "ask_user": "ask",
    }
    if atype in ("double_click",):
        a.setdefault("count", 2)
        a.setdefault("button", "left")
    elif atype in ("right_click",):
        a.setdefault("button", "right")
    elif atype in ("middle_click",):
        a.setdefault("button", "middle")
    a["type"] = aliases.get(atype, atype)
    if a["type"] == "type":
        text = a.get("text")
        if text is None:
            text = a.get("value", a.get("content", ""))
        a["text"] = str(text or "")
    if a["type"] == "key":
        keys = a.get("keys", a.get("key", a.get("combo")))
        if isinstance(keys, (list, tuple)):
            keys = "+".join(str(k) for k in keys)
        keys = re.sub(r"\s*\+\s*", "+", str(keys or "").strip())
        if " " in keys:
            keys = keys.replace(" ", "+")
        a["keys"] = keys.strip("+")
    if a["type"] == "close_app":
        target = a.get("target", a.get("title", a.get("app", a.get("query", a.get("name", "")))))
        a["target"] = str(target or "").strip()
    if a["type"] == "scroll":
        if "amount" not in a:
            a["amount"] = a.get("dy", a.get("delta", a.get("clicks", 0)))
        a["amount"] = float(a.get("amount") or 0)
    return a


def _fmt_coord(action: dict, bounds: Bounds | None, which: str = "") -> str:
    x = action.get(f"x{which}")
    y = action.get(f"y{which}")
    if x is None or y is None:
        return ""
    try:
        nx, ny = float(x), float(y)
    except (TypeError, ValueError):
        return ""
    if bounds:
        left, top, w, h = bounds
        px = left + nx / 1000.0 * w
        py = top + ny / 1000.0 * h
        return f"{int(round(px))}, {int(round(py))}"
    return f"{int(round(nx / 1000.0 * 100))}%, {int(round(ny / 1000.0 * 100))}%"


def describe_action(action: dict, bounds: Bounds | None = None) -> tuple[str, str]:
    """Return (short title, small detail) for the activity feed."""
    a = normalize_action(action)
    t = a.get("type")
    if t == "click":
        button = str(a.get("button", "left")).lower()
        count = int(a.get("count", 1) or 1)
        if count >= 2:
            title = "Double-click"
        elif button == "right":
            title = "Right-click"
        elif button == "middle":
            title = "Middle-click"
        else:
            title = "Click"
        detail = _fmt_coord(a, bounds)
        if button != "left" and count < 2:
            detail = (detail + " · " + button) if detail else button
        return title, detail or "cursor"
    if t == "drag":
        p1 = _fmt_coord(a, bounds, "1")
        p2 = _fmt_coord(a, bounds, "2")
        return "Drag", f"{p1} → {p2}" if p1 and p2 else ""
    if t == "move":
        return "Move cursor", _fmt_coord(a, bounds)
    if t == "type":
        text = a.get("text", "")
        return "Type", f"“{_clip_text(text)}”" if text else "(nothing)"
    if t == "key":
        return "Press", _pretty_combo(a.get("keys", ""))
    if t == "scroll":
        amount = a.get("amount", 0)
        direction = "up" if amount > 0 else "down"
        return f"Scroll {direction}", f"{abs(amount):g} · {_fmt_coord(a, bounds) or 'cursor'}"
    if t == "wait":
        return "Wait", f"{int(a.get('ms', 500))} ms"
    if t == "open":
        return "Open", _clip_text(a.get("target", ""), 40)
    if t == "find":
        return "Find", _clip_text(a.get("query", ""), 40)
    if t == "focus_window":
        return "Switch to", _clip_text(a.get("title", a.get("query", "")), 40)
    if t == "close_app":
        return "Close", _clip_text(a.get("target", ""), 40)
    if t == "screenshot":
        return "Screenshot", "save to Pictures"
    if t == "finish":
        return "Done", _clip_text(a.get("summary", ""), 44)
    if t == "ask":
        return "Ask", _clip_text(a.get("question", ""), 44)
    return str(t or "Action"), ""


def _px(action: dict, bounds: Bounds, which: str = "") -> tuple[int, int] | None:
    x = action.get(f"x{which}")
    y = action.get(f"y{which}")
    if x is None or y is None:
        return None
    try:
        nx, ny = float(x), float(y)
    except (TypeError, ValueError):
        raise ActionError(f"Invalid coordinates: {x!r}, {y!r}")
    left, top, w, h = bounds
    nx = max(0.0, min(1000.0, nx))
    ny = max(0.0, min(1000.0, ny))
    return int(round(left + nx / 1000.0 * w)), int(round(top + ny / 1000.0 * h))


def _check(cancel: Callable[[], bool] | None) -> None:
    if cancel and cancel():
        raise Cancelled()


def execute_action(action: dict, bounds: Bounds, cancel: Callable[[], bool] | None = None,
                   dry_run: bool = False) -> tuple[bool, str]:
    """Run one action. Returns (ok, message). Raises Cancelled on stop."""
    _check(cancel)
    try:
        a = normalize_action(action)
    except ActionError as exc:
        return False, str(exc)
    t = a.get("type")
    title, detail = describe_action(a, bounds)
    supported = ("click", "move", "drag", "type", "key", "scroll", "wait", "open",
                 "find", "close_app", "focus_window", "screenshot", "finish", "ask")
    if t not in supported:
        return False, f"Unsupported action: {t!r}"
    # Validate before any dry-run shortcut so bad plans never look successful.
    if t == "type" and not a.get("text", ""):
        return False, "Nothing to type."
    if t == "find" and not a.get("query", ""):
        return False, "Find needs something to look for."
    if t == "close_app" and not a.get("target", ""):
        return False, "Close needs an app name."
    if t == "key":
        if not a.get("keys", ""):
            return False, "No key given."
        try:
            win_input.parse_combo(a["keys"])
        except ValueError as exc:
            return False, str(exc)
    if t == "scroll":
        try:
            if float(a.get("amount", 0) or 0) == 0:
                return False, "Scroll needs a non-zero amount."
        except (TypeError, ValueError):
            return False, "Invalid scroll amount."
    if dry_run and t not in ("wait", "finish", "screenshot", "ask"):
        return True, f"Dry run — would {title.lower()} {detail}".strip()

    try:
        if t == "click":
            pos = _px(a, bounds)
            button = str(a.get("button", "left")).lower()
            count = max(1, min(4, int(a.get("count", 1) or 1)))
            x, y = pos if pos else win_input.get_cursor_pos()
            win_input.click(x, y, button=button, count=count)
            _check(cancel)
            return True, f"{title} at {x}, {y}"

        if t == "move":
            pos = _px(a, bounds)
            if not pos:
                raise ActionError("Move needs x and y.")
            win_input.move_to(pos[0], pos[1], 0.15)
            return True, f"Moved to {pos[0]}, {pos[1]}"

        if t == "drag":
            p1, p2 = _px(a, bounds, "1"), _px(a, bounds, "2")
            if not p1 or not p2:
                raise ActionError("Drag needs x1, y1, x2, y2.")
            dur = max(0.15, min(2.5, float(a.get("duration_ms", 500)) / 1000.0))
            win_input.drag(p1[0], p1[1], p2[0], p2[1], duration=dur)
            _check(cancel)
            return True, f"Dragged {p1[0]}, {p1[1]} → {p2[0]}, {p2[1]}"

        if t == "type":
            text = a.get("text", "")
            if not text:
                raise ActionError("Nothing to type.")
            if len(text) > 4000:
                text = text[:4000]
            win_input.type_text(text, cancel=(lambda: bool(cancel and cancel())))
            _check(cancel)
            return True, f"Typed {len(text)} character{'s' if len(text) != 1 else ''}"

        if t == "key":
            keys = str(a.get("keys", "")).strip()
            repeat = max(1, min(20, int(a.get("repeat", 1) or 1)))
            win_input.press(keys, repeat=repeat)
            _check(cancel)
            return True, f"Pressed {_pretty_combo(keys)}"

        if t == "scroll":
            amount = float(a.get("amount", 0) or 0)
            if amount == 0:
                raise ActionError("Scroll needs a non-zero amount.")
            amount = max(-60.0, min(60.0, amount))
            pos = _px(a, bounds)
            if pos:
                win_input.scroll(int(round(amount)), pos[0], pos[1])
            else:
                win_input.scroll(int(round(amount)))
            return True, f"Scrolled {title.split()[-1]} {abs(amount):g}"

        if t == "wait":
            ms = max(0, min(15000, int(a.get("ms", 500) or 0)))
            if cancel:
                if cancel.wait(ms / 1000.0):
                    raise Cancelled()
            else:
                time.sleep(ms / 1000.0)
            return True, f"Waited {ms / 1000:.1f}s"

        if t == "open":
            target = str(a.get("target", "")).strip()
            if not target:
                raise ActionError("Open needs a target.")
            label = apps.open_target(target)
            return True, f"Opened {label}"

        if t == "find":
            query = str(a.get("query", "")).strip()
            if not query:
                raise ActionError("Find needs something to look for.")
            from . import indexer

            hits = indexer.search(query, limit=5)
            if not hits:
                return False, f"I couldn't find anything called “{_clip(query, 40)}”."
            if len(hits) == 1:
                hit = hits[0]
                where = "Start menu" if hit.path.casefold().startswith("shell:") else hit.path
                return True, _clip(f"Found {hit.name} — {where}", 190)
            parts: list[str] = []
            for hit in hits[:3]:
                parent = ""
                if not hit.path.casefold().startswith("shell:"):
                    import os

                    parent = os.path.dirname(hit.path)
                    home = os.path.expanduser("~")
                    if parent.casefold().startswith(home.casefold()):
                        parent = "~" + parent[len(home):]
                    if len(parent) > 32:
                        parent = "…" + parent[-31:]
                parts.append(f"{hit.name} ({parent})" if parent else hit.name)
            more = f" +{len(hits) - 3} more" if len(hits) > 3 else ""
            lead = f"Found {len(hits)}{'+' if len(hits) >= 5 else ''}"
            return True, _clip(f"{lead}: " + "; ".join(parts) + more, 190)

        if t == "close_app":
            query = str(a.get("target", "")).strip()
            if not query:
                raise ActionError("Close needs an app name.")
            closed = windows.close_windows(query)
            if not closed:
                raise ActionError(f"No open window matching “{query}”.")
            if len(closed) == 1:
                return True, f"Closed “{_clip(closed[0], 60)}”"
            return True, f"Closed {len(closed)} windows"

        if t == "focus_window":
            query = str(a.get("title", a.get("query", ""))).strip()
            if not query:
                raise ActionError("Switch needs a window title.")
            found = windows.focus_window(query)
            if not found:
                raise ActionError(f"No open window matching “{query}”.")
            return True, f"Switched to “{_clip(found, 60)}”"

        if t == "screenshot":
            path = screenshot.save_screenshot()
            return True, f"Saved to {path}"

        if t == "finish":
            return True, _clip(a.get("summary", "Done."), 300)

        if t == "ask":
            return True, str(a.get("question", ""))

    except Cancelled:
        raise
    except ActionError as exc:
        return False, str(exc)
    except apps.OpenError as exc:
        return False, str(exc)
    except Exception as exc:  # noqa: BLE001 - report anything to the model
        return False, f"{type(exc).__name__}: {exc}"

    return False, f"Unsupported action: {t!r}"
