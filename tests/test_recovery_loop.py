import unittest
from unittest.mock import patch

from provider_errors import RequestyExhaustedError
from recovery_controller import deterministic_fallback
from workflow import run_until_terminal, _review_route, _run_agent_node


class FakeGraph:
    def __init__(self, total_steps=275, raise_exhausted=False):
        self.calls = 0
        self.total_steps = total_steps
        self.raise_exhausted = raise_exhausted

    def invoke(self, state, config=None):
        self.calls += 1
        if self.raise_exhausted:
            raise RequestyExhaustedError("No credits remaining", 402)
        updated = dict(state)
        if self.calls < self.total_steps:
            updated["status"] = "running"
            updated["next_node"] = "recovery_controller"
        else:
            updated["status"] = "completed"
            updated["next_node"] = "__terminal__"
            updated["final_answer"] = "done"
        return updated


class RecoveryLoopTests(unittest.TestCase):
    def test_orchestrator_runs_more_than_old_twenty_and_two_hundred_limits(self):
        graph = FakeGraph(total_steps=275)
        result = run_until_terminal(
            graph,
            {"status": "running", "next_node": "problem_analyzer"},
            sleep_fn=lambda _: None,
        )
        self.assertEqual(graph.calls, 275)
        self.assertEqual(result["status"], "completed")

    def test_only_confirmed_requesty_exhaustion_stops_driver(self):
        graph = FakeGraph(raise_exhausted=True)
        result = run_until_terminal(
            graph,
            {"status": "running", "next_node": "problem_analyzer"},
            sleep_fn=lambda _: None,
        )
        self.assertEqual(result["status"], "requesty_exhausted")
        self.assertTrue(result["requesty_exhaustion"]["confirmed"])

    def test_node_exception_becomes_recovery_state_not_terminal(self):
        state = {
            "status": "running",
            "node_attempts": {},
            "error_history": [],
            "last_failure_fingerprint": "",
            "consecutive_failure_count": 0,
            "next_node": "code_generator",
        }
        with patch("workflow.AGENT_NODES", {"code_generator": lambda _state: (_ for _ in ()).throw(ValueError("bad output"))}):
            result = _run_agent_node("code_generator", state)
        self.assertEqual(result["status"], "running")
        self.assertEqual(result["next_node"], "recovery_controller")
        self.assertEqual(result["current_error"]["category"], "validation_error")
        self.assertEqual(len(result["error_history"]), 1)

    def test_stop_and_inconclusive_reviewer_decisions_do_not_end_workflow(self):
        state = {
            "reviewer_feedback": {"decision": "STOP"},
            "verification_report": {
                "verification_status": "INCONCLUSIVE",
                "verification_basis": "verifier_unavailable",
                "verification_method": "none",
                "reason": "Verifier did not produce a candidate.",
                "limitations": [],
                "deterministic_comparison": "INCONCLUSIVE",
            },
        }
        target, reason = _review_route(state)
        self.assertEqual(target, "recovery_controller")
        self.assertIn("continues", reason)

    def test_fallback_escalates_away_from_reviewer(self):
        state = {
            "failed_node": "code_reviewer",
            "last_node": "code_reviewer",
            "recovery_cycle_count": 0,
            "consecutive_failure_count": 0,
            "analysis": {"analysis_status": "success"},
            "implementation_plan": {"planning_status": "success"},
            "execution_result": {"exit_code": 0, "stdout": "RESULT_JSON: {\"result\": 1}"},
            "reviewer_feedback": {"decision": "INCONCLUSIVE"},
            "verification_report": {},
        }
        target, _ = deterministic_fallback(state)
        self.assertEqual(target, "independent_verifier")

    def test_invalid_verifier_report_is_delegated_to_recovery_controller(self):
        state = {"verification_report": {}, "reviewer_feedback": {"decision": "INCONCLUSIVE"}}
        target, reason = _review_route(state)
        self.assertEqual(target, "recovery_controller")
        self.assertIn("delegate recovery", reason)

    def test_missing_upstream_analysis_is_recovered_before_verification(self):
        state = {
            "failed_node": "problem_analyzer",
            "analysis": {},
            "implementation_plan": {},
            "execution_result": {},
            "verification_report": {},
        }
        target, _ = deterministic_fallback(state)
        self.assertEqual(target, "problem_analyzer")

    def test_unactionable_llm_recovery_target_uses_deterministic_fallback(self):
        from recovery_controller import recovery_controller
        with patch("recovery_controller.generate_response", return_value='{"target_node":"independent_verifier","reason":"verify","strategy":"test"}'):
            state = {
                "user_problem": "1+1",
                "failed_node": "problem_analyzer",
                "analysis": {},
                "implementation_plan": {},
                "execution_result": {},
                "verification_report": {},
                "recovery_cycle_count": 0,
                "consecutive_failure_count": 0,
            }
            result = recovery_controller(state)
        self.assertEqual(result["recovery_decision"]["target_node"], "problem_analyzer")


if __name__ == "__main__":
    unittest.main()
