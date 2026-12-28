"""Recovery-first LangGraph state machine.

Each LangGraph invocation executes exactly one Agent node and returns. A Python
orchestrator re-invokes the graph with the same State until a mathematically
accepted answer is produced or Requesty explicitly reports exhausted quota /
credits. This avoids using LangGraph's per-invocation recursion counter as a
lifetime limit on the problem-solving cycle.
"""
from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime
from typing import Any, Callable

from state import AgentState
from provider_errors import ProviderFailure, RequestyExhaustedError
from problem_analyzer import problem_analyzer
from implementation_planner import implementation_planner
from documentation_search import documentation_search
from code_generator import code_generator
from alternative_code_generator import alternative_code_generator
from execution.executor import python_executor
from independent_verifier import independent_verifier
from code_reviewer import code_reviewer
from answer_generator import answer_generator
from recovery_controller import recovery_controller, RECOVERY_TARGETS, deterministic_fallback
from decision_contract import (
    validate_acceptance_state,
    validate_verification_report,
)


AGENT_NODES: dict[str, Callable[[AgentState], dict[str, Any]]] = {
    "problem_analyzer": problem_analyzer,
    "implementation_planner": implementation_planner,
    "documentation_search": documentation_search,
    "code_generator": code_generator,
    "alternative_code_generator": alternative_code_generator,
    "python_executor": python_executor,
    "independent_verifier": independent_verifier,
    "code_reviewer": code_reviewer,
    "recovery_controller": recovery_controller,
    "answer_generator": answer_generator,
}

TERMINAL_STATUSES = {"completed", "requesty_exhausted"}
AWAITING_STATUSES = {"awaiting_user"}


def _timestamp() -> str:
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def _fingerprint(node: str, message: str) -> str:
    normalized = " ".join(str(message).casefold().split())
    return hashlib.sha256(f"{node}|{normalized[:5000]}".encode("utf-8")).hexdigest()[:24]


def _classify_exception(error: BaseException) -> str:
    if isinstance(error, RequestyExhaustedError):
        return "requesty_exhausted"
    if isinstance(error, ProviderFailure):
        return error.category
    name = type(error).__name__.casefold()
    if "timeout" in name:
        return "llm_timeout"
    if "json" in name or "valueerror" in name:
        return "validation_error"
    if "connection" in name or "urlerror" in name or "http" in name:
        return "llm_transport"
    if "execution" in name or "subprocess" in name:
        return "execution_error"
    return "unexpected_error"


def record_failure(state: AgentState, node: str, error: BaseException) -> dict[str, Any]:
    message = f"{type(error).__name__}: {error}"
    category = _classify_exception(error)
    fingerprint = _fingerprint(node, message)
    prior = list(state.get("error_history", []))
    record = {
        "node": node,
        "agent": node,
        "category": category,
        "message": message,
        "exception_type": type(error).__name__,
        "retryable": (
            bool(error.retryable)
            if isinstance(error, ProviderFailure)
            else not isinstance(error, RequestyExhaustedError)
        ),
        "attempt": int((state.get("node_attempts", {}) or {}).get(node, 0)) + 1,
        "fingerprint": fingerprint,
        "occurred_at": _timestamp(),
        "details": {
            "http_status": getattr(error, "http_status", None),
            "provider_exhausted": bool(getattr(error, "provider_exhausted", False)),
        },
    }
    prior.append(record)
    previous_fingerprint = state.get("last_failure_fingerprint", "")
    same_count = int(state.get("consecutive_failure_count", 0) or 0) + 1 if fingerprint == previous_fingerprint else 1
    attempts = dict(state.get("node_attempts", {}) or {})
    attempts[node] = int(attempts.get(node, 0) or 0) + 1
    return {
        "current_error": record,
        "error_history": prior,
        "last_failure_fingerprint": fingerprint,
        "consecutive_failure_count": same_count,
        "node_attempts": attempts,
        "failed_node": node,
        "last_node": node,
        "status": "requesty_exhausted" if isinstance(error, RequestyExhaustedError) else "running",
        "next_node": "__terminal__" if isinstance(error, RequestyExhaustedError) else "recovery_controller",
        "requesty_exhaustion": (
            {
                "confirmed": True,
                "message": message,
                "http_status": getattr(error, "http_status", None),
                "occurred_at": _timestamp(),
            }
            if isinstance(error, RequestyExhaustedError)
            else state.get("requesty_exhaustion", {})
        ),
    }


def _review_route(state: AgentState) -> tuple[str, str]:
    feedback = state.get("reviewer_feedback", {})
    if not isinstance(feedback, dict):
        feedback = {}
    verification = state.get("verification_report", {})
    valid_report, report_error = validate_verification_report(verification)
    decision = str(feedback.get("decision", "INCONCLUSIVE")).upper()

    if not valid_report:
        return "recovery_controller", "Verifier report missing or invalid; delegate recovery instead of looping directly: " + report_error

    if decision == "ACCEPT":
        accepted, reason = validate_acceptance_state(state)
        if accepted:
            return "answer_generator", "Reviewer acceptance and deterministic acceptance contract both passed."
        if verification.get("verification_status") == "FAILED":
            return "alternative_code_generator", "Acceptance vetoed by failed independent comparison: " + reason
        return "recovery_controller", "Acceptance contract rejected the review: " + reason

    if verification.get("verification_status") == "FAILED":
        if feedback.get("reanalyze"):
            return "problem_analyzer", "Independent mismatch plus reviewer reanalysis recommendation."
        if feedback.get("replan"):
            return "implementation_planner", "Independent mismatch plus reviewer replan recommendation."
        return "code_generator", "Independent mismatch requires a corrected implementation."

    if feedback.get("reanalyze"):
        return "problem_analyzer", "Reviewer requested independent problem reassessment."
    if feedback.get("replan"):
        return "implementation_planner", "Reviewer requested implementation replanning."
    if feedback.get("search_documentation"):
        return "documentation_search", "Reviewer requested targeted documentation research."

    # STOP and INCONCLUSIVE are not workflow stop commands. They hand control
    # to the Recovery Strategist for a fresh route or a different solver.
    if decision in {"STOP", "INCONCLUSIVE"}:
        return "recovery_controller", f"Reviewer returned {decision}; workflow continues through recovery."
    if decision == "REVISE":
        same_count = int(state.get("consecutive_failure_count", 0) or 0)
        if same_count >= 2:
            return "alternative_code_generator", "Repeated revision failure; use a different implementation agent."
        return "code_generator", "Reviewer requested a local code correction."
    return "recovery_controller", "Reviewer decision was missing or unsupported; recover rather than terminate."


def _transition_after_success(node: str, merged: dict[str, Any]) -> dict[str, Any]:
    updates: dict[str, Any] = {"status": "running", "last_node": node}

    if node == "problem_analyzer":
        analysis = merged.get("analysis", {})
        if not isinstance(analysis, dict) or analysis.get("analysis_status") != "success":
            updates.update({"failed_node": node, "next_node": "recovery_controller"})
            return updates
        if analysis.get("needs_clarification"):
            updates.update({"status": "awaiting_user", "next_node": "problem_analyzer"})
            return updates
        updates["next_node"] = "implementation_planner"

    elif node == "implementation_planner":
        plan = merged.get("implementation_plan", {})
        if isinstance(plan, dict) and plan.get("needs_clarification"):
            updates.update({"status": "awaiting_user", "next_node": "implementation_planner"})
            return updates
        if not isinstance(plan, dict) or plan.get("planning_status") != "success":
            updates.update({"failed_node": node, "next_node": "recovery_controller"})
            return updates
        selected = plan.get("selected_libraries", [])
        questions = plan.get("documentation_questions", [])
        updates["next_node"] = "documentation_search" if selected and questions else "code_generator"

    elif node == "documentation_search":
        # Documentation is a supporting service; its outage is evidence, not a
        # mathematical failure. Code generation proceeds with the status note.
        updates["next_node"] = "code_generator"

    elif node in {"code_generator", "alternative_code_generator"}:
        if not str(merged.get("generated_code", "")).strip():
            updates.update({"failed_node": node, "next_node": "recovery_controller"})
        else:
            updates["next_node"] = "python_executor"

    elif node == "python_executor":
        updates["next_node"] = "independent_verifier"

    elif node == "independent_verifier":
        report = merged.get("verification_report", {})
        try:
            from run_artifacts import record_verification
            record_verification(report, merged.get("attempt_count"))
        except Exception:
            pass
        updates["next_node"] = "code_reviewer"

    elif node == "code_reviewer":
        target, reason = _review_route(merged)
        updates["next_node"] = target
        updates["routing_decision"] = {
            "target": target,
            "reason": reason,
            "reviewer_decision": (merged.get("reviewer_feedback") or {}).get("decision", "INCONCLUSIVE"),
            "verification_status": (merged.get("verification_report") or {}).get("verification_status", "MISSING"),
            "attempt_count": merged.get("attempt_count", 0),
            "consecutive_failure_count": merged.get("consecutive_failure_count", 0),
            "route_authority": "acceptance_contract_plus_reviewer_recommendations_plus_recovery_policy",
        }
        if target == "recovery_controller":
            updates["failed_node"] = node

    elif node == "recovery_controller":
        decision = merged.get("recovery_decision", {})
        target = decision.get("target_node") if isinstance(decision, dict) else None
        if target not in RECOVERY_TARGETS:
            target, reason = deterministic_fallback(merged)
            updates["recovery_decision"] = {"action": "continue", "target_node": target, "reason": reason, "selected_by": "python_fallback"}
        updates["next_node"] = target
        updates["status"] = "running"

    elif node == "answer_generator":
        answer = str(merged.get("final_answer", "")).strip()
        if merged.get("status") == "completed" and answer:
            updates.update({"status": "completed", "next_node": "__terminal__"})
        else:
            updates.update({"status": "running", "failed_node": node, "next_node": "recovery_controller"})

    return updates


def _run_agent_node(node: str, state: AgentState) -> dict[str, Any]:
    print(f"\n{'=' * 20} SMOF NODE: {node} {'=' * 20}")
    attempts = dict(state.get("node_attempts", {}) or {})
    attempts[node] = int(attempts.get(node, 0) or 0) + 1
    try:
        function = AGENT_NODES[node]
        updates = function(state)
        if updates is None:
            updates = {}
        if not isinstance(updates, dict):
            raise TypeError(f"Agent {node} returned {type(updates).__name__}, expected dict.")
        if node in {"code_generator", "alternative_code_generator"}:
            if int(updates.get("attempt_count", state.get("attempt_count", 0)) or 0) <= int(state.get("attempt_count", 0) or 0):
                updates["attempt_count"] = int(state.get("attempt_count", 0) or 0) + 1
        merged = dict(state)
        merged.update(updates)
        transitions = _transition_after_success(node, merged)
        merged.update(transitions)
        merged.update({
            "node_attempts": attempts,
            "last_node": node,
            "step_count": int(state.get("step_count", 0) or 0) + 1,
        })
        # A successful stage clears only the transient exception, not audit history.
        if node != "recovery_controller" and transitions.get("next_node") != "recovery_controller":
            merged["current_error"] = {}
        return merged
    except RequestyExhaustedError as error:
        updates = record_failure(state, node, error)
        attempts[node] = int(attempts.get(node, 0) or 0) + 1
        updates.update({"node_attempts": attempts, "step_count": int(state.get("step_count", 0) or 0) + 1})
        print("\n[SMOF] Requesty resource exhaustion explicitly confirmed. Workflow is complete.")
        return updates
    except Exception as error:
        updates = record_failure(state, node, error)
        updates.update({"node_attempts": attempts, "step_count": int(state.get("step_count", 0) or 0) + 1})
        if node == "recovery_controller":
            target, reason = deterministic_fallback({**dict(state), **updates})
            updates.update({
                "next_node": target,
                "status": "running",
                "recovery_decision": {
                    "action": "continue",
                    "target_node": target,
                    "reason": f"Recovery evaluator failed; {reason}",
                    "selected_by": "python_fallback",
                },
            })
        print(f"[SMOF] Node failure recorded; recovery continues: {type(error).__name__}: {error}")
        return updates


def _entry_route(state: AgentState) -> str:
    target = str(state.get("next_node") or "problem_analyzer")
    if target in AGENT_NODES:
        return target
    if target == "__terminal__" or state.get("status") in TERMINAL_STATUSES:
        # This route is never supposed to be invoked for terminal state; keep
        # a safe return node so a caller can inspect the completed state.
        return "recovery_controller"
    print(f"[SMOF] Unknown next_node {target!r}; routing to Recovery Strategist.")
    return "recovery_controller"


def build_workflow():
    """Compile a one-agent-per-invocation LangGraph.

    The graph itself has no cycle and therefore never consumes a lifetime
    recursion budget. The long-running cycle is controlled by run_until_terminal.
    """
    from langgraph.graph import StateGraph, START, END

    builder = StateGraph(AgentState)
    for node in AGENT_NODES:
        builder.add_node(node, lambda state, _node=node: _run_agent_node(_node, state))
        builder.add_edge(node, END)
    builder.add_conditional_edges(
        START,
        _entry_route,
        {name: name for name in AGENT_NODES},
    )
    return builder.compile()


def run_until_terminal(
    graph: Any,
    initial_state: AgentState,
    *,
    on_state: Callable[[AgentState], None] | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> AgentState:
    """Keep invoking one-step LangGraph runs until success or confirmed quota exhaustion.

    There is deliberately no maximum iteration count, retry count, planner
    revision count, analyzer revision count, or repeated-failure threshold.
    Backoff limits the delay between failed calls, not the number of attempts.
    """
    state: AgentState = dict(initial_state)
    backoff_seconds = 1.0

    while state.get("status", "running") not in TERMINAL_STATUSES | AWAITING_STATUSES:
        if state.get("next_node") == "__terminal__":
            break
        try:
            result = graph.invoke(state, config={"recursion_limit": 8})
            if isinstance(result, dict):
                state = result
            else:
                raise TypeError("LangGraph returned a non-dictionary state.")
            if on_state is not None:
                try:
                    on_state(state)
                except Exception as callback_error:
                    print(f"[SMOF] State callback failed (ignored): {callback_error}")
            current_error = state.get("current_error", {})
            error_category = str(current_error.get("category", "")) if isinstance(current_error, dict) else ""
            if error_category.startswith(("llm_", "provider_")) or error_category in {
                "rate_limited", "requesty_transport", "model_server_error",
            }:
                sleep_fn(backoff_seconds)
                backoff_seconds = min(backoff_seconds * 1.7, 45.0)
            else:
                backoff_seconds = 1.0
        except RequestyExhaustedError as error:
            state.update(record_failure(state, "orchestrator", error))
            break
        except KeyboardInterrupt:
            state["status"] = "interrupted"
            state["last_transition"] = {"reason": "User interrupted the active problem."}
            raise
        except Exception as error:
            state.update(record_failure(state, "langgraph_orchestrator", error))
            if on_state is not None:
                try:
                    on_state(state)
                except Exception:
                    pass
            sleep_fn(backoff_seconds)
            backoff_seconds = min(backoff_seconds * 1.7, 45.0)

    return state


# Backward-compatible pure routing helpers for diagnostics and older tests.
def route_after_analysis(state: AgentState) -> str:
    analysis = state.get("analysis", {})
    if not isinstance(analysis, dict) or analysis.get("analysis_status") != "success":
        return "recovery_controller"
    if analysis.get("needs_clarification"):
        return "problem_analyzer"
    return "implementation_planner"


def route_after_planning(state: AgentState) -> str:
    plan = state.get("implementation_plan", {})
    if not isinstance(plan, dict) or plan.get("planning_status") != "success":
        return "recovery_controller"
    if plan.get("needs_clarification"):
        return "implementation_planner"
    return "documentation_search" if plan.get("selected_libraries") and plan.get("documentation_questions") else "code_generator"


def route_after_review(state: AgentState) -> str:
    return _review_route(state)[0]


def review_router(state: AgentState) -> dict[str, Any]:
    target, reason = _review_route(state)
    return {"routing_decision": {"target": target, "reason": reason}, "next_node": target}
