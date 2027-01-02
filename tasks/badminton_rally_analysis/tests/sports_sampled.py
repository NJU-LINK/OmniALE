"""Host-only scoring policy for case 03; use the official task wrapper."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock
from datetime import datetime, timezone
import hashlib
import json
import math
import re
import tempfile

import fitz
from auto_score_evidence import clip, frame
from audio_events import read_candidate, candidate_events, measure, timed_pairs
from sports_report import fit_inline, inspect_report, tactical_passages

POLICY = "sports-sampled-av-v3"
VISUAL = {"contact": 8, "source_frame": 3, "position_diagram": 3}
CLAIMS = ("claim-1", "claim-2")
EXPECTED_BATCHES = [(game, segment) for game in (1, 2) for segment in (1, 2, 3)]


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def fingerprint(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False,
                                    allow_nan=False).encode()).hexdigest()


def sample_batches(tests):
    ground = tests / "ground_truth"
    truth_path = ground / "contact.reviewed.json"
    label_path = ground / "source_labels/upstream_shots.json"
    truth = read(truth_path)
    sample = read(ground / "sampled_visual_review.json")
    if (sample["policy"] != "sports-sampled-v2"
            or sample.get("review_status") not in {None, "independently_verified", "reviewed"}
            or sample["contact_truth_sha256"] != sha(truth_path)
            or truth["upstream_labels_sha256"] != sha(label_path)
            or truth["status"] not in {"reviewed", "aligned_reviewed"}):
        raise ValueError("Sample, reviewed contact, and upstream label bindings must match")
    visible = set(truth["visible_contact_ids"]).intersection(
        truth["report_review_ids"]["source_frame"], truth["report_review_ids"]["position_diagram"])
    contacts = {row["id"]: row for row in truth["contacts"]}
    labels = {f"R{r['rally_id']}S{r['shot_num']}": r for r in read(label_path)}
    batches = sample["batches"]
    if [(row["game"], row["segment"]) for row in batches] != EXPECTED_BATCHES:
        raise ValueError("Expected three sample strata for each of the two games")
    rallies_used = set()
    for batch in batches:
        rallies = list(range(1, 36) if batch["game"] == 1 else range(36, 73))
        j = batch["segment"] - 1
        stratum = rallies[j * len(rallies) // 3:(j + 1) * len(rallies) // 3]
        hard = False
        if len(batch["ids"]) != 4:
            raise ValueError("Expected four shots in each sample stratum")
        for key in batch["ids"]:
            if key not in visible or key not in labels:
                raise ValueError("Sample must use reviewed visible shots")
            row = contacts[key]
            rally = row["rally_id"]
            if not row["visible"] or rally not in stratum or rally in rallies_used:
                raise ValueError("Sample shot must be visible and its rally unique and in its stratum")
            contact_time(row)
            rallies_used.add(rally)
            label = labels[key]
            hard |= label["ball_type"] in {"net shot", "drive", "push"} and (
                0 < int(label["end_frame_num"]) - int(label["start_frame_num"]) <= 24)
        if not hard:
            raise ValueError("Each sample stratum must contain a short close-contact shot")
    return [b["ids"] for b in batches], contacts


def contact_time(row):
    precise = row.get("reference_contact_frame")
    second = precise / 30 if type(precise) is int else row.get("reference_contact_seconds")
    if type(second) not in (int, float) or not math.isfinite(second) or second < 0:
        raise ValueError("Invalid reviewed contact timestamp")
    return second


def image_region(doc, info, path):
    page = doc[info["page"] - 1]
    bounds = fitz.Rect(info["region"]) & page.rect
    if bounds.is_empty:
        raise ValueError("Empty rendered evidence region")
    scale = min(1.7, 1800 / max(bounds.width, bounds.height))
    page.get_pixmap(clip=bounds, matrix=fitz.Matrix(scale, scale), alpha=False).save(path)
    return path


def shot_evidence(doc, ids, entries, contacts, source, work):
    units, media, local = {}, [], {}
    for shot in ids:
        entry = entries.get(shot, {})
        sec = contact_time(contacts[shot])
        page = entry.get("page")
        for category in VISUAL:
            key = f"{category}:{shot}"
            available = bool(entry) if category == "contact" else entry.get(
                "contact_available" if category == "source_frame" else "diagram_available")
            if not available:
                reason = ("repeated image" if category == "source_frame" and entry.get("repeated_contact")
                          else "missing or duplicate required report evidence")
                local[key] = {"value": 0, "citation": f"p{page}" if page else "missing", "reason": reason}
            else:
                units[key] = {"shot_id": shot, "page": page, "candidate_row": entry["row"],
                              "candidate_pos": entry["position"], "source_seconds": sec,
                              "allowed_citations": [f"p{page}"], "category": category}
        if any(unit["shot_id"] == shot for unit in units.values()):
            media.append((f"{shot} | candidate PDF p{page}", image_region(doc, entry, work / f"{shot}.jpg")))
            for index in (-1, 0, 1):
                ts = max(0, sec + index / 30)
                media.append((f"{shot} | organizer frame {ts:.6f}s", frame(
                    source, work / f"{shot}-{index}.jpg", ts)))
    return units, media, local


def tactics_evidence(doc, pages, contacts, source, work):
    by_rally = defaultdict(list)
    for row in contacts.values():
        by_rally[row["rally_id"]].append(contact_time(row))
    # Ignore shot captions and repeated ledger headers. The prompt asks
    # for the first two observations, not a video for every appendix ID.
    passages = []
    for passage in tactical_passages(pages):
        if passage not in passages:
            passages.append(passage)
        if len(passages) == len(CLAIMS):
            break
    if not passages:
        return {}, [], {key: {"value": 0, "citation": "missing", "reason": "no searchable rally citation"}
                        for key in CLAIMS}
    units, media = {}, []
    for number in sorted({p["page"] for p in passages}):
        info = {"page": number, "region": tuple(doc[number - 1].rect)}
        media.append((f"Candidate analysis p{number}", image_region(doc, info, work / f"tactic-p{number}.jpg")))
    rallies = sorted({r for passage in passages for r in passage["rallies"] if r in by_rally})
    for rally in rallies:
        times = sorted(by_rally[rally])
        first, last = max(0, times[0] - .5), times[-1] + .8
        media.append((f"Organizer rally R{rally}, {first:.3f}–{last:.3f}s", clip(
            source, work / f"tactic-r{rally}.mp4", first, last, sound=False)))
    for key in CLAIMS:
        units[key] = {"category": "tactical_evidence", "passages": passages,
                      "allowed_citations": sorted({f"p{p['page']}" for p in passages}),
                      "rallies_with_source": rallies}
    return units, media, {}


def validate(response, units):
    if not isinstance(response, dict) or set(response) != {"decisions"}:
        raise ValueError("Expected exactly the decisions envelope")
    rows = response["decisions"]
    if not isinstance(rows, dict) or rows.keys() != units.keys():
        raise ValueError("Missing or unexpected sampled decision IDs")
    for key, row in rows.items():
        unit = units[key]
        if (not isinstance(row, dict) or row.keys() != {"value", "citation", "reason"}
                or type(row["value"]) is not int or row["value"] not in (0, 1)
                or row["citation"] not in unit["allowed_citations"]
                or not isinstance(row["reason"], str) or not row["reason"].strip()
                or len(row["reason"]) > 1200):
            raise ValueError(f"Malformed or unbound sampled decision: {key}")
        if unit["category"] == "tactical_evidence" and row["value"]:
            supported = {r for p in unit["passages"] if f"p{p['page']}" == row["citation"]
                         for r in p["rallies"] if r in unit["rallies_with_source"]}
            cited = {int(r) for r in re.findall(r"(?<![A-Za-z0-9_])R(\d+)(?![A-Za-z0-9_])", row["reason"])}
            if not cited.intersection(supported):
                raise ValueError(f"Positive tactic lacks a source-backed rally citation: {key}")
    return rows


def review_batch(batch_path, protocol, units, media, binding, *, decide, write, validator=validate):
    prompt = (protocol + "\nUse short reasons. Return every one of these exact IDs once: "
              + json.dumps(list(units)) + "\nEvaluator evidence bindings as JSON:\n"
              + json.dumps(units, ensure_ascii=False))
    media, _ = fit_inline(prompt, media)
    media_hashes = [{"label": label, "sha256": sha(path)} for label, path in media]
    bound = {"run": fingerprint(binding), "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
             "evidence": media_hashes, "units": list(units)}
    if batch_path.is_file():
        try:
            archived = read(batch_path)
            if archived["binding"] == bound and fingerprint(archived["response"]) == archived["response_sha256"]:
                return validator(archived["response"], units), True
        except (OSError, KeyError, TypeError, ValueError):
            pass
    try:
        response = decide(prompt, media, binding)
    except Exception as exc:
        # SDK exceptions may carry private request data or provider bodies.
        raise RuntimeError(f"Judge request or response failed ({type(exc).__name__})") from None
    verified = validator(response, units)
    write(batch_path, {"binding": bound, "response": response, "response_sha256": fingerprint(response),
                       "completed_utc": datetime.now(timezone.utc).isoformat()})
    return verified, False


def audio_review_inputs(sub, tests):
    refs = read(tests / "ground_truth/audio_events.reviewed.json")["events"]
    settings = read(tests / "legacy_rubric.json")["layers"]["L1"]["audio_events"]
    events, _ = candidate_events(read_candidate(sub / 'audio_events.json'),
                                 read(tests.parent / 'environment/materials/audio_events.schema.json'),
                                 *settings['window_s'])
    by_ref = defaultdict(dict)
    for p, g in timed_pairs(events, refs, settings):
        by_ref[g][str(p + 1)] = events[p]
    units = {str(g + 1): {"reference": refs[g], "candidates": candidates}
             for g, candidates in by_ref.items()}
    return events, refs, settings, units


def validate_audio(response, units):
    if not isinstance(response, dict) or response.keys() != {"audio"}:
        raise ValueError("Expected exactly the audio envelope")
    rows = response["audio"]
    if not isinstance(rows, dict) or rows.keys() != units.keys():
        raise ValueError("Missing or unexpected audio reference IDs")
    for key, row in rows.items():
        if (not isinstance(row, dict) or row.keys() != {"same_event", "same_source", "reason"}
                or not isinstance(row["reason"], str) or not row["reason"].strip()
                or len(row["reason"]) > 1200):
            raise ValueError(f"Malformed audio judgment: {key}")
        for field in ("same_event", "same_source"):
            ids = row[field]
            if (not isinstance(ids, list) or any(type(i) is not str for i in ids)
                    or len(set(ids)) != len(ids) or not set(ids) <= units[key]["candidates"].keys()):
                raise ValueError(f"Unbound or duplicate audio candidate ID: {key}")
        if not set(row["same_source"]) <= set(row["same_event"]):
            raise ValueError(f"Audio source judgment must refer to the same event: {key}")
    return rows


def finalize_score(initial, visual, tactics, coverage):
    objective = initial["objective_metrics"]
    shares = {name: sum(row["value"] for key, row in visual.items() if key.startswith(name + ":")) / 24
              for name in VISUAL}
    if coverage["shots_expected"] <= 0:
        raise ValueError("No frozen shot coverage denominator")
    shares["source_frame"] = min(shares["source_frame"], coverage["usable_contact_images"] / coverage["shots_expected"])
    shares["position_diagram"] = min(shares["position_diagram"], coverage["usable_diagrams"] / coverage["shots_expected"])
    detail = {key: VISUAL[key] * fraction for key, fraction in shares.items()}
    detail["counts"] = 2 * objective["shot_appendix"]["count_agreement"]
    detail["tactical_evidence"] = sum(tactics[key]["value"] for key in CLAIMS)
    total = .9 * (objective["shot_appendix"]["points"] + sum(detail.values())) + objective["audio_events"]["points"]
    if not math.isfinite(total) or not 0 <= total <= 100:
        raise ValueError("Invalid sports total")
    objective["scoring_layers"].update(contact_points=detail["contact"],
        report_points=sum(detail.values()) - detail["contact"], details=detail)
    return dict(initial, status="completed", score=total, unresolved=[])


def score(task, sub, out, initial, binding, *, decide, write, stats):
    tests = task / "tests"
    batches, contacts = sample_batches(tests)
    protocol_cfg = read(tests / "judge_prompts/checklist.json")
    if (protocol_cfg["policy"] != POLICY or protocol_cfg["visual_categories"] != list(VISUAL)
            or protocol_cfg["max_requests_per_attempt"] != len(EXPECTED_BATCHES) + 2):
        raise ValueError("Wrong sampled review checklist")
    source = task / "environment/materials/match.mp4"
    cache = out / POLICY
    cache.mkdir(exist_ok=True)
    if cache.is_symlink():
        raise ValueError("Review receipt directory must belong to the evaluator")
    visual = {}
    failures = {}
    stats.update(audio_groups=0, audio_pairs=0)
    audio_rows, tactics, pending = {}, {}, {}
    counter = Lock()

    def counted(*args):
        with counter:
            stats["requests"] += 1
        return decide(*args)

    with (tempfile.TemporaryDirectory(prefix="evidence-", dir=cache) as work_name,
          fitz.open(sub / "match_report.pdf") as doc,
          ThreadPoolExecutor(max_workers=protocol_cfg["max_requests_per_attempt"]) as pool):
        work = Path(work_name)
        entries, coverage, pages = inspect_report(doc, set(contacts))
        initial["objective_metrics"]["report_evidence_coverage"] = coverage
        # Keep all MuPDF work serial. Only disjoint, self-contained requests
        # run concurrently. Each worker validates and saves its own receipt.
        for batch_index, ids in enumerate([*batches, None], 1):
            batch = f"batch-{batch_index:02d}"
            try:
                if ids is None:
                    units, media, local = tactics_evidence(doc, pages, contacts, source, work)
                else:
                    units, media, local = shot_evidence(doc, ids, entries, contacts, source, work)
                target = visual if ids is not None else tactics
                target.update(local)
                if units:
                    future = pool.submit(review_batch, cache / (batch + ".json"), protocol_cfg["prompt"],
                                         units, media, binding, decide=counted, write=write)
                    pending[batch] = future, target
            except Exception as exc:
                failures[batch] = f"{type(exc).__name__}: {exc}"
        try:
            events, refs, settings, units = audio_review_inputs(sub, tests)
            stats["audio_pairs"] = sum(len(unit["candidates"]) for unit in units.values())
            if units:
                start, end = settings["window_s"]
                audio = clip(source, work / "original-audio.m4a", start, end, picture=False)
                media = [(f"Original broadcast audio, absolute seconds {start}–{end}", audio)]
                future = pool.submit(review_batch, cache / "audio.json", protocol_cfg["audio_prompt"],
                                     units, media, binding, decide=counted, write=write, validator=validate_audio)
                pending["audio"] = future, audio_rows
        except Exception as exc:
            failures["audio"] = f"{type(exc).__name__}: {exc}"
        for batch, (future, target) in pending.items():
            try:
                judged, reused = future.result()
                stats["reused_batches"] += int(reused)
                stats["audio_groups" if batch == "audio" else "vlm_decisions"] += len(judged)
                target.update(judged)
            except Exception as exc:
                failures[batch] = f"{type(exc).__name__}: {exc}"
        if "audio" in failures:
            initial["objective_metrics"]["audio_events"]["semantic_review"] = "pending"
        else:
            matches = {(int(p) - 1, int(g) - 1): p in row["same_source"]
                       for g, row in audio_rows.items() for p in row["same_event"]}
            provisional = initial["objective_metrics"]["audio_events"]
            initial["objective_metrics"]["audio_events"] = {
                **provisional, **measure(events, refs, settings, adjudicated=matches),
                "semantic_review": "validated" if units else "no_eligible_pairs"}
        write(cache / "progress.json", {"policy": POLICY, **stats, "failed_or_pending_batches": failures})
    if failures:
        return dict(initial, status="infrastructure_error", score=None, retryable=True,
                    pending_review_batches=failures)
    if set(visual) != {f"{kind}:{sid}" for ids in batches for sid in ids for kind in VISUAL} or set(tactics) != set(CLAIMS):
        raise ValueError("Incomplete sampled visual or tactical evidence")
    write(out / "content_review.json", {"binding": binding, "visual": visual, "tactical": tactics, "audio": audio_rows,
                                       "report_evidence_coverage": coverage})
    return finalize_score(initial, visual, tactics, coverage)
