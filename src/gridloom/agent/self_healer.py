"""Bounded, auditable self-healing for agent-generated SQL/Python code.

The healer never mutates caller state. It validates a candidate, captures the
real exception and traceback, asks the LLM for a JSON patch, and repeats at most
``max_rounds`` times. Failure is explicit and retains the full audit trail.
"""

from __future__ import annotations

import json
import traceback
from collections.abc import Callable
from dataclasses import dataclass

from .llm_client import LLMClient, redact

Validator = Callable[[str], None]


@dataclass(frozen=True)
class HealingAudit:
    round: int
    error: str
    traceback: str
    proposed_code: str | None
    outcome: str


@dataclass(frozen=True)
class HealingResult:
    ok: bool
    code: str
    original_code: str
    attempts: int
    reason: str
    audit: tuple[HealingAudit, ...]

    def as_dict(self) -> dict[str, object]:
        return {
            "ok": self.ok,
            "code": self.code,
            "original_code": self.original_code,
            "attempts": self.attempts,
            "reason": self.reason,
            "audit": [
                {
                    "round": item.round,
                    "error": item.error,
                    "traceback": item.traceback,
                    "proposed_code": item.proposed_code,
                    "outcome": item.outcome,
                }
                for item in self.audit
            ],
        }


def _describe(exc: BaseException, secret: str | None) -> tuple[str, str]:
    rendered = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    return redact(str(exc), secret), redact(rendered, secret)


def _extract_patch(text: str) -> str:
    candidate = text.strip()
    start, end = candidate.find("{"), candidate.rfind("}")
    if start >= 0 and end > start:
        payload = json.loads(candidate[start : end + 1])
        if isinstance(payload, dict):
            patch = payload.get("code")
            if isinstance(patch, str):
                return patch
    raise ValueError("healer patch must be a JSON object with a string 'code' field")


def heal(
    code: str,
    error: str,
    client: LLMClient | None = None,
    max_rounds: int = 3,
    *,
    validator: Validator | None = None,
    secret: str | None = None,
) -> HealingResult:
    """Repair *code* with at most *max_rounds* model-driven attempts."""
    if max_rounds < 1:
        raise ValueError("max_rounds must be >= 1")
    original = code
    audit: list[HealingAudit] = []

    if validator is None:
        return HealingResult(
            False,
            code,
            original,
            0,
            f"no validator supplied; retained original error: {redact(error, secret)[:200]}",
            tuple(audit),
        )
    try:
        validator(code)
        return HealingResult(
            True, code, original, 0, "initial code passed validation", tuple(audit)
        )
    except Exception as exc:  # noqa: BLE001 - the traceback is the repair signal
        message, stack = _describe(exc, secret)
        audit.append(HealingAudit(0, message or error, stack, None, "initial validation failed"))

    if client is None:
        return HealingResult(
            False,
            code,
            original,
            0,
            f"no model available; retained failure: {message[:200]}",
            tuple(audit),
        )

    current = code
    for round_number in range(1, max_rounds + 1):
        prompt = (
            "Repair the following analysis code. Return JSON only with a string "
            f"'code' field.\nCODE:\n{current}\nERROR:\n{message}\nTRACEBACK:\n{stack}"
        )
        try:
            proposed = _extract_patch(client.complete(prompt))
        except Exception as exc:  # noqa: BLE001 - model failures are auditable
            message, stack = _describe(exc, secret)
            audit.append(HealingAudit(round_number, message, stack, None, "invalid model patch"))
            continue
        try:
            validator(proposed)
            audit.append(
                HealingAudit(round_number, message, stack, proposed, "repaired and validated")
            )
            return HealingResult(
                True,
                proposed,
                original,
                round_number,
                f"repaired after {round_number} attempt(s)",
                tuple(audit),
            )
        except Exception as exc:  # noqa: BLE001 - keep the real stack for the next round
            message, stack = _describe(exc, secret)
            audit.append(
                HealingAudit(round_number, message, stack, proposed, "validation still failed")
            )
            current = proposed

    return HealingResult(
        False,
        current,
        original,
        max_rounds,
        f"self-healing exhausted after {max_rounds} rounds; original DAG state preserved",
        tuple(audit),
    )
