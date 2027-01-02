"""Formal local grading entry: exact objects, semantic rule review, joint replay."""
import argparse
import json
from pathlib import Path
from bpgn import parse_file
from score import check_archive_format, score_game
from replay import replay_game
from rule_review import RuleReviewError, assess


def _evaluate_rules(rules_path, decisions, decisions_path, rule_judge):
    if rule_judge is None and decisions_path is None and decisions is None:
        raise RuleReviewError('rule_review_required', 'Use --judge-rules or supply --rule-decisions')
    try:
        if rule_judge is not None:
            decisions = rule_judge(rules_path)
        elif decisions_path is not None:
            decisions = json.loads(decisions_path.read_text(encoding='utf-8-sig'))
        return assess(rules_path, decisions)
    except RuleReviewError:
        raise
    except (OSError, ValueError) as exc:
        code = 'judge_invalid_verdict' if rule_judge is not None else 'invalid_rule_decisions'
        raise RuleReviewError(code, str(exc)) from exc


def grade_submission(submission, reference, decisions=None, *, rule_judge=None,
                     decisions_path=None):
    sub = Path(submission)
    rules_path = sub / 'rules.md'
    try:
        rules_path.read_text(encoding='utf-8-sig')
    except (OSError, UnicodeError):
        rules_readable = False
    else:
        rules_readable = True
    game = parse_file(sub / 'game.bpgn')
    gates = {
        'rules_readable': rules_readable,
        'game_readable': game.input_status == 'read',
        'two_board_structure': game.board_sections == {'A', 'B'},
        'archive_format': check_archive_format(game)['passed'],
    }
    gates_passed = all(gates.values())
    evaluation = error = None
    if gates_passed:
        try:
            evaluation = _evaluate_rules(rules_path, decisions, decisions_path, rule_judge)
        except RuleReviewError as exc:
            error = {'code': exc.code, 'message': str(exc)}
    report = score_game(game, reference, evaluation, replay=replay_game)
    report['hard_gates'] = gates
    if error is not None:
        report['rules'].pop('reason', None)
        report['rules'].update(status='error', error=error)
    if not gates_passed:
        for key in ('rules', 'reconstruction', 'result', 'automatic', 'total'):
            report['scores'][key] = 0
    return report

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('submission', type=Path, help='Directory containing rules.md and game.bpgn')
    parser.add_argument('reference', type=Path, help='Private wr-reference/0.1 JSON')
    parser.add_argument('--rule-decisions', type=Path, help='Private semantic decisions for this exact rules.md')
    args = parser.parse_args()

    report = grade_submission(args.submission, json.loads(args.reference.read_text(encoding='utf-8')),
                              decisions_path=args.rule_decisions)
    print(json.dumps(report, ensure_ascii=False, indent=2))

if __name__=='__main__':main()
