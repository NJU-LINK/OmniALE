"""Whole-clause score calculation for externally reviewed rule submissions."""
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from bpgn import parse
from evaluator import main as evaluate_cli
from grade import grade_submission
from rule_review import SUBMISSION_HEADING, assess, judge_prompt, penalties, rubric, validate_evaluation
from score import score_game
from test_scoring import approved, document, moves, A, standard_b, reference, sample_file

POINTS = rubric()
RULE_IDS = list(POINTS)
RULE_WEIGHT = next(iter(POINTS.values()))['weight']
RULE_LINES = [row['meaning'] + '。' for row in POINTS.values()]
RULES = '\n'.join(RULE_LINES) + '\n'


def decisions(text, incorrect=(), extras=(), basics=(), points=None):
    points = POINTS if points is None else points
    lines = text.splitlines()
    return {'schema': 'wr-rule-decisions/0.1', 'status': 'approved',
            'rules_sha256': hashlib.sha256(text.encode()).hexdigest(),
            'items': {
                key: {'correct': key not in incorrect,
                      'quote': lines[index] if key not in incorrect else '',
                      'reason': 'Clause adjudication: complete mechanism.' if key not in incorrect else 'A required condition is missing or incorrect.'}
                for index, key in enumerate(points)},
            'basic_repeats': list(basics),'extra_errors': list(extras)}


class AtomicJudgeScoring(unittest.TestCase):
    def test_formal_cli_uses_one_judge_request_and_preserves_original_clauses(self):
        with tempfile.TemporaryDirectory() as directory:
            submission = Path(directory)
            rules = submission / 'rules.md'
            extra_text = 'The game uses a five-minute time limit without increment.'
            text = RULES + extra_text + '\n'
            rules.write_bytes(text.encode())
            (submission / 'game.bpgn').write_text(document(moves('A', A), standard_b()), encoding='utf-8')
            reference_path = submission / 'reference.json'
            reference_path.write_text(json.dumps(reference()), encoding='utf-8')
            output_path = submission / 'eval_result.json'

            def clause(target, correct, quote):
                return {'target': target, 'correct': correct, 'quotes': [quote], 'reason': 'Reason for the verdict.'}

            r1 = clause('R1', True, RULE_LINES[0])
            r2_wrong = clause('R2', False, RULE_LINES[1])
            digest = hashlib.sha256(text.encode()).hexdigest()
            clauses = [r1, r2_wrong, clause(None, None, extra_text)]
            verdict = {'schema': 'wr-rule-judge', 'rules_sha256': digest, 'clauses': clauses}
            response = io.StringIO(json.dumps({'candidates': [
                {'finishReason': 'STOP', 'content': {'parts': [{'text': json.dumps(verdict)}]}},
            ]}))
            argv = ['evaluator.py', '--submission', str(submission), '--reference', str(reference_path),
                    '--output', str(output_path)]
            environment = {'GEMINI_ENDPOINT': 'https://example.test/v1beta/models/gemini-helium:generateContent',
                           'GEMINI_API_KEY': 'test-key'}
            with patch.object(sys, 'argv', argv), patch.dict('os.environ', environment, clear=True), \
                    patch('rule_review.urlopen', return_value=response) as request:
                self.assertEqual(evaluate_cli(), 0)
                request.assert_called_once()
                req = request.call_args.args[0]
                self.assertEqual(req.full_url, environment['GEMINI_ENDPOINT'])
                self.assertEqual(req.get_header('X-goog-api-key'), 'test-key')
                body = json.loads(req.data)
                self.assertEqual(body['generationConfig']['temperature'], 0)
                self.assertEqual(body['generationConfig']['thinkingConfig'], {'thinkingLevel': 'HIGH'})
                config = body['generationConfig']
                schema = config['responseJsonSchema']
                self.assertEqual(config['responseMimeType'], 'application/json')
                self.assertEqual(schema['required'], ['schema', 'rules_sha256', 'clauses'])
                self.assertEqual(schema['properties']['schema']['enum'], ['wr-rule-judge'])
                fields = schema['properties']['clauses']['items']
                self.assertEqual(fields['required'], ['target', 'correct', 'quotes', 'reason'])
                self.assertEqual(fields['properties']['target']['anyOf'], [
                    {'type': 'string', 'enum': RULE_IDS}, {'type': 'null'},
                ])

                report = json.loads(output_path.read_text())
                self.assertEqual(report['status'], 'scored')
                result = report['details']['rules']['evaluation']
                self.assertEqual(result['judge_clauses'], clauses)
                self.assertEqual(result['rule_judge'], {
                    'model': 'gemini-helium', 'thinking_level': 'HIGH', 'temperature': 0, 'votes': 1,
                })
                self.assertEqual(report['metrics']['rules'], 0)
                rules.unlink()
                self.assertEqual(evaluate_cli(), 0)
                request.assert_called_once()
                self.assertFalse(json.loads(output_path.read_text())['hard_gates']['rules_readable'])

            rules.write_bytes(text.encode())
            self.assertEqual([item['verdict'] for item in result['items']], ['correct', 'incorrect', 'missing'])
            self.assertEqual(result['rules']['correct_rules'], 1)
            self.assertEqual(result['rules']['extra_errors'], 1)
            self.assertEqual(result['rules']['score'], 0)
            self.assertEqual(validate_evaluation(rules, result), result)

    def test_formal_cli_writes_unscored_failure_receipts(self):
        with tempfile.TemporaryDirectory() as directory:
            submission = Path(directory)
            (submission / 'rules.md').write_bytes(RULES.encode())
            (submission / 'game.bpgn').write_text(document(moves('A', A), standard_b()), encoding='utf-8')
            reference_path = submission / 'reference.json'
            reference_path.write_text(json.dumps(reference()), encoding='utf-8')
            output_path = submission / 'eval_result.json'
            verdict_path = submission / 'verdict.json'
            verdict_path.write_text('{broken', encoding='utf-8')
            invalid = {'schema': 'wr-rule-judge', 'rules_sha256': hashlib.sha256(RULES.encode()).hexdigest(),
                       'clauses': [{'target': RULE_IDS[0], 'correct': True, 'quotes': ['not in rules.md'],
                                    'reason': 'Incorrect evidence.'}]}
            stopped = {'finishReason': 'STOP', 'content': {'parts': [{'text': json.dumps(invalid)}]}}
            environment = {'OMNIALE_GEMINI_BASE_URL': 'https://example.test/v1beta',
                           'OMNIALE_GEMINI_API_KEY': 'test-key'}
            argv = ['evaluator.py', '--submission', str(submission), '--reference', str(reference_path),
                    '--output', str(output_path)]
            offline = '--rule-decisions'
            online = '--judge-rules'
            cases = [
                ([offline, str(verdict_path)], {}, None, 'invalid_rule_decisions'),
                ([offline, str(submission / 'missing.json')], {}, None, 'invalid_rule_decisions'),
                ([online], {}, None, 'judge_configuration'),
                ([online], {**environment, 'GEMINI_ENDPOINT': 'https://example.test/models/other:generateContent'},
                 None, 'judge_configuration'),
                ([online], environment, TimeoutError(), 'judge_api_error'),
                ([online], environment, URLError('connection failed'), 'judge_api_error'),
                ([online], environment, HTTPError('https://example.test', 503, 'unavailable', {}, None),
                 'judge_api_error'),
                ([online], environment, '{broken', 'judge_invalid_response'),
                ([online], environment, {'candidates': [{'finishReason': 'MAX_TOKENS'}]},
                 'judge_incomplete_response'),
                ([online], environment, {'candidates': [stopped]}, 'judge_invalid_verdict'),
            ]
            for options, env, response, code in cases:
                with self.subTest(options=options, code=code, response=response), \
                        patch.object(sys, 'argv', argv + options), patch.dict('os.environ', env, clear=True), \
                        patch('rule_review.urlopen') as request:
                    if isinstance(response, Exception):
                        request.side_effect = response
                    elif response is not None:
                        raw = response if isinstance(response, str) else json.dumps(response)
                        request.return_value = io.StringIO(raw)
                    self.assertEqual(evaluate_cli(), 2)
                    self.assertEqual(request.call_count, int(response is not None))
                    report = json.loads(output_path.read_text())
                    self.assertEqual(report['status'], 'evaluation_error')
                    self.assertIsNone(report['score'])
                    self.assertTrue(all(report['hard_gates'].values()))
                    self.assertEqual(report['metrics'], {'rules': None, 'reconstruction': 80, 'result': 5})
                    self.assertEqual(report['details']['rules']['error']['code'], code)

    def test_formal_entry_scores_wrong_and_extra_claims_differently(self):
        with tempfile.TemporaryDirectory() as directory:
            submission = Path(directory)
            rules = submission / 'rules.md'
            correct = RULE_LINES[0]
            incorrect = 'On promotion, take a piece from the partner board to replace the pawn.'
            extra = 'The game uses a five-minute time limit without increment.'
            game = document(moves('A', A), standard_b())
            (submission / 'game.bpgn').write_text(game, encoding='utf-8')
            clauses = [
                {'target': 'R1', 'correct': True, 'quotes': [correct], 'reason': 'R1 is complete.'},
                {'target': 'R2', 'correct': False, 'quotes': [incorrect], 'reason': 'The handover of the original pawn is missing.'},
                {'target': None, 'correct': None, 'quotes': [extra], 'reason': 'The time limit is an independent extra claim.'},
            ]
            for selected, expected in [(clauses[:2], 5), (clauses, 0)]:
                with self.subTest(expected=expected):
                    text = '\n'.join(item['quotes'][0] for item in selected) + '\n'
                    rules.write_bytes(text.encode())
                    prompt_input = json.loads(judge_prompt(rules).rsplit(SUBMISSION_HEADING, 1)[1])
                    self.assertEqual(prompt_input['rules_md'], text)
                    verdicts = {'schema': 'wr-rule-judge', 'rules_sha256': prompt_input['rules_sha256'],
                                'clauses': selected}
                    report = grade_submission(submission, reference(), verdicts)
                    evaluation = report['rules']['evaluation']
                    self.assertEqual(report['scores']['rules'], expected)
                    self.assertEqual([item['verdict'] for item in evaluation['items']],
                                     ['correct', 'incorrect', 'missing'])
                    self.assertEqual([item['verdict'] for item in evaluation['extra_error_decisions']],
                                     ['extra'] if len(selected) == 3 else [])
                    self.assertEqual(evaluation['judge_clauses'], selected)
                    self.assertEqual(validate_evaluation(rules, evaluation), evaluation)


class WholeRuleScoring(unittest.TestCase):
    def evaluate(self, text, **kwargs):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'rules.md'
            path.write_bytes(text.encode())
            return assess(path, decisions(text, **kwargs))

    def test_current_reference_has_all_complete_equal_rules(self):
        points = rubric()
        self.assertTrue(points)
        self.assertEqual(set(points), {f'R{i}' for i in range(1, len(points) + 1)})
        self.assertEqual({row['weight'] for row in points.values()}, {15 / len(points)})
        self.assertEqual(sum(row['weight'] for row in points.values()), 15)
        self.assertEqual(penalties(),{'basic_repeats':5,'extra_errors':5})
        base=Path(__file__).resolve().parents[1]
        result=assess(sample_file('rules.md'),
                      json.loads((base / 'tests/ground_truth/rules-decisions.json').read_text()))
        self.assertEqual(result['rules']['score'],15)
        self.assertEqual([row['id'] for row in result['items']], list(points))
        self.assertEqual([row['awarded'] for row in result['items']], [row['weight'] for row in points.values()])

    def test_incomplete_clause_loses_the_whole_clause(self):
        text=RULES.replace(RULE_LINES[-1], 'Only some conditions are described. The complete mechanism is missing.')
        result=self.evaluate(text,incorrect=[RULE_IDS[-1]])
        self.assertEqual(result['rules']['score'],15-RULE_WEIGHT)
        self.assertEqual([row['awarded'] for row in result['items']],
                         [RULE_WEIGHT] * (len(POINTS)-1) + [0])

    def test_missing_all_has_no_rule_credit(self):
        result=self.evaluate('Partners may suggest moves.\n',incorrect=RULE_IDS)
        self.assertEqual(result['rules']['score'],0)

    def test_independent_false_rule_costs_five(self):
        text=RULES+'Each player may drop at most one piece.\n'
        extra={'quote':'Each player may drop at most one piece.','reason':'Invents a separate limit absent from the baseline and recording.'}
        result=self.evaluate(text,extras=[extra])
        self.assertEqual(result['rules']['score'],10)
        self.assertEqual(result['rules']['extra_errors'],1)

    def test_supported_or_uncertain_non_target_clauses_also_cost_five(self):
        for quote in ['The game uses a 5+0 time control.', 'Keep the boards after the game.', 'Each player may perhaps request extra time.']:
            with self.subTest(quote=quote):
                text=RULES+quote+'\n'
                result=self.evaluate(text,extras=[{'quote':quote,'reason':'The independent clause falls outside the targets regardless of its accuracy or certainty.'}])
                self.assertEqual(result['rules']['score'],10)

    def test_two_non_target_clauses_cost_ten(self):
        extras=[{'quote':'The game uses a 5+0 time control.','reason':'Time controls are outside the assignment.'},
                {'quote':'Partners may make moves for each other.','reason':'Outside the targets.'}]
        result=self.evaluate(RULES+'\n'.join(x['quote'] for x in extras),extras=extras)
        self.assertEqual(result['rules']['score'],5)

    def test_one_correct_clause_and_one_false_rule_deducts_five(self):
        text=RULES+'Each player may drop at most one piece.\n'
        extra={'quote':'Each player may drop at most one piece.','reason':'Invents an independent limit.'}
        self.assertEqual(self.evaluate(text,incorrect=RULE_IDS[1:],extras=[extra])['rules']['score'],
                         max(0,RULE_WEIGHT-5))

    def test_basic_repeat_costs_five_and_requires_baseline_evidence(self):
        text=RULES+'Partners may suggest moves.\n'
        basic={'quote':'Partners may suggest moves.','reason':'Lists an existing baseline mechanism as a separate change.',
               'baseline_basis':'environment/materials/base-rules.md#handling-pieces-and-cooperating'}
        result=self.evaluate(text,basics=[basic])
        self.assertEqual(result['rules']['score'],10)
        self.assertEqual(result['rules']['basic_repeats'],1)
        del basic['baseline_basis']
        with self.assertRaisesRegex(ValueError,'corresponding public baseline rule'):
            self.evaluate(text,basics=[basic])

    def test_both_penalty_categories_combine_without_changing_clause_awards(self):
        text=RULES+'Partners may suggest moves.Each player may drop at most one piece.\n'
        basic={'quote':'Partners may suggest moves.','reason':'Independent baseline repetition.',
               'baseline_basis':'environment/materials/base-rules.md#handling-pieces-and-cooperating'}
        extra={'quote':'Each player may drop at most one piece.','reason':'Invents an independent limit.'}
        result=self.evaluate(text,basics=[basic],extras=[extra])
        self.assertEqual(result['rules']['score'],5)
        self.assertEqual([row['awarded'] for row in result['items']],[RULE_WEIGHT] * len(POINTS))

    def test_deductions_floor_at_zero(self):
        text=RULES+'Partners may suggest moves.Each player may drop at most one piece.No piece can capture.\n'
        basic={'quote':'Partners may suggest moves.','reason':'Independent baseline repetition.',
               'baseline_basis':'environment/materials/base-rules.md#handling-pieces-and-cooperating'}
        extras=[{'quote':'Each player may drop at most one piece.','reason':'Independent frequency limit.'},
                {'quote':'No piece can capture.','reason':'Independent prohibition on captures.'}]
        self.assertEqual(self.evaluate(text,incorrect=RULE_IDS[1:],basics=[basic],extras=extras)['rules']['score'],0)

    def test_comparison_context_is_not_an_independent_basic_repeat(self):
        text=RULES.replace(RULE_LINES[0], 'The baseline allows mate by a drop, but this match prohibits it.')
        self.assertEqual(self.evaluate(text)['rules']['score'],15)

    def test_an_error_in_a_scored_clause_cannot_be_penalized_twice(self):
        text=RULES.replace(RULE_LINES[0], 'Drops may deliver immediate checkmate.')
        extra={'quote':'Drops may deliver immediate checkmate.','reason':'Contradicts the ban on checkmate by a drop.','covered_by_item':RULE_IDS[0]}
        with self.assertRaisesRegex(ValueError,'cannot also incur an extra deduction'):
            self.evaluate(text,incorrect=[RULE_IDS[0]],extras=[extra])

    def test_score_import_rejects_partial_credit_and_missing_extra_penalty(self):
        game=parse(document(moves('A',A),standard_b()))
        for evaluation in [approved(14),approved(15,errors=1),approved(15,basics=1),
                           approved(10,errors=0,correct=len(POINTS))]:
            with self.subTest(evaluation=evaluation),self.assertRaises(ValueError):
                score_game(game,reference(),evaluation)

    def test_score_import_accepts_scores_after_deductions(self):
        game=parse(document(moves('A',A),standard_b()))
        for evaluation in [approved(errors=1),approved(basics=1),
                           approved(basics=1,correct=1)]:
            report=score_game(game,reference(),evaluation)
            self.assertEqual(report['scores']['rules'],evaluation['rules']['score'])

    def test_missing_rules_scores_zero_through_formal_entry(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)
            (path/'game.bpgn').write_text(document(moves('A',A),standard_b()))
            result=grade_submission(path,reference())
            self.assertFalse(result['hard_gates']['rules_readable'])
            self.assertEqual(result['scores']['rules'],0)
            self.assertEqual(result['scores']['total'],0)

    def test_reject_mixed_or_incomplete_adjudication(self):
        with tempfile.TemporaryDirectory() as directory:
            rules = Path(directory) / 'rules.md'
            rules.write_bytes(RULES.encode())
            approved_review = decisions(RULES)
            verdict = {'schema': 'wr-rule-judge', 'rules_sha256': approved_review['rules_sha256'],
                       'clauses': []}
            incomplete = dict(approved_review['items'])
            del incomplete['R3']
            for review in [
                {**approved_review, 'items': incomplete},
                {**approved_review, 'clauses': []},
                {**verdict, 'votes': [verdict] * 3},
                {**verdict, 'rule_judge': {'model': 'other'}},
                {**verdict, 'clauses': [{'target': 'R1', 'verdict': 'correct',
                                         'quotes': [RULE_LINES[0]], 'reason': 'R1'}]},
            ]:
                with self.subTest(review=review), self.assertRaises(ValueError):
                    assess(rules, review)
            evaluation = assess(rules, approved_review)
            with self.assertRaises(ValueError):
                validate_evaluation(rules, {**evaluation, 'judge_votes': [verdict] * 3})

    def test_utf8_bom_preserves_content_and_binds_original_rule_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            submission = Path(directory)
            rules = submission / 'rules.md'
            game = submission / 'game.bpgn'
            game_text = document(moves('A', A), standard_b())
            rules.write_bytes(RULES.encode())
            game.write_bytes(game_text.encode())
            review = decisions(RULES)
            plain = grade_submission(submission, reference(), review)
            game.write_bytes(game_text.encode('utf-8-sig'))
            self.assertEqual(grade_submission(submission, reference(), review), plain)
            rules.write_bytes(RULES.encode('utf-8-sig'))
            payload = json.loads(judge_prompt(rules).rsplit(SUBMISSION_HEADING, 1)[1])
            self.assertEqual(payload['rules_md'], RULES)
            self.assertEqual(payload['rules_sha256'], hashlib.sha256(rules.read_bytes()).hexdigest())
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                assess(rules, review)
            bound = {**review, 'rules_sha256': payload['rules_sha256']}
            self.assertEqual(grade_submission(submission, reference(), bound)['scores'], plain['scores'])


class RuleEvaluationImport(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.rules_path = self.folder / 'rules.md'
        self.rules_path.write_bytes(RULES.encode())
        self.evaluation = assess(self.rules_path, decisions(RULES))
        self.evaluation_path = self.folder / 'evaluation.json'
        game_path = self.folder / 'game.bpgn'
        game_path.write_text(document(moves('A', A), standard_b()), encoding='utf-8')
        ref_path = self.folder / 'reference.json'
        ref_path.write_text(json.dumps(reference()), encoding='utf-8')
        self.command = [sys.executable, '-B', '-X', 'utf8', str(Path(__file__).with_name('score.py')),
                        str(game_path), str(ref_path), '--evaluation', str(self.evaluation_path)]

    def run_cli(self, evaluation=None, extra=()):
        self.evaluation_path.write_text(json.dumps(self.evaluation if evaluation is None else evaluation),
                                        encoding='utf-8')
        return subprocess.run(self.command + list(extra), capture_output=True, encoding='utf8')

    def assert_rejected(self, result, reason):
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stdout, '')
        self.assertIn(reason, json.loads(result.stderr)['error'])

    def test_cli_imports_evaluation_for_actual_sibling_rules(self):
        for text, incorrect, expected in [(RULES, (), 100),
                                       (RULES.replace(RULE_LINES[-1], 'Only some conditions are described.'),
                                        (RULE_IDS[-1],), 100-RULE_WEIGHT)]:
            with self.subTest(score=expected):
                self.rules_path.write_bytes(text.encode())
                evaluation = assess(self.rules_path, decisions(text, incorrect=incorrect))
                result = self.run_cli(evaluation)
                self.assertEqual(result.returncode, 0, result.stderr)
                report = json.loads(result.stdout)
                self.assertEqual(report['scores']['total'], expected)
                self.assertEqual(report['rules']['evaluation'], evaluation)

    def test_cli_rejects_missing_or_mismatched_digest(self):
        for digest in (None, '0' * 64):
            with self.subTest(digest=digest):
                evaluation = dict(self.evaluation)
                if digest is None:
                    del evaluation['rules_sha256']
                else:
                    evaluation['rules_sha256'] = digest
                self.assert_rejected(self.run_cli(evaluation), 'SHA-256')

    def test_cli_rejects_evaluation_for_changed_rules(self):
        self.rules_path.write_text('Drops may deliver immediate checkmate.\nPromotion follows the ordinary rules.\n', encoding='utf-8')
        self.assert_rejected(self.run_cli(), 'SHA-256')

    def test_cli_rejects_quotes_absent_from_actual_rules(self):
        for field in ('items', 'basic_repeat_decisions', 'extra_error_decisions'):
            with self.subTest(field=field):
                evaluation = json.loads(json.dumps(self.evaluation))
                if field == 'items':
                    evaluation['items'][0]['quote'] = 'This sentence does not occur in the submitted rules.'
                else:
                    evaluation[field] = [{'quote': 'This sentence does not occur in the submitted rules.',
                                          'reason': 'Independent deduction.', 'baseline_basis': 'Public baseline.'}]
                self.assert_rejected(self.run_cli(evaluation), 'verbatim')

    def test_cli_imports_penalty_evidence_through_existing_review_checks(self):
        text = RULES + 'Partners may suggest moves.\nEach player may drop at most one piece.\n'
        basic = {'quote': 'Partners may suggest moves.', 'reason': 'The baseline rule is listed as an independent change.',
                 'baseline_basis': 'environment/materials/base-rules.md#handling-pieces-and-cooperating'}
        extra = {'quote': 'Each player may drop at most one piece.', 'reason': 'Invents a separate frequency limit.'}
        self.rules_path.write_bytes(text.encode())
        evaluation = assess(self.rules_path, decisions(text, basics=[basic], extras=[extra]))
        result = self.run_cli(evaluation)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report['scores']['rules'], 5)
        self.assertEqual(report['scores']['total'], 90)
        self.assertEqual(report['rules']['basic_repeats'], 1)
        self.assertEqual(report['rules']['extra_errors'], 1)

    def test_cli_explicit_rules_overrides_sibling_rules(self):
        alternate = self.folder / 'alternate-rules.md'
        alternate.write_bytes(RULES.encode())
        self.rules_path.write_text('Another rules report.\n', encoding='utf-8')
        result = self.run_cli(extra=['--rules', str(alternate)])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['scores']['total'], 100)

    def test_cli_draft_evaluation_remains_pending_without_reading_rules(self):
        self.rules_path.unlink()
        result = self.run_cli({'schema': 'wr-rule-evaluation/0.1', 'status': 'draft'})
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report['rules']['status'], 'unscored')
        self.assertIsNone(report['scores']['rules'])
        self.assertIsNone(report['scores']['total'])

    def test_cli_approved_evaluation_requires_actual_rules_file(self):
        self.rules_path.unlink()
        self.assert_rejected(self.run_cli(), 'rules.md')

    def test_cli_evaluation_totals_must_agree_with_item_decisions(self):
        self.evaluation['items'][0]['correct'] = False
        self.assert_rejected(self.run_cli(), 'does not match the approved clauses and deductions')


if __name__=='__main__':
    unittest.main()
