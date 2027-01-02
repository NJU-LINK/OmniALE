#!/usr/bin/env python3
"""Private evaluator. Execute native replay on an isolated verifier."""
import argparse
from pathlib import Path
import sys

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS / 'scoring'))
from common import is_link, manifest, write
from settings import RUBRIC
from scoring_rules import layer_zero, score_status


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
    alternatives = rules.get('native_score_one_of', [])
    if alternatives and not any((root / p).is_file() and (root / p).stat().st_size for p in alternatives):
        missing.append(' or '.join(alternatives))
    return missing


def result_for(measured, source, hashes, missing, rubric):
    result = {'score': None, 'components': {}, 'details': {}, **measured}
    gates = {**result.get('layer_0', {}).get('gates', {}), 'delivery_files': not missing}
    if source == 'delivery':
        gates['scorable_delivery'] = False
    result['layer_0'] = layer_zero(gates, rubric['layer0'])
    if result['layer_0']['early_zero_failed']:
        result['score'] = rubric['layer0']['missing_required_score']
    status = score_status(result['score'], result['layer_0'], offline=source == 'offline_calibration')
    return {
        'task_id': rubric['task_id'], 'scoring_version': rubric['scoring_version'],
        'rubric_status': rubric['status'], 'frozen_before_eval': rubric['pass_criteria']['frozen_before_eval'],
        'judge_protocol': rubric['layer2']['judge_protocol'], **result, 'status': status,
        'passed': None, 'pass_criteria_status': rubric['pass_criteria']['status'],
        'certified': False, 'score_complete': result.get('score') is not None,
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
        result = result_for({'score': 0, 'details': {'reason': str(exc)}}, 'delivery', {}, ['submission'], RUBRIC)
    else:
        missing = missing_delivery(submission, RUBRIC['layer0'])
        # B also requires an independently measured performance MIDI.
        sources = ['performance.mid', 'score.pdf', ' or '.join(RUBRIC['layer0']['native_score_one_of'])]
        if all(name in missing for name in sources):
            result = result_for({'score': RUBRIC['layer0']['missing_required_score'], 'components': {}},
                                'delivery', before, missing, RUBRIC)
        else:
            try:
                from pipeline import evaluate_native
                measured = evaluate_native(submission, out / 'stages', judge_client=judge_client)
                if manifest(submission) != before:
                    raise RuntimeError('Submission changed during scoring.')
                result = result_for(measured, 'native_measurement', before, missing, RUBRIC)
            except Exception as exc:
                result = result_for({'score': None, 'details': {'reason': f'{type(exc).__name__}: {exc}'}},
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
