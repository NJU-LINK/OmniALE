#!/usr/bin/env python3
"""sdh-v4 evaluator: SDH subtitles scored with field-standard metrics.

v4 aggregation: total = 100 * F1_sound * Q, Q = 0.3*(1-WER)+ + 0.3*(1-DER)+ + 0.1*names + 0.3*readability.

Components (100 points)
  A. Sound events (55)   DCASE event-based F1, onset-only (sed_eval, Mesaros et al. 2016,
                         "Metrics for Polyphonic Sound Event Detection", Appl. Sci. 6(6):162),
                         onset collar 1.0 s around the reference onset window, maximum bipartite
                         matching. Label equality is replaced by a binary semantic-equivalence
                         judgement (Gemini Helium, cached). Unmatched predictions get a binary
                         audio-presence judgement: present -> neutral, absent -> false positive.
                         Matches to `optional` reference events are neutral. Anti-flood guard:
                         neutral predictions beyond max(10, 0.5*N_required) count as FP.
  B. Dialogue WER (20)   word error rate (Levenshtein S+D+I / N_ref, NIST sclite definition)
                         after Whisper-style English normalisation (Radford et al. 2022, App. C);
                         score = 20 * max(0, 1 - WER), pooled over both reels.
  C. Speaker DER (15)    diarization error rate (NIST RT md-eval definition: (miss + false alarm +
                         confusion) / reference speech time), 10 ms frames, 0.25 s no-score collar
                         around reference turn boundaries, overlap scored, optimal one-to-one
                         speaker mapping per reel (Hungarian); score = 15 * max(0, 1 - DER).
  D. Readability (10)    share of cues meeting the house rules derived from the Netflix Timed Text
                         Style Guide (English & Simplified Chinese) / BBC Subtitle Guidelines:
                         0.833-7 s duration, <=2 lines, <=42 display columns per line (CJK = 2),
                         <=20 display columns per second, >=2-frame (0.08 s) gap, no overlap,
                         inside reel, <=2 sound captions per cue.

Usage
  python -I evaluate_sdh_v3.py --sub-dir OUT --gt gt_sdh_v3.json --media-dir DIR --judge-cache DIR --out result.json
  (--offline: use only cached judgements; a cache miss is reported as `judge_missing` -> no score)
"""
from __future__ import annotations

import argparse
import json
import math
import random
import re
import subprocess
import sys
import tempfile
import concurrent.futures as cf
from pathlib import Path
from typing import Any

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'common'))
from sdh_judge import SDHJudge as Judge

REELS = ("reel1", "reel2")
COLLAR_S = 1.0
DER_COLLAR_S = 0.25
FRAME_S = 0.01
FPS = 25.0
MIN_DUR, MAX_DUR, MAX_LINES, MAX_COLS, MAX_CPS, MIN_GAP = 20 / 24, 7.0, 2, 42, 20.0, 2 / FPS - 1e-6
WEIGHTS = {"sound_events": 60.0, "dialogue_wer": 10.0, "speaker_der": 15.0, "speaker_names": 5.0, "readability": 10.0}  # v3 (reported only)
Q_WEIGHTS = {"dialogue": 0.3, "speaker_der": 0.3, "speaker_names": 0.1, "readability": 0.3}
JUDGE_VERSION = "sdh-v3-judge-2"
SEM_VERSION = "sdh-v3-sem-3"
PRES_VERSION = "sdh-v3-pres-1"

TIME_RE = re.compile(r"^\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})")
TAG_RE = re.compile(r"\[([^\[\]]*)\]")
SPEAKER_TAG_RE = re.compile(r"^\s*\[([^\[\]]{1,40}?)\s*[:：]\s*\]\s*")
SPEAKER_PLAIN_RE = re.compile(r"^\s*([A-Z][A-Za-z0-9 .'\-]{0,28}|[一-鿿][一-鿿0-9A-Za-z ·]{0,15})\s*[:：]\s+")


# ----------------------------------------------------------------------------- SRT parsing
def _t(h, m, s, ms):
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms.ljust(3, "0")) / 1000.0


def parse_srt(path: Path) -> tuple[list[dict], list[str]]:
    errs: list[str] = []
    if not path.is_file():
        return [], [f"missing:{path.name}"]
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return [], [f"not_utf8:{path.name}"]
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        return [], [f"empty:{path.name}"]
    cues = []
    for bi, block in enumerate(re.split(r"\n\s*\n", text), 1):
        lines = [ln for ln in block.split("\n") if ln.strip()]
        if len(lines) < 2:
            errs.append(f"{path.name}:block{bi}:too_short")
            continue
        ti = 0 if TIME_RE.match(lines[0]) else 1
        m = TIME_RE.match(lines[ti]) if ti < len(lines) else None
        if not m:
            errs.append(f"{path.name}:block{bi}:bad_time")
            continue
        body = [ln.strip() for ln in lines[ti + 1:]]
        if not body:
            errs.append(f"{path.name}:block{bi}:empty_text")
            continue
        start, end = _t(*m.groups()[:4]), _t(*m.groups()[4:])
        tags, speakers, spoken = [], [], []
        for ln in body:
            work = ln
            sm = SPEAKER_TAG_RE.match(work)
            if sm:
                speakers.append(sm.group(1).strip())
                work = work[sm.end():]
            for tm in TAG_RE.finditer(work):
                inner = tm.group(1).strip()
                if inner.endswith((":", "：")):
                    speakers.append(inner[:-1].strip())
                elif inner:
                    tags.append(inner)
            rest = TAG_RE.sub(" ", work)
            pm = SPEAKER_PLAIN_RE.match(rest)
            if pm:
                speakers.append(pm.group(1).strip())
                rest = rest[pm.end():]
            rest = re.sub(r"[♪♫]", " ", rest)
            rest = re.sub(r"\s+", " ", rest).strip()
            if rest:
                spoken.append(rest)
        cues.append({"index": len(cues) + 1, "start": start, "end": end, "lines": body,
                     "tags": tags, "speakers": speakers, "spoken": " ".join(spoken)})
    return cues, errs


# ----------------------------------------------------------------------------- readability (D)
def disp_cols(s: str) -> int:
    n = 0
    for ch in s:
        o = ord(ch)
        if (0x1100 <= o <= 0x115F or 0x2E80 <= o <= 0xA4CF or 0xAC00 <= o <= 0xD7A3 or
                0xF900 <= o <= 0xFAFF or 0xFE30 <= o <= 0xFE4F or 0xFF00 <= o <= 0xFF60 or 0xFFE0 <= o <= 0xFFE6
                or 0x3000 <= o <= 0x303F):
            n += 2
        else:
            n += 1
    return n


def readability(cues_by_reel: dict, errs: list[str], durations: dict) -> tuple[float, dict]:
    per = {}
    ok_total = n_total = 0
    for reel in REELS:
        cues = sorted(cues_by_reel.get(reel, []), key=lambda c: (c["start"], c["end"]))
        if any(e.startswith(("missing", "empty", "not_utf8")) and reel in e for e in errs) or not cues:
            per[reel] = {"cues": 0, "compliant": 0, "violations": {"unusable_file": 1}}
            n_total += 1  # an unusable file counts as one failing unit
            continue
        viol = {k: 0 for k in ("duration", "lines", "line_width", "reading_rate", "gap_overlap", "bounds", "tags_per_cue")}
        ok = 0
        for i, c in enumerate(cues):
            d = c["end"] - c["start"]
            bad = []
            if d < 0.833 - 1e-6 or d > MAX_DUR + 1e-6:  # instruction: "between 0.833 s ... and 7.0 s"
                bad.append("duration")
            if len(c["lines"]) > MAX_LINES:
                bad.append("lines")
            if any(disp_cols(ln) > MAX_COLS for ln in c["lines"]):
                bad.append("line_width")
            if d > 0 and sum(disp_cols(ln) for ln in c["lines"]) / d > MAX_CPS + 1e-6:
                bad.append("reading_rate")
            if i + 1 < len(cues) and cues[i + 1]["start"] - c["end"] < MIN_GAP:
                bad.append("gap_overlap")
            if c["start"] < 0 or c["end"] > durations[reel] + 1e-3 or d <= 0:
                bad.append("bounds")
            if len(c["tags"]) > 2:
                bad.append("tags_per_cue")
            for b in bad:
                viol[b] += 1
            ok += not bad
        per[reel] = {"cues": len(cues), "compliant": ok, "violations": viol}
        ok_total += ok
        n_total += len(cues)
    frac = ok_total / n_total if n_total else 0.0
    return frac, per


# ----------------------------------------------------------------------------- WER (B)
_ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()


def _num_words(n: int) -> str:
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + ("" if n % 10 == 0 else " " + _ONES[n % 10])
    if n < 1000:
        return _ONES[n // 100] + " hundred" + ("" if n % 100 == 0 else " " + _num_words(n % 100))
    if n < 1000000:
        return _num_words(n // 1000) + " thousand" + ("" if n % 1000 == 0 else " " + _num_words(n % 1000))
    return str(n)


_CONTRACTIONS = [
    (r"\bwon't\b", "will not"), (r"\bcan't\b", "can not"), (r"\bcannot\b", "can not"), (r"\bain't\b", "is not"),
    (r"\blet's\b", "let us"), (r"n't\b", " not"), (r"'re\b", " are"), (r"'ve\b", " have"), (r"'ll\b", " will"),
    (r"'d\b", " would"), (r"'m\b", " am"), (r"\b(it|that|what|there|here|he|she|who|where|how|this)'s\b", r"\1 is"),
    (r"\bgonna\b", "going to"), (r"\bwanna\b", "want to"), (r"\bgotta\b", "got to"), (r"'em\b", " them"),
    (r"\bok\b", "okay"), (r"\bmr\b", "mister"), (r"\bmrs\b", "missus"), (r"\bdr\b", "doctor"),
]
_FILLERS = {"uh", "um", "umm", "uhm", "hmm", "hm", "mm", "mhm", "mmm", "er", "erm", "ah", "eh"}


def normalize_en(text: str) -> list[str]:
    s = text.lower().replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    s = re.sub(r"\[[^\]]*\]|\([^)]*\)|<[^>]*>", " ", s)
    s = re.sub(r"[♪♫]", " ", s)
    # spelling variants that audio alone cannot settle (unseen proper names / codes) are unified on both sides
    s = re.sub(r"\b[o0]\s*-?\s*5\s*-?\s*8\b", " ofiveeight ", s)
    s = re.sub(r"\banti[\s-]*mem", "antimem", s)
    s = re.sub(r"\b[kc][ao]p[aeiy]c?k(?:y|i|ie|ey)?\b", "kopecky", s)
    for pat, rep in _CONTRACTIONS:
        s = re.sub(pat, rep, s)
    s = re.sub(r"(?<=\d),(?=\d{3})", "", s)
    s = re.sub(r"[-–—/]", " ", s)
    s = re.sub(r"(?<=[a-z])(?=\d)|(?<=\d)(?=[a-z])", " ", s)
    s = re.sub(r"\d+", lambda m: " " + _num_words(int(m.group())) + " ", s)
    s = re.sub(r"'s\b", " s", s)
    s = re.sub(r"[^a-z' ]+", " ", s)
    s = s.replace("'", "")
    return [w for w in s.split() if w and w not in _FILLERS]


def edit_ops(ref: list[str], hyp: list[str]) -> tuple[int, int, int]:
    n, m = len(ref), len(hyp)
    if n == 0:
        return 0, 0, m
    prev = list(range(m + 1))
    ops_prev = [(0, 0, j) for j in range(m + 1)]
    for i in range(1, n + 1):
        cur = [i] + [0] * m
        ops_cur = [(0, i, 0)] + [None] * m
        for j in range(1, m + 1):
            if ref[i - 1] == hyp[j - 1]:
                cur[j], ops_cur[j] = prev[j - 1], ops_prev[j - 1]
            else:
                cands = [(prev[j - 1] + 1, 0), (prev[j] + 1, 1), (cur[j - 1] + 1, 2)]
                v, k = min(cands)
                cur[j] = v
                if k == 0:
                    s, d, ins = ops_prev[j - 1]; ops_cur[j] = (s + 1, d, ins)
                elif k == 1:
                    s, d, ins = ops_prev[j]; ops_cur[j] = (s, d + 1, ins)
                else:
                    s, d, ins = ops_cur[j - 1]; ops_cur[j] = (s, d, ins + 1)
        prev, ops_prev = cur, ops_cur
    return ops_prev[m]


def dialogue_wer(cues_by_reel: dict, gt: dict) -> tuple[float, dict]:
    per = {}
    S = D = I = N = 0
    for reel in REELS:
        turns = sorted((u for u in gt["dialogue"] if u["reel"] == reel), key=lambda u: u["start"])
        excl = [(u["start"] - 0.3, u["end"] + 0.3) for u in turns if u.get("wer_exclude")]
        ref = [w for u in turns if not u.get("wer_exclude") for w in normalize_en(u["text"])]
        hyp = [w for c in sorted(cues_by_reel.get(reel, []), key=lambda c: c["start"])
               if not any(a <= (c["start"] + c["end"]) / 2 <= b for a, b in excl) for w in normalize_en(c["spoken"])]
        s, d, i = edit_ops(ref, hyp)
        per[reel] = {"ref_words": len(ref), "hyp_words": len(hyp), "sub": s, "del": d, "ins": i,
                     "wer": round((s + d + i) / max(1, len(ref)), 4)}
        S, D, I, N = S + s, D + d, I + i, N + len(ref)
    wer = (S + D + I) / max(1, N)
    return wer, {"per_reel": per, "pooled": {"sub": S, "del": D, "ins": I, "ref_words": N, "wer": round(wer, 4)}}


# ----------------------------------------------------------------------------- DER (C)
def _hungarian_max(mat: np.ndarray) -> list[tuple[int, int]]:
    try:
        from scipy.optimize import linear_sum_assignment
        r, c = linear_sum_assignment(-mat)
        return list(zip(r.tolist(), c.tolist()))
    except Exception:  # small exact fallback
        import itertools
        nr, nc = mat.shape
        best, bp = -1.0, []
        if nr <= nc:
            for perm in itertools.permutations(range(nc), nr):
                v = sum(mat[i, perm[i]] for i in range(nr))
                if v > best:
                    best, bp = v, [(i, perm[i]) for i in range(nr)]
        else:
            for perm in itertools.permutations(range(nr), nc):
                v = sum(mat[perm[j], j] for j in range(nc))
                if v > best:
                    best, bp = v, [(perm[j], j) for j in range(nc)]
        return bp


def named_speakers(manifest: dict | None, gt: dict, der_meta: dict) -> tuple[float, dict]:
    """Named-speaker accuracy: for every reference speaker whose name the film establishes, the hypothesis
    speaker mapped to it by the DER Hungarian mapping must carry that name in manifest speakers[].name."""
    rows, ok = [], 0
    for reel, names in (gt.get("named_speakers") or {}).items():
        mapping = (der_meta["per_reel"].get(reel) or {}).get("mapping") or {}
        inv = {ref: hyp for hyp, ref in mapping.items()}
        spk = {}
        try:
            for x in (((manifest or {}).get("reels") or {}).get(reel) or {}).get("speakers") or []:
                spk[str(x.get("id")).strip()] = " ".join(str(x.get(k) or "") for k in ("name", "id"))
        except Exception:
            spk = {}
        for ref, pat in names.items():
            hyp = inv.get(ref)
            good = bool(hyp) and re.search(pat, spk.get(hyp, hyp or ""), re.I) is not None
            ok += good
            rows.append({"reel": reel, "ref": ref, "mapped_hyp": hyp, "hyp_name": spk.get(hyp) if hyp else None, "correct": good})
    n = len(rows)
    return (ok / n if n else 0.0), {"named_refs": n, "correct": ok, "rows": rows}


def speaker_der(manifest: dict | None, gt: dict, durations: dict) -> tuple[float, dict]:
    per = {}
    tot_err = tot_ref = 0.0
    for reel in REELS:
        nfr = int(math.ceil(durations[reel] / FRAME_S)) + 1
        ref_turns = [u for u in gt["dialogue"] if u["reel"] == reel]
        ref_spk = sorted({u["speaker"] for u in ref_turns})
        R = np.zeros((len(ref_spk), nfr), dtype=bool)
        score_mask = np.ones(nfr, dtype=bool)
        excl = []
        for u in ref_turns:
            a, b = int(round(u["start"] / FRAME_S)), int(round(u["end"] / FRAME_S))
            R[ref_spk.index(u["speaker"]), a:b] = True
            c = int(round(DER_COLLAR_S / FRAME_S))
            score_mask[max(0, a - c):a + c] = False
            score_mask[max(0, b - c):b + c] = False
            if u.get("der_exclude"):  # UEM-style no-score region (speaker identity not determinable)
                excl.append((a, b))
        for a, b in excl:
            score_mask[max(0, a - c):b + c] = False
        hyp_turns = []
        bad = 0
        try:
            for d in (((manifest or {}).get("reels") or {}).get(reel) or {}).get("dialogue") or []:
                s, e, spk = float(d["t_start"]), float(d["t_end"]), str(d["speaker"]).strip()
                if not (math.isfinite(s) and math.isfinite(e)) or e <= s or not spk:
                    bad += 1
                    continue
                hyp_turns.append((max(0.0, s), min(durations[reel], e), spk))
        except Exception:
            hyp_turns, bad = [], -1
        hyp_spk = sorted({t[2] for t in hyp_turns})
        H = np.zeros((len(hyp_spk), nfr), dtype=bool)
        for s, e, spk in hyp_turns:
            H[hyp_spk.index(spk), int(round(s / FRAME_S)):int(round(e / FRAME_S))] = True
        Rm, Hm = R[:, score_mask], H[:, score_mask]
        n_ref = Rm.sum(0).astype(np.int64)
        n_hyp = Hm.sum(0).astype(np.int64)
        mapping = {}
        n_corr = np.zeros_like(n_ref)
        if len(hyp_spk) and len(ref_spk):
            ov = (Rm[:, None, :] & Hm[None, :, :]).sum(-1).astype(float)
            for i, j in _hungarian_max(ov):
                if ov[i, j] > 0:
                    mapping[hyp_spk[j]] = ref_spk[i]
                    n_corr += (Rm[i] & Hm[j]).astype(np.int64)
        miss = np.maximum(0, n_ref - n_hyp).sum() * FRAME_S
        fa = np.maximum(0, n_hyp - n_ref).sum() * FRAME_S
        conf = (np.minimum(n_ref, n_hyp) - n_corr).sum() * FRAME_S
        ref_time = n_ref.sum() * FRAME_S
        err = miss + fa + conf
        per[reel] = {"ref_speech_s": round(ref_time, 2), "miss_s": round(miss, 2), "false_alarm_s": round(fa, 2),
                     "confusion_s": round(conf, 2), "der": round(err / max(ref_time, 1e-9), 4),
                     "ref_speakers": ref_spk, "hyp_speakers": hyp_spk, "mapping": mapping, "invalid_turns": bad}
        tot_err += err
        tot_ref += ref_time
    der = tot_err / max(tot_ref, 1e-9)
    return der, {"per_reel": per, "pooled_der": round(der, 4), "collar_s": DER_COLLAR_S}


# ----------------------------------------------------------------------------- sound events (A)
def collect_predictions(cues_by_reel: dict, manifest: dict | None) -> tuple[list[dict], dict]:
    """Prediction = manifest sound event whose tag is rendered in an SRT cue displayed at its onset
    (cue.start - 0.5 <= t_start <= cue.end + 0.5); SRT tags without such a manifest event are scored
    with onset = cue start. Manifest events that are not rendered are dropped (reported)."""
    def key(t):
        return re.sub(r"[\[\]\s()（）]", "", t).lower()

    preds, dropped = [], []
    used = set()
    for reel in REELS:
        cues = cues_by_reel.get(reel, [])
        evs = []
        try:
            evs = (((manifest or {}).get("reels") or {}).get(reel) or {}).get("sound_events") or []
        except Exception:
            evs = []
        for k, ev in enumerate(evs):
            try:
                t0, t1 = float(ev["t_start"]), float(ev.get("t_end", ev["t_start"]))
                tag = str(ev["tag"]).strip()
                cat = str(ev.get("category", "")).strip().lower()
            except Exception:
                dropped.append({"reel": reel, "index": k, "reason": "malformed"})
                continue
            if not math.isfinite(t0) or not tag:
                dropped.append({"reel": reel, "index": k, "reason": "malformed"})
                continue
            hit = None
            for ci, c in enumerate(cues):
                if c["start"] - 0.5 <= t0 <= c["end"] + 0.5:
                    for ti, tg in enumerate(c["tags"]):
                        if (reel, ci, ti) not in used and key(tg) == key(tag):
                            hit = (ci, ti)
                            break
                if hit:
                    break
            if not hit:
                dropped.append({"reel": reel, "index": k, "tag": tag, "t_start": t0, "reason": "not_rendered_in_srt_at_onset"})
                continue
            used.add((reel, hit[0], hit[1]))
            preds.append({"reel": reel, "onset": t0, "offset": max(t0, t1) if math.isfinite(t1) else t0,
                          "tag": tag, "category": cat, "source": "manifest", "cue_text": cues[hit[0]]["spoken"][:160]})
        for ci, c in enumerate(cues):
            for ti, tg in enumerate(c["tags"]):
                if (reel, ci, ti) not in used:
                    preds.append({"reel": reel, "onset": c["start"], "offset": c["end"], "tag": tg,
                                  "category": "", "source": "srt_only", "cue_text": c["spoken"][:160]})
    for i, p in enumerate(preds):
        p["pid"] = f"p{i:04d}"
    return preds, {"dropped_manifest_events": dropped}


def _max_bipartite(edges: dict[str, list[str]]) -> dict[str, str]:
    """Kuhn's augmenting-path maximum matching; edges: gt_id -> [pid...] (deterministic order)."""
    match_p: dict[str, str] = {}

    def try_assign(g, seen):
        for p in edges.get(g, []):
            if p in seen:
                continue
            seen.add(p)
            if p not in match_p or try_assign(match_p[p], seen):
                match_p[p] = g
                return True
        return False

    for g in sorted(edges):
        try_assign(g, set())
    return {g: p for p, g in match_p.items()}


SEM_PROMPT = """You are a quality checker for subtitles for the deaf and hard of hearing (SDH). Version {ver}.
Decide for each candidate caption whether it refers to THE SAME SOUND EVENT as the reference event.
Reference event ({cat}): {desc}
Reference caption: {tag}

The dialogue shown on the same subtitle cue is given for context (e.g. a caption "muffled through glass" placed on a
line of dialogue describes that voice). Answer "yes" when the candidate names the same sound source or action and the same kind of sound, even if it
- is less specific or uses other words or another language (Chinese/English),
- omits or differs in details such as distance, loudness, material, emotion, or perspective ("off-screen", "behind glass"),
- names only one salient component of a compound reference event (reference "radio beep and static burst" vs
  candidate "radio static" -> yes; reference "door handle rattles, then the door shuts" vs candidate "heavy door slams" -> yes;
  reference "muffled footsteps behind glass" vs candidate "heels clicking" -> yes; reference "growl with clicking" vs
  candidate "creature clicks" -> yes).
Answer "no" when the candidate names a different kind of sound or a different source (footsteps vs door, sigh vs gasp,
growl vs footsteps, music vs radio noise, breathing vs a manner of speaking), or is generic ("sound", "noise", 声音, 噪音, 音效).
Captions about a manner of speaking match only a reference about the same vocal quality (whisper <-> 低声耳语/压低声音: yes;
scoff <-> 嗤笑/嗤讽: yes; heavy exhale <-> 低声说话: no).
Candidates:
{cands}
Return JSON only: {{"answers": {{"c1": {{"verdict": "yes" or "no", "reason": "<= 15 words"}}, ...}}}}"""

PRES_PROMPT = """You are verifying an SDH sound caption against the audio. Version {ver}.
The attached audio clip runs from {a:.1f} s to {b:.1f} s of a film reel. The caption claims this sound starts at about
{t:.1f} s (i.e. {rel:.1f} s into the clip):
Caption: {tag}
Question: Is the sound described by the caption actually audible in this clip (it may start anywhere in the clip)?
Answer "yes" only if you can clearly hear a sound of that kind; answer "no" if it is absent, inaudible, or clearly a
different sound. Ignore whether the wording is elegant. Return JSON only: {{"answer": "yes" or "no", "reason": "<=20 words"}}"""


def _clip(media_dir: Path, reel: str, a: float, b: float, cache_dir: Path) -> Path:
    cache_dir.mkdir(parents=True, exist_ok=True)
    out = cache_dir / f"{reel}_{a:.2f}_{b:.2f}.mp3"
    if not out.exists():
        src = media_dir / f"{reel}.mp4"
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", f"{a:.3f}", "-t", f"{b - a:.3f}", "-i", str(src),
                        "-vn", "-ac", "1", "-ar", "24000", "-c:a", "libmp3lame", "-b:a", "96k", str(out)],
                       stdin=subprocess.DEVNULL, check=True)
    return out


def score_sound_events(preds: list[dict], gt: dict, judge: Judge, durations: dict, rng_seed: int = 20261210,
                       presence_cap: int = 150) -> tuple[float, dict]:
    events = gt["events"]
    req = [e for e in events if e.get("required", True)]
    # 1) candidate pairs within onset collar
    cand: dict[str, list[dict]] = {}
    for e in events:
        lo, hi = float(e.get("onset_lo", e["onset"])), float(e.get("onset_hi", e["onset"]))
        ok = set(e.get("category_ok") or [e["category"]])  # DCASE class-dependent matching
        cs = [p for p in preds if p["reel"] == e["reel"] and lo - COLLAR_S - 1e-9 <= p["onset"] <= hi + COLLAR_S + 1e-9
              and p.get("category") in ok]
        if cs:
            cand[e["id"]] = sorted(cs, key=lambda p: (abs(p["onset"] - e["onset"]), p["pid"]))
    # 2) semantic equivalence (binary), batched per reference event, unique caption texts
    sem: dict[tuple[str, str], bool | None] = {}

    def sem_job(e):
        texts = sorted({(p["tag"], p.get("cue_text") or "") for p in cand[e["id"]]})
        listing = "\n".join(f"c{i + 1}: [{t}]" + (f'   (dialogue on the same subtitle cue: "{ct}")' if ct else "")
                             for i, (t, ct) in enumerate(texts))
        parts = [{"text": SEM_PROMPT.format(ver=SEM_VERSION, cat=e["category"], desc=e["desc"], tag=e["tag_zh"], cands=listing)}]
        ans = judge.ask(parts, "semantic")
        out = {}
        for i, t in enumerate(texts):
            v = None
            if isinstance(ans, dict):
                item = (ans.get("answers") or {}).get(f"c{i + 1}", "")
                if isinstance(item, dict):
                    item = item.get("verdict", "")
                v = str(item).strip().lower()
                v = True if v.startswith("y") else False if v.startswith("n") else None
            out[(e["id"], t)] = v
        return out

    ev_by_id = {e["id"]: e for e in events}
    with cf.ThreadPoolExecutor(judge.workers) as ex:
        for out in ex.map(sem_job, [ev_by_id[g] for g in sorted(cand)]):
            sem.update(out)
    missing_sem = sum(1 for v in sem.values() if v is None)
    # 3) maximum bipartite matching: required first, then optional (neutral)
    req_ids = {e["id"] for e in req}
    edges_req = {g: [p["pid"] for p in cs if sem.get((g, (p["tag"], p.get("cue_text") or "")))] for g, cs in cand.items() if g in req_ids}
    m_req = _max_bipartite({g: v for g, v in edges_req.items() if v})
    used_p = set(m_req.values())
    edges_opt = {g: [p["pid"] for p in cs if sem.get((g, (p["tag"], p.get("cue_text") or ""))) and p["pid"] not in used_p]
                 for g, cs in cand.items() if g not in req_ids}
    m_opt = _max_bipartite({g: v for g, v in edges_opt.items() if v})
    used_p |= set(m_opt.values())
    # 4) presence judgement for the rest
    rest = [p for p in preds if p["pid"] not in used_p]
    to_judge = rest
    sampled = False
    if len(rest) > presence_cap:
        rnd = random.Random(rng_seed)
        to_judge = sorted(rnd.sample(rest, presence_cap), key=lambda p: p["pid"])
        sampled = True
    clip_dir = judge.cache_dir / "clips"

    def pres_job(p):
        a = max(0.0, p["onset"] - 1.0)
        b = min(durations[p["reel"]], max(p["onset"] + 3.0, min(p["offset"], p["onset"] + 7.0)) + 0.5)
        if judge.media_dir is None:
            return p["pid"], None
        part_media = None
        cpath = _clip(judge.media_dir, p["reel"], a, b, clip_dir)
        sys.path_hooks  # noqa
        from base64 import b64encode
        part_media = {"inline_data": {"mime_type": "audio/mpeg", "data": b64encode(cpath.read_bytes()).decode()}}
        parts = [part_media, {"text": PRES_PROMPT.format(ver=PRES_VERSION, a=a, b=b, t=p["onset"], rel=p["onset"] - a, tag=p["tag"])}]
        ans = judge.ask(parts, "presence")
        if not isinstance(ans, dict):
            return p["pid"], None
        v = str(ans.get("answer", "")).strip().lower()
        return p["pid"], (True if v.startswith("y") else False if v.startswith("n") else None), ans.get("reason")

    pres = {}
    with cf.ThreadPoolExecutor(judge.workers) as ex:
        for r in ex.map(pres_job, to_judge):
            pres[r[0]] = {"present": r[1], "reason": r[2] if len(r) > 2 else None}
    missing_pres = sum(1 for v in pres.values() if v["present"] is None)
    judged_absent = sum(1 for v in pres.values() if v["present"] is False)
    judged_present = sum(1 for v in pres.values() if v["present"] is True)
    if sampled:
        rate = judged_absent / max(1, judged_absent + judged_present)
        fp_absent = round(rate * len(rest))
        neutral_present = len(rest) - fp_absent
    else:
        fp_absent, neutral_present = judged_absent, judged_present
    neutral_opt = len(m_opt)
    allowance = max(10, int(0.5 * len(req)))
    neutral_total = neutral_present + neutral_opt
    flood_fp = max(0, neutral_total - allowance)
    tp = len(m_req)
    fn = len(req) - tp
    fp = fp_absent + flood_fp
    f1 = 2 * tp / max(1, 2 * tp + fp + fn)
    prec = tp / max(1, tp + fp)
    rec = tp / max(1, len(req))
    # per-category stats
    cats = {}
    pid2p = {p["pid"]: p for p in preds}
    for e in req:
        c = cats.setdefault(e["category"], {"ref": 0, "tp": 0, "fp_absent": 0})
        c["ref"] += 1
        c["tp"] += e["id"] in m_req
    for pid, v in pres.items():
        if v["present"] is False:
            cat = pid2p[pid]["category"] or "unlabelled"
            cats.setdefault(cat, {"ref": 0, "tp": 0, "fp_absent": 0})["fp_absent"] += 1
    detail_ev = []
    for e in events:
        pid = m_req.get(e["id"]) or m_opt.get(e["id"])
        detail_ev.append({"id": e["id"], "reel": e["reel"], "required": e.get("required", True), "category": e["category"],
                          "onset": e["onset"], "onset_window": [e.get("onset_lo", e["onset"]), e.get("onset_hi", e["onset"])],
                          "tag_zh": e["tag_zh"], "matched": pid, "matched_tag": pid2p[pid]["tag"] if pid else None,
                          "matched_onset": pid2p[pid]["onset"] if pid else None,
                          "candidates": [{"pid": p["pid"], "tag": p["tag"], "onset": p["onset"], "equivalent": sem.get((e["id"], (p["tag"], p.get("cue_text") or "")))}
                                         for p in cand.get(e["id"], [])]})
    status = {}
    for g, pid in m_req.items():
        status[pid] = ("tp", g)
    for g, pid in m_opt.items():
        status[pid] = ("neutral_optional", g)
    detail_pred = []
    for p in preds:
        st = status.get(p["pid"])
        if not st:
            v = pres.get(p["pid"])
            st = ("unjudged_sampled", None) if v is None else (("neutral_present", None) if v["present"] else
                                                                ("fp_absent", None) if v["present"] is False else ("judge_missing", None))
        detail_pred.append({**{k: p[k] for k in ("pid", "reel", "onset", "offset", "tag", "category", "source")},
                            "status": st[0], "gt": st[1], "presence_reason": (pres.get(p["pid"]) or {}).get("reason")})
    stats = {"n_pred": len(preds), "n_ref_required": len(req), "n_ref_optional": len(events) - len(req),
             "tp": tp, "fn": fn, "fp_absent": fp_absent, "fp_flood": flood_fp, "fp": fp,
             "neutral_present": neutral_present, "neutral_optional": neutral_opt, "neutral_allowance": allowance,
             "precision": round(prec, 4), "recall": round(rec, 4), "f1": round(f1, 4),
             "presence_sampled": sampled, "presence_judged": len(to_judge),
             "judge_missing": missing_sem + missing_pres, "per_category": cats}
    return f1, {"stats": stats, "events": detail_ev, "predictions": detail_pred}


# ----------------------------------------------------------------------------- driver
def grade(sub_dir: Path, gt_path: Path, media_dir: Path | None, judge_cache: Path, offline: bool, workers: int = 8,
          presence_cap: int = 150) -> dict[str, Any]:
    gt = json.loads(gt_path.read_text(encoding="utf-8"))
    durations = {r: float(gt["reels"][r]["duration_s"]) for r in REELS}
    cues_by_reel, errs = {}, []
    for reel in REELS:
        cues, e = parse_srt(sub_dir / f"{reel}.srt")
        cues_by_reel[reel] = cues
        errs += e
    manifest, man_err = None, None
    mp = sub_dir / "sdh_manifest.json"
    if mp.is_file():
        try:
            manifest = json.loads(mp.read_text(encoding="utf-8-sig"))
            if not isinstance(manifest, dict):
                manifest, man_err = None, "manifest_not_object"
        except Exception as ex:
            man_err = f"manifest_parse_error:{type(ex).__name__}"
    else:
        man_err = "manifest_missing"
    if not any(cues_by_reel.values()):
        return {"valid_submission": False, "total_score": 0.0, "parse_errors": errs, "manifest_error": man_err,
                "subscores": {k: 0.0 for k in WEIGHTS}}
    judge = Judge(judge_cache, media_dir, offline, workers)
    preds, pred_meta = collect_predictions(cues_by_reel, manifest)
    f1, se = score_sound_events(preds, gt, judge, durations, presence_cap=presence_cap)
    wer, wer_meta = dialogue_wer(cues_by_reel, gt)
    der, der_meta = speaker_der(manifest, gt, durations)
    nm, nm_meta = named_speakers(manifest, gt, der_meta)
    rd, rd_meta = readability(cues_by_reel, errs, durations)
    sub = {"sound_events": round(WEIGHTS["sound_events"] * f1, 4),
           "dialogue_wer": round(WEIGHTS["dialogue_wer"] * max(0.0, 1.0 - wer), 4),
           "speaker_der": round(WEIGHTS["speaker_der"] * max(0.0, 1.0 - der), 4),
           "speaker_names": round(WEIGHTS["speaker_names"] * nm, 4),
           "readability": round(WEIGHTS["readability"] * rd, 4)}
    q = (Q_WEIGHTS["dialogue"] * max(0.0, 1.0 - wer) + Q_WEIGHTS["speaker_der"] * max(0.0, 1.0 - der)
         + Q_WEIGHTS["speaker_names"] * nm + Q_WEIGHTS["readability"] * rd)
    v3_total = round(sum(sub.values()), 4)
    total = round(100.0 * f1 * q, 4)
    sub = {"sound_f1": round(f1, 4), "quality_factor_Q": round(q, 4), "q_dialogue": round(max(0.0, 1.0 - wer), 4),
           "q_speaker_der": round(max(0.0, 1.0 - der), 4), "q_speaker_names": round(nm, 4), "q_readability": round(rd, 4),
           "v3_equivalent_total": v3_total}
    missing = se["stats"]["judge_missing"]
    return {"rubric_version": "sdh-v4", "judge_version": JUDGE_VERSION, "valid_submission": not errs,
            "total_score": None if missing else total, "total_score_if_judged": total,
            "status": "judge_missing_no_score" if missing else "scored",
            "subscores": sub, "q_weights": Q_WEIGHTS,
            "sound_events": se["stats"], "dialogue": wer_meta, "speakers": der_meta, "speaker_names": nm_meta,
            "readability": {"compliant_fraction": round(rd, 4), "per_reel": rd_meta},
            "parse_errors": errs, "manifest_error": man_err, "prediction_collection": pred_meta,
            "judge_calls": judge.calls, "event_details": se["events"], "prediction_details": se["predictions"]}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sub-dir", type=Path, required=True)
    ap.add_argument("--gt", type=Path, required=True)
    ap.add_argument("--media-dir", type=Path, help="directory with reel1.mp4 / reel2.mp4 (for presence clips)")
    ap.add_argument("--judge-cache", type=Path, required=True)
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--presence-cap", type=int, default=150)
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    res = grade(a.sub_dir, a.gt, a.media_dir, a.judge_cache, a.offline, a.workers, a.presence_cap)
    if a.out:
        a.out.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    summary = {k: res.get(k) for k in ("total_score", "status", "subscores", "sound_events", "judge_calls")}
    summary["wer"] = res.get("dialogue", {}).get("pooled")
    summary["der"] = res.get("speakers", {}).get("pooled_der")
    summary["readability"] = res.get("readability", {}).get("compliant_fraction")
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
