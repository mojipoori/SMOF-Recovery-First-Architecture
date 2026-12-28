import unittest
import model_server


class RequestyTokenLimitTests(unittest.TestCase):
    def test_gateway_default_uses_highest_configured_model_output_limit(self):
        self.assertEqual(
            model_server._server_default_token_ceiling([
                "nemotron-3-nano-omni-30b-a3b-reasoning",
                "nemotron-3.5-lightning-30b-a3b",
            ]),
            1_000_000,
        )

    def test_gemma_default_matches_its_configured_completion_limit(self):
        self.assertEqual(
            model_server._server_default_token_ceiling(["gemma-4-31b-it"]),
            8_000,
        )

    def test_unknown_custom_model_does_not_inherit_higher_alternative_cap(self):
        self.assertEqual(
            model_server._server_default_token_ceiling(["custom-model-id"]),
            model_server.DEFAULT_MAX_NEW_TOKENS,
        )


if __name__ == "__main__":
    unittest.main()
