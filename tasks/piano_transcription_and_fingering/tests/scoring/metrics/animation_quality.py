"""Time-local measurements for the strict performance and presentation factors."""
from itertools import groupby
from math import ceil, dist, fsum, prod

from settings import RUBRIC
from .ramps import ramp, ramp_down, mean

RULE = RUBRIC['layer1']['hand_geometry']


def shape_frame_score(outlier_fraction):
    return ramp_down(outlier_fraction, RULE['shape_outlier_full'], RULE['shape_outlier_zero'])


def motion(frames, fps):
    speeds, jump_flags, accel_flags = [], [], []
    before = previous_velocity = None
    for frame in frames:
        current = {**frame.get('fingertip_centers', {}), **frame['hand_quality']['region_centers']}
        time = frame['time']
        if before is None or time - before[0] > RULE['gap_frame_periods'] / fps:
            jump_flags.append(False)
            previous_velocity = None
        else:
            dt = time - before[0]
            if dt <= 0 or current.keys() != before[1].keys():
                raise ValueError('Invalid hand motion timeline or changing source regions')
            velocity = {name: tuple((x-y)/dt for x, y in zip(point, before[1][name]))
                        for name, point in current.items()}
            speed = max((dist(v, (0, 0, 0)) for v in velocity.values()), default=0.)
            speeds.append(speed)
            jump_flags.append(speed > RULE['jump_speed_m_s'])
            if previous_velocity is not None:
                prior, midpoint = previous_velocity
                elapsed = time - dt/2 - midpoint
                accel_flags.append(any(dist(v, prior[name])/elapsed > RULE['accel_spike_m_s2']
                                       for name, v in velocity.items()))
            previous_velocity = velocity, time - dt/2
        before = time, current
    jumps = sum(active for active, _ in groupby(jump_flags))
    acceleration = mean(accel_flags)
    score = (mean((ramp_down(s, *RULE['speed_m_s_range']) for s in speeds), empty=1.)
             * max(0., 1 - RULE['jump_penalty_per_episode'] * jumps)
             * ramp_down(acceleration, *RULE['accel_bad_fraction_range']))
    return score, {'jump_episodes': jumps, 'accel_spike_fraction': acceleration,
                   'maximum_speed_m_s': max(speeds, default=0.)}


def geometric_quality(extraction, geometry_report, origin, duration):
    fps = extraction['fps']
    segment = [f for f in extraction['frames'] if 0 <= f['time'] - origin < duration]
    if any(f.get('source_mapping') is not None and 'hand_quality' not in f for f in segment):
        raise ValueError('Mapped frame is missing Stage 3 hand-quality evidence')
    frames = [f for f in segment if f.get('hand_quality') is not None]
    quality = [f['hand_quality'] for f in frames]
    expected = max(1, ceil(duration * fps - 1e-7))
    coverage = min(1., len(frames) / expected)
    depths = [r['key_body_depth_m'] for r in quality]
    bio = geometry_report['biomechanics']
    counts = bio['bimanual_counts']
    smaller_share = min(counts.values()) / sum(counts.values()) if sum(counts.values()) else 0.
    speed, motion_details = motion(frames, fps)
    dimensions = {
        'd1_key_body_separation': mean(ramp_down(d, *RULE['key_body_penetration_m']) for d in depths)
            * ramp_down(max(depths, default=0.), *RULE['key_body_gross_m']),
        'd2_hand_self_separation': mean(q['self_separation_score'] for q in quality),
        'd3_anatomical_kinematics': mean(q['anatomy_score'] for q in quality)
            * min((q['anatomy_details']['scale_score'] for q in quality), default=0.),
        'd4_shape_integrity': mean(shape_frame_score(f['shape_measurement']['outlier_fraction']) for f in frames),
        'd5_motion_smoothness': speed,
        'd6_articulation_and_friction': .40 * mean(bio['hold_slip_scores'])
            + .35 * mean(bio['attack_articulation_scores']) + .25 * mean(bio['resting_finger_curl_scores']),
        'd7_bimanual_and_span': ramp(smaller_share, *RULE['bimanual_min_share_range'])
            * mean(ramp_down(s, *RULE['single_hand_span_m_range']) for s in bio['max_same_hand_span_m']),
    }
    return {'coverage': coverage, 'dimensions': dimensions, 'q_geom': coverage * prod(dimensions.values()),
            'frame_count': len(frames), 'missing_frames': max(0, expected-len(frames)),
            'maximum_key_body_depth_m': max(depths, default=0.),
            'maximum_self_depth_m': max((q['self_depth_m'] for q in quality), default=0.), **motion_details}


def presentation_area_score(presentation, event_rows):
    rules = RUBRIC['layer1']['presentation_area']
    supported = [f for f in presentation if f.get('replay_match', f.get('presentation_supported', False))]
    hand = mean(ramp(f.get('hand_pixel_fraction', 0.), *rules['hand_pixel_fraction_range']) for f in supported)
    key = mean(ramp(f.get('key_pixel_fraction', 0.), *rules['key_pixel_fraction_range']) for f in supported)
    visibility = mean(row.get('key_visible', False) for row in event_rows)
    rate = ramp(visibility, *rules['key_visible_rate_range'])
    return {'f_area': mean((hand, key, rate)), 'hand_area_score': hand, 'key_area_score': key,
            'active_key_visible_rate': visibility, 'active_key_visible_rate_score': rate}


def window_fraction(windows, duration):
    return min(1., fsum(w['duration'] for w in windows if w['decisions'] and
                       all(d['pass'] is True for d in w['decisions'].values())) / duration) if duration else 0.


def hand_and_presentation_quality(geom, windows_b, area, windows_a, duration):
    weights = RUBRIC['layer1']['b_weights']
    q_geom = geom['q_geom'] if geom else 0.
    visual_b = window_fraction(windows_b, duration)
    visual_a = window_fraction(windows_a, duration)
    return {'q_geom': q_geom, 'q_visual_b': visual_b, 'q_perf': q_geom * visual_b,
            'f_area': area['f_area'], 'q_visual_a': visual_a,
            'q_pres': weights['presentation_area_share'] * area['f_area']
                      + weights['presentation_visual_share'] * visual_a}
