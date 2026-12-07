"""Optional AI orchestration layer.

The deterministic engine never requires a model. A model may only propose a
DAG; it never reads data or executes code itself.
"""

from __future__ import annotations

from .llm_client import LLMClient, NullLLMClient
from .planner import plan_from_json

__all__ = ["LLMClient", "NullLLMClient", "plan_from_json"]
