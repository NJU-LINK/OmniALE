"""Decode only inside the offline worker; verifier receives derived evidence."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from contact_sheets import inspection_sheets, teaching_sheets
import subprocess
from common import write
from metrics.media import audio_comparison, audio_evidence, probe, score_pdf_matches, video_evidence, video_replay
from scoring_rules import RUBRIC, video_format_valid
from metrics.symbolic import midi_events, score_events, validate_notes
from content_error import ContentError
import validate_content

def extract_music_events(submission,out):
    from music21.exceptions21 import Music21Exception
    facts={'content_failures':[]}
    for name,path,fn in [('performance',submission/'performance.mid',midi_events),
                         ('notation',submission/'score.musicxml',score_events),
                         ('native_notation',out/'native.musicxml',score_events),
                         ('native_performance',out/'native.mid',midi_events),
                         ('synthesis',out/'synthesis.mid',midi_events)]:
        if path.is_file():
            try:
                is_midi = path.suffix == '.mid'
                if is_midi:
                    validate_content.midi(path)
                else:
                    validate_content.xml(path, 'score-partwise')
                try:
                    result = fn(path)
                    validate_notes(result['notes'] if is_midi else result, allow_zero_duration=not is_midi)
                except (Music21Exception, ValueError, ZeroDivisionError, OverflowError, LookupError) as exc:
                    raise ContentError(f'Invalid musical events: {exc}') from exc
                facts[name] = result
            except ContentError as exc:facts['content_failures'].append({'file':path.name,'reason':str(exc)})
    write(out/'events.json',facts)

def soundtrack_format(path, synthesis):
    if not path.is_file():
        return False
    try:
        data = probe(path)
        streams = [s for s in data['streams'] if s['codec_type'] == 'audio']
        return ('wav' in data['format']['format_name'].split(',') and len(streams) == 1
                and streams[0].get('codec_name', '').startswith('pcm_')
                and streams[0]['codec_name'] not in ('pcm_alaw', 'pcm_mulaw', 'pcm_vidc')
                and (synthesis['engine'] != 'fluidsynth' or streams[0].get('sample_rate') == '44100'))
    except (ValueError, KeyError, TypeError):
        return False


def scene_audio_replay(mix, sound, video, spec):
    if not mix.is_file():
        return {'passed': False, 'reason': 'missing_scene_mixdown'}
    duration = spec['duration_seconds']
    lead = spec['scene_lead_in_seconds']
    rule = RUBRIC['layer1']['media_matching']
    try:
        signal = audio_evidence(mix, lead, duration)
        if signal['decoded_samples'] < round((duration - RUBRIC['layer1']['full_segment_grace_seconds'])
                                             * rule['sample_rate']) or not signal['non_silent']:
            return {'passed': False, 'reason': 'silent_or_incomplete_scene_mixdown', 'signal': signal}
        wav = audio_comparison(sound, mix, duration, spec['soundtrack_lead_in_seconds'], lead)
        film = audio_comparison(video, mix, duration, spec['video_lead_in_seconds'], lead)
    except (ValueError, subprocess.CalledProcessError):
        return {'passed': False, 'reason': 'scene_mixdown_decode_failed'}
    minimum = RUBRIC['layer0']['minimum_mux_audio_sync']
    return {'passed': all(m['sync_fraction'] >= minimum and m['content_fraction'] >= minimum for m in (wav, film)),
            'signal': signal, 'soundtrack': wav, 'film': film}


def audit(submission,out,spec,replayed):
    result={}
    video=submission/'tutorial.mp4';sound=submission/'soundtrack.wav';duration=spec['duration_seconds']
    result['video'] = video_evidence(video)
    music=replayed/'music';frames=replayed/'frames'
    sound_valid = result['soundtrack_format_valid'] = soundtrack_format(sound, spec['synthesis'])
    if not sound_valid:
        result['soundtrack_content_failure'] = 'Expected lossless PCM WAV at the synthesis route sample rate'
    result['scene_audio_replay'] = {'passed': False, 'reason': 'soundtrack_or_film_audio_unavailable'}
    public=Path(__file__).resolve().parents[2] / 'environment/materials/audio/reference.wav'
    if not public.is_file():
        raise FileNotFoundError(public)
    if sound_valid:
        try:
            result['soundtrack_reuse'] = audio_comparison(public, sound, duration, 0, spec['soundtrack_lead_in_seconds'])
            if (music/'synthesized.wav').is_file():
                result['synthesis_audio']=audio_comparison(music/'synthesized.wav',sound,duration,0,spec['soundtrack_lead_in_seconds'])
        except (ValueError, subprocess.CalledProcessError) as exc:
            sound_valid = result['soundtrack_format_valid'] = False
            result['soundtrack_content_failure'] = f'Audio decode failed: {exc}'
    start = spec['video_lead_in_seconds']
    if result['video'].get('audio_present'):
        try:
            result['audio_evidence'] = audio_evidence(video, start, duration)
            result['recording_reuse'] = audio_comparison(public,video,duration,0,start)
        except (ValueError, subprocess.CalledProcessError) as exc:
            result['video'].update(valid=False, content_failure=f'Film audio decode failed: {exc}')
    if video_format_valid(result['video'], spec['video_lead_in_seconds'] + duration):
        has_samples = result.get('audio_evidence', {}).get('decoded_samples', 0) > 0
        if sound_valid and has_samples:
            result['mux_audio']=audio_comparison(sound,video,duration,spec['soundtrack_lead_in_seconds'],start)
            result['scene_audio_replay'] = scene_audio_replay(frames/'scene_audio.wav', sound, video, spec)
        if (frames/'replay.json').is_file():
            result['video_replay']=video_replay(video,frames,spec,out/'video-replay')
            result['teaching_sheets'] = teaching_sheets(video, out, start, duration)
    result['inspection_sheets'] = inspection_sheets(frames/'inspect', out)
    result['pdf_consistent']=score_pdf_matches(music)
    write(out/'media.json',result)
