"""Host-side scoring for Mandarin dubbing over Chinese Sign Language."""
from pathlib import Path
import argparse
import hashlib
import json
import os
import re
import shlex
import subprocess

import numpy as np
import jsonschema

ROOT = Path(__file__).resolve().parents[1]
MATERIALS = ROOT / "environment/materials"
TRUTH = ROOT / "tests/ground_truth"
FILES = ("dubbed.mkv", "reply.wav", "segments.json")
RATE = 48000
ENDPOINT_TOLERANCE = 7200  # 150 ms at 48 kHz, inclusive
POWER_FLOOR = 10**(-45/20)
PEAK_FLOOR = 10**(-32/20)
SILENCE_PEAK = 10**(-55/20)


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def hash_file(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def media(*args):
    return subprocess.check_output([str(x) for x in args], stderr=subprocess.PIPE, timeout=90)


def streams(path):
    raw = media("ffprobe", "-v", "error", "-show_streams", "-of", "json", path)
    return json.loads(raw)["streams"]


def audio(path):
    raw = media("ffmpeg", "-v", "error", "-nostdin", "-i", path, "-map", "0:a:0",
                "-c:a", "pcm_s16le", "-f", "s16le", "pipe:1")
    return np.frombuffer(raw, dtype="<i2").astype(np.int32)


def video_hash(path):
    return media("ffmpeg", "-v", "error", "-nostdin", "-i", path, "-map", "0:v:0",
                 "-c", "copy", "-f", "streamhash", "-hash", "sha256", "pipe:1").decode().strip()


def audio_clock_ok(path, first_video_time, expected_samples):
    raw = media("ffprobe", "-v", "error", "-select_streams", "a:0", "-show_packets",
                "-show_entries", "packet=pts_time,duration_time", "-of", "json", path)
    packets = json.loads(raw)["packets"]
    if not packets or any("pts_time" not in packet for packet in packets):
        return False
    timestamps = np.array([float(packet["pts_time"]) for packet in packets])
    if abs(timestamps[0] - first_video_time) > .0015 or np.any(np.diff(timestamps) <= 0):
        return False
    for previous, following in zip(packets, timestamps[1:]):
        if "duration_time" in previous and abs(
            float(previous["pts_time"]) + float(previous["duration_time"]) - following
        ) > .002:
            return False
    last = packets[-1]
    return ("duration_time" not in last or abs(
        timestamps[-1] + float(last["duration_time"]) - first_video_time - expected_samples / RATE
    ) <= .002)


def picture_clock(path):
    manifest = media("ffprobe", "-v", "error", "-select_streams", "v:0",
                     "-show_entries", "packet=pts,dts,duration", "-of", "json", path)
    return json.loads(manifest)["packets"]


def comparable(stream):
    # ffprobe may infer a different nominal rate on remux. Verify actual packet times below.
    return tuple(stream.get(k) for k in ("codec_name", "width", "height", "time_base",
                                         "start_pts", "pix_fmt"))


def pcm_spec(stream):
    return stream["codec_type"] == "audio" and stream.get("channels") == 1 and stream.get("sample_rate") == str(RATE)


def peak(values):
    return np.max(np.abs(values), initial=0) / 32768


MODEL = "gemini-helium"
POLICY = "gemini-helium-single-v1"

def unique_fields(pairs):
    data = {}
    for key, value in pairs:
        if key in data:
            raise ValueError("Duplicate field in review JSON")
        data[key] = value
    return data


def parse_review(text):
    data = json.loads(text, object_pairs_hook=unique_fields)
    json.dumps(data, allow_nan=False)
    if not isinstance(data, dict):
        raise ValueError("Expected a machine review object")
    return data


def check_profile(review):
    if (review.get("model") != MODEL or review.get("thinkingLevel") != "HIGH"
            or review.get("judge_policy") != POLICY
            or any(type(review.get(k)) is not int or review[k] != 1
                   for k in ("votes", "actual_votes"))
            or review.get("validation_only") is not (review.get("status") != "machine_benchmark")
            or review.get("formal_eligible") is not False
            or review.get("draft", False) is not False
            or review.get("reviewers", []) != []
            or review.get("finishReason", "STOP") != "STOP"
            or review.get("modelVersion", MODEL) != MODEL
            or type(review.get("temperature", 0)) not in (int, float)
            or review.get("temperature", 0) != 0
            or review.get("error") or review.get("evaluation_errors")
            or {"score", "total_score", "component_scores"} & review.keys()):
        raise ValueError("Expected a complete, scope-bound single Gemini HIGH receipt")


def invoke(command, request):
    argv = shlex.split(command)
    if not argv:
        raise ValueError("Empty judge command")
    try:
        proc = subprocess.run(argv, input=json.dumps(request, allow_nan=False),
                              capture_output=True, text=True, timeout=480, check=True)
    except (OSError, subprocess.SubprocessError) as exc:
        # Never include command arguments, credentials or gateway output in the report.
        raise ValueError("Judge command failed: " + type(exc).__name__) from None
    return parse_review(proc.stdout)


def review_binding(path):
    return {
        "sha256": {name: None if name == "segments.json" and not (path / name).exists()
                   else hash_file(path / name) for name in FILES},
        "source_sha256": hash_file(MATERIALS / "input/source.mkv"),
        "rubric_sha256": hash_file(ROOT / "tests/legacy_rubric.json"),
        "checklist_sha256": hash_file(ROOT / "tests/judge_prompts/checklist.json"),
        "truth_sha256": hash_file(TRUTH / "dialogue.json"),
    }


def checklist_for(rule):
    checklist = read(ROOT / "tests/judge_prompts/checklist.json")
    if (checklist.get("judge_model") != MODEL or checklist.get("thinking_level") != "HIGH"
            or type(checklist.get("votes")) is not int or checklist["votes"] != 1
            or len(rule["segments"]) != 20 or len(checklist["segments"]) != 20
            or len({row["id"] for row in rule["segments"]}) != 20):
        raise ValueError("Expected the active 20-turn one-vote checklist")
    for turn, prompt in zip(rule["segments"], checklist["segments"], strict=True):
        slots = turn["source"]["slots"]
        if (turn["id"] != prompt["id"] or not slots
                or len({s["id"] for s in slots}) != len(slots)
                or [(s["id"], s["meaning"], s["weight"]) for s in slots] !=
                   [(s["id"], s["meaning"], s["weight"]) for s in prompt["facts"]]):
            raise ValueError("Checklist does not match the registered dialogue")
    return checklist


def bind(path, value, rule):
    checklist = checklist_for(rule)
    command = os.getenv("OMNIALE_JUDGE_COMMAND")
    if value is None and not command:
        return None
    expected = review_binding(path)
    if value is not None:
        if value.resolve().is_relative_to(path.resolve()) or not value.is_file():
            raise ValueError("Expected a machine receipt outside the submission")
        review = parse_review(value.read_text(encoding="utf-8-sig"))
    else:
        if os.getenv("OMNIALE_JUDGE_MODEL", MODEL) != MODEL:
            raise ValueError("Unexpected judge model")
        review = invoke(command, dict(bindings=expected, submission=str(path.resolve()),
                                      task_directory=str(ROOT), model=MODEL, thinkingLevel="HIGH",
                                      temperature=0, votes=1, judge_policy=POLICY,
                                      checklist=checklist))
    check_profile(review)
    if (review.get("status") not in {"machine_validation", "development_author", "machine_benchmark"}
            or review.get("reviewers") != [] or review.get("human_reviewed") is not False):
        raise ValueError("Expected machine-only listening evidence")
    if any(review.get(k) != v for k, v in expected.items()) or review_binding(path) != expected:
        raise ValueError("Stale submission, source, rubric, checklist or truth binding")
    rows = review.get("segments")
    if not isinstance(rows, dict) or set(rows) != {s["id"] for s in rule["segments"]}:
        raise ValueError("Review requires one row per segment")
    for segment in rule["segments"]:
        row = rows[segment["id"]]
        if (not isinstance(row, dict) or set(row) != {"facts", "context", "intelligible"}
                or not isinstance(row["facts"], dict)
                or set(row["facts"]) != {s["id"] for s in segment["source"]["slots"]}):
            raise ValueError("Incomplete listening evidence for " + segment["id"])
        for answer in [row["context"], row["intelligible"], *row["facts"].values()]:
            bool_evidence(answer)
    return review


def bool_evidence(value):
    if not isinstance(value, dict) or set(value) != {"value", "evidence"} or type(value.get("value")) is not bool or not isinstance(value.get("evidence"), str) or not value["evidence"].strip():
        raise ValueError("Review criteria require a boolean and evidence from the actual audio.")
    return value["value"]


def outside_reply(samples, segment):
    """The published turn partitions assign each pre-roll/tail to exactly one reply."""
    left, start, end, right = (segment[k]*1600 for k in
        ("start_frame", "reply_start_frame", "reply_end_frame", "end_frame"))
    outside = np.concatenate((samples[left:start], samples[end:right])).astype(np.int32)
    count = int(np.count_nonzero(np.abs(outside) > SILENCE_PEAK*32768))
    return dict(outside_peak=float(peak(outside)), outside_samples_over_limit=count,
                outside_silent=count == 0)


def as_integer(value):
    if type(value) is int or (type(value) is float and value.is_integer()):
        return int(value)
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,16}", value.strip()):
        return int(value)
    return None


def annotation_fields(pairs):
    # Never silently choose between conflicting values for a field.
    row = {}
    for key, value in pairs:
        row[key] = None if key in row else value
    return row


def annotations(path, turns):
    """Map only unambiguous declarations; never use candidate text to score speech."""
    by_id, duplicate, ignored = {}, set(), 0
    known = {turn["id"] for turn in turns}
    status = "parsed"
    try:
        data = json.loads(path.read_bytes().decode("utf-8-sig"), object_pairs_hook=annotation_fields)
        rows = data.get("segments") if isinstance(data, dict) else data
        if not isinstance(rows, list):
            raise ValueError("Missing segments list")
    except FileNotFoundError:
        status, rows = "missing", []
    except (ValueError, RecursionError):
        status, rows = "invalid_json_or_structure", []
    for row in rows:
        key = row.get("id") if isinstance(row, dict) else None
        if isinstance(key, str):
            key = key.strip().upper().removeprefix("S")
        number = as_integer(key)
        sid = f"S{number:02d}" if number is not None and 1 <= number <= 20 else None
        if sid not in known:
            ignored += 1
            continue
        if sid in by_id:
            duplicate.add(sid)
        by_id[sid] = row
    ordered = [None if turn["id"] in duplicate else by_id.get(turn["id"]) for turn in turns]
    return ordered, dict(status=status, ignored_rows=ignored, duplicate_ids=sorted(duplicate),
                         missing_ids=sorted(known - by_id.keys()))


ENDPOINT_BANDS = ((ENDPOINT_TOLERANCE, 1.0), (14400, .75), (24000, .5), (48000, .25))


def endpoint_credit(errors):
    if errors is None:
        return 0.0
    return next((fraction for limit, fraction in ENDPOINT_BANDS if max(errors) <= limit), 0.0)


def measure_replies(segments, submitted, a):
    technical = {}
    for d, row in zip(segments, submitted, strict=True):
        t0, t1 = d["reply_start_frame"]*1600, d["reply_end_frame"]*1600
        row = row or {}
        start, end = (as_integer(row.get(key)) for key in ("start_sample", "end_sample"))
        text = row.get("spoken_zh")
        has_span = start is not None and end is not None and t0 <= start < end <= t1
        has_text = isinstance(text, str) and bool(text.strip())
        values = a[t0:t1]
        active = np.flatnonzero(np.abs(values) >= 328)
        duration = len(active)/RATE
        audible = bool(len(active)) and peak(values)>=PEAK_FLOOR and np.std(values)/32768>=POWER_FLOOR and duration>=.12
        clipped = np.count_nonzero(np.abs(values)>=32760)/len(values) > .001
        span = [t0 + int(active[0]), t0 + int(active[-1]) + 1] if len(active) else None
        errors = [abs(span[0] - start), abs(span[1] - end)] if span and has_span else None
        fraction = endpoint_credit(errors) if has_text else 0.0
        aligned = fraction == 1.0
        leakage = outside_reply(a, d)
        audio_ok = bool(audible and not clipped and leakage["outside_silent"])
        # The level/length targets govern technical quality, not recognition of spoken facts.
        signal = bool(peak(values) > SILENCE_PEAK and np.ptp(values) > 0)
        technical[d["id"]] = dict(window=[t0,t1], active_span=span, endpoint_error_samples=errors,
            declared_span=[start, end] if has_span else None, has_text=has_text,
            declared_full_window=[start, end] == [t0, t1], endpoint_fraction=fraction,
            signal=signal, audible=bool(audible), aligned=aligned, unclipped=not clipped,
            audio_ok=audio_ok, eligible=audio_ok and aligned, **leakage)
    return technical


def components(detail, fact, context, clear):
    # No credit for technical polish, context or clarity without same-turn signed facts.
    fraction = fact if detail["signal"] else 0.0
    return dict(sign=3.5*fraction, context=.5*fraction*context, clarity=.5*fraction*clear,
                audio=.25*fraction*detail["audio_ok"], endpoints=.25*fraction*detail["endpoint_fraction"])


def score_replies(segments, technical, signer_points, context_points, clarity_points):
    for segment, fact, context, clear in zip(segments, signer_points, context_points, clarity_points, strict=True):
        detail = technical[segment["id"]]
        awards = components(detail, fact, context, clear)
        deductions = [code for key, code in (("audible", "audio_level_or_duration"),
                      ("unclipped", "clipped"), ("outside_silent", "outside_reply_audio")) if not detail[key]]
        if not detail["aligned"]:
            deductions.append("endpoint_mismatch" if detail["endpoint_error_samples"] and detail["has_text"]
                              else "missing_or_invalid_annotation_or_span")
        if not context:
            deductions.append("context_incorrect")
        if not clear:
            deductions.append("unintelligible")
        if fact < 1:
            deductions.append("missing_facts")
        zero = ["no_signal"] if not detail["signal"] else ([] if fact else ["no_correct_fact"])
        detail.update(sign_fraction=fact, context=context, intelligible=clear, deductions=deductions,
                      zero_reasons=zero, component_points=awards, points=sum(awards.values()))
    return sum(technical[segment["id"]]["points"] for segment in segments)


def evaluate(sub, review_path, *, preflight=False):
    rule = read(TRUTH / "dialogue.json")
    result = dict(task_id=rule["task_id"], scoring_revision="per-turn-components-v3", version="csl-mandarin-context-v5-kokoro", score=None, passed=None,
                  development_passed=None, formal_eligible=False, hard_checks=[], objective_metrics={})
    def gate(name, condition):
        result["hard_checks"].append({"id": name, "passed": bool(condition)})
        return condition
    def stop(status, passed=None):
        result.update(status=status, passed=passed)
        return result

    sidecar = sub / "segments.json"
    if not gate("required_regular_files", sub.is_dir() and not sub.is_symlink() and
                not sidecar.is_symlink() and (not sidecar.exists() or sidecar.is_file()) and
                all((sub / name).is_file() and not (sub/name).is_symlink() and (sub/name).stat().st_size
                    for name in ("dubbed.mkv", "reply.wav"))):
        return stop("hard_gate_failed",False)

    source = MATERIALS / "input/source.mkv"
    try:
        schema = read(MATERIALS/"output_schema.json")
        jsonschema.validators.validator_for(schema).check_schema(schema)
        reference_video = next(s for s in streams(source) if s["codec_type"] == "video")
        source_hash = video_hash(source)
        source_clock = picture_clock(source)
        first_video_time = float(reference_video.get("start_time", 0))
    except (OSError, ValueError, StopIteration, subprocess.SubprocessError, jsonschema.SchemaError) as exc:
        result["error"] = str(exc)
        return stop("infrastructure_error")
    try:
        submitted, annotation_report = annotations(sidecar, rule["segments"])
        result["objective_metrics"]["annotations"] = annotation_report
        v = streams(sub/"dubbed.mkv")
        w = streams(sub/"reply.wav")
        videos = [s for s in v if s["codec_type"] == "video"]
        audios = [s for s in v if s["codec_type"] == "audio"]
        specs = (len(v) == 2 and len(videos) == len(audios) == len(w) == 1
                 and pcm_spec(w[0]) and w[0]["codec_name"] == "pcm_s16le"
                 and pcm_spec(audios[0]) and audios[0]["codec_name"] in ("flac","pcm_s16le")
                 and comparable(videos[0]) == comparable(reference_video))
        if not gate("media_specs", specs):
            return stop("hard_gate_failed",False)
        identical = (video_hash(sub/"dubbed.mkv") == source_hash
                     and picture_clock(sub/"dubbed.mkv") == source_clock)
        if not gate("original_video_stream", identical):
            return stop("hard_gate_failed",False)
        a, dubbed = audio(sub/"reply.wav"), audio(sub/"dubbed.mkv")
        expected_length = rule["frame_count"]*1600
        if not gate("sample_count", len(a)==len(dubbed)==expected_length):
            return stop("hard_gate_failed",False)
        if not gate("dubbed_audio_timeline", audio_clock_ok(sub/"dubbed.mkv",first_video_time,expected_length)):
            return stop("hard_gate_failed",False)
        if not gate("dubbed_audio_matches_reply", np.array_equal(dubbed, a)):
            return stop("hard_gate_failed",False)

        technical = measure_replies(rule["segments"], submitted, a)
        q_timing = sum(x["eligible"] for x in technical.values())/len(technical)
        result["objective_metrics"].update(segments=technical, Q_timing=q_timing,
            endpoint_tolerance_samples=ENDPOINT_TOLERANCE,
            full_window_endpoint_mismatches=[key for key, row in technical.items()
                if row["declared_full_window"] and row["endpoint_error_samples"]
                and max(row["endpoint_error_samples"]) > ENDPOINT_TOLERANCE],
            reply_outside_window_peak=max(row["outside_peak"] for row in technical.values()),
            leaking_segments=[key for key, row in technical.items() if not row["outside_silent"]])
        if not gate("audible_reply", any(row["signal"] for row in technical.values())):
            return stop("hard_gate_failed",False)
    except subprocess.CalledProcessError as exc:
        # A killed process or unavailable codec is not evidence of a bad submission.
        if exc.returncode > 0 and b"Invalid data found when processing input" in (exc.stderr or b""):
            gate("decodable_media", False)
            return stop("hard_gate_failed", False)
        result["error"] = "Media tool failed without confirmed input error"
        return stop("infrastructure_error")
    except (OSError, subprocess.TimeoutExpired, KeyError, IndexError, TypeError, ValueError) as exc:
        result["error"] = str(exc)[:700]
        return stop("infrastructure_error")

    try:
        if preflight:
            if review_path is not None:
                raise ValueError("Preflight cannot consume a review")
            checklist_for(rule)
            ceiling = sum(sum(components(row, 1, True, True).values()) for row in technical.values())
            result.update(minimum_possible_score=0, maximum_possible_score=round(ceiling,5))
            return stop("objective_only")
        review = bind(sub, review_path, rule)
        if review is None:
            raise ValueError("Missing bound review; run the host judge or supply --review")
        signer_points, clarity_points, context_points = [], [], []
        for d in rule["segments"]:
            row = review["segments"][d["id"]]
            fact = row["facts"]
            if set(fact) != {x["id"] for x in d["source"]["slots"]}:
                raise ValueError("Missing or unexpected sign-language fact in "+d["id"])
            heard = technical[d["id"]]["signal"]
            clear = bool_evidence(row["intelligible"])
            facts = [(x["weight"], bool_evidence(fact[x["id"]])) for x in d["source"]["slots"]]
            context_points.append(bool_evidence(row["context"]) and heard)
            clarity_points.append(heard and clear)
            signer_points.append(sum(weight*value for weight,value in facts)/sum(weight for weight,_ in facts) if heard else 0.0)
    except (KeyError, TypeError, ValueError, OSError, AttributeError) as exc:
        result["review_error"] = str(exc)[:600]
        result["error"] = result["review_error"]
        return stop("infrastructure_error")

    signs = 100 * sum(signer_points)/len(signer_points)
    q_clear = sum(clarity_points)/len(clarity_points)
    q_context = sum(context_points) / len(context_points)
    score = score_replies(rule["segments"], technical, signer_points, context_points, clarity_points)
    result["component_points"] = {
        key: round(sum(row["component_points"][key] for row in technical.values()), 5)
        for key in ("sign", "context", "clarity", "audio", "endpoints")}
    cuts = read(ROOT/"tests/legacy_rubric.json")["development_pass"]
    passed = all(value >= cuts[name]-1e-8 for name,value in
                 (("Q_context",q_context),("score",score),("sign_points",signs),("Q_clear",q_clear),("Q_timing",q_timing)))
    result.update(score=round(score,5), content_points=round(signs,5), sign_points=round(signs,5),
        Q_context=q_context, Q_clear=q_clear, Q_timing=q_timing, development_passed=passed,
        review_status=review["status"])
    benchmark = review["status"] == "machine_benchmark"
    result.update(validation_only=not benchmark, formal_eligible=False, judge_policy=POLICY,
                  review_source="model_and_host_measurements", actual_votes=1, model=MODEL,
                  thinkingLevel="HIGH", judge_results=review["segments"])
    return stop("completed" if benchmark else "development_scored")


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("submission",type=Path)
    cli.add_argument("--review", type=Path, help="External single-pass Gemini listening receipt")
    cli.add_argument("--output",type=Path,default=Path("eval_result.json"))
    cli.add_argument("--preflight-only", action="store_true")
    args = cli.parse_args()
    if args.output.resolve().is_relative_to(args.submission.resolve()):
        cli.error("Write the evaluation outside the candidate submission.")
    result = evaluate(args.submission,args.review,preflight=args.preflight_only)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+"\n")
    print(result["status"],result["score"],result["development_passed"])
