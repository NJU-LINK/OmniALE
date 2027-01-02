"""Verify the exact staged candidate tree on the organizer host."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

TASK = Path(__file__).resolve().parents[1]


def check_streams(root, ffprobe):
    def probe(name):
        out = subprocess.check_output([
            ffprobe, "-v", "error", "-show_streams", "-of", "json",
            str(root / "media" / name),
        ])
        return json.loads(out)["streams"]

    video, audio = probe("guitar_masked.mp4")
    pcm, = probe("guitar_masked.wav")
    if (video["codec_name"], video["width"], video["height"], video["r_frame_rate"],
            int(video["nb_frames"])) != ("h264", 1344, 1080, "24/1", 2999):
        raise ValueError("Unexpected video properties")
    for stream, codec in [(audio, "aac"), (pcm, "pcm_s24le")]:
        if (stream["codec_name"], int(stream["sample_rate"]), stream["channels"]) != (codec, 48000, 2):
            raise ValueError("Unexpected audio properties")
    if int(pcm["duration_ts"]) != 5998551 or pcm["time_base"] != "1/48000":
        raise ValueError("Unexpected sample count")


def check(root, cache=None):
    manifest = json.loads((TASK / "materials.json").read_bytes())
    expected = {row["path"]: row for row in manifest["files"]}
    if cache is None:
        names = {f.relative_to(root).as_posix() for f in root.rglob("*")}
        if names != set(expected) | {"media"} or (root / "media").is_symlink():
            raise ValueError("Staged tree must contain exactly the six declared inputs")
    for name, entry in expected.items():
        base = cache if cache is not None and entry["source"] == "authorized-cache" else root
        file = base / name
        if (file.is_symlink() or file.resolve() != file or not file.is_file()
                or file.stat().st_nlink != 1):
            raise ValueError(f"Invalid material {name}")
        with file.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if digest != entry["sha256"] or file.stat().st_size != entry["bytes"]:
            raise ValueError(f"Checksum or size mismatch for {name}")
    template = json.loads((root / "events.template.json").read_bytes())["events"]
    ids = [f"E{i}_{j:02d}" for i, n in enumerate((14, 13, 14, 13, 9), 1) for j in range(1, n + 1)]
    if template != [{"event_id": key, "start_sec": None, "pitches": []} for key in ids]:
        raise ValueError("Expected empty event slots")
    return len(expected)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--materials", type=Path, help="Staged six-file tree")
    group.add_argument("--cache", type=Path, help="Verify media directly in the source cache")
    parser.add_argument("--probe", action="store_true")
    parser.add_argument("--ffprobe", default="ffprobe")
    args = parser.parse_args()
    root = (args.materials or TASK / "environment" / "materials").resolve(strict=True)
    cache = args.cache.resolve(strict=True) if args.cache else None
    count = check(root, cache)
    if args.probe:
        check_streams(cache or root, args.ffprobe)
    print(json.dumps({"verified": count, "probe": args.probe}))


if __name__ == "__main__":
    main()
