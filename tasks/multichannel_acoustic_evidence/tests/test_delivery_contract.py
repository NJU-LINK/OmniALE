"""Real FFmpeg fixtures for audio-only spatial evidence and channel integrity."""
import hashlib
from pathlib import Path
import subprocess
import tempfile
import unittest

import numpy as np
from scipy.io import wavfile
from echo_media import evidence_result


class EvidenceContracts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)
        t = np.arange(4*48000)/48000
        cls.audio = np.column_stack([.1*np.sin(2*np.pi*(f*t+7*t*t)) for f in (313, 547, 811, 1061)]).astype('float32')
        wavfile.write(cls.root/'source.wav', 48000, cls.audio)
        cls.ff('-f','lavfi','-i','color=black:s=64x64:r=25:d=4','-i',str(cls.root/'source.wav'),
               '-c:v','libx264','-c:a','pcm_f32le','-shortest',str(cls.root/'source.mkv'))
        cls.ff('-i',str(cls.root/'source.mkv'),'-c:v','copy','-c:a','aac','-ac','2',str(cls.root/'preview.mp4'))
        cls.sha = cls.digest(cls.root/'source.mkv')

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    @staticmethod
    def ff(*args):
        subprocess.run(['ffmpeg','-nostdin','-v','error','-y',*args],
                       check=True, capture_output=True, timeout=30)

    @staticmethod
    def digest(p):
        return hashlib.sha256(p.read_bytes()).hexdigest()

    def validate(self, path='source.wav', preview='preview.mp4', start=0., end=4.):
        row = dict(evidence_id='EV-test', start_s=start, end_s=end, path=path,
                   preview_path=preview, sha256=self.digest(self.root/path), source_sha256=self.sha)
        return evidence_result(self.root/'source.mkv', self.root, row)

    def test_float_four_channel_wav_and_video_preview(self):
        valid, detail = self.validate()
        self.assertTrue(valid, detail)

    def test_original_video_still_accepted(self):
        self.assertTrue(self.validate('source.mkv')[0])

    def test_nonzero_source_window(self):
        wavfile.write(self.root/'crop.wav', 48000, self.audio[38400:134400])
        self.ff('-i',str(self.root/'preview.mp4'),'-ss','0.8','-t','2',
                '-c:v','libx264','-c:a','aac',str(self.root/'crop_preview.mp4'))
        valid, detail = self.validate('crop.wav','crop_preview.mp4',.8,2.8)
        self.assertTrue(valid, detail)

    def test_swapped_spatial_channels_rejected(self):
        wavfile.write(self.root/'swap.wav', 48000, self.audio[:, [0, 3, 2, 1]])
        self.assertFalse(self.validate('swap.wav')[0])

    def test_stereo_original_rejected(self):
        wavfile.write(self.root/'stereo.wav', 48000, self.audio[:, :2])
        valid, detail = self.validate('stereo.wav')
        self.assertFalse(valid)
        self.assertIn('4-channel', detail)

    def test_missing_video_preview_rejected(self):
        wavfile.write(self.root/'audio_preview.wav', 48000, self.audio[:, :2])
        self.assertFalse(self.validate(preview='audio_preview.wav')[0])

    def test_wrong_duration_rejected(self):
        self.assertFalse(self.validate(end=3.)[0])

    def test_wrong_samples_rejected(self):
        wavfile.write(self.root/'silent.wav', 48000, np.zeros_like(self.audio))
        self.assertFalse(self.validate('silent.wav')[0])


if __name__ == '__main__':
    unittest.main()
