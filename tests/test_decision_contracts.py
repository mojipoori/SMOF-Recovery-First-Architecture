import unittest
from decision_contract import validate_acceptance_state, validate_verification_report


class DecisionContractTests(unittest.TestCase):
    def test_verified_report_requires_real_match_fields(self):
        valid, reason = validate_verification_report({
            "verification_status": "VERIFIED",
            "verification_basis": "independent_candidate_and_safe_symbolic_comparison",
            "verification_method": "independent_llm_candidate_plus_safe_sympy_equivalence",
            "reason": "Exact symbolic results matched.",
            "limitations": [],
            "deterministic_comparison": "MATCH",
            "independent_expected_result": "4",
            "observed_result": "4",
        })
        self.assertTrue(valid, reason)

    def test_inconclusive_report_is_not_promoted_to_verified(self):
        valid, _ = validate_verification_report({
            "verification_status": "INCONCLUSIVE",
            "verification_basis": "verifier_unavailable",
            "verification_method": "none",
            "reason": "No candidate result was available.",
            "limitations": [],
        })
        self.assertTrue(valid)

    def test_acceptance_rejects_failed_verification(self):
        state = {
            "reviewer_feedback": {
                "decision": "ACCEPT", "parser_valid": True,
                "error_category": "NONE", "acceptance_basis": "VERIFIED_RESULT",
            },
            "execution_result": {"exit_code": 0, "timed_out": False, "output_truncated": False, "stdout": "RESULT_JSON:{\"result\":\"4\"}"},
            "verification_report": {
                "verification_status": "FAILED",
                "verification_basis": "independent_candidate_and_safe_symbolic_comparison",
                "verification_method": "independent_llm_candidate_plus_safe_sympy_equivalence",
                "reason": "Candidate mismatch.", "limitations": [],
                "deterministic_comparison": "MISMATCH",
                "independent_expected_result": "5", "observed_result": "4",
            },
        }
        accepted, reason = validate_acceptance_state(state)
        self.assertFalse(accepted)
        self.assertIn("FAILED", reason)


if __name__ == "__main__":
    unittest.main()
