import hashlib
import tempfile
import unittest
from pathlib import Path

import fitz
from PIL import Image
import io

TESTS = Path(__file__).resolve().parent
import sys
sys.path.insert(0, str(TESTS))
from sports_report import inspect_report
from sport_score import source_bound_review


class KoreaSportsScoringTests(unittest.TestCase):
    def test_equal_baseline_columns_get_independent_pdf_regions(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "columns.pdf"
            doc = fitz.open()
            page = doc.new_page(width=600, height=800)
            for x, shot, color in ((25, 1, (255, 0, 0)), (315, 2, (0, 0, 255))):
                page.insert_text((x, 40), f"1 | {shot} | 00:00:01.000 | A | drive | 1 | 30 | 60 | NA")
                buffer = io.BytesIO()
                Image.new("RGB", (40, 40), color).save(buffer, format="PNG")
                page.insert_image(fitz.Rect(x, 60, x + 220, 220), stream=buffer.getvalue())
            doc.save(path)
            doc.close()
            with fitz.open(path) as opened:
                entries, coverage, _ = inspect_report(opened, {"R1S1", "R1S2"})
            self.assertEqual(set(entries), {"R1S1", "R1S2"})
            self.assertEqual(coverage["usable_contact_images"], 2)
            self.assertNotEqual(entries["R1S1"]["contact_image"],
                                entries["R1S2"]["contact_image"])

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
