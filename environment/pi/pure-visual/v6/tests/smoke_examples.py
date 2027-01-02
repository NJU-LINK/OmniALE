"""Run all 24 documented model variants in the GPU image, outside an agent session.

python smoke_examples.py short.mp4 transcript.txt
Supply 4–8 seconds of clear speech with a large frontal face and its UTF-8 transcript.
"""
import argparse
import ast
import json
from pathlib import Path
import shlex
import subprocess
import tempfile

import numpy as np
import soundfile as sf

EXAMPLES = Path("/opt/omniale/examples")


def commands():
    for script in sorted(EXAMPLES.glob("run_*.py")):
        doc = ast.get_docstring(ast.parse(script.read_text()))
        command = shlex.split(doc.splitlines()[1])
        assert command[1] == str(script)
        yield command
        if script.name == "run_whisper.py":
            for model in ("small", "large-v3"):
                yield [model if part == "turbo" else part for part in command]
        if script.name == "run_clap.py":
            yield [*command, "--model", "music"]


def check_output(path):
    assert path.exists(), path
    if path.is_dir():
        waves = sorted(path.glob("*.wav"))
        assert len(waves) == (4 if path.name == "stems" else 3)
        for wav in waves:
            check_output(wav)
    elif path.suffix == ".wav":
        samples, rate = sf.read(path)
        assert rate > 0 and samples.size and np.isfinite(samples).all()
    elif path.suffix == ".json":
        rows = json.loads(path.read_text())
        assert isinstance(rows, list) and (rows or path.name == "text.json"), path
    elif path.suffix == ".npy":
        vectors = np.load(path)
        assert vectors.shape == (2, 256) and np.isfinite(vectors).all()
    elif path.suffix == ".npz":
        with np.load(path) as data:
            assert data.files
            for name in data.files:
                values = data[name]
                if np.issubdtype(values.dtype, np.number):
                    assert np.isfinite(values).all(), name
            if "similarity" in data:
                assert data["similarity"].shape == (len(data["audio_embeddings"]), 2)
            if "embeddings" in data:
                assert data["embeddings"].shape[1] == 128 and len(data["embeddings"])
    else:
        raise ValueError(path)


def run(video, transcript, root):
    subprocess.run(["ffmpeg", "-v", "error", "-i", video, "-ar", "16000", "-ac", "1",
                    root / "clip.wav", "-frames:v", "1", root / "frame.jpg"], check=True)
    cases = list(commands())
    assert len(cases) == 24, "Expected 21 examples and 3 additional variants"
    failures = []
    for i, command in enumerate(cases):
        work = root / str(i)
        work.mkdir()
        out = command[command.index("--output") + 1]
        for arg in command[2:command.index("--output")]:
            if arg.endswith((".wav", ".jpg", ".mp4", ".txt")):
                source = {".wav": root / "clip.wav", ".jpg": root / "frame.jpg",
                          ".mp4": video, ".txt": transcript}[Path(arg).suffix]
                (work / arg).symlink_to(source)
        print(shlex.join(command), flush=True)
        try:
            subprocess.run(command, cwd=work, check=True)
            check_output(work / out)
        except (subprocess.CalledProcessError, AssertionError, ValueError, OSError) as error:
            failures.append((shlex.join(command), str(error)))
    if failures:
        raise SystemExit(f"Failed {len(failures)}/{len(cases)}: {failures}")
    print("24/24 commands and output checks passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    parser.add_argument("transcript", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        run(args.video.resolve(strict=True), args.transcript.resolve(strict=True), Path(folder))
