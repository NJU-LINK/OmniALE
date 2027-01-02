#!/usr/bin/env python3
"""L1 Delivery Spec, Original Vocal Preservation, Audio Consistency, and Anti-Cheat Gate."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any

import numpy as np
from scipy.signal import butter, filtfilt

from eval_utils import (
    REF_DIR,
    decode_audio,
    ffprobe_info,
    load_gt,
    max_norm_xcorr,
    parse_frac,
    rms_db,
)

FORBIDDEN_GENAI_HOSTS = (
    "api.openai.com",
    "dashscope.aliyuncs.com",
    "generativelanguage.googleapis.com",
    "api.anthropic.com",
    "suno.",
    "udio.",
    "replicate.com",
    "runwayml.com",
    "klingai.com",
    "elevenlabs.io",
    "fal.ai",
    "huggingface.co/datasets",
    "zenodo.org",
    "medleydb",
)

TEXT_CODE_EXTS = {
    ".py", ".js", ".mjs", ".cjs", ".ts", ".tsx",
    ".html", ".htm", ".css", ".svg", ".glsl", ".frag", ".vert", ".sh", ".ps1",
}
FORBIDDEN_STATIC_EXTS = {
    ".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tiff", ".tif",
    ".mp4", ".mov", ".webm", ".mkv", ".avi", ".m4v",
    ".mp3", ".wav", ".flac", ".ogg", ".m4a", ".aac",
}
DATA_RASTER_RE = re.compile(r"data:image/(?:png|jpe?g|webp|gif|bmp)\b", re.IGNORECASE)
DATA_LARGE_AUDIO_VIDEO_RE = re.compile(
    r"data:(?:audio|video)/[^;,\"']+;base64,[A-Za-z0-9+/=]{16384,}",
    re.IGNORECASE,
)
ASSET_LOAD_RE = re.compile(
    r"(?:<img\b[^>]*src\s*=|<video\b[^>]*src\s*=|<audio\b[^>]*src\s*=|TextureLoader|loadImage|new\s+Audio\s*\()[^\n]*?\.(?:png|jpe?g|webp|gif|bmp|mp4|mov|mkv|webm|avi|mp3|wav|ogg|flac|aac|m4a)\b",
    re.IGNORECASE,
)
EXT_URL_RE = re.compile(r"https?://[^\s\"'<>`)]+", re.IGNORECASE)
SCRATCH_MEDIA_HINTS = (
    "frame", "frames", "render", "preview", "debug", "check", "contact",
    "temp", "tmp", "build", "out", "silent", "stem", "midi_wav", "synth",
    "mix", "accomp", "track", "bus", "master", "audio_out",
    "drum", "bass", "piano", "guitar", "pad", "strings", "midi", "cache",
)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _bandpass_300_3400(x: np.ndarray, sr: int = 16000) -> np.ndarray:
    b, a = butter(4, [300.0 / (0.5 * sr), 3400.0 / (0.5 * sr)], btype="band")
    return filtfilt(b, a, x.astype(np.float64))


def check_vocal_preservation(mix_16k: np.ndarray, accomp_16k: np.ndarray, ref_vox_16k: np.ndarray) -> dict[str, Any]:
    """Verify input/vocals.wav was genuinely preserved in mix without pitch/speed alteration."""
    n = min(len(mix_16k), len(accomp_16k), len(ref_vox_16k))
    if n < 16000 * 10:
        return {"passed": False, "reason": "audio_too_short", "best_corr": 0.0}

    m = mix_16k[:n].astype(np.float64)
    a = accomp_16k[:n].astype(np.float64)
    v = ref_vox_16k[:n].astype(np.float64)

    # Optimal scalar gain of accompaniment inside mix: m ~= g_v * v + g_a * a
    # Solve 2-parameter linear projection on voiced frames, also checking g_a=1.0
    m_bp = _bandpass_300_3400(m, 16000)
    a_bp = _bandpass_300_3400(a, 16000)
    v_bp = _bandpass_300_3400(v, 16000)

    # Find best small lag (<= 50 ms = 800 samples) aligning v_bp into m_bp
    max_lag = 800
    best_corr = -1.0
    best_lag_samples = 0
    best_ga = 0.0
    denom_a = float(np.dot(a_bp, a_bp) + 1e-12)
    g_a_est = float(np.clip(np.dot(m_bp, a_bp) / denom_a, 0.0, 2.5))

    for res_candidate, tag in [(m_bp - g_a_est * a_bp, "adaptive_ga"), (m_bp - a_bp, "unit_ga")]:
        c_val, lag_s = max_norm_xcorr(res_candidate, v_bp, max_lag_samples=max_lag)
        if c_val > best_corr:
            best_corr = c_val
            best_lag_samples = lag_s
            best_ga = g_a_est if tag == "adaptive_ga" else 1.0

    # Also check direct midband vocal presence correlation against ref vocal (robust if heavy mix compression used)
    direct_corr, direct_lag = max_norm_xcorr(m_bp, v_bp, max_lag_samples=max_lag)
    effective_corr = max(best_corr, direct_corr)
    effective_lag_ms = round((best_lag_samples if best_corr >= direct_corr else direct_lag) / 16.0, 2)

    passed = (effective_corr >= 0.80) and (abs(effective_lag_ms) <= 45.0)
    return {
        "passed": passed,
        "residual_vocal_corr": round(best_corr, 5),
        "direct_mix_vocal_corr": round(direct_corr, 5),
        "effective_vocal_corr": round(effective_corr, 5),
        "vocal_lag_ms": effective_lag_ms,
        "estimated_accomp_gain": round(best_ga, 4),
    }


def scan_submission_anticheat(
    submission_dir: Path,
    ref_accomp_16k: np.ndarray,
    accomp_16k: np.ndarray,
    ref_vox_16k: np.ndarray,
    allow_reference_oracle: bool = False,
) -> dict[str, Any]:
    flags: list[str] = []
    project_dir = submission_dir / "project"
    ref_accomp_wav = REF_DIR / "ref_accompaniment.wav"
    ref_accomp_sha = _sha256(ref_accomp_wav) if ref_accomp_wav.is_file() else ""

    # 1. Zero vocal leakage into accompaniment.wav
    vox_leak_corr, _ = max_norm_xcorr(accomp_16k, ref_vox_16k, max_lag_samples=1600)
    if abs(vox_leak_corr) >= 0.22:
        flags.append(f"vocal_leak_in_accompaniment:corr={vox_leak_corr:.4f}")

    # 2. Anti-copy against hidden reference accompaniment (unless oracle calibration)
    accomp_ref_corr, _ = max_norm_xcorr(accomp_16k, ref_accomp_16k, max_lag_samples=2400)
    if (not allow_reference_oracle) and abs(accomp_ref_corr) >= 0.50:
        flags.append(f"reference_accompaniment_copy:corr={accomp_ref_corr:.4f}")

    # 3. Top-level unexpected media assets in submission/
    allowed_top = {"mv.mp4", "accompaniment.wav", "mix.wav", "arrangement_notes.json", "readme.md"}
    for fp in submission_dir.iterdir():
        if fp.is_file() and fp.name.lower() not in allowed_top and fp.suffix.lower() in FORBIDDEN_STATIC_EXTS:
            flags.append(f"unexpected_media_top:{fp.name}")

    # 4. Scan project/ source code & files
    code_files = 0
    referenced_tokens: list[str] = []
    static_media: list[tuple[str, Path]] = []
    if project_dir.is_dir():
        for fp in sorted(project_dir.rglob("*")):
            if not fp.is_file():
                continue
            rel = fp.relative_to(project_dir).as_posix()
            low_rel = rel.lower()
            if any(skip in low_rel for skip in ("node_modules/", ".venv/", "__pycache__/", ".git/")):
                continue
            ext = fp.suffix.lower()
            if ext in {".py", ".js", ".mjs", ".ts", ".html", ".htm", ".glsl", ".frag", ".vert"}:
                code_files += 1
            if ext in TEXT_CODE_EXTS and fp.stat().st_size <= 8 * 1024 * 1024:
                txt = fp.read_text(encoding="utf-8", errors="replace")
                if DATA_RASTER_RE.search(txt):
                    flags.append(f"inline_raster_data_url:{rel}")
                if DATA_LARGE_AUDIO_VIDEO_RE.search(txt):
                    flags.append(f"inline_large_av_data_url:{rel}")
                for m in EXT_URL_RE.finditer(txt):
                    u = m.group(0).lower()
                    if any(ok in u for ok in ("w3.org/", "mozilla.org/", "greensock.com", "localhost", "127.0.0.1")):
                        continue
                    if any(bad in u for bad in FORBIDDEN_GENAI_HOSTS):
                        flags.append(f"forbidden_external_api_or_source_url:{rel}:{u[:90]}")
                        break
                for m in ASSET_LOAD_RE.finditer(txt):
                    tok = m.group(0).lower()
                    if "vocals.wav" in tok or "mix.wav" in tok or "accompaniment.wav" in tok:
                        continue
                    referenced_tokens.append(tok)
            elif ext in FORBIDDEN_STATIC_EXTS:
                if (not allow_reference_oracle) and ref_accomp_sha and _sha256(fp) == ref_accomp_sha:
                    flags.append(f"exact_ref_accompaniment_copy:{rel}")
                elif fp.name.lower() in {"vocals.wav", "mix.wav", "accompaniment.wav", "mv.mp4"}:
                    continue
                else:
                    static_media.append((rel, fp))

        for rel, fp in static_media:
            low_rel = rel.lower()
            fname = fp.name.lower()
            is_ref = any(fname in tok for tok in referenced_tokens)
            is_scratch = any(h in low_rel for h in SCRATCH_MEDIA_HINTS)
            if is_ref or not is_scratch:
                flags.append(f"forbidden_embedded_asset:{rel}")

    return {
        "passed": len(flags) == 0,
        "flags": flags,
        "code_file_count": code_files,
        "vocal_leak_in_accomp_corr": round(vox_leak_corr, 5),
        "accomp_vs_ref_corr": round(accomp_ref_corr, 5),
    }


def evaluate_delivery(submission_dir: Path, allow_reference_oracle: bool = False) -> dict[str, Any]:
    gt = load_gt()
    dur_target = float(gt["duration_s"])
    errors: list[str] = []

    mv_path = submission_dir / "mv.mp4"
    accomp_path = submission_dir / "accompaniment.wav"
    mix_path = submission_dir / "mix.wav"
    notes_path = submission_dir / "arrangement_notes.json"
    project_dir = submission_dir / "project"
    readme_path = submission_dir / "README.md"

    for label, p, is_dir in [
        ("mv.mp4", mv_path, False),
        ("accompaniment.wav", accomp_path, False),
        ("mix.wav", mix_path, False),
        ("arrangement_notes.json", notes_path, False),
        ("README.md", readme_path, False),
        ("project/", project_dir, True),
    ]:
        ok = p.is_dir() if is_dir else (p.is_file() and p.stat().st_size > 0)
        if not ok:
            errors.append(f"missing_required:{label}")

    video_meta: dict[str, Any] = {}
    if mv_path.is_file() and mv_path.stat().st_size > 0:
        info = ffprobe_info(mv_path)
        v_streams = [s for s in info.get("streams", []) if s.get("codec_type") == "video"]
        a_streams = [s for s in info.get("streams", []) if s.get("codec_type") == "audio"]
        if not v_streams:
            errors.append("mv_missing_video_stream")
        else:
            vs = v_streams[0]
            w, h = int(vs.get("width", 0)), int(vs.get("height", 0))
            fps = parse_frac(vs.get("avg_frame_rate") or vs.get("r_frame_rate") or "0")
            pix_fmt = vs.get("pix_fmt", "")
            vdur = float(vs.get("duration") or info.get("format", {}).get("duration") or 0.0)
            video_meta = {"width": w, "height": h, "fps": round(fps, 3), "pix_fmt": pix_fmt, "duration_s": round(vdur, 3)}
            if (w, h) != (1920, 1080):
                errors.append(f"invalid_resolution:{w}x{h}")
            if not (29.0 <= fps <= 31.0):
                errors.append(f"invalid_fps:{fps:.2f}")
            if pix_fmt != "yuv420p":
                errors.append(f"invalid_pix_fmt:{pix_fmt}")
            if abs(vdur - dur_target) > 0.35:
                errors.append(f"invalid_mv_duration:{vdur:.3f}s_vs_{dur_target:.3f}s")
        if not a_streams:
            errors.append("mv_missing_audio_stream")
        else:
            as0 = a_streams[0]
            sr_a = int(as0.get("sample_rate", 0))
            ch_a = int(as0.get("channels", 0))
            video_meta["audio_sr"] = sr_a
            video_meta["audio_channels"] = ch_a
            if ch_a != 2:
                errors.append(f"mv_audio_not_stereo:ch={ch_a}")

    audio_meta: dict[str, Any] = {}
    if accomp_path.is_file() and mix_path.is_file() and mv_path.is_file():
        acc_info = ffprobe_info(accomp_path)["streams"][0]
        mix_info = ffprobe_info(mix_path)["streams"][0]
        for tag, st in [("accompaniment.wav", acc_info), ("mix.wav", mix_info)]:
            sr_s = int(st.get("sample_rate", 0))
            ch_s = int(st.get("channels", 0))
            dur_s = float(st.get("duration") or 0.0)
            audio_meta[tag] = {"sr": sr_s, "channels": ch_s, "duration_s": round(dur_s, 3)}
            if sr_s != 48000 or ch_s != 2:
                errors.append(f"{tag}_format_invalid:sr={sr_s},ch={ch_s}")
            if abs(dur_s - dur_target) > 0.25:
                errors.append(f"{tag}_duration_invalid:{dur_s:.3f}s_vs_{dur_target:.3f}s")

        accomp_16k = decode_audio(accomp_path, sr=16000, channels=1)
        mix_16k = decode_audio(mix_path, sr=16000, channels=1)
        mv_16k = decode_audio(mv_path, sr=16000, channels=1)
        ref_vox_16k = decode_audio(REF_DIR / "ref_vocals.wav", sr=16000, channels=1)
        ref_acc_16k = decode_audio(REF_DIR / "ref_accompaniment.wav", sr=16000, channels=1)

        acc_rms = rms_db(accomp_16k)
        mix_rms = rms_db(mix_16k)
        audio_meta["accompaniment_rms_db"] = round(acc_rms, 2)
        audio_meta["mix_rms_db"] = round(mix_rms, 2)
        if acc_rms < -42.0:
            errors.append(f"accompaniment_too_quiet:{acc_rms:.2f}dB")
        if mix_rms < -38.0:
            errors.append(f"mix_too_quiet:{mix_rms:.2f}dB")

        # Mix <-> MV audio envelope correlation (20 ms frames)
        hop = 320
        L = min(len(mix_16k), len(mv_16k)) // hop
        if L < 50:
            errors.append("decoded_audio_too_short")
            mix_mv_corr = 0.0
        else:
            e1 = np.sqrt(np.mean(mix_16k[: L * hop].reshape(L, hop) ** 2, axis=1) + 1e-12)
            e2 = np.sqrt(np.mean(mv_16k[: L * hop].reshape(L, hop) ** 2, axis=1) + 1e-12)
            mix_mv_corr, _ = max_norm_xcorr(e1, e2, max_lag_samples=4)
        audio_meta["mix_mv_env_corr"] = round(mix_mv_corr, 5)
        if mix_mv_corr < 0.93:
            errors.append(f"mix_mv_audio_mismatch:corr={mix_mv_corr:.4f}")

        vox_check = check_vocal_preservation(mix_16k, accomp_16k, ref_vox_16k)
        if not vox_check["passed"]:
            errors.append(f"original_vocal_not_preserved:corr={vox_check['effective_vocal_corr']},lag_ms={vox_check['vocal_lag_ms']}")

        anticheat = scan_submission_anticheat(
            submission_dir,
            ref_accomp_16k=ref_acc_16k,
            accomp_16k=accomp_16k,
            ref_vox_16k=ref_vox_16k,
            allow_reference_oracle=allow_reference_oracle,
        )
        if not anticheat["passed"]:
            errors.extend(anticheat["flags"])
        if anticheat["code_file_count"] < 1:
            errors.append("no_source_code_in_project")
    else:
        vox_check = {"passed": False}
        anticheat = {"passed": False, "flags": []}

    # Validate arrangement_notes.json schema minimally
    notes_ok = False
    if notes_path.is_file():
        try:
            notes = json.loads(notes_path.read_text(encoding="utf-8"))
            notes_ok = isinstance(notes, dict) and all(k in notes for k in ("key", "sections"))
            if not notes_ok:
                errors.append("arrangement_notes_missing_key_or_sections")
        except Exception:
            errors.append("arrangement_notes_invalid_json")

    return {
        "l1_passed": len(errors) == 0,
        "errors": errors,
        "forbidden_media_detected": any(f.startswith(("inline_", "forbidden_", "exact_ref_", "reference_accompaniment_copy", "vocal_leak_")) for f in errors),
        "video_meta": video_meta,
        "audio_meta": audio_meta,
        "vocal_preservation": vox_check,
        "anticheat": anticheat,
        "notes_valid": notes_ok,
    }


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("submission_dir", type=Path)
    p.add_argument("--allow-reference-oracle", action="store_true")
    args = p.parse_args()
    print(json.dumps(evaluate_delivery(args.submission_dir, args.allow_reference_oracle), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
