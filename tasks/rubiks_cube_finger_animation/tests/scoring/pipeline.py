"""Native mechanics, visibility, audio and Shotcut replay measurements."""
from pathlib import Path
import subprocess

from common import read, sha, write
from PIL import Image

from metrics import audio, judges, subtitles, video
from metrics.cube import FRAME_COUNT, SAMPLE_HZ, match
from portable_media import dependency_present, mapped_cameras
from replay import render
from scoring_rules import aggregate, audible_events, layer_0
from settings import RUBRIC


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def confined(root, name):
    return (nonempty(name) and not Path(name).is_absolute() and not any(c in name for c in (':', '\\', '\x00'))
            and (root / name).resolve().is_relative_to(root.resolve()))


def delivery(root, warnings=None):
    """Only mapped, local camera sources are used for the native picture check."""
    warnings = [] if warnings is None else warnings
    try:
        data = read(root / 'delivery.json')
        _, layout = mapped_cameras(data, root, warnings)
        if layout is None:
            warnings.append('postproduction.layout')
        for key in ('tools', 'demonstration', 'audio_synthesis'):
            if not isinstance(data.get(key), dict):
                warnings.append(key)
        tools = data.get('tools')
        if isinstance(tools, dict):
            for tool in ('blender', 'shotcut'):
                record = tools.get(tool)
                if not isinstance(record, dict) or not all(nonempty(record.get(k)) for k in ('version', 'purpose')):
                    warnings.append('tools.' + tool)
        timing = data.get('demonstration')
        if isinstance(timing, dict):
            start, end = timing.get('start_frame'), timing.get('end_frame_exclusive')
            if type(start) is not int or type(end) is not int or not 0 <= start < end <= FRAME_COUNT:
                warnings.append('demonstration.range')
        synthesis = data.get('audio_synthesis')
        paths = data.get('dependencies')
        if not isinstance(paths, list) or not paths:
            warnings.append('dependencies')
            paths = []
        if isinstance(synthesis, dict):
            if not nonempty(synthesis.get('method')):
                warnings.append('audio_synthesis.method')
            if 'script' in synthesis:
                paths = [*paths, synthesis['script']]
        for path in paths:
            if not nonempty(path):
                warnings.append('invalid dependency entry')
            elif not confined(root, path):
                raise ValueError('Nonportable dependency or synthesis script path')
            elif not dependency_present(root, path):
                warnings.append('missing listed dependency: ' + path)
        return True
    except (OSError, AttributeError, KeyError, TypeError, ValueError, RecursionError) as exc:
        warnings.append(f'delivery.json: {type(exc).__name__}: {exc}')
        return False


def checked_media(root, errors=None):
    valid = video.checked_format(root / 'tutorial.mp4')
    if not valid and errors is not None:
        errors.append('tutorial.mp4 has no unambiguous, decodable picture on the required timeline')
    return valid


def read_captions(path):
    if path.is_file() and 0 < path.stat().st_size < 1_000_000:
        try:
            return path.read_text(encoding='utf-8-sig')
        except UnicodeError:
            pass
    return ''


def analyze_submission(root, logs, policy):
    evidence = logs / 'evidence'
    film = root / 'tutorial.mp4'
    errors = []
    gates = {'delivery_files': True, 'media_format_valid': checked_media(root, errors)}
    if not gates['media_format_valid']:
        return {'gates': gates, 'reason': 'media_format_valid: ' + ', '.join(errors)}
    font = root / 'fonts/DejaVuSans.ttf'
    font_pass = font.is_file() and sha(font) == policy['font_sha256']
    warnings = []
    if not delivery(root, warnings):
        gates['projects_editable'] = False
        reason = warnings[-1] if warnings else 'Invalid camera mapping or unsafe dependency'
        return {'gates': gates, 'reason': 'projects_editable: ' + reason, 'warnings': warnings}
    if not font_pass:
        warnings.append('fonts/DejaVuSans.ttf missing or checksum mismatch')
    srt_text = read_captions(root / 'subtitles.srt')
    if not srt_text.strip():
        warnings.append('subtitles.srt missing, empty, oversized or not UTF-8')

    geometry, post = evidence / 'geometry', evidence / 'post'
    render('rubik-post', root, post, {'font_sha256': policy['font_sha256']}, timeout=7800)
    post_info = read(post / 'post.json')
    if post_info.get('environment_error'):
        raise RuntimeError(f"rubik-post: {post_info['environment_error']}")
    export_errors = post_info.get('export_errors', {})
    for name in ('baseline_transparent', 'baseline_black', 'baseline_gui_transparent', 'baseline_gui_black'):
        if name in export_errors:
            raise RuntimeError(f'rubik-post: independent control failed: {export_errors[name]}')
    if not post_info.get('structural_pass'):
        gates['projects_editable'] = False
        return {'gates': gates, 'post': post_info,
                'reason': 'projects_editable: ' + post_info.get('reason', 'No active Shotcut video track')}
    replay_movie = post / 'replay.mp4'
    if not replay_movie.is_file() and 'replay' not in export_errors:
        raise RuntimeError('rubik-post: missing replay.mp4 after successful export')
    views = post_info.get('views', [])
    # Ignore unused bin cameras. Every visible camera still has to resolve
    # and reproduce both the submitted picture and the native timeline.
    cameras = sorted({layer['camera'] for frame in views for layer in frame})
    if not replay_movie.is_file():
        for variant in ('without_subtitles', 'without_audio'):
            candidate = post / f'{variant}.mp4'
            if variant not in export_errors and candidate.is_file() and candidate.stat().st_size:
                replay_movie = candidate
                warnings.append('Picture-only verification using ' + variant)
                break
    render('rubik-geometry', root, geometry, {'sample_hz': SAMPLE_HZ, 'views': views, 'cameras': cameras},
           timeout=4400)
    geometry_info = read(geometry / 'geometry.json')
    if geometry_info.get('status') == 'sticker_measurement_unavailable':
        raise RuntimeError(geometry_info['reason'])
    scale = geometry_info.get('hand_rest_scale')
    low, high = RUBRIC['layer1']['hand_geometry']['rest_scale_range']
    if scale is not None and not low <= scale <= high:
        warnings.append(f'Unusual uniform hand scale: {scale:.6g}')
    gates['projects_editable'] = geometry_info.get('project_editable', False)
    if not gates['projects_editable']:
        return {'gates': gates, 'geometry': geometry_info, 'post': post_info,
                'reason': 'projects_editable: ' + geometry_info.get('reason', 'Invalid Blender project')}
    visual_replay = {'same_source': False, 'post_same_source': False, 'visibility': False, 'multiview': False}
    turns = geometry_info.get('turns', [])
    if geometry_info.get('protected') and views and replay_movie.is_file():
        anchors = video.anchor_plan(views, turns)
        if anchors:
            pictures = evidence / 'blender'
            render('rubik-replay', root, pictures, {'anchors': anchors}, timeout=5000)
            receipt = read(pictures / 'replay.json')
            if receipt['status'] == 'measured':
                visual_replay = video.anchors(film, replay_movie, pictures, anchors, views,
                                              turns, post_info.get('layout'), geometry_info['camera_poses'])
            else:
                visual_replay['reason'] = receipt.get('reason', 'Invalid Blender replay')
        else:
            visual_replay['reason'] = 'No visible camera anchors'
    gates['real_3d_grounding'] = bool(geometry_info.get('protected') and all(
        visual_replay[key] for key in ('visibility', 'same_source', 'post_same_source')))
    if layer_0(gates)['early_zero_failed']:
        reasons = [geometry_info.get('reason'), post_info.get('layout_error'),
                   export_errors.get('replay'), visual_replay.get('reason')]
        reason = ', '.join(filter(None, reasons))
        if not reason:
            reason = 'Failed anchor checks: ' + ', '.join(
                key for key in ('visibility', 'same_source', 'post_same_source') if not visual_replay[key])
        return {'gates': gates, 'geometry': geometry_info, 'anchors': visual_replay, 'post': post_info,
                'reason': 'real_3d_grounding: ' + reason}

    post_pixels = video.panels(film, post)
    pairs = match(turns) if geometry_info['state'].get('initial_state') else {}
    valid = match(turns, lambda turn: turn['contact']['pass']) if pairs else {}
    desk = geometry_info.get('desk', {})
    audio_result = audio.evaluate(root / 'soundtrack.wav', film, turns, pairs, policy['audio'], desk)
    try:
        cues = subtitles.parse(srt_text)
    except ValueError:
        cues = []
    panel_bad = set(post_pixels['bad_frames'])
    panel_gap = sorted(frame for frame in panel_bad if not any(cue.start <= frame < cue.stop for cue in cues))
    sub_result = subtitles.evaluate(srt_text, post_info, turns, pairs, panel_bad,
                                    font_pass and post_info.get('portable_font', False),
                                    post_pixels['stripped_blank'] and not panel_gap)
    if post_info.get('missing_audio_clips'):
        warnings.append('Unavailable audio sources on video-hidden tracks')
    if post_info.get('missing_unused_clips'):
        warnings.append('Unused media bin contains unavailable clips')
    gates.update(audio_non_silent=audio_result['non_silent'], video_replay_match=bool(post_pixels['replay_video']),
                 audio_replay_match=bool(post_info.get('audio_tracks') and not post_info.get('missing_audio_clips')
                                         and post_pixels['replay_audio']),
                 subtitle_editability=bool(font_pass and post_info.get('portable_font') and
                                           post_pixels['stripped_blank'] and not panel_gap and
                                           sub_result['native_export_matches']))
    if 'without_audio' in post_info.get('unavailable_controls', {}):
        warnings.append('Silent control unavailable after export retry')
        gates['audio_replay_match'] = None
    return {'geometry': geometry_info, 'desk': desk, 'post': post_info, 'pixels': post_pixels,
            'anchors': visual_replay, 'physical_pairs': valid, 'legal_pairs': pairs, 'audio': audio_result,
            'subtitles': sub_result, 'panel_gap': panel_gap, 'gates': gates, 'warnings': warnings}


def collect_decisions(submission, attempt, observations, client):
    decisions = {'a': [], 'b': [], 'audio': {}}
    folder = attempt / 'judge_evidence'
    folder.mkdir()

    def vote(request, key, modality):
        try:
            return judges.collect(client, request, key, modality=modality)
        except Exception as exc:
            # Keep other independent ballots, without retrying or serializing transport secrets.
            return {'pass': None, 'error': type(exc).__name__}

    if observations['physical_pairs']:
        geometry = observations['geometry']
        turns = geometry['turns']
        windows = judges.windows(turns)
        selected = {frame for window in windows for frame in window}
        images = {}
        crop = (0, 0, video.WIDTH, video.PICTURE)
        with video.reader(submission / 'tutorial.mp4', crop=crop, frames=max(selected)) as decoded:
            for frame, pixels in enumerate(decoded, 1):
                if frame in selected:
                    image = Image.fromarray(pixels)
                    image.thumbnail((304, 146))
                    images[frame] = image
        for index, window in enumerate(windows):
            page = judges.page(window, lambda frame, _: images[frame], folder / f'a-{index:02}.jpg', ('film',))
            decisions['a'].append(vote(judges.visual_payload('a', [page]), f'a.{index}', 'visual'))

        windows = judges.posture_windows()
        frames = sorted({frame for window in windows for frame in window})
        aux = folder / 'auxiliary'
        poses = {frame: geometry['body_poses'][frame - 1] for frame in frames}
        render('rubik-auxiliary', submission, aux, {'frames': frames, 'body_poses': poses,
                                                   'inspection_colors': geometry.get('inspection_colors')})
        if read(aux / 'auxiliary.json')['status'] == 'measured':
            def posture_image(frame, view):
                with Image.open(aux / f'{view}_{frame:03}.png') as image:
                    return image.convert('RGB')

            for index, window in enumerate(windows):
                pages = judges.posture_pages(window, posture_image, folder, f'b-{index:02}')
                request = judges.visual_payload('b', pages, contact_trace=judges.wide_contact_trace(turns, index))
                decisions['b'].append(vote(request, f'b.{index}', 'visual'))

    events = audible_events(observations['audio'])
    if events:
        samples = audio.decode(submission / 'soundtrack.wav')
        for row in events:
            event_id = row['event_id']
            clip = folder / f'{event_id}.wav'
            audio.slice_event(samples, row, clip)
            request = judges.audio_payload(clip, row['category'])
            decisions['audio'][event_id] = vote(request, event_id, 'audio')
    return decisions


def evaluate_native(submission, attempt, *, judge_client=None):
    attempt.mkdir(parents=True)
    observations = analyze_submission(submission, attempt, RUBRIC['layer1']['profile'])
    write(attempt / 'observations.json', observations)
    if layer_0(observations['gates'])['early_zero_failed'] or judge_client is None:
        return aggregate(observations, judge_pending=judge_client is None)
    decisions = collect_decisions(submission, attempt, observations, judge_client)
    write(attempt / 'judge_decisions.json', decisions)
    return aggregate(observations, decisions)
