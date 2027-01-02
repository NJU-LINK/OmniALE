"""Regression checks for the two dubbing tasks on the evaluator host."""
import hashlib
import json
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import auto_score_measurements as m
import batch_auto_score as z


class DubbingTests(unittest.TestCase):
    def test_registered_scorers_and_groups(self):
        for name in ("dual_mix_mandarin_dubbing", "swedish_film_localization"):
            p = Path(__file__).resolve().parents[1] / "tasks" / name / "tests"
            policy = json.loads((p / "legacy_rubric.json").read_text())["scoring"]
            for rel, expected in policy["certification_inputs"].items():
                self.assertEqual(hashlib.sha256((p / rel).read_bytes()).hexdigest(), expected, rel)
            items = json.loads((p / "judge_prompts/checklist.json").read_text())["items"]
            groups = {q["id"][5:]: q["measurement_keys"] for q in items if q["id"].startswith("spec.")}
            self.assertEqual(groups, policy["technical_groups"])
            self.assertEqual(len(groups), 10)

    def test_silent_intersection_and_short_intersection(self):
        x = np.zeros(6 * 48000, dtype=np.float32)
        x[:48000] = .1
        intervals = {"a": [(0., 2.)]}
        for start, end in [(1., 2.), (0., .9)]:
            refs = {"x": [dict(start=start, end=end)]}
            self.assertEqual(m.match_dub_roles(refs, intervals, {"a": "a"}, {"a": x}), {})

    def test_one_to_one(self):
        refs = {r: [dict(start=0., end=2.)] for r in ("a", "b")}
        match = m.match_dub_roles(refs, {"a": [(0., 2.)]}, {"a": "A"}, {"a": np.ones(192000)})
        self.assertEqual(list(match), ["a"])

    def test_distinct_windows(self):
        rows = [(2, 3), (1, 2), (1, 2), (1, 2.5), (4, 4.9)]
        self.assertEqual(m.independent_windows(rows), [(1, 2), (2, 3)])

    def test_media_errors_are_not_swallowed(self):
        exc = subprocess.CalledProcessError(1, ["ffmpeg"], stderr=b"bad input")
        with patch.object(m, "audio", side_effect=m.MediaMeasurementError("ffmpeg", "mix.wav", exc)) as func:
            with self.assertRaises(m.MediaMeasurementError) as issue:
                m.mobile_limiter_audio("mix.wav", 0.)
            self.assertEqual(issue.exception.details["stderr"], "bad input")
            self.assertEqual(func.call_count, 1)

    def test_adjudication_is_not_an_invalid_response(self):
        item = {"S001.actual": {"allow_unresolved": True, "score_group": "actual", "source_id": "S001"}}
        row = {"S001.actual": {"value": None, "evidence": "Overlapping voices at 3.1s"}}
        self.assertIsNone(z.decisions(row, item)["S001.actual"]["value"])
        with self.assertRaises(ValueError):
            z.decisions({"S001.actual": {"evidence": "missing verdict"}}, item)
        with self.assertRaises(ValueError):
            z.decisions(row, {"S001.actual": {"allow_unresolved": False}})


if __name__ == "__main__":
    unittest.main()
