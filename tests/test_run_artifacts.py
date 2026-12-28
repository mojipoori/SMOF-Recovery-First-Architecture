from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from run_artifacts import RunRecorder
from qwen_runtime import _GemmaPublicContentFilter
from independent_verifier import compare_scalar_results
import io
import model_server


class RunRecorderTests(unittest.TestCase):
    def test_creates_timestamped_model_folder_and_json_csv_txt(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch("run_artifacts.get_model_server_info", return_value={
                "model": "google/gemma-4-31b-it", "backend": "requesty"
            }):
                recorder = RunRecorder("compute 1+1", output_root=temp_dir)
                with recorder:
                    print("CAPTURED_AGENT_OUTPUT")
                    recorder.record_llm_call(
                        "Code Generator", 0.25,
                        {"total_tokens": 120, "prompt_tokens": 70,
                         "completion_tokens": 50, "cost": 0.0002}
                    )
                    recorder.record_verification({
                        "verification_status": "VERIFIED",
                        "deterministic_comparison": "MATCH",
                    }, attempt_count=1)
                    recorder.set_final_state({
                        "status": "completed",
                        "attempt_count": 1,
                        "verification_report": {"verification_status": "VERIFIED"},
                        "reviewer_feedback": {"error_category": "NONE"},
                        "final_answer": "2",
                    })

            run_dir = next(Path(temp_dir).iterdir())
            self.assertIn("google-gemma-4-31b-it", run_dir.name)
            self.assertTrue((run_dir / "console.txt").is_file())
            self.assertTrue((run_dir / "result.json").is_file())
            self.assertTrue((run_dir / "result.csv").is_file())
            self.assertTrue((run_dir / "metadata.json").is_file())
            self.assertTrue((run_dir / "llm_calls.jsonl").is_file())
            self.assertIn("CAPTURED_AGENT_OUTPUT", (run_dir / "console.txt").read_text(encoding="utf-8"))

            report = json.loads((run_dir / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(report["final_correctness"], "VERIFIED")
            self.assertEqual(report["first_pass_correctness"], "VERIFIED")
            self.assertEqual(report["llm_calls"], 1)
            self.assertEqual(report["tokens"], 120)
            self.assertAlmostEqual(report["cost"], 0.0002)

            with (run_dir / "result.csv").open(encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(len(rows), 1)
            for field in (
                "problem_id", "model", "workflow", "final_correctness",
                "first_pass_correctness", "feedback_recovery", "iterations",
                "llm_calls", "tokens", "latency", "cost", "failure_category",
            ):
                self.assertIn(field, rows[0])

    def test_inconclusive_is_not_reported_as_none_failure_category(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch("run_artifacts.get_model_server_info", return_value={"model": "test-model"}):
                recorder = RunRecorder("test", output_root=temp_dir)
                recorder.set_final_state({
                    "status": "completed", "attempt_count": 1,
                    "verification_report": {"verification_status": "INCONCLUSIVE"},
                    "reviewer_feedback": {"error_category": "NONE"},
                })
                report = recorder.finish()
                recorder.close()
            self.assertEqual(report["failure_category"], "VERIFICATION_INCONCLUSIVE")

    def test_llm_call_records_the_actual_role_override_model(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch("run_artifacts.get_model_server_info", return_value={"model": "primary-model"}):
                recorder = RunRecorder("test", output_root=temp_dir)
                recorder.record_llm_call(
                    "Recovery Strategist", 0.1,
                    {"_model_id": "recovery-model", "total_tokens": 9},
                )
                self.assertEqual(recorder.call_records[0]["model"], "recovery-model")
                recorder.close()


class StreamingFilterTests(unittest.TestCase):
    def test_public_text_streams_but_thought_channel_is_suppressed(self):
        filter_ = _GemmaPublicContentFilter()
        chunks = ["Public answer ", "<|channel>tho", "ughtsecret reasoning", "<channel|>", "continues."]
        visible = "".join(filter_.feed(chunk) for chunk in chunks) + filter_.finish()
        self.assertEqual(visible, "Public answer continues.")
        self.assertNotIn("secret reasoning", visible)

    def test_partial_private_marker_is_not_leaked(self):
        filter_ = _GemmaPublicContentFilter()
        visible = filter_.feed("visible<|channel>th") + filter_.finish()
        self.assertEqual(visible, "visible")


class StreamingServerTests(unittest.TestCase):
    def test_requesty_content_chunks_are_forwarded_live_and_usage_is_attached(self):
        events = [
            {"choices": [{"delta": {"content": "partial "}}]},
            {"choices": [{"delta": {"content": "response"}}]},
            {"choices": [], "usage": {"total_tokens": 33, "prompt_tokens": 20, "completion_tokens": 13, "cost": 0.0001}},
        ]
        payload = "".join("data: " + json.dumps(event) + "\n\n" for event in events) + "data: [DONE]\n\n"
        chunks: list[str] = []

        old = (model_server.ACTIVE_BACKEND, model_server.ACTIVE_MODEL, model_server.REQUESTY_API_KEY, model_server.MAX_NEW_TOKENS)
        model_server.ACTIVE_BACKEND = "requesty"
        model_server.ACTIVE_MODEL = "google/gemma-4-31b-it"
        model_server.REQUESTY_API_KEY = "test-key"
        model_server.MAX_NEW_TOKENS = 128
        try:
            with patch.object(model_server, "urlopen", return_value=io.BytesIO(payload.encode("utf-8"))):
                message = model_server.stream_requesty_chat(
                    [{"role": "system", "content": "<|think|>system"}, {"role": "user", "content": "test"}],
                    [], None, 128, on_content_chunk=chunks.append,
                )
        finally:
            model_server.ACTIVE_BACKEND, model_server.ACTIVE_MODEL, model_server.REQUESTY_API_KEY, model_server.MAX_NEW_TOKENS = old

        self.assertEqual(chunks, ["partial ", "response"])
        self.assertEqual(message["content"], "partial response")
        self.assertEqual(message["_run_usage"]["total_tokens"], 33)


class VerifierAliasTests(unittest.TestCase):
    def test_ln_and_caret_compare_to_log_and_python_power(self):
        expected = "ln(2) - 1/2 - (ln(2))^2/4"
        observed = "-1/2 - log(2)**2/4 + log(2)"
        self.assertEqual(compare_scalar_results(expected, observed), "MATCH")



if __name__ == "__main__":
    unittest.main(verbosity=2)
