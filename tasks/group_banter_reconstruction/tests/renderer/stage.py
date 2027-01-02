"""Run one Sprite Blender or Shotcut measurement job."""
import sys
from pathlib import Path
from worker import execute

if __name__ == '__main__':
    raise SystemExit(execute(Path(sys.argv[1]))['returncode'])
