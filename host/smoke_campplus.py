#!/usr/bin/env python3
"""Verify frozen CAMPPlus weights with synthetic audio; never produces a review or similarity score."""
from pathlib import Path
import argparse
import hashlib
import importlib.metadata
import json
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=Path, required=True, help="Extracted CAMPPlus bundle root containing manifest.json")
    parser.add_argument("--output", type=Path, required=True, help="Write technical report outside the repository")
    args = parser.parse_args()
    import torch
    import torchaudio
    from funasr.models.campplus.model import CAMPPlus
    root = args.assets.resolve()
    manifest = json.loads((root / "manifest.json").read_text())
    torch.set_num_threads(2)
    t = torch.arange(48000, dtype=torch.float32) / 16000
    audio = (.2 * torch.sin(2 * torch.pi * (160 * t + 20 * t * t))
             + .1 * torch.sin(2 * torch.pi * 320 * t)) * (.6 + .4 * torch.sin(2 * torch.pi * 3 * t))
    features = torchaudio.compliance.kaldi.fbank(audio[None, :], num_mel_bins=80)
    features = features - features.mean(0, keepdim=True)
    models = []
    for item in manifest["files"]:
        relative = Path(item["path"])
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError("Unsafe model path")
        path = root / relative
        if path.is_symlink() or not path.resolve().is_relative_to(root):
            raise ValueError("Unsafe model path")
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if path.stat().st_size != item["bytes"] or digest != item["sha256"]:
            raise ValueError("Frozen model checksum mismatch")
        started = time.monotonic()
        model = CAMPPlus(memory_efficient=False)
        model.load_state_dict(torch.load(path, map_location="cpu", weights_only=True), strict=True)
        model.eval()
        with torch.inference_mode():
            embedding = model(features[None, :, :])
        if tuple(embedding.shape) != (1, 192) or not torch.isfinite(embedding).all() or embedding.norm() <= 0:
            raise ValueError("Invalid embedding")
        models.append({"model": item["model"], "sha256": digest,
                       "strict_state_dict_loaded": True, "embedding_shape": list(embedding.shape),
                       "embedding_finite": True, "embedding_norm": round(embedding.norm().item(), 6),
                       "seconds": round(time.monotonic() - started, 3)})
    names = ["funasr", "torch", "torchaudio", "numpy", "scipy", "librosa", "kaldiio", "setuptools",
             "omegaconf", "hydra-core", "antlr4-python3-runtime", "torch-complex", "PyYAML"]
    report = {"ready": len(models) == 2, "test_kind": "technical CPU synthetic-audio inference only",
              "not_a_human_review": True, "not_a_speaker_similarity_score": True,
              "audio": {"sample_rate": 16000, "samples": 48000, "generated": "deterministic chirp and harmonics"},
              "features_shape": list(features.shape),
              "versions": {name: importlib.metadata.version(name) for name in names}, "models": models}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"ready": report["ready"], "models_checked": len(models)}))
    return 0 if report["ready"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
