"""Offline contract tests for sports_batches.plan. Media paths are labels only."""
import sys
import unittest
from copy import deepcopy
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sports_batches import plan


CHECKS = ("contact", "source_frame", "position_diagram")
MINUTE = ("Original audio, playback 0 = absolute source 2520.000s; exactly one minute",
          Path("original-audio.wav"))


def event(seconds, source):
    return {"seconds": [seconds], "event_type": "impact", "source": source}


class BatchPlanTests(unittest.TestCase):
    def setUp(self):
        self.groups = []
        self.frozen = {"batches": []}
        for i, start in enumerate((1, 11, 21, 32, 44, 57)):
            shots = [f"R{start + offset}S2" for offset in (3, 0, 7, 5)]
            self.groups.append(shots)
            self.frozen["batches"].append({
                "game": i // 3 + 1, "segment": i % 3 + 1,
                "shots": [{"id": sid} for sid in shots],
            })

        # Neither the unit order nor the attachment order defines a stratum.
        self.boards = {
            sid: (f"{sid}: original frames beside candidate PDF", Path(f"{sid}.jpg"))
            for group in self.groups for sid in group
        }
        self.visual = {
            f"{check}:{sid}": {"category": check, "shot": sid}
            for check in CHECKS for sid in self.boards
        }
        self.visual["claim-1"] = {"category": "tactical_evidence", "rallies": [1, 11]}
        self.visual["claim-2"] = {"category": "tactical_evidence", "rallies": [11, 44]}
        self.clips = {
            rid: (f"Original rally R{rid} at {rid}.000–{rid + 1}.000s (picture only)",
                  Path(f"tactic-R{rid}.mp4"))
            for rid in (1, 11, 44)
        }
        self.media = [*reversed(self.boards.values()), *self.clips.values(), MINUTE]

        self.audio = {}
        for i in range(1, 14):
            rid = f"B{i:02d}"
            seconds = 2548.4 if i == 8 else 2520 + 4 * i
            ref = dict(event(seconds, f"player-{i}"), review_id=rid)
            candidates = {} if i == 3 else {str(3 * i): event(seconds + .1, f"player-{i}")}
            self.audio[f"audio:{rid}"] = {"reference": ref, "candidates": candidates}

        # A candidate may legitimately occur on both sides of the split.
        # Each reference must retain exactly its own global IDs and event data.
        shared = event(2548.2, "unknown")
        for key in ("audio:B07", "audio:B08"):
            self.audio[key]["candidates"]["22"] = shared
        self.extras = {"extra:22": shared}
        for offset in range(22):
            self.extras[f"extra:{41 + offset}"] = event(2553 + offset, f"extra-{offset}")

    def checked_plan(self, visual, audio, extras, media):
        expected = {"visual": visual, "audio": audio, "extras": extras}
        args = self.frozen, visual, audio, extras, media
        batches = plan(*deepcopy(args))
        self.assertIsInstance(batches, list)
        self.assertEqual(batches, plan(*deepcopy(args)))

        seen = {name: set() for name in expected}
        ids = set()
        for batch in batches:
            self.assertIsInstance(batch, dict)
            self.assertEqual(set(batch), {"id", "units", "media"})
            self.assertNotIn(batch["id"], ids)
            ids.add(batch["id"])
            self.assertIsInstance(batch["media"], list)
            units = batch["units"]
            self.assertIsInstance(units, dict)
            self.assertEqual(units.keys(), expected.keys())
            self.assertEqual(sum(bool(rows) for rows in units.values()), 1, batch["id"])
            for name, rows in units.items():
                self.assertIsInstance(rows, dict)
                for key, row in rows.items():
                    self.assertNotIn(key, seen[name], batch["id"])
                    self.assertIn(key, expected[name], batch["id"])
                    # Check nested candidate maps against the untouched input.
                    self.assertEqual(row, expected[name][key], key)
                    seen[name].add(key)
        for name, rows in expected.items():
            self.assertEqual(seen[name], set(rows), name)
        return batches

    def test_frozen_shot_groups_and_one_tactics_batch(self):
        batches = self.checked_plan(self.visual, self.audio, self.extras, self.media)
        expected = {
            frozenset(f"{check}:{sid}" for sid in group for check in CHECKS):
                [self.boards[sid] for sid in group]
            for group in self.groups
        }
        expected[frozenset(("claim-1", "claim-2"))] = list(self.clips.values())
        for batch in batches:
            keys = frozenset(batch["units"]["visual"])
            if keys:
                self.assertIn(keys, expected)
                self.assertCountEqual(batch["media"], expected.pop(keys))
        self.assertFalse(expected)

    def test_audio_split_and_bounded_extras_each_get_only_the_full_minute(self):
        batches = self.checked_plan(self.visual, self.audio, self.extras, self.media)
        splits = []
        for batch in batches:
            units = batch["units"]
            if units["audio"] or units["extras"]:
                self.assertEqual(batch["media"], [MINUTE])
            if units["audio"]:
                splits.append(set(units["audio"]))
            self.assertLessEqual(len(units["extras"]), 10)
        keys = list(self.audio)
        self.assertEqual(splits, [set(keys[:7]), set(keys[7:])])

    def test_local_zeros_do_not_create_units_or_empty_batches(self):
        # Only one check survives for one shot. Five strata and claim-2 are local zeros.
        sid = self.groups[3][1]
        key = f"contact:{sid}"
        visual = {key: self.visual[key], "claim-1": self.visual["claim-1"]}
        clips = [self.clips[1], self.clips[11]]
        batches = self.checked_plan(visual, {}, {}, [self.boards[sid], *clips, MINUTE])
        self.assertEqual(len(batches), 2)
        for batch in batches:
            expected = [self.boards[sid]] if key in batch["units"]["visual"] else clips
            self.assertCountEqual(batch["media"], expected)

    def test_extras_without_references_or_visual_checks(self):
        extras = {"extra:41": self.extras["extra:41"]}
        batches = self.checked_plan({}, {}, extras, [MINUTE])
        self.assertEqual(len(batches), 1)
        self.assertEqual(batches[0]["media"], [MINUTE])

    def test_no_pending_units(self):
        self.assertEqual(self.checked_plan({}, {}, {}, [MINUTE]), [])


if __name__ == "__main__":
    unittest.main()
