"""Parse model replies into the single-action JSON shape Vela expects."""

from __future__ import annotations

import json
import re
from typing import Any

_FENCE_RE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.S | re.I)


def extract_json(raw: str) -> dict:
    """Pull the first JSON object out of a model reply."""
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("Empty reply")
    s = raw.strip()
    m = _FENCE_RE.match(s)
    if m:
        s = m.group(1).strip()
    try:
        obj = json.loads(s)
    except Exception:
        decoder = json.JSONDecoder()
        obj = None
        for i, ch in enumerate(s):
            if ch in "{[":
                try:
                    cand, _end = decoder.raw_decode(s, i)
                except Exception:
                    continue
                obj = cand
                break
        if obj is None:
            raise ValueError("No JSON object found in the reply")
    if isinstance(obj, list):
        if not obj:
            raise ValueError("Empty JSON list")
        obj = obj[0]
    if not isinstance(obj, dict):
        raise ValueError("Reply was not a JSON object")
    return obj


_ACTION_ALIASES = {
    "double-click": "double_click", "double": "double_click", "dblclick": "double_click",
    "right-click": "right_click", "rightclick": "right_click",
    "middle-click": "middle_click", "middleclick": "middle_click",
    "left-click": "left_click", "leftclick": "left_click",
    "keypress": "key", "press": "key", "hotkey": "key", "keypresses": "key",
    "text": "type", "typing": "type", "write": "type", "input": "type",
    "launch": "open", "start": "open", "goto": "open", "go_to": "open", "browse": "open",
    "url": "open", "app": "open",
    "focus": "focus_window", "switch": "focus_window", "window": "focus_window",
    "switch_to": "focus_window", "focus_app": "focus_window",
    "close": "close_app", "close_window": "close_app", "quit": "close_app",
    "exit": "close_app", "closeapp": "close_app",
    "sleep": "wait", "delay": "wait", "pause": "wait", "wheel": "scroll",
    "done": "finish", "complete": "finish", "completed": "finish", "answer": "finish",
    "question": "ask", "clarify": "ask", "ask_user": "ask",
}


def _norm_action(action: Any) -> dict | None:
    if action is None:
        return None
    if isinstance(action, str):
        action = {"type": action}
    if not isinstance(action, dict):
        return None
    a = dict(action)
    atype = str(a.get("type") or a.get("action") or "").strip().lower().replace(" ", "_")
    atype = _ACTION_ALIASES.get(atype, atype)
    if not atype:
        return None
    a["type"] = atype
    if atype == "type" and "text" not in a:
        for k in ("value", "content", "input"):
            if k in a:
                a["text"] = a[k]
                break
    if atype == "key":
        keys = a.get("keys", a.get("key", a.get("combo", a.get("text"))))
        if isinstance(keys, (list, tuple)):
            keys = "+".join(str(k) for k in keys)
        a["keys"] = str(keys or "")
    if atype == "focus_window":
        for k in ("title", "query", "name", "window", "app"):
            if a.get(k):
                a.setdefault("title", a[k])
                break
    if atype == "open":
        for k in ("target", "name", "app", "url", "path", "value", "text"):
            if a.get(k):
                a.setdefault("target", a[k])
                break
    if atype == "close_app":
        for k in ("target", "name", "app", "window", "title", "value", "text"):
            if a.get(k):
                a.setdefault("target", a[k])
                break
    if atype == "finish":
        for k in ("summary", "message", "say", "text", "answer", "result"):
            if a.get(k) and not a.get("summary"):
                a["summary"] = a[k]
    return a


def normalize_reply(obj: dict) -> dict:
    """Turn model JSON into {thought, say, action, summary, done}."""
    thought = obj.get("thought") or obj.get("reasoning") or obj.get("plan") or ""
    say = obj.get("say") or obj.get("message") or obj.get("reply") or obj.get("speak") or ""
    summary = obj.get("summary") or obj.get("answer") or obj.get("result") or ""

    action = obj.get("action")
    if action is None and "types" in obj:  # unlikely plural typo
        action = obj.get("types")
    if isinstance(action, list):
        action = action[0] if action else None
    if action is None and "action" not in obj:
        # Some models put the action keys at the top level.
        if any(k in obj for k in ("type", "action_type")) and "type" in obj:
            candidate = dict(obj)
            candidate.pop("say", None)
            candidate.pop("message", None)
            candidate.pop("reply", None)
            action = candidate

    norm = _norm_action(action)
    say = str(say).strip() if isinstance(say, (str, int, float)) else ""
    thought = str(thought).strip() if isinstance(thought, (str, int, float)) else ""
    summary = str(summary).strip() if isinstance(summary, (str, int, float)) else ""

    done = bool(obj.get("done")) or (norm is not None and norm.get("type") == "finish")
    if norm is not None and norm.get("type") == "finish":
        a_summary = str(norm.get("summary") or "").strip()
        a_say = str(norm.get("say") or "").strip()
        if a_summary:
            summary = a_summary
        if a_say and not say:
            say = a_say
        if not summary:
            summary = say or "Done."
    if not say and done and summary:
        # Don't duplicate: the finish bubble already shows the summary.
        say = ""
    return {"thought": thought, "say": say, "action": norm, "summary": summary, "done": done}


def parse_reply(raw: str) -> dict:
    return normalize_reply(extract_json(raw))
