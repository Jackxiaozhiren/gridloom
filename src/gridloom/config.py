"""Runtime configuration, read exclusively from ``GRIDLOOM_*`` variables.

Design notes:

* No third-party settings library: the surface is small and explicit, which
  keeps startup fast and error messages precise.
* The API key is never serialised. :meth:`Settings.public` exists for that.
* Every invalid value raises :class:`ConfigError` at load time rather than
  surfacing later as a confusing network failure.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .errors import ConfigError

ENV_PREFIX = "GRIDLOOM_"

LLM_PROVIDERS = ("none", "openai", "ollama", "anthropic", "gemini", "compatible")
DEFAULT_PORTS = {"api": 8000, "web": 5173}


def _get(env: Mapping[str, str], name: str, default: str | None = None) -> str | None:
    return env.get(ENV_PREFIX + name, default)


def _as_int(env: Mapping[str, str], name: str, default: int) -> int:
    raw = _get(env, name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw.strip())
    except ValueError as exc:
        raise ConfigError(f"{ENV_PREFIX}{name} must be an integer, got {raw!r}") from exc


def _as_float(env: Mapping[str, str], name: str, default: float) -> float:
    raw = _get(env, name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return float(raw.strip())
    except ValueError as exc:
        raise ConfigError(f"{ENV_PREFIX}{name} must be a number, got {raw!r}") from exc


def _as_bool(env: Mapping[str, str], name: str, default: bool) -> bool:
    raw = _get(env, name)
    if raw is None or raw.strip() == "":
        return default
    value = raw.strip().lower()
    if value in {"1", "true", "yes", "on"}:
        return True
    if value in {"0", "false", "no", "off"}:
        return False
    raise ConfigError(f"{ENV_PREFIX}{name} must be a boolean, got {raw!r}")


def _as_list(env: Mapping[str, str], name: str, default: tuple[str, ...]) -> tuple[str, ...]:
    raw = _get(env, name)
    if raw is None or raw.strip() == "":
        return default
    return tuple(item.strip() for item in raw.split(",") if item.strip())


@dataclass(frozen=True)
class Settings:
    """Resolved process configuration."""

    host: str = "127.0.0.1"
    port: int = DEFAULT_PORTS["api"]
    data_dir: Path = field(default_factory=lambda: Path("data"))
    max_upload_mb: int = 25
    cors_origins: tuple[str, ...] = (
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    )
    llm_provider: str = "none"
    llm_model: str = "gpt-4o-mini"
    llm_api_key: str | None = None
    llm_base_url: str | None = None
    ollama_host: str = "http://127.0.0.1:11434"
    llm_timeout: float = 45.0
    llm_max_tokens: int = 900

    # --- derived state -------------------------------------------------
    @property
    def chat_endpoint(self) -> str | None:
        """OpenAI-compatible chat-completions endpoint for the provider."""
        if self.llm_provider == "openai":
            base = (self.llm_base_url or "https://api.openai.com/v1").rstrip("/")
            return f"{base}/chat/completions"
        if self.llm_provider == "ollama":
            base = self.llm_base_url or f"{self.ollama_host.rstrip('/')}/v1"
            return f"{base.rstrip('/')}/chat/completions"
        if self.llm_provider == "anthropic":
            base = (self.llm_base_url or "https://api.anthropic.com/v1").rstrip("/")
            return f"{base}/messages"
        if self.llm_provider == "gemini":
            base = (self.llm_base_url or "https://generativelanguage.googleapis.com/v1beta").rstrip(
                "/"
            )
            return f"{base}/models/{self.llm_model}:generateContent"
        if self.llm_provider == "compatible":
            if not self.llm_base_url:
                raise ConfigError(
                    f"{ENV_PREFIX}LLM_BASE_URL is required when {ENV_PREFIX}LLM_PROVIDER=compatible"
                )
            return f"{self.llm_base_url.rstrip('/')}/chat/completions"
        return None

    @property
    def llm_ready(self) -> bool:
        if self.llm_provider == "none":
            return False
        if self.llm_provider == "ollama":
            return True
        if self.llm_provider == "none":
            return False
        return bool(self.llm_api_key)

    def public(self) -> dict[str, Any]:
        """Serialisable view that is safe to expose over HTTP."""
        return {
            "provider": self.llm_provider,
            "model": self.llm_model,
            "ready": self.llm_ready,
            "api_key_configured": bool(self.llm_api_key),
            "port": self.port,
            "max_upload_mb": self.max_upload_mb,
        }


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    """Build :class:`Settings` from the environment (or an explicit mapping)."""
    env = os.environ if env is None else env
    provider = (_get(env, "LLM_PROVIDER", "none") or "none").strip().lower()
    if provider not in LLM_PROVIDERS:
        raise ConfigError(
            f"{ENV_PREFIX}LLM_PROVIDER must be one of {', '.join(LLM_PROVIDERS)}; got {provider!r}"
        )
    data_dir = Path(_get(env, "DATA_DIR", "data") or "data").expanduser()
    port = _as_int(env, "PORT", DEFAULT_PORTS["api"])
    if not 0 < port < 65536:
        raise ConfigError(f"{ENV_PREFIX}PORT must be between 1 and 65535, got {port}")

    return Settings(
        host=_get(env, "HOST", "127.0.0.1") or "127.0.0.1",
        port=port,
        data_dir=data_dir,
        max_upload_mb=_as_int(env, "MAX_UPLOAD_MB", 25),
        cors_origins=_as_list(
            env, "CORS_ORIGINS", ("http://localhost:5173", "http://127.0.0.1:5173")
        ),
        llm_provider=provider,
        llm_model=_get(env, "LLM_MODEL", "gpt-4o-mini") or "gpt-4o-mini",
        llm_api_key=(_get(env, "API_KEY") or None),
        llm_base_url=(_get(env, "LLM_BASE_URL") or None),
        ollama_host=_get(env, "OLLAMA_HOST", "http://127.0.0.1:11434") or "http://127.0.0.1:11434",
        llm_timeout=_as_float(env, "LLM_TIMEOUT", 45.0),
        llm_max_tokens=_as_int(env, "LLM_MAX_TOKENS", 900),
    )
