"""Isolate delivery deductions from the separately bound human observations."""
from pathlib import Path
from unittest.mock import patch
import unittest
import numpy as np

from evaluator_legacy import temporal_matte, delivery_adjusted_points


class PartialCredit(unittest.TestCase):
    def test_occlusion_vs_flicker(self):
        def layer(path, *args, **kwargs):
            n = int(path.stem)
            rgba = np.zeros((2, 3, 4), np.uint8)
            rgba[:, n % 3, 3] = 255
            if path.parent.name == 'foreground_2' and n == 41:
                rgba[...,3] = 0
            return rgba
        with patch.dict(temporal_matte.__globals__, read_png=layer):
            self.assertEqual(temporal_matte(Path('.'), 1)['factor'], 1)
            self.assertAlmostEqual(temporal_matte(Path('.'), 2)['factor'], 97/99)

    def test_local_delivery_loss(self):
        frames = [dict(clip=1,points=35), dict(clip=2,points=35)]
        clips = [dict(clip=1,consistent=False), dict(clip=2,consistent=True,matte=dict(factor=.8))]
        self.assertEqual(delivery_adjusted_points(frames,{1:True,2:True},clips,False,5), (28,0))
        clips[0]['consistent'] = True
        self.assertEqual(delivery_adjusted_points(frames,{1:True,2:False},clips,True,5), (35,5))
