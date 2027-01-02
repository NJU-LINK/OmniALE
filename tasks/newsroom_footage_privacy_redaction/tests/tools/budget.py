"""Share admission slots across Payload pipelines on a Linux Docker host."""
import fcntl
from contextlib import contextmanager
import os
from pathlib import Path
import tempfile
import time

GIB = 1 << 30


def capacity():
    cpu = len(os.sched_getaffinity(0))
    values = {}
    for line in Path("/proc/meminfo").read_text().splitlines():
        key, value = line.split(":", 1)
        if key in ("MemTotal", "MemAvailable"):
            values[key] = int(value.split()[0]) * 1024
    total, available = values["MemTotal"], values["MemAvailable"]
    root = Path("/sys/fs/cgroup")
    for line in Path("/proc/self/cgroup").read_text().splitlines():
        if not line.startswith("0::"):
            continue
        group = root / line[3:].lstrip("/")
        while group.is_relative_to(root):
            quota = group / "cpu.max"
            if quota.exists():
                limit, period = quota.read_text().split()
                if limit != "max":
                    cpu = min(cpu, max(1, int(limit) // int(period)))
            limit = group / "memory.max"
            if limit.exists() and (size := limit.read_text().strip()) != "max":
                total = min(total, int(size))
                available = min(available, int(size) - int((group / "memory.current").read_text()))
            group = group.parent
    return cpu, total // GIB, available // GIB


def idle_snapshot():
    values = list(map(int, Path("/proc/stat").read_text().splitlines()[0].split()[1:9]))
    return sum(values), values[3]


def replay_limit():
    cpus, memory, available = capacity()
    return max(1, min(7, cpus // 3, memory // 10, available // 10))


def active(folder):
    # Each claim is held until its Docker client exits. Reap stale claims after a crash.
    counts = {"replay": 0, "grade": 0, "cuda": 0}
    for path in folder.glob("*.slot"):
        with path.open() as claim:
            try:
                fcntl.flock(claim, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                counts[path.name.split("-")[0]] += 1
            else:
                path.unlink()
    return counts


@contextmanager
def reserve(kind, streaming=False):
    folder = Path(tempfile.gettempdir()) / f"payload-slots-{os.getuid()}"
    folder.mkdir(mode=0o700, exist_ok=True)
    # A streaming judge must leave room for at least one solver.
    need = 3 if kind == "replay" else 6
    ram = 10 if kind == "replay" else 16
    before = idle_snapshot()
    if kind == "replay":
        time.sleep(.15)
    with (folder / "admission").open("a") as gate:
        while True:
            fcntl.flock(gate, fcntl.LOCK_EX)
            current = active(folder)
            cpus, memory, free = capacity()
            grading = current["grade"] + current["cuda"]
            running = current["replay"]
            slots = 3 * running + 6 * grading
            allocated = 10 * running + 16 * grading
            extra = streaming and running == 0
            if cpus < need + 3 * extra or memory < ram + 10 * extra:
                raise RuntimeError("Host capacity is below the requested grading and replay limits")
            fits = (slots + need + 3 * extra <= cpus and allocated + ram + 10 * extra <= memory
                    and free >= ram + 10 * extra and (kind != "cuda" or not current["cuda"]))
            # When other tasks have saturated the host, keep one replay making progress.
            now = idle_snapshot()
            idle = os.cpu_count() * (now[1] - before[1]) / max(1, now[0] - before[0])
            if kind == "replay" and running and idle < 2.5:
                fits = False
            if fits:
                claim = tempfile.NamedTemporaryFile(dir=folder, prefix=kind + "-", suffix=".slot", delete=False)
                fcntl.flock(claim, fcntl.LOCK_EX)
                fcntl.flock(gate, fcntl.LOCK_UN)
                break
            fcntl.flock(gate, fcntl.LOCK_UN)
            before = now
            time.sleep(1)
        try:
            yield
        finally:
            fcntl.flock(gate, fcntl.LOCK_EX)
            Path(claim.name).unlink()
            claim.close()
