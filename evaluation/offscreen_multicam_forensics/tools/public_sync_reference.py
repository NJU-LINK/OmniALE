#!/usr/bin/env python3
"""Reference camera sync from PUBLIC materials only (coordinator solvability gate).

Visual anchors were read by a human from the public camera clips at 0.1 s resolution (public_anchors.json, no GT
used).  For every camera the script scans offset in [-10, 10] s (convention t_master = t_cam + offset) and scores
each candidate by how strongly ALL of that camera's anchors coincide with onsets in room_audio.wav:
    score(offset) = mean_k  max_{|tau| <= 0.25 s}  P_k(t_k + offset + tau)
where P_k is the onset prominence (dB above the +/-3 s median) of the mix envelope in the anchor's band.
Usage: public_sync_reference.py <materials_dir> <anchors.json> <out.json> [gt.json for the comparison only]
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.ndimage import median_filter
from scipy.signal import butter, sosfiltfilt

mat, anch_p, out_p = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
gt = json.loads(Path(sys.argv[4]).read_text(encoding="utf-8")) if len(sys.argv) > 4 else None
y, sr = sf.read(str(mat / "room_audio.wav"), dtype="float32"); y = y.astype(np.float64)
H = 0.005
BANDS = {"low": (40, 400), "broad": (100, 8000), "high": (2000, 10000)}
P = {}
for name, (lo, hi) in BANDS.items():
    z = sosfiltfilt(butter(4, [lo, hi], btype="band", fs=sr, output="sos"), y)
    h = int(H * sr); n = len(z) // h
    e = 10 * np.log10((z[: n * h].reshape(n, h) ** 2).mean(1) + 1e-12)
    P[name] = e - median_filter(e, size=int(6.0 / H) + 1, mode="nearest")
anchors = json.loads(anch_p.read_text(encoding="utf-8"))
res = {"method": __doc__.strip().splitlines()[0], "anchors": anchors, "cameras": {}}
for cam, lst in anchors["cameras"].items():
    offs = np.round(np.arange(-10.0, 10.0001, 0.01), 2)
    sc = []
    for off in offs:
        vals = []
        for a in lst:
            c = int(round((a["t_cam"] + off) / H)); w = int(0.25 / H)
            arr = P[a["band"]]
            vals.append(float(arr[max(0, c - w):c + w + 1].max()) if 0 <= c < len(arr) else -20.0)
        sc.append(np.mean(vals))
    sc = np.array(sc)
    best = int(np.argmax(sc))
    far = np.abs(offs - offs[best]) > 0.5
    runner = int(np.argmax(np.where(far, sc, -1e9)))
    r = {"offset": float(offs[best]), "score_db": round(float(sc[best]), 2),
         "runner_up_offset": float(offs[runner]), "runner_up_score_db": round(float(sc[runner]), 2),
         "margin_db": round(float(sc[best] - sc[runner]), 2)}
    if gt:
        r["gt"] = gt["camera_sync_offsets_s"][cam]; r["abs_err_s"] = round(abs(r["offset"] - r["gt"]), 3)
    res["cameras"][cam] = r
if gt:
    errs = [v["abs_err_s"] for v in res["cameras"].values()]
    res["all_within_0.5s"] = bool(max(errs) <= 0.5)
out_p.write_text(json.dumps(res, indent=1), encoding="utf-8")
print(json.dumps(res["cameras"], indent=1), res.get("all_within_0.5s"))
