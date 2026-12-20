"""Safety gate: decides when an action needs explicit user confirmation."""

from __future__ import annotations

import re

# Actions that never need confirmation on their own.
_SAFE_TYPES = {"wait", "scroll", "move", "finish", "screenshot", "find"}

# Words in the plan / action payload that mark a consequential step.
_RISKY_PHRASES = [
    "password", "passcode", "passwd", "credit card", "card number", "cvv", "cvc",
    "bank", "payment", "pay", "purchase", "buy", "checkout", "order", "transfer",
    "wire", "subscribe", "delete", "remove", "erase", "format", "factory reset",
    "reset", "uninstall", "install", "submit", "send", "confirm", "overwrite",
    "replace", "discard", "close without saving", "don't save", "sign out",
    "log out", "shut down", "shutdown", "restart", "reboot", "sign up", "register",
    "login", "log in", "sign in", "verification code", "2fa", "one-time code",
    "otp", "ssn", "social security", "accept", "agree", "terms", "allow access",
    "run as administrator", "disable", "unblock", "firewall",
]

_RISKY_RE = re.compile(
    r"(?<![a-z0-9])(?:" + "|".join(re.escape(p) for p in _RISKY_PHRASES) + r")(?![a-z0-9])",
    re.IGNORECASE,
)

_RISKY_EXT = (".exe", ".bat", ".cmd", ".ps1", ".msi", ".reg", ".vbs", ".scr")


def assess(action: dict, title: str, detail: str, thought: str, data: dict) -> str | None:
    """Return a short reason if this action needs confirmation, else ``None``."""
    safety = data.get("safety", {})
    atype = str(action.get("type", "")).lower()
    if atype in _SAFE_TYPES:
        return None
    if safety.get("confirm_all"):
        return "Confirm every action is on."
    if not safety.get("ask_risky", True):
        return None

    blob = " ".join(
        [title or "", detail or "", thought or "", str(action.get("text", "")),
         str(action.get("target", ""))]
    )
    m = _RISKY_RE.search(blob)
    if m:
        return f"It mentions “{m.group(0).lower()}”."
    if atype == "open":
        target = str(action.get("target", "")).strip().lower()
        if target.endswith(_RISKY_EXT):
            return "It runs a program or script."
    if atype == "close_app":
        return "Closing an app can discard unsaved work."
    return None
