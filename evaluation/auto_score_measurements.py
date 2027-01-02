"""Host measurements for the automatic audio and video scoring paths."""

import itertools
import json
import math
import os
import re
import statistics
import subprocess
from pathlib import Path


class DeliveryFailure(ValueError):
    """An observed candidate contract failure."""


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def row(value, evidence):
    return {"value": bool(value), "evidence": str(evidence)}


class MediaMeasurementError(RuntimeError):
    """Record the exact operation and bounded diagnostics of a failed probe."""

    def __init__(self, operation, path, exc):
        stderr = exc.stderr or ""
        if isinstance(stderr, bytes):
            stderr = stderr.decode("utf-8", errors="replace")
        self.details = {"operation": operation, "file": Path(path).name,
                        "returncode": getattr(exc, "returncode", None),
                        "timeout_seconds": getattr(exc, "timeout", None),
                        "stderr": stderr.strip()[-2000:]}
        super().__init__(f"{operation} failed for {Path(path).name}")


def run_media(operation, path, command, *, timeout, **options):
    try:
        return subprocess.run(command, capture_output=True, check=True, timeout=timeout, **options)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        raise MediaMeasurementError(operation, path, exc) from exc


def ffmpeg(path, *options, timeout=240):
    return run_media("ffmpeg_decode", path,
                     ["ffmpeg", "-nostdin", "-v", "error", "-threads", "2", "-i", str(path), *options],
                     timeout=timeout).stdout


def metadata(path):
    return json.loads(run_media("ffprobe_metadata", path, [
        "ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)
    ], timeout=60).stdout)


def audio(path, *filters, rate=None):
    import numpy as np

    raw = ffmpeg(path, "-map", "0:a:0", *filters, *(("-ar", str(rate)) if rate else ()),
                 "-f", "f32le", "-")
    result = np.frombuffer(raw, "<f4")
    if not len(result) or not np.isfinite(result).all():
        raise ValueError(f"Invalid decoded audio: {path.name}")
    return result


def relative_error(actual, expected):
    import numpy as np

    if actual.shape != expected.shape or not actual.size:
        return math.inf
    delta = actual - expected
    return float(np.sqrt(np.dot(delta, delta) / max(np.dot(expected, expected), 1e-12)))


def video(path, fps, width=160, height=90):
    import numpy as np

    raw = ffmpeg(path, "-map", "0:v:0", "-an", "-vf",
                 f"fps={fps},scale={width}:{height},format=gray", "-f", "rawvideo", "-")
    result = np.frombuffer(raw, "uint8").reshape(-1, width * height)
    if not len(result):
        raise ValueError(f"Invalid decoded video: {path.name}")
    return result


def image_error(a, b):
    import numpy as np

    if a.shape != b.shape:
        return math.inf
    return float(np.abs(a.astype("float32") - b).mean())


def animation(task, sub, initial, archive):
    """Inspect delivered evidence only. No imports from the candidate workspace."""
    import numpy as np
    from pulse_comparison import compare
    from static_project import inspect_project
    from batch_auto_score import digest, write

    expected = read(task / "tests/legacy_rubric.json")["strict_grader_sha256"]
    if digest(task / "tests/strict_grade.py") != expected:
        raise ValueError("Strict grader revision differs from rubric")
    stage = task / "stage2_release/input"
    metrics = initial["objective_metrics"]
    available = metrics["available"]
    control_path = None
    pulse = {"reason": "Missing or invalid revision or pulse-off video"}
    if available["revision"] and available["pulse_off"]:
        off = sub / "diagnostics/pulse_off.mp4"
        pulse, frames = compare(sub / "revision.mp4", off, metrics["organizer_envelope"])
        write(archive / "pulse-frames.json", frames)
        if pulse["reason"] == "paired":
            control_path = off
    write(archive / "pulse.json", pulse)
    metrics["pulse_comparison"] = pulse
    by_id = {x["id"]: x for x in initial["objective_metrics"]["delivery_checks"]}
    track = by_id["revision_track_integrity"]
    detail = track["detail"]
    control = initial["objective_metrics"]["objective_control_measurements"]
    src = audio(stage / "brand_B_10s.wav")
    dst = audio(sub / "revision.mp4") if available["audio"] else np.zeros(1)
    values = {
        "07-audio-1": row(track["passed"], detail),
        "07-A_analysis-2-1": row(by_id["control_csv_format"]["passed"] and control["control_mean_absolute_error"] <= .05, control),
        "07-A_track-1-1": row(detail["correlation"] >= .90, detail),
        "07-A_track-1-2": row(abs(detail["gain_db"]) <= .5, detail),
        "07-A_track-2-1": row(detail["correlation"] >= .90, "Unshifted PCM correlation: " + str(detail["correlation"])),
        "07-A_track-2-2": row(detail["correlation"] >= .90 and len(src) <= len(dst) <= len(src)+2048, detail),
        "07-A_track-2-3": row(len(src) <= len(dst) <= len(src)+2048,
                               f"Source/output interleaved samples {len(src)}/{len(dst)}"),
        "07-A_track-2-4": row(np.max(np.abs(dst)) <= 1.0, f"PCM peak {np.max(np.abs(dst)):.6f}"),
    }
    static, excerpts = inspect_project(sub, available, by_id["control_csv_format"]["passed"])
    write(archive / "static-project.json", dict(checks=static, excerpts=excerpts))
    for key, result in static.items():
        if key in ("07-ENG-2-1", "07-ENG-4-1") and result["value"]:
            continue  # Judge inspects mode dispatch and config use in source, without executing it.
        values[key] = result
    values.update({f"07-A_analysis-peak-{key}": row(gap <= .0100001, f"Peak offset {gap:.6f}s")
                   for key, gap in control["peak_error_seconds"].items()})
    if not available["audio"]:
        for key in values:
            if key.startswith("07-A_track"):
                values[key] = row(False, "Required soundtrack unavailable")
    for item in read(task / "tests/judge_prompts/checklist.json")["items"]:
        group = item.get("score_group")
        if group == "A_pulse" and not control_path:
            values[item["id"]] = row(False, pulse["reason"])
        if not available["revision"] and (group in ("V_text", "V_material", "V_local", "A_events")
                                         or item["id"] == "07-visual-1"):
            values[item["id"]] = row(False, "Revision unavailable")
    return values, control_path


def loudness(path):
    proc = run_media("ffmpeg_loudness", path, [
        "ffmpeg", "-nostdin", "-hide_banner", "-i", str(path), "-vn", "-af",
        "loudnorm=print_format=json", "-f", "null", "-"
    ], timeout=300, text=True, encoding="utf-8", errors="replace")
    matches = re.findall(r"\{[^{}]*\"input_i\"[^{}]*\}", proc.stderr, flags=re.S)
    if not matches:
        raise ValueError(f"FFmpeg returned no loudness result for {path.name}")
    info = json.loads(matches[-1])
    return float(info["input_i"]), float(info["input_tp"])


def parse_subtitles(path, ass=False):
    def timecode(value):
        h, m, s = value.strip().replace(",", ".").split(":")
        return 3600 * int(h) + 60 * int(m) + float(s)
    text = path.read_text(encoding="utf-8-sig")
    if ass:
        for line in text.splitlines():
            if line.startswith("Dialogue:"):
                f = line.split(",", 9)
                if len(f) == 10:
                    yield timecode(f[1]), timecode(f[2]), f[3], f[4], re.split(r"\\[Nn]", f[9])
    else:
        for block in re.split(r"\n\s*\n", text.strip()):
            f = block.splitlines()
            for i, line in enumerate(f):
                if "-->" in line:
                    a, b = line.split("-->", 1)
                    yield timecode(a), timecode(b.split()[0]), "", "", f[i+1:]
                    break


def plain(lines):
    text = re.sub(r"\{[^}]*\}|<[^>]*>", "", "".join(lines))
    return "".join(text.split()).casefold()


def subtitle_metrics(sub, source_code, plan, duration):
    a = list(parse_subtitles(sub / "bilingual.ass", ass=True))
    zh = list(parse_subtitles(sub / "subtitles_zh.srt"))
    orig = list(parse_subtitles(sub / f"subtitles_{source_code}.srt"))
    routes = {"zh": zh, source_code: orig}
    groups = {key: [r for r in a if r[2].casefold() == key] for key in routes}

    def equivalent(left, right):
        matched = 0
        for start, end, _, _, lines in left:
            hit = max((max(0, min(end, r[1]) - max(start, r[0]))
                       for r in right if plain(lines) == plain(r[4])), default=0)
            matched += hit
        return matched / max(sum(max(0, y - x) for x, y, *_ in left), .0001)

    timing = all(0 <= start < end <= duration + .08 and .199 <= end-start <= 7.001
                 for start, end, *_ in a)
    equivalence = all(equivalent(routes[k], groups[k]) >= .98 and equivalent(groups[k], routes[k]) >= .98
                      for k in routes)
    expected = [r for r in plan if r["type"] in ("speech", "screen_text")]
    def aligned_text(event, cue, language):
        text = plain([event["zh_text" if language == "zh" else "source_text"]])
        actual = plain(cue[4])
        return (text and actual and (text in actual or actual in text)
                and event["start"] < cue[1] and event["end"] > cue[0]
                and (event["type"] == "screen_text" or event["speaker_id"] == cue[3]))
    agreement = True
    for key, cues in groups.items():
        recall = sum(any(aligned_text(e, cue, key) for cue in cues) for e in expected)
        precision = sum(any(aligned_text(e, cue, key) for e in expected) for cue in cues)
        agreement &= bool(cues and expected and recall / len(expected) >= .95 and precision / len(cues) >= .95)
    layout = bool(a) and all(
        style.casefold() in routes and len(lines) <= 2
        and all(len(plain([line])) <= (18 if style.casefold() == "zh" else 42) for line in lines)
        and (style.casefold() != "zh" or len(plain(lines)) <= 10 * max(end-start, .001))
        for start, end, style, _, lines in a
    )
    return timing, equivalence, agreement, layout


def stem_windows(samples, events, rate):
    import numpy as np

    windows = []
    length = len(samples) // 2
    for event in events:
        a, b = max(0, int(event["start"] * rate)), min(length, int(event["end"] * rate))
        if b-a < rate:
            continue
        for start in range(a, b-rate+1, 2 * rate):
            end = min(start + 3 * rate, b)
            pcm = samples[2*start:2*end].reshape(-1, 2).mean(axis=1)
            if np.sqrt(np.mean(pcm**2)) > .002:
                windows.append((start/rate, end/rate))
    return sorted(set(windows))


def even_selection(windows, limit):
    if len(windows) <= limit:
        return windows
    return [windows[round(i * (len(windows) - 1) / (limit - 1))] for i in range(limit)]


def audible_window(samples, start, end):
    import numpy as np

    a, b = round(start * 48000), round(end * 48000)
    if b-a < 48000 or a < 0 or 2*b > len(samples):
        return False
    mono = samples[2*a:2*b].reshape(-1, 2).mean(axis=1)
    return bool(np.sqrt(np.mean(mono**2)) > .002)


def independent_windows(intervals):
    # Earliest finish maximizes the number of non-overlapping intervals.
    chosen = []
    for a, b in sorted(set(intervals), key=lambda w: (w[1], w[0])):
        if b-a >= 1 and (not chosen or a >= chosen[-1][1]):
            chosen.append((a, b))
    return chosen


def match_dub_roles(references, voiced_windows, labels, samples):
    """Assign at most one candidate stem to each reference role."""
    import numpy as np
    from scipy.optimize import linear_sum_assignment

    def normalize(value):
        return re.sub(r"[^\w]", "", value.casefold()).replace("_", "")

    expected = list(references)
    candidates = list(voiced_windows)
    weights = np.zeros((len(expected), len(candidates) + len(expected)))
    evidence = {}
    for i, role in enumerate(expected):
        for j, key in enumerate(candidates):
            intersections = []
            for start, end in voiced_windows[key]:
                for ref in references[role]:
                    a, b = max(start, ref["start"]), min(end, ref["end"])
                    if b - a >= 1 and audible_window(samples[key], a, b):
                        intersections.append((a, b))
            intersections = independent_windows(intersections)
            if not intersections:
                continue
            label_match = normalize(role) in {normalize(key), normalize(labels[key])}
            weights[i, j] = sum(b - a for a, b in intersections) + (1e-9 if label_match else 0)
            evidence[i, j] = intersections
    rows, cols = linear_sum_assignment(weights, maximize=True)
    return {expected[i]: (candidates[j], evidence[i, j]) for i, j in zip(rows, cols) if (i, j) in evidence}


def dub_role_probes(role, fixed, dialogue, by_role, roster, samples, occupied):
    """Propose actual stem intervals, never assign identity from a candidate label."""
    # The bilingual reference side stays fixed. Additional reviewed dialogue
    # only helps locate candidate speech when the dub is shifted or split.
    targets = [(r["start"], r["end"]) for r in fixed]
    others = [(r["a"], r["b"]) for r in dialogue
              if r["role"] == role and r["type"] == "speech"]
    ranked = []
    for key, windows in by_role.items():
        stem = roster[key]["wav"]
        if stem in occupied:
            continue
        matched = []
        for a, b in windows:
            def overlap(spans):
                return max((min(b, y) - max(a, x) for x, y in spans), default=-math.inf)
            primary, extra = overlap(targets), overlap(others)
            if max(primary, extra) >= -.5 and audible_window(samples[key], a, b):
                matched.append((primary > 0, max(primary, extra), a, b))
        if not matched:
            continue
        # Keep independent speech on a track, including its nearest neighbour
        # when just one line overlaps. The judge must confirm both in the cut.
        chosen = independent_windows([(a, b) for _, _, a, b in matched])
        if len(chosen) == 1:
            a, b = chosen[0]
            adjacent = [(x, y) for x, y in windows if y <= a or x >= b]
            if adjacent:
                chosen.append(min(adjacent, key=lambda w: min(abs(w[1]-a), abs(w[0]-b))))
        rank = {(a, b): (direct, overlap) for direct, overlap, a, b in matched}
        for a, b in sorted(chosen, key=lambda w: rank.get(w, (False, -1)), reverse=True)[:4]:
            ranked.append((rank.get((a, b), (False, -1)), key, a, b))
    probes = {}
    for _, key, a, b in sorted(ranked, reverse=True)[:8]:
        probes[f"W{len(probes)+1}"] = dict(stem=roster[key]["wav"], start=a, end=b,
                                             speaker_id=key)
    return probes


def measure_fidelity(task, sub, source, work, ref, weights, review_windows):
    import sys

    p = work / "dub_windows.json"
    p.write_text(json.dumps(review_windows), encoding="utf-8")
    result = work / "voice_fidelity.json"
    result.unlink(missing_ok=True)
    run_media("voice_fidelity", source, [
        sys.executable, str(task/"tests/measure_voice_fidelity.py"), "--weights", str(weights),
        "--source", str(source), "--references", str(ref), "--dub-windows", str(p),
        "--submission", str(sub), "--output", str(result),
    ], timeout=600)
    return read(result)


def voices(task, sub, source, work, roster, events, samples, scoring):
    import numpy as np
    import torch
    import torchaudio
    from funasr.models.campplus.model import CAMPPlus
    from batch_auto_score import digest

    folder = Path(os.environ.get("OMNIALE_CAMPPLUS_DIR", "/models"))
    fidelity_config = scoring["voice_fidelity"]
    weight_paths = [
        folder / "campplus_cn_common.bin", folder / "campplus_cn_en_common.pt"
    ]
    expected = read(task / "tests/judge_prompts/voice_policy.json")
    hashes = [expected["model_sha256"], fidelity_config["model_sha256"]]
    for path, sha in zip(weight_paths, hashes):
        if digest(path) != sha:
            raise ValueError(f"CAM++ weights do not match: {path.name}")
    torch.set_num_threads(2)
    model = CAMPPlus(memory_efficient=False)
    model.load_state_dict(torch.load(weight_paths[0], map_location="cpu", weights_only=True), strict=True)
    model.eval()

    def embed(samples, window):
        a, b = (round(x * 48000) for x in window)
        pcm = samples[2*a:2*b].reshape(-1, 2).mean(axis=1)
        wave = torchaudio.functional.resample(torch.from_numpy(pcm)[None], 48000, 16000)
        fbank = torchaudio.compliance.kaldi.fbank(wave, num_mel_bins=80)
        fbank -= fbank.mean(dim=0, keepdim=True)
        with torch.inference_mode():
            vector = model(fbank[None])[0].cpu().numpy()
        norm = np.linalg.norm(vector)
        if not np.isfinite(norm) or norm <= 0:
            raise ValueError("Non-finite CAM++ embedding")
        return vector / norm

    ref = task / "tests" / fidelity_config["reference_path"]
    reference = read(ref)
    by_role = {key: stem_windows(samples[key], events[key], 48000) if key in samples else []
               for key in roster}
    vectors = {key: [(a, embed(samples[key], (a, b))) for a, b in even_selection(windows, 12)]
               for key, windows in by_role.items() if windows}

    def linear(x, low, high):
        return float(np.clip((x-low)/(high-low), 0, 1))

    within = {}
    consistency = {}
    for role in roster:
        probes = vectors.get(role, [])
        similarities = [(b-a, float(x @ y)) for (a, x), (b, y) in itertools.combinations(probes, 2)]
        pairs = [s for gap, s in similarities if gap >= 12]
        pairs = pairs or [s for gap, s in similarities if gap >= .8]
        if pairs:
            within[role] = statistics.mean(pairs)
            credits = sorted(linear(p, .31, .55) for p in pairs)
            consistency[role] = .5 * statistics.mean(credits) + .5 * statistics.mean(credits[:math.ceil(len(credits)/5)])
    c = 6 * sum(consistency.values()) / max(1, len(roster))
    distinct = []
    for left, right in itertools.combinations(roster, 2):
        cross = [float(x @ y) for _, x in vectors.get(left, []) for _, y in vectors.get(right, [])]
        if not cross:
            distinct.append(0.0)
            continue
        q = float(np.quantile(cross, .75))
        margin = min(within.get(left, q), within.get(right, q)) - q
        distinct.append(.75 * (1-linear(q, .31, .55)) + .25 * linear(margin, 0, .20))
    d = 4 * statistics.mean(distinct) if distinct else 0.0
    assignments = match_dub_roles(reference["roles"], by_role,
                                  {key: row["name"] for key, row in roster.items()}, samples)
    review_windows = {}
    for role, refs in reference["roles"].items():
        if role not in assignments:
            # A short or ambiguous overlap is not proof that the role was dropped.
            overlap = any(audible_window(x, r["start"], r["end"])
                          for x in samples.values() for r in refs)
            review_windows[role] = {
                "status": "unresolved" if overlap else "absent",
                "evidence": ("Voice present, no unique measurable overlap; check role attribution"
                             if overlap else "All submitted stems silent in every fixed reference window")
            }
            continue
        key, intervals = assignments[role]
        selected = even_selection(intervals, 4)
        # A second line on the same stem is not an independently attributed
        # window. Offer it to the judge as a probe, not an automatic match.
        if len(selected) < 2:
            review_windows[role] = {"status": "unresolved",
                                    "evidence": f"{key}: only one usable interval {intervals}"}
            continue
        windows = [{"start": a, "end": b, "stem": roster[key]["wav"],
                    "evidence": f"{role} matched to {key} via {intervals}; voiced intersection"}
                   for a, b in sorted(selected)]
        review_windows[role] = {"status": "measured", "windows": windows}
    voice = {"model_sha256": hashes[0], "consistency": [c, c], "distinction": [d, d],
             "evidence": "Host CAM++ measurements and fixed role windows"}
    return prepare_fidelity(task, sub, source, work, ref, weight_paths[1], review_windows,
                            voice, reference, by_role, roster, samples)


def prepare_fidelity(task, sub, source, work, ref, weights, review_windows,
                     voice, reference, by_role, roster, samples):
    # Keep provisional windows separate from the final measurement receipt.
    # Attribution must be resolved before CAM++ runs, including short spoken roles.
    if any(spec["status"] == "unresolved" for spec in review_windows.values()):
        (work / "dub_windows.json").write_text(json.dumps(review_windows), encoding="utf-8")
        voice["attribution_windows"] = review_windows
        occupied = {x["stem"] for r in review_windows.values() for x in r.get("windows", [])}
        truth = task / "tests/ground_truth"
        if task.name == "dual_mix_mandarin_dubbing":
            dialogue = read(truth / "dialogue.reviewed.json")["annotation"]["rows"]
        else:
            # These timings locate probes only; the judge must verify speaker identity.
            dialogue = [dict(a=r["start"], b=r["end"], role=r["role"], type=r["type"])
                        for r in read(truth / "technical/source_dialogue.json")
                        if r.get("role") in reference["roles"] and r.get("type") == "speech"]
        for role, spec in review_windows.items():
            if spec["status"] != "unresolved":
                continue
            probes = dub_role_probes(role, reference["roles"][role], dialogue, by_role,
                                     roster, samples, occupied)
            voice.setdefault("role_probes", {})[role] = probes
            # Even if all isolated probes are too short or mixed, the release may
            # contain audible dialogue in a fixed source window. Expose only those
            # windows with actual speech-track activity as midpoint candidates.
            voice.setdefault("audible_reference_windows", {})[role] = {
                f"R{i}": {"start": r["start"], "end": r["end"]}
                for i, r in enumerate(reference["roles"][role], 1)
                if any(audible_window(x, r["start"], r["end"]) for x in samples.values())
            }
    else:
        voice["fidelity"] = measure_fidelity(task, sub, source, work, ref, weights, review_windows)
    return voice


def complete_dub_fidelity(task, sub, work, config, decisions):
    """CAM++ alone computes cosines. A judge can only identify reviewed stem windows."""
    from batch_auto_score import digest

    windows = read(work / "dub_windows.json")
    missing = {role for role, item in windows.items() if item["status"] == "unresolved"}
    if missing != decisions.keys():
        raise ValueError("Role decisions do not match the unassigned source roles")
    windows.update(decisions)
    weights = Path(os.environ.get("OMNIALE_CAMPPLUS_DIR", "/models")) / "campplus_cn_en_common.pt"
    if digest(weights) != config["model_sha256"]:
        raise ValueError("Bilingual CAM++ weights changed before role measurement")
    return measure_fidelity(task, sub, task / config["source_media_path"], work,
                            task / "tests" / config["reference_path"], weights, windows)


def mobile_limiter_audio(path, gain_db):
    prefix = f"aresample=48000,pan=mono|c0=0.5*c0+0.5*c1,volume={gain_db}dB"
    limiter = "alimiter=limit=0.7943282347:attack=5:release=50:level=0"
    try:
        return audio(path, "-af", f"{prefix},{limiter}:latency=1")
    except MediaMeasurementError as error:
        if "Option 'latency' not found" not in error.details["stderr"]:
            raise
        # The 5 ms lookahead at 48 kHz delays this filter by 239 samples.
        # Pad the tail to flush the filter and trim the delayed prefix.
        return audio(path, "-af", f"{prefix},apad=pad_len=239,{limiter},atrim=start_sample=239")


def compare_releases(sub, output):
    """Check every decoded frame and the complete soundtracks, not container bytes."""
    import numpy as np

    results = {}
    for name in ("dub_zh.mp4", "mix.wav", "mobile_mix.wav", "effects_track.wav"):
        left, right = sub / name, output / name
        if right.is_symlink() or not right.is_file() or not right.stat().st_size:
            return False, f"Missing regular rebuilt file: {name}"
        try:
            info = [metadata(p) for p in (left, right)]
            fields = ("codec_type", "width", "height", "avg_frame_rate", "channels", "sample_rate")
            def streams(doc):
                return [tuple(stream.get(k) for k in fields) for stream in doc["streams"]
                        if stream["codec_type"] in ("video", "audio")]
            if streams(info[0]) != streams(info[1]):
                return False, f"Stream mismatch: {name}"
            if abs(float(info[0]["format"]["duration"]) - float(info[1]["format"]["duration"])) > .08:
                return False, f"Duration mismatch: {name}"
            if name.endswith(".mp4"):
                def frames(path):
                    raw = ffmpeg(path, "-map", "0:v:0", "-an", "-vf", "scale=160:90,format=gray",
                                 "-vsync", "0", "-threads", "1", "-f", "rawvideo", "-", timeout=420)
                    return np.frombuffer(raw, np.uint8).reshape(-1, 90, 160)
                a, b = frames(left), frames(right)
                if not len(a) or a.shape != b.shape:
                    return False, f"Frame count mismatch: {len(a)} vs {len(b)}"
                worst = max(float(np.abs(a[i:i+64].astype(np.int16) - b[i:i+64]).mean(axis=(1, 2)).max())
                            for i in range(0, len(a), 64))
                results.update(frames=len(a), max_frame_mae=worst)
                del a, b
                if worst > 6:
                    return False, results
            ref, rebuilt = audio(left), audio(right)
            if len(ref) != len(rebuilt):
                return False, f"Sample count mismatch: {name}"
            err = relative_error(rebuilt, ref)
            del ref, rebuilt
            if not math.isfinite(err) or err > (.12 if name.endswith(".mp4") else .02):
                return False, f"Audio mismatch: {name}, relative RMS {err}"
            results[name] = err
        except MediaMeasurementError as error:
            if error.details["returncode"] == 1:
                return False, f"Decode failed: {name}, {error.details['stderr'][-300:]}"
            raise
    return True, results


def replay_dub(sub, materials, work):
    """Run the relocated project offline with the four rendered media removed."""
    import shutil
    import uuid

    omitted = {"dub_zh.mp4", "mix.wav", "mobile_mix.wav", "effects_track.wav"}
    package, output = work / "project", work / "render"
    if any(p.is_symlink() or not (p.is_dir() or p.is_file()) for p in sub.rglob("*")):
        return False, "Expected a regular submission tree"
    # A read-only bind mount can use hardlinks on the same volume. Never expose
    # the source in a writable mount, including through the relocated directory.
    def link_or_copy(src, dst):
        try:
            os.link(src, dst)
        except OSError:
            shutil.copyfile(src, dst)
    shutil.copytree(sub, package, copy_function=link_or_copy,
                    ignore=lambda root, names: omitted if Path(root) == sub else set())
    output.mkdir()
    mapping = {"{input}": "/workspace/materials", "{output}": "/rebuild",
               "{python}": "python3", "{submission}": "/submission"}
    argv = []
    for arg in read(sub / "rebuild.json")["argv"]:
        for key, value in mapping.items():
            arg = arg.replace(key, value)
        argv.append(arg)
    name = "dub-" + uuid.uuid4().hex
    command = ["docker", "run", "--rm", "--pull=never", "--name", name, "--network=none",
               "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges",
               "--workdir=/submission", "--user", f"{os.getuid()}:{os.getgid()}",
               "--memory=8g", "--cpus=4", "--pids-limit=256", "--tmpfs=/tmp:size=2g"]
    for src, dest, opts in ((package, "/submission", ",readonly"), (output, "/rebuild", ""),
                            (materials, "/workspace/materials", ",readonly")):
        command.extend(["--mount", f"type=bind,src={src.resolve()},dst={dest}{opts}"])
    import tempfile
    with tempfile.TemporaryFile(dir=work) as log:
        try:
            proc = subprocess.run([*command, "omniale:v1.0", *argv], stdout=subprocess.DEVNULL,
                                  stderr=log, timeout=900)
        except subprocess.TimeoutExpired:
            subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=20)
            raise
        log.seek(max(0, log.tell()-512))
        detail = log.read().decode("utf-8", "replace")
    if proc.returncode in (125, 137) or proc.returncode < 0:
        raise RuntimeError(f"Rebuild runtime error {proc.returncode}: {detail}")
    if proc.returncode:
        return False, f"Rebuild exited {proc.returncode}: {detail}"
    return compare_releases(sub, output)



def dubbing(task, sub, work, initial, rubric):
    import numpy as np

    mat = task / "environment/materials"
    config = read(mat/"input/hard_constraints.json")
    plan = read(sub/"translation_plan.json")["events"]
    roster_rows = read(sub/"speakers.json")["speakers"]
    roster = {r["speaker_id"]: r for r in roster_rows}
    duration = config["duration"]
    if any(not 0 <= r["start"] < r["end"] <= duration + .08 for r in plan):
        raise DeliveryFailure("Candidate plan contains an invalid time range")
    requested = [sub / r["wav"] for r in roster.values()]
    if any(not path.resolve().is_relative_to(sub.resolve()) or not path.is_file() for path in requested):
        raise DeliveryFailure("Candidate speaker stem is missing or outside the submission")
    if any(path.resolve().relative_to(sub.resolve()).as_posix() in rubric["required_outputs"]
           or path.suffix.lower() != ".wav" for path in requested):
        raise DeliveryFailure("Each character must have its own WAV, separate from the final mixes and effects")
    if len({(path.stat().st_dev, path.stat().st_ino) for path in requested}) != len(requested):
        raise DeliveryFailure("Multiple candidate roles refer to the same delivered stem")
    events = {key: [r for r in plan if r["speaker_id"] == key and r["type"] == "speech"] for key in roster}
    # Measure on a common grid; format checks still inspect the actual delivered streams.
    samples = {}
    for key, item in roster.items():
        try:
            samples[key] = audio(sub / item["wav"], "-ac", "2", rate=48000)
        except MediaMeasurementError as exc:
            if exc.details["returncode"] == 1 and any(x in exc.details["stderr"] for x in (
                    "Invalid data found when processing input", "matches no streams", "Invalid PCM packet")):
                raise DeliveryFailure("Undecodable submitted role stem: " + item["wav"]) from exc
            raise
    output = sub / "dub_zh.mp4"
    mix = sub / "mix.wav"
    mobile = sub / "mobile_mix.wav"
    effects = sub / "effects_track.wav"
    mix_config = read(sub/"mix_config.json")
    source = mat / "input/source.mp4"
    media = metadata(output)
    picture = next(s for s in media["streams"] if s["codec_type"] == "video")
    source_picture = next(s for s in metadata(source)["streams"] if s["codec_type"] == "video")
    fps = source_picture["avg_frame_rate"]
    a = video(source, fps, 80, 46).reshape(-1, 46, 80)
    b = video(output, fps, 80, 46).reshape(-1, 46, 80)
    sequence_error = image_error(a[:, :31], b[:, :31])
    values = {}

    def set_gate(key, ok, detail):
        values[key] = {"pass": bool(ok), "evidence": str(detail)}

    def stream_ok(path, channels):
        stream = next(s for s in metadata(path)["streams"] if s["codec_type"] == "audio")
        return int(stream["sample_rate"]) == 48000 and stream["channels"] == channels

    for key in ("required_files", "v3_required_files", "decodable_files", "real_av_output"):
        set_gate(key, all(i["passed"] for i in initial["hard_checks"]), "Automatic delivery preflight")
    rebuilt, detail = replay_dub(sub, mat, work)
    set_gate("offline_rebuild", rebuilt, detail)
    set_gate("video_format", all(picture.get(k) == source_picture.get(k) for k in
             ("width", "height", "avg_frame_rate")), picture)
    set_gate("source_frame_sequence", sequence_error <= 6, f"Monotonic source comparison, mean pixel error {sequence_error}")
    set_gate("duration", abs(float(media["format"]["duration"])-duration) <= .08, media["format"]["duration"])
    source_code = "en" if rubric["case_number"] == "09" else "sv"
    try:
        subtitle = subtitle_metrics(sub, source_code, plan, duration)
    except (ValueError, IndexError, OverflowError):
        subtitle = (False, False, False, False)
    for key, ok in zip(("cue_bounds_bilingual.ass", "bilingual_format_equivalence", "plan_subtitle_text", "subtitle_layout"), subtitle):
        set_gate(key, ok, "Measured timed ASS, SRT, speaker name and text constraints")

    actual = audio(mix)
    bed = audio(effects)
    original = audio(mat/"input/music_effects.wav")
    gain = float(mix_config["effects_gain_db"])
    g = original * (10 ** (gain / 20))
    error = relative_error(bed, g)
    set_gate("effects_source", -12 <= gain <= 0 and error <= .02 and stream_ok(effects, 2), error)
    stem_format = all(stream_ok(path, 2) and abs(len(samples[r["speaker_id"]])/(2*48000)-duration) <= .08
                      for r, path in zip(roster.values(), requested))
    if all(len(x) == len(bed) for x in samples.values()):
        total = bed.copy()
        for x in samples.values():
            total += x
        error = relative_error(actual, total)
    else:
        error = math.inf
    set_gate("mix_stem_sum", error <= .02 and stream_ok(mix, 2) and stem_format, error)
    video_mix = audio(output)
    n = min(len(actual), len(video_mix))
    error = relative_error(video_mix[:n], actual[:n])
    for key in ("mix_matches_video", "cinema_stereo_mix_matches_video"):
        set_gate(key, abs(len(actual)-len(video_mix)) <= 7680 and error <= .12 and stream_ok(output, 2), error)
    mgain = float(mix_config["mobile"]["gain_db"])
    derived = mobile_limiter_audio(mix, mgain)
    mobile_pcm = audio(mobile)
    merror = relative_error(mobile_pcm, derived)
    set_gate("mobile_derivation", -12 <= mgain <= 6 and merror <= .02 and stream_ok(mobile, 1), merror)
    for path, pk, lk, low, high, ceiling in (
        (mix, "mix_true_peak", "mix_integrated_loudness", -17, -15, -1),
        (output, "cinema_true_peak", "cinema_integrated_loudness", -17, -15, -1),
    ):
        i, peak = loudness(path)
        set_gate(pk, peak <= ceiling + .1, peak)
        set_gate(lk, low <= i <= high, i)
    i, peak = loudness(mobile)
    set_gate("mobile_loudness", -19 <= i <= -17 and peak <= -1.9, (i, peak))
    declared = {ident for r in plan for ident in r["source_ids"]}
    expected_ids = {f"S{i:03}" for i in range(1, rubric["scoring"]["source_events"]+1)}
    set_gate("source_event_accounting", declared == expected_ids, f"Missing {sorted(expected_ids-declared)}")
    set_gate("role_tracks", stem_format, [x.name for x in requested])
    activity = []
    audible_roles = []
    for key, sample in samples.items():
        mask = np.zeros(len(sample)//2, dtype=bool)
        for event in events[key]:
            mask[round(event["start"]*48000):round(event["end"]*48000)] = True
        signal = np.abs(sample.reshape(-1, 2)).max(axis=1) > .002
        matched = int((signal & mask).sum())
        if matched:
            audible_roles.append(key)
        activity.append(float(matched / max(1, signal.sum())))
    set_gate("speaker_inventory", len(roster) == len(roster_rows) and len(audible_roles) >= 4
             and all(event["speaker_id"] in roster for event in plan if event["type"] == "speech"),
             {"assigned": list(roster), "audible": audible_roles})
    if rubric["case_number"] == "09" and not audible_roles:
        raise DeliveryFailure("No audible role stem activity in any planned speech interval")
    set_gate("role_voice_inside_plan", all(x >= .97 for x in activity), activity)
    scoring = rubric["scoring"]
    local = {f"spec.{key}": row(all(values[k]["pass"] for k in names), {
        k: values[k] for k in names
    }) for key, names in scoring["technical_groups"].items()}
    del actual, bed, original, g, video_mix, derived, mobile_pcm, a, b
    voice = voices(task, sub, task / scoring["voice_fidelity"]["source_media_path"],
                   work, roster, events, samples, scoring)
    return local, {"technical_gates": values, "voice": voice}

