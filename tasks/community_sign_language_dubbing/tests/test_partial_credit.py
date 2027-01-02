import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import evaluator_legacy as evaluator
import jsonschema
import numpy as np
from evaluator_legacy import measure_replies, score_replies, outside_reply, read, TRUTH


class LeakAttribution(unittest.TestCase):
    def test_limits_and_boundaries(self):
        truth = read(TRUTH / 'dialogue.json')
        turns = truth['segments']
        track = np.zeros(truth['frame_count'] * 1600, dtype=np.int16)
        for row in turns:
            track[row['reply_start_frame']*1600] = 1000
            track[row['reply_end_frame']*1600-1] = -1000
        track[0] = -58
        self.assertTrue(all(outside_reply(track, row)['outside_silent'] for row in turns))
        track[turns[0]['reply_end_frame']*1600] = -59
        track[turns[1]['start_frame']*1600] = 59
        track[-1] = -32768
        leaks = {row['id']: outside_reply(track, row)['outside_samples_over_limit'] for row in turns}
        self.assertEqual({k:v for k,v in leaks.items() if v}, {'S01':1,'S02':1,'S20':1})

    def test_active_checklist_matches_frozen_slots(self):
        turns = read(TRUTH / 'dialogue.json')['segments']
        questions = read(TRUTH.parent / 'judge_prompts/checklist.json')['segments']
        for name in ('legacy_rubric.json', 'rubric.yaml'):
            rubric = read(TRUTH.parent / name)
            self.assertEqual(rubric['L2']['checks_per_segment'],
                             {r['id']:len(r['source']['slots']) for r in turns})
        slots = lambda items: [(i['id'],i['meaning'],i['weight'],i.get('critical',False)) for i in items]
        self.assertEqual([(r['id'],slots(r['source']['slots'])) for r in turns],
                         [(r['id'],slots(r['facts'])) for r in questions])


class IndependentReplies(unittest.TestCase):
    def setUp(self):
        self.turns = read(TRUTH / 'dialogue.json')['segments']
        self.technical = {row['id']: dict(signal=True, audible=True, unclipped=True,
            outside_silent=True, aligned=True, audio_ok=True, endpoint_fraction=1.0) for row in self.turns}
        self.first = [True]*10 + [False]*10
        self.all = [True]*20

    def test_disjoint_context_cannot_earn_context_credit(self):
        self.assertEqual(score_replies(self.turns, self.technical, self.first,
                         self.first[::-1], self.all), 45)

    def test_ten_complete_replies_earn_half(self):
        for row in self.turns[10:]:
            self.technical[row['id']]['signal'] = False
        self.assertEqual(score_replies(self.turns, self.technical, self.first,
                         self.first, self.first), 50)

    def test_partial_fact_and_one_silent_reply(self):
        self.technical['S01']['signal'] = False
        self.assertEqual(score_replies(self.turns, self.technical, [1,.4]+[1]*18,
                         self.all, self.all), 92)
        self.assertEqual(self.technical['S01']['points'], 0)
        self.assertEqual(self.technical['S02']['points'], 2)


class TurnAudit(unittest.TestCase):
    def test_worst_endpoint_inclusive_bands(self):
        for limit, fraction in ((7200, 1), (14400, .75), (24000, .5), (48000, .25)):
            self.assertEqual(evaluator.endpoint_credit([0, limit]), fraction)
            self.assertEqual(evaluator.endpoint_credit([limit+1, 0]), fraction-.25)
        self.assertEqual(evaluator.endpoint_credit(None), 0)

    def test_json_integer_equivalence_and_window_vs_voice(self):
        turns = read(TRUTH / 'dialogue.json')['segments']
        rows = []
        track = np.zeros(turns[-1]['end_frame'] * 1600, dtype=np.int32)
        for turn in turns:
            start = turn['reply_start_frame'] * 1600 + 9600
            track[start:start+12000:2] = 2000
            track[start+1:start+12000:2] = -2000
            rows.append(dict(id=turn['id'], start_sample=float(start),
                             end_sample=float(start + 12000), spoken_zh='test'))
        submission = json.loads(json.dumps({'segments': rows}))
        schema = read(evaluator.MATERIALS / 'output_schema.json')
        jsonschema.validate(submission, schema)
        measured = measure_replies(turns, submission['segments'], track)
        self.assertTrue(all(r['eligible'] for r in measured.values()))
        self.assertEqual(measured['S01']['declared_span'], measured['S01']['active_span'])
        rows[0].update(start_sample=turns[0]['reply_start_frame'] * 1600,
                       end_sample=turns[0]['reply_end_frame'] * 1600)
        measured = measure_replies(turns, rows, track)
        self.assertEqual(sum(r['eligible'] for r in measured.values()), 19)
        self.assertEqual(measured['S01']['endpoint_error_samples'][0], 9600)
        for bad in (rows[1]['start_sample'] + 0.5, True):
            rows[1]['start_sample'] = bad
            with self.assertRaises(jsonschema.ValidationError):
                jsonschema.validate({'segments': rows}, schema)
            self.assertFalse(measure_replies(turns, rows, track)['S02']['eligible'])

    def test_endpoint_tolerance_and_disjoint_credits(self):
        segments = [dict(id=str(i), start_frame=i*40, reply_start_frame=i*40,
                         reply_end_frame=i*40+40, end_frame=i*40+40) for i in range(20)]
        rows = []
        track = np.zeros(20*40*1600, dtype=np.int32)
        for i in range(20):
            start = i*40*1600 + 10000
            track[start:start+12000:2] = 2000
            track[start+1:start+12000:2] = -2000
            rows.append(dict(start_sample=start-7200-(i >= 3), end_sample=start+12000, spoken_zh='test'))
        results = measure_replies(segments, rows, track)
        self.assertEqual(sum(r['eligible'] for r in results.values()), 3)
        self.assertEqual(results['3']['endpoint_error_samples'], [7201, 0])
        yes = [True]*20
        facts = [0]*3 + [1]*17
        self.assertEqual(score_replies(segments, results, facts, yes, yes), 17*4.9375)
        self.assertEqual(results['3']['zero_reasons'], [])
        self.assertEqual(results['3']['deductions'], ['endpoint_mismatch'])
        self.assertEqual(results['1']['zero_reasons'], ['no_correct_fact'])
        facts[0] = 1
        self.assertEqual(score_replies(segments, results, facts, yes, yes), 5 + 17*4.9375)
        self.assertEqual(results['0']['zero_reasons'], [])


class CandidatePreflight(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.sub = Path(folder.name)
        for name in evaluator.FILES:
            (self.sub/name).write_bytes(b'{}')
        self.video = dict(codec_type='video')
        self.audio = dict(codec_type='audio', codec_name='pcm_s16le', channels=1, sample_rate='48000')
        self.enterContext(patch.object(evaluator, 'video_hash', return_value='same'))
        self.enterContext(patch.object(evaluator, 'picture_clock', return_value=[]))
        self.enterContext(patch.object(evaluator, 'streams', side_effect=lambda path:
            [self.audio] if path.suffix == '.wav' else [self.video, self.audio]))

    def prepare_track(self):
        self.rule = read(TRUTH / 'dialogue.json')
        self.pcm = np.zeros(self.rule['frame_count']*1600, dtype=np.int32)
        self.rows = []
        self.evidence = {}
        hit = dict(value=True, evidence='offline fixture')
        for turn in self.rule['segments']:
            start = turn['reply_start_frame']*1600 + 9600
            self.pcm[start:start+12000:2] = 2000
            self.pcm[start+1:start+12000:2] = -2000
            self.rows.append(dict(id=turn['id'], start_sample=start, end_sample=start+12000, spoken_zh='test'))
            self.evidence[turn['id']] = dict(context=hit, intelligible=hit,
                facts={slot['id']:hit for slot in turn['source']['slots']})
        self.enterContext(patch.object(evaluator, 'audio', return_value=self.pcm))
        self.enterContext(patch.object(evaluator, 'audio_clock_ok', return_value=True))
        self.enterContext(patch.object(evaluator, 'bind', return_value=dict(
            status='machine_validation', segments=self.evidence)))

    def test_invalid_or_missing_json_costs_only_endpoint_credit(self):
        self.prepare_track()
        for raw in (b'{', b'{}', b'', b'\xff', None):
            with self.subTest(raw=raw):
                path = self.sub/'segments.json'
                if raw is None:
                    path.unlink()
                else:
                    path.write_bytes(raw)
                report = evaluator.evaluate(self.sub, None)
                self.assertEqual(report['status'], 'development_scored')
                self.assertEqual(report['score'], 95)
                self.assertEqual(report['Q_timing'], 0)
                self.assertEqual(report['component_points']['endpoints'], 0)

    def test_reordered_bom_list_equivalents_and_local_errors(self):
        self.prepare_track()
        rows = list(reversed(self.rows))
        rows[-1].update(id=' s1 ', extra=1, start_sample=str(rows[-1]['start_sample']))
        rows[-2]['id'] = 2
        def score():
            (self.sub/'segments.json').write_text(json.dumps(rows), encoding='utf-8-sig')
            return evaluator.evaluate(self.sub, None)['score']
        self.assertEqual(score(), 100)
        rows.pop()
        self.assertEqual(score(), 99.75)
        rows.extend([{'id':'S02'}, None, {'id':True}, {'id':999}])
        self.assertEqual(score(), 99.5)
        rows[0]['end_sample'] = True
        rows[1]['start_sample'] = float('inf')
        rows[2]['spoken_zh'] = ''
        self.assertEqual(score(), 98.75)

    def test_quality_deductions_and_silence(self):
        self.prepare_track()
        (self.sub/'segments.json').write_text(json.dumps({'segments': self.rows}))
        for row in self.evidence.values():
            row['context'] = dict(value=False, evidence='absent')
        self.assertEqual(evaluator.evaluate(self.sub, None)['score'], 90)
        self.pcm[0] = 1000
        self.evidence['S02']['intelligible'] = dict(value=False, evidence='unclear')
        self.assertEqual(evaluator.evaluate(self.sub, None)['score'], 89.25)
        for row in self.evidence.values():
            row['facts'] = {k:dict(value=False, evidence='absent') for k in row['facts']}
        self.assertEqual(evaluator.evaluate(self.sub, None)['score'], 0)
        self.pcm[:] = 0
        self.assertEqual(evaluator.evaluate(self.sub, None)['status'], 'hard_gate_failed')

    def test_nominal_fps_is_not_a_gate_but_changed_packets_are(self):
        self.prepare_track()
        def probe(path):
            if path.suffix == '.wav':
                return [self.audio]
            rate = '30/1' if path.name == 'source.mkv' else '60/2'
            return [dict(self.video, r_frame_rate=rate), self.audio]
        with patch.object(evaluator, 'streams', side_effect=probe):
            self.assertEqual(evaluator.evaluate(self.sub, None)['score'], 95)
            with patch.object(evaluator, 'picture_clock', side_effect=[[{'pts':0}], [{'pts':1}]]):
                report = evaluator.evaluate(self.sub, None)
                self.assertEqual(report['status'], 'hard_gate_failed')
                self.assertEqual(report['hard_checks'][-1]['id'], 'original_video_stream')

    def test_host_process_failure_is_not_a_media_zero(self):
        for code, message, status in ((-9, b'', 'infrastructure_error'),
                (1, b'Invalid data found when processing input', 'hard_gate_failed')):
            failure = subprocess.CalledProcessError(code, 'ffprobe', stderr=message)
            with patch.object(evaluator, 'streams', side_effect=[[self.video], failure]):
                report = evaluator.evaluate(self.sub, None)
                self.assertEqual(report['status'], status)
                if code < 0:
                    self.assertIsNone(report['score'])

    def test_missing_host_schema_is_not_a_candidate_failure(self):
        with patch.object(evaluator, 'MATERIALS', self.sub):
            report = evaluator.evaluate(self.sub, None, preflight=True)
        self.assertEqual(report['status'], 'infrastructure_error')
        self.assertIsNone(report['score'])

    def test_full_window_is_not_a_failure_unless_measured_endpoint_misses(self):
        rule = read(TRUTH/'dialogue.json')
        pcm = np.zeros(rule['frame_count']*1600, dtype=np.int32)
        submitted = []
        for i, turn in enumerate(rule['segments']):
            start, end = turn['reply_start_frame']*1600, turn['reply_end_frame']*1600
            # Exact limit on turn 1, one sample late on turn 2. Other turns
            # leave long trailing silence but declare actual speech boundaries.
            tail = 7200 + i if i < 2 else 96000
            pcm[start:end-tail:2] = 2000
            pcm[start+1:end-tail:2] = -2000
            submitted.append(dict(id=turn['id'], start_sample=float(start),
                                  end_sample=end if i < 2 else end-tail, spoken_zh='test'))
        (self.sub/'segments.json').write_text(json.dumps(dict(segments=submitted)))
        with patch.object(evaluator, 'audio', return_value=pcm), \
             patch.object(evaluator, 'audio_clock_ok', return_value=True):
            report = evaluator.evaluate(self.sub, None, preflight=True)
        self.assertEqual(report['status'], 'objective_only')
        metrics = report['objective_metrics']
        self.assertEqual(metrics['full_window_endpoint_mismatches'], ['S02'])
        self.assertEqual(metrics['segments']['S02']['endpoint_error_samples'], [0, 7201])
        self.assertEqual(metrics['Q_timing'], .95)
        self.assertEqual(report['maximum_possible_score'], 99.9375)
