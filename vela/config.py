"""Configuration: JSON in %APPDATA%\\Vela, secrets sealed with DPAPI."""

from __future__ import annotations

import copy
import json
import os
import shutil
import tempfile
from typing import Any

from . import secrets
from .api.providers import PROVIDERS
from .paths import config_path

_ORIGINAL_CONFIG_PATH = config_path


def _adopt_legacy_config() -> None:
    """Copy a source-build config into the packaged app's app-data once."""
    if config_path is not _ORIGINAL_CONFIG_PATH:
        return
    target = config_path()
    if target.exists():
        return
    try:
        from . import paths

        legacy = paths.legacy_store_config()
        if legacy is not None:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(legacy, target)
    except Exception:
        pass

SCHEMA_VERSION = 2

DEFAULTS: dict[str, Any] = {
    "schema": SCHEMA_VERSION,
    "model": {
        "provider": "openai",
        "model": PROVIDERS["openai"]["model"],
        "base_url": PROVIDERS["openai"]["base"],
        "api_keys": {},
        "max_steps": 12,
        "grid": True,
    },
    "safety": {
        "ask_risky": True,
        "confirm_all": False,
        "dry_run": False,
    },
    "voice": {
        "enabled": True,
        "engine": "local",
        "local_model": "base.en",
        "api_key_enc": "",
        "speak": True,
        "language": "",
    },
    "ui": {
        "hotkey": "Ctrl+Space",
        "auto_collapse_sec": 10,
    },
    "system": {
        "start_with_windows": False,
    },
    "diagnostics": {
        "verbose_log": False,
    },
    "onboarding_done": False,
}


def _deep_merge(base: dict, patch: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (patch or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


class Config:
    def __init__(self, data: dict[str, Any] | None = None):
        legacy = data is not None and int((data or {}).get("schema", 0) or 0) < SCHEMA_VERSION
        self.data = _deep_merge(DEFAULTS, data or {})
        self._migrated = self._migrate_keys()
        if legacy:
            # Voice used to be an opt-in extra with its own downloads.  It now
            # ships bundled and offline, so turn it on once for existing users.
            voice = self.data.setdefault("voice", {})
            if voice.get("enabled") is False:
                voice["enabled"] = True
            if voice.get("speak") is False:
                voice["speak"] = True
            if not voice.get("engine"):
                voice["engine"] = "local"
            if not voice.get("local_model"):
                voice["local_model"] = "base.en"
            self.data["schema"] = SCHEMA_VERSION
            self._migrated = True

    def _migrate_keys(self) -> bool:
        """Move the old single-provider key into the per-provider map.

        Returns True when the in-memory config changed and should be saved.
        """
        model = self.data.get("model")
        changed = False
        if not isinstance(model, dict):
            model = {}
            self.data["model"] = model
            changed = True
        keys = model.get("api_keys")
        if not isinstance(keys, dict):
            keys = {}
            model["api_keys"] = keys
            changed = True
        had_legacy_field = "api_key_enc" in model
        legacy = str(model.pop("api_key_enc", "") or "")
        if had_legacy_field:
            changed = True
        if not legacy:
            return changed
        provider = str(model.get("provider", "openai") or "openai")
        # Before dedicated provider presets existed, a key could be saved while
        # the user pointed "custom"/"openai" at another known provider's URL.
        # Keep the key with the endpoint it was actually used for.
        base = str(model.get("base_url", "") or "").rstrip("/")
        matched = None
        if base:
            for key, info in PROVIDERS.items():
                if base == str(info.get("base", "")).rstrip("/"):
                    matched = (key, info)
                    break
        if matched is not None:
            new_provider, info = matched
            if new_provider != provider:
                old_default = str(PROVIDERS.get(provider, {}).get("model", "") or "")
                model["provider"] = new_provider
                model["base_url"] = info["base"]
                if not model.get("model") or model.get("model") == old_default:
                    model["model"] = info["model"]
            provider = new_provider
        if provider not in keys:
            keys[provider] = legacy
        return True
    # ------------------------------------------------------------------ io
    @classmethod
    def load(cls) -> "Config":
        _adopt_legacy_config()
        try:
            with open(config_path(), "r", encoding="utf-8") as f:
                cfg = cls(json.load(f))
            if cfg._migrated:
                try:
                    cfg.save()
                except Exception:
                    pass
            return cfg
        except FileNotFoundError:
            return cls()
        except Exception:
            # Corrupt config — keep a backup and start fresh.
            try:
                config_path().replace(config_path().with_suffix(".json.bak"))
            except Exception:
                pass
            return cls()

    def save(self) -> None:
        path = config_path()
        fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self.data, f, indent=2, ensure_ascii=False)
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass

    # -------------------------------------------------------------- access
    def get(self, section: str, key: str, default: Any = None) -> Any:
        return self.data.get(section, {}).get(key, default)

    def set(self, section: str, key: str, value: Any) -> None:
        self.data.setdefault(section, {})[key] = value

    def provider_key(self) -> str:
        return str(self.get("model", "provider", "openai"))

    def provider(self) -> dict[str, Any]:
        return PROVIDERS.get(self.provider_key(), PROVIDERS["custom"])

    def stored_api_key(self, provider: str | None = None) -> str:
        """Return the saved (DPAPI-sealed) key for a provider, or ``""``."""
        provider = (provider or self.provider_key()).strip()
        keys = self.get("model", "api_keys", {}) or {}
        if not isinstance(keys, dict):
            return ""
        return secrets.unprotect(str(keys.get(provider, "") or ""))

    def api_key(self, provider: str | None = None) -> str:
        provider = (provider or self.provider_key()).strip()
        stored = self.stored_api_key(provider)
        if stored:
            return stored
        info = PROVIDERS.get(provider, PROVIDERS["custom"])
        env = info.get("env") or ""
        return os.environ.get(env, "") if env else ""

    def set_api_key(self, key: str, provider: str | None = None) -> None:
        provider = (provider or self.provider_key()).strip()
        keys = self.data.setdefault("model", {}).setdefault("api_keys", {})
        if not isinstance(keys, dict):
            keys = {}
            self.data["model"]["api_keys"] = keys
        key = (key or "").strip()
        if key:
            keys[provider] = secrets.protect(key)
        else:
            keys.pop(provider, None)

    def voice_api_key(self) -> str:
        stored = secrets.unprotect(str(self.get("voice", "api_key_enc", "")))
        if stored:
            return stored
        return os.environ.get("OPENAI_API_KEY", "")

    def set_voice_api_key(self, key: str) -> None:
        self.set("voice", "api_key_enc", secrets.protect(key.strip()))

    def is_model_ready(self) -> bool:
        if not self.get("model", "base_url") or not self.get("model", "model"):
            return False
        if self.provider().get("needs_key", True) and not self.api_key():
            return False
        return True

    def model_label(self) -> str:
        return str(self.get("model", "model", "") or "no model")

    def snapshot(self) -> dict[str, Any]:
        return copy.deepcopy(self.data)
