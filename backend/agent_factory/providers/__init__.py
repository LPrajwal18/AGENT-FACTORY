"""Model vendors behind `interfaces.Provider`. One provider + model, picked in Settings, serves every agent.

The API key, and Gemini Google sign-in tokens, are read only from `.local/settings.json` (gitignored).
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from ..interfaces import Provider
from .anthropic import Anthropic
from .common import PRICES, ContextOverflow, ProviderError
from .fake import FakeProvider
from .gemini_oauth import GeminiLogin, connected as gemini_connected
from .openai_compat import OpenAICompat

__all__ = ["Anthropic", "ContextOverflow", "FakeProvider", "GeminiLogin", "OpenAICompat", "PRICES", "ProviderError",
           "make", "from_settings", "settings_path", "gemini_connected"]

# id -> (base_url, max-tokens field name, embeddings model or None)
OPENAI_COMPAT = {
    "openai": ("https://api.openai.com/v1", "max_completion_tokens", "text-embedding-3-small"),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai", "max_tokens", "gemini-embedding-001"),
    "deepseek": ("https://api.deepseek.com/v1", "max_tokens", None),
    "qwen": ("https://dashscope-intl.aliyuncs.com/compatible-mode/v1", "max_tokens", "text-embedding-v3"),
    "openrouter": ("https://openrouter.ai/api/v1", "max_tokens", None),
}


def settings_path() -> Path:
    root = Path(__file__).resolve().parents[3]
    return Path(os.environ.get("AGENT_FACTORY_LOCAL_DIR", root / ".local")) / "settings.json"


def make(provider_id: str, api_key: str, base_url: str = "") -> Provider:
    """base_url overrides an OpenAI-compatible provider's endpoint (a proxy); its embeddings are then unknown."""
    if provider_id == "anthropic":
        return Anthropic(api_key)
    if provider_id in OPENAI_COMPAT:
        url, max_field, embed_model = OPENAI_COMPAT[provider_id]
        return OpenAICompat(provider_id, base_url or url, api_key, max_tokens_field=max_field,
                            embed_model=None if base_url else embed_model)
    raise ValueError(f"unknown provider {provider_id!r}")


def from_settings() -> tuple[Provider, str]:
    """The provider and model chosen in Settings. Raises if no key or Gemini login is saved."""
    path = settings_path()
    raw = json.loads(path.read_text()) if path.exists() else {}
    model = raw.get("model", "claude-sonnet-4-5")
    if raw.get("provider") == "gemini" and gemini_connected() and not raw.get("base_url"):
        project = (raw.get("gemini_oauth") or {}).get("project_id") or ""
        return GeminiLogin(project), raw.get("model", "gemini-helium")
    if not raw.get("api_key"):
        raise LookupError("no API key or Gemini Google sign-in saved; add one in Settings")
    provider = make(raw.get("provider", "anthropic"), raw["api_key"], raw.get("base_url", ""))
    return provider, model
