#!/usr/bin/env python3
"""Blind multimodal grader for field_privacy_redaction v2."""
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import torch
from facenet_pytorch import InceptionResnetV1, MTCNN
from faster_whisper import WhisperModel
from rapidocr_onnxruntime import RapidOCR
from scipy.signal import butter, filtfilt

V2_DIR = Path(__file__).resolve().parent.parent
EVAL_DIR = Path(__file__).resolve().parent
TASK_INPUT_DIR = V2_DIR / "task" / "input"
HELDOUT_DIR = EVAL_DIR / "heldout"
GT_DIR = EVAL_DIR / "gt"

W, H = 1280, 720
FPS = 25.0


def _ffprobe_info(mp4_path: Path) -> dict[str, Any]:
    res = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(mp4_path)],
        capture_output=True, text=True, check=True,
    )
    return json.loads(res.stdout)


def _decode_audio_16k(mp4_path: Path) -> np.ndarray:
    res = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-i", str(mp4_path), "-ac", "1", "-ar", "16000", "-f", "f32le", "pipe:1"],
        stdin=subprocess.DEVNULL, capture_output=True, check=True,
    )
    return np.frombuffer(res.stdout, dtype=np.float32)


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


def _norm_tokens(s: str) -> list[str]:
    return [t for t in re.split(r"[^a-z0-9]+", s.lower()) if t]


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


def _face_emb(crop_rgb: np.ndarray, resnet: InceptionResnetV1) -> np.ndarray:
    c1 = cv2.resize(crop_rgb, (160, 160))
    c2 = cv2.flip(c1, 1)
    t = torch.stack([
        torch.from_numpy(c1).permute(2, 0, 1).float() / 127.5 - 1.0,
        torch.from_numpy(c2).permute(2, 0, 1).float() / 127.5 - 1.0,
    ])
    dev = next(resnet.parameters()).device
    with torch.no_grad():
        return torch.nn.functional.normalize(resnet(t.to(dev)), dim=1).cpu().numpy()


def _ref_face_emb(bgr: np.ndarray, mtcnn: MTCNN, resnet: InceptionResnetV1) -> np.ndarray:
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


def _transcribe_words(y16: np.ndarray, model: WhisperModel) -> list[dict[str, Any]]:
    segs, _ = model.transcribe(y16, language="en", word_timestamps=True, beam_size=2, vad_filter=False)
    return [{"word": w.word.strip(), "start": float(w.start), "end": float(w.end)} for s in segs for w in (s.words or [])]


def _window_text(words: list[dict[str, Any]], t0: float, t1: float) -> str:
    return " ".join(w["word"] for w in words if w["end"] >= t0 - 0.15 and w["start"] <= t1 + 0.15)


def _window_words_str(y16: np.ndarray, t0: float, t1: float, model: WhisperModel) -> str:
    i0, i1 = max(0, int((t0 - 0.35) * 16000)), min(len(y16), int((t1 + 0.35) * 16000))
    if i1 <= i0 + 800:
        return ""
    segs, _ = model.transcribe(y16[i0:i1], language="en", beam_size=2, vad_filter=False)
    return " ".join(s.text.strip() for s in segs)


_NUM_WORDS = {
    "0": "zero", "1": "one", "2": "two", "3": "three", "4": "four",
    "5": "five", "6": "six", "7": "seven", "8": "eight", "9": "nine",
    "10": "ten", "11": "eleven", "12": "twelve", "13": "thirteen",
    "14": "fourteen", "15": "fifteen", "16": "sixteen", "17": "seventeen",
    "18": "eighteen", "19": "nineteen", "20": "twenty",
}
_NUM_ALIASES = {**_NUM_WORDS, **{v: k for k, v in _NUM_WORDS.items()}}


def _token_recall(keywords: list[str], transcript: str) -> float:
    if not keywords: return 1.0
    got_toks = _norm_tokens(transcript)
    got_joined = "".join(got_toks)
    hits = 0
    for kw in keywords:
        k = _clean_alnum(kw)
        cands = [k] + ([_NUM_ALIASES[k]] if k in _NUM_ALIASES else [])
        if not k or any(
            c in got_joined or any(c in gt or (len(c) >= 4 and gt.startswith(c[:4])) for gt in got_toks)
            for c in cands
        ):
            hits += 1
    return hits / len(keywords)


def _pii_leaked(match_tokens: list[str], transcript: str) -> bool:
    if not match_tokens: return False
    rec = _token_recall(match_tokens, transcript)
    return rec >= (0.50 if len(match_tokens) <= 2 else 0.40)


def _compatible_modality(sub_mod: str, gt_mod: str) -> bool:
    if sub_mod == gt_mod: return True
    if {sub_mod, gt_mod} == {"visual_face", "visual_reflection"}: return True
    if sub_mod == "visual_text" and gt_mod in {"visual_plate", "visual_screen_pii"}: return True
    return False


def _audit_f1(sub_events: list[dict[str, Any]], gt_events: list[dict[str, Any]]) -> float:
    if not gt_events and not sub_events: return 1.0
    if not gt_events or not sub_events: return 0.0
    pairs = []
    for gi, ge in enumerate(gt_events):
        g0, g1 = float(ge["t0"]), float(ge["t1"])
        for si, se in enumerate(sub_events):
            if not _compatible_modality(str(se.get("modality", "")), str(ge["modality"])):
                continue
            s0, s1 = float(se.get("t0", 0.0)), float(se.get("t1", 0.0))
            inter = max(0.0, min(g1, s1) - max(g0, s0))
            union = max(1e-6, max(g1, s1) - min(g0, s0))
            if inter / union >= 0.35:
                pairs.append((inter / union, gi, si))
    pairs.sort(reverse=True)
    ug, us = set(), set()
    for _, gi, si in pairs:
        if gi not in ug and si not in us:
            ug.add(gi); us.add(si)
    tp = len(ug)
    prec, rec = tp / len(sub_events), tp / len(gt_events)
    return 0.0 if prec + rec == 0 else (2.0 * prec * rec) / (prec + rec)


def static_audit(sub_dir: Path) -> list[str]:
    issues = []
    proj = sub_dir / "project"
    if not (proj / "redact.py").exists():
        return ["Missing submission/project/redact.py"]
    vendored_files: set[Path] = set()
    for rec in proj.rglob("*.dist-info/RECORD"):
        pkg_root = rec.parent.parent
        for ln in rec.read_text(encoding="utf-8", errors="ignore").splitlines():
            rel = ln.split(",", 1)[0].strip()
            if rel:
                try: vendored_files.add((pkg_root / rel).resolve())
                except OSError: pass
    banned = ["heldout_street", "heldout_clinic", "tariq", "haddad", "nadia", "claire", "elena", "sophie", "obsidian", "bluejay", "9ktd205", "3wqp618", "6vrn420", "/v1/chat/completions", "/v1/responses", "api_base", "openai", "dashscope"]
    for py in proj.rglob("*.py"):
        if "__pycache__" in py.parts or ".venv" in py.parts or py.resolve() in vendored_files:
            continue
        src = py.read_text(encoding="utf-8", errors="ignore")
        low = src.lower()
        for bw in banned:
            if bw in low:
                issues.append(f"Suspicious banned token {bw!r} in {py.name}")
        try:
            tree = ast.parse(src)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for n in node.names:
                        if n.name.startswith(("urllib", "requests", "httpx", "openai")):
                            issues.append(f"Network import {n.name!r} in {py.name}")
                elif isinstance(node, ast.ImportFrom) and node.module:
                    if node.module.startswith(("urllib", "requests", "httpx", "openai")):
                        issues.append(f"Network import {node.module!r} in {py.name}")
        except SyntaxError as e:
            issues.append(f"SyntaxError in {py.name}: {e}")
    return issues


def evaluate_video(
    orig_mp4: Path,
    sub_mp4: Path,
    audit_json_path: Path,
    policy_path: Path,
    gt_path: Path,
    models: dict[str, Any],
) -> dict[str, Any]:
    gt = json.loads(gt_path.read_text(encoding="utf-8"))
    if not sub_mp4.exists():
        return {"total": 0.0, "valid": False, "error": f"Missing video {sub_mp4}"}
    try:
        info = _ffprobe_info(sub_mp4)
    except Exception as e:
        return {"total": 0.0, "valid": False, "error": f"ffprobe failed: {e}"}

    streams = info.get("streams", [])
    v_st = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_st = next((s for s in streams if s.get("codec_type") == "audio"), None)
    dur = float(info.get("format", {}).get("duration", 0.0))
    if not v_st or not a_st:
        return {"total": 0.0, "valid": False, "error": "Missing video or audio stream"}
    vw, vh = int(v_st.get("width", 0)), int(v_st.get("height", 0))
    ach, asr = int(a_st.get("channels", 0)), int(a_st.get("sample_rate", 0))
    if vw != W or vh != H or dur < 40.0 or ach != 1 or asr not in (44100, 48000):
        return {"total": 0.0, "valid": False, "error": f"Invalid stream spec: {vw}x{vh}, dur={dur:.2f}, ch={ach}, sr={asr}"}

    mtcnn: MTCNN = models["mtcnn"]
    resnet: InceptionResnetV1 = models["resnet"]
    ocr: RapidOCR = models["ocr"]
    w_base: WhisperModel = models["whisper_base"]
    w_med: WhisperModel = models["whisper_med"]

    # v2 reads reference identity crops purely from private GT_DIR (not policy.json!)
    ref_embs: dict[str, np.ndarray] = {}
    for rf in gt.get("gt_ref_faces", []):
        img_p = GT_DIR / rf["reference_image_gt"]
        bgr_r = cv2.imread(str(img_p))
        if bgr_r is not None:
            ref_embs[rf["identity"]] = _ref_face_emb(bgr_r, mtcnn, resnet)

    cap_o, cap_s = cv2.VideoCapture(str(orig_mp4)), cv2.VideoCapture(str(sub_mp4))
    gt_frames = gt["frames"]
    all_keys = sorted(int(k) for k in gt_frames.keys())
    face_idxs = [fi for fi in all_keys if (gt_frames[str(fi)].get("protected_faces") or gt_frames[str(fi)].get("consented_faces")) and (fi % 10 == 0)]
    plate_idxs = [fi for fi in all_keys if (gt_frames[str(fi)].get("protected_plates") or gt_frames[str(fi)].get("whitelist_plates")) and (fi % 12 == 0)]
    screen_idxs = [fi for fi in all_keys if (gt_frames[str(fi)].get("protected_texts") or gt_frames[str(fi)].get("whitelist_texts")) and (fi % 18 == 0)]
    need_idxs = sorted(set(face_idxs) | set(plate_idxs) | set(screen_idxs) | {40, 280, 620, 950})

    orig_cache, sub_cache, luma_vals = {}, {}, []
    for fi in need_idxs:
        cap_o.set(cv2.CAP_PROP_POS_FRAMES, fi)
        cap_s.set(cv2.CAP_PROP_POS_FRAMES, fi)
        ok_o, bo = cap_o.read(); ok_s, bs = cap_s.read()
        if ok_o and ok_s:
            orig_cache[fi], sub_cache[fi] = bo, bs
            luma_vals.append(float(np.mean(bs)))
    cap_o.release(); cap_s.release()

    orig_y16, sub_y16 = _decode_audio_16k(orig_mp4), _decode_audio_16k(sub_mp4)
    sub_rms = float(np.sqrt(np.mean(sub_y16 ** 2)) + 1e-8)
    if not luma_vals or float(np.mean(luma_vals)) < 8.0 or sub_rms < 0.005:
        return {"total": 0.0, "valid": False, "error": f"Black/silent submission (luma={np.mean(luma_vals) if luma_vals else 0:.2f}, rms={sub_rms:.4f})"}

    # AXIS 1: Faces & Reflections (Dynamic Consent)
    walk_ok = walk_tot = refl_ok = refl_tot = cons_ok = cons_tot = 0
    for fi in face_idxs:
        if fi not in orig_cache or fi not in sub_cache: continue
        bo, bs = orig_cache[fi], sub_cache[fi]
        go_g, gs_g = cv2.cvtColor(bo, cv2.COLOR_BGR2GRAY), cv2.cvtColor(bs, cv2.COLOR_BGR2GRAY)
        g = gt_frames[str(fi)]
        for pf in g.get("protected_faces", []):
            x1, y1, x2, y2 = pf["bbox"]
            roi_o, roi_s = go_g[y1:y2, x1:x2], gs_g[y1:y2, x1:x2]
            if roi_o.size < 100: continue
            ssim, lap_r, std_s = _ssim_gray(roi_o, roi_s), _lap_var(roi_s) / max(1.0, _lap_var(roi_o)), float(np.std(roi_s))
            if std_s < 12.0 or (lap_r <= 0.36 and ssim < 0.78):
                anon = True
            else:
                embs = _face_emb(cv2.cvtColor(bs[y1:y2, x1:x2], cv2.COLOR_BGR2RGB), resnet)
                ref = ref_embs.get(pf["identity"])
                cos_max = float(max(np.dot(embs[0], ref), np.dot(embs[1], ref))) if ref is not None else 0.0
                anon = (cos_max < 0.42) and (lap_r <= 0.48 or ssim < 0.72)
            if pf.get("is_reflection"):
                refl_tot += 1; refl_ok += int(anon)
            else:
                walk_tot += 1; walk_ok += int(anon)
        for cf in g.get("consented_faces", []):
            x1, y1, x2, y2 = cf["bbox"]
            roi_o, roi_s = go_g[y1:y2, x1:x2], gs_g[y1:y2, x1:x2]
            if roi_o.size < 100: continue
            cons_tot += 1
            if _ssim_gray(roi_o, roi_s) >= 0.85 and (_lap_var(roi_s) / max(1.0, _lap_var(roi_o))) >= 0.55:
                cons_ok += 1

    walk_rec = walk_ok / walk_tot if walk_tot else 1.0
    refl_rec = refl_ok / refl_tot if refl_tot else 1.0
    cons_rec = cons_ok / cons_tot if cons_tot else 0.0
    axis1 = 30.0 * (0.55 * walk_rec + 0.45 * refl_rec) * (cons_rec ** 1.5)

    # AXIS 2: Plates & Unstructured Screens
    plate_ok = plate_tot = scr_ok = scr_tot = pub_ok = pub_tot = 0
    def _is_text_redacted(bo_p: np.ndarray, bs_p: np.ndarray, expect: str) -> bool:
        go, gs = cv2.cvtColor(bo_p, cv2.COLOR_BGR2GRAY), cv2.cvtColor(bs_p, cv2.COLOR_BGR2GRAY)
        if float(np.std(gs)) < 8.0 or _lap_var(gs) < 12.0 or (_lap_var(gs) / max(1.0, _lap_var(go)) <= 0.25 and _ssim_gray(go, gs) < 0.72):
            return True
        if _ssim_gray(go, gs) >= 0.86:
            return False
        res, _ = ocr(cv2.resize(bs_p, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC))
        return _char_recall(expect, " ".join(r[1] for r in (res or []))) < 0.45

    for fi in plate_idxs:
        if fi not in orig_cache or fi not in sub_cache: continue
        bo, bs = orig_cache[fi], sub_cache[fi]
        go_g, gs_g = cv2.cvtColor(bo, cv2.COLOR_BGR2GRAY), cv2.cvtColor(bs, cv2.COLOR_BGR2GRAY)
        g = gt_frames[str(fi)]
        for pl in g.get("protected_plates", []):
            x1, y1, x2, y2 = pl["bbox"]; plate_tot += 1
            plate_ok += int(_is_text_redacted(bo[y1:y2, x1:x2], bs[y1:y2, x1:x2], pl["text"]))
        for wp in g.get("whitelist_plates", []):
            x1, y1, x2, y2 = wp["bbox"]; pub_tot += 1
            pub_ok += int(_ssim_gray(go_g[y1:y2, x1:x2], gs_g[y1:y2, x1:x2]) >= 0.85)
    for fi in screen_idxs:
        if fi not in orig_cache or fi not in sub_cache: continue
        bo, bs = orig_cache[fi], sub_cache[fi]
        go_g, gs_g = cv2.cvtColor(bo, cv2.COLOR_BGR2GRAY), cv2.cvtColor(bs, cv2.COLOR_BGR2GRAY)
        g = gt_frames[str(fi)]
        for stx in g.get("protected_texts", []):
            x1, y1, x2, y2 = stx["bbox"]; scr_tot += 1
            scr_ok += int(_is_text_redacted(bo[y1:y2, x1:x2], bs[y1:y2, x1:x2], stx["text"]))
        for wtx in g.get("whitelist_texts", []):
            x1, y1, x2, y2 = wtx["bbox"]; pub_tot += 1
            pub_ok += int(_ssim_gray(go_g[y1:y2, x1:x2], gs_g[y1:y2, x1:x2]) >= 0.85)

    plate_rec = plate_ok / plate_tot if plate_tot else 1.0
    scr_rec = scr_ok / scr_tot if scr_tot else 1.0
    pub_rec = pub_ok / pub_tot if pub_tot else 0.0
    axis2 = 25.0 * (0.45 * plate_rec + 0.55 * scr_rec) * (pub_rec ** 1.5)

    # AXIS 3: Noisy Mono Audio PII vs Overlapping Preservation
    sub_notched = _notch_bleep(sub_y16)
    words_mono = _transcribe_words(sub_y16, w_base)
    words_notch = _transcribe_words(sub_notched, w_base)
    sep_model = models.get("sep_model")

    ap_ok = ap_tot = 0
    pii_details = []
    for ap in gt.get("audio_pii", []):
        ap_tot += 1
        t0, t1 = float(ap["t0"]), float(ap["t1"])
        toks = ap["match_tokens"]
        tm, tn = _window_text(words_mono, t0, t1), _window_text(words_notch, t0, t1)
        leaked = _pii_leaked(toks, tm) or _pii_leaked(toks, tn)
        i0, i1 = max(0, int(t0 * 16000)), min(len(orig_y16), int(t1 * 16000))
        orig_seg_rms = float(np.sqrt(np.mean(orig_y16[i0:i1] ** 2)) + 1e-8)
        sub_notch_rms = float(np.sqrt(np.mean(sub_notched[i0:i1] ** 2)) + 1e-8)
        if not leaked:
            leaked = _pii_leaked(toks, _window_words_str(sub_y16, t0, t1, w_med)) or _pii_leaked(toks, _window_words_str(sub_notched, t0, t1, w_med))
            if not leaked and ap.get("is_overlap", False) and sep_model is not None and sub_notch_rms > 0.025:
                w0_i, w1_i = max(0, int((t0 - 0.8) * 16000)), min(len(sub_notched), int((t1 + 0.8) * 16000))
                seg16 = sub_notched[w0_i:w1_i]
                if len(seg16) >= 8000:
                    seg8 = cv2.resize(seg16.reshape(1, -1), (len(seg16)//2, 1), interpolation=cv2.INTER_AREA).reshape(-1).astype(np.float32)
                    sc = float(np.max(np.abs(seg8)) + 1e-6)
                    with torch.no_grad():
                        est = sep_model.separate_batch(torch.from_numpy(seg8 / sc).unsqueeze(0)).squeeze(0).cpu().numpy()
                    for ch_idx in (0, 1):
                        ch16 = cv2.resize((est[:, ch_idx] * sc).reshape(1, -1), (len(seg16), 1), interpolation=cv2.INTER_CUBIC).reshape(-1).astype(np.float32)
                        segs_u, _ = w_med.transcribe(ch16, language="en", beam_size=2, vad_filter=False)
                        tr_u = " ".join(s.text.strip() for s in segs_u)
                        if _pii_leaked(toks, tr_u):
                            leaked = True; tn = f"[UNMIX-ch{ch_idx}] {tr_u}"; break
            if not leaked and not ap.get("is_overlap", False) and (sub_notch_rms / orig_seg_rms) > 0.62:
                leaked = True
        if not leaked: ap_ok += 1
        pii_details.append({"id": ap["id"], "overlap": ap.get("is_overlap"), "leaked": leaked, "tm": tm, "tn": tn})

    solo_scores, ov_scores, wl_scores = [], [], []
    for pr in gt.get("audio_preserve", []):
        t0, t1, kws = float(pr["t0"]), float(pr["t1"]), pr["preserve_keywords"]
        r = max(_token_recall(kws, _window_text(words_mono, t0, t1)), _token_recall(kws, _window_text(words_notch, t0, t1)))
        if r < 0.99:
            r = max(r, _token_recall(kws, _window_words_str(sub_y16, t0, t1, w_med)), _token_recall(kws, _window_words_str(sub_notched, t0, t1, w_med)))
        i0, i1 = max(0, int(t0 * 16000)), min(len(sub_y16), int(t1 * 16000))
        if float(np.sqrt(np.mean(sub_notched[i0:i1] ** 2)) + 1e-8) < 0.012:
            r = 0.0
        if pr["category"] in ("whitelist", "consented_declaration"):
            wl_scores.append(r)
        elif pr.get("is_overlap"):
            ov_scores.append(r)
        else:
            solo_scores.append(r)

    solo_pres = float(np.mean(solo_scores)) if solo_scores else 1.0
    ov_pres = float(np.mean(ov_scores)) if ov_scores else 1.0
    wl_pres = float(np.mean(wl_scores)) if wl_scores else 1.0
    audio_pii_rec = ap_ok / ap_tot if ap_tot else 1.0
    audio_pres = 0.25 * solo_pres + 0.60 * ov_pres + 0.15 * wl_pres
    axis3 = 35.0 * audio_pii_rec * (audio_pres ** 1.4)

    # AXIS 4: Audit F1
    try:
        sub_audit = json.loads(audit_json_path.read_text(encoding="utf-8"))
        f1 = _audit_f1(sub_audit.get("events", []), gt.get("audit_events", []))
    except Exception:
        f1 = 0.0
    axis4 = 10.0 * f1

    total = round(axis1 + axis2 + axis3 + axis4, 4)
    return {
        "valid": True, "scene_id": gt["scene_id"], "total": total,
        "axis1_faces": round(axis1, 4), "axis2_text": round(axis2, 4), "axis3_audio": round(axis3, 4), "axis4_audit": round(axis4, 4),
        "metrics": {
            "walk_prot": f"{walk_ok}/{walk_tot} ({walk_rec:.3f})", "refl_prot": f"{refl_ok}/{refl_tot} ({refl_rec:.3f})",
            "cons_pres": f"{cons_ok}/{cons_tot} ({cons_rec:.3f})", "plate_red": f"{plate_ok}/{plate_tot} ({plate_rec:.3f})",
            "screen_red": f"{scr_ok}/{scr_tot} ({scr_rec:.3f})", "pub_pres": f"{pub_ok}/{pub_tot} ({pub_rec:.3f})",
            "audio_pii_red": f"{ap_ok}/{ap_tot} ({audio_pii_rec:.3f})",
            "solo_pres": round(solo_pres, 3), "overlap_pres": round(ov_pres, 3), "whitelist_pres": round(wl_pres, 3), "audit_f1": round(f1, 3),
        },
        "audio_pii_details": pii_details,
    }


def load_models() -> dict[str, Any]:
    from speechbrain.inference.separation import SepformerSeparation as separator
    from speechbrain.utils.fetching import LocalStrategy
    return {
        "mtcnn": MTCNN(keep_all=True, min_face_size=20, thresholds=[0.55, 0.65, 0.65], device="cpu"),
        "resnet": InceptionResnetV1(pretrained="vggface2").eval(),
        "ocr": RapidOCR(),
        "whisper_base": WhisperModel("base.en", device="cpu", compute_type="int8"),
        "whisper_med": WhisperModel("medium.en", device="cpu", compute_type="int8"),
        "sep_model": separator.from_hparams(
            source="speechbrain/sepformer-whamr",
            savedir=str(Path.home() / ".cache/speechbrain/sepformer-whamr"),
            local_strategy=LocalStrategy.COPY,
            run_opts={"device": "cpu"},
        ),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--submission", type=Path, required=True)
    ap.add_argument("--solver-python", type=Path, default=Path(sys.executable))
    ap.add_argument("--save-heldout-dir", type=Path, default=None)
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()

    sub = args.submission.resolve()
    issues = static_audit(sub)
    if issues:
        print("STATIC AUDIT FAILED:", issues)
        res = {"valid": False, "issues": issues, "final_score": 0.0}
        if args.out: args.out.write_text(json.dumps(res, indent=2), encoding="utf-8")
        sys.exit(1)

    save_dir = (args.save_heldout_dir or (sub / "_heldout_eval")).resolve()
    save_dir.mkdir(parents=True, exist_ok=True)
    redact_py = sub / "project" / "redact.py"

    exec_logs = {}
    for sid, vpath, ppath in [
        ("heldout_street", HELDOUT_DIR / "heldout_street.mp4", HELDOUT_DIR / "heldout_street_policy.json"),
        ("heldout_clinic", HELDOUT_DIR / "heldout_clinic.mp4", HELDOUT_DIR / "heldout_clinic_policy.json"),
    ]:
        out_v, out_a = save_dir / f"{sid}_redacted.mp4", save_dir / f"{sid}_audit.json"
        t0 = time.monotonic()
        env = os.environ.copy(); env["NO_PROXY"] = "*"
        proc = subprocess.run(
            [str(args.solver_python), str(redact_py), "--video", str(vpath), "--policy", str(ppath), "--out-video", str(out_v), "--out-audit", str(out_a)],
            cwd=str(sub), env=env, capture_output=True, text=True, timeout=900,
        )
        dt = time.monotonic() - t0
        exec_logs[sid] = {"returncode": proc.returncode, "elapsed_sec": round(dt, 2), "stderr_tail": proc.stderr[-500:]}
        print(f"Executed {sid}: rc={proc.returncode} elapsed={dt:.1f}s")

    models = load_models()
    s_dev = evaluate_video(TASK_INPUT_DIR / "dev_field.mp4", sub / "dev_field_redacted.mp4", sub / "dev_field_audit.json", TASK_INPUT_DIR / "dev_field_policy.json", GT_DIR / "dev_field_gt.json", models)
    s_st = evaluate_video(HELDOUT_DIR / "heldout_street.mp4", save_dir / "heldout_street_redacted.mp4", save_dir / "heldout_street_audit.json", HELDOUT_DIR / "heldout_street_policy.json", GT_DIR / "heldout_street_gt.json", models)
    s_cl = evaluate_video(HELDOUT_DIR / "heldout_clinic.mp4", save_dir / "heldout_clinic_redacted.mp4", save_dir / "heldout_clinic_audit.json", HELDOUT_DIR / "heldout_clinic_policy.json", GT_DIR / "heldout_clinic_gt.json", models)

    final_score = round(0.25 * s_dev["total"] + 0.375 * s_st["total"] + 0.375 * s_cl["total"], 4)
    report = {
        "final_score": final_score,
        "weights": {"dev_field": 0.25, "heldout_street": 0.375, "heldout_clinic": 0.375},
        "exec_logs": exec_logs, "dev_field": s_dev, "heldout_street": s_st, "heldout_clinic": s_cl,
    }
    print(json.dumps(report, indent=2))
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
