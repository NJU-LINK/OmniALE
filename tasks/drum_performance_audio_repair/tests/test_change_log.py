import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import delivery_checks as dc
import evaluator


class ChangeLogTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.schema = dc.strict_json(dc.CHANGES_SCHEMA)
        interval = {"start_s": 3.12, "end_s": 6.20}
        self.repair = {
            "id": "E1", "modified_intervals": [interval], "diagnosis": "wrong beat",
            "foley_method": "same kit", "sources": [], "uncertainties": [],
        }
        self.data = {
            "schema_version": "2.0", "time_reference": "test_video_seconds",
            "actual_modified_intervals": [interval], "repairs": [self.repair],
            "uncertainties": [],
        }

    def read(self):
        (self.root / "changes.json").write_text(json.dumps(self.data), encoding="utf-8")
        return dc.read_changes(self.root, self.schema, None, 10, 1)

    def test_missing_prose_does_not_block_measurement_or_hide_schema_error(self):
        for record, field in ((self.repair, "diagnosis"), (self.repair, "foley_method"),
                              (self.repair, "uncertainties"), (self.data, "uncertainties")):
            with self.subTest(field=field):
                original = record.pop(field)
                self.assertEqual(self.read(), self.data)
                with self.assertRaises(ValueError):
                    dc.schema_check(self.data, self.schema, self.schema)
                record[field] = original

    def test_scoring_uses_valid_intervals_despite_logged_prose_error(self):
        self.repair["diagnosis"] = ""
        self.read()
        checks = dc.check(self.root, {"mode": "drum", "required": ["changes.json"]})
        self.assertTrue(evaluator.check_ok(checks, "change_log_measurement_inputs"))
        self.assertFalse(evaluator.check_ok(checks, "change_log_schema_and_intervals"))
        # Supply a verified MP4 with a measured edit in E1. A valid interval
        # must still reach the timing scorer when the full schema check fails.
        edits = dict.fromkeys(dc.REGIONS)
        edits["E1"] = (150000, 297600)
        for key in ("required:repaired.mp4", "media:repaired.mp4", "audible_soundtrack"):
            checks["checks"].append({"check": key, "status": "ok"})
        checks["checks"].append({"check": "mp4_normal_region_preservation", "status": "ok",
                                 "detail": {"edited_sample_frames": edits}})
        args = SimpleNamespace(submission=self.root, output=self.root.parent / (self.root.name + ".json"))
        self.addCleanup(args.output.unlink, missing_ok=True)
        with patch.object(evaluator, "measure_sync", return_value={"regions": {"E1": {"score": 12}}}):
            result = evaluator.evaluate_submission(args, None, checks)
        self.assertEqual(result["components"]["performance_match"], 12)

    def test_bad_evidence_still_blocks_measurement(self):
        self.repair["diagnosis"] = ""
        for field, value in (
            ("modified_intervals", [{"start_s": 2, "end_s": 6.2}]),
            ("modified_intervals", []),
            ("id", "E9"),
            ("sources", [{"path": "output/assets/../x.wav", "start_s": 0, "end_s": 1}]),
            ("sources", [{"path": "materials/test_corrupted.wav", "start_s": 0, "end_s": 88}]),
        ):
            with self.subTest(field=field, value=value):
                old = self.repair[field]
                self.repair[field] = value
                with self.assertRaises(ValueError):
                    self.read()
                self.repair[field] = old

    def test_extra_keys_do_not_block_measurement_and_still_fail_strict_schema(self):
        self.data["summary"] = "extra top-level note"
        self.repair["notes"] = "extra repair note"
        self.repair["modified_intervals"][0]["label"] = "extra interval note"
        self.read()
        checks = dc.check(self.root, {"mode": "drum", "required": ["changes.json"]})
        self.assertTrue(evaluator.check_ok(checks, "change_log_measurement_inputs"))
        self.assertFalse(evaluator.check_ok(checks, "change_log_schema_and_intervals"))

    def test_invalid_inputs_still_emit_failed_schema_check(self):
        self.repair["modified_intervals"] = [{"start_s": 2, "end_s": 6.2}]
        (self.root / "changes.json").write_text(json.dumps(self.data), encoding="utf-8")
        checks = dc.check(self.root, {"mode": "drum", "required": ["changes.json"]})
        by_name = {row["check"]: row for row in checks["checks"]}
        self.assertEqual(by_name["change_log_measurement_inputs"]["status"], "fail")
        self.assertEqual(by_name["change_log_schema_and_intervals"]["status"], "fail")

    def test_source_duration_rounding_within_1ms_allowed(self):
        from fractions import Fraction

        assets = self.root / "assets"
        assets.mkdir()
        clip = assets / "foley_E2.wav"
        clip.write_bytes(b"stub")
        exact = Fraction(156961, 48000)
        with patch.object(dc, "source_duration", return_value=exact):
            for end_s in (round(float(exact), 6), round(float(exact), 3)):
                with self.subTest(end_s=end_s):
                    self.repair["sources"] = [{"path": "output/assets/foley_E2.wav", "start_s": 0.0, "end_s": end_s}]
                    self.assertEqual(self.read(), self.data)
            self.repair["sources"] = [{"path": "output/assets/foley_E2.wav", "start_s": 0.0, "end_s": round(float(exact) + 0.002, 6)}]
            with self.assertRaises(dc.CandidateError):
                self.read()


if __name__ == "__main__":
    unittest.main()
