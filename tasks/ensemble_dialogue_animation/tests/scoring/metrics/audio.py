import json
import math
import subprocess
import numpy as np

from .audio_search import all_phase_source_candidates
from .media import audio_array, ncc
from .paths import PUBLIC, REFERENCE, TESTS
from common import read, sha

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


def measure(actual, source, rate, policy, provenance, stream_offset=0.0, *, aac=False):
    count = provenance["target_sample_count"]
    limits = policy["identity_limits"]
    peak = float(np.max(np.abs(actual))) if actual.size else 0.0
    non_silent = math.isfinite(peak) and peak > policy['post_limits']['silent_audio_peak']
    duration_ok = abs(len(actual) - count) <= limits["audio_duration_samples"]
    result = {"status": "measured", "identity_pass": False, "duration_valid": duration_ok,
              "non_silent": non_silent, "pcm_peak": peak if math.isfinite(peak) else None,
              "observed_samples": len(actual), "reference_samples": count,
              "stream_offset_seconds": stream_offset, "source_coverage_fraction": 0.0,
              "external_model_calls": 0, "submission_modified": False}
    if rate != 48000 or actual.ndim != 2 or actual.shape[1] != 2 or not duration_ok:
        result["reason"] = "invalid_format_or_duration"
        return result
    if not non_silent:
        result['reason'] = 'silent_audio'
        return result
    measured = np.zeros((count, 2), dtype=np.float64)
    measured[:min(count, len(actual))] = actual[:count]
    candidates, overflow = all_phase_source_candidates(measured, source, rate, policy["source_search"])
    rows = []
    target_start = (provenance['target_start_sample'] if 'target_start_sample' in provenance
                    else provenance['target_start_sample_in_long_audio'])
    for candidate in candidates:
        start = candidate["start_sample"]
        expected = source[start:start + count]
        channels = [ncc(expected[:, i], measured[:, i]) for i in range(2)]
        block = round(policy["source_search"]["verification_window_seconds"] * rate)
        window_scores = [min(ncc(expected[i:i+block, c], measured[i:i+block, c]) for c in range(2))
                         for i in range(0, count, block)
                         if len(expected[i:i+block]) >= rate / 4 and np.mean(expected[i:i+block]**2) > 1e-8]
        # The final AAC frame may contain encoder padding or a channel-edge
        # artifact. Retain it in the full fit and NCC, and leave it out of the
        # local gain windows only.
        gain_stop = count - limits['audio_aac_gain_tail_samples'] if aac else count
        regions = [(i, min(i + block, gain_stop)) for i in range(0, gain_stop, block)
                   if min(block, gain_stop - i) >= rate // 4]
        gain_fit = common_gain(measured, expected, regions,
                               (limits['audio_min_gain'], limits['audio_max_gain']),
                               limits['audio_gain_fit_relative_tolerance'], aac=aac)
        gain_ok = gain_fit['passed']
        side = expected[:, 0] - expected[:, 1]
        side_signal = np.linalg.norm(side) > 0.01 * np.linalg.norm(expected)
        stereo = ncc(side, measured[:, 0] - measured[:, 1]) if side_signal else None
        valid = bool(min(channels) >= limits["audio_identity_ncc"] and window_scores
                     and min(window_scores) >= limits["audio_window_ncc"] and gain_ok
                     and (not side_signal or stereo >= limits["audio_stereo_ncc"]))
        overlap = max(0, min(start + count, target_start + count) - max(start, target_start))
        rows.append({**candidate, "verified": valid, "channel_ncc": channels, "window_ncc": window_scores,
                     "common_gain": gain_fit, "gain_valid": gain_ok, "stereo_difference_ncc": stereo,
                     "overlap_samples": overlap, "overlap_fraction": overlap/count})
    verified = [row for row in rows if row["verified"]]
    result.update(candidates=rows, candidate_limit_reached=overflow)
    if overflow or len(verified) > 1:
        result.update(status="source_ambiguous", identity_pass=None, source_coverage_fraction=None,
                      reason="multiple_or_unexhausted_source_matches")
        return result
    if not verified:
        result["reason"] = "no_verified_continuous_source_interval"
        return result
    selected = verified[0]
    lag = target_start - selected["start_sample"]
    result.update(identity_pass=True, source_start_sample=selected["start_sample"],
                  source_coverage_fraction=selected["overlap_fraction"],
                  diagnostic_lag_samples=lag, diagnostic_lag_seconds=lag/rate,
                  effective_offset_seconds=lag/rate + stream_offset,
                  reason="single_verified_continuous_source_interval")
    return result


def evaluate(film, policy):
    probe = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(film)]))["streams"]
    streams = [s for s in probe if s["codec_type"] == "audio"]
    video = next((s for s in probe if s["codec_type"] == "video"), {})
    if len(streams) != 1:
        return {"status": "measured", "identity_pass": False, "duration_valid": False, "reason": "missing_or_ambiguous_audio_stream"}
    audio = streams[0]
    if audio.get("channels") != 2 or int(audio.get("sample_rate", 0)) != 48000:
        return {"status": "measured", "identity_pass": False, "duration_valid": False, "reason": "invalid_audio_format"}
    offset = float(audio.get("start_time", 0)) - float(video.get("start_time", 0))
    source_path = PUBLIC / "media/long_audio.wav"
    provenance_path = REFERENCE / "provenance.json"
    try:
        actual = audio_array(film)
    except subprocess.CalledProcessError:
        return {'status': 'measured', 'identity_pass': False, 'duration_valid': False,
                'non_silent': False, 'reason': 'undecodable_audio'}
    result = measure(actual, audio_array(source_path), 48000, policy, read(provenance_path), offset, aac=audio.get("codec_name") == "aac")
    result["measurement_binding"] = {"film_sha256": sha(film), "source_sha256": sha(source_path),
                                     "provenance_sha256": sha(provenance_path), "policy_sha256": sha(TESTS / "rubric.yaml")}
    return result

def audio_credit(media, rule):
    audio = media.get("audio", {})
    film_exists = media.get("artifacts", {}).get("film.mp4", {}).get("exists", False)
    gates = {"source_identity": audio.get("identity_pass"),
             "duration": audio.get("duration_valid"), "format": media.get("audio_format_valid")}
    result = {"gates": gates, "fraction": None, "status": "evidence_incomplete",
              "rule": rule, "legacy_sync_pass_used": False}
    if not film_exists or audio.get("non_silent") is False or any(value is False for value in gates.values()):
        result.update(fraction=0.0, status="measured", reason="missing_film_or_failed_audio_gate")
        return result
    if not all(value is True for value in gates.values()):
        return result
    offset = audio.get("effective_offset_seconds")
    if isinstance(offset, bool) or not isinstance(offset, (int, float)) or not math.isfinite(offset):
        result["reason"] = "missing_or_invalid_offset_measurement"
        return result
    coverage = audio.get("source_coverage_fraction")
    if isinstance(coverage, bool) or not isinstance(coverage, (int, float)) or not math.isfinite(coverage) or not 0 <= coverage <= 1:
        result["reason"] = "missing_or_invalid_source_coverage"
        return result
    error = abs(offset)
    anchors = rule["anchors"]
    if any(a["seconds"] >= b["seconds"] or a["fraction"] < b["fraction"] for a, b in zip(anchors, anchors[1:])):
        raise ValueError("Invalid timing curve")
    timing = anchors[-1]["fraction"]
    if error <= anchors[0]["seconds"]:
        timing = anchors[0]["fraction"]
    else:
        for left, right in zip(anchors, anchors[1:]):
            if error <= right["seconds"]:
                t = (error - left["seconds"]) / (right["seconds"] - left["seconds"])
                timing = left["fraction"] + t * (right["fraction"] - left["fraction"])
                break
    result.update(fraction=coverage*timing, timing_fraction=timing, source_coverage_fraction=coverage,
                  status="measured", signed_offset_seconds=offset, absolute_error_seconds=error,
                  absolute_error_frames=error*rule["fps"], reason="verified_coverage_times_continuous_timing")
    return result
