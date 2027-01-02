import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS.parents[2] / 'evaluation'))
sys.path.insert(0, str(TESTS))
import auto_score_evidence
import auto_score_measurements
import numpy as np
import strict_grade


class ReplayTests(unittest.TestCase):
    def test_timing_does_not_depend_on_reconstruction(self):
        items = json.loads((TESTS/'judge_prompts/checklist.json').read_text())['items']
        obs = {item['id']: {'value': True} for item in items}
        rows = [dict(active=100, color=0., edge=0., motion=0.)] * 240
        with tempfile.TemporaryDirectory() as folder, patch.object(strict_grade, 'measure', return_value=rows):
            root = Path(folder)
            data = root/'obs.json'
            data.write_text(json.dumps({'observations': obs}))
            result = strict_grade.grade(root/'ref', root/'r', root/'e', data, root)
            self.assertEqual(result['audio'], 15)
            self.assertEqual(result['picture'], 6)
            obs['07-A_events-1-1']['value'] = False
            data.write_text(json.dumps({'observations': obs}))
            result = strict_grade.grade(root/'ref', root/'r', root/'e', data, root)
            self.assertEqual(result['audio'], 13)

    def test_missing_control_deducts_only_three_points(self):
        items = json.loads((TESTS/'judge_prompts/checklist.json').read_text())['items']
        available = dict(revision=True, reconstruction=True, pulse_off=False, audio=True,
                         project=True, mapping=True, diagnostics=True)
        metrics = dict(available=available, delivery_checks=[
            dict(id='revision_track_integrity', passed=True, detail=dict(correlation=1., gain_db=0.)),
            dict(id='control_csv_format', passed=True)],
            objective_control_measurements=dict(control_mean_absolute_error=0., peak_error_seconds={}))
        with tempfile.TemporaryDirectory() as folder, patch.object(
                auto_score_measurements, 'audio', return_value=np.ones(2)), patch(
                'static_project.inspect_project', return_value=({}, {})):
            root = Path(folder)
            local, pair = auto_score_measurements.animation(TESTS.parent, root,
                                                            {'objective_metrics': metrics}, root)
            self.assertIsNone(pair)
            self.assertEqual({k for k, v in local.items() if not v['value']},
                             {i['id'] for i in items if i.get('score_group') == 'A_pulse'})
            obs = {i['id']: local.get(i['id'], {'value': True}) for i in items}
            data = root/'obs.json'
            data.write_text(json.dumps({'observations': obs}))
            rows = [dict(active=100, color=1., edge=1., motion=1.)] * 240
            with patch.object(strict_grade, 'measure', return_value=rows):
                result = strict_grade.grade(root/'ref', root/'r', root/'e', data, root)
            self.assertEqual((result['picture'], result['audio'], result['engineering']), (80, 12, 5))

    def test_judge_cannot_assume_missing_pulse_evidence(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            metrics = {'available': {}, 'delivery_checks': []}
            (root/'initial.json').write_text(json.dumps({'objective_metrics': metrics}))
            items = {'07-A_pulse-1-1': {'score_group': 'A_pulse'}}
            batches = auto_score_evidence.evidence_batches(TESTS.parent, root, root, '07', items, archive=root)
            with self.assertRaisesRegex(RuntimeError, 'paired pulse'):
                next(batches)
