"""Score plot, music fit and edit timing against private reviewed picture labels."""
from collections import defaultdict
from fractions import Fraction
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import argparse
import json
import math
import subprocess
import wave

import numpy as np

from edit_evidence import BIN, SILENT_DB, repeated_items, timing_result, transition_evidence

DURATIONS = {'film': 4633 / 24, 'long': 72, 'short': 24}
STORY_LIMIT = 24
WEIGHT_RATIOS = {'plot': 25, 'music': 24, 'silence': 6, 'timing': 30}
WEIGHTS = {field: Fraction(100 * ratio, sum(WEIGHT_RATIOS.values()))
           for field, ratio in WEIGHT_RATIOS.items()}
STORY_TOLERANCE = .75
RATE = 12000
PHASE_LENGTH = .80
PHASE_MATCH = .60
RUBRIC_VERSION = 'music-locked-picture-full-film-code100-v1'


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def save(path, data):
    path.write_text(json.dumps(data,indent=2,ensure_ascii=False,allow_nan=False)+'\n',encoding='utf8')


def ff(*args):
    return subprocess.check_output(['ffmpeg','-v','error','-threads','2',*map(str,args)],timeout=100)


def pcm(path, channels=1):
    audio = np.frombuffer(ff('-i',path,'-vn','-f','f32le','-ar',RATE,'-ac',channels,'-'), dtype='<f4')
    return audio if channels == 1 else audio.reshape(-1, channels)


def equivalent_video(source,output):
    def metadata(path):
        info=subprocess.check_output(['ffprobe','-v','error','-select_streams','v:0','-show_entries',
                                      'stream=width,height,avg_frame_rate,nb_frames','-of','json',str(path)],timeout=15)
        return json.loads(info)['streams']
    def hashes(path):
        frames=ff('-i',path,'-map','0:v:0','-pix_fmt','yuv420p','-f','framemd5','-').decode()
        return [line.split(',')[-1].strip() for line in frames.splitlines() if not line.startswith('#')]
    return metadata(source)==metadata(output) and hashes(source)==hashes(output)


def rms(signal):
    return float(np.sqrt(np.mean(signal**2))) if len(signal) else 0.


def db(signal):
    return 20*math.log10(max(1e-5,rms(signal)))


def similarity(ref, actual):
    if len(ref)!=len(actual) or rms(ref)<.0005 or rms(actual)<.001:
        return 0.
    ref=ref-np.mean(ref)
    actual=actual-np.mean(actual)
    return abs(float(np.dot(ref,actual)))/max(float(np.linalg.norm(ref)*np.linalg.norm(actual)),1e-12)


def spectral_shape(signal):
    """Compare coarse bands when a pitch-preserving stretch changes waveform phase."""
    if rms(signal)<.001:
        return None
    fft=np.abs(np.fft.rfft(signal*np.hanning(len(signal))))**2
    limits=(80,120,180,265,380,540,760,1050,1450,2000,2750,3800,5000)
    bins=[round(f*len(signal)/RATE) for f in limits]
    shape=np.log10(np.maximum([sum(fft[a:b]) for a,b in zip(bins,bins[1:])],1e-7))
    return shape-np.mean(shape)


def stretched_similarity(source,source_t,out):
    actual=spectral_shape(out)
    if actual is None:
        return 0.
    half=len(out)//2
    scores=[]
    for shift in (-.055,-.025,0,.025,.055):
        at=round((source_t+shift)*RATE)
        if at-half<0 or at+len(out)-half>len(source):
            continue
        expected=spectral_shape(source[at-half:at+len(out)-half])
        if expected is not None:
            scores.append(float(np.dot(expected,actual))/max(float(np.linalg.norm(expected)*np.linalg.norm(actual)),1e-12))
    return max(scores,default=0.)


def silent_pcm_placeholder(path):
    """Accept only nonempty, complete PCM WAVs with digital zero in every channel."""
    if path.suffix.lower() != '.wav':
        return False
    try:
        with path.open('rb') as stream, wave.open(stream, 'rb') as audio:
            width = audio.getsampwidth()
            frames = audio.getnframes()
            if width not in (1, 2, 3, 4) or not frames or not audio.getframerate() or audio.getcomptype() != 'NONE':
                return False
            # No downmix, resampling, floating point floor or mute flag. Require
            # a complete data chunk ending at EOF (no second payload or partial frame).
            stride = width * audio.getnchannels()
            size = path.stat().st_size
            start = stream.tell()
            if start + frames * stride != size:
                return False
            stream.seek(4)
            if int.from_bytes(stream.read(4), 'little') + 8 != size:
                return False
            stream.seek(start - 4)
            if int.from_bytes(stream.read(4), 'little') != frames * stride:
                return False
            zero = bytes([128 if width == 1 else 0])
            while frames:
                count = min(frames, max(1, 65536 // stride))
                if audio.readframes(count) != zero * (count * stride):
                    return False
                frames -= count
            return True
    except (OSError, EOFError, ValueError, RuntimeError, wave.Error):
        return False


def match_items(native, subset, pool, *, placeholders=None):
    """Read item offsets and source hashes from the organizer's independent REAPER inspection."""
    by_hash={clip['sha256']:clip['id'] for clip in pool.values()}

    @lru_cache(maxsize=128)
    def source_id(data):
        digest = sha256()
        with data.open('rb') as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b''):
                digest.update(chunk)
        ident = by_hash.get(digest.hexdigest())
        if ident is None and not silent_pcm_placeholder(data):
            raise ValueError('Unrecognized audio')
        return ident

    result=defaultdict(list)
    unmapped=[]
    for inspection in native['projects']:
        version=Path(inspection['project']).stem.lower()
        if version not in DURATIONS:
            continue
        item=None
        rows = inspection.get('tracks_and_items', [])
        muted = {(r[1], r[2]) for r in rows if r[0] == 'item_state' and float(r[3]) != 0}
        for row in rows:
            if row[0]=='item':
                item=row
                continue
            if row[0]!='item_properties' or item is None:
                continue
            _,_,position,duration,container_path=item
            item=None
            path=Path(container_path)
            if path.suffix.lower() in ('.mp4','.mkv','.mov','.avi','.webm'):
                continue
            try:
                data=subset/path.relative_to('/relocated/submission')
                if not data.resolve().is_relative_to(subset.resolve()):
                    raise ValueError('Media outside submission')
                ident=source_id(data)
                if ident is None:
                    if placeholders is not None:
                        placeholders.append({'version':version,'source':path.name})
                    continue
            except (OSError, ValueError):
                unmapped.append({'version':version,'source':path.name})
                continue
            offset,rate,pitch,keep_pitch,item_gain,take_gain,track_gain=map(float,row[3:10])
            # REAPER can represent phase inversion as a signed volume. A
            # nonzero inverted take is audible; similarity() already checks
            # absolute correlation against the actual submitted waveform.
            gains = item_gain, take_gain, track_gain
            if ((row[1],row[2]) in muted or not math.isfinite(rate) or rate <= 0
                    or any(not math.isfinite(g) or g == 0 for g in gains)):
                continue
            result[version].append(dict(id=ident,start=float(position),end=float(position)+float(duration),
                                        offset=offset,rate=rate,pitch=pitch,keep_pitch=bool(keep_pitch)))
    return result,unmapped


def measures(version, y, items, load_source, music, spectral_fallback=False):
    """Check that the declared native source is present in each audio window."""
    features=[]
    half=round(.09*RATE)
    sample_offsets=np.arange(-half,half)
    for i in range(round(DURATIONS[version]/BIN)):
        t=(i+.5)*BIN
        middle=round(t*RATE)
        a,b=middle-half,middle+half
        current=y[max(0,a):min(len(y),b)]
        level=db(current)
        if current.ndim == 2:
            channel = int(np.argmax(np.mean(current**2, axis=0)))
            current = current[:, channel]
        row=dict(t=t, db=level, item=None, part=None, tags=[], source_db=None)
        features.append(row)
        if level < SILENT_DB or len(current) != 2*half:
            continue
        overlapping=[(index,item) for index,item in enumerate(items) if item['start']<b/RATE and item['end']>a/RATE]
        best = 0.
        for index,item in overlapping:
            if a/RATE<item['start']-.01 or b/RATE>item['end']+.01:
                continue
            source_t=item['offset']+(t-item['start'])*item['rate']
            source=load_source(item['id'])
            positions=source_t*RATE+sample_offsets*item['rate']
            if positions[0]<0 or positions[-1]>len(source)-1:
                continue
            left=int(positions[0])
            right=math.ceil(positions[-1])+1
            reference=np.interp(positions,np.arange(left,right),source[left:right]).astype('f4')
            if abs(item['pitch'])>.01:
                continue
            if item['keep_pitch'] and abs(item['rate']-1)>.003:
                if not spectral_fallback or len(overlapping)!=1:
                    continue
                corr=stretched_similarity(source, source_t, current)
                if corr<.83:
                    continue
            else:
                corr=similarity(reference,current)
                if corr<.26:
                    continue
            if corr<=best:
                continue
            best=corr
            segments=music.get(item['id'],{}).get('segments',[])
            part=next((j for j, segment in enumerate(segments) if segment['source_s'][0]<=source_t<segment['source_s'][1]),None)
            row.update(item=index,part=part,tags=[] if part is None else [segments[part]],source_db=db(reference))
    return features


def phase_result(features, lo, hi, roles, timed_silence, loops):
    matches=unknown=samples=looped=0
    for row in features:
        if not lo<=row['t']<hi:
            continue
        samples+=1
        if row['db']<SILENT_DB:
            matches+=timed_silence
        elif row['item'] in loops:
            looped+=1
        elif not row['tags']:
            unknown+=1
        else:
            tag=row['tags'][0]
            matches+=any(
                tag['energy'] in role['energy'] and set(tag['moods']) & set(role['moods'])
                and set(tag['functions']) & set(role['functions'])
                for role in roles
            )
    minimum=math.ceil(samples*PHASE_MATCH)
    if samples and matches>=minimum:
        points=1
    elif samples and matches+unknown>=minimum:
        points=None
    else:
        points=0
    return dict(result=points, window_s=[round(lo,4),round(hi,4)], matching_bins=matches,
                unresolved_bins=unknown, looped_bins=looped, bins=samples, silence_allowed=timed_silence)


def assess_events(events, features, items, context, duration):
    loops=repeated_items(items)
    changes=transition_evidence(features,items,loops)
    result={}
    for event in events:
        ident=event['id']
        rules=context['events'][ident]
        targets=rules['timing_targets']
        lo,hi=event['event_s']
        windows={'before':(max(0.,lo-PHASE_LENGTH),lo), 'after':(hi,min(duration,hi+PHASE_LENGTH))}
        phases={}
        for side, (start,end) in windows.items():
            silence_action=rules.get('silence',{}).get(side)
            silence_targets=[{**target,'actions':[silence_action]} for target in targets if silence_action in target['actions']]
            allow_silence=bool(silence_targets and timing_result(silence_targets,changes)[0])
            phases[side]=phase_result(features,start,end,[context['roles'][name] for name in rules[side]],allow_silence,loops)
        timing, detail=timing_result(targets,changes,phases)
        result[ident]=dict(music_phases=phases,timing=timing,timing_evidence=detail)
    return result


def plot_results(events, submission):
    answers=submission[:STORY_LIMIT] if isinstance(submission,list) else []
    offered=[]
    for index,row in enumerate(answers):
        if not isinstance(row,dict) or type(row.get('time_s')) not in (int,float):
            continue
        if math.isfinite(row['time_s']):
            offered.append((index,row))
    pairs=[]
    for i,event in enumerate(events):
        lo,hi=event['event_s']
        for j,row in offered:
            when=row['time_s']
            if lo-STORY_TOLERANCE<=when<=hi+STORY_TOLERANCE:
                matches=max(sum(row.get(field)==value for field,value in option.items()) for option in event['plot_options'])
                pairs.append((-matches,abs(when-(lo+hi)/2),i,j))
    used=set()
    result={}
    for matches,_,i,j in sorted(pairs):
        event=events[i]
        if event['id'] in result or j in used:
            continue
        answer=answers[j]
        result[event['id']]=(int(matches==-4),answer,-matches)
        used.add(j)
    return result


def render_checks(materials, submission, native):
    video = submission / 'film.mp4'
    audio = submission / 'film-music.wav'
    check = {'native_replay': native.get('pass') is True
             and native['matches'].get('film', {}).get('passed') is True
             and [row['project'] for row in native['projects']] == ['project/film.RPP']}
    check['locked_picture'] = video.is_file() and equivalent_video(materials / 'input/film-lock.mp4', video)
    check['wav_mp4_match'] = False
    check['audio_length'] = False
    if audio.is_file() and video.is_file():
        decoded, wav = pcm(video, channels=2), pcm(audio, channels=2)
        size = min(len(decoded), len(wav))
        check['audio_length'] = abs(len(wav) - round(DURATIONS['film'] * RATE)) <= RATE / 24
        # Allow ordinary lossy muxing while comparing absolute level, phase and both channels.
        check['wav_mp4_match'] = (size > 0 and abs(len(decoded) - len(wav)) <= RATE / 24
                                  and rms(decoded[:size] - wav[:size]) <= max(.10 * rms(wav[:size]), 1e-5))
        if size and not check['wav_mp4_match'] and abs(len(decoded)-len(wav)) <= RATE / 24:
            import sys
            sys.path.insert(0, str(Path(__file__).resolve().parents[4] / 'evaluation'))
            try:
                from aac_replay import direct_aac_export
            finally:
                sys.path.pop(0)
            proof = direct_aac_export(video, audio)
            if proof:
                check['wav_mp4_match'] = True
                check['aac_proof'] = proof
    return check


def phase_music_context(features, window, loops):
    """Require observable music on at least one side before rewarding nearby silence."""
    lo, hi = window
    for start, end in ((lo-4, lo), (hi, hi+4)):
        if sum(start <= row['t'] < end and row['item'] is not None and row['item'] not in loops and row['db'] > -43 for row in features) >= 5:
            return True
    return False


def assess_film(events, features, items, context):
    loops = repeated_items(items)
    changes = transition_evidence(features, items, loops)
    rows = []
    for event in events:
        lo, hi = event['event_s']
        phases = {}
        for side, window in (('before', (max(0., lo-PHASE_LENGTH),lo)),
                             ('after', (hi,min(DURATIONS['film'],hi+PHASE_LENGTH)))):
            if not event['roles'][side] and side not in event.get('allow_silence', []):
                continue
            quiet = side in event.get('allow_silence', []) and phase_music_context(features, window, loops)
            phases[side] = phase_result(features,*window,[context['roles'][n] for n in event['roles'][side]],quiet,loops)
        timing = None
        detail = None
        if event['timing_targets']:
            # Source-aware change detection proves an audible response. Grade emotional fit
            # separately, so a compatible early lead-in or long decay can still earn timing.
            timing, detail = timing_result(event['timing_targets'], changes)
        rows.append(dict(id=event['id'], event_s=event['event_s'], music_phases=phases,
                         timing=timing,timing_evidence=detail,has_timing_target=bool(event['timing_targets'])))
    silence_results = []
    for window in context['silence_windows']:
        lo, hi = window['s']
        samples = [row for row in features if lo <= row['t'] < hi]
        quiet_fraction = sum(row['db'] < SILENT_DB for row in samples) / len(samples)
        adjacent_music = phase_music_context(features, window['s'], loops)
        silence_results.append({**window, 'quiet_fraction': quiet_fraction, 'adjacent_music': adjacent_music,
                                'result': int(quiet_fraction >= .8 and adjacent_music)})
    return rows, silence_results


def score(materials, annotations, submission, native, spectral_fallback=False):
    context = read(annotations / 'full-film.json')
    music = {row['id']: row for row in read(annotations / 'music.json')['files']}
    catalog = {row['id']: row for row in read(materials / 'input/pool-index.json')['files']}
    plot_file = submission / 'story-turns.json'
    try:
        plot = read(plot_file) if plot_file.is_file() else {}
    except ValueError:
        plot = {}
    events = context['events']
    if not events or len({e['id'] for e in events}) != len(events):
        raise ValueError('Missing or inconsistent full-film events')
    checks = render_checks(materials, submission, native)
    if not all(checks.values()):
        return {'rubric_version':RUBRIC_VERSION,'status':'engineering_failed','engineering_gate':False,'engineering':checks,'formal_total':0}
    placeholders = []
    items, unmapped = match_items(native, submission, catalog, placeholders=placeholders)
    checks['pool_sources'] = bool(items['film']) and not any(row['version']=='film' for row in unmapped)
    if not checks['pool_sources']:
        return {'rubric_version':RUBRIC_VERSION,'status':'engineering_failed','engineering_gate':False,'engineering':checks,'unmapped_items':unmapped,
                'silent_placeholders':placeholders,'formal_total':0}

    @lru_cache(maxsize=24)
    def load_source(ident):
        return pcm(materials / catalog[ident]['path'])

    plot_events = [event for event in events if event['plot_options']]
    story = plot_results(plot_events, plot.get('film') if isinstance(plot, dict) else None)
    features = measures('film', pcm(submission / 'film-music.wav', channels=2), items['film'], load_source, music,
                        spectral_fallback=spectral_fallback)
    rows, silence_results = assess_film(events, features, items['film'], context)
    plot_ids = {event['id'] for event in plot_events}
    for row in rows:
        if row['id'] in plot_ids:
            row['plot'], row['answer'], row['plot_fields_matched'] = story.get(row['id'], (0, None, 0))
    values = {
        'plot': [row['plot'] for row in rows if 'plot' in row],
        'music': [phase['result'] for row in rows for phase in row['music_phases'].values()],
        'timing': [row['timing'] for row in rows if row['has_timing_target']],
        'silence': [row['result'] for row in silence_results],
    }
    components, total = score_components(values)
    return dict(rubric_version=RUBRIC_VERSION, status='scored', stretched_source_spectral_check=spectral_fallback,
                engineering_gate=True, engineering=checks, unmapped_items=unmapped, components=components,
                silent_placeholders=placeholders,
                formal_total=total, rows=rows, silence_windows=silence_results)


def score_components(values):
    """Normalize to 100 points and require positive evidence for each check."""
    components = {}
    total = Fraction(0)
    for field, weight in WEIGHTS.items():
        outcomes = values[field]
        passed = outcomes.count(1)
        points = weight * passed / len(outcomes)
        total += points
        components[field] = dict(points=float(points), max=float(weight), count=len(outcomes),
                                 passed=passed, unverified=outcomes.count(None))
    return components, float(total)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('materials',type=Path)
    parser.add_argument('annotations',type=Path)
    parser.add_argument('submission',type=Path)
    parser.add_argument('native',type=Path)
    parser.add_argument('output',type=Path)
    parser.add_argument('--spectral-fallback', action='store_true')
    args=parser.parse_args()
    save(args.output,score(args.materials,args.annotations,args.submission,read(args.native),args.spectral_fallback))
