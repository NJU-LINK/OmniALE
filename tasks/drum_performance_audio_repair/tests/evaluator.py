"""Drum scoring: code sync 60 and blend 20 + Helium quality 20."""
from pathlib import Path
import sys
from subprocess import CalledProcessError, TimeoutExpired
from tempfile import TemporaryDirectory

from delivery_checks import (
    HERE, SAMPLE_FRAMES, SAMPLE_RATE, InfrastructureError, ReviewError, read_s24, review_window, windows,
)
from review_io import LEGACY_JUDGE_UNITS, arguments, binary, finish, finite, independent_review, load


COMMON = Path(__file__).resolve().parent / "../../../evaluation/common"
helium = None
if (COMMON / "helium_review.py").is_file():
    sys.path.insert(0, str(COMMON.resolve()))
    import helium_review as helium


M_KEYS = ['M1_freq_balance', 'M2_spatial_reverb', 'M3_no_machine_gun', 'M4_no_stack_dsp_artifact']


def score_items(answer, duration):
    rows = answer.get('items', {}) if answer.get('status') == 'scored' else {}
    if answer.get('status') == 'scored' and set(rows) != set(M_KEYS):
        raise ReviewError('Review must cover the exact listening item IDs')
    results = {}
    for key in M_KEYS:
        row = rows.get(key, {'score': None})
        if row['score'] is not None:
            binary(row['score'])
            if not row.get('evidence'):
                raise ReviewError('Missing local listening evidence: ' + key)
            for evidence in row['evidence']:
                left, right = finite(evidence['local_start_s']), finite(evidence['local_end_s'])
                if not 0 <= left < right <= duration + 1e-9 or not evidence['heard'].strip():
                    raise ReviewError('Invalid listening evidence for ' + key)
        results[key] = {**row, 'clip': 'inside'}
    return results


def quality_points(scores):
    if 0 in scores:
        return 0
    if None in scores:
        return None
    return sum(scores)


def check_ok(checks, name):
    return any(row['check'] == name and row['status'] == 'ok' for row in (checks or {}).get('checks', []))


def measure_sync(args, truth, audio_path):
    try:
        from score_sync import evaluate_audio, load_mono_audio
    except ModuleNotFoundError as exc:
        raise InfrastructureError('The drum timing scorer requires NumPy') from exc
    anchors = load(HERE / 'ground_truth/event_annotations.json')['regions']
    try:
        rate, audio = load_mono_audio(audio_path, args.ffmpeg, args.tool_timeout)
    except (CalledProcessError, OSError, TimeoutExpired) as exc:
        raise InfrastructureError(f'Cannot decode the validated media for timing scoring: {exc}') from exc
    return evaluate_audio(audio, rate, anchors, truth)


def sync_events(args, checks, truth, wav_ok, mp4_ok):
    rows = {row['check']: row for row in checks['checks']}
    if mp4_ok:
        audio_name, preservation = 'repaired.mp4', 'mp4_normal_region_preservation'
    elif wav_ok:
        audio_name, preservation = 'repaired.wav', 'normal_region_preservation'
    else:
        for key in ('media:repaired.mp4', 'media:repaired.wav', 'audible_soundtrack', 'finite_nonzero_repaired_wav'):
            if rows.get(key, {}).get('status') == 'infrastructure_error':
                return {}, rows[key]['detail']
        return {}, None
    check = rows.get(preservation, {})
    if check.get('status') == 'infrastructure_error':
        return {}, check['detail']
    if check.get('status') != 'ok':
        return {}, None
    edits = check['detail']['edited_sample_frames']
    eligible = [region for region in truth if edits[region] is not None]
    if not eligible:
        return {}, None
    try:
        timing = measure_sync(args, truth, args.submission / audio_name)
    except InfrastructureError as exc:
        return {}, str(exc)
    timing.update(audio_file=audio_name, eligible_regions=eligible)
    return timing, None


def timing_points(sync, error):
    if error:
        return None
    return round(sum(sync['regions'][region]['score'] for region in sync.get('eligible_regions', ())), 2)


def measure_blending(args, edits):
    try:
        from score_blend import score_blending
    except ModuleNotFoundError as exc:
        raise InfrastructureError('The drum continuity scorer requires NumPy') from exc
    annotations = load(HERE / 'ground_truth/event_annotations.json')['regions']
    with TemporaryDirectory(prefix='omniale-drum-continuity-') as directory:
        pcm = read_s24(args.submission / 'repaired.wav', Path(directory) / 'audio.pcm',
                       args.ffmpeg, args.tool_timeout, args.infrastructure_attempts)
    return score_blending(pcm, edits, annotations)


def evaluate_listening(args, manifest, checks, truth, payload, blend, sync, review_error):
    edits = next(row['detail']['edited_sample_frames'] for row in checks['checks']
                 if row['check'] == 'normal_region_preservation')
    units, spots = payload.get('listening_units', {}), payload.get('spots', {})
    details = {'regions': {}, 'timing_sync': sync, 'timing_sync_error': sync.get('error'),
               'blending_error': blend.get('error')}
    totals = {
        'performance_match': timing_points(sync, sync.get('error')),
        'blending': None if 'error' in blend else sum(
            value['score'] for items in blend.values() for value in items.values()
        ),
        'production_quality': 0,
    }
    if not isinstance(units, dict) or set(units) - set(LEGACY_JUDGE_UNITS):
        review_error = 'Invalid drum listening units'
        units = {}
    if not isinstance(spots, dict) or set(spots) - set(truth):
        review_error = 'Invalid drum listening spots'
        spots = {}
    historical = getattr(args, 'judge_execution', {}).get('status') == 'historical_unverified'
    for region, spec in truth.items():
        edit = edits[region]
        start, end = windows(spec, edit, SAMPLE_FRAMES)['inside']
        answer = units.get(f'{region}_quality', {})
        if region in spots:
            spot = spots[region]
            if spot.get('status') == 'scored' and spot.get('audio_observed') is True:
                if spot.get('spot_id') == region and spot.get('audio_observation', '').strip():
                    answer = {'status': 'scored', 'items': spot.get('production_quality', {})}
                    start, end = review_window(spec['support_sec'], None if historical else edit)
                else:
                    review_error = f'{region}: region identity and listening observation required'
        try:
            quality = score_items(answer, (end - start) / SAMPLE_RATE)
        except (ReviewError, ValueError, TypeError, KeyError, AttributeError) as exc:
            review_error = f'{region}_quality: {exc}'
            quality = {}
        hits = sync['regions'][region]['events'] if region in sync.get('eligible_regions', ()) else {
            event['id']: {'score': 0, 'observation': None} for event in spec['items']
        }
        details['regions'][region] = {
            'performance_match': hits, 'blending': blend.get(region), 'production_quality': quality,
        }
        points = quality_points([item['score'] for item in quality.values()]) if quality else None
        if points is None:
            totals['production_quality'] = None
        elif totals['production_quality'] is not None:
            totals['production_quality'] += points
    error = {'type': 'review_error', 'message': review_error} if review_error else None
    infrastructure_error = sync.get('error') or blend.get('error')
    if infrastructure_error:
        error = {'type': 'infrastructure_error', 'message': infrastructure_error}
    return finish(args, manifest, totals, details, checks, error=error)


def evaluate_submission(args, manifest, checks):
    truth = load(HERE / 'ground_truth/event_checklist_50.json')['regions']
    changes_ok = check_ok(checks, 'required:changes.json') and check_ok(checks, 'change_log_measurement_inputs')

    wav_ok = (check_ok(checks, 'required:repaired.wav')
              and check_ok(checks, 'media:repaired.wav')
              and check_ok(checks, 'finite_nonzero_repaired_wav'))
    mp4_ok = (check_ok(checks, 'required:repaired.mp4')
              and check_ok(checks, 'media:repaired.mp4')
              and check_ok(checks, 'audible_soundtrack'))
    preservation_ok = check_ok(checks, 'normal_region_preservation')

    sync, sync_error = sync_events(args, checks, truth, wav_ok, mp4_ok) if changes_ok else ({}, None)
    if not (changes_ok and wav_ok and preservation_ok):
        details = {'audio_delivered': False, 'regions': {}, 'timing_sync': sync, 'timing_sync_error': sync_error}
        totals = {'performance_match': timing_points(sync, sync_error), 'blending': 0, 'production_quality': 0}
        error = {'type': 'infrastructure_error', 'message': sync_error} if sync_error else None
        return finish(args, manifest, totals, details, checks, error=error)

    edits = next(row['detail']['edited_sample_frames'] for row in checks['checks']
                 if row['check'] == 'normal_region_preservation')
    try:
        blend = measure_blending(args, edits)
    except (InfrastructureError, OSError) as exc:
        blend = {'error': str(exc)}
    if sync_error:
        sync['error'] = sync_error

    try:
        if helium and helium.should_auto_review(args):
            from types import SimpleNamespace
            from judge_helium import run_review
            from prepare_audio_review import prepare

            root, key = helium.start_evaluator_review(args)
            _, base_url, default_auth = helium.resolve_api_config()
            auth = getattr(args, 'judge_auth', None) or default_auth
            packet = root / 'packet'
            packet.mkdir()
            prepare(args, packet)
            options = SimpleNamespace(
                submission=args.submission, plan=packet / 'judge-plan.json',
                output_dir=root / 'helium', reviewer_identity='evaluator-helium',
                base_url=base_url,
                auth_header=auth, timeout=args.judge_timeout,
                max_request_bytes=args.judge_max_request_bytes,
            )
            args.review = run_review(options, key)
        payload = independent_review(args, manifest)
    except (ReviewError, InfrastructureError, OSError, ValueError, TypeError, KeyError) as exc:
        payload, review_error = {}, str(exc)
    else:
        review_error = None
    return evaluate_listening(args, manifest, checks, truth, payload, blend, sync, review_error)


def main():
    from review_io import run_evaluation
    return run_evaluation(arguments(helium.add_evaluator_arguments if helium else None), evaluate_submission)


if __name__ == '__main__':
    main()
