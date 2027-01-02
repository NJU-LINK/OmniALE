"""Offline segment verifier for the Mandarin dubbing task."""
from __future__ import annotations

import argparse
from hashlib import file_digest
import json
from pathlib import Path
from binary_review import aggregate, read_checklist
import re
import unicodedata

import jsonschema

ROOT = Path(__file__).resolve().parents[1]
MATERIAL = ROOT / 'environment/materials'
PROVISIONAL = ROOT / 'tests/ground_truth/source_labels/comparison_key.provisional.json'
REVIEWED = ROOT / 'tests/ground_truth/comparison_key.json'


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def digest(path):
    with path.open('rb') as stream:
        return file_digest(stream, 'sha256').hexdigest()


def canonical(text):
    simplified_variants = str.maketrans('鑽網絡訊鏡極端競爭優勢勢資機構轉表現響見', '钻网络讯镜极端竞争优势势资机构转表现响见')
    text = unicodedata.normalize('NFKC', text).translate(simplified_variants)
    return ''.join(c for c in text if c.isalnum())


from evidence_contract import validate_evidence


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


def reduce_auto_review(review):
    if review is None:
        return {}
    checklist = read_checklist(ROOT/'tests/judge_prompts/checklist.json')
    reduced = aggregate(checklist,
                        review.get('binary_observations', {}))
    if not reduced['complete']:
        return {}
    semantic = review.get('semantic_matches')
    if not isinstance(semantic, dict):
        return {}
    entries = {}
    for item in checklist['items']:
        segment = entries.setdefault(item['segment_id'], {})
        field = item['id'].rsplit('-', 1)[-1]
        segment[field+'_verified'] = reduced['answers'][item['id']]['value']
    if set(semantic) != set(entries):
        raise ValueError('Semantic mappings must cover all ten segments.')
    for segment_id, row in entries.items():
        row['semantic_matches'] = semantic[segment_id]
    return entries


def reviewed_matches(changes, reference, mapping):
    if not isinstance(mapping, list):
        raise ValueError('Expected a list of reviewed semantic changes per segment.')
    by_index, used = {}, set()
    known = {row['error_id']: row for row in reference}
    for row in mapping:
        if not isinstance(row, dict):
            raise ValueError('Invalid reviewed change.')
        index, target, evidence = row.get('change_index'), row.get('error_id'), row.get('evidence')
        if (type(index) is not int or not 0 <= index < len(changes) or not isinstance(target, str)
                or target not in known or index in by_index or target in used
                or not isinstance(evidence, str) or not evidence.strip()):
            raise ValueError('Each semantic match requires one answer change, one distinct reference ID and cited evidence.')
        by_index[index] = known[target]
        used.add(target)
    return by_index


def extract_segment_sections(report_text, valid_ids):
    """Extract segment sections by real Markdown headings matching valid_ids.

    Preserves nested subheadings (such as ### 视觉证据) inside each segment
    section, ignores headings inside fenced code blocks, and handles CJK
    suffixes such as '## Q01段'.
    """
    text = report_text.lstrip('\ufeff')
    known = set(valid_ids)
    headings = []
    fence_char = None
    fence_len = 0
    pos = 0
    for line in text.splitlines(keepends=True):
        line_start = pos
        pos += len(line)
        stripped = line.lstrip(' \t')
        if fence_char is not None:
            close_m = re.match(r'^(`{3,}|~{3,})[ \t]*\r?\n?$', stripped)
            if close_m and close_m.group(1)[0] == fence_char and len(close_m.group(1)) >= fence_len:
                fence_char = None
                fence_len = 0
            continue
        open_m = re.match(r'^(`{3,}|~{3,})', stripped)
        if open_m:
            fence_char = open_m.group(1)[0]
            fence_len = len(open_m.group(1))
            continue
        head_m = re.match(r'^[ \t]*#{1,6}[ \t]+([A-Za-z][A-Za-z0-9_-]*)(?![A-Za-z0-9_-])[^\n]*', line)
        if head_m and head_m.group(1) in known:
            headings.append((head_m.group(1), line_start, pos))
    sections = {}
    duplicates = []
    for i, (qid, _, end) in enumerate(headings):
        next_start = headings[i + 1][1] if i + 1 < len(headings) else len(text)
        if qid in sections:
            duplicates.append(qid)
        else:
            sections[qid] = text[end:next_start]
    missing = sorted(known - set(sections))
    return sections, sorted(set(duplicates)), missing


def evaluate(submission, auto_review=None):
    p = submission / 'answers.json'
    r = submission / 'report.md'
    result = dict(task_id='mandarin_dub_lip_sync_review', revision='v3-mandarin-context-contract', status='invalid_submission',
                  passed=False, score=None)
    public_contract = read(MATERIAL/'segments.json')
    schema = read(MATERIAL/'submission.schema.json')
    try:
        if not p.is_file() or p.is_symlink() or not r.is_file() or r.is_symlink():
            raise ValueError('Submit regular answers.json and report.md files.')
        report_text = r.read_text(encoding='utf-8-sig')
        public = {row['id']: row for row in public_contract['segments']}
        prediction = read(p)
        jsonschema.validate(prediction, schema)
        segments = {row['id']: row for row in prediction['segments']}
        if set(segments) != set(public) or len(segments) != len(prediction['segments']):
            raise ValueError('Each segment ID must occur once.')
        sections, dup_ids, missing_ids = extract_segment_sections(report_text, public)
        if dup_ids:
            raise ValueError(f"Duplicate report heading(s): {', '.join(dup_ids)}.")
        if missing_ids or any(not re.search(r'[\u3400-\u9fff]', section) for section in sections.values()):
            raise ValueError('Report requires a Chinese section for each segment.')
        for qid, row in segments.items():
            entries = [row['evidence'], *(change['evidence'] for change in row['changes'])]
            if any(not validate_evidence(evidence, public[qid], public_contract['source_duration_s'], public_contract['source_frame_count'], public_contract['frame_rate']) for evidence in entries):
                raise ValueError(f'{qid} contains invalid visual/audio intervals or missing evidence.')
    except (ValueError, jsonschema.ValidationError, OSError) as e:
        result['message'] = str(e).splitlines()[0]
        return result

    truth_path = REVIEWED if REVIEWED.is_file() else PROVISIONAL
    truth_data = read(truth_path)
    truth_rows = {row['id']: row for row in truth_data['segments']}
    if set(truth_rows) != set(public):
        raise ValueError('The reference is incomplete.')
    media_sha = digest(MATERIAL/'input/dubbed_review.mp4')
    if truth_data['media_sha256'] != media_sha:
        raise ValueError('Reference does not match the candidate MP4.')
    try:
        review = reduce_auto_review(auto_review)
    except (ValueError, OSError) as exc:
        return dict(result, status='evaluation_error', passed=None, message=str(exc))
    counts = dict(verdicts=0, clean_false_positives=0, visual=0, audio=0)
    diagnoses = {}
    macro_f1 = 0.0
    temporal_f1 = 0.0
    reviewed = truth_path == REVIEWED and truth_data.get('status') == 'independently_verified'
    for qid, row in segments.items():
        ref = truth_rows[qid]
        correct = row['verdict'] == ref['verdict']
        counts['verdicts'] += correct
        counts['clean_false_positives'] += ref['verdict'] == 'match' and row['verdict'] == 'mismatch'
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
        diagnoses[qid] = dict(verdict_match=correct, change_f1=f1, diagnostic_window_matches=timeline_hits)
    verdict_points = 25 * counts['verdicts'] / len(public)
    change_points = 35 * macro_f1 + 10 * temporal_f1
    evidence_points = {k: 12.5 * counts[k] / len(public) for k in ['visual','audio']}
    evidence_points['discrepancy'] = 5 * sum(row['discrepancy_verified'] for row in review.values()) / len(public)
    authorized = reviewed and set(review) == set(public)
    score = verdict_points + change_points + sum(evidence_points.values())
    passes_diagnostic = (score >= 85 and counts['verdicts'] >= 9
                    and counts['clean_false_positives'] == 0
                    and all(row['discrepancy_verified'] for row in review.values())
                    and all(evidence_points[k] >= 10 for k in ('visual','audio')))
    result.update(
        status='completed' if authorized else 'provisional_diagnostic_only',
        score=round(score, 5) if authorized else None,
        passed=passes_diagnostic if authorized else None,
        formal_container_pass=None,
        diagnostic_verdict_points=round(verdict_points,5),
        diagnostic_change_points=round(change_points,5),
        confirmed_evidence_points=evidence_points,
        counts=counts, segments=diagnoses, judge_results=review,
    )
    return result
