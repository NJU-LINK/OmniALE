"""Rubik content scoring over native measurements or archived calibration evidence."""
import math

from metrics import subtitles
from metrics.cube import FPS, FRAME_COUNT, QUALITY, TARGET
from settings import RUBRIC

COMPONENTS = ('turns_and_hand_performance', 'desk_handling', 'audio_sync_and_timbre', 'teaching_presentation')


def layer_0(gates, rubric=RUBRIC):
    rules = rubric['layer0']
    early, compliance = rules['early_zero_gates'], rules['compliance_gates']
    gates = {name: gates.get(name) for name in (*early, *compliance)}
    return {'passed': all(value is True for value in gates.values()),
            'early_zero_failed': any(gates[name] is False for name in early), 'gates': gates}


def ballot_pass(ballot):
    value = ballot.get('pass') if isinstance(ballot, dict) else None
    return value if type(value) is bool else None


def audible_events(measurement):
    if not (measurement.get('integrity_ok') and measurement.get('physical_ok')):
        return []
    return [row for row in measurement['events'] if row['detected_3d'] and row['objective_score'] > 0.]


def score_audio(measurement, ballots, judge):
    eligible = {row['event_id'] for row in audible_events(measurement)}
    rows, missing = [], False
    for event in measurement.get('events', []):
        event_id = event['event_id']
        label, multiplier, score = None, None, 0.
        if event_id in eligible:
            label = ballot_pass(ballots.get(event_id))
            if label is None:
                missing, score = True, None
            else:
                multiplier = judge['audio_timbre_pass'] if label else judge['audio_timbre_floor']
                score = event['objective_score'] * multiplier
        rows.append(event | {'timbre_pass': label, 'timbre_multiplier': multiplier, 'score': score})
    hygiene = measurement.get('hygiene', {}) if measurement.get('integrity_ok') and measurement.get('physical_ok') else {}
    score = None if missing else sum(row['score'] for row in rows) + sum(hygiene.values())
    return score, missing, rows


def teaching_score(evidence):
    points = RUBRIC['layer1']['presentation_points']
    if 'subtitles' in evidence:
        captions = evidence['subtitles']
        caption_fraction = subtitles.effective_fraction(captions['steps'], captions.get('extra_cues', 0))
        multiview = evidence['anchors'].get('multiview') is True
    else:
        # Archived evidence stores aggregate scores for subtitles and camera views.
        engineering = evidence['engineering']
        caption_fraction = engineering['native_subtitles'] / 2.
        multiview = engineering['blender_protection_and_multiview_source'] >= 2.
    return {'multiview_key_moves': points['multiview_key_moves'] * multiview,
            'native_subtitles': points['native_subtitles'] * caption_fraction}


def aggregate(evidence, decisions=None, *, judge_pending=False):
    layer = layer_0(evidence['gates'])
    if evidence.get('warnings'):
        layer['passed'] = False
    if layer['early_zero_failed']:
        details = {key: evidence[key] for key in ('reason', 'geometry', 'post', 'anchors') if key in evidence}
        return {'score': 0., 'components': dict.fromkeys(COMPONENTS, 0.), 'layer_0': layer, 'details': details}
    decisions = decisions or {}
    geometry = evidence['geometry']
    fraction = 2 * len(evidence['physical_pairs']) / (len(TARGET) + len(geometry.get('turns', [])))
    factors = geometry.get('quality', {})
    quality = math.prod(factors[key] for key in QUALITY) if factors else 0.
    judge = RUBRIC['layer2']
    channels = judge['visual_channel_mix']
    rates = {}
    for channel in channels:
        labels = [ballot_pass(row) for row in decisions.get(channel, [])]
        if len(labels) == FRAME_COUNT // (2 * FPS) and None not in labels:
            rates[channel] = sum(labels) / len(labels)
    visual_missing = fraction > 0 and rates.keys() != channels.keys()
    visual = sum(weight * rates.get(channel, 0.) for channel, weight in channels.items())
    mechanics = RUBRIC['layer1']['mechanics']
    turns = None if visual_missing else fraction * (mechanics['geometry_points'] * quality + mechanics['visual_points'] * visual)
    audio, audio_missing, rows = score_audio(evidence['audio'], decisions.get('audio', {}), judge)
    teaching = teaching_score(evidence)
    desk = evidence['desk'].get('scores', {})
    # Desk scores are emitted by the same rubric in native measurements.
    desk_score = sum(desk.values()) if desk else evidence['desk'].get('score', 0.)
    values = (turns, desk_score, audio, sum(teaching.values()))
    return {'score': None if judge_pending or visual_missing or audio_missing else sum(values),
            'components': dict(zip(COMPONENTS, values)), 'layer_0': layer,
            'details': {'warnings': evidence.get('warnings', []), 'turns': {'f1': fraction, 'quality': factors, 'q_geom': quality, 'visual': rates},
                        'desk': desk, 'teaching': teaching, 'visual_missing': visual_missing,
                        'audio_missing': audio_missing, 'judge_pending': judge_pending,
                        'audio': evidence['audio'] | {'events': rows}}}
