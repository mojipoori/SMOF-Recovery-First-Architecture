import unittest
from unittest.mock import patch

import model_server


class ModelServerAgentRoutingTests(unittest.TestCase):
    def setUp(self):
        self.old_backend = model_server.ACTIVE_BACKEND
        self.old_model = model_server.ACTIVE_MODEL
        self.old_overrides = dict(model_server.AGENT_MODEL_OVERRIDES)
        self.old_tools = model_server.TOOL_CALLING_ENABLED
        model_server.ACTIVE_BACKEND = "requesty"
        model_server.ACTIVE_MODEL = "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning"
        model_server.TOOL_CALLING_ENABLED = True
        model_server.AGENT_MODEL_OVERRIDES = {
            "blind_reviewer": "google/gemma-4-31b-it",
            "contextual_reviewer": "nvidia/nemotron-3.5-lightning-30b-a3b",
            "verifier": "google/gemma-4-31b-it",
            "recovery": "nvidia/nemotron-3.5-lightning-30b-a3b",
            "alternative_solver": "google/gemma-4-31b-it",
        }

    def tearDown(self):
        model_server.ACTIVE_BACKEND = self.old_backend
        model_server.ACTIVE_MODEL = self.old_model
        model_server.AGENT_MODEL_OVERRIDES = self.old_overrides
        model_server.TOOL_CALLING_ENABLED = self.old_tools

    def test_blind_and_contextual_reviews_can_use_distinct_models(self):
        self.assertIn("gemma-4-31b-it", model_server._model_for_agent("Code Reviewer - Blind Assessment"))
        self.assertIn("nemotron-3.5-lightning", model_server._model_for_agent("Code Reviewer - Contextual Assessment"))
        self.assertIn("nemotron-3-nano-omni", model_server._model_for_agent("Code Generator"))

    def test_verifier_and_recovery_agents_have_separate_overrides(self):
        self.assertIn("gemma-4", model_server._model_for_agent("Independent Verifier - Blind Derivation"))
        self.assertIn("nemotron-3.5", model_server._model_for_agent("Recovery Strategist"))

    def test_selected_model_family_controls_tool_support(self):
        self.assertTrue(model_server._model_supports_native_tools("google/gemma-4-31b-it"))
        self.assertFalse(model_server._model_supports_native_tools("custom/text-only-model"))

    def test_selected_model_is_forwarded_to_requesty_stream(self):
        with patch.object(model_server, "stream_requesty_chat", return_value={"role": "assistant", "content": "ok"}) as mocked:
            result = model_server.stream_generation(
                messages=[{"role": "user", "content": "x"}],
                tools=[],
                tool_choice=None,
                max_new_tokens=20,
                agent_name="Recovery Strategist",
            )
        self.assertEqual(result["content"], "ok")
        self.assertEqual(mocked.call_args.kwargs["agent_name"], "Recovery Strategist")


if __name__ == "__main__":
    unittest.main()
