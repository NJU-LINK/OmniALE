#!/usr/bin/env python3
"""Grade Payload on the host. Without --replay, run all seven isolated replays as they are scored."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from hashlib import sha256
import argparse
import json
from tempfile import NamedTemporaryFile
import os
from pathlib import Path
import shutil
import signal
from uuid import uuid4
import subprocess
import sys
import time

TESTS = Path(__file__).resolve().parent
CASE = TESTS.parent
sys.path.insert(0, str(TESTS / "tools"))
from submission import digest, invalid_files
from risk import HIDDEN, aggregate


def write(path, value):
    tmp = path.with_name("." + path.name + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    tmp.replace(path)


def inventory(root, *, package=False):
    return {str(p.relative_to(root)): digest(p) for p in sorted(root.rglob("*"))
            if p.is_file() and not p.is_symlink() and (not package or "__pycache__" not in p.parts)}


def runtime_inventory(root, cache):
    """Reuse digests only for unchanged files in the organizer's read-only runtime."""
    index = cache / ("runtime-" + fingerprint(str(root)) + ".json")
    previous = json.loads(index.read_bytes()) if index.is_file() else {}
    current = {}
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        name = str(p.relative_to(root))
        st = p.stat()
        stamp = [st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns]
        prior = previous.get(name)
        value = prior[1] if prior and prior[0] == stamp else digest(p)
        current[name] = [stamp, value]
    if previous != current:
        with NamedTemporaryFile(mode="w", dir=cache, delete=False) as draft:
            json.dump(current, draft)
        Path(draft.name).replace(index)
    return {k: v[1] for k, v in current.items()}


def package_inputs(a):
    hashes = {name: digest(CASE / name) for name in ("task.toml", "instruction.md", "materials.json")}
    for name in ("environment", "tests", "licenses"):
        hashes.update({name + "/" + k: v for k, v in inventory(CASE / name, package=True).items()})
    for prefix, folder, original in (("environment/materials", a.materials_dir, CASE / "environment/materials"),
                                     ("tests/heldout", a.data_dir / "heldout", TESTS / "heldout"),
                                     ("tests/ground_truth", a.data_dir / "ground_truth", TESTS / "ground_truth")):
        if folder.resolve() != original.resolve():
            hashes = {k: v for k, v in hashes.items() if not k.startswith(prefix + "/")}
            hashes.update({prefix + "/" + k: v for k, v in inventory(folder, package=True).items()})
    for line in (TESTS / "inputs.sha256").read_text().splitlines():
        expected, path = line.split("  ", 1)
        if hashes.get(path) != expected:
            raise ValueError(f"Missing or changed assessment input: {path}")
    return hashes


def fingerprint(data):
    return sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def device(request):
    if request == "cpu":
        return "cpu"
    if shutil.which("nvidia-smi"):
        runtimes = subprocess.check_output(["docker", "info", "--format", "{{json .Runtimes}}"], text=True)
        if "nvidia" in json.loads(runtimes):
            report = subprocess.run(["nvidia-smi", "--query-gpu=index,memory.free",
                                     "--format=csv,noheader,nounits"], capture_output=True, text=True)
            for line in report.stdout.splitlines():
                index, free = line.split(", ")
                if free.isdigit() and int(free) >= 12 * 1024:
                    return "device=" + index
    if request == "cuda":
        print("No available NVIDIA Docker device with 12 GiB. Using CPU.", file=sys.stderr)
    return "cpu"


def arguments():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("run", nargs="*", type=Path, help="Run directories with output/ and optional heldout_out/")
    p.add_argument("--submission", type=Path, help="Directory containing dev video, audit and project/")
    p.add_argument("--output", type=Path, help="Full JSON receipt (default results/verifier/score.json)")
    p.add_argument("--replay", type=Path, help="Grade an existing complete seven-scene replay")
    p.add_argument("--job", nargs=3, action="append", type=Path, metavar=("SUBMISSION", "REPLAY", "OUTPUT"))
    p.add_argument("--models", type=Path, default=os.getenv("OMNIALE_MODELS_DIR", "/srv/omniale-host/models"))
    p.add_argument("--gradeenv", type=Path, default=os.getenv("FPR_GRADE_ENV", "/srv/omniale-eval-cache/selective_av_privacy_redaction"))
    p.add_argument("--schema-deps", type=Path, default=os.getenv("FPR_SCHEMA_DEPS"),
                   help="Directory containing jsonschema, defaults to gradeenv/pylib")
    p.add_argument("--materials-dir", type=Path, default=os.getenv("FPR_PUBLIC_DIR", CASE / "environment/materials"))
    p.add_argument("--data-dir", type=Path, default=os.getenv("FPR_DATA_DIR", TESTS),
                   help="Private directory containing heldout/ and ground_truth/")
    p.add_argument("--image", default="omniale:v1.0")
    p.add_argument("--cache-dir", type=Path, default=os.getenv("FPR_CACHE_DIR"),
                   help="Private reusable cache, defaults to a sibling of the receipt")
    p.add_argument("--tag", help="Unique replay label, derived from result path by default")
    p.add_argument("--device", default=os.getenv("FPR_DEVICE", "cpu"), choices=("auto", "cpu", "cuda"))
    p.add_argument("--threads", type=int, choices=range(1, 7), default=os.getenv("FPR_THREADS", "6"))
    p.add_argument("--workers", "--replay-workers", type=int, choices=range(1, 8), default=os.getenv("FPR_WORKERS"),
                   help="Maximum simultaneous 3 CPU / 10 GiB replays (default auto)")
    p.add_argument("--scene-workers", type=int, choices=range(1, 8), default=os.getenv("FPR_SCENE_WORKERS", "3"))
    p.add_argument("--resume", action="store_true", help="Validate and continue this run")
    a = p.parse_args()
    global fcntl, reserve, capacity
    if os.name != 'posix':
        p.error('This evaluator requires a Linux host with file locking.')
    import fcntl
    from budget import reserve, capacity
    if a.job or a.run:
        if a.submission or a.replay or a.output or (a.job and a.run):
            p.error("Use run directories, --job triples, or --submission")
        if a.run:
            a.job = [(d / "output", d / "heldout_out", d / "eval_result.json") for d in a.run]
    elif a.submission:
        result = a.output or Path("results/verifier/score.json")
        a.job = [(a.submission, a.replay or result.parent / "replay", result)]
    else:
        p.error("Pass --submission, --job or run directories")
    a.schema_deps = a.schema_deps or a.gradeenv / "pylib"
    a.cache_dir = (a.cache_dir or a.job[0][2].absolute().parent / ".payload-cache").resolve()
    if len({o.resolve() for _, _, o in a.job}) != len(a.job):
        p.error("Use distinct receipt paths")
    a.jobs = []
    for sub, replay, output in a.job:
        if not sub.is_dir():
            p.error(f"Missing submission: {sub}")
        if sub.is_symlink() or replay.is_symlink() or output.is_symlink():
            p.error("Use regular input and output paths")
        sub = sub.resolve(strict=True)
        replay = replay.resolve()
        output = output.resolve()
        for dest in (output, replay, a.cache_dir):
            if any(dest.is_relative_to(base) for base in (sub, TESTS, CASE / "environment", CASE / "licenses")):
                p.error("Keep results and private cache outside the submission and scoring inputs")
        if sub.is_relative_to(replay) or output.is_relative_to(replay) or a.cache_dir.is_relative_to(replay):
            p.error("Use a separate replay directory")
        stream = a.submission is not None and a.replay is None
        if a.run:
            stream = (replay / "run_context.json").is_file() or not (replay / "exec_log.json").exists()
        a.jobs.append((sub, replay, output, stream))
    for sub, _, _, _ in a.jobs:
        if any(dest.is_relative_to(sub) for _, replay, output, _ in a.jobs for dest in (replay, output)):
            p.error("Keep each job's files outside the other submissions")
    return a


def check_receipt(output, inputs, delivery, log):
    receipt = json.loads(output.read_bytes())
    if receipt["status"] != "scored":
        return
    if receipt["inputs_sha256"] != inputs or receipt["submission_sha256"] != delivery:
        raise ValueError("Scored files differ from the original inputs or submission")
    if set(receipt["scenes"]) != {"dev_field", *HIDDEN} or not all(receipt["hard_gates"].values()):
        raise ValueError("Incomplete scoring receipt")
    if {"dev_field": receipt["development_execution"], **receipt["replay"]} != log:
        raise ValueError("Receipt differs from the verified execution log")
    summary = aggregate(receipt["scenes"])
    if receipt["aggregation"] != summary or receipt["score"] != summary["score"]:
        raise ValueError("Receipt differs from the frozen aggregation")
    compact = dict(status=receipt["status"], score=receipt["score"], aggregation=summary,
                   scenes={sid: row["total"] for sid, row in receipt["scenes"].items()},
                   hard_gates=receipt["hard_gates"], inputs_manifest=fingerprint(inputs),
                   receipt_sha256=digest(output))
    write(output.with_suffix(".total.json"), compact)


def replay_command(a, sub, replay, tag):
    cmd = [sys.executable, "-B", str(TESTS / "tools/run_heldout_docker.py"), str(sub),
           str(a.data_dir / "heldout"), str(replay), "--materials", str(a.materials_dir),
           "--models", str(a.models), "--tag", tag, "--image", a.image, "--resume"]
    if a.workers:
        cmd += ["--workers", str(a.workers)]
    return cmd


def launch(a, batch, streaming, judge):
    """Run one grader for the batch. Publish each replay independently of the others."""
    label = "omniale.payload=" + uuid4().hex
    judge[2:2] = ["--label", label]
    drivers = {}
    process = None
    code = 0
    try:
        for (sub, replay, _, stream), tag, _ in batch:
            if stream:
                cmd = replay_command(a, sub, replay, tag)
                drivers[replay] = subprocess.Popen(cmd, start_new_session=True,
                                                    env=dict(os.environ, FPR_RUN_LABEL=label))
        if streaming or not drivers:
            process = subprocess.Popen(judge, start_new_session=True)
        while drivers:
            for replay, driver in list(drivers.items()):
                rc = driver.poll()
                if rc is None:
                    continue
                del drivers[replay]
                code = code or rc
                log = replay / "exec_log.json"
                if rc or not log.is_file() or len(json.loads(log.read_bytes())) != 7:
                    (replay / ".failed").touch()
                else:
                    write(replay / "replay_context.json", dict(context=digest(replay / "run_context.json"),
                                                             exec_log_sha256=digest(log)))
            if drivers:
                if process and process.poll() is not None and process.returncode:
                    return process.returncode
                time.sleep(.2)
        if process:
            grade = process.wait()
        else:
            with reserve("grade" if a.gpu == "cpu" else "cuda"):
                process = subprocess.Popen(judge, start_new_session=True)
                grade = process.wait()
        return code or grade
    finally:
        # A killed Docker client may leave its container running. Target only this invocation.
        children = [*drivers.values()]
        if process is not None and process.poll() is None:
            children.append(process)
        if children:
            for child in children:
                if child.poll() is None:
                    try:
                        os.killpg(child.pid, signal.SIGTERM)
                    except ProcessLookupError:
                        pass
            containers = subprocess.check_output(["docker", "ps", "-aq", "--filter", "label=" + label], text=True)
            if containers.strip():
                subprocess.run(["docker", "rm", "-f", *containers.split()], check=False)
            for child in children:
                child.wait()


def run(a):
    overall = time.monotonic()
    a.cache_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=6) as pool:
        package = pool.submit(package_inputs, a)
        roots = (a.models, a.gradeenv, a.schema_deps)
        runtime = [pool.submit(runtime_inventory, d.resolve(strict=True), a.cache_dir) for d in roots]
        deliveries = [pool.submit(inventory, sub) for sub, _, _, _ in a.jobs]
        image = subprocess.check_output(["docker", "image", "inspect", "--format", "{{.Id}}", a.image],
                                        text=True).strip()
        a.gpu = device(a.device)
        inputs = package.result()
        runtime_hash = fingerprint([r.result() for r in runtime])
    print("Validated inputs and runtime in", round(time.monotonic() - overall, 3), "s", flush=True)
    a.image = image
    threads = max(1, a.threads // a.scene_workers)
    env = dict(HOME="/tmp", PYTHONPATH="/schema_deps:/gradeenv/pylib", TORCH_HOME="/gradeenv/models/tch",
               FPR_MODEL_DIR="/gradeenv/models", FPR_TURBO="/models/asr/whisper-large-v3-turbo",
               FPR_THREADS=str(threads), OMP_NUM_THREADS=str(threads), FPR_DEVICE="cpu" if a.gpu == "cpu" else "cuda",
               FPR_SCENE_WORKERS=str(a.scene_workers), FPR_ASR_WORKERS=str(min(a.scene_workers, 2)),
               FPR_INFERENCE_WORKERS=str(a.threads // threads), FPR_ENGINE_ID=image, FPR_CACHE_DIR="/cache",
               FPR_RUNTIME_SHA256=runtime_hash, OPENCV_FFMPEG_THREADS="1", MKL_NUM_THREADS=str(threads),
               OMP_WAIT_POLICY="PASSIVE", KMP_BLOCKTIME="0", OPENBLAS_NUM_THREADS="1", MKL_DYNAMIC="FALSE",
               HF_HUB_OFFLINE="1", PYTHONDONTWRITEBYTECODE="1")
    cpu, mem, _ = capacity()
    streaming = cpu >= 9 and mem >= 26
    mounts = [(CASE, "/package"), (a.models, "/models"), (a.gradeenv, "/gradeenv"),
              (a.schema_deps, "/schema_deps"), (a.materials_dir, "/package/environment/materials"),
              (a.data_dir / "heldout", "/package/tests/heldout"),
              (a.data_dir / "ground_truth", "/package/tests/ground_truth")]
    code = 0
    with ExitStack() as locks:
        jobs = []
        for i, job in enumerate(a.jobs):
            sub, replay, output, stream = job
            output.parent.mkdir(parents=True, exist_ok=True)
            lock = locks.enter_context(output.with_suffix(".lock").open("a"))
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            delivery = deliveries[i].result()
            tag = a.tag or "eval-" + fingerprint(str(replay))[:10]
            proof = replay / "replay_context.json"
            log = replay / "exec_log.json"
            context = replay / "run_context.json" if stream else output.with_suffix(".context.json")
            identity = dict(engine=env, inputs=fingerprint(inputs), tag=tag, submission=str(sub), replay=str(replay),
                            output=str(output), delivery=delivery, invalid=invalid_files(sub))
            if stream:
                replay.mkdir(mode=0o700, parents=True, exist_ok=True)
                guard = locks.enter_context(replay.with_suffix(".pipeline.lock").open("a"))
                fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
            else:
                identity["exec_log_sha256"] = digest(log)
            if a.resume and not context.exists() and output.exists():
                if json.loads(output.read_bytes()).get("status") == "evaluation_error":
                    output.rename(output.with_suffix(f".{time.time_ns()}.previous.json"))
            if a.resume and context.exists():
                if json.loads(context.read_bytes()) != identity:
                    raise ValueError("Changed submission, inputs, runtime or replay context")
                if stream and proof.exists() and json.loads(proof.read_bytes()) != dict(
                        context=digest(context), exec_log_sha256=digest(log)):
                    raise ValueError("Completed execution manifest mismatch")
                if output.exists():
                    receipt = json.loads(output.read_bytes())
                    compact = output.with_suffix(".total.json")
                    if receipt["status"] == "scored" and compact.is_file() and (not stream or proof.exists()):
                        if json.loads(compact.read_bytes())["receipt_sha256"] != digest(output):
                            raise ValueError("Receipt digest mismatch")
                        records = json.loads(log.read_bytes())
                        for sid, entry in records.items():
                            artifacts = [replay / (sid + ext) for ext in ("_redacted.mp4", "_audit.json")]
                            if any(p.is_symlink() for p in artifacts) or entry["artifacts"] != {
                                    p.name: digest(p) for p in artifacts if p.is_file()}:
                                raise ValueError("Changed replay artifact")
                        check_receipt(output, inputs, delivery, records)
                        print("Already scored", receipt["score"], flush=True)
                        continue
                    output.rename(output.with_suffix(f".{time.time_ns()}.previous.json"))
                if stream:
                    (replay / ".failed").unlink(missing_ok=True)
            else:
                if output.exists() or context.exists() or (stream and any(replay.iterdir())):
                    raise ValueError("Use an empty result directory or --resume")
                write(context, identity)
            jobs.append((job, tag, delivery))

        # New runs and completed replays have different readiness protocols.
        for fresh in (True, False):
            batch = [row for row in jobs if row[0][3] == fresh]
            if not batch:
                continue
            started = time.monotonic()
            live = fresh and streaming
            env["FPR_STREAM"] = "1" if live else "0"
            cmd = ["docker", "run", "--rm", "--network", "none", "--init", "--cpus=6", "--memory=16g",
                   "--shm-size=2g", "--user", f"{os.getuid()}:{os.getgid()}", "-v", f"{a.cache_dir}:/cache:rw"]
            if a.gpu != "cpu":
                cmd += ["--gpus", a.gpu]
            extras, args = [], []
            for j, ((sub, replay, output, stream), tag, delivery) in enumerate(batch):
                extras.extend([(sub, f"/submission{j}"), (replay, f"/replay{j}")])
                cmd.extend(["-v", f"{output.parent}:/results{j}:rw"])
                args.extend(["--job", f"/submission{j}", f"/replay{j}", f"/results{j}/{output.name}"])
            for src, dest in mounts + extras:
                cmd += ["-v", f"{src.resolve(strict=True)}:{dest}:ro"]
            for key, value in env.items():
                cmd += ["-e", f"{key}={value}"]
            cmd += ["--entrypoint", "/opt/omniale/venv-torch/bin/python", a.image, "/package/tests/tools/scoring.py"]
            with ExitStack() as slots:
                if live or not fresh:
                    slots.enter_context(reserve("grade" if a.gpu == "cpu" else "cuda", streaming=live))
                rc = launch(a, batch, live, cmd + args)
            for (sub, replay, output, stream), tag, delivery in batch:
                if output.exists():
                    log = replay / "exec_log.json"
                    try:
                        check_receipt(output, inputs, delivery, json.loads(log.read_bytes()) if log.exists() else {})
                    except (ValueError, KeyError, OSError):
                        output.rename(output.with_suffix(f".{time.time_ns()}.rejected.json"))
                        raise
                elif not rc:
                    raise RuntimeError("Missing assessment receipt")
            code = code or rc
            print("Wall seconds", round(time.monotonic() - started, 3), flush=True)
    print("End-to-end seconds", round(time.monotonic() - overall, 3), flush=True)
    return code


def interrupted(signum, frame):
    raise KeyboardInterrupt


def main():
    args = arguments()
    signal.signal(signal.SIGTERM, interrupted)
    try:
        return run(args)
    except KeyboardInterrupt:
        print("Interrupted. Repeat the same command with --resume.", file=sys.stderr)
        return 130
    except BlockingIOError:
        print("This result directory is already being evaluated", file=sys.stderr)
        return 2
    except (OSError, KeyError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        for _, _, output, _ in args.jobs:
            if not output.exists() and not output.is_relative_to(TESTS):
                output.parent.mkdir(parents=True, exist_ok=True)
                write(output, dict(task_id="newsroom_footage_privacy_redaction", status="evaluation_error",
                                   score=None, error=str(error)))
        print(error, file=sys.stderr)
        return 2


if __name__ == "__main__":
    if os.getenv("FPR_MODEL_DIR") and "--replay" in sys.argv and "--gradeenv" not in sys.argv and not os.getenv("FPR_GRADE_ENV") and "--resume" not in sys.argv:
        from scoring import main as score_existing
        raise SystemExit(score_existing())
    raise SystemExit(main())
else:
    # Existing calibration and annotation utilities import the scoring primitives here.
    from scoring import Draft202012Validator, load, media, score, validate_audit, verified_replays
