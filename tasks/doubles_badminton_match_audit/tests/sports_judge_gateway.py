"""Send one host-built 03A request through the existing judge transport."""
import hashlib
import json
import os
from pathlib import Path
import sys


def main():
    job = json.load(sys.stdin)
    engine = os.environ.get('OMNIALE_EVALUATION_DIR') or str(Path(__file__).resolve().parents[3] / 'evaluation')
    if (job['model'], job['thinking'], job['temperature']) != ('gemini-helium', 'HIGH', 0):
        raise ValueError('Unexpected sampled review settings')
    sys.path[:0] = [engine, str(Path(engine).parent)]
    from auto_score_evidence import request
    media = []
    for item in job['media']:
        path = Path(item['path'])
        if hashlib.sha256(path.read_bytes()).hexdigest() != item['sha256']:
            raise ValueError('Attachment hash mismatch')
        media.append((item['label'], path))
    prompt = job['prompt'] + chr(10) + json.dumps(job['units'], ensure_ascii=False)
    result = request(prompt, media, dict(model=job['model'], thinking=job['thinking']))
    print(json.dumps(result, ensure_ascii=True))


if __name__ == '__main__':
    main()
