"""Evidence-bound PDF, inspection and tutorial decisions using one Gemini ballot."""
import json

import gemini_api
from common import read
from settings import PROMPTS, RUBRIC
from .judging import parse_decisions
from evidence_windows import windows

CHECKLIST = read(PROMPTS / 'checklist.json')
SCORE = CHECKLIST['score']


def image(path):
    mime = 'image/jpeg' if path.suffix.lower() in ('.jpg', '.jpeg') else 'image/png'
    return gemini_api.inline_data(path.read_bytes(), mime)


def decide(client, prompt, criteria, media, call_id):
    layer = RUBRIC['layer2']
    config = layer['models']['visual']
    if type(layer['votes_per_check']) is not int or layer['votes_per_check'] != 1:
        raise ValueError('Exactly one ballot is required')
    path = gemini_api.generate_content_path(config)
    payload = gemini_api.generate_content_body(
        [{'text': prompt + '\nCriteria: ' + json.dumps(criteria)}, *media], config)
    prefix = f"{layer['judge_protocol']}:{config['model']}:{call_id}"
    response = client.request(payload, f'{prefix}:single-v1', path=path)
    try:
        return parse_decisions(response, criteria)
    except ValueError:
        # One replacement only for a finished but unusable ballot. Never
        # retry a negative decision, blocked prompt or transport error here.
        candidates = response.get('candidates') if isinstance(response, dict) else None
        if (not isinstance(candidates, list) or len(candidates) != 1
                or not isinstance(candidates[0], dict) or candidates[0].get('finishReason') != 'STOP'
                or 'error' in response or 'promptFeedback' in response):
            raise
    replacement = client.request(payload, f'{prefix}:single-v1:retry-1', path=path)
    return parse_decisions(replacement, criteria)


def missing(criteria, reason, evidence):
    return {key: {'pass': False, 'reason': reason, 'evidence': evidence} for key in criteria}


def active_key_summary(samples, frames, origin):
    pitch_names = ('C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B')
    rule = RUBRIC['layer1']['key_contact']
    # Apply the same hysteresis as physical event extraction when walking the timeline.
    by_frame, down = {}, set()
    requested = {row['frame'] for row in samples}
    for frame in frames:
        if frame['time'] < origin - 1.:
            continue
        for pitch, key in frame['keys'].items():
            depth = key['depression_m']
            if depth is None or depth <= rule['release_depth_m']:
                down.discard(int(pitch))
            elif depth >= rule['press_depth_m']:
                down.add(int(pitch))
        if frame['frame'] in requested and frame.get('source_mapping') is not None:
            by_frame[frame['frame']] = [f'{pitch_names[p % 12]}{p // 12 - 1}' for p in sorted(down)]
    return '\n'.join(f"t={row['time_seconds']:.3f}s: depressed=" + (
        '[' + ', '.join(by_frame[row['frame']]) + ']' if row['frame'] in by_frame else 'unavailable')
        for row in samples)


def evaluate(clients, prompts, music, media, duration, available_duration, *, extraction=None, origin=0.):
    client = clients['visual']
    score_payload = []
    for i, page in enumerate(sorted(music.glob('submitted-page-*.png'))):
        score_payload += [{'text': f'Submitted score page {i+1}.'}, image(page)]
    result = (decide(client, (prompts/'visual.txt').read_text(encoding='utf-8'),
              SCORE, score_payload, 'score-readability-v02') if score_payload else
              missing(SCORE, 'Required score pages are absent.', 'delivery inventory'))
    available = duration if available_duration is None else min(duration, max(0., available_duration))
    manifest = media/'inspection-manifest.json'
    schedule = read(manifest) if manifest.is_file() else []
    if not isinstance(schedule, list):
        raise ValueError('Invalid inspection schedule')
    frames = extraction['frames'] if extraction else []
    rules = RUBRIC['layer2']
    reference = prompts/rules['posture_reference_image']
    reference_part = image(reference) if frames and schedule and reference.is_file() else None
    for channel, criteria_key in (('a', 'presentation_a'), ('b', 'hands_b')):
        criteria = CHECKLIST[criteria_key]
        prompt = (prompts/f'visual_{channel}.txt').read_text(encoding='utf-8')
        rows = []
        for index, start, length in windows(duration, rules[f'channel_{channel}_window_seconds']):
            interval = f'Original-speed target interval [{start:.3f}, {start+length:.3f}) seconds.'
            payload = [{'text': interval}]
            decisions = None
            if channel == 'a':
                sheet = media/f'teaching-a-{index:02d}.jpg'
                if sheet.is_file() and start < available:
                    decisions = decide(client, prompt, criteria, [*payload, image(sheet)], f'presentation-a-{index:03d}')
            else:
                pages = [media/f'inspect-b-{index:02d}-p{page}.jpg' for page in range(2)]
                samples = [sample for sample in schedule if sample['window_index'] == index]
                if samples and reference_part and all(page.is_file() for page in pages):
                    summary = active_key_summary(samples, frames, origin)
                    payload += [{'text': 'Reference only'}, reference_part,
                                {'text': 'Independently measured depressed keys:\n' + summary}]
                    decisions = decide(client, prompt, criteria, [*payload, *map(image, pages)], f'inspection-b-{index:03d}')
            rows.append({'start': start, 'duration': length, 'decisions': decisions if decisions is not None else
                         missing(criteria, 'Required visual evidence for this window is absent.', interval)})
        result[f'_windows_{channel}'] = rows
    return result
