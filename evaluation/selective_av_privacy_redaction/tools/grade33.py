"""v3.3 reuses v3.2's A1-A4 evidence checks. Only face and cross-scene pooling change.

Supports grading one or multiple run directories in a single invocation so heavy models
(Whisper x3, SepFormer, FaceNet/MTCNN, RapidOCR) are loaded only once.
"""
import argparse
import json
import os
from pathlib import Path
from risk import HIDDEN, aggregate, face_score


def evaluate(sid, output, models):
    import grade_case_v3_2 as old
    inputs = old.PUBLIC_DIR if sid == 'dev_field' else old.HELDOUT_DIR
    gt = old.GT_DIR / f'{sid}_gt.json'
    result = old.evaluate_video(sid, inputs / f'{sid}.mp4', output / f'{sid}_redacted.mp4',
                                output / f'{sid}_audit.json', gt, models)
    if result['valid']:
        score, groups = face_score(result['face_details'], json.loads(gt.read_text())['shots'])
        result['face_groups'] = groups
        result['total'] = round(result['total'] - result['axis1_faces'] + round(score, 4), 4)
        result['axis1_faces'] = round(score, 4)
    return result


def grade_one(run_dir: Path, models):
    import grade_case_v3_2 as old
    sub, replay = run_dir / 'output', run_dir / 'heldout_out'
    log = json.loads((replay / 'exec_log.json').read_text())
    if set(log) != set(HIDDEN) or any(
        x['returncode'] in (125, 126, 127) and x.get('inner_wall_sec') is None
        for x in log.values()
    ):
        raise RuntimeError(f'Incomplete replay or Docker failure in {run_dir}; no score')
    issues = old.static_audit(sub / 'project')
    scenes = {}
    for sid in ('dev_field',) + HIDDEN:
        if sid in log and log[sid]['returncode']:
            r = dict(total=0., valid=False, error='redactor failed', execution=log[sid])
        else:
            r = evaluate(sid, sub if sid == 'dev_field' else replay, models)
        print(f'[{run_dir.name}]', sid, r['total'], r.get('error', ''), flush=True)
        scenes[sid] = r
        (run_dir / f'{sid}_score.json').write_text(json.dumps(r, indent=1, default=str))
    risk = aggregate(scenes)
    review = not scenes['dev_field']['valid'] or any('banned' in i or 'network' in i for i in issues)
    out = dict(
        grader_version='field-privacy-v3.3',
        scenes=scenes,
        static_audit=issues,
        aggregation=risk,
        review_required=review,
        final_score=None if review else risk['score'],
    )
    (run_dir / 'eval_raw_autoscore.json').write_text(json.dumps(out, indent=1, default=str))
    print(f'[{run_dir.name}] FINAL', out['final_score'], flush=True)
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('run', nargs='+', type=Path,
                        help='One or more run directories (each containing output/ and heldout_out/)')
    parser.add_argument('--device', choices=('auto', 'cuda', 'cpu'), default=None,
                        help='Inference device for Whisper/SepFormer/FaceNet (default: FPR_DEVICE or auto)')
    parser.add_argument('--threads', type=int, default=None,
                        help='CPU threads for PyTorch/faster-whisper when on CPU (default: FPR_THREADS or 8)')
    a = parser.parse_args()
    if a.device is not None:
        os.environ['FPR_DEVICE'] = a.device
    if a.threads is not None:
        os.environ['FPR_THREADS'] = str(a.threads)
    import grade_case_v3_2 as old
    models = old.load_models()
    for run_dir in a.run:
        grade_one(run_dir, models)


if __name__ == '__main__':
    main()
