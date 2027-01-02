"""Shared ADR engineering checks. Content scoring still uses the original PCM reader."""
import hashlib
import json
import math
from pathlib import Path
import re
import subprocess

import numpy as np

if __package__:
    from .aac_replay import direct_aac_export
else:
    from aac_replay import direct_aac_export


RATE = 16000
BLOCK = RATE // 10
TAIL_PEAK = 1e-5
REPLAY_CHECKS = ('native_replay_matches', 'executed_plan_matches', 'final_audio_matches')
# V6 stripped RIFF metadata. Pin the sorted ID/hash pairs, not JSON whitespace.
TAKE360_V6 = 'a40746613daf1dbde226d48975941b77c3edbb7fc3d1495432750049c71f1787'


def take_inventory(manifest, original):
    rows = manifest['candidates']
    inputs = {r['id']: r for r in rows}
    frozen = {r['id']: r for r in original}
    if len(inputs) != len(rows) or inputs.keys() != frozen.keys():
        raise ValueError('Duplicate, unknown or missing take ID')
    hashes = ''.join(f"{k}:{inputs[k]['sha256']}\n" for k in sorted(inputs))
    if (hashlib.sha256(hashes.encode('ascii')).hexdigest() != TAKE360_V6
            and any(row['sha256'] != frozen[k]['sha256'] for k, row in inputs.items())):
        raise ValueError('Unregistered take inventory')
    for k, row in inputs.items():
        key = frozen[k]
        if (row['path'] != key['path'] or row.get('voice_group') != key['voice_group']
                or not math.isclose(row['duration_s'], key['duration'], abs_tol=0.001)):
            raise ValueError(f'Inconsistent take metadata: {k}')
    return inputs


def read_audio(path, media):
    """Keep channels separate: FFmpeg's float stereo downmix can add 3 dB."""
    streams = media.probe(path)['streams']
    track = next(s for s in streams if s['codec_type'] == 'audio')
    video = next((s for s in streams if s['codec_type'] == 'video'), None)
    offset = float(track.get('start_time', 0)) - float(video.get('start_time', 0)) if video else 0.
    channels = int(track['channels'])
    raw = media.cmd([media.FF, '-v', 'error', '-i', path, '-map', '0:a:0', '-ar', RATE,
                     '-f', 'f32le', '-'])
    return np.frombuffer(raw, dtype='<f4').reshape(-1, channels), offset


def channel_check(x, y, codec):
    # Do not time-align, invert polarity, or fit a gain. A small render difference
    # must be small both over the entire cut and in each 100 ms block.
    def power(values):
        return np.mean(np.square(values, dtype=np.float64))

    signal = float(power(x))
    residual = y.astype(np.float64) - x
    error = float(power(residual))
    strict = error <= (max(1e-12, .01 * signal) if codec else 1e-6)
    relative = error / max(signal, 1e-12)
    gain = 10 * math.log10((float(power(y)) + 1e-12) / (signal + 1e-12))
    starts = np.arange(0, len(x), BLOCK)
    block_error = np.add.reduceat(residual ** 2, starts)
    block_signal = np.add.reduceat(np.square(x, dtype=np.float64), starts)
    samples = np.minimum(BLOCK, len(x) - starts)
    # AAC can smear an onset across block boundaries; keep the 1% whole-file cap.
    local_ratio = .20 if codec else .04
    bad = np.flatnonzero(block_error > np.maximum(samples * 1e-7, local_ratio * block_signal))
    close = not codec and relative <= .0025 and abs(gain) <= .2
    # A weak edge of an AAC packet may spill into an adjacent silent block.
    # Require a matching loud neighbour and confine any spill to the edge. No
    # alignment search: a missing quiet word or a phase shift is not codec noise.
    def corroborated(index):
        lo, hi = index * BLOCK, min(len(x), (index + 1) * BLOCK)
        a, b = x[lo:hi], y[lo:hi]
        if codec and np.max(np.abs(a)) <= TAIL_PEAK and len(a) == BLOCK:
            edge = RATE // 100
            if power(b) > 1e-6 or np.max(np.abs(b)) > .01 or np.max(np.abs(b[edge:-edge])) > 1e-4:
                return False
            for section, start, stop in ((b[:edge], lo-edge, lo), (b[-edge:], hi, hi+edge)):
                if np.max(np.abs(section)) <= 1e-4:
                    continue
                if start < 0 or stop > len(x):
                    return False
                neighbour = power(x[start:stop])
                if neighbour < 1e-4 or power(residual[start:stop]) > .04 * neighbour:
                    return False
            return True
        # In all active 20 ms subwindows require the same signal at zero lag and
        # essentially the same level. This is stricter than a whole-file check.
        for start in range(lo, hi, RATE // 50):
            stop = min(hi, start + RATE // 50)
            u, v = x[start:stop].astype(float), y[start:stop].astype(float)
            if power(u-v) <= 1e-7:
                continue
            p, q = power(u), power(v)
            if min(p, q) < 1e-7 or abs(10 * math.log10(q / p)) > 1.0:
                return False
            if np.mean(u*v) / math.sqrt(p*q) < (.88 if codec else .96):
                return False
        return True

    global_pass = bool(strict or close)
    # Recheck borderline blocks only on globally close audio. Keep the original
    # full-file, duration, channel and offset tests unchanged.
    eligible = global_pass and relative <= (.01 if codec else .0025) and abs(gain) <= (.25 if codec else .2)
    tolerated = {int(i) for i in bad if eligible and corroborated(int(i))}
    unresolved = sorted(set(map(int, bad)) - tolerated)
    return {'pass': global_pass and not unresolved, 'mse': error,
            'relative_mse': relative, 'gain_db': gain, 'strict_global': strict,
            'global_pass': eligible if unresolved else global_pass, 'block_count': len(starts),
            'failed_blocks': len(bad), 'first_failed_seconds': (bad[:8] / 10).tolist(),
            'tolerated_blocks': sorted(tolerated), 'unresolved_count': len(unresolved),
            'unresolved_blocks': unresolved}


def compare(expected, actual, codec=False, offset=0.):
    x, y = (np.asarray(a) for a in (expected, actual))
    if x.ndim == 1:
        x = x[:, None]
    if y.ndim == 1:
        y = y[:, None]
    n = min(len(x), len(y))
    delta = len(y) - len(x)
    result = {'pass': False, 'replay_version': 3, 'channels': [x.shape[1], y.shape[1]], 'length_delta': delta,
              'av_offset_s': offset, 'sample_rate': RATE}
    if not n or not np.isfinite(x).all() or not np.isfinite(y).all():
        return dict(result, reason='empty_or_nonfinite')
    if not math.isfinite(offset):
        return dict(result, av_offset_s=None, reason='invalid_audio_start')
    if abs(offset) > .005:
        return dict(result, reason='audio_start_offset')
    if delta:
        tail = (y if delta > 0 else x)[n:]
        result['tail_peak'] = float(np.abs(tail).max())
        if not codec or abs(delta) > BLOCK:
            return dict(result, reason='duration_mismatch')
        if result['tail_peak'] > TAIL_PEAK:
            return dict(result, reason='non_silent_tail')
    x, y = x[:n], y[:n]
    if x.shape[1] != y.shape[1]:
        if {x.shape[1], y.shape[1]} != {1, 2}:
            return dict(result, reason='channel_layout')
        # Only fold effectively identical L/R. A difference confined to one
        # channel must not disappear through cancellation.
        stereo = x if x.shape[1] == 2 else y
        side = stereo[:, 0] - stereo[:, 1]
        result['lr_rms'] = float(np.sqrt(np.mean(side.astype(np.float64) ** 2)))
        if result['lr_rms'] > 1e-4 or np.max(np.abs(side)) > .005:
            return dict(result, reason='nonduplicate_stereo')
        x, y = x.mean(axis=1, keepdims=True), y.mean(axis=1, keepdims=True)
    results = [channel_check(a, b, codec) for a, b in zip(x.T, y.T)]
    passed = all(c['pass'] for c in results)
    return {**result, 'pass': passed, 'reason': 'match' if passed else 'waveform_mismatch',
            'tolerated_blocks_s': sorted({i / 10 for c in results for i in c['tolerated_blocks']}),
            'per_channel': results}


def replay_project(native, submission, audit, duration):
    project = submission / 'reaper/session.rpp'
    # A missing portable media file opens a modal dialog in headless REAPER.
    # Only preflight explicit project-local WAV links, never guess replacements.
    links = re.findall(r'^\s*FILE\s+"(media[/\\][^"/\\\r\n]+\.wav)"',
                       project.read_text(encoding='utf-8-sig', errors='replace'), re.I | re.M)
    missing = sorted({link for link in links if not (project.parent / link.replace('\\', '/')).is_file()})
    if not missing:
        native.replay(project, audit / 'replay', duration)
    return missing


def apply_render_settings(plan, audit):
    """Recover project-only settings absent from the public executed-plan schema.

    Never fit a gain from the output. Read the actual master fader and match
    native items by source and timeline bounds, not by track or file order.
    """
    settings = audit / 'replay/render-settings.tsv'
    if not settings.is_file():
        return  # missing media: replay gate will remain pending
    lines = settings.read_text(encoding='utf-8').splitlines()
    master = float(lines[0])
    if not math.isfinite(master) or master < 0:
        raise ValueError('Invalid native master fader')
    plan['_native_master'] = master
    items = []
    for line in lines[1:]:
        name, at, length, fade_in, fade_out = line.split('\t')
        items.append((name.casefold(), float(at), float(length), int(fade_in), int(fade_out)))
    for track in plan['tracks']:
        for item in track['items']:
            source = Path(item['path']).name.casefold()
            shapes = {(a, b) for name, at, length, a, b in items
                      if name == source and abs(at - float(item['at'])) <= .0001
                      and abs(length - float(item['duration'])) <= .0001}
            if len(shapes) == 1:
                item['_native_in'], item['_native_out'] = shapes.pop()


def _master_proof(mix, audio, codec):
    """One positive coefficient across all samples/channels; never fit per cue.

    The caller already verified layout, time origin and tail with compare().
    For mono vs duplicate stereo broadcast the mono column, never downmix.
    """
    n = min(len(mix), len(audio))
    x, y = np.broadcast_arrays(mix[:n], audio[:n])
    power = float(np.mean(np.square(y, dtype=np.float64)))
    if power < 1e-8:
        return None
    scale = float(np.mean(np.multiply(x, y, dtype=np.float64))) / power
    if not .5 <= scale <= 2 or abs(scale - 1) < 1e-6:
        return None
    fit = compare(x, y * scale, codec=codec)
    if not fit['pass']:
        return None
    # Do not rely on the absolute noise floor for a nearly muted render.
    limit = .01 if codec else .000625
    if any(ch['relative_mse'] > limit for ch in fit['per_channel']):
        return None
    return {'mode': 'single_export_gain', 'render_to_mix': scale,
            'relative_mse': [ch['relative_mse'] for ch in fit['per_channel']]}


def _complete_measurements(cues, measured):
    ids = {cue['id'] for cue in cues}
    return len(ids) == len(cues) == len(measured) and ids == {row['id'] for row in measured}


def _windows(cues, measured, size):
    """Build reference windows, including overlaps, and check displaced playback too."""
    observed = {row['id']: row for row in measured}

    def samples(a, b):
        # Round each shared boundary once, including fractional frame boundaries.
        return max(0, round(a * RATE)), min(size, round(b * RATE))

    spans = {}
    frozen = []
    for cue in cues:
        row = observed[cue['id']]
        start = cue['start_s']
        parts = [(start, start + cue['duration_s'])]
        parts.extend(c['window_s'] for c in cue.get('continuity_checks', []))
        bounds = [samples(*p) for p in parts]
        frozen.extend(bounds)
        # A plan may place a line outside its expected window. Such a placement
        # needs proof but cannot redefine the unscored gaps of the locked cut.
        bounds.extend(samples(*p) for p in row.get('rendered_speech_intervals_s', []))
        spans[cue['id']] = bounds
    end, gaps = 0, []
    for lo, hi in sorted(frozen):
        if lo > end:
            gaps.append((end, lo))
        end = max(end, hi)
    if end < size:
        gaps.append((end, size))
    return spans, gaps


def _window_id(spans, gaps):
    return hashlib.sha256(json.dumps([spans, gaps], sort_keys=True).encode()).hexdigest()


def _cue_proof(mix, audio, codec, cues, measured):
    """Re-measure at the locked timestamps; a global error budget is not a cue mask."""
    n = min(len(mix), len(audio))
    spans, gaps = _windows(cues, measured, n)

    def inspect(lo, hi):
        if not 0 <= lo < hi <= n:
            return False
        return compare(mix[lo:hi], audio[lo:hi], codec=codec)['pass']

    rows = {}
    for ident, windows in spans.items():
        lo, hi = windows[0]
        rows[ident] = {'pass': all(inspect(a, b) for a, b in windows),
                       'audible': bool(hi > lo and np.max(np.abs(mix[lo:hi])) > .001)}
    outside = [[a / RATE, b / RATE] for a, b in gaps if not inspect(a, b)]
    return {'samples': n, 'window_id': _window_id(spans, gaps), 'cues': rows,
            'failed_gaps_s': outside}


def verify_renders(submission, audit, media, missing=(), *, cues=None, measured=None):
    mix, _ = read_audio(submission / 'mix.wav', media)
    checks = {}
    for key, path in [('native_replay_matches', audit / 'replay/replay.wav'),
                      ('executed_plan_matches', audit / 'checked_plan/mix.wav'),
                      ('final_audio_matches', submission / 'final.mp4')]:
        if key == 'native_replay_matches' and missing:
            checks[key] = {'pass': False, 'reason': 'missing_project_media', 'missing': missing}
            continue
        audio, offset = read_audio(path, media)
        codec = key == 'final_audio_matches'
        check = compare(mix, audio, codec=codec, offset=offset)
        checks[key] = check
        if cues is None or measured is None:
            continue  # original v3 interface; no new credit from cached measurements
        check['replay_version'] = 4
        if check['reason'] != 'waveform_mismatch':
            continue  # never override structural, time, channel or media failures
        proof = _master_proof(mix, audio, codec)
        if codec and not proof:
            try:
                proof = direct_aac_export(path, submission / 'mix.wav')
            except (OSError, subprocess.SubprocessError) as exc:
                check['codec_probe_error'] = type(exc).__name__
        if proof:
            check.update({'pass': True, 'reason': proof['mode'], 'proof': proof,
                          'raw_reason': 'waveform_mismatch'})
        elif not _complete_measurements(cues, measured):
            check['reason'] = 'incomplete_cue_measurements'
        else:
            check['cue_proof'] = _cue_proof(mix, audio, codec, cues, measured)
    return {'replay_checks': checks, **{k: v['pass'] for k, v in checks.items()}}


def _verified_exclusions(evidence, cues, checks):
    """Require complete v4 coverage for every failed leg, not a majority vote."""
    measured = evidence.get('cues', [])
    if not _complete_measurements(cues, measured):
        return None
    active = {row['id'] for row in measured if row.get('source_verified') is True}
    by_check = {}
    for name in REPLAY_CHECKS:
        check = checks.get(name, {})
        if check.get('replay_version') != 4 or check.get('pass') is not evidence.get(name):
            return None
        if check['pass'] is True:
            continue
        proof = check.get('cue_proof') or {}
        size = proof.get('samples')
        if (check.get('reason') != 'waveform_mismatch' or type(size) is not int or size < 1
                or proof.get('failed_gaps_s') != []):
            return None
        if _window_id(*_windows(cues, measured, size)) != proof.get('window_id'):
            return None
        rows = proof.get('cues', {})
        if set(rows) != {cue['id'] for cue in cues} or any(
                type(row.get(k)) is not bool for row in rows.values() for k in ('pass', 'audible')):
            return None
        failed = sorted(k for k, row in rows.items() if not row['pass'])
        if not failed:
            return None  # full-cut failure not explained by any measured cue
        by_check[name] = failed
        active.intersection_update(k for k, row in rows.items() if row['pass'] and row['audible'])
    if not active or not by_check:
        return None  # silence alone cannot establish a usable common edit
    return {'method': 'verified_cues_v4', 'failed_by_check': by_check,
            'excluded_cues': sorted({k for failed in by_check.values() for k in failed})}


def local_replay_issues(evidence, cues):
    """Use full per-cue v4 measurements, or the original conservative v3 rule.

    Old block lists cannot substitute for remeasuring the actual rendered cues.
    """
    checks = evidence.get('replay_checks') or {}
    if all(evidence.get(k) is True for k in REPLAY_CHECKS):
        return None
    if any(v.get('replay_version') == 4 for v in checks.values()):
        return _verified_exclusions(evidence, cues, checks)
    blocks = set()
    n = None
    for name in REPLAY_CHECKS:
        if evidence.get(name) is True:
            continue
        check = checks.get(name, {})
        if (check.get('reason') != 'waveform_mismatch' or check.get('replay_version') != 3
                or check.get('pass') is not False):
            return None
        rows = check.get('per_channel')
        if not rows or not all(row.get('global_pass') is True for row in rows):
            return None
        for row in rows:
            count = row.get('block_count')
            bad = row.get('unresolved_blocks')
            if (type(count) is not int or count < 1 or (n is not None and count != n)
                    or not isinstance(bad, list) or len(bad) != row.get('unresolved_count')
                    or any(type(i) is not int or not 0 <= i < count for i in bad)
                    or (not bad) != row.get('pass')):
                return None
            n = count
            blocks.update(bad)
    if not blocks or len(blocks) > n * .02 or any(all(i+j in blocks for j in range(4)) for i in blocks):
        return None
    affected = set()
    for i in blocks:
        a, b = i / 10, (i + 1) / 10
        hits = set()
        for cue in cues:
            spans = [(cue['start_s'], cue['start_s'] + cue['duration_s'])]
            spans.extend(c['window_s'] for c in cue.get('continuity_checks', []))
            if any(max(a, lo) < min(b, hi) - 1e-6 for lo, hi in spans):
                hits.add(cue['id'])
        if not hits:
            return None
        affected.update(hits)
    if len(affected) > 2:
        return None
    return {'excluded_cues': sorted(affected), 'affected_blocks_s': [i / 10 for i in sorted(blocks)]}


def gate_result(result, evidence, local_issues=None):
    """Keep diagnostic-only scores separate from the replay-verified tally."""
    if any(type(evidence.get(k)) is not bool for k in REPLAY_CHECKS):
        raise ValueError('Incomplete replay evidence')
    checks = evidence.get('replay_checks')
    if checks is not None and any(checks.get(k, {}).get('pass') is not evidence[k] for k in REPLAY_CHECKS):
        raise ValueError('Inconsistent replay evidence')
    failed = [k for k in REPLAY_CHECKS if not evidence[k]]
    warnings = {k: v['tolerated_blocks_s'] for k, v in (checks or {}).items() if v.get('tolerated_blocks_s')}
    proofs = {k: v['proof'] for k, v in (checks or {}).items() if v.get('proof')}
    if proofs:
        result['replay_equivalence'] = proofs
    if warnings:
        result['tolerated_blocks_s'] = warnings
    if failed and local_issues:
        excluded = {cue['id'] for cue in result['cues'] if cue.get('replay_excluded')}
        if not excluded or excluded != set(local_issues['excluded_cues']):
            raise ValueError('Unverified cues were not excluded from scoring')
        result['local_replay_issues'] = local_issues
        result['status'] = 'scored_with_cue_exclusions'
        failed = []
    result['engineering_gate'] = not failed
    if failed:
        result['code_points'] = None
        subtotal = sum(v for v in result['component_points'].values() if v is not None)
        result['diagnostic_subtotal'] = round(subtotal, 4)
        result['diagnostic_percent'] = round(result['diagnostic_subtotal'] * (100 / result['code_max']), 4)
        result['pending'] = []
        for name in failed:
            check = (checks or {}).get(name, {})
            reason = check.get('reason', 'mismatch')
            cue_proof = check.get('cue_proof', {})
            if cue_proof.get('failed_gaps_s'):
                reason += f"; outside dialogue: {cue_proof['failed_gaps_s'][:3]}"
            elif cue_proof:
                reason += '; no complete common cue proof across all renders'
            result['pending'].append(f'{name}: {reason}')
        result['status'] = 'replay_review_required'
    return result
