"""Bind independently performed gate inspections and their logs to a submission.

This utility packages existing inspection evidence. It does not perform native
replay, inspect media semantics, or infer passing outcomes from filenames.
"""
import argparse
import datetime
import hashlib
from pathlib import Path
from types import SimpleNamespace

from review_io import TASK_ID, dump, hashes, load, native_gates


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--submission', type=Path, required=True)
    parser.add_argument('--observations', type=Path, required=True,
                        help='Existing gates[] observations with actual artifact_path files')
    parser.add_argument('--inspector', required=True)
    parser.add_argument('--output', type=Path, required=True,
                        help='New JSON report next to the observations and their evidence files')
    args = parser.parse_args()
    source = args.observations.resolve()
    target = args.output.resolve()
    if target.exists() or target.parent != source.parent:
        parser.error('Write a new report alongside the existing evidence observations')
    if target.is_relative_to(args.submission.resolve()):
        parser.error('Independent gate reports must remain outside the candidate submission')
    observations = load(source)
    rows = observations['gates']
    for row in rows:
        for item in row.get('evidence', []):
            name = item['artifact_path']
            if not isinstance(name, str) or '\\' in name or ':' in name or any(p in ['', '.', '..'] for p in name.split('/')):
                parser.error('Evidence paths must be POSIX files under the observation directory')
            path = (source.parent / name).resolve()
            if not path.is_relative_to(source.parent) or not path.is_file():
                parser.error('Evidence artifact does not exist within the evidence directory')
            if path.is_relative_to(args.submission.resolve()):
                parser.error('Independent evidence cannot be a file inside the candidate submission')
            with path.open('rb') as stream:
                item['sha256'] = hashlib.file_digest(stream, 'sha256').hexdigest()
    report = {'task_id': TASK_ID, 'inspector': args.inspector,
              'reviewed_at': datetime.datetime.now(datetime.timezone.utc).isoformat(),
              'submission_files_sha256': hashes(args.submission), 'gates': rows}
    dump(target, report)
    # Same validation used by evaluator.py: a template/missing evidence is not a pass.
    outcomes = native_gates(SimpleNamespace(submission=args.submission.resolve(), gate_review=target),
                            report['submission_files_sha256'])
    print({'report': str(target), 'gate_states': {row['check']: row['status'] for row in outcomes}})


if __name__ == '__main__':
    main()
