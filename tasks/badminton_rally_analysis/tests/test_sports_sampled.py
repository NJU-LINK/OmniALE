"""Offline regressions for shot coverage, the request bound, and receipt recovery."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import fitz

TESTS = Path(__file__).resolve().parent
TASK = TESTS.parent
sys.path.insert(0, str(TASK.parents[1] / "evaluation"))
import sports_sampled as scoring
from audio_events import measure
from sport_score import COUNT_CATEGORIES, score_appendix
from sports_report import inspect_report
import batch_auto_score as adapter


def image_stream(n):
    # Each synthetic image has different pixels, even though its placement is identical.
    rgb = (n % 256, n // 256, 120)
    return b"P6\n160 90\n255\n" + bytes(rgb) * (160 * 90)


def make_pdf(path, ids, *, duplicate=False):
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((30, 35), "Tactical observation 1: R1 supports example one.")
    page.insert_text((30, 55), "Tactical observation 2: R2 supports example two.")
    for n, key in enumerate(ids, 1):
        if n % 2:
            page = doc.new_page()
        top = 20 if n % 2 else 405
        rally, shot = key[1:].split("S")
        page.insert_text((25, top + 20), f"{rally} | {shot} | 00:06:06.833 | A | drive | 1 | 11005 | 11020 | NA")
        page.insert_text((25, top + 35), f"POS {key} | A=(10,11) | B=(20,21) | C=(30,31) | D=(50,51)")
        page.insert_image(fitz.Rect(25, top + 42, 185, top + 132), stream=image_stream(1 if duplicate else n))
        for y in (0, 15, 30):
            page.draw_rect(fitz.Rect(210, top + 45 + y, 255, top + 60 + y))
    doc.save(path)
    doc.close()


class SampledSportsTests(unittest.TestCase):
    def setUp(self):
        self.batches, self.contacts = scoring.sample_batches(TESTS)
        self.all_ids = list(self.contacts)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.sub = self.root / "submission"
        self.sub.mkdir()
        self.out = self.root / "private"
        self.out.mkdir()
        self.pdf = self.sub / "match_report.pdf"

    def test_frozen_strata_and_private_mount(self):
        self.assertEqual([len(b) for b in self.batches], [4] * 6)
        self.assertEqual(len({key for batch in self.batches for key in batch}), 24)
        manifest = scoring.read(TASK / "environment/candidate-mounts.json")
        self.assertIn("tests", manifest["private_directories"])
        self.assertFalse(any(m["source"].startswith("tests/") for m in manifest["stage_one"]["mounts"]))

    def test_coverage_detects_shared_photos_without_losing_distinct_diagrams(self):
        make_pdf(self.pdf, self.all_ids[:2], duplicate=True)
        with fitz.open(self.pdf) as doc:
            entries, coverage, _ = inspect_report(doc, set(self.all_ids[:3]))
        self.assertEqual(len(entries), 2)
        self.assertEqual(coverage["usable_contact_images"], 0)
        self.assertEqual(coverage["usable_diagrams"], 2)
        self.assertEqual(len(coverage["repeated_contact_ids"]), 2)
        self.assertEqual(coverage["missing_contact_ids"], self.all_ids[2:3])

    def test_count_reconciliation_compares_valid_unique_rows(self):
        labels = scoring.read(TESTS / "ground_truth/source_labels/upstream_shots.json")
        shot = "1 | 1 | 00:06:06.833 | A | drive | 1 | 11005 | 11020 | NA"
        count_lines = "\n".join(f"COUNT | {category} | " + ("1 | 1 | 0 | 0 | 0" if category == "drive" else "0 | 0 | 0 | 0 | 0") for category in COUNT_CATEGORIES)
        self.assertEqual(score_appendix(shot + "\n" + count_lines, labels)["count_agreement"], 1)
        self.assertEqual(score_appendix(shot + "\n" + shot + "\n" + count_lines, labels)["count_agreement"], .9)
        extra = "\nCOUNT | drive | bad"
        self.assertEqual(score_appendix(shot + "\n" + count_lines + extra, labels)["count_agreement"], .9)

    @staticmethod
    def fake_media(source, path, *args, **kwargs):
        path.write_bytes(path.name.encode())
        return path

    @staticmethod
    def decisions(prompt, media, binding):
        units = json.loads(prompt.split("\nEvaluator evidence bindings as JSON:\n", 1)[1])
        if "reference" in next(iter(units.values())):
            return {"audio": {key: {"same_event": list(row["candidates"]),
                                     "same_source": list(row["candidates"]),
                                     "reason": "Same audible event at the listed absolute time."}
                              for key, row in units.items()}}
        return {"decisions": {key: {"value": 1, "citation": row["allowed_citations"][0],
                                     "reason": "Supports the claim in R1 and R2"}
                              for key, row in units.items()}}

    def fake_run(self, judge, binding=None, *, with_audio=True):
        refs = scoring.read(TESTS / "ground_truth/audio_events.reviewed.json")["events"]
        events = [{k: row[k] for k in ("event_type", "seconds", "source", "sound", "certainty", "evidence")}
                  for row in refs] if with_audio else []
        if events:
            events[0].update(sound="A sharp pop from contact with the shuttle", source="racket hitting the shuttle")
        adapter.write(self.sub / "audio_events.json", {"events": events})
        initial = {"objective_metrics": {"shot_appendix": {"points": 82, "count_agreement": 1},
                                         "audio_events": {"points": 10}, "scoring_layers": {}}}
        stats = {"requests": 0, "reused_batches": 0, "vlm_decisions": 0}
        with patch.object(scoring, "frame", self.fake_media), patch.object(scoring, "clip", self.fake_media):
            result = scoring.score(TASK, self.sub, self.out, initial, binding or {"submission": "one"},
                                   decide=judge, write=adapter.write, stats=stats)
        return result, stats

    def test_complete_score_recovery_and_receipt_invalidation(self):
        make_pdf(self.pdf, self.all_ids)
        # Batches run concurrently; the third request need not be batch 03.
        target = f"contact:{self.batches[2][0]}"

        def broken_once(prompt, media, binding):
            if target in json.loads(prompt.split("\nEvaluator evidence bindings as JSON:\n", 1)[1]):
                return {"decisions": {"unbound": {"value": True}}}
            return self.decisions(prompt, media, binding)

        first, counts = self.fake_run(broken_once)
        self.assertEqual(first["status"], "infrastructure_error")
        self.assertIsNone(first["score"])
        self.assertEqual(counts["requests"], 8)
        self.assertEqual(list(first["pending_review_batches"]), ["batch-03"])
        final, counts = self.fake_run(self.decisions)
        self.assertEqual(final["score"], 100)
        self.assertEqual((counts["requests"], counts["reused_batches"], counts["vlm_decisions"]), (1, 7, 74))
        self.assertEqual(counts["audio_groups"], 28)
        self.assertEqual(final["objective_metrics"]["audio_events"]["semantic_review"], "validated")
        receipt = self.out / scoring.POLICY / "batch-04.json"
        data = scoring.read(receipt)
        del data["response_sha256"]
        adapter.write(receipt, data)
        final, counts = self.fake_run(self.decisions)
        self.assertEqual(counts["requests"], 1)
        self.assertEqual(final["score"], 100)
        _, counts = self.fake_run(self.decisions, {"submission": "modified"})
        self.assertEqual((counts["requests"], counts["reused_batches"], counts["vlm_decisions"]), (8, 0, 74))

    def test_invalid_audio_receipt_only_retries_audio(self):
        make_pdf(self.pdf, self.all_ids)

        def broken_audio(prompt, media, binding):
            if any(path.suffix == ".m4a" for _, path in media):
                return {"audio": {}}
            return self.decisions(prompt, media, binding)

        result, _ = self.fake_run(broken_audio)
        self.assertIsNone(result["score"])
        self.assertEqual(list(result["pending_review_batches"]), ["audio"])
        result, counts = self.fake_run(self.decisions)
        self.assertEqual(result["score"], 100)
        self.assertEqual((counts["requests"], counts["reused_batches"]), (1, 7))

    def test_audio_semantics_subject_to_time_and_one_to_one_assignment(self):
        settings = scoring.read(TESTS / "legacy_rubric.json")["layers"]["L1"]["audio_events"]
        ref = {"event_type": "impact", "seconds": [2520.36], "source": "球拍击球"}
        candidate = {**ref, "source": "racket contacting the shuttle"}
        far = {**candidate, "seconds": [2540]}
        self.assertEqual(measure([candidate], [ref], settings)["attribution_hits"], 0)
        self.assertEqual(measure([candidate], [ref], settings, adjudicated={(0, 0): True})["points"], 10)
        self.assertEqual(measure([candidate], [ref], settings, adjudicated={(0, 0): False})["points"], 7)
        self.assertEqual(measure([candidate], [ref], settings, adjudicated={})["matched"], 0)
        self.assertEqual(measure([far], [ref], settings, adjudicated={(0, 0): True})["matched"], 0)
        self.assertEqual(measure([candidate], [ref, ref], settings,
                                 adjudicated={(0, 0): True, (0, 1): True})["matched"], 1)
        self.assertEqual(measure([candidate], [{**ref, "source": "unknown"}], settings,
                                 adjudicated={(0, 0): True})["attribution_hits"], 0)

    def test_missing_evidence_keeps_sample_denominator_and_allows_no_judge(self):
        doc = fitz.open()
        doc.new_page()
        doc.save(self.pdf)
        doc.close()
        final, counts = self.fake_run(lambda *args: self.fail("Missing evidence must not invoke Judge"), with_audio=False)
        self.assertEqual(counts["requests"], 0)
        detail = final["objective_metrics"]["scoring_layers"]["details"]
        self.assertEqual(detail, {"contact": 0, "source_frame": 0, "position_diagram": 0,
                                  "tactical_evidence": 0, "counts": 2})

    def test_bool_and_unbound_positive_tactical_citation_are_rejected(self):
        units = {"claim-1": {"category": "tactical_evidence", "allowed_citations": ["p1"],
                             "passages": [{"page": 1, "rallies": [1]}], "rallies_with_source": [1]}}
        for value, citation, reason in ((True, "p1", "R1"), (1, "p3", "R1"), (1, "p1", "R50")):
            with self.assertRaises(ValueError):
                scoring.validate({"decisions": {"claim-1": {"value": value, "citation": citation,
                                                          "reason": reason}}}, units)


if __name__ == "__main__":
    unittest.main()
