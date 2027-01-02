"""Organizer failures must be detected independently of candidate metadata."""
from pathlib import Path
import tempfile
import unittest
from source_metadata import source_durations


class SourceMetadataTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root/'input').mkdir()
        for name in 'ABC':
            (self.root/'input'/f'{name}.mp4').write_bytes(b'probe fixture')

    def tearDown(self):
        self.temp.cleanup()

    def info(self, duration=10):
        return {'format': {'duration': str(duration)},
                'streams': [{'codec_type': 'video'}, {'codec_type': 'audio'}]}

    def test_manifest_probe_is_not_required(self):
        seen = []
        def probe(path):
            seen.append(path.name)
            return self.info()
        self.assertEqual(source_durations(self.root, probe), dict(A=10., B=10., C=10.))
        self.assertEqual(seen, ['A.mp4', 'B.mp4', 'C.mp4'])

    def test_missing_organizer_source_is_error(self):
        (self.root/'input/B.mp4').unlink()
        with self.assertRaisesRegex(RuntimeError, 'organizer source: B.mp4'):
            source_durations(self.root, lambda _: self.info())

    def test_missing_probe_tool_is_error(self):
        def probe(_):
            raise FileNotFoundError('ffprobe')
        with self.assertRaisesRegex(RuntimeError, 'Cannot inspect organizer source'):
            source_durations(self.root, probe)

    def test_nonfinite_duration_is_error(self):
        for duration in [0, -1, float('nan'), float('inf')]:
            with self.subTest(duration=duration), self.assertRaises(RuntimeError):
                source_durations(self.root, lambda _: self.info(duration))

    def test_source_without_audio_is_error(self):
        with self.assertRaises(RuntimeError):
            source_durations(self.root, lambda _: {'format': {'duration': '10'}, 'streams': [{'codec_type': 'video'}]})


if __name__ == '__main__':
    unittest.main()
