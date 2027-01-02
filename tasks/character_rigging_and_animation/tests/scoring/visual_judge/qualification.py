"""Validate protocol-bound local ballots and combine checklist points."""
import json
import math

from config import load, read, sha
from submission_checks import run_media
from visual_judge import protocol_v028 as protocol


def replay(path, delivery_hashes, reference_hash):
    record = read(path)
    if (record.get('kind') != 'offline_mock' or record.get('protocol') != protocol.VERSION
            or record.get('condition_sha256') != protocol.fingerprint()
            or record.get('submission_sha256') != delivery_hashes
            or record.get('reference_sha256') != reference_hash):
        raise ValueError('Mock ballots do not match the protocol, rubric, reference and submission')
    spec = protocol.rules()
    expected = {(w, 0) for w in range(len(spec['shot_frame_ranges']))}
    answers = {}
    for row in record['ballots']:
        key = (row['window'], row['repeat'])
        if any(type(value) is not int for value in key) or key not in expected or key in answers:
            raise ValueError('Unexpected or duplicate ballot')
        answers[key] = protocol.validate_answer(row['answer'], key[0])
    return {**protocol.aggregate(answers), 'source': 'offline_mock', 'qualified': False,
            'condition_sha256': record['condition_sha256']}


def combine_fractions(parts, judge, rubric):
    """Return unrounded objective and checklist points per category."""
    if not judge['semantic_complete']:
        raise ValueError('Complete checklist ballots required')
    values = [*parts.values(), *judge['fractions'].values()]
    if any(type(v) not in (int, float) or not math.isfinite(v) or not 0 <= v <= 1 for v in values):
        raise ValueError('Finite fractions in [0, 1] required')
    return {name: (parts[name] * row['objective'], sum(judge['fractions'][key] * weight
            for key, weight in row['checklist'].items())) for name, row in rubric['categories'].items()}


def collect(client, reference, candidate, directory):
    settings = load()['layer_2']['judge']
    condition = protocol.fingerprint(settings)
    selected = sorted({frame for window in protocol.frames_by_window() for frame in window})
    directory.mkdir()
    frames = {}
    for prefix, source in [('r', reference), ('c', candidate)]:
        image_dir = directory / prefix
        image_dir.mkdir()
        select = '+'.join(f'eq(n\\,{frame})' for frame in selected)
        run_media(['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-i', str(source),
                   '-vf', 'select=' + select, '-vsync', '0', '-threads', '1',
                   str(image_dir / '%04d.png')])
        images = sorted(image_dir.glob('*.png'))
        if len(images) != len(selected):
            raise ValueError('Incomplete visual judge frame evidence')
        for frame, path in zip(selected, images):
            frames[f'{prefix}_{frame:04d}'] = {'path': path.relative_to(directory).as_posix(),
                'sha256': sha(path), 'frame': frame, 'time_seconds': frame / 24}
    manifest = {'version': protocol.VERSION, 'rubric_sha256': sha(protocol.RUBRIC),
                'prompt_sha256': sha(protocol.PROMPT), 'condition_sha256': condition,
                'settings': settings, 'reference_sha256': sha(reference), 'film_sha256': sha(candidate),
                'frames': frames, 'grids': protocol.build_grids(directory, frames)}
    (directory / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8', newline='\n')
    answers, errors = {}, {}
    for window in range(len(protocol.frames_by_window())):
        body = protocol.request(directory, window, 0)
        try:
            raw = client.request(body, f'character_rigging_and_animation:{manifest["film_sha256"]}:{condition}:{window}',
                                 path=protocol.request_path())
            answers[window, 0] = protocol.parse_response(raw, window)
        except Exception as exc:
            errors[str(window)] = type(exc).__name__
    record = {'ballots': [{'window': w, 'repeat': r, 'answer': a} for (w, r), a in answers.items()],
              'errors': errors}
    (directory / 'ballots.json').write_text(json.dumps(record, indent=2) + '\n', encoding='utf-8', newline='\n')
    return {**protocol.aggregate(answers), 'source': 'gemini_api', 'qualified': False,
            'condition_sha256': condition}
