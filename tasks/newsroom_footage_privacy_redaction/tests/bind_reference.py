"""Bind the reference only after the built-in evaluator has actually scored it."""
import argparse
import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from statistics import fmean
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def reference_report(receipt, receipt_hash, run_date):
    calibration = ROOT / "tests/calibration_samples/results.json"
    evidence = json.loads(calibration.read_bytes())
    return {
        "task_id": receipt["task_id"],
        "date": run_date,
        "scope": "Development delivery, isolated reproduction and six offline replays.",
        "environment": {"image": "omniale:v1.0", "replay_cpus": 3, "replay_memory_gib": 10},
        "status": receipt["status"],
        "score": receipt["score"],
        "evaluation_summary": {"hard_gates": receipt["hard_gates"], "metrics": receipt["metrics"]},
        "receipt_sha256": {"eval_result.json": receipt_hash},
        "calibration": {
            "path": str(calibration.relative_to(ROOT)),
            "status": evidence["status"],
            "sha256": digest(calibration),
        },
        "reference_sha256": receipt["submission_sha256"],
        "materials_sha256": digest(ROOT / "materials.json"),
        "scoring_sha256": receipt["inputs_sha256"],
        "aggregation": receipt["aggregation"],
        "replay_seconds": sum(row["elapsed_sec"] for row in receipt["replay"].values()),
        "development_seconds": receipt["development_execution"]["elapsed_sec"],
        "grading_seconds": receipt["elapsed_seconds"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path)
    parser.add_argument("--materials-dir", type=Path,
                        default=os.getenv("FPR_PUBLIC_DIR", ROOT / "environment/materials"))
    parser.add_argument("--data-dir", type=Path, default=os.getenv("FPR_DATA_DIR", ROOT / "tests"))
    args = parser.parse_args()
    raw = args.results / "eval_result.json"
    receipt = json.loads(raw.read_text())
    log = json.loads((args.results / "replay/exec_log.json").read_text())
    if receipt["status"] != "scored" or not all(receipt["hard_gates"].values()):
        raise ValueError("A complete scored reference is required")
    if receipt["development_execution"] != log.pop("dev_field") or receipt["replay"] != log or len(log) != 6:
        raise ValueError("Receipt belongs to a different replay")
    scenes = receipt["scenes"]
    if any(not scenes[s].get("valid") or scenes[s].get("audit_validation_error") for s in log):
        raise ValueError("Incomplete reference delivery")
    values = sorted(scenes[s]["total"] for s in log)
    if abs(.6*fmean(values)+.4*fmean(values[:2])-receipt["score"]) > .0001:
        raise ValueError("Aggregation mismatch")
    solution = ROOT / "solution"
    project = solution / "reference"
    if not receipt.get("submission_sha256") or not receipt.get("inputs_sha256"):
        raise ValueError("Missing reference or scoring input fingerprints")
    actual = {str(p.relative_to(project)) for p in project.rglob("*") if p.is_file()}
    if set(receipt["submission_sha256"]) != actual:
        raise ValueError("Reference inventory differs from the submission")
    for key, base in (("submission_sha256", project), ("inputs_sha256", ROOT)):
        for name, value in receipt[key].items():
            path = base / name
            if key == "inputs_sha256":
                if name.startswith("environment/materials/"):
                    path = args.materials_dir / name.removeprefix("environment/materials/")
                elif name.startswith(("tests/heldout/", "tests/ground_truth/")):
                    path = args.data_dir / name.removeprefix("tests/")
            if digest(path) != value:
                raise ValueError(f"Stale file {name}")
    files = {key.removeprefix("project/"):value for key,value in receipt["submission_sha256"].items()
             if key.startswith("project/")}
    for entry in [*log.values(),receipt["development_execution"]]:
        if entry.get("project") != files:
            raise ValueError("Replay project fingerprint mismatch")
        for name, value in entry["artifacts"].items():
            if digest(args.results / "replay" / name) != value:
                raise ValueError(f"Wrong replay file {name}")
    run_date = datetime.fromtimestamp(raw.stat().st_mtime, timezone.utc).date().isoformat()
    report = reference_report(receipt, digest(raw), run_date)
    with TemporaryDirectory(dir=solution) as tmp:
        for name, data in (("eval_result.json", raw.read_bytes()),
                           ("self_check_report.json", (json.dumps(report,indent=2)+"\n").encode())):
            path = Path(tmp) / name
            path.write_bytes(data)
            os.replace(path, solution / name)


if __name__ == "__main__":
    main()
