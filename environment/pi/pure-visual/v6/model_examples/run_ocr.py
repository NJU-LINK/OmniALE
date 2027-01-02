"""RapidOCR PP-OCRv4 for roughly horizontal Chinese or English text.
python /opt/omniale/examples/run_ocr.py frame.jpg --output text.json
Input: one image. Output: JSON [{xyxy, text, score}] in original pixels.
Boxes use left, top, right, bottom. Score is the mean decoded character score.
"""
import argparse
from pathlib import Path

import cv2
import numpy as np

from _media import image, save_json, session


def boxes(frame, detector):
    h, w = frame.shape[:2]
    scale = min(1, 960 / max(w, h))
    size = tuple(max(32, round(d * scale / 32) * 32) for d in (w, h))
    x = cv2.resize(frame, size) / 255.0
    x = (x - [0.485, 0.456, 0.406]) / [0.229, 0.224, 0.225]
    mask = detector.run(None, {"x": x.transpose(2, 0, 1)[None].astype("float32")})[0][0, 0]
    contours, _ = cv2.findContours((mask > 0.3).astype("uint8"), cv2.RETR_EXTERNAL,
                                   cv2.CHAIN_APPROX_SIMPLE)
    for contour in contours:
        x, y, dx, dy = cv2.boundingRect(contour)
        if min(dx, dy) < 3:
            continue
        pad = round(min(dx, dy) * 0.6)
        sx, sy = w / mask.shape[1], h / mask.shape[0]
        yield [max(0, int((x - pad) * sx)), max(0, int((y - pad) * sy)),
               min(w, round((x + dx + pad) * sx)), min(h, round((y + dy + pad) * sy))]


def line_input(crop, width):
    h, w = crop.shape[:2]
    length = min(width, max(1, round(48 * w / h)))
    x = np.zeros((1, 3, 48, width), dtype="float32")
    x[0, :, :, :length] = cv2.resize(crop, (length, 48)).transpose(2, 0, 1) / 127.5 - 1
    return {"x": x}


def recognize(frame):
    root = Path("/models/ocr/rapidocr-ppocr")
    det = session(root / "ch_PP-OCRv4_det_infer.onnx")
    cls = session(root / "ch_ppocr_mobile_v2.0_cls_infer.onnx")
    rec = session(root / "ch_PP-OCRv4_rec_infer.onnx")
    chars = [""] + rec.get_modelmeta().custom_metadata_map["character"].splitlines() + [" "]
    rows = []
    for box in boxes(frame, det):
        x, y, r, b = box
        crop = frame[y:b, x:r]
        if cls.run(None, line_input(crop, 192))[0][0, 1] > 0.9:
            crop = cv2.rotate(crop, cv2.ROTATE_180)
        width = max(320, round(48 * (r - x) / (b - y)))
        scores = rec.run(None, line_input(crop, width))[0][0]
        # CTC collapses adjacent repeats before removing blank tokens.
        ids = scores.argmax(axis=1)
        keep = (ids != 0) & (ids != np.r_[-1, ids[:-1]])
        if keep.any():
            text = "".join(chars[i] for i in ids[keep])
            rows.append(dict(xyxy=box, text=text, score=float(scores[keep].max(axis=1).mean())))
    return sorted(rows, key=lambda row: (row["xyxy"][1], row["xyxy"][0]))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("input")
    p.add_argument("--output", required=True)
    args = p.parse_args()
    save_json(args.output, recognize(image(args.input)))
