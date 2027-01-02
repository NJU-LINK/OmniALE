"""World-space surface Chamfer following ALE human_mesh_animation_reproduction."""

import json
import math
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np


def sample(path, frame, count=100_000):
    with np.load(path) as data:
        triangles = data["v"][data["t"]]
    a, b, c = triangles.transpose(1, 0, 2)
    areas = np.linalg.norm(np.cross(b - a, c - a), axis=1) * 0.5
    keep = areas > 1e-12
    weights = areas[keep]
    if not len(weights) or not np.isfinite(weights.sum()):
        raise ValueError(f"Invalid surface at frame {frame}")
    rng = np.random.default_rng(20260407 + frame)
    ids = rng.choice(len(weights), count, p=weights / weights.sum())
    a, b, c = triangles[keep][ids].transpose(1, 0, 2)
    r = np.sqrt(rng.random((count, 1)))
    u = rng.random((count, 1))
    return a * (1 - r) + b * (r * (1 - u)) + c * (r * u)


def distance(item):
    from scipy.spatial import cKDTree

    ref, pred, frame = item
    x, y = [sample(folder / f"{frame}.npz", frame) for folder in (ref, pred)]
    d = (cKDTree(x).query(y)[0].mean() + cKDTree(y).query(x)[0].mean()) / 2
    return {"frame": frame, "distance_m": float(d)}


def evaluate(ref, pred, output):
    with np.load(ref / "0.npz") as data:
        scale = float(data["robot_diag"])
    if not 0 < scale < math.inf:
        raise ValueError("Invalid reference scale")
    with ProcessPoolExecutor(3) as pool:
        rows = list(pool.map(distance, ((ref, pred, i) for i in range(210))))
    mean = sum(x["distance_m"] / scale for x in rows) / len(rows)
    result = {
        "scale_m": scale,
        "mean_ncd": mean,
        "similarity": math.exp(-40 * mean),
        "frames": rows,
    }
    (output / "geometry.json").write_text(json.dumps(result, allow_nan=False))


if __name__ == "__main__":
    evaluate(*map(Path, sys.argv[1:]))
