"""Provider-neutral LLM boundary with an explicit offline implementation."""

from __future__ import annotations

from typing import Protocol

from ..config import Settings
from ..errors import LLMError


class LLMClient(Protocol):
    """Minimal contract required by the planner in later phases."""

    def complete(self, prompt: str) -> str:
        """Return a model completion for *prompt*."""
        ...


class NullLLMClient:
    """Zero-LLM mode: deterministic, offline, and always available."""

    def complete(self, prompt: str) -> str:
        raise LLMError(
            "no language model is configured; the deterministic engine remains "
            "fully usable without one"
        )


def client_from_settings(settings: Settings) -> LLMClient:
    """Resolve a client from GRIDLOOM_* settings."""
    if not settings.llm_ready:
        return NullLLMClient()
    raise NotImplementedError("hosted and local LLM transports are implemented in Phase 3")
