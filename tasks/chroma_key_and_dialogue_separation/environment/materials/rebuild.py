
"""Offline reconstruction of the three Case 11 deliverable renders."""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile
import wave

import cv2
import numpy as np

WIDTH, HEIGHT, FPS, RATE, SHOT_FRAMES, REVIEW_FRAMES = 512, 288, 25, 48000, 100, 600
SAMPLES_PER_FRAME = RATE // FPS
ROLE_NAMES = "ABC"


def read_png(path, channels, allow_16_bit=False):
    image = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    shape = (HEIGHT, WIDTH, channels)
    valid_types = (np.uint8, np.uint16) if allow_16_bit else (np.uint8,)
    if image is None or image.shape != shape or image.dtype not in valid_types:
        raise ValueError(f"Invalid PNG shape or depth for {path.name}. Expected {shape}.")
    return image


def read_routes(path):
    payload = json.loads(path.read_text())
    if not isinstance(payload, dict) or not isinstance(payload.get("cues"), list):
        raise ValueError("route.json must be an object containing a cues array")
    cursor = 0
    for cue in payload["cues"]:
        if not isinstance(cue, dict) or set(cue) != {"first_frame", "end_frame", "role"}:
            raise ValueError("Each cue needs first_frame, end_frame and role")
        first, end, role = cue["first_frame"], cue["end_frame"], cue["role"]
        if (type(first) is not int or type(end) is not int or first != cursor
                or end <= first or end > REVIEW_FRAMES or role not in tuple(ROLE_NAMES)):
            raise ValueError(f"Invalid SOLO interval at frame {cursor}")
        cursor = end
    if cursor != REVIEW_FRAMES:
        raise ValueError("The cues must cover exactly [0,600)")
    return payload["cues"]


def source_stem(path):
    count = REVIEW_FRAMES * SAMPLES_PER_FRAME
    with wave.open(str(path), "rb") as source:
        if (source.getnchannels(), source.getsampwidth(), source.getframerate(),
                source.getnframes(), source.getcomptype()) != (1, 2, RATE, count, "NONE"):
            raise ValueError(f"{path.name} must be 24 seconds of mono 48 kHz PCM16")
        data = source.readframes(count)
    if len(data) != count * 2:
        raise ValueError(f"Truncated audio in {path.name}")
    return np.frombuffer(data, "<i2")


def to_linear(rgb):
    return np.where(rgb <= .04045, rgb / 12.92, ((rgb + .055) / 1.055) ** 2.4)


def to_encoded(rgb):
    return np.where(rgb <= .0031308, 12.92 * rgb, 1.055 * rgb ** (1 / 2.4) - .055)


def ffmpeg(*args, data=None):
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                    *map(str, args)], input=data, check=True, timeout=150)


def rebuild_shot(layers, background, output):
    names = {f"{n:04d}.png" for n in range(SHOT_FRAMES)}
    if not layers.is_dir() or {p.name for p in layers.iterdir()} != names:
        raise ValueError(f"{layers.name} requires precisely 100 sequential RGBA PNGs")
    frames = bytearray()
    for name in sorted(names):
        rgba = read_png(layers / name, 4, allow_16_bit=True)
        values = rgba.astype(np.float32) / np.iinfo(rgba.dtype).max
        alpha = values[..., 3:4]
        composed = to_linear(values[..., :3]) * alpha + background * (1 - alpha)
        frames.extend(np.rint(to_encoded(composed).clip(0, 1) * 255).astype("uint8").tobytes())
    ffmpeg("-f", "rawvideo", "-pixel_format", "bgr24", "-video_size", f"{WIDTH}x{HEIGHT}",
           "-framerate", FPS, "-i", "pipe:0", "-an", "-vf", "scale=out_color_matrix=bt709",
           "-c:v", "libx264", "-crf", 14, "-threads", 2, "-pix_fmt", "yuv420p", "-colorspace",
           "bt709", "-color_primaries", "bt709", "-color_trc", "iec61966-2-1",
           "-movflags", "+faststart", output, data=bytes(frames))


def rebuild_review(guide, submission, output):
    cues = read_routes(submission / "route.json")
    stems = {role: source_stem(submission / f"voice_{role}.wav") for role in ROLE_NAMES}
    samples = np.empty(REVIEW_FRAMES * SAMPLES_PER_FRAME, dtype="<i2")
    for cue in cues:
        first, end = (cue[key] * SAMPLES_PER_FRAME for key in ("first_frame", "end_frame"))
        samples[first:end] = stems[cue["role"]][first:end]
    ffmpeg("-i", guide, "-f", "s16le", "-ac", 1, "-ar", RATE, "-i", "pipe:0", "-map", "0:v:0",
           "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-movflags",
           "+faststart", output, data=samples.tobytes())


def rebuild(inputs, submission, output):
    output.mkdir(parents=True, exist_ok=True)
    bg = to_linear(read_png(inputs / "green.png", 3).astype(np.float32) / 255)
    with tempfile.TemporaryDirectory(prefix=".reconstruct-", dir=output) as directory:
        stage = Path(directory)
        for clip in (1, 2):
            rebuild_shot(submission / f"foreground_{clip}", bg, stage / f"output_{clip}.mp4")
        rebuild_review(inputs / "route_guide.mp4", submission, stage / "dialogue_review.mp4")
        for file in stage.iterdir():
            file.replace(output / file.name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("input", "submission", "output"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    args = parser.parse_args()
    rebuild(args.input, args.submission, args.output)
