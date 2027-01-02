
"""Measure pronunciation-independent speaker similarity from reviewed role windows."""
import argparse
import hashlib
import json
import subprocess
from pathlib import Path

def load(path):
    return json.loads(path.read_text(encoding="utf-8"))

def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()

def audio_slice(path, start, end):
    import numpy as np
    if not 0 <= start < end:
        raise ValueError(f"Invalid interval {start}, {end}")
    pcm = subprocess.check_output([
        "ffmpeg", "-nostdin", "-v", "error", "-threads", "1", "-ss", str(start),
        "-i", str(path), "-t", str(end - start), "-vn", "-ac", "1", "-ar", "16000",
        "-f", "f32le", "-",
    ])
    signal = np.frombuffer(pcm, dtype="<f4").copy()
    if len(signal) < 16000 or not np.isfinite(signal).all() or np.max(np.abs(signal)) <= 1e-5:
        raise ValueError(f"Window has insufficient audio: {path.name} {start}–{end}")
    return signal

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--weights", required=True, type=Path)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--references", required=True, type=Path)
    parser.add_argument("--dub-windows", required=True, type=Path)
    parser.add_argument("--submission", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()

    import numpy as np
    import torch
    import torchaudio
    from funasr.models.campplus.model import CAMPPlus

    rubric_path = Path(__file__).with_name("legacy_rubric.json")
    config = load(rubric_path)["scoring"]["voice_fidelity"]
    digest = sha256(args.weights)
    if digest != config["model_sha256"]:
        raise ValueError("Unexpected bilingual CAM++ weights")
    reference = load(args.references)
    windows = load(args.dub_windows)
    source_digest = sha256(args.source)
    if reference["source_sha256"] != source_digest:
        raise ValueError("Reference manifest and original source audio differ")
    if reference["status"] != "verified" or not reference["review_evidence"].strip():
        raise ValueError("Source-only role reference must include independent review evidence")
    if set(reference["roles"]) != set(windows):
        raise ValueError("Dub windows must use the fixed source-role roster")
    torch.set_num_threads(2)
    model = CAMPPlus(memory_efficient=False)
    model.load_state_dict(torch.load(args.weights, map_location="cpu", weights_only=True), strict=True)
    model.eval()

    @torch.inference_mode()
    def embed(path, spec):
        signal = audio_slice(path, spec["start"], spec["end"])
        features = torchaudio.compliance.kaldi.fbank(torch.from_numpy(signal)[None, :], num_mel_bins=80)
        features -= features.mean(dim=0, keepdim=True)
        vector = model(features[None, :, :])[0].numpy()
        length = np.linalg.norm(vector)
        if not np.isfinite(length) or length <= 0:
            raise ValueError(f"Invalid voice embedding at {path.name}:{spec['start']}")
        return vector / length

    def measured_windows(entries):
        if not 2 <= len(entries) <= 4:
            raise ValueError("Use 2–4 independently reviewed windows per role and track")
        pairs = [(x["start"], x["end"]) for x in entries]
        if len(set(pairs)) != len(pairs) or any(not x["evidence"].strip() for x in entries):
            raise ValueError("Each measured window must be unique and have an evidence citation")

    submission = args.submission.resolve()
    allowed_stems = {
        (submission / x["wav"]).resolve()
        for x in load(submission / "speakers.json")["speakers"]
    }
    rows = {}
    for role, source_windows in reference["roles"].items():
        measured_windows(source_windows)
        dub = windows[role]
        if not isinstance(dub, dict):
            raise ValueError(f"Invalid role status record for {role}")
        status = dub.get("status")
        if status == "absent":
            evidence = dub.get("evidence")
            if not isinstance(evidence, str) or not evidence.strip():
                raise ValueError(f"{role} absent status requires evidence")
            rows[role] = dict(status="absent", evidence=evidence)
            continue
        if status == "midpoint":
            # This is a rule-based award, not an inferred CAM++ observation.
            # Recheck the cited cinema audio even if a stem is audible.
            window = dub["window"]
            if (dub.get("reason") != "insufficient_windows" or not dub["evidence"].strip()
                    or "cosine_pairs" in dub or "windows" in dub):
                raise ValueError(f"Invalid midpoint evidence for {role}")
            audio_slice(submission / "dub_zh.mp4", window["start"], window["end"])
            rows[role] = dub
            continue
        if status != "measured":
            raise ValueError(f"{role} has invalid role status {status!r}")
        dubbed_windows = dub["windows"]
        measured_windows(dubbed_windows)
        english = [embed(args.source, window) for window in source_windows]
        mandarin = []
        for window in dubbed_windows:
            stem = (submission / window["stem"]).resolve()
            if not stem.is_relative_to(submission) or stem not in allowed_stems or not stem.is_file():
                raise ValueError(f"Invalid role stem: {window['stem']}")
            mandarin.append(embed(stem, window))
        cosines = np.clip(np.asarray(english) @ np.asarray(mandarin).T, -1.0, 1.0)
        rows[role] = dict(status="measured", cosine_pairs=cosines.tolist(),
                          source_windows=source_windows, dubbed_windows=dubbed_windows,
                          evidence="Original and dubbed windows with speaker attribution evidence")
    result = dict(model_sha256=digest, reference_sha256=sha256(args.references),
                  source_sha256=source_digest, roles=rows,
                  evidence=f"Review: {reference['review_evidence']}. Windows: {args.dub_windows.name}.")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    tmp = args.output.with_suffix(".tmp")
    tmp.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    tmp.replace(args.output)

if __name__ == "__main__":
    main()
