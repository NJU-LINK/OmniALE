#!/usr/bin/env python3
"""OmniALE host evaluation entry point."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
TARGET = REPO_ROOT / "evaluation" / "bilingual_sdh_film_subtitling" / "tools" / "evaluate_sdh_v4.py"


def main() -> int:
    if not TARGET.is_file():
        print(f"ERROR: evaluator target not found: {TARGET}", file=sys.stderr)
        return 2
    proc = subprocess.run([sys.executable, str(TARGET), *sys.argv[1:]])
    return int(proc.returncode)


if __name__ == "__main__":
    raise SystemExit(main())
