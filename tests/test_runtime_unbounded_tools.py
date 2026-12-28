import unittest
from unittest.mock import patch
import qwen_runtime


class RuntimeUnboundedToolTests(unittest.TestCase):
    def test_default_tool_orchestration_has_no_round_or_total_call_cap(self):
        calls = []
        messages = []
        for index in range(14):
            calls.append({
                "role": "assistant",
                "content": None,
                "tool_calls": [{
                    "id": f"call_{index}",
                    "type": "function",
                    "function": {"name": "mock_tool", "arguments": "{}"},
                }],
            })
        calls.append({"role": "assistant", "content": "The final answer is 42."})

        def next_turn(**_kwargs):
            return calls.pop(0)

        tool_schema = [{
            "type": "function",
            "function": {
                "name": "mock_tool",
                "description": "test tool",
                "parameters": {"type": "object", "properties": {}, "required": []},
            },
        }]

        with patch.object(qwen_runtime, "ensure_session_logging"), \
             patch.object(qwen_runtime, "_get_capabilities", return_value={"tool_calling_supported": True, "thinking_mode": "off"}), \
             patch.object(qwen_runtime, "get_tool_names_for_agent", return_value=("mock_tool",)), \
             patch.object(qwen_runtime, "get_tool_definitions", return_value=tool_schema), \
             patch.object(qwen_runtime, "_request_model_turn", side_effect=next_turn), \
             patch.object(qwen_runtime, "_execute_native_tool_calls", side_effect=lambda a, m, n, agent: (m.append({"role":"tool","tool_call_id":a["tool_calls"][0]["id"],"content":"{\\\"ok\\\":true}"}) or 1)):
            result = qwen_runtime.generate_response("system", "user", "mock agent")

        self.assertEqual(result, "The final answer is 42.")
        self.assertEqual(len(calls), 0)


if __name__ == "__main__":
    unittest.main()
