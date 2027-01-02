"""Deterministic host evaluator for fixed-ID guitar transcription."""
import argparse
from decimal import Decimal, InvalidOperation
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import stat

HERE = Path(__file__).resolve().parent
TASK_ID = "guitar_masked_note_recovery"
REVISION = "event-exact-v1"
NAME = "reconstructed_notes.json"
LIMIT = 1_048_576
TOLERANCE = Decimal("0.050")
IDS = tuple(f"E{i}_{j:02d}" for i, n in enumerate((14, 13, 14, 13, 9), 1)
            for j in range(1, n + 1))
METRICS = {"onset": (20, 63), "single_pitch": (30, 47), "multi_pitch": (50, 16)}


def unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return obj


def invalid_number(_):
    raise ValueError("Invalid JSON number")


def parse_events(data):
    doc = json.loads(data.decode("utf-8"), parse_int=Decimal, parse_float=Decimal,
                     parse_constant=invalid_number, object_pairs_hook=unique_object)
    if not isinstance(doc, dict) or set(doc) != {"events"}:
        raise ValueError("Expected an object containing only events")
    rows = doc["events"]
    if not isinstance(rows, list) or len(rows) != len(IDS):
        raise ValueError("Expected 63 events")
    events = {}
    for i, row in enumerate(rows, 1):
        if not isinstance(row, dict) or set(row) != {"event_id", "start_sec", "pitches"}:
            raise ValueError(f"Invalid fields at row {i}")
        key = row["event_id"]
        if not isinstance(key, str) or key not in IDS or key in events:
            raise ValueError(f"Unknown or repeated ID at row {i}")
        time, pitches = row["start_sec"], row["pitches"]
        if time is not None and not (isinstance(time, Decimal) and
                                     0 <= time <= Decimal("124.97")):
            raise ValueError(f"Invalid onset at {key}")
        if not isinstance(pitches, list) or len(pitches) > 128:
            raise ValueError(f"Invalid pitches at {key}")
        if any(not isinstance(p, Decimal) or not 0 <= p <= 127 or
               p != p.to_integral_value() for p in pitches):
            raise ValueError(f"Expected MIDI integers at {key}")
        if len(set(pitches)) != len(pitches):
            raise ValueError(f"Repeated pitch at {key}")
        events[key] = time, frozenset(int(p) for p in pitches)
    return events


def load_reference(directory):
    freeze = json.loads((HERE / "GT_FREEZE.json").read_bytes())
    data = (directory / "events.json").read_bytes()
    if (freeze["task_id"] != TASK_ID or freeze["scoring_revision"] != REVISION or
            len(data) != freeze["bytes"] or hashlib.sha256(data).hexdigest() != freeze["sha256"]):
        raise ValueError("Reference integrity check failed")
    events = parse_events(data)
    sizes = [len(p) for t, p in events.values() if t is not None and p]
    if (len(sizes), sizes.count(1), sum(sizes)) != (63, 47, 93):
        raise ValueError("Reference event counts are inconsistent")
    return events


def read_delivery(root):
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Expected a regular submission directory")
    file = root / NAME
    if set(root.iterdir()) != {file} or file.is_symlink():
        raise ValueError(f"Deliver exactly one regular {NAME}")
    info = file.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > LIMIT:
        raise ValueError("Invalid file type, link count or size")
    return file.read_bytes()


def score(reference, prediction):
    hits = dict.fromkeys(METRICS, 0)
    for key, (start, expected) in reference.items():
        estimated, actual = prediction[key]
        # Compare decimal endpoints directly, including exactly ±50 ms.
        if estimated is not None and start - TOLERANCE <= estimated <= start + TOLERANCE:
            hits["onset"] += 1
        bucket = "single_pitch" if len(expected) == 1 else "multi_pitch"
        hits[bucket] += int(actual == expected)
    total = Fraction()
    components = {}
    for name, (weight, count) in METRICS.items():
        points = Fraction(weight * hits[name], count)
        components[name] = {"correct": hits[name], "total": count, "max_score": weight,
                            "score": float(points)}
        total += points
    return float(total), components


def evaluate(submission, reference_dir):
    checks = []
    result = {"task_id": TASK_ID, "scoring_revision": REVISION, "max_score": 100,
              "passed": None, "score": None, "raw_score": None, "observed_subtotal": 0,
              "compliance_multiplier": None, "components": {}, "pending": [],
              "hard_gates": {"status": "infrastructure_error", "checks": checks},
              "status": "infrastructure_error", "error": None}
    try:
        reference = load_reference(reference_dir)
    except (OSError, KeyError, TypeError, ValueError, RecursionError, InvalidOperation) as exc:
        result["error"] = {"stage": "reference", "message": str(exc)}
        return result

    gate = "delivery"
    try:
        raw = read_delivery(submission)
        checks.append({"id": gate, "status": "passed"})
        gate = "structure"
        prediction = parse_events(raw)
        checks.append({"id": gate, "status": "passed"})
    except (ValueError, RecursionError, InvalidOperation) as exc:
        checks.append({"id": gate, "status": "failed"})
        result["hard_gates"]["status"] = "failed"
        result.update(status="hard_gate_failed", score=0, compliance_multiplier=0,
                      error={"stage": gate, "message": str(exc)})
        return result
    except OSError as exc:
        result["error"] = {"stage": "read_submission", "message": str(exc)}
        return result

    points, components = score(reference, prediction)
    result["hard_gates"]["status"] = "passed"
    result.update(status="score_complete", score=points, raw_score=points,
                  observed_subtotal=points, compliance_multiplier=1, components=components)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--submission", required=True, type=Path)
    parser.add_argument("--reference-dir", type=Path, default=HERE / "ground_truth")
    parser.add_argument("--output", type=Path, default=Path("results/verifier/score.json"))
    args = parser.parse_args()
    report = args.output.resolve()
    if (args.output.is_symlink() or report.is_relative_to(args.submission.resolve()) or
            report.is_relative_to(args.reference_dir.resolve()) or report.exists()):
        parser.error("Use a new report path outside submission and reference directories")
    result = evaluate(args.submission, args.reference_dir)
    report.parent.mkdir(parents=True, exist_ok=True)
    with report.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(result, stream, indent=2, allow_nan=False)
        stream.write("\n")
    print(json.dumps({key: result[key] for key in ("task_id", "status", "score")}))
    return 2 if result["status"] == "infrastructure_error" else 0


if __name__ == "__main__":
    raise SystemExit(main())
