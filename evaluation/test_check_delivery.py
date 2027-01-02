"""Host contracts for native scores and inclusive Sprite subtitle cues."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from evaluation import check_delivery


HERE = Path(__file__).resolve().parent


class DeliveryContractTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / 'submission'
        self.root.mkdir()

    def run_contract(self, task, case):
        source = HERE / task / 'contract.json'
        contract = check_delivery.read_json(source)
        # Keep the production delivery rules under test, using media-free fixtures.
        names = ['subtitles.srt'] if task in ('ensemble_dialogue_animation','group_banter_reconstruction') else []
        contract['delivery']['required'] = names
        local = self.root.parent / 'contract.json'
        local.write_text(json.dumps(contract), encoding='utf-8', newline='\n')
        output = self.root.parent / f'{task}-{case}.json'
        command = [sys.executable, '-B', str(HERE / 'check_delivery.py'), '--contract', str(local),
                   '--output-dir', str(self.root), '--result', str(output)]
        run = subprocess.run(command, capture_output=True, text=True)
        self.assertIn(run.returncode, (0, 1), run.stderr)
        return run.returncode, check_delivery.read_json(output)

    def test_native_score_choice_missing_empty_or_each_format(self):
        for task in ('piano_transcription_and_fingering', 'chordal_piano_animation'):
            for name, content, exit_code in ((None, b'', 1), ('score.mscz', b'', 1),
                                             ('score.mscz', b'score', 0), ('score.mscx', b'score', 0)):
                with self.subTest(task=task, name=name, content=content):
                    for old in self.root.glob('score.*'):
                        old.unlink()
                    if name:
                        (self.root / name).write_bytes(content)
                    code, result = self.run_contract(task, f'{name}-{len(content)}')
                    self.assertEqual(code, exit_code)
                    self.assertEqual(result['checks'][0]['status'], 'fail' if exit_code else 'ok')

    def test_native_score_symlink_leaving_delivery(self):
        target = self.root.parent / 'external.mscz'
        target.write_bytes(b'score')
        try:
            (self.root / 'score.mscz').symlink_to(target)
        except OSError:
            # Simulate filesystem resolution on hosts lacking CreateSymbolicLink.
            link = self.root / 'score.mscz'
            link.write_bytes(b'score')
            contract = {'required': [], 'one_of': [['score.mscz', 'score.mscx']]}
            original = Path.resolve
            def resolve(path, *args, **kwargs):
                return target if path == link else original(path, *args, **kwargs)
            with patch.object(type(link), 'resolve', resolve):
                verdict = check_delivery.evaluate(self.root, 'piano_transcription_and_fingering', contract)
            self.assertEqual(verdict['checks'][0]['status'], 'fail')
            return
        for task in ('piano_transcription_and_fingering', 'chordal_piano_animation'):
            code, result = self.run_contract(task, 'external')
            self.assertEqual(code, 1)
            self.assertEqual(result['checks'][0]['id'], 'delivery_links')

    def test_inclusive_subtitles_accept_one_frame_and_reject_overlap(self):
        for task in ('ensemble_dialogue_animation', 'group_banter_reconstruction'):
            for case, end, following, code in (('single', '041', '083', 0), ('reverse', '040', None, 1),
                                                ('overlap', '083', '041', 1), ('shared_end', '041', '041', 1)):
                with self.subTest(task=task, case=case):
                    text = f'1\n00:00:00,041 --> 00:00:00,{end}\nOne\n'
                    if following:
                        text += f'\n2\n00:00:00,{following} --> 00:00:00,125\nTwo\n'
                    (self.root / 'subtitles.srt').write_text(text, encoding='utf-8', newline='\n')
                    status, result = self.run_contract(task, case)
                    self.assertEqual(status, code)
                    self.assertEqual(result['checks'][0]['status'], 'fail' if code else 'ok')
        with self.assertRaises(ValueError):
            check_delivery.check_srt('1\n00:00:00,041 --> 00:00:00,041\nOne\n')


if __name__ == '__main__':
    unittest.main()
