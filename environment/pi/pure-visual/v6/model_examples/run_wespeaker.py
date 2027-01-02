"""Extract WeSpeaker embeddings for speaker comparison.
omniale-torch-python /opt/omniale/examples/run_wespeaker.py a.wav b.wav --output voices.npy
Input: N speech clips, each containing one speaker.
Output: float32 [N,256] in input order, L2-normalized. E @ E.T gives cosine similarities.
"""
import argparse
import numpy as np

from _media import audio, session


def embed(model, path):
    import torch
    from torchaudio.compliance import kaldi

    wav = torch.from_numpy(audio(path, 16000)).unsqueeze(0) * 32768
    feats = kaldi.fbank(wav, num_mel_bins=80, sample_frequency=16000, dither=0)
    feats -= feats.mean(dim=0)
    vector = model.run(["embs"], {"feats": feats.numpy()[None]})[0][0]
    return vector / np.maximum(np.linalg.norm(vector), 1e-12)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("inputs", nargs="+")
    p.add_argument("--output", required=True)
    args = p.parse_args()
    model = session("/models/speaker/wespeaker-voxceleb-resnet34-lm/voxceleb_resnet34_LM.onnx")
    embeddings = np.stack([embed(model, path) for path in args.inputs])
    np.save(args.output, embeddings)
    print(args.output, embeddings.shape)
