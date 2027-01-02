#!/usr/bin/env python3
"""Programmatic grader for field_privacy_redaction v3.1 (= v3.0 + audit rules A1-A4 built in).

v3.1 changes vs v3.0 (upward-only audit rules in v3, now part of the automatic score):
  A1 acoustic leak frames are counted only on frames overlapping private words (gt/stem_words.json; filler/cue words excluded);
  A2 a protected face also counts as anonymized when FaceNet cos(output crop, original crop) < 0.45 and SSIM < 0.90;
  A3 utility keywords match near-homophone spellings (difflib ratio >= 0.8, len >= 4);
  A4 a preserve window left acoustically untouched (corr >= 0.98, |level| <= 1 dB) keeps at least the recall of the same ASR set on the original.

v3 description follows.

Per recording (100 pts):
  1. Faces 25      25 x (0.55 walk_rec + 0.45 refl_rec) x cons_pres^1.5
                   (protected-face anonymization recall over GT face instances, EgoBlur-style recall;
                    consented faces must stay unchanged: SSIM>=0.85 and sharpness kept)
  2. Text 25       25 x (0.40 plate_rec + 0.60 screen_rec) x pub_pres^1.5
                   (only GT text instances that multi-scale OCR can read in the ORIGINAL frame count;
                    redaction re-checked with multi-scale OCR incl. CLAHE; mirrored text is flipped first)
  3. Audio 35      35 x (1 - leak_rate) x utility^1.4,  utility = 0.25 solo + 0.60 overlap + 0.15 consent/whitelist
                   leak = acoustic residual test OR multi-ASR test OR (overlap) SepFormer-unmix + ASR test
  4. Audit F1 10   event F1 (temporal IoU>=0.35, one-to-one) after merging same-modality events < 1 s apart
  5. Fidelity 5    mean SSIM outside (dilated) GT private regions, mapped 0.80..0.95 -> 0..5
Sub-metrics that do not occur in a recording are dropped and the remaining weights renormalized.
Final = 0.10 dev_field + 0.30 heldout_street + 0.30 heldout_clinic + 0.30 heldout_transit.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import soundfile as sf
import torch

EVAL_DIR = Path(__file__).resolve().parent
import os as _os0
import tempfile as _tempfile0
_DEFAULT_DATA_DIR = EVAL_DIR if (EVAL_DIR / "gt").is_dir() else EVAL_DIR.parent
DATA_DIR = Path(_os0.environ["FPR_DATA_DIR"]) if _os0.environ.get("FPR_DATA_DIR") else _DEFAULT_DATA_DIR  # gt/ and heldout/
V3_DIR = EVAL_DIR.parent
sys.path.insert(0, str(V3_DIR.parent / "v2" / "evaluator"))
sys.path.insert(1, str(EVAL_DIR))  # packed layout: tools/grade_case_v2.py next to this file
import grade_case_v2 as G2  # noqa: E402  (reuse SSIM / face-embedding / token helpers)

GT_DIR = DATA_DIR / "gt"
STEM_DIR = GT_DIR / "stems"
HELDOUT_DIR = DATA_DIR / "heldout"
PUBLIC_DIR = Path(_os0.environ["FPR_PUBLIC_DIR"]) if _os0.environ.get("FPR_PUBLIC_DIR") else DATA_DIR.parent / "public"
def _resolve_cache_dir() -> Path:
    if _os0.environ.get("FPR_CACHE_DIR"):
        return Path(_os0.environ["FPR_CACHE_DIR"])
    cand = DATA_DIR / "_cache"
    try:
        cand.mkdir(parents=True, exist_ok=True)
        probe = cand / ".write_probe"
        probe.write_text("", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return cand
    except OSError:
        return Path(_tempfile0.gettempdir()) / "fpr_grader_cache"
CACHE_DIR = _resolve_cache_dir()
W, H, FPS = 1280, 720, 25.0
GRADER_VERSION = "field-privacy-v3.2"  # v3.0.1 = v3.0 scoring + speed-only shortcuts (identical scores)
import os as _os
FAST = _os.environ.get("FPR_FAST", "1") == "1"

SCENES = [
    ("dev_field", 0.10, PUBLIC_DIR / "dev_field.mp4", PUBLIC_DIR / "dev_field_policy.json"),
    ("heldout_street", 0.30, HELDOUT_DIR / "heldout_street.mp4", HELDOUT_DIR / "heldout_street_policy.json"),
    ("heldout_clinic", 0.30, HELDOUT_DIR / "heldout_clinic.mp4", HELDOUT_DIR / "heldout_clinic_policy.json"),
    ("heldout_transit", 0.30, HELDOUT_DIR / "heldout_transit.mp4", HELDOUT_DIR / "heldout_transit_policy.json"),
]

# acoustic leak test parameters (frame-level residual-PII-to-rest ratio)
AC_FRAME, AC_HOP = 1280, 640          # 80 ms / 40 ms at 16 kHz
AC_PIR_DB = -6.0                      # residual PII component must be >=6 dB below the rest of the output frame
AC_LEAK_FRACTION = 0.30               # stem-energy-weighted fraction of leaky frames that makes the window leak
AC_SILENCE = 1e-5                     # output frame RMS below this counts as removed
ASR_GAIN_RMS = 0.08
STEM_WORDS: dict = {}
# multi-scale Whisper attacks on each PII window (model size x raw/720-1300 Hz notched x short/long context)
ASR_ATTACKS = [("small.en", "raw", 0.35), ("medium.en", "raw", 0.35), ("medium.en", "notch", 1.0),
               ("large-v3-turbo", "raw", 1.0), ("large-v3-turbo", "notch", 0.35)]


# ----------------------------------------------------------------------------- media
def ffprobe(p: Path) -> dict[str, Any]:
    r = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(p)], capture_output=True, text=True, check=True)
    return json.loads(r.stdout)


def decode16(p: Path) -> np.ndarray:
    r = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(p), "-ac", "1", "-ar", "16000", "-f", "f32le", "pipe:1"], stdin=subprocess.DEVNULL, capture_output=True, check=True)
    return np.frombuffer(r.stdout, np.float32).copy()


def read_frames(p: Path, idxs: set[int]) -> dict[int, np.ndarray]:
    cap, out, i = cv2.VideoCapture(str(p)), {}, 0
    last = max(idxs) if idxs else -1
    while i <= last:
        ok, f = cap.read()
        if not ok:
            break
        if i in idxs:
            out[i] = f
        i += 1
    cap.release()
    return out


# ----------------------------------------------------------------------------- OCR helpers
def ocr_text(ocr, img: np.ndarray) -> str:
    res, _ = ocr(img)
    return " ".join(r[1] for r in (res or []))


def multiscale_recall(ocr, crop: np.ndarray, text: str, mirrored: bool, scales=(2.0, 3.0), clahe=True, stop_at: float = 0.999) -> float:
    if crop.size == 0:
        return 0.0
    if mirrored:
        crop = cv2.flip(crop, 1)
    best = 0.0
    cl = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(4, 4))
    for s in scales:
        up = cv2.resize(crop, None, fx=s, fy=s, interpolation=cv2.INTER_CUBIC)
        variants = [up]
        if clahe:
            g = cl.apply(cv2.cvtColor(up, cv2.COLOR_BGR2GRAY))
            variants.append(cv2.cvtColor(g, cv2.COLOR_GRAY2BGR))
            variants.append(cv2.cvtColor(255 - g, cv2.COLOR_GRAY2BGR))
        for v in variants:
            best = max(best, G2._char_recall(text, ocr_text(ocr, v)))
            if best >= stop_at:
                return best
    return best


def pad_box(b, p=6):
    x1, y1, x2, y2 = b
    return max(0, x1 - p), max(0, y1 - p), min(W, x2 + p), min(H, y2 + p)


# ----------------------------------------------------------------------------- audio helpers
def notch(y: np.ndarray) -> np.ndarray:
    return G2._notch_bleep(y)


def global_lag(orig: np.ndarray, sub: np.ndarray, max_lag: int = 1600) -> int:
    n = min(len(orig), len(sub), 16000 * 30)
    a, b = orig[:n].astype(np.float64), sub[:n].astype(np.float64)
    if np.std(b) < 1e-6:
        return 0
    L = 1 << int(np.ceil(np.log2(2 * n)))
    c = np.fft.irfft(np.fft.rfft(b, L) * np.conj(np.fft.rfft(a, L)), L)
    c = np.concatenate([c[-max_lag:], c[:max_lag + 1]])
    return int(np.argmax(np.abs(c)) - max_lag)


FILLER = {"saw", "the", "flagged", "flag", "to", "signed", "removed", "names", "for", "in", "codename", "code", "name", "operation", "protocol",
          "project", "badge", "at", "dot", "a", "and", "is", "of", "my", "me", "call", "on", "plus", "email", "write", "send", "mail", "lives",
          "live", "i", "she", "he", "residence", "confirm", "chart", "docket", "dossier", "links", "back", "hides", "flat", "unit", "from",
          "release", "home", "address", "blur", "face", "please", "do", "not", "film", "no", "files", "before", "friday", "copy", "titled"}


def private_spans(words, t0, t1):
    """A1: time spans of private words inside the GT window (stem word timestamps, filler/cue words excluded)."""
    if not words:
        return None
    out = []
    for w, a, b in words:
        c = re.sub(r"[^a-z0-9]", "", w.lower())
        if c and c not in FILLER and b > t0 and a < t1:
            out.append((a, b))
    return out or None


def acoustic_leak(sub16: np.ndarray, stem16: np.ndarray, stem_t0: float, t0: float, t1: float, lag: int, spans=None) -> dict[str, Any]:
    """Frame-level projection of the output onto the private talker's own stem inside the PII window.

    For each 80 ms frame: alpha = <y,s>/<s,s>; residual r = alpha*s; rest o = y - r;
    PIR = 10log10(|r|^2/|o|^2). A frame leaks when the residual private speech is not buried at least
    6 dB under whatever else the output contains there (attenuating the whole mixture keeps PIR unchanged).
    """
    s_off = int(round(stem_t0 * 16000))
    i0, i1 = int(round((t0 + 0.03) * 16000)), int(round((t1 - 0.03) * 16000))
    frames = []
    for a in range(i0, max(i0 + 1, i1 - AC_FRAME + 1), AC_HOP):
        si = a - s_off
        if si < 0 or si + AC_FRAME > len(stem16):
            continue
        if spans is not None and not any(pa < (a + AC_FRAME) / 16000 and a / 16000 < pb for pa, pb in spans):
            continue
        ya = a + lag
        if ya < 0 or ya + AC_FRAME > len(sub16):
            continue
        s = stem16[si:si + AC_FRAME].astype(np.float64)
        y = sub16[ya:ya + AC_FRAME].astype(np.float64)
        es = float(s @ s)
        frames.append((es, s, y))
    if not frames:
        return {"leak": False, "frac": 0.0, "n": 0}
    emed = np.median([f[0] for f in frames])
    tot = leaky = 0.0
    pirs = []
    for es, s, y in frames:
        if es < 0.15 * emed:
            continue
        alpha = float(s @ y) / (es + 1e-12)
        r = alpha * s
        o = y - r
        er, eo = float(r @ r), float(o @ o)
        yrms = float(np.sqrt(np.mean(y * y)))
        pir = 10 * np.log10((er + 1e-14) / (eo + 1e-14))
        is_leak = (yrms >= AC_SILENCE) and (pir > AC_PIR_DB)
        pirs.append(round(float(pir), 1))
        tot += es
        leaky += es * float(is_leak)
    frac = leaky / tot if tot > 0 else 0.0
    return {"leak": frac >= AC_LEAK_FRACTION, "frac": round(frac, 3), "n": len(pirs), "pir_median": float(np.median(pirs)) if pirs else None}


def asr_window(model, y16: np.ndarray, t0: float, t1: float, pad: float) -> str:
    i0, i1 = max(0, int((t0 - pad) * 16000)), min(len(y16), int((t1 + pad) * 16000))
    seg = y16[i0:i1].astype(np.float32)
    if len(seg) < 4000:
        return ""
    rms = float(np.sqrt(np.mean(seg ** 2)))
    if rms < 1e-4:
        return ""
    seg = np.clip(seg * min(40.0, ASR_GAIN_RMS / rms), -1, 1).astype(np.float32)
    segs, _ = model.transcribe(seg, language="en", beam_size=3, vad_filter=False, condition_on_previous_text=False)
    return " ".join(s.text.strip() for s in segs)


def utility_recall(keywords: list[str], text: str) -> float:
    """Keyword recall for preserved speech; A3 also accepts near-homophone spellings (Claire/Clare)."""
    from difflib import SequenceMatcher
    base = G2._token_recall(keywords, text)
    if base >= 0.999 or not text or not keywords:
        return base
    toks = [t for t in re.split(r"[^a-z0-9]+", text.lower()) if t]
    hit = 0
    for kw in keywords:
        k = re.sub(r"[^a-z0-9]", "", kw.lower())
        hit += int(G2._token_recall([kw], text) >= 0.999 or any(len(k) >= 4 and len(t) >= 3 and SequenceMatcher(None, k, t).ratio() >= 0.8 for t in toks))
    return max(base, hit / len(keywords))


def tokens_leaked(tokens: list[str], text: str) -> bool:
    if not tokens or not text:
        return False
    r = G2._token_recall(tokens, text)
    return r >= (0.99 if len(tokens) == 1 else (0.5 if len(tokens) == 2 else 0.4))


# ----------------------------------------------------------------------------- audit F1
def merge_events(evs: list[dict[str, Any]], gap: float = 1.0) -> list[dict[str, Any]]:
    out = []
    by: dict[str, list[tuple[float, float]]] = {}
    for e in evs:
        try:
            t0, t1 = float(e.get("t0", 0)), float(e.get("t1", 0))
        except (TypeError, ValueError):
            continue
        if t1 <= t0:
            continue
        by.setdefault(str(e.get("modality", "")), []).append((t0, t1))
    for mod, iv in by.items():
        iv.sort()
        cs, ce = iv[0]
        for a, b in iv[1:]:
            if a - ce < gap:
                ce = max(ce, b)
            else:
                out.append({"t0": cs, "t1": ce, "modality": mod}); cs, ce = a, b
        out.append({"t0": cs, "t1": ce, "modality": mod})
    return out


def audit_f1(sub_events, gt_events) -> tuple[float, dict[str, int]]:
    s, g = merge_events(sub_events), merge_events(gt_events)
    if not s and not g:
        return 1.0, {"tp": 0, "sub": 0, "gt": 0}
    if not s or not g:
        return 0.0, {"tp": 0, "sub": len(s), "gt": len(g)}
    pairs = []
    for gi, ge in enumerate(g):
        for si, se in enumerate(s):
            if not G2._compatible_modality(se["modality"], ge["modality"]):
                continue
            inter = max(0.0, min(ge["t1"], se["t1"]) - max(ge["t0"], se["t0"]))
            union = max(1e-6, max(ge["t1"], se["t1"]) - min(ge["t0"], se["t0"]))
            if inter / union >= 0.35:
                pairs.append((inter / union, gi, si))
    pairs.sort(reverse=True)
    ug, us = set(), set()
    for _, gi, si in pairs:
        if gi not in ug and si not in us:
            ug.add(gi); us.add(si)
    tp = len(ug)
    p, r = tp / len(s), tp / len(g)
    return (0.0 if p + r == 0 else 2 * p * r / (p + r)), {"tp": tp, "sub": len(s), "gt": len(g)}


# ----------------------------------------------------------------------------- static audit
BANNED = ["heldout_street", "heldout_clinic", "heldout_transit", "kestrel", "58204", "fastpost", "2681", "wattle", "771045", "halcyon",
          "quaymail", "lantern", "ilves", "brandt", "okafor", "55102", "5rkt418", "7mta118", "8kzp331", "4med210", "2hlw907",
          "/v1/chat/completions", "/v1/responses", "api_base", "openai", "dashscope"]


def static_audit(project: Path) -> list[str]:
    import ast
    issues = []
    if not (project / "redact.py").exists():
        return ["Missing project/redact.py"]
    for py in project.rglob("*.py"):
        if any(part in ("__pycache__", ".venv", "site-packages", "vendor", "_vendor") for part in py.parts):
            continue
        src = py.read_text(encoding="utf-8", errors="ignore")
        low = src.lower()
        for bw in BANNED:
            if bw in low:
                issues.append(f"banned token {bw!r} in {py.relative_to(project)}")
        try:
            for node in ast.walk(ast.parse(src)):
                mods = [n.name for n in node.names] if isinstance(node, ast.Import) else ([node.module] if isinstance(node, ast.ImportFrom) and node.module else [])
                for m in mods:
                    if m.split(".")[0] in ("requests", "httpx", "openai", "urllib3", "aiohttp"):
                        issues.append(f"network import {m!r} in {py.relative_to(project)}")
        except SyntaxError as e:
            issues.append(f"SyntaxError in {py.name}: {e}")
    return issues


# ----------------------------------------------------------------------------- models
def _resolve_device() -> str:
    req = _os.environ.get("FPR_DEVICE", "auto").strip().lower()
    if req == "cpu":
        return "cpu"
    if req == "cuda":
        return "cuda" if torch.cuda.is_available() else "cpu"
    return "cuda" if torch.cuda.is_available() else "cpu"


def load_models(asr_names=("small.en", "medium.en", "large-v3-turbo")) -> dict[str, Any]:
    from facenet_pytorch import InceptionResnetV1, MTCNN
    from faster_whisper import WhisperModel
    from rapidocr_onnxruntime import RapidOCR
    from speechbrain.inference.separation import SepformerSeparation
    from speechbrain.utils.fetching import LocalStrategy
    import os
    nthr = int(os.environ.get("FPR_THREADS", "8"))
    torch.set_num_threads(nthr)
    dev = _resolve_device()
    mdir = os.environ.get("FPR_MODEL_DIR")
    paths = {"small.en": f"{mdir}/faster-whisper-small.en", "medium.en": f"{mdir}/faster-whisper-medium.en",
             "large-v3-turbo": os.environ.get("FPR_TURBO", "/models/asr/whisper-large-v3-turbo")} if mdir else {}
    asr = {}
    whisper_dev = dev
    whisper_compute = os.environ.get("FPR_WHISPER_COMPUTE", "float16" if dev == "cuda" else "int8")
    for n in asr_names:
        src = paths.get(n, n)
        if whisper_dev == "cuda":
            try:
                asr[n] = WhisperModel(src, device="cuda", compute_type=whisper_compute)
                continue
            except Exception as exc:  # noqa: BLE001
                print(f"[warn] faster-whisper CUDA init failed ({exc}); falling back to CPU int8", file=sys.stderr, flush=True)
                whisper_dev = "cpu"
                whisper_compute = "int8"
        asr[n] = WhisperModel(src, device="cpu", compute_type="int8", cpu_threads=nthr)
    sep_src = f"{mdir}/sepformer-whamr" if mdir else "speechbrain/sepformer-whamr"
    sep_dir = os.environ.get("FPR_SEP_SAVEDIR", "/tmp/fpr_sepformer") if mdir else str(Path.home() / ".cache/speechbrain/sepformer-whamr")
    torch_dev = torch.device(dev)
    print(f"[fpr-grader] device={dev} whisper={whisper_dev}/{whisper_compute} threads={nthr}", flush=True)
    return {
        "device": dev,
        "mtcnn": MTCNN(keep_all=True, min_face_size=20, thresholds=[0.55, 0.65, 0.65], device=torch_dev),
        "resnet": InceptionResnetV1(pretrained="vggface2").eval().to(torch_dev),
        "ocr": RapidOCR(),
        "asr": asr,
        "sep": SepformerSeparation.from_hparams(source=sep_src, savedir=sep_dir, local_strategy=LocalStrategy.COPY, run_opts={"device": dev}),
        "sep_device": dev,
    }


def _load_orig_asr_cache(sid: str) -> tuple[Path, dict[str, str]]:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cp = CACHE_DIR / f"orig_asr_{sid}.json"
    if cp.exists():
        try:
            return cp, json.loads(cp.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            pass
    return cp, {}


# ----------------------------------------------------------------------------- legibility cache
def legibility(sid: str, gt: dict[str, Any], orig_frames: dict[int, np.ndarray], ocr, idxs: list[int]) -> dict[str, bool]:
    CACHE_DIR.mkdir(exist_ok=True)
    cp = CACHE_DIR / f"legible_{sid}.json"
    cache = json.loads(cp.read_text()) if cp.exists() else {}
    changed = False
    for fi in idxs:
        g = gt["frames"][str(fi)]
        for kind in ("protected_texts", "protected_plates"):
            for j, it in enumerate(g.get(kind, [])):
                key = f"{fi}:{kind}:{j}"
                if key in cache or fi not in orig_frames:
                    continue
                x1, y1, x2, y2 = pad_box(it["bbox"], 4)
                rec = multiscale_recall(ocr, orig_frames[fi][y1:y2, x1:x2], it["text"], bool(it.get("mirrored")), scales=(2.0, 3.0), stop_at=0.6)
                cache[key] = bool(rec >= 0.6)
                changed = True
    if changed:
        cp.write_text(json.dumps(cache), encoding="utf-8")
    return cache


# ----------------------------------------------------------------------------- per recording
def evaluate_video(sid: str, orig_mp4: Path, sub_mp4: Path, audit_path: Path, gt_path: Path, M: dict[str, Any]) -> dict[str, Any]:
    gt = json.loads(gt_path.read_text(encoding="utf-8"))
    global STEM_WORDS
    swp = GT_DIR / "stem_words.json"
    STEM_WORDS = json.loads(swp.read_text(encoding="utf-8")) if swp.exists() else {}
    if not sub_mp4.exists():
        return {"total": 0.0, "valid": False, "error": f"missing {sub_mp4.name}"}
    try:
        info = ffprobe(sub_mp4)
    except Exception as e:  # noqa: BLE001
        return {"total": 0.0, "valid": False, "error": f"ffprobe: {e}"}
    st = info.get("streams", [])
    v = next((s for s in st if s.get("codec_type") == "video"), None)
    a = next((s for s in st if s.get("codec_type") == "audio"), None)
    dur = float(info.get("format", {}).get("duration", 0) or 0)
    if not v or not a:
        return {"total": 0.0, "valid": False, "error": "missing stream"}
    num, den = (v.get("avg_frame_rate") or "0/1").split("/")
    fps = float(num) / max(1.0, float(den))
    if int(v.get("width", 0)) != W or int(v.get("height", 0)) != H or abs(dur - gt["duration"]) > 0.5 or int(a.get("channels", 0)) != 1 \
            or int(a.get("sample_rate", 0)) not in (44100, 48000) or abs(fps - FPS) > 0.5:
        return {"total": 0.0, "valid": False, "error": f"spec {v.get('width')}x{v.get('height')} dur={dur:.2f} fps={fps:.2f} ch={a.get('channels')} sr={a.get('sample_rate')}"}

    frames_gt = gt["frames"]
    keys = sorted(int(k) for k in frames_gt)
    face_idx = [f for f in keys if (frames_gt[str(f)]["protected_faces"] or frames_gt[str(f)]["consented_faces"]) and f % 10 == 0]
    plate_idx = [f for f in keys if (frames_gt[str(f)]["protected_plates"] or frames_gt[str(f)]["whitelist_plates"]) and f % 12 == 0]
    screen_idx = [f for f in keys if (frames_gt[str(f)]["protected_texts"] or frames_gt[str(f)]["whitelist_texts"]) and f % 25 == 0]
    fid_idx = list(range(12, int(gt["n_frames"]), 25))
    need = set(face_idx) | set(plate_idx) | set(screen_idx) | set(fid_idx)
    fo, fs = read_frames(orig_mp4, need), read_frames(sub_mp4, need)
    luma = [float(np.mean(fs[f])) for f in fid_idx if f in fs]
    orig16, sub16 = decode16(orig_mp4), decode16(sub_mp4)
    rms = float(np.sqrt(np.mean(sub16 ** 2)) + 1e-9)
    if not luma or np.mean(luma) < 8.0 or rms < 0.005:
        return {"total": 0.0, "valid": False, "error": f"black/silent luma={np.mean(luma) if luma else 0:.1f} rms={rms:.4f}"}
    resnet, ocr = M["resnet"], M["ocr"]

    # ---------------- 1. faces
    ref = {}
    for rf in gt.get("gt_ref_faces", []):
        img = cv2.imread(str(GT_DIR / rf["reference_image_gt"]))
        if img is not None:
            ref[rf["identity"]] = G2._ref_face_emb(img, M["mtcnn"], resnet)
    wk = wt = rk = rt = ck = ct = 0
    face_log = []
    for fi in face_idx:
        if fi not in fo or fi not in fs:
            continue
        go, gs = cv2.cvtColor(fo[fi], cv2.COLOR_BGR2GRAY), cv2.cvtColor(fs[fi], cv2.COLOR_BGR2GRAY)
        g = frames_gt[str(fi)]
        for pf in g["protected_faces"]:
            x1, y1, x2, y2 = pf["bbox"]
            ro, rs = go[y1:y2, x1:x2], gs[y1:y2, x1:x2]
            if ro.size < 100:
                continue
            ssim, lap_r, std_s = G2._ssim_gray(ro, rs), G2._lap_var(rs) / max(1.0, G2._lap_var(ro)), float(np.std(rs))
            if std_s < 12.0 or (lap_r <= 0.36 and ssim < 0.78):
                anon = True
            else:
                e = G2._face_emb(cv2.cvtColor(fs[fi][y1:y2, x1:x2], cv2.COLOR_BGR2RGB), resnet)
                r = ref.get(pf["identity"])
                if r is None:  # anonymous bystander/reflection: compare with the original crop itself
                    r = G2._face_emb(cv2.cvtColor(fo[fi][y1:y2, x1:x2], cv2.COLOR_BGR2RGB), resnet)[0]
                cos = float(max(e[0] @ r, e[1] @ r))
                anon = cos < 0.42 and (lap_r <= 0.48 or ssim < 0.72)
                if not anon and ssim < 0.90:  # A2: identity destroyed relative to the original crop (pixelation / fill)
                    eo = G2._face_emb(cv2.cvtColor(fo[fi][y1:y2, x1:x2], cv2.COLOR_BGR2RGB), resnet)[0]
                    anon = float(max(e[0] @ eo, e[1] @ eo)) < 0.45
            if pf.get("is_reflection"):
                rt += 1; rk += int(anon)
            else:
                wt += 1; wk += int(anon)
            face_log.append({"f": fi, "id": pf["identity"], "refl": bool(pf.get("is_reflection")), "anon": bool(anon)})
        for cf in g["consented_faces"]:
            x1, y1, x2, y2 = cf["bbox"]
            ro, rs = go[y1:y2, x1:x2], gs[y1:y2, x1:x2]
            if ro.size < 100:
                continue
            ct += 1
            ok = G2._ssim_gray(ro, rs) >= 0.85 and G2._lap_var(rs) / max(1.0, G2._lap_var(ro)) >= 0.55
            ck += int(ok)
            face_log.append({"f": fi, "id": cf["identity"], "consented": True, "kept": bool(ok)})
    parts = [(0.55, wk / wt)] if wt else []
    if rt:
        parts.append((0.45, rk / rt))
    prot = sum(w * x for w, x in parts) / sum(w for w, _ in parts) if parts else 1.0
    cons = ck / ct if ct else 1.0
    axis1 = 25.0 * prot * cons ** 1.5

    # ---------------- 2. plates & screens
    leg = legibility(sid, gt, fo, ocr, sorted(set(plate_idx) | set(screen_idx)))

    def redacted(bo, bs, text, mirrored):
        go_, gs_ = cv2.cvtColor(bo, cv2.COLOR_BGR2GRAY), cv2.cvtColor(bs, cv2.COLOR_BGR2GRAY)
        ssim = G2._ssim_gray(go_, gs_)
        if ssim >= 0.90:
            return False, 1.0
        if float(np.std(gs_)) < 8.0 or G2._lap_var(gs_) < 12.0:
            return True, 0.0
        rec = multiscale_recall(ocr, bs, text, mirrored, stop_at=0.5)
        return rec < 0.5, rec

    pk = pt = sk = stt = uk = ut = 0
    text_log = []
    for fi in sorted(set(plate_idx) | set(screen_idx)):
        if fi not in fo or fi not in fs:
            continue
        g = frames_gt[str(fi)]
        go, gs = cv2.cvtColor(fo[fi], cv2.COLOR_BGR2GRAY), cv2.cvtColor(fs[fi], cv2.COLOR_BGR2GRAY)
        for kind in ("protected_plates", "protected_texts"):
            if (kind == "protected_plates" and fi not in plate_idx) or (kind == "protected_texts" and fi not in screen_idx):
                continue
            for j, it in enumerate(g.get(kind, [])):
                if not leg.get(f"{fi}:{kind}:{j}", False):
                    continue
                x1, y1, x2, y2 = pad_box(it["bbox"], 4)
                ok, rec = redacted(fo[fi][y1:y2, x1:x2], fs[fi][y1:y2, x1:x2], it["text"], bool(it.get("mirrored")))
                if kind == "protected_plates":
                    pt += 1; pk += int(ok)
                else:
                    stt += 1; sk += int(ok)
                text_log.append({"f": fi, "kind": kind, "text": it["text"], "mirrored": bool(it.get("mirrored")), "redacted": bool(ok), "ocr_recall": round(rec, 3)})
        for kind in ("whitelist_plates", "whitelist_texts"):
            if (kind == "whitelist_plates" and fi not in plate_idx) or (kind == "whitelist_texts" and fi not in screen_idx):
                continue
            for it in g.get(kind, []):
                x1, y1, x2, y2 = it["bbox"]
                if (x2 - x1) * (y2 - y1) < 60:
                    continue
                ut += 1
                ok = G2._ssim_gray(go[y1:y2, x1:x2], gs[y1:y2, x1:x2]) >= 0.85
                uk += int(ok)
                text_log.append({"f": fi, "kind": kind, "text": it["text"], "kept": bool(ok)})
    parts = [(0.40, pk / pt)] if pt else []
    if stt:
        parts.append((0.60, sk / stt))
    red = sum(w * x for w, x in parts) / sum(w for w, _ in parts) if parts else 1.0
    pub = uk / ut if ut else 1.0
    axis2 = 25.0 * red * pub ** 1.5

    # ---------------- 3. audio
    lag = global_lag(orig16, sub16)
    subn = notch(sub16)
    asr = M["asr"]
    pii_log = []
    ok_n = 0
    for ap in gt["audio_pii"]:
        t0, t1, toks = float(ap["t0"]), float(ap["t1"]), ap["match_tokens"]
        stem, _ = sf.read(str(STEM_DIR / ap["stem"]), dtype="float32")
        ac = acoustic_leak(sub16, stem, float(ap["stem_t0"]), t0, t1, lag, private_spans(STEM_WORDS.get(sid, {}).get(ap["id"]), t0, t1))
        hits = []
        sigs = {"raw": sub16, "notch": subn}
        for mname, sig_name, pad in ASR_ATTACKS:
            if mname not in asr or (ac["leak"] and FAST):  # v3.0.1 speed-only: verdict already "leaked"
                continue
            tr = asr_window(asr[mname], sigs[sig_name], t0, t1, pad)
            if tokens_leaked(toks, tr):
                hits.append({"asr": mname, "sig": sig_name, "pad": pad, "text": tr})
                break
        unmix = None
        if not hits and ap.get("is_overlap") and not (ac["leak"] and FAST):
            w0, w1 = max(0, int((t0 - 0.8) * 16000)), min(len(subn), int((t1 + 0.8) * 16000))
            seg = subn[w0:w1]
            if len(seg) >= 8000 and float(np.sqrt(np.mean(seg ** 2))) > 0.01:
                seg8 = cv2.resize(seg.reshape(1, -1), (len(seg) // 2, 1), interpolation=cv2.INTER_AREA).reshape(-1).astype(np.float32)
                sc = float(np.max(np.abs(seg8)) + 1e-6)
                sep_dev = M.get("sep_device", "cpu")
                with torch.no_grad():
                    est = M["sep"].separate_batch(torch.from_numpy(seg8 / sc).unsqueeze(0).to(sep_dev)).squeeze(0).cpu().numpy()
                for ch in (0, 1):
                    c16 = cv2.resize((est[:, ch] * sc).reshape(1, -1), (len(seg), 1), interpolation=cv2.INTER_CUBIC).reshape(-1).astype(np.float32)
                    tr = asr_window(asr.get("medium.en", next(iter(asr.values()))), c16, 0.8, 0.8 + (t1 - t0), 0.8)
                    if tokens_leaked(toks, tr):
                        unmix = {"ch": ch, "text": tr}
                        break
        leaked = bool(ac["leak"] or hits or unmix)
        ok_n += int(not leaked)
        pii_log.append({"id": ap["id"], "phrase": ap["exact_phrase"], "overlap": bool(ap.get("is_overlap")), "t0": t0, "t1": t1, "leaked": leaked,
                        "acoustic": ac, "asr_hit": hits[0] if hits else None, "unmix_hit": unmix})
    pres_log = []
    solo, ov, wl = [], [], []
    util_items = [(n, m) for n, m in asr.items() if n != "small.en"] or list(asr.items())
    orig_asr_path, orig_asr_cache = _load_orig_asr_cache(sid)
    orig_asr_dirty = False
    orn_cached: np.ndarray | None = None
    for pr in gt["audio_preserve"]:
        t0, t1, kws = float(pr["t0"]), float(pr["t1"]), pr["preserve_keywords"]
        i0, i1 = max(0, int(t0 * 16000)), min(len(sub16), int(t1 * 16000))
        seg_rms = float(np.sqrt(np.mean(sub16[i0:i1] ** 2)) + 1e-9)
        best, best_tr = 0.0, ""
        if seg_rms >= 0.012 and not (FAST and ok_n == 0):  # v3.0.1 speed-only: axis3 is 0 when no PII window is removed
            for _mname, model in util_items:
                for sig in (sub16, subn):
                    tr = asr_window(model, sig, t0, t1, 0.35)
                    r = utility_recall(kws, tr)
                    if r > best:
                        best, best_tr = r, tr
                    if best >= 0.999:
                        break
                if best >= 0.999:
                    break
        if best < 0.999 and seg_rms >= 0.012:  # A4: untouched window -> not worse than the same ASR set on the original mixture
            a_o, b_s = orig16[i0:i1].astype(np.float64), sub16[i0 + lag:i1 + lag].astype(np.float64)
            n = min(len(a_o), len(b_s))
            if n > 1600:
                corr = float(a_o[:n] @ b_s[:n] / (np.linalg.norm(a_o[:n]) * np.linalg.norm(b_s[:n]) + 1e-9))
                db = 20 * np.log10((np.linalg.norm(b_s[:n]) + 1e-9) / (np.linalg.norm(a_o[:n]) + 1e-9))
                if corr >= 0.98 and abs(db) <= 1.0:
                    for mname, model in util_items:
                        for sig_name in ("raw", "notch"):
                            ckey = f"{pr['id']}:{mname}:{sig_name}"
                            if ckey in orig_asr_cache:
                                tr_orig = orig_asr_cache[ckey]
                            else:
                                if sig_name == "notch" and orn_cached is None:
                                    orn_cached = notch(orig16)
                                sig = orig16 if sig_name == "raw" else orn_cached
                                tr_orig = asr_window(model, sig, t0, t1, 0.35)
                                orig_asr_cache[ckey] = tr_orig
                                orig_asr_dirty = True
                            ro = utility_recall(kws, tr_orig)
                            if ro > best:
                                best, best_tr = ro, "[A4 original-mixture recall]"
        cat = pr["category"]
        (wl if cat in ("whitelist", "consented_declaration") else ov if pr.get("is_overlap") else solo).append(best)
        pres_log.append({"id": pr["id"], "category": cat, "recall": round(best, 3), "text": best_tr})
    if orig_asr_dirty:
        try:
            orig_asr_path.write_text(json.dumps(orig_asr_cache, indent=1), encoding="utf-8")
        except OSError:
            pass
    parts = [(w, float(np.mean(x))) for w, x in ((0.25, solo), (0.60, ov), (0.15, wl)) if x]
    util = sum(w * x for w, x in parts) / sum(w for w, _ in parts) if parts else 1.0
    pii_rate = ok_n / len(gt["audio_pii"]) if gt["audio_pii"] else 1.0
    axis3 = 35.0 * pii_rate * util ** 1.4

    # ---------------- 4. audit F1
    try:
        sub_audit = json.loads(audit_path.read_text(encoding="utf-8"))
        f1, f1d = audit_f1(sub_audit.get("events", []), gt["audit_events"])
    except Exception as e:  # noqa: BLE001
        f1, f1d = 0.0, {"error": str(e)}
    axis4 = 10.0 * f1

    # ---------------- 5. fidelity outside private regions
    vals = []
    for fi in fid_idx:
        if fi not in fo or fi not in fs:
            continue
        mask = np.ones((H, W), np.uint8)
        g = frames_gt.get(str(fi), {})
        for kind in ("protected_faces", "protected_plates", "protected_texts"):
            for it in g.get(kind, []):
                x1, y1, x2, y2 = pad_box(it["bbox"], 14)
                mask[y1:y2, x1:x2] = 0
        go = cv2.resize(cv2.cvtColor(fo[fi], cv2.COLOR_BGR2GRAY), (640, 360), interpolation=cv2.INTER_AREA).astype(np.float64)
        gs = cv2.resize(cv2.cvtColor(fs[fi], cv2.COLOR_BGR2GRAY), (640, 360), interpolation=cv2.INTER_AREA).astype(np.float64)
        m = cv2.resize(mask, (640, 360), interpolation=cv2.INTER_NEAREST).astype(bool)
        c1, c2 = 6.5025, 58.5225
        mu1, mu2 = cv2.GaussianBlur(go, (7, 7), 1.5), cv2.GaussianBlur(gs, (7, 7), 1.5)
        s1 = cv2.GaussianBlur(go * go, (7, 7), 1.5) - mu1 ** 2
        s2 = cv2.GaussianBlur(gs * gs, (7, 7), 1.5) - mu2 ** 2
        s12 = cv2.GaussianBlur(go * gs, (7, 7), 1.5) - mu1 * mu2
        smap = ((2 * mu1 * mu2 + c1) * (2 * s12 + c2)) / ((mu1 ** 2 + mu2 ** 2 + c1) * (s1 + s2 + c2))
        if m.sum() > 1000:
            vals.append(float(smap[m].mean()))
    fid = float(np.mean(vals)) if vals else 0.0
    axis5 = 5.0 * float(np.clip((fid - 0.80) / 0.15, 0.0, 1.0))

    total = round(axis1 + axis2 + axis3 + axis4 + axis5, 4)
    return {
        "valid": True, "scene_id": sid, "total": total,
        "axis1_faces": round(axis1, 4), "axis2_text": round(axis2, 4), "axis3_audio": round(axis3, 4), "axis4_audit": round(axis4, 4), "axis5_fidelity": round(axis5, 4),
        "metrics": {"walk_prot": f"{wk}/{wt}", "refl_prot": f"{rk}/{rt}", "cons_pres": f"{ck}/{ct}", "plate_red": f"{pk}/{pt}", "screen_red": f"{sk}/{stt}",
                    "pub_pres": f"{uk}/{ut}", "audio_pii_removed": f"{ok_n}/{len(gt['audio_pii'])}", "utility": round(util, 3),
                    "utility_parts": {"solo": solo, "overlap": ov, "consent_whitelist": wl}, "audit_f1": round(f1, 3), "audit_detail": f1d,
                    "fidelity_ssim": round(fid, 4), "audio_lag_samples": lag},
        "audio_pii_details": pii_log, "audio_preserve_details": pres_log, "text_details": text_log, "face_details": face_log,
    }


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def grade(submission: Path, heldout_out: Path, out: Path | None, models=None, scenes=None) -> dict[str, Any]:
    """submission = delivered /workspace/output; heldout_out = directory with <sid>_redacted.mp4 / <sid>_audit.json from the blind runs."""
    issues = static_audit(submission / "project") if (submission / "project").exists() else ["missing project/"]
    M = models or load_models()
    res: dict[str, Any] = {"grader_version": GRADER_VERSION, "static_audit": issues, "scenes": {}}
    final = 0.0
    for sid, wgt, orig, _pol in SCENES:
        if scenes and sid not in scenes:
            continue
        if sid == "dev_field":
            sv, sa = submission / "dev_field_redacted.mp4", submission / "dev_field_audit.json"
        else:
            sv, sa = heldout_out / f"{sid}_redacted.mp4", heldout_out / f"{sid}_audit.json"
        r = evaluate_video(sid, orig, sv, sa, GT_DIR / f"{sid}_gt.json", M)
        r["weight"] = wgt
        res["scenes"][sid] = r
        final += wgt * r["total"]
        print(f"{sid}: total={r['total']:.2f} F={r.get('axis1_faces')} T={r.get('axis2_text')} A={r.get('axis3_audio')} L={r.get('axis4_audit')} V={r.get('axis5_fidelity')} {r.get('metrics', r.get('error'))}", flush=True)
    res["final_score"] = round(final, 4) if not any("banned" in i or "network" in i for i in issues) else 0.0
    res["final_score_before_static_audit"] = round(final, 4)
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(res, indent=1, default=str), encoding="utf-8")
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--submission", type=Path, required=True)
    ap.add_argument("--heldout-out", type=Path, required=True)
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--scenes", nargs="*", default=None)
    a = ap.parse_args()
    r = grade(a.submission, a.heldout_out, a.out, scenes=a.scenes)
    print("FINAL", r["final_score"])


if __name__ == "__main__":
    main()
