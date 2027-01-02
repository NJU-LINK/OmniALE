"""Exact-input caches and worker pools for a private Payload assessment."""
import numpy as np
from hashlib import sha256, file_digest
from importlib.metadata import version
from pathlib import Path
import os
import json
import time
from threading import Lock, RLock, local
from io import BytesIO
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import sqlite3


def json_scalar(value):
    if isinstance(value, np.generic):
        return value.item()
    raise TypeError(f"Unsupported checkpoint type: {type(value).__name__}")


class Transcripts:
    def __init__(self, models, paths, settings, source):
        destination = os.getenv('FPR_CACHE_DIR')
        self.con = sqlite3.connect(str(Path(destination)/'asr.sqlite3') if destination else ':memory:',
                                   timeout=30, isolation_level=None, check_same_thread=False)
        self.lock = Lock()
        if destination:
            self.con.execute("PRAGMA journal_mode=WAL")
            self.con.execute("PRAGMA synchronous=NORMAL")
        self.writer = ThreadPoolExecutor(max_workers=1, thread_name_prefix="evidence")
        self.pending = {}
        self.writes = None
        self.queue_lock = Lock()
        self.con.execute('CREATE TABLE IF NOT EXISTS measurements (key BLOB PRIMARY KEY, payload BLOB NOT NULL, digest BLOB NOT NULL)')
        self.misses = self.hits = 0
        self.persistent = bool(destination)
        self.keys = {}
        self.reuse = Counter()
        self.locks = [RLock() for _ in range(64)]
        root = sha256(Path(source).read_bytes())
        root.update(Path(__file__).read_bytes())
        root.update(repr((os.getenv("FPR_ENGINE_ID"), os.getenv("FPR_ASR_WORKERS"),
                          os.getenv("FPR_THREADS"), np.__version__)).encode())
        for package in ('faster-whisper', 'ctranslate2'):
            root.update(version(package).encode())
        # Across invocations the weight files behind a model name can change.
        root.update(repr((os.getenv("FPR_RUNTIME_SHA256"), os.uname().machine)).encode())
        self.context = root.copy()
        for name in models:
            key = root.copy()
            key.update(repr((name, settings[name])).encode())
            if destination and not os.getenv("FPR_RUNTIME_SHA256"):
                folder = Path(paths[name])
                for f in sorted(folder.iterdir()):
                    if f.is_file() and f.suffix in ('.bin', '.json', '.txt'):
                        key.update(f.name.encode())
                        with f.open('rb') as stream:
                            key.update(file_digest(stream,'sha256').digest())
            self.context.update(key.digest())

        for name, model in models.items():
            key = self.context.copy()
            key.update(name.encode())
            self.keys[id(model)] = key

    def get(self, model, samples):
        key = self.keys[id(model)].copy()
        key.update(repr((samples.shape, samples.dtype.str)).encode())
        key.update(samples.tobytes())
        digest = key.digest()
        text = self.read_scene(digest)
        with self.lock:
            if text is None:
                self.misses += 1
            else:
                self.hits += 1
        return digest, text

    def put(self, digest, text):
        self.store_scene(digest, text)

    def read_payload(self, key):
        with self.queue_lock:
            if key in self.pending:
                return self.pending[key]
        with self.lock:
            row = self.con.execute('SELECT payload, digest FROM measurements WHERE key=?', (key,)).fetchone()
        if row is None:
            return None
        payload, checksum = row
        if sha256(payload).digest() != checksum:
            raise ValueError("Corrupt private measurement cache")
        return payload

    def read_scene(self, key):
        data = self.read_payload(key)
        return None if data is None else json.loads(data)

    def store_scene(self, key, result):
        data = json.dumps(result, allow_nan=False, default=json_scalar, separators=(",", ":")).encode()
        self.store_payload(key, data)

    def store_payload(self, key, payload):
        with self.queue_lock:
            self.pending.setdefault(key, payload)
            if self.writes is None:
                self.writes = self.writer.submit(self._write)

    def _write(self):
        while True:
            with self.queue_lock:
                if not self.pending:
                    self.writes = None
                    return
                batch = list(self.pending.items())
            rows = [(k, data, sha256(data).digest()) for k, data in batch]
            with self.lock:
                with self.con:
                    self.con.execute("BEGIN IMMEDIATE")
                    self.con.executemany("INSERT OR IGNORE INTO measurements VALUES (?,?,?)", rows)
            with self.queue_lock:
                for key, _ in batch:
                    del self.pending[key]

    def flush(self):
        with self.queue_lock:
            writes = self.writes
        if writes is not None:
            writes.result()

    def close(self):
        self.flush()
        self.writer.shutdown()
        self.con.close()

    def compute(self, context, kind, arrays, calculate, binary=False):
        """Serialize concurrent misses for identical, fully specified inputs."""
        key = context.copy()
        key.update(kind.encode())
        for array in arrays:
            a = np.ascontiguousarray(array)
            key.update(repr((a.shape, a.dtype.str, a.nbytes)).encode())
            key.update(memoryview(a).cast("B"))
        digest = key.digest()
        with self.locks[digest[0] % len(self.locks)]:
            raw = self.read_payload(digest)
            if raw is not None:
                with self.lock:
                    self.reuse[kind.partition(":")[0]] += 1
                return np.load(BytesIO(raw), allow_pickle=False) if binary else json.loads(raw)
            value = calculate()
            if binary:
                buf = BytesIO()
                np.save(buf, value, allow_pickle=False)
                self.store_payload(digest, buf.getvalue())
            else:
                self.store_scene(digest, value)
            return value


class Checkpoint:
    """Persist private per-window observations under their complete scene key."""

    def __init__(self, cache, scene):
        self.cache = cache
        self.scene = scene
        self.fixed = None
        self.hits = 0
        self.lock = Lock()

    def audio(self, samples, audio, video):
        if self.fixed is None:
            return self
        context = sha256(self.fixed)
        context.update(json.dumps([audio.get("start_time"), video.get("start_time"),
                                   samples.shape, samples.dtype.str]).encode())
        context.update(samples.tobytes())
        return Checkpoint(self.cache, context.digest())

    def key(self, item):
        return sha256(self.scene + json.dumps(item).encode()).digest()

    def read(self, item):
        if self.scene is None:
            return None
        value = self.cache.read_scene(self.key(item))
        if value is not None:
            with self.lock:
                self.hits += 1
        return value

    def store(self, item, value):
        if self.scene is not None:
            self.cache.store_scene(self.key(item), value)

    def measure(self, item, function, row):
        value = self.read(item)
        if value is None:
            value = function(row)
            self.store(item, value)
        return value


class SharedInference(dict):
    """Keep a single model set for simultaneous scenes and subsequent jobs."""

    def __init__(self, models):
        super().__init__(models)
        workers = int(os.getenv("FPR_INFERENCE_WORKERS", "3"))
        self.pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="media")
        self.visual_pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="frames")
        self.depth = max(2, workers)
        self.separator_lock = Lock()
        self.readers = local()
        self.make_reader = self["ocr"]
        self["ocr"] = self.recognize
        self.timings = {}
        self.originals = {}
        self.releases = {}
        self.release_locks = [Lock() for _ in range(16)]
        self.context = self["cache"].context.copy()
        if self["cache"].persistent:
            from submission import digest
            tools = Path(__file__).resolve().parent
            for p in [tools.parent / "evaluator.py", *sorted(tools.glob("*.py"))]:
                self.context.update(p.name.encode())
                self.context.update(digest(p).encode())
            for var in ("FPR_ENGINE_ID", "FPR_FAST", "FPR_ASR_WORKERS", "FPR_DEVICE", "FPR_THREADS"):
                self.context.update(repr((var, os.getenv(var))).encode())
            from importlib.metadata import distributions
            versions = sorted((d.metadata["Name"] or "", d.version)
                              for d in distributions(path=["/gradeenv/pylib"]))
            self.context.update(repr(versions).encode())
            if self.get("device") == "cuda":
                import torch
                self.context.update(repr((torch.cuda.get_device_name(), torch.version.cuda)).encode())
            folders = [tools.parent / "ground_truth"]
            # The host binds the full read-only model and dependency inventories to the cache.
            if not os.getenv("FPR_RUNTIME_SHA256"):
                folders.extend([Path(os.environ["FPR_MODEL_DIR"]) / "sepformer-whamr",
                                Path(os.environ["TORCH_HOME"]), Path("/gradeenv/pylib/rapidocr_onnxruntime/models")])
            for folder in folders:
                for p in sorted(folder.rglob("*")):
                    if p.is_file():
                        self.context.update(str(p.relative_to(folder)).encode())
                        self.context.update(digest(p).encode())

        if self.get("resnet") is not None:
            self["resnet"].payload_embedding = self.embedding

    def embedding(self, pixels, compute):
        return self["cache"].compute(self.context, "face", [pixels], compute, binary=True)

    def separate(self, samples):
        def calculate():
            import torch
            with self.separator_lock, torch.no_grad():
                tensor = torch.from_numpy(samples).unsqueeze(0).to(self["device"])
                return self["sep"].separate_batch(tensor).squeeze(0).cpu().numpy()
        return self["cache"].compute(self.context, "separator", [samples], calculate, binary=True)

    def recognize(self, image, **kwargs):
        kind = "ocr:" + json.dumps(kwargs, sort_keys=True)
        def read():
            raw, _ = self.read_text(image, **kwargs)
            return [r[0] for r in raw or []]
        words = self["cache"].compute(self.context, kind, [image], read)
        return [(text,) for text in words], None

    def read_text(self, *args, **kwargs):
        # The OCR pipeline mutates its per-image state. Share only within a frame worker.
        if not hasattr(self.readers, "ocr"):
            self.readers.ocr = self.make_reader()
        return self.readers.ocr(*args, **kwargs)

    def original(self, path, decode):
        # The seven input recordings are immutable for the lifetime of this batch.
        with self.release_locks[hash(path) % len(self.release_locks)]:
            if path not in self.originals:
                from submission import digest
                kind = "original:" + digest(path)
                self.originals[path] = self["cache"].compute(
                    self.context, kind, [], lambda: decode(path), binary=True)
            return self.originals[path]

    def release(self, path, duration, inspect):
        # Reproduction and scoring use the same submitted development file.
        key = path, duration
        with self.release_locks[hash(key) % len(self.release_locks)]:
            if key not in self.releases:
                self.releases[key] = inspect(path, duration)
            return self.releases[key]

    def measure(self, sid, inputs, output, events, media):
        from submission import digest
        start = time.monotonic()
        src = inputs / (sid + ".mp4")
        result = output / (sid + "_redacted.mp4")
        gt = media.GT_DIR / (sid + "_gt.json")
        cache = self["cache"]
        evidence = None
        key = None
        if cache.persistent and result.is_file():
            key = self.context.copy()
            key.update(sid.encode())
            for p in (src, inputs / (sid + "_policy.json")):
                key.update(digest(p).encode())
            fixed = key.digest()
            key.update(digest(result).encode())
            media_key = key.digest()
            key.update(json.dumps([sid, events], sort_keys=True, allow_nan=False).encode())
            key = key.digest()
            evidence = cache.read_scene(key)
        hit = evidence is not None
        checkpoint = Checkpoint(cache, media_key if key is not None else None)
        checkpoint.fixed = fixed if key is not None else None
        if not hit:
            evidence = media.evaluate_video(sid, src, result, events, gt, self, checkpoint)
            if key is not None and evidence.get("valid"):
                cache.store_scene(key, evidence)
        cache.flush()
        self.timings[sid] = dict(seconds=round(time.monotonic() - start, 3), reused=hit, reused_parts=checkpoint.hits)
        print(sid, self.timings[sid], flush=True)
        return evidence
