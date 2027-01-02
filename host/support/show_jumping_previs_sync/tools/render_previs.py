#!/usr/bin/env python3
"""Managed Blender 5.2.2 Previs + VSE Audio Renderer (Windows/cross-platform).

Usage:
  # Fast keyframe preview + pv_check() self-audit:
  python tools/render_previs.py --script output/solution.py --mode preview --frames 1,60,180,360,540,720,900,1080 --out work/preview

  # Full 1080-frame (45.00 s @ 24 fps, 640x360) Workbench render + VSE audio mixdown + scene.blend + video.mp4:
  python tools/render_previs.py --script output/solution.py --mode final --out output
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

DEFAULT_FPS = 24
DEFAULT_FRAME_COUNT = 1080
DEFAULT_RES = [640, 360]

BLENDER_SCRIPT = r'''
import hashlib
import json
import os
from pathlib import Path
import sys
import time
import traceback
import bpy


def configure_workbench(scene):
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.display.shading.light = "STUDIO"
    scene.display.shading.color_type = "MATERIAL"
    scene.display.shading.show_shadows = True
    scene.display.shading.show_cavity = True
    scene.display.render_aa = "8"


def collect_vse_audio(scene, fps, frame_start, frame_end):
    se = scene.sequence_editor
    strips_list = []
    covered_frames = set()
    if se is not None:
        all_strips = getattr(se, "strips_all", None)
        if all_strips is None:
            all_strips = getattr(se, "sequences_all", [])
        for st in all_strips:
            if getattr(st, "type", "") != "SOUND":
                continue
            snd = getattr(st, "sound", None)
            raw_fp = getattr(snd, "filepath", "") if snd else ""
            abs_fp = bpy.path.abspath(raw_fp) if raw_fp else ""
            c_start = float(getattr(st, "content_start", getattr(st, "frame_start", 1.0)))
            l_handle = int(round(float(getattr(st, "left_handle", getattr(st, "frame_final_start", 1)))))
            r_handle = int(round(float(getattr(st, "right_handle", getattr(st, "frame_final_end", frame_end + 1)))))
            s_offset = float(getattr(st, "sound_offset", 0.0))
            vol = float(getattr(st, "volume", 1.0))
            mute = bool(getattr(st, "mute", False))
            ov_start = max(frame_start, l_handle)
            ov_end = min(frame_end + 1, r_handle)
            active = (not mute) and (vol > 0.0) and bool(abs_fp) and Path(abs_fp).is_file() and (ov_end > ov_start)
            if active:
                covered_frames.update(range(ov_start, ov_end))
            src_start_s = ((ov_start - c_start) / float(fps)) + s_offset
            strips_list.append({
                "name": st.name,
                "channel": int(getattr(st, "channel", 1)),
                "raw_filepath": raw_fp,
                "abs_filepath": str(Path(abs_fp).resolve()) if abs_fp and Path(abs_fp).exists() else abs_fp,
                "file_exists": bool(abs_fp) and Path(abs_fp).is_file(),
                "content_start": c_start,
                "left_handle": l_handle,
                "right_handle": r_handle,
                "sound_offset": s_offset,
                "volume": vol,
                "mute": mute,
                "active": active,
                "overlap_frames": [ov_start, ov_end],
                "timeline_delay_s": round((ov_start - frame_start) / float(fps), 6),
                "source_start_s": round(src_start_s, 6),
                "play_duration_s": round(max(0, ov_end - ov_start) / float(fps), 6),
            })
    total_frames = max(1, frame_end - frame_start + 1)
    return {
        "fps": fps,
        "frame_range": [frame_start, frame_end],
        "strips": strips_list,
        "active_strip_count": sum(1 for s in strips_list if s["active"]),
        "covered_frame_count": len(covered_frames),
        "coverage_ratio": round(len(covered_frames) / total_frames, 4),
    }


def main():
    job = json.loads(Path(sys.argv[sys.argv.index("--") + 1]).read_text(encoding="utf-8"))
    workspace = Path(job["workspace"]).resolve()
    out_dir = Path(job["out_dir"]).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    state = {
        "status": "running",
        "mode": job["mode"],
        "blender": bpy.app.version_string,
        "stages": [],
    }
    os.environ["PV_INPUT_DIR"] = str(workspace / "input")
    sys.path.insert(0, str(workspace / "lib"))
    bytecode, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        import pvtools
        state["pvtools_version"] = pvtools.VERSION
        state["pvtools_sha256"] = hashlib.sha256(Path(pvtools.__file__).read_bytes()).hexdigest()
    except Exception as exc:
        state["pvtools_error"] = f"{type(exc).__name__}: {exc}"
        pvtools = None
    finally:
        sys.dont_write_bytecode = bytecode

    def save_state():
        (out_dir / "stages.json").write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def run_stage(name, fn):
        state["active_stage"] = name
        save_state()
        t0 = time.monotonic()
        try:
            fn()
        except BaseException:
            state["status"] = "failed"
            state["error"] = traceback.format_exc()
            state["stages"].append({"name": name, "sec": round(time.monotonic() - t0, 3), "ok": False})
            save_state()
            print(state["error"], flush=True)
            raise
        state["stages"].append({"name": name, "sec": round(time.monotonic() - t0, 3), "ok": True})
        save_state()

    code_path = Path(job["code_file"]).resolve()
    namespace = {"__name__": "__main__", "__file__": str(code_path), "__builtins__": __builtins__}
    configure_workbench(bpy.context.scene)

    def execute_model_code():
        code_bytes = code_path.read_bytes()
        state["source_sha256"] = hashlib.sha256(code_bytes).hexdigest()
        dependencies = {}
        generated = set()
        active = [True]

        def audit(event, args):
            if not active[0] or event != "open" or not isinstance(args[0], (str, bytes)):
                return
            try:
                p = Path(os.fsdecode(args[0])).resolve()
            except Exception:
                return
            mode = args[1] if len(args) > 1 else "r"
            if (p.suffix != ".py" or workspace not in p.parents or p == code_path
                    or (workspace / "lib") in p.parents):
                return
            if isinstance(mode, str) and any(flag in mode for flag in "wx"):
                generated.add(p)
                return
            if isinstance(mode, str) and "a" in mode:
                return
            if p in generated:
                return
            active[0] = False
            try:
                if p.is_file():
                    dependencies[p.relative_to(workspace).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
            finally:
                active[0] = True

        sys.addaudithook(audit)
        try:
            exec(compile(code_bytes, str(code_path), "exec"), namespace)
        finally:
            active[0] = False
            state["script_dependencies"] = dependencies
            rep_val = namespace.get("REPRESENTATION")
            if isinstance(rep_val, str) and rep_val.strip():
                state["runtime_representation"] = rep_val.strip() + "\n"
            save_state()

    run_stage("model_code", execute_model_code)

    scene = bpy.context.scene
    res = job["res"]
    fps = int(job["fps"])

    def configure_render():
        if callable(namespace.get("setup_render")):
            namespace["setup_render"](res, fps)
        if scene.render.engine != "CYCLES":
            configure_workbench(scene)
        scene.render.resolution_x, scene.render.resolution_y = res
        scene.render.resolution_percentage = 100
        scene.render.fps, scene.render.fps_base = fps, 1.0
        scene.render.image_settings.file_format = "PNG"
        scene.display.shading.color_type = "MATERIAL"
        gray = bpy.data.materials.new("_BA_DefaultGray")
        gray.diffuse_color = (0.8, 0.8, 0.8, 1.0)
        for obj in scene.objects:
            if getattr(obj.data, "materials", None) is not None and not len(obj.data.materials):
                obj.data.materials.append(gray)
        if scene.render.engine == "CYCLES":
            for material in bpy.data.materials:
                if not material.use_nodes:
                    color = tuple(material.diffuse_color)
                    material.use_nodes = True
                    shader = material.node_tree.nodes.get("Principled BSDF")
                    if shader:
                        shader.inputs["Base Color"].default_value = color
        if scene.camera is None:
            raise ValueError("model did not set scene.camera")
        if scene.frame_start != 1 or scene.frame_end < scene.frame_start:
            raise ValueError(f"expected valid frame range starting at 1, got [{scene.frame_start}, {scene.frame_end}]")

    run_stage("setup_render", configure_render)
    state.update(
        frame_range=[scene.frame_start, scene.frame_end],
        fps=fps,
        engine=scene.render.engine,
        resolution=res,
    )

    if pvtools is not None:
        def run_pv_check():
            rep = pvtools.pv_check()
            (out_dir / "pv_check.json").write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            state["pv_check_summary"] = {
                "missing_listed_entities": rep.get("missing_entities", rep.get("missing", [])),
                "untagged_count": len(rep.get("untagged", [])),
                "unknown_classes": rep.get("unknown_classes", []),
            }
        run_stage("pv_check", run_pv_check)

    def inspect_vse():
        vse_info = collect_vse_audio(scene, fps, scene.frame_start, scene.frame_end)
        (out_dir / "vse_audio_manifest.json").write_text(json.dumps(vse_info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        state["vse_audio_summary"] = {
            "active_strip_count": vse_info["active_strip_count"],
            "coverage_ratio": vse_info["coverage_ratio"],
        }
    run_stage("vse_inspect", inspect_vse)

    run_stage("save_blend", lambda: bpy.ops.wm.save_as_mainfile(filepath=str(out_dir / "scene.blend"), compress=True, copy=True))

    frames_dir = out_dir / "frames"
    frames_dir.mkdir(exist_ok=True)
    frame_list = job["frames"]
    if not frame_list:
        frame_list = list(range(scene.frame_start, scene.frame_end + 1))

    def render_frames():
        rendered = 0
        for f in frame_list:
            if f < scene.frame_start or f > scene.frame_end:
                continue
            scene.frame_set(f)
            scene.render.filepath = str(frames_dir / f"f_{f:04d}.png")
            bpy.ops.render.render(write_still=True)
            rendered += 1
        state["rendered_frames"] = rendered

    run_stage("render_frames", render_frames)
    state["status"] = "ok"
    state.pop("active_stage", None)
    save_state()
    print("PREVIS_RENDER_DONE", flush=True)


if __name__ == "__main__":
    try:
        main()
    except BaseException:
        raise SystemExit(1)
'''


def find_blender() -> str:
    env_bin = os.environ.get("BLENDER_BIN")
    if env_bin and Path(env_bin).is_file():
        return env_bin
    found = shutil.which("blender")
    if found:
        return found
    for cand in [
        "/opt/omniale/blender/blender",
        "/usr/local/bin/blender",
        r"C:\Program Files\Blender Foundation\Blender 5.2\blender.exe",
    ]:
        if Path(cand).is_file():
            return cand
    raise FileNotFoundError("Blender 5.2.2 not found. Set BLENDER_BIN or add blender to PATH.")


def find_ffmpeg() -> str:
    env_bin = os.environ.get("FFMPEG_BIN")
    if env_bin and Path(env_bin).is_file():
        return env_bin
    found = shutil.which("ffmpeg")
    if found:
        return found
    raise FileNotFoundError("ffmpeg not found on PATH. Set FFMPEG_BIN or install ffmpeg.")


def mix_vse_audio(vse_manifest: dict, out_wav: Path, ffmpeg: str) -> bool:
    """Deterministically mix active VSE sound strips over [frame_start..frame_end] via FFmpeg."""
    active = [s for s in vse_manifest.get("strips", []) if s.get("active")]
    if not active:
        return False
    fps = float(vse_manifest["fps"])
    f0, f1 = vse_manifest["frame_range"]
    total_dur = (f1 - f0 + 1) / fps

    cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error"]
    filter_parts = []
    # Base silent bed of exact total duration so output WAV is always exact length
    cmd += ["-f", "lavfi", "-t", f"{total_dur:.6f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]
    mix_inputs = ["[0:a]"]

    in_idx = 0
    for st in active:
        src_start = float(st["source_start_s"])
        dur = float(st["play_duration_s"])
        delay_ms = max(0, int(round(float(st["timeline_delay_s"]) * 1000.0)))
        vol = float(st.get("volume", 1.0))
        if src_start < 0:
            # Strip audio begins after timeline ov_start -> shift delay forward and start at 0
            delay_ms += int(round((-src_start) * 1000.0))
            dur = max(0.0, dur + src_start)
            src_start = 0.0
        if dur <= 0.001:
            continue
        in_idx += 1
        cmd += ["-ss", f"{src_start:.6f}", "-t", f"{dur:.6f}", "-i", st["abs_filepath"]]
        chain = f"[{in_idx}:a]aformat=sample_rates=48000:channel_layouts=stereo,volume={vol:.4f}"
        if delay_ms > 0:
            chain += f",adelay={delay_ms}|{delay_ms}"
        chain += f"[a{in_idx}]"
        filter_parts.append(chain)
        mix_inputs.append(f"[a{in_idx}]")

    if len(mix_inputs) == 1:
        return False
    filter_parts.append(
        "".join(mix_inputs)
        + f"amix=inputs={len(mix_inputs)}:duration=first:dropout_transition=0:normalize=0,"
        + f"atrim=0:{total_dur:.6f},asetpts=PTS-STARTPTS[aout]"
    )
    cmd += ["-filter_complex", ";".join(filter_parts), "-map", "[aout]", "-ac", "2", "-ar", "48000", "-c:a", "pcm_s16le", str(out_wav)]
    subprocess.run(cmd, check=True)
    return out_wav.is_file() and out_wav.stat().st_size > 44


def parse_frames(spec: str | None) -> list[int]:
    if not spec:
        return []
    out = set()
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            out.update(range(int(a), int(b) + 1))
        else:
            out.add(int(part))
    return sorted(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--script", required=True, type=Path, help="Path to standalone bpy script (e.g. output/solution.py)")
    ap.add_argument("--mode", choices=["preview", "final"], default="preview")
    ap.add_argument("--frames", help="Comma-separated frames or ranges for preview mode (e.g. 1,60,180,360-365)")
    ap.add_argument("--out", required=True, type=Path, help="Output directory")
    ap.add_argument("--fps", type=int, default=DEFAULT_FPS)
    ap.add_argument("--width", type=int, default=DEFAULT_RES[0])
    ap.add_argument("--height", type=int, default=DEFAULT_RES[1])
    ap.add_argument("--threads", type=int, default=4)
    args = ap.parse_args()

    workspace = Path.cwd().resolve()
    script_path = args.script.resolve()
    if not script_path.is_file():
        sys.exit(f"Script not found: {script_path}")

    out_dir = args.out.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    if args.mode == "final":
        frames_dir = out_dir / "frames"
        if frames_dir.exists():
            shutil.rmtree(frames_dir)

    blender = find_blender()
    ffmpeg = find_ffmpeg()
    frames = parse_frames(args.frames) if args.mode == "preview" else []
    if args.mode == "preview" and not frames:
        frames = [1, 120, 240, 360, 480, 600, 720, 840, 960, 1080]

    with tempfile.TemporaryDirectory(prefix="previs_job_") as tmp:
        tmp_path = Path(tmp)
        runner_py = tmp_path / "_blender_exec.py"
        job_json = tmp_path / "job.json"
        runner_py.write_text(BLENDER_SCRIPT, encoding="utf-8")
        job_json.write_text(json.dumps({
            "workspace": str(workspace),
            "code_file": str(script_path),
            "out_dir": str(out_dir),
            "mode": args.mode,
            "res": [args.width, args.height],
            "fps": args.fps,
            "frames": frames,
        }), encoding="utf-8")

        t0 = time.monotonic()
        log_path = out_dir / "blender.log"
        cmd = [blender, "-b", "--factory-startup", "-t", str(args.threads), "--python-exit-code", "1",
               "--python", str(runner_py), "--", str(job_json)]
        with log_path.open("wb") as lf:
            proc = subprocess.run(cmd, cwd=workspace, stdout=lf, stderr=subprocess.STDOUT)
        blender_sec = round(time.monotonic() - t0, 3)

    stages_path = out_dir / "stages.json"
    stages = json.loads(stages_path.read_text(encoding="utf-8")) if stages_path.is_file() else {}
    if proc.returncode != 0 or stages.get("status") != "ok":
        err = stages.get("error") or log_path.read_text(encoding="utf-8", errors="replace")[-1200:]
        print(json.dumps({"status": "failed", "exit_code": proc.returncode, "blender_sec": blender_sec, "error": err}, ensure_ascii=False, indent=2))
        sys.exit(1)

    report = {
        "status": "ok",
        "mode": args.mode,
        "blender": stages.get("blender"),
        "blender_sec": blender_sec,
        "frame_range": stages.get("frame_range"),
        "rendered_frames": stages.get("rendered_frames"),
        "script_dependencies": stages.get("script_dependencies", {}),
        "pv_check_summary": stages.get("pv_check_summary"),
        "vse_audio_summary": stages.get("vse_audio_summary"),
        "scene_blend": str(out_dir / "scene.blend"),
    }

    if args.mode == "final":
        f0, f1 = stages["frame_range"]
        vse_manifest = json.loads((out_dir / "vse_audio_manifest.json").read_text(encoding="utf-8"))
        mix_wav = out_dir / "vse_mixdown.wav"
        mix_wav.unlink(missing_ok=True)
        has_audio = mix_vse_audio(vse_manifest, mix_wav, ffmpeg)
        video_out = out_dir / "video.mp4"
        ff_cmd = [
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
            "-framerate", str(args.fps),
            "-start_number", str(f0),
            "-i", str(out_dir / "frames/f_%04d.png"),
        ]
        if has_audio:
            ff_cmd += ["-i", str(mix_wav), "-map", "0:v:0", "-map", "1:a:0", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-shortest"]
        else:
            ff_cmd += ["-map", "0:v:0", "-an"]
        ff_cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(video_out)]
        subprocess.run(ff_cmd, check=True)
        report["video_mp4"] = str(video_out)
        report["has_audio"] = has_audio
        if has_audio:
            report["vse_mixdown_wav"] = str(mix_wav)

    (out_dir / "render_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
