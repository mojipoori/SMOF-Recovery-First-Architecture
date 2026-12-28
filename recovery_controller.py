"""Recovery Strategist: routes failed work to the most useful available agent.

This component never terminates a run. It may recommend any recovery route in
its allow-list; Python validates the recommendation and applies a deterministic
fallback whenever the evaluator response is unavailable or malformed.
"""
from __future__ import annotations

import json
from typing import Any

from qwen_runtime import generate_response
from provider_errors import RequestyExhaustedError
from state import AgentState


RECOVERY_TARGETS = (
    "problem_analyzer",
    "implementation_planner",
    "documentation_search",
    "code_generator",
    "alternative_code_generator",
    "python_executor",
    "independent_verifier",
    "code_reviewer",
    "answer_generator",
)

RECOVERY_SYSTEM_PROMPT = """
You are the SMOF Recovery Strategist. A mathematical problem-solving workflow
has encountered a failure, an inconclusive assessment, or a rejected result.
Your task is to choose the next most useful agent, not to stop the workflow.

Choose exactly one target_node from:
problem_analyzer, implementation_planner, documentation_search,
code_generator, alternative_code_generator, python_executor,
independent_verifier, code_reviewer, answer_generator.

Rules:
- Never choose a stop, fail, or terminate action. The workflow continues unless
  the orchestration layer independently confirms Requesty resource exhaustion.
- Do not recommend answer_generator unless reviewer acceptance and the
  deterministic acceptance contract already pass.
- Execution errors normally require code_generator or alternative_code_generator.
- API/import/version errors may require documentation_search or
  implementation_planner.
- A disputed interpretation may require problem_analyzer.
- A missing/invalid verifier report requires independent_verifier.
- An invalid or inconclusive review requires code_reviewer or a fresh solution.
- Do not repeat an identical approach when the same failure has recurred; select
  a materially different route or strategy.

Return exactly one JSON object:
{"target_node":"...","reason":"...","strategy":"..."}
No Markdown fences or prose outside JSON.
"""


def _json_object(raw: str) -> dict[str, Any]:
    text = str(raw).strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].strip().startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    value = json.loads(text)
    if not isinstance(value, dict):
        raise ValueError("Recovery response must be a JSON object.")
    return value



def _stage_ready(state: AgentState, target: str) -> bool:
    """Prevent a recovery recommendation from invoking an agent without inputs."""
    analysis = state.get("analysis", {})
    plan = state.get("implementation_plan", {})
    execution = state.get("execution_result", {})
    analysis_ready = isinstance(analysis, dict) and analysis.get("analysis_status") == "success"
    plan_ready = isinstance(plan, dict) and plan.get("planning_status") == "success"
    execution_ready = isinstance(execution, dict) and bool(execution)

    if target == "problem_analyzer":
        return True
    if target == "implementation_planner":
        return analysis_ready
    if target == "documentation_search":
        return analysis_ready and plan_ready
    if target in {"code_generator", "alternative_code_generator"}:
        return analysis_ready and plan_ready
    if target == "python_executor":
        return bool(str(state.get("generated_code", "")).strip())
    if target in {"independent_verifier", "code_reviewer"}:
        return execution_ready
    if target == "answer_generator":
        from decision_contract import validate_acceptance_state
        accepted, _ = validate_acceptance_state(state)
        return accepted
    return False

def deterministic_fallback(state: AgentState) -> tuple[str, str]:
    """Progressively diversify recovery without any attempt-count ceiling."""
    failed = str(state.get("failed_node") or state.get("last_node") or "code_generator")
    error = state.get("current_error", {})
    category = str(error.get("category", "")).casefold() if isinstance(error, dict) else ""
    feedback = state.get("reviewer_feedback", {})
    feedback = feedback if isinstance(feedback, dict) else {}
    same_count = int(state.get("consecutive_failure_count", 0) or 0)
    cycle_count = int(state.get("recovery_cycle_count", 0) or 0)
    escalation_count = max(same_count, cycle_count)

    if feedback.get("reanalyze"):
        return "problem_analyzer", "Reviewer requested an independent reassessment of the problem interpretation."
    if feedback.get("replan"):
        return "implementation_planner", "Reviewer requested a different implementation plan."
    if feedback.get("search_documentation") or "api" in category or "documentation" in category:
        if _stage_ready(state, "documentation_search"):
            return "documentation_search", "API evidence is needed before changing the implementation."

    # Restore missing upstream prerequisites before asking downstream evaluators.
    analysis = state.get("analysis", {})
    plan = state.get("implementation_plan", {})
    if not isinstance(analysis, dict) or analysis.get("analysis_status") != "success":
        return "problem_analyzer", "A valid problem interpretation is required before downstream recovery."
    if not isinstance(plan, dict) or plan.get("planning_status") != "success":
        return "implementation_planner", "A valid implementation plan is required before generation and verification."

    # A missing or malformed verifier report is a workflow-contract failure.
    # Retry the verifier through the recovery hand-off; if that node itself was
    # the last failure, diversify the computed result before another check.
    try:
        from decision_contract import validate_verification_report
        verifier_valid, _ = validate_verification_report(state.get("verification_report", {}))
    except Exception:
        verifier_valid = False
    execution = state.get("execution_result", {})
    if not isinstance(execution, dict) or not execution:
        return "code_generator", "No execution evidence exists yet; generate and execute a candidate before verification."
    if not verifier_valid:
        if failed == "independent_verifier":
            return "alternative_code_generator", "Verifier report remained invalid; create a fresh candidate before another independent check."
        return "independent_verifier", "A valid independent verification report is required; retry the verifier via Recovery Strategist."

    stage_fallbacks = {
        "problem_analyzer": ("problem_analyzer", "implementation_planner", "alternative_code_generator"),
        "implementation_planner": ("implementation_planner", "documentation_search", "alternative_code_generator"),
        "independent_verifier": ("independent_verifier", "code_reviewer", "alternative_code_generator"),
        "code_reviewer": ("alternative_code_generator", "implementation_planner", "problem_analyzer"),
        "answer_generator": ("answer_generator", "code_reviewer", "alternative_code_generator"),
    }
    if failed in stage_fallbacks:
        choices = stage_fallbacks[failed]
        selected = choices[min(escalation_count, len(choices) - 1)]
        return selected, f"Recovery escalation for {failed}; retry or hand off to a different evaluator/solver."

    if failed == "documentation_search":
        return "code_generator", "Documentation search is optional; proceed with explicit uncertainty and available evidence."

    # Execution/generation/review failures use an escalation ladder. It cycles
    # indefinitely; repeated failures never trigger a terminal state.
    ladder = (
        "code_generator",
        "alternative_code_generator",
        "implementation_planner",
        "problem_analyzer",
        "documentation_search",
        "independent_verifier",
        "code_reviewer",
    )
    index = max(0, escalation_count) % len(ladder)
    selected = ladder[index]
    if selected == failed:
        selected = ladder[(index + 1) % len(ladder)]
    return selected, "Deterministic escalation selected a different recovery path after repeated failure."


def recovery_controller(state: AgentState) -> dict[str, Any]:
    """Ask a language evaluator for recovery routing; never return a terminal action."""
    compact_state = {
        "original_problem": str(state.get("user_problem", ""))[:12000],
        "failed_node": state.get("failed_node") or state.get("last_node"),
        "current_error": state.get("current_error", {}),
        "recent_errors": (state.get("error_history", []) or [])[-6:],
        "analysis": state.get("analysis", {}),
        "implementation_plan": state.get("implementation_plan", {}),
        "execution_result": {
            key: (str(value)[-5000:] if isinstance(value, str) else value)
            for key, value in (state.get("execution_result", {}) or {}).items()
            if key in {"stdout", "stderr", "exit_code", "timed_out", "output_truncated"}
        },
        "verification_report": state.get("verification_report", {}),
        "reviewer_feedback": state.get("reviewer_feedback", {}),
        "recovery_cycle_count": state.get("recovery_cycle_count", 0),
        "consecutive_failure_count": state.get("consecutive_failure_count", 0),
    }

    fallback_target, fallback_reason = deterministic_fallback(state)
    raw_response = ""
    selected_target = fallback_target
    reason = fallback_reason
    strategy = "deterministic_fallback"

    try:
        raw_response = generate_response(
            system_prompt=RECOVERY_SYSTEM_PROMPT,
            user_prompt=json.dumps(compact_state, ensure_ascii=False, indent=2, default=str),
            agent_name="Recovery Strategist",
            enable_tools=False,
        )
        parsed = _json_object(raw_response)
        proposed = parsed.get("target_node")
        if proposed not in RECOVERY_TARGETS:
            raise ValueError(f"Unsupported recovery target: {proposed!r}")
        if not _stage_ready(state, proposed):
            raise ValueError(f"Recovery target {proposed!r} is not actionable with the current State.")
        failed_node = state.get("failed_node") or state.get("last_node")
        if proposed == failed_node and int(state.get("recovery_cycle_count", 0) or 0) > 0:
            raise ValueError("Recovery Strategist repeated the failed node; use the deterministic escalation route.")
        if proposed == "answer_generator":
            from decision_contract import validate_acceptance_state
            accepted, accept_reason = validate_acceptance_state(state)
            if not accepted:
                raise ValueError("Answer generation is not permitted: " + accept_reason)
        selected_target = proposed
        reason = str(parsed.get("reason") or "Recovery Strategist selected this route.")[:2000]
        strategy = str(parsed.get("strategy") or "llm_recommended")[:1000]
    except RequestyExhaustedError:
        raise
    except Exception as error:
        reason = f"{fallback_reason} Recovery evaluator unavailable/invalid: {type(error).__name__}: {error}"

    history = list(state.get("recovery_strategy_history", []))
    history.append({
        "cycle": int(state.get("recovery_cycle_count", 0) or 0) + 1,
        "target_node": selected_target,
        "reason": reason,
        "strategy": strategy,
        "selected_by": "llm" if strategy != "deterministic_fallback" else "python_fallback",
    })

    decision = {
        "action": "continue",
        "target_node": selected_target,
        "reason": reason,
        "strategy": strategy,
        "selected_by": "llm" if strategy != "deterministic_fallback" else "python_fallback",
    }
    print(f"\n[Recovery Strategist] Next agent: {selected_target}")
    print(f"[Recovery Strategist] Reason: {reason}")
    return {
        "recovery_decision": decision,
        "recovery_strategy_history": history,
        "recovery_cycle_count": int(state.get("recovery_cycle_count", 0) or 0) + 1,
        "next_node": selected_target,
        "status": "running",
        "current_error": {},
    }
