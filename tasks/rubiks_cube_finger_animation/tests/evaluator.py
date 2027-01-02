#!/usr/bin/env python3
"""Private Rubik evaluator. Execute native replay on an isolated verifier."""
import argparse
from pathlib import Path
import sys

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS / 'scoring'))
from common import is_link, manifest, write
from settings import RUBRIC


def missing_delivery(root, rules):
    missing = []
    for name in rules['required']:
        path = root / name
        if name.endswith('/'):
            present = path.is_dir() and any(p.is_file() and p.stat().st_size for p in path.rglob('*'))
        else:
            present = path.is_file() and path.stat().st_size > 0
        if not present:
            missing.append(name)
    return missing


def blocking_files(missing, rules):
    return [name for name in missing if name == 'submission' or name in rules['core_required']]


def result_for(measured, source, hashes, missing, rubric):
    from scoring_rules import COMPONENTS, layer_0

    blocking = blocking_files(missing, rubric['layer0'])
    layer = measured.get('layer_0') or layer_0({'delivery_files': not blocking}, rubric)
    layer = dict(layer, delivery_complete=not missing)
    if blocking:
        layer = layer_0({**layer['gates'], 'delivery_files': False}, rubric) | {'delivery_complete': False}
    if missing:
        layer['passed'] = False
    score = measured.get('score')
    components = measured.get('components') or dict.fromkeys(COMPONENTS)
    if layer['early_zero_failed']:
        score = rubric['layer0']['missing_required_score']
        components = dict.fromkeys(COMPONENTS, score)
        status = 'hard_gate_failed'
    elif score is None:
        status = 'scoring_incomplete'
    else:
        status = 'offline_mock_scored' if source == 'offline_calibration' else 'scored'
    return {
        'task_id': rubric['task_id'], 'scoring_version': rubric['scoring_version'],
        'rubric_status': rubric['status'], 'frozen_before_eval': rubric['pass_criteria']['frozen_before_eval'],
        'judge_protocol': rubric['layer2']['judge_protocol'], 'status': status,
        'score': score, 'components': components, 'layer_0': layer,
        'details': measured.get('details', {}) | ({'reason': measured['reason']} if 'reason' in measured else {}),
        'passed': None, 'pass_criteria_status': rubric['pass_criteria']['status'],
        'certified': False, 'score_complete': score is not None,
        'evidence': {'kind': source, 'missing': missing, 'submission_sha256': hashes},
    }


def evaluate(submission, out, *, judge_client=None, judge_delivery=None):
    submission, out = Path(submission).absolute(), Path(out).resolve()
    if out.is_relative_to(submission.resolve()) or submission.resolve().is_relative_to(out):
        raise ValueError('Keep verifier output distinct from the submission.')
    if judge_delivery is not None:
        raise ValueError('The evaluator does not accept external or historical Judge certificates.')
    out.mkdir(parents=True, exist_ok=False)
    try:
        if not submission.is_dir() or is_link(submission):
            raise ValueError('Expected a direct submission directory.')
        before = manifest(submission)
    except (OSError, ValueError) as exc:
        result = result_for({'score': 0, 'components': {}, 'reason': str(exc)}, 'delivery', {}, ['submission'], RUBRIC)
    else:
        missing = missing_delivery(submission, RUBRIC['layer0'])
        if blocking_files(missing, RUBRIC['layer0']):
            result = result_for({'score': RUBRIC['layer0']['missing_required_score'], 'components': {},
                                 'reason': 'delivery_files: missing or empty ' + ', '.join(missing)},
                                'delivery', before, missing, RUBRIC)
        else:
            try:
                from pipeline import evaluate_native
                measured = evaluate_native(submission, out / 'stages', judge_client=judge_client)
                if manifest(submission) != before:
                    raise RuntimeError('Submission changed during scoring.')
                result = result_for(measured, 'native_measurement', before, missing, RUBRIC)
            except Exception as exc:
                result = result_for({'score': None, 'components': {}, 'reason': f'{type(exc).__name__}: {exc}'},
                                    'native_measurement', before, missing, RUBRIC)
                result['status'] = 'environment_or_evaluator_failure'
    write(out / 'eval_result.json', result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('submission', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    result = evaluate(args.submission, args.out)
    print(result['status'])
    return {'scored': 0, 'offline_mock_scored': 0, 'hard_gate_failed': 1,
            'environment_or_evaluator_failure': 2, 'scoring_incomplete': 3}[result['status']]


if __name__ == '__main__':
    raise SystemExit(main())
