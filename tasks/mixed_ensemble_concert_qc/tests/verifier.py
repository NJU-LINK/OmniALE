#!/usr/bin/env python3
"""Check fixed performer IDs and score matched anomaly records by interval IoU."""
from collections import Counter
from decimal import Context, Decimal, ROUND_UP
from fractions import Fraction
import json
import sys

from jsonschema import Draft202012Validator, validators


def enum(*values):
    return {"enum": list(values)}


DIRECTION = enum("louder", "quieter")
AUDIO_TIMING = enum("lead", "lag")
MIN_INTERVAL_IOU = Fraction(1, 2)
SCHEMA_DRAFT = "https://json-schema.org/draft/2020-12/schema"


def is_integer(checker, value):
    if isinstance(value, Decimal):
        return value == value.to_integral_value()
    return Draft202012Validator.TYPE_CHECKER.is_type(value, "integer")


Validator = validators.extend(
    Draft202012Validator,
    type_checker=Draft202012Validator.TYPE_CHECKER.redefine("integer", is_integer),
)

# Player count and parameter schema.
EVENTS = {
    "audio_click": (0, {}),
    "audio_clipping": (0, {"channels": enum("left", "right", "both")}),
    "audio_phrase_repeat": (0, {}),
    "gain_pumping": (0, {}),
    "global_tempo_drift": (0, {"direction": AUDIO_TIMING}),
    "local_video_freeze": (1, {}),
    "melody_sub": (1, {}),
    "micro_desync": (1, {"direction": AUDIO_TIMING}),
    "micro_ghost": (1, {}),
    "micro_mute": (1, {}),
    "micro_pan_swap": (2, {}),
    "noise_floor_jump": (0, {"direction": DIRECTION}),
    "room_reverb_mismatch": (0, {"tail_change": enum("longer", "shorter", "shape_only")}),
    "pitch_glide": (1, {"direction": enum("up", "down")}),
    "shadow_doubling": (2, {}),
    "stereo_collapse_mono": (0, {}),
    "timbre_sub": (1, {}),
    "video_motion_jump": (0, {}),
    "video_mirror_flip": (0, {}),
    "stereo_phase_cancellation": (0, {}),
}


def object_schema(properties, required=None):
    return {
        "type": "object", "properties": properties,
        "required": list(properties) if required is None else list(required),
        "additionalProperties": False,
    }


def performer_ids(pieces):
    return [f"P{number}" for number in range(1, sum(len(p["instruments"]) for p in pieces.values()) + 1)]


def player_row_schema(pieces):
    instruments = sorted({instrument for piece in pieces.values() for instrument in piece["instruments"]})
    return object_schema({
        "piece_id": enum(*pieces), "instrument": enum(*instruments),
        "stage_pos": {"type": "integer", "minimum": 1,
                      "maximum": max(len(p["instruments"]) for p in pieces.values())},
    })


def make_players_schema(pieces):
    return {
        "$schema": SCHEMA_DRAFT,
        "description": "List only the fixed performer IDs referenced in forensics.json, each exactly once, in ascending numerical order.",
        "type": "object",
        "properties": {name: {"$ref": "#/$defs/performer"} for name in performer_ids(pieces)},
        "additionalProperties": False,
        "$defs": {"performer": player_row_schema(pieces)},
    }


def anomaly_row_schema(pieces):
    row = object_schema({
        "piece_id": enum(*pieces), "type": enum(*EVENTS),
        "players": {"type": "array", "items": {"type": "string", "minLength": 1}, "uniqueItems": True},
        "start_sec": {"type": "number", "minimum": 0},
        "end_sec": {"type": "number", "minimum": 0},
        "params": {"type": "object"},
    })
    row["allOf"] = []
    for label, (count, fields) in EVENTS.items():
        params = object_schema(fields)
        row["allOf"].append({
            "if": {"properties": {"type": {"const": label}}},
            "then": {"properties": {"players": {"minItems": count, "maxItems": count}, "params": params}},
        })
    return row


def make_anomalies_schema(pieces):
    return {
        "$schema": SCHEMA_DRAFT, "type": "array",
        "items": {"$ref": "#/$defs/anomaly", "properties": {"players": {"items": enum(*performer_ids(pieces))}}},
        "$defs": {"anomaly": anomaly_row_schema(pieces)},
    }


class SubmissionObject(dict):
    """Keep duplicate member names visible for row-level evaluation."""

    def __init__(self, pairs):
        super().__init__()
        self.duplicate_keys = Counter()
        for key, value in pairs:
            if key in self:
                self.duplicate_keys[key] += 1
            self[key] = value


def has_duplicate_members(value):
    if isinstance(value, dict):
        return bool(getattr(value, "duplicate_keys", ())) or any(
            has_duplicate_members(item) for item in value.values()
        )
    if isinstance(value, list):
        return any(has_duplicate_members(item) for item in value)
    return False


def read_json(path, *, submission=False):
    def reject_constant(value):
        raise ValueError(f"Not a JSON number: {value}")

    def parse_decimal(token):
        # Preserve all supplied digits. Below the output float range, retain
        # the sign of nonzero values without expanding an unbounded denominator.
        context = Context(prec=len(token), Emin=sys.float_info.min_10_exp,
                          rounding=ROUND_UP, traps=[])
        return context.create_decimal(token)

    return json.loads(path.read_text(encoding="utf-8-sig"),
                      parse_int=Decimal if submission else int,
                      parse_float=parse_decimal if submission else Decimal,
                      parse_constant=reject_constant,
                      object_pairs_hook=SubmissionObject if submission else None)


def as_time(value):
    if isinstance(value, Decimal):
        return Fraction(value) if value else Fraction(0)
    return Fraction(str(value))


def position(player):
    return (player["piece_id"], player["stage_pos"], player["instrument"])


def expected_performers(pieces):
    ordered = sorted(pieces, key=lambda piece: pieces[piece]["start_sec"])
    seats = ((piece, seat, instrument) for piece in ordered
             for seat, instrument in enumerate(pieces[piece]["instruments"], 1))
    return dict(zip(performer_ids(pieces), seats, strict=True))


def in_order_ids(submitted, expected):
    """Keep a longest subsequence, preferring earlier issued IDs on ties."""
    ranks = {record_id: rank for rank, record_id in enumerate(expected)}
    paths = []
    for record_id in submitted:
        rank = ranks[record_id]
        prefix = min((path for path in paths if path[-1] < rank),
                     key=lambda path: (-len(path), path), default=())
        paths.append((*prefix, rank))
    best = min(paths, key=lambda path: (-len(path), path), default=())
    return {expected[rank] for rank in best}


def match_performers(players, pieces, expected, referenced):
    validator = Validator(player_row_schema(pieces))
    duplicates = getattr(players, "duplicate_keys", {})
    actual_order = [name for name in players if name in referenced and name in expected and name not in duplicates]
    missing = referenced - players.keys()
    unused = players.keys() - referenced
    unissued = players.keys() - expected.keys()
    content_correct = [name for name in actual_order if not has_duplicate_members(players[name])
                       and validator.is_valid(players[name]) and position(players[name]) == expected[name]]
    creditable = in_order_ids(content_correct, list(expected))
    misplaced = set(content_correct) - creditable
    correct = {name: identity for name, identity in expected.items() if name in creditable}
    return correct, {
        "correct": list(correct),
        "missing": sorted(missing),
        "incorrect": sorted((referenced & players.keys()) - correct.keys()),
        "unexpected": sorted(unissued),
        "unused_ids": sorted(unused),
        "extra_entry_count": sum(1 + duplicates.get(name, 0) for name in unused),
        "duplicate_ids": sorted(duplicates),
        "out_of_order_ids": [name for name in expected if name in misplaced],
        "id_layout_valid": not (missing or unused or unissued or duplicates or misplaced),
    }


def rows(events, pieces, indexed, *, private=False):
    """Validate anomaly rows against the fixed seat index before checking the submitted roster."""
    row_validator = Validator(anomaly_row_schema(pieces))
    valid, invalid = [], []
    for offset, event in enumerate(events, 1):
        fields = {k: v for k, v in event.items() if k not in {"id", "boundary_band"}} if private else event
        errors = [f"{'.'.join(map(str, err.path))}: {err.message}" for err in row_validator.iter_errors(fields)]
        if has_duplicate_members(event):
            errors.append("Anomaly record contains duplicate JSON fields")
        if errors:
            invalid.append({"row": offset, "errors": errors})
            continue
        piece = pieces[event["piece_id"]]
        start, end = event["start_sec"], event["end_sec"]
        interval = piece["start_sec"] <= start < end <= piece["end_sec"]
        identities = [indexed.get(name) for name in event["players"]]
        resolved = len(set(identities)) == len(identities) and all(
            ident is not None and ident[0] == event["piece_id"] for ident in identities
        )
        if not interval:
            errors.append("Interval falls outside the submitted piece's bounds in the released video")
        if not resolved:
            errors.append("Referenced player ID was not issued, is from another piece, or is referenced more than once")
        if errors:
            invalid.append({"row": offset, "errors": errors})
            continue
        identity = tuple(identities if event["type"] == "shadow_doubling" else sorted(identities))
        valid.append({**event, "row": offset, "identity": identity, "interval": (as_time(start), as_time(end))})
    return valid, invalid


def overlap(a, b):
    start, end = a
    other_start, other_end = b
    intersection = min(end, other_end) - max(start, other_start)
    return max(intersection, 0) / (max(end, other_end) - min(start, other_start))


def event_iou(reference, prediction):
    band = reference.get("boundary_band")
    if band is None:
        return overlap(reference["interval"], prediction)
    core_start, core_end = map(as_time, band["core"])
    outer_start, outer_end = map(as_time, band["outer"])
    start, end = prediction
    nearest = (min(max(start, outer_start), core_start),
               min(max(end, core_end), outer_end))
    return overlap(nearest, prediction)


def misses(ref, pred):
    fields = [k for k in ("piece_id", "type", "identity") if ref[k] != pred[k]]
    if ref["params"] != pred["params"]:
        fields.append("params")
    return fields


def assign(costs):
    """Rectangular Hungarian algorithm with exact rational costs; rows <= columns."""
    n = len(costs)
    m = len(costs[0])
    u, v = [0] * (n + 1), [0] * (m + 1)
    owner, previous = [0] * (m + 1), [0] * (m + 1)
    for row in range(1, n + 1):
        owner[0] = row
        j = 0
        minima, used = [None] * (m + 1), [False] * (m + 1)
        while True:
            used[j] = True
            i = owner[j]
            delta, next_j = None, 0
            for k in range(1, m + 1):
                if used[k]:
                    continue
                reduced = costs[i - 1][k - 1] - u[i] - v[k]
                if minima[k] is None or reduced < minima[k]:
                    minima[k], previous[k] = reduced, j
                if delta is None or minima[k] < delta:
                    delta, next_j = minima[k], k
            for k in range(m + 1):
                if used[k]:
                    u[owner[k]] += delta
                    v[k] -= delta
                else:
                    minima[k] -= delta
            j = next_j
            if owner[j] == 0:
                break
        while j:
            k = previous[j]
            owner[j] = owner[k]
            j = k
    return [(owner[j] - 1, j - 1) for j in range(1, m + 1) if owner[j]]


def key(event):
    return (event["piece_id"], event["interval"], event["type"], event["identity"],
            tuple(sorted((k, str(v)) for k, v in event["params"].items())))


def score(reference, players, events):
    pieces = reference["pieces"]
    expected_players = expected_performers(pieces)
    reference_players = {name: position(player) for name, player in reference["players_index"].items()}
    if Counter(reference_players.values()) != Counter(expected_players.values()):
        raise ValueError("Reference player index disagrees with the piece's stage positions")
    expected, invalid_ref = rows(reference["events"], pieces, reference_players, private=True)
    if not expected or invalid_ref:
        raise ValueError(f"Invalid reference anomaly: {invalid_ref}")
    valid, invalid = rows(events, pieces, expected_players)
    ignored = []
    if (cut_window := reference.get("ignored_click_window_sec")) is not None:
        left, right = map(as_time, cut_window)
        cut = as_time(pieces["piece_1"]["end_sec"])
        ignored = [event for event in valid if event["type"] == "audio_click"
                   and left <= event["interval"][0] < event["interval"][1] <= right
                   and cut in event["interval"]]
        ignored_rows = {event["row"] for event in ignored}
        valid = [event for event in valid if event["row"] not in ignored_rows]
    referenced = {name for event in valid for name in event["players"]}
    correct_players, index = match_performers(players, pieces, expected_players, referenced)
    actual = []
    for event in valid:
        if all(name in correct_players for name in event["players"]):
            actual.append(event)
        else:
            invalid.append({"row": event["row"], "errors": ["Referenced player is not correctly registered"]})
    expected.sort(key=key)
    actual.sort(key=key)
    edges = {}
    nearby = {}
    for i, ref in enumerate(expected):
        for j, pred in enumerate(actual):
            iou = event_iou(ref, pred["interval"])
            if not iou:
                continue
            fields = misses(ref, pred)
            if iou < MIN_INTERVAL_IOU:
                fields.append("interval")
            nearby.setdefault(j, []).append((i, iou, fields))
            if not fields:
                edges[i, j] = iou
    # A cardinality bonus greater than the total possible IoU makes TP the first objective.
    bonus = len(expected) + 1
    costs = [[-(bonus + edges[i, j]) if (i, j) in edges else 1 for j in range(len(actual))] + [0] * len(expected)
             for i in range(len(expected))]
    matched = sorted(pair for pair in assign(costs) if pair in edges)
    pred_used = {j for _, j in matched}
    ref_used = {i for i, _ in matched}
    roster_count = len(expected_players)
    roster_factor = Fraction(max(0, roster_count - index["extra_entry_count"]), roster_count)
    row_credit = {(i, j): edges[i, j] * (roster_factor if actual[j]["players"] else 1)
                  for i, j in matched}
    matches = [
        {"reference": expected[i]["id"], "row": actual[j]["row"],
         "iou": float(edges[i, j]), "row_score": float(100 * row_credit[i, j])}
        for i, j in matched
    ]
    unmatched = list(invalid)
    for j, pred in enumerate(actual):
        if j in pred_used:
            continue
        comparison = [{"reference": expected[i]["id"], "iou": float(iou), "fields": fields}
                      for i, iou, fields in nearby.get(j, [])]
        controls = [control["label"] for control in reference.get("controls", [])
                    if control["piece_id"] == pred["piece_id"] and overlap(
                        pred["interval"], (as_time(control["start_sec"]), as_time(control["end_sec"]))) > 0]
        unmatched.append({"row": pred["row"], "comparison": comparison, "controls": controls})
    p, n, tp = len(events) - len(ignored), len(expected), len(matches)
    extra = p - tp
    iou_sum = sum((edges[pair] for pair in matched), Fraction(0))
    anomaly_fraction = sum(row_credit.values(), Fraction(0)) / (n + extra)
    anomaly_table_score = 100 * anomaly_fraction
    return {
        "score": float(anomaly_table_score),
        "anomaly_table_score": float(anomaly_table_score),
        "players_correct": len(correct_players), "players_expected": len(referenced),
        "players_complete": len(correct_players) == len(referenced),
        "anomaly_fraction": float(anomaly_fraction),
        "iou_sum": float(iou_sum), "roster_credit_factor": float(roster_factor),
        "tp": tp, "fp": extra, "fn": n - tp,
        "credited_events": sum(credit > 0 for credit in row_credit.values()),
        "ignored_click_rows": sorted(event["row"] for event in ignored),
        "predictions": p, "references": n, "performer_checks": index, "matches": matches,
        "unmatched_predictions": sorted(unmatched, key=lambda e: e["row"]),
        "unmatched_references": [e["id"] for i, e in enumerate(expected) if i not in ref_used],
    }
