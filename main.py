"""Interactive SMOF entry point with token-exhaustion-only automatic stopping."""
from __future__ import annotations

import json
import os
import traceback
from typing import Any
from urllib.error import URLError
from urllib.request import urlopen

from agent_logger import start_session_logging, stop_session_logging, get_log_path, log_marker
from workflow import build_workflow, run_until_terminal

MODEL_SERVER_HEALTH_URL = (
    os.environ.get("MATH_AGENT_MODEL_SERVER_URL", "http://127.0.0.1:8765").rstrip("/")
    + "/health"
)

AVAILABLE_AGENTS = (
    "Problem Analyzer",
    "Implementation Planner",
    "Context7 Documentation Research",
    "Code Generator",
    "Alternative Code Generator",
    "Python Executor",
    "Independent Verifier",
    "Code Reviewer (Blind + Contextual)",
    "Recovery Strategist",
    "Answer Generator",
)



def _safe_log_marker(message: str) -> None:
    try:
        log_marker(message)
    except Exception as error:
        print(f"[Logging] Marker write failed (ignored): {type(error).__name__}: {error}")

def _section(title: str) -> None:
    print("\n" + "=" * 88)
    print(title)
    print("=" * 88)


def _safe_json(value: Any, limit: int = 20000) -> str:
    try:
        rendered = json.dumps(value, ensure_ascii=False, indent=2, default=str)
    except Exception as error:
        rendered = f"<serialization error: {type(error).__name__}: {error}> {repr(value)}"
    return rendered if len(rendered) <= limit else rendered[:limit] + f"\n... [display truncated at {limit} chars]"


def check_model_server() -> None:
    try:
        with urlopen(MODEL_SERVER_HEALTH_URL, timeout=3) as response:
            data = json.loads(response.read().decode("utf-8"))
        print(
            "[Main] Model server:", data.get("status", "unknown"),
            "| backend:", data.get("backend", "unknown"),
            "| model:", data.get("model", "unknown"),
        )
    except (URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError) as error:
        print(
            "[Main] Model server is not currently reachable. The workflow will "
            "keep recovering/retrying rather than terminating this problem."
        )
        print(f"[Main] Health-check detail: {type(error).__name__}: {error}")


def build_initial_state(user_problem: str) -> dict[str, Any]:
    return {
        "user_problem": str(user_problem).strip(),
        "analysis": {},
        "analysis_revision_count": 0,
        "implementation_plan": {},
        "planner_revision_count": 0,
        "documentation_context": "",
        "documentation_sources": [],
        "documentation_search_status": "not_requested",
        "generated_code": "",
        "previous_generated_code": "",
        "execution_result": {},
        "execution_diagnostics": {},
        "blind_review": {},
        "verification_report": {},
        "verification_history": [],
        "reviewer_assessment": {},
        "reviewer_feedback": {},
        "current_error": {},
        "error_history": [],
        "node_attempts": {},
        "retry_history": [],
        "last_failure_fingerprint": "",
        "consecutive_failure_count": 0,
        "recovery_cycle_count": 0,
        "recovery_decision": {},
        "recovery_strategy_history": [],
        "next_node": "problem_analyzer",
        "last_node": "",
        "last_transition": {},
        "step_count": 0,
        "attempt_count": 0,
        "status": "running",
        "final_answer": "",
        "requesty_exhaustion": {},
        "model_usage": {},
    }


def _display_final_state(state: dict[str, Any]) -> None:
    sections = (
        ("PROBLEM ANALYSIS", "analysis"),
        ("IMPLEMENTATION PLAN", "implementation_plan"),
        ("CONTEXT7 DOCUMENTATION", "documentation_sources"),
        ("EXECUTION RESULT", "execution_result"),
        ("INDEPENDENT VERIFICATION", "verification_report"),
        ("BLIND REVIEW", "blind_review"),
        ("REVIEWER ASSESSMENT", "reviewer_assessment"),
        ("REVIEWER FEEDBACK", "reviewer_feedback"),
        ("CURRENT ERROR", "current_error"),
        ("ERROR HISTORY (latest entries)", "error_history"),
        ("RECOVERY STRATEGY HISTORY", "recovery_strategy_history"),
        ("ROUTING DECISION", "routing_decision"),
    )
    for title, key in sections:
        value = state.get(key)
        if value not in (None, {}, []):
            _section(title)
            if key == "error_history":
                value = value[-12:]
            elif key == "recovery_strategy_history":
                value = value[-12:]
            print(_safe_json(value))

    _section("GENERATED PYTHON CODE")
    print(state.get("generated_code", "No code was generated."))
    _section("FINAL ANSWER")
    print(state.get("final_answer", "No final answer was produced."))
    _section("WORKFLOW SUMMARY")
    print(_safe_json({
        "status": state.get("status"),
        "steps": state.get("step_count", 0),
        "code_generation_attempts": state.get("attempt_count", 0),
        "analysis_revisions": state.get("analysis_revision_count", 0),
        "planner_revisions": (state.get("implementation_plan") or {}).get("planning_revision", 0),
        "recovery_cycles": state.get("recovery_cycle_count", 0),
        "node_attempts": state.get("node_attempts", {}),
        "verification_status": (state.get("verification_report") or {}).get("verification_status"),
        "requesty_exhaustion": state.get("requesty_exhaustion", {}),
    }))


def _ask_for_clarification(state: dict[str, Any]) -> dict[str, Any]:
    analysis = state.get("analysis", {})
    plan = state.get("implementation_plan", {})
    question = None
    if isinstance(analysis, dict) and analysis.get("needs_clarification"):
        question = analysis.get("clarification_question")
        resume = "problem_analyzer"
    elif isinstance(plan, dict) and plan.get("needs_clarification"):
        question = plan.get("clarification_question")
        resume = "implementation_planner"
    else:
        question = "Please provide the missing information needed to continue."
        resume = state.get("next_node", "problem_analyzer")

    print("\n[SMOF] Clarification is required before the next agent can proceed:")
    print(question or "Please clarify the mathematical problem.")
    answer = input("Clarification (or 'exit' to cancel this problem): ").strip()
    if answer.casefold() in {"exit", "quit"}:
        state["status"] = "interrupted"
        return state

    state["user_problem"] = (
        str(state.get("user_problem", ""))
        + "\n\nUSER CLARIFICATION:\n"
        + answer
    )
    if resume == "problem_analyzer":
        state["analysis"] = {}
    else:
        state["implementation_plan"] = {}
    state["status"] = "running"
    state["next_node"] = resume
    return state


def _run_recorder(problem: str):
    try:
        from run_artifacts import RunRecorder
        return RunRecorder(problem)
    except Exception as error:
        print(f"[Run artifacts] Recording disabled for this problem: {type(error).__name__}: {error}")
        return None


def main() -> None:
    session_log = None
    try:
        try:
            session_log = start_session_logging()
        except Exception as logging_error:
            print(
                "[Logging] Session file could not be created; continuing on the console: "
                f"{type(logging_error).__name__}: {logging_error}"
            )
        _section("SYMBOLIC MATHEMATICS ORCHESTRATION FRAMEWORK — RECOVERY-FIRST")
        print("Automatic cycle stopping: confirmed Requesty quota/credit exhaustion only.")
        print("User interruption remains available with Ctrl+C.")
        print("Available agents:")
        for index, name in enumerate(AVAILABLE_AGENTS, 1):
            print(f"  {index}. {name}")
        check_model_server()

        graph = build_workflow()
        print("\n[Main] One-step LangGraph initialized. The outer orchestrator preserves State across steps.")

        problem_number = 0
        while True:
            try:
                problem = input("\nEnter a mathematical problem (or 'exit'): ").strip()
            except (EOFError, KeyboardInterrupt):
                print("\n[Main] Exiting by user request.")
                break
            if problem.casefold() in {"exit", "quit"}:
                break
            if not problem:
                continue

            problem_number += 1
            _safe_log_marker(f"PROBLEM {problem_number:03d} START")
            state = build_initial_state(problem)
            recorder = _run_recorder(problem)
            recorder_context = recorder if recorder is not None else None

            try:
                if recorder_context is not None:
                    recorder_context.__enter__()
                while state.get("status") not in {"completed", "requesty_exhausted", "interrupted"}:
                    if state.get("status") == "awaiting_user":
                        state = _ask_for_clarification(state)
                        if state.get("status") == "interrupted":
                            break
                        continue
                    state = run_until_terminal(
                        graph,
                        state,
                        on_state=(recorder.set_final_state if recorder is not None else None),
                    )
                    if recorder is not None:
                        recorder.set_final_state(state)

                _display_final_state(state)
                if state.get("status") == "requesty_exhausted":
                    print("\n[Main] Requesty reported that available credits/quota are exhausted. This problem's workflow is now stopped.")
                elif state.get("status") == "completed":
                    print("\n[Main] Problem completed successfully. Ready for the next problem.")
                else:
                    print("\n[Main] Problem was interrupted by the user.")
                if recorder is not None:
                    recorder.finish(final_state=state)
                _safe_log_marker(f"PROBLEM {problem_number:03d} END | STATUS={state.get('status')}")

            except KeyboardInterrupt:
                state["status"] = "interrupted"
                if recorder is not None:
                    recorder.finish(final_state=state)
                _safe_log_marker(f"PROBLEM {problem_number:03d} INTERRUPTED")
                print("\n[Main] Current problem interrupted. The application remains available.")
            except Exception as error:
                # Unexpected application-level issues are recorded; do not turn
                # them into a false mathematical failure or silently accept.
                print(f"\n[Main] Application-level error: {type(error).__name__}: {error}")
                traceback.print_exc()
                if recorder is not None:
                    recorder.finish(final_state=state, error=error)
                _safe_log_marker(f"PROBLEM {problem_number:03d} APP_ERROR | {type(error).__name__}")
            finally:
                if recorder is not None:
                    try:
                        recorder.close()
                    except Exception:
                        pass

    finally:
        try:
            active = get_log_path()
            stop_session_logging()
        except Exception as logging_error:
            active = None
            print(f"[Logging] Session close failed (ignored): {logging_error}")
        if active:
            print(f"[Main] Session log saved to: {active}")


if __name__ == "__main__":
    main()
