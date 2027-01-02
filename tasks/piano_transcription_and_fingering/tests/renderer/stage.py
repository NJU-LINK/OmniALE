"""Run one native piano measurement job."""
from pathlib import Path
import sys
from worker import execute
from content_error import ContentError
from common import write

if __name__ == '__main__':
    job = Path(sys.argv[1])
    try:
        result = execute(job)
    except ContentError as exc:
        write(job / 'output/content-failure.json', {'reason': str(exc)})
    else:
        raise SystemExit(result['returncode'])
