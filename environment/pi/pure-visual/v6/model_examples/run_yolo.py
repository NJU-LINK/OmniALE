"""Detect objects with YOLOv8n.
omniale-torch-python /opt/omniale/examples/run_yolo.py frame.jpg --output objects.json
Input: one image. Output: JSON [{label, score, xyxy}] in original image pixels.
xyxy gives left, top, right, bottom. No detections gives [].
"""
import argparse

from _media import save_json


def detect(path):
    from ultralytics import YOLO

    model = YOLO("/models/vision/yolov8n/yolov8n.pt")
    result = model.predict(path, device=0, verbose=False)[0]
    boxes = result.boxes.cpu()
    return [dict(label=result.names[int(cls)], score=float(score), xyxy=box.tolist())
            for cls, score, box in zip(boxes.cls, boxes.conf, boxes.xyxy)]


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("input")
    p.add_argument("--output", required=True)
    args = p.parse_args()
    save_json(args.output, detect(args.input))
