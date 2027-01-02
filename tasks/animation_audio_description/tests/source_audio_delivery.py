"""Measure source retention and mixing on normalized PCM, independent of bit depth."""
import json
import subprocess
import numpy as np


def normalized_pcm(samples):
    if samples.dtype.kind == 'i' and samples.dtype.itemsize in (2, 4):
        # scipy reads 24-bit WAV left-justified in int32.
        out = samples.astype(np.float32) / float(2**(samples.dtype.itemsize*8-1))
    elif samples.dtype.kind == 'f' and samples.dtype.itemsize in (4, 8):
        out = samples.astype(np.float32)
    else:
        raise ValueError('Expected signed PCM16/24/32 or IEEE float32/64 WAV samples')
    if not np.isfinite(out).all() or np.any(np.abs(out) > 1.000001):
        raise ValueError('PCM samples must be finite and within normalized full scale')
    return out


def signal(path):
    raw = subprocess.check_output(['ffmpeg', '-nostdin', '-v', 'error', '-i', str(path),
        '-map', '0:a:0', '-ac', '2', '-ar', '48000', '-f', 'f32le', '-'], timeout=120)
    return np.frombuffer(raw, '<f4').reshape(-1, 2)


def matching(reference, candidate):
    size = min(len(reference), len(candidate))
    ref, actual = reference[:size], candidate[:size]
    power = float(np.dot(ref.ravel(), ref.ravel()))
    if power == 0:
        return 0., 0.
    gain = float(np.dot(ref.ravel(), actual.ravel())/power)
    residual = float(np.linalg.norm(actual-gain*ref)/max(np.linalg.norm(actual), 1e-12))
    return gain, residual


def check_audio(sub, source, base, ad, bed, mix):
    if base.dtype != np.dtype('int16'):
        yield 'base_pcm16', False, 'base_track.wav must remain signed PCM16 as specified'
        return
    master = [base, ad, bed, mix]
    try:
        if any(x.ndim != 2 or x.shape[1] != 2 for x in master):
            raise ValueError('Expected four stereo PCM tracks')
        base, ad, bed, mix = [normalized_pcm(x) for x in master]
    except ValueError as exc:
        yield 'pcm_tracks', False, str(exc)
        return
    yield 'pcm_tracks', True, 'Stereo PCM16/24/32 or IEEE float32/64; normalized before comparison'
    source_audio = signal(source)
    duration_delta = abs(len(source_audio)-len(base))/48000
    gain, error = matching(source_audio, base)
    yield 'source_bottom_track', duration_delta < .08 and gain > 0 and error < .02, dict(gain=gain, relative_error=error)
    cfg = json.loads((sub/'ad_plan.json').read_text(encoding='utf-8-sig'))
    protected = np.zeros(len(base), dtype=bool)
    ratios = []
    for cue in cfg['cues']:
        first, last = (round(cue[key]*48000) for key in ('start', 'end'))
        if not 0 <= first < last <= len(base) or not (sub/cue['wav']).is_file():
            yield 'cue_audio', False, dict(id=cue.get('id'), interval=[first, last], error='Invalid cue path or interval')
            return
        inner_start, inner_end = first+4800, last-4800
        if inner_start < inner_end and np.linalg.norm(base[inner_start:inner_end]) > 100/32768:
            value, _ = matching(base[inner_start:inner_end], bed[inner_start:inner_end])
            ratios.append(value)
        protected[max(0, first-4800):min(len(base), last+4800)] = True
    steady = np.flatnonzero(~protected)[::8]
    outside, outside_error = matching(base[steady], bed[steady])
    yield 'source_gain_outside_cues', abs(outside-1) < .02 and outside_error < .02, dict(gain=outside, relative_error=outside_error)
    yield 'ducking_under_narration', (all(abs(value-10**(-6/20)) < .06 for value in ratios)
                                      if ratios else None), ratios
    embedded = signal(sub/'accessible.mp4')
    level, residual = matching(mix, embedded)
    yield 'embedded_mix_matches', abs(level-1) < .03 and residual <= .15 and abs(len(embedded)-len(mix)) <= 2048, dict(gain=level, relative_error=residual)
