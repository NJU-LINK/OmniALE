"""Technical validation and acoustic evidence for procedural effects."""
from dataclasses import dataclass
import json
import math
import hashlib
import wave
from pathlib import Path
import re
import subprocess

import numpy as np

import adapter
from audio_score import Invalid, compare_pcm, decode_mux, wav

SR = 48000
N = 480000
TRACKS = ("impacts", "motion", "ambience")
WAVS = (*TRACKS, "mix")
ROUTING = {
    "splash": "impacts", "stone_hit": "impacts", "metal_hit": "impacts",
    "rolling": "motion", "mechanism": "motion", "water_flow": "motion",
    "ambience": "ambience", "other": "impacts",
}
REVISION = "sightline-sfx-v312-catalog"
FIELDS = {"id", "source", "target", "kind", "onset", "duration", "gain", "pan", "cue_id"}


def dump(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def number(value, low, high):
    return type(value) in (float, int) and low <= value <= high and math.isfinite(value)


def load_events(path, objects):
    try:
        if path.stat().st_size > 2_000_000:
            raise Invalid("events.json exceeds 2,000,000 bytes")
        data = read(path)
    except (OSError, ValueError, RecursionError) as error:
        raise Invalid(f"invalid events.json: {error}") from error
    if not isinstance(data, dict) or set(data) != {"schema_version", "events"} or type(data["schema_version"]) != int or data["schema_version"] != 1:
        raise Invalid("event file must contain schema_version: 1 and events")
    rows = data["events"]
    if not isinstance(rows, list) or len(rows) > 2048:
        raise Invalid("events must be a list with at most 2,048 rows")
    used_ids = set()
    for index, event in enumerate(rows):
        if not isinstance(event, dict) or set(event) != FIELDS:
            raise Invalid(f"invalid fields in event {index}")
        identity = event["id"]
        if not isinstance(identity, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", identity) or identity in used_ids:
            raise Invalid(f"invalid or duplicate id in event {index}")
        used_ids.add(identity)
        kind, source, target = (event[k] for k in ("kind", "source", "target"))
        if not isinstance(event["cue_id"], str) or event["cue_id"] not in {f"c{i:02}" for i in range(1,9)}: raise Invalid("unknown cue_id")
        if not isinstance(kind, str) or kind not in ROUTING:
            raise Invalid(f"unsupported kind in event {identity}")
        if not isinstance(source, str) or (source not in objects and not (kind == "ambience" and source == "environment")):
            raise Invalid(f"unknown source in event {identity}")
        if target is not None and (not isinstance(target, str) or target not in objects):
            raise Invalid(f"unknown target in event {identity}")
        if not all(number(event[key], *limits) for key, limits in {"onset": (0, 10), "duration": (0, 10), "gain": (0, 1), "pan": (-1, 1)}.items()):
            raise Invalid(f"out-of-range value in event {identity}")
        if event["onset"] >= 10 or event["duration"] <= 0 or event["onset"] + event["duration"] > 10 + 1e-9:
            raise Invalid(f"invalid time span in event {identity}")
    return rows


def load_wavs(directory):
    return {name: wav(directory / (name + ".wav")) for name in WAVS}


def rms(signal):
    return float(np.sqrt(np.mean(np.square(signal))))


@dataclass
class Replay:
    stage: Path
    work: Path
    config: dict
    gate: object

    def run(self, label, events=None):
        work = self.work / ("audio-" + label)
        adapter.setup(work)
        path = "/workspace/output/audio/events.json"
        if events is not None:
            dump(work / "events.json", {"schema_version": 1, "events": events})
            (work / "events.json").chmod(0o644)
            path = "/workspace/work/events.json"
        try:
            receipt = adapter.run(self.config, self.stage, work, [
                "python3", "/workspace/output/audio/render.py",
                "--events", path, "--out-dir", "/workspace/work/results",
            ], timeout=180)
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(f"audio {label} replay exceeded 180 seconds") from exc
        if receipt["returncode"] < 0 or receipt["returncode"] in (137, 143):
            raise RuntimeError(f"audio {label} replay interrupted: {receipt}")
        self.gate("audio_" + label + "_execution", receipt["returncode"] == 0, receipt)
        self.gate("audio_" + label + "_outputs", all((work / "results" / (stem + ".wav")).is_file() for stem in WAVS), "Expected four WAVs")
        return load_wavs(work / "results")


def consistency(audio, rerun):
    return {name: compare_pcm(audio[name], rerun[name], name) for name in WAVS}


def check_consistency(gate, name, stats):
    gate(name, all(row["passed"] for row in stats.values()), stats)


def cross_validate(actual, replayed, mux, gate):
    check_consistency(gate, "audio_reproducible", consistency(actual, replayed))
    check_consistency(gate, "audio_stems_sum", {
        "mix": compare_pcm(actual["mix"], sum(actual[t] for t in TRACKS), "linear stem sum")
    })
    signal = actual["mix"]
    cosine = float(np.vdot(mux, signal) / max(float(np.linalg.norm(mux) * np.linalg.norm(signal)), 1e-20))
    error = rms(mux - signal)
    limit = max(.0005, .20 * rms(signal))
    gate("audio_mux_binding", cosine >= .97 and error <= limit, {"cosine": cosine, "rms_error": error, "max_rms": limit})


def envelope(signal, block=480):
    return np.sqrt(np.square(signal.reshape(-1, block, 2)).mean(axis=(1, 2)))


def signal_stats(signal):
    level = envelope(signal, 240)
    peak = float(level.max())
    active = np.flatnonzero(level >= max(10 ** (-63 / 20), peak * .07))
    if len(active) == 0:
        return {"onset": None, "end": None, "rms": rms(signal), "peak_rms": peak, "active_blocks": []}
    return {"onset": float(active[0]) / 200, "end": float(active[-1] + 1) / 200, "rms": rms(signal), "peak_rms": peak, "active_blocks": active.tolist()}


def quantize(x):
    return np.clip(np.rint(x*32768),-32768,32767).astype("<i2").astype(float)/32768

def cue_wav(path):
    with wave.open(str(path),"rb") as w:
        if (w.getframerate(),w.getnchannels(),w.getsampwidth(),w.getnframes()) != (48000,1,2,96000):
            raise Invalid("Cue must be mono 48kHz PCM16 exactly 2 seconds")
        return np.frombuffer(w.readframes(96000),dtype="<i2").astype(float)/32768

def canonical(rows,cue_dir):
    tracks={t:np.zeros((N,2)) for t in TRACKS}
    for r in rows:
        cue=cue_wav(cue_dir/(r["cue_id"]+".wav"))
        count=max(1,round(r["duration"]*SR))
        x=np.interp(np.linspace(0,len(cue)-1,count),np.arange(len(cue)),cue)
        pan=(r["pan"]+1)*np.pi/4
        stereo=x[:,None]*r["gain"]*np.array([np.cos(pan),np.sin(pan)])[None,:]
        start=round(r["onset"]*SR);end=min(N,start+count)
        tracks[ROUTING[r["kind"]]][start:end]+=stereo[:end-start]
    tracks={t:quantize(x) for t,x in tracks.items()}
    tracks["mix"]=quantize(sum(tracks.values()))
    return tracks

def write_wavs(directory,audio):
    directory.mkdir(parents=True,exist_ok=True)
    for t,x in audio.items():
        with wave.open(str(directory/(t+".wav")),"wb") as w:
            w.setnchannels(2);w.setsampwidth(2);w.setframerate(SR)
            w.writeframes(np.rint(x*32768).astype("<i2").tobytes())

def editability(replay, rows, audio, object_ids, cue_dir):
    empty=replay.run("empty",[])
    check_consistency(replay.gate,"audio_deletion",consistency(empty,canonical([],cue_dir)))
    edited=[{**r,"gain":r["gain"]*.63} for r in rows]
    scaled=replay.run("gain",edited)
    check_consistency(replay.gate,"audio_gain_edit",consistency(scaled,canonical(edited,cue_dir)))
    marker=next(iter(sorted(object_ids)))
    events=[
      {"id":"probe1","kind":"stone_hit","source":marker,"target":None,"cue_id":"c02","onset":.8,"duration":.34,"gain":.25,"pan":-.85},
      {"id":"probe2","kind":"rolling","source":marker,"target":None,"cue_id":"c07","onset":4.1,"duration":.7,"gain":.25,"pan":.85},
      {"id":"probe3","kind":"ambience","source":"environment","target":None,"cue_id":"c05","onset":7.6,"duration":.7,"gain":.25,"pan":0}
    ]
    for label,edited in [
      ("probe",events),
      ("edit",[{**events[0],"cue_id":"c06","onset":1.45,"duration":.18,"pan":.85},{**events[1],"duration":1.1,"pan":-.85},events[2]])
    ]:
        actual=replay.run(label,edited)
        check_consistency(replay.gate,"audio_"+label+"_transform",consistency(actual,canonical(edited,cue_dir)))

def score_audio(stage, media, config, work, output, gate, package, required):
    missing = [name for name in required if not (stage / name).is_file()]
    gate("audio_required_deliverables", not missing, missing)
    streams = [row for row in media.get("streams", []) if row.get("codec_type") == "audio"]
    gate("mux_audio_spec", len(streams) == 1 and streams[0].get("codec_name") == "aac" and streams[0].get("sample_rate") == "48000" and streams[0].get("channels") == 2, streams)
    object_ids = {row["id"] for row in read(package / "environment/materials/objects.json")["objects"]}
    rows = load_events(stage / "audio/events.json", object_ids)
    catalog=read(package/"tests/ground_truth/sfx/catalog.json")
    cue_dir=stage/"audio/cues"
    checks={}
    for cue_id,meta in catalog.items():
        path=cue_dir/(cue_id+".wav")
        checks[cue_id]=path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest()==meta["sha256"]
    gate("audio_cue_integrity",all(checks.values()),checks)
    gate("audio_events_valid", True, {"events": len(rows)})
    actual = load_wavs(stage / "audio")
    levels = {name: rms(data) for name, data in actual.items()}
    gate("audio_non_silent_mix", levels["mix"] > .00001, levels)
    peaks = {name: float(np.max(np.abs(data))) for name, data in actual.items()}
    gate("audio_unclipped", all(peak < 32767 / 32768 for peak in peaks.values()), peaks)
    replay = Replay(stage, work, config, gate)
    mux, _ = decode_mux(stage / "output.mp4")
    cross_validate(actual, replay.run("replay"), mux, gate)
    check_consistency(gate,"audio_declared_transform_binding",consistency(actual,canonical(rows,cue_dir)))
    editability(replay, rows, actual, object_ids, cue_dir)
    from sfx_metrics import measure
    result = measure(rows, actual, package, output, config.get("sfx_review_decisions"), replay, stage, config.get("sfx_gt_override"))
    dump(output.parent / "audio-result.json", result)
    return result
