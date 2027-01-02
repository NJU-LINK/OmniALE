#!/usr/bin/env python3
"""Score the development deliverables and the six replay outputs outside the solver."""
import argparse
import json
import os
from pathlib import Path
import sys
import time

CASE = Path(__file__).resolve().parents[2]
os.environ.setdefault('FPR_DATA_DIR', str(CASE / 'tests'))
os.environ.setdefault('FPR_PUBLIC_DIR', str(CASE / 'environment/materials'))
sys.path.insert(0, str(CASE / 'tests/tools'))

import grade_case_v3_2 as media
from grade33 import evaluate
from concurrent.futures import ThreadPoolExecutor
from risk import HIDDEN, aggregate
from jsonschema import Draft202012Validator
from audit import load, validate_audit
import replication
from submission import invalid_files
from receipt import format_receipt


def verified_replays(submission, replay, partial=False, verified=None):
    log = load(replay / "exec_log.json")
    if not set(log) <= {"dev_field", *HIDDEN}:
        raise RuntimeError("Unexpected scene")
    if not partial and set(log) != {"dev_field", *HIDDEN}:
        raise RuntimeError("Incomplete replay records")
    expected_project = replication.project_files(submission)
    for sid, row in log.items():
        if verified and verified.get(sid) == row:
            continue
        if row.get("project") != expected_project:
            raise RuntimeError(f"Replayed program differs from submitted project for {sid}")
        if row["returncode"] in (125, 126, 127) and row.get("inner_wall_sec") is None:
            raise RuntimeError("Container launch failure")
        folder = media.PUBLIC_DIR if sid == "dev_field" else media.HELDOUT_DIR
        expected = {sid + suf: replication.digest(folder / (sid + suf)) for suf in (".mp4", "_policy.json")}
        if row["inputs"] != expected:
            raise RuntimeError(f"Replay input mismatch for {sid}")
        outputs = [replay / (sid + suffix) for suffix in ("_redacted.mp4", "_audit.json")]
        if any(p.is_symlink() for p in outputs):
            raise RuntimeError(f"Linked replay artifact for {sid}")
        if row["artifacts"] != {p.name: replication.digest(p) for p in outputs if p.is_file()}:
            raise RuntimeError(f"Replay collection mismatch for {sid}")
    return log


def score_scene(sid, base, models, validator, execution):
    if execution["returncode"] or execution.get("killed_hard"):
        return dict(total=0, valid=False, error="redactor failed")
    events, error = validate_audit(sid, base, validator)
    result = evaluate(sid, base, models, events)
    if error:
        result["audit_validation_error"] = error
    return result


def verify_inputs():
    for sid in ("dev_field", *HIDDEN):
        inputs = media.PUBLIC_DIR if sid=="dev_field" else media.HELDOUT_DIR
        path = media.GT_DIR / (sid+"_gt.json")
        if not path.is_file():
            raise RuntimeError(f"Missing scoring evidence for {sid}")
        data = load(path)
        expected = {sid+suffix:replication.digest(inputs/(sid+suffix)) for suffix in (".mp4","_policy.json")}
        if data["inputs_sha256"] != expected or data["scene_id"] != sid:
            raise RuntimeError(f"Stale scoring evidence for {sid}")


def score(submission, replay, get_models=media.load_models):
    started = time.monotonic()
    project = submission / "project"
    invalid = invalid_files(submission)
    issues = [f"Invalid delivery file: {path}" for path in invalid] if invalid else media.static_audit(project)
    gates = {
        "regular_files": not invalid,
        "entry_point": not issues,
        "development_video": not invalid and (submission / "dev_field_redacted.mp4").is_file(),
        "development_audit": not invalid and (submission / "dev_field_audit.json").is_file(),
    }
    receipt = dict(task_id="newsroom_footage_privacy_redaction", status="hard_gate_failed",
                   score=0.0, hard_gates=gates, static_audit=issues, scenes={},
                   integrity_review=[] if invalid else media.network_review(project))
    if not all(gates.values()):
        return receipt

    validator = Draft202012Validator(load(media.PUBLIC_DIR / "audit_schema.json"))
    events, error = validate_audit("dev_field", submission, validator)
    if error:
        gates["development_audit"] = False
        receipt["audit_validation_error"] = error
        return receipt
    live = os.getenv("FPR_STREAM") == "1"
    log = {} if live else verified_replays(submission, replay)
    with ThreadPoolExecutor(max_workers=1) as init:
        loading = init.submit(get_models)
        verify_inputs()
        models = loading.result()
    workers = int(os.getenv("FPR_SCENE_WORKERS", "3"))
    models.releases.clear()
    scenes = receipt["scenes"]
    print("Start grading dev_field", flush=True)
    with ThreadPoolExecutor(max_workers=workers) as pool, ThreadPoolExecutor(max_workers=1) as checks:
        dev = pool.submit(evaluate, "dev_field", submission, models, events)
        pending = {}
        development = None
        try:
            while True:
                if live:
                    if (replay / ".failed").exists():
                        raise RuntimeError("Replay driver failed")
                    if not (replay / "exec_log.json").is_file():
                        time.sleep(.25)
                        continue
                    available = load(replay / "exec_log.json")
                    if available == log:
                        time.sleep(.25)
                        continue
                    current = verified_replays(submission, replay, partial=True, verified=log)
                    if any(current.get(k) != v for k, v in log.items()):
                        raise RuntimeError("Published replay record changed")
                    log = current
                for sid in HIDDEN:
                    if sid in log and sid not in pending:
                        print("Start grading", sid, "ready", len(log), flush=True)
                        pending[sid] = pool.submit(score_scene, sid, replay, models, validator, log[sid])
                if development is None and "dev_field" in log:
                    development = checks.submit(replication.compare, submission, replay, events,
                                                validator, log["dev_field"], models)
                if development is not None and len(pending) == len(HIDDEN):
                    break
            receipt["development_replay"] = development.result()
            gates["development_reproduced"] = receipt["development_replay"]["matches"]
            if not gates["development_reproduced"]:
                return receipt
            scenes["dev_field"] = dev.result()
            gates["development_video"] = scenes["dev_field"]["valid"]
            if not all(gates.values()):
                return receipt
            for sid in HIDDEN:
                scenes[sid] = pending[sid].result()
            if live and verified_replays(submission, replay) != log:
                raise RuntimeError("Final replay changed")
        finally:
            for task in pending.values():
                task.cancel()
    risk = aggregate(scenes)
    receipt["elapsed_seconds"] = round(time.monotonic() - started, 3)
    receipt["submission_sha256"] = {str(p.relative_to(submission)): replication.digest(p)
                                    for p in sorted(submission.rglob("*")) if p.is_file()}
    inputs = [CASE / name for name in ("task.toml", "instruction.md", "materials.json")]
    for folder in (CASE / "environment", CASE / "tests", CASE / "licenses"):
        inputs.extend(p for p in sorted(folder.rglob("*")) if p.is_file() and "__pycache__" not in p.parts)
    receipt["inputs_sha256"] = {str(p.relative_to(CASE)): replication.digest(p) for p in inputs}
    receipt.update(status="scored", score=risk["score"], aggregation=risk, replay={sid: log[sid] for sid in HIDDEN},
                   development_execution=log["dev_field"])
    return receipt


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--submission", type=Path)
    p.add_argument("--replay", type=Path)
    p.add_argument("--output", type=Path)
    p.add_argument("--job", nargs=3, action="append", type=Path, metavar=("SUBMISSION", "REPLAY", "OUTPUT"))
    a = p.parse_args()
    if a.job:
        if a.submission or a.replay or a.output:
            p.error("Use either --job or individual paths")
    elif a.submission and a.replay:
        a.job = [(a.submission, a.replay, a.output or Path("results/verifier/score.json"))]
    else:
        p.error("Provide a submission and replay directory")
    models = None
    def shared():
        nonlocal models
        if models is None:
            models = media.load_models()
        return models

    code = 0
    for submission, replay, output in a.job:
        if models:
            models.timings.clear()
            models["cache"].reuse.clear()
        cache = models["cache"] if models else None
        before = (cache.hits, cache.misses) if cache else (0, 0)
        try:
            receipt = score(submission, replay, shared)
        except Exception as error:
            receipt = dict(task_id="newsroom_footage_privacy_redaction", status="evaluation_error",
                           score=None, error=f"{type(error).__name__}: {error}")
            print(receipt["error"], file=sys.stderr)
        if models:
            cache = models["cache"]
            cache.flush()
            receipt["inference"] = dict(device=models["device"], asr=models["settings"], scenes=models.timings.copy(),
                                        cache_hits=cache.hits-before[0], cache_misses=cache.misses-before[1],
                                        exact_reuse=dict(cache.reuse))
        output.parent.mkdir(parents=True, exist_ok=True)
        tmp = output.with_name("." + output.name + ".tmp")
        tmp.write_text(json.dumps(format_receipt(receipt), ensure_ascii=False, separators=(",", ":"), default=str, allow_nan=False)+"\n")
        tmp.replace(output)
        print(json.dumps({"output": str(output), "status": receipt["status"], "total": receipt["score"]}), flush=True)
        if receipt["score"] is None:
            code = 2
    if models:
        models.pool.shutdown()
        models.visual_pool.shutdown()
        models["cache"].close()
    return code


if __name__ == "__main__":
    raise SystemExit(main())
