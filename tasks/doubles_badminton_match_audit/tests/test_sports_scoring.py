import hashlib
import json
import tempfile
import unittest
from pathlib import Path

import fitz
from PIL import Image

TESTS = Path(__file__).resolve().parent
import sys
sys.path.insert(0, str(TESTS))
from sports_report import fit_inline
from sport_score import source_bound_review
from sports_review import contact_binding, validate, finalize, VISUAL, CLAIMS
from unittest.mock import patch


class IndonesiaSportsScoringTests(unittest.TestCase):
    def test_contact_binding_rejects_unrecognized_revision(self):
        with tempfile.TemporaryDirectory() as folder:
            tests = Path(folder)
            gt = tests / 'ground_truth'
            gt.mkdir()
            contact = gt / 'contact.reviewed.json'
            contact.write_bytes(b'{"contacts": []}')
            frozen = {'contact_truth_sha256': hashlib.sha256(contact.read_bytes()).hexdigest()}
            self.assertTrue(contact_binding(tests, frozen, json.loads(contact.read_bytes())))
            contact.write_bytes(b'{"contacts": [1]}')
            self.assertFalse(contact_binding(tests, frozen, json.loads(contact.read_bytes())))

    def test_judge_envelope_is_complete_and_single_pass(self):
        self.assertEqual(validate({"visual": {}, "audio": {}, "extras": {}}, {}, {}, {}),
                         {"visual": {}, "audio": {}, "extras": {}})
        with self.assertRaises(ValueError):
            validate({"visual": {}, "audio": {}}, {}, {}, {})

    def test_coverage_caps_even_perfect_sample_verdicts(self):
        visual = {f"{category}:{n}": {"value": 1} for category in VISUAL for n in range(24)}
        visual.update({key: {"value": 1} for key in CLAIMS})
        for images, expected in ((662, 100), (0, 97.3)):
            with self.subTest(usable_contact_images=images):
                result = {"objective_metrics": {"shot_appendix": {"count_agreement": 1, "points": 82},
                                                 "audio_events": {}, "scoring_layers": {}}}
                coverage = dict(shots_expected=662, usable_contact_images=images, usable_diagrams=662)
                with patch("sports_review.measure", return_value=dict(matched_pairs=[], points=10)):
                    finalize(result, dict(visual=visual, audio={}, extras={}), {}, coverage, [], [], {})
                self.assertEqual(result["status"], "completed")
                self.assertAlmostEqual(result["score"], expected)

    def test_inline_media_budget_reduces_host_temporary_images(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "large.jpg"
            Image.new("RGB", (1600, 1200), (90, 140, 210)).save(path, quality=96)
            packed, estimate = fit_inline("short prompt", [("image", path)])
            self.assertLessEqual(estimate, 16 * 1024 * 1024)
            self.assertTrue(packed[0][1].is_file())

    def test_aligned_reviewed_contact_truth_is_source_bound(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "match.mp4"
            source.write_bytes(b"locked source")
            digest = hashlib.sha256(source.read_bytes()).hexdigest()
            self.assertIsNotNone(source_bound_review(
                source, {"status": "aligned_reviewed", "source_sha256": digest}
            ))


if __name__ == "__main__":
    unittest.main()
