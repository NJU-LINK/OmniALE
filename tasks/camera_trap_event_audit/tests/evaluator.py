#!/usr/bin/env python3
"""Score the collected JSON files and write a verifier receipt."""
import argparse
import json
from pathlib import Path
import tomllib

from score import read_json, score

CASE = Path(__file__).resolve().parents[1]
TASK_METADATA = CASE / "task.toml"
MATERIALS = CASE / "environment/materials"
REFERENCE = CASE / "tests/ground_truth/reference.json"


def evaluate(submission, manifest, reference):
    policy = tomllib.loads(TASK_METADATA.read_text(encoding="utf-8"))
    gates = {}
    errors = {}
    records = []
    for name in ("event_audit", "query_results"):
        path = submission / f"{name}.json"
        gates[f"{name}_exists"] = path.is_file()
        rows = None
        if gates[f"{name}_exists"]:
            try:
                rows = read_json(path)
            except (OSError, ValueError) as error:
                errors[name] = str(error)
            else:
                if not isinstance(rows, list):
                    errors[name] = f"{path.name} must contain a JSON array."
        else:
            errors[name] = f"Missing {path.name}."
        gates[f"{name}_root"] = isinstance(rows, list)
        records.append(rows)

    gates_passed = all(gates.values())
    if not gates_passed:
        records = [[], []]
    details = score(*records, manifest, reference)
    metrics = {"correct_events": details["event_audit"]["correct"],
               "correct_queries": details["queries"]["correct"]}
    return {
        "task_id": policy["task_id"],
        "status": "scored" if gates_passed else "hard_gate_failed",
        "score": details["total"],
        "hard_gates": gates,
        "metrics": metrics,
        "errors": errors,
        "details": details,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--submission", required=True, type=Path, help="Collected output directory.")
    parser.add_argument("--materials-dir", type=Path, default=MATERIALS,
                        help="Verified issued materials directory containing manifest.json.")
    parser.add_argument("--manifest", type=Path,
                        help="Override the path to the issued manifest.json.")
    parser.add_argument("--output", type=Path, default=Path("results/verifier/score.json"))
    args = parser.parse_args()
    try:
        result = evaluate(args.submission, read_json(args.manifest or args.materials_dir / "manifest.json"), read_json(REFERENCE))
    except Exception as exc:
        result = {"task_id": CASE.name, "status": "evaluation_error", "score": None,
                  "error": f"{type(exc).__name__}: {exc}"}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    return 2 if result["score"] is None else 0


if __name__ == "__main__":
    raise SystemExit(main())
