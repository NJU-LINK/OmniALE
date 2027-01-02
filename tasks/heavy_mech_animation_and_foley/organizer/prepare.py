"""Verify and optionally stage local files. No network access."""

import argparse
import hashlib
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def check(path, row):
    if not path.is_file() or path.stat().st_size != row["bytes"]:
        raise ValueError(f"Missing or unexpected size: {path}")
    if hashlib.sha256(path.read_bytes()).hexdigest() != row["sha256"]:
        raise ValueError(f"Checksum mismatch: {path}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument(
        "--packaged-cache",
        action="store_true",
        help="Use environment/materials and tests/ground_truth under cache",
    )
    parser.add_argument("--stage", action="store_true")
    args = parser.parse_args()
    plan = []
    for folder, target, manifest in [
        ("materials", "environment/materials", "materials.json"),
        ("ground_truth", "tests/ground_truth", "tests/GT_FREEZE.json"),
    ]:
        for row in json.loads((ROOT / manifest).read_text(encoding="utf8"))["files"]:
            dest = ROOT / target / row["path"]
            source = (
                dest
                if row.get("source") == "repository"
                else args.cache / (target if args.packaged_cache else folder) / row["path"]
            )
            check(source, row)
            if dest.exists():
                check(dest, row)
            else:
                plan.append((source, dest, row))
    if args.stage:
        for source, dest, row in plan:
            dest.parent.mkdir(parents=True, exist_ok=True)
            with source.open("rb") as inp, dest.open("xb") as out:
                shutil.copyfileobj(inp, out)
            check(dest, row)
    print("Local inputs and ground truth verified.")


if __name__ == "__main__":
    main()
