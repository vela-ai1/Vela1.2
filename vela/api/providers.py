"""Built-in model provider presets (all OpenAI-compatible chat endpoints)."""

from __future__ import annotations

from typing import Any

PROVIDERS: dict[str, dict[str, Any]] = {
    "openai": {
        "label": "OpenAI",
        "base": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
        "needs_key": True,
        "vision": True,
        "env": "OPENAI_API_KEY",
        "models": ["gpt-4o-mini", "gpt-4o", "gpt-4.1-mini", "gpt-4.1"],
    },
    "nvidia": {
        "label": "NVIDIA (build.nvidia.com)",
        "base": "https://integrate.api.nvidia.com/v1",
        "model": "minimaxai/minimax-m3.1-flash",
        "needs_key": True,
        "vision": True,
        "env": "NVIDIA_API_KEY",
        "models": [
            "minimaxai/minimax-m3.1-flash",
            "qwen/qwen4-35b-a3b",
            "moonshotai/kimi-k3.1-pro",
            "nvidia/nemotron-3.5-super-vl-120b-a12b",
            "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning",
            "google/gemma-3-12b-it",
        ],
    },
    "openrouter": {
        "label": "OpenRouter",
        "base": "https://openrouter.ai/api/v1",
        "model": "openai/gpt-4o-mini",
        "needs_key": True,
        "vision": True,
        "env": "OPENROUTER_API_KEY",
        "models": [
            "openai/gpt-4o-mini",
            "google/gemini-2.0-flash-001",
            "anthropic/claude-3.5-haiku",
            "qwen/qwen2.5-vl-72b-instruct",
        ],
    },
    "gemini": {
        "label": "Google Gemini",
        "base": "https://generativelanguage.googleapis.com/v1beta/openai",
        "model": "gemini-2.0-flash",
        "needs_key": True,
        "vision": True,
        "env": "GEMINI_API_KEY",
        "models": ["gemini-2.0-flash", "gemini-2.5-flash", "gemini-2.5-pro"],
    },
    "ollama": {
        "label": "Ollama (local)",
        "base": "http://127.0.0.1:11434/v1",
        "model": "qwen2.5vl:7b",
        "needs_key": False,
        "vision": True,
        "env": "",
        "models": ["qwen2.5vl:7b", "qwen2.5vl:3b", "llava:7b"],
    },
    "deepseek": {
        "label": "DeepSeek",
        "base": "https://api.deepseek.com/v1",
        "model": "deepseek-chat",
        "needs_key": True,
        "vision": False,
        "env": "DEEPSEEK_API_KEY",
        "models": ["deepseek-chat"],
    },
    "custom": {
        "label": "Custom (OpenAI-compatible)",
        "base": "",
        "model": "",
        "needs_key": False,
        "vision": True,
        "env": "",
        "models": [],
    },
}
