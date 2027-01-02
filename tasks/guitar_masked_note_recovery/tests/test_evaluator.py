"""Exercise the release key and deterministic perturbations without copying answers into Git."""
import argparse
from decimal import Decimal
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import evaluator as ev

sys.path.insert(0, str(ev.HERE.parent / "organizer"))
from build_reference import group_attacks

CASES = ev.HERE / "calibration_samples" / "cases.json"


def perturb(reference, case):
    rows = json.loads(reference)["events"]
    for row in rows:
        t, pitches = Decimal(str(row["start_sec"])), row["pitches"]
        if case in {"plus_50ms", "minus_50ms", "plus_50_1ms"}:
            shift = {"plus_50ms": "0.05", "minus_50ms": "-0.05", "plus_50_1ms": "0.0501"}[case]
            row["start_sec"] = float(t + Decimal(shift))
        elif case == "single_wrong" and len(pitches) == 1:
            pitches[0] = (pitches[0] + 1) % 128
        elif case == "multi_missing_one" and len(pitches) > 1:
            pitches.pop()
        elif case == "reverse_order":
            pitches.reverse()
        if case in {"onsets_only", "empty_template"}:
            row["pitches"] = []
        if case in {"pitches_only", "empty_template"}:
            row["start_sec"] = None
    if case == "reverse_order":
        rows.reverse()
    if case == "missing_event":
        rows.pop()
    return {"events": rows}


class ReleaseTest(unittest.TestCase):
    reference_dir = ev.HERE / "ground_truth"
    results = []

    @classmethod
    def setUpClass(cls):
        ev.load_reference(cls.reference_dir)
        cls.reference = (cls.reference_dir / "events.json").read_bytes()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / "submitted"
        self.root.mkdir()
        self.file = self.root / ev.NAME

    def evaluate(self, doc):
        self.file.write_bytes(doc if isinstance(doc, bytes) else json.dumps(doc).encode())
        return ev.evaluate(self.root, self.reference_dir)

    def test_calibration(self):
        for case in json.loads(CASES.read_bytes()):
            with self.subTest(case=case["id"]):
                result = self.evaluate(perturb(self.reference, case["id"]))
                self.assertEqual(result["status"], case.get("status", "score_complete"))
                self.assertEqual(result["score"], case["score"])
                self.assertIsNone(result["passed"])
                self.results.append({"id": case["id"], "status": result["status"],
                                     "score": result["score"],
                                     "correct": {k: v["correct"] for k, v in result["components"].items()}})

    def test_reference_only_buckets(self):
        doc = json.loads(self.reference)
        for row in doc["events"]:
            pitches = row["pitches"]
            row["pitches"] = [pitches[0]] if len(pitches) > 1 else [pitches[0], 0]
        result = self.evaluate(doc)
        self.assertEqual(result["score"], 20)
        self.assertEqual(result["components"]["single_pitch"]["total"], 47)
        self.assertEqual(result["components"]["multi_pitch"]["total"], 16)

    def test_extra_pitch_and_no_partial_credit(self):
        doc = json.loads(self.reference)
        chord = next(row for row in doc["events"] if len(row["pitches"]) == 4)
        chord["pitches"].append(1)
        self.assertEqual(self.evaluate(doc)["score"], 100 - 50 / 16)
        chord["pitches"] = chord["pitches"][:3]
        self.assertEqual(self.evaluate(doc)["score"], 100 - 50 / 16)
        chord["start_sec"] = 0
        self.assertAlmostEqual(self.evaluate(doc)["score"], 100 - 50 / 16 - 20 / 63)

    def test_no_rematch(self):
        doc = json.loads(self.reference)
        left, right = doc["events"][:2]
        left["event_id"], right["event_id"] = right["event_id"], left["event_id"]
        result = self.evaluate(doc)
        self.assertEqual([c["correct"] for c in result["components"].values()], [61, 46, 15])

    def test_grouping(self):
        rows = [(Decimal(t), p) for t, p in [("0", 50), ("0.08", 53),
                                              ("0.16", 58), ("0.26", 50)]]
        self.assertEqual(group_attacks(rows), [(Decimal(0), {50, 53, 58}), (Decimal("0.26"), {50})])

    def test_malformed(self):
        for data in (b"", b"{}", b"\xff", b"[]", b"\xef\xbb\xbf" + self.reference,
                     b" " * (ev.LIMIT + 1), b"[" * 1500, self.reference + b"[]",
                     self.reference.replace(b'"events":', b'"events": [], "events":', 1)):
            self.assertEqual(self.evaluate(data)["status"], "hard_gate_failed")
        for change in ({"pitches": [True]}, {"pitches": [61.2]}, {"pitches": [40, 40]},
                       {"pitches": [128]}, {"pitches": [-1]}, {"event_id": []},
                       {"event_id": "E1_02"}, {"event_id": "X"}, {"extra": None},
                       {"start_sec": "5"}, {"start_sec": True}, {"start_sec": float("nan")},
                       {"start_sec": float("inf")}, {"start_sec": 125}, {"start_sec": -1}):
            with self.subTest(change=change):
                doc = json.loads(self.reference)
                doc["events"][0].update(change)
                self.assertEqual(self.evaluate(doc)["status"], "hard_gate_failed")

    def test_file_boundary(self):
        self.assertEqual(ev.evaluate(self.root, self.reference_dir)["score"], 0)
        self.file.write_bytes(self.reference)
        extra = self.root / "extra"
        extra.mkdir()
        self.assertEqual(ev.evaluate(self.root, self.reference_dir)["score"], 0)
        extra.rmdir()
        backup = self.base / "linked"
        backup.hardlink_to(self.file)
        self.assertEqual(ev.evaluate(self.root, self.reference_dir)["score"], 0)

    def test_key_failure(self):
        self.file.write_bytes(self.reference)
        for data in (None, b"{}"):
            if data is not None:
                (self.base / "events.json").write_bytes(data)
            result = ev.evaluate(self.root, self.base)
            self.assertEqual(result["status"], "infrastructure_error")
            self.assertIsNone(result["score"])

    def test_cli(self):
        self.file.write_bytes(self.reference)
        report = self.base / "eval_result.json"
        def run(path):
            return subprocess.run([sys.executable, "-B", str(ev.HERE / "evaluator.py"),
                                   "--submission", str(self.root), "--reference-dir",
                                   str(self.reference_dir), "--output", str(path)],
                                  capture_output=True).returncode
        self.assertNotEqual(run(self.root / "score.json"), 0)
        self.assertEqual(run(report), 0)
        self.assertNotEqual(run(report), 0)
        self.assertEqual(json.loads(report.read_bytes())["score"], 100)

    def test_contract(self):
        rubric = json.loads((ev.HERE / "rubric.yaml").read_bytes())
        self.assertEqual({r["id"]: (r["points"], r["denominator"]) for r in rubric["components"]},
                         ev.METRICS)
        self.assertEqual(rubric["version"], ev.REVISION)
        self.assertEqual(rubric["components"][0]["tolerance_ms"], ev.TOLERANCE * 1000)
        materials = ev.HERE.parent / "environment" / "materials"
        template = (materials / "events.template.json").read_bytes()
        self.assertEqual(self.evaluate(template)["score"], 0)
        schema = json.loads((materials / "reconstructed_notes.schema.json").read_bytes())
        ids = schema["properties"]["events"]["items"]["properties"]["event_id"]["enum"]
        self.assertEqual(ids, list(ev.IDS))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference-dir", type=Path, default=ReleaseTest.reference_dir)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    ReleaseTest.reference_dir = args.reference_dir.resolve()
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(ReleaseTest)
    outcome = unittest.TextTestRunner(verbosity=2).run(suite)
    if outcome.wasSuccessful() and args.report:
        with args.report.open("x", encoding="utf-8", newline="\n") as stream:
            json.dump({"scoring_revision": ev.REVISION, "tests": outcome.testsRun,
                       "calibration": ReleaseTest.results}, stream, indent=2)
            stream.write("\n")
    raise SystemExit(0 if outcome.wasSuccessful() else 1)
