"""Wav2Vec2 Base 960h CTC scores for a short English speech clip.
omniale-torch-python /opt/omniale/examples/run_wav2vec2.py speech.wav --output ctc.npz
Input: one clip, decoded to 16 kHz mono.
NPZ: logits [T,32], tokens [32], time_s [T] (frame starts at 20 ms steps).
"""
import argparse
from pathlib import Path

import numpy as np

from _media import audio


def infer(path, output):
    import torch
    from transformers import Wav2Vec2ForCTC, Wav2Vec2Processor

    root = Path("/models/huggingface/hub/models--facebook--wav2vec2-base-960h/snapshots")
    snapshot = next(root.glob("*/config.json")).parent
    processor = Wav2Vec2Processor.from_pretrained(snapshot, local_files_only=True)
    # The inference checkpoint omits the training-only masking embedding.
    model = Wav2Vec2ForCTC.from_pretrained(
        snapshot, local_files_only=True, mask_time_prob=0.0, mask_feature_prob=0.0
    ).cuda().eval()
    inputs = processor(audio(path, 16000), sampling_rate=16000, return_tensors="pt")
    with torch.inference_mode():
        logits = model(inputs.input_values.cuda()).logits[0].cpu().numpy()
    tokens = processor.tokenizer.convert_ids_to_tokens(list(range(logits.shape[1])))
    times = np.arange(len(logits)) * model.config.inputs_to_logits_ratio / 16000
    np.savez(output, logits=logits, tokens=tokens, time_s=times)
    print(output, logits.shape)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("input")
    p.add_argument("--output", required=True)
    args = p.parse_args()
    infer(args.input, args.output)
