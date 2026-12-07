"""Bounded self-healing contract for agent-generated analysis code."""

from __future__ import annotations

from dataclasses import dataclass

from .llm_client import LLMClient


@dataclass(frozen=True)
class HealingResult:
    ok: bool
    code: str
    attempts: int
    reason: str


def heal(
    code: str,
    error: str,
    client: LLMClient | None = None,
    max_rounds: int = 3,
) -> HealingResult:
    """Return a bounded repair plan; Phase 3 wires the model transport."""
    if max_rounds < 1:
        raise ValueError("max_rounds must be >= 1")
    if client is None:
        return HealingResult(
            ok=False,
            code=code,
            attempts=0,
            reason=f"no model available; original error retained: {error[:200]}",
        )
    raise NotImplementedError("model-driven repair is implemented in Phase 3")
