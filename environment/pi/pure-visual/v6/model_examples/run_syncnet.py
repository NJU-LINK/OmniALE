"""Estimate lip sync with S3FD and SyncNet v2 on a short talking-face video.
omniale-torch-python /opt/omniale/examples/run_syncnet.py speech.mp4 --output sync.json
Input: visible speaking face for >2 s and audio, optionally a separate --audio file.
JSON per face track: offset_frames (25 fps, positive if audio leads), confidence, distance.
An empty list means no usable track. Higher confidence and lower distance are better.
"""
import argparse

from _media import save_json


def analyze(path, audio=None):
    from syncnet_python import SyncNetPipeline

    root = "/models/av/syncnet_v2"
    pipeline = SyncNetPipeline(device="cuda", s3fd_weights=f"{root}/sfd_face.pth",
                               syncnet_weights=f"{root}/syncnet_v2.model")
    offsets, confidences, distances, *_ = pipeline.inference(path, audio_path=audio)
    return [dict(offset_frames=off, confidence=conf, distance=dist)
            for off, conf, dist in zip(offsets, confidences, distances, strict=True)]


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("input")
    p.add_argument("--audio")
    p.add_argument("--output", required=True)
    args = p.parse_args()
    save_json(args.output, analyze(args.input, args.audio))
