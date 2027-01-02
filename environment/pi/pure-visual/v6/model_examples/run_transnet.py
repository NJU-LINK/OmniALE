"""Find candidate cuts in a short constant-frame-rate video with TransNetV2.
omniale-torch-python /opt/omniale/examples/run_transnet.py video.mp4 --output shots.npz
NPZ: score [T] per decoded frame, cut_frames (zero-based), cut_s (seconds).
Each above-threshold run contributes its highest-scoring frame.
"""
import argparse

import numpy as np


def predict(path):
    import cv2
    import torch
    from transnetv2_pytorch import TransNetV2

    class LocalModel(TransNetV2):
        def _load_pretrained_weights(self):
            weights = "/models/video/transnetv2/transnetv2-pytorch-weights.pth"
            self.load_state_dict(torch.load(weights, map_location=self.device, weights_only=True))

    cap = cv2.VideoCapture(path)
    fps = cap.get(cv2.CAP_PROP_FPS)
    cap.release()
    if not fps > 0:
        raise ValueError("Expected a readable constant-frame-rate video")
    model = LocalModel(device="cuda")
    with torch.inference_mode():
        _, scores, _ = model.predict_video(path, quiet=True)
    return scores.flatten().cpu().numpy(), fps


def cut_frames(scores, threshold):
    edges = np.diff(np.r_[0, scores >= threshold, 0])
    spans = zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1))
    return np.array([i + scores[i:j].argmax() for i, j in spans], dtype=np.int64)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("input")
    p.add_argument("--threshold", type=float, default=0.5)
    p.add_argument("--output", required=True)
    args = p.parse_args()
    scores, fps = predict(args.input)
    cuts = cut_frames(scores, args.threshold)
    np.savez(args.output, score=scores, cut_frames=cuts, cut_s=cuts / fps)
    print(args.output, len(cuts), "cuts")
