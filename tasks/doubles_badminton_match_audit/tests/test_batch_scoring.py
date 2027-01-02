"""Offline scoring regressions using synthetic review decisions and events."""
import json
import sys
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS))
from audio_events import candidate_events, measure
from sports_review import CLAIMS, VISUAL, audio_inputs, finalize


RULES = json.loads((TESTS / "legacy_rubric.json").read_bytes())["layers"]["L1"]["audio_events"]
SCHEMA = json.loads((TESTS.parent / "environment/materials/audio_events.schema.json").read_bytes())


def impact(second):
    return dict(seconds=[second], event_type="impact", source="racket", certainty="likely",
                sound="tap", evidence="short tap")


def review(events, refs):
    audio, extras = audio_inputs(events, refs, RULES)
    visual = {f"{category}:R{n}S1": dict(value=1, citation="p1", reason="visible")
              for n in range(1, 25) for category in VISUAL}
    visual.update({key: dict(value=1, citation="p2", reason="R1 attack") for key in CLAIMS})
    return {
        "visual": visual,
        "audio": {
            key: dict(audible=True, same_event=list(unit["candidates"]),
                      same_source=list(unit["candidates"]),
                      citation_seconds=unit["reference"]["seconds"][0], reason="tap")
            for key, unit in audio.items()
        },
        "extras": {key: dict(value=0, citation_seconds=row["seconds"][0], reason="unmatched")
                   for key, row in extras.items()},
    }


class BatchScoringTests(unittest.TestCase):
    def setUp(self):
        self.events = [impact(2520 + 4 * n) for n in range(1, 14)]
        # B07 and B08 straddle the 7/6 split and are within precise timing tolerance.
        self.events[7] = impact(2548.25)
        self.refs = [dict(event, review_id=f"B{n:02d}") for n, event in enumerate(self.events, 1)]

    def score(self, events, response, *, zeros=None, images=662, diagrams=662):
        result = {"objective_metrics": {
            "shot_appendix": {"points": 82, "count_agreement": 1},
            "scoring_layers": {}, "audio_events": {},
        }}
        coverage = dict(shots_expected=662, usable_contact_images=images, usable_diagrams=diagrams)
        finalize(result, response, zeros or {}, coverage, events, self.refs, RULES)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["judge_results"]["fixed_items"], 87)
        return result

    def test_two_confirmed_sources_in_one_batch_cannot_double_credit_one_event(self):
        self.refs[1] = dict(impact(2524.25), review_id="B02")
        events = [impact(2524)]
        response = review(events, self.refs)
        for key in ("audio:B01", "audio:B02"):
            self.assertEqual(response["audio"][key]["same_source"], ["1"])

        measured = measure(events, self.refs, RULES, adjudicated={(0, 0): True, (0, 1): True},
                           record_pairs=True)
        self.assertEqual(measured["matched_pairs"], [(0, 0)])
        self.assertEqual(measured["matched"], 1)
        self.assertAlmostEqual(measured["points"], 5 * 2 / 14 + (2 + 3) / 13)
        metrics = self.score(events, response)["objective_metrics"]["audio_events"]
        self.assertEqual({key: metrics[key] for key in measured}, measured)
        self.assertIn("B02", metrics["missing_reference_ids"])

    def test_shared_candidate_gets_one_match_across_reversed_batches(self):
        events = self.events[:7] + self.events[8:]
        response = review(events, self.refs)
        audio = response["audio"]
        self.assertEqual(audio["audio:B07"]["same_event"], ["7"])
        self.assertEqual(audio["audio:B08"]["same_event"], ["7"])
        # Timing alone prefers B07. Only B08 confirms the shared candidate's source.
        initial = measure(events, self.refs, RULES, record_pairs=True)
        self.assertIn((6, 6), initial["matched_pairs"])
        audio["audio:B07"]["same_source"] = []

        rows = list(audio.items())
        first, second = rows[:7], rows[7:]
        self.assertEqual((first[-1][0], second[0][0]), ("audio:B07", "audio:B08"))
        # Six four-shot batches (three checks per shot), followed by the two claims.
        visual = list(response["visual"].items())
        batches = [visual[i:i + 12] for i in range(0, 72, 12)] + [visual[72:]]
        merged = dict(visual={}, audio=dict(second + first), extras={})
        for batch in reversed(batches):
            merged["visual"].update(batch)
        baseline = self.score(events, response)
        reordered = self.score(events, merged)
        self.assertEqual(reordered, baseline)

        metrics = reordered["objective_metrics"]["audio_events"]
        expected = [(i, i) for i in range(6)] + [(i, i + 1) for i in range(6, 12)]
        self.assertEqual(metrics["matched_pairs"], expected)
        self.assertEqual(metrics["missing_reference_ids"], ["B07"])
        self.assertEqual(metrics["matched"], 12)
        self.assertEqual(metrics["timing_hits"], 12)
        self.assertEqual(metrics["attribution_hits"], 12)
        self.assertAlmostEqual(metrics["f1"], 24 / 25)
        points = 5 * 24 / 25 + (2 + 3) * 12 / 13
        self.assertAlmostEqual(metrics["points"], points)
        self.assertAlmostEqual(reordered["score"], 90 + points)

    def test_global_assignment_maximizes_matches_before_timing(self):
        # Candidate 1 is closest to B07, but candidate 2 cannot reach B08.
        events = [impact(2548), impact(2547.4)]
        response = review(events, self.refs)
        self.assertEqual(response["audio"]["audio:B07"]["same_event"], ["1", "2"])
        self.assertEqual(response["audio"]["audio:B08"]["same_event"], ["1"])
        result = self.score(events, response)
        metrics = result["objective_metrics"]["audio_events"]
        self.assertEqual(metrics["matched_pairs"], [(0, 7), (1, 6)])
        self.assertEqual(metrics["timing_hits"], 1)
        self.assertEqual(metrics["attribution_hits"], 2)
        self.assertAlmostEqual(metrics["points"], 5 * 4 / 15 + (2 + 3 * 2) / 13)

    def test_extra_and_duplicate_remain_false_positives(self):
        rows = [self.events[0], *self.events, impact(2578)]
        events, issues = candidate_events({"events": rows}, SCHEMA, *RULES["window_s"])
        self.assertEqual(issues, [{"event": 2, "reason": "duplicate"}])
        response = review(events, self.refs)
        self.assertEqual(response["audio"]["audio:B02"]["same_event"], ["3"])
        self.assertEqual(set(response["extras"]), {"extra:15"})
        for verdict in (0, 1):
            with self.subTest(extra_verdict=verdict):
                response["extras"]["extra:15"]["value"] = verdict
                result = self.score(events, response)
                self.assertEqual(result["judge_results"]["extra_audio"], response["extras"])
                metrics = result["objective_metrics"]["audio_events"]
                self.assertEqual(metrics["predicted"], 15)
                self.assertEqual(metrics["matched"], 13)
                self.assertAlmostEqual(metrics["precision"], 13 / 15)
                self.assertEqual(metrics["recall"], 1)
                self.assertAlmostEqual(metrics["f1"], 26 / 28)
                points = 5 * 26 / 28 + (2 + 3) * 13 / 15
                self.assertAlmostEqual(metrics["points"], points)
                self.assertAlmostEqual(result["score"], 90 + points)

    def test_fixed_weights_and_perfect_score(self):
        self.assertEqual(VISUAL, {"contact": 8, "source_frame": 3, "position_diagram": 3})
        self.assertEqual(CLAIMS, ("claim-1", "claim-2"))
        self.assertEqual(RULES["points"], {"detection_f1": 5, "timing": 2, "attribution": 3})
        self.assertEqual(RULES["window_s"], [2520, 2580])
        self.assertEqual((RULES["match_point_s"], RULES["timing_point_s"]), (.75, .3))
        self.assertEqual((RULES["match_interval_iou"], RULES["timing_interval_iou"]), (.25, .5))
        result = self.score(self.events, review(self.events, self.refs))
        self.assertEqual(result["objective_metrics"]["audio_events"]["points"], 10)
        self.assertEqual(result["score"], 100)

    def test_local_zeros_keep_24_targets_and_coverage_caps_are_independent(self):
        response = review(self.events, self.refs)
        zeros = {}
        for key in ("contact:R1S1", "source_frame:R1S1", "position_diagram:R1S1", "claim-2"):
            del response["visual"][key]
            zeros[key] = dict(value=0, citation="missing", reason="no evidence")

        for images, diagrams, frame_share, diagram_share in (
            (662, 662, 23 / 24, 23 / 24),
            (331, 662, 1 / 2, 23 / 24),
            (662, 0, 23 / 24, 0),
        ):
            with self.subTest(images=images, diagrams=diagrams):
                result = self.score(self.events, response, zeros=zeros, images=images, diagrams=diagrams)
                judged = result["judge_results"]
                self.assertEqual(judged["local_zeros"], 4)
                self.assertEqual(judged["visual"], {**response["visual"], **zeros})
                self.assertEqual(len(judged["visual"]), 74)
                layers = result["objective_metrics"]["scoring_layers"]
                contact = 8 * 23 / 24
                report = 3 * frame_share + 3 * diagram_share + 2 + 1
                self.assertEqual(layers["details"], dict(
                    contact=contact, source_frame=3 * frame_share, position_diagram=3 * diagram_share,
                    counts=2, tactical_evidence=1))
                self.assertAlmostEqual(layers["contact_points"], contact)
                self.assertAlmostEqual(layers["report_points"], report)
                self.assertAlmostEqual(result["score"], .9 * (82 + contact + report) + 10)


if __name__ == "__main__":
    unittest.main()
