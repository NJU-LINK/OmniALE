#!/usr/bin/env python3
"""Blind replay of a self-contained redactor inside omniale:v1.0 (CPU, offline).

For each held-out recording: copy the delivered /workspace/output to a fresh directory, start a new
container (--cpus=3, --memory=10g, /models read-only), run
    cd /workspace/output/project && python redact.py --video ... --policy ... --out-video ... --out-audit ...
with a hard kill at 1.5 x 900 s, and record wall time, exit code and container CPU-seconds.
v3.1: the container gets a raised CPU weight (--cpu-shares 8192) so that on a busy shared host the program
actually receives the 3 vCPUs the instruction promises (the --cpus=3 cap is unchanged).
v3.3-fast: supports concurrent scene replay via --workers (or FPR_WORKERS), preserving strict per-container
--cpus=3 / --memory=10g isolation and exact scoring parity.
Usage: run_heldout_docker.py <delivered_output_dir> <heldout_dir> <results_dir> [--models DIR] [--workers N]
"""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

from risk import HIDDEN as SCENES

BUDGET, HARD = 900, 1350


def _default_workers(n_scenes: int) -> int:
    env_w = os.environ.get("FPR_WORKERS")
    if env_w and env_w.isdigit():
        return max(1, min(n_scenes, int(env_w)))
    cpus = os.cpu_count() or 4
    by_cpu = max(1, cpus // 4)
    by_mem = by_cpu
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("MemAvailable:"):
                avail_gb = int(line.split()[1]) / (1024 * 1024)
                by_mem = max(1, int(avail_gb // 12))
                break
    except OSError:
        pass
    # Safe auto default: up to 3 concurrent containers (~9 vCPU / 30 GB RAM); pass --workers 6 on dedicated hosts.
    return max(1, min(n_scenes, 3, by_cpu, by_mem))


def _run_scene(sid: str, a: argparse.Namespace) -> tuple[str, dict]:
    work = a.results / f"_work_{sid}"
    if work.exists():
        shutil.rmtree(work)
    shutil.copytree(a.output, work / "output", symlinks=True)
    for d in (work, work / "output"):
        os.chmod(d, 0o777)
    subprocess.run(["chmod", "-R", "a+rwX", str(work / "output")], check=False)
    inputs, outputs = work / "in", work / "out"
    inputs.mkdir()
    outputs.mkdir()
    outputs.chmod(0o777)
    for suffix in (".mp4", "_policy.json"):
        shutil.copy2(a.heldout / (sid + suffix), inputs / (sid + suffix))
    name = f"omniale-fpr33-{a.tag}-{sid.split('_')[1]}-{os.getpid()}"
    cmd = [
        "docker", "run", "--rm", "--name", name, "--init", "--network", a.network,
        "--cpus=3", f"--cpu-shares={a.cpu_shares}", "--memory=10g", "--shm-size=2g",
        "--env", "HOME=/home/omniale",
        "--mount", f"type=bind,src={work / 'output'},dst=/workspace/output",
        "--mount", f"type=bind,src={inputs},dst=/eval/in,readonly",
        "--mount", f"type=bind,src={outputs},dst=/eval/out",
        "--mount", f"type=bind,src={a.models},dst=/models,readonly",
        "--workdir", "/workspace/output/project", a.image,
        "bash", "-c",
        f"cd /workspace/output/project && t0=$(date +%s.%N) && timeout -s KILL {HARD} python redact.py "
        f"--video /eval/in/{sid}.mp4 --policy /eval/in/{sid}_policy.json "
        f"--out-video /eval/out/{sid}_redacted.mp4 --out-audit /eval/out/{sid}_audit.json; rc=$?; "
        f"t1=$(date +%s.%N); echo INNER_WALL_SEC $(python -c \"print(round($t1-$t0,2))\") >&2; "
        f"echo CGROUP_CPU_USEC $(head -1 /sys/fs/cgroup/cpu.stat 2>/dev/null) >&2; exit $rc",
    ]
    t0 = time.time()
    p = subprocess.run(cmd, capture_output=True, text=True)
    dt = time.time() - t0
    for suffix in ("_redacted.mp4", "_audit.json"):
        result = outputs / (sid + suffix)
        if result.is_file() and not result.is_symlink():
            shutil.copy2(result, a.results / result.name)
    (a.results / f"{sid}_stdout.log").write_text(p.stdout[-20000:])
    (a.results / f"{sid}_stderr.log").write_text(p.stderr[-20000:])
    inner = next(
        (float(l.split()[-1]) for l in p.stderr.splitlines()
         if l.startswith("INNER_WALL_SEC ") and l.split()[-1].replace(".", "", 1).isdigit()),
        None,
    )
    # budget is judged on the program's own wall time inside the container (docker create/teardown on a busy host can add minutes)
    entry = {
        "returncode": p.returncode,
        "elapsed_sec": round(dt, 2),
        "inner_wall_sec": inner,
        "within_budget": (inner if inner is not None else dt) <= BUDGET,
        "killed_hard": p.returncode in (137, -9),
        "out_exists": (a.results / f"{sid}_redacted.mp4").exists(),
        "cpu_shares": a.cpu_shares,
        "cpu_sec": next(
            (round(int(l.split()[-1]) / 1e6, 1) for l in p.stderr.splitlines()
             if l.startswith("CGROUP_CPU_USEC") and l.split()[-1].isdigit()),
            None,
        ),
    }
    shutil.rmtree(work, ignore_errors=True)
    return sid, entry


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("output", type=Path)
    ap.add_argument("heldout", type=Path)
    ap.add_argument("results", type=Path)
    ap.add_argument("--models", type=Path, default=Path(os.environ.get("OMNIALE_MODELS_DIR", "/srv/omniale-models")))
    ap.add_argument("--image", default="omniale:v1.0")
    ap.add_argument("--network", default="none", help="Docker network mode for blind replay (default: none)")
    ap.add_argument("--tag", default="eval")
    ap.add_argument("--scenes", nargs="*", default=SCENES)
    ap.add_argument("--cpu-shares", type=int, default=8192)
    ap.add_argument("--workers", type=int, default=None,
                    help="Number of concurrent scene containers (default: auto up to 3 based on CPU/RAM; max 6)")
    a = ap.parse_args()
    a.output, a.heldout, a.results, a.models = a.output.resolve(), a.heldout.resolve(), a.results.resolve(), a.models.resolve()
    a.results.mkdir(parents=True, exist_ok=True)
    os.chmod(a.results, 0o777)

    scenes = list(a.scenes)
    workers = max(1, min(len(scenes), a.workers if a.workers is not None else _default_workers(len(scenes))))
    print(f"Running {len(scenes)} held-out scenes with workers={workers} (each --cpus=3 --memory=10g)", flush=True)

    log = {}
    lock = threading.Lock()

    def _record(sid: str, entry: dict):
        with lock:
            log[sid] = entry
            ordered = {s: log[s] for s in scenes if s in log}
            print(sid, entry, flush=True)
            (a.results / "exec_log.json").write_text(json.dumps(ordered, indent=1))

    if workers == 1:
        for sid in scenes:
            _, entry = _run_scene(sid, a)
            _record(sid, entry)
    else:
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = [ex.submit(_run_scene, sid, a) for sid in scenes]
            for fut in as_completed(futs):
                sid, entry = fut.result()
                _record(sid, entry)

    ordered = {s: log[s] for s in scenes if s in log}
    (a.results / "exec_log.json").write_text(json.dumps(ordered, indent=1))


if __name__ == "__main__":
    main()
