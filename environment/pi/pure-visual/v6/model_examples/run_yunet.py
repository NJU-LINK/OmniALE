"""Detect faces with OpenCV YuNet.
python /opt/omniale/examples/run_yunet.py frame.jpg --output faces.json
Input: one image. Output: JSON [{xywh, landmarks, score}] in original pixels.
Five (x,y) landmarks per face. No faces gives [].
"""
import argparse

from _media import image, save_json

WEIGHTS = "/models/vision/opencv_zoo/face_detection_yunet_2023mar.onnx"


def detect(frame):
    import cv2

    detector = cv2.FaceDetectorYN.create(WEIGHTS, "", frame.shape[1::-1])
    _, faces = detector.detect(frame)
    if faces is None:
        return []
    return [dict(xywh=f[:4].tolist(), landmarks=f[4:14].reshape(5, 2).tolist(), score=float(f[14]))
            for f in faces]


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("input")
    p.add_argument("--output", required=True)
    args = p.parse_args()
    save_json(args.output, detect(image(args.input)))
