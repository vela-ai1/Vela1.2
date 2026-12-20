"""OpenAI-compatible chat client used for vision/computer-use tasks."""

from __future__ import annotations

import threading
from typing import Any

import requests

from ..config import Config


class PlannerError(RuntimeError):
    """User-presentable error from the model endpoint."""


class PlannerCancelled(PlannerError):
    """The user pressed Stop while a model request was in flight."""


def _endpoint(base_url: str) -> str:
    base = (base_url or "").strip().rstrip("/")
    for suffix in ("/chat/completions", "/completions"):
        if base.endswith(suffix):
            base = base[: -len(suffix)]
            break
    return base


class Planner:
    def __init__(self, data: dict[str, Any]):
        self.data = data
        m = data.get("model", {})
        self.provider = str(m.get("provider", "custom"))
        self.model = str(m.get("model", "")).strip()
        self.base = _endpoint(str(m.get("base_url", "")))
        self.key = str(m.get("_api_key", "") or "")
        self._provider_info = dict(m.get("_provider_info", {}))

    @property
    def ready(self) -> bool:
        if not self.model or not self.base:
            return False
        if self._provider_info.get("needs_key", True) and not self.key:
            return False
        return True

    def _headers(self) -> dict[str, str]:
        h = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.key:
            h["Authorization"] = f"Bearer {self.key}"
        if self.provider == "openrouter":
            h["HTTP-Referer"] = "https://vela.local"
            h["X-Title"] = "Vela"
        return h

    def _friendly_http(self, status: int, detail: str) -> str:
        if status == 401:
            base = "The API key was rejected (401). Check the key in Settings."
        elif status == 403:
            base = "Access denied (403). This key may not allow this model."
        elif status == 404:
            base = f"Model or endpoint not found (404). Check the model name and base URL."
        elif status == 429:
            base = "Rate limit or quota reached (429). Try again shortly."
        elif status >= 500:
            base = f"The model provider had a server error ({status}). Try again."
        else:
            base = f"Request failed ({status})."
        return f"{base} {detail}" if detail else base

    def _post(self, payload: dict[str, Any], timeout: tuple[float, float]) -> str:
        if not self.base:
            raise PlannerError("No model endpoint is configured. Open Settings to set one up.")
        try:
            resp = requests.post(
                self.base + "/chat/completions", json=payload,
                headers=self._headers(), timeout=timeout,
            )
        except requests.exceptions.Timeout as exc:
            raise PlannerError("The model took too long to answer. Check your connection and try again.") from exc
        except requests.exceptions.ConnectionError as exc:
            raise PlannerError(f"Couldn't reach {self.base}. Check your internet connection or the base URL in Settings.") from exc
        except requests.exceptions.RequestException as exc:
            raise PlannerError(f"Network error talking to the model: {exc}") from exc

        if resp.status_code >= 400:
            detail = ""
            try:
                body = resp.json()
                err = body.get("error")
                if isinstance(err, dict):
                    detail = str(err.get("message") or "")
                elif err:
                    detail = str(err)
                elif body.get("message"):
                    detail = str(body["message"])
            except Exception:
                detail = (resp.text or "").strip()[:200]
            raise PlannerError(self._friendly_http(resp.status_code, detail[:240]))
        try:
            body = resp.json()
        except Exception as exc:
            raise PlannerError("The model endpoint returned a response that wasn't JSON.") from exc
        if isinstance(body, dict) and body.get("error"):
            err = body["error"]
            msg = err.get("message") if isinstance(err, dict) else str(err)
            raise PlannerError(f"Model error: {msg}")
        try:
            content = body["choices"][0]["message"]["content"]
        except Exception as exc:
            raise PlannerError("The model response had no message content.") from exc
        if isinstance(content, list):
            content = "".join(
                part.get("text", "") for part in content if isinstance(part, dict)
            )
        text = (content or "").strip() if isinstance(content, str) else ""
        if not text:
            raise PlannerError("The model returned an empty reply.")
        return text

    def chat(self, messages: list[dict], max_tokens: int = 1400, temperature: float = 0.1,
             timeout: tuple[float, float] = (8, 100),
             cancel: threading.Event | None = None) -> str:
        if not self.base:
            raise PlannerError("No model endpoint is configured. Open Settings to set one up.")
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "stream": False,
        }
        if cancel is None:
            return self._post(payload, timeout)
        if cancel.is_set():
            raise PlannerCancelled("Stopped.")

        # A non-streaming chat completion blocks until the model finishes, and
        # the Stop button must not wait for that.  Do the HTTP work on a daemon
        # helper and let the task thread abandon it as soon as cancel is set;
        # the late reply is ignored and the helper exits on its own timeout.
        box: dict[str, Any] = {}
        done = threading.Event()

        def _work() -> None:
            try:
                box["text"] = self._post(payload, timeout)
            except BaseException as exc:  # noqa: BLE001
                box["error"] = exc
            finally:
                done.set()

        threading.Thread(target=_work, name="vela-model-request", daemon=True).start()
        while not done.wait(0.04):
            if cancel.is_set():
                raise PlannerCancelled("Stopped.")
        if cancel.is_set():
            raise PlannerCancelled("Stopped.")
        if "error" in box:
            raise box["error"]
        return str(box.get("text", ""))

    def ping(self) -> str:
        reply = self.chat(
            [{"role": "user", "content": "Reply with the single word: OK"}],
            max_tokens=16, temperature=0.0, timeout=(6, 30),
        )
        return reply.strip()[:60]


def make_planner(cfg: Config) -> Planner:
    """Build a Planner from a Config (injects the decrypted key separately)."""
    data = cfg.snapshot()
    data["model"]["_api_key"] = cfg.api_key()
    data["model"]["_provider_info"] = {"needs_key": bool(cfg.provider().get("needs_key", True))}
    return Planner(data)
