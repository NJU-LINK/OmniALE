import argparse
import json
import subprocess
from pathlib import Path

from media import ROOT, SOURCE, media_gate, packet_signature
from similarity import decode, measure

TRACKS = ('lead_vocal', 'acoustic_guitar', 'electric_guitar', 'cymbals')
GT = ROOT / 'tests/ground_truth'


def score_track(path, target, mix, signature):
    try:
        audio = media_gate(path, signature)
    except (FileNotFoundError, PermissionError, subprocess.TimeoutExpired):
        raise
    except (ValueError, KeyError, TypeError, OSError, IndexError, ZeroDivisionError, subprocess.SubprocessError) as exc:
        return dict(status='invalid', reason=str(exc)[:240], R=None, C=None, score=0.0, windows=[])
    reference = decode(GT / (target + '.wav'))
    return dict(status='scored', **measure(audio, reference, mix))


def summarize(tracks):
    values = [tracks[name]['score'] for name in TRACKS]
    average = sum(values) / len(values)
    return dict(mean=round(average, 4), weakest=min(values),
                score=round(0.7 * average + 0.3 * min(values), 2))


def evaluate(submission):
    report = dict(schema_version='1.0', task_id='concert_four_stem_separation',
                  revision='four-stems-v1', passed=None)
    if submission.is_symlink() or not submission.is_dir():
        return dict(report, status='hard_gate_failed', reason='Expected a regular output directory',
                    score=0.0, tracks={})
    expected = {name + '.mp4' for name in TRACKS}
    names = {p.name for p in submission.iterdir()} if submission.is_dir() else set()
    if names - expected:
        return dict(report, status='hard_gate_failed', reason='Unexpected entries in output',
                    extra_files=sorted(names - expected), score=0.0, tracks={})
    mix = decode(SOURCE)
    signature = packet_signature(SOURCE)
    tracks = {name: score_track(submission / (name + '.mp4'), name, mix, signature)
              for name in TRACKS}
    status = 'scored' if all(row['status'] == 'scored' for row in tracks.values()) else 'partial_or_invalid'
    return dict(report, status=status, tracks=tracks, **summarize(tracks))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--submission', type=Path)
    parser.add_argument('directory', nargs='?', type=Path)
    parser.add_argument('--report', '--output', type=Path, default=Path('eval_result.json'))
    args = parser.parse_args()
    result = evaluate(args.submission or args.directory)
    args.report.parent.mkdir(exist_ok=True, parents=True)
    args.report.write_text(json.dumps(result, indent=2) + '\n')
    print(result['status'], result['score'], flush=True)
