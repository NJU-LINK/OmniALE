import unittest
from evaluator_impl import ROOT, read, score_groups

class EqualGroups(unittest.TestCase):
    def test_every_single_miss(self):
        rubric = read(ROOT/'tests/rubric.yaml')['layers']['L2']
        path = ROOT/'tests/judge_prompts/checklist.json'
        # The distribution does not include private prompts. Test the published
        # item IDs and weights offline; also use the actual overlay when installed.
        items = read(path)['items'] if path.is_file() else [
            {'id': f'{group}-{i:02d}', 'group': group} for group,count in rubric['items'].items()
            for i in range(1,count+1)]
        for missed in items:
            with self.subTest(item=missed['id']):
                groups = score_groups(items, {x['id']:x!=missed for x in items}, rubric)
                for group, maximum, count in [('IF',20,15),('FP',40,14),('quality',24,6)]:
                    loss = maximum/count if group==missed['group'] else 0
                    self.assertAlmostEqual(groups[group]['points'], maximum-loss)


class SingleReview(unittest.TestCase):
    def test_require_one_completed_call(self):
        from evaluator_impl import require_single_review
        receipt = dict(submission_sha256='media', checklist_sha256='checklist',
                       model='gemini-helium', thinkingLevel='HIGH', temperature=0,
                       votes=1, actual_votes=1, answers={})
        require_single_review(receipt)
        for key in ('votes', 'actual_votes'):
            for wrong in (True, 1.0, '1', 0, 3, None):
                invalid = dict(receipt)
                if wrong is None:
                    del invalid[key]
                else:
                    invalid[key] = wrong
                with self.subTest(key=key, value=wrong), self.assertRaises(ValueError):
                    require_single_review(invalid)
