"""Offline REAPER worker. Invoked in an isolated verifier container."""
import argparse
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET

import numpy as np
import soundfile as sf

if __package__:
    from .aac_replay import direct_aac_export
else:
    from aac_replay import direct_aac_export

SUBMISSION = Path('/relocated/submission')
OUTPUT = Path('/evidence')
FPS = 24
RATE = 48000


def record(name, value):
    (OUTPUT / name).write_text(json.dumps(value, indent=2, allow_nan=False) + '\n', encoding='utf8')


def lua_string(value):
    value = str(value)
    delim = '='
    while f']{delim}]' in value:
        delim += '='
    return f'[{delim}[{value}]{delim}]'


INSPECT = r'''
local f = assert(io.open(output .. '/inspection.tsv', 'w'))
local function clean(s) return (s:gsub('[\r\n\t]', ' ')) end
local function emit(...) local t={...}; for i,v in ipairs(t) do t[i]=tostring(v) end; f:write(table.concat(t,'\t')..'\n') end
for ti=0,reaper.CountTracks(0)-1 do
  local tr=reaper.GetTrack(0,ti)
  local _,name=reaper.GetTrackName(tr,'')
  emit('track',ti,clean(name),reaper.TrackFX_GetCount(tr))
  for ii=0,reaper.CountTrackMediaItems(tr)-1 do
    local item=reaper.GetTrackMediaItem(tr,ii)
    local take=reaper.GetActiveTake(item)
    if take then
      local path=reaper.GetMediaSourceFileName(reaper.GetMediaItemTake_Source(take),'')
      local function iv(key) return reaper.GetMediaItemInfo_Value(item,key) end
      local function tv(key) return reaper.GetMediaItemTakeInfo_Value(take,key) end
      emit('item',ti,iv('D_POSITION'),iv('D_LENGTH'),clean(path))
      emit('item_properties',ti,ii,tv('D_STARTOFFS'),tv('D_PLAYRATE'),tv('D_PITCH'),tv('B_PPITCH'),iv('D_VOL'),tv('D_VOL'),reaper.GetMediaTrackInfo_Value(tr,'D_VOL'),iv('D_FADEINLEN'),iv('D_FADEOUTLEN'),iv('C_FADEINSHAPE'),iv('C_FADEOUTSHAPE'),iv('B_LOOPSRC'))
      emit('item_state',ti,ii,iv('B_MUTE'))
    end
  end
end
f:close()
'''

RENDER = r'''
local function render_file(name, start_at, end_at, rate, channels)
  reaper.GetSetProjectInfo(0,'RENDER_SRATE',rate or 48000,true)
  reaper.GetSetProjectInfo(0,'RENDER_CHANNELS',channels or 2,true)
  reaper.GetSetProjectInfo(0,'RENDER_SETTINGS',0,true)
  reaper.GetSetProjectInfo(0,'RENDER_BOUNDSFLAG',0,true)
  reaper.GetSetProjectInfo(0,'RENDER_STARTPOS',start_at,true)
  reaper.GetSetProjectInfo(0,'RENDER_ENDPOS',end_at,true)
  reaper.GetSetProjectInfo(0,'RENDER_TAILFLAG',0,true)
  reaper.GetSetProjectInfo(0,'RENDER_NORMALIZE',0,true)
  reaper.GetSetProjectInfo_String(0,'RENDER_FORMAT','evaw',true)
  reaper.GetSetProjectInfo_String(0,'RENDER_FORMAT2','',true)
  reaper.GetSetProjectInfo_String(0,'RENDER_FILE',output,true)
  reaper.GetSetProjectInfo_String(0,'RENDER_PATTERN',name,true)
  reaper.Main_OnCommand(41824,0)
end
'''


class BadSubmission(ValueError):
    pass


def native(project, folder, actions, timeout=600):
    folder.mkdir()
    done = folder / 'complete'
    with tempfile.TemporaryDirectory(prefix='omniale-reaper-') as name:
        temp = Path(name)
        ini = temp / 'reaper.ini'
        ini.write_text('[REAPER]\nlinux_audio_mode=3\n', encoding='ascii')
        lua = temp / 'verify.lua'
        lua.write_text(f'local output = {lua_string(folder)}\nlocal done = {lua_string(done)}\n'
                       f'reaper.Main_openProject({lua_string(project)})\n{RENDER}\n{actions}\n'
                       "local f = assert(io.open(done, 'w')); f:close()\nreaper.Main_OnCommand(40004,0)\n", encoding='utf8')
        argv = ['xvfb-run', '-a', 'reaper', '-newinst', '-nosplash', '-cfgfile', str(ini), str(lua)]
        with (folder / 'reaper.log').open('wb') as log:
            process = subprocess.Popen(argv, stdout=log, stderr=subprocess.STDOUT,
                                       env={**os.environ, 'HOME': str(temp)}, start_new_session=True)
            try:
                until = time.monotonic() + timeout
                while not done.exists() and process.poll() is None and time.monotonic() < until:
                    time.sleep(.2)
                if not done.exists():
                    raise RuntimeError('REAPER did not complete. See native render log.')
            finally:
                if process.poll() is None:
                    os.killpg(process.pid, signal.SIGTERM)
                    try:
                        process.wait(10)
                    except subprocess.TimeoutExpired:
                        os.killpg(process.pid, signal.SIGKILL)
                        process.wait()


def load_wav(path):
    if not path.is_file():
        raise BadSubmission(f'No REAPER render created for {path.name}')
    audio, rate = sf.read(path, dtype='float32', always_2d=True)
    if rate != RATE or audio.shape[1] != 2 or not np.isfinite(audio).all():
        raise BadSubmission(f'Expected finite stereo 48 kHz audio in {path.name}')
    return audio


def audio_from_video(path):
    raw = subprocess.check_output(['ffmpeg', '-nostdin', '-v', 'error', '-i', str(path), '-vn',
                                   '-ac', '2', '-ar', str(RATE), '-f', 'f32le', '-'])
    return np.frombuffer(raw, '<f4').reshape(-1, 2)


def compare(first, second, relative_rms, max_difference=0, *, rate=RATE):
    difference = abs(len(first) - len(second))
    length = min(len(first), len(second))
    if not length or difference > max_difference:
        return {'duration_error_seconds': difference / rate, 'passed': False, 'reason': 'duration_mismatch'}
    if not np.isfinite(first).all() or not np.isfinite(second).all():
        return {'passed': False, 'reason': 'nonfinite_audio'}
    signal = float(np.mean(second[:length] ** 2))
    error = float(np.mean((first[:length] - second[:length]) ** 2))
    rms = (error / max(signal, 1e-12)) ** .5
    return {'duration_error_seconds': difference / rate, 'relative_rms_error': rms,
            'passed': error <= max(1e-10, signal * relative_rms ** 2)}


def first_failed_block(residual, reference, rate, limit):
    n = len(reference)
    block = rate // 20
    starts = np.arange(0, n, block)

    def energy(audio):
        return np.add.reduceat(audio * audio, starts, axis=0, dtype=np.float64)

    noise_floor = np.minimum(block, n-starts)[:, None] * 1e-10
    failed = np.argwhere(energy(residual) > np.maximum(noise_floor, energy(reference) * limit**2))
    return float(starts[failed[0, 0]] / rate) if len(failed) else None


def master_match(render, master, max_difference, *, rate=RATE, max_gain=2.):
    """Keep the direct check. Recover only a single, positive master-level change.

    REAPER's independent render disables export normalization. Do not slide the
    audio or fit separate channels, clips or time windows. Require both the full
    waveform and every 50 ms block of each channel to agree after one scaling.
    """
    report = compare(render, master, .025, max_difference, rate=rate)
    if report['passed'] or 'relative_rms_error' not in report:
        return report
    n = min(len(render), len(master))
    if len(render) != len(master):
        tail = (render if len(render) > n else master)[n:]
        if np.max(np.abs(tail)) > 1e-5:
            return report
    x, y = render[:n], master[:n]
    power = float(np.mean(x * x, dtype=np.float64))
    if power < 1e-8 or not math.isfinite(power):
        return report
    gain = float(np.mean(x * y, dtype=np.float64)) / power
    if not math.isfinite(gain) or not (1/max_gain <= gain <= max_gain):
        return report
    residual = x * gain - y
    error = float(np.mean(residual * residual, dtype=np.float64))
    reference = float(np.mean(y * y, dtype=np.float64))
    report.update(candidate_gain=gain, fitted_relative_rms=math.sqrt(error / max(reference, 1e-12)))
    if reference < 1e-8 or error > reference * .025**2:
        return report
    failed = first_failed_block(residual, y, rate, .05)
    if failed is not None:
        return dict(report, first_failed_s=failed)
    return dict(report, passed=True, mode='constant_master_gain', master_gain=gain)


def inspection(folder, allowed):
    rows = [line.split('\t') for line in (folder / 'inspection.tsv').read_text(encoding='utf8').splitlines()]
    for row in rows:
        if row[0] == 'item':
            path = Path(row[4])
            if not path.resolve().is_relative_to(allowed) or not path.is_file():
                raise BadSubmission(f'Project media is missing or outside the delivery: {path.name}')
    return rows


def check_source_paths(project):
    # Fail before invoking REAPER if an archived project links to absent sources.
    for line in project.read_text(encoding='utf-8-sig', errors='replace').splitlines():
        match = re.match(r'^\s*FILE\s+(?:"([^"]+)"|(\S+))', line)
        if match:
            value = (match[1] or match[2]).replace('\\', '/')
            path = (project.parent / value).resolve()
            if Path(value).is_absolute() or re.match(r'^\w:/', value) or not path.is_relative_to(SUBMISSION) or not path.is_file():
                raise BadSubmission(f'Unresolved or nonportable project media: {Path(value).name}')


def check_picture(actual, locked, seconds, *, diagnostics=None):
    def frames(path):
        data = subprocess.check_output(['ffmpeg', '-nostdin', '-v', 'error', '-threads', '2', '-i', str(path),
            '-an', '-vf', 'fps=4,scale=64:36:flags=area,format=gray', '-threads', '2', '-f', 'rawvideo', '-'])
        return np.frombuffer(data, np.uint8).reshape(-1, 64 * 36).astype(np.float32)
    submitted, original = frames(actual), frames(locked)
    if diagnostics is not None:
        diagnostics.update(samples_per_second=4, submitted_samples=len(submitted), locked_samples=len(original))
    size = min(len(submitted), len(original))
    if not size or len(original) < int(seconds * 4) - 1 or abs(len(submitted) - len(original)) > 1:
        if diagnostics is not None:
            diagnostics['reason'] = 'picture_duration_mismatch'
        return False
    errors = np.abs(submitted[:size] - original[:size]).mean(axis=1)
    passed = bool((errors <= 7).mean() >= .995)
    if diagnostics is not None:
        failures = np.flatnonzero(errors > 7)
        diagnostics.update(compared_samples=size, failed_samples=len(failures),
                           first_differences_s=(failures[:10] / 4).tolist(), max_frame_mae=float(errors.max()))
        if not passed:
            diagnostics['reason'] = 'picture_content_mismatch'
    return passed


def music():
    seconds = 4633 / FPS
    project = SUBMISSION / 'project/film.RPP'
    check_source_paths(project)
    folder = OUTPUT / 'native'
    native(project, folder, INSPECT + f'\nrender_file("film", 0, {seconds})\n')
    # Relative links such as ../media/theme.wav travel with the submission too.
    # The host still checks every music source against the organizer's pool.
    rows = inspection(folder, SUBMISSION)
    match = master_match(load_wav(folder / 'film.wav'), load_wav(SUBMISSION / 'film-music.wav'), RATE // FPS)
    reason = '' if match['passed'] else 'REAPER replay differs from film-music.wav'
    return {'pass': match['passed'], 'reason': reason, 'matches': {'film': match}, 'errors': [], 'projects': [{
        'project': 'project/film.RPP', 'all_media_exist': True, 'audio_in_submission': True,
        'audio_in_project': all(Path(row[4]).resolve().is_relative_to(project.parent)
                                for row in rows if row[0] == 'item'),
        'tracks_and_items': rows}]}


def event_groups(rows, events):
    tracks = {int(row[1]): row[2] for row in rows if row[0] == 'track'}
    groups = {}
    for index, row in enumerate(rows):
        if row[0] != 'item' or float(rows[index + 2][-1]) != 0.0:
            continue
        _, track, start, length, source = row
        start, length, track = float(start), float(length), int(track)
        end = start + length
        if length <= 0 or not source or Path(source).suffix.lower() in {'.mp4', '.mov', '.mkv', '.webm', '.avi'}:
            continue
        item_index = int(rows[index+1][2])
        ambient = bool(re.search(r'\b(?:ambience|ambiance|AMB)\b', tracks[track], re.I))
        choices = []
        for event in events:
            spans = event['v1_intervals_s']
            overlap = sum(max(0., min(hi, end) - max(lo, start)) for lo, hi in spans)
            width = sum(hi - lo for lo, hi in spans)
            if overlap < .02 or (ambient and event.get('category') != 'environment'):
                continue
            ratio = overlap / (length + width - overlap)
            # Long background beds only enter an event if they actually align with it.
            if ratio >= .07:
                choices.append((ratio, overlap, event['id']))
        if choices:
            event_id = max(choices)[2]
            groups.setdefault(event_id, []).append((track, item_index, start, end))
    return groups


def render_events(project, groups, output_stems, mixed, master_gain=1.):
    actions = [r'''
local original={}
for i=0,reaper.CountMediaItems(0)-1 do
  local item=reaper.GetMediaItem(0,i)
  original[item]=reaper.GetMediaItemInfo_Value(item,'B_MUTE')
end
local function subset(keys)
  for item,mute in pairs(original) do reaper.SetMediaItemInfo_Value(item,'B_MUTE',1) end
  for _,key in ipairs(keys) do
    local track=reaper.GetTrack(0,key[1])
    local item=reaper.GetTrackMediaItem(track,key[2])
    reaper.SetMediaItemInfo_Value(item,'B_MUTE',original[item])
  end
end
''']
    windows = {}
    for identifier, items in groups.items():
        # Full item extents, not GT bounds. Leave an audible tail around effects.
        # REAPER stores custom render bounds with millisecond precision.
        samples_per_ms = RATE // 1000
        start_ms = max(0, math.floor((min(x[2] for x in items) - .25) * 1000))
        end_ms = math.ceil((max(x[3] for x in items) + 1) * 1000)
        first = start_ms * samples_per_ms
        # Native bounds use whole milliseconds, even if the submitted WAV
        # ends in a permitted fractional millisecond of padding.
        last = min(math.ceil(len(mixed) / samples_per_ms), end_ms) * samples_per_ms
        if first >= last:
            continue
        windows[identifier] = (first, last)
        indices = ','.join('{%d,%d}' % (track, item) for track, item, _, _ in items)
        actions.append(f'subset({{{indices}}})\nrender_file({lua_string(identifier)}, {first/RATE:.3f}, {last/RATE:.3f})')
    folder = OUTPUT / 'native-events'
    if windows:
        native(project, folder, '\n'.join(actions), timeout=2400)
    residual = mixed.copy()
    for identifier, (first, last) in windows.items():
        clip = load_wav(folder / (identifier + '.wav'))
        target_count = last - first
        if abs(len(clip) - target_count) > 2:
            raise BadSubmission(f'Event render length differs for {identifier}')
        count = min(target_count, len(clip), len(mixed) - first)
        if not np.any(clip[:count]):
            continue
        channel = np.zeros_like(mixed)
        channel[first:first+count] = clip[:count] * master_gain
        residual -= channel
        sf.write(output_stems / (identifier + '.wav'), channel, RATE, subtype='FLOAT')
    return residual


def foley_master_check(native_mix, delivered):
    # Some exports pad the last video frame with silence. Never slide the audio,
    # remove non-silent samples, or normalize individual events.
    delta = abs(len(native_mix) - len(delivered))
    allowed = 2
    if 2 < delta <= RATE // 24:
        longer = native_mix if len(native_mix) > len(delivered) else delivered
        if np.max(np.abs(longer[-delta:])) <= 1e-5:
            allowed = delta
    report = master_match(native_mix, delivered, allowed)
    report['silent_padding_samples'] = allowed if allowed > 2 else 0
    return report


def stem_sum_match(version, task, delivered):
    # A constant export-level adjustment is not enough on its own: the named
    # stems must independently sum to the delivered master at its actual level.
    special = 'MECH' if task == 'action_scene_foley' else 'CREATURE'
    total = np.zeros_like(delivered)
    for stem in ('AMB', 'FOLEY_HUMAN', 'FOLEY_PROPS', special, 'SFX'):
        track = load_wav(version / 'stems' / (stem + '.wav'))
        if len(track) != len(delivered):
            return False
        total += track
    return compare(total, delivered, .003)['passed']


def mismatch_details(actual, master, tolerance):
    """Unshifted diagnostics only; never change a pass/fail decision."""
    def describe(data):
        pcm = np.ascontiguousarray(data, dtype='<f4')
        return {'frames': len(data), 'f32le_sha256': sha256(pcm.reshape(-1)).hexdigest()}
    result = {'actual': describe(actual), 'mix': describe(master)}
    n = min(len(actual), len(master))
    if n and np.isfinite(actual).all() and np.isfinite(master).all():
        result['channel_relative_rms'] = [compare(actual[:n, c], master[:n, c], tolerance)['relative_rms_error']
                                          for c in range(2)]
        result['first_raw_mismatch_s'] = first_failed_block(actual[:n] - master[:n], master[:n], RATE, tolerance)
    return result


def foley(task):
    oracle = json.loads(Path('/reference/oracle.json').read_text(encoding='utf8'))
    seconds = oracle['duration_s']
    picture = Path('/materials') / ('input/picture_v1.mp4' if task == 'action_scene_foley' else 'media/picture_v1.mp4')
    version = SUBMISSION / 'v1'
    project, final = version / 'reaper/session.rpp', version / 'final.mp4'
    check_source_paths(project)
    picture_check = {}
    if not check_picture(final, picture, seconds, diagnostics=picture_check):
        return {'pass': False, 'reason': 'Delivered picture does not match the locked frames',
                'locked_picture': picture_check}
    folder = OUTPUT / 'native'
    native(project, folder, INSPECT + f'\nrender_file("mix",0,{seconds})\n')
    rows = inspection(folder, SUBMISSION)
    delivered, mixed = load_wav(version / 'mix.wav'), load_wav(folder / 'mix.wav')
    replay = foley_master_check(mixed, delivered)
    if 'master_gain' in replay:
        replay['stem_sum_matches'] = stem_sum_match(version, task, delivered)
        if not replay['stem_sum_matches']:
            replay.update(passed=False, reason='stem_sum_mismatch')
    movie_audio = audio_from_video(final)
    soundtrack = compare(movie_audio, delivered, .14, 2048)
    if replay['passed'] and not soundtrack['passed'] and 'relative_rms_error' in soundtrack:
        proof = direct_aac_export(final, version / 'mix.wav')
        if proof:
            soundtrack.update(passed=True, codec_proof=proof)
    comparisons = {'native': replay, 'soundtrack': soundtrack}
    if not all(value['passed'] for value in comparisons.values()):
        if not replay['passed']:
            replay['diagnostics'] = mismatch_details(mixed, delivered, .025)
        if not soundtrack['passed']:
            soundtrack['diagnostics'] = mismatch_details(movie_audio, delivered, .14)
        return {'pass': False, 'reason': 'Audio mismatch: ' + ', '.join(
            k for k, v in comparisons.items() if not v['passed']), 'comparisons': comparisons}
    del movie_audio
    output = OUTPUT / 'verified-replay/v1'
    (output / 'events').mkdir(parents=True)
    shutil.copyfile(final, output / 'final.mp4')
    # Bind the actual submitted master, not a louder pre-normalization render.
    shutil.copyfile(version / 'mix.wav', output / 'mix.wav')
    events = [e for e in oracle['events'] if e.get('v1_intervals_s')]
    groups = event_groups(rows, events)
    residual = render_events(project, groups, output / 'events', delivered, replay.get('master_gain', 1.))
    sf.write(output / 'other.wav', residual, RATE, subtype='FLOAT')
    record('item-attribution.json', groups)
    return {'pass': True, 'comparisons': comparisons}



def require_vocal_media(rows):
    # Voice.wav is a render target, not necessarily an input of the session.
    # inspection() has already checked that every linked file travels with it.
    for index, row in enumerate(rows):
        if row[0] != 'item':
            continue
        _, track, start, length, source = row
        start, length = float(start), float(length)
        state = rows[index + 2]
        if (state[:2] == ['item_state', track] and float(state[-1]) == 0
                and source and length > 0 and start < 30 and start + length > 0):
            return
    raise BadSubmission('Voice.RPP needs an unmuted editable media item in the 30-second render window')


def vocal_replay(project, folder, vocal):
    reference = np.repeat(vocal, 2, axis=1)
    initial = master_match(stereo_pcm(folder / 'voice.wav', 24000), reference, 2, rate=24000, max_gain=4.)
    if initial['passed']:
        return initial
    # A 48 kHz stereo round trip can alter the top octave. Do not downmix that
    # render: reopen the project and actually render in the delivery format.
    mono = OUTPUT / 'native-mono'
    native(project, mono, INSPECT + '\nrender_file("voice", 0, 30, 24000, 1)\n')
    require_vocal_media(inspection(mono, SUBMISSION))
    data, rate = sf.read(mono / 'voice.wav', dtype='float32', always_2d=True)
    if rate != 24000 or data.shape[1] != 1:
        return dict(initial, mono_retry={'passed': False, 'reason': 'unexpected_render_format'})
    retry = master_match(data, vocal, 2, rate=24000, max_gain=4.)
    if retry['passed']:
        return dict(retry, render_format='24000_mono', stereo_attempt=initial)
    return dict(initial, mono_retry=retry)


def stereo_pcm(path, rate):
    raw = subprocess.check_output(['ffmpeg', '-nostdin', '-v', 'error', '-i', str(path),
        '-vn', '-ac', '2', '-ar', str(rate), '-f', 'f32le', '-'])
    return np.frombuffer(raw, '<f4').reshape(-1, 2)


def render_mlt(project, edit, log_path):
    cmd = ['xvfb-run', '-a', 'melt', str(project), '-consumer', f'avformat:{edit}',
           'vcodec=libx264', 'crf=20', 'preset=veryfast', 'acodec=pcm_s24le', 'ar=48000', 'ac=2',
           'f=matroska', 'threads=2', 'real_time=-2']
    with log_path.open('wb') as log:
        status = subprocess.run(cmd, cwd=SUBMISSION, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                timeout=480)
    return status.returncode == 0 and edit.is_file() and edit.stat().st_size > 0


def uses_vocal_source(project):
    try:
        root = ET.parse(project).getroot()
        for node in root.iter():
            if node.tag not in ('producer', 'chain'):
                continue
            for prop in node.findall("property[@name='resource']"):
                source = Path((prop.text or '').strip())
                if (not source.is_absolute() and '..' not in source.parts
                        and (project.parent / source).resolve() == SUBMISSION / 'Voice.wav'):
                    return True
    except (ET.ParseError, OSError, ValueError, RuntimeError):
        return False
    return False


def control_vocal_mlt():
    # The verifier controls the whole graph, including its sole audio input.
    # Render all 750 frames, not a cropped/shifted copy of the submitted audio.
    project = OUTPUT / 'voice-control.mlt'
    project.write_text(f'''<mlt>
<profile width="160" height="90" frame_rate_num="25" frame_rate_den="1" progressive="1"
 sample_aspect_num="1" sample_aspect_den="1" display_aspect_num="16" display_aspect_den="9"/>
<producer id="bg" in="0" out="749"><property name="resource">color:black</property>
 <property name="mlt_service">color</property></producer>
<producer id="v" in="0" out="749"><property name="resource">{SUBMISSION / 'Voice.wav'}</property></producer>
<playlist id="p"><entry producer="v" in="0" out="749"/></playlist>
<tractor in="0" out="749"><track producer="bg" hide="audio"/><track producer="p" hide="video"/></tractor>
</mlt>''', encoding='utf8')
    edit = OUTPUT / 'voice-control.mkv'
    if not render_mlt(project, edit, OUTPUT / 'mlt-control.log'):
        raise RuntimeError('Verifier MLT resampling control failed; see mlt-control.log')
    return stereo_pcm(edit, RATE)


def conversion_match(reference, candidate):
    # The standard direct check uses a global RMS. Demand local agreement as
    # well on this additional route, including the first and last 50 ms.
    proof = master_match(reference, candidate, 0, max_gain=4.)
    if proof['passed'] and 'master_gain' not in proof:
        failed = first_failed_block(reference - candidate, candidate, RATE, .05)
        if failed is not None:
            return dict(proof, passed=False, first_failed_s=failed)
    return proof


def vocal_edit_match(edit, mix, project):
    initial = master_match(edit, mix, RATE * 8 // 100, max_gain=4.)
    if initial['passed'] or 'relative_rms_error' not in initial:
        return initial
    # No lag search. Only the observed 24k mono -> 48k stereo conversion is
    # eligible. Both submitted signals must independently match full references.
    shape = (30 * RATE, 2)
    if edit.shape != shape or mix.shape != shape or not uses_vocal_source(project):
        return initial
    direct = stereo_pcm(SUBMISSION / 'Voice.wav', RATE)
    if direct.shape != shape:
        return initial
    conversion = conversion_match(direct, mix)
    if not conversion['passed']:
        return dict(initial, voice_to_mix=conversion)
    control = control_vocal_mlt()
    delay = 32
    if control.shape != shape or np.max(np.abs(control[:delay])) > 1e-5:
        return dict(initial, control_error='unexpected_mlt_format_or_padding')
    # Prove the filter delay on the verifier's two conversions only. In
    # particular, no samples are discarded from the candidate comparisons.
    latency = master_match(control[delay:], direct[:-delay], 0, max_gain=4.)
    if not latency['passed'] or master_match(control, direct, 0, max_gain=4.)['passed']:
        return dict(initial, control_error='unconfirmed_mlt_resampling_delay')
    proof = conversion_match(control, edit)
    if not proof['passed'] or np.max(np.abs(edit[:delay])) > 1e-5:
        return dict(initial, control_match=proof, control_error='different_mlt_output')
    return dict(proof, mode='verified_mlt_resampling', delay_samples_48000=delay,
                direct_attempt=initial, voice_to_mix=conversion, control_delay=latency)


def voice():
    project = SUBMISSION / 'Voice.RPP'
    check_source_paths(project)
    folder = OUTPUT / 'native'
    native(project, folder, INSPECT + '\nrender_file("voice", 0, 30)\n')
    rows = inspection(folder, SUBMISSION)
    require_vocal_media(rows)
    vocal, rate = sf.read(SUBMISSION / 'Voice.wav', dtype='float32', always_2d=True)
    if rate != 24000 or vocal.shape[1] != 1 or not np.isfinite(vocal).all():
        raise BadSubmission('Voice.wav must be finite mono audio at 24 kHz')
    native_match = vocal_replay(project, folder, vocal)
    if not native_match['passed']:
        return {'pass': False, 'reason': 'Voice.RPP render differs from Voice.wav', 'reaper_audio': native_match}
    edit = OUTPUT / 'Independent.mkv'
    mlt = SUBMISSION / 'Edit.mlt'
    if not render_mlt(mlt, edit, OUTPUT / 'mlt.log'):
        raise BadSubmission('Edit.mlt could not render. See mlt.log')
    try:
        independent = stereo_pcm(edit, RATE)
        picture = check_picture(edit, SUBMISSION / 'Final.mp4', 30)
    except subprocess.CalledProcessError as exc:
        raise BadSubmission('Edit.mlt did not render usable picture and audio') from exc
    edit_match = vocal_edit_match(independent, load_wav(SUBMISSION / 'Mix.wav'), mlt)
    failed = []
    if not edit_match['passed']:
        failed.append('Edit.mlt audio differs from Mix.wav')
    if not picture:
        failed.append('Edit.mlt picture differs from Final.mp4')
    return {'pass': not failed, 'reason': '; '.join(failed), 'reaper_audio': native_match,
            'mlt_audio': edit_match, 'mlt_picture_matches_final': picture}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['music', 'foley', 'voice'])
    parser.add_argument('task')
    args = parser.parse_args()
    try:
        evidence = {'music': music, 'voice': voice, 'foley': lambda: foley(args.task)}[args.mode]()
    except BadSubmission as error:
        evidence = {'pass': False, 'reason': str(error)}
    record({'music': 'native-replay.json', 'voice': 'engineering.json', 'foley': 'replay-gate.json'}[args.mode], evidence)


if __name__ == '__main__':
    main()
