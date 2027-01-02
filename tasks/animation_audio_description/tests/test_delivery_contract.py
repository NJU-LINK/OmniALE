"""PCM encodings must produce the same normalized audio measurements."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from scipy.io import wavfile
import source_audio_delivery as delivery


class PCMContracts(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root/'cues').mkdir()
        (self.root/'cues/a.wav').write_bytes(b'fixture')
        (self.root/'ad_plan.json').write_text(json.dumps({'cues': [
            dict(id='A', start=.5, end=1.5, wav='cues/a.wav')]}))
        t = np.arange(96000)/48000
        self.base = np.column_stack([.15*np.sin(2*np.pi*440*t), .15*np.sin(2*np.pi*660*t)])
        self.bed = self.base.copy()
        self.bed[24000:72000] *= 10**(-6/20)
        self.ad = np.zeros_like(self.base)
        self.ad[24000:72000] = .03*np.sin(2*np.pi*220*t[24000:72000, None])
        self.mix = self.bed+self.ad

    def tearDown(self):
        self.temp.cleanup()

    def encode(self, samples, kind):
        if kind == 'i16':
            return np.round(samples*32768).astype('int16')
        if kind == 'i24':
            return (np.round(samples*8388608).astype('int32') << 8)
        if kind == 'i32':
            return np.round(samples*2147483648).astype('int32')
        return samples.astype(kind)

    def checks(self, kinds, embedded=None):
        values = [self.encode(x, k) for x, k in zip((self.base, self.ad, self.bed, self.mix), kinds)]
        with patch.object(delivery, 'signal', side_effect=[self.base.astype('float32'),
                          self.mix.astype('float32') if embedded is None else embedded]):
            return list(delivery.check_audio(self.root, self.root/'source.mp4', *values))

    def test_valid_pcm_depths(self):
        for kind in ['i16', 'i24', 'i32', 'float32', 'float64']:
            with self.subTest(kind=kind):
                self.assertTrue(all(ok for _, ok, _ in self.checks(["i16", kind, kind, kind])))

    def test_base_track_keeps_public_pcm16_requirement(self):
        checks = self.checks(['float32']*4)
        self.assertEqual(checks[0][0], 'base_pcm16')
        self.assertFalse(checks[0][1])

    def test_mixed_depths_normalize_per_track(self):
        self.assertTrue(all(ok for _, ok, _ in self.checks(['i16', 'i24', 'float32', 'i32'])))

    def test_encoded_pcm24_reads_left_justified(self):
        source = self.root/'s16.wav'
        output = self.root/'s24.wav'
        wavfile.write(source, 48000, self.encode(self.base, 'i16'))
        subprocess.run(['ffmpeg','-nostdin','-v','error','-y','-i',str(source),
                        '-c:a','pcm_s24le',str(output)], check=True)
        _, values = wavfile.read(output)
        self.assertEqual(values.dtype, np.dtype('int32'))
        np.testing.assert_allclose(delivery.normalized_pcm(values),
                                   self.encode(self.base, 'i16')/32768, atol=1e-7)

    def test_measures_unchanged_gain_as_incorrect_ducking(self):
        self.bed[:] = self.base
        checks = {name: ok for name, ok, _ in self.checks(['i16', 'i16', 'i16', 'i16'])}
        self.assertIs(checks['ducking_under_narration'], False)
        self.assertTrue(checks['source_gain_outside_cues'])

    def test_no_steady_narration_window_is_unmeasured(self):
        (self.root/'ad_plan.json').write_text(json.dumps({'cues': [
            dict(id='A', start=.5, end=.65, wav='cues/a.wav')]}))
        checks = {name: ok for name, ok, _ in self.checks(['i16', 'i16', 'i16', 'i16'])}
        self.assertIsNone(checks['ducking_under_narration'])

    def test_wrong_embedded_gain_rejected(self):
        checks = {name: ok for name, ok, _ in self.checks(['i16', 'i24', 'i24', 'i24'], self.mix.astype('float32')*.5)}
        self.assertFalse(checks['embedded_mix_matches'])

    def test_nonfinite_or_clipped_float_rejected(self):
        for value in [float('nan'), float('inf'), 1.1]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                delivery.normalized_pcm(np.array([[value, 0.]], dtype='float32'))

    def test_unsigned_pcm_not_silently_accepted(self):
        with self.assertRaises(ValueError):
            delivery.normalized_pcm(np.zeros((10, 2), dtype='uint8'))

    def test_wrong_channel_count_rejected(self):
        checks = list(delivery.check_audio(self.root, self.root/'source.mp4',
                       *(np.zeros((10, 1), dtype='int16') for _ in range(4))))
        self.assertFalse(checks[0][1])


if __name__ == '__main__':
    unittest.main()
