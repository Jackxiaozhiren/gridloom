"""Official-httpx LLM boundary with Ollama, BYOK and deterministic offline modes.

Security contract: API keys never appear in ``repr``, logs or exception text.
Responses are parsed defensively; a model may only return a structured DAG
document, never executable code that is run directly.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from ..config import Settings
from ..errors import LLMError


class LLMClient(Protocol):
    def complete(self, prompt: str) -> str:
        """Return raw model text for *prompt*."""
        ...


def redact(value: str, secret: str | None) -> str:
    """Replace a configured API key with a sentinel in arbitrary text."""
    if not secret:
        return value
    return value.replace(secret, "[REDACTED]")


@dataclass
class HttpLLMClient:
    provider: str
    model: str
    api_key: str | None = field(default=None, repr=False)
    base_url: str | None = None
    timeout: float = 45.0
    max_tokens: int = 900
    http_client: httpx.Client | None = field(default=None, repr=False)

    def __repr__(self) -> str:
        configured = "set" if self.api_key else "unset"
        return (
            f"HttpLLMClient(provider={self.provider!r}, model={self.model!r}, api_key={configured})"
        )

    __str__ = __repr__

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if not self.api_key:
            return headers
        if self.provider == "anthropic":
            headers["x-api-key"] = self.api_key
            headers["anthropic-version"] = "2023-06-01"
        elif self.provider == "gemini":
            headers["x-goog-api-key"] = self.api_key
        else:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def _payload(self, prompt: str) -> dict[str, Any]:
        if self.provider == "anthropic":
            return {
                "model": self.model,
                "max_tokens": self.max_tokens,
                "messages": [{"role": "user", "content": prompt}],
            }
        if self.provider == "gemini":
            return {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"maxOutputTokens": self.max_tokens, "temperature": 0},
            }
        return {
            "model": self.model,
            "messages": [
                {"role": "system", "content": "Return only a JSON DAG document."},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0,
            "max_tokens": self.max_tokens,
        }

    def _extract(self, body: Any) -> str:
        if not isinstance(body, dict):
            raise LLMError("model response is not a JSON object")
        if self.provider == "anthropic":
            content = body.get("content")
            if isinstance(content, list) and content:
                text = content[0].get("text")
                if isinstance(text, str) and text.strip():
                    return text
        elif self.provider == "gemini":
            candidates = body.get("candidates")
            if isinstance(candidates, list) and candidates:
                parts = candidates[0].get("content", {}).get("parts", [])
                if parts:
                    text = parts[0].get("text")
                    if isinstance(text, str) and text.strip():
                        return text
        else:
            choices = body.get("choices")
            if isinstance(choices, list) and choices:
                content = choices[0].get("message", {}).get("content")
                if isinstance(content, str) and content.strip():
                    return content
        raise LLMError("model response did not contain text content")

    def complete(self, prompt: str) -> str:
        from ..config import ENV_PREFIX

        settings = Settings(
            llm_provider=self.provider,
            llm_model=self.model,
            llm_api_key=self.api_key,
            llm_base_url=self.base_url,
            llm_timeout=self.timeout,
        )
        endpoint = settings.chat_endpoint
        if not endpoint:
            raise LLMError(
                f"no model endpoint configured; set {ENV_PREFIX}LLM_PROVIDER and "
                f"{ENV_PREFIX}LLM_MODEL"
            )
        client = self.http_client or httpx.Client(timeout=self.timeout)
        try:
            response = client.post(endpoint, headers=self._headers(), json=self._payload(prompt))
            if response.status_code >= 400:
                detail = redact(response.text.strip()[:300], self.api_key)
                raise LLMError(f"model HTTP {response.status_code}: {detail}")
            return self._extract(response.json())
        except LLMError:
            raise
        except httpx.TimeoutException:
            raise LLMError(
                redact(f"model request timed out after {self.timeout:g}s", self.api_key)
            ) from None
        except httpx.HTTPError as exc:
            raise LLMError(redact(f"model request failed: {exc}", self.api_key)) from None
        except ValueError as exc:
            raise LLMError(redact(f"model response was not JSON: {exc}", self.api_key)) from None


class DeterministicLLMClient:
    """Zero-LLM offline mode: rule-based DAG proposals with no network access."""

    def complete(self, prompt: str) -> str:
        match = re.search(r"Question:\s*(.+)", prompt)
        lowered = (match.group(1) if match else prompt).lower()
        nodes: list[dict[str, Any]] = []
        edges: list[dict[str, str]] = []
        rationale = "Deterministic offline plan; no model or network was used."

        if any(token in lowered for token in ("forecast", "predict", "预测", "区间")):
            nodes.append(
                {
                    "id": "forecast",
                    "op": "forecast",
                    "target": "value",
                    "season_length": 12,
                    "coverage": 0.9,
                }
            )
        elif any(token in lowered for token in ("shap", "model", "建模", "解释")):
            nodes.append({"id": "model", "op": "model", "target": "target"})
        elif any(token in lowered for token in ("hypothesis", "test", "检验", "显著")):
            nodes.append(
                {
                    "id": "hypothesis",
                    "op": "hypothesis",
                    "group_column": "group",
                    "value_column": "value",
                }
            )
        else:
            nodes.append(
                {
                    "id": "sql",
                    "op": "sql",
                    "kind": "aggregate",
                    "sql": "SELECT * FROM dataset LIMIT 200",
                }
            )
        return json.dumps({"nodes": nodes, "edges": edges, "rationale": rationale})


NullLLMClient = DeterministicLLMClient


def client_from_settings(settings: Settings) -> LLMClient:
    """Resolve the client described by GRIDLOOM_* settings."""
    if not settings.llm_ready:
        return DeterministicLLMClient()
    return HttpLLMClient(
        provider=settings.llm_provider,
        model=settings.llm_model,
        api_key=settings.llm_api_key,
        base_url=settings.llm_base_url,
        timeout=settings.llm_timeout,
        max_tokens=settings.llm_max_tokens,
    )
