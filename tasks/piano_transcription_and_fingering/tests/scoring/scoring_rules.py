"""Content score and technical compliance for the piano verifier."""
from metrics.aggregate import total, unit
from metrics.delivery import timing_usable
from settings import RUBRIC

COMPONENTS = {'A': 'transcription_and_notation', 'B': 'piano_performance_animation'}


def layer_zero(gates, rules=None):
    rules = RUBRIC['layer0'] if rules is None else rules
    names = rules['early_zero_gates'] + rules['compliance_gates']
    measured = {name: gates.get(name) for name in names}
    return {
        'passed': all(value is True for value in measured.values()),
        'early_zero_failed': any(measured[name] is False for name in rules['early_zero_gates']),
        'gates': measured,
    }


def video_format_valid(video, expected_end):
    rules = RUBRIC['layer1']
    duration = video.get('duration', 0)
    return bool(video.get('streams_usable', video.get('format_supported'))
                and all(video.get(key) for key in ('valid', 'dimensions_supported', 'fps_supported'))
                and duration + rules['full_segment_grace_seconds'] >= expected_end
                and duration <= rules['delivery']['maximum_seconds'])


def technical_compliance(metrics, *, video_valid, delivery_problem, recording_reused, non_silent,
                         standard_piano_mapping, synthesis_sync, mux_sync, video_replay,
                         scene_audio_replay, soundtrack_format):
    rules = RUBRIC['layer0']
    audio_factor = unit(synthesis_sync) * unit(mux_sync)
    if (not non_silent or recording_reused or not standard_piano_mapping or not soundtrack_format
            or not timing_usable(delivery_problem)):
        audio_factor = 0.
    gates = {
        'scorable_delivery': True,
        'delivery_files': True,
        'delivery_metadata_valid': not delivery_problem,
        'video_format_valid': video_valid,
        'projects_editable': metrics['blender_editable'] == 1 and metrics['music_editable'] == 1,
        'no_recording_reuse': not recording_reused,
        'audio_non_silent': non_silent,
        'standard_piano_synthesis': standard_piano_mapping and metrics['synthesis_f1'] >= rules['minimum_synthesis_f1'],
        'mux_audio_sync': mux_sync >= rules['minimum_mux_audio_sync'],
        'scene_audio_replay_match': scene_audio_replay,
        'soundtrack_format_valid': soundtrack_format,
        'video_replay_match': video_replay >= rules['minimum_video_replay_match'],
        'score_consistent': bool(metrics['score_consistent']),
    }
    return gates, audio_factor


def score_status(score, layer, *, offline=False):
    if layer['early_zero_failed']:
        return 'hard_gate_failed'
    if score is None:
        return 'scoring_incomplete'
    return 'offline_mock_scored' if offline else 'scored'


def aggregate(observations):
    metrics = observations['metrics']
    layer = layer_zero(observations.get('gates', {}))
    components = dict.fromkeys(COMPONENTS.values())
    details = observations.get('details', {})
    if layer['early_zero_failed']:
        score = RUBRIC['layer0']['missing_required_score']
    elif observations.get('judge_pending') or metrics.get('q_perf') is None:
        score = None
    else:
        ledger = total(metrics)
        details = {**details, 'accounting': ledger}
        components = {COMPONENTS[key]: points for key, points in ledger['parts'].items()}
        score = ledger['score']
    return {'status': score_status(score, layer), 'score': score, 'components': components,
            'layer_0': layer, 'details': details}
