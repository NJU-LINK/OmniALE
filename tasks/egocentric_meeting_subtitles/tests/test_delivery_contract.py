"""Speech spans and nonoverlapping SRT slices have different valid boundaries."""
import copy
import unittest
from subtitle_delivery import validate_alignment


class DisplayContracts(unittest.TestCase):
    def validate(self, event, ass, srt):
        return validate_alignment({'events': [event]}, ass, srt,
                                  {'duration': 150.2, 'block_starts': [0., 50., 93.8]})

    def fixture(self, uid='U010'):
        if uid == 'U010':
            speech, display, cue = (57.35, 57.95), (57.33, 58.10), (58., 58.10)
        else:
            speech, display, cue = (127.15, 136.4), (127., 136.4), (127., 127.13)
        event = dict(utterance_ids=[uid], speaker_id='A', start=speech[0], end=speech[1],
                     ass_event_ids=['1'], srt_cue_ids=['29'],
                     display_start=display[0], display_end=display[1])
        ass = [dict(start=display[0], end=display[1], speaker='A', text='A: Yes')]
        srt = [dict(start=cue[0], end=cue[1], cue_id='29', text='A: Yes')]
        return event, ass, srt

    def test_tail_slice_can_follow_speech(self):
        self.validate(*self.fixture())

    def test_leading_slice_can_precede_speech(self):
        self.validate(*self.fixture('U013'))

    def test_wrong_srt_time_rejected_with_id(self):
        event, ass, srt = self.fixture()
        srt[0].update(start=59., end=60.)
        with self.assertRaisesRegex(ValueError, 'U010.*SRT 29'):
            self.validate(event, ass, srt)

    def test_wrong_srt_speaker_rejected(self):
        event, ass, srt = self.fixture()
        srt[0]['text'] = 'B: Yes'
        with self.assertRaisesRegex(ValueError, 'lacks speaker A'):
            self.validate(event, ass, srt)

    def test_unknown_link_rejected(self):
        event, ass, srt = self.fixture()
        event['srt_cue_ids'] = ['999']
        with self.assertRaisesRegex(ValueError, 'unknown srt_cue_ids'):
            self.validate(event, ass, srt)

    def test_unrelated_ass_still_rejected(self):
        event, ass, srt = self.fixture()
        ass[0].update(start=59., end=60.)
        with self.assertRaisesRegex(ValueError, 'does not overlap speech'):
            self.validate(event, ass, srt)

    def test_false_declared_display_rejected(self):
        event, ass, srt = self.fixture()
        event['display_end'] = 99.
        with self.assertRaisesRegex(ValueError, 'display_end'):
            self.validate(event, ass, srt)

    def test_caption_cannot_cross_edit(self):
        event, ass, srt = self.fixture()
        ass[0].update(start=49., end=58.)
        with self.assertRaisesRegex(ValueError, 'edit boundary'):
            self.validate(event, ass, srt)



class PartialDelivery(unittest.TestCase):
    def evaluate(self, *names):
        import os
        import tempfile
        import shutil
        from pathlib import Path
        folder = os.environ.get('MEETING_SUBTITLE_SAMPLE_SUBMISSION')
        if names and not folder:
            self.skipTest('Optional integration test requires MEETING_SUBTITLE_SAMPLE_SUBMISSION')
        import evaluator_legacy as evaluator
        import score_review
        with tempfile.TemporaryDirectory() as work:
            sub = Path(work)
            for name in names:
                shutil.copyfile(Path(folder)/name, sub/name)
            result = evaluator.inspect(sub)
            self.assertEqual(result['evaluation_errors'], [])
            if result['status'] == 'pending_content_review':
                score_review.score(evaluator.P, sub, result, None, None, None)
            return result

    def test_no_subtitles(self):
        self.assertEqual(self.evaluate()['status'], 'hard_gate_failed')

    def test_each_format_earns_its_own_credit(self):
        for filename in ('interview.ass', 'interview.srt'):
            result = self.evaluate(filename)
            self.assertEqual(result['status'], 'completed')
            self.assertGreater(result['score'], 35)
            self.assertLessEqual(result['score'], 40)

    def test_mapping_credit_requires_alignment(self):
        formats = ['interview.ass', 'interview.srt']
        without = self.evaluate(*formats)
        with_links = self.evaluate(*formats, 'alignment.json')
        self.assertAlmostEqual(with_links['score']-without['score'], 10.)
        self.assertFalse(with_links['objective_metrics']['preview_verified'])

    def test_missing_or_wrong_links_cannot_inflate_coverage(self):
        from subtitle_delivery import reference_alignment_coverage
        truth = [dict(id='U1', speaker='A', start=1, end=2),
                 dict(id='U2', speaker='B', start=3, end=4)]
        event = dict(utterance_ids=['U1'], speaker_id='A', start=1, end=2)
        self.assertEqual(reference_alignment_coverage([event], truth), .5)
        for change in [dict(start=1.6), dict(speaker_id='B'), dict(utterance_ids=['U3'])]:
            self.assertEqual(reference_alignment_coverage([{**event, **change}], truth), 0.)

    def test_unburned_and_wrong_picture_are_distinct(self):
        import numpy as np
        from rebuild_delivery import preview_evidence
        source = np.tile(np.arange(160, dtype=np.uint8), (25, 90, 1))
        rendered = source.copy()
        rendered[:, 72:75, 10:26] = 220
        cues = [dict(start=0., end=1.)]
        ok = preview_evidence(source, rendered, rendered, cues)
        self.assertTrue(ok['source_picture'] and ok['burn_in'])
        plain = preview_evidence(source, rendered, source, cues)
        self.assertTrue(plain['source_picture'])
        self.assertFalse(plain['burn_in'])
        replacement = rendered.copy()
        replacement[3, :60, :] = 0
        self.assertFalse(preview_evidence(source, rendered, replacement, cues)['source_picture'])

if __name__ == '__main__':
    unittest.main()
