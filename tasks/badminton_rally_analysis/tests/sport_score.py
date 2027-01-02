"""Score the searchable shot appendix and source-bound audiovisual review for case 03."""
from collections import Counter, defaultdict
import hashlib
import math
import re


L1_MAX = {"reconstruction": 25, "time": 12, "attributes": 20, "positions": 20, "loss_reason": 5}
REPORT_MAX = {"source_frame": 3, "position_diagram": 3, "counts": 2, "tactical_evidence": 2}
POINT = re.compile(r"([ABCD])\s*=\s*\(\s*([-+\d.eE]+)\s*,\s*([-+\d.eE]+)\s*\)")
ROWS = re.compile(r"(?m)^\s*(\d+\s*\|\s*\d+\s*\|[^\n]+)")
COUNT_ROW = re.compile(r"^\s*COUNT\s*\|([^\n]+)", re.M | re.I)
SOURCE_TIME = re.compile(r"(\d{2}):(\d{2}):(\d{2})\.(\d{3})")
POSITIONS = re.compile(r"(?mi)^\s*POS\s+R(\d+)S(\d+)\s*\|([^\n]+)")
SOURCE_SENTINEL = (-139.84689655, 547.81822498)
COUNT_CATEGORIES = ('short serve', 'long serve', 'net shot', 'push', 'drive',
                    'lift', 'clear', 'drop', 'smash', 'na')


def normalized(value):
    return str(value).strip().casefold()


def effective_frames(label, contact, frame_offset=-3):
    """Prefer the frozen final contact adjudication over superseded upstream timing."""
    start, end = (int(label[key])+frame_offset for key in ("start_frame_num","end_frame_num"))
    if contact:
        precise = contact.get("reference_contact_frame")
        seconds = contact.get("reference_contact_seconds")
        if type(precise) is int:
            corrected = precise
        elif (contact.get("final_adjudication",{}).get("decision") == "accept"
              and type(seconds) in (int,float) and math.isfinite(seconds)):
            corrected = round(seconds*30)
        else:
            corrected = start
        if start == end:
            end = corrected
        start = corrected
    return start, end


def score_appendix(text, labels, frame_offset=-3, contact_reference=None):
    contact_by_id = {row["id"]:row for row in (contact_reference or {}).get("contacts",[])}
    rows = {}
    duplicates = set()
    predicted_count = 0
    for raw in ROWS.findall(text):
        fields = [x.strip() for x in raw.split('|')]
        if len(fields) != 9:
            continue
        key = int(fields[0]), int(fields[1])
        predicted_count += 1
        if key in rows:
            duplicates.add(key)
        rows[key] = fields
    timing_consistency = 0
    derived = defaultdict(Counter)
    gold = {(int(g["rally_id"]), int(g["shot_num"])): g for g in labels}
    for key, fields in rows.items():
        timestamp = SOURCE_TIME.fullmatch(fields[2])
        if timestamp and fields[6].isdigit():
            hours,minutes,seconds,milliseconds = map(int,timestamp.groups())
            timestamp_seconds = hours*3600 + minutes*60 + seconds + milliseconds/1000
            timing_consistency += minutes<60 and seconds<60 and abs(timestamp_seconds-int(fields[6])/30)<=1/30
        category, player = normalized(fields[4]), fields[3].upper()
        if key in gold and key not in duplicates and category in COUNT_CATEGORIES and player in ('A', 'B', 'C', 'D', 'NA'):
            derived[category][player] += 1
    declared = {}
    for line in COUNT_ROW.findall(text):
        fields=[item.strip() for item in line.split('|')]
        if fields:
            category=normalized(fields[0])
            valid = len(fields)==6 and all(re.fullmatch(r'[0-9]{1,6}', item) for item in fields[1:])
            values=tuple(map(int,fields[1:])) if valid else None
            declared[category]=values if category not in declared else None
    count_detail = {}
    for category in COUNT_CATEGORIES:
        expected = (sum(derived[category].values()), *(derived[category][role] for role in 'ABCD'))
        count_detail[category] = {'ledger_total_and_abcd': expected, 'declared': declared.get(category),
                                  'correct': declared.get(category) == expected}
    count_agreement = sum(row['correct'] for row in count_detail.values()) / len(COUNT_CATEGORIES)
    positions = {}
    for rid, sid, raw in POSITIONS.findall(text):
        key = int(rid), int(sid)
        if key in positions:
            positions[key] = {}
            continue
        positions[key] = {c: (float(x), float(y)) for c, x, y in POINT.findall(raw)}

    matched = (gold.keys() & rows.keys()) - duplicates
    rallies = {rid for rid, _ in gold}
    shot_f1 = 2 * len(matched) / (len(gold) + predicted_count)
    counts = Counter()
    eligible = Counter()
    rally_reasons = defaultdict(list)
    for key, g in gold.items():
        fields = rows[key] if key in matched else None
        for field, column in (("start", 6), ("end", 7)):
            expected = effective_frames(g, contact_by_id.get(f"R{key[0]}S{key[1]}"), frame_offset)[0 if field=="start" else 1]
            if fields and re.fullmatch(r"\d+", fields[column]):
                counts[field] += abs(int(fields[column]) - expected) <= 3
        hitter = next((c for c in "ABCD" if float(g[c]) == float(g["player"])), "")
        for name, expected, column in (("hitter", hitter, 3), ("type", g["ball_type"], 4), ("backhand", g["backhand"], 5)):
            if normalized(expected) not in ("", "na"):
                eligible[name] += 1
                counts[name] += bool(fields and normalized(fields[column]) == normalized(expected))
        for c in "ABCD":
            xy = tuple(float(g["player_" + c + "_" + axis]) for axis in "xy")
            if math.dist(xy, SOURCE_SENTINEL) < 1e-4:
                continue
            eligible[c] += 1
            point = positions.get(key, {}).get(c)
            counts[c] += bool(fields and point and math.dist(xy, point) <= 5)
        if g['lose_reason'].strip():
            rally_reasons[key[0]].append(bool(fields and normalized(fields[8]) == normalized(g['lose_reason'])))
    covered = {r for r, _ in matched}
    parts = {
        "reconstruction": 5 * len(covered) / len(rallies) + 20 * shot_f1,
        "time": 6 * (counts["start"] + counts["end"]) / len(gold),
        "attributes": sum(w * counts[k] / eligible[k] for k, w in (("hitter", 8), ("type", 8), ("backhand", 4))),
        "positions": sum(5 * counts[c] / eligible[c] for c in "ABCD"),
        "loss_reason": 5 * sum(all(entries) for entries in rally_reasons.values()) / len(rally_reasons),
    }
    return {"points": sum(parts.values()), "maximum": 82, "parts": parts,
            "matched": len(matched), "predicted": predicted_count, "gold": len(gold),
            "covered_rallies": len(covered), "duplicate_keys": len(duplicates), "shot_f1": shot_f1,
            "source_time_rows_consistent":timing_consistency,"count_agreement":count_agreement,"count_detail":count_detail,
            "label_status": "reviewed_contact_adjudication_applied" if contact_reference else "upstream_labels_without_final_contact_override",
            "time_adjudicated_without_exact_frame": [row["id"] for row in contact_by_id.values() if row.get("reference_contact_frame") is None and row.get("final_adjudication",{}).get("decision")=="accept"],
            "time_only_policy": "Nearest 30fps frame used as center of the existing +/-3-frame tolerance; not an independently adjudicated exact contact frame."}


def source_bound_review(source, truth):
    if not source.is_file() or not truth or truth.get("status") not in {"reviewed", "aligned_reviewed"}:
        return None
    with source.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != truth.get("source_sha256"):
            return None
    return truth


def review_points(truth, observations):
    """The host binds contact IDs and report review units before observing an answer."""
    if not truth or not isinstance(observations, dict):
        raise ValueError("Missing source-bound contact truth or answer-level audiovisual review.")
    expected = {"contact": truth["visible_contact_ids"], **truth["report_review_ids"]}
    weights = {"contact": 8, **REPORT_MAX}
    if expected.keys() != weights.keys() or observations.keys() != weights.keys():
        raise ValueError("Incomplete L2 contact/report review.")
    parts = {}
    for k, weight in weights.items():
        ids = expected[k]
        entries = observations[k]
        if not ids or len(ids) != len(set(ids)) or not isinstance(entries, dict) or set(ids) != entries.keys():
            raise ValueError("Unreviewed or duplicate L2 evidence for " + k)
        for row in entries.values():
            if not isinstance(row, dict) or type(row.get("value")) is not bool or not str(row.get("evidence") or "").strip():
                raise ValueError("Each L2 decision requires a boolean and cited evidence.")
        parts[k] = weight * sum(x["value"] for x in entries.values()) / len(ids)
    return parts
