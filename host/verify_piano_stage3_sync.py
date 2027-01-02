"""Check byte-for-byte Stage 3 verifier parity across the two piano tasks."""
from hashlib import sha256
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1] / 'tasks'
TASKS = ('piano_transcription_and_fingering', 'chordal_piano_animation')


def fingerprints(root):
    return {p.relative_to(root).as_posix(): sha256(p.read_bytes()).hexdigest()
            for p in root.rglob('*') if p.is_file() and p.relative_to(root).parts[0] != 'ground_truth'
            and p.relative_to(root).as_posix() not in ('rubric.yaml', 'calibration_samples/archived_measurements.json')}


def rubric(root):
    contents = (root/'rubric.yaml').read_bytes()
    for key in (b'task_id', b'scoring_version', b'source_scoring_version', b'judge_protocol'):
        pattern = rb'^( +"' + key + rb'": )"[^"\r\n]*"'
        contents, count = re.subn(pattern, rb'\1""', contents, flags=re.MULTILINE)
        if count != 1:
            raise SystemExit(f'Expected one {key.decode()} value in {root / "rubric.yaml"}')
    return sha256(contents).hexdigest()


def main():
    a, b = (ROOT/task/'tests' for task in TASKS)
    left, right = map(fingerprints, (a, b))
    differences = [key for key in sorted(left.keys() | right.keys()) if left.get(key) != right.get(key)]
    if differences:
        raise SystemExit('Verifier byte mismatches:\n' + '\n'.join(differences))
    if any(path.endswith('.pyc') or '__pycache__' in path.split('/') for path in left):
        raise SystemExit('Bytecode found inside the verifier')
    if rubric(a) != rubric(b):
        raise SystemExit('Rubric differs outside the task-specific fields')
    print(f'{len(left)} verifier files have identical SHA-256 hashes. Normalized rubric hashes match.')


if __name__ == '__main__':
    main()
