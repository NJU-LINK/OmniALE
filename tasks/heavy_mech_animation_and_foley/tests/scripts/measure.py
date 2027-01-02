import json
import sys
from pathlib import Path

import numpy as np
from contacts import summarize

T = Path(__file__).resolve().parents[1]
R, P, D, V = map(Path, sys.argv[-5:-1])
part = sys.argv[-1]


def read(p):
    return json.loads(p.read_text(encoding="utf-8"))


def mean(x):
    return float(np.mean(x))


def clip(x):
    return np.clip(x, 0, 1)


cams = read(T / "cameras.json")["cameras"]
if part == "physics":
    gt = read(T / "ground_truth/gt_anchors.json")["trajectory_210_frames"]
    a = read(R / "track.json")
    b = read(P / "track.json")

    def arr(rows, k):
        return np.array([r[k] for r in rows])

    def traj(k, g):
        e = np.linalg.norm(arr(b, k) - arr(gt, g), axis=1)
        rmse[k] = float(np.sqrt(mean(e**2)))
        return float(clip(1 - (rmse[k] - 0.01) / 0.09))

    rmse = {}
    physics = {"trajectory": 5 * (traj("hip", "hip_xyz") + traj("box", "crate_xyz"))}
    feet = []
    for k in ("left_foot", "right_foot"):
        x, y = arr(a, k), arr(b, k)
        idx = x[:, 2] < 0.001
        slide = np.linalg.norm(np.diff(y[:, :2], axis=0), axis=1) - np.linalg.norm(
            np.diff(x[:, :2], axis=0), axis=1
        )
        feet.extend(
            [
                mean(clip(1 - (abs(y[idx, 2]) - 0.005) / 0.045)),
                mean(clip(1 - (slide[idx[1:] & idx[:-1]] - 0.002) / 0.018)),
            ]
        )
    contacts = [*range(126), 162, 178, *range(190, 210)]
    feet.append(
        mean(
            clip(
                1
                - (abs(arr(b, "bottom")[contacts] - arr(gt, "crate_min_z")[contacts]) - 0.005)
                / 0.045
            )
        )
    )
    physics["support"] = 10 * mean(feet)

    physics["collision"], events = summarize(b)
    checks = {
        "trajectory_rmse_m": rmse,
        "support_points": [2 * v for v in feet],
        "penetration_frames": events,
    }


def mask(data, cam):
    M = np.array(cam["world_to_cam"])
    q = data["v"] @ M[:3, :3].T + M[:3, 3]
    z = -q[:, 2]
    p = q[:, :2] * [1, -1] * cam["K"][0][0] / np.maximum(0.001, z[:, None]) + [640, 360]
    t = data["t"]
    t = t[(z[t] > 0.001).all(1)]
    img = np.zeros((720, 1280), np.uint8)
    for poly in np.rint(p.clip(-30000, 30000)).astype("int32")[t]:
        cv2.fillConvexPoly(img, poly, 1)
    return img.astype(bool)


def video(path):
    cap = cv2.VideoCapture(str(path))
    assert cap.isOpened()
    for i in range(210):
        assert cap.grab()
        if i in frames:
            ok, v = cap.retrieve()
            assert ok and v.shape == (720, 1280, 3)
            yield v
    cap.release()


frames = read(T / "timeline.json")["eval_10_frames"]
if part == "physics":
    result = physics
    (D / "physics_checks.json").write_text(json.dumps(checks, allow_nan=False))
elif part in ("iou", "ssim"):
    import cv2
    from skimage.metrics import structural_similarity

    scores = []
    if part == "ssim":
        reference = video(T / "ground_truth/T1.mp4")
        submission = video(V)
    for f in frames:
        with np.load(R / f"{f}.npz") as m, np.load(P / f"{f}.npz") as n:
            if part == "iou":
                for c in cams.values():
                    u, v = mask(m, c), mask(n, c)
                    scores.append(float((u & v).sum() / max(1, (u | v).sum())))
            else:
                area = mask(m, cams["T1"]) | mask(n, cams["T1"])
                _, sim = structural_similarity(
                    next(reference),
                    next(submission),
                    channel_axis=2,
                    data_range=255,
                    gaussian_weights=True,
                    sigma=1.5,
                    use_sample_covariance=False,
                    full=True,
                )
                scores.append(mean(sim[area]))
    result = {"value": float(clip(mean(scores)))}
else:
    raise ValueError("Unknown measurement")
(D / f"{part}.json").write_text(json.dumps(result, allow_nan=False))
