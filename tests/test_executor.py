import unittest
from execution.executor import execute_python_code


class ExecutorTests(unittest.TestCase):
    def test_successful_execution(self):
        result = execute_python_code('print("hello")')
        self.assertEqual(result["exit_code"], 0)
        self.assertIn("hello", result["stdout"])

    def test_syntax_error_is_captured(self):
        result = execute_python_code("if True print('bad')")
        self.assertNotEqual(result["exit_code"], 0)
        self.assertIn("SyntaxError", result["stderr"])

    def test_empty_script_is_rejected(self):
        with self.assertRaises(ValueError):
            execute_python_code("   ")


if __name__ == "__main__":
    unittest.main()
