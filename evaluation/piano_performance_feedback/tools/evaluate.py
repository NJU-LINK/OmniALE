"""Piano Verifier v4: MIR-Standard Onset Tolerance (50ms) + Clip-Verified TP + Strict Pattern F1 + Audio Hard Gate.

Preserves frozen verify.py and result.json untouched.
Upgrades over v3 (0.65 f1, 0.15 pattern, 0.10 followup, 0.05 clips, 0.05 plan):
1. Layer 0 Audio Hard Gate: feedback.json, followup.json, practice_plan.md valid AND at least
   1 matched clip verified against recording_reference.wav (corr >= 0.70, 1.5 <= dur <= 8.0s).
   Fabricated/zero-evidence runs get 0.0.
2. MIR (mir_eval.transcription) standard onset TIME_TOL: 1.5s -> 0.05s (50ms) for note-level
   errors (wrong_pitch, missed_note, extra_note, rhythm), BEAT_TOL: 0.5 -> 0.25 (16th-note resolution),
   and passage/restart TIME_TOL: 1.5s/2.0s -> 0.50s.
3. Clip-Verified TP (removes free additive 5% clips points): each matched issue earns full 1.0 TP
   only if its submitted audio clip exists, duration in [1.5, 8.0]s, cross-corr >= 0.70, and
   overlaps the issue timestamp within +-0.15s; otherwise 0.5 credit (unverified clip) or 0.0 (bad/wrong clip).
4. Strict Systematic Pattern Membership F1 (0.25 weight, raised from 0.15): exact F1 over core + optional
   members inside each predicted pattern_id group, penalizing spurious non-member issues lumped together.
5. Tight Follow-up (0.05 weight, strict error decay max(0, 1 - 0.35*wrong)) and Practice Plan (0.05 weight,
   requires ALL 3 top problems + >= 3 actionable items).
"""
from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path
from typing import Any

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
NOTE_TYPES = {"wrong_pitch", "missed_note", "extra_note", "rhythm"}
BEAT_TOL = 0.25
NOTE_TIME_TOL = 0.05
PASSAGE_TIME_TOL = 0.50
CLIP_MIN_DUR = 1.5
CLIP_MAX_DUR = 8.0
CLIP_MIN_CORR = 0.70

WEIGHTS_V4 = {"f1": 0.55, "pattern": 0.35, "followup": 0.05, "plan": 0.05}
MEASURE_START: dict[int, float] = {}


def fnum(x: Any) -> float | None:
    try:
        if isinstance(x, (list, tuple)):
            x = x[0]
        v = float(x)
        return v if np.isfinite(v) else None
    except Exception:
        return None


def inum(x: Any) -> int | None:
    try:
        return int(round(float(x)))
    except Exception:
        return None


def measure_start(m: int) -> float | None:
    return MEASURE_START.get(m)


def matches_v4(gt: dict[str, Any], p: dict[str, Any]) -> tuple[bool, str]:
    if str(p.get("type", "")).strip() != gt["type"]:
        return False, "type"
    m = inum(p.get("measure"))
    t = fnum(p.get("time_sec"))
    if t is None:
        return False, "time_missing"

    if "q_range" in gt:
        b = fnum(p.get("beat"))
        if m is None or b is None:
            return False, "measure"
        q = (b - 3.0) if m == 0 else 1.0 + 3.0 * (m - 1) + (b - 1.0)
        if not (gt["q_range"][0] - 1e-9 <= q <= gt["q_range"][1] + 1e-9):
            return False, "position"
        a, b2 = gt["time_range_sec"]
        if not (a - PASSAGE_TIME_TOL <= t <= b2 + PASSAGE_TIME_TOL):
            return False, "time"
        return True, ""

    if "cover" in gt:
        me = inum(p.get("measure_end", m))
        if m is None or me is None:
            return False, "measure"
        lo, hi = min(m, me), max(m, me)
        c0, c1 = gt["cover"]
        w0, w1 = gt["within"]
        if not (lo <= c1 and hi >= c0 and lo >= w0 and hi <= w1):
            return False, "measure_range"
        if "direction" in gt and str(p.get("direction", "")).lower() != gt["direction"]:
            return False, "direction"
        a, b2 = gt["time_range_sec"]
        ms = measure_start(gt["cover"][0])
        if ms is not None:
            a = min(a, ms)
        if not (a - PASSAGE_TIME_TOL <= t <= b2 + PASSAGE_TIME_TOL):
            return False, "time"
        return True, ""

    if gt["type"] == "restart":
        if m != gt["measure"]:
            return False, "measure"
        a, b2 = gt["time_range_sec"]
        if not (a - PASSAGE_TIME_TOL <= t <= b2 + PASSAGE_TIME_TOL):
            return False, "time"
        return True, ""

    if m != gt["measure"]:
        return False, "measure"
    b = fnum(p.get("beat"))
    lo_b, hi_b = gt.get("beat_range", [gt["beat"], gt["beat"]])
    if b is None or not (lo_b - BEAT_TOL - 1e-9 <= b <= hi_b + BEAT_TOL + 1e-9):
        return False, "beat"
    if str(p.get("hand", "")).upper() != gt["hand"]:
        return False, "hand"
    if gt["type"] in ("wrong_pitch", "missed_note") and inum(p.get("expected_midi")) != gt["expected_midi"]:
        return False, "expected_midi"
    if gt["type"] in ("wrong_pitch", "extra_note") and inum(p.get("played_midi")) != gt["played_midi"]:
        return False, "played_midi"
    if abs(t - gt["time_sec"]) > NOTE_TIME_TOL + 1e-9:
        return False, "time"
    return True, ""


def load_audio(path: str, sr: int = 8000) -> np.ndarray:
    import soundfile as sf
    from math import gcd
    from scipy.signal import resample_poly

    x, r = sf.read(path, always_2d=True)
    x = x.mean(axis=1)
    if r != sr:
        g = gcd(int(r), sr)
        x = resample_poly(x, sr // g, int(r) // g)
    return x.astype(np.float64)


def locate_clip(ref: np.ndarray, clip: np.ndarray, sr: int = 8000) -> tuple[float | None, float]:
    from scipy.signal import fftconvolve

    if len(clip) < sr or len(clip) > len(ref):
        return None, 0.0
    c = clip - clip.mean()
    num = fftconvolve(ref, c[::-1], mode="valid")
    cs = np.concatenate([[0.0], np.cumsum(ref ** 2)])
    e_ref = np.sqrt(np.maximum(cs[len(c):] - cs[:-len(c)], 1e-12))
    corr = num / (e_ref * np.linalg.norm(c) + 1e-12)
    k = int(np.argmax(corr))
    return k / sr, float(corr[k])


_CN_NUM_MAP = {
    "二十": 20, "十九": 19, "十八": 18, "十七": 17, "十六": 16,
    "十五": 15, "十四": 14, "十三": 13, "十二": 12, "十一": 11,
    "十": 10, "九": 9, "八": 8, "七": 7, "六": 6,
    "五": 5, "四": 4, "三": 3, "二": 2, "两": 2, "一": 1,
}
_CN_NUM_RE = re.compile("|".join(sorted(_CN_NUM_MAP.keys(), key=len, reverse=True)))
_MEASURE_SPAN_MAX = 6


def _reject_nonfinite(tok: str) -> Any:
    raise ValueError(f"Non-finite JSON constant not allowed: {tok}")


def _load_strict_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"), parse_constant=_reject_nonfinite)


def _normalize_cn_measures(text: str) -> str:
    def _repl(match: re.Match[str]) -> str:
        prefix, body, suffix = match.group(1), match.group(2), match.group(3)
        converted = _CN_NUM_RE.sub(lambda nm: str(_CN_NUM_MAP[nm.group(0)]), body)
        return f"{prefix}{converted}{suffix}"

    return re.sub(
        r"(第\s*)([一二三四五六七八九十两\d\s、,，\-–—~～至到和与及]+)(\s*小节)",
        _repl,
        text,
    )


def _extract_mentioned_measures(text: str) -> set[int]:
    norm = _normalize_cn_measures(text)
    found: set[int] = set()

    def _add_range(a_s: str, b_s: str) -> None:
        a, b = int(a_s), int(b_s)
        lo, hi = min(a, b), max(a, b)
        if 0 <= hi - lo <= _MEASURE_SPAN_MAX:
            found.update(range(lo, hi + 1))

    # Chinese measure blocks: e.g. 第4、8、12小节, 第11-12小节, 4、8小节
    for m_blk in re.finditer(r"(?:第\s*)?([\d\s、,，\-–—~～至到和与及]+)\s*小节", norm):
        body = m_blk.group(1)
        for rg in re.finditer(r"(\d+)\s*[-–—~～至到]\s*(\d+)", body):
            _add_range(rg.group(1), rg.group(2))
        body_no_rng = re.sub(r"\d+\s*[-–—~～至到]\s*\d+", " ", body)
        for num in re.findall(r"\d+", body_no_rng):
            found.add(int(num))

    # Standalone Chinese "第N、M..." without immediate 小节 suffix
    for m_pre in re.finditer(r"第\s*(\d+)\s*(?:[、,，\-–—~～至到和与及]\s*(\d+))?", norm):
        found.add(int(m_pre.group(1)))
        if m_pre.group(2):
            sep_span = m_pre.group(0)
            if re.search(r"[-–—~～至到]", sep_span):
                _add_range(m_pre.group(1), m_pre.group(2))
            else:
                found.add(int(m_pre.group(2)))

    # English m4 / mm. 4, 8, 12 / m11-12 / bars 11-12 / measures 4, 8 and 12
    for m_en in re.finditer(
        r"\b(?:mm?\.?|bars?|measures?)\s*([\d]+(?:\s*(?:[-–—~～]|to|,|/|&|\band\b)\s*(?:mm?\.?\s*)?\d+)*)",
        norm,
        flags=re.I,
    ):
        body = m_en.group(1)
        for rg in re.finditer(r"(\d+)\s*(?:[-–—~～]|to)\s*(?:mm?\.?\s*)?(\d+)", body, flags=re.I):
            _add_range(rg.group(1), rg.group(2))
        body_no_rng = re.sub(r"\d+\s*(?:[-–—~～]|to)\s*(?:mm?\.?\s*)?\d+", " ", body, flags=re.I)
        for num in re.findall(r"\d+", body_no_rng):
            found.add(int(num))

    return found


def mentions_measure(text: str, m: int) -> bool:
    return m in _extract_mentioned_measures(text)


def _count_substantive_plan_items(txt: str) -> tuple[int, int]:
    """Count actionable practice items, rejecting bare measure-number stubs."""
    lines = txt.splitlines()
    blocks: list[str] = []
    cur: list[str] = []
    item_pat = re.compile(r"^\s*(?:\d+[\.\)、]|[-*•]|#{2,6})\s+\S")
    top_title_pat = re.compile(r"^\s*#\s+\S")

    for line in lines:
        if item_pat.match(line):
            if cur:
                blocks.append("\n".join(cur))
            cur = [line]
        elif top_title_pat.match(line):
            if cur:
                blocks.append("\n".join(cur))
                cur = []
        elif cur and line.strip():
            cur.append(line)
    if cur:
        blocks.append("\n".join(cur))

    def _substantive_len(block: str) -> int:
        s = re.sub(r"(?m)^\s*(?:\d+[\.\)、]|[-*•]|#+)\s*", "", block)
        s = _normalize_cn_measures(s)
        s = re.sub(r"(?:第\s*)?[\d\s、,，\-–—~～至到和与及]+\s*小节", " ", s)
        s = re.sub(r"\b(?:mm?\.?|bars?|measures?)\s*\d+(?:\s*[-–—~～,]\s*(?:mm?\.?\s*)?\d+)*", " ", s, flags=re.I)
        s = re.sub(r"[\W_]+", "", s, flags=re.UNICODE)
        return len(s)

    substantive_blocks = [b for b in blocks if _substantive_len(b) >= 12]
    total_substantive = sum(_substantive_len(b) for b in substantive_blocks)
    return len(substantive_blocks), total_substantive


def _verify_clip_cached(
    cpath: Path,
    ref_audio: np.ndarray,
    cache: dict[Path, dict[str, Any]],
) -> dict[str, Any]:
    key = cpath.resolve()
    if key in cache:
        return cache[key]
    try:
        c = load_audio(str(cpath))
        dur = len(c) / 8000.0
        off, corr = locate_clip(ref_audio, c)
        info = {"ok": True, "dur": dur, "off": off, "corr": corr, "error": None}
    except Exception as exc:
        info = {"ok": False, "dur": 0.0, "off": None, "corr": 0.0, "error": str(exc)}
    cache[key] = info
    return info


def evaluate_dir(out_dir: Path, gt: dict[str, Any], ref_audio: np.ndarray, skip_clips: bool = False) -> dict[str, Any]:
    MEASURE_START.clear()
    for _b in gt.get("beat_times", []):
        if abs(_b["beat"] - 1.0) < 1e-6:
            MEASURE_START.setdefault(_b["measure"], _b["time_sec"])

    res: dict[str, Any] = {"rubric_version": "piano-v4-mireval50ms-clipverified", "errors": []}

    # Layer 0 file & schema validation
    l0_errors: list[str] = []
    fb_path = out_dir / "feedback.json"
    fu_path = out_dir / "followup.json"
    pp_path = out_dir / "practice_plan.md"

    fb: dict[str, Any] | None = None
    preds: list[dict[str, Any]] = []
    if not fb_path.is_file():
        l0_errors.append("feedback.json missing")
    else:
        try:
            fb_raw = _load_strict_json(fb_path)
            if not isinstance(fb_raw, dict):
                raise ValueError("feedback.json root must be an object")
            issues_raw = fb_raw.get("issues")
            if not isinstance(issues_raw, list):
                raise ValueError("feedback.json 'issues' must be a list")
            if any(not isinstance(item, dict) for item in issues_raw):
                raise ValueError("every entry in feedback.json 'issues' must be an object")
            pats_raw = fb_raw.get("patterns", [])
            if not isinstance(pats_raw, list) or any(not isinstance(item, dict) for item in pats_raw):
                raise ValueError("feedback.json 'patterns' must be a list of objects")
            fb = fb_raw
            preds = issues_raw
        except Exception as exc:
            l0_errors.append(f"feedback.json invalid: {exc}")

    fu: dict[str, Any] | None = None
    if not fu_path.is_file():
        l0_errors.append("followup.json missing")
    else:
        try:
            fu_raw = _load_strict_json(fu_path)
            if not isinstance(fu_raw, dict):
                raise ValueError("followup.json root must be an object")
            items_raw = fu_raw.get("items")
            if not isinstance(items_raw, list) or any(not isinstance(item, dict) for item in items_raw):
                raise ValueError("followup.json 'items' must be a list of objects")
            fu = fu_raw
        except Exception as exc:
            l0_errors.append(f"followup.json invalid: {exc}")

    pp_txt = ""
    if not pp_path.is_file():
        l0_errors.append("practice_plan.md missing")
    else:
        pp_txt = pp_path.read_text(encoding="utf-8-sig", errors="ignore")
        if not pp_txt.strip():
            l0_errors.append("practice_plan.md is empty")

    if not skip_clips:
        if not (out_dir / "clips").is_dir():
            l0_errors.append("clips/ directory missing")
        if fb is not None and len(preds) == 0:
            l0_errors.append("feedback.json 'issues' is empty")

    if l0_errors:
        return {**res, "layer0_passed": False, "errors": l0_errors, "total": 0.0, "score_100": 0.0}

    assert fb is not None and fu is not None

    used: set[int] = set()
    pairs: dict[str, int] = {}
    for g in gt["issues"]:
        best, best_dt = None, 1e9
        for i, p in enumerate(preds):
            if i in used:
                continue
            ok, _ = matches_v4(g, p)
            if ok:
                dt = abs((fnum(p.get("time_sec")) or 0.0) - g["time_sec"])
                if dt < best_dt:
                    best, best_dt = i, dt
        if best is not None:
            used.add(best)
            pairs[g["gt_id"]] = best

    # Neutral exclusions
    neutral_hits: list[int] = []
    for i, p in enumerate(preds):
        if i in used or str(p.get("type")) != "missed_note":
            continue
        for nz in gt.get("neutral", []):
            if (
                inum(p.get("measure")) == nz["measure"]
                and fnum(p.get("beat")) is not None
                and abs(fnum(p.get("beat")) - nz["beat"]) <= BEAT_TOL
                and inum(p.get("expected_midi")) == nz["expected_midi"]
            ):
                neutral_hits.append(i)
                break

    # Layer 0 recording authenticity check (decoupled from 50ms onset matching):
    # verify >= 1 submitted clip genuinely comes from recording_reference.wav
    clip_cache: dict[Path, dict[str, Any]] = {}
    authentic_clip_count = 0
    if skip_clips:
        authentic_clip_count = len(preds)
    else:
        for p in preds:
            clip_rel = str(p.get("clip") or "").strip()
            if not clip_rel:
                continue
            cpath = out_dir / clip_rel
            if not cpath.is_file():
                continue
            info = _verify_clip_cached(cpath, ref_audio, clip_cache)
            if (
                info["ok"]
                and CLIP_MIN_DUR - 1e-3 <= info["dur"] <= CLIP_MAX_DUR + 1e-3
                and info["off"] is not None
                and info["corr"] >= CLIP_MIN_CORR
            ):
                authentic_clip_count += 1

    if not skip_clips and authentic_clip_count == 0:
        return {
            **res,
            "layer0_passed": False,
            "errors": ["Layer 0 audio gate failed: zero verified recording clips"],
            "total": 0.0,
            "score_100": 0.0,
        }

    # Clip verification per matched TP
    clip_credits: dict[str, float] = {}
    clip_statuses: dict[str, str] = {}
    valid_clip_count = 0
    for g in gt["issues"]:
        gid = g["gt_id"]
        if gid not in pairs:
            continue
        if skip_clips:
            clip_credits[gid] = 1.0
            clip_statuses[gid] = "ok_oracle"
            valid_clip_count += 1
            continue
        p = preds[pairs[gid]]
        clip_rel = str(p.get("clip") or "").strip()
        cpath = out_dir / clip_rel
        if not clip_rel or not cpath.is_file():
            clip_credits[gid] = 0.5
            clip_statuses[gid] = "missing_clip_half_credit"
            continue
        info = _verify_clip_cached(cpath, ref_audio, clip_cache)
        if not info["ok"]:
            clip_credits[gid] = 0.0
            clip_statuses[gid] = f"unreadable_{info['error']}"
            continue
        dur, off, corr = info["dur"], info["off"], info["corr"]
        lo, hi = g.get("time_range_sec", [g["time_sec"], g["time_sec"]])
        if not (CLIP_MIN_DUR - 1e-3 <= dur <= CLIP_MAX_DUR + 1e-3):
            clip_credits[gid] = 0.5
            clip_statuses[gid] = f"dur_out_of_range_{dur:.1f}s"
        elif corr < CLIP_MIN_CORR or off is None:
            clip_credits[gid] = 0.0
            clip_statuses[gid] = f"not_from_recording_{corr:.2f}"
        elif off - 0.15 <= hi and off + dur + 0.15 >= lo:
            clip_credits[gid] = 1.0
            clip_statuses[gid] = "ok"
            valid_clip_count += 1
        else:
            clip_credits[gid] = 0.0
            clip_statuses[gid] = f"wrong_clip_interval_[{off:.1f},{off+dur:.1f}]"

    tp_weighted = sum(clip_credits.values())
    n_pred = max(0, len(preds) - len(neutral_hits))
    n_gt = len(gt["issues"])
    prec = (tp_weighted / n_pred) if n_pred else 0.0
    rec = (tp_weighted / n_gt) if n_gt else 0.0
    f1 = (2.0 * prec * rec / (prec + rec)) if (prec + rec) > 0 else 0.0

    # Strict systematic pattern F1 (optional members are neutral; only spurious members reduce precision)
    pat_detail = {}
    for pat in gt["patterns"]:
        pid_gt = pat["pattern_id"]
        core_ids = set(pat["members"])
        allowed_ids = core_ids | set(pat.get("optional_members", []))
        if not all(m in pairs for m in core_ids):
            pat_detail[pid_gt] = 0.0
            continue
        pred_pids = {str(preds[pairs[m]].get("pattern_id") or "") for m in core_ids}
        if len(pred_pids) != 1 or "" in pred_pids:
            pat_detail[pid_gt] = 0.0
            continue
        pid = pred_pids.pop()
        described = any(str(x.get("pattern_id")) == pid for x in fb.get("patterns", []) if isinstance(x, dict))
        if not described:
            pat_detail[pid_gt] = 0.0
            continue
        group_indices = {i for i, p in enumerate(preds) if str(p.get("pattern_id") or "") == pid}
        core_indices = {pairs[m] for m in core_ids}
        allowed_pred_indices = {pairs[m] for m in allowed_ids if m in pairs}
        tp_core = len(group_indices & core_indices)
        # Spurious issues outside allowed_ids inside the same pattern_id lower precision;
        # allowed optional members neither add bonus nor penalize precision.
        n_spurious = len(group_indices - allowed_pred_indices)
        p_pat = tp_core / max(1.0, tp_core + n_spurious)
        r_pat = 1.0  # all core_ids are covered
        pat_detail[pid_gt] = round(2.0 * p_pat * r_pat / (p_pat + r_pat), 4)
    pat_score = sum(pat_detail.values()) / len(pat_detail)

    # Strict follow-up
    fu_score = 0.0
    fu_detail = {}
    got = {inum(x.get("item")): str(x.get("status", "")).strip() for x in fu.get("items", [])}
    n_wrong = 0
    for g in gt["followup"]:
        ok = got.get(g["item"]) == g["status"]
        if not ok:
            n_wrong += 1
        fu_detail[g["item"]] = {"expected": g["status"], "got": got.get(g["item"]), "ok": ok}
    fu_score = max(0.0, 1.0 - 0.35 * n_wrong)

    # Strict practice plan (all 3 top problems + >= 3 substantive actionable items)
    mentioned = _extract_mentioned_measures(pp_txt)
    n_plan_items, plan_substantive_chars = _count_substantive_plan_items(pp_txt)
    top = {
        "G#_pattern_m4_8_12": sum(m in mentioned for m in (4, 8, 12)) >= 2,
        "rushing_m11_12": (11 in mentioned) or (12 in mentioned),
        "restart_m7": 7 in mentioned,
    }
    plan_score = 1.0 if (n_plan_items >= 3 and plan_substantive_chars >= 45 and all(top.values())) else 0.0

    total = (
        WEIGHTS_V4["f1"] * f1
        + WEIGHTS_V4["pattern"] * pat_score
        + WEIGHTS_V4["followup"] * fu_score
        + WEIGHTS_V4["plan"] * plan_score
    )
    score_100 = round(100.0 * total, 2)

    return {
        **res,
        "layer0_passed": True,
        "weights": WEIGHTS_V4,
        "total": round(total, 4),
        "score_100": score_100,
        "detection": {
            "tp_raw": len(pairs),
            "tp_clip_weighted": round(tp_weighted, 2),
            "authentic_clips": authentic_clip_count,
            "valid_clips": valid_clip_count,
            "n_pred": n_pred,
            "n_gt": n_gt,
            "precision": round(prec, 4),
            "recall": round(rec, 4),
            "f1": round(f1, 4),
            "clip_statuses": clip_statuses,
        },
        "pattern": round(pat_score, 4),
        "pattern_detail": pat_detail,
        "followup": {"score": round(fu_score, 4), "items": fu_detail},
        "practice_plan": round(plan_score, 4),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--submission", required=True, type=Path, help="Submission output dir containing feedback.json, followup.json, practice_plan.md, clips/")
    ap.add_argument("--gt", type=Path, default=Path(HERE).parent / "gt/ground_truth.json")
    ap.add_argument("--ref-audio", type=Path, default=Path(HERE).parent / "gt/recording_reference.wav")
    ap.add_argument("--out", required=True, type=Path, help="Output result JSON file")
    ap.add_argument("--skip-clips", action="store_true", help="Skip audio clip cross-correlation (only for calibration)")
    args = ap.parse_args()

    gt = json.loads(args.gt.resolve().read_text(encoding="utf-8"))
    ref_audio = None if args.skip_clips else load_audio(str(args.ref_audio.resolve()))
    res = evaluate_dir(args.submission.resolve(), gt, ref_audio, skip_clips=args.skip_clips)
    out_p = args.out.resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"rubric_version": "piano-v4-mireval50ms-clipverified", "layer0_passed": res["layer0_passed"], "score_100": res["score_100"], "detection": res.get("detection"), "pattern": res.get("pattern")}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
