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


if __name__ == '__main__':
    unittest.main()
