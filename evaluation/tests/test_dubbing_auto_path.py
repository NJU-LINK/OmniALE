"""Offline tests for the two automatic dubbing paths."""
import json
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import auto_score_evidence as evidence
import batch_auto_score as scorer
import auto_score_measurements as measurements


class DubbingAutomaticPathTests(unittest.TestCase):
    def test_gate_units_are_disjoint_and_bounded(self):
        root = Path(__file__).resolve().parents[2] / "tasks" / "swedish_film_localization" / "tests"
        checklist = json.loads((root / "judge_prompts/checklist.json").read_text())
        precision = json.loads((root / "judge_prompts/precision_groups.json").read_text())["groups"]
        items = {}
        for item in checklist["items"]:
            if item.get("reference_excluded") or item.get("modality") == "measurements":
                continue
            item = dict(item)
            if item.get("precision_group") in {row["id"] for row in precision}:
                row = next(row for row in precision if row["id"] == item["precision_group"])
                item["movie_windows"] = row["movie_windows"]
                item["precision_reference"] = row
            items[item["id"]] = item
        units = list(evidence._dub_jobs(items, 720))
        seen = []
        for selected, windows in units:
            self.assertLessEqual(len(windows), 5)
            self.assertLessEqual(sum(end - start for start, end in windows), 42.1)
            seen.extend(selected)
            for key, item in selected.items():
                if "gate" in item:
                    self.assertIn("gate_parent", item)
                    self.assertRegex(key, r"^18-(audio|visual)-1\.window-\d{2}$")
        self.assertEqual(len(seen), len(set(seen)))
        normalized = {item.get("gate_parent", key) for unit in units for key, item in unit[0].items()}
        self.assertEqual(normalized, set(items))

    def test_unresolved_policy_is_explicit_per_task(self):
        selected = {
            "x": {"score_group": "planned", "allow_unresolved": True},
        }
        row = {"x": {"value": None, "evidence": "Original speech is masked"}}
        with self.assertRaises(ValueError):
            evidence.dub_answers(row, selected, "09")
        row["x"].update(disposition="excused", adjudication="Reviewed original window and adjacent context")
        self.assertIsNone(evidence.dub_answers(row, selected, "09")["x"]["value"])

        selected["x"]["allow_unresolved"] = True
        self.assertIsNone(evidence.dub_answers(
            {"x": {"value": None, "evidence": "Meaning remains unclear after the expanded window"}},
            selected, "18"
        )["x"]["value"])
        with self.assertRaises(ValueError):
            evidence.dub_answers(
                {"x": {"value": None, "evidence": "bad", "disposition": "excused",
                       "adjudication": "human"}},
                selected, "18"
            )

    def test_single_pass_cache_reuses_exact_valid_unit(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory)
            media = out / "evidence.m4a"
            media.write_bytes(b"synthetic audio fixture")
            binding = {"model": "gemini-helium", "thinking": "HIGH",
                       "policy": "dub16-auto-v3", "task_id": "fixture"}
            calls = []
            response = {"observations": {"x": {"value": True, "evidence": "source 1.0s"}}}

            def decide(*args):
                calls.append(1)
                return response

            def validate(rows):
                self.assertEqual(rows, response["observations"])
                return rows

            first = evidence._dub_vote(
                out, binding, [], decide, {"x": {"id": "x"}}, {"windows": [[0, 1]]},
                [("audio", media)], "Use one decision", validate
            )
            second = evidence._dub_vote(
                out, binding, [], lambda *_: self.fail("cached unit was resent"),
                {"x": {"id": "x"}}, {"windows": [[0, 1]]},
                [("audio", media)], "Use one decision", validate
            )
            self.assertEqual(first, second)
            self.assertEqual(len(calls), 1)

    def test_service_failure_is_redacted(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory)
            media = out / "evidence.m4a"
            media.write_bytes(b"synthetic audio fixture")
            with self.assertRaises(RuntimeError) as issue:
                evidence._dub_vote(
                    out, {"model": "gemini-helium"}, [], 
                    lambda *_: (_ for _ in ()).throw(RuntimeError("Authorization secret-value")),
                    {"x": {"id": "x"}}, {"windows": [[0, 1]]},
                    [("audio", media)], "Use one decision",
                    lambda rows: rows
                )
            self.assertNotIn("secret-value", str(issue.exception))
            self.assertIn("RuntimeError", str(issue.exception))

    def test_unbound_role_windows_are_rejected(self):
        with self.assertRaises(ValueError):
            evidence._role_decision(
                {"role.Celia": {"value": True, "evidence": "candidate"}},
                "role.Celia",
                {"W1": {"stem": "voice.wav", "start": 1, "end": 2}}
            )

    def test_midpoint_needs_a_positive_bound_cue_not_service_failure(self):
        key = "role.Celia"
        probes = {"W1": {"start": 1., "end": 3., "stem": "voice.wav", "speaker_id": "a"}}
        verdict = {"value": True, "reason": "insufficient_windows", "window_ids": ["W1"],
                   "evidence": "Single audible Mandarin reply at 1.2 s in cinema mix"}
        result = evidence._role_decision({key: verdict}, key, probes)
        self.assertEqual(result["status"], "midpoint")
        for override in ({"value": None}, {"value": False}, {"reason": "transport_failure"},
                         {"window_ids": []}, {"window_ids": ["W9"]}, {"evidence": ""},
                         {"window_ids": ["W1", "W1"]}):
            with self.subTest(override=override), self.assertRaises(ValueError):
                evidence._role_decision({key: {**verdict, **override}}, key, probes)
        omitted = {"value": False, "reason": "confirmed_absence", "evidence": "No role speech"}
        self.assertEqual(evidence._role_decision({key: omitted}, key, probes)["status"], "absent")

    def test_reported_roles_reference_ids_are_never_stem_measurements(self):
        tasks = Path(__file__).resolve().parents[2] / "tasks"
        probes = {f"W{i}": dict(start=a, end=b, stem="voice.wav", speaker_id="a")
                  for i, (a, b) in enumerate([(1, 3), (2, 4), (3, 5)], 1)}
        for task, role in [("dual_mix_mandarin_dubbing", "Thom_older"), ("swedish_film_localization", "Gardener"),
                           ("swedish_film_localization", "Harald")]:
            fixed = evidence.read(tasks / task / "tests/ground_truth/voice_fidelity_references.json")
            refs = {f"R{i}": dict(start=w["start"], end=w["end"])
                    for i, w in enumerate(fixed["roles"][role], 1)}
            key = "role." + role

            def decide(ids, **extra):
                row = dict(value=True, window_ids=ids, evidence="Audible Mandarin in cinema mix", **extra)
                return evidence._role_decision({key: row}, key, probes, refs)

            with self.subTest(role=role):
                for ids, extra, expected in [(["R2", "R1"], {}, "R1"),
                                             (["R1", "W1"], {}, "W1"),
                                             (["R1", "R2"], {"reason": "insufficient_windows"}, "R1"),
                                             (["W2", "W1"], {"reference_ids": ["R2"]}, "W1"),
                                             ([], {"reference_ids": ["R2", "R1"]}, "R1")]:
                    result = decide(ids, **extra)
                    self.assertEqual(result["status"], "midpoint")
                    self.assertEqual(result["window_id"], expected)
                    self.assertEqual(result["window"], {**refs, **probes}[expected])
                    self.assertNotIn("windows", result)
                result = decide(["R2", "W2", "W3", "W1"])
                self.assertEqual(result["status"], "measured")
                self.assertEqual([(w["start"], w["end"]) for w in result["windows"]], [(1, 3), (3, 5)])
                for invalid in (["W1", "R9"], ["R1", "R1"], ["W1", None], [], "W1"):
                    with self.assertRaises(ValueError):
                        decide(invalid)
                with self.assertRaises(ValueError):
                    decide(["W1", "W3"], reason="insufficient_windows")

    def test_recovery_keeps_comparisons_and_gate_pairs_together(self):
        for field in ("source_id", "precision_group", "gate_parent"):
            group = {}
            for i in range(4):
                row = {field: str(i // 2)}
                if field == "gate_parent":
                    row.update(gate_parent=str(i % 2), movie_windows=[[i // 2, i // 2 + 1]])
                group[str(i)] = row
            parts = evidence._split_dub_group(group)
            self.assertEqual([list(p) for p in parts], [["0", "1"], ["2", "3"]])
            self.assertFalse(evidence._split_dub_group(parts[0]))

    def test_ambiguous_roles_are_resolved_before_measurement(self):
        root = Path(__file__).resolve().parents[2] / "tasks"
        for slug in ("dual_mix_mandarin_dubbing", "swedish_film_localization"):
            with self.subTest(slug=slug), tempfile.TemporaryDirectory() as folder:
                task, work = root / slug, Path(folder)
                cfg = measurements.read(task / "tests/rubric.yaml")["scoring"]["voice_fidelity"]
                ref = task / "tests" / cfg["reference_path"]
                reference = measurements.read(ref)
                role = next(iter(reference["roles"]))
                windows = {role: {"status": "unresolved", "evidence": "overlap"}}
                with patch.object(measurements, "measure_fidelity") as measure:
                    voice = measurements.prepare_fidelity(task, work, work, work, ref, work,
                                                          windows, {}, reference, {}, {}, {})
                    measure.assert_not_called()
                    self.assertNotIn("fidelity", voice)
                    self.assertEqual(voice["attribution_windows"], windows)
                    (work / "translation_plan.json").write_text('{"events": []}')
                    # With silent stems there is no eligible window. A claim
                    # of audible speech is not sufficient to award a midpoint.
                    verdict = {"value": True, "window_ids": ["R1"], "reason": "insufficient_windows",
                               "evidence": "Short Mandarin reply in the release, only one clean word"}
                    def judge(*args):
                        return {"observations": {"role." + role: verdict}}
                    with patch.object(evidence, "_dub_media", return_value=[]):
                        with self.assertRaisesRegex(ValueError, "Missing audible"):
                            evidence.adjudicate_roles(task, work, work, work, voice, {}, judge, [])
                        import numpy as np
                        start = reference["roles"][role][0]["start"]
                        signal = np.zeros(2 * 48000 * 20, dtype=np.float32)
                        index = 2 * round(48000 * start)
                        signal[index:index + 2 * 12000] = .1  # quarter-second cue
                        voice = measurements.prepare_fidelity(task, work, work, work, ref, work,
                                                              windows, {}, reference, {}, {}, {"a": signal})
                        result = evidence.adjudicate_roles(task, work, work, work, voice, {}, judge, [])
                        self.assertEqual(result[role]["status"], "midpoint")
                        self.assertEqual(result[role]["window"]["start"], start)
                        self.assertNotIn("cosine_pairs", result[role])
                    with self.assertRaises(ValueError):
                        measurements.complete_dub_fidelity(task, work, work, cfg, {})
                    decision = {role: {"status": "absent", "evidence": "verified omission"}}
                    with patch.object(scorer, "digest", return_value=cfg["model_sha256"]):
                        measurements.complete_dub_fidelity(task, work, work, cfg, decision)
                    measure.assert_called_once()
                    self.assertEqual(measure.call_args.args[-1], decision)

    def test_oversized_audio_is_rejected_before_judge(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "oversized.m4a"
            path.write_bytes(b"0" * (11 * 1024 * 1024))
            with self.assertRaises(ValueError):
                evidence._bounded_dub_media("judge", [("audio", path)])

    def test_media_error_keeps_diagnostic_status(self):
        result = {"status": "infrastructure_error", "score": None, "retryable": True,
                  "error": "ffmpeg_decode failed for dub_zh.mp4",
                  "measurement_error": {"operation": "ffmpeg_decode"}}
        self.assertIsNone(result["score"])
        self.assertTrue(result["retryable"])


if __name__ == "__main__":
    unittest.main()
