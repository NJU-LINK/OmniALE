#!/usr/bin/env python3
"""Score an SDH delivery against annotated release reels."""
from __future__ import annotations

import argparse
import json
import math
import subprocess
import unicodedata
from collections import Counter
from pathlib import Path

import numpy as np
from scipy.optimize import linear_sum_assignment

import sdh_v4 as original
from dialogue import compare

VERSION = "sdh-sprite-bodega"

PACKAGE = Path(__file__).resolve().parents[1]
TASK = "narrative_sdh_sound_captioning"
FIELDS = ("speakers", "dialogue", "sound_events", "emotions", "ocr_events")
LABELS = ("neutral", "joy", "anger", "fear", "sadness", "surprise")
WEIGHTS = {"original": 0.70, "emotion_f1": 0.15, "ocr_f1": 0.15}
MIN_IOU = 0.5


def normalized_text(text):
    return " ".join(unicodedata.normalize("NFC", text).split())


def interval(row, duration):
    if not isinstance(row, dict):
        return None
    start, end = row.get("t_start"), row.get("t_end")
    if type(start) not in (float, int) or type(end) not in (float, int):
        return None
    if not (0 <= start < end <= duration):
        return None
    return start, end


def annotation(row, reel, duration, metric, mapping=None):
    timing = interval(row, duration)
    if timing is None:
        return None
    if metric == "emotion":
        speaker, label = row.get("speaker"), row.get("label")
        if not isinstance(speaker, str) or not speaker.strip() or label not in LABELS:
            return None
        identity = speaker.strip()
        if mapping is not None:
            identity = mapping.get(identity)
        return (reel, identity), timing, label
    text = row.get("text")
    if not isinstance(text, str) or not normalized_text(text):
        return None
    return (reel, normalized_text(text)), timing, None


def match_intervals(reference, predicted):
    """Maximize matches first and summed IoU second. Ignore emotion labels."""
    benefit = np.zeros((len(reference), len(predicted)))
    bonus = min(benefit.shape) + 1
    for i, (identity, (a, b), _) in enumerate(reference):
        for j, prediction in enumerate(predicted):
            if prediction is None or identity != prediction[0]:
                continue
            c, d = prediction[1]
            intersect = min(b, d) - max(a, c)
            iou = intersect / (max(b, d) - min(a, c))
            if iou + 1e-12 >= MIN_IOU:
                benefit[i, j] = bonus + iou
    rows, cols = linear_sum_assignment(benefit, maximize=True)
    return [(int(i), int(j), float(benefit[i, j] - bonus))
            for i, j in zip(rows, cols) if benefit[i, j] > 0]


def f1(tp, fp, fn):
    return 2 * tp / max(1, 2 * tp + fp + fn)


def score_annotations(gt, manifest, durations, der, metric):
    field = "emotions" if metric == "emotion" else "ocr_events"
    reference, predicted = [], []
    attempts = Counter()
    unclassified = 0
    for reel, duration in durations.items():
        mapping = der["per_reel"][reel]["mapping"]
        for row in gt["reels"][reel][field]:
            parsed = annotation(row, reel, duration, metric)
            if parsed is None:
                raise ValueError(f"Invalid {field} reference row in {reel}")
            reference.append(parsed)
        groups = gt["reels"][reel].get("ocr_groups", []) if metric == "ocr" else []
        joint = {" ".join(group):group for group in groups}
        for row in manifest["reels"][reel][field]:
            if joint and isinstance(row, dict) and isinstance(row.get("text"), str):
                parts = joint.get(normalized_text(row["text"]))
                if parts and interval(row, duration):
                    predicted.extend(annotation(dict(row, text=t), reel, duration, metric) for t in parts)
                    continue
            predicted.append(annotation(row, reel, duration, metric, mapping))
            if metric == "emotion" and isinstance(row, dict) and row.get("label") in LABELS:
                attempts[row["label"]] += 1
            elif metric == "emotion":
                unclassified += 1
    if not reference:
        raise ValueError(f"Missing reference {field}")

    pairs = match_intervals(reference, predicted)
    invalid = predicted.count(None)
    details = {"reference": len(reference), "predicted": len(predicted), "invalid_rows": invalid,
               "pairs": [{"reference": i, "prediction": j, "iou": round(iou, 6)}
                         for i, j, iou in pairs]}
    if metric == "ocr":
        tp = len(pairs)
        fp = len(predicted) - tp
        fn = len(reference) - tp
        return f1(tp, fp, fn), dict(details, tp=tp, fp=fp, fn=fn)

    support = Counter(row[2] for row in reference)
    correct = Counter(reference[i][2] for i, j, _ in pairs if reference[i][2] == predicted[j][2])
    classes = {}
    for label in LABELS:
        tp = correct[label]
        fp, fn = attempts[label] - tp, support[label] - tp
        classes[label] = {"tp": tp, "fp": fp, "fn": fn, "support": support[label], "f1": f1(tp, fp, fn)}
    weighted = sum(row["support"] * row["f1"] for row in classes.values()) / len(reference)
    if unclassified:
        weighted = 0.
        for label, cell in classes.items():
            fp = unclassified * support[label] / len(reference)
            cell["unclassified_share"] = fp
            cell["f1"] = f1(cell["tp"],cell["fp"]+fp,cell["fn"])
            weighted += cell["f1"]*support[label]/len(reference)
    return weighted, dict(details, classes=classes, unclassified_fp=unclassified,
                          unmatched_predictions=len(predicted) - len(pairs))


def read_manifest(path):
    try:
        document = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(document, dict) or type(document.get("version")) is not int or document["version"] != 3:
            raise ValueError("Expected manifest version 3")
        for name in original.REELS:
            reel = document["reels"][name]
            if any(not isinstance(reel[field], list) for field in FIELDS):
                raise ValueError(f"Expected arrays in {name}")
        return document
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValueError(f"Invalid sdh_manifest.json: {exc}") from exc


def score(submission, gt_file, materials, judge_cache, offline, workers):
    cues, errors, gates = {}, [], {}
    for reel in original.REELS:
        cues[reel], problems = original.parse_srt(submission / f"{reel}.srt")
        errors.extend(problems)
        gates[reel+".srt"] = not problems
    manifest = None
    try:
        manifest = read_manifest(submission / "sdh_manifest.json")
    except ValueError as exc:
        errors.append(str(exc))
    gates["sdh_manifest.json"] = manifest is not None
    if errors:
        return {"task_id": TASK, "score_version": VERSION, "hard_gates":gates, "metrics":{}, "status": "hard_gate_failed", "valid_submission": False,
                "score": 0.0, "errors": errors}

    gt = json.loads(gt_file.read_text(encoding="utf-8"))
    durations = {reel: gt["reels"][reel]["duration_s"] for reel in original.REELS}
    if any(not math.isfinite(duration) or duration <= 0 for duration in durations.values()):
        raise ValueError("Expected positive release durations")
    if any(not any(row["reel"] == reel and row.get("required", True) for row in gt["events"])
           for reel in original.REELS):
        raise ValueError("Both reels require sound reference events")
    if any(not any(row["reel"] == reel and row["text"] for row in gt["dialogue"])
           for reel in original.REELS):
        raise ValueError("Both reels require dialogue reference entries")

    wer, dialogue, der, speakers, names, named = compare(cues, gt, manifest, durations)
    readability, by_reel = original.readability(cues, errors, durations)
    emotion, emotion_details = score_annotations(gt, manifest, durations, speakers, "emotion")
    ocr, ocr_details = score_annotations(gt, manifest, durations, speakers, "ocr")

    judge = original.Judge(judge_cache, materials, offline, workers)
    predictions, collection = original.collect_predictions(cues, manifest, durations)
    sound, sound_details = original.score_sound_events(
        predictions, gt, judge, durations, invalid_manifest=len(collection["dropped_manifest_events"]))
    q_dialogue = max(0.0, 1 - wer)
    q_speakers = max(0.0, 1 - der)
    components = {"dialogue": q_dialogue, "speaker_der": q_speakers,
                  "speaker_names": names, "readability": readability}
    original_q = sum(weight * components[key] for key, weight in original.Q_WEIGHTS.items())
    q = WEIGHTS["original"] * original_q + WEIGHTS["emotion_f1"] * emotion + WEIGHTS["ocr_f1"] * ocr
    missing = sound_details["stats"]["judge_missing"]
    return {
        "task_id": TASK, "score_version":VERSION, "hard_gates":gates,
        "status": "judge_missing_no_score" if missing else "scored",
        "valid_submission": True,
        "score": None if missing else round(100 * sound * q, 4),
        "metrics": {"sound_f1": sound, "q_original": original_q, "quality_factor_Q": q,
                      "emotion_f1": emotion, "ocr_f1": ocr, "q_dialogue": q_dialogue,
                      "q_speaker_der": q_speakers, "q_speaker_names": names, "q_readability": readability},
        "details": {"dialogue": dialogue, "speakers": speakers, "speaker_names": named,
                    "readability": by_reel, "emotions": emotion_details, "ocr_events": ocr_details,
                    "sound": sound_details, "prediction_collection": collection,
                    "judge_calls": judge.calls},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--submission", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path("results/verifier/score.json"))
    parser.add_argument("--gt", type=Path, default=PACKAGE / "tests/ground_truth/reference.json")
    parser.add_argument("--materials-dir", type=Path, default=PACKAGE / "environment/materials")
    parser.add_argument("--judge-cache", type=Path, default=Path("results/verifier/judge_cache"))
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    try:
        result = score(args.submission, args.gt, args.materials_dir, args.judge_cache, args.offline, args.workers)
    except (ImportError, OSError, RuntimeError, TypeError, KeyError, ValueError, subprocess.CalledProcessError) as exc:
        result = {"task_id": TASK, "score_version":VERSION, "hard_gates":{}, "metrics":{}, "status": "evaluation_error", "score": None, "error": str(exc)}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 2 if result["score"] is None else 0


if __name__ == "__main__":
    raise SystemExit(main())
