"""Regression cases for evidence context versus chapter-owned audio windows."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import jsonschema
import numpy as np
from binary_review import total_score
from birds_delivery import chapter_errors, frame_rate_check, validate


class ChapterContracts(unittest.TestCase):
    def setUp(self):
        self.reference = {'duration': 185.466667, 'segments': [{'segment': 4, 'start': 100.766667, 'end': 123.966667}]}
        self.chapters = [dict(segment=4, start=100.766667, end=123.966667,
            visual_evidence=[], audio_evidence=[dict(start=100.6, end=100.9)],
            narration=[dict(start=101., end=103.)],
            original_sound_windows=[dict(start=104., end=106.)])]

    def test_boundary_context_is_valid(self):
        self.assertEqual(chapter_errors(self.chapters, self.reference), [])

    def test_evidence_must_still_overlap_this_chapter(self):
        self.chapters[0]['audio_evidence'][0].update(start=100.3, end=100.6)
        errors = chapter_errors(self.chapters, self.reference)
        self.assertEqual(errors[0]['field'], 'audio_evidence[1]')
        self.assertEqual(errors[0]['segment'], 4)

    def test_excess_context_is_rejected(self):
        self.chapters[0]['audio_evidence'][0]['start'] = 100.
        self.assertTrue(chapter_errors(self.chapters, self.reference))

    def test_narration_cannot_use_evidence_tolerance(self):
        self.chapters[0]['narration'][0]['start'] = 100.6
        self.assertEqual(chapter_errors(self.chapters, self.reference)[0]['field'], 'narration[1]')

    def test_original_sound_window_does_not_change_chapter_structure(self):
        self.chapters[0]['original_sound_windows'][0].update(start=100.6, end=103.)
        self.assertEqual(chapter_errors(self.chapters, self.reference), [])

    def test_missing_chapter_not_hidden_by_zip(self):
        self.assertTrue(chapter_errors([], self.reference))

    def test_reordered_chapter_rejected(self):
        self.chapters[0]['segment'] = 3
        self.assertEqual(chapter_errors(self.chapters, self.reference)[0]['field'], 'segment')

    def test_evidence_cannot_leave_film(self):
        ref = {'duration': 2., 'segments': [dict(segment=1, start=0., end=2.)]}
        ch = [dict(segment=1, start=0., end=2., visual_evidence=[dict(start=-.1, end=.2)],
                   audio_evidence=[], narration=[], original_sound_windows=[dict(start=0., end=2.)])]
        self.assertTrue(chapter_errors(ch, ref))



class FrameRateContracts(unittest.TestCase):
    def test_nominal_30_with_source_splice_preserves_timing(self):
        # The signed source holds a picture across the first chapter splice.
        source = np.array([0.021029, 0.054362, 0.1537, 0.18703])
        output = np.array([0, 1, 4, 5]) / 30
        stream = dict(avg_frame_rate='83385/2782', r_frame_rate='30/1')
        with patch('birds_delivery.picture_times', side_effect=[source, output]):
            self.assertTrue(frame_rate_check(stream, 'source', 'output')[0])
        for bad in (output[1:], output + .1, np.arange(4) / 30, np.zeros(4)):
            with self.subTest(bad=bad), patch('birds_delivery.picture_times', side_effect=[source, bad]):
                self.assertFalse(frame_rate_check(stream, 'source', 'output')[0])

    def test_wrong_cadence_and_missing_source(self):
        stream = dict(avg_frame_rate='25/1', r_frame_rate='25/1')
        self.assertFalse(frame_rate_check(stream, 'source', 'output')[0])
        stream['r_frame_rate'] = '30/1'
        with patch('birds_delivery.picture_times', return_value=np.array([])):
            with self.assertRaises(RuntimeError):
                frame_rate_check(stream, 'source', 'output')


class OriginalSoundScoring(unittest.TestCase):
    def evaluate_windows(self, change_segment=None, windows=None, narration_valid=True, offset=0):
        rate = 48000
        chapters = [
            dict(segment=i + 1, start=i*3, end=(i+1)*3,
                 visual_evidence=[], audio_evidence=[], narration=[],
                 original_sound_windows=[dict(start=i*3, end=i*3+2)])
            for i in range(6)
        ]
        reference = dict(segments=chapters, duration=18.)
        source = np.full((18*rate, 2), .1, dtype=np.float32)
        narration = np.zeros(18*rate + offset, dtype=np.int16)
        if narration_valid:
            narration[2*rate] = 1
        media = dict(streams=[
            dict(codec_type='video', codec_name='h264', avg_frame_rate='30/1', width=1280, height=720),
            dict(codec_type='audio', codec_name='aac'),
        ])
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            (base/'chapters.json').write_text(json.dumps(reference))
            (base/'segments.schema.json').write_text('{}')
            if change_segment is not None:
                chapters[change_segment-1]['original_sound_windows'] = windows
            (base/'segments.json').write_text(json.dumps(dict(segments=chapters)))
            with patch('birds_delivery.wavfile.read', return_value=(rate, narration)), \
                 patch('birds_delivery.pcm', return_value=source):
                return {name: (passed, detail) for name, passed, detail in validate(base, base, media)}

    def test_evidence_timing_changes_only_one_chapter_credit(self):
        groups = {f'{key}{chapter}': dict(awarded=1, maximum=1)
                  for key in 'IFEHAD' for chapter in range(1, 7)}
        chapters = [dict(segment=i+1, start=3*i, end=3*i+3, chinese_name='a', english_name='b',
                         scientific_name='c', confidence=1, sources=[], original_sound_windows=[],
                         visual_evidence=[dict(start=i*3, end=i*3+1, description='valid')],
                         audio_evidence=[dict(start=i*3, end=i*3+1, description='valid')],
                         narration=[dict(start=i*3, end=i*3+1, text='voice')]) for i in range(6)]
        windows = [dict(segment=i, passed=True) for i in range(1, 7)]
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            schema = Path(__file__).resolve().parents[1]/'environment/materials/segments.schema.json'
            (base/'segments.schema.json').write_bytes(schema.read_bytes())
            (base/'chapters.json').write_text(json.dumps(dict(segments=chapters, duration=18)))

            def check():
                (base/'segments.json').write_text(json.dumps(dict(segments=chapters, audio_analysis_method='test')))
                checks = validate(base, base, {})
                name, _, issues = next(checks)
                self.assertEqual(name, 'evidence_issues')
                self.assertTrue(next(checks)[1])
                return issues

            self.assertEqual(check(), [])
            chapters[1]['audio_evidence'].append(dict(start=-1, end=4, description='negative'))
            chapters[1]['visual_evidence'][0]['end'] = 7
            issues = check()
            self.assertEqual([item['segment'] for item in issues], [2, 2])
            metrics = dict(original_sound_windows=windows, evidence_issues=issues)
            score = total_score('08', metrics, dict(groups=groups), {}, {})
            self.assertAlmostEqual(score, 100 * (1 - .28/6))
            chapters[1]['audio_evidence'] = []
            with self.assertRaises(jsonschema.ValidationError):
                check()

    def test_single_failed_window_keeps_other_chapter_credit(self):
        groups = {f'{key}{chapter}': dict(awarded=1, maximum=1)
                  for key in 'IFEHAD' for chapter in range(1, 7)}
        valid = self.evaluate_windows()
        good = valid['original_sound_windows'][1]
        self.assertAlmostEqual(total_score('08', dict(original_sound_windows=good),
                                           dict(groups=groups), {}, {}), 100.)
        for windows in ([], [dict(start=2.6, end=5.6)], [dict(start=3., end=4.)]):
            with self.subTest(windows=windows):
                result = self.evaluate_windows(change_segment=2, windows=windows)
                self.assertTrue(result['chapter_structure'][0])
                self.assertTrue(result['release_format'][0])
                self.assertTrue(result['narration_format'][0])
                passed, rows = result['original_sound_windows']
                self.assertFalse(passed)
                self.assertEqual([row['segment'] for row in rows if not row['passed']], [2])
                score = total_score('08', dict(original_sound_windows=rows), dict(groups=groups), {}, {})
                self.assertAlmostEqual(score, 100. * (1. - .2/6))

    def test_one_frame_pcm_tolerance_is_inclusive_and_distinct_from_silence(self):
        for offset in (-1601, -1600, 1600, 1601):
            with self.subTest(offset=offset):
                ok, detail = self.evaluate_windows(offset=offset)['narration_format']
                self.assertEqual(ok, abs(offset) == 1600)
                self.assertTrue(detail['non_silent'])
                self.assertEqual(detail['sample_error_at_48k'], offset)

    def test_silent_narration_still_fails_hard_check(self):
        result = self.evaluate_windows(narration_valid=False)
        self.assertFalse(result['narration_format'][0])
        self.assertNotIn('original_sound_windows', result)


if __name__ == '__main__':
    unittest.main()
