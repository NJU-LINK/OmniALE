"""Prove that a lossy MP4 audio stream is a direct AAC export of a submitted WAV."""
from hashlib import file_digest
from pathlib import Path
import subprocess
import tempfile


def digest(path):
    with path.open('rb') as stream:
        return file_digest(stream, 'sha256').hexdigest()


def packets(path):
    # Include packet timestamps, durations, codec config and skip samples. Do not
    # align, truncate or select a convenient stream in a multi-track movie.
    return subprocess.check_output([
        'ffmpeg', '-nostdin', '-v', 'error', '-copyts', '-i', str(path), '-map', '0:a',
        '-c:a', 'copy', '-f', 'framehash', '-'], timeout=60)


def direct_aac_export(movie, wav):
    """Narrow fallback, not a perceptual similarity test. No partial packet matches."""
    actual = packets(movie)
    if b'#codec_id 0: aac' not in actual or actual.count(b'#codec_id ') != 1:
        return None
    lines = [row for row in actual.splitlines() if row and not row.startswith(b'#')]
    if not lines:
        return None
    # Try the closest standard encoder settings, never parameters supplied by a submission.
    kbps = 8 * sum(int(row.split(b',')[4]) for row in lines) * 48000 / (1024 * len(lines) * 1000)
    rates = sorted((96, 128, 160, 192, 224, 256, 320), key=lambda rate: abs(rate - kbps))
    with tempfile.TemporaryDirectory(prefix='omniale-aac-') as tmp:
        candidate = Path(tmp) / 'replay.m4a'
        for rate in rates[:3]:
            subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-y', '-i', str(wav),
                            '-map', '0:a:0', '-c:a', 'aac', '-b:a', f'{rate}k', str(candidate)],
                           check=True, timeout=120)
            if packets(candidate) == actual:
                return {'mode': 'exact_aac_packets', 'kbps': rate, 'packet_count': len(lines),
                        'video_sha256': digest(movie), 'wav_sha256': digest(wav)}
    return None
