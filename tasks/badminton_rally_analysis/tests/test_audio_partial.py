"""Regression cases for independent audio scoring and strict host evidence."""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS))
from audio_events import candidate_events, evaluate, measure, read_candidate

RULES = json.loads((TESTS/'legacy_rubric.json').read_bytes())['layers']['L1']['audio_events']
SCHEMA = json.loads((TESTS.parent/'environment/materials/audio_events.schema.json').read_bytes())
START, END = RULES['window_s']
REF = dict(seconds=[START+1], event_type='impact', source='contact', certainty='likely',
           sound='tap', evidence='brief tap at contact')


class PartialAudioTests(unittest.TestCase):
    def test_false_positives_keep_indices_and_penalty(self):
        rows = [dict(REF, seconds=[END]), REF, dict(REF), None, dict(REF, seconds=[float('nan')])]
        events, errors = candidate_events({'events': rows}, SCHEMA, START, END)
        self.assertEqual([e['event'] for e in errors], [1, 3, 4, 5])
        result = measure(events, [REF], RULES)
        self.assertEqual(result['predicted'], 5)
        self.assertEqual(result['matched'], 1)
        self.assertAlmostEqual(result['points'], 5/3 + 1)

    def test_contradictory_source_cannot_receive_attribution(self):
        for bad in (dict(REF, certainty='unknown'), dict(REF, source='unknown')):
            events, errors = candidate_events({'events': [bad]}, SCHEMA, START, END)
            self.assertEqual(errors[0]['reason'], 'inconsistent_unknown')
            self.assertEqual(measure(events, [REF], RULES)['points'], 7)
            self.assertEqual(measure(events, [REF], RULES, adjudicated={(0, 0): True})['points'], 7)
        self.assertEqual(measure([REF], [REF], RULES)['points'], 10)

    def test_invalid_log_does_not_mask_invalid_host_truth(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder)/'clip'
            source.write_bytes(b'locked source')
            truth = Path(folder)/'truth.json'
            data = dict(source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                        window_s=[START, END], status='reviewed', events=[REF])
            truth.write_text(json.dumps(data), encoding='utf8')
            missing = Path(folder)/'audio_events.json'
            self.assertIsNone(read_candidate(missing))
            missing.write_bytes(b'{')
            for doc in (read_candidate(missing), {}, {'events': [REF]*601}):
                result = evaluate(doc, SCHEMA, source, truth, RULES)
                self.assertEqual(result['points'], 0)
                self.assertTrue(result['validation_issues'])
            data['events'] = [dict(REF, certainty='unknown')]
            truth.write_text(json.dumps(data), encoding='utf8')
            with self.assertRaises(RuntimeError):
                evaluate(None, SCHEMA, source, truth, RULES)

    def test_review_omits_invalid_rows_with_original_candidate_ids(self):
        from sports_sampled import audio_review_inputs
        refs = json.loads((TESTS/'ground_truth/audio_events.reviewed.json').read_bytes())['events']
        valid = {key: refs[0][key] for key in REF}
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder)/'audio_events.json').write_text(json.dumps({'events':[None, valid]}), encoding='utf8')
            _, _, _, units = audio_review_inputs(Path(folder), TESTS)
            self.assertEqual(set(units['1']['candidates']), {'2'})
