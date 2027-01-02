"""Measurement on the verified native 48 kHz audio timebase (no offset search)."""
import json
from pathlib import Path
import subprocess

import numpy as np
from scipy import ndimage, signal

from .cube import FPS, FRAME_COUNT, TARGET

from settings import RUBRIC

RULE = RUBRIC["layer1"]["audio_measurement"]

RATE = RULE["sample_rate"]
DURATION = FRAME_COUNT / FPS


def probe(path, frames=False):
    cmd = ['ffprobe', '-v', 'error', '-show_streams', '-show_format', '-of', 'json']
    if frames:
        cmd.append('-count_frames')
    return json.loads(subprocess.check_output([*cmd,str(path)], timeout=90))


def decode(path, *, allow_silent=False, duration=DURATION):
    sample_count = round(duration * RATE)
    path = Path(path)
    metadata = probe(path)
    streams = [s for s in metadata['streams'] if s['codec_type']=='audio']
    if not streams and allow_silent:
        return np.zeros((sample_count, 2))
    if len(streams) != 1 or int(streams[0].get('sample_rate', 0)) != RATE or streams[0].get('channels') != 2:
        raise ValueError('Audio does not carry a unique 48 kHz stereo stream')
    samples = np.frombuffer(subprocess.check_output(['ffmpeg', '-v','error','-i',str(path),'-vn',
                     '-map','0:a:0','-t',str(duration + .2),'-c:a','pcm_f64le','-f','f64le','-'], timeout=60), '<f8').reshape(-1,2)
    # AAC decoder priming is discarded by ffmpeg based on container metadata.
    # Limit trailing encoder padding to one AAC packet. No free time shifting.
    if not sample_count <= len(samples) <= sample_count + RULE["aac_tail_samples"] or not np.all(np.isfinite(samples)):
        raise ValueError('Audio length or decoded PCM is invalid')
    if path.suffix.lower() == '.wav' and (metadata['format']['format_name'] != 'wav' or
                                          len(samples) != sample_count or not streams[0]['codec_name'].startswith('pcm_')):
        raise ValueError('Soundtrack must be an exact-duration PCM stream')
    return samples[:sample_count]


def rms(x):
    return float(np.sqrt(np.mean(np.square(x)))) if np.size(x) else 0.


def db(x):
    return float(20 * np.log10(max(x, 1e-12)))


def signal_levels(samples, active_mask):
    peak = db(float(np.max(np.abs(samples), initial=0.)))
    active = db(rms(samples[active_mask]))
    return {'peak_dbfs': peak, 'active_rms_dbfs': active,
            'rms_dbfs': db(rms(samples)), 'level_pass': peak >= RULE["minimum_peak_dbfs"] and active >= RULE["minimum_active_rms_dbfs"]}


def compare(a,b):
    if a.shape != b.shape or rms(a) < 1e-8:
        return {'ncc': 0., 'relative_rmse': None, 'pass': False}
    correlations = []
    for aa, bb in zip(a.T, b.T):
        x, y = aa-aa.mean(), bb-bb.mean()
        denom = np.linalg.norm(x) * np.linalg.norm(y)
        correlations.append(float((x @ y) / denom) if denom > 1e-12 else 0.)
    ncc = min(correlations)
    error = rms(a-b)/rms(a)
    return {'ncc':ncc, 'relative_rmse':error, 'pass': bool(ncc >= RULE["minimum_mix_ncc"] and error <= RULE["maximum_mix_relative_rmse"])}


def spectrum(x):
    if len(x) < 1024:
        return {'bandwidth_hz':0., 'dominant_bin_share':1., 'crest_db':0., 'envelope_crest_db':0., 'rolloff_ratio':1.}
    hz, power = signal.welch(x, RATE, nperseg=1024, axis=0)
    power = power.mean(axis=1)
    cumulative = np.cumsum(power)
    total = max(float(cumulative[-1]), 1e-20)
    lower, upper = [np.searchsorted(cumulative, fraction*total) for fraction in (.05,.95)]
    high = power[(hz >= 12000) & (hz <= 20000)].sum()
    low = power[(hz >= 1000) & (hz <= 8000)].sum()
    hop = RATE//200
    envelope = np.sqrt(np.mean(x[:len(x)//hop*hop].reshape(-1,hop,2)**2, axis=(1,2)))
    return {'bandwidth_hz':float(hz[min(upper,len(hz)-1)]-hz[min(lower,len(hz)-1)]),
            'dominant_bin_share':float(np.max(power)/total), 'crest_db':db(float(np.abs(x).max())/max(rms(x),1e-10)),
            'envelope_crest_db':db(float(np.max(envelope))/max(rms(envelope),1e-10)),
            'rolloff_ratio':float(high/max(low,1e-20))}


def envelope(x):
    sos = signal.butter(4,RULE["bandpass_hz"],fs=RATE,btype='bandpass',output='sos')
    band = signal.sosfilt(sos,x,axis=0)
    hop = 240
    energy = np.mean(band.reshape(-1,hop,2)**2, axis=(1,2))
    mono = x.mean(axis=1)
    frames = np.lib.stride_tricks.sliding_window_view(np.pad(mono,(240,240)),480)[::hop][:len(energy)]
    magnitudes = np.abs(np.fft.rfft(frames*np.hanning(480),axis=1))[:,10:121]
    flux = np.sum(np.maximum(0,np.diff(magnitudes,axis=0,prepend=0)),axis=1)
    return energy, flux


def intervals(turn):
    return int(round(turn['start_s']*RATE)),int(round(turn['stop_s']*RATE))


def exact_clone(clips):
    # Match sustained, active stereo PCM within different turn events. A short
    # shared detent can belong to an otherwise distinct sound. A distinct tail
    # or a different sample phase cannot hide a repeated turn phrase.
    minimum_active = RATE // 12
    for i, first in enumerate(clips):
        for second in clips[i+1:]:
            short, long = sorted((first, second), key=len)
            width = min(RATE // 5, len(short) // 2)
            if width < minimum_active:
                continue
            waveform = long.tobytes()
            stride = long.shape[1] * long.dtype.itemsize
            for start in range(0, len(short) - width + 1, width // 2):
                phrase = short[start:start + width]
                active = np.any(np.abs(phrase) > .0005, axis=1)
                if np.count_nonzero(active) < minimum_active:
                    continue
                signature = phrase.tobytes()
                offset = waveform.find(signature)
                while offset >= 0:
                    if offset % stride == 0:
                        return True
                    offset = waveform.find(signature, offset + 1)
    return False


def arrival_s(turn, degrees):
    """First arrival at an angle, including when the curve dwells at a detent."""
    travel = np.abs(turn['angles_deg'])
    at = np.linspace(turn['start_s'], turn['stop_s'], len(travel))
    reached = np.flatnonzero(travel >= degrees)
    if not len(reached):
        return turn['stop_s']
    i = int(reached[0])
    return float(np.interp(degrees, travel[i-1:i+1], at[i-1:i+1])) if i else float(at[0])


def event_onsets(energy, flux, time, start, stop, visible, previous_stop=None):
    # Keep a preceding event's latch tail out of the current onset and noise
    # estimates, even in a closely spaced sequence of consecutive turns.
    lo = start - .14
    if previous_stop is not None:
        lo = max(lo, min(start - .03, previous_stop + .06))
    bins = np.flatnonzero((time >= lo) & (time <= stop + .055))
    if not len(bins):
        return bins
    noise = energy[(time >= lo) & (time < start - .045)]
    floor = np.quantile(noise, .25) if len(noise) >= 4 else np.quantile(energy, .2)
    early = energy[(time >= start - .04) & (time <= min(visible + .065, stop - .045))]
    reference = np.quantile(early, .8) if len(early) else 0.
    threshold = max(floor * 10**1.2, reference * .008, 1e-10)
    present = energy >= threshold
    # Require an actual rise and at least two active bins in a 15 ms window.
    # A later click may be detected but will receive its actual delay penalty.
    return bins[present[bins] & (flux[bins] > 0.) &
                (present[np.minimum(bins + 1, len(time) - 1)] | present[np.minimum(bins + 2, len(time) - 1)])]


def timing_credit(error):
    return float(np.interp(error, RULE["timing_error_seconds"], RULE["timing_fractions"]))


def table_sound(energy, flux, time, at):
    if at is None:
        return {'onset_s': None, 'error_s': None, 'credit': 0.}
    local = np.flatnonzero(np.abs(time - at) <= RULE["table_search_seconds"])
    background = energy[(time >= at - .2) & (time < at - .10)]
    floor = max(float(np.median(background)) if len(background) else 0., 1e-10)
    peaks, _ = signal.find_peaks(flux, distance=4)
    peaks = np.intersect1d(peaks, local)
    peaks = np.asarray([peak for peak in peaks if max(energy[max(0, peak - 1):peak+3]) >= RULE["collision_energy_ratio"] * floor], dtype=int)
    if not len(peaks):
        return {'onset_s': None, 'error_s': None, 'credit': 0.}
    selected = peaks[np.argmax(flux[peaks])]
    error = abs(float(time[selected]) - at)
    burst = energy[max(0, selected - 1):min(len(energy), selected + 9)]
    recovery = energy[min(len(energy), selected + 16):min(len(energy), selected + 23)]
    articulate = len(burst) and max(burst) >= 2 * max(np.median(recovery) if len(recovery) else 0., floor)
    return {'onset_s': float(time[selected]), 'error_s': error,
            'credit': timing_credit(error) if articulate else 0.}


def yaw_sound(energy, flux, time, turn):
    """Accept bounded handling friction or a light touch during a whole-cube turn."""
    missing = {'onset_s': None, 'error_s': None, 'credit': 0.}
    start, stop = turn['start_s'], turn['stop_s']
    span = (time >= start - .05) & (time <= stop + .06)
    before = energy[(time >= start - .16) & (time < start - .05)]
    after = energy[(time > stop + .06) & (time <= stop + .17)]
    if not (span.any() and len(before) and len(after)):
        return missing
    local = energy[span]
    peak = float(np.max(local))
    quiet_floor = max(float(np.median(before)), float(np.median(after)), 1e-10)
    threshold = max(RULE["collision_energy_ratio"] * quiet_floor, peak * .008)
    rises = np.flatnonzero((local >= threshold) & (flux[span] > 0.))
    if len(rises) < 2 or np.quantile(np.r_[before[-8:], after[:8]], .75) > peak / 8:
        return missing
    return {'onset_s': float(time[span][rises[0]]), 'error_s': 0., 'credit': 1.}


def detent_evidence(energy, flux, time, turn):
    middle = arrival_s(turn, 89.5)
    release = arrival_s(turn, 91.)
    final = arrival_s(turn, 177.)
    # The first latch may be audible anywhere across a short regrip. Keep the
    # two candidate windows disjoint so one transient cannot prove two stops.
    split = (release + final) / 2
    for lo, hi in ((middle - .05, min(release + .07, split)), (max(final - .05, split), final + .09)):
        neighborhood = (time >= lo - .11) & (time <= hi + .08)
        local = (time >= lo) & (time < hi)
        context = neighborhood & ~local
        if not local.any() or not context.any():
            return False
        evidence = False
        for series, minimum, multiplier in ((energy, 2e-10, 1.5), (flux, 1e-8, 2.5)):
            background = float(np.median(series[context]))
            spread = float(np.median(np.abs(series[context] - background)))
            prominence = max(minimum, (multiplier - 1.) * background, 4 * spread)
            heights = series[neighborhood]
            # A latch is brief even when it rides on steady friction. Limit
            # half-prominence width to 60 ms (12 bins) to exclude the gradual
            # flux peak from accelerating out of the middle detent.
            peaks, _ = signal.find_peaks(heights, prominence=prominence,
                                         height=max(minimum, background + prominence), width=(None, RULE["detent_max_width_seconds"] / .005))
            if local[neighborhood][peaks].any():
                evidence = True
                break
        if not evidence:
            return False
    return True


def sliding_correlation(energy, time, turn):
    at = np.linspace(turn['start_s'], turn['stop_s'], len(turn['angles_deg']))
    speed = np.abs(np.gradient(turn['angles_deg']))
    # Correlate the sliding portion of each quarter-turn, apart from the
    # attack, detent, and the short sound of the final plastic latch.
    travel = np.interp(time, at, np.abs(turn['angles_deg']))
    within = (time >= at[0]) & (time <= at[-1]) & (travel % 90 >= 7) & (travel % 90 <= 82)
    if turn['token'].endswith('2'):
        within &= np.abs(time - arrival_s(turn, 89.5)) > .035
    within &= time <= at[-1] - .04
    measured = ndimage.median_filter(np.sqrt(energy), size=5)[within]
    if len(measured) < 4:
        return None
    low, high = np.quantile(measured, [.2, .9])
    if high <= max(1e-8, 1.25 * low):
        return None
    measured = np.minimum(measured, high)
    reference = np.interp(time[within], at, speed)
    if min(np.std(measured), np.std(reference)) <= 1e-12:
        return None
    return float(np.corrcoef(measured, reference)[0, 1])


def event_catalog():
    points = RUBRIC['layer1']['audio_points']
    yield 'pickup', None, 'table_handling', points['pickup']
    for step, token in enumerate(TARGET, 1):
        if token == "y'":
            category, weight = 'reorientation', points['reorientation']
        else:
            category = 'double_turn' if token.endswith('2') else 'wide_turn' if token[0] == 'u' else 'single_turn'
            weight = sum(points['layer_turn'].values())
        yield f'step_{step:02}', token, category, weight
    yield 'putdown', None, 'table_handling', points['putdown']


def empty_measurement(turns, pairs, desk):
    events = []
    clip_limit = lambda value: max(0., min(DURATION, value))
    for event_id, token, category, weight in event_catalog():
        start = stop = None
        if token is None:
            at = desk.get(event_id + '_s')
            if at is not None:
                before, after = RULE['table_clip_padding_seconds']
                start, stop = clip_limit(at - before), clip_limit(at + after)
        else:
            key = int(event_id.split('_')[1]) - 1
            index = pairs.get(key, pairs.get(str(key)))
            if index is not None:
                turn = turns[index]
                pad = RULE['turn_clip_padding_seconds']
                start, stop = clip_limit(turn['start_s'] - pad), clip_limit(turn['stop_s'] + pad)
        events.append({'event_id': event_id, 'token': token, 'category': category, 'weight': weight,
                       'detected_3d': start is not None, 'clip_start_s': start, 'clip_stop_s': stop,
                       'objective_score': 0., 'objective_fraction': 0.})
    return {'events': events, 'film_peak': None, 'non_silent': False, 'integrity_ok': False,
            'physical_ok': False, 'hygiene': {'quiet_holds': 0., 'active_and_no_clone': 0.}}


def physical_spectrum_ok(facts, policy):
    return bool(facts['bandwidth_hz'] >= RULE['minimum_bandwidth_hz']
                and facts['dominant_bin_share'] <= policy['tone_bin_max']
                and facts['crest_db'] >= RULE['minimum_crest_db']
                and facts['rolloff_ratio'] < RULE['maximum_rolloff_ratio_exclusive']
                and facts['envelope_crest_db'] >= policy['minimum_envelope_crest_db'])


def measure(x, movie, turns, pairs, policy, desk):
    result = empty_measurement(turns, pairs, desk)
    movie_valid = movie is not None and movie.shape == (round(RATE * DURATION), 2) and np.all(np.isfinite(movie))
    if not movie_valid:
        return result | {'reason': 'Invalid film PCM'}
    mask = np.zeros(len(movie), dtype=bool)
    matched = sorted(((int(step), turns[index]) for step, index in pairs.items()), key=lambda item: item[1]['start_s'])
    for _, turn in matched:
        start, stop = intervals(turn)
        mask[start:min(len(mask), stop + 2400)] = True
    for name in ('pickup', 'putdown'):
        at = desk.get(name + '_s')
        if at is not None:
            mask[max(0, int((at - .07) * RATE)):min(len(mask), int((at + .13) * RATE))] = True
    film_levels = signal_levels(movie, mask if mask.any() else slice(None))
    film_peak = float(np.max(np.abs(movie), initial=0.))
    muted_peak = RUBRIC['layer1']['video_measurement']['maximum_muted_peak']
    result.update(film_peak=film_peak, film_levels=film_levels,
                  non_silent=film_peak > muted_peak and film_levels['level_pass'])
    if x is None or x.shape != movie.shape or not np.all(np.isfinite(x)):
        return result | {'reason': 'Invalid soundtrack PCM'}
    comparison = compare(x, movie)
    clipping = float(np.mean(np.abs(x) >= 32767 / 32768))
    film_clipping = float(np.mean(np.abs(movie) >= 32767 / 32768))
    result.update(mix=comparison, clipped_share=clipping, film_clipped_share=film_clipping, **signal_levels(x, mask))
    result['integrity_ok'] = bool(comparison['pass'] and result['level_pass'] and result['non_silent']
                                  and max(clipping, film_clipping) < RULE['maximum_clipped_fraction'] and mask.any())
    if not result['integrity_ok']:
        return result | {'reason': 'Failed audio integrity or missing measured 3D events'}
    active = x[mask]
    layers = [x[slice(*intervals(turn))] for _, turn in matched if turn['token'][0] != 'y']
    facts = spectrum(np.concatenate(layers) if layers else active)
    result.update(spectrum=facts, physical_ok=physical_spectrum_ok(facts, policy))
    if not result['physical_ok']:
        return result | {'reason': 'Physical sound gate rejected tonal, flat or implausible audio'}

    energy, flux = envelope(x)
    time = (np.arange(len(energy)) + .5) * .005
    rows = {row['event_id']: row for row in result['events']}
    weights = RUBRIC['layer1']['audio_points']
    clips = []
    previous_stop = None
    for index, turn in matched:
        row = rows[f'step_{index + 1:02}']
        if row['category'] == 'reorientation':
            handling = yaw_sound(energy, flux, time, turn)
            row.update(yaw=handling, objective_score=row['weight'] * handling['credit'])
        else:
            _, stop = intervals(turn)
            visible = arrival_s(turn, 5.)
            candidates = event_onsets(energy, flux, time, turn['start_s'], turn['stop_s'], visible, previous_stop)
            onset = int(candidates[0]) if len(candidates) else None
            detected = float(time[onset]) if onset is not None else None
            error = max(turn['start_s'] - detected, detected - visible, 0.) if detected is not None else None
            detents = detent_evidence(energy, flux, time, turn) if row['category'] == 'double_turn' else None
            correlation = sliding_correlation(energy, time, turn)
            sync = dynamics = 0.
            if onset is not None:
                clip_start = onset * 240
                clips.append(x[clip_start:min(len(x), max(stop + 2400, clip_start + 960))])
                if detents is not False:
                    sync = weights['layer_turn']['sync'] * timing_credit(error)
                    dynamics = weights['layer_turn']['dynamics'] * float(np.interp(
                        correlation or 0., RULE['speed_envelope_correlation_range'], [0., 1.]))
            row.update(onset_s=detected, first_5deg_s=visible, error_s=error, detents=detents,
                       speed_envelope_corr=correlation, sync=sync, dynamics=dynamics, objective_score=sync + dynamics)
        previous_stop = turn['stop_s']
    for name in ('pickup', 'putdown'):
        handling = table_sound(energy, flux, time, desk.get(name + '_s'))
        rows[name].update(table=handling, objective_score=rows[name]['weight'] * handling['credit'])
    for row in rows.values():
        row['objective_fraction'] = row['objective_score'] / row['weight'] if row['weight'] else 0.
    quiet_samples = min(len(x) // 2, round(RATE * RULE['quiet_hold_seconds']))
    quiet_db = max(db(rms(hold) / max(rms(active), 1e-12)) for hold in (x[:quiet_samples], x[-quiet_samples:]))
    active_ratio = float(np.sum(active**2) / max(np.sum(x**2), 1e-12))
    clone = exact_clone(clips)
    result.update(quiet_relative_db=quiet_db, active_energy_share=active_ratio, exact_clone=clone,
                  hygiene={'quiet_holds': weights['quiet_holds'] * (quiet_db <= RULE['maximum_quiet_relative_db']),
                           'active_and_no_clone': weights['active_and_no_clone'] * (
                               active_ratio >= RULE['minimum_active_energy_share'] and not clone)})
    return result


def evaluate(wav, film, turns, pairs, policy, desk):
    decoded = []
    errors = {}
    for label, path in (('soundtrack', wav), ('film', film)):
        if not Path(path).is_file():
            decoded.append(None)
            errors[label] = 'Missing media file'
            continue
        try:
            decoded.append(decode(path))
        except (ValueError, subprocess.CalledProcessError) as exc:
            # A missing decoder or timed-out verifier must remain unscored.
            decoded.append(None)
            errors[label] = str(exc)
    result = measure(*decoded, turns, pairs, policy, desk)
    if errors:
        result['decode_errors'] = errors
    return result


def slice_event(samples, row, target):
    """Write only the event window as stereo, 16-bit PCM for the blind listener."""
    from scipy.io import wavfile

    start, stop = (round(row[key] * RATE) for key in ('clip_start_s', 'clip_stop_s'))
    if not 0 <= start < stop <= len(samples):
        raise ValueError(f"Invalid clip for {row['event_id']}")
    pcm = np.round(np.clip(samples[start:stop] * 32768, -32768, 32767)).astype('<i2')
    wavfile.write(target, RATE, pcm)
