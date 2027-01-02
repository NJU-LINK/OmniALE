"""Formal review policy regressions for the task-local entry point."""
import hashlib
import importlib.util
import json
import os
import shutil
import tempfile
import tomllib
import types
import unittest
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SPEC = importlib.util.spec_from_file_location("task_evaluator_impl", HERE / "evaluator_impl.py")
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)
TASK_ID = tomllib.loads((ROOT / "task.toml").read_text())["task_id"]
CASE = str(json.loads((HERE / "legacy_rubric.json").read_text())["case_number"]).zfill(2)


class FormalReviewPolicy(unittest.TestCase):
    def pending_result(self, metrics=None):
        return {
            "task_id": TASK_ID,
            "status": "pending_content_review",
            "score": None,
            "objective_metrics": metrics or {},
        }

    def resolve(self, result):
        args = types.SimpleNamespace(content_review=None)
        with patch.dict(os.environ, {"OMNIALE_JUDGE_COMMAND": ""}, clear=False):
            return MODULE.resolve_pending_review(result, ROOT / "submission-for-test", args,
                                                 TASK_ID, CASE)

    def test_pending_never_survives_as_a_wait_state(self):
        result = self.resolve(self.pending_result())
        self.assertEqual(result["status"], "infrastructure_error")
        self.assertIsNone(result["score"])
        self.assertNotIn("pending", result["status"])

    @unittest.skipUnless(CASE in {"05", "15"}, "This task uses fully automatic objective scoring")
    def test_frozen_objective_result_completes_without_review(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(MODULE, "ROOT", Path(tmp)):
            tests = Path(tmp) / "tests"
            tests.mkdir()
            for name in ("score_review.py", "legacy_rubric.json"):
                shutil.copyfile(HERE / name, tests / name)
            # Exercise the real hash check without distributing any private truth.
            truth = tests / "fixture.bin"
            truth.write_bytes(b"control")
            manifest = dict(task_id=TASK_ID, freeze_id="test-only", status="reviewed",
                            files=[dict(path="tests/fixture.bin", bytes=truth.stat().st_size,
                                        sha256=hashlib.sha256(truth.read_bytes()).hexdigest())])
            (tests / "GT_FREEZE.json").write_text(json.dumps(manifest), encoding="utf-8")
            metrics = {"objective_subtotal": {"total": 87.5}}
            result = self.resolve(self.pending_result(metrics))
            self.assertEqual(result["status"], "completed")
            self.assertEqual(result["score"], 87.5)
            self.assertEqual(result["ground_truth_freeze_id"], "test-only")
            truth.write_bytes(b"changed")
            result = self.resolve(self.pending_result(metrics))
            self.assertEqual(result["status"], "infrastructure_error")
            self.assertIn("hash mismatch", result["error"])
            self.assertIsNone(result["score"])

    @unittest.skipUnless(CASE in {"01", "08", "10"}, "This task requires a machine review receipt")
    def test_human_review_file_is_not_a_machine_dependency(self):
        args = types.SimpleNamespace(content_review=ROOT / "tests" / "ground_truth" / "human_review.json")
        result = self.pending_result()
        with patch.dict(os.environ, {"OMNIALE_JUDGE_COMMAND": ""}, clear=False):
            result = MODULE.resolve_pending_review(result, ROOT / "submission-for-test", args,
                                                   TASK_ID, CASE)
        self.assertEqual(result["status"], "infrastructure_error")
        self.assertIsNone(result["score"])


if __name__ == "__main__":
    unittest.main()