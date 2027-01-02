"""Behavioral examples fixed from the public format and the scoring policy."""

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from bpgn import parse, parse_file
from replay import replay_game
from rule_review import penalties, rubric
from score import load_reference, score_game


def sample_file(name):
    folder = os.environ.get('BUGHOUSE_SAMPLE_SUBMISSION')
    if not folder:
        raise unittest.SkipTest('Optional integration test requires BUGHOUSE_SAMPLE_SUBMISSION')
    return Path(folder) / name


HEAD = '''[Event "Task game"]
[Site "Provided video"]
[Date "????.??.??"]
[Round "-"]
[WhiteA "Rosenstein"]
[BlackA "Praggnanandhaa"]
[WhiteB "So"]
[BlackB "Aronian"]
[Variant "Bughouse"]
[WRFormat "BPGN-WR"]
[Result "1-0"]
'''
A = ["e4", "d5", "exd5", "Nf6", "Nf3", "Nxd5", "Nc3", "Nxc3", "dxc3"]
B = ["Nf3", "Nf6", "g3", "e6", "Bg2", "d5", "O-O"]


def move(board, ply, san):
    return f"{(ply + 1) // 2}{board if ply % 2 else board.lower()}. {san}"


def moves(board, sans):
    return "\n".join(move(board, i, san) for i, san in enumerate(sans, 1))


def fixture_at(text):
    """Number the actions within each gap in a test fixture."""
    board = None
    gaps = {"A": 0, "B": 0}
    counts = {}
    lines = []
    for line in text.splitlines(keepends=True):
        if match := re.fullmatch(r"\{\[%wr board ([AB])\]\}\s*", line):
            board = match[1]
        for match in re.finditer(r"\b([1-9][0-9]*)([AaBb])\.", line):
            gaps[match[2].upper()] = 2 * int(match[1]) - int(match[2].isupper())
        if board and re.fullmatch(r"\s*\{\[%wr (?:give|take)\b[^\n]*\]\}\s*", line):
            key = board, gaps[board]
            counts[key] = counts.get(key, 0) + 1
            if not re.search(r"\bat=", line):
                line = line.replace("]}", f" at={board}:{gaps[board]}.{counts[key]}]}}", 1)
        lines.append(line)
    return "".join(lines)


def document(a, b="", result="1-0"):
    return fixture_at(HEAD + "\n{[%wr board A]}\n" + a + "\n{[%wr board B]}\n" + b + "\n" + result + "\n")


def give(ident="delivery", cause="A:3", piece="bP", to="Bb", at=None):
    position = "" if at is None else f" at={at}"
    return f"{{[%wr give id={ident} cause={cause} piece={piece} to={to}{position}]}}"


def op(ident="pawn", cause="A:3", piece="bP", to="Bb", gap=1, board="B", reason="capture"):
    return {"id": ident, "kind": "give", "cause": cause, "reason": reason, "piece": piece, "to": to, "board": board, "gap": gap}


def explanation(ident="main", a=None, b=None, operations=None, before=None, result="1-0"):
    return {"id": ident, "moves": {"A": A if a is None else a, "B": B if b is None else b},
            "operations": [op()] if operations is None else operations, "before": before or [], "result": result}


def reference(*rows):
    return {"schema": "wr-reference/0.1", "explanations": list(rows) or [explanation()]}


def standard_b(operation=None):
    return move("B", 1, B[0]) + "\n" + (give() if operation is None else operation) + "\n" + "\n".join(move("B", i, s) for i, s in enumerate(B[1:], 2))


def approved(score=None, errors=0, basics=0, correct=None):
    points = rubric()
    if correct is None:
        correct = len(points)
    if score is None:
        deductions = penalties()
        score = max(0, next(iter(points.values()))['weight'] * correct
                    - deductions['extra_errors'] * errors - deductions['basic_repeats'] * basics)
    return {"schema": "wr-rule-evaluation/0.1", "status": "approved", "rubric": "fixture:reviewed-rules-v1",
            "rules": {"score": score, "correct_rules": correct,
                      "basic_repeats": basics, "extra_errors": errors}}


class ScoringExamples(unittest.TestCase):
    def report(self, text=None, ref=None, **kwargs):
        return score_game(parse(text if text is not None else document(moves("A", A), standard_b())), ref or reference(), **kwargs)

    def counts(self, report, C, N, E, H, K, F):
        self.assertEqual([report["counts"][k] for k in ("C", "N", "E", "H", "K", "F")], [C, N, E, H, K, F])

    def test_complete_objects_and_unknown_external_assessments(self):
        r = self.report()
        self.counts(r, 16, 16, 0, 1, 1, 0)
        self.assertEqual(r["scores"]["automatic"], 85)
        self.assertEqual(r["parse"]["status"], "ok")
        self.assertIsNone(r["scores"]["rules"])
        self.assertIsNone(r["scores"]["total"])
        self.assertEqual(r["replay"]["status"], "not_run")

    def test_exact_number_not_san_sequence_alignment(self):
        r = self.report(document("2A. e4\n2a. d5\n3A. exd5", standard_b()))
        self.counts(r, 7, 16, 0, 1, 1, 0)

    def test_one_wrong_move_keeps_correct_later_objects(self):
        a = A.copy()
        a[2] = "e5"
        r = self.report(document(moves("A", a), standard_b()))
        self.counts(r, 15, 16, 0, 1, 1, 0)
        self.assertEqual(r["moves"]["reference"][2]["status"], "substitution")
        self.assertEqual(r["moves"]["reference"][8]["status"], "matched")

    def test_policy_100_move_examples(self):
        cycle = ["Nf3", "Nf6", "Ng1", "Ng8"] * 25
        ref = reference(explanation(a=cycle, b=[], operations=[]))
        cases = [
            ([(i, "?" if i == 20 else s) for i, s in enumerate(cycle, 1)], 99, 0, 80 * 99 / 101),
            ([(i, s) for i, s in enumerate(cycle, 1) if i != 20], 99, 0, 79.2),
            ([(i if i < 20 else i - 1, s) for i, s in enumerate(cycle, 1) if i != 20], 19, 0, 80 * 19 / 180),
            (list(enumerate(cycle + cycle[:10], 1)), 100, 10, 8000 / 110),
        ]
        for records, c, e, points in cases:
            with self.subTest(c=c, e=e, points=points):
                r = self.report(document("\n".join(move("A", i, s) for i, s in records)), ref)
                self.counts(r, c, 100, e, 0, 0, 0)
                self.assertAlmostEqual(r["scores"]["reconstruction"], points)

    def test_mutually_exclusive_moves_lose_the_slot(self):
        r = self.report(document("1A. d4\n" + moves("A", A), standard_b()))
        self.counts(r, 15, 16, 1, 1, 1, 0)
        self.assertEqual(r["reconstruction"]["unmatched_submitted_lines"], 2)

    def test_move_duplicate_is_not_deduplicated(self):
        r = self.report(document("1A. e4\n" + moves("A", A), standard_b()))
        self.counts(r, 15, 16, 1, 1, 1, 0)

    def test_move_and_handover_on_one_line_are_one_unmatched_line(self):
        text = document(moves("A", A), standard_b())
        packed = text.replace("1B. Nf3\n{[%wr give", "1B. Nf3 {[%wr give", 1)
        self.assertNotEqual(packed, text)
        r = self.report(packed)
        self.assertEqual(r["reconstruction"]["matched_lines"], 15)
        self.assertEqual(r["reconstruction"]["unmatched_submitted_lines"], 1)
        self.assertAlmostEqual(r["scores"]["reconstruction"], 80 * 15 / 18)

    def test_matching_preserves_order_between_moves_and_handovers(self):
        a = moves("A", A)
        b = "1b. Nf6\n1B. Nf3\n" + give() + "\n" + "\n".join(
            move("B", i, san) for i, san in enumerate(B[2:], start=3))
        r = self.report(document(a, b))
        # Both B:1 and its following handover can match. B:2 cannot also
        # match because the submitted B:2 precedes both of them.
        self.assertEqual(r["reconstruction"]["matched_lines"], 16)
        self.assertEqual(r["operations"]["submitted"][0]["status"], "matched")
        self.assertNotEqual(r["moves"]["submitted"][len(A)]["status"], "matched")

    def test_repeated_ply_cannot_be_used_to_recover_order(self):
        ref = reference(explanation(a=A[:3], b=[], operations=[]))
        r = self.report(document("2A. exd5\n1A. e4\n1a. d5\n2A. exd5"), ref)
        self.counts(r, 2, 3, 1, 0, 0, 0)

    def test_reversed_numbered_records_are_not_sorted(self):
        ref = reference(explanation(a=A[:3], b=[], operations=[]))
        r = self.report(document("2A. exd5\n1a. d5\n1A. e4"), ref)
        self.counts(r, 1, 3, 0, 0, 0, 0)
        self.assertEqual(sum(s["status"] == "order_conflict" for s in r["moves"]["submitted"]), 2)

    def test_san_symbols_are_scored_exactly(self):
        # Each pair represents a changed capture, disambiguation, castle,
        # promotion, check/mate sign, or drop type; no state replay is involved.
        for expected, actual in [("exd5", "ed5"), ("Nbd2", "Nd2"), ("O-O", "0-0"),
                                 ("a8=N+", "a8=Q+"), ("Qh7#", "Qh7+"), ("N@f7+", "N@f7"),
                                 ("P@e6", "N@e6")]:
            with self.subTest(expected=expected, actual=actual):
                ref = reference(explanation(a=[expected, "e5"], b=[], operations=[]))
                r = self.report(document(f"1A. {actual}\n1a. e5"), ref)
                self.counts(r, 1, 2, 0, 0, 0, 0)

    def test_whitespace_comments_and_field_order(self):
        a = moves("A", A).replace("1A. e4", "  1A.  e4 {ordinary explanation}")
        operation = "{[%wr give to=Bb at=B:1.1 piece=bP cause=A:3 id=renamed_1]}"
        r = self.report(document(a, standard_b(operation)))
        self.counts(r, 16, 16, 0, 1, 1, 0)

    def test_wrong_recipient_is_one_replacement(self):
        r = self.report(document(moves("A", A), standard_b(give(to="Bw"))))
        self.counts(r, 16, 16, 0, 0, 1, 0)
        self.assertEqual(r["counts"]["S"], 1)
        self.assertEqual(r["operations"]["submitted"][0]["differences"]["to"]["expected"], "Bb")

    def test_correct_before_wrong_duplicate_does_not_lose_full_credit(self):
        operation = give("correct") + "\n" + give("wrong", piece="bR")
        r = self.report(document(moves("A", A), standard_b(operation)))
        self.counts(r, 16, 16, 0, 1, 1, 1)
        self.assertEqual(r["counts"]["S"], 0)

    def test_full_match_wins_then_cause_error_uses_other_reference(self):
        ref = reference(explanation(operations=[op("r1"), op("r2", cause="A:9", piece="bN")]))
        records = give("cause-error", piece="bN") + "\n" + give("correct")
        r = self.report(document(moves("A", A), standard_b(records)), ref)
        self.assertEqual([r["counts"][k] for k in ("H", "S", "F")], [1, 1, 0])
        self.assertEqual(r["operations"]["submitted"][0]["reference"], "r2")

    def test_wrong_before_correct_duplicate_does_not_reserve_operation_slot(self):
        operation = give("wrong", piece="bR") + "\n" + give("correct")
        r = self.report(document(moves("A", A), standard_b(operation)))
        self.counts(r, 16, 16, 0, 1, 1, 1)
        self.assertEqual(r["operations"]["submitted"][1]["status"], "matched")

    def test_duplicate_operation_ids_keep_local_records(self):
        r = self.report(document(moves("A", A), standard_b(give() + "\n" + give())))
        self.counts(r, 16, 16, 0, 1, 1, 1)
        self.assertIn("duplicate_id", [i["code"] for i in r["parse"]["issues"]])

    def test_only_cause_wrong_unique_replacement(self):
        r = self.report(document(moves("A", A), standard_b(give(cause="A:9"))))
        self.counts(r, 16, 16, 0, 0, 1, 0)
        self.assertEqual(r["counts"]["S"], 1)

    def test_missing_cause_is_a_unique_replacement_not_a_match(self):
        take = {"id": "source", "kind": "take", "cause": "A:1", "square": "f6",
                "piece": "wN", "board": "B", "gap": 0}
        cases = [
            (document(moves("A", A), standard_b()).replace(" cause=A:3", ""), reference()),
            (document("1A. a8=N+", "{[%wr take id=source square=f6 piece=wN]}"),
             reference(explanation(a=["a8=N+"], b=[], operations=[take]))),
        ]
        for text, ref in cases:
            with self.subTest(operation=ref["explanations"][0]["operations"][0]["kind"]):
                r = self.report(text, ref)
                self.assertEqual([r["counts"][k] for k in ("H", "K", "S", "F")], [0, 1, 1, 0])
                record = r["operations"]["submitted"][0]
                self.assertEqual(record["status"], "substitution")
                self.assertNotIn("cause", record["fields"])
                self.assertEqual(set(record["errors"]), {"missing_field", "invalid_cause"})
                self.assertEqual(r["scores"]["result"], 5)

    def test_missing_cause_requires_all_other_fields_and_valid_at(self):
        text = document(moves("A", A), standard_b()).replace(" cause=A:3", "")
        for before, after in [(" id=delivery", ""), (" piece=bP", ""), (" to=Bb", ""),
                              (" at=B:1.1", ""), ("at=B:1.1", "at=B:1.2"),
                              ("piece=bP", "piece=bP piece=bP")]:
            with self.subTest(change=(before, after)):
                r = self.report(text.replace(before, after))
                self.assertEqual([r["counts"][k] for k in ("H", "S", "F")], [0, 0, 1])

    def test_missing_cause_respects_uniqueness_and_one_to_one_assignment(self):
        no_cause = give("first").replace(" cause=A:3", "")
        two_refs = [op("r1"), op("r2", cause="A:9")]
        for operations, records, expected in [
            (two_refs, no_cause, [0, 0, 1]),
            ([op()], no_cause + "\n" + no_cause.replace("first", "second"), [0, 1, 1]),
            (two_refs, no_cause + "\n" + no_cause.replace("first", "second"), [0, 0, 2]),
        ]:
            with self.subTest(references=len(operations), records=records):
                r = self.report(document(moves("A", A), standard_b(records)),
                                reference(explanation(operations=operations)))
                self.assertEqual([r["counts"][k] for k in ("H", "S", "F")], expected)

    def test_missing_cause_can_be_disambiguated_by_other_assignments(self):
        ref = reference(explanation(operations=[op("r1"), op("r2", cause="A:9")]))
        no_cause = give("missing").replace(" cause=A:3", "")
        for other, expected in [(give("correct"), [1, 1, 0]),
                                (give("wrongpiece", piece="bR"), [0, 2, 0])]:
            with self.subTest(other=other):
                r = self.report(document(moves("A", A), standard_b(no_cause + "\n" + other)), ref)
                self.assertEqual([r["counts"][k] for k in ("H", "S", "F")], expected)

    def test_real_reference_missing_cause_loses_only_one_object(self):
        base = Path(__file__).resolve().parents[1]
        text = sample_file('game.bpgn').read_text(encoding='utf-8')
        ref = json.loads((base / "tests/ground_truth/reference.json").read_text(encoding="utf-8"))
        r = self.report(re.sub(r" cause=[AB]:\d+", "", text, count=1), ref)
        self.counts(r, 126, 126, 0, 46, 47, 0)
        self.assertEqual(r["counts"]["S"], 1)
        self.assertAlmostEqual(r["reconstruction"]["base_score"], 80 * 172 / 174)
        self.assertEqual(r["scores"]["result"], 5)

    def test_cause_and_piece_wrong_cannot_be_guessed(self):
        r = self.report(document(moves("A", A), standard_b(give(cause="A:9", piece="bR"))))
        self.counts(r, 16, 16, 0, 0, 1, 1)

    def test_joint_substitutions_reassign_contested_cause_slot(self):
        operations = [op("r1"), op("r2", cause="A:9", piece="bN", gap=2),
                      op("r3", cause="A:6", piece="wP", to="Bw", gap=3)]
        ref = reference(explanation(operations=operations))
        # Reversed input order also has to find s1->r1, s2->r2.
        for reverse in (False, True):
            with self.subTest(reverse=reverse):
                first = give("s1", piece="bR")
                second = give("s2", cause="A:3", piece="bN")
                if reverse:
                    records = "1b. Nf6\n" + second + "\n1B. Nf3\n" + first
                else:
                    records = "1B. Nf3\n" + first + "\n1b. Nf6\n" + second
                records += "\n2B. g3\n" + give("s3", cause="A:6", piece="wP", to="Bw")
                r = self.report(document(moves("A", A), records), ref)
                self.assertEqual([r["counts"][k] for k in ("H", "K", "S", "F")], [1, 3, 2, 0])
                self.assertEqual(r["scores"]["reconstruction"], 80 * (12 if reverse else 13) / (22 if reverse else 21))

    def test_ambiguous_wrong_cause_does_not_choose_a_reference(self):
        ref = reference(explanation(operations=[op("r1"), op("r2", cause="A:9")]))
        r = self.report(document(moves("A", A), standard_b(give(cause="A:6"))), ref)
        self.assertEqual([r["counts"][k] for k in ("H", "S", "F")], [0, 0, 1])

    def test_correct_match_can_disambiguate_wrong_cause(self):
        ref = reference(explanation(operations=[op("r1"), op("r2", cause="A:9")]))
        records = give("wrongcause", cause="A:6") + "\n" + give("correct")
        r = self.report(document(moves("A", A), standard_b(records)), ref)
        self.assertEqual([r["counts"][k] for k in ("H", "S", "F")], [1, 1, 0])

    def test_same_cause_replacement_can_disambiguate_wrong_cause(self):
        ref = reference(explanation(operations=[op("r1"), op("r2", cause="A:9")]))
        records = give("wrongcause", cause="A:6") + "\n" + give("wrongpiece", piece="bR")
        r = self.report(document(moves("A", A), standard_b(records)), ref)
        self.assertEqual([r["counts"][k] for k in ("H", "S", "F")], [0, 2, 0])

    def test_reference_order_reduces_full_matches(self):
        ops = [op("r1", piece="bN"), op("r2", cause="A:9", piece="bR"),
               op("r3", piece="wP", to="Bw", reason="promotion-pawn")]
        records = give("first", piece="bN") + "\n" + give("second", cause="A:9", piece="bR")
        records += "\n" + give("wrongcause", cause="A:6", piece="bN")
        for before, expected in [([], 2), ([["r2", "r1"]], 1)]:
            with self.subTest(before=before):
                ref = reference(explanation(operations=ops, before=before))
                r = self.report(document(moves("A", A), standard_b(records)), ref)
                self.assertEqual(r["counts"]["H"], expected)
                self.assertEqual(r["reconstruction"]["unmatched_submitted_lines"], 3 - expected)

    def test_two_ambiguous_cause_errors_do_not_disambiguate_each_other(self):
        ref = reference(explanation(operations=[op("r1"), op("r2", cause="A:9")]))
        records = give("one", cause="A:6") + "\n" + give("two", cause="A:8")
        r = self.report(document(moves("A", A), standard_b(records)), ref)
        self.assertEqual([r["counts"][k] for k in ("H", "S", "F")], [0, 0, 2])

    def test_later_correct_operation_candidate_recovers_maximum(self):
        ref = reference(explanation(operations=[op("r1"), op("r2", cause="A:9", piece="bN", gap=2)]))
        records = "1b. Nf6\n" + give("early", cause="A:9", piece="bN")
        records += "\n1B. Nf3\n" + give("first")
        records += "\n1b. Nf6\n" + give("later", cause="A:9", piece="bN")
        r = self.report(document(moves("A", A), records), ref)
        self.assertEqual([r["counts"][k] for k in ("H", "K", "F")], [2, 2, 1])

    def test_reversed_operation_order_is_not_sorted_and_not_extra(self):
        ref = reference(explanation(operations=[op("r1"), op("r2", cause="A:9", piece="bN", gap=2)]))
        records = "1b. Nf6\n" + give("second", cause="A:9", piece="bN")
        records += "\n1B. Nf3\n" + give("first")
        r = self.report(document(moves("A", A), records), ref)
        self.assertEqual([r["counts"][k] for k in ("H", "S", "F")], [1, 1, 0])

    def test_same_gap_order_is_only_imposed_when_specified(self):
        ops = [op("r1"), op("r2", cause="A:9", piece="bN")]
        records = give("second", cause="A:9", piece="bN") + "\n" + give("first")
        text = document(moves("A", A), standard_b(records))
        unconstrained = self.report(text, reference(explanation(operations=ops)))
        self.assertEqual(unconstrained["counts"]["H"], 2)
        constrained = self.report(text, reference(explanation(operations=ops, before=[["r1", "r2"]])))
        self.assertEqual([constrained["counts"][k] for k in ("H", "S", "F")], [1, 1, 0])

    def test_at_errors_in_shared_gap_only_invalidate_their_operation(self):
        ops = [op("r1"), op("r2", cause="A:6", piece="wP", to="Bw"),
               op("r3", cause="A:9", piece="bN")]
        ref = reference(explanation(operations=ops, before=[["r1", "r2"], ["r2", "r3"]]))
        records = "\n".join([give("one", at="B:1.1"),
                               give("two", cause="A:6", piece="wP", to="Bw", at="B:1.2"),
                               give("three", cause="A:9", piece="bN", at="B:1.3")])
        good = document(moves("A", A), standard_b(records))
        baseline = self.report(good, ref)
        self.counts(baseline, 16, 16, 0, 3, 3, 0)
        self.assertEqual(baseline["parse"]["status"], "ok")
        for bad in [None, "A:1.2", "B:0.2", "B:1.1", "B:1.4",
                    "B:1.0", "B:-1.2", "B:1.-2", "B:1.2.1", "B:1e0.2", "b:1.2"]:
            with self.subTest(at=bad):
                replacement = "" if bad is None else f" at={bad}"
                # Remove fields after fixture construction so the parser
                # receives the actual missing/incorrect submission field.
                text = good.replace(" at=B:1.2", replacement)
                game = parse(text)
                self.assertEqual([o.valid for o in game.operations], [True, False, True])
                self.assertEqual([(o.board, o.gap) for o in game.operations], [("B", 1)] * 3)
                self.assertEqual(game.operations[1].errors, ["position"])
                self.assertEqual([i.code for i in game.issues], ["position"])
                self.assertIn("B:1.2", game.issues[0].message)
                r = self.report(text, ref)
                self.counts(r, 16, 16, 0, 2, 3, 0)
                self.assertEqual([r["counts"][k] for k in ("S", "P")], [1, 3])
                self.assertEqual(r["scores"]["reconstruction"], 80 * 18 / 20)
                self.assertEqual([o["status"] for o in r["operations"]["submitted"]],
                                 ["matched", "substitution", "matched"])
                self.assertEqual(r["operations"]["submitted"][1]["differences"], {"syntax": ["position"]})
                self.assertEqual(r["scores"]["result"], 5)
        malformed = parse(good.replace("piece=wP", "piece=bad"))
        self.assertEqual([o.valid for o in malformed.operations], [True, False, True])
        self.assertEqual(malformed.operations[1].errors, ["invalid_piece"])

    def test_oversized_numbers_lose_only_the_affected_record(self):
        digits = "9" * 5000
        text = document(moves("A", A[:3]), "1B. Nf3\n" + give())
        ref = reference(explanation(a=A[:3], b=["Nf3"], operations=[op()]))
        for field, replacement in [
            ("1A.", digits + "A."),
            ("cause=A:3", "cause=A:" + digits),
            ("at=B:1.1", f"at=B:{digits}.1"),
            ("at=B:1.1", f"at=B:1.{digits}"),
        ]:
            with self.subTest(field=field):
                report = score_game(parse(text.replace(field, replacement)), ref, replay=replay_game)
                self.assertTrue(report["archive_format"]["passed"])
                self.assertEqual(report["reconstruction"]["matched_lines"], 4)
                self.assertEqual(report["reconstruction"]["unmatched_submitted_lines"], 1)
                json.dumps(report, allow_nan=False)

    def test_at_ninth_and_tenth_are_integer_ordinals(self):
        a = A + ["e6"]
        ops = [op(f"r{i}", cause=f"A:{i}", gap=0) for i in range(1, 11)]
        ref = reference(explanation(a=a, b=[], operations=ops,
                                    before=[[f"r{i}", f"r{i + 1}"] for i in range(1, 10)]))
        records = "\n".join(give(f"s{i}", cause=f"A:{i}", at=f"B:0.{i}") for i in range(1, 11))
        text = document(moves("A", a), records)
        game = parse(text)
        self.assertEqual(game.status, "ok")
        self.assertEqual([o.fields["at"] for o in game.operations[-2:]], ["B:0.9", "B:0.10"])
        r = self.report(text, ref)
        self.counts(r, 10, 10, 0, 10, 10, 0)
        wrong_tenth = self.report(text.replace("at=B:0.10", "at=B:0.1"), ref)
        self.assertEqual([wrong_tenth["counts"][k] for k in ("H", "S", "F")], [9, 1, 0])

    def test_at_uses_cumulative_board_ply_and_resets_for_next_gap(self):
        cycle = ["Nf3", "Nf6", "Ng1", "Ng8"] * 10
        a = moves("A", cycle[:39]) + "\n" + give("a1", cause="B:3", to="Ab", at="A:39.1")
        a += "\n" + give("a2", cause="B:6", piece="wP", to="Aw", at="A:39.2")
        a += "\n20a. Ng8\n" + give("a3", cause="B:9", piece="bN", to="Ab", at="A:40.1")
        b = give("b1", at="B:0.1") + "\n" + moves("B", A)
        game = parse(document(a, b))
        self.assertEqual(game.status, "ok")
        self.assertEqual([(o.board, o.gap) for o in game.operations],
                         [("A", 39), ("A", 39), ("A", 40), ("B", 0)])
        self.assertEqual([m.ply for m in game.moves if m.board == "A"], list(range(1, 41)))

    def test_at_does_not_sort_operations_into_number_order(self):
        ops = [op("r1"), op("r2", cause="A:9", piece="bN")]
        records = give("second", cause="A:9", piece="bN", at="B:1.2")
        records += "\n" + give("first", at="B:1.1")
        r = self.report(document(moves("A", A), standard_b(records)), reference(explanation(operations=ops)))
        self.assertEqual([o["fields"]["id"] for o in r["operations"]["submitted"]], ["second", "first"])
        self.assertEqual([r["counts"][k] for k in ("H", "S", "F")], [0, 2, 0])
        self.assertEqual([i["code"] for i in r["parse"]["issues"]], ["position", "position"])

    def test_joint_gap_interpretations_cannot_be_spliced(self):
        ops1 = [op("r1"), op("r2", cause="A:9", piece="bN")]
        ops2 = [{**o, "gap": 2} for o in ops1]
        ref = reference(explanation("both-gap-1", operations=ops1), explanation("both-gap-2", operations=ops2))
        records = "1B. Nf3\n" + give("first") + "\n1b. Nf6\n" + give("second", cause="A:9", piece="bN")
        r = self.report(document(moves("A", A), records), ref)
        self.assertEqual([r["counts"][k] for k in ("H", "K", "S", "F")], [1, 2, 1, 0])
        self.assertEqual(r["scores"]["reconstruction"], 80 * 12 / 19)

    def test_whole_move_and_operation_explanations_choose_joint_best(self):
        short_a = ["e4", "d5", "exd5"]
        other_a = ["d4", "d5", "c4"]
        first = explanation("moves-fit", a=short_a, b=["Nf3"], operations=[op(piece="bN")])
        second = explanation("operations-fit", a=other_a, b=["Nf3"], operations=[op()])
        r = self.report(document(moves("A", short_a), "1B. Nf3\n" + give()), reference(first, second))
        self.assertEqual(r["selected_explanation"], "moves-fit")
        self.counts(r, 4, 4, 0, 0, 1, 0)
        self.assertAlmostEqual(r["scores"]["automatic"], 5 + 80 * 4 / 6)
        self.assertEqual([x["automatic_score"] for x in r["explanations"]], [5 + 80 * 4 / 6, 5 + 80 * 3 / 7])

    def test_explanation_with_more_matches_wins_over_higher_table_score(self):
        long_a = ["e4", "d5", "exd5", "Nf6", "Nf3", "Nc6", "Nc3"]
        short = explanation("higher-ratio", a=["e4", "d5", "Nf3"], b=["Nf3"], operations=[])
        long = explanation("more-matches", a=long_a, b=["Nf3"], operations=[])
        report = self.report(document(moves("A", long_a[:3]), "1B. Nf3"), reference(short, long))

        self.assertEqual(report["selected_explanation"], "more-matches")
        self.assertEqual(report["reconstruction"]["matched_line_points"], 400)
        self.assertEqual(report["reconstruction"]["table_score"], 50)
        self.assertEqual(report["scores"]["reconstruction"], 40)
        self.assertEqual([row["table_score"] for row in report["explanations"]], [60, 50])

    def test_interpretation_search_is_not_first_candidate(self):
        bad = explanation("wrong-first", a=["d4"] + A[1:], operations=[op(piece="bN")])
        r = self.report(ref=reference(bad, explanation("right-second")))
        self.assertEqual(r["selected_explanation"], "right-second")
        self.assertEqual(r["scores"]["automatic"], 85)

    def test_board_sections_have_no_global_time_order(self):
        text = HEAD + "\n{[%wr board B]}\n" + standard_b() + "\n{[%wr board A]}\n" + moves("A", A) + "\n1-0\n"
        r = self.report(fixture_at(text))
        self.counts(r, 16, 16, 0, 1, 1, 0)

    def test_local_malformed_move_and_operation_recovery(self):
        a = moves("A", A).replace("2A. exd5", "2A. badSAN")
        b = standard_b("{[%wr give id=broken cause=A:3 to=Bb]}")
        r = self.report(document(a, b))
        self.counts(r, 15, 16, 0, 0, 1, 0)
        self.assertEqual(r["parse"]["status"], "recovered")
        self.assertEqual(r["moves"]["reference"][-1]["status"], "matched")

    def test_unclosed_structured_comment_recovers_at_next_number(self):
        b = standard_b("{[%wr give id=broken cause=A:3")
        r = self.report(document(moves("A", A), b))
        self.assertEqual(r["counts"]["C"], 16)
        self.assertIn("bad_comment", [i["code"] for i in r["parse"]["issues"]])

    def test_unclosed_give_preserves_shared_gap_slot_and_later_credit(self):
        ops = [op("r1"), op("r2", cause="A:6", piece="wP", to="Bw"),
               op("r3", cause="A:9", piece="bN")]
        ref = reference(explanation(operations=ops, before=[["r1", "r2"], ["r2", "r3"]]))
        middle = give("two", cause="A:6", piece="wP", to="Bw", at="B:1.2")
        records = "\n".join([give("one", at="B:1.1"), middle,
                               give("three", cause="A:9", piece="bN", at="B:1.3")])
        good = document(moves("A", A), standard_b(records))
        for broken in [middle[:-1], middle[:-2], middle.replace(" at=B:1.2", "")[:-1]]:
            with self.subTest(broken=broken):
                text = good.replace(middle, broken)
                game = parse(text)
                self.assertEqual([o.valid for o in game.operations], [True, False, True])
                self.assertEqual([(o.board, o.gap) for o in game.operations], [("B", 1)] * 3)
                self.assertIn("bad_comment", game.operations[1].errors)
                self.assertEqual(game.operations[2].fields["at"], "B:1.3")
                self.assertEqual(game.operations[2].errors, [])
                r = self.report(text, ref)
                self.counts(r, 16, 16, 0, 2, 3, 0)
                self.assertEqual([r["counts"][k] for k in ("S", "P")], [1, 3])
                self.assertEqual(r["scores"]["reconstruction"], 80 * 18 / 20)
                self.assertEqual([o["status"] for o in r["operations"]["submitted"]],
                                 ["matched", "substitution", "matched"])
                self.assertEqual(r["parse"]["status"], "recovered")

    def test_unclosed_take_preserves_slot_and_following_pawn_delivery(self):
        take = {"id": "source", "kind": "take", "cause": "A:1", "square": "f6",
                "piece": "wN", "board": "B", "gap": 0}
        pawn = op("pawn", cause="A:1", piece="wP", to="Bw", gap=0, reason="promotion-pawn")
        ref = reference(explanation(a=["a8=N+"], b=[], operations=[take, pawn],
                                    before=[["source", "pawn"]]))
        first = "{[%wr take id=t cause=A:1 square=f6 piece=wN at=B:0.1]}"
        good = document("1A. a8=N+", first + "\n" +
                        give("p", cause="A:1", piece="wP", to="Bw", at="B:0.2"))
        for broken in [first[:-1], first[:-2], first.replace(" at=B:0.1", "")[:-1]]:
            with self.subTest(broken=broken):
                text = good.replace(first, broken)
                game = parse(text)
                self.assertEqual([o.valid for o in game.operations], [False, True])
                self.assertEqual([o.kind for o in game.operations], ["take", "give"])
                self.assertIn("bad_comment", game.operations[0].errors)
                self.assertEqual(game.operations[1].fields["at"], "B:0.2")
                self.assertEqual(game.operations[1].errors, [])
                r = self.report(text, ref)
                self.counts(r, 1, 1, 0, 1, 2, 0)
                self.assertEqual([r["counts"][k] for k in ("S", "P")], [1, 2])
                self.assertEqual(r["scores"]["reconstruction"], 80 * 2 / 4)
                self.assertEqual([o["status"] for o in r["operations"]["submitted"]],
                                 ["substitution", "matched"])

    def test_unclosed_non_operation_comment_does_not_reserve_gap_slot(self):
        for broken in ["{ordinary explanation", "{[%wr giveaway id=ignored",
                       "{[%wr promotion take=t pawn-out=p"]:
            with self.subTest(broken=broken):
                text = document(moves("A", A), standard_b(broken + "\n" + give(at="B:1.1")))
                game = parse(text)
                self.assertEqual(len(game.operations), 1)
                self.assertTrue(game.operations[0].valid)
                self.assertEqual(game.operations[0].fields["at"], "B:1.1")
                self.counts(self.report(text), 16, 16, 0, 1, 1, 0)

    def test_unclosed_ordinary_comment_does_not_swallow_next_board(self):
        a = moves("A", A).replace("1A. e4", "1A. e4 {unclosed ordinary comment")
        r = self.report(document(a, standard_b()))
        self.counts(r, 15, 16, 0, 1, 1, 0)
        self.assertEqual(r["parse"]["status"], "recovered")

    def test_broken_comment_can_recover_at_same_line_explicit_marker(self):
        a = "1A. e4 {[%wr give id=broken 1a. d5\n" + "\n".join(move("A", i, s) for i, s in enumerate(A[2:], 3))
        r = self.report(document(a, standard_b()))
        # The parser retains both moves, but the mixed line gets no credit.
        self.counts(r, 14, 16, 0, 1, 1, 1)
        self.assertEqual(r["reconstruction"]["unmatched_submitted_lines"], 1)
        self.assertEqual(r["operations"]["submitted"][0]["status"], "extra")
        self.assertFalse(r["operations"]["submitted"][0]["valid"])

    def test_closed_ordinary_comment_with_numbered_candidates_stays_a_comment(self):
        ref = reference(explanation(a=["e4"], b=[], operations=[]))
        r = self.report(document("{\n1A. e4\n}\n1A. d4"), ref)
        self.counts(r, 0, 1, 0, 0, 0, 0)

    def test_missing_san_recovers_at_next_explicit_number(self):
        a = moves("A", A).replace("2A. exd5", "2A.")
        r = self.report(document(a, standard_b()))
        self.counts(r, 15, 16, 0, 1, 1, 0)

    def test_wrong_board_is_local_and_next_record_recovers(self):
        a = moves("A", A).replace("2A. exd5", "2B. exd5")
        r = self.report(document(a, standard_b()))
        self.assertEqual(r["counts"]["C"], 15)
        self.assertEqual(r["counts"]["E"], 1)
        self.assertIn("wrong_board", [i["code"] for i in r["parse"]["issues"]])

    def test_variations_and_comment_candidates_are_not_searched(self):
        a = "1A. d4 (1A. e4 (1a. d5)) {1A. e4} " + "\n".join(move("A", i, s) for i, s in enumerate(A[1:], 2))
        r = self.report(document(a, standard_b()))
        self.counts(r, 14, 16, 0, 1, 1, 0)

    def test_result_requires_one_correct_header_and_final_terminator(self):
        good = document(moves("A", A), standard_b())
        for text in [good.replace('[Result "1-0"]', '[Result "0-1"]'), good.rstrip()[:-3] + "0-1\n",
                     good + '1A. e4\n', good.replace('[Result "1-0"]', '[Result "1-0"]\n[Result "1-0"]')]:
            with self.subTest(text=text[-35:]):
                self.assertEqual(self.report(text)["scores"]["result"], 0)

    def test_promotion_objects_associate_by_cause_without_public_classification(self):
        take = {"id": "source", "kind": "take", "cause": "A:1", "square": "f6", "piece": "wN", "board": "B", "gap": 0}
        pawn = op("pawn", cause="A:1", piece="wP", to="Bw", gap=0, reason="promotion-pawn")
        ref = reference(explanation(a=["a8=N+"], b=[], operations=[take, pawn]))
        text = document("1A. a8=N+",
                        "{[%wr take id=my_take cause=A:1 square=f6 piece=wN]}\n" +
                        give("my_pawn", cause="A:1", piece="wP", to="Bw"))
        r = self.report(text, ref)
        self.counts(r, 1, 1, 0, 2, 2, 0)
        self.assertEqual(r["parse"]["status"], "ok")
        self.assertEqual(r["scores"]["result"], 5)
        self.assertTrue(all("role" not in o and "reason" not in o["fields"]
                            for o in r["operations"]["submitted"]))
        self.assertEqual([o["role"] for o in r["operations"]["reference"]],
                         ["promotion-take", "promotion-pawn-delivery"])
        self.assertEqual(r["operations"]["reference"][1]["fields"]["reason"], "promotion-pawn")
        self.assertEqual([o["fields"]["at"] for o in r["operations"]["submitted"]], ["B:0.1", "B:0.2"])
        missing_take_at = self.report(text.replace(" at=B:0.1", ""), ref)
        self.assertEqual([missing_take_at["counts"][k] for k in ("H", "S", "F")], [1, 1, 0])
        self.assertEqual(missing_take_at["operations"]["submitted"][0]["differences"], {"syntax": ["position"]})
        self.assertEqual(missing_take_at["scores"]["result"], 5)
        wrong_san = self.report(text.replace("a8=N+", "a8=Q+"), ref)
        self.counts(wrong_san, 0, 1, 0, 2, 2, 0)
        self.assertEqual(wrong_san["scores"]["result"], 5)
        for original, changed in [("square=f6", "square=e6"), ("piece=wN", "piece=wR"),
                                  ("piece=wP", "piece=bP"), ("to=Bw", "to=Bb")]:
            with self.subTest(changed=changed):
                wrong_field = self.report(text.replace(original, changed), ref)
                self.assertEqual([wrong_field["counts"][k] for k in ("H", "S", "F")], [1, 1, 0])
                self.assertEqual(wrong_field["scores"]["result"], 5)

    def test_promotion_cause_errors_are_replacements_without_repair_or_archive_loss(self):
        take = {"id": "source", "kind": "take", "cause": "A:1", "square": "f6",
                "piece": "wN", "board": "B", "gap": 0}
        pawn = op("pawn", cause="A:1", piece="wP", to="Bw", gap=0, reason="promotion-pawn")
        ref = reference(explanation(a=["a8=N+", "e5"], b=[], operations=[take, pawn]))
        good_take = "{[%wr take id=t cause=A:1 square=f6 piece=wN]}"
        good_pawn = give("p", cause="A:1", piece="wP", to="Bw")
        for target in ("take", "give"):
            for cause in ("A:2", "B:99", "wrong"):
                with self.subTest(target=target, cause=cause):
                    records = [good_take, good_pawn]
                    index = int(target == "give")
                    records[index] = records[index].replace("cause=A:1", f"cause={cause}")
                    game = parse(document("1A. a8=N+\n1a. e5", "\n".join(records)))
                    original_fields = [dict(o.fields) for o in game.operations]

                    def observe_submission(submitted, explanation):
                        self.assertEqual(submitted, game)
                        self.assertEqual([o.fields for o in submitted.operations], original_fields)
                        return {"status": "not_run", "first_inconsistency": None}

                    r = score_game(game, ref, replay=observe_submission)
                    self.assertEqual([r["counts"][k] for k in ("H", "S", "F")], [1, 1, 0])
                    self.assertEqual(r["scores"]["result"], 5)
                    self.assertEqual(r["operations"]["submitted"][index]["fields"]["cause"], cause)
                    self.assertEqual([o.fields for o in game.operations], original_fields)

    def test_capture_promotion_keeps_both_gives_and_take_for_one_cause(self):
        take = {"id": "source", "kind": "take", "cause": "A:1", "square": "f6",
                "piece": "wN", "board": "B", "gap": 0}
        capture = op("captured", cause="A:1", piece="bR", gap=0)
        pawn = op("pawn", cause="A:1", piece="wP", to="Bw", gap=0, reason="promotion-pawn")
        ops = [capture, take, pawn]
        first = give("c", cause="A:1", piece="bR")
        second = "{[%wr take id=t cause=A:1 square=f6 piece=wN]}"
        third = give("p", cause="A:1", piece="wP", to="Bw")
        for reversed_reference in (False, True):
            with self.subTest(reversed_reference=reversed_reference):
                ref = reference(explanation(a=["bxa8=N+"], b=[],
                                            operations=ops[::-1] if reversed_reference else ops,
                                            before=[["captured", "source"], ["source", "pawn"]]))
                good = self.report(document("1A. bxa8=N+", "\n".join([first, second, third])), ref)
                self.counts(good, 1, 1, 0, 3, 3, 0)
                self.assertEqual(good["parse"]["status"], "ok")
                self.assertEqual(good["scores"]["result"], 5)
                swapped = self.report(document("1A. bxa8=N+", "\n".join([third, second, first])), ref)
                self.assertEqual([swapped["counts"][k] for k in ("H", "S", "F")], [1, 2, 0])

    def test_same_cause_gives_allow_multiple_replacement_candidates(self):
        ops = [op("captured", cause="A:1", piece="bR", gap=0),
               op("pawn", cause="A:1", piece="wP", to="Bw", gap=0, reason="promotion-pawn"),
               {"id": "source", "kind": "take", "cause": "A:1", "square": "f6",
                "piece": "wN", "board": "B", "gap": 0}]
        ref = reference(explanation(a=["bxa8=N+"], b=[], operations=ops))
        wrong = give("one", cause="A:1", piece="bQ")
        for records, expected in [([wrong], [0, 1, 0]),
                                  ([wrong, give("two", cause="A:1", piece="bB")], [0, 2, 0]),
                                  ([wrong, give("two", cause="A:1", piece="bB"),
                                    give("three", cause="A:1", piece="bN")], [0, 2, 1]),
                                  ([wrong, give("pawn", cause="A:1", piece="wP", to="Bw")], [1, 1, 0]),
                                  ([give("pawn", cause="A:1", piece="wP", to="Bw"), wrong], [1, 1, 0])]:
            with self.subTest(records=records):
                r = self.report(document("1A. bxa8=N+", "\n".join(records)), ref)
                self.assertEqual([r["counts"][k] for k in ("H", "S", "F")], expected)
                self.assertEqual(r["scores"]["result"], 5)

    def test_duplicate_promotion_records_are_extra_after_one_to_one_matches(self):
        take = {"id": "source", "kind": "take", "cause": "A:1", "square": "f6",
                "piece": "wN", "board": "B", "gap": 0}
        pawn = op("pawn", cause="A:1", piece="wP", to="Bw", gap=0, reason="promotion-pawn")
        ref = reference(explanation(a=["a8=N+"], b=[], operations=[take, pawn],
                                    before=[["source", "pawn"]]))
        take_record = "{[%wr take id=t cause=A:1 square=f6 piece=wN]}"
        pawn_record = give("p", cause="A:1", piece="wP", to="Bw")
        for extra in (take_record.replace("id=t", "id=duplicate"),
                      give("duplicate", cause="A:1", piece="wP", to="Bw")):
            with self.subTest(extra=extra):
                r = self.report(document("1A. a8=N+", "\n".join([take_record, pawn_record, extra])), ref)
                self.counts(r, 1, 1, 0, 2, 2, 1)
                self.assertEqual(r["counts"]["S"], 0)
                self.assertEqual(r["scores"]["result"], 5)

    def test_reason_is_an_unsupported_local_field(self):
        for reason in ("capture", "promotion-pawn"):
            with self.subTest(reason=reason):
                record = give().replace(" piece=", f" reason={reason} piece=")
                r = self.report(document(moves("A", A), standard_b(record)))
                self.assertEqual([r["counts"][k] for k in ("H", "S", "F")], [0, 1, 0])
                self.assertEqual(r["operations"]["submitted"][0]["errors"], ["unknown_field"])
                self.assertEqual(r["scores"]["result"], 5)

    def test_promotion_annotation_is_an_unknown_structure(self):
        take = {"id": "source", "kind": "take", "cause": "A:1", "square": "f6",
                "piece": "wN", "board": "B", "gap": 0}
        pawn = op("pawn", cause="A:1", piece="wP", to="Bw", gap=0, reason="promotion-pawn")
        ref = reference(explanation(a=["a8=N+"], b=[], operations=[take, pawn]))
        a = "1A. a8=N+\n{[%wr promotion take=t pawn-out=p]}"
        b = "{[%wr take id=t cause=A:1 square=f6 piece=wN at=B:0.1]}\n"
        b += give("p", cause="A:1", piece="wP", to="Bw", at="B:0.2")
        r = self.report(document(a, b), ref)
        self.counts(r, 1, 1, 0, 2, 2, 0)
        self.assertEqual([i["code"] for i in r["parse"]["issues"]], ["unknown_operation"])
        self.assertEqual(r["scores"]["result"], 0)

    def test_zero_reference_objects_does_not_award_automatic_full_marks(self):
        r = self.report(document(""), reference(explanation(a=[], b=[], operations=[])))
        self.assertEqual(r["scores"]["reconstruction"], 0)
        self.assertEqual(r["operations"]["status"], "no_reference_objects")

    def test_approved_rules_and_replay_interface(self):
        r = self.report(evaluation=approved(), replay=lambda game, ref: {"status": "passed", "first_inconsistency": None})
        self.assertEqual(r["scores"]["total"], 100)
        failure = self.report(evaluation=approved(), replay=lambda game, ref: {"status": "failed", "first_inconsistency": "A:3"})
        self.assertEqual(failure["scores"]["total"], 100)
        self.assertEqual(failure["legality"]["status"], "undetermined")
        unapproved = self.report(evaluation={"schema": "wr-rule-evaluation/0.1", "status": "draft"})
        self.assertIsNone(unapproved["scores"]["rules"])
        no_rubric = approved()
        del no_rubric["rubric"]
        with self.assertRaisesRegex(ValueError, "rubric"):
            self.report(evaluation=no_rubric)

    def test_legal_inexact_reconstruction_keeps_partial_credit(self):
        cycle=["Nf3", "Nf6", "Ng1", "Ng8"]
        ref=reference(explanation(a=cycle*5,b=[],operations=[]))
        for submitted, points in [
            (cycle * 4 + cycle[:3], 76),
            (cycle * 4 + cycle[:2], 72),
            (cycle * 5, 80),
        ]:
            with self.subTest(points=points):
                r=self.report(document(moves("A",submitted)),ref,evaluation=approved(),replay=replay_game)
                self.assertEqual(r["legality"]["status"],"legal")
                self.assertEqual(r["scores"]["reconstruction"],points)

    def test_unchecked_replay_keeps_score(self):
        r=self.report(evaluation=approved())
        self.assertEqual(r["scores"]["total"],100)

    def test_fixed_headers_are_required_for_any_credit(self):
        good = document(moves("A", A), standard_b())
        baseline = self.report(good, evaluation=approved(), replay=replay_game)
        self.assertEqual(baseline["replay"]["status"], "passed")
        for key, actual, wrong in [("Event", "Task game", "Other game"),
                                   ("WRFormat", "BPGN-WR", "OtherFormat"),
                                   ("Site", "Provided video", "Other footage"),
                                   ("Date", "????.??.??", "2023.02.26"),
                                   ("Round", "-", "Final"),
                                   ("WhiteA", "Rosenstein", "So"),
                                   ("BlackA", "Praggnanandhaa", "Aronian"),
                                   ("WhiteB", "So", "Rosenstein"),
                                   ("BlackB", "Aronian", "Praggnanandhaa")]:
            with self.subTest(header=key):
                text = good.replace(f'[{key} "{actual}"]', f'[{key} "{wrong}"]')
                r = self.report(text, evaluation=approved(), replay=replay_game)
                self.assertEqual(r["parse"]["status"], "recovered")
                self.assertEqual(len(r["parse"]["issues"]), 1)
                self.assertEqual(r["parse"]["issues"][0]["code"], "header_value")
                self.assertIn(key, r["parse"]["issues"][0]["message"])
                self.assertEqual(r["counts"], baseline["counts"])
                self.assertFalse(r["archive_format"]["passed"])
                self.assertTrue(r["result"]["correct"])
                self.assertEqual(r["scores"]["total"], 0)
                self.assertEqual(r["legality"]["status"], "legal")

    def test_unknown_header_fails_format_and_preserves_match_diagnostics(self):
        text = document(moves("A", A), standard_b())
        baseline = self.report(text, evaluation=approved(), replay=replay_game)
        changed = text.replace('[Event "Task game"]', '[Event "Task game"]\n[Foo "bar"]')
        r = self.report(changed, evaluation=approved(), replay=replay_game)
        self.assertEqual(r["counts"], baseline["counts"])
        self.assertEqual(r["reconstruction"]["base_score"], 80)
        self.assertEqual(r["scores"]["reconstruction"], 0)
        self.assertEqual(r["scores"]["result"], 0)
        self.assertEqual(r["scores"]["total"], 0)
        self.assertEqual(r["legality"]["status"], "legal")
        self.assertEqual([i["code"] for i in r["archive_format"]["issues"]], ["unknown_header"])
        self.assertEqual(r["archive_format"]["issues"][0]["line"], 2)

    def test_mate_violation_only_excludes_the_move_after_mate(self):
        mate = ["e4", "e5", "Bc4", "Nc6", "Qh5", "Nf6", "Qxf7#"]
        b = "1B. Nf3\n" + give(cause="A:7")
        # Exact object fixtures isolate the joint replay requirement.
        ref = reference(explanation(a=mate+["Ke7"], b=["Nf3"], operations=[op(cause="A:7")]))
        r = self.report(document(moves("A", mate+["Ke7"]), b), ref, evaluation=approved(), replay=replay_game)
        self.counts(r, 8, 9, 0, 1, 1, 0)
        self.assertAlmostEqual(r["scores"]["total"], 20 + 80 * 9 / 11)
        self.assertEqual(r["moves"]["submitted"][7]["status"], "replay_conflict")
        self.assertEqual(r["operations"]["submitted"][0]["status"], "matched")
        self.assertEqual(r["parse"]["status"], "ok")
        self.assertEqual(r["replay"]["status"], "failed")

    def test_bad_private_reference_is_an_input_error(self):
        for row in [explanation(operations=[op(), op("duplicate")]),
                    explanation(operations=[{k: v for k, v in op().items() if k != "reason"}]),
                    explanation(operations=[op(reason="unknown")]),
                    explanation(operations=[op(reason="promotion-pawn"), op("duplicate", reason="promotion-pawn")]),
                    explanation(operations=[op()], before=[["pawn", "pawn"]]),
                    explanation(a=["?"], operations=[]),
                    explanation(operations=[{**op(), "gap": 999}])]:
            with self.subTest(row=row):
                with self.assertRaises(ValueError):
                    load_reference(reference(row))

    def test_missing_game_and_cli_json_contract(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            ref_path = folder / "reference.json"
            ref_path.write_text(json.dumps(reference()), encoding="utf-8")
            game_path = folder / "game.bpgn"
            cli = [sys.executable, "-B", "-X", "utf8", str(Path(__file__).with_name("score.py")), str(game_path), str(ref_path)]
            missing = subprocess.run(cli, capture_output=True, encoding='utf8', check=True)
            report = json.loads(missing.stdout)
            self.assertEqual(report["parse"]["status"], "missing")
            self.assertEqual(report["scores"]["automatic"], 0)
            game_path.write_text(document(moves("A", A), standard_b()), encoding="utf-8")
            evaluation = folder / "evaluation.json"
            no_evaluation = subprocess.run(cli + ["--evaluation", str(evaluation)], capture_output=True, encoding='utf8', check=True)
            self.assertEqual(json.loads(no_evaluation.stdout)["rules"]["status"], "unscored")
            self.assertEqual(parse_file(game_path).status, "ok")
            game_path.write_bytes(b"\xff")
            self.assertEqual(parse_file(game_path).status, "unreadable")


if __name__ == "__main__":
    unittest.main()
