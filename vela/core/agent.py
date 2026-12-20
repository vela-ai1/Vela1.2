"""The task runner: instant commands + the vision/computer-use loop."""

from __future__ import annotations

import base64
import logging
import threading
import time

from PySide6.QtCore import QThread, Signal

from ..api import client as api_client
from ..api.prompt import SYSTEM_PROMPT
from ..api.response import parse_reply
from ..config import Config
from ..winapi import input as win_input, screenshot, windows
from . import actions, commands, safety

log = logging.getLogger("vela.agent")


def _clip(text: str, limit: int) -> str:
    one = " ".join(str(text).split())
    return one if len(one) <= limit else one[: limit - 1].rstrip() + "…"


class TaskRunner(QThread):
    """Runs one user request. Lives in a worker thread; UI talks via signals."""

    sig_say = Signal(str)
    sig_step_added = Signal(str, str)            # id, title
    sig_step_updated = Signal(str, str, str)     # id, state ("ok"/"error"), detail
    sig_confirm = Signal(str, str, str)          # id, text, reason
    sig_ask = Signal(str)                        # question
    sig_finished = Signal(bool, str)             # ok, summary/error

    def __init__(self, task: str, cfg: Config, parent=None):
        super().__init__(parent)
        self.task = task
        self.cfg = cfg
        self.data = cfg.snapshot()
        self._cancel = threading.Event()
        self._confirm_evt = threading.Event()
        self._confirm_val = False
        self._ask_evt = threading.Event()
        self._ask_val = ""
        self._counter = 0

    # ---------------------------------------------------- main-thread controls
    def cancel(self) -> None:
        self._cancel.set()
        self._confirm_evt.set()
        self._ask_evt.set()

    def answer_confirm(self, allow: bool) -> None:
        self._confirm_val = bool(allow)
        self._confirm_evt.set()

    def answer_ask(self, text: str) -> None:
        self._ask_val = text or ""
        self._ask_evt.set()

    @property
    def is_cancelled(self) -> bool:
        return self._cancel.is_set()

    # ------------------------------------------------------------------ helpers
    def _nid(self) -> str:
        self._counter += 1
        return f"s{self._counter}"

    def _wait_event(self, evt: threading.Event, timeout: float | None) -> bool:
        deadline = (time.monotonic() + timeout) if timeout is not None else None
        while not evt.is_set():
            if self._cancel.is_set():
                return False
            if deadline is None:
                wait_for = 0.08
            else:
                wait_for = deadline - time.monotonic()
                if wait_for <= 0:
                    return False
                wait_for = min(0.08, wait_for)
            evt.wait(wait_for)
        return not self._cancel.is_set()

    def _confirm(self, step_id: str, text: str, reason: str) -> bool:
        self._confirm_evt.clear()
        self._confirm_val = False
        self.sig_confirm.emit(step_id, text, reason)
        if not self._wait_event(self._confirm_evt, timeout=60.0):
            return False
        return bool(self._confirm_val)

    # ---------------------------------------------------------------------- run
    def run(self) -> None:  # noqa: D401
        try:
            self._run()
        except actions.Cancelled:
            self.sig_finished.emit(False, "Stopped.")
        except Exception as exc:  # noqa: BLE001
            log.exception("Task crashed")
            self.sig_finished.emit(False, f"Something went wrong: {exc}")

    def _run(self) -> None:
        instant = commands.parse_instant(self.task)
        if instant is not None:
            if instant.reply:
                self.sig_say.emit(instant.reply)
                self.sig_finished.emit(True, "")
                return
            self._run_instant(instant)
            return
        self._run_agent()

    # ----------------------------------------------------------- instant path
    def _run_instant(self, instant: commands.Instant) -> None:
        dry = bool(self.data["safety"].get("dry_run"))
        results: list[str] = []
        for act in instant.actions:
            if self._cancel.is_set():
                self.sig_finished.emit(False, "Stopped.")
                return
            title, detail = actions.describe_action(act)
            sid = self._nid()
            reason = safety.assess(act, title, detail, "", self.data)
            if reason:
                if not self._confirm(sid, f"{title} {detail}".strip(), reason):
                    if self._cancel.is_set():
                        self.sig_finished.emit(False, "Stopped.")
                        return
                    self.sig_step_added.emit(sid, title)
                    self.sig_step_updated.emit(sid, "error", "Declined")
                    self.sig_finished.emit(False, "Cancelled — I didn't run that.")
                    return
            self.sig_step_added.emit(sid, title)
            try:
                ok, msg = actions.execute_action(act, (0, 0, 0, 0), self._cancel.is_set, dry)
            except actions.Cancelled:
                self.sig_step_updated.emit(sid, "error", "Stopped")
                self.sig_finished.emit(False, "Stopped.")
                return
            self.sig_step_updated.emit(sid, "ok" if ok else "error", _clip(msg, 64))
            if not ok:
                self.sig_finished.emit(False, msg)
                return
            results.append(msg)
        summary = results[0] if len(results) == 1 else " · ".join(results)
        self.sig_finished.emit(True, _clip(summary, 200))

    # --------------------------------------------------------------- LLM path
    def _screen_context(self, step: int, bounds: tuple[int, int, int, int],
                        full: tuple[int, int], prev_result: str) -> str:
        left, top, w, h = bounds
        try:
            active = windows.active_window_title()
        except Exception:
            active = ""
        try:
            titles = [wi.title for wi in windows.list_windows(limit=16)]
        except Exception:
            titles = []
        cx, cy = win_input.get_cursor_pos()
        nx = int(max(0, min(1000, round((cx - left) / max(1, w) * 1000))))
        ny = int(max(0, min(1000, round((cy - top) / max(1, h) * 1000))))
        lines = [
            f"Step {step}. Screenshot: {w}x{h}px at monitor offset ({left},{top}); "
            f"full desktop {full[0]}x{full[1]}px.",
            f'Active window: "{active or "unknown"}".',
            "Open windows: " + ("; ".join(titles[:12]) if titles else "none detected") + ".",
            f"Cursor: pixel ({cx}, {cy}) = normalized ({nx}, {ny}).",
        ]
        if prev_result:
            lines.append(prev_result)
        lines.append("What is your next single action? Reply with one JSON object only.")
        return "\n".join(lines)

    @staticmethod
    def _compact_images(messages: list[dict]) -> None:
        for m in messages:
            content = m.get("content")
            if isinstance(content, list):
                for i, part in enumerate(content):
                    if isinstance(part, dict) and part.get("type") == "image_url":
                        content[i] = {"type": "text", "text": "(earlier screenshot omitted)"}

    def _finish(self, ok: bool, message: str) -> None:
        self.sig_finished.emit(ok, message)

    def _run_agent(self) -> None:
        cfg = self.cfg
        pl = api_client.make_planner(cfg)
        if not pl.ready:
            if not cfg.get("model", "base_url") or not cfg.get("model", "model"):
                hint = ("No model is configured yet. Open Settings (the gear icon) and pick a "
                        "provider, or try an instant command like “open notepad” or “take a screenshot”.")
            else:
                hint = ("I need an API key for the selected model. Open Settings (the gear icon) "
                        "to paste one — instant commands still work without a key.")
            self._finish(False, hint)
            return

        grid = bool(self.data["model"].get("grid", True))
        max_steps = int(self.data["model"].get("max_steps", 12) or 12)
        max_steps = max(1, min(40, max_steps))
        dry = bool(self.data["safety"].get("dry_run"))

        messages: list[dict] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"Task: {self.task}"},
        ]
        prev_result = ""
        last_say = ""
        parse_failures = 0

        for step in range(1, max_steps + 1):
            if self._cancel.is_set():
                self._finish(False, "Stopped.")
                return
            try:
                jpeg, bounds, full = screenshot.capture_for_model(1280, grid)
            except Exception as exc:  # noqa: BLE001
                log.exception("capture failed")
                self._finish(False, f"I couldn't capture the screen: {exc}")
                return

            self._compact_images(messages)
            if len(messages) > 20:
                messages = [messages[0], messages[1]] + messages[-14:]

            b64 = base64.b64encode(jpeg).decode("ascii")
            context = self._screen_context(step, bounds, full, prev_result)
            messages.append({
                "role": "user",
                "content": [
                    {"type": "text", "text": context},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
                ],
            })

            try:
                raw = pl.chat(messages, cancel=self._cancel)
            except api_client.PlannerCancelled:
                self._finish(False, "Stopped.")
                return
            except api_client.PlannerError as exc:
                if self._cancel.is_set():
                    self._finish(False, "Stopped.")
                    return
                self._finish(False, str(exc))
                return
            if self._cancel.is_set():
                self._finish(False, "Stopped.")
                return

            try:
                resp = parse_reply(raw)
            except ValueError:
                parse_failures += 1
                if parse_failures > 3:
                    self._finish(False, "The model kept replying in a format I couldn't read. Try again or switch models.")
                    return
                messages.append({"role": "assistant", "content": raw})
                messages.append({
                    "role": "user",
                    "content": 'Your reply was not valid JSON. Reply again with ONLY one JSON object: {"thought":"...","action":{...}}',
                })
                prev_result = ""
                continue

            act = resp["action"]
            atype = (act or {}).get("type")

            if act is None or (atype != "finish" and atype != "ask" and not atype):
                if resp["done"] or resp["summary"]:
                    if resp["say"] and resp["say"] != resp["summary"]:
                        self.sig_say.emit(resp["say"])
                    self._finish(True, resp["summary"] or resp["say"] or "Done.")
                    return
                parse_failures += 1
                if parse_failures > 3:
                    self._finish(False, "The model didn't return a usable action.")
                    return
                messages.append({"role": "assistant", "content": raw})
                messages.append({"role": "user", "content": 'You replied without an "action". Include an action object, or use {"type":"finish","summary":"..."} when done.'})
                prev_result = ""
                continue

            # ---- finish
            if atype == "finish":
                summary = (resp["summary"] or resp["say"] or "Done.").strip()
                if resp["say"] and resp["say"] != summary:
                    self.sig_say.emit(resp["say"])
                self._finish(True, _clip(summary, 300))
                return

            # ---- ask the user
            if atype == "ask":
                question = str(act.get("question") or resp["say"] or "Could you tell me more?").strip()
                self._ask_evt.clear()
                self._ask_val = ""
                self.sig_say.emit(question)
                self.sig_ask.emit(question)
                if not self._wait_event(self._ask_evt, timeout=None):
                    self._finish(False, "Stopped.")
                    return
                answer = self._ask_val.strip()
                messages.append({"role": "assistant", "content": raw})
                messages.append({"role": "user", "content": f"The user answered: {answer}"})
                prev_result = ""
                continue

            # ---- normal action
            if resp["say"] and resp["say"] != last_say:
                last_say = resp["say"]
                self.sig_say.emit(last_say)

            title, detail = actions.describe_action(act, bounds)
            sid = self._nid()
            reason = safety.assess(act, title, detail, resp["thought"], self.data)
            if reason:
                if not self._confirm(sid, f"{title} {detail}".strip(), reason):
                    if self._cancel.is_set():
                        self._finish(False, "Stopped.")
                        return
                    self.sig_step_added.emit(sid, title)
                    self.sig_step_updated.emit(sid, "error", "Declined")
                    self._finish(False, "Cancelled — I didn't run that.")
                    return

            self.sig_step_added.emit(sid, title)
            try:
                ok, msg = actions.execute_action(act, bounds, self._cancel.is_set, dry)
            except actions.Cancelled:
                self.sig_step_updated.emit(sid, "error", "Stopped")
                self._finish(False, "Stopped.")
                return
            self.sig_step_updated.emit(sid, "ok" if ok else "error", _clip(msg, 64))
            messages.append({"role": "assistant", "content": raw})
            if ok:
                prev_result = f"Result: {msg}"
            else:
                prev_result = f"The action failed: {msg}. Adjust and try a different way."
            if self._cancel.wait(0.22):
                self._finish(False, "Stopped.")
                return

        self._finish(False, f"Stopped after {max_steps} steps — ask me to continue if you want.")
