"""Align detected faces with YuNet and extract OpenCV SFace embeddings.
python /opt/omniale/examples/run_sface.py frame.jpg --output faces.npz
Input: one image. NPZ: xywh [N,4] pixels and embeddings [N,128] float32.
Vectors are L2-normalized in detection order. N may be zero.
"""
import argparse
import numpy as np

from _media import image
from run_yunet import detect


def extract(frame):
    import cv2

    model = cv2.FaceRecognizerSF.create("/models/vision/opencv_zoo/face_recognition_sface_2021dec.onnx", "")
    faces = detect(frame)
    vectors = []
    for face in faces:
        row = np.array([*face["xywh"], *np.ravel(face["landmarks"]), face["score"]], dtype=np.float32)
        crop = model.alignCrop(frame, row)
        vector = model.feature(crop)[0]
        vectors.append(vector / np.maximum(np.linalg.norm(vector), 1e-12))
    boxes = np.array([f["xywh"] for f in faces], dtype=np.float32).reshape(-1, 4)
    return boxes, np.array(vectors, dtype=np.float32).reshape(-1, 128)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("input")
    p.add_argument("--output", required=True)
    args = p.parse_args()
    boxes, embeddings = extract(image(args.input))
    np.savez(args.output, xywh=boxes, embeddings=embeddings)
    print(args.output, embeddings.shape)
