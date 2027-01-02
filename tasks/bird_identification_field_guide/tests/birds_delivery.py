"""Validate the six-chapter delivery and verify audible original-sound windows."""
import json
import math
import subprocess

import jsonschema
import numpy as np
from scipy.io import wavfile


def pcm(path):
    run = subprocess.run(['ffmpeg','-nostdin','-v','error','-i',str(path),'-map','0:a:0',
                          '-af','aresample=48000:async=1:first_pts=0','-ac','2','-f','s16le','-'],check=True,
                         capture_output=True,timeout=180)
    return np.frombuffer(run.stdout,'<i2').reshape(-1,2).astype(np.float32) / 32768


def picture_times(path):
    # H.264 packets may be in decode order. Compare presentation times instead.
    raw = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0',
                          '-show_entries', 'packet=pts_time', '-of', 'csv=p=0', str(path)],
                         check=True, capture_output=True, timeout=90).stdout
    return np.sort(np.array([float(line.split(b',')[0]) for line in raw.splitlines()
                             if line.strip()], dtype=np.float64))


def frame_rate_check(stream, source, output):
    """Accept CFR, or the original 30 Hz cadence with its chapter splice gaps."""
    rates = {k: stream.get(k) for k in ('avg_frame_rate', 'r_frame_rate')}
    if rates['avg_frame_rate'] == '30/1':
        return True, dict(rates, mode='30fps')
    if rates['r_frame_rate'] != '30/1':
        return False, dict(rates, reason='non_30fps')
    expected = picture_times(source)
    if not len(expected) or not np.isfinite(expected).all():
        raise RuntimeError('Missing source video timestamps')
    try:
        actual = picture_times(output)
    except (subprocess.CalledProcessError, ValueError):
        return False, dict(rates, reason='invalid_picture_timestamps')
    counts = dict(rates, source_frames=len(expected), output_frames=len(actual))
    if len(actual) != len(expected) or not np.isfinite(actual).all() or np.any(np.diff(actual) <= 0):
        return False, dict(counts, reason='picture_sequence_mismatch')
    # Encoders may rebase the first PTS to zero and round each sample to a
    # 30 Hz tick. Do not accept arbitrary VFR merely because r_frame_rate=30.
    drift = float(np.max(np.abs((actual - actual[0]) - (expected - expected[0]))))
    ok = abs(actual[0] - expected[0]) <= 1/30 and drift <= 1/30
    return ok, dict(counts, mode='source_cadence', max_relative_drift_s=drift,
                    first_pts_delta_s=float(actual[0] - expected[0]))


def chapter_errors(chapters, reference):
    """Only evidence context may extend 0.5 s across a neighbouring chapter."""
    errors = []
    truth_rows = reference['segments']
    if len(chapters) != len(truth_rows):
        errors.append(dict(field='segments', expected=len(truth_rows), actual=len(chapters)))
    for index, (chapter, truth) in enumerate(zip(chapters, truth_rows), 1):
        def issue(field, actual, expected):
            errors.append(dict(segment=chapter.get('segment', index), field=field,
                               actual=actual, expected=expected))
        if chapter['segment'] != truth['segment']:
            issue('segment', chapter['segment'], truth['segment'])
        for key in ('start', 'end'):
            if abs(chapter[key]-truth[key]) > 1/30:
                issue(key, chapter[key], dict(value=truth[key], tolerance_s=1/30))
        for kind in ('visual_evidence', 'audio_evidence', 'narration'):
            for row_index, row in enumerate(chapter[kind], 1):
                start, end = row['start'], row['end']
                context = .5 if kind in ('visual_evidence', 'audio_evidence') else 0.
                lower = max(0., truth['start']-context)
                upper = min(reference['duration'], truth['end']+context)
                if not (0 <= start and lower-.001 <= start < end <= upper+.001
                        and min(end, truth['end']) > max(start, truth['start'])):
                    issue(f'{kind}[{row_index}]', [start, end],
                          dict(allowed=[lower, upper], must_overlap_chapter=True))
    return errors


def validate(sub, materials, media):
    read = lambda path: json.loads(path.read_text(encoding='utf-8-sig'))
    submission = read(sub/'segments.json')
    schema = read(materials/'segments.schema.json')
    validator = jsonschema.validators.validator_for(schema)
    validator.check_schema(schema)
    for error in validator(schema).iter_errors(submission):
        path = list(error.absolute_path)
        # Only timestamp bounds on evidence are chapter-local. All other schema
        # violations, including omitted evidence and nonnumeric times, still fail.
        if (error.validator == 'minimum' and len(path) == 5 and path[0] == 'segments'
                and path[2] in ('visual_evidence', 'audio_evidence') and path[4] in ('start', 'end')):
            continue
        raise error
    reference = read(materials/'chapters.json')
    chapters = submission['segments']
    errors, evidence_issues = [], []
    for issue in chapter_errors(chapters, reference):
        if issue['field'].startswith(('visual_evidence[', 'audio_evidence[')):
            evidence_issues.append(issue)
        else:
            errors.append(issue)
    yield 'evidence_issues', not evidence_issues, evidence_issues
    yield 'chapter_structure', not errors, {'errors': errors, 'evidence_context_tolerance_s': 0.5}
    if errors:
        return
    video = [s for s in media['streams'] if s['codec_type']=='video']
    audio = [s for s in media['streams'] if s['codec_type']=='audio']
    format_ok = (len(video)==len(audio)==1 and video[0]['codec_name']=='h264'
                 and audio[0]['codec_name']=='aac'
                 and video[0]['width']>=1280 and video[0]['height']>=720)
    detail = 'Expected one H.264 video at least 1280×720 and one AAC audio track'
    if format_ok:
        format_ok, detail = frame_rate_check(video[0], materials/'birds_source.mp4', sub/'final.mp4')
    yield 'release_format', format_ok, detail
    try:
        rate, narration = wavfile.read(sub/'narration.wav')
    except (OSError, ValueError) as exc:
        yield 'narration_format', False, str(exc)
        return
    sample_error = len(narration) - round(reference['duration'] * 48000)
    non_silent = bool(np.any(narration))
    narration_ok = (rate == 48000 and narration.dtype.kind == 'i'
                    and abs(sample_error) <= 1600 and non_silent)
    yield 'narration_format', narration_ok, dict(rate=rate, dtype=str(narration.dtype),
        frames=len(narration), sample_error_at_48k=sample_error, non_silent=non_silent)
    if not format_ok or not narration_ok:
        return
    source = pcm(materials/'birds_source.mp4')
    try:
        output = pcm(sub/'final.mp4')
    except subprocess.CalledProcessError:
        yield 'release_audio_decodes',False,'Could not decode final audio'
        return
    rows = []
    for chapter, truth in zip(chapters, reference['segments']):
        windows = []
        for row in chapter['original_sound_windows']:
            t0, t1 = row['start'], row['end']
            in_chapter = (math.isfinite(t0) and math.isfinite(t1)
                          and truth['start']-.001 <= t0 < t1 <= truth['end']+.001
                          and min(t1, truth['end']) > max(t0, truth['start']))
            if not in_chapter:
                windows.append(dict(valid=False, reason='invalid_chapter_interval'))
                continue
            start, end = round(t0*48000), round(t1*48000)
            expected, actual = source[start:end], output[start:end]
            voice = narration[start:end]
            if (end <= start or len(expected) != end-start or expected.shape != actual.shape
                    or len(voice) != end-start):
                windows.append(dict(valid=False, reason='window_media_unavailable'))
                continue
            silent = not np.any(voice)
            denominator = float(np.linalg.norm(expected)*np.linalg.norm(actual))
            corr = round(float(np.sum(expected*actual)/denominator), 6) if denominator else 0.0
            audible = float(np.sqrt(np.mean(actual**2))) >= 1e-5
            duration = (end-start)/48000
            windows.append(dict(valid=True, silent=silent, correlation=corr, audible=audible,
                                duration=duration, qualifies=silent and audible and corr >= .8 and duration >= 2))
        passed = (all(x['valid'] and x['silent'] for x in windows)
                  and any(x.get('qualifies', False) for x in windows))
        rows.append(dict(segment=chapter['segment'], passed=passed, windows=windows))
    yield 'original_sound_windows', all(row['passed'] for row in rows), rows
