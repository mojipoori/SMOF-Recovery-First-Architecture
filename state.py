"""Typed, persistent state for the SMOF recovery-first orchestrator."""
from __future__ import annotations

from typing import Any, Literal, TypedDict


FailureCategory = Literal[
    "requesty_exhausted", "llm_transport", "llm_timeout", "llm_api_error",
    "llm_empty_response", "llm_invalid_output", "tool_error", "validation_error",
    "execution_error", "documentation_error", "resource_limit", "unexpected_error",
]


class FailureRecord(TypedDict, total=False):
    node: str
    agent: str
    category: FailureCategory | str
    message: str
    exception_type: str
    retryable: bool
    attempt: int
    fingerprint: str
    occurred_at: str
    details: dict[str, Any]


class RecoveryDecision(TypedDict, total=False):
    action: str
    target_node: str
    reason: str
    strategy: str
    selected_by: str


class AgentState(TypedDict, total=False):
    # Immutable problem input and evolving interpretation.
    user_problem: str
    analysis: dict[str, Any]
    analysis_revision_count: int
    implementation_plan: dict[str, Any]
    planner_revision_count: int

    # Documentation evidence.
    documentation_context: str
    documentation_sources: list[dict[str, Any]]
    documentation_search_status: str

    # Code and execution evidence.
    generated_code: str
    previous_generated_code: str
    execution_result: dict[str, Any]
    execution_diagnostics: dict[str, Any]

    # Independent assessment and review.
    blind_review: dict[str, Any]
    verification_report: dict[str, Any]
    verification_history: list[dict[str, Any]]
    reviewer_assessment: dict[str, Any]
    reviewer_feedback: dict[str, Any]

    # Recovery and audit history. These histories are intentionally not used
    # as stopping thresholds. They are retained for diagnosis and strategy.
    current_error: FailureRecord
    error_history: list[FailureRecord]
    node_attempts: dict[str, int]
    retry_history: list[dict[str, Any]]
    last_failure_fingerprint: str
    consecutive_failure_count: int
    recovery_cycle_count: int
    recovery_decision: RecoveryDecision
    recovery_strategy_history: list[dict[str, Any]]

    # Driver control. `next_node` is the next one-step LangGraph entry point.
    next_node: str
    last_node: str
    last_transition: dict[str, Any]
    step_count: int
    attempt_count: int
    status: str
    final_answer: str
    requesty_exhaustion: dict[str, Any]

    # Observability / run artifacts.
    run_directory: str
    model_usage: dict[str, Any]

