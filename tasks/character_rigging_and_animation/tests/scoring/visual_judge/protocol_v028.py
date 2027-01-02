"""Reference-defined events, immutable evidence, paired grids and score aggregation."""
from pathlib import Path
import hashlib
import json
import math

import gemini_api
from config import TESTS, RUBRIC as SCORE_RUBRIC, load, read, sha

LAYER = load()['layer_2']
RUBRIC = TESTS / LAYER['checklist']
PROMPT = TESTS / LAYER['prompt']
VERSION = LAYER['protocol']


def canonical_hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()


def rules():
    spec = read(RUBRIC)
    if type(spec['repeats']) is not int or spec['repeats'] != 1:
        raise ValueError('Exactly one ballot per window is required')
    return spec


def frames_by_window():
    spec = rules()
    return [sorted(set(range(start, end, spec['sampling_stride_frames'])) | {start, end-1} |
                   {f for c in spec['checks'] if c['window'] == w for f in c['frames']})
            for w, (start, end) in enumerate(spec['shot_frame_ranges'])]


def checks(window):
    return [c for c in rules()['checks'] if c['window'] == window]


def fingerprint(effective=None):
    if effective is None:
        effective = load()['layer_2']['judge']
    return canonical_hash({'protocol': VERSION, 'scoring_rubric': sha(SCORE_RUBRIC),
                           'checklist': sha(RUBRIC), 'prompt': sha(PROMPT), 'judge': effective})


def sampling_parameters(config):
    return gemini_api.sampling_parameters(config)


def request_path():
    return gemini_api.generate_content_path(load()['layer_2']['judge'])


def schema(window=None):
    """Guide Gemini's JSON output while validate_answer enforces the full contract."""
    expected = rules()['checks'] if window is None else checks(window)
    evidence = {'type': 'OBJECT', 'properties': {
        'reference_frame': {'type': 'STRING', 'description': 'Exactly ONE frame ID, without timestamp, spaces or list.'},
        'candidate_frame': {'type': 'STRING', 'description': 'Exactly ONE candidate frame ID at the same timestamp as reference_frame.'},
        'observation': {'type': 'STRING'}},
        'required': ['reference_frame', 'candidate_frame', 'observation']}
    check = {'type': 'OBJECT', 'properties': {
        'id': {'type': 'STRING', 'enum': [c['id'] for c in expected]},
        'label': {'type': 'STRING', 'enum': ['met', 'unmet', 'unjudgeable']},
        'evidence': {'type': 'ARRAY', 'items': evidence},
        'reason': {'type': 'STRING'}},
        'required': ['id', 'label', 'evidence', 'reason']}
    return {'type': 'OBJECT', 'properties': {
        'window': {'type': 'INTEGER'},
        'checks': {'type': 'ARRAY', 'items': check}},
        'required': ['window', 'checks']}


def validate_answer(answer, window):
    if not isinstance(answer, dict) or set(answer) != {'window', 'checks'} or type(answer['window']) is not int or answer['window'] != window:
        raise ValueError('Invalid window/answer schema')
    expected = {c['id']: c for c in checks(window)}
    if not isinstance(answer['checks'], list) or len(answer['checks']) != len(expected):
        raise ValueError('Exactly all applicable reference checks are required')
    seen = set()
    for row in answer['checks']:
        if not isinstance(row, dict) or set(row) != {'id', 'label', 'evidence', 'reason'}:
            raise ValueError('Invalid check schema')
        ident = row['id']
        if not isinstance(ident, str) or ident not in expected or ident in seen or row['label'] not in rules()['labels']:
            raise ValueError('Unknown/duplicate check or invalid label')
        seen.add(ident)
        if not isinstance(row['reason'], str) or not 8 <= len(row['reason'].strip()) <= 1800:
            raise ValueError('Concrete bounded reason required')
        if not isinstance(row['evidence'], list) or len(row['evidence']) > 12:
            raise ValueError('Invalid evidence count')
        allowed = frames_by_window()[window] if expected[ident]['criterion'] == 'shape' else expected[ident]['frames']
        timestamps = set()
        for ev in row['evidence']:
            if not isinstance(ev, dict) or set(ev) != {'reference_frame', 'candidate_frame', 'observation'}:
                raise ValueError('Invalid evidence schema')
            ref, candidate = ev['reference_frame'], ev['candidate_frame']
            if ref not in {f'r_{f:04d}' for f in allowed} or candidate != 'c_' + ref[2:]:
                raise ValueError('Evidence must cite paired timestamps within the required event')
            if not isinstance(ev['observation'], str) or not 8 <= len(ev['observation'].strip()) <= 1400:
                raise ValueError('Concrete bounded observation required')
            timestamps.add(ref)
        if row['label'] != 'unjudgeable' and len(timestamps) < 2:
            raise ValueError('Two distinct evidence timestamps are required')
    return answer


def aggregate(answers):
    spec = rules()
    expected = {(window, 0) for window in range(len(spec['shot_frame_ranges']))}
    if not answers.keys() <= expected:
        raise ValueError('Unexpected Judge ballot window or repeat')
    by_id = {row['id']: row['label'] for (window, _), answer in answers.items()
             for row in validate_answer(answer, window)['checks']}
    items = []
    for check in spec['checks']:
        raw_label = by_id.get(check['id'])
        label = raw_label if raw_label in ('met', 'unmet') else None
        items.append({**{key: check[key] for key in ('id', 'window', 'actor', 'criterion', 'critical')},
                      'label': label, 'status': 'resolved' if label is not None else 'unresolved',
                      'ballot_label': raw_label, 'fraction': spec['labels'].get(label)})
    complete = all(row['fraction'] is not None for row in items)
    groups = {}
    for actor, criterion in [('Koro', 'action'), ('Koro', 'shape'), ('Oti', 'action'), ('Oti', 'shape'), (None, 'face')]:
        selected = [r for r in items if r['criterion'] == criterion and (actor is None or r['actor'] == actor)]
        groups[f'{actor}/{criterion}' if actor else criterion] = (
            sum(r['fraction'] for r in selected)/len(selected) if all(r['fraction'] is not None for r in selected) else None)
    return {'status': 'judge_complete' if complete else 'judge_incomplete', 'items': items, 'fractions': groups,
            'trial_fraction': sum(r['fraction'] for r in items)/len(items) if complete else None,
            'collection_complete': answers.keys() == expected, 'semantic_complete': complete,
            'exclusions': spec['exclusions'],
            'aggregation': spec['aggregation_policy']}


def verify_bundle(directory):
    directory = Path(directory).resolve(); manifest = read(directory / 'manifest.json')
    if manifest.get('version') != VERSION:
        raise ValueError('Unsupported evidence version')
    if manifest['rubric_sha256'] != sha(RUBRIC) or manifest['prompt_sha256'] != sha(PROMPT):
        raise ValueError('Rubric/prompt changed; prepare new evidence and recalibrate')
    if manifest['settings'] != load()['layer_2']['judge']:
        raise ValueError('Unexpected judge settings')
    if manifest['condition_sha256'] != fingerprint(manifest['settings']):
        raise ValueError('Judge condition mismatch')
    expected = {f'{p}_{f:04d}' for fs in frames_by_window() for f in fs for p in ('r', 'c')}
    if set(manifest['frames']) != expected:
        raise ValueError('Missing or extra evidence frames')
    for ident, row in manifest['frames'].items():
        path = (directory / row['path']).resolve()
        if not path.is_relative_to(directory) or sha(path) != row['sha256']:
            raise ValueError('Evidence path/hash mismatch')
        if row['frame'] != int(ident[2:]) or not math.isclose(row['time_seconds'], row['frame']/24):
            raise ValueError('Evidence timestamp mismatch')
    for row in manifest['grids']:
        path = (directory / row['path']).resolve()
        if not path.is_relative_to(directory) or sha(path) != row['sha256']:
            raise ValueError('Grid path/hash mismatch')
    expected_grids = [(w, 0, i//3, fs[i:i+3]) for w, fs in enumerate(frames_by_window())
                      for i in range(0, len(fs), 3)]
    if [(g['window'], g['repeat'], g['index'], g['frames']) for g in manifest['grids']] != expected_grids:
        raise ValueError('Grid coverage/order mismatch')
    return manifest


def build_grids(directory, frames):
    from PIL import Image, ImageDraw
    directory = Path(directory); (directory / 'grids').mkdir()
    rows = []
    for w, fs in enumerate(frames_by_window()):
        for i in range(0, len(fs), 3):
            batch = fs[i:i+3]
            grid = Image.new('RGB', (1280, 386*len(batch)), '#f0f0f0')
            draw = ImageDraw.Draw(grid)
            for j, f in enumerate(batch):
                for col, prefix in enumerate(('r', 'c')):
                    ident = f'{prefix}_{f:04d}'; row = frames[ident]
                    x, y = col*640, j*386
                    with Image.open(directory / row['path']) as im:
                        if im.size != (640, 360): raise ValueError('640x360 evidence required')
                        grid.paste(im.convert('RGB'), (x, y + 26))
                    draw.text((x+8, y+7), f"{ident} | {'REFERENCE' if prefix == 'r' else 'CANDIDATE'} | t={f/24:.6f}s", fill='black')
            path = directory / 'grids' / f'w{w}_r0_{i//3:02d}.png'; grid.save(path)
            rows.append({'window': w, 'repeat': 0, 'index': i//3, 'frames': batch,
                         'path': path.relative_to(directory).as_posix(), 'sha256': sha(path)})
    return rows


def request(directory, window, repeat):
    if type(window) is not int or not 0 <= window < len(frames_by_window()):
        raise ValueError('Invalid judge window')
    if type(repeat) is not int or repeat != 0:
        raise ValueError('Invalid judge repeat')
    directory = Path(directory)
    manifest = verify_bundle(directory)
    parts = [{'text': json.dumps({'window': window, 'checks': checks(window),
                'excluded': [x for x in rules()['exclusions'] if x['window'] == window]}, ensure_ascii=False)}]
    for grid in manifest['grids']:
        if grid['window'] == window and grid['repeat'] == repeat:
            data = (directory / grid['path']).read_bytes()
            if hashlib.sha256(data).hexdigest() != grid['sha256']:
                raise ValueError('Grid changed before send')
            parts.append(gemini_api.inline_data(data, 'image/png'))
    config = manifest['settings']
    body = gemini_api.generate_content_body(parts, config)
    body['systemInstruction'] = {'parts': [{'text': PROMPT.read_text(encoding='utf-8')}]}
    body['generationConfig'].update(sampling_parameters(config), responseSchema=schema(window))
    return body


def parse_response(response, window):
    return validate_answer(gemini_api.parse_json(response), window)
