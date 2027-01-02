"""Exact line scoring for BPGN-WR, using only the Python standard library."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, replace
from fractions import Fraction
from pathlib import Path
from typing import Callable

try:
    from .bpgn import CAUSE, FIELDS, REFERENCE_FIELDS, IDENTIFIER, PIECE, SAN, SQUARE, Game, Operation, effective_records, parse_file, role
    from .rule_review import POLICY, penalties, rubric, validate_evaluation
except ImportError:
    from bpgn import CAUSE, FIELDS, REFERENCE_FIELDS, IDENTIFIER, PIECE, SAN, SQUARE, Game, Operation, effective_records, parse_file, role
    from rule_review import POLICY, penalties, rubric, validate_evaluation


@dataclass
class ReferenceMove:
    board: str
    ply: int
    san: str


@dataclass
class ReferenceOperation:
    id: str
    kind: str
    fields: dict[str, str]
    board: str
    gap: int

    @property
    def role(self):
        return role(self.kind, self.fields)

    @property
    def key(self):
        return self.fields["cause"], self.role


@dataclass
class Explanation:
    id: str
    result: str
    moves: list[ReferenceMove]
    operations: list[ReferenceOperation]
    successors: list[int]


ReplayHook = Callable[[Game, Explanation], dict]


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def load_reference(data: dict) -> list[Explanation]:
    """Validate the private interchange schema, without board-state replay."""
    _require(isinstance(data, dict) and data.get("schema") == "wr-reference/0.1", "reference.schema must be wr-reference/0.1")
    rows = data.get("explanations")
    _require(isinstance(rows, list) and rows, "reference.explanations must be a nonempty list of complete explanations")
    explanations, names = [], set()
    for row in rows:
        _require(isinstance(row, dict), "Each complete explanation must be an object")
        name = row.get("id")
        _require(isinstance(name, str) and name and name not in names, "Explanation IDs must be unique and nonempty")
        names.add(name)
        _require(row.get("result") in {"1-0", "0-1", "1/2-1/2"}, f"{name}: the reference result must be known")
        boards = row.get("moves")
        _require(isinstance(boards, dict) and set(boards) == {"A", "B"}, f"{name}: moves must contain complete SAN arrays for A and B")
        moves = []
        for board in ("A", "B"):
            _require(isinstance(boards[board], list), f"{name}: moves.{board} must be an array")
            for ply, san in enumerate(boards[board], 1):
                _require(isinstance(san, str) and SAN.fullmatch(san), f"{name}: {board}:{ply} invalid reference SAN")
                moves.append(ReferenceMove(board, ply, san))
        _require(isinstance(row.get("operations"), list), f"{name}: operations must be an array")
        operations, keys, ids = [], set(), {}
        for obj in row["operations"]:
            _require(isinstance(obj, dict), f"{name}: a cross-board reference entry must be an object")
            kind = obj.get("kind")
            _require(kind in {"give", "take"}, f"{name}: operation.kind must be give or take")
            expected = REFERENCE_FIELDS[kind] | {"kind", "board", "gap"}
            _require(set(obj) == expected, f"{name}: operation fields must be {sorted(expected)}")
            fields = {k: obj[k] for k in sorted(REFERENCE_FIELDS[kind])}
            _require(all(isinstance(v, str) for v in fields.values()), f"{name}: operation fields must be strings")
            ident, cause = fields["id"], fields["cause"]
            _require(IDENTIFIER.fullmatch(ident) and ident not in ids, f"{name}: invalid or duplicate operation ID")
            _require(CAUSE.fullmatch(cause), f"{name}: invalid cause")
            _require(int(cause[2:]) <= len(boards[cause[0]]), f"{name}: cause exceeds the reference move list")
            _require(PIECE.fullmatch(fields["piece"]), f"{name}: invalid piece")
            _require(obj["board"] in {"A", "B"}, f"{name}: invalid operation.board")
            gap = obj["gap"]
            _require(type(gap) is int and 0 <= gap <= len(boards[obj["board"]]), f"{name}: gap is outside the reference board range")
            if kind == "give":
                _require(fields["reason"] in {"capture", "promotion-pawn"}, f"{name}: invalid reason")
                _require(fields["to"] in {"Aw", "Ab", "Bw", "Bb"}, f"{name}: invalid to value")
                _require(fields["to"][0] == obj["board"], f"{name}: give must be on the receiving board")
            else:
                _require(SQUARE.fullmatch(fields["square"]), f"{name}: invalid square")
            op = ReferenceOperation(ident, kind, fields, obj["board"], gap)
            _require(op.key not in keys, f"{name}: duplicate reference slot (cause, role)")
            keys.add(op.key)
            ids[ident] = len(operations)
            operations.append(op)
        # Gap order is mandatory. Inside one gap only declared edges impose order.
        successors = [0] * len(operations)
        for i, left in enumerate(operations):
            for j, right in enumerate(operations):
                if left.board == right.board and left.gap < right.gap:
                    successors[i] |= 1 << j
        before = row.get("before", [])
        _require(isinstance(before, list), f"{name}: before must be an array of ID pairs")
        for edge in before:
            _require(isinstance(edge, list) and len(edge) == 2 and all(isinstance(x, str) and x in ids for x in edge), f"{name}: before references an unknown operation")
            i, j = (ids[x] for x in edge)
            _require(operations[i].board == operations[j].board, f"{name}: before specifies local order on one board")
            successors[i] |= 1 << j
        for k in range(len(operations)):
            for i in range(len(operations)):
                if successors[i] & (1 << k):
                    successors[i] |= successors[k]
        _require(not any(mask & (1 << i) for i, mask in enumerate(successors)), f"{name}: the local ordering constraints contain a cycle")
        explanations.append(Explanation(name, row["result"], moves, operations, successors))
    return explanations


def _lcs(submitted, reference, equal):
    """Maximum one-to-one order-preserving alignment in the original sequences."""
    n, m = len(submitted), len(reference)
    dp = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            dp[i][j] = max(dp[i + 1][j], dp[i][j + 1])
            if equal(submitted[i], reference[j]):
                dp[i][j] = max(dp[i][j], 1 + dp[i + 1][j + 1])
    pairs, i, j = [], 0, 0
    while i < n and j < m:
        if equal(submitted[i], reference[j]) and dp[i][j] == 1 + dp[i + 1][j + 1]:
            pairs.append((submitted[i], reference[j]))
            i, j = i + 1, j + 1
        elif dp[i + 1][j] == dp[i][j]:
            i += 1
        else:
            j += 1
    return pairs


def _move_equal(move, ref):
    return move.valid and move.board == ref.board and move.ply == ref.ply and move.san == ref.san


def score_moves(game: Game, explanation: Explanation, pairs=None) -> dict:
    if pairs is None:
        pairs = []
        for board in ("A", "B"):
            pairs.extend(_lcs(
                [m for m in game.moves if m.board == board],
                [m for m in explanation.moves if m.board == board], _move_equal,
            ))
    matched_sub = {m.index for m, _ in pairs}
    matched_ref = {(r.board, r.ply): m.index for m, r in pairs}
    refs = {(r.board, r.ply): r for r in explanation.moves}
    slots = defaultdict(list)
    for move in game.moves:
        slots[move.board, move.ply].append(move)
    counts = Counter((m.board, m.ply) for m in game.moves)
    E = sum(max(0, count - int(slot in refs)) for slot, count in counts.items())
    owner = {}
    for slot, records in slots.items():
        if slot in matched_ref:
            owner[slot] = matched_ref[slot]
        elif slot in refs:
            # Diagnostic attribution only; C was already optimized by the LCS.
            owner[slot] = min(records, key=lambda m: (not _move_equal(m, refs[slot]), m.index)).index
    submitted_diff, ref_diff = [], []
    statuses = {}
    for move in game.moves:
        slot = move.board, move.ply
        if move.index in matched_sub:
            status = "matched"
        elif "replay_conflict" in move.errors:
            status = "replay_conflict"
        elif slot not in refs or owner.get(slot) != move.index:
            status = "extra"
        elif _move_equal(move, refs[slot]):
            status = "order_conflict"
        elif move.san == "?":
            status = "unknown"
        elif not move.valid:
            status = "invalid"
        else:
            status = "substitution"
        statuses[move.index] = status
        submitted_diff.append({**asdict(move), "status": status, "expected": refs[slot].san if slot in refs else None})
    for ref in explanation.moves:
        sub = owner.get((ref.board, ref.ply))
        ref_diff.append({**asdict(ref), "status": statuses[sub] if sub is not None else "missing", "submission": sub})
    return {"C": len(pairs), "N": len(explanation.moves), "E": E, "submitted": submitted_diff, "reference": ref_diff}


def _signature(op):
    """All scored operation attributes except cause and user-chosen ID."""
    return op.kind, op.fields.get("piece"), op.fields.get("to"), op.fields.get("square"), op.board, op.gap


def _full_equal(op, ref):
    return op.valid and op.fields.get("cause") == ref.fields["cause"] and _signature(op) == _signature(ref)


def _cause_only(op, ref):
    missing = (FIELDS[op.kind] | {"at"}) - op.fields.keys()
    allowed_errors = {"invalid_cause"}
    if missing == {"cause"}:
        allowed_errors.add("missing_field")
    return (
        missing <= {"cause"}
        and set(op.errors) <= allowed_errors
        and op.fields.get("cause") != ref.fields["cause"]
        and _signature(op) == _signature(ref)
    )


def _matching(edges: dict[int, list[int]]) -> dict[int, int]:
    """Maximum bipartite matching by augmenting paths, never first-fit allocation."""
    owners = {}

    def augment(sub, seen):
        for ref in edges[sub]:
            if ref in seen:
                continue
            seen.add(ref)
            if ref not in owners or augment(owners[ref], seen):
                owners[ref] = sub
                return True
        return False

    for sub in edges:
        augment(sub, set())
    return {sub: ref for ref, sub in owners.items()}


def _substitutions(submitted: list[Operation], refs: list[ReferenceOperation], full: dict[int, int]):
    """Maximize S after fixed full matches, including residual cause uniqueness.

    Same-cause replacements may disambiguate cause-only replacements. Cause-only
    replacements cannot circularly establish each other's uniqueness.
    """
    available_s = [s for s, op in enumerate(submitted) if s not in full and "replay_conflict" not in op.errors]
    used_r = set(full.values())
    available_r = [r for r in range(len(refs)) if r not in used_r]
    groups = defaultdict(list)
    for r in available_r:
        groups[_signature(refs[r])].append(r)
    primary, secondary = {}, {}
    for s in available_s:
        primary[s] = [r for r in available_r
                      if submitted[s].kind == refs[r].kind
                      and submitted[s].fields.get("cause") == refs[r].fields["cause"]]
        secondary[s] = [r for r in available_r if _cause_only(submitted[s], refs[r])]
    potential = {s: primary[s] + [r for r in secondary[s] if r not in primary[s]] for s in available_s}
    upper = len(_matching(potential))
    simple = {s: primary[s] + [r for r in secondary[s] if len(groups[_signature(refs[r])]) == 1] for s in available_s}
    best = _matching(simple)
    if len(best) == upper:
        return best
    # Only groups with multiple indistinguishable causes need an exact branch.
    ambiguous_signatures = {
        _signature(refs[r]) for s in available_s for r in secondary[s]
        if len(groups[_signature(refs[r])]) > 1
    }
    ambiguous = {r for r in available_r if _signature(refs[r]) in ambiguous_signatures}
    targets = [r for r in available_r if r in ambiguous]
    fixed = {}

    def search(i):
        nonlocal best
        if len(best) == upper:
            return
        fixed_refs = set(fixed.values())
        optimistic = {s: [r for r in potential[s] if r not in fixed_refs] for s in available_s if s not in fixed}
        if len(fixed) + len(_matching(optimistic)) <= len(best):
            return
        if i == len(targets):
            remaining_counts = Counter(_signature(refs[r]) for r in available_r if r not in fixed_refs)
            edges = {}
            for s in available_s:
                if s in fixed:
                    continue
                # Decisions for ambiguous targets are now fixed; unmatched ones
                # are available only as uniquely located cause-only replacements.
                p = [r for r in primary[s] if r not in ambiguous and r not in fixed_refs]
                q = [r for r in secondary[s] if r not in fixed_refs and remaining_counts[_signature(refs[r])] == 1]
                edges[s] = p + [r for r in q if r not in p]
            candidate = {**fixed, **_matching(edges)}
            if len(candidate) > len(best):
                best = candidate
            return
        r = targets[i]
        for s in available_s:
            if s not in fixed and r in primary[s]:
                fixed[s] = r
                search(i + 1)
                del fixed[s]
        search(i + 1)

    search(0)
    return best


def _operation_assignment(game: Game, explanation: Explanation):
    """Exact lexicographic (H,S) optimization with local partial orders."""
    submitted, refs = game.operations, explanation.operations
    candidates = []
    for s, op in enumerate(submitted):
        matches = [r for r, ref in enumerate(refs) if _full_equal(op, ref)]
        if matches:
            candidates.append((s, matches))
    suffix = [0] * (len(candidates) + 1)
    for i in range(len(candidates) - 1, -1, -1):
        suffix[i] = suffix[i + 1]
        for r in candidates[i][1]:
            suffix[i] |= 1 << r
    best_h, best_s = -1, -1
    best_full, best_replacements, full = {}, {}, {}
    absolute_h = len(_matching(dict(candidates)))

    def search(i, mask):
        nonlocal best_h, best_s, best_full, best_replacements
        if best_h == absolute_h and best_s == min(len(submitted) - best_h, len(refs) - best_h):
            return
        possible = suffix[i] & ~mask
        # A later submission cannot match an object that must precede an
        # already selected object on the same board.
        for r in range(len(refs)):
            if possible & (1 << r) and explanation.successors[r] & mask:
                possible &= ~(1 << r)
        bound = len(full) + min(len(candidates) - i, possible.bit_count())
        if bound < best_h:
            return
        if bound == best_h and best_s == min(len(submitted) - best_h, len(refs) - best_h):
            return
        if i == len(candidates):
            h = len(full)
            if h < best_h:
                return
            replacements = _substitutions(submitted, refs, full)
            s = len(replacements)
            if (h, s) > (best_h, best_s):
                best_h, best_s = h, s
                best_full, best_replacements = dict(full), replacements
            return
        s, matches = candidates[i]
        for r in matches:
            if possible & (1 << r):
                full[s] = r
                search(i + 1, mask | (1 << r))
                del full[s]
        search(i + 1, mask)

    search(0, 0)
    return best_full, best_replacements


def score_operations(game: Game, explanation: Explanation, full=None) -> dict:
    if full is None:
        full, replacements = _operation_assignment(game, explanation)
    else:
        replacements = _substitutions(game.operations, explanation.operations, full)
    associations = {**full, **replacements}
    inverse = {r: s for s, r in associations.items()}
    submitted_diff = []
    fields = ("cause", "piece", "to", "square")
    for s, op in enumerate(game.operations):
        r = associations.get(s)
        status = ("replay_conflict" if "replay_conflict" in op.errors else
                  "matched" if s in full else "substitution" if s in replacements else "extra")
        diff = {**asdict(op), "status": status, "reference": explanation.operations[r].id if r is not None else None}
        if r is not None:
            ref = explanation.operations[r]
            differences = {k: {"submitted": op.fields.get(k), "expected": ref.fields.get(k)} for k in fields if op.fields.get(k) != ref.fields.get(k)}
            for k in ("board", "gap"):
                if getattr(op, k) != getattr(ref, k):
                    differences[k] = {"submitted": getattr(op, k), "expected": getattr(ref, k)}
            if not op.valid:
                differences["syntax"] = op.errors
            if status == "substitution" and not differences:
                differences["order"] = "Excluded from the maximum order-preserving match within one complete explanation"
            diff["differences"] = differences
        submitted_diff.append(diff)
    reference_diff = []
    for r, op in enumerate(explanation.operations):
        s = inverse.get(r)
        reference_diff.append({**asdict(op), "role": op.role, "status": submitted_diff[s]["status"] if s is not None else "missing", "submission": s})
    H, S, P = len(full), len(replacements), len(game.operations)
    return {"H": H, "K": len(explanation.operations), "F": P - H - S, "S": S, "P": P, "submitted": submitted_diff, "reference": reference_diff}


def _rules(evaluation):
    clauses = rubric()
    maximum = sum(row['weight'] for row in clauses.values())
    if evaluation is None:
        return {"status": "unscored", "score": None, "max_score": maximum, "reason": "No approved evaluation.json was supplied"}
    _require(isinstance(evaluation, dict) and evaluation.get("schema") == "wr-rule-evaluation/0.1", "evaluation.schema must be wr-rule-evaluation/0.1")
    if evaluation.get("status") != "approved":
        return {"status": "unscored", "score": None, "max_score": maximum, "reason": "The rule review has not been approved"}
    _require(isinstance(evaluation.get("rubric"), str) and evaluation["rubric"].strip(), "The approved evaluation must identify the rubric path or version")
    rules = evaluation.get("rules")
    _require(isinstance(rules, dict), "evaluation.rules must be an object")
    score = rules.get("score")
    _require(type(score) in {int, float} and 0 <= score <= maximum, f"rules.score must be in 0..{maximum:g}")
    weight = next(iter(clauses.values()))["weight"]
    correct = rules.get("correct_rules")
    _require(type(correct) is int and 0 <= correct <= len(clauses), "rules.correct_rules must count complete and correct clauses")
    deductions = penalties()
    counts = {key: rules.get(key) for key in deductions}
    for key, count in counts.items():
        _require(type(count) is int and count >= 0, f"rules.{key} must be a nonnegative integer")
    expected = max(0, weight * correct - sum(deductions[key] * count for key, count in counts.items()))
    _require(score == expected, "rules.score must use whole-clause credit and both per-claim deductions, with no partial credit within a clause")
    return {"status": "scored", "score": score, "max_score": maximum,
            "correct_rules": correct, **counts, "evaluation": evaluation}


def _fraction(numerator, denominator):
    return Fraction(numerator, denominator) if denominator else Fraction(0)


def _result(game, explanation):
    correct = (
        game.input_status == "read"
        and game.header_counts.get("Result") == 1
        and game.headers.get("Result") == explanation.result
        and game.results == [explanation.result]
        and not game.trailing_content
    )
    return {"correct": correct, "expected": explanation.result,
            "header": game.headers.get("Result"), "terminators": game.results}


# Errors confined to an individual scored record affect that record. Global
# archive structure, fixed headers and unique IDs are required for any credit.
ARCHIVE_ISSUES = {
    "bad_header", "unknown_header", "duplicate_header", "late_header", "missing_header", "header_value",
    "invalid_result", "missing_or_multiple_result", "result_mismatch", "duplicate_result",
    "after_result", "bad_board", "repeated_board", "missing_board", "variation",
    "unmatched_parenthesis", "unclosed_variation", "unknown_operation",
    "duplicate_id",
}


def scoring_points():
    rows = {}
    for line in POLICY.read_text(encoding="utf-8").splitlines():
        fields = [x.strip() for x in line.strip().strip("|").split("|")]
        if len(fields) == 3 and re.fullmatch(r"S[12]", fields[0]):
            rows[fields[0]] = int(fields[2])
    _require(set(rows) == {"S1", "S2"}, "The scoring policy must list S1 and S2 for reconstruction and result")
    return rows["S1"], rows["S2"]


def check_archive_format(game):
    # A structured/global comment without a retained local object is a file error.
    local_operations = {(r.line, r.column) for r in game.operations}
    issues = [asdict(i) for i in game.issues
              if i.code in ARCHIVE_ISSUES
              or (i.code == "unexpected_token" and i.line not in game.malformed_body_lines)
              or (i.code in {"bad_comment", "bad_structure"} and (i.line, i.column) not in local_operations)]
    return {"passed": game.input_status == "read" and not issues, "issues": issues}


def _match_lines(game, explanation):
    """Maximize exact matches while respecting the mixed move/action order on each board."""
    move_refs = {(ref.board, ref.ply): ref for ref in explanation.moves}
    groups = {}
    for side in ("A", "B"):
        candidates = []
        for move in game.moves:
            ref = move_refs.get((side, move.ply))
            if move.board == side and ref is not None and _move_equal(move, ref):
                candidates.append((move.line, 2 * ref.ply, 1, 0, (move, ref)))
        for submitted, operation in enumerate(game.operations):
            if operation.board == side:
                for index, ref in enumerate(explanation.operations):
                    if _full_equal(operation, ref):
                        candidates.append((operation.line, 2 * ref.gap + 1, 1 << index,
                                           explanation.successors[index], (submitted, index)))
        # The state only needs the latest reference position and which of its
        # actions have been used. Earlier positions cannot be entered again.
        ordered = _group_candidates(candidates)
        complete = []
        previous, used = -1, 0
        for _, options in ordered:
            _, position, bit, successors, pair = options[0]
            if len(options) != 1 or previous > position or (previous == position and used & (bit | successors)):
                break
            complete.append(pair)
            used = bit | used if previous == position else bit
            previous = position
        else:
            groups[side] = complete
            continue
        states = {(-1, 0): ()}
        for _, options in ordered:
            next_states = states.copy()
            for (_, position, bit, successors, pair) in options:
                for (previous, used), matches in states.items():
                    if previous > position or (previous == position and used & (bit | successors)):
                        continue
                    key = (position, bit | used if previous == position else bit)
                    if len(next_states.get(key, ())) <= len(matches):
                        next_states[key] = (*matches, pair)
            states = next_states
        groups[side] = max(states.values(), key=len)
    pairs = [pair for group in groups.values() for pair in group]
    return [pair for pair in pairs if not isinstance(pair[0], int)], dict(
        pair for pair in pairs if isinstance(pair[0], int))


def _group_candidates(candidates):
    by_line = defaultdict(list)
    for candidate in candidates:
        by_line[candidate[0]].append(candidate)
    return sorted(by_line.items())


def score_game(game: Game, reference: dict, evaluation: dict | None = None, *, replay: ReplayHook | None = None) -> dict:
    """Compare one-record lines with each complete reference explanation."""
    explanations = load_reference(reference)
    rules = _rules(evaluation)
    weight, result_weight = scoring_points()
    archive_format = check_archive_format(game)
    format_passed = archive_format["passed"]
    scored_game, submitted_lines = effective_records(game)
    replay_result = {"status": "not_run", "first_inconsistency": None}
    if replay is not None:
        # Physical legality concerns the submitted artifact, not a reference candidate.
        replay_result = replay(scored_game, explanations[0])
        _require(isinstance(replay_result, dict) and replay_result.get("status") in {"passed", "failed", "not_run"}, "Replay must return a status of passed, failed, or not_run")
    legality = replay_result.get("legality", {
        "status": "legal" if replay_result["status"] == "passed" else "undetermined",
        "evidence": {"reason": "Replay passed" if replay_result["status"] == "passed" else "No physical legality determination was obtained"},
    })
    _require(legality.get("status") in {"legal", "illegal", "undetermined"}, "Legality must be legal, illegal, or undetermined")
    conflicts = {(item["kind"], item["index"]) for item in legality.get("conflicts", [])}

    def exclude(record, kind):
        if (kind, record.index) not in conflicts:
            return record
        return replace(record, valid=False, errors=[*record.errors, "replay_conflict"])

    if conflicts:
        scored_game = replace(scored_game,
                              moves=[exclude(move, "move") for move in scored_game.moves],
                              operations=[exclude(op, op.kind) for op in scored_game.operations])
    candidates = []
    chosen = chosen_priority = None
    for explanation in explanations:
        move_pairs, operation_pairs = _match_lines(scored_game, explanation)
        moves = score_moves(scored_game, explanation, move_pairs)
        operations = score_operations(scored_game, explanation, operation_pairs)
        result = _result(game, explanation)
        result_score = result_weight if result["correct"] else 0
        matched_lines = {row["line"] for block in (moves, operations) for row in block["submitted"]
                         if row["status"] == "matched"}
        reference_count = moves["N"] + operations["K"]
        unmatched_lines = sorted(submitted_lines - matched_lines)
        coverage = _fraction(len(matched_lines), reference_count)
        # Complete matches earn 100 points per line in the reconstruction table.
        matched_line_points = 100 * len(matched_lines)
        table_score = _fraction(matched_line_points, reference_count + len(unmatched_lines))
        reconstruction = weight * table_score / 100
        line_report = {"reference_lines": reference_count, "submitted_lines": len(submitted_lines),
                       "matched_lines": len(matched_lines), "unmatched_submitted_lines": len(unmatched_lines),
                       "unmatched_line_numbers": unmatched_lines, "reference_coverage": float(coverage),
                       "matched_line_points": matched_line_points, "table_score": float(table_score)}
        total = reconstruction + result_score
        for details, key in ((moves, "N"), (operations, "K")):
            details["status"] = "scored" if details[key] else "no_reference_objects"
        candidates.append({"id": explanation.id, **{k: moves[k] for k in ("C", "N", "E")},
                           **{k: operations[k] for k in ("H", "K", "F", "S")},
                           **line_report, "base_score": float(reconstruction),
                           "automatic_score": float(total), "exact_score": str(total)})
        priority = (len(matched_lines), matched_line_points, table_score)
        if chosen_priority is None or priority > chosen_priority:
            chosen_priority = priority
            chosen = total, reconstruction, explanation, moves, operations, result, result_score, line_report
    total, reconstruction, explanation, moves, operations, result, result_score, line_report = chosen
    scores = {"reconstruction": float(reconstruction), "result": result_score, "rules": rules["score"],
              "automatic": float(total), "total": float(total) + rules["score"] if rules["status"] == "scored" else None}
    if not format_passed:
        scores = dict.fromkeys(scores, 0)
    return {
        "schema": "wr-score/0.1", "selected_explanation": explanation.id,
        "counts": {**{k: moves[k] for k in ("C", "N", "E")}, **{k: operations[k] for k in ("H", "K", "F", "S", "P")}},
        "scores": {**scores, "automatic_max": weight + result_weight, "max_total": 100},
        "reconstruction": {"base_score": float(reconstruction), "score": float(reconstruction), "max_score": weight,
                           **line_report, "reference_objects": line_report["reference_lines"],
                           "matched": line_report["matched_lines"], "extras": line_report["unmatched_submitted_lines"],
                           "status": "scored"},
        "parse": game.report(), "moves": moves, "operations": operations,
        "archive_format": archive_format, "result": result, "rules": rules, "replay": replay_result, "legality": legality,
        "explanations": candidates,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("game", type=Path, help="Submitted game.bpgn")
    parser.add_argument("reference", type=Path, help="Private reference.json with complete explanations")
    parser.add_argument("--evaluation", type=Path, help="Separate approved rules evaluation.json")
    parser.add_argument("--rules", type=Path, help="Submitted rules file (defaults to rules.md alongside the game)")
    args = parser.parse_args(argv)
    try:
        reference = json.loads(args.reference.read_text(encoding="utf-8"))
        evaluation = None
        if args.evaluation:
            try:
                evaluation = json.loads(args.evaluation.read_text(encoding="utf-8"))
            except FileNotFoundError:
                pass
        if evaluation is not None:
            evaluation = validate_evaluation(args.rules or args.game.with_name("rules.md"), evaluation)
        try:
            from .replay import replay_game
        except ImportError:
            from replay import replay_game
        report = score_game(parse_file(args.game), reference, evaluation, replay=replay_game)
    except (OSError, UnicodeError, ValueError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
