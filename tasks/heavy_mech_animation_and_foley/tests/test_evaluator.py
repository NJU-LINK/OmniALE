import json
import subprocess
import sys
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch

import evaluator
import listening
from scripts import audio_metrics as audio


class Checks(unittest.TestCase):
    def test_event_counts(self):
        from scripts.contacts import EVENTS, LIMIT, impact, summarize

        rule = evaluator.read(evaluator.HERE / "rubric.yaml")["penetration"]
        self.assertEqual(rule["threshold_m"], LIMIT)
        self.assertEqual(rule["event_count"], len(EVENTS))
        self.assertEqual(
            [impact(f) for f in (170, 171, 184, 185)],
            ["first_impact", "rebound", "rebound", "settling"],
        )
        rows = [{"frame": i, "penetrations": ["grip_handle"]} for i in range(126, 153)]
        self.assertEqual(summarize([])[0], 10)
        self.assertEqual(summarize(rows)[0], 7.5)
        rows.append({"frame": 178, "penetrations": ["rebound", "rebound"]})
        self.assertEqual(summarize(rows)[0], 5)
        rows.append({"frame": 190, "penetrations": ["left_ground"]})
        self.assertEqual(summarize(rows)[0], 2.5)
        rows.append({"frame": 191, "penetrations": ["settling"]})
        self.assertEqual(summarize(rows)[0], 0)

    def test_depth_boundary(self):
        from unittest.mock import Mock

        import numpy as np
        from scripts.contacts import penetrates_hand

        box = (np.array([[-1, -1, -1], [1, 1, 1]]), [])
        for depth, expected in [(0.00099, False), (0.001, False), (0.00101, True)]:
            surface = Mock()
            surface.find_nearest.return_value = (None, None, None, depth)
            surface.ray_cast.side_effect = [((0, 0, 0),), (None,)] * 3
            self.assertEqual(
                penetrates_hand(np.zeros((1, 3)), [], [box], Mock(return_value=surface)), expected
            )

    def test_physics_weights(self):
        import shutil

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "scripts").mkdir()
            (root / "ground_truth").mkdir()
            for name in ["measure.py", "contacts.py"]:
                shutil.copy(evaluator.HERE / "scripts" / name, root / "scripts")
            for name in ["cameras.json", "timeline.json"]:
                shutil.copy(evaluator.HERE / name, root)
            origin = [0, 0, 0]
            truth = {"hip_xyz": origin, "crate_xyz": origin, "crate_min_z": 0}
            listening.save(
                root / "ground_truth/gt_anchors.json", {"trajectory_210_frames": [truth] * 210}
            )
            for error, points in [(0.01, 10), (0.055, 7.5), (0.1, 5), (0.107, 5)]:
                rows = [
                    {
                        "frame": i,
                        "hip": [error, 0, 0],
                        "box": origin,
                        "left_foot": origin,
                        "right_foot": origin,
                        "bottom": 0,
                        "penetrations": [],
                    }
                    for i in range(210)
                ]
                listening.save(root / "track.json", rows)
                subprocess.run(
                    [
                        sys.executable,
                        "-B",
                        root / "scripts/measure.py",
                        root,
                        root,
                        root,
                        "unused",
                        "physics",
                    ],
                    check=True,
                )
                result = evaluator.read(root / "physics.json")
                self.assertEqual(set(result), {"trajectory", "support", "collision"})
                self.assertAlmostEqual(result["trajectory"], points)
                self.assertEqual(result["support"], 10)
                self.assertEqual(result["collision"], 10)

    def test_limits(self):
        self.assertEqual(sum(evaluator.LIMITS.values()), 100)

    def test_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "result.json"
            proc = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    evaluator.__file__,
                    "--submission",
                    str(Path(tmp) / "empty"),
                    "--output",
                    str(out),
                ],
                check=False,
            )
            self.assertEqual(proc.returncode, 0)
            self.assertEqual(json.loads(out.read_text())["score"], 0)

    def test_surface(self):
        import numpy as np
        from scripts.motion import sample

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.npz"
            np.savez(path, v=np.eye(3), t=np.array([[0, 1, 2], [0, 0, 0]]))
            points = sample(path, 0, 200)
            np.testing.assert_array_equal(points, sample(path, 0, 200))
            np.testing.assert_allclose(points.sum(axis=1), 1)
            self.assertFalse(np.array_equal(points, sample(path, 1, 200)))

    def test_closed_windows(self):
        ref = [f / 30 for f in audio.SYNC_FRAMES]
        for offset, score in [(-41, 0), (-40, 8), (0, 8), (60, 8), (61, 0)]:
            self.assertEqual(audio.synchronization([t + offset / 1000 for t in ref])[0], score)
        self.assertEqual(audio.synchronization([])[0], 0)
        self.assertEqual(audio.synchronization(ref[:6] * 2 + [0.05, 6.9])[0], round(8 * 6 / 9, 4))

    def test_silent_audio(self):
        import numpy as np

        signal = np.zeros((7 * audio.RATE, 2))
        events = [
            {"id": name, "time": t, "x": 0.5, "scored": True}
            for name, t in [("S8", 5.4), ("S9", 5.93), ("settle", 6.33)]
        ]
        self.assertEqual(audio.assess(signal, [signal], events)["total"], 0)

    def test_listening(self):
        review = listening.identity("film")
        review["choices"] = {q["id"]: q["target"] for q in listening.QUESTIONS}
        self.assertEqual(sum(listening.grade(review, "film").values()), 6)
        with self.assertRaises(ValueError):
            listening.grade(review, "different")
        review["choices"]["Q1"] = "unknown"
        with self.assertRaises(ValueError):
            listening.grade(review, "film")
        del review["choices"]["Q1"]
        with self.assertRaises(ValueError):
            listening.grade(review, "film")

    def test_rubric(self):
        rubric = evaluator.read(evaluator.HERE / "rubric.yaml")
        self.assertEqual(sum(x["points"] for x in rubric["components"]), 100)
        self.assertEqual(rubric["synchronization"]["frames"], list(audio.SYNC_FRAMES))

    def test_review_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "answers.json"
            clips = {q["id"]: b"" for q in listening.QUESTIONS}
            with patch.object(
                listening, "ask", side_effect=["A", TimeoutError(), "C", "A", "D", "C"]
            ):
                self.assertFalse(listening.collect(listening.identity("movie"), clips, "", dest))
            answers = evaluator.read(dest)
            self.assertEqual(len(listening.grade(answers, "movie", partial=True)), 5)
            self.assertNotIn("Q2", answers["choices"])
            with patch.object(listening, "ask", return_value="D") as ask:
                self.assertTrue(listening.collect(listening.identity("movie"), clips, "", dest))
                self.assertEqual(ask.call_count, 1)
                self.assertEqual(ask.call_args.args[0]["id"], "Q2")

    def test_ungraded_review(self):
        available = {k: v for k, v in evaluator.WEIGHTS.items() if k not in evaluator.QUESTIONS}
        result = evaluator.snapshot(available, {}, {})
        self.assertEqual(result["score"], 94)
        self.assertEqual(result["components"]["audio"], 14)
        self.assertEqual(result["pending"], [])
        self.assertEqual(sum(result["listening_checks"].values()), 0)

    def test_invalid_choice_isolated(self):
        review = listening.identity("film")
        review["choices"] = {"Q1": listening.QUESTIONS[0]["target"], "Q2": None}
        self.assertEqual(listening.grade(review, "film", partial=True), {"Q1": 1})

    def test_partial_evaluation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sub = root / "sub"
            sub.mkdir()
            for name in ("T1.mp4", "scene.blend", "delivery.json"):
                (sub / name).write_bytes(b"sample")
            review = listening.identity(listening.digest(b"sample"))
            review["choices"] = {"Q1": listening.QUESTIONS[0]["target"]}
            args = Namespace(
                submission=sub,
                output=root / "result.json",
                review=root / "review.json",
                timeout=1,
                blender="blender",
            )
            listening.save(args.review, review)

            def run(cmd, **kw):
                cmd = list(map(str, cmd))
                if cmd[0] == "blender":
                    folder = Path(cmd[-2])
                    folder.mkdir()
                    listening.save(folder / "scene.json", {})
                elif cmd[1].endswith("audio_metrics.py"):
                    listening.save(
                        Path(cmd[-1]) / "audio-metrics.json",
                        {"scores": evaluator.AUDIO, "levels": {}, "stereo": {}},
                    )
                elif cmd[1].endswith("measure.py"):
                    data = {"trajectory": 7} if cmd[-1] == "physics" else {"value": 1}
                    listening.save(root / (cmd[-1] + ".json"), data)
                else:
                    self.assertEqual(evaluator.read(args.output)["observed_subtotal"], 52)
                    raise subprocess.TimeoutExpired(cmd, 1)

            with (
                patch.object(evaluator, "verify"),
                patch.object(subprocess, "run", side_effect=run),
            ):
                result = evaluator.evaluate(args, root)
            self.assertEqual(result["pending"], ["geometry"])
            self.assertIsNone(result["score"])
            self.assertEqual(result["observed_subtotal"], 52)
            self.assertEqual(result["status"], "infrastructure_error")
            self.assertEqual(result["points"]["geometry"], 0)
            self.assertEqual(result["points"]["Q2"], 0)
            self.assertIsNone(evaluator.read(args.output)["score"])
            self.assertEqual(evaluator.read(args.output)["observed_subtotal"], 52)
            self.assertEqual(result["error"]["geometry"], "TimeoutExpired")
            self.assertIn("README.md", result["missing"])

    def test_scene_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sub = root / "sub"
            sub.mkdir()
            for name in ("scene.blend", "delivery.json"):
                (sub / name).touch()
            args = Namespace(
                submission=sub,
                output=root / "result.json",
                review=None,
                timeout=1,
                blender="blender",
            )

            def run(cmd, **kw):
                if cmd[0] == "blender":
                    cmd[-2].mkdir()
                    listening.save(cmd[-2] / "scene.json", {})
                elif str(cmd[1]).endswith("measure.py"):
                    self.assertNotEqual(cmd[-1], "ssim")
                    data = {"trajectory": 7} if cmd[-1] == "physics" else {"value": 1}
                    listening.save(root / (cmd[-1] + ".json"), data)
                else:
                    listening.save(root / "geometry.json", {"similarity": 1})

            with (
                patch.object(evaluator, "verify"),
                patch.object(subprocess, "run", side_effect=run),
            ):
                result = evaluator.evaluate(args, root)
            self.assertEqual(result["score"], 36)
            self.assertEqual(result["components"]["ssim"], 0)
            self.assertEqual(result["components"]["audio"], 0)

    def test_legacy_submission_subdir(self):
        from scripts import gates

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            outer = root / "output"
            legacy = outer / "submission"
            legacy.mkdir(parents=True)
            for name in ("T1.mp4", "scene.blend", "delivery.json", "README.md"):
                (legacy / name).write_bytes(b"legacy-sample")

            for resolver in (
                evaluator.resolve_submission,
                audio.resolve_submission,
                gates.resolve_submission,
            ):
                self.assertEqual(resolver(outer), legacy.resolve())

            # A stray root README.md must not shadow primary deliverables inside submission/.
            (outer / "README.md").write_bytes(b"root-readme")
            for resolver in (
                evaluator.resolve_submission,
                audio.resolve_submission,
                gates.resolve_submission,
            ):
                self.assertEqual(resolver(outer), legacy.resolve())

            # Primary deliverables at the root take precedence over nested submission/.
            (outer / "T1.mp4").write_bytes(b"root-video")
            for resolver in (
                evaluator.resolve_submission,
                audio.resolve_submission,
                gates.resolve_submission,
            ):
                self.assertEqual(resolver(outer), outer.resolve())
            (outer / "T1.mp4").unlink()
            (outer / "README.md").unlink()

            # Symlinked submission/ must never escape or be used as fallback.
            with patch.object(Path, "is_symlink", autospec=True, side_effect=lambda p: p.name == "submission"):
                self.assertEqual(evaluator.resolve_submission(outer), outer.resolve())

            # Full evaluation scores the nested legacy directory when passed the outer root.
            args = Namespace(
                submission=outer,
                output=root / "result.json",
                review=None,
                timeout=1,
                blender="blender",
            )

            def run(cmd, **kw):
                cmd = list(map(str, cmd))
                if cmd[0] == "blender":
                    folder = Path(cmd[-2])
                    folder.mkdir()
                    listening.save(folder / "scene.json", {})
                elif cmd[1].endswith("audio_metrics.py"):
                    self.assertEqual(Path(cmd[3]), legacy.resolve())
                    listening.save(
                        Path(cmd[-1]) / "audio-metrics.json",
                        {"scores": evaluator.AUDIO, "levels": {}, "stereo": {}},
                    )
                elif cmd[1].endswith("measure.py"):
                    data = {"trajectory": 10} if cmd[-1] == "physics" else {"value": 1}
                    listening.save(root / (cmd[-1] + ".json"), data)
                else:
                    listening.save(root / "geometry.json", {"similarity": 1})

            with (
                patch.object(evaluator, "verify"),
                patch.object(subprocess, "run", side_effect=run),
            ):
                result = evaluator.evaluate(args, root)
            self.assertEqual(result["missing"], [])
            self.assertEqual(result["score"], 74)

            # --prepare-clips resolves nested T1.mp4 while still forbidding output inside outer.
            clips_dir = root / "clips"
            with (
                patch.object(
                    sys,
                    "argv",
                    [
                        "evaluator.py",
                        "--submission",
                        str(outer),
                        "--prepare-clips",
                        str(clips_dir),
                    ],
                ),
                patch.object(listening, "prepare") as prep,
            ):
                self.assertEqual(evaluator.main(), 0)
                prep.assert_called_once_with(legacy.resolve() / "T1.mp4", clips_dir)

    def test_delivery_layout_normalization(self):
        from scripts.delivery_layout import normalize_capture_layout, normalize_stem_paths

        # Single-string contact regions (e.g. vertex group names as strings).
        single_str = normalize_capture_layout(
            {
                "robot": ["MechBody"],
                "crate": ["MetalCrate"],
                "handle": ["HandleBar", "HandlePost_L", "HandlePost_R"],
                "armature": "MechArmature",
                "pelvis_bone": "pelvis_bone",
                "left_foot": "left_foot",
                "right_foot": "right_foot",
                "right_hand": "right_hand",
            }
        )
        self.assertEqual(single_str["left_foot"], ["left_foot"])
        self.assertEqual(single_str["right_foot"], ["right_foot"])
        self.assertEqual(single_str["right_hand"], ["right_hand"])

        # Nested meshes/rig sections and object-form stems.
        nested_raw = {
            "stems": [
                {"name": "robot", "path": "renders/stems/robot.wav"},
                {"name": "crate", "path": "renders/stems/crate.wav"},
            ],
            "rig": {
                "armature": "MechRig",
                "pelvis_bone": "pelvis_bone",
                "left_foot": {"vertex_group": "left_foot", "meshes": ["Robot_SoleL"]},
                "right_foot": {"vertex_group": "right_foot", "meshes": ["Robot_SoleR"]},
                "right_hand": {"vertex_group": "right_hand", "meshes": ["Robot_HandR"]},
            },
            "meshes": {
                "robot": ["Robot_Torso", "Robot_SoleL"],
                "crate": ["MetalCrate"],
                "handle": ["Crate_HandleBar", "Crate_HandlePost_L", "Crate_HandlePost_R"],
            },
        }
        nested = normalize_capture_layout(nested_raw)
        self.assertEqual(nested["robot"], ["Robot_Torso", "Robot_SoleL"])
        self.assertEqual(nested["crate"], ["MetalCrate"])
        self.assertEqual(nested["armature"], "MechRig")
        self.assertEqual(nested["pelvis_bone"], "pelvis_bone")
        self.assertEqual(nested["left_foot"], ["left_foot"])
        self.assertEqual(nested["right_foot"], ["right_foot"])
        self.assertEqual(nested["right_hand"], ["right_hand"])
        self.assertEqual(
            normalize_stem_paths(nested_raw),
            ["renders/stems/robot.wav", "renders/stems/crate.wav"],
        )

        # Duplicate or malformed stems still fail.
        with self.assertRaises(ValueError):
            normalize_stem_paths({"stems": ["a.wav", "a.wav"]})
        with self.assertRaises(ValueError):
            normalize_stem_paths({"stems": [{"name": "missing_path"}]})


if __name__ == "__main__":
    unittest.main()
