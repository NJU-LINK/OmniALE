"""Prepare the three blind vocal quality and similarity comparisons."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile

from evidence_verifier import EvidenceUnavailable, write
from helium_judge_helpers import call, judge_config


def prepare_listening(task, submission, materials, output):
    sys.path.insert(0, str(task / 'tests/tools'))
    try:
        from review_singing import WINDOWS, parse_checks
        from score_singing import CHECKS, PROMPTS, check_guide, judge_binding
    finally:
        del sys.path[0]
    sample, guide = submission / 'Voice.wav', materials / 'stage1/guide.wav'
    gate = check_guide(sample, guide)
    if gate['no_change'] or gate.get('unusable'):
        return
    refs = sorted((materials / 'stage1/references').glob('target_*.wav'))
    if len(refs) != 3:
        raise EvidenceUnavailable('Expected three target reference WAVs in stage1/references.')
    cfg = judge_config()
    result = dict(judge_binding(sample, refs, guide), status='pilot', model=cfg['model'], dimensions={}, windows=WINDOWS)
    for dimension, weights in CHECKS.items():
        result['dimensions'][dimension] = {check: [None] * len(WINDOWS) for check in weights}
    with tempfile.TemporaryDirectory(prefix='omniale-voice-') as tmp:
        tmp = Path(tmp)

        def excerpt(source, name, start, end):
            target = tmp / f'{name}.wav'
            subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-ss', str(start), '-i', str(source),
                            '-t', str(end-start), '-vn', '-ar', '16000', '-ac', '1', str(target)],
                           check=True, timeout=45)
            return target

        references = [(excerpt(path, f'ref{i}', 2, 8), 'audio/wav', f'R{i}') for i, path in enumerate(refs, 1)]

        def review(dimension, index, bounds):
            start, end = bounds
            candidate = excerpt(sample, f'{dimension}-{index}', start, end)
            label = None
            media = [(candidate, 'audio/wav', 'X')]
            if dimension == 'timbre_similarity':
                label = secrets.choice('AB')
                control = excerpt(guide, f'guide-{index}', start, end)
                media = [(candidate if text == label else control, 'audio/wav', text) for text in 'AB'] + references
            prompt = PROMPTS[dimension].read_text(encoding='utf-8-sig')

            def validate(payload):
                rows = parse_checks(payload, dimension, label)
                if any(row is None for row in rows.values()):
                    raise ValueError('Missing vocal listening evidence')
                return rows

            rows = call(prompt, media, validate, label=f'voice {dimension} window {index+1}', audit_dir=output)
            return dimension, index, rows

        from concurrent.futures import as_completed
        with ThreadPoolExecutor(max_workers=3) as pool:
            jobs = [pool.submit(review, dimension, index, bounds)
                    for dimension in CHECKS for index, bounds in enumerate(WINDOWS)]
            failures = []
            for job in as_completed(jobs):
                try:
                    dimension, index, rows = job.result()
                except EvidenceUnavailable as exc:
                    failures.append(str(exc))
                    continue
                for check, row in rows.items():
                    result['dimensions'][dimension][check][index] = row
                write(output / 'listening.json', result)
            if failures:
                raise EvidenceUnavailable('; '.join(failures))
    result['status'] = 'accepted'
    write(output / 'listening.json', result)
