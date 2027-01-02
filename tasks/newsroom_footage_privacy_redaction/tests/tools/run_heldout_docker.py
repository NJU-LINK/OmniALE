#!/usr/bin/env python3
"""Development and blind replay of a self-contained redactor inside omniale:v1.0 (CPU, offline).

For each recording: copy the delivered /workspace/output/project to a fresh directory, start a new
container (--cpus=3, --memory=10g, /models read-only), run
    cd /workspace/output/project && python redact.py --video ... --policy ... --out-video ... --out-audit ...
with a hard kill at 1.5 x 900 s, and record wall time, exit code and container CPU-seconds.
v3.1: the container gets a raised CPU weight (--cpu-shares 8192) so that on a busy shared host the program
actually receives the 3 vCPUs the instruction promises (the --cpus=3 cap is unchanged).
Usage: run_heldout_docker.py <delivered_output_dir> <heldout_dir> <results_dir> [--models DIR] [--workers N]
"""
from concurrent.futures import ThreadPoolExecutor, as_completed
import argparse
import tempfile
import fcntl
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

from budget import replay_limit, reserve
from risk import HIDDEN
from submission import digest, invalid_files, project_files, stage_project

SCENES = ("dev_field", *HIDDEN)
BUDGET, HARD = 900, 1350


def _run_scene(sid, a, files):
    work = Path(tempfile.mkdtemp(prefix=f"_work_{sid}_", dir=a.results))
    try:
        with reserve("replay"):
            result = _execute(sid, a, files, work)
        # A container can leave directories the host cannot chmod. Persist
        # the execution before teardown, independently of the coordinator.
        completed = a.results / (sid + "_execution.json")
        tmp = completed.with_suffix(".tmp")
        tmp.write_text(json.dumps(result[1], indent=1))
        tmp.replace(completed)
        return result
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _execute(sid, a, files, work):
    staged = stage_project(a.output,work / "output",files)
    for d in (work, work / "output"):
        os.chmod(d, 0o777)
    subprocess.run(["chmod", "-R", "a+rwX", str(work / "output")], check=False)
    inputs, outputs = work / 'in', work / 'out'
    inputs.mkdir()
    inputs.chmod(0o755)
    outputs.mkdir()
    outputs.chmod(0o777)
    source = a.materials if sid == 'dev_field' else a.heldout
    for suffix in ('.mp4','_policy.json'):
        shutil.copy2(source / (sid + suffix), inputs / (sid + suffix))
        (inputs / (sid + suffix)).chmod(0o444)
    name = f"payload-{a.tag}-{sid.split('_')[1]}-{os.getpid()}"
    cmd = ["docker", "run", "--rm", "--name", name, "--init", "--network", "none", "--cpus=3", f"--cpu-shares={a.cpu_shares}", "--memory=10g", "--shm-size=2g",
           "--env", "HOME=/home/omniale", "--env", "PYTHONPYCACHEPREFIX=/tmp/replay-pycache",
           "--mount", f"type=bind,src={work / 'output'},dst=/workspace/output",
           "--mount", f"type=bind,src={inputs},dst=/eval/in,readonly",
           "--mount", f"type=bind,src={outputs},dst=/eval/out",
           "--mount", f"type=bind,src={a.models},dst=/models,readonly",
           "--workdir", "/workspace/output/project", a.image,
           "bash", "-c", f"cd /workspace/output/project && t0=$(date +%s.%N) && timeout -s KILL {HARD} python redact.py --video /eval/in/{sid}.mp4 --policy /eval/in/{sid}_policy.json "
                         f"--out-video /eval/out/{sid}_redacted.mp4 --out-audit /eval/out/{sid}_audit.json; rc=$?; t1=$(date +%s.%N); echo INNER_WALL_SEC $(python -c \"print(round($t1-$t0,2))\") >&2; echo CGROUP_CPU_USEC $(head -1 /sys/fs/cgroup/cpu.stat 2>/dev/null) >&2; exit $rc"]
    if label := os.getenv("FPR_RUN_LABEL"):
        cmd[2:2] = ["--label", label]
    t0 = time.time()
    p = subprocess.run(cmd, capture_output=True, text=True)
    dt = time.time() - t0
    for suffix in ('_redacted.mp4','_audit.json'):
        result = outputs / (sid+suffix)
        if result.is_file() and not result.is_symlink():
            destination = a.results / result.name
            draft = destination.with_suffix(destination.suffix + ".partial")
            shutil.copyfile(result, draft)
            draft.replace(destination)
        else:
            (a.results / result.name).unlink(missing_ok=True)
    (a.results / f"{sid}_stdout.log").write_text(p.stdout[-20000:])
    (a.results / f"{sid}_stderr.log").write_text(p.stderr[-20000:])
    inner = next((float(l.split()[-1]) for l in p.stderr.splitlines() if l.startswith("INNER_WALL_SEC ") and l.split()[-1].replace(".", "", 1).isdigit()), None)
    # budget is judged on the program's own wall time inside the container (docker create/teardown on a busy host can add minutes)
    entry = {"returncode": p.returncode, "elapsed_sec": round(dt, 2), "inner_wall_sec": inner,
                "within_budget": (inner if inner is not None else dt) <= BUDGET, "killed_hard": p.returncode in (137, -9),
                "out_exists": (a.results / f"{sid}_redacted.mp4").exists(), "cpu_shares": a.cpu_shares,
                "cpu_sec": next((round(int(l.split()[-1]) / 1e6, 1) for l in p.stderr.splitlines() if l.startswith("CGROUP_CPU_USEC") and l.split()[-1].isdigit()), None)}
    entry["project"] = staged
    entry["inputs"] = {p.name: digest(p) for p in inputs.iterdir()}
    entry["artifacts"] = {p.name: digest(p) for p in
                             (a.results / (sid + s) for s in ("_redacted.mp4", "_audit.json")) if p.is_file()}
    return sid, entry


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("output", type=Path)
    ap.add_argument("heldout", type=Path)
    ap.add_argument("results", type=Path)
    ap.add_argument("--models", type=Path, default=os.getenv("OMNIALE_MODELS_DIR", "/srv/omniale-host/models"))
    ap.add_argument("--materials", type=Path, default=Path(__file__).resolve().parents[2] / "environment/materials")
    ap.add_argument("--image", default="omniale:v1.0")
    ap.add_argument("--tag", default="eval")
    ap.add_argument("--scenes", nargs="+", choices=SCENES, default=SCENES)
    ap.add_argument("--cpu-shares", type=int, default=8192)
    ap.add_argument("--workers", type=int, default=os.getenv("FPR_WORKERS"), help="Concurrent containers (default auto, maximum 7)")
    ap.add_argument("--resume", action="store_true")
    a = ap.parse_args()
    if len(set(a.scenes)) != len(a.scenes):
        ap.error("A recording may only occur once per run")
    if a.workers is not None and not 1 <= a.workers <= 7:
        ap.error("Use between 1 and 7 workers")
    a.output, a.heldout, a.results, a.models = a.output.absolute(), a.heldout.resolve(), a.results.resolve(), a.models.resolve()
    a.results.mkdir(parents=True, exist_ok=True)
    lock = os.open(a.results, os.O_RDONLY)
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    if not a.resume and any(a.results.iterdir()):
        ap.error("Use an empty results directory for each blind replay")
    os.chmod(a.results, 0o700)
    log_path = a.results / "exec_log.json"
    log = json.loads(log_path.read_bytes()) if a.resume and log_path.exists() else {}
    if a.resume:
        for sid in a.scenes:
            saved = a.results / (sid + "_execution.json")
            if not saved.exists():
                continue
            entry = json.loads(saved.read_bytes())
            if entry["returncode"] in (125, 126, 127) and entry.get("inner_wall_sec") is None:
                continue
            if log.setdefault(sid, entry) != entry:
                ap.error(f"Conflicting execution records for {sid}")
    project = a.output / "project"
    if invalid_files(a.output) or not (project / "redact.py").is_file():
        if log:
            ap.error("Cannot resume after the project changed")
        (a.results / "exec_log.json").write_text("{}\n")
        return
    files = project_files(a.output)
    if not set(log) <= set(a.scenes):
        ap.error("Resume requires the original set of scenes")
    for sid, row in log.items():
        source = a.materials if sid == 'dev_field' else a.heldout
        inputs = [source / (sid + ext) for ext in (".mp4", "_policy.json")]
        results = [a.results / (sid + ext) for ext in ("_redacted.mp4", "_audit.json")]
        if row["project"] != files or row["inputs"] != {p.name: digest(p) for p in inputs}:
            ap.error(f"Changed project or inputs for {sid}")
        if any(p.is_symlink() for p in results) or row["artifacts"] != {
                p.name: digest(p) for p in results if p.is_file()}:
            ap.error(f"Changed replay artifacts for {sid}")
    if log and (not log_path.exists() or json.loads(log_path.read_bytes()) != log):
        tmp = log_path.with_suffix(".tmp")
        tmp.write_text(json.dumps({sid: log[sid] for sid in a.scenes if sid in log}, indent=1))
        tmp.replace(log_path)
    missing = [sid for sid in a.scenes if sid not in log]
    if not missing:
        print("All replays verified", flush=True)
        return
    workers = min(7, len(missing), a.workers or replay_limit())
    print("Replay worker ceiling", workers, flush=True)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        pending = [pool.submit(_run_scene, sid, a, files) for sid in missing]
        errors = []
        for future in as_completed(pending):
            try:
                sid, entry = future.result()
            except Exception as exc:
                errors.append(str(exc))
                continue
            if entry["inner_wall_sec"] is None and entry["returncode"] in (125, 126, 127):
                errors.append(f"{sid} container failed to launch")
                continue
            log[sid] = entry
            print(sid, entry["returncode"], entry["inner_wall_sec"], flush=True)
            # Publish only complete entries in the original scene order.
            temp = a.results / ".exec_log.tmp"
            temp.write_text(json.dumps({s: log[s] for s in a.scenes if s in log}, indent=1))
            temp.replace(log_path)
        if errors:
            raise RuntimeError(", ".join(errors))


if __name__ == "__main__":
    main()
