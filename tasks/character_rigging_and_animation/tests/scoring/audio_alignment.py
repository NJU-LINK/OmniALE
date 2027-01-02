"""Separate source-content fidelity and explicit timing error; no score-erasing retiming."""
from pathlib import Path
import hashlib
import numpy as np
from scipy.io import wavfile
from scipy.signal import correlate, fftconvolve
from audio_coverage import common_gain, source_coverage


class AudioDecodeError(ValueError):
    """A WAV exists but contains no usable decoded samples."""


def read_audio(path):
    try:
        rate, pcm = wavfile.read(path)
    except (ValueError, EOFError) as exc:
        raise AudioDecodeError(str(exc)) from exc
    if pcm.ndim == 1:
        pcm = pcm[:, None]
    if rate <= 0 or pcm.size == 0 or not np.isfinite(pcm).all():
        raise AudioDecodeError('empty or invalid decoded PCM')
    if np.issubdtype(pcm.dtype, np.integer):
        limits = np.iinfo(pcm.dtype)
        if limits.min == 0:
            midpoint = (limits.max + 1) / 2
            return rate, (pcm.astype(np.float64) - midpoint) / midpoint
        return rate, pcm.astype(np.float64) / -limits.min
    return rate, pcm.astype(np.float64)


def signal_levels(path, policy):
    _, pcm = read_audio(path)
    peak = float(np.max(np.abs(pcm)))
    rms = float(np.sqrt(np.mean(pcm ** 2)))
    return {**policy, 'decoded': True, 'peak': peak, 'rms': rms,
            'passed': peak >= policy['minimum_peak'] and rms >= policy['minimum_rms']}


def similarity(actual, expected):
    """No shift, stretching, channel permutation or fitted time alignment."""
    if actual.shape != expected.shape or not len(expected):
        return {"correlation": 0.0, "gain": None, "reason": "length_or_channel_mismatch"}
    energy = float(np.sum(expected * expected))
    actual_energy = float(np.sum(actual * actual))
    if energy < len(expected) * expected.shape[1] * 1e-8:
        error = float(np.sqrt(np.mean((actual - expected) ** 2)))
        return {"correlation": 1.0 if error < 0.0002 else 0.0, "gain": None, "quiet_reference_rms_error": error}
    dot = float(np.sum(actual * expected))
    return {"correlation": float(np.clip(dot / max(1e-15, np.sqrt(energy * actual_energy)), -1, 1)), "gain": dot / energy}


def lag_diagnostic(actual, expected, rate, maximum=0.35):
    # A separate, bounded cross-correlation never changes the scoring samples.
    a = actual.mean(axis=1)[::12]
    b = expected.mean(axis=1)[::12]
    if not len(a) or np.std(a) < 1e-6 or np.std(b) < 1e-6:
        return None
    values = correlate(a, b, mode="full", method="fft")
    lags = np.arange(-len(b) + 1, len(a))
    allowed = abs(lags) <= maximum * rate / 12
    return float(lags[allowed][np.argmax(values[allowed])] * 12 / rate)


def retrieve_diagnostic(actual, full, rate):
    """Search the actual supplied recording, including amplitude normalization."""
    stride = 12
    a = actual.mean(axis=1)[::stride]
    b = full.mean(axis=1)[::stride]
    if len(a) > len(b) or len(a) < 100 or np.std(a) < 1e-6:
        return None
    a = a - a.mean()
    dots = fftconvolve(b, a[::-1], mode="valid")
    cumulative = np.r_[0.0, np.cumsum(b)]
    squares = np.r_[0.0, np.cumsum(b * b)]
    sums = cumulative[len(a):] - cumulative[:-len(a)]
    energy = squares[len(a):] - squares[:-len(a)] - sums * sums / len(a)
    values = dots / np.sqrt(np.maximum(energy * np.sum(a * a), 1e-15))
    best = int(np.argmax(values))
    return {"best_source_start_seconds": best * stride / rate, "best_correlation": float(values[best]), "used_for_score": False}


def timing_measurement(actual, expected, rate, spec, *, stream_offset=0.):
    """Bounded source-offset measurement, retaining missing edges as zeros.

    The submitted file is never changed. The measured lag is scored separately;
    aligning the measurement alone cannot grant a synchronized full score.
    Full-source coverage is a separate verified component; this timing term
    never uses source retrieval to erase synchronization error.
    """
    policy = spec.get('timing_score')
    if not policy:
        return actual, {'lag_seconds': 0., 'fraction': 1., 'passed': True,
                        'method': 'legacy_fixed_timeline', 'measurement_shift_applied': False}
    full, zero = policy['full_seconds'], policy['zero_seconds']
    if not 0 <= full < zero:
        raise ValueError('invalid timing score tolerances')
    maximum = round(max(0.35, zero) * rate)
    energy = float(np.sum(expected*expected))
    if energy < len(expected)*expected.shape[1]*1e-8:
        # Silence contains no timing evidence; content check still rejects added sound.
        return actual, {'lag_seconds': None, 'fraction': 1., 'passed': True,
                        'method': 'quiet_reference_no_timing_evidence', 'measurement_shift_applied': False}
    values = sum(correlate(actual[:,i], expected[:,i], mode='full', method='fft')
                 for i in range(expected.shape[1]))
    lags = np.arange(-len(expected)+1,len(actual))
    indexes = np.flatnonzero(abs(lags)<=maximum)
    best = indexes[int(np.argmax(values[indexes]))]
    lag = int(lags[best])
    aligned = np.zeros_like(expected)
    if lag >= 0: aligned[:len(expected)-lag] = actual[lag:]
    else: aligned[-lag:] = actual[:len(actual)+lag]
    effective_lag = lag/rate + stream_offset
    error = abs(effective_lag)
    fraction = float(np.clip((zero-error)/(zero-full),0,1))
    return aligned, {'lag_samples': lag, 'lag_seconds': effective_lag,
        'decoded_lag_seconds': lag/rate, 'stream_offset_seconds': stream_offset,
        'full_seconds': full, 'zero_seconds': zero, 'fraction': fraction,
        'passed': error<=full, 'method': 'bounded_stereo_cross_correlation_with_explicit_penalty',
        'measurement_shift_applied': bool(lag), 'missing_edges_zero_filled': True}


def inspect_audio(actual_path, expected_path, source_path, spec, *, retrieval=True, stream_offset=0., aac=False):
    rate, expected = read_audio(expected_path)
    actual_rate, actual = read_audio(actual_path)
    if rate != 48000 or actual_rate != rate:
        return {"passed": False, "fraction": 0.0, "reason": "expected_48kHz_measurement"}
    count = round(spec["duration_seconds"] * rate)
    assert len(expected) == count and expected.shape[1] == 2
    length_error = (len(actual) - count) / rate
    format_ok = actual.shape[1] == 2 and abs(length_error) <= spec["duration_tolerance_seconds"]
    # AAC may contain a small padded tail. Missing content is zero-filled and
    # never hidden by comparing only min(actual_length, expected_length).
    measured = np.zeros_like(expected)
    if actual.shape[1] == 2:
        measured[:min(count, len(actual))] = actual[:count]
    fixed_whole = similarity(measured, expected)
    matched, timing = timing_measurement(measured, expected, rate, spec, stream_offset=stream_offset)
    lag = timing.get('lag_samples', 0)
    overlap_start, overlap_end = max(0, -lag), count - max(0, lag)
    # The lag and source coverage are scored separately. Do not count the
    # synthetic edges introduced by alignment as a waveform mismatch.
    overlap = slice(overlap_start, overlap_end)
    whole = similarity(matched[overlap], expected[overlap])
    windows, regions = [], []
    for window in spec["windows"]:
        start = round(window["start_seconds"] * rate)
        stop = round(window["end_seconds"] * rate)
        regions.append((start, stop))
        content = slice(max(start, overlap_start), min(stop, overlap_end))
        item = similarity(matched[content], expected[content])
        item.update(id=window["id"], start_seconds=window["start_seconds"], end_seconds=window["end_seconds"], lag_diagnostic_seconds=lag_diagnostic(measured[start:stop], expected[start:stop], rate))
        windows.append(item)
    channel_correlations = [similarity(matched[overlap, i:i+1], expected[overlap, i:i+1])["correlation"]
                            for i in range(2)]
    worst = min(whole["correlation"], *channel_correlations, *(w["correlation"] for w in windows))
    block = round(0.5 * rate)
    regions.extend((start, min(start + block, count)) for start in range(0, count, block))
    gain_end = min(overlap_end, min(count, len(actual)) - lag)
    clipped_regions = [(max(start, overlap_start) - overlap_start, min(stop, gain_end) - overlap_start)
                       for start, stop in regions
                       if min(stop, gain_end) - max(start, overlap_start) >= rate // 4]
    gain_fit = common_gain(matched[overlap_start:gain_end], expected[overlap_start:gain_end],
                           clipped_regions, spec['gain_range'],
                           spec.get('gain_relative_tolerance', 0.05), aac=aac)
    gain_ok = gain_fit['passed']
    fraction = float(np.clip((worst - spec["correlation_zero"]) / (spec["correlation_full"] - spec["correlation_zero"]), 0, 1))
    passed = bool(format_ok and gain_ok and timing['passed'] and whole["correlation"] >= spec["whole_correlation_floor"] and all(w["correlation"] >= spec["window_correlation_floor"] for w in windows))
    result = {"passed": passed, "fraction": fraction*timing['fraction'] if format_ok and gain_ok else 0.0,
        "content_fraction":fraction, "timing":timing,"format_ok": bool(format_ok), "gain_ok": bool(gain_ok), "gain_fit": gain_fit,
        "length_error_seconds": length_error, "whole": whole, "fixed_timeline_whole":fixed_whole,
        "channel_correlations": channel_correlations, "windows": windows, "worst_content_correlation": worst,
        "time_alignment_applied":timing['measurement_shift_applied'], 'submission_modified':False}
    if retrieval or spec.get('coverage_score'):
        source_rate, source = read_audio(source_path)
        assert source_rate == rate and source.shape[1] == 2
    if spec.get('coverage_score'):
        policy = spec['coverage_score']
        weight = policy['weight_fraction']
        if not 0 < weight < 1:
            raise ValueError('coverage weight must leave a separate synchronization share')
        coverage = source_coverage(measured, source, rate, spec, similarity, aac=aac) if format_ok else {
            'status': 'invalid_format', 'score_complete': True, 'fraction': 0.,
            'selected': None, 'candidates': [], 'used_for_score': True}
        synchronized = result['fraction']
        result.update(source_coverage=coverage, synchronized_fraction=synchronized,
                      score_complete=coverage['score_complete'], synchronized_passed=passed,
                      score_formula='coverage_weight * verified_coverage + (1-coverage_weight) * synchronized_fraction',
                      coverage_weight_fraction=weight)
        result['fraction'] = (weight*coverage['fraction']+(1-weight)*synchronized
                              if coverage['score_complete'] else None)
        # Partial range credit never turns an unsynchronized crop into a pass.
        result['passed'] = passed and coverage['score_complete']
    if retrieval:
        result["retrieval_diagnostic"] = retrieve_diagnostic(measured, source, rate)
    return result


def pair_consistency(actual_path, replay_path, spec, policy, *, stream_offset=0.):
    rate, a = read_audio(actual_path)
    replay_rate, b = read_audio(replay_path)
    if rate != replay_rate or a.shape[1] != 2 or b.shape[1] != 2:
        return {"passed": False, "correlation": 0.0}
    count = round(spec["duration_seconds"] * rate)
    if abs(len(a) - count) > spec["duration_tolerance_seconds"] * rate or abs(len(b) - count) > spec["duration_tolerance_seconds"] * rate:
        return {"passed": False, "correlation": 0.0, "reason": "duration_mismatch"}
    aa, bb = np.zeros((count, 2)), np.zeros((count, 2))
    aa[:min(count, len(a))], bb[:min(count, len(b))] = a[:count], b[:count]
    offset_limit = policy['max_offset_seconds']
    # Search beyond the pass boundary so a late replay cannot be clipped to it.
    matched, timing = timing_measurement(aa, bb, rate, {
        'timing_score': {'full_seconds': offset_limit, 'zero_seconds': 2 * offset_limit},
    }, stream_offset=stream_offset)
    item = similarity(matched, bb)
    item['fixed_timeline_correlation'] = similarity(aa, bb)['correlation']
    item['timing'] = timing
    item.update(policy)
    item['passed'] = (timing['lag_seconds'] is not None and timing['passed']
                      and item['correlation'] >= policy['min_correlation'])
    return item
