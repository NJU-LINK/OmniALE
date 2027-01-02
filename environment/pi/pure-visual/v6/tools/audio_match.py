"""Find a clip or estimate a signed time offset using normalized FFT correlation.
python /opt/omniale/tools/audio_match.py --reference source.wav --query clip.wav --top-k 5 --output matches.json
Use audio or video files. --start and --end restrict the reference in seconds.
By default the full query must fit. Equal lengths or --max-lag allow shifts in
either direction around --start, up to half the shorter recording.
The JSON lists peaks at least 50 ms apart, ranked by correlation (-1 to 1).
At the start of the overlap, offset_s = reference_time_s - query_time_s.
Silence gives []. Both inputs are mixed to mono at --rate (default 16000 Hz).
"""
import argparse
import json
import math
from pathlib import Path
import subprocess

import numpy as np
from scipy import signal

from _audio import decode


def moments(x, start, stop):
    """Sums and squared sums over each [start, stop) overlap."""
    def sums(values):
        cumulative = np.r_[0., np.cumsum(values, dtype=np.float64)]
        return cumulative[stop] - cumulative[start]
    return sums(x), sums(x * x)


def correlations(x, y, limit=None):
    """Center and normalize over exactly the samples shared at each lag."""
    x = np.asarray(x, dtype=np.float64)
    m = len(y)
    if limit is None:
        dots = signal.correlate(x, y, mode="valid", method="fft")
        sx, xx = moments(x, slice(None, -m), slice(m, None))
        sy, yy = y.sum(), np.dot(y, y)
        count = m
    else:
        lags = np.arange(-limit, limit + 1)
        dots = signal.correlate(x, y, mode="full", method="fft")[m - 1 - limit:m + limit]
        left, right = np.maximum(lags, 0), np.minimum(lags + m, len(x))
        sx, xx = moments(x, left, right)
        sy, yy = moments(y, left - lags, right - lags)
        count = right - left
    vx, vy = xx - sx**2 / count, yy - sy**2 / count
    valid = (vx > 1e-12 * count) & (vy > 1e-12 * count)
    scores = np.full_like(dots, -np.inf)
    denom = np.sqrt(np.maximum(vx * vy, 0))
    np.divide(dots - sx * sy / count, denom, out=scores, where=valid)
    return scores


def match(reference, query, rate, start=0, top_k=5, max_lag=None):
    """Match mono arrays sampled at rate Hz, with reference time starting at start seconds."""
    n, m = len(reference), len(query)
    if min(n, m) < 2 or rate <= 0 or top_k <= 0:
        raise ValueError("Need at least two samples per input, a positive rate and positive top-k")
    if max_lag is not None and (not math.isfinite(max_lag) or max_lag < 0):
        raise ValueError("Expected a nonnegative --max-lag in seconds")
    query = np.asarray(query, dtype=np.float64)
    if max_lag is not None or n == m:
        zero = min(n, m) // 2
        if max_lag is not None:
            zero = min(zero, int(max_lag * rate))
        scores = correlations(reference[:m + zero], query[:n + zero], zero)
    else:
        if n < m:
            raise ValueError("Query longer than search interval. Use a shorter clip or set --max-lag.")
        # Overlap adjacent FFT blocks by m - 1 samples so every start is scored once.
        zero = 0
        block = max(1_000_000, m)
        scores = np.empty(n - m + 1)
        for i in range(0, len(scores), block):
            scores[i:i + block] = correlations(reference[i:i + block + m - 1], query)

    # Include both search boundaries and keep peaks at least 50 ms apart.
    peaks = signal.find_peaks(np.r_[-np.inf, scores, -np.inf], distance=max(1, rate * .05))[0] - 1
    best = peaks[np.argsort(-scores[peaks], kind="stable")[:top_k]]
    return [dict(reference_time_s=start + max(0, i - zero) / rate,
                 query_time_s=max(0, zero - i) / rate,
                 offset_s=start + (i - zero) / rate, score=float(scores[i].clip(-1, 1)))
            for i in best.tolist()]


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--reference", required=True)
    p.add_argument("--query", required=True)
    p.add_argument("--start", type=float, default=0)
    p.add_argument("--end", type=float)
    p.add_argument("--rate", type=int, default=16000)
    p.add_argument("--max-lag", type=float)
    p.add_argument("--top-k", type=int, default=5)
    p.add_argument("--output", required=True, type=Path)
    args = p.parse_args()
    try:
        ref, rate = decode(args.reference, args.start, args.end, rate=args.rate)
        query, _ = decode(args.query, rate=rate)
        rows = match(ref, query, rate, args.start, args.top_k, args.max_lag)
        args.output.write_text(json.dumps(rows, indent=2, allow_nan=False) + "\n")
        print(args.output, len(rows), "candidates", json.dumps(rows[0]) if rows else "")
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        p.error(str(error))
