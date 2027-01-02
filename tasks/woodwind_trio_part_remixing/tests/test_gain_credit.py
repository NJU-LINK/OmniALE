"""Control level matching and residual energy independently, without private stems."""
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

import numpy as np


class GainCredit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location('urmp_test', Path(__file__).with_name('evaluator_impl.py'))
        cls.scorer = importlib.util.module_from_spec(spec)
        with patch.object(Path, 'read_text', return_value='{"fs": 8000}'):
            spec.loader.exec_module(cls.scorer)
        cls.scorer.FS = 8000
        t = np.arange(40000) / 8000
        tones = np.sin(2*np.pi*t[:, None]*np.array([431, 673, 947, 1301])) * .08
        cls.stems = tones[:, :3]
        cls.noise = tones[:, 3]

    def test_sdr_boundary_preserves_independent_gains(self):
        for weights in ([1, 10**(-6/20), 1], [10**(4/20), 1, 1], [1, 0, 1]):
            target = self.stems @ weights
            scale = np.linalg.norm(target-self.stems.sum(axis=1)) / np.linalg.norm(self.noise)
            for sdr in (-1.45, -.01, .01):
                with self.subTest(weights=weights, sdr=sdr):
                    result = self.scorer.sound_scores(target + self.noise*scale*10**(-sdr/20), self.stems, weights)
                    self.assertEqual(result['edit_sdr_db'], sdr)
                    self.assertEqual((result['gain_points'], result['window_points']), (25, 15))
                    self.assertEqual(result['audio_score'], round(40 + 60*max(sdr,0)/22, 2))

    def test_correct_unchanged_and_wrong_direction(self):
        weights = [1, 10**(-6/20), 1]
        target = self.stems @ weights
        original = self.stems.sum(axis=1)
        for audio, expected in ((target, 100), (original, 0), (2*original-target, 0)):
            self.assertEqual(self.scorer.sound_scores(audio, self.stems, weights)['audio_score'], expected)

    def test_no_active_window_does_not_invent_local_credit(self):
        weights = [1, 0, 1]
        x = self.stems[:8000]
        result = self.scorer.sound_scores(x @ weights, x, weights)
        self.assertEqual((result['active_windows'], result['window_points'], result['audio_score']), (0, 0, 85))
