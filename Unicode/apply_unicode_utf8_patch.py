"""Apply the minimal Unicode/UTF-8 hardening patch to an existing SMOF project.

Usage:
    python apply_unicode_utf8_patch.py --project-root D:\\path\\to\\math_agent

The patch is transactional: all source anchors are checked before any file is
modified, and originals are copied to _backups/unicode_utf8_patch_<timestamp>.
"""
from __future__ import annotations

import argparse
import shutil
import sys
from datetime import datetime
from pathlib import Path
from typing import Dict, Tuple


class PatchError(RuntimeError):
    pass


def replace_once_or_already(text: str, old: str, new: str, label: str) -> Tuple[str, bool]:
    if new in text:
        return text, False
    count = text.count(old)
    if count != 1:
        raise PatchError(
            f"Could not safely patch {label}: expected exactly one original anchor, found {count}. "
            "No project files have been modified."
        )
    return text.replace(old, new, 1), True


def patch_executor(text: str) -> Tuple[str, bool]:
    changed = False
    text, item = replace_once_or_already(
        text,
        '[sys.executable, "-I", "-u", str(script_path)],',
        '''[
                sys.executable, "-I", "-X", "utf8", "-u", "-c",
                (
                    "import runpy, sys\\n"
                    "for stream in (sys.stdout, sys.stderr):\\n"
                    "    if hasattr(stream, 'reconfigure'):\\n"
                    "        stream.reconfigure(encoding='utf-8', errors='backslashreplace')\\n"
                    "script = sys.argv[1]\\n"
                    "sys.argv = [script] + sys.argv[2:]\\n"
                    "runpy.run_path(script, run_name='__main__')\\n"
                ),
                str(script_path),
            ],''',
        "executor subprocess command",
    )
    changed |= item

    text, item = replace_once_or_already(
        text,
        '"PYTHONIOENCODING": "utf-8",',
        '"PYTHONIOENCODING": "utf-8:backslashreplace",',
        "executor child environment",
    )
    changed |= item

    old_metadata = '"environment_sanitized": True,'
    new_metadata = (
        '"environment_sanitized": True,\n'
        '            "child_python_command": "-I -X utf8 -u -c runpy-bootstrap",\n'
        '            "child_stdio_encoding": "utf-8",\n'
        '            "child_stdio_errors": "backslashreplace",\n'
        '            "utf8_mode_requested": True,'
    )
    if new_metadata not in text:
        count = text.count(old_metadata)
        if count < 1:
            raise PatchError("Could not find executor environment metadata anchor.")
        text = text.replace(old_metadata, new_metadata)
        changed = True

    old_print = 'print("Child Environment Sanitized:", execution_result.get("environment_sanitized"))'
    new_print = old_print + (
        '\n    print("Child stdio encoding:", execution_result.get("child_stdio_encoding"))'
        '\n    print("Child stdio error handler:", execution_result.get("child_stdio_errors"))'
        '\n    print("UTF-8 mode requested:", execution_result.get("utf8_mode_requested"))'
    )
    if new_print not in text and old_print in text:
        text = text.replace(old_print, new_print, 1)
        changed = True
    return text, changed


def patch_code_generator(text: str) -> Tuple[str, bool]:
    changed = False
    old_heading = "STRUCTURED RESULT REQUIREMENT:"
    new_section = """UNICODE AND UTF-8 REQUIREMENTS:

The executor runs the child Python interpreter in UTF-8 mode. Python 3 Unicode
identifiers are valid: Greek mathematical variables such as alpha, beta, theta,
and zeta may be written using their Unicode identifier characters (α, β, θ, ζ)
when this improves mathematical clarity. Do not reject or transliterate valid
Unicode mathematics merely because the parent Windows console uses a legacy
code page. Keep third-party API names and ordinary implementation identifiers
ASCII when practical for compatibility.

Use ordinary ASCII hyphen-minus '-' in executable operators and identifiers.
Unicode mathematical glyphs may be used in labels, comments, and strings.
For the machine-readable result line, always use json.dumps with
ensure_ascii=True and allow_nan=False. This keeps RESULT_JSON transport ASCII-safe
while preserving the actual Unicode values after JSON decoding.

STRUCTURED RESULT REQUIREMENT:"""
    if new_section not in text:
        if text.count(old_heading) != 1:
            raise PatchError("Could not locate the Code Generator structured-result prompt anchor.")
        text = text.replace(old_heading, new_section, 1)
        changed = True

    old_json = 'json.dumps({"result": str(result)}, allow_nan=False)'
    new_json = 'json.dumps({"result": str(result)}, ensure_ascii=True, allow_nan=False)'
    if new_json not in text:
        if old_json not in text:
            # Some prompt revisions phrase the example differently; do not
            # overwrite them. The mandatory policy above is already present.
            pass
        else:
            text = text.replace(old_json, new_json, 1)
            changed = True
    return text, changed


def patch_alternative_generator(text: str) -> Tuple[str, bool]:
    section = """Unicode/UTF-8 policy: the Executor runs Python 3 in UTF-8 mode. Valid
Unicode identifiers, including Greek mathematical symbols, are permitted.
Prefer ASCII for library/API names and implementation identifiers where
practical. Do not avoid Unicode mathematics solely due to Windows console
encoding. Emit exactly one RESULT_JSON line using
json.dumps(result_object, ensure_ascii=True, allow_nan=False).

"""
    if section in text:
        return text, False
    anchor = "Do not hardcode the answer."
    if text.count(anchor) != 1:
        raise PatchError("Could not locate Alternative Code Generator prompt anchor.")
    text = text.replace(anchor, section + anchor, 1)
    return text, True


def patch_agent_tools(text: str) -> Tuple[str, bool]:
    changed = False
    if "import keyword\n" not in text:
        anchor = "import json\n"
        if text.count(anchor) != 1:
            raise PatchError("Could not locate agent_tools imports.")
        text = text.replace(anchor, anchor + "import keyword\n", 1)
        changed = True

    helper = '''\ndef _is_allowed_symbol_name(name: Any) -> bool:
    """Allow bounded Python Unicode identifiers without enabling expressions."""
    return (
        isinstance(name, str)
        and len(name) <= 32
        and name.isidentifier()
        and not keyword.iskeyword(name)
        and not name.startswith("_")
        and name not in _FUNCTIONS
        and name not in _CONSTANTS
    )

'''
    if "def _is_allowed_symbol_name(" not in text:
        anchor = "_UNARY_OPERATORS = {"
        start = text.find(anchor)
        if start < 0:
            raise PatchError("Could not locate agent_tools operator definitions.")
        end = text.find("\n}\n", start)
        if end < 0:
            raise PatchError("Could not locate end of agent_tools unary operator definitions.")
        end += len("\n}\n")
        text = text[:end] + helper + text[end:]
        changed = True

    old = "not _ALLOWED_SYMBOL_RE.fullmatch(variable)"
    new = "not _is_allowed_symbol_name(variable)"
    if new not in text:
        if text.count(old) != 1:
            raise PatchError("Could not locate agent_tools variable validator.")
        text = text.replace(old, new, 1)
        changed = True

    old = "not _ALLOWED_SYMBOL_RE.fullmatch(node.id)"
    new = "not _is_allowed_symbol_name(node.id)"
    if new not in text:
        if text.count(old) != 1:
            raise PatchError("Could not locate agent_tools AST symbol validator.")
        text = text.replace(old, new, 1)
        changed = True
    return text, changed


def patch_verifier(text: str) -> Tuple[str, bool]:
    changed = False
    if "import keyword\n" not in text:
        anchor = "import json\n"
        if text.count(anchor) != 1:
            raise PatchError("Could not locate verifier imports.")
        text = text.replace(anchor, anchor + "import keyword\n", 1)
        changed = True

    old = '''            if node.id.startswith("__") or node.id not in _ALLOWED_SYMBOLS:
                raise ValueError("Symbol is outside the safe allow-list.")
            return sp.Symbol(node.id)'''
    new = '''            if (
                not node.id.isidentifier()
                or keyword.iskeyword(node.id)
                or node.id.startswith("_")
                or len(node.id) > 32
                or node.id in _ALLOWED_FUNCTIONS
            ):
                raise ValueError("Symbol is outside the safe Unicode identifier grammar.")
            return sp.Symbol(node.id)'''
    if new not in text:
        if text.count(old) != 1:
            raise PatchError("Could not locate verifier AST symbol guard.")
        text = text.replace(old, new, 1)
        changed = True
    return text, changed


def patch_run_artifacts(text: str) -> Tuple[str, bool]:
    terminal_write = "        written = self.terminal_stream.write(text)"
    terminal_fallback = '''        try:
            written = self.terminal_stream.write(text)
        except UnicodeEncodeError:
            # Keep Unicode intact in artifacts; degrade only the terminal copy
            # when the active Windows console code page cannot render a glyph.
            encoding = getattr(self.terminal_stream, "encoding", None) or "utf-8"
            safe_text = text.encode(encoding, errors="backslashreplace").decode(
                encoding, errors="replace"
            )
            written = self.terminal_stream.write(safe_text)'''
    if terminal_fallback in text or (
        "except UnicodeEncodeError:" in text
        and 'safe_text = text.encode(encoding, errors="backslashreplace")' in text
    ):
        return text, False
    if text.count(terminal_write) != 1:
        raise PatchError("Could not locate run_artifacts Tee.write terminal output anchor.")
    return text.replace(terminal_write, terminal_fallback, 1), True


def patch_project(root: Path, check_only: bool = False) -> Dict[Path, str]:
    targets = {
        Path("execution/executor.py"): patch_executor,
        Path("code_generator.py"): patch_code_generator,
        Path("alternative_code_generator.py"): patch_alternative_generator,
        Path("agent_tools.py"): patch_agent_tools,
        Path("independent_verifier.py"): patch_verifier,
        Path("run_artifacts.py"): patch_run_artifacts,
    }
    planned: Dict[Path, str] = {}
    changes = []
    missing_optional = []

    for relative, patcher in targets.items():
        path = root / relative
        if not path.is_file():
            if relative in {Path("execution/executor.py"), Path("code_generator.py")}:
                raise PatchError(f"Required project file is missing: {path}")
            missing_optional.append(str(relative))
            continue
        original = path.read_text(encoding="utf-8")
        updated, changed = patcher(original)
        planned[path] = updated
        if changed:
            changes.append(path)

    # Add an executable regression test to the project's existing test suite.
    test_path = root / "tests" / "test_unicode_executor.py"
    if not test_path.parent.is_dir():
        raise PatchError(f"Project tests directory is missing: {test_path.parent}")
    planned[test_path] = UNICODE_TEST_SOURCE
    if not test_path.exists():
        changes.append(test_path)
    elif test_path.read_text(encoding="utf-8") != UNICODE_TEST_SOURCE:
        changes.append(test_path)

    symbol_test_path = root / "tests" / "test_unicode_math_symbols.py"
    planned[symbol_test_path] = UNICODE_SYMBOL_TEST_SOURCE
    if not symbol_test_path.exists():
        changes.append(symbol_test_path)
    elif symbol_test_path.read_text(encoding="utf-8") != UNICODE_SYMBOL_TEST_SOURCE:
        changes.append(symbol_test_path)

    logging_test_path = root / "tests" / "test_unicode_logging.py"
    planned[logging_test_path] = UNICODE_LOGGING_TEST_SOURCE
    if not logging_test_path.exists():
        changes.append(logging_test_path)
    elif logging_test_path.read_text(encoding="utf-8") != UNICODE_LOGGING_TEST_SOURCE:
        changes.append(logging_test_path)

    if check_only:
        print("Unicode/UTF-8 patch preflight passed.")
        print(f"Files requiring changes: {len(changes)}")
        for path in changes:
            print("  -", path.relative_to(root))
        if missing_optional:
            print("Optional files not present:", ", ".join(missing_optional))
        return planned

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    backup_root = root / "_backups" / f"unicode_utf8_patch_{stamp}"
    backups: Dict[Path, bytes | None] = {}
    for path in changes:
        backups[path] = path.read_bytes() if path.exists() else None

    try:
        for path in changes:
            if path.exists():
                relative = path.relative_to(root)
                backup_path = backup_root / relative
                backup_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, backup_path)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(planned[path], encoding="utf-8", newline="")
    except Exception:
        for path, content in backups.items():
            if content is None:
                path.unlink(missing_ok=True)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content)
        raise

    print("Unicode/UTF-8 patch applied.")
    print("Changed files:")
    for path in changes:
        print("  -", path.relative_to(root))
    print("Backup directory:", backup_root)
    if missing_optional:
        print("Optional files not present:", ", ".join(missing_optional))
    print("\nNext: run compileall and the unit tests from the project root.")
    return planned


UNICODE_TEST_SOURCE = r'''from __future__ import annotations

import json
import unittest

from execution.executor import execute_python_code


class UnicodeExecutorTests(unittest.TestCase):
    def test_child_python_runs_in_utf8_and_preserves_math_unicode(self):
        code = ''' + "'''" + r'''# -*- coding: utf-8 -*-
import json
import sys

ζ = "α β γ ζ"
math_symbols = "∫ ∑ √ π ∞ ≤ ≥ ≠ → − ‑"
print("ENCODING:", sys.stdout.encoding)
print("STDOUT_ERRORS:", sys.stdout.errors)
print("STDERR_ERRORS:", sys.stderr.errors)
print("GREEK:", ζ)
print("MATH:", math_symbols)
result = {"greek": ζ, "math": math_symbols}
print("RESULT_JSON:" + json.dumps({"result": result}, ensure_ascii=True, allow_nan=False))
''' + "'''" + r'''
        result = execute_python_code(code)
        self.assertEqual(result["exit_code"], 0, result["stderr"])
        self.assertIn("GREEK: α β γ ζ", result["stdout"])
        self.assertIn("∫ ∑ √ π ∞ ≤ ≥ ≠ → − ‑", result["stdout"])
        self.assertIn("utf", result["stdout"].casefold())
        self.assertIn("STDOUT_ERRORS: backslashreplace", result["stdout"])
        self.assertIn("STDERR_ERRORS: backslashreplace", result["stdout"])
        self.assertNotIn("UnicodeEncodeError", result["stderr"])

        result_lines = [
            line for line in result["stdout"].splitlines()
            if line.startswith("RESULT_JSON:")
        ]
        self.assertEqual(len(result_lines), 1)
        payload_text = result_lines[0].split("RESULT_JSON:", 1)[1]
        self.assertTrue(all(ord(char) < 128 for char in payload_text))
        payload = json.loads(payload_text)
        self.assertEqual(payload["result"]["greek"], "α β γ ζ")

    def test_unicode_identifier_is_valid_python(self):
        result = execute_python_code(
            'import json\nζ = 6\nprint("RESULT_JSON:" + json.dumps({"result": ζ}, ensure_ascii=True))'
        )
        self.assertEqual(result["exit_code"], 0, result["stderr"])
        self.assertIn('RESULT_JSON:{"result": 6}', result["stdout"])


if __name__ == "__main__":
    unittest.main()
'''


UNICODE_SYMBOL_TEST_SOURCE = r'''from __future__ import annotations

import unittest

from agent_tools import parse_safe_expression, _safe_variable
from independent_verifier import safe_symbolic_parse, compare_scalar_results


class UnicodeMathSymbolTests(unittest.TestCase):
    def test_safe_math_tool_accepts_unicode_identifiers(self):
        theta = _safe_variable("θ")
        self.assertEqual(str(theta), "θ")
        expression = parse_safe_expression("ζ + α")
        self.assertEqual({str(item) for item in expression.free_symbols}, {"ζ", "α"})

    def test_independent_verifier_accepts_unicode_scalar_symbols(self):
        self.assertIsNotNone(safe_symbolic_parse("ζ"))
        self.assertEqual(compare_scalar_results("ζ", "ζ"), "MATCH")


if __name__ == "__main__":
    unittest.main()
'''


UNICODE_LOGGING_TEST_SOURCE = r'''from __future__ import annotations

import io
import unittest

from run_artifacts import Tee


class CP1256LikeStream:
    encoding = "cp1256"

    def __init__(self):
        self.buffer = io.StringIO()

    def write(self, text: str) -> int:
        text.encode(self.encoding)  # Deliberately raise for unsupported glyphs.
        return self.buffer.write(text)

    def flush(self) -> None:
        pass

    def getvalue(self) -> str:
        return self.buffer.getvalue()


class UnicodeLoggingTests(unittest.TestCase):
    def test_terminal_fallback_does_not_corrupt_unicode_log(self):
        terminal = CP1256LikeStream()
        log = io.StringIO()
        tee = Tee(terminal, log)
        tee.write("Greek ζ; nonbreaking hyphen ‑")
        self.assertIn("\\u03b6", terminal.getvalue())
        self.assertIn("ζ", log.getvalue())
        self.assertIn("‑", log.getvalue())


if __name__ == "__main__":
    unittest.main()
'''


def main() -> int:
    parser = argparse.ArgumentParser(description="Apply SMOF Unicode/UTF-8 hardening patch.")
    parser.add_argument("--project-root", required=True, help="Root of the installed SMOF/math_agent project.")
    parser.add_argument("--check-only", action="store_true", help="Validate source anchors without writing files.")
    args = parser.parse_args()
    root = Path(args.project_root).expanduser().resolve()
    if not root.is_dir():
        parser.error(f"Project root does not exist: {root}")
    try:
        patch_project(root, check_only=args.check_only)
    except PatchError as error:
        print(f"PATCH ABORTED: {error}", file=sys.stderr)
        return 2
    except Exception as error:
        print(f"PATCH FAILED: {type(error).__name__}: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
