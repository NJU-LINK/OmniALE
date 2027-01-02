"""V3 checks for project evidence and pulse comparison boundaries."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pulse_comparison import summarize
from static_project import inspect_project


class PulseTests(unittest.TestCase):
    def test_difference_limits(self):
        for pixels, count, reason in ((0, 240, 'insufficient visible difference'),
                                      (11, 240, 'insufficient visible difference'),
                                      (12, 2, 'insufficient visible difference'),
                                      (12, 3, 'paired'), (12960, 3, 'paired'),
                                      (12961, 3, 'non-local changes')):
            with self.subTest(pixels=pixels, count=count):
                areas = [pixels] * count + [0] * (240 - count)
                rows = [dict(area=n, strength=n * 18) for n in areas]
                result = summarize(rows, [0.] * 240)
                self.assertEqual(result['reason'], reason)
                self.assertIsNone(result['area_weighted_response_correlation'])


class ProjectTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root/'project').mkdir()
        self.assets = ['input/brand_B_10s.wav', 'input/red_deer_live_action.mp4']
        (self.root/'project/revision.json').write_text(json.dumps({'audio_path': self.assets[0]}))
        self.entry = self.root/'render.py'
        self.entry.write_text('''raise RuntimeError('must never run')
from project import draw
p.add_argument('--mode')
p.add_argument('--output')
p.add_argument('--config')
if mode == 'revision':
    draw.render(config)
else:
    draw.render(defaults)
''')
        self.module = self.root/'project/draw.py'
        self.module.write_text('''import cv2
from math import sin

def render(cfg):
    return paint(cfg['pulse_amount'], cfg['audio_path'], cfg.get('cursor_delay_s'),
                 cfg.antler_overflow_px, cfg.ui_gradient, cfg.path_text)
''')

    def evaluate(self, **overrides):
        data = dict(resources=self.assets, dependencies=['cv2'])
        data.update(overrides)
        (self.root/'edit_map.json').write_text(json.dumps(data))
        return inspect_project(self.root, dict(project=True, diagnostics=True, mapping=True), True)

    def test_follows_import_without_execution(self):
        checks, excerpts = self.evaluate()
        self.assertTrue(all(c['value'] for c in checks.values()))
        self.assertIn('project/draw.py', excerpts)
        self.assertIn('render.py', excerpts)

    def test_invalid_declaration_is_local_to_resource_point(self):
        for args in [dict(dependencies=[]), dict(resources=42), dict(resources=[]),
                     *[dict(resources=self.assets+[p]) for p in (
                         'project/missing.ttf', '../outside', 'project/'+'a'*4096, 'project/\0')]]:
            checks, _ = self.evaluate(**args)
            self.assertEqual([k for k,c in checks.items() if not c['value']], ['07-ENG-3-1'])

    def test_decoy_fields_do_not_establish_config_use(self):
        self.module.write_text(self.module.read_text().replace('cfg.path_text', '"fixed"') +
                               "\n# cfg.path_text\ncfg.get('path_text')\nprint(cfg['path_text'])\n")
        checks, _ = self.evaluate()
        self.assertFalse(checks['07-ENG-4-1']['value'])

    def test_mode_label_in_metadata_is_not_dispatch(self):
        self.entry.write_text("meta = {'label': 'revision'}\n")
        checks, _ = self.evaluate()
        self.assertFalse(checks['07-ENG-2-1']['value'])
        self.assertFalse(checks['07-ENG-1-1']['value'])
