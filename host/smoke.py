"""Exercise an actual deterministic scorer using a synthetic, deliberately incomplete prediction."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TASK = ROOT / 'tasks/guitar_masked_note_recovery'


def main():
    if not (TASK / 'tests/ground_truth/events.json').is_file():
        raise SystemExit('Install guitar references first: see docs/PUBLIC_ASSETS.md#host-only-references')
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp)
        submission = work / 'output'
        submission.mkdir()
        events = [dict(event_id=f'E{group}_{i:02}', start_sec=None, pitches=[])
                  for group, count in enumerate((14, 13, 14, 13, 9), 1) for i in range(1, count + 1)]
        (submission / 'reconstructed_notes.json').write_text(json.dumps({'events': events}), encoding='utf8')
        report = work / 'result.json'
        subprocess.run([sys.executable, str(TASK / 'tests/evaluator.py'), '--submission', str(submission),
                        '--output', str(report)], check=True)
        result = json.loads(report.read_bytes())
        if result['score'] != 0 or result['status'] != 'score_complete':
            raise RuntimeError(f'Unexpected evaluator response: {result["status"]}')


if __name__ == '__main__':
    main()
