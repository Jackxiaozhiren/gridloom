"""Shared Pydantic contracts for the HTTP and WebSocket layers."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    status: str
    name: str
    version: str
    llm_ready: bool


class RunRequest(BaseModel):
    dataset: str = Field(min_length=1)
    spec: dict[str, Any]
    preview_limit: int = Field(default=100, ge=1, le=500)


class PlanRequest(BaseModel):
    dataset: str = Field(min_length=1)
    question: str = Field(min_length=3)


class ErrorEnvelope(BaseModel):
    code: str
    message: str
    step: int | None = None
