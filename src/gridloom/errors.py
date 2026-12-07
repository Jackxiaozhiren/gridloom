"""Exception hierarchy for Gridloom.

Every user-facing failure derives from :class:`GridloomError` so the CLI and the
HTTP layer can map errors to a stable code and a readable message without
leaking tracebacks.
"""

from __future__ import annotations


class GridloomError(Exception):
    """Base class for all expected Gridloom failures."""

    code = "gridloom_error"


class ConfigError(GridloomError):
    """Raised when GRIDLOOM_* environment configuration is invalid."""

    code = "config_error"


class DataError(GridloomError):
    """Raised when input data cannot be read or materialised."""

    code = "data_error"


class SpecError(GridloomError):
    """Raised when a pipeline spec is structurally invalid."""

    code = "spec_error"

    def __init__(self, message: str, step: int | None = None) -> None:
        self.step = step
        if step is not None:
            message = f"step {step + 1}: {message}"
        super().__init__(message)


class ExpressionError(SpecError):
    """Raised when an expression fails validation or evaluation."""

    code = "expression_error"


class LLMError(GridloomError):
    """Raised when the configured language model cannot be reached or trusted."""

    code = "llm_error"
