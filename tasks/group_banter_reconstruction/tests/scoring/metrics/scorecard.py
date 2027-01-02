from collections import Counter
from itertools import zip_longest
import json
from pathlib import Path
import subprocess

import numpy as np

from . import captions as cap, subtitles as matching, audio as audio_metrics
from .audio import audio_credit
from .project import direct_section_match
from .paths import REFERENCE
from .media import read_panels, panel_metrics, audio_array, video_contract, compare_movies, ncc
from .subtitles import parse_srt
from common import read, sha

spec = cap.load_spec

def measure_delivery(submission, policy):
    submission = Path(submission)
    spec = cap.load_spec()
    result = {'artifacts': {}, 'editable_project': {'status': 'not_extracted'},
              'external_model_calls': 0, 'measurement_version': policy['scoring_version']}
    for name in ('scene.blend', 'film.mp4', 'subtitles.srt', 'notes.md'):
        path = submission / name
        result['artifacts'][name] = {'exists': path.is_file(), 'sha256': sha(path) if path.is_file() else None}
    film = submission / 'film.mp4'
    result.update(video_contract={'status': 'missing_delivery', 'valid': False}, audio_format_valid=False,
                  audio={'status': 'missing_delivery', 'identity_pass': False, 'duration_valid': False})
    if film.is_file():
        try:
            streams = json.loads(subprocess.check_output([
                'ffprobe', '-v', 'error', '-show_streams', '-of', 'json', str(film)]))['streams']
        except subprocess.CalledProcessError:
            result.update(video_contract={'status': 'undecodable_delivery', 'valid': False},
                          audio={'status': 'undecodable_delivery', 'identity_pass': False, 'duration_valid': False})
        else:
            videos = [s for s in streams if s['codec_type'] == 'video']
            audio = [s for s in streams if s['codec_type'] == 'audio']
            try:
                result['video_contract'] = video_contract(film, spec)
            except subprocess.CalledProcessError:
                result['video_contract'] = {'valid': False, 'status': 'undecodable_delivery'}
            if len(videos) != 1:
                result['video_contract'].update(valid=False, reason='Missing or ambiguous video stream')
            result['audio_format_valid'] = (len(audio) == 1 and audio[0].get('codec_name') == 'aac'
                and audio[0].get('sample_rate') == '48000' and audio[0].get('channels') == 2)
            result['audio'] = (audio_metrics.evaluate(film, policy)
                if result['audio_format_valid'] and result['video_contract']['valid']
                else {'status': 'invalid_media_format', 'identity_pass': False, 'non_silent': False})
    return result

def compare_audio(a, b, limits):
    try:
        x, y = audio_array(a), audio_array(b)
    except subprocess.CalledProcessError:
        return {'passed': False, 'reason': 'Missing or undecodable audio'}
    size = min(len(x), len(y))
    if size == 0:
        return {'passed': False, 'reason': 'Empty audio'}
    x, y = x[:size].astype(np.float64), y[:size].astype(np.float64)
    correlations = [ncc(x[:, i], y[:, i]) for i in range(2)]
    scale = float(np.sqrt(np.mean(y * y)))
    error = float(np.sqrt(np.mean((x - y)**2))) / max(scale, 1e-9)
    return {'passed': min(correlations) >= limits['audio_ncc'] and error <= limits['audio_relative_rmse'],
            'ncc': correlations, 'relative_rmse': error}


def font_delivered(submission):
    font = submission / 'fonts/DejaVuSans.ttf'
    return font.is_file() and sha(font) == spec()['font_sha256']


def inspect_post(submission, evidence, policy, native):
    submission, evidence = Path(submission), Path(evidence)
    result = dict(native, video_replay={'passed': False}, audio_replay={'passed': False},
                  subtitle_editability=False, independent_audio=False, font_delivered=False)
    result['font_delivered'] = font_delivered(submission)
    if native.get('structural_pass') is False:
        return result
    public_spec = spec()
    failed = native.get('replay_failures', {})

    def video_available(name):
        path = evidence / f'{name}.mp4'
        if name in failed:
            return False
        if not path.is_file():
            raise ValueError('Missing postproduction evidence: ' + name)
        try:
            return video_contract(path, public_spec)['valid']
        except subprocess.CalledProcessError:
            return False

    result['replay_available'] = video_available('replay')
    if result['replay_available']:
        film = submission / 'film.mp4'
        result['video_replay'] = compare_movies(film, evidence / 'replay.mp4', policy['post_limits'], public_spec['frame_count'])
        result['audio_replay'] = compare_audio(film, evidence / 'replay.mp4', policy['post_limits'])
    if (video_available('without_subtitles') and native.get('native_srts')
            and not native.get('caption_replay_skipped')):
        # The existing panel tolerance accounts for YUV bleed at the picture boundary.
        blank_errors = [panel_metrics(panel, np.zeros_like(panel))
                        for panel in read_panels(evidence / 'without_subtitles.mp4', public_spec)]
        limits = policy['identity_limits']
        result['subtitle_editability'] = (len(blank_errors) == public_spec['frame_count'] and all(
            mean <= limits['panel_mean_absolute_error'] and tile <= limits['panel_max_tile_error']
            for mean, tile in blank_errors))
    if video_available('without_audio') and native.get('audio_ids', True) and not native.get('missing_audio_clips'):
        silent = evidence / 'without_audio.mp4'
        streams = json.loads(subprocess.check_output(['ffprobe', '-v', 'error', '-select_streams', 'a',
                                                      '-show_streams', '-of', 'json', str(silent)]))['streams']
        if not streams:
            result['independent_audio'] = True
        elif len(streams) == 1:
            try:
                audio = audio_array(silent)
            except subprocess.CalledProcessError:
                pass
            else:
                result['independent_audio'] = bool(audio.size and np.max(np.abs(audio)) <= policy['post_limits']['silent_audio_peak'])
    return result


def native_cues(post, evidence, public_spec):
    values = []
    for i, text in enumerate(post.get('native_srts', [])):
        path = evidence / ('native-track-%d.srt' % i)
        path.write_text(text, encoding='utf-8')
        values.extend(parse_srt(path, public_spec))
    return values


def compare_panel_baselines(film, evidence, public_spec, policy, declared):
    names = policy['subtitle_rule']['display_baselines']
    expect = public_spec['frame_count']
    matches = {}
    limits = policy['identity_limits']
    for name in names:
        baseline = evidence / f'baseline_{name}.mp4'
        if not baseline.is_file():
            raise ValueError('Incomplete dual-baseline evidence: ' + name)
        if not video_contract(baseline, public_spec)['valid']:
            raise ValueError('Invalid subtitle baseline video contract: ' + name)
        bad, means, tiles, count = [], [], [], 0
        for frame, (actual, canonical) in enumerate(zip_longest(read_panels(film, public_spec),
                                                               read_panels(baseline, public_spec))):
            if actual is None or canonical is None:
                raise ValueError('Missing or mismatched subtitle baseline frames: ' + name)
            count += 1
            mean, tile = panel_metrics(actual, canonical)
            means.append(mean)
            tiles.append(tile)
            if mean > limits['panel_mean_absolute_error'] or tile > limits['panel_max_tile_error']:
                bad.append(frame)
        if count != expect:
            raise ValueError('Unexpected subtitle baseline frame count: ' + name)
        matches[name] = {'decoded_frames': count, 'mismatched_frames': bad,
                         'max_mean': max(means), 'max_tile': max(tiles), 'full_match': not bad}
    preferred = declared[0] if len(declared) == 1 and declared[0] in names else names[0]
    order = [preferred] + [name for name in names if name != preferred]
    selected = next((name for name in order if matches[name]['full_match']), preferred)
    return selected, matches


def display_failure_owners(bad, cues, inspection, timing, fps):
    # The inherited map also has fallback entries for unknown text and duplicates.
    unique_indices = {row['candidate_index'] for row in inspection['rows'] if 'candidate_index' in row}
    candidate_owners = inspection['candidate_owners']
    owners = set()
    for frame in bad:
        active = [(i, cue) for i, cue in enumerate(cues) if cue['start_frame'] <= frame < cue['end_frame']]
        if not active:
            owners.update(matching.affected_units(frame/fps, (frame+1)/fps, timing))
        for i, cue in active:
            if i in unique_indices and i in candidate_owners:
                owners.update(candidate_owners[i])
            else:
                owners.update(matching.affected_units(cue['start_ms']/1000, cue['end_ms']/1000, timing))
    return owners


def frame_aligned_srt(cue, fps, tolerance_ms):
    start = cue['start_frame'] * 1000 // fps
    end = (cue['end_frame'] - 1) * 1000 // fps
    return abs(cue['start_ms'] - start) <= tolerance_ms and abs(cue['end_ms'] - end) <= tolerance_ms


def subtitles(submission, media, policy, evidence, post):
    submission, evidence = Path(submission), Path(evidence)
    public_spec = spec()
    reference, timing = read(REFERENCE / policy['subtitle_reference']), read(REFERENCE / policy['subtitle_timing'])
    cues, native = [], []
    srt_path = submission / 'subtitles.srt'
    invalid_srt = None
    try:
        if srt_path.is_file():
            if srt_path.stat().st_size >= 1_000_000:
                raise ValueError('Oversized SRT')
            cues = parse_srt(srt_path, public_spec)
    except (ValueError, UnicodeError) as exc:
        invalid_srt = str(exc)
    result = matching.inspect_cues(cues, public_spec, reference, timing)
    if invalid_srt:
        result['invalid_srt'] = invalid_srt
    try:
        native = native_cues(post, evidence, public_spec)
    except (ValueError, UnicodeError):
        pass

    def signature(cue):
        return cue['id'], cue['start_ms'], cue['end_ms'], cue['text']

    same_native = bool(cues) and list(map(signature, native)) == list(map(signature, cues))
    native_counts = Counter(map(signature, native))
    native_rows = matching.inspect_cues(native, public_spec, reference, timing)['rows']
    native_ok = {row['id']: all(v for k, v in row['gates'].items() if k != 'visible_in_film') for row in native_rows}
    selected, comparisons, count, bad = None, {}, 0, []
    if cues and media.get('video_contract', {}).get('valid') is True and set(post.get('baselines_generated', ())) == set(policy['subtitle_rule']['display_baselines']):
        selected, comparisons = compare_panel_baselines(submission / 'film.mp4', evidence, public_spec, policy,
                                                        post.get('subtitle_backgrounds', []))
        count = comparisons[selected]['decoded_frames']
        bad = comparisons[selected]['mismatched_frames']
    fps = public_spec['fps']
    owners = display_failure_owners(bad, cues, result, timing, fps)
    cue_points = policy['subtitle_rule']['cue_points']
    for row in result['rows']:
        pos = row.get('candidate_index')
        gates = row['gates']
        gates['visible_in_film'] = count == public_spec['frame_count'] and row['id'] not in owners
        gates['native_editable_subtitles'] = bool(post.get('structural_pass') and post.get('subtitle_editability')
            and pos is not None and native_counts[signature(cues[pos])] == 1 and native_ok.get(row['id']))
        gates['required_font_delivered'] = bool(post.get('font_delivered'))
        gates['frame_aligned_srt'] = pos is not None and frame_aligned_srt(
            cues[pos], fps, policy['subtitle_rule']['frame_alignment_tolerance_ms'])
        failed = [key for key, value in gates.items() if value is False]
        passed = False if failed else None if any(v is None for v in gates.values()) else True
        row.update(weight=cue_points, passed=passed, failed_checks=failed,
                   points=None if passed is None else cue_points * int(passed))
    result['display'] = {'decoded_frames': count, 'mismatched_frames': bad, 'native_srt_matches': same_native,
                         'selected_baseline': selected, 'baselines': comparisons, 'affected_ids': sorted(owners),
                         'renderer': 'Shotcut 24.08.29 / MLT 7.26.0'}
    fraction = (None if any(row['points'] is None for row in result['rows']) else
                sum(row['points'] for row in result['rows']) / policy['weights']['subtitles'])
    result.update(fraction=fraction, status='evidence_incomplete' if fraction is None else 'measured',
                  all_correct=fraction == 1)
    return result


def picture_source_verified(media, project):
    """Require independent Blender agreement for indirect or supplemental picture evidence."""
    post = media.get('postproduction', {})
    sources = project.get('scene_sources', {})
    linked = sources.get('picture') != sources.get('opened')
    supplemental = project.get('native', {}).get('corroboration')
    if (not linked and not supplemental and not project.get('isolated_sounds') and not project.get('envelope_meshes')
            and not project.get('articulated_meshes')
            and post.get('structural_pass') is not False
            and post.get('replay_available') is not False):
        return True
    replay = project.get('video_replay') or {}
    if replay.get('passed') is True or replay.get('motion_confirmation', {}).get('verified') is True:
        return True
    rows = replay.get('rows')
    if not rows:
        raise ValueError('No independent Blender picture comparisons')
    third = len(rows) // 3
    return all(direct_section_match(section) for section in (rows[:third], rows[third:2*third], rows[2*third:]))


def aggregate(media, project, visual, policy):
    weights = policy['weights']
    audio = audio_credit(media, policy['audio_sync'])
    criteria = policy['visual_rule']['criterion_weights']
    labels = visual.get('labels', {})
    visual_points = None
    if not media['artifacts']['scene.blend']['exists'] or not media['artifacts']['film.mp4']['exists']:
        visual_points = 0
    elif project.get('status') == 'measured':
        if project.get('grounding_pass') is False or not picture_source_verified(media, project):
            visual_points = 0
        elif project.get('grounding_pass') is True and set(labels) == set(criteria) and all(
                label in ('met', 'unmet') for label in labels.values()):
            visual_points = sum(weight for ident, weight in criteria.items() if labels[ident] == 'met')
    cue_rows = media['subtitles']['rows']
    subtitle_points = None if any(row['points'] is None for row in cue_rows) else sum(row['points'] for row in cue_rows)
    components = {
        'visual': {'weight': weights['visual'], 'points': visual_points,
                   'fraction': None if visual_points is None else visual_points / weights['visual']},
        'audio_sync': {'weight': weights['audio_sync'], 'fraction': audio['fraction'],
                       'points': None if audio['fraction'] is None else weights['audio_sync'] * audio['fraction']},
        'subtitles': {'weight': weights['subtitles'], 'points': subtitle_points,
                      'fraction': None if subtitle_points is None else subtitle_points / weights['subtitles']},
    }
    unresolved = [name for name, row in components.items() if row['points'] is None]
    total = None if unresolved else sum(row['points'] for row in components.values())
    return {'total_score': total, 'components': components, 'unresolved': unresolved,
            'audio_sync': audio, 'subtitle_scoring': media['subtitles']}
