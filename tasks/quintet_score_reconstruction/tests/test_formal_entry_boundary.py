"""Formal output boundary checks. These do not run a judge or score media."""
import unittest

import evaluator


class FormalEntryBoundaryTests(unittest.TestCase):
    def test_pending_judge_is_classified_as_infrastructure_error(self):
        result = evaluator.normalize({"status": "pending_judge", "score": None})
        self.assertEqual(result["status"], "infrastructure_error")
        self.assertIsNone(result["score"])

    def test_only_public_statuses_are_accepted(self):
        for status, score in (("evaluated", 98.7), ("hard_gate_failed", 0), ("infrastructure_error", None)):
            with self.subTest(status=status):
                self.assertEqual(evaluator.normalize({"status": status, "score": score})["status"], status)

    def test_no_unresolved_or_range_as_final_score(self):
        for result in [dict(status="evaluated", score=None),
                       dict(status="evaluated", score=90, bounds=[80, 90]),
                       dict(status="hard_gate_failed", score=1),
                       dict(status="evaluated", score=float("nan"))]:
            with self.subTest(result=result), self.assertRaises(ValueError):
                evaluator.normalize(result)
        result = evaluator.normalize(dict(status="evaluated", score=88.7, pending=[2]))
        self.assertEqual(result["status"], "infrastructure_error")
        self.assertIsNone(result["score"])


if __name__ == "__main__":
    unittest.main()
