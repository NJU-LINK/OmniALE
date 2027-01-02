"""Shared deterministic media checks, AgentDirector-style metrics, and Gemini Helium client for Commentary v3."""
import base64
import hashlib
import json
import math
import os
import re
import statistics
import subprocess
import sys
import tempfile
import time
import wave
from difflib import SequenceMatcher
from pathlib import Path

import numpy as np

COMMON_DIR = Path(__file__).resolve().parents[2] / "common"
if str(COMMON_DIR) not in sys.path:
    sys.path.insert(0, str(COMMON_DIR))
import gemini_judge_client as gjc  # noqa: E402

ROOT = Path(__file__).resolve().parent
QWEN_MODEL = "gemini-helium"
JUDGE_MODEL = "gemini-helium"
JUDGE_EFFORT = "HIGH"

def save_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()

def extract_json(text: str):
    return gjc.extract_json(text)

def linear_band_score(x: float | None, lo: float, hi: float) -> float:
    if x is None or not math.isfinite(x) or hi <= lo:
        return 0.0
    if lo <= x <= hi:
        return 1.0
    bw = hi - lo
    dist = (lo - x) if x < lo else (x - hi)
    return round(max(0.0, 1.0 - (2.0 * dist / bw)), 4)

def make_av_clip_omni(
    src: Path,
    dst: Path,
    start_s: float,
    end_s: float,
    fps: float = 2.0,
    width: int = 480,
    mute: bool = False,
    crop_bottom_ratio: float = 0.0,
) -> Path:
    """Render compact MP4 clip. When mute=True, injects digital-silence AAC track for multimodal transport."""
    dst = Path(dst)
    if dst.exists() and dst.stat().st_size > 1024:
        return dst
    dst.parent.mkdir(parents=True, exist_ok=True)
    dur = max(0.6, end_s - start_s)
    vf_parts = []
    if crop_bottom_ratio > 0:
        keep = round(1.0 - crop_bottom_ratio, 4)
        vf_parts.append(f"crop=iw:trunc(ih*{keep}/2)*2:0:0")
    vf_parts.append(f"scale={width}:-2")
    vf_parts.append(f"fps={fps}")

    if mute:
        cmd = [
            "ffmpeg", "-nostdin", "-y", "-v", "error",
            "-ss", f"{start_s:.3f}", "-t", f"{dur:.3f}", "-i", str(src),
            "-f", "lavfi", "-t", f"{dur:.3f}", "-i", "anullsrc=r=24000:cl=mono",
            "-map", "0:v:0", "-map", "1:a:0", "-shortest",
            "-vf", ",".join(vf_parts),
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "29",
            "-c:a", "aac", "-b:a", "16k",
            "-movflags", "+faststart", str(dst),
        ]
    else:
        cmd = [
            "ffmpeg", "-nostdin", "-y", "-v", "error",
            "-ss", f"{start_s:.3f}", "-t", f"{dur:.3f}", "-i", str(src),
            "-vf", ",".join(vf_parts),
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "28",
            "-c:a", "aac", "-ac", "1", "-ar", "24000", "-b:a", "48k",
            "-movflags", "+faststart", str(dst),
        ]
    subprocess.run(cmd, check=True)
    return dst


def _unwrap_dict(obj):
    if isinstance(obj, list) and len(obj) == 1 and isinstance(obj[0], dict):
        return obj[0]
    return obj if isinstance(obj, dict) else {}




def call_qwen_omni(prompt: str, out_dir: Path, video_path: Path | None = None, expect_json: bool = True, max_retries: int = 5):
    if video_path is not None:
        return gjc.call_media(prompt, Path(video_path), Path(out_dir), expect_json=expect_json, thinking_level="HIGH")
    return gjc.call_text(prompt, Path(out_dir), expect_json=expect_json, thinking_level="HIGH")

def call_judge_high(prompt: str, out_dir: Path, expect_json: bool = True, max_retries: int = 5):
    return gjc.call_text(prompt, Path(out_dir), expect_json=expect_json, thinking_level="HIGH")

# ---------------- Deterministic SRT, Loudness, Cut Density & Localization ----------------

def parse_srt(srt_path: Path) -> list[dict]:
    if not srt_path or not Path(srt_path).is_file():
        return []
    raw = Path(srt_path).read_text(encoding="utf-8-sig", errors="replace").replace("\r\n", "\n")
    blocks = re.split(r"\n\s*\n", raw.strip())
    cues = []
    ts_re = re.compile(r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)")
    for b in blocks:
        lines = [ln.strip() for ln in b.splitlines() if ln.strip()]
        if not lines:
            continue
        m = None
        ti = -1
        for i, ln in enumerate(lines[:2]):
            m = ts_re.search(ln)
            if m:
                ti = i
                break
        if not m:
            continue
        h1, m1, s1, ms1, h2, m2, s2, ms2 = [int(x) for x in m.groups()]
        t0 = h1 * 3600 + m1 * 60 + s1 + ms1 / 1000.0
        t1 = h2 * 3600 + m2 * 60 + s2 + ms2 / 1000.0
        text_lines = lines[ti + 1 :]
        text = "\n".join(text_lines).strip()
        if text:
            cues.append({"start_s": round(t0, 3), "end_s": round(t1, 3), "text": text, "lines": text_lines})
    return cues


def measure_integrated_lufs(video_path: Path) -> float | None:
    res = subprocess.run(
        ["ffmpeg", "-nostdin", "-i", str(video_path), "-vn", "-af", "ebur128", "-f", "null", "-"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if res.returncode != 0:
        return None
    m = re.search(r"Integrated loudness:\s+I:\s*(-?\d+(?:\.\d+)?)\s*LUFS", res.stderr)
    if m:
        return float(m.group(1))
    matches = re.findall(r"I:\s*(-?\d+(?:\.\d+)?)\s*LUFS", res.stderr)
    return float(matches[-1]) if matches else None


def count_han(text: str) -> int:
    return len(re.findall(r"[\u4e00-\u9fff]", text))


def clean_zh_text(text: str) -> str:
    return "".join(re.findall(r"[\u4e00-\u9fff0-9A-Za-z]", text)).lower()


def evaluate_media_compliance(video_path: Path, duration_s: float, srt_path: Path | None, source_map: dict | None) -> dict:
    lufs = measure_integrated_lufs(video_path)
    lufs_score = linear_band_score(lufs, -24.0, -14.0)

    cues = parse_srt(srt_path) if srt_path else []
    if cues:
        line_ok = 0
        total_lines = 0
        rates = []
        total_han = 0
        total_sub_dur = 0.0
        for c in cues:
            d = max(0.25, c["end_s"] - c["start_s"])
            han = count_han(c["text"])
            total_han += han
            total_sub_dur += d
            if han > 0:
                rates.append(han / d)
            for ln in c["lines"]:
                # Strip ASS tags if any
                plain = re.sub(r"\{[^}]*\}", "", ln).strip()
                if plain:
                    total_lines += 1
                    if len(plain) <= 22:
                        line_ok += 1
        line_ratio = line_ok / max(1, total_lines)
        mean_cps = total_han / max(1.0, total_sub_dur)
        rate_score = linear_band_score(mean_cps, 3.5, 10.0)
        subtitle_score = round(0.5 * line_ratio + 0.5 * rate_score, 4)
        speech_cpm = total_han / max(0.5, duration_s / 60.0)
        speech_rate_score = linear_band_score(speech_cpm, 180.0, 460.0)
    else:
        line_ratio, mean_cps, rate_score, subtitle_score = 0.0, 0.0, 0.0, 0.0
        speech_cpm, speech_rate_score = 0.0, 0.0

    # Cut density & anti-mechanical equal-duration check (AgentDirector Table 9 + H2)
    rows = (source_map or {}).get("rows", [])
    if rows and duration_s > 10:
        cuts_per_min = len(rows) / (duration_s / 60.0)
        cut_score = linear_band_score(cuts_per_min, 5.0, 40.0)
        durs = [round(max(0.1, float(r["output_end_s"]) - float(r["output_start_s"])), 2) for r in rows]
        # Check whether >= 65% of segments share nearly identical length (within +-0.25s of median)
        med = statistics.median(durs)
        near_med = sum(1 for x in durs if abs(x - med) <= 0.25) / len(durs)
        mechanical_penalty = 0.5 if (len(durs) >= 12 and near_med >= 0.65) else 1.0
        pacing_score = round(cut_score * mechanical_penalty, 4)
    else:
        cuts_per_min, cut_score, near_med, mechanical_penalty, pacing_score = 0.0, 0.0, 0.0, 1.0, 0.0

    return {
        "lufs": lufs,
        "lufs_score": lufs_score,
        "subtitle_cue_count": len(cues),
        "subtitle_line_le22_ratio": round(line_ratio, 4),
        "subtitle_mean_cps": round(mean_cps, 3),
        "subtitle_rate_score": rate_score,
        "subtitle_score": subtitle_score,
        "speech_cpm": round(speech_cpm, 2),
        "speech_rate_score": speech_rate_score,
        "cuts_per_min": round(cuts_per_min, 2),
        "cut_density_score": cut_score,
        "near_median_duration_ratio": round(near_med, 4),
        "mechanical_pacing_multiplier": mechanical_penalty,
        "pacing_score": pacing_score,
    }


def merge_intervals(intervals: list[tuple[float, float]]) -> list[tuple[float, float]]:
    clean = sorted((float(a), float(b)) for a, b in intervals if b > a)
    if not clean:
        return []
    out = [clean[0]]
    for a, b in clean[1:]:
        pa, pb = out[-1]
        if a <= pb:
            out[-1] = (pa, max(pb, b))
        else:
            out.append((a, b))
    return out


def intervals_duration(intervals: list[tuple[float, float]]) -> float:
    return sum(b - a for a, b in merge_intervals(intervals))


def intervals_intersection_duration(a_list: list[tuple[float, float]], b_list: list[tuple[float, float]]) -> float:
    am = merge_intervals(a_list)
    bm = merge_intervals(b_list)
    total = 0.0
    for a0, a1 in am:
        for b0, b1 in bm:
            ov = min(a1, b1) - max(a0, b0)
            if ov > 0:
                total += ov
    return total


def intervals_envelope_center(intervals: list[tuple[float, float]]) -> float | None:
    m = merge_intervals(intervals)
    if not m:
        return None
    return 0.5 * (m[0][0] + m[-1][1])


def score_interval_match(sel_intervals: list[tuple[float, float]], ref_intervals: list[tuple[float, float]], tol_s: float = 5.0) -> dict:
    """AgentDirector Eq. 13-16 per-event localization metric: 0.5*IoR + 0.3*IoU + 0.2*h5."""
    sel_m = merge_intervals(sel_intervals)
    ref_m = merge_intervals(ref_intervals)
    if not sel_m or not ref_m:
        return {"ior": 0.0, "iou": 0.0, "h5": 0.0, "center_diff_s": None, "score": 0.0, "overlap_s": 0.0}
    inter = intervals_intersection_duration(sel_m, ref_m)
    ref_dur = intervals_duration(ref_m)
    sel_dur = intervals_duration(sel_m)
    union = sel_dur + ref_dur - inter
    ior = inter / max(1e-6, ref_dur)
    iou = inter / max(1e-6, union)
    c_sel = intervals_envelope_center(sel_m)
    c_ref = intervals_envelope_center(ref_m)
    diff = abs(c_sel - c_ref) if (c_sel is not None and c_ref is not None) else 9999.0
    h5 = 1.0 if (inter > 0.15 and diff <= tol_s) else 0.0
    score = (0.5 * ior + 0.3 * iou + 0.2 * h5) if inter > 0.15 else 0.0
    return {
        "ior": round(ior, 4),
        "iou": round(iou, 4),
        "h5": h5,
        "center_diff_s": round(diff, 2),
        "overlap_s": round(inter, 3),
        "score": round(score, 4),
    }


def transcribe_window_english(video_path: Path, start_s: float, end_s: float, whisper_model=None) -> str:
    if whisper_model is None:
        from faster_whisper import WhisperModel
        whisper_model = WhisperModel("small.en", device="cpu", compute_type="int8", cpu_threads=4)
    dur = max(0.5, end_s - start_s)
    with tempfile.TemporaryDirectory() as td:
        wav = Path(td) / "clip.wav"
        subprocess.run(
            ["ffmpeg", "-nostdin", "-y", "-v", "error", "-ss", f"{start_s:.3f}", "-t", f"{dur:.3f}",
             "-i", str(video_path), "-vn", "-ac", "1", "-ar", "16000", "-f", "wav", str(wav)],
            check=True,
        )
        with wave.open(str(wav), "rb") as w:
            pcm = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
    segs, _ = whisper_model.transcribe(pcm, beam_size=2, vad_filter=True)
    return " ".join(s.text.strip() for s in segs).strip()


def english_word_recall(reference_quote: str, heard_text: str) -> float:
    stop = {"a", "an", "the", "to", "of", "in", "on", "is", "it", "i", "s", "t"}
    ref_words = [w for w in re.findall(r"[a-z0-9]+", reference_quote.lower()) if w not in stop]
    if not ref_words:
        return 0.0
    heard_set = set(re.findall(r"[a-z0-9]+", heard_text.lower()))
    # Allow minor ASR fuzzy match (ratio >= 0.78)
    hits = 0
    for rw in ref_words:
        if rw in heard_set or any(SequenceMatcher(None, rw, hw).ratio() >= 0.78 for hw in heard_set):
            hits += 1
    return round(hits / len(ref_words), 4)
