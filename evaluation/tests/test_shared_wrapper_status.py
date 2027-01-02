"""Regression tests for the shared machine-evaluation status boundary."""
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "shared_auto_score", ROOT / "evaluation/batch_auto_score.py")
scorer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scorer)


class SharedWrapperStatusTests(unittest.TestCase):
    def test_unavailable_statuses_become_null_infrastructure_results(self):
        statuses = (
            "pending_content_review", "pending_judge",
            "pending_isolated_replay", "pending_semantic_judgments",
            "pending_score", "held", "provisional_diagnostic_only",
            "not_run", "unscorable",
        )
        for status in statuses:
            with self.subTest(status=status):
                result = scorer.normalize_result({
                    "task_id": "fixture", "status": status, "score": 0,
                    "scoring_policy": "fixture-policy",
                })
                self.assertEqual(result["status"], "infrastructure_error")
                self.assertIsNone(result["score"])
                self.assertIsNone(result["passed"])
                self.assertEqual(result["source_status"], status)

    def test_verified_hard_gate_zero_is_preserved(self):
        result = scorer.normalize_result({
            "task_id": "fixture", "status": "hard_gate_failed", "score": 0,
        })
        self.assertEqual(result["status"], "hard_gate_failed")
        self.assertEqual(result["score"], 0)

    def test_historical_unresolved_fixture_requires_strict_formal_guard(self):
        rows = {"criterion": {"value": None, "evidence": "historical fixture"}}
        expected = {"criterion": {"allow_unresolved": True, "score_group": "actual"}}
        # The permissive helper remains available for old fixtures.
        self.assertIsNone(scorer.decisions(rows, expected)["criterion"]["value"])
        with self.assertRaises(scorer.MachineReviewUnavailable):
            scorer.require_complete_observations(rows, context="formal fixture")

    def test_missing_machine_service_never_becomes_zero(self):
        result = scorer.infrastructure_result(
            "fixture", "Gemini service unavailable", source_status="missing_receipt")
        self.assertEqual(result["status"], "infrastructure_error")
        self.assertIsNone(result["score"])
        self.assertEqual(result["source_status"], "missing_receipt")


if __name__ == "__main__":
    unittest.main()
