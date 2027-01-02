"""Offline end-to-end host scoring of sealed fixtures, not real judge scores."""
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
SPRITE = 'animation_audio_description'

with patch.object(sys, 'path', [str(HERE), str(HERE.parent), *sys.path]):
    import batch_benchmark as bench

lab = bench.judge

PROBE = """if __name__ == '__main__':
    import argparse, json, os, pathlib
    parser = argparse.ArgumentParser()
    parser.add_argument('submission')
    parser.add_argument('--output', type=pathlib.Path)
    args = parser.parse_args()
    data = json.loads(pathlib.Path(__file__).with_name('probe.json').read_bytes())
    if os.getenv('OMNIALE_SPRITE_REBUILD') == 'preflight':
        data['objective_metrics']['sprite_objective']['20-Q-rebuild']['value'] = None
    args.output.write_text(json.dumps(data))
    raise SystemExit
"""

DOCKER = """import os, sys, runpy, subprocess
from pathlib import Path
from unittest.mock import patch
import playback_receipt as playback
import rebuild_delivery
sub = Path(sys.argv[1])
key, receipt = sub.parent/'playback.key', sub.parent/'playback.json'
key.write_bytes(os.urandom(32))
playback.seal(sub, receipt, key, playback.binding(sub), True, 'fixture playback')
sys.argv += ['--playback-receipt', str(receipt), '--playback-key-file', str(key)]
original = subprocess.run

def docker(cmd, **kwargs):
    assert cmd[0] == 'docker'
    mounts = {}
    for opt in cmd:
        if opt.startswith('type=bind,src='):
            src, dst = opt.split('src=',1)[1].split(',dst=',1)
            mounts[dst.split(',')[0]] = src
    mode = next(s.split('=')[1] for s in cmd if s.startswith('OMNIALE_SPRITE_REBUILD='))
    if mode == 'preflight':
        assert not any(d.startswith('/evidence/') for d in mounts)
    else:
        assert mode == 'verify' and '/regenerated' in mounts
    args = cmd[cmd.index('-B')+1:]
    assert len(Path(args[0]).parents[1].parents) >= 3
    args[0] = str(Path(__file__).with_name('evaluator.py'))
    mounts['/report/result.json'] = str(Path(mounts['/report'])/'result.json')
    return original([sys.executable, '-B', *[mounts.get(x,x) for x in args]],
                    env=dict(os.environ, OMNIALE_SPRITE_REBUILD=mode), **kwargs)

with (patch.object(os,'getuid',return_value=1000,create=True),
      patch.object(os,'getgid',return_value=1000,create=True),
      patch.object(subprocess, 'run', side_effect=docker),
      patch.object(rebuild_delivery,'replay',side_effect=lambda sub,mat,masters,cb:cb(sub))):
    runpy.run_path(str(Path(__file__).with_name('driver.py')), run_name='__main__')
"""


class CommonBenchmark(unittest.TestCase):
    def _base_fixture(self, name, metrics, **extra):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        repo = root/'repo'
        task = repo/'tasks'/name
        tests = task/'tests'
        tests.mkdir(parents=True)
        src = REPO/'tasks'/name
        shutil.copyfile(src/'task.toml', task/'task.toml')
        for path in (src/'tests').glob('*.py'):
            shutil.copyfile(path, tests/path.name)
        shutil.copytree(src/'tests/judge_prompts', tests/'judge_prompts')
        shutil.copyfile(src/'tests/legacy_rubric.json', tests/'legacy_rubric.json')
        rubric = tests/'legacy_rubric.json'
        (tests/'GT_FREEZE.json').write_text(json.dumps(dict(status='reviewed', task_id=name,
            freeze_id='offline-fixture', files=[dict(path='tests/legacy_rubric.json',
                bytes=rubric.stat().st_size, sha256=lab.digest(rubric))])))
        if name == SPRITE:
            for script in ('audio_observer.js', 'playback_audio.js'):
                shutil.copyfile(src/'tests'/script, tests/script)
            (tests/'ground_truth').mkdir()
            shutil.copyfile(src/'tests/ground_truth/visual_reference.json',
                            tests/'ground_truth/visual_reference.json')
            (tests/'docker_score.py').rename(tests/'driver.py')
            (tests/'docker_score.py').write_text(DOCKER)
        (tests/'host_preflight.py').write_text('def check_environment(*a, **k): pass\n')
        report = dict(status='pending_content_review', hard_checks=[], evaluation_errors=[],
                      objective_metrics=metrics)
        (tests/'probe.json').write_text(json.dumps({**report, **extra}))
        legacy = tests/'evaluator_legacy.py'
        legacy.write_bytes(PROBE.encode()+legacy.read_bytes())
        sub, out = root/'candidate', root/'out'
        sub.mkdir()
        (sub/'answer').write_text('candidate')
        return task, sub, out

    def sealed_fixture(self, name, metrics, **extra):
        task, sub, out = self._base_fixture(name, metrics, **extra)
        out.mkdir()
        (sub/'answer').rename(sub/'answer.mp4')
        for rel in ('instruction.md', 'tests/rubric.yaml'):
            shutil.copyfile(REPO/'tasks'/name/rel, task/rel)
        source = task/'environment/materials/fixture.txt'
        source.parent.mkdir(parents=True)
        source.write_bytes(b'offline input')
        (task/'materials.json').write_text(json.dumps(dict(task_id=name, files=[dict(
            path=source.name, bytes=source.stat().st_size, sha256=lab.digest(source))])))
        files = [dict(path=p.relative_to(task).as_posix(), sha256=lab.digest(p), bytes=p.stat().st_size)
                 for p in task.rglob('*') if p.is_file()]
        (task/'PACKAGE_RECEIPT.json').write_text(json.dumps(dict(
            task_id=name, files=files, score_weights_frozen=True)))
        return task, sub, out

    def test_nine_sealed_scores_and_one_vote_per_review(self):
        row = dict(value=True, evidence='fixture 00:01')
        cases = {
            'bird_identification_field_guide': dict(original_sound_windows=[dict(segment=i, passed=True) for i in range(1, 7)]),
            'card_trick_audio_description': dict(card_objective={'10-Q-mix': row, '10-Q-rebuild': row}),
            'cooking_error_review_video': dict(step260_review_windows=[1], event_f1=1, audio_events=dict(points=10)),
            'overlapping_meeting_subtitles': dict(preview_verified=True, caption_objective_points=73),
            'egocentric_meeting_subtitles': dict(preview_verified=True, caption_objective_points=73),
            'spatial_audio_forensics': dict(fact_accuracy=1, unsupported_focus_atoms=[], evidence_validation=dict(localized_navigation=[
                dict(record_id=i, localized_navigation=True) for i in range(17)])),
            SPRITE: dict(sprite_objective={k: row for k in ('20-Q-mix', '20-Q-rebuild')}),
            **{name: dict(objective_subtotal=dict(total=72.25)) for name in lab.OBJECTIVE},
        }
        self.assertEqual(set(cases), (lab.COMMON - {'chroma_key_and_dialogue_separation'}) | lab.OBJECTIVE)
        for name, metrics in cases.items():
            with self.subTest(task=name), patch.dict(os.environ, {
                    'PYTHONUTF8': '1', 'GEMINI_API_KEY': 'offline-test-placeholder',
                    'GEMINI_ENDPOINT': 'https://example.invalid/'}):
                task, sub, out = self.sealed_fixture(name, metrics, unresolved=['calibration check'])
                objective = name in lab.OBJECTIVE
                checklist = lab.read(task/'tests/judge_prompts/checklist.json') if not objective else {'items': []}
                measured = lab.measured_keys(checklist)
                host = dict(bindings=lab.expected_binding(task, sub) if measured else {},
                            observations={k: row for k in measured})
                answer = {'observations': {i['id']: row for i in checklist['items'] if i['id'] not in measured}}
                with (patch.object(lab, 'automatic_measurements', return_value=host),
                      patch.object(lab, 'common_media', return_value=('fixture', [sub/'answer.mp4'])),
                      patch('urllib.request.build_opener') as opener):
                    response = opener.return_value.open.return_value.__enter__.return_value
                    response.read.return_value = json.dumps(dict(modelVersion=lab.MODEL, candidates=[dict(
                        finishReason='STOP', content=dict(parts=[dict(text=json.dumps(answer))]))])).encode()
                    result = bench.run(REPO, task, sub, out)
                self.assertEqual(result['status'], 'completed', result.get('error'))
                self.assertTrue(result['formal_eligible'])
                self.assertFalse(result['validation_only'])
                self.assertFalse(result.get('unresolved'))
                self.assertEqual(result['actual_votes'], int(not objective))
                self.assertEqual(opener.return_value.open.call_count, int(not objective))
                self.assertEqual(result['package_sha256'], lab.digest(task/'PACKAGE_RECEIPT.json'))
                if not objective:
                    self.assertEqual(result['receipt_sha256'], lab.digest(out/'content_review.json'))
                self.assertAlmostEqual(result['score'], 72.25 if objective else
                                       83 if name.startswith(('overlapping_meeting_subtitles', 'egocentric_meeting_subtitles')) else 100)

    def test_wrong_input_rejected_before_technical_zero(self):
        task, sub, out = self.sealed_fixture('bird_identification_field_guide', {}, status='hard_gate_failed')
        (task/'environment/materials/fixture.txt').write_bytes(b'wrong input')
        with patch.object(lab, 'evaluate') as evaluate:
            result = bench.run(REPO, task, sub, out)
        evaluate.assert_not_called()
        self.assertEqual(result['status'], 'infrastructure_error')
        self.assertFalse(result['formal_eligible'])
        self.assertIsNone(result['score'])


if __name__ == '__main__':
    unittest.main()
