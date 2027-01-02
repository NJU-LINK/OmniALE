#!/usr/bin/env python3
"""Evaluate the collected players.json and forensics.json and write a verifier receipt."""
import argparse
import json
from pathlib import Path
import tomllib

CASE = Path(__file__).resolve().parents[1]
REFERENCE = CASE / "tests/ground_truth/reference.json"


def read_submission(path, root_type):
    from verifier import read_json

    if not path.is_file():
        return None, f"Missing {path.name}."
    try:
        value = read_json(path, submission=True)
    except (OSError, ValueError) as exc:
        return None, f"Cannot read {path.name} as UTF-8 JSON: {exc}"
    if not isinstance(value, root_type):
        root = "an object" if root_type is dict else "an array"
        return None, f"The root of {path.name} must be {root}."
    return value, None


def evaluate(submission_dir, reference):
    from verifier import score

    policy = tomllib.loads((CASE / "task.toml").read_text(encoding="utf-8"))
    players, players_error = read_submission(submission_dir / "players.json", dict)
    events, events_error = read_submission(submission_dir / "forensics.json", list)
    gates = {"players_submission": players_error is None,
             "forensics_submission": events_error is None}
    eligible = all(gates.values())
    details = score(reference, players if eligible else {}, events if eligible else [])
    tp, fp, fn = (details[key] for key in ("tp", "fp", "fn"))
    credited = details["credited_events"]
    predictions = details["predictions"]
    return {
        "task_id": policy["task_id"],
        "status": "scored" if eligible else "hard_gate_failed",
        "score": details["score"],
        "hard_gates": gates,
        "metrics": {"anomaly_table_score": details["anomaly_table_score"],
                    "players_correct": details["players_correct"], "players_expected": details["players_expected"],
                    "players_complete": details["players_complete"], "anomaly_fraction": details["anomaly_fraction"],
                    "matched_events": tp, "extra_rows": fp, "missed_events": fn,
                    "credited_events": credited,
                    "precision": credited / predictions if predictions else 0.0,
                    "recall": credited / details["references"], "interval_iou_sum": details["iou_sum"]},
        "error": players_error or events_error,
        "details": details,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--submission", type=Path, required=True,
                        help="Collected output directory containing players.json and forensics.json.")
    parser.add_argument("--reference", type=Path, default=REFERENCE)
    parser.add_argument("--output", type=Path, default=Path("results/verifier/score.json"))
    args = parser.parse_args()
    try:
        from verifier import read_json

        result = evaluate(args.submission, read_json(args.reference))
    except Exception as exc:
        result = {"task_id": CASE.name, "status": "evaluation_error", "score": None,
                  "error": f"{type(exc).__name__}: {exc}"}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    return 2 if result["score"] is None else 0


if __name__ == "__main__":
    raise SystemExit(main())
