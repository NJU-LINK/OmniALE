"""Bounded context is allowed; unrelated or out-of-source evidence is not."""
import copy
import unittest
from evidence_contract import validate_evidence


class EvidenceContextTests(unittest.TestCase):
    segment = dict(first_frame=240, end_frame_exclusive=449, start_s=8., end_s=449/30)
    def fixture(self):
        return dict(visual_frames=[239, 243], audio_seconds=[7.9, 8.1],
                    visual_observation='邻接连续口型', audio_observation='上下文词语')

    def valid(self, value, segment=None):
        return bool(validate_evidence(value, segment or self.segment, 2195/30, 2195))

    def test_neighbor_context_accepted(self):
        self.assertTrue(self.valid(self.fixture()))

    def test_half_second_limit_inclusive(self):
        value=self.fixture()
        value.update(visual_frames=[225,464],audio_seconds=[7.5,449/30+.5])
        self.assertTrue(self.valid(value))

    def test_excess_visual_context_rejected(self):
        value=self.fixture();value['visual_frames'][0]=224
        self.assertFalse(self.valid(value))

    def test_excess_audio_context_rejected(self):
        value=self.fixture();value['audio_seconds'][0]=7.49
        self.assertFalse(self.valid(value))

    def test_context_must_overlap_target_in_each_modality(self):
        for field, interval in [('visual_frames',[225,240]),('audio_seconds',[7.5,8.])]:
            value=self.fixture();value[field]=interval
            self.assertFalse(self.valid(value))

    def test_source_limits_are_not_extended(self):
        segment=dict(first_frame=1902,end_frame_exclusive=2195,start_s=63.4,end_s=2195/30)
        value=self.fixture();value.update(visual_frames=[2190,2196],audio_seconds=[73.,73.1])
        self.assertFalse(self.valid(value,segment))
        value['visual_frames']=[2190,2195];value['audio_seconds']=[73.,2195/30+.01]
        self.assertFalse(self.valid(value,segment))

    def test_multi_frame_and_observations_required(self):
        value=self.fixture();value['visual_frames']=[240,241]
        self.assertFalse(self.valid(value))
        value=self.fixture();value['visual_observation']=' '
        self.assertFalse(self.valid(value))

    def test_nonfinite_audio_is_rejected(self):
        for number in [float('nan'),float('inf')]:
            value=self.fixture();value['audio_seconds'][1]=number
            self.assertFalse(self.valid(value))


if __name__ == '__main__':
    unittest.main()
