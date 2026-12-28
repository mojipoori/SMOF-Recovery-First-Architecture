import unittest
from unittest.mock import patch

from provider_errors import RequestyExhaustedError

import problem_analyzer
import implementation_planner
import independent_verifier
import code_reviewer
import recovery_controller


EXHAUSTED = RequestyExhaustedError("Requesty credits exhausted", 402)


class QuotaSignalPropagationTests(unittest.TestCase):
    def test_problem_analyzer_does_not_swallow_quota_exhaustion(self):
        with patch.object(problem_analyzer, "generate_response", side_effect=EXHAUSTED):
            with self.assertRaises(RequestyExhaustedError):
                problem_analyzer.problem_analyzer({"user_problem": "1+1"})

    def test_planner_does_not_swallow_quota_exhaustion(self):
        installed = {"SymPy": {"distribution": "sympy", "version": "1", "import_name": "sympy"}}
        state = {
            "user_problem": "Solve x^2=4",
            "analysis": {"analysis_status": "success", "problem_summary": "solve equation"},
        }
        with patch.object(implementation_planner, "get_installed_libraries", return_value=installed), \
             patch.object(implementation_planner, "_request_and_validate_plan", side_effect=EXHAUSTED):
            with self.assertRaises(RequestyExhaustedError):
                implementation_planner.implementation_planner(state)

    def test_verifier_does_not_convert_quota_exhaustion_to_inconclusive(self):
        state = {
            "user_problem": "What is 1+1?",
            "execution_result": {
                "exit_code": 0,
                "timed_out": False,
                "output_truncated": False,
                "stdout": 'RESULT_JSON:{"result":"2"}',
            },
        }
        with patch.object(independent_verifier, "generate_response", side_effect=EXHAUSTED):
            with self.assertRaises(RequestyExhaustedError):
                independent_verifier.independent_verifier(state)

    def test_blind_reviewer_does_not_swallow_quota_exhaustion(self):
        state = {"user_problem": "What is 1+1?", "generated_code": "print(2)"}
        evidence = {
            "stdout": "2", "stderr": "", "exit_code": 0,
            "timed_out": False, "duration_ms": 1, "output_truncated": False,
        }
        with patch.object(code_reviewer, "generate_response", side_effect=EXHAUSTED):
            with self.assertRaises(RequestyExhaustedError):
                code_reviewer._run_blind_review(state, evidence)

    def test_recovery_strategist_does_not_swallow_quota_exhaustion(self):
        state = {
            "user_problem": "What is 1+1?",
            "failed_node": "code_generator",
            "current_error": {"category": "execution_error"},
            "error_history": [],
            "recovery_cycle_count": 0,
        }
        with patch.object(recovery_controller, "generate_response", side_effect=EXHAUSTED):
            with self.assertRaises(RequestyExhaustedError):
                recovery_controller.recovery_controller(state)


if __name__ == "__main__":
    unittest.main()
