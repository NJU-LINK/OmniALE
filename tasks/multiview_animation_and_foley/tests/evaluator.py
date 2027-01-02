"""Standard result adapter around the Phoenix measurement engine."""
from argparse import Namespace
import os
from pathlib import Path
import shutil
import sys
import tempfile
from gate_errors import InfrastructureError, ReviewError
from review_io import HERE, arguments, dump, hashes, independent_review, load, finish, preflight
import phoenix_engine as engine

COMMON = Path(__file__).resolve().parent / "../../../evaluation/common"
helium = None
if (COMMON / "helium_review.py").is_file():
    sys.path.insert(0, str(COMMON.resolve()))
    import helium_review as helium


def extra(parser):
    if helium:
        helium.add_evaluator_arguments(parser)
    parser.add_argument('--audio-layout', type=Path,
                        help='Organizer JSON listing all external source recordings for automatic review')
    parser.add_argument('--measurement-dir', type=Path,
                        help='New directory for measurement, or existing output from this packaged engine')
    parser.add_argument('--blender', type=Path)
    parser.add_argument('--ffmpeg-dir', type=Path)
    parser.add_argument('--metrics-runtime', type=Path)
    parser.add_argument('--threads', default=8, type=int)
    parser.add_argument('--gpu', action='store_true')


def prepare_audio_review(args):
    delivery = load(args.submission / 'delivery.json')
    layout = load(args.audio_layout) if args.audio_layout else delivery
    if layout.get('mix') != delivery['mix'] or layout.get('stems') != delivery['stems']:
        raise ReviewError('The audio layout must match the mix and stems in delivery.json')
    if 'sources' not in layout:
        raise ReviewError('Provide --audio-layout with the complete external source list, or sources in delivery.json')
    root, key = helium.start_evaluator_review(args)
    layout_path = root / 'audio-layout.json'
    dump(layout_path, {field: layout[field] for field in ('mix', 'stems', 'sources')})
    packet = root / 'packet'
    engine.prepare_audio(Namespace(submission=args.submission, output=packet,
                                   ffmpeg=args.ffmpeg, layout=layout_path))
    media = load(packet / 'media-manifest.json')['files']
    prompt = (packet / 'AUDIO_JUDGE.md').read_text(encoding='utf-8-sig')
    (packet / 'prompt.txt').write_text(prompt + (
        '\nUse attachment labels as media_access keys. Record accessed as a boolean per attachment. '
        'Use an items array with id, score, reason and time_range_s per entry. '
        'Write time_range_s as a JSON array [start, end] of two numbers in seconds (0 <= start < end <= 6). '
        'Set status to scored only if all media were inspected and all ten items can be judged. Otherwise use unscored. '
        'The evaluator adds media hashes, reviewer identity and external calibration records.\n'
    ), encoding='utf-8')
    dump(packet / 'judge-plan.json', {'units': [{
        'id': 'audio_review', 'prompt': 'prompt.txt',
        'media': [{'label': asset['file'], 'path': asset['file']} for asset in media],
    }]})
    return helium.review_from_packet(args, 'multiview_animation_and_foley', root, key)


def check_ok(checks, name):
    return any(row['check'] == name and row['status'] == 'ok' for row in (checks or {}).get('checks', []))


def resolve_blender(explicit):
    if explicit:
        return explicit
    for candidate in (
        os.environ.get('BLENDER_BIN'),
        shutil.which('blender'),
        '/opt/omniale/blender/blender',
    ):
        if candidate and Path(candidate).is_file():
            return Path(candidate)
    return None


def evaluate_submission(args, manifest, checks):
    engine.verify_kit()
    visual_ok = (check_ok(checks, 'required:scene.blend')
                 and check_ok(checks, 'required:T1.mp4')
                 and check_ok(checks, 'media:T1.mp4:video'))
    audio_ok = (check_ok(checks, 'required:T1.mp4')
                and check_ok(checks, 'media:T1.mp4')
                and check_ok(checks, 'audible_soundtrack')
                and check_ok(checks, 'required:delivery.json')
                and check_ok(checks, 'phoenix_delivery_index_and_project_paths')
                and check_ok(checks, 'finite_nonzero_lossless_mix'))

    components = {'geometry': 0.0, 'SSIM': 0.0, 'IoU': 0.0, 'audio': None}
    details = {'visual_delivered': visual_ok, 'audio_delivered': audio_ok}

    if visual_ok:
        folder = args.measurement_dir
        if folder is None:
            candidate_folder = args.output.resolve().with_name(args.output.name + '.measurements')
            if candidate_folder.exists():
                obj_file = candidate_folder / 'objective-score.json'
                same_sub = False
                if obj_file.is_file():
                    try:
                        same_sub = load(obj_file).get('submission_files_sha256') == manifest
                    except (OSError, ValueError):
                        same_sub = False
                if same_sub:
                    folder = candidate_folder
                else:
                    out_parent = args.output.resolve().parent
                    out_parent.mkdir(parents=True, exist_ok=True)
                    base = Path(tempfile.mkdtemp(prefix=f"omniale-meas-{args.output.stem}-", dir=out_parent))
                    folder = base / 'measurements'
            else:
                folder = candidate_folder
        folder = folder.resolve()
        if folder.is_relative_to(args.submission):
            raise InfrastructureError('Measurement directory must be outside the submission')
        if not folder.exists():
            blender = resolve_blender(args.blender)
            ffmpeg_dir = args.ffmpeg_dir or (Path(args.ffmpeg).resolve().parent if args.ffmpeg else None)
            if not blender or not ffmpeg_dir:
                raise InfrastructureError('Fresh measurement requires Blender and FFmpeg on PATH or explicit paths')
            native = Namespace(submission=args.submission, output=folder, blender=blender,
                ffmpeg_dir=ffmpeg_dir, metrics_runtime=args.metrics_runtime,
                threads=args.threads, gpu=args.gpu, allow_version_mismatch=False)
            try:
                engine.run_objective(native)
            except (ImportError, OSError, ValueError) as exc:
                raise InfrastructureError(str(exc)) from exc
        objective = load(folder / 'objective-score.json')
        protocol_path = HERE / 'config/PROTOCOL.json'
        if (objective['submission_files_sha256'] != manifest
                or objective['protocol_sha256'] != engine.sha(protocol_path)
                or objective['package_manifest_sha256'] != engine.sha(HERE / 'MANIFEST.json')):
            raise InfrastructureError('Measurements belong to different files or a different protocol')
        replay_path = folder / 'scene-export-consistency.json'
        replay = load(replay_path)
        replay_hash = engine.sha(replay_path)
        if (replay_hash != objective['blender_replay_sha256']
                or replay['protocol_sha256'] != objective['protocol_sha256']
                or replay['scene_sha256'] != manifest['scene.blend']
                or replay['T1_sha256'] != manifest['T1.mp4']
                or set(replay['frames']) != set(map(str, load(protocol_path)['frames']))):
            raise InfrastructureError('Blender replay evidence belongs to different files or a different protocol')
        checks['checks'].append({'check': 'blender_export_consistency', 'status': 'ok', 'critical': False,
                                 'detail': str(replay_path)})
        components['geometry'] = objective['scores']['geometry']
        components['SSIM'] = objective['scores']['SSIM_contribution']
        components['IoU'] = objective['scores']['IoU_contribution']
        details['measurement_directory'] = str(folder)
        details['blender_export_consistency'] = str(replay_path)
        details['objective_protocol'] = objective['scoring_revision']

    audio = None
    if not audio_ok:
        components['audio'] = 0.0
    else:
        try:
            if helium and helium.should_auto_review(args):
                args.review = prepare_audio_review(args)
            payload = independent_review(args, manifest)
            audio = payload.get('audio_review')
            if audio is not None and audio.get('status') != 'unscored':
                if audio.get('requested_model') != 'gemini-helium':
                    raise ReviewError('Expected a Helium audio review')
                components['audio'] = 2 * engine.validate_audio(audio, manifest['T1.mp4'])
        except (ReviewError, ValueError, OSError, TypeError, KeyError, AttributeError) as exc:
            return finish(args, manifest, components, details, checks,
                          error={'type': 'review_error', 'message': str(exc)})
    details['audio_review'] = audio
    return finish(args, manifest, components, details, checks)


def main():
    from review_io import run_evaluation
    return run_evaluation(arguments(extra), evaluate_submission)


if __name__ == '__main__':
    main()
