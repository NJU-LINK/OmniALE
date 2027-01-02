"""Credit verified continuous source overlap, separately from synchronization."""
import numpy as np
from scipy.signal import fftconvolve


def common_gain(actual, expected, windows, limits, tolerance, *, aac=False):
    """Estimate level separately from the waveform correlation required for identity."""
    def estimate(signal, reference):
        energy = float(np.sum(reference ** 2))
        if not energy:
            return None
        if aac:
            # Lossy coding lowers correlation even when the sound level is unchanged.
            return float(np.sqrt(np.sum(signal ** 2) / energy))
        return float(np.sum(signal * reference)) / energy

    gain = estimate(actual, expected)
    values = []
    for start, stop in [(0, len(expected)), *windows]:
        for channel in range(expected.shape[1]):
            ref = expected[start:stop, channel]
            if not len(ref) or np.mean(ref ** 2) < 1e-8:
                continue
            values.append(estimate(actual[start:stop, channel], ref))
    worst = max(abs(local / gain - 1) for local in values) if gain and values else None
    margin = 0.01 if aac else 0.
    return {'gain': gain, 'max_relative_deviation': worst, 'local_measurements': len(values),
            'passed': bool(gain is not None and limits[0] * (1 - margin) <= gain <= limits[1] * (1 + margin)
                           and worst is not None and worst <= tolerance)}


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


def source_coverage(actual, source, rate, spec, compare, *, aac=False):
    """Verify candidate fidelity, then measure intersection with the target."""
    policy = spec['coverage_score']
    candidates, overflow = source_candidates(actual, source, rate, policy)
    count = len(actual)
    target_start = round(spec['source_start_seconds']*rate)
    rows = []
    for candidate in candidates:
        start = candidate['start_sample']
        expected = source[start:start+count]
        whole = compare(actual, expected)
        channel_r = [compare(actual[:, i:i+1], expected[:, i:i+1])['correlation'] for i in range(2)]
        windows = []
        block = round(policy['verification_window_seconds']*rate)
        for offset in range(0, count, block):
            end = min(count, offset+block)
            item = compare(actual[offset:end], expected[offset:end])
            item.update(start_seconds=offset/rate, end_seconds=end/rate)
            windows.append(item)
        worst = min(whole['correlation'], *channel_r, *(w['correlation'] for w in windows))
        quality = float(np.clip((worst-spec['correlation_zero']) /
                               (spec['correlation_full']-spec['correlation_zero']), 0, 1))
        gain_fit = common_gain(actual, expected, [(i, min(count, i + block)) for i in range(0, count, block)],
                               spec['gain_range'], spec.get('gain_relative_tolerance', 0.05), aac=aac)
        gain_ok = gain_fit['passed']
        if not gain_ok:
            quality = 0.
        overlap = max(0, min(start+count, target_start+count)-max(start,target_start))
        # Equal-length contiguous intervals: intersection/target duration is
        # also precision and recall. No reward from extra unrelated duration.
        row = {**candidate, 'source_start_seconds': start/rate,
               'source_end_seconds': (start+count)/rate, 'whole': whole,
               'channel_correlations': channel_r, 'windows': windows,
               'worst_correlation': worst, 'gain_ok': gain_ok, 'gain_fit': gain_fit, 'fidelity_fraction': quality,
               'overlap_seconds': overlap/rate, 'overlap_fraction': overlap/count,
               'fraction': quality*overlap/count}
        rows.append(row)
    verified = [row for row in rows if row['fidelity_fraction'] > 0]
    ambiguous = overflow or len(verified) > 1
    selected = verified[0] if len(verified) == 1 and not overflow else None
    return {'status': 'ambiguous' if ambiguous else 'verified' if selected else 'no_verified_match',
            'score_complete': not ambiguous,
            'fraction': None if ambiguous else selected['fraction'] if selected else 0.,
            'selected': selected, 'candidates': rows, 'candidate_limit_reached': overflow,
            'used_for_score': True, 'mapping': 'one_contiguous_unit_speed_stereo_interval',
            'submission_modified': False}
