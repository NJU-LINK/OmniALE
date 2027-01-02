#!/usr/bin/env python3
"""Private Berry Contact evaluator. Run from a verifier isolated from the agent."""
import argparse
import json
import os
from pathlib import Path
import shutil
import stat
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent / 'scoring'))
from config import TASK, TESTS, load, read, sha
from evaluate import measure
from task_score import assemble
from gemini_api import GeminiJudgeClient
from visual_judge.qualification import collect, replay


def is_link(path):
    info = path.lstat()
    # Windows junctions are mount-point reparse records, distinct from symlinks.
    return stat.S_ISLNK(info.st_mode) or (
        getattr(info, 'st_reparse_tag', 0) == getattr(stat, 'IO_REPARSE_TAG_MOUNT_POINT', -1)
    )


def submission_hashes(root):
    if not root.is_dir() or is_link(root):
        raise ValueError('Expected a direct submission directory')
    resolved_root = root.resolve()
    result = {}
    for path in sorted(root.rglob('*')):
        if is_link(path) or not path.resolve().is_relative_to(resolved_root):
            raise ValueError('Linked submission paths are not allowed')
        if path.is_file():
            result[path.relative_to(root).as_posix()] = sha(path)
        elif not path.is_dir():
            raise ValueError('Special submission files are not allowed')
    return result


def verify_render_replay(hashes):
    fixture = TESTS / 'calibration_samples'
    manifest = read(fixture / 'render_replay_manifest.json')
    for name, expected in manifest['project_files'].items():
        if hashes.get(name) != expected:
            raise ValueError('Offline render evidence does not match the project and sound dependency')
    source_result = fixture / 'native_source_measurement.json'
    if sha(source_result) != manifest['native_source_measurement_sha256']:
        raise ValueError('Offline source measurement changed')
    historical = read(source_result)['submission_sha256']
    if {k: v for k, v in hashes.items() if k != 'film.mp4'} != {k: v for k, v in historical.items() if k != 'film.mp4'}:
        raise ValueError('Offline render replay permits changes only to film.mp4')
    render = fixture / 'render_replay'
    if submission_hashes(render) != manifest['render_files']:
        raise ValueError('Offline render evidence changed')
    return render


def run(submission, out, blender='blender', *, judge_client=None, mock_ballots=None, calibration_replay=False):
    if judge_client is not None and mock_ballots is not None:
        raise ValueError('Select one judge source')
    submission, out = submission.absolute(), out.resolve()
    if out.is_relative_to(submission.resolve()) or submission.resolve().is_relative_to(out):
        raise ValueError('Keep scoring output separate from the submission')
    rubric = load()
    out.mkdir(parents=True)
    metadata = {'objective_source': 'native_extraction', 'submission_sha256': {}}
    details = {}
    try:
        hashes = submission_hashes(submission)
    except ValueError as exc:
        result = assemble(rubric, {'delivery_files': False}, reason=str(exc))
    else:
        metadata['submission_sha256'] = hashes
        try:
            required = {'scene.blend', 'film.mp4'}
            metadata['missing'] = sorted(name for name in (*required, 'notes.md')
                                         if name not in hashes or not (submission / name).stat().st_size)
            if required.intersection(metadata['missing']):
                result = assemble(rubric, {'delivery_files': False}, reason='missing_required_delivery')
            else:
                reference = TASK / 'environment/materials/media/reference_silent.mp4'
                judge = replay(mock_ballots, hashes, sha(reference)) if mock_ballots else None
                if judge_client is not None:
                    judge = lambda: collect(judge_client, reference, submission / 'film.mp4', out / 'judge_evidence')
                evidence = None
                if calibration_replay:
                    evidence = verify_render_replay(hashes)
                    metadata['objective_source'] = 'archived_independent_blender_render'
                result, details = measure(submission, out, blender, rubric, judge, render_replay=evidence)
                if submission_hashes(submission) != hashes:
                    raise RuntimeError('Submission changed during scoring')
        except Exception as exc:
            result = assemble(rubric, {}, reason=str(exc))
            result['status'] = 'environment_or_evaluator_failure'
    result['evidence'].update(metadata)
    (out / 'details.json').write_text(json.dumps(details, indent=2, allow_nan=False) + '\n', encoding='utf-8')
    (out / 'eval_result.json').write_text(json.dumps(result, indent=2, allow_nan=False) + '\n', encoding='utf-8')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('submission', type=Path)
    parser.add_argument('--out', required=True, type=Path, help='new verifier output directory')
    parser.add_argument('--blender', default=shutil.which('blender') or 'blender')
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--offline-mock-ballots', type=Path)
    source.add_argument('--live-judge', action='store_true', help='use Gemini via GEMINI_API_KEY')
    parser.add_argument('--calibration-replay', action='store_true', help='use the verifier-owned archived fixture')
    args = parser.parse_args()
    if args.calibration_replay and not args.offline_mock_ballots:
        parser.error('--calibration-replay requires --offline-mock-ballots')
    client = None
    if args.live_judge:
        try:
            client = GeminiJudgeClient(os.environ.get("GEMINI_API_KEY", "").strip())
        except ValueError as exc:
            parser.error(str(exc))
    result = run(args.submission, args.out, args.blender, mock_ballots=args.offline_mock_ballots, judge_client=client,
                 calibration_replay=args.calibration_replay)
    print(json.dumps({key: result[key] for key in ('status', 'score', 'passed', 'pass_criteria_status')}))
    return {'scored': 0, 'offline_mock_scored': 0, 'hard_gate_failed': 1,
            'environment_or_evaluator_failure': 2, 'scoring_incomplete': 3}[result['status']]


if __name__ == '__main__':
    raise SystemExit(main())
