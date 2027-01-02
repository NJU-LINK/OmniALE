"""Separate music with the local HTDemucs checkpoint.
omniale-torch-python /opt/omniale/examples/run_demucs.py music.wav --output stems
Input: one music file.
Output directory: stereo vocals.wav, drums.wav, bass.wav and other.wav at 44.1 kHz.
"""
import argparse
from pathlib import Path


def separate(path, output):
    import soundfile as sf
    from demucs.api import Separator

    repo = Path("/models/torch/hub/checkpoints")
    separator = Separator(model="955717e8", repo=repo, device="cuda", shifts=0)
    _, stems = separator.separate_audio_file(path)
    output.mkdir(parents=True, exist_ok=True)
    for name, wav in stems.items():
        sf.write(output / f"{name}.wav", wav.detach().cpu().numpy().T,
                 separator.samplerate, subtype="FLOAT")
    print(output, list(stems))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("input", type=Path)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    separate(args.input, args.output)
