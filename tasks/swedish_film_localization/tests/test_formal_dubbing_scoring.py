"""Regression tests for the reviewed-truth, fully automatic dubbing scorer."""
import importlib
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
scoring = importlib.import_module("dub16_scoring")
legacy = importlib.import_module("evaluator_legacy")
sys.path.pop(0)


class FormalDubbingScoringTests(unittest.TestCase):
    def setUp(self):
        self.checklist = {"items": [{
            "id": "criterion-1", "score_group": "content", "allow_unresolved": True,
        }]}
        self.reference = {
            "status": "verified",
            "review_evidence": "Independent reviewed truth receipt",
            "source_sha256": "source-hash",
            "roles": {"RoleA": [
                {"start": 0.0, "end": 1.0}, {"start": 2.0, "end": 3.0},
            ]},
        }
        self.config = {"model_sha256": "model-hash", "source_sha256": "source-hash"}

    def test_formal_review_requires_boolean_verdict(self):
        with self.assertRaisesRegex(ValueError, "true or false"):
            scoring.aggregate_review(self.checklist, {
                "criterion-1": {"value": None, "evidence": "The old fixture left this unresolved."},
            })

    def test_formal_review_counts_false_as_false(self):
        review = scoring.aggregate_review(self.checklist, {
            "criterion-1": {"value": False, "evidence": "0:01.00 candidate line is absent."},
        })
        self.assertTrue(review["complete"])
        self.assertEqual(review["groups"]["content"]["no"], 1)
        self.assertEqual(review["groups"]["content"]["unresolved"], 0)

    def test_explicit_absent_role_is_zero(self):
        receipt = {
            "model_sha256": "model-hash", "source_sha256": "source-hash",
            "reference_sha256": "reference-hash", "evidence": "Reviewed role receipt",
            "roles": {"RoleA": {"status": "absent", "evidence": "No usable candidate stem for RoleA."}},
        }
        self.assertEqual(scoring.fidelity_fraction(self.config, receipt, self.reference, "reference-hash"), 0.0)

    def test_unresolved_role_is_invalid(self):
        receipt = {
            "model_sha256": "model-hash", "source_sha256": "source-hash",
            "reference_sha256": "reference-hash", "evidence": "Reviewed role receipt",
            "roles": {"RoleA": {"status": "unresolved", "evidence": "The old role probe was inconclusive."}},
        }
        with self.assertRaisesRegex(ValueError, "invalid role status"):
            scoring.fidelity_fraction(self.config, receipt, self.reference, "reference-hash")

    def test_unresolved_group_cannot_be_scored(self):
        rubric = {"scoring": {
            "weights": {"voice": 25, "content": 1},
            "scored_items_by_group": {"content": 1},
            "technical_groups": {}, "window_review": {},
            "voice_fidelity": {"model_sha256": scoring.CAM_SHA256,
                               "source_sha256": "source-hash",
                               "continuity_points": 15, "points": 10},
        }}
        review = {"complete": True,
                  "groups": {"content": {"yes": 0, "no": 0, "unresolved": 1}},
                  "window_groups": {}}
        objective = {"voice": {
            "model_sha256": scoring.CAM_SHA256, "evidence": "Pinned CAM++ receipt",
            "consistency": [6, 6], "distinction": [4, 4],
            "fidelity": {"model_sha256": scoring.CAM_SHA256,
                         "source_sha256": "source-hash",
                         "reference_sha256": "reference-hash",
                         "evidence": "Reviewed fidelity receipt",
                         "roles": {"RoleA": {"status": "absent",
                                                "evidence": "Explicitly reviewed absence."}}},
        }, "technical_gates": {}}
        with self.assertRaisesRegex(ValueError, "unresolved"):
            scoring.component_scores(rubric, review, {}, objective,
                                     self.reference, "reference-hash")

    def test_invalid_scoring_input_is_infrastructure_error(self):
        result = legacy.finish([], {}, ["Invalid null verdict"])
        self.assertEqual(result["status"], "infrastructure_error")
        self.assertIsNone(result["score"])

    def test_historical_entrypoints_and_fixtures_remain(self):
        self.assertTrue((ROOT / "tests/evaluator_legacy.py").is_file())
        fixture = ROOT / "tests/calibration_samples/empty_output.json"
        self.assertTrue(fixture.is_file())
        self.assertEqual(json.loads(fixture.read_text(encoding="utf-8"))["task_id"], ROOT.name)


if __name__ == "__main__":
    unittest.main()
