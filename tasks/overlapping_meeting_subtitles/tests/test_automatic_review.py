"""Offline fixtures for the private single-vote meeting adapter."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import evaluator_legacy
import score_review as review

TASK = Path(__file__).resolve().parents[1]
CHECKLIST = TASK/'tests/judge_prompts/checklist.json'


class MachineOnly(unittest.TestCase):
    def test_plural_frame_citations_still_require_a_location(self):
        row = {'value': False, 'evidence': 'Preview frames 1255 and 2350 show a cut.'}
        receipt = {'binary_observations': {'item': row}}
        self.assertEqual(review.cited_observations(receipt)['item'], row)
        row['evidence'] = 'Some preview frames show a cut.'
        with self.assertRaises(ValueError):
            review.cited_observations(receipt)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.sub = Path(tmp.name)/'candidate'
        self.sub.mkdir()
        (self.sub/'interview.ass').write_text('offline fixture')
        self.path = self.sub.parent/'fixture.json'
        items = review.read(CHECKLIST)['items']
        self.rows = {item['id']: dict(value=True, evidence='fixture: preview.mp4 00:07.2 speaker A')
                     for item in items}
        self.receipt = dict(bindings=review.bindings(TASK, self.sub, CHECKLIST),
                            binary_observations=self.rows, model=review.MODEL,
                            thinkingLevel='HIGH', votes=1, actual_votes=1, judge_policy=review.POLICY,
                            validation_only=True, formal_eligible=False, evidence_sha256='a'*64)
        self.metrics = dict(caption_objective_points=53.5, preview_verified=True)

    def score(self, command=None):
        result = dict(status='pending_content_review', objective_metrics=self.metrics)
        self.path.write_text(json.dumps(self.receipt))
        review.score(TASK, self.sub, result, None if command else self.path, command, None)
        return result

    def test_readability_and_checklist_count(self):
        self.rows[review.CASE+'-readability-overlap']['value'] = False
        result = self.score()
        self.assertEqual(result['score'], 60.5)
        self.assertEqual(result['judge_results']['criterion_count'], review.ITEM_COUNT)
        self.assertIs(result['formal_eligible'], False)
        self.assertIs(result['validation_only'], True)
        self.assertIsNone(result['passed'])

    def test_no_review_or_extra_points_without_preview_verification(self):
        with patch('score_review.subprocess.run') as call:
            self.metrics['preview_verified'] = False
            result = self.score('offline-fixture')
            self.assertEqual(result['score'], 53.5 if review.CASE=='19' else None)
            del self.metrics['preview_verified']
            self.assertIsNone(self.score('offline-fixture')['score'])
            call.assert_not_called()

    def test_single_subtitle_format_retains_only_its_own_score(self):
        ass = 'Dialogue: 0,0:00:00.00,0:00:00.27,Default,C,0,0,0,,just'
        srt = '1\n00:00:00,000 --> 00:00:00,270\nC: just\n'
        for left, right, expected in [(ass, None, 'ass'), (None, srt, 'srt'),
                                      (ass.replace(',C,', ',,'), srt, 'srt'), (ass, 'bad', 'ass')]:
            with self.subTest(left=left, right=right):
                for fmt, text in [('ass', left), ('srt', right)]:
                    path = self.sub/('interview.' + fmt)
                    if text is None:
                        path.unlink(missing_ok=True)
                    else:
                        path.write_text(text)
                result = evaluator_legacy.inspect(self.sub)
                self.assertEqual(result['status'], 'pending_content_review', result)
                metrics = result['objective_metrics']
                self.assertEqual(metrics['single_usable_format'], expected)
                self.assertEqual(metrics['ass_srt_equivalence'], 0)
                with patch('score_review.subprocess.run') as command:
                    review.score(TASK, self.sub, result, None, 'offline', None, preflight_only=True)
                    command.assert_not_called()
                self.assertEqual((result['status'], result['unresolved']), ('completed', []))
                self.assertGreater(result['score'], 0)
                self.assertLessEqual(result['score'], 40)

    def test_both_subtitle_formats_unusable(self):
        result = evaluator_legacy.inspect(self.sub)
        self.assertEqual(result['status'], 'hard_gate_failed')
        self.assertFalse(result['evaluation_errors'])

    def test_single_attempt_timeout_and_no_numeric_result(self):
        with patch('score_review.subprocess.run',side_effect=subprocess.TimeoutExpired('fixture',1)) as call:
            result = self.score('offline-fixture')
        call.assert_called_once()
        self.assertEqual(result['status'], 'infrastructure_error')
        self.assertIsNone(result['score'])

    def test_reject_incomplete_stale_or_unsupported_answers(self):
        for key, value in (('model',None), ('votes',True), ('actual_votes',2), ('formal_eligible',True),
                           ('judge_policy','other'), ('reviewers',['A']), ('evidence_sha256','')):
            with patch.dict(self.receipt, {key:value}):
                self.assertIsNone(self.score()['score'])
        first = next(iter(self.rows))
        with patch.dict(self.rows[first], evidence='README says yes'):
            self.assertIsNone(self.score()['score'])
        (self.sub/'other.txt').write_text('changed')
        self.assertIsNone(self.score()['score'])
        (self.sub/'other.txt').unlink()
        del self.rows[first]
        result = self.score()
        self.assertIsNone(result['score'])
        self.assertEqual(result['status'], 'infrastructure_error')


if __name__ == '__main__':
    unittest.main()
