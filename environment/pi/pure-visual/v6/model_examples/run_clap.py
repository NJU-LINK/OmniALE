"""CLAP audio/text retrieval. Use --model music for the music checkpoint.
omniale-torch-python /opt/omniale/examples/run_clap.py --audio a.wav b.wav --text "music" "speech" --output out.npz
Input: N clips (first 10 s each, 48 kHz mono), M text prompts.
NPZ: audio_embeddings [N,512], text_embeddings [M,512], similarity [N,M].
Rows follow input order. Scores are cosine similarities, higher means closer.
"""
import argparse
from pathlib import Path

import numpy as np

from _media import audio

REPOS = {"general": "clap-htsat-unfused", "music": "larger_clap_music"}


def inputs(root, clips, texts):
    from transformers import ClapProcessor

    processor = ClapProcessor.from_pretrained(root, local_files_only=True)
    waveforms = [audio(path, 48000, seconds=10) for path in clips]
    features = processor.feature_extractor(waveforms, sampling_rate=48000, return_tensors="np")
    tokens = processor.tokenizer(texts, padding=True, truncation=True, return_tensors="np")
    return features.input_features, tokens.input_ids, tokens.attention_mask


def save_scores(path, a, t):
    a = a / np.maximum(np.linalg.norm(a, axis=1, keepdims=True), 1e-12)
    t = t / np.maximum(np.linalg.norm(t, axis=1, keepdims=True), 1e-12)
    np.savez(path, audio_embeddings=a, text_embeddings=t, similarity=a @ t.T)
    print(path, "similarity", (len(a), len(t)))


def arguments(description, models=None):
    p = argparse.ArgumentParser(description=description)
    if models:
        p.add_argument("--model", choices=models, default="general")
    p.add_argument("--audio", nargs="+", required=True)
    p.add_argument("--text", nargs="+", required=True)
    p.add_argument("--output", required=True)
    return p.parse_args()


def match(args):
    import torch
    from transformers import ClapModel

    snapshots = Path(f"/models/huggingface/hub/models--laion--{REPOS[args.model]}/snapshots")
    # The separate safetensors snapshot has no processor or config.
    root = next(snapshots.glob("*/config.json")).parent
    features, ids, mask = inputs(root, args.audio, args.text)
    model = ClapModel.from_pretrained(root, local_files_only=True).cuda().eval()
    with torch.inference_mode():
        result = model(input_features=torch.as_tensor(features, device="cuda"),
                       input_ids=torch.as_tensor(ids, device="cuda"),
                       attention_mask=torch.as_tensor(mask, device="cuda"))
    save_scores(args.output, result.audio_embeds.cpu().numpy(), result.text_embeds.cpu().numpy())


if __name__ == "__main__":
    match(arguments(__doc__, REPOS))
