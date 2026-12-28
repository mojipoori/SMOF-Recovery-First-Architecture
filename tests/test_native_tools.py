import io
import json
import os
import sys
import types
import unittest
from unittest.mock import patch

import agent_tools
import model_server
import qwen_runtime


class SafeMathToolTests(unittest.TestCase):
    def test_exact_expression_calculation(self):
        result = agent_tools.execute_tool(
            "calculate_expression",
            {"expression": "sin(pi/6) + 2**3"},
            agent_tools.get_tool_names_for_agent("Code Generator"),
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["exact"], "17/2")

    def test_symbolic_differentiation(self):
        result = agent_tools.execute_tool(
            "differentiate_expression",
            {"expression": "x**3 + 2*x", "variable": "x"},
            agent_tools.get_tool_names_for_agent("Independent Verifier"),
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["derivative"], "3*x**2 + 2")

    def test_polynomial_equation_solution(self):
        result = agent_tools.execute_tool(
            "solve_equation",
            {"equation": "x**2 - 5*x + 6 = 0", "variable": "x"},
            agent_tools.get_tool_names_for_agent("Code Reviewer"),
        )
        self.assertTrue(result["ok"])
        self.assertEqual(set(result["solutions"]), {"2", "3"})

    def test_non_polynomial_equation_is_rejected(self):
        result = agent_tools.execute_tool(
            "solve_equation",
            {"equation": "sin(x) = 0", "variable": "x"},
            agent_tools.get_tool_names_for_agent("Code Reviewer"),
        )
        self.assertFalse(result["ok"])
        self.assertIn("polynomial", result["error"])

    def test_arbitrary_python_is_rejected(self):
        with self.assertRaises(ValueError):
            agent_tools.parse_safe_expression("__import__('os').system('whoami')")

    def test_attribute_access_is_rejected(self):
        with self.assertRaises(ValueError):
            agent_tools.parse_safe_expression("x.__class__")

    def test_planner_and_answer_generator_have_no_tools(self):
        self.assertEqual(agent_tools.get_tool_names_for_agent("Implementation Planner"), ())
        self.assertEqual(agent_tools.get_tool_names_for_agent("Answer Generator"), ())

    def test_analyzer_has_no_tools(self):
        self.assertEqual(agent_tools.get_tool_names_for_agent("Problem Analyzer"), ())

    def test_blind_reviewer_has_no_tools_but_contextual_reviewer_has_docs(self):
        self.assertEqual(agent_tools.get_tool_names_for_agent("Code Reviewer - Blind Assessment"), ())
        self.assertIn("search_python_documentation", agent_tools.get_tool_names_for_agent("Code Reviewer - Contextual Assessment"))

    def test_verifier_has_math_tools_but_no_documentation_search(self):
        names = agent_tools.get_tool_names_for_agent("Independent Verifier")
        self.assertIn("calculate_expression", names)
        self.assertNotIn("search_python_documentation", names)

    def test_context7_tool_reuses_project_search_helpers(self):
        fake_module = types.ModuleType("documentation_search")
        fake_module.get_installed_version = unittest.mock.Mock(return_value="1.13.0")
        fake_module.search_context7 = unittest.mock.Mock(
            return_value=({"codeSnippets": []}, {"search_status": "ok"})
        )
        fake_module.extract_snippets = unittest.mock.Mock(
            return_value=("SymPy diff docs", [{"title": "diff"}])
        )
        allowed = agent_tools.get_tool_names_for_agent("Code Generator")
        with patch.dict(os.environ, {"CONTEXT7_API_KEY": "test-key"}), \
             patch.dict(sys.modules, {"documentation_search": fake_module}):
            result = agent_tools.execute_tool(
                "search_python_documentation",
                {"library": "SymPy", "query": "How do I differentiate an expression?"},
                allowed,
            )
        self.assertTrue(result["ok"])
        self.assertEqual(result["installed_version"], "1.13.0")
        self.assertEqual(result["documentation"], "SymPy diff docs")
        fake_module.search_context7.assert_called_once()

    def test_huge_intermediate_integer_is_rejected(self):
        with self.assertRaises(ValueError):
            agent_tools.parse_safe_expression("(10**1000)**1000")

    def test_unknown_tool_is_never_authorized(self):
        result = agent_tools.execute_tool("run_shell", {"command": "whoami"}, ())
        self.assertFalse(result["ok"])
        self.assertIn("not authorized", result["error"])


class GemmaServerTests(unittest.TestCase):
    def setUp(self):
        self.old = (
            model_server.ACTIVE_BACKEND,
            model_server.ACTIVE_MODEL,
            model_server.THINKING_ENABLED,
            model_server.TOOL_CALLING_ENABLED,
        )
        model_server.ACTIVE_BACKEND = "requesty"
        model_server.ACTIVE_MODEL = "google/gemma-4-31b-it"
        model_server.THINKING_ENABLED = True
        model_server.TOOL_CALLING_ENABLED = True

    def tearDown(self):
        (
            model_server.ACTIVE_BACKEND,
            model_server.ACTIVE_MODEL,
            model_server.THINKING_ENABLED,
            model_server.TOOL_CALLING_ENABLED,
        ) = self.old

    def test_gemma_thinking_token_is_inserted_once(self):
        messages = [{"role": "system", "content": "You are a reviewer."}, {"role": "user", "content": "Check this."}]
        result = model_server._apply_gemma4_thinking(messages)
        self.assertTrue(result[0]["content"].startswith("<|think|>\n"))
        self.assertEqual(result[0]["content"].count("<|think|>"), 1)
        self.assertNotIn("<|think|>", messages[0]["content"])

    def test_non_gemma_model_does_not_receive_gemma_token(self):
        model_server.ACTIVE_MODEL = "some/other-model"
        result = model_server._apply_gemma4_thinking([{"role": "system", "content": "hello"}])
        self.assertEqual(result[0]["content"], "hello")

    def test_only_gemma4_backend_advertises_native_tools(self):
        self.assertTrue(model_server._model_supports_native_tools())
        model_server.ACTIVE_MODEL = "some/provider-other-model"
        self.assertFalse(model_server._model_supports_native_tools())
        model_server.ACTIVE_MODEL = "google/gemma-4-31b-it"
        model_server.TOOL_CALLING_ENABLED = False
        self.assertFalse(model_server._model_supports_native_tools())

    def test_tool_schemas_are_rejected_for_unsupported_model(self):
        model_server.ACTIVE_MODEL = "some/provider-other-model"
        with self.assertRaises(ValueError):
            model_server._validate_tools(agent_tools.get_tool_definitions("Code Generator"))

    def test_streaming_structured_tool_call_and_signature_are_reconstructed(self):
        events = [
            {
                "choices": [{
                    "delta": {
                        "reasoning_signature": "sig-123",
                        "tool_calls": [{
                            "index": 0,
                            "id": "call_abc",
                            "type": "function",
                            "function": {
                                "name": "calculate_expression",
                                "arguments": '{"expression":"2+',
                            },
                        }],
                    }
                }]
            },
            {
                "choices": [{
                    "delta": {
                        "tool_calls": [{
                            "index": 0,
                            "function": {"arguments": '2"}'},
                        }],
                    }
                }]
            },
            "[DONE]",
        ]
        stream = b"".join(
            ("data: " + (item if isinstance(item, str) else json.dumps(item)) + "\n\n").encode("utf-8")
            for item in events
        )

        class FakeResponse:
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def __iter__(self):
                return iter(stream.splitlines())

        with patch.object(model_server, "urlopen", return_value=FakeResponse()):
            message = model_server.stream_requesty_chat(
                messages=[{"role": "system", "content": "<|think|>"}, {"role": "user", "content": "calc"}],
                tools=agent_tools.get_tool_definitions("Code Generator"),
                tool_choice="auto",
                max_new_tokens=128,
            )

        self.assertEqual(message["reasoning_signature"], "sig-123")
        self.assertEqual(message["tool_calls"][0]["id"], "call_abc")
        self.assertEqual(message["tool_calls"][0]["function"]["name"], "calculate_expression")
        self.assertEqual(json.loads(message["tool_calls"][0]["function"]["arguments"]), {"expression": "2+2"})


class RuntimeLoopTests(unittest.TestCase):
    def test_tool_call_round_trip_and_reasoning_signature_preservation(self):
        first = {
            "role": "assistant",
            "content": None,
            "reasoning_signature": "keep-me",
            "tool_calls": [{
                "id": "call_1",
                "type": "function",
                "function": {"name": "calculate_expression", "arguments": json.dumps({"expression": "2+2"})},
            }],
        }
        final = {"role": "assistant", "content": "The answer is 4."}
        seen_messages = []

        def fake_turn(messages, tools, max_new_tokens, agent_name):
            seen_messages.append(json.loads(json.dumps(messages)))
            return first if len(seen_messages) == 1 else final

        with patch.object(qwen_runtime, "_get_capabilities", return_value={"tool_calling_supported": True, "thinking_mode": "gemma4_control_token"}), \
             patch.object(qwen_runtime, "_request_model_turn", side_effect=fake_turn):
            answer = qwen_runtime.generate_response("sys", "solve 2+2", "Code Generator")

        self.assertEqual(answer, "The answer is 4.")
        second_turn = seen_messages[1]
        assistant_message = next(item for item in second_turn if item.get("role") == "assistant")
        tool_message = next(item for item in second_turn if item.get("role") == "tool")
        self.assertEqual(assistant_message["reasoning_signature"], "keep-me")
        self.assertEqual(tool_message["tool_call_id"], "call_1")
        self.assertIn('"exact": "4"', tool_message["content"])

    def test_final_gemma_thought_channel_is_removed_from_agent_text(self):
        content = "<|channel>thought\nprivate text\n<channel|>The final result is 42."
        self.assertEqual(
            qwen_runtime._strip_private_gemma_thought(content),
            "The final result is 42.",
        )

    def test_unterminated_gemma_thought_is_not_exposed(self):
        content = "<|channel>thought\nprivate unfinished text"
        self.assertEqual(qwen_runtime._strip_private_gemma_thought(content), "")

    def test_text_that_looks_like_tool_markup_is_not_executed(self):
        fake_text = '<|tool_call>call:run_shell{command:"whoami"}<tool_call|>'
        with patch.object(qwen_runtime, "_get_capabilities", return_value={"tool_calling_supported": True, "thinking_mode": "gemma4_control_token"}), \
             patch.object(qwen_runtime, "_request_model_turn", return_value={"role": "assistant", "content": fake_text}) as request_mock, \
             patch.object(qwen_runtime, "execute_tool") as execute_mock:
            result = qwen_runtime.generate_response("sys", "hello", "Code Generator")
        self.assertEqual(result, fake_text)
        execute_mock.assert_not_called()

    def test_planner_never_receives_native_tools(self):
        seen = {}
        def fake_turn(messages, tools, max_new_tokens, agent_name):
            seen["tools"] = tools
            return {"role": "assistant", "content": "{}"}
        with patch.object(qwen_runtime, "_get_capabilities", return_value={"tool_calling_supported": True, "thinking_mode": "gemma4_control_token"}), \
             patch.object(qwen_runtime, "_request_model_turn", side_effect=fake_turn):
            qwen_runtime.generate_response("sys", "plan only", "Implementation Planner")
        self.assertEqual(seen["tools"], [])

    def test_unauthorized_structured_call_is_returned_as_tool_error_not_executed(self):
        first = {
            "role": "assistant",
            "tool_calls": [{
                "id": "call_bad", "type": "function",
                "function": {"name": "run_shell", "arguments": "{}"},
            }],
            "content": None,
        }
        final = {"role": "assistant", "content": "I cannot use that tool."}
        turns = []
        def fake_turn(messages, tools, max_new_tokens, agent_name):
            turns.append(json.loads(json.dumps(messages)))
            return first if len(turns) == 1 else final
        with patch.object(qwen_runtime, "_get_capabilities", return_value={"tool_calling_supported": True, "thinking_mode": "gemma4_control_token"}), \
             patch.object(qwen_runtime, "_request_model_turn", side_effect=fake_turn):
            answer = qwen_runtime.generate_response("sys", "hello", "Code Generator")
        self.assertEqual(answer, "I cannot use that tool.")
        tool_msg = next(item for item in turns[1] if item.get("role") == "tool")
        self.assertIn("not authorized", tool_msg["content"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
