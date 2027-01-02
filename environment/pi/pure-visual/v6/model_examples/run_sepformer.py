"""Separate a short speech mixture with SepFormer WSJ0-3Mix.
omniale-torch-python /opt/omniale/examples/run_sepformer.py mix.wav --output voices
Input: one mixture, decoded to 8 kHz mono.
Output directory: source1.wav through source3.wav at 8 kHz. Order can vary across clips.
"""
import argparse
from pathlib import Path
import tempfile

from _media import audio


def separate(path, output):
    import soundfile as sf
    import torch
    from speechbrain.inference.separation import SepformerSeparation

    root = "/models/huggingface/hub/models--speechbrain--sepformer-wsj03mix/snapshots"
    source = f"{root}/21e78b44a378092c34fff32ba8e788a73584f474"
    with tempfile.TemporaryDirectory() as cache:
        model = SepformerSeparation.from_hparams(source=source, savedir=cache, run_opts={"device": "cuda"})
    with torch.inference_mode():
        sources = model.separate_batch(torch.from_numpy(audio(path, 8000))[None])[0]
    output.mkdir(parents=True, exist_ok=True)
    for i, samples in enumerate(sources.T, 1):
        sf.write(output / f"source{i}.wav", samples.cpu().numpy(), 8000, subtype="FLOAT")
    print(output, sources.shape[1], "sources")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("input")
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    separate(args.input, args.output)
