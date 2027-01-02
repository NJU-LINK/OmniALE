"""Image, token and audio primitives shared by the Payload evaluator."""
import re

import cv2
import numpy as np
from scipy.signal import butter, filtfilt


def _notch_bleep(y16: np.ndarray) -> np.ndarray:
    if len(y16) < 64:
        return y16
    b, a = butter(4, [720.0 / 8000.0, 1300.0 / 8000.0], btype="bandstop")
    return filtfilt(b, a, y16).astype(np.float32)


def _ssim_gray(a: np.ndarray, b: np.ndarray) -> float:
    if a.size == 0 or b.size == 0:
        return 0.0
    if a.shape != b.shape:
        b = cv2.resize(b, (a.shape[1], a.shape[0]), interpolation=cv2.INTER_AREA)
    a_f, b_f = a.astype(np.float64), b.astype(np.float64)
    c1, c2 = 6.5025, 58.5225
    mu1 = cv2.GaussianBlur(a_f, (7, 7), 1.5)
    mu2 = cv2.GaussianBlur(b_f, (7, 7), 1.5)
    s1 = cv2.GaussianBlur(a_f * a_f, (7, 7), 1.5) - mu1 * mu1
    s2 = cv2.GaussianBlur(b_f * b_f, (7, 7), 1.5) - mu2 * mu2
    s12 = cv2.GaussianBlur(a_f * b_f, (7, 7), 1.5) - mu1 * mu2
    return float(np.mean(((2 * mu1 * mu2 + c1) * (2 * s12 + c2)) / np.maximum((mu1 * mu1 + mu2 * mu2 + c1) * (s1 + s2 + c2), 1e-8)))


def _lap_var(gray: np.ndarray) -> float:
    return 0.0 if gray.size < 16 else float(cv2.Laplacian(gray, cv2.CV_64F).var())


def _clean_alnum(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _char_recall(expected: str, ocr_text: str) -> float:
    exp, got = _clean_alnum(expected), _clean_alnum(ocr_text)
    if not exp: return 0.0
    if exp in got: return 1.0
    m, n = len(exp), len(got)
    if n == 0: return 0.0
    dp = [0] * (n + 1)
    for ch in exp:
        prev = 0
        for j in range(1, n + 1):
            cur = dp[j]
            dp[j] = (prev + 1) if ch == got[j - 1] else max(dp[j], dp[j - 1])
            prev = cur
    return dp[n] / m


def _face_emb(crop_rgb: np.ndarray, resnet) -> np.ndarray:
    pixels = cv2.resize(crop_rgb, (160, 160))
    cache = getattr(resnet, "payload_embedding", None)
    if cache is not None:
        return cache(pixels, lambda: _embed_pixels(pixels, resnet))
    return _embed_pixels(pixels, resnet)


def _embed_pixels(c1, resnet):
    import torch
    c2 = cv2.flip(c1, 1)
    t = torch.stack([
        torch.from_numpy(c1).permute(2, 0, 1).float() / 127.5 - 1.0,
        torch.from_numpy(c2).permute(2, 0, 1).float() / 127.5 - 1.0,
    ])
    dev = next(resnet.parameters()).device
    with torch.no_grad():
        return torch.nn.functional.normalize(resnet(t.to(dev)), dim=1).cpu().numpy()


def _ref_face_emb(bgr: np.ndarray, mtcnn, resnet) -> np.ndarray:
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    h, w = rgb.shape[:2]
    boxes, probs = mtcnn.detect(rgb)
    if boxes is not None:
        best = max(zip(boxes, probs), key=lambda bp: bp[1])
        if best[1] >= 0.70:
            x1, y1, x2, y2 = [max(0, int(v)) for v in best[0]]
            if x2 - x1 >= 24 and y2 - y1 >= 24:
                return _face_emb(rgb[y1:y2, x1:x2], resnet)[0]
    return _face_emb(rgb[int(0.18*h):int(0.82*h), int(0.18*w):int(0.82*w)], resnet)[0]
