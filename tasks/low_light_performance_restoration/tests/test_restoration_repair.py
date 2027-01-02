"""Round two scoring regressions; no private video required."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from restoration_picture import delivery_points, preview_checks, preview_video
from restoration_weighting import picture_points
from replay_check import midpoint_frames


class RestorationRegressions(unittest.TestCase):
    def test_preview_credit(self):
        rule = json.loads((HERE/'legacy_rubric.json').read_text())['layers']['L1']
        checks = {k: {'failures':[]} for k in rule['preview_fraction']}
        def assess():
            return delivery_points(50, 50, checks, rule['preview_fraction'])
        self.assertEqual(assess(), (50, 50))
        checks['av_audio']['failures'] = ['bad_snr']
        self.assertEqual(assess(), (50, 48))
        checks['silent_picture']['failures'] = ['wrong_master']
        self.assertEqual(assess(), (48, 48))
        checks['av_picture']['failures'] = ['wrong_master']
        self.assertEqual(assess(), (46, 48))
        self.assertEqual(delivery_points(0, 0, checks, rule['preview_fraction']), (0, 0))

    def test_wrong_video_duration(self):
        v = dict(codec_type='video',codec_name='h264',width=640,height=338,
                 avg_frame_rate='24/1',duration='27.0')
        self.assertIn('video_duration',preview_video(None,None,[v],False)['failures'])

    def test_missing_previews(self):
        checks = preview_checks(HERE/'nonexistent')
        self.assertTrue(all(value['failures'] for value in checks.values()))

    def test_picture_control(self):
        data = json.loads((HERE/'calibration_samples/l1_canny_iou/reference.json').read_text())
        m = data['objective_metrics']['restoration_picture']['metrics']
        perfect = picture_points('05', m)
        self.assertAlmostEqual(sum(perfect.values()), 50)
        for key, group in [('light_maximum_frame_tile_mae','lighting'),
                           ('protected_maximum_frame_mae','protected'),
                           ('temporal_residual','temporal'),
                           ('block_psnr_gain_db','restoration')]:
            degraded = deepcopy(m)
            degraded[key] = [0.]*4 if group == 'restoration' else 1.
            observed = picture_points('05',degraded)
            self.assertEqual(observed[group], 0., group)
            self.assertAlmostEqual(sum(observed.values()),50-perfect[group])
        degraded = deepcopy(m)
        degraded['restoration_quality_l1']['hand_contour']['error'] = 1.
        self.assertEqual(picture_points('05',degraded)['motion_boundary'], 0.)

    def test_midpoint_uses_layer_before_clipping(self):
        # Full strength clips to 255. Averaging that with 245 would incorrectly give 250.
        base = np.array([245, 10], np.uint8)
        repair = np.array([140, 117], np.uint8)
        with patch('replay_check.frames', side_effect=[[base], [repair]]):
            mid = next(midpoint_frames('source','repair'))
        np.testing.assert_array_equal(mid,[255,0])


class ReplayScoring(unittest.TestCase):
    def setUp(self):
        import tempfile
        import evaluator_legacy as evaluator
        self.task = evaluator
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.sub = self.root / 'submission'
        self.sub.mkdir()
        for name in evaluator.R['required_outputs']:
            (self.sub / name).write_text('{}' if name.endswith('.json') else 'pass')
        (self.sub / 'audio_report.json').write_text(json.dumps(dict(
            method='control', limitations='synthetic',
            checks=[dict(start=0, end=1, observation='control')])))
        (self.sub / 'project.json').write_text(json.dumps({'input':'input/damaged.mkv'}))
        source = self.root / 'environment/materials/input/damaged.mkv'
        source.parent.mkdir(parents=True)
        source.touch()

    def measure(self, failures=(), replay_ok=True, bad_audio_preview=False, historical=False):
        from types import SimpleNamespace
        def probe(path):
            kind = 'video' if path.suffix == '.mkv' else 'audio'
            return dict(format={'duration':'26'}, streams=[dict(codec_type=kind)])
        audio = SimpleNamespace(evaluate=lambda *args: dict(automatic_scores={'base':42},
                                metrics={}, hard_failures=[]), read_audio=lambda *args: None)
        visual = dict(hard_failures=list(failures), picture_objective_points=45, metrics={'repair':{}})
        previews = {k:dict(failures=[]) for k in ('silent_picture', 'av_picture', 'av_audio')}
        if bad_audio_preview:
            previews['av_audio']['failures'].append('bad_snr')
        metrics = {k:{'error':0} for k in ('onset_timing','onset_strength','natural_decay','added_pumping')}
        with (patch.object(self.task,'probe',probe), patch.object(self.task,'module',return_value=audio),
              patch('restoration_quality.audio_measurements',return_value=metrics),
              patch('restoration_weighting.audio_points',return_value={'audio':42}),
              patch('restoration_picture.evaluate',return_value=visual),
              patch('restoration_picture.preview_checks',return_value=previews),
              patch('replay_check.replay_check',return_value=(replay_ok,'test')) as replay):
            result = self.task.inspect(self.sub, historical_regrade=historical)
        self.assertFalse(result['evaluation_errors'])
        return result, replay.called

    def test_repair_failure_keeps_only_sound_with_preview_deduction(self):
        for issue in ('repair_reconstruction','empty_repair'):
            result, called = self.measure([issue], bad_audio_preview=True)
            self.assertFalse(called)
            self.assertTrue(all(c['passed'] for c in result['hard_checks']))
            metrics = result['objective_metrics']
            self.assertEqual(metrics['picture_delivery']['replay_status'], 'skipped')
            self.assertEqual(metrics['objective_subtotal']['picture'], 0)
            self.assertAlmostEqual(metrics['objective_subtotal']['total'], 42 * .96)

    def test_replay_failure_has_no_contradictory_pass(self):
        result, called = self.measure(replay_ok=False)
        self.assertTrue(called)
        self.assertTrue(all(c['passed'] for c in result['hard_checks']))
        self.assertNotIn('picture_and_replay', [c['id'] for c in result['hard_checks']])
        metrics = result['objective_metrics']
        self.assertEqual(metrics['picture_delivery']['replay_status'], 'failed')
        self.assertEqual(metrics['objective_subtotal']['total'], 42)

    def test_historical_and_missing_script_are_distinct(self):
        (self.sub/'replay.py').unlink()
        self.assertEqual(self.measure()[0]['status'], 'hard_gate_failed')
        result, called = self.measure(historical=True)
        self.assertFalse(called)
        self.assertEqual(result['objective_metrics']['picture_delivery']['replay_status'], 'not_required')
        self.assertEqual(result['objective_metrics']['objective_subtotal']['total'], 87)

    def test_bad_script_and_invalid_master_are_distinct(self):
        (self.sub/'replay.py').write_text('if :')
        result, called = self.measure()
        self.assertFalse(called)
        self.assertEqual(result['objective_metrics']['objective_subtotal']['total'], 42)
        self.assertEqual(self.measure(['master_format'])[0]['status'], 'hard_gate_failed')

    def test_probe_timeout_is_not_a_model_zero(self):
        import subprocess
        with patch.object(self.task, 'probe', side_effect=subprocess.TimeoutExpired('ffprobe', 45)):
            result = self.task.inspect(self.sub)
        self.assertTrue(result['evaluation_errors'])
        self.assertIsNone(result['score'])

    def test_script_exit_is_not_a_container_exit(self):
        import subprocess
        from replay_check import CANDIDATE_RUNNER
        script = self.sub / 'replay.py'
        for code in (125, 126, 127):
            script.write_text(f'raise SystemExit({code})')
            proc = subprocess.run([sys.executable, '-c', CANDIDATE_RUNNER, str(script)],
                                  capture_output=True, text=True, timeout=10)
            self.assertEqual(proc.returncode, 40, proc.stderr)
            self.assertIn(f'replay.py exit: {code}', proc.stderr)

    def test_runner_exit_classification(self):
        from replay_check import replay_check
        with patch('replay_check.shutil.which',return_value='docker'), patch('replay_check.subprocess.run') as run:
            for code in (125, 126, 127, 137):
                run.return_value.returncode = code
                with self.assertRaises(RuntimeError):
                    replay_check(self.root,self.sub,True)
            for code in (40, 41):
                run.return_value.returncode = code
                self.assertFalse(replay_check(self.root,self.sub,True)[0])


if __name__ == '__main__':
    unittest.main()
