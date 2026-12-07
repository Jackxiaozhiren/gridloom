# ADR-003: Real statistics, and a model that only proposes

- Status: Accepted
- Date: 2026-12-06

## Context

Automated analysis products lose trust when p-values, prediction intervals, or
feature attributions are fabricated or produced by a language model. The
product must also work without any API key.

## Decision

All statistical quantities come from deterministic algorithm execution:
SciPy/statsmodels tests with assumption checks and multiple-testing correction,
forward-chaining time-series validation with split-conformal intervals, and
LightGBM with TreeSHAP explanations. The language model may only propose a
validated DAG/code patch; it never reads data or returns numeric results. A
zero-LLM mode with deterministic task presets is always available.

## Consequences

- Statistical claims are reproducible and testable against synthetic ground truth.
- Model availability changes capability, never correctness.
- Test suites can assert exact mathematical invariants (error rates, coverage,
  SHAP additivity) without depending on an external API.
