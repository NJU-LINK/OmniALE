"""Reproduce the masked WAV in memory and verify the separately prepared video cache."""
import argparse
import hashlib
import json
from pathlib import Path
from io import BytesIO

import numpy as np
import soundfile as sf

TASK = Path(__file__).resolve().parents[1]


def check(path, expected):
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
            raise ValueError(f"Unexpected bytes in {path.name}. Use the approved source or cache.")


def extract_room_tone(wav: np.ndarray, sr: int, length: int) -> np.ndarray:
    """Build a seamless natural room-tone bed from the quietest frames of the same studio recording."""
    hop = int(sr * 0.25)
    n_win = len(wav) // hop
    energies = []
    for i in range(n_win):
        seg = wav[i * hop : (i + 1) * hop]
        rms = float(np.sqrt(np.mean(seg ** 2) + 1e-12))
        energies.append((rms, i))
    # Pick quietest non-digital-zero window (rms > 1e-5) for realistic room tone
    non_zero = [x for x in energies if x[0] > 1e-5]
    if not non_zero:
        return np.zeros((length, wav.shape[1]), dtype=np.float32)
    non_zero.sort()
    _, best_idx = non_zero[min(2, len(non_zero) - 1)]
    grain = wav[best_idx * hop : (best_idx + 1) * hop].copy()
    # Apply gentle crossfade looping to build arbitrary length without clicks
    xf = min(int(sr * 0.03), len(grain) // 4)
    step = len(grain) - xf
    out = np.zeros((length + len(grain), wav.shape[1]), dtype=np.float32)
    fade_in = np.linspace(0.0, 1.0, xf, dtype=np.float32)[:, None]
    fade_out = 1.0 - fade_in
    pos = 0
    while pos < length:
        chunk = grain.copy()
        if pos > 0:
            chunk[:xf] *= fade_in
            out[pos : pos + xf] *= fade_out
        out[pos : pos + len(chunk)] += chunk
        pos += step
    return out[:length]


def mask_audio(wav: np.ndarray, sr: int, segments: list[dict], fade_ms: float = 25.0) -> np.ndarray:
    out = wav.astype(np.float32).copy()
    xf = max(1, int(round(sr * fade_ms / 1000.0)))
    # Smooth half-cosine fade
    t_fade = np.linspace(0.0, np.pi, xf, dtype=np.float32)
    w_down = (0.5 * (1.0 + np.cos(t_fade)))[:, None]
    w_up = 1.0 - w_down
    for seg in segments:
        s0 = max(0, int(round(seg["start_sec"] * sr)))
        s1 = min(len(out), int(round(seg["end_sec"] * sr)))
        room = extract_room_tone(wav, sr, s1 - s0)
        # Match the original half-amplitude room bed.
        room *= 0.5
        out[s0 : s0 + xf] = out[s0 : s0 + xf] * w_down + room[:xf] * w_up
        out[s0 + xf : s1 - xf] = room[xf : (s1 - s0) - xf]
        out[s1 - xf : s1] = room[(s1 - s0) - xf :] * w_down + out[s1 - xf : s1] * w_up
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audio", type=Path, required=True, help="Authorized original 48 kHz GAPS WAV")
    parser.add_argument("--cache", type=Path, required=True, help="Existing cache with the approved crop")
    args = parser.parse_args()
    check(args.audio, "8cb6b7a761db18fd0fb8e1340a96d03dcfad93e23d541dd67d68ffa5bbeca070")
    segments = json.loads((TASK / "environment/materials/segments.json").read_bytes())["segments"]
    wav, rate = sf.read(args.audio, dtype="float32", always_2d=True)
    buf = BytesIO()
    sf.write(buf, mask_audio(wav, rate, segments), rate, format="WAV", subtype="PCM_24")
    hashes = {e["path"]: e["sha256"] for e in json.loads((TASK / "materials.json").read_bytes())["files"]}
    if hashlib.sha256(buf.getbuffer()).hexdigest() != hashes["media/guitar_masked.wav"]:
        raise ValueError("Reconstructed audio does not match the release digest")
    for name in ("media/guitar_masked.wav", "media/guitar_masked.mp4"):
        check(args.cache / name, hashes[name])
    print("Reproduced the WAV in memory and verified both approved media files.")


if __name__ == "__main__":
    main()
