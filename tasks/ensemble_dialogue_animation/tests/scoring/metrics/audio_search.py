"""Frozen source search reused from character_rigging_and_animation audio_coverage.py.

Only candidate retrieval is reused; Sprite applies its own identity gates and score.
"""
import numpy as np
from scipy.signal import fftconvolve


def source_candidates(actual, source, rate, policy):
    """Stereo normalized search, followed by sample-resolution refinement.

    Only a single unit-speed mapping is allowed; never align windows separately.
    Keep separated alternative matches so repeated audio cannot silently identify
    an arbitrary source interval as the answer.
    """
    stride = policy['search_stride']
    a, b = actual[::stride], source[::stride]
    n = len(a)
    if len(b) < n or n < 100 or np.mean(a*a) < 1e-8:
        return [], False
    a = a-a.mean(axis=0)
    dots = sum(fftconvolve(b[:, i], a[::-1, i], mode='valid') for i in range(2))
    cumulative = np.vstack([np.zeros(2), np.cumsum(b, axis=0)])
    squares = np.r_[0., np.cumsum(np.sum(b*b, axis=1))]
    sums = cumulative[n:]-cumulative[:-n]
    energy = squares[n:]-squares[:-n]-np.sum(sums*sums, axis=1)/n
    correlations = dots/np.sqrt(np.maximum(energy*np.sum(a*a), 1e-15))
    threshold = policy['candidate_correlation_floor']
    radius = max(1, round(policy['candidate_separation_seconds']*rate/stride))
    candidates = []
    for _ in range(policy['maximum_candidates']):
        index = int(np.argmax(correlations))
        coarse = float(correlations[index])
        if coarse < threshold:
            break
        center = index*stride
        lo, hi = max(0, center-stride), min(len(source)-len(actual), center+stride)
        if hi < lo:
            correlations[max(0,index-radius):index+radius+1] = -np.inf
            continue
        segment = source[lo:hi+len(actual)]
        fine_dots = sum(fftconvolve(segment[:, i], actual[::-1, i], mode='valid') for i in range(2))
        cumulative_energy = np.r_[0., np.cumsum(np.sum(segment*segment, axis=1))]
        fine_energy = cumulative_energy[len(actual):]-cumulative_energy[:-len(actual)]
        fine = fine_dots/np.sqrt(np.maximum(fine_energy*np.sum(actual*actual), 1e-15))
        start = lo+int(np.argmax(fine))
        candidates.append({'start_sample': start, 'coarse_correlation': coarse})
        correlations[max(0,index-radius):index+radius+1] = -np.inf
    return candidates, bool(np.max(correlations) >= threshold)


def all_phase_source_candidates(actual, source, rate, policy):
    """Search every decimation phase so sub-stride offsets cannot disappear.

    Keep the frozen Berry retrieval unchanged, then merge its refined locations.
    This also preserves alternative matches in different sampling phases.
    """
    candidates = []
    overflow = False
    for phase in range(policy['search_stride']):
        rows, phase_overflow = source_candidates(actual, source[phase:], rate, policy)
        overflow = overflow or phase_overflow
        for row in rows:
            candidates.append({**row, 'start_sample': row['start_sample'] + phase})
    separation = round(policy['candidate_separation_seconds'] * rate)
    merged = []
    for row in sorted(candidates, key=lambda row: row['coarse_correlation'], reverse=True):
        if not any(abs(row['start_sample'] - other['start_sample']) <= separation for other in merged):
            merged.append(row)
    maximum = policy['maximum_candidates']
    return merged[:maximum], overflow or len(merged) > maximum
