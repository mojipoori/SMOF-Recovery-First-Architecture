"""Independent alternative implementation generator used during recovery."""
from __future__ import annotations

import json
from typing import Any

from qwen_runtime import generate_response
from state import AgentState


def _extract_python_code(raw_response: str) -> str:
    text = str(raw_response).strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].strip().startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    if not text:
        raise ValueError("Alternative Code Generator returned empty code.")
    return text


SYSTEM_PROMPT = """
You are an alternative mathematical Python implementation agent.
You are called after an earlier implementation has failed, stagnated, or been
rejected. Independently reconsider the method rather than patching blindly.
Use a materially different implementation when appropriate. Keep exact
symbolic results, use installed libraries only, and generate a complete
executable Python script. The script must print human-readable evidence and
exactly one RESULT_JSON:{\"result\": ...} line for the computed primary result.
Do not hardcode the answer. Do not access files, network, subprocesses, shell,
input(), eval(), or exec(). Return only Python code, without Markdown fences.
"""


def alternative_code_generator(state: AgentState) -> dict[str, Any]:
    error_history = (state.get("error_history", []) or [])[-8:]
    feedback = state.get("reviewer_feedback", {})
    execution = state.get("execution_result", {})
    payload = {
        "original_problem": state.get("user_problem", ""),
        "problem_analysis": state.get("analysis", {}),
        "implementation_plan": state.get("implementation_plan", {}),
        "previous_code": state.get("generated_code", ""),
        "execution_evidence": execution,
        "reviewer_feedback": feedback,
        "verification_report": state.get("verification_report", {}),
        "recent_error_history": error_history,
        "instruction": (
            "Produce a fresh, complete implementation. Identify what was wrong "
            "with previous attempts and avoid repeating the same failure."
        ),
    }
    raw = generate_response(
        system_prompt=SYSTEM_PROMPT,
        user_prompt=json.dumps(payload, ensure_ascii=False, indent=2, default=str),
        agent_name="Alternative Code Generator",
    )
    code = _extract_python_code(raw)
    if not code.strip():
        raise ValueError("Alternative Code Generator returned no executable code.")
    return {
        "previous_generated_code": state.get("generated_code", ""),
        "generated_code": code,
        "execution_result": {},
        "execution_diagnostics": {},
        "blind_review": {},
        "verification_report": {},
        "reviewer_assessment": {},
        "reviewer_feedback": {},
        "attempt_count": int(state.get("attempt_count", 0) or 0) + 1,
    }
