"""Regression coverage for Sprite's host evidence and shared Judge prompt."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave
import math
import struct

import score_review as review
import sprite_playback
import playback_receipt as playback
from sprite_objective import collect
from sprite_playback import measure_playback

TASK = Path(__file__).resolve().parents[1]
TESTS = TASK/'tests'


class BoundReviewTests(unittest.TestCase):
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
        self.root = Path(tmp.name)
        self.submission = self.root/'candidate'
        self.submission.mkdir()
        (self.submission/'README.md').write_text('sealed')
        self.path, self.checklist, self.full = review.load_protocol(TESTS)
        self.result = dict(score=None, status='pending_content_review', objective_metrics={
            'sprite_objective': {key: {'value': True, 'evidence': 'test host measurement'}
                                 for key in review.OBJECTIVE_WEIGHTS}})
        self.answers = {item['id']: dict(value=True, evidence='fixture: clip 00:12')
                        for item in self.checklist['items']}

    def grade(self, answers):
        receipt = self.root/'receipt.json'
        receipt.write_text(json.dumps(dict(bindings=review.bindings(TASK,self.submission,self.path),
                                          binary_observations=answers, model=review.MODEL,
                                          thinkingLevel='HIGH', judge_policy=review.POLICY,
                                          validation_only=True, formal_eligible=False,
                                          actual_votes=1, votes=1, evidence_sha256='a'*64)))
        review.score(TASK,self.submission,self.result,receipt,None,None)
        return self.result

    def test_critical_flags_are_diagnostics_not_score_overrides(self):
        for key in ('20-audio-1', '20-visual-1'):
            self.answers[key]['value'] = False
        result = self.grade(self.answers)
        self.assertCountEqual(result['judge_results']['critical_failures'], ['20-audio-1', '20-visual-1'])
        self.assertEqual(result['status'], 'completed')
        self.assertAlmostEqual(result['score'], 100)

    def test_zero_visual_evidence_still_scores_zero(self):
        for item in self.checklist['items']:
            if str(item.get('score_group')).startswith('V_'):
                self.answers[item['id']]['value'] = False
        result = self.grade(self.answers)
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(result['score'], 0)

    def test_full_review_keeps_formula_and_objective_weights(self):
        self.result['objective_metrics']['sprite_objective']['20-Q-toggle']['value'] = False
        self.answers['20-F01-relation']['value'] = False
        self.answers['20-F01-reveal']['value'] = False
        self.answers['20-F01-timely']['value'] = False
        result = self.grade(self.answers)
        self.assertEqual(result['status'], 'completed')
        self.assertAlmostEqual(result['score'], (45+55*5/6)*55/65)
        self.assertEqual(result['judge_results']['criterion_count'], 35)
        self.assertFalse(result['judge_results']['answers']['20-Q-toggle']['value'])

    def test_missing_measurement_or_review_does_not_become_a_no(self):
        del self.answers['20-F01-fact']
        del self.result['objective_metrics']['sprite_objective']['20-Q-rebuild']
        result = self.grade(self.answers)
        self.assertEqual(result['status'], 'infrastructure_error')
        self.assertIsNone(result['score'])
        self.assertEqual(result['judge_results']['groups']['V_fact']['pending'], 2)
        self.assertEqual(result['judge_results']['groups']['Q']['pending'], 15)

    def test_model_cannot_supply_objective_answer(self):
        self.answers['20-Q-rebuild'] = dict(value=True, evidence='README claimed success')
        result = self.grade(self.answers)
        self.assertEqual(result['status'], 'infrastructure_error')
        self.assertIsNone(result['score'])

    def test_no_toggle_leaves_34_of_35_unscored(self):
        del self.result['objective_metrics']['sprite_objective']['20-Q-toggle']
        result = self.grade(self.answers)
        self.assertEqual(result['judge_results']['answered'], 34)
        self.assertEqual(result['judge_results']['groups']['Q']['pending'], 10)
        self.assertIsNone(result['score'])
        self.assertIs(result['formal_eligible'], False)

    def test_no_machine_profile_or_no_media_location_cannot_score(self):
        receipt = self.root/'review.json'
        receipt.write_text(json.dumps(dict(bindings=review.bindings(TASK,self.submission,self.path),
                                           binary_observations=self.answers)))
        review.score(TASK,self.submission,self.result,receipt,None,None)
        self.assertIsNone(self.result['score'])
        self.answers['20-F01-fact']['evidence'] = 'Trust the plan'
        self.assertIsNone(self.grade(self.answers)['score'])

    def test_judge_failure_does_not_vote_again(self):
        with patch('score_review.subprocess.run', side_effect=subprocess.TimeoutExpired('judge', 1)) as call:
            review.score(TASK, self.submission, self.result, None, 'offline-fixture', None)
        call.assert_called_once()
        self.assertEqual(self.result['status'], 'infrastructure_error')
        self.assertIsNone(self.result['score'])

    def test_missing_reference_and_mismatched_version_prevent_calls(self):
        fake = self.root/TASK.name
        shutil.copytree(TESTS/'judge_prompts',fake/'tests/judge_prompts')
        target = fake/'tests/ground_truth/visual_reference.json'
        target.parent.mkdir()
        for missing in (True, False):
            if not missing:
                data = json.loads((TESTS/'ground_truth/visual_reference.json').read_bytes())
                data['version'] = 'unexpected'
                target.write_text(json.dumps(data))
            with patch('score_review.subprocess.run') as judge:
                review.score(fake,self.submission,self.result,None,'must-not-run',None)
            judge.assert_not_called()
            self.assertEqual(self.result['status'], 'infrastructure_error')

    def test_wrong_fact_id_rejected_even_with_current_hash(self):
        fake = self.root/'tests'
        shutil.copytree(TESTS/'judge_prompts',fake/'judge_prompts')
        shutil.copytree(TESTS/'ground_truth',fake/'ground_truth')
        path = fake/'judge_prompts/checklist.json'
        data = json.loads(path.read_bytes())
        criterion = next(row for row in data['items'] if row.get('scope'))
        criterion['scope']['fact_id'] = 'F06'
        path.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, 'Visual fact mismatch'):
            review.load_protocol(fake)

    def test_shared_gateway_prompt_contains_reference_and_only_review_items(self):
        repo = TASK.parents[1]
        spec = importlib.util.spec_from_file_location('gateway', repo/'evaluation/batch_lab_judge.py')
        gateway = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(gateway)
        materials = TASK/'environment/materials/input/source.mp4'
        media = self.submission/'accessible.mp4'
        media.touch()
        reel = self.root/'reel'
        reel.mkdir()
        def fake_ffmpeg(argv, **kw):
            if '-version' not in argv:
                Path(argv[-1]).write_bytes(b'clip')
            return subprocess.CompletedProcess(argv,0,stdout=b'')
        def fake_digest(path):
            return '0'*64 if path == materials else review.digest(path)
        def fake_ffprobe(argv):
            data = {'streams': [{'codec_type':'audio'}]} if '-show_streams' in argv else {'format': {'duration': 81}}
            return json.dumps(data).encode()
        req = dict(checklist=self.checklist)
        with (patch.object(gateway,'digest',side_effect=fake_digest),
              patch.object(gateway.subprocess,'run',side_effect=fake_ffmpeg),
              patch.object(gateway.subprocess,'check_output',side_effect=fake_ffprobe)):
            prompt, _ = gateway.common_media(req, TASK, self.submission, reel)
        for fact_id in review.FACT_IDS:
            self.assertIn(fact_id,prompt)
        self.assertIn('acceptable_variants',prompt)
        self.assertIn('earliest_knowable',prompt)
        self.assertIn('latest_useful',prompt)
        for objective_id in review.OBJECTIVE_WEIGHTS:
            self.assertNotIn(objective_id,prompt)

    def test_real_host_entry_keeps_empty_delivery_as_zero(self):
        if not (shutil.which('ffmpeg') and shutil.which('ffprobe')):
            self.skipTest('Host FFmpeg required')
        fake = self.root/TASK.name
        (fake/'environment/support').mkdir(parents=True)
        files = json.loads((TESTS/'required_host_assets.json').read_text())['files']
        for name in ['task.toml', 'tests/required_host_assets.json', *files,
                     *('tests/'+p+'.py' for p in ('host_preflight','evaluator','binary_review',
                                                  'score_review','playback_receipt','material_root'))]:
            path = fake/name
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(TASK/name, path)
        lock = fake/'environment/support/materials.lock.json'
        # Empty submissions fail before any decoding. This fixture isolates the
        # delivery outcome from the presence of externally restored source media.
        lock.write_text('{"files": []}')
        overlay_source = TASK.parents[2]/'overlay/tasks'/TASK.name/'environment/materials/input/source.mp4'
        if overlay_source.is_file():
            target = fake/'environment/materials/input/source.mp4'
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(overlay_source, target)
        candidate = self.root/'empty'
        candidate.mkdir()
        report = self.root/'report.json'
        subprocess.run([sys.executable,'-X','utf8',str(fake/'tests/evaluator.py'),
                        '--submission',str(candidate),'--report',str(report)],
                       env={**os.environ,'PYTHONUTF8':'1'},capture_output=True,check=True,timeout=30)
        data=json.loads(report.read_text(encoding='utf-8'))
        self.assertEqual((data['status'],data['score']),('hard_gate_failed',0))

    def test_receipt_requires_original_delivery_and_organizer_signature(self):
        key, receipt = self.root/'key', self.root/'browser.json'
        key.write_bytes(os.urandom(32))
        (self.submission/'ad_plan.json').write_text('{"cues": []}')
        for value in (True, False, None):
            with patch('sprite_playback.measure_playback',return_value=(value,'observer')):
                playback.produce(self.submission, receipt, key)
            def verify():
                return playback.verify(self.submission,receipt,key,playback.binding(self.submission))
            self.assertIs(verify()['value'],value)
            original = receipt.read_bytes()
            data = json.loads(original)
            data['value'] = not value
            receipt.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError,'signature'):
                verify()
            receipt.write_bytes(original)
        with self.assertRaisesRegex(ValueError,'outside'):
            playback.verify(self.submission,self.submission/'receipt',key,playback.binding(self.submission))
        (self.submission/'README.md').write_text('different')
        with self.assertRaisesRegex(ValueError,'Stale'):
            verify()

    def test_rebuild_unavailable_and_candidate_failure_are_distinct(self):
        (self.submission/'ad_plan.json').write_text('{"cues": []}')
        for reply, expected in ((RuntimeError('Docker absent'),None), ((False,'missing files'),False)):
            with (patch('sprite_objective.replay',side_effect=reply if isinstance(reply, Exception) else None,
                        return_value=reply), patch('sprite_playback.measure_playback') as browser):
                data = collect(self.submission,self.root,{})
            browser.assert_not_called()
            self.assertNotIn("20-Q-toggle",data)
            self.assertIs(data['20-Q-rebuild']['value'],expected)
            self.assertIsNone(data['20-Q-mix']['value'])


class PlaybackTests(unittest.TestCase):
    @staticmethod
    def state(t, enabled):
        def track(name, muted):
            return dict(time=t, video=name=='video', track=name, muted=muted,
                        volume=1, paused=False, rate=1, ready=4, error=None)
        return [track('video', True), track('base', enabled), track('description', not enabled),
                track('ducked', not enabled)]

    def test_progress_and_both_switches_are_necessary(self):
        for start in (False, True):
            states = self.state(1, start), self.state(1.3, not start), self.state(1.6, start)
            def exercise(seeks=0):
                return sprite_playback.assess_states(states, .3, .3, seeks)[0]
            self.assertIs(exercise(), True)
            self.assertIs(exercise(1), False)
            states[1][0]['error'] = 4
            self.assertIsNone(exercise())
            states = self.state(1, start), self.state(1.3, start), self.state(1.6, start)
            self.assertIs(exercise(), False)
            states = self.state(1, start), self.state(1, not start), self.state(1, start)
            self.assertIs(exercise(), False)

    def test_automatic_receipt_and_shared_player_bindings(self):
        import runpy
        helper = runpy.run_path(str(TASK.parents[1]/'evaluation/sprite_evidence.py'))
        with tempfile.TemporaryDirectory() as tmp:
            sub = Path(tmp)
            (sub/'player.html').write_text('fixture')
            row = dict(value=False, evidence='fixture: two clicks, no state change')
            proc = subprocess.CompletedProcess([],0,stdout=json.dumps(row).encode())
            with patch('playback_receipt.subprocess.run', return_value=proc) as worker:
                with playback.automatic(sub) as (receipt, key):
                    checked = playback.verify(sub,receipt,key,playback.binding(sub))
                    self.assertIs(checked['value'], False)
                self.assertFalse(receipt.exists())
                self.assertFalse(key.exists())
                worker.assert_called_once()
                self.assertNotIn('OMNIALE_JUDGE_COMMAND',worker.call_args.kwargs['env'])
                for task, criterion in ((TASK,'20-Q-toggle'), (TASK.parent/'card_trick_audio_description','10-Q-toggle')):
                    data = helper['measure_toggle'](task,sub)
                    self.assertIs(data['value'],False)
                    self.assertEqual(data['binding']['criterion'],criterion)
                    self.assertEqual(data['binding']['task_id'],task.name)
                with self.assertRaises(ValueError), playback.automatic(sub, Path(tmp).parent/'missing'):
                    pass
                self.assertEqual(worker.call_count, 3)

    def test_worker_failure_or_unobserved_tracks_never_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            sub = Path(tmp)
            with patch('playback_receipt.subprocess.run',return_value=subprocess.CompletedProcess([],1)):
                with self.assertRaises(RuntimeError), playback.automatic(sub):
                    pass
            states = [[self.state(t, True)[0]] for t in (1., 1.25, 1.5)]
            self.assertIsNone(sprite_playback.assess_states(states, .25, .25, 0)[0])


@unittest.skipUnless(os.getenv('OMNIALE_SPRITE_TEST_BROWSER') == '1', 'requires organizer Chromium runtime')
class BrowserTests(unittest.TestCase):
    def test_unsupported_codec_is_pending_before_opening_player(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
                'OMNIALE_SPRITE_CHROMIUM': '', 'OMNIALE_CHROME_PATH': '/host/chrome'
        }), patch('playwright.sync_api.sync_playwright') as runtime:
            for name in sprite_playback.TRACKS.values():
                (Path(folder)/name).touch()
            launch = runtime.return_value.__enter__.return_value.chromium.launch
            page = launch.return_value.new_context.return_value.new_page.return_value
            page.evaluate.return_value = ''
            result, evidence = measure_playback(folder, [{'start': 0, 'end': 1}])
            self.assertIsNone(result)
            self.assertIn('H.264', evidence)
            self.assertEqual(launch.call_args.kwargs['executable_path'], '/host/chrome')
            self.assertIs(launch.call_args.kwargs['chromium_sandbox'], True)
            page.goto.assert_not_called()

    def test_real_player_switches_tracks_and_broken_player_fails(self):
        with tempfile.TemporaryDirectory() as folder:
            sub=Path(folder)
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=blue:s=96x64:r=24:d=5',
                            '-c:v','libx264','-pix_fmt','yuv420p',str(sub/'accessible.mp4')],check=True)
            for i, name in enumerate(('base_track.wav','ducked_base_track.wav','ad_track.wav','mix.wav')):
                with wave.open(str(sub/name),'wb') as wav:
                    wav.setparams((1,2,16000,0,'NONE','not compressed'))
                    wav.writeframes(b''.join(struct.pack('<h',int(1000*math.sin(n*(.1+i*.01))))
                                             for n in range(80000)))
            sample=(TASK/'environment/materials/player.html').read_text(encoding='utf-8-sig')
            (sub/'player_config.json').write_text(json.dumps({'tracks': {
                'video':'accessible.mp4','base':'base_track.wav','ducked_base':'ducked_base_track.wav',
                'description':'ad_track.wav'}}))
            key = sub.parent/(sub.name+'.private-key')
            key.write_bytes(os.urandom(32))
            self.addCleanup(key.unlink, missing_ok=True)
            receipt = sub.parent/(sub.name+'.receipt')
            self.addCleanup(receipt.unlink, missing_ok=True)
            (sub/'ad_plan.json').write_text('{"cues":[{"start":0.5,"end":3.5}]}')
            for working in (True, False):
                player = sample if working else sample.replace('enabled=!enabled;', 'enabled=true;')
                (sub/'player.html').write_text(player,encoding='utf-8')
                playback.produce(sub, receipt, key)
                row = playback.verify(sub, receipt, key, playback.binding(sub))
                self.assertIs(row['value'], working, row['evidence'])
                self.assertIn('video seeks=', row['evidence'])


if __name__=='__main__':
    unittest.main()
