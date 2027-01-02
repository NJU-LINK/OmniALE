"""Exercise the two v6 audio tools on synthetic media, without a GPU or model weights.
python smoke_tools.py [path/to/tools]
"""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

import numpy as np
from PIL import Image
import soundfile as sf

TOOLS = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))
from _audio import decode
from audio_inspect import plot, spectrum
from audio_match import match


def check_inspect(root):
    rate = 16000
    t = np.arange(rate * 2) / rate
    stereo = np.sin(2 * np.pi * t[:, None] * [500, 2000]) * 0.5
    sf.write(root / "stereo.wav", stereo, rate)
    video = root / "two channels.mkv"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=s=64x64:r=5:d=2",
                    "-i", root / "stereo.wav", "-c:v", "ffv1", "-c:a", "pcm_s16le", video], check=True)
    for channel, hz in enumerate([500, 2000]):
        x, sr = decode(video, start=0.5, end=1.25, channel=channel)
        assert sr == rate and len(x) == 12000
        f, dt, mag = spectrum(x, sr, window=512)
        assert f[mag.mean(axis=1).argmax()] == hz
        assert 0.75 <= dt * mag.shape[1] < 0.75 + dt
    fig = plot(x, sr, start=0.5, window=512, fmin=1000, fmax=3000)
    for ax in fig.axes[:2]:
        np.testing.assert_allclose(ax.get_xlim(), [0.5, 1.25])
    assert fig.axes[1].get_ylim()[0] > 900
    png = root / "spectrum.png"
    subprocess.run([sys.executable, TOOLS / "audio_inspect.py", video, "--channel", "1",
                    "--start", "0.5", "--end", "1.25", "--fmin", "1000", "--fmax", "3000",
                    "--window", "512", "--output", png], check=True)
    with Image.open(png) as image:
        assert image.format == "PNG" and max(image.size) <= 1280
        image.verify()
    with np.testing.assert_raises(ValueError):
        decode(video, channel=2)
    with np.testing.assert_raises(ValueError):
        decode(video, start=1, end=0.5)
    with np.testing.assert_raises(ValueError):
        spectrum(x, rate, fmin=3000, fmax=9000)
    # A short transient across a batch boundary must survive display pooling.
    pulse = np.zeros(300001, dtype=np.float32)
    pulse[131072] = 1
    _, dt, mag = spectrum(pulse, rate, window=512)
    assert mag.shape[1] <= 1100 and mag.max() > 0
    assert abs(mag.max(axis=0).argmax() * dt - 131072 / rate) <= dt


def check_match(root):
    rate = 16000
    rng = np.random.default_rng(42)
    clip = rng.normal(0, 0.1, rate // 2)
    query = clip * 1.6 + 0.1 + rng.normal(0, 0.001, len(clip))
    delay = round(0.524 * rate)
    silence = np.zeros(delay)
    reference = np.r_[clip, silence, clip]
    rows = match(reference, query, rate, top_k=2)
    assert sorted(r["reference_time_s"] for r in rows) == [0.0, 1.024]
    assert all(0.99 < r["score"] <= 1 for r in rows)
    assert match(reference, np.zeros_like(clip), rate) == []
    assert match(np.zeros_like(reference), query, rate) == []

    early = np.r_[clip, silence, silence]
    late = np.r_[silence, clip, silence]
    assert match(late, early, rate)[0]["offset_s"] == 0.524
    assert match(early, late, rate, max_lag=0.6)[0]["offset_s"] == -0.524
    with np.testing.assert_raises(ValueError):
        match(clip, reference, rate)
    # Place the query across the boundary between FFT blocks.
    long_ref = np.zeros(1_020_000, dtype=np.float32)
    long_ref[999000:999000 + len(clip)] = clip
    assert match(long_ref, query, rate, top_k=1)[0]["offset_s"] == 999000 / rate

    sf.write(root / "source.wav", reference, rate)
    sf.write(root / "query.wav", query, rate)
    result = root / "matches.json"
    subprocess.run([sys.executable, TOOLS / "audio_match.py", "--reference", root / "source.wav",
                    "--query", root / "query.wav", "--start", "0.75", "--end", "1.524",
                    "--top-k", "1", "--output", result], check=True)
    rows = json.loads(result.read_text())
    assert len(rows) == 1 and rows[0]["score"] > 0.99
    assert rows[0]["offset_s"] == rows[0]["reference_time_s"] == 1.024
    assert rows[0]["query_time_s"] == 0


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        check_inspect(Path(temp))
        check_match(Path(temp))
    print("Audio inspection and matching checks passed")
