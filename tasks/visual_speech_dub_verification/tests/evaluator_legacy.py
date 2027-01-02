"""Frozen Mandarin scoring formulas with host-bound, single-pass evidence."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys
import unicodedata

import jsonschema

from binary_review import aggregate
from evidence_contract import validate_evidence
from sections import sections_by_id

ROOT = Path(__file__).resolve().parents[1]
MATERIAL = ROOT / 'environment/materials'


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def canonical(text):
    simplified_variants = str.maketrans('鑽網絡訊鏡極端競爭優勢勢資機構轉表現響見', '钻网络讯镜极端竞争优势势资机构转表现响见')
    text = unicodedata.normalize('NFKC', text).translate(simplified_variants)
    return ''.join(c for c in text if c.isalnum())


def interval_iou(a, b):
    overlap = max(0.0, min(a[1], b[1]) - max(a[0], b[0]))
    union = max(a[1], b[1]) - min(a[0], b[0])
    return overlap / union if union > 0 else 0.0


def compatible(change, truth):
    visual = canonical(change['visual_gloss'])
    heard = canonical(change['heard_gloss'])
    aliases_visual = truth.get('visual_aliases', [truth['visual_gloss']])
    aliases_heard = truth.get('heard_aliases', [truth['heard_gloss']])
    return any(canonical(alias) == visual for alias in aliases_visual) and any(
        canonical(alias) == heard for alias in aliases_heard)


def reduce_review(checklist, record, segments, key):
    """Only called on the verified Gemini response, never on an uploaded receipt."""
    reduced = aggregate(checklist, record["binary_observations"])
    semantic = record["semantic_matches"]
    if (not reduced["complete"] or reduced["answered"] != 30
            or not isinstance(semantic, dict) or semantic.keys() != segments.keys()):
        raise ValueError("All 30 judgments and ten semantic lists are required")
    entries = {}
    for item in checklist["items"]:
        qid = item["segment_id"]
        field = item["id"].rsplit("-", 1)[-1]
        entries.setdefault(qid, {})[field + "_verified"] = reduced["answers"][item["id"]]["value"]
    for ref in key["segments"]:
        qid = ref["id"]
        mapping = semantic[qid]
        reviewed_matches(segments[qid]["changes"], ref["errors"], mapping)
        entries[qid]["semantic_matches"] = mapping
    return entries


def reviewed_matches(changes, reference, mapping):
    if not isinstance(mapping, list):
        raise ValueError('Expected a list of reviewed semantic changes per segment.')
    by_index, used = {}, set()
    known = {row['error_id']: row for row in reference}
    for row in mapping:
        if not isinstance(row, dict) or set(row) != {"change_index", "error_id", "evidence"}:
            raise ValueError('Invalid reviewed change.')
        index, target, evidence = row.get('change_index'), row.get('error_id'), row.get('evidence')
        if (type(index) is not int or not 0 <= index < len(changes) or not isinstance(target, str)
                or target not in known or index in by_index or target in used
                or not isinstance(evidence, str) or not evidence.strip()):
            raise ValueError('Each semantic match requires one answer change, one distinct reference ID and cited evidence.')
        by_index[index] = known[target]
        used.add(target)
    return by_index


def evaluate(submission, review_path=None, *, review_dir=None):
    sys.path.insert(0, str(ROOT.parents[1] / "evaluation"))
    try:
        import lipreading_variant_auto as auto
    finally:
        sys.path.pop(0)

    p, r = submission / "answers.json", submission / "report.md"
    result = dict(task_id="visual_speech_dub_verification", revision="v1-mandarin-context-variant",
                  status="invalid_submission", passed=False, score=None)
    if any(path.is_symlink() or not path.is_file() for path in (p, r)):
        return dict(result, message="Submit regular answers.json and report.md files.")

    # Organizer failures must not be caught as candidate validation errors.
    binding = auto.bindings(ROOT, submission)
    public_contract, truth_data, checklist = auto.host_inputs(ROOT)
    public = {row["id"]: row for row in public_contract["segments"]}
    truth_rows = {row["id"]: row for row in truth_data["segments"]}
    schema = read(MATERIAL / "submission.schema.json")
    try:
        report_text = r.read_text(encoding="utf-8-sig")
        prediction = auto.load(p.read_text(encoding="utf-8-sig"))
        jsonschema.validate(prediction, schema)
        segments = {row["id"]: row for row in prediction["segments"]}
        if set(segments) != set(public) or len(segments) != len(prediction["segments"]):
            raise ValueError("Each segment ID must occur once.")
        sections = sections_by_id(report_text, public)
        if any(not re.search(r"[\u3400-\u9fff]", section) for section in sections.values()):
            raise ValueError("Report requires a Chinese section for each segment.")
        for qid, row in segments.items():
            entries = [row["evidence"], *(change["evidence"] for change in row["changes"])]
            if any(not validate_evidence(evidence, public[qid], public_contract["source_duration_s"],
                                         public_contract["source_frame_count"], public_contract["frame_rate"])
                   for evidence in entries):
                raise ValueError(f"{qid} contains invalid visual/audio intervals or missing evidence.")
    except (ValueError, jsonschema.ValidationError, OverflowError, RecursionError) as exc:
        return dict(result, message=str(exc).splitlines()[0])

    review = {}
    if review_dir is not None:
        review, result["review_receipt"] = auto.review(
            ROOT, submission, review_dir, review_path, public_contract, truth_data,
            checklist, segments, sections, binding, reduce_review)
        result["review_source"] = "gemini"
    elif review_path is not None:
        raise ValueError("External reviews cannot authorize scores; use tests/evaluator.py")
    counts = dict(verdicts=0, clean_false_positives=0, visual=0, audio=0)
    diagnoses = {}
    macro_f1 = 0.0
    temporal_f1 = 0.0
    for qid, row in segments.items():
        ref = truth_rows[qid]
        false_clean_change = ref['verdict'] == 'match' and bool(row['changes'])
        correct = row['verdict'] == ref['verdict'] and not false_clean_change
        counts['verdicts'] += correct
        counts['clean_false_positives'] += ref['verdict'] == 'match' and not correct
        matched = 0
        unmatched = list(ref['errors'])
        timeline_hits = dict(visual=0, audio=0)
        try:
            reviewed_pairs = (reviewed_matches(row['changes'], ref['errors'], review[qid]['semantic_matches'])
                              if qid in review else None)
        except ValueError as exc:
            return dict(result, status='evaluation_error', passed=None, message=str(exc))
        for submitted_index, change in enumerate(row['changes']):
            if reviewed_pairs is None:
                index = next((i for i, ref_change in enumerate(unmatched)
                              if compatible(change, ref_change)), None)
                canonical_change = unmatched.pop(index) if index is not None else None
            else:
                canonical_change = reviewed_pairs.get(submitted_index)
            if canonical_change is None:
                continue
            matched += 1
            evidence = change['evidence']
            visual = [f / 30 for f in evidence['visual_frames']]
            audio = evidence['audio_seconds']
            timeline_hits['visual'] += interval_iou(visual, canonical_change['visual_window_s']) >= 0.2
            timeline_hits['audio'] += interval_iou(audio, canonical_change['audio_window_s']) >= 0.2
        denominator = len(ref['errors']) + len(row['changes'])
        f1 = 2 * matched / denominator if denominator else float(correct)
        macro_f1 += f1 / len(public)
        temporal_f1 += (sum(timeline_hits.values()) / denominator if denominator else float(correct)) / len(public)
        evidence_review = review.get(qid, {})
        for modality in ['visual', 'audio']:
            counts[modality] += bool(evidence_review.get(f'{modality}_verified'))
        if qid in review and (not correct or matched != len(ref['errors']) or matched != len(row['changes'])):
            review[qid]['discrepancy_verified'] = False
        diagnoses[qid] = dict(verdict_match=correct, change_f1=f1, diagnostic_window_matches=timeline_hits)
    verdict_points = 25 * counts['verdicts'] / len(public)
    change_points = 35 * macro_f1 + 10 * temporal_f1
    evidence_points = {k: 12.5 * counts[k] / len(public) for k in ['visual','audio']}
    evidence_points['discrepancy'] = 5 * sum(row['discrepancy_verified'] for row in review.values()) / len(public)
    authorized = review_dir is not None and set(review) == set(public)
    score = verdict_points + change_points + sum(evidence_points.values())
    passes_diagnostic = (score >= 85 and counts['verdicts'] >= 9
                    and counts['clean_false_positives'] == 0
                    and all(row['discrepancy_verified'] for row in review.values())
                    and all(evidence_points[k] >= 10 for k in ('visual','audio')))
    result.update(
        status='signed_reference_check' if authorized else 'provisional_diagnostic_only',
        score=round(score, 5) if authorized else None,
        passed=passes_diagnostic if authorized else None,
        formal_container_pass=None,
        diagnostic_verdict_points=round(verdict_points,5),
        diagnostic_change_points=round(change_points,5),
        confirmed_evidence_points=evidence_points,
        counts=counts, segments=diagnoses, judge_results=review,
    )
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('submission', type=Path)
    parser.add_argument('--output', type=Path, default=Path('eval_result.json'))
    args = parser.parse_args()
    result = evaluate(args.submission)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    print(f"{result['status']} {result['passed']}")
