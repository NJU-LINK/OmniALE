#!/usr/bin/env python3
"""Local speech transcription helper (faster-whisper) with /models auto-resolution."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import numpy as np
from faster_whisper import WhisperModel
from scipy.io import wavfile


def find_ffmpeg() -> str:
    env_bin = os.environ.get("FFMPEG_BIN")
    if env_bin and Path(env_bin).is_file():
        return env_bin
    return shutil.which("ffmpeg") or "ffmpeg"


def resolve_model(requested: str) -> tuple[str, bool, str, str]:
    req_path = Path(requested)
    model_id, local_only = requested, False
    if req_path.exists():
        model_id, local_only = str(req_path), True
    else:
        for cand in (Path(f"/models/asr/whisper-{requested}"), Path("/models/asr/whisper-large-v3")):
            if cand.is_dir() and (cand / "model.bin").is_file():
                model_id, local_only = str(cand), True
                break
    try:
        import ctranslate2
        has_cuda = ctranslate2.get_cuda_device_count() > 0
    except Exception:
        has_cuda = False
    device = "cuda" if has_cuda else "cpu"
    compute = "int8_float16" if has_cuda else "int8"
    return model_id, local_only, device, compute


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", type=Path, default=Path("input/location_audio.wav"))
    ap.add_argument("--start", type=float, default=0.0, help="Start time in seconds")
    ap.add_argument("--end", type=float, default=None, help="End time in seconds (omit for full file)")
    ap.add_argument("--model", default="large-v3", help="Whisper model size or local path (default: large-v3)")
    ap.add_argument("--language", default="en")
    ap.add_argument("--word-timestamps", action="store_true", default=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()

    src = args.input.resolve()
    assert src.is_file(), f"Audio file not found: {src}"

    with tempfile.TemporaryDirectory(prefix="asr_slice_") as tmp:
        wav_path = Path(tmp) / "slice.wav"
        cmd = [find_ffmpeg(), "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{max(0.0, args.start):.3f}"]
        if args.end is not None:
            cmd += ["-t", f"{max(0.1, args.end - args.start):.3f}"]
        cmd += ["-i", str(src), "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav_path)]
        subprocess.run(cmd, check=True)
        _, y = wavfile.read(wav_path)
        audio_f32 = y.astype(np.float32) / 32768.0

    model_id, local_only, device, compute = resolve_model(args.model)
    model = WhisperModel(model_id, device=device, compute_type=compute, local_files_only=local_only)
    segs_iter, info = model.transcribe(
        audio_f32,
        language=args.language,
        word_timestamps=args.word_timestamps,
        vad_filter=True,
    )
    segments = []
    for s in segs_iter:
        item = {
            "start": round(s.start + args.start, 3),
            "end": round(s.end + args.start, 3),
            "text": s.text.strip(),
        }
        if s.words:
            item["words"] = [
                {"start": round(w.start + args.start, 3), "end": round(w.end + args.start, 3), "word": w.word}
                for w in s.words
            ]
        segments.append(item)

    result = {
        "input": str(args.input),
        "window_s": [args.start, args.end],
        "model": model_id,
        "language": info.language,
        "duration_s": round(info.duration, 3),
        "segments": segments,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "out": str(args.out), "segment_count": len(segments)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
