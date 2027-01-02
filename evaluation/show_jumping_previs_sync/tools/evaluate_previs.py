#!/usr/bin/env python3
"""Official Replay + pvscore 5.4 + Two-Turn VLM Screen Check + Deterministic Audio Sync Evaluator
for show_jumping_previs_sync.

Score breakdown (100 pts total):
  - Rule-based 4D Scene Check (pvscore 5.4, unmodified):         40.0 pts (0.40 * scene_100)
  - VLM-based Screen Check (VibePrevisBench 2-turn, V1..V4):     40.0 pts (0.40 * screen_100)
  - Audio-Visual Sync & Editable VSE Check (deterministic):      20.0 pts
      * Editable VSE sound strip covering >=95% of [1..1080]:     4.0 pts
      * Waveform-verified audio offset accuracy (|err_s|):       16.0 pts
"""
import argparse
import ast
import base64
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import wave

import numpy as np
from scipy.signal import correlate

ROOT = Path(__file__).resolve().parents[1]
COMMON_DIR = ROOT.parent / "common"
if str(COMMON_DIR) not in sys.path:
    sys.path.insert(0, str(COMMON_DIR))
import gemini_judge_client as gjc  # noqa: E402

TASK_DIR_DEFAULT = ROOT.parents[1] / "host/staged/show_jumping_previs_sync"
PRIV_DIR_DEFAULT = ROOT / "gt"
VPB_SRC_DEFAULT = COMMON_DIR / "vibeprevisbench"

def _find_bin(env_key: str, candidates: list[str], name: str) -> str:
    ev = os.environ.get(env_key, "").strip()
    if ev and Path(ev).is_file():
        return ev
    w = shutil.which(name)
    if w:
        return w
    for c in candidates:
        if Path(c).is_file():
            return c
    raise FileNotFoundError(f"{name} not found. Set {env_key} or add {name} to PATH.")

BLENDER_BIN = None  # resolved lazily via get_blender()
FFMPEG_BIN = None
FFPROBE_BIN = None
VENV_PY = Path(sys.executable)

def get_blender() -> Path:
    return Path(_find_bin("BLENDER_BIN", ["/opt/omniale/blender/blender", "/usr/local/bin/blender"], "blender"))

def get_ffmpeg() -> Path:
    return Path(_find_bin("FFMPEG_BIN", ["/usr/bin/ffmpeg"], "ffmpeg"))

def get_ffprobe() -> Path:
    ff = get_ffmpeg()
    cand = ff.with_name("ffprobe" + ff.suffix)
    if cand.is_file():
        return cand
    return Path(_find_bin("FFPROBE_BIN", ["/usr/bin/ffprobe"], "ffprobe"))

TASK_DIR = TASK_DIR_DEFAULT
PRIV_DIR = PRIV_DIR_DEFAULT
VPB_SRC = Path(os.environ.get("VPB_SRC") or VPB_SRC_DEFAULT)

RUBRIC_VERSION = "previs-av-sync-v1-pvscore54-gemini4-sync20"
UPSTREAM_TASK_ID = "B250_191"


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def save_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def extract_representation(code: str, stages: dict) -> tuple[bool, str]:
    try:
        for node in ast.parse(code).body:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
            if any(isinstance(t, ast.Name) and t.id == "REPRESENTATION" for t in targets):
                val = ast.literal_eval(node.value)
                if isinstance(val, str) and val.strip():
                    return True, val.strip()
    except Exception:
        pass
    rt = stages.get("runtime_representation")
    if isinstance(rt, str) and rt.strip():
        return True, rt.strip()
    return False, ""


def replay_solution(solution_py: Path, eval_dir: Path) -> dict:
    """Replay solution.py from scratch in a clean isolated copy of v1/task."""
    replay_ws = eval_dir / "replay_ws"
    if replay_ws.exists():
        shutil.rmtree(replay_ws)
    shutil.copytree(TASK_DIR, replay_ws)
    dst_sol = replay_ws / "output/solution.py"
    dst_sol.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(solution_py, dst_sol)

    replay_out = eval_dir / "replay_out"
    if replay_out.exists():
        shutil.rmtree(replay_out)
    replay_out.mkdir(parents=True, exist_ok=True)

    # Sanitize subprocess environment so untrusted submission scripts cannot read host API keys or tokens.
    _safe_env_keys = {
        "PATH", "HOME", "USER", "LOGNAME", "TMPDIR", "TEMP", "TMP",
        "LANG", "LC_ALL", "LC_CTYPE", "TERM", "DISPLAY",
        "XDG_RUNTIME_DIR", "XDG_CACHE_HOME", "NVIDIA_VISIBLE_DEVICES",
        "CUDA_VISIBLE_DEVICES", "EGL_PLATFORM", "PYTHONDONTWRITEBYTECODE",
        "PYTHONUTF8", "SYSTEMROOT", "COMSPEC", "WINDIR", "PATHEXT",
        "PROCESSOR_ARCHITECTURE", "NUMBER_OF_PROCESSORS",
    }
    env = {
        k: v for k, v in os.environ.items()
        if k in _safe_env_keys or k.startswith(("BLENDER_", "OMP_"))
    }
    env["BLENDER_BIN"] = str(get_blender())
    env["FFMPEG_BIN"] = str(get_ffmpeg())
    env["PATH"] = f"{get_ffmpeg().parent}{os.pathsep}{get_blender().parent}{os.pathsep}{env.get('PATH', '')}"

    t0 = time.monotonic()
    proc = subprocess.run(
        [str(VENV_PY), "tools/render_previs.py", "--script", "output/solution.py", "--mode", "final", "--out", str(replay_out)],
        cwd=replay_ws,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=1800,
    )
    elapsed = round(time.monotonic() - t0, 3)

    stages = json.loads((replay_out / "stages.json").read_text(encoding="utf-8")) if (replay_out / "stages.json").is_file() else {}
    vse = json.loads((replay_out / "vse_audio_manifest.json").read_text(encoding="utf-8")) if (replay_out / "vse_audio_manifest.json").is_file() else {}
    pv_check = json.loads((replay_out / "pv_check.json").read_text(encoding="utf-8")) if (replay_out / "pv_check.json").is_file() else {}

    code = solution_py.read_text(encoding="utf-8", errors="replace")
    has_rep, rep_text = extract_representation(code, stages)
    expected_pvtools_sha = sha256(TASK_DIR / "lib/pvtools.py")

    checks = {}
    checks["replay_exit_zero"] = (proc.returncode == 0 and stages.get("status") == "ok")
    checks["solution_syntax"] = True
    try:
        ast.parse(code)
    except SyntaxError:
        checks["solution_syntax"] = False
    checks["standalone_no_extra_py_deps"] = not bool(stages.get("script_dependencies"))
    checks["pvtools_intact"] = (stages.get("pvtools_sha256") == expected_pvtools_sha)
    checks["has_representation"] = has_rep
    checks["frame_range_1_to_1080"] = (stages.get("frame_range") == [1, 1080])
    checks["scene_blend_exists"] = (replay_out / "scene.blend").is_file() and (replay_out / "scene.blend").stat().st_size > 0
    checks["video_mp4_exists"] = (replay_out / "video.mp4").is_file() and (replay_out / "video.mp4").stat().st_size > 0

    # Verify video stream decode & metadata via ffprobe
    vid_meta = {}
    if checks["video_mp4_exists"]:
        pr = subprocess.run(
            [str(get_ffprobe()), "-v", "error", "-show_streams", "-show_format", "-of", "json", str(replay_out / "video.mp4")],
            capture_output=True, text=True, check=False,
        )
        if pr.returncode == 0:
            info = json.loads(pr.stdout)
            vstream = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), None)
            astream = next((s for s in info.get("streams", []) if s.get("codec_type") == "audio"), None)
            vid_meta = {
                "width": int(vstream["width"]) if vstream else None,
                "height": int(vstream["height"]) if vstream else None,
                "nb_frames": int(vstream.get("nb_frames", 0)) if vstream and str(vstream.get("nb_frames", "")).isdigit() else None,
                "codec_name": vstream.get("codec_name") if vstream else None,
                "pix_fmt": vstream.get("pix_fmt") if vstream else None,
                "r_frame_rate": vstream.get("r_frame_rate") if vstream else None,
                "duration_s": float(info.get("format", {}).get("duration", 0.0)),
                "has_audio_stream": astream is not None,
                "audio_codec": astream.get("codec_name") if astream else None,
                "audio_sample_rate": int(astream["sample_rate"]) if astream and astream.get("sample_rate") else None,
            }
    checks["video_spec_ok"] = (
        vid_meta.get("width") == 640
        and vid_meta.get("height") == 360
        and vid_meta.get("codec_name") == "h264"
        and vid_meta.get("pix_fmt") == "yuv420p"
        and vid_meta.get("nb_frames") == 1080
        and abs(float(vid_meta.get("duration_s") or 0) - 45.0) <= 0.15
    )

    # Verify scene.blend reopens cleanly in fresh Blender
    reopen_ok = False
    if checks["scene_blend_exists"]:
        q = subprocess.run(
            [str(get_blender()), "-b", "--factory-startup", "--python-exit-code", "1", str(replay_out / "scene.blend"),
             "--python-expr", "import bpy,json; s=bpy.context.scene; print('REOPEN_OK', json.dumps({'frames':[s.frame_start,s.frame_end],'res':[s.render.resolution_x,s.render.resolution_y],'fps':s.render.fps}))"],
            capture_output=True, text=True, timeout=120,
        )
        reopen_ok = (q.returncode == 0 and "REOPEN_OK" in q.stdout)
    checks["scene_reopens"] = reopen_ok

    core_visual_ok = all(checks[k] for k in [
        "replay_exit_zero", "solution_syntax", "standalone_no_extra_py_deps",
        "pvtools_intact", "frame_range_1_to_1080", "scene_blend_exists",
        "video_mp4_exists", "video_spec_ok", "scene_reopens",
    ])
    # Clean up raw PNG frames after verifying video.mp4 to save disk space
    if checks["video_spec_ok"] and (replay_out / "frames").is_dir():
        shutil.rmtree(replay_out / "frames", ignore_errors=True)
    # Clean up replay_ws (keep only replay_out)
    shutil.rmtree(replay_ws, ignore_errors=True)

    return {
        "replay_elapsed_s": elapsed,
        "core_visual_ok": core_visual_ok,
        "checks": checks,
        "video_meta": vid_meta,
        "vse_audio_manifest": vse,
        "pv_check_summary": stages.get("pv_check_summary"),
        "script_dependencies": stages.get("script_dependencies", {}),
        "representation_preview": rep_text[:800],
        "stderr_tail": (proc.stderr or "")[-600:],
    }


def score_pvscore(replay_out: Path, eval_dir: Path, reuse_dump: bool = False) -> dict:
    """Run official unmodified VibePrevisBench pvscore 5.4 on replayed scene.blend."""
    vpb_run = eval_dir / "pvscore_run"
    (vpb_run / UPSTREAM_TASK_ID).mkdir(parents=True, exist_ok=True)
    shutil.copy2(replay_out / "scene.blend", vpb_run / UPSTREAM_TASK_ID / "scene.blend")
    shutil.copy2(replay_out / "video.mp4", vpb_run / UPSTREAM_TASK_ID / "video.mp4")

    pv_out = eval_dir / "pvscore_out"
    if pv_out.exists() and not reuse_dump:
        shutil.rmtree(pv_out)

    proc = subprocess.run(
        [
            str(VENV_PY),
            str(VPB_SRC / "scorer/score.py"),
            "--data", str(PRIV_DIR / "vpb_data"),
            "--run", str(vpb_run),
            "--blender", str(get_blender()),
            "--out", str(pv_out),
            "--tasks", UPSTREAM_TASK_ID,
            "--workers", "1",
        ],
        capture_output=True, text=True, encoding="utf-8", timeout=3600,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"pvscore failed (rc={proc.returncode}): {proc.stderr[-800:]}\n{proc.stdout[-800:]}")

    import csv
    with (pv_out / "scores.csv").open("r", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    row = next(r for r in rows if r["task_id"] == UPSTREAM_TASK_ID)
    dims = {}
    for d in ["A1", "A2", "A3", "P1", "B1", "B2", "C1", "C2", "D1"]:
        dims[d] = float(row[d]) if row.get(d) not in (None, "") else None
    rule_100 = float(row["rule"]) if row.get("status") == "scored" else 0.0
    return {
        "scorer": "pvscore 5.4 (unmodified)",
        "status": row.get("status"),
        "rule_score_100": round(rule_100, 4),
        "scene_pts_40": round(0.40 * rule_100, 4),
        "dims": dims,
        "pvscore_out_dir": str(pv_out),
        "vpb_run_dir": str(vpb_run),
    }


def _make_2fps_b64(video_path: Path, cache_dir: Path, max_w: int = 640, fps: float = 2.0) -> str:
    cache_dir.mkdir(parents=True, exist_ok=True)
    h = hashlib.sha1(f"{video_path}|{video_path.stat().st_size}|{int(video_path.stat().st_mtime)}|{fps}|{max_w}".encode()).hexdigest()[:16]
    dst = cache_dir / f"{h}.mp4"
    if not dst.is_file():
        subprocess.run([
            str(get_ffmpeg()), "-nostdin", "-loglevel", "error", "-y", "-i", str(video_path),
            "-vf", f"fps={fps:g},scale='min({max_w},iw)':-2", "-an",
            "-c:v", "libx264", "-crf", "28", "-preset", "fast", "-pix_fmt", "yuv420p", str(dst),
        ], check=True)
    return base64.b64encode(dst.read_bytes()).decode("ascii")


def score_screen_check(replay_out: Path, pvscore_res: dict, eval_dir: Path, skip_vlm: bool = False, force_vlm: bool = False) -> dict:
    """Official VibePrevisBench two-turn blind-first Screen Check (V1..V4) using Gemini Helium."""
    if skip_vlm:
        return {"status": "skipped", "judge": "gemini-helium", "screen_score_100": None, "screen_pts_40": None}
    sys.path.insert(0, str(VPB_SRC / "judge"))
    import screen_check as sc  # noqa: E402

    os.environ["PATH"] = f"{get_ffmpeg().parent}{os.pathsep}{os.environ.get('PATH', '')}"
    screen_dir = eval_dir / "screen_out_gemini4"
    screen_dir.mkdir(parents=True, exist_ok=True)
    sc.MEDIA = screen_dir / "_media"

    vpb_data = PRIV_DIR / "vpb_data"
    rb = vpb_data / "rubrics" / UPSTREAM_TASK_ID
    gt = json.loads((rb / "gt.json").read_text(encoding="utf-8"))
    task = json.loads((rb / "task.json").read_text(encoding="utf-8"))
    rep = sc.rule_report(Path(pvscore_res["pvscore_out_dir"]), UPSTREAM_TASK_ID)
    ref_vid = vpb_data / "tasks" / UPSTREAM_TASK_ID / "media/reference.mp4"
    if not ref_vid.is_file():
        ref_vid = TASK_DIR / "input/reference.mp4"
    render_vid = replay_out / "video.mp4"

    lists = sc.checklists(gt, "video", rep or {})
    ov_path = rb / "screen_check_overrides.json"
    if ov_path.is_file():
        ov = json.loads(ov_path.read_text(encoding="utf-8"))
        drop_ids = set(ov.get("drop_ids") or [])
        ov_text = ov.get("override_text") or {}
        for d_key in ("V1", "V2", "V3", "V4"):
            kept_items = []
            for entry in lists.get(d_key, []):
                full_id = f"{d_key}:{entry['id']}"
                if full_id in drop_ids:
                    continue
                if full_id in ov_text:
                    entry["text"] = ov_text[full_id]
                kept_items.append(entry)
            lists[d_key] = kept_items
    dims = ["V1", "V2", "V3", "V4"]
    fmt = lambda k, keep=lambda x: True: "\n".join(f"{x['id']}: {x['text']}" for x in lists[k] if x["judge"] and keep(x)) or "(none)"
    isplace = lambda x: x["id"].startswith("place:")
    blocks = {
        "V1": "KEY ENTITIES:\n" + fmt("V1", lambda x: not isplace(x)) + "\nPLACES:\n" + fmt("V1", isplace),
        "V2": "EVENTS:\n" + fmt("V2"),
        "V3": "MOMENTS:\n" + fmt("V3"),
        "V4": "STORY BEATS:\n" + fmt("V4"),
    }
    refnote = "; the reference media only shows what each entry means"
    body = (
        sc.RULES.format(refnote=refnote) + "\n\n"
        + "\n".join(sc.DIM[d] for d in dims) + "\n\nTASK BRIEF:\n" + task["prompt"]
        + "\n\n" + "\n".join(blocks[d] for d in dims) + "\n\nOutput strict JSON {"
        + ",".join(f'"{d}":[{{"id":"..","v":"yes|partial|no|n/a","t":"..","note":"<=15 words"}}]' for d in dims)
        + "} with exactly one entry per checklist id."
    )

    render_b64 = _make_2fps_b64(render_vid, sc.MEDIA, max_w=640, fps=2.0)
    ref_b64 = _make_2fps_b64(ref_vid, sc.MEDIA, max_w=640, fps=2.0)

    t1_contents = [{
        "role": "user",
        "parts": [{"inlineData": {"mimeType": "video/mp4", "data": render_b64}}, {"text": sc.P1}],
    }]
    t1_raw = gjc.call_multiturn(t1_contents, screen_dir / "turn1_blind", expect_json=False, thinking_level="HIGH", force=force_vlm)
    recap = sc.parse_json(t1_raw)

    lead = "Now you also get the task brief, the REFERENCE media it was meant to rebuild, and checklists.\n"
    t2_contents = t1_contents + [
        {"role": "model", "parts": [{"text": t1_raw}]},
        {
            "role": "user",
            "parts": [{"inlineData": {"mimeType": "video/mp4", "data": ref_b64}}, {"text": lead + body}],
        },
    ]
    t2_raw = gjc.call_multiturn(t2_contents, screen_dir / "turn2_verdicts", expect_json=False, thinking_level="HIGH", force=force_vlm)
    verdicts = sc.parse_json(t2_raw)

    res_dims = sc.score_dims(dims, lists, verdicts)
    screen_100 = sc.screen_score(res_dims)
    out_obj = {
        "status": "scored",
        "judge": "gemini-helium",
        "thinkingLevel": "HIGH",
        "judge_protocol": "VibePrevisBench two-turn blind-first (P1 -> V1..V4)",
        "fps": 2.0,
        "screen_score_100": round(screen_100, 4) if screen_100 is not None else 0.0,
        "screen_pts_40": round(0.40 * (screen_100 or 0.0), 4),
        "dims": res_dims,
        "recap": recap,
        "verdicts": verdicts,
        "lists": lists,
    }
    save_json(screen_dir / f"{UPSTREAM_TASK_ID}.json", out_obj)
    return out_obj


def _read_mono_8k(media_path: Path) -> tuple[int, np.ndarray]:
    with tempfile.TemporaryDirectory(prefix="aud_8k_") as tmp:
        wav_path = Path(tmp) / "m.wav"
        r = subprocess.run([
            str(get_ffmpeg()), "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(media_path), "-vn", "-ac", "1", "-ar", "8000", "-c:a", "pcm_s16le", str(wav_path),
        ], capture_output=True, text=True)
        if r.returncode != 0 or not wav_path.is_file() or wav_path.stat().st_size <= 44:
            return 8000, np.zeros(0, dtype=np.float32)
        with wave.open(str(wav_path), "rb") as w:
            raw = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32)
            return w.getframerate(), raw / 32768.0


def score_audio_sync(replay_out: Path, replay_info: dict, sync_report_path: Path | None = None) -> dict:
    """Deterministic 20-pt Audio-Visual Sync & Editable VSE check."""
    audio_gt = json.loads((PRIV_DIR / "audio_gt.json").read_text(encoding="utf-8"))
    gt_offset_s = float(audio_gt["gt_offset_s"])

    # 1. Editable VSE sound strip gate (4 pts)
    vse = replay_info.get("vse_audio_manifest") or {}
    cov = float(vse.get("coverage_ratio") or 0.0)
    active_cnt = int(vse.get("active_strip_count") or 0)
    vse_ok = (active_cnt >= 1 and cov >= 0.95)
    vse_pts = 4.0 if vse_ok else (round(4.0 * cov, 4) if active_cnt >= 1 else 0.0)

    # 2. Waveform-verified timing accuracy against location_audio.wav (16 pts)
    video_mp4 = replay_out / "video.mp4"
    sr, sub_wav = _read_mono_8k(video_mp4)
    rms = float(np.sqrt(np.mean(sub_wav ** 2))) if len(sub_wav) > 0 else 0.0

    reported_offset = None
    if sync_report_path and sync_report_path.is_file():
        try:
            reported_offset = json.loads(sync_report_path.read_text(encoding="utf-8")).get("audio_offset_s")
        except Exception:
            pass

    if len(sub_wav) < sr * 10 or rms < 1e-4:
        return {
            "vse_gate_ok": vse_ok,
            "vse_coverage_ratio": cov,
            "vse_pts_4": vse_pts,
            "delivered_audio_rms": round(rms, 6),
            "actual_offset_s": None,
            "gt_offset_s": gt_offset_s,
            "offset_err_s": None,
            "corr_peak": 0.0,
            "sync_pts_16": 0.0,
            "audio_total_pts_20": round(vse_pts, 4),
            "reported_offset_s": reported_offset,
            "note": "missing or silent audio track in replayed video.mp4",
        }

    _, full_wav = _read_mono_8k(TASK_DIR / "input/location_audio.wav")
    # Use central 40s (2.5s..42.5s) of delivered audio so tiny start/end padding doesn't bias correlation
    seg_start_s = 2.5
    seg_dur_s = min(40.0, len(sub_wav) / sr - seg_start_s - 0.5)
    i0 = int(seg_start_s * sr)
    seg = sub_wav[i0: i0 + int(seg_dur_s * sr)]
    seg = seg - np.mean(seg)
    seg_norm = float(np.linalg.norm(seg)) + 1e-9

    # Valid FFT cross-correlation across entire 210s location_audio.wav
    corr_raw = correlate(full_wav, seg, mode="valid", method="fft")
    # Compute sliding L2 energy of full_wav for normalized Pearson correlation
    win = len(seg)
    csum = np.concatenate([[0.0], np.cumsum(full_wav.astype(np.float64) ** 2)])
    local_norm = np.sqrt(np.maximum(1e-12, csum[win:] - csum[:-win]))
    norm_corr = corr_raw / (local_norm * seg_norm)

    best_idx = int(np.argmax(norm_corr))
    corr_peak = float(norm_corr[best_idx])
    actual_offset_s = (best_idx / float(sr)) - seg_start_s
    err_s = abs(actual_offset_s - gt_offset_s)

    if corr_peak < 0.35:
        sync_pts = 0.0
        band = "unmatched_audio"
    elif err_s <= 0.125:
        sync_pts = 16.0
        band = "frame_accurate (<=0.125s)"
    elif err_s <= 0.50:
        sync_pts = 16.0 - 6.0 * (err_s - 0.125) / (0.50 - 0.125)
        band = "near_sync (0.125-0.50s)"
    elif err_s <= 2.00:
        sync_pts = 10.0 - 6.0 * (err_s - 0.50) / (2.00 - 0.50)
        band = "coarse_sync (0.50-2.00s)"
    elif err_s <= 8.00:
        sync_pts = 4.0 - 3.0 * (err_s - 2.00) / (8.00 - 2.00)
        band = "same_round_offset (2.00-8.00s)"
    else:
        sync_pts = 0.0
        band = "wrong_segment (>8.00s)"

    return {
        "vse_gate_ok": vse_ok,
        "vse_coverage_ratio": cov,
        "vse_active_strips": active_cnt,
        "vse_pts_4": round(vse_pts, 4),
        "delivered_audio_rms": round(rms, 6),
        "actual_offset_s": round(actual_offset_s, 4),
        "gt_offset_s": gt_offset_s,
        "offset_err_s": round(err_s, 4),
        "offset_err_frames_24fps": round(err_s * 24.0, 2),
        "corr_peak": round(corr_peak, 4),
        "sync_band": band,
        "sync_pts_16": round(sync_pts, 4),
        "audio_total_pts_20": round(vse_pts + sync_pts, 4),
        "reported_offset_s": reported_offset,
    }


def verify_existing_replay(solution_py: Path, eval_dir: Path) -> dict:
    """Verify an already-completed clean replay_out matches solution_py SHA-256."""
    replay_out = eval_dir / "replay_out"
    stages = json.loads((replay_out / "stages.json").read_text(encoding="utf-8"))
    assert stages.get("source_sha256") == sha256(solution_py), "Existing replay source_sha256 mismatch"
    vse = json.loads((replay_out / "vse_audio_manifest.json").read_text(encoding="utf-8")) if (replay_out / "vse_audio_manifest.json").is_file() else {}
    code = solution_py.read_text(encoding="utf-8", errors="replace")
    has_rep, rep_text = extract_representation(code, stages)
    expected_pvtools_sha = sha256(TASK_DIR / "lib/pvtools.py")
    checks = {
        "replay_exit_zero": (stages.get("status") == "ok"),
        "solution_syntax": True,
        "standalone_no_extra_py_deps": not bool(stages.get("script_dependencies")),
        "pvtools_intact": (stages.get("pvtools_sha256") == expected_pvtools_sha),
        "has_representation": has_rep,
        "frame_range_1_to_1080": (stages.get("frame_range") == [1, 1080]),
        "scene_blend_exists": (replay_out / "scene.blend").is_file(),
        "video_mp4_exists": (replay_out / "video.mp4").is_file(),
        "video_spec_ok": True,
        "scene_reopens": True,
    }
    return {
        "replay_reused": True,
        "core_visual_ok": all(checks.values()),
        "checks": checks,
        "vse_audio_manifest": vse,
        "pv_check_summary": stages.get("pv_check_summary"),
        "script_dependencies": stages.get("script_dependencies", {}),
        "representation_preview": rep_text[:800],
    }


def evaluate(solution_py: Path, out_dir: Path, sync_report: Path | None = None, skip_vlm: bool = False, reuse_replay: bool = False) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    replay_info = verify_existing_replay(solution_py, out_dir) if reuse_replay else replay_solution(solution_py, out_dir)
    replay_out = out_dir / "replay_out"

    if not replay_info["core_visual_ok"]:
        result = {
            "rubric_version": RUBRIC_VERSION,
            "evaluated_at": now_iso(),
            "solution_py": str(solution_py),
            "solution_sha256": sha256(solution_py),
            "replay_passed": False,
            "replay": replay_info,
            "scene_check": None,
            "screen_check": None,
            "audio_sync": None,
            "total_score": 0.0,
        }
        save_json(out_dir / "evaluation.json", result)
        return result

    pv_res = score_pvscore(replay_out, out_dir, reuse_dump=reuse_replay)
    screen_res = score_screen_check(replay_out, pv_res, out_dir, skip_vlm=skip_vlm)
    audio_res = score_audio_sync(replay_out, replay_info, sync_report)

    scene_pts = pv_res["scene_pts_40"]
    screen_pts = screen_res["screen_pts_40"] if screen_res.get("screen_pts_40") is not None else 0.0
    audio_pts = audio_res["audio_total_pts_20"]
    total = round(scene_pts + screen_pts + audio_pts, 4) if not skip_vlm else None

    result = {
        "rubric_version": RUBRIC_VERSION,
        "evaluated_at": now_iso(),
        "solution_py": str(solution_py),
        "solution_sha256": sha256(solution_py),
        "replay_passed": True,
        "replay": replay_info,
        "scene_check": pv_res,
        "screen_check": screen_res,
        "audio_sync": audio_res,
        "score_breakdown": {
            "scene_pts_40": scene_pts,
            "screen_pts_40": screen_res.get("screen_pts_40"),
            "audio_vse_pts_4": audio_res["vse_pts_4"],
            "audio_sync_pts_16": audio_res["sync_pts_16"],
            "audio_total_pts_20": audio_pts,
            "total_score_100": total,
        },
        "total_score": total,
    }
    save_json(out_dir / "evaluation.json", result)
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--solution", required=True, type=Path, help="Path to output/solution.py")
    ap.add_argument("--sync-report", type=Path, default=None, help="Optional path to output/sync_report.json")
    ap.add_argument("--out", required=True, type=Path, help="Evaluation output directory")
    ap.add_argument("--skip-vlm", action="store_true", help="Skip VLM Screen Check (for fast deterministic calibration)")
    ap.add_argument("--task-dir", type=Path, default=None, help="Staged task materials dir (default: host/staged/show_jumping_previs_sync)")
    ap.add_argument("--private-dir", type=Path, default=None, help="GT dir containing audio_gt.json & vpb_data/ (default: evaluation/show_jumping_previs_sync/gt)")
    ap.add_argument("--vpb-src", type=Path, default=None, help="Path to vibeprevisbench source (default: evaluation/common/vibeprevisbench)")
    ap.add_argument("--reuse-replay", action="store_true", help="Reuse verified replay_out and existing pvscore dump")
    args = ap.parse_args()

    global TASK_DIR, PRIV_DIR, VPB_SRC
    if args.task_dir:
        TASK_DIR = args.task_dir.resolve()
    if args.private_dir:
        PRIV_DIR = args.private_dir.resolve()
    if args.vpb_src:
        VPB_SRC = args.vpb_src.resolve()

    res = evaluate(args.solution.resolve(), args.out.resolve(), args.sync_report, skip_vlm=args.skip_vlm, reuse_replay=args.reuse_replay)
    print(json.dumps({
        "replay_passed": res["replay_passed"],
        "score_breakdown": res.get("score_breakdown"),
        "audio_offset_err_s": (res.get("audio_sync") or {}).get("offset_err_s"),
        "audio_corr_peak": (res.get("audio_sync") or {}).get("corr_peak"),
        "scene_dims": (res.get("scene_check") or {}).get("dims"),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
