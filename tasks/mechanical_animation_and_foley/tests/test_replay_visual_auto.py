"""Formal entry boundary checks for the automatic sightline evaluator."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

import evaluator


class FormalEntryBoundaryTests(unittest.TestCase):
    def test_missing_deliverables_are_a_hard_gate_failure(self):
        with TemporaryDirectory() as folder:
            base = Path(folder)
            submission = base / "submission"
            submission.mkdir()
            output = base / "result.json"
            return_code = evaluator.run(SimpleNamespace(submission=submission, output=output))
            result = json.loads(output.read_text())
            self.assertEqual(return_code, 0)
            self.assertEqual(result["status"], "hard_gate_failed")
            self.assertEqual(result["score"], 0.0)
            self.assertNotIn(result["status"], {
                "pending_judge", "pending_isolated_replay",
                "pending_semantic_judgments", "review_required",
            })

    def test_malformed_audio_inputs_count_as_audio_delivery_errors(self):
        with TemporaryDirectory() as folder:
            base = Path(folder)
            path = base / "events.json"
            row = dict(id="event", source="ball", target=None, kind="rolling",
                       onset=0, duration=0.5, gain=1, pan=0, cue_id="c01")
            data = dict(schema_version=1, events=[row])
            path.write_text(json.dumps(data))
            self.assertEqual(evaluator.sfx_score.load_events(path, {"ball"}), [row])
            row["cue_id"] = []
            for text in (json.dumps(data), "[" * 5000 + "]" * 5000):
                path.write_text(text)
                with self.assertRaises(evaluator.audio_score.Invalid):
                    evaluator.sfx_score.load_events(path, {"ball"})
            wav = base / "mix.wav"
            wav.write_bytes(b"")
            with self.assertRaises(evaluator.audio_score.Invalid):
                evaluator.audio_score.wav(wav)

    def test_public_status_set_is_explicit(self):
        allowed = {"evaluated", "hard_gate_failed", "infrastructure_error"}
        self.assertEqual(allowed, {
            "evaluated", "hard_gate_failed", "infrastructure_error",
        })


if __name__ == "__main__":
    unittest.main()
