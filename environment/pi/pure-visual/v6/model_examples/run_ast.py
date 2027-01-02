"""Classify sound events with AudioSet AST.
omniale-torch-python /opt/omniale/examples/run_ast.py a.wav b.wav --output events.npz
Input: N media clips, first 10 seconds per clip at 16 kHz mono.
NPZ: scores [N,527] in input order, labels [527]. Independent sigmoid scores.
"""
import argparse
from pathlib import Path

import numpy as np

from _media import audio


def classify(paths):
    import torch
    from transformers import ASTFeatureExtractor, ASTForAudioClassification

    root = Path("/models/huggingface/hub/models--MIT--ast-finetuned-audioset-10-10-0.4593/snapshots")
    snapshot = next(root.glob("*/config.json")).parent
    processor = ASTFeatureExtractor.from_pretrained(snapshot, local_files_only=True)
    model = ASTForAudioClassification.from_pretrained(snapshot, local_files_only=True).cuda().eval()
    waves = [audio(path, 16000, seconds=10) for path in paths]
    features = processor(waves, sampling_rate=16000, return_tensors="pt").to("cuda")
    with torch.inference_mode():
        scores = model(**features).logits.sigmoid().cpu().numpy()
    labels = [model.config.id2label[i] for i in range(scores.shape[1])]
    return scores, labels


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("inputs", nargs="+")
    p.add_argument("--output", required=True)
    args = p.parse_args()
    scores, labels = classify(args.inputs)
    np.savez(args.output, scores=scores, labels=labels)
    print(args.output, scores.shape)
