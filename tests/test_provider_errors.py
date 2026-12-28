import unittest
from provider_errors import (
    ProviderFailure,
    RequestyExhaustedError,
    classify_provider_failure,
    exception_from_payload,
)


class ProviderClassificationTests(unittest.TestCase):
    def test_explicit_insufficient_quota_is_terminal(self):
        error = classify_provider_failure(429, {"error": {"code": "insufficient_quota", "message": "No quota remaining"}})
        self.assertIsInstance(error, RequestyExhaustedError)
        self.assertTrue(error.provider_exhausted)

    def test_generic_rate_limit_is_recoverable(self):
        error = classify_provider_failure(429, {"message": "Too many requests; retry later"})
        self.assertIsInstance(error, ProviderFailure)
        self.assertFalse(error.provider_exhausted)
        self.assertEqual(error.category, "rate_limited")

    def test_ambiguous_usage_limit_text_is_not_confirmed_balance_exhaustion(self):
        error = classify_provider_failure(None, {"message": "Usage limit exceeded for this model"})
        self.assertNotIsInstance(error, RequestyExhaustedError)

    def test_server_error_is_recoverable(self):
        error = classify_provider_failure(503, "Service unavailable")
        self.assertTrue(error.retryable)
        self.assertFalse(error.provider_exhausted)

    def test_sse_quota_error_without_http_status_is_still_terminal(self):
        error = classify_provider_failure(None, {"error": {"code": "insufficient_quota", "message": "Token balance depleted"}})
        self.assertIsInstance(error, RequestyExhaustedError)

    def test_sse_rate_limit_without_http_status_is_recoverable(self):
        error = classify_provider_failure(None, {"message": "Rate limit reached; retry shortly"})
        self.assertEqual(error.category, "rate_limited")
        self.assertFalse(error.provider_exhausted)

    def test_402_is_treated_as_balance_exhaustion(self):
        error = classify_provider_failure(402, "Payment required")
        self.assertIsInstance(error, RequestyExhaustedError)

    def test_structured_sse_payload_round_trips(self):
        error = exception_from_payload({
            "message": "balance depleted",
            "category": "requesty_exhausted",
            "provider_exhausted": True,
            "retryable": False,
            "http_status": 402,
        })
        self.assertIsInstance(error, RequestyExhaustedError)


if __name__ == "__main__":
    unittest.main()
