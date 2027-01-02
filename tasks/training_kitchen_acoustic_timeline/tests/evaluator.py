#!/usr/bin/env python3
"""Score the rotating kitchen reconstruction with the mother task's five components."""
from __future__ import annotations

import argparse
import json
import math
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from statistics import mean
from itertools import combinations
from collections import defaultdict
from typing import Any

GT = Path(__file__).resolve().parent / "ground_truth/reconstructions.json"
T_COLLAR = Decimal("0.75")
DELIVERABLE = "forensic_reconstruction.json"
REQUIRED = {"camera_sync_offsets_s", "events", "zone_timeline_1hz", "counts", "answers"}
TASK_ID = "training_kitchen_acoustic_timeline"
SCORE_VERSION = "kitchen-mono-revised"
CONTACT_CLASSES = {"crack_pair", "board_cut", "rim_run"}
DOORS = {"fridge_cycle", "oven_cycle"}
FRAMES = {"cam_a": 6450, "cam_b": 6600, "cam_c": 6450}
MAX_OFFSET = 10
SCHEMA = json.loads(Path(__file__).with_name("contract.json").read_text())["evaluation"]["public_schema"]
CONTACT_TOL = Decimal("0.08")


def _reject_constant(token: str):
    raise ValueError(f"Invalid JSON constant {token}")


def _number(value: Any) -> bool:
    if isinstance(value, Decimal):
        return value.is_finite()
    return type(value) is int or (type(value) is float and math.isfinite(value))


def _distance(first, second):
    # Compare the decimal timecodes before converting assignment costs to floats.
    return abs(Decimal(str(first)) - Decimal(str(second)))


def score_sync(pred: Any, gt: dict[str, float]) -> tuple[float, dict]:
    det, per, errs = {}, [], []
    for cam, g in gt.items():
        offset = pred[cam]
        p = float(Decimal(offset))
        e = float(_distance(offset, g)) if math.isfinite(p) else math.inf
        errs.append(e)
        in_range = -MAX_OFFSET <= offset <= MAX_OFFSET
        s = 1.0 if e <= 0.35 else 0.0 if e >= 1.50 else 1.0 - (e - 0.35) / 1.15
        if not in_range:
            s = 0.0
        det[cam] = {"pred": p if math.isfinite(p) else None, "gt": g,
                    "err_s": round(e, 3) if math.isfinite(e) else None,
                    "score": round(s, 4), "in_range": in_range}
        per.append(s)
    n = len(gt)
    summ = {
        "MAE_s": round(mean(errs), 3) if all(map(math.isfinite, errs)) else None,
        "acc@0.35s": sum(e <= 0.35 for e in errs) / n,
        "acc@0.5s": sum(e <= 0.5 for e in errs) / n,
    }
    return round(5.0 * mean(per), 4), {"per_camera": det, **summ}


def detection(matches, predicted, expected):
    return {"tp": matches, "fp": predicted - matches, "fn": expected - matches,
            "f1": 2 * matches / max(1, predicted + expected)}


def by_source(events):
    groups = defaultdict(list)
    for index, event in enumerate(events):
        groups[event["actor_id"], event["class"]].append(index)
    return groups


def assign_events(pred, truth, offsets):
    """Maximize cardinality, then minimize total endpoint error, within each source."""
    import numpy as np
    from scipy.optimize import linear_sum_assignment

    pairs = {}
    candidates = by_source(pred)
    for source, rows in by_source(truth).items():
        cols = candidates[source]
        if not cols:
            continue
        costs = np.zeros((len(rows), len(cols)))
        for i, row in enumerate(rows):
            event = truth[row]
            for j, col in enumerate(cols):
                other = pred[col]
                delta = _distance(event["t_start"], other["t_start"])
                collar = Decimal("0.35") if event["class"] in DOORS else T_COLLAR
                if delta > collar:
                    continue
                if event["zone_id"] != "UNKNOWN" and event["zone_id"] != other["zone_id"]:
                    continue
                if _distance(event["t_end"], other["t_end"]) > collar or not half_overlap(event, other):
                    continue
                if not supported(other, event, offsets):
                    continue
                costs[i, j] = float(delta + _distance(event["t_end"], other["t_end"])) - 2 * (len(rows) + 1)
        r, c = linear_sum_assignment(costs)
        for i, j in zip(r, c):
            if costs[i, j] < 0:
                pairs[rows[i]] = cols[j]
    return pairs


def half_overlap(a, b):
    start = Decimal(str(a["t_start"]))
    end = Decimal(str(a["t_end"]))
    other_start = Decimal(str(b["t_start"]))
    other_end = Decimal(str(b["t_end"]))
    intersection = min(end, other_end) - max(start, other_start)
    return 2 * intersection >= max(end, other_end) - min(start, other_start)


def supported(prediction, event, offsets):
    citation = prediction["evidence"]
    offset = offsets[citation["camera"]]
    if not -MAX_OFFSET <= offset <= MAX_OFFSET:
        return False
    frame_start = Fraction(citation["frame"], 30) + Fraction(str(offset))
    frame_end = frame_start + Fraction(1, 30)
    start, end = (Fraction(str(prediction[key])) for key in ("t_start", "t_end"))
    if frame_start >= end or frame_end <= start:
        return False
    return any(citation["camera"] == window["camera"] and citation["cue"] == window["cue"]
               and window["first"] <= citation["frame"] <= window["last"]
               for window in event["windows"])


def active_layers(events):
    """One set of concurrent attributed classes at each covered second."""
    layers = defaultdict(set)
    for event in events:
        for second in range(math.floor(event["t_start"]), math.ceil(event["t_end"])):
            layers[second].add((event["actor_id"], event["class"]))
    return layers


def score_contacts(pred, truth, full):
    matched = 0
    for row, col in full.items():
        items = iter(sorted(pred[col].get("contacts_s", [])))
        current = next(items, None)
        for time in sorted(truth[row].get("contacts_s", [])):
            target = Decimal(str(time))
            while current is not None and current < target - CONTACT_TOL:
                current = next(items, None)
            if current is not None and current <= target + CONTACT_TOL:
                matched += 1
                current = next(items, None)
    return detection(matched, sum(len(e.get("contacts_s", [])) for e in pred),
                     sum(len(e.get("contacts_s", [])) for e in truth))


def simultaneous(events):
    groups = {"same_class": {}, "different_classes": {}}
    indices = [i for i, e in enumerate(events) if e["class"] not in DOORS]
    for i, j in combinations(indices, 2):
        a, b = events[i], events[j]
        if a["actor_id"] == b["actor_id"]:
            continue
        same = a["class"] == b["class"]
        if same and a["class"] == "crack_pair":
            if any(len(e.get("contacts_s", [])) != 2 for e in (a, b)):
                continue
            start = max(min(e["contacts_s"]) for e in (a, b))
            end = min(max(e["contacts_s"]) for e in (a, b))
            if end <= start:
                continue
        else:
            start = max(a["t_start"], b["t_start"])
            end = min(a["t_end"], b["t_end"])
            if Decimal(str(end)) - Decimal(str(start)) < 1:
                continue
        kind = "same_class" if same else "different_classes"
        intersection = {"t_start": start, "t_end": end}
        if same and a["class"] == "crack_pair":
            attacks = sorted((t, e["actor_id"]) for e in (a, b) for t in e["contacts_s"])
            intersection["order"] = [actor for _, actor in attacks]
        groups[kind][(i, j)] = intersection
    return groups


def three_way_scenes(events):
    """Intersect the three actors' timelines, including visits that mask off-screen work."""
    scenes = {}
    active = []
    for index in sorted(range(len(events)), key=lambda i: events[i]["t_start"]):
        latest = events[index]
        start = latest["t_start"]
        active = [i for i in active if events[i]["t_end"] > start]
        candidates = [i for i in active if events[i]["actor_id"] != latest["actor_id"]]
        for i, j in combinations(candidates, 2):
            first, second = events[i], events[j]
            if first["actor_id"] == second["actor_id"]:
                continue
            trio = (first, second, latest)
            if all(event["class"] in DOORS for event in trio):
                continue
            end = min(event["t_end"] for event in trio)
            if Decimal(str(end)) - Decimal(str(start)) >= 1:
                scenes[tuple(sorted((i, j, index)))] = {"t_start": start, "t_end": end}
        active.append(index)
    return scenes


def matched_intersections(submitted, expected, assignment):
    matched = 0
    for indices, interval in expected.items():
        if not all(index in assignment for index in indices):
            continue
        key = tuple(sorted(assignment[index] for index in indices))
        overlap = submitted.get(key)
        if overlap and interval.get("order") == overlap.get("order") and half_overlap(interval, overlap):
            matched += 1
    return detection(matched, len(submitted), len(expected))


def actor_links(events):
    by_actor = defaultdict(list)
    for i, event in enumerate(events):
        by_actor[event["actor_id"]].append(i)
    links = set()
    for indices in by_actor.values():
        indices.sort(key=lambda i: (events[i]["t_start"], events[i]["class"], events[i]["t_end"]))
        links.update(zip(indices, indices[1:]))
    return links


def score_events(pred, events, offsets):
    truth = [e for e in events if e["class"] not in DOORS]
    doors = [e for e in events if e["class"] in DOORS]
    expected = truth + doors
    operations = [event for event in pred if event["class"] not in DOORS]
    assignment = assign_events(pred, expected, offsets)
    full = {row: col for row, col in assignment.items() if row < len(truth)}
    submitted, actual = active_layers(operations), active_layers(truth)
    layers = sum(submitted.get(t) == target for t, target in actual.items())
    components = {
        "complete_intervals": detection(len(full), len(operations), len(truth)),
        "layers": detection(layers, len(submitted), len(actual)),
        "contacts": score_contacts(pred, truth, full),
    }
    intersections = simultaneous(pred)
    for kind, targets in simultaneous(expected).items():
        components[kind] = matched_intersections(intersections[kind], targets, full)
    components["three_way"] = matched_intersections(
        three_way_scenes(pred), three_way_scenes(expected), assignment)
    links = actor_links(pred)
    targets = actor_links(expected)
    hits = sum((assignment.get(i), assignment.get(j)) in links for i, j in targets)
    components["actor_links"] = detection(hits, len(links), len(targets))

    weights = {"complete_intervals": 12, "layers": 6, "contacts": 8, "same_class": 12,
               "different_classes": 6, "three_way": 10, "actor_links": 6}
    applicable = sum(weights[key] for key, data in components.items()
                     if data["tp"] or data["fp"] or data["fn"])
    weighted = sum(weights[key] * data["f1"] for key, data in components.items())
    points = 60 * weighted / applicable if applicable else 0
    for data in components.values():
        data["f1"] = round(data["f1"], 6)
    matched = {expected[row]["id"]: pred[col]["id"] for row, col in assignment.items()}
    visits = detection(len(assignment) - len(full), len(pred) - len(operations), len(doors))
    return round(points, 4), {"cycles": visits, **components, "matched_ids": matched}


def _segments(labels: list[str]) -> tuple[list[str], list[int], list[int]]:
    lab, st, en = [], [], []
    for i, x in enumerate(labels):
        if i == 0 or x != labels[i - 1]:
            lab.append(x)
            st.append(i)
            if i > 0:
                en.append(i)
    en.append(len(labels))
    return lab, st, en


def _levenshtein(p: list[str], y: list[str]) -> float:
    import numpy as np

    m, n = len(p), len(y)
    D = np.zeros((m + 1, n + 1))
    D[:, 0] = np.arange(m + 1)
    D[0, :] = np.arange(n + 1)
    for i in range(1, m + 1):
        for j in range(1, n + 1):
            D[i, j] = min(D[i - 1, j] + 1, D[i, j - 1] + 1, D[i - 1, j - 1] + (0 if p[i - 1] == y[j - 1] else 1))
    return (1 - D[m, n] / max(m, n, 1)) * 100


def _f_score(pred: list[str], gt: list[str], overlap: float) -> float:
    import numpy as np

    pl, ps, pe = _segments(pred)
    gl, gs, ge = _segments(gt)
    tp = fp = 0
    hits = np.zeros(len(gl))
    for j in range(len(pl)):
        inter = np.minimum(pe[j], np.array(ge)) - np.maximum(ps[j], np.array(gs))
        union = np.maximum(pe[j], np.array(ge)) - np.minimum(ps[j], np.array(gs))
        iou = (1.0 * inter / union) * np.array([pl[j] == g for g in gl])
        idx = int(np.argmax(iou))
        if iou[idx] >= overlap and not hits[idx]:
            tp += 1
            hits[idx] = 1
        else:
            fp += 1
    fn = len(gl) - hits.sum()
    prec = tp / max(1, tp + fp)
    rec = tp / max(1, tp + fn)
    return 0.0 if prec + rec == 0 else 2 * prec * rec / (prec + rec) * 100


def seg_metrics(pred: list[str], gt: list[str]) -> dict[str, float]:
    acc = 100.0 * sum(1 for a, b in zip(pred, gt) if a == b) / len(gt)
    pl = _segments(pred)[0]
    gl = _segments(gt)[0]
    return {"Acc": acc, "Edit": _levenshtein(pl, gl), "F1@10": _f_score(pred, gt, 0.10),
            "F1@25": _f_score(pred, gt, 0.25), "F1@50": _f_score(pred, gt, 0.50)}


def _pred_seq(rows: Any, actor: str, duration: int, zones: set[str]) -> list[str]:
    seq = ["UNKNOWN"] * duration
    if isinstance(rows, list):
        for row in rows:
            if not isinstance(row, dict):
                continue
            t, zone = row.get("t"), row.get(actor)
            if type(t) is int and 0 <= t < duration and isinstance(zone, str) and zone in zones:
                seq[t] = zone
    return seq


def score_doors(rows, gt_rows, cycles):
    excluded = set()
    for cycle in cycles:
        for key in ("t_start", "t_end"):
            edge = cycle[key]
            second = math.floor(edge)
            if _distance(edge, second + .5) <= Decimal("0.12"):
                excluded.add((second, cycle["zone_id"][0]))

    def openings(records):
        return {(row["t"], station) for row in records for station in row.get("open_stations", [])} - excluded

    reported, actual = openings(rows), openings(gt_rows)
    return {**detection(len(reported & actual), len(reported), len(actual)),
            "excluded": sorted(excluded)}


def score_timeline(rows, gt_rows, actors, zones, duration, cycles, visits) -> tuple[float, dict]:
    details, actor_scores = {}, []
    for actor in actors:
        expected = _pred_seq(gt_rows, actor, duration, zones)
        predicted = _pred_seq(rows, actor, duration, zones)
        totals = {}
        supported = 0
        start = 0
        while start < duration:
            if expected[start] == "UNKNOWN":
                start += 1
                continue
            end = start + 1
            while end < duration and expected[end] != "UNKNOWN":
                end += 1
            length = end - start
            for name, score in seg_metrics(predicted[start:end], expected[start:end]).items():
                totals[name] = totals.get(name, 0.0) + length * score
            supported += length
            start = end
        metrics = {name: score / supported for name, score in totals.items()}
        if metrics:
            actor_scores.append(float(mean(metrics.values())) / 100.0)
        details[actor] = {"supported_seconds": supported,
                          "raw": {name: round(score, 2) for name, score in metrics.items()}}
    score = mean(actor_scores) if actor_scores else 0.0
    doors = score_doors(rows, gt_rows, cycles)
    points = 9 * score + 3 * doors["f1"] + 3 * visits["f1"]
    return round(points, 4), {"operators": details, "open_stations": doors, "visits": visits}


def score_counts(pred: Any, gt: dict[str, int]) -> tuple[float, dict]:
    det, per, rel, obo = {}, [], [], []
    for k, g in gt.items():
        value = pred.get(k)
        p = value if type(value) is int and value >= 0 else None
        if p is None:
            s, e = 0.0, None
        else:
            e = abs(p - g)
            s = 1.0 if e == 0 else 0.5 if e == 1 else 0.0
        per.append(s)
        rel.append(Decimal(1) if e is None else Decimal(e) / max(1, g))
        obo.append(1.0 if (e is not None and e <= 1) else 0.0)
        det[k] = {"pred": p, "gt": g, "score": s}
    relative_error = float(mean(rel))
    return round(5.0 * mean(per), 4), {
        "items": det, "MAE_rel": round(relative_error, 4) if math.isfinite(relative_error) else None,
        "OBO": round(mean(obo), 4),
        "exact_acc": round(sum(1 for d in det.values() if d["score"] == 1.0) / len(gt), 4),
    }


def _validate_submission(pred):
    if not isinstance(pred, dict) or not REQUIRED <= pred.keys():
        raise ValueError("missing required report sections")
    actors = SCHEMA["actors"]
    zones = SCHEMA["zones"]
    offsets = pred["camera_sync_offsets_s"]
    if not isinstance(offsets, dict) or any(not _number(offsets.get(cam)) for cam in FRAMES):
        raise ValueError("three finite camera offsets required")
    events = pred["events"]
    if not isinstance(events, list):
        raise ValueError("events must be a list")
    ids = set()
    for index, event in enumerate(events):
        label = f"events[{index}]"
        if not isinstance(event, dict):
            raise ValueError(f"{label} must be an object")
        key = event.get("id")
        if not isinstance(key, str) or not key.strip() or key in ids:
            raise ValueError(f"{label} needs a unique nonblank ID")
        ids.add(key)
        if event.get("actor_id") not in actors or event.get("zone_id") not in zones:
            raise ValueError(f"{label} has an unknown actor or zone")
        if event.get("class") not in SCHEMA["classes"]:
            raise ValueError(f"{label} has an unknown class")
        start, end = event.get("t_start"), event.get("t_end")
        if not _number(start) or not _number(end) or not 0 <= start < end <= 215:
            raise ValueError(f"{label} has an invalid interval")
        hits = event.get("contacts_s", [])
        if not isinstance(hits, list) or (hits and event["class"] not in CONTACT_CLASSES):
            raise ValueError(f"{label} has invalid contacts")
        if any(not _number(t) or not start <= t < end for t in hits):
            raise ValueError(f"{label} contact outside interval")
        cite = event.get("evidence")
        if not isinstance(cite, dict) or cite.get("cue") not in SCHEMA["cues"]:
            raise ValueError(f"{label} needs a listed visual cue")
        frame = cite.get("frame")
        if type(frame) is not int or not 0 <= frame < FRAMES.get(cite.get("camera"), 0):
            raise ValueError(f"{label} needs an in-range camera frame")

    rows = pred["zone_timeline_1hz"]
    if not isinstance(rows, list) or len(rows) != 215:
        raise ValueError("expected 215 trajectory rows")
    seconds = set()
    for row in rows:
        if not isinstance(row, dict) or type(row.get("t")) is not int or not 0 <= row["t"] < 215:
            raise ValueError("invalid trajectory second")
        seconds.add(row["t"])
        if any(row.get(actor) not in zones for actor in actors):
            raise ValueError("missing or invalid trajectory zone")
        opened = row.get("open_stations", [])
        if not isinstance(opened, list) or not set(opened) <= set("ABC") or len(set(opened)) != len(opened):
            raise ValueError("open_stations must list distinct stations")
    if len(seconds) != 215:
        raise ValueError("repeated trajectory second")
    counts = pred["counts"]
    if not isinstance(counts, dict) or any(type(counts.get(k)) is not int or counts[k] < 0
                                          for k in SCHEMA["counts"]):
        raise ValueError("each count must be a nonnegative integer")
    if not isinstance(pred["answers"], dict):
        raise ValueError("answers must be an object")
    for qid, question in SCHEMA["questions"].items():
        entry = pred["answers"].get(qid)
        if not isinstance(entry, dict) or not isinstance(entry.get("answer"), list):
            raise ValueError(f"{qid} needs an answer array")
        values = entry["answer"]
        if question["type"] == "list":
            if any(value not in actors for value in values):
                raise ValueError(f"{qid} expects actor IDs")
        elif any(not _number(v) or not 0 <= v <= 215 or (qid == "Q2" and v == 215) for v in values):
            raise ValueError(f"{qid} expects seconds")
        groups = entry.get("evidence")
        if not isinstance(groups, list):
            raise ValueError(f"{qid} needs an evidence array")
        for group in groups:
            if not isinstance(group, list) or not group or len(set(group)) != len(group) or not set(group) <= ids:
                raise ValueError(f"{qid} group needs distinct submitted event IDs")


def attack_citations(events, reference, matched):
    """Recover the reported attack order from the cited pairs and their primary contacts."""
    by_id = {event["id"]: event for event in events}
    attacks = []
    for event in reference:
        if event["class"] != "crack_pair" or event["id"] not in matched:
            continue
        row = by_id[matched[event["id"]]]
        if len(row.get("contacts_s", [])) != 2:
            continue
        hits = sorted(row["contacts_s"])
        if any(_distance(t, observed) > CONTACT_TOL for t, observed in zip(sorted(event["contacts_s"]), hits)):
            continue
        attacks.append(row)
    intersections = simultaneous(attacks)["same_class"]
    selected = {index for pair in intersections for index in pair}
    order = sorted((t, attacks[i]["actor_id"], attacks[i]["id"])
                   for i in selected for t in attacks[i]["contacts_s"])
    return [{key} for _, _, key in order]


def score_qa(pred, expected, matched, attacks):
    items = {}
    for qid, spec in SCHEMA["questions"].items():
        target = expected[qid]
        answer = pred[qid]["answer"]
        if spec["type"] == "times":
            tol = Decimal(str(spec["tol"]))
            values_ok = len(answer) == len(target["answer"]) and all(
                _distance(a, b) <= tol for a, b in zip(answer, target["answer"]))
        else:
            values_ok = answer == target["answer"]
        groups = [{matched.get(key) for key in group} for group in target["evidence"]]
        cited = [set(group) for group in pred[qid]["evidence"]]
        evidence_ok = groups == cited and (qid != "Q9" or cited == attacks)
        items[qid] = {"values": values_ok, "evidence": evidence_ok,
                      "correct": values_ok and evidence_ok}
    count = sum(row["correct"] for row in items.values())
    return 1.5 * count, {"items": items, "correct": count}


def score_explanation(pred, gt):
    sync, alignment = score_sync(pred["camera_sync_offsets_s"], gt["camera_sync_offsets_s"])
    events, operations = score_events(pred["events"], gt["events"], pred["camera_sync_offsets_s"])
    doors = [event for event in gt["events"] if event["class"] in DOORS]
    trajectory, locations = score_timeline(
        pred["zone_timeline_1hz"], gt["zone_timeline_1hz"], SCHEMA["actors"],
        set(SCHEMA["zones"]), 215, doors, operations["cycles"])
    counts, totals = score_counts(pred["counts"], gt["counts"])
    matched = operations["matched_ids"]
    attacks = attack_citations(pred["events"], gt["events"], matched)
    qa, questions = score_qa(pred["answers"], gt["answers"], matched, attacks)
    scores = {"sync_5": sync, "events_60": events, "timeline_15": trajectory, "counts_5": counts, "qa_15": qa}
    return {"score": round(sum(scores.values()), 4), "subscores": scores,
            "sync": alignment, "events": operations, "timeline": locations, "counts": totals, "qa": questions}


def evaluate(pred_path: Path, gt_path: Path) -> dict:
    gt = json.loads(gt_path.read_text(encoding="utf-8"))
    base = {"task_id": TASK_ID, "version": gt["version"], "score_version": SCORE_VERSION}
    if not gt["alternatives"]:
        raise ValueError("no adjudicated reconstruction")
    try:
        pred = json.loads(pred_path.read_text(encoding="utf-8-sig"),
                          parse_float=Decimal, parse_constant=_reject_constant)
        _validate_submission(pred)
    except (OSError, TypeError, ValueError, ArithmeticError, RecursionError) as exc:
        return {**base, "status": "hard_gate_failed", "score": 0.0,
                "hard_gates": {"submission_structure": False}, "reason": str(exc)}

    scores = [score_explanation(pred, ref) for ref in gt["alternatives"]]
    winner = max(range(len(scores)), key=lambda i: scores[i]["score"])
    return {**base, "status": "scored", "hard_gates": {"submission_structure": True},
            "reason": None, "explanation": winner, **scores[winner]}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--submission", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path("results/verifier/score.json"))
    parser.add_argument("--gt", type=Path, default=GT)
    args = parser.parse_args()
    try:
        result = evaluate(args.submission / DELIVERABLE, args.gt)
        receipt = json.dumps(result, indent=2, allow_nan=False)
    except Exception as exc:
        result = {"task_id": TASK_ID, "score_version": SCORE_VERSION,
                  "status": "evaluation_error", "score": None,
                  "hard_gates": {}, "reason": f"{type(exc).__name__}: {exc}"}
        receipt = json.dumps(result, indent=2, allow_nan=False)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(receipt + "\n", encoding="utf-8")
    print(json.dumps({key: result[key] for key in ("status", "score", "hard_gates", "subscores", "reason")
                      if key in result}))
    return 2 if result["score"] is None else 0


if __name__ == "__main__":
    raise SystemExit(main())
