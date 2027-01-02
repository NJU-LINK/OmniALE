"""Check the organizer's read-only mount before starting or grading Case 10."""
import argparse
import hashlib
import json
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1]


def verify_materials(materials):
    failures = []
    manifest = json.loads((PACKAGE / "environment/materials-manifest.json").read_text())
    for row in manifest:
        path = materials / row["path"]
        try:
            if path.stat().st_size != row["bytes"]:
                failures.append(f"Size mismatch: {row['path']}")
                continue
            with path.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            if digest != row["sha256"]:
                failures.append(f"Edition mismatch: {row['path']}")
        except OSError as error:
            failures.append(f"{row['path']}: {error.strerror}")
    return failures


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("materials", type=Path)
    failures = verify_materials(parser.parse_args().materials)
    if failures:
        parser.exit(1, "\n".join(failures) + "\n")
    print("Registered materials verified.")
