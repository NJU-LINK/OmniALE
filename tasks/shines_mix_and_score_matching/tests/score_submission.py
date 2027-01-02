"""Score a REAPER delivery and its isolated renders against the reference."""
from collections import Counter
from functools import lru_cache
import json
import math
import subprocess

FS = 22050
HOP = 220
COUNT = 42
EXACT_TIME = .00005
TRACKS = [f'Track_{i:02d}' for i in range(1,COUNT+1)]
ACOUSTIC_METRIC = 'source-spectral-envelope-full-song'
ONSET_TOLERANCE = .5
# Allow only decoded PCM rounding differences when comparing an export and its replay.
PCM_PEAK_TOLERANCE = 2 / 32768
PCM_RMS_TOLERANCE = 1 / 32768
MIX_COMPONENTS = ('spectrum', 'dynamics', 'stereo_image', 'part_balance')


def read_audio(path, ffmpeg, ffprobe, duration, *, native_rate=False):
    import numpy as np

    metadata = json.loads(subprocess.check_output([ffprobe,'-v','error','-show_entries',
        'stream=codec_name,sample_rate,channels,duration,bits_per_sample,bits_per_raw_sample:format=format_name',
        '-of','json',str(path)], stderr=subprocess.PIPE))
    stream, = metadata['streams']
    rate, channels = int(stream['sample_rate']), stream['channels']
    is_wav = path.suffix.lower() == '.wav'
    if is_wav and rate != 44100:
        raise ValueError('Expected WAV sample rate of 44.1 kHz')
    if rate not in (44100, 48000) or channels != 2 or abs(float(stream['duration'])-duration) > .020:
        raise ValueError('Expected full-length stereo audio at a supported sample rate')
    if is_wav and (metadata['format']['format_name'] != 'wav' or
                   not stream['codec_name'].startswith('pcm_')):
        raise ValueError('Expected PCM WAV')
    cmd = [ffmpeg,'-v','error','-xerror','-i',str(path),'-f','f32le','-']
    samples = np.frombuffer(subprocess.check_output(cmd,stderr=subprocess.PIPE),'<f4').reshape(-1,2)
    if not np.isfinite(samples).all() or np.max(abs(samples)) > 1.000001:
        raise ValueError('Nonfinite or clipping')
    if window_rms(samples) < 1.e-5:
        raise ValueError('Silent')
    if has_clipped_plateau(samples, stream):
        raise ValueError('Clipping')
    return samples if native_rate else resample(samples, rate)


def has_clipped_plateau(samples, stream):
    import numpy as np

    bits = int(stream.get('bits_per_raw_sample', 0)) or int(stream.get('bits_per_sample', 0))
    step = 2. ** (1 - bits) if bits and not stream['codec_name'].startswith('pcm_f') else 0.
    positive_rail = np.float32(1 - step)
    at_rail = (samples[:-3] == positive_rail) | (samples[:-3] == -1.)
    same = samples[1:] == samples[:-1]
    flat = at_rail & same[:-2] & same[1:-1] & same[2:]
    if not np.any(flat):
        return False

    # Quantization can hold a smooth peak at the rail. Look for an abrupt
    # transition or a steep shoulder relative to the plateau's duration.
    step = max(step, 2. ** -24)
    for channel, plateaus in zip(samples.T, flat.T, strict=True):
        edges = np.flatnonzero(np.diff(plateaus, prepend=False, append=False))
        start, stop = edges[::2], edges[1::2] + 3
        if np.any((start == 0) & (stop == len(channel))):
            return True
        rail = channel[start]
        before = np.abs(rail - channel[np.maximum(0, start - 1)])
        after = np.abs(rail - channel[np.minimum(len(channel) - 1, stop)])
        if np.any((before > step) | (after > step)):
            return True
        shoulder = (stop - start) // 4
        before = np.abs(rail - channel[np.maximum(0, start - shoulder)])
        after = np.abs(rail - channel[np.minimum(len(channel) - 1, stop + shoulder - 1)])
        if np.any((before > 3 * step) | (after > 3 * step)):
            return True
    return False


def resample(samples, rate):
    from scipy import signal

    if rate == FS:
        return samples
    divisor = math.gcd(rate, FS)
    return signal.resample_poly(samples, FS // divisor, rate // divisor, axis=0)


def replay_comparison(submitted, rerendered):
    import numpy as np

    result = {'frames_submitted': len(submitted), 'frames_rerendered': len(rerendered)}
    if submitted.shape != rerendered.shape:
        return {**result, 'matches': False}
    residual = submitted - rerendered
    peak = float(np.max(np.abs(residual)))
    rms = float(np.sqrt(np.mean(np.square(residual), dtype=np.float64)))
    return {**result, 'peak_error': peak, 'rms_error': rms,
            'matches': peak <= PCM_PEAK_TOLERANCE and rms <= PCM_RMS_TOLERANCE}


def full_song_windows(duration, window_seconds):
    return [(start, min(start + window_seconds, duration))
            for start in range(0, math.ceil(duration), window_seconds)]


def window_rms(samples):
    import numpy as np

    # Measure signal power after removing each channel's own mean.
    return float(np.sqrt(np.var(samples, axis=0, dtype=np.float64).mean()))


def slice_audio(audio, start, stop):
    import numpy as np

    first, last = round(start*FS), round(stop*FS)
    block = audio[first:last]
    if len(block) == last - first:
        return block
    return np.pad(block, ((0, last - first - len(block)), (0, 0)))


@lru_cache(maxsize=2)
def bands(size):
    import numpy as np
    from scipy.sparse import csr_matrix

    # Triangular power bands spaced in mel, measured at both STFT resolutions.
    hz = np.fft.rfftfreq(size,1/FS)
    mel = lambda f: 2595*np.log10(1+f/700)
    edges = 700*(10**(np.linspace(mel(30),mel(10000),50)/2595)-1)
    rise = (hz[None,:]-edges[:-2,None])/np.diff(edges)[:-1,None]
    fall = (edges[2:,None]-hz[None,:])/np.diff(edges)[1:,None]
    return csr_matrix(np.maximum(0,np.minimum(rise,fall)))


def stereo_band_power(samples):
    import numpy as np
    from scipy import signal

    size = 2048
    if len(samples) < size:
        samples = np.pad(samples, ((0, size - len(samples)), (0, 0)))
    _, _, spectrum = signal.stft(samples.T, FS, nperseg=size, noverlap=size-HOP)
    return np.stack([bands(size) @ abs(channel)**2 for channel in spectrum])


def mix_voice_masks(root, starts_and_stops, load):
    import numpy as np

    power_by_window = [[] for _ in starts_and_stops]
    for track in TRACKS:
        dry = load(root / 'stems' / f'{track}.flac')
        for power, (start, stop) in zip(power_by_window, starts_and_stops):
            power.append(stereo_band_power(slice_audio(dry, start, stop)[:, :1])[0])
    masks = []
    for power in power_by_window:
        power = np.stack(power)
        dominance = power > .5*power.sum(axis=0)
        audible = power >= .03*power.max(axis=(1,2), keepdims=True)
        masks.append(np.where(dominance & audible, power, 0))
    return masks


def mix_measurements(before, after, voice_masks):
    import numpy as np

    reference = before.sum(axis=0)
    candidate = after.sum(axis=0)
    reference_image = (before[1]-before[0])/np.maximum(reference, 1.e-18)
    candidate_image = (after[1]-after[0])/np.maximum(candidate, 1.e-18)
    reference_width = np.sum(reference*reference_image**2)
    candidate_width = np.sum(reference*candidate_image**2)
    signed_match = np.sum(reference*reference_image*candidate_image)
    stereo = max(0., signed_match/max(reference_width, candidate_width, 1.e-18))

    mask_power = voice_masks.sum(axis=(1,2))
    active = mask_power > 0
    weights = voice_masks[active]/mask_power[active,None,None]
    reference_levels = np.sum(weights*(reference/reference.sum()), axis=(1,2))
    candidate_levels = np.sum(weights*(candidate/candidate.sum()), axis=(1,2))
    difference_db = 10*np.log10(np.maximum(1.e-6, candidate_levels/reference_levels))
    balance = float(np.exp(-(difference_db/6)**2).min(initial=1.))
    return .60+.40*stereo, .60+.40*balance


def similarity(reference, reference_features, candidate, stereo_ref=None, voice_masks=None):
    import numpy as np
    import audio_metrics as ale_audio

    if np.array_equal(reference, candidate):
        return {'value': 1., **dict.fromkeys(MIX_COMPONENTS, 1.)} if stereo_ref is not None else {'value': 1.}
    candidate_features = ale_audio.features(candidate, FS, frames=len(reference))
    result = ale_audio.compare_features(reference_features, candidate_features)
    if result['route'] == 'silent_candidate':
        return dict.fromkeys(('value', *MIX_COMPONENTS) if stereo_ref is not None else ('value',), 0.)
    gain_db = 20 * math.log10(window_rms(candidate) / window_rms(reference))
    level_match = math.exp(-(gain_db / 12)**2)
    if stereo_ref is None:
        return {'value': level_match * result['score']}
    spectrum = math.exp(-(result['spectral_db'] / ale_audio.SPECTRAL_SCALE_DB)**2)
    dynamics = math.exp(-(result['envelope_error'] / ale_audio.ENVELOPE_SCALE)**2)
    image, balance = mix_measurements(stereo_ref, stereo_band_power(candidate), voice_masks)
    return {'value': level_match * min(result['score'], image, balance), 'spectrum': spectrum,
            'dynamics': dynamics, 'stereo_image': image, 'part_balance': balance}


def compare_windows(reference, delivered, rerendered, windows, quiet_db, mix_masks=None):
    import audio_metrics as ale_audio

    reference_levels = [window_rms(slice_audio(reference, start, stop)) for start, stop in windows]
    quiet_floor = max(reference_levels) * 10 ** (quiet_db / 20)
    keys = ('value', *MIX_COMPONENTS) if mix_masks is not None else ('value',)
    slices = []
    for i, ((start, stop), reference_rms) in enumerate(zip(windows, reference_levels, strict=True)):
        seconds = stop - start
        fixed = slice_audio(reference, start, stop)
        candidates = [slice_audio(wav, start, stop) for wav in (delivered, rerendered)]
        levels = [window_rms(block) for block in candidates]
        features = (ale_audio.features(fixed, FS, frames=len(fixed))
                    if reference_rms > quiet_floor else None)
        if features is None:
            # Silence earns no similarity credit. Audible excess adds a proportional penalty.
            def excess(level):
                return 1 - quiet_floor / level if level > quiet_floor else 0.

            a, b = [dict.fromkeys(keys, 0.)] * 2
            weight_a, weight_b = (seconds * excess(level) for level in levels)
        else:
            stereo_ref = stereo_band_power(fixed) if mix_masks is not None else None
            mask = mix_masks[i] if mix_masks is not None else None
            def score(block, level):
                if level <= quiet_floor:
                    return dict.fromkeys(keys, 0.)
                return similarity(fixed, features, block, stereo_ref, mask)

            a = score(candidates[0], levels[0])
            b = a if delivered is rerendered else score(candidates[1], levels[1])
            weight_a = weight_b = seconds
        paired = {key: min(a[key], b[key]) for key in keys}
        entry = {'seconds': [start, stop], 'reference_active': features is not None,
                 'submitted': a['value'], 'rerendered': b['value'], 'value': paired['value'],
                 'weight_seconds': max(weight_a, weight_b)}
        if mix_masks is not None:
            entry['components'] = {key: {'submitted': a[key], 'rerendered': b[key], 'value': paired[key]}
                                   for key in MIX_COMPONENTS}
        slices.append((entry, weight_a, weight_b))

    weight = math.fsum(row['weight_seconds'] for row, _, _ in slices)
    summary = {'value': math.fsum(row['value'] * row['weight_seconds'] for row, _, _ in slices) / weight,
               'windows': [row for row, _, _ in slices]}
    if mix_masks is not None:
        for index, route in enumerate(('submitted', 'rerendered'), start=1):
            summary[route] = math.fsum(item[0][route] * item[index] for item in slices) / math.fsum(
                item[index] for item in slices)
        summary['components'] = {
            key: math.fsum(row['components'][key]['value'] * row['weight_seconds'] for row, _, _ in slices) / weight
            for key in MIX_COMPONENTS}
    return summary


def parse_state(path):
    result = {'tracks': [], 'tempo': [], 'version': 1}
    track = None
    for line in path.read_text(encoding='utf-8').split('\n'):
        if not line:
            continue
        typ, *row = line.split('\t')
        if typ == 'state':
            result['version'] = int(row[0])
        elif typ == 'master':
            result['master'] = tuple(map(float, row))
        elif typ == 'tempo':
            result['tempo'].append(tuple(map(float, row)))
        elif typ == 'track':
            name, channels, direct, *engine = row
            track = {
                'channels': int(channels), 'direct': int(direct),
                'events': [], 'sends': [], 'fx': [], 'audio_take': False,
            }
            result['tracks'].append((name, track))
            if engine:
                muted, gain, solo, parent, offset, width, play_offset = engine
                track.update(muted=bool(int(muted)), gain=float(gain), solo=int(solo),
                             parent=parent, main_channels=(int(offset), int(width)),
                             play_offset=float(play_offset))
        elif track is None:
            raise ValueError(f'Unexpected project state record {typ}')
        elif typ == 'event':
            time, message, *tag = row
            track['events'].append((float(time), bytes.fromhex(message), tag == ['keyswitch']))
        elif typ == 'send':
            dest, source, target, midi, mode, *engine = row
            muted, gain = (int(engine[0]), float(engine[1])) if engine else (0, 1.)
            track['sends'].append(((dest, int(source), int(target), int(midi), int(mode)), muted, gain))
        elif typ == 'fx':
            track['fx'].append(tuple(row))
        elif typ == 'audio_take':
            track['audio_take'] = True
        elif typ != 'item':
            raise ValueError(f'Unknown project state record {typ}')
    return result


def is_note(message):
    return message[0] & 0xf0 in (0x80, 0x90)


def is_key_signature(message):
    return message.startswith(b'\xff\x59')


def compare_midi(name, original, played):
    problems = []
    # Sort by time only, preserving readback order among simultaneous messages.
    # A keyswitch take may add notes; its other events still participate.
    expected = sorted(((time, message) for time, message, _ in original), key=lambda event: event[0])
    changes = iter(sorted(((time, message) for time, message, keyswitch in played
                           if not (keyswitch and is_note(message))), key=lambda event: event[0]))
    for time, message in expected:
        for played_time, candidate in changes:
            if candidate == message and abs(played_time - time) <= EXACT_TIME:
                break
            if is_note(candidate) or is_key_signature(candidate):
                problems.append(f'{name}: unmarked new note or key-signature event')
        else:
            problems.append(f'{name}: original MIDI event sequence changed at {time:.6f}')
            break
    if any(is_note(message) or is_key_signature(message) for _, message in changes):
        problems.append(f'{name}: unmarked new note or key-signature event')
    return problems


def compare_fx(name, before, after):
    problems = []
    placeholders = [fx for fx in before if 'Missing_' in fx[0] and fx[1] == '1']
    replacements = [fx for fx in after if 'Missing_' not in fx[0] and fx[4:6] == ('1', '1')]
    if len(replacements) < len(placeholders) or any('Missing_' in fx[0] and fx[1] == '1' for fx in after):
        problems.append(f'{name}: active placeholder was not replaced with a working, enabled and online plug-in')
    if any(fx[1] == '0' and not any(new[:2] == fx[:2] and new[3] == fx[3] and new[6] == '0'
                                    for new in after) for fx in before):
        problems.append(f'{name}: bypassed insert changed')
    return problems


def compare_state(before, after):
    if after['version'] != 2 or 'master' not in after:
        return ['Engineering state requires fresh REAPER readback (TSV version 2)']

    problems = []
    old_tempo, new_tempo = before['tempo'], after['tempo']
    if len(old_tempo) != len(new_tempo) or any(
            abs(old[0] - new[0]) > EXACT_TIME or any(abs(x - y) > 1.e-7 for x, y in zip(old[1:], new[1:]))
            for old, new in zip(old_tempo, new_tempo)):
        problems.append('Tempo or time signatures changed')

    mute, gain, rate = after['master']
    if mute or gain <= 0:
        problems.append('Master track is silent')
    if abs(rate - 1.) > 1.e-7:
        problems.append('Project playback rate changed')
    original_tracks = dict(before['tracks'])
    played_tracks = {}
    for name, track in after['tracks']:
        # Only the handoff tracks need an unambiguous match by name.
        if name in original_tracks:
            if name in played_tracks:
                problems.append(f'{name}: duplicate original track name')
            played_tracks[name] = track
        if track['solo'] > 0:
            problems.append('Project playback has soloed tracks')
        if track['audio_take']:
            problems.append(f'{name}: non-MIDI media take')
        problems.extend(compare_midi(name, original_tracks.get(name, {'events': []})['events'], track['events']))

    for name, original in original_tracks.items():
        track = played_tracks.get(name)
        if track is None:
            problems.append(f'{name}: missing track')
            continue
        required = Counter(send for send, _, _ in original['sends'])
        preserved = Counter(send for send, muted, gain in track['sends']
                            if not muted and (send[1] < 0 or gain > 0))
        if (original['channels'] > track['channels'] or original['direct'] != track['direct']
                or required - preserved or (track['direct'] and
                    (track['parent'] or track['main_channels'] not in ((0, 0), (0, 2))))):
            problems.append(f'{name}: missing, silenced or changed original routing')
        if track['muted']:
            problems.append(f'{name}: original track is muted')
        if track['play_offset']:
            problems.append(f'{name}: original track has a playback offset')
        if track['gain'] <= 0 and (track['direct'] or any(send[1] >= 0 and send[4] == 0 for send in required)):
            problems.append(f'{name}: original audio path is silent')
        problems.extend(compare_fx(name, original['fx'], track['fx']))
    return sorted(set(problems))


class JsonObject(list):
    """Keep the source order and repeated names until the fragment rows are checked."""


def in_order_ids(submitted, expected):
    """Keep a longest subsequence, preferring earlier issued IDs on ties."""
    ranks = {record_id: rank for rank, record_id in enumerate(expected)}
    paths = []
    for record_id in submitted:
        rank = ranks[record_id]
        prefix = min((path for path in paths if path[-1] < rank),
                     key=lambda path: (-len(path), path), default=())
        paths.append((*prefix, rank))
    best = min(paths, key=lambda path: (-len(path), path), default=())
    return {expected[rank] for rank in best}


def location_score(answers, submitted, duration):
    if not isinstance(submitted, JsonObject):
        raise ValueError('score_map.json must be an object')
    expected = sorted(answers)
    counts = Counter(key for key, _ in submitted)
    extras = sorted(counts.keys() - answers.keys())
    duplicate = sorted(key for key in expected if counts[key] > 1)
    actual = {key: row for key, row in submitted if key in answers and counts[key] == 1}
    good = dict.fromkeys(expected, False)
    for key, reference in answers.items():
        row = actual.get(key)
        if not isinstance(row, JsonObject):
            continue
        item = dict(row)
        if len(item) != len(row) or item.get('track_id') != reference['track_id']:
            continue
        if reference['track_id'] == 'unused':
            good[key] = set(item) == {'track_id'}
            continue
        if set(item) != {'track_id', 'start_sec'}:
            continue
        onset = item['start_sec']
        start = reference['start_sec']
        good[key] = (type(onset) in (int, float) and 0 <= onset <= duration
                     and start - ONSET_TOLERANCE <= onset <= start + ONSET_TOLERANCE)
    correct = [key for key in actual if good[key]]
    creditable = in_order_ids(correct, expected)
    wrong_order = sorted(set(correct) - creditable)
    good = {key: key in creditable for key in expected}
    extra_count = sum(counts[key] for key in extras)
    issues = {'missing': [key for key in expected if key not in counts],
              'duplicate': duplicate, 'out_of_order': wrong_order, 'unexpected': extras,
              'unexpected_count': extra_count}
    return max(0, len(creditable) - extra_count) / len(answers), good, issues


def check_project_file(path):
    with path.open('rb') as project:
        header = project.readline().removeprefix(b'\xef\xbb\xbf').strip()
        if not header.startswith(b'<REAPER_PROJECT '):
            raise ValueError('Expected a REAPER_PROJECT root')
        depth = 1
        for line in project:
            row = line.strip()
            if not row:
                continue
            if depth == 0:
                raise ValueError('Unexpected content after the REAPER_PROJECT root')
            if row.startswith(b'<'):
                depth += 1
            elif row == b'>':
                depth -= 1
        if depth:
            raise ValueError('Unclosed REAPER project chunk')


def invalid_json_constant(token):
    raise ValueError(f'Invalid JSON number {token}')


def summarize_measurements(audio, file_failures, engineering_failures, map_failure, fragments, map_score, map_issues):
    track_values = [audio.get(track, {}).get('value', 0.) for track in TRACKS]
    track_minimum = min(track_values)
    stems = math.fsum(track_values) / COUNT
    mix = audio.get('mix', {}).get('value', 0.)
    gates = {'files': not file_failures, 'engineering': not engineering_failures,
             'score_map_readable': map_failure is None}
    total = .70 * stems + .15 * mix + .15 * map_score if all(gates.values()) else 0.
    return {'total': total, 'audio_metric': ACOUSTIC_METRIC,
            'gate_failures': file_failures + engineering_failures, 'hard_gates': gates,
            'file_gate_failures': file_failures, 'map_issues': map_issues,
            'stems': stems, 'mix': mix, 'score_map': map_score,
            'mix_components': audio.get('mix', {}).get('components', dict.fromkeys(MIX_COMPONENTS, 0.)),
            'track_minimum': track_minimum, 'fragments': fragments, 'audio': audio}


def submitted_documents(submitted, answers, duration):
    file_failures = []
    map_failure, map_issues = None, {}
    try:
        map_text = (submitted / 'score_map.json').read_text(encoding='utf-8-sig')
        # The only numeric field is a time in seconds. Even arbitrarily long
        # integers can be checked against the duration without building an int.
        rows = json.loads(map_text, object_pairs_hook=JsonObject, parse_int=float,
                          parse_constant=invalid_json_constant)
        map_score, fragments, map_issues = location_score(answers, rows, duration)
    except (OSError, ValueError) as exc:
        map_failure = f'Missing or unreadable score_map.json: {exc}'
        file_failures.append(map_failure)
        map_score, fragments = 0., dict.fromkeys(sorted(answers), False)

    try:
        check_project_file(submitted / 'restored.rpp')
    except (OSError, ValueError) as exc:
        file_failures.append(f'Missing or invalid restored.rpp: {exc}')
    return file_failures, map_failure, fragments, map_score, map_issues


def grade(root, submitted, rerender, ffmpeg, ffprobe, *, documents=None):
    recipe = json.loads((root / 'scoring.json').read_text())
    duration = recipe['duration']
    windows = full_song_windows(duration, recipe['window_seconds'])
    quiet_db = recipe['quiet_relative_db']
    if documents is None:
        answers = json.loads((root / 'score_map.json').read_text())
        documents = submitted_documents(submitted, answers, duration)
    file_failures, map_failure, fragments, map_score, map_issues = documents
    engineering_failures = []
    state = parse_state(rerender / 'readback.tsv')
    if state['version'] != 2 or 'master' not in state:
        raise ValueError('Isolated replay requires fresh REAPER state (TSV version 2)')
    engineering_failures.extend(compare_state(parse_state(root / 'handoff.tsv'), state))

    file_errors = (OSError, RuntimeError, ValueError, TypeError, KeyError, subprocess.CalledProcessError)
    summary = {}
    load = lambda path: read_audio(path, ffmpeg, ffprobe, duration)
    for track in [*TRACKS, 'mix']:
        mix = track == 'mix'
        relative = 'mix.wav' if mix else f'stems/{track}.wav'
        waveforms, issues = [], []
        for label, folder, failures in (('Submission', submitted, file_failures),
                                        ('Re-render', rerender, engineering_failures)):
            try:
                waveforms.append(read_audio(folder / relative, ffmpeg, ffprobe, duration, native_rate=True))
            except file_errors as exc:
                issues.append(f'{label}: {exc}')
                failures.append(f'{label}: missing or invalid {relative}')
        if issues:
            summary[track] = {'value': 0., 'issue': ' | '.join(issues)}
            continue
        reproduction = replay_comparison(*waveforms)
        if not reproduction['matches']:
            engineering_failures.append(f'Isolated re-render does not reproduce {relative}')
        a = resample(waveforms[0], 44100)
        b = a if reproduction.get('peak_error') == 0 else resample(waveforms[1], 44100)
        del waveforms
        reference = root / 'reference_mix.flac' if mix else root / 'stems' / f'{track}.flac'
        masks = mix_voice_masks(root, windows, load) if mix else None
        summary[track] = {**compare_windows(load(reference), a, b, windows, quiet_db, masks), 'reproduction': reproduction}
    return summarize_measurements(summary, file_failures, engineering_failures, map_failure,
                                  fragments, map_score, map_issues)
