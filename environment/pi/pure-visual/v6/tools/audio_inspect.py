"""Plot a waveform and a spectrogram on the same media timeline.
python /opt/omniale/tools/audio_inspect.py input.mp4 --start 10 --end 15 --output spectrum.png
For audio or video, set --start/--end in seconds, --fmin/--fmax in Hz and --window
in samples. Select a zero-based --channel or omit it to mix channels.
The PNG shows dB relative to the strongest bin in the displayed band.
"""
import argparse
import math
from pathlib import Path
import subprocess

from matplotlib.figure import Figure
import numpy as np
from scipy import signal

from _audio import decode


def spectrum(samples, rate, window=1024, fmin=0, fmax=None):
    """Return frequency bins, time step and peak magnitude per display column."""
    fmax = rate / 2 if fmax is None else fmax
    if not 0 <= fmin < fmax <= rate / 2:
        raise ValueError(f"Expected 0 <= fmin < fmax <= {rate / 2:g} Hz")
    window = min(window, len(samples))
    if window < 2:
        raise ValueError("Need at least two samples per window")
    hop = max(1, window // 4)
    freqs = np.fft.rfftfreq(window, 1 / rate)
    band = (freqs >= fmin) & (freqs <= fmax)
    if not band.any():
        raise ValueError("No frequency bins in range. Increase --window or widen the band.")

    # Center each window on its hop interval, including the first and last intervals.
    left = (window - hop) // 2
    padded = np.pad(samples, (left, window - 1 - left))
    # Pool adjacent frames in bounded batches to keep transients visible on long clips.
    group = math.ceil(len(samples) / (1100 * hop))
    block = max(1, 1024 // group) * group * hop
    columns = []
    for i in range(0, len(samples), block):
        chunk = padded[i:i + block + window - hop]
        _, _, z = signal.stft(chunk, rate, nperseg=window, noverlap=window - hop,
                              boundary=None, padded=False)
        columns.append(np.maximum.reduceat(abs(z[band]), np.arange(0, z.shape[1], group), axis=1))
    return freqs[band], group * hop / rate, np.concatenate(columns, axis=1)


def plot(samples, rate, start=0, window=1024, fmin=0, fmax=None):
    freq, dt, mag = spectrum(samples, rate, window, fmin, fmax)
    db = 20 * np.log10(np.maximum(mag / max(mag.max(), 1e-12), 1e-4))
    fig = Figure(figsize=(12, 6), dpi=100, layout="constrained")
    wave, spec = fig.subplots(2, sharex=True, height_ratios=[1, 2])
    idx = np.arange(0, len(samples), math.ceil(len(samples) / 1100))
    times = start + np.r_[idx, len(samples)] / rate
    low, high = np.minimum.reduceat(samples, idx), np.maximum.reduceat(samples, idx)
    wave.fill_between(times, np.r_[low, low[-1]], np.r_[high, high[-1]],
                      step="post", color="#146879", linewidth=0.8)
    wave.set_ylabel("Amplitude")
    wave.grid(alpha=0.2)
    df = rate / min(window, len(samples))
    extent = (start, start + mag.shape[1] * dt, freq[0] - df / 2, freq[-1] + df / 2)
    image = spec.imshow(db, extent=extent, origin="lower", aspect="auto", cmap="magma",
                        vmin=-80, vmax=0, interpolation="nearest")
    spec.set(xlabel="Time (s)", ylabel="Frequency (Hz)", xlim=(start, start + len(samples) / rate))
    spec.ticklabel_format(axis="x", useOffset=False)
    fig.colorbar(image, ax=[wave, spec], label="Relative level (dB)")
    return fig


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("input")
    p.add_argument("--start", type=float, default=0)
    p.add_argument("--end", type=float)
    p.add_argument("--channel", type=int)
    p.add_argument("--fmin", type=float, default=0)
    p.add_argument("--fmax", type=float)
    p.add_argument("--window", type=int, default=1024)
    p.add_argument("--output", required=True, type=Path)
    args = p.parse_args()
    try:
        samples, rate = decode(args.input, args.start, args.end, args.channel)
        fig = plot(samples, rate, args.start, args.window, args.fmin, args.fmax)
        fig.savefig(args.output, format="png")
        print(args.output)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        p.error(str(error))
