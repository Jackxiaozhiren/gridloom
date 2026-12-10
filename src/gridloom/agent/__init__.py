"""Optional AI orchestration layer.

The deterministic engine never requires a model. A model may only propose a
validated DAG or a bounded code patch; it never reads data directly.
"""

from __future__ import annotations

from .llm_client import (
    DeterministicLLMClient,
    HttpLLMClient,
    LLMClient,
    NullLLMClient,
    client_from_settings,
    redact,
)
from .planner import PlanResult, plan, plan_from_json
from .self_healer import HealingAudit, HealingResult, heal

__all__ = [
    "DeterministicLLMClient",
    "HealingAudit",
    "HealingResult",
    "HttpLLMClient",
    "LLMClient",
    "NullLLMClient",
    "PlanResult",
    "client_from_settings",
    "heal",
    "plan",
    "plan_from_json",
    "redact",
]
