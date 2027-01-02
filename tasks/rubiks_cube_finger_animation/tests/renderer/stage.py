"""Run one Rubik Blender or Shotcut measurement job."""
from pathlib import Path
import sys
from common import read
from worker import execute

if __name__ == '__main__':
    job = Path(sys.argv[1])
    request = read(job / 'request.json')
    with (job / 'render.log').open('w', encoding='utf-8') as log:
        execute(job, job / 'output', request['kind'], read(job / 'spec.json'), request['timeout'], log)
