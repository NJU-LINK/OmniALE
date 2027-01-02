"""Independent full decode, relocated REAPER replay and frozen stem-sum tolerance."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import numpy as np
import soundfile as sf

try:
    from .delivery_layout import normalize_stem_paths
except ImportError:
    from delivery_layout import normalize_stem_paths

ROOT = Path("/submission")
OUT = Path("/result/native")
PRIMARY = ("T1.mp4", "scene.blend", "delivery.json")
REQUIRED = ("T1.mp4", "scene.blend", "delivery.json", "README.md")


def resolve_submission(root):
    """Prefer the submission root when it holds primary deliverables; avoid stray root README shadowing submission/."""
    root = Path(root).resolve()
    if any((root / name).exists() or (root / name).is_symlink() for name in PRIMARY):
        return root
    legacy = root / "submission"
    if not legacy.is_symlink() and legacy.is_dir() and any(
        (legacy / name).exists() or (legacy / name).is_symlink() for name in PRIMARY
    ):
        return legacy.resolve()
    if any((root / name).exists() or (root / name).is_symlink() for name in REQUIRED):
        return root
    if not legacy.is_symlink() and legacy.is_dir() and any(
        (legacy / name).exists() or (legacy / name).is_symlink() for name in REQUIRED
    ):
        return legacy.resolve()
    return root


SUB = resolve_submission(ROOT)


def write(name, data):
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / name).write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def execute(args, timeout=180, env=None):
    return subprocess.run(
        list(map(str, args)),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=timeout,
        env=env,
        check=False,
    ).returncode


def local(name):
    p = (SUB / name).resolve()
    if not p.is_relative_to(SUB) or not p.is_file():
        raise ValueError("Invalid declared delivery path")
    return p


def compare(a, b):
    aa, ar = sf.read(a, always_2d=True, dtype="float64")
    bb, br = sf.read(b, always_2d=True, dtype="float64")
    r = {
        "same_shape": aa.shape == bb.shape,
        "same_sample_rate": ar == br,
        "a_sample_rate": ar,
        "b_sample_rate": br,
        "a_frames": len(aa),
        "b_frames": len(bb),
    }
    bits = {"PCM_U8": 8, "PCM_S8": 8, "PCM_16": 16, "PCM_24": 24, "PCM_32": 32}
    depths = [bits[x] for x in [sf.info(a).subtype, sf.info(b).subtype] if x in bits]
    tol = max(1e-5, 2 * 2.0 ** (-min(depths))) if depths else 1e-5
    r["tolerance"] = tol
    if r["same_shape"] and ar == br:
        diff = aa - bb
        r.update(
            max_abs_difference=float(np.abs(diff).max()),
            rms_difference=float(np.sqrt(np.mean(diff**2))),
        )
        r["passed"] = r["max_abs_difference"] <= tol
    else:
        r["passed"] = False
    return r


def main():
    global SUB
    SUB = resolve_submission(ROOT)
    OUT.mkdir(parents=True, exist_ok=True)
    ffmpeg = shutil.which("ffmpeg")
    results = {}
    for view in ("T1",):
        cmd = [
            ffmpeg,
            "-nostdin",
            "-hide_banner",
            "-v",
            "info",
            "-xerror",
            "-i",
            str(SUB / f"{view}.mp4"),
            "-map",
            "0:v:0",
            "-map",
            "0:a:0",
            "-f",
            "null",
            "-",
        ]
        write(
            f"video-decode-command-{view}.json",
            {
                "command": cmd,
                "version": subprocess.check_output([ffmpeg, "-version"], text=True).splitlines()[0],
            },
        )
        results[view] = execute(cmd)
    write(
        "video-decode-result.json",
        {"exit_codes": results, "passed": all(code == 0 for code in results.values())},
    )
    d = json.loads((SUB / "delivery.json").read_text())
    stem_paths = normalize_stem_paths(d)
    mix = local(d["mix"])
    local(d["reaper_project"])
    a, sr = sf.read(mix, always_2d=True, dtype="float64")
    total = np.zeros_like(a)
    bits = {"PCM_U8": 8, "PCM_S8": 8, "PCM_16": 16, "PCM_24": 24, "PCM_32": 32}
    depths = [bits[sf.info(mix).subtype]] if sf.info(mix).subtype in bits else []
    rows = []
    valid = True
    for name in stem_paths:
        p = local(name)
        b, br = sf.read(p, always_2d=True, dtype="float64")
        info = sf.info(p)
        same = b.shape == a.shape and br == sr
        rows.append(
            {
                "path": name,
                "sample_rate": br,
                "frames": len(b),
                "channels": b.shape[1],
                "subtype": info.subtype,
                "aligned": same,
            }
        )
        if info.subtype in bits:
            depths.append(bits[info.subtype])
        if same:
            total += b
        else:
            valid = False
    tolerance = 1e-5
    error = float(np.abs(total - a).max()) if valid else None
    write(
        "stem-reconstruction.json",
        {
            "stems": rows,
            "mix_sample_rate": sr,
            "mix_frames": len(a),
            "mix_channels": a.shape[1],
            "tolerance": tolerance,
            "policy": "1e-5 full scale",
            "max_abs_difference": error,
            "passed": bool(valid and error <= tolerance),
        },
    )
    tracks = []
    timestamps = []
    mix_correlations = []
    for view in ("T1",):
        filename = str(SUB / f"{view}.mp4")
        stream = json.loads(
            subprocess.check_output(
                [
                    shutil.which("ffprobe"),
                    "-v",
                    "error",
                    "-select_streams",
                    "a:0",
                    "-show_entries",
                    "stream=start_time,duration,sample_rate,channels",
                    "-of",
                    "json",
                    filename,
                ]
            )
        )["streams"][0]
        timestamps.append(stream)
        audio = subprocess.check_output(
            [
                ffmpeg,
                "-nostdin",
                "-v",
                "error",
                "-i",
                str(SUB / f"{view}.mp4"),
                "-map",
                "0:a:0",
                "-ar",
                str(sr),
                "-ac",
                str(a.shape[1]),
                "-f",
                "f32le",
                "-",
            ]
        )
        tracks.append(np.frombuffer(audio, dtype="<f4"))
        samples = tracks[-1].reshape(-1, a.shape[1])
        length = min(len(a), len(samples))
        mix_slice = a[:length].ravel()
        clip_slice = samples[:length].ravel().astype("float64")
        normalization = np.linalg.norm(mix_slice) * np.linalg.norm(clip_slice)
        mix_correlations.append(
            float(np.dot(mix_slice, clip_slice) / normalization) if normalization else None
        )
    write(
        "shared-mix.json",
        {
            "views": ["T1"],
            "streams": timestamps,
            "sample_rate_compared": sr,
            "channels_compared": a.shape[1],
            "samples_per_channel": [len(track) // a.shape[1] for track in tracks],
            "correlation_with_lossless_mix": mix_correlations,
        },
    )
    import re

    meta = json.loads(
        subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", filename]
        )
    )
    v = next(x for x in meta["streams"] if x["codec_type"] == "video")
    u = next(x for x in meta["streams"] if x["codec_type"] == "audio")
    spec = (
        v["width"],
        v["height"],
        v["codec_name"],
        int(v["nb_frames"]),
        v["avg_frame_rate"],
        u["codec_name"],
        int(u["sample_rate"]),
        u["channels"],
    ) == (1280, 720, "h264", 210, "30/1", "aac", 48000, 2)
    spec = (
        spec
        and abs(float(meta["format"]["duration"]) - 7) < 0.002
        and abs(float(u["start_time"])) < 0.002
        and abs(float(u["duration"]) - 7) < 0.002
    )
    wave = all(
        sf.info(p).subtype == "FLOAT" and sf.info(p).format in ("WAV", "WAVEX")
        for p in [mix, *map(local, stem_paths)]
    )
    wave = (
        wave
        and sr == 48000
        and a.shape == (336000, 2)
        and len(set(stem_paths)) >= 2
        and d["mix"] not in stem_paths
    )
    pk = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-i",
            str(mix),
            "-af",
            "loudnorm=print_format=json",
            "-f",
            "null",
            "-",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    peak = re.findall(r'"input_tp"\s*:\s*"([^"]+)"', pk.stderr)[-1]
    write(
        "spec.json",
        {
            "video": spec,
            "wav": wave,
            "peak": peak,
            "correlation": mix_correlations[0],
            "metadata": meta,
        },
    )
    relocated = OUT / "relocated"
    shutil.copytree(SUB, relocated, symlinks=True)
    render = OUT / "reaper-render"
    render.mkdir()
    lua = """local R=reaper
local f=assert(io.open('/result/native/reaper-load.txt','w'))
f:write('REAPER '..R.GetAppVersion()..'\\nTracks '..R.CountTracks(0)..'\\nItems '..R.CountMediaItems(0)..'\\n')
for i=0,R.CountTracks(0)-1 do
 local tr=R.GetTrack(0,i)
 local ok,name=R.GetTrackName(tr)
 f:write('TRACK '..i..' '..name..' ITEMS '..R.CountTrackMediaItems(tr)..' FX '..R.TrackFX_GetCount(tr)..' ENVELOPES '..R.CountTrackEnvelopes(tr)..'\\n')
end
for i=0,R.CountMediaItems(0)-1 do
 local item=R.GetMediaItem(0,i)
 for j=0,R.CountTakes(item)-1 do
  local source=R.GetMediaItemTake_Source(R.GetTake(item,j))
  while R.GetMediaSourceParent(source) do source=R.GetMediaSourceParent(source) end
  local path=R.GetMediaSourceFileName(source,'')
  if path~='' then local h=io.open(path,'rb');f:write((h and 'OK ' or 'MISSING ')..path..'\\n');if h then h:close() end end
 end
end
f:close()
R.GetSetProjectInfo_String(0,'RENDER_FILE','/result/native/reaper-render',true)
R.GetSetProjectInfo_String(0,'RENDER_PATTERN','validation-replay',true)
R.GetSetProjectInfo(0,'RENDER_BOUNDSFLAG',0,true)
R.GetSetProjectInfo(0,'RENDER_STARTPOS',0,true)
R.GetSetProjectInfo(0,'RENDER_ENDPOS',7,true)
R.GetSetProjectInfo(0,'RENDER_TAILFLAG',0,true)
R.Main_SaveProjectEx(0,'/result/native/replay.rpp',0)
R.Main_OnCommand(40004,0)
"""
    prepare = OUT / "prepare.lua"
    prepare.write_text(lua)
    cfg = OUT / "reaper.ini"
    env = {
        **os.environ,
        "HOME": "/tmp/eval-home/reaper",
        "XDG_CONFIG_HOME": "/tmp/eval-home/reaper/config",
    }
    Path(env["HOME"]).mkdir(parents=True, exist_ok=True)
    base = ["xvfb-run", "-a", "reaper", "-nosplash", "-newinst", "-cfgfile", str(cfg)]
    first = execute(
        [*base, str(relocated / d["reaper_project"]), str(prepare)],
        timeout=90,
        env=env,
    )
    text = (OUT / "reaper-load.txt").read_text() if (OUT / "reaper-load.txt").exists() else ""
    missing = [x for x in text.splitlines() if x.startswith("MISSING ")]
    tracks = next((int(x.split()[1]) for x in text.splitlines() if x.startswith("Tracks ")), 0)
    report = {
        "reopen_exit_code": first,
        "loaded": bool(text),
        "tracks": tracks,
        "missing_sources": missing,
        "processing_override": "Only relocation, explicit export path and 0-7 second bounds. Candidate items, effects, automation and mix unchanged.",
    }
    if text and (OUT / "replay.rpp").exists():
        second = execute(
            [*base, "-renderproject", str(OUT / "replay.rpp")],
            timeout=240,
            env=env,
        )
        files = [
            p
            for p in render.iterdir()
            if p.is_file() and p.suffix.lower() in {".wav", ".flac", ".aif", ".aiff"}
        ]
        report.update(render_exit_code=second, rendered_files=[p.name for p in files])
        if len(files) == 1:
            report["comparison"] = compare(files[0], mix)
    report["passed"] = bool(
        report["loaded"]
        and tracks >= 2
        and not missing
        and report.get("comparison", {}).get("passed")
    )
    write("reaper-replay.json", report)


if __name__ == "__main__":
    main()
