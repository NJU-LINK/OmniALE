#!/usr/bin/env python3
"""Evaluate a collected Bughouse delivery and write a verifier receipt."""
import argparse
from functools import partial
import json
from pathlib import Path
import tomllib

from rule_review import request_rule_review

CASE = Path(__file__).resolve().parents[1]
REFERENCE = CASE / 'tests/ground_truth/reference.json'


def evaluate(submission, reference, decisions=None, *, rule_judge=None,
             decisions_path=None):
    from grade import grade_submission

    metadata = tomllib.loads((CASE / 'task.toml').read_text(encoding='utf-8'))
    details = grade_submission(submission, reference, decisions,
                               rule_judge=rule_judge,
                               decisions_path=decisions_path)
    if 'error' in details['rules']:
        status = 'evaluation_error'
    elif not all(details['hard_gates'].values()):
        status = 'hard_gate_failed'
    else:
        status = 'scored'
    return {
        'task_id': metadata['task_id'],
        'status': status,
        'score': details['scores']['total'],
        'hard_gates': details['hard_gates'],
        'metrics': {key: details['scores'][key] for key in ('rules', 'reconstruction', 'result')},
        'details': details,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--submission', type=Path, required=True, help='Collected output directory')
    parser.add_argument('--reference', type=Path, default=REFERENCE)
    parser.add_argument('--materials-dir', type=Path, default=CASE / 'environment/materials',
                        help='Verified issued materials directory containing base-rules.md')
    rule_review = parser.add_mutually_exclusive_group()
    rule_review.add_argument('--rule-decisions', type=Path, help='Replay a saved verdict for this exact rules.md offline')
    rule_review.add_argument('--judge-rules', action='store_true',
                             help='Review rules.md with one Gemini Helium HIGH request (default)')
    parser.add_argument('--output', type=Path, default=Path('results/verifier/score.json'))
    args = parser.parse_args()

    use_live_judge = args.rule_decisions is None
    output = args.output

    try:
        reference = json.loads(args.reference.read_text(encoding='utf-8'))
        result = evaluate(
            args.submission, reference, decisions_path=args.rule_decisions,
            rule_judge=partial(request_rule_review, baseline=args.materials_dir / 'base-rules.md')
            if use_live_judge else None,
        )
    except Exception as exc:
        result = {'task_id': CASE.name, 'status': 'evaluation_error', 'score': None,
                  'error': f'{type(exc).__name__}: {exc}'}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + '\n',
                      encoding='utf-8')
    return 2 if result['score'] is None else 0


if __name__ == '__main__':
    raise SystemExit(main())
