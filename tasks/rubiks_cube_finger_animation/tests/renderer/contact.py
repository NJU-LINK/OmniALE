"""Measure contact, grip and fair hand-mechanics coverage in a fixed timebase."""
import numpy as np

from cube import QUALITY, SAMPLE_HZ, TAIL_SAMPLES, runs


FINGERS = ('thumb', 'index', 'middle', 'ring', 'pinky')
REGIONS = tuple(f'{side}_{part}' for side in ('L', 'R') for part in (*FINGERS, 'palm'))
from settings import RUBRIC

RULE = RUBRIC["layer1"]["contact_and_desk"]

CUBE_TOUCH_DEPTH = RULE["cube_touch_depth_m"]
CUBE_INTERSECTION_DEPTH = RULE["cube_intersection_threshold_m"]
TABLE_CONTACT_M = RULE["table_contact_m"]
TABLE_PENETRATION_M = RULE["table_penetration_threshold_m"]
LIFT_CLEARANCE_M = RULE["lift_clearance_m"]
SUPPORT_HOLD_SAMPLES = RULE["support_hold_samples"]


def close_regions(contacts, side, max_gap, relative_speed=None):
    items = []
    for name, patch in contacts.items():
        if name.startswith(side + '_') and (relative_speed is None or relative_speed[name] <= RULE['maximum_contact_relative_speed_m_s']):
            items += [(name, hit) for hit in patch if -CUBE_TOUCH_DEPTH <= hit['gap'] <= max_gap]
    return items


def paired(contacts, side, max_gap, relative_speed=None):
    items = close_regions(contacts, side, max_gap, relative_speed)
    return any(before != after and np.dot(a['normal'], b['normal']) <= np.cos(np.radians(RULE['minimum_grip_normal_angle_degrees']))
               for i, (before, a) in enumerate(items) for after, b in items[i + 1:])


def layer_proximity(contacts, limit):
    """Summarize measured near-surface skin patches by hand, without a vote or a driver label."""
    result = {}
    for side in ('L', 'R'):
        hits = close_regions(contacts, side, limit)
        result[side] = {
            'regions': sorted({name.split('_', 1)[1] for name, _ in hits}),
            'nearest_mm': round(float(min((hit['gap'] for _, hit in hits), key=abs)) * 1000, 1) if hits else None,
        }
    return result


def coverage(flags):
    return sum(flags) / len(flags) if flags else 0.0


def finger_view_fraction(projected_regions, side):
    """Framing fraction for the finger patches in normalized camera coordinates."""
    selected = [projected_regions[f'{side}_{finger}'] for finger in FINGERS if f'{side}_{finger}' in projected_regions]
    if not selected:
        return 0.
    points = np.concatenate(selected)
    if not len(points):
        return 0.
    in_frame = np.all((points[:, :2] >= 0.) & (points[:, :2] <= 1.), axis=1)
    return float(np.mean(in_frame & (points[:, 2] > 0.)))


def side_speed(before, after, name):
    return (np.asarray(after['centers'][name]) - before['centers'][name]) * SAMPLE_HZ


def contact_report(turn, samples):
    if not turn.indices or turn.token is None:
        return {'pass': False, 'reason': 'no coherent turn to test'}
    indices = set(turn.indices)
    angle = np.abs(turn.angles)
    sign = np.sign(turn.angles[-1])
    axis = np.asarray(turn.axis_local) * sign
    if turn.face == 'y':
        return whole_cube_contact(turn, samples, axis)
    half = turn.token.endswith('2')
    phases = [np.flatnonzero((angle >= boundary+5) & (angle <= boundary+85))
              for boundary in ([0, 90] if half else [0])]
    if any(not len(phase) for phase in phases):
        return {'pass': False, 'reason': 'missing active interval'}
    active = np.concatenate(phases)
    acceleration = [phase[angle[phase] <= 45 + 90*i] for i, phase in enumerate(phases)]
    flags = {side: {'grip': {}, 'wrist': {}, 'wrist_speed': {}, 'multi_region': {},
                   'flick': {f: {} for f in FINGERS}} for side in ('L', 'R')}
    wide_samples = [] if turn.token in ('u', "u'") else None
    for k in active:
        i = turn.start + int(k)
        row = samples[i]
        previous = samples[max(0, i - 1)]
        following = samples[min(i + 1, len(samples) - 1)]
        angular = abs(np.radians(angle[min(k + 1, len(angle) - 1)] - angle[max(0, k - 1)]) * SAMPLE_HZ / 2)
        speeds = {r: np.linalg.norm(side_speed(previous, row, r)) for r in REGIONS}
        rotating = {r: [hit for hit in row['contacts'][r] if hit['index'] in indices] for r in REGIONS}
        held = {r: [hit for hit in row['contacts'][r] if hit['index'] not in indices] for r in REGIONS}
        if wide_samples is not None:
            wide_samples.append({'sample': i, 'angle_deg': round(float(angle[k]), 2),
                                 'moving': layer_proximity(rotating, RULE['wrist_gap_m']),
                                 'fixed': layer_proximity(held, RULE['grip_gap_m'])})
        for side, data in flags.items():
            other = 'R' if side == 'L' else 'L'
            data['grip'][k] = paired(held, other, RULE['grip_gap_m'], speeds)
            data['wrist'][k] = paired(rotating, side, RULE['wrist_gap_m'])
            data['multi_region'][k] = len({name for name, _ in close_regions(rotating, side, RULE['wrist_gap_m'])}) >= 2
            angular_matches = set()
            for finger in (*FINGERS, 'palm'):
                region = f'{side}_{finger}'
                data_before = np.asarray(previous['tip_centers'][region])
                data_after = np.asarray(following['tip_centers'][region])
                finger_speed = (data_after - data_before) * (SAMPLE_HZ / 2)
                wrist_speed = side_speed(previous, row, region)
                valid_flick = False
                for hit in rotating[region]:
                    if not -CUBE_TOUCH_DEPTH <= hit['gap'] <= RULE['wrist_gap_m']:
                        continue
                    tangent = np.cross(axis, hit['point'])
                    arm = np.linalg.norm(tangent)
                    if arm < RULE['minimum_lever_arm_m']:
                        continue
                    along = tangent / arm
                    if wrist_speed @ along >= RULE['minimum_tangential_speed_fraction'] * angular * arm:
                        angular_matches.add(region)
                    if hit['tip'] and finger_speed @ along >= RULE['minimum_tangential_speed_fraction'] * angular * arm:
                        valid_flick = True
                if finger in FINGERS:
                    data['flick'][finger][k] = valid_flick
            data['wrist_speed'][k] = data['wrist'][k] and len(angular_matches) >= 2
    phase_modes = [set() for _ in phases]
    for side, data in flags.items():
        grip = coverage(list(data['grip'].values()))
        wrist = coverage(list(data['wrist'].values()))
        wrist_speed = coverage(list(data['wrist_speed'].values()))
        phase_hits = [{finger: coverage([data['flick'][finger].get(k, False) for k in interval])
                       for finger in FINGERS} for interval in acceleration]
        choices = [max(scores, key=scores.get) for scores in phase_hits]
        for i, phase in enumerate(phases):
            if coverage([data['grip'][k] for k in phase]) < RULE["min_grip_fraction"]:
                continue
            if (coverage([data['wrist'][k] for k in phase]) >= RULE["min_wrist_fraction"] and
                    coverage([data['wrist_speed'][k] for k in phase]) >= RULE["min_wrist_speed_fraction"]):
                phase_modes[i].add(f'{side}:wrist')
            if phase_hits[i][choices[i]] >= RULE["min_phase_hits_fraction"]:
                phase_modes[i].add(f'{side}:flick')
        data['summary'] = {'base_grip': grip, 'wrist_contact': wrist, 'wrist_velocity': wrist_speed,
                           'multi_region_contact': coverage(list(data['multi_region'].values())),
                           'flick_acceleration': phase_hits, 'flick_fingers': choices}
    supported = True
    for phase in phases:
        support_flags = [samples[turn.start+int(k)]['supported'] for k in phase]
        supported &= (coverage(support_flags) >= RULE["min_support_fraction"] and
                      all(stop-start <= RULE["max_support_gap_samples"] for start,stop in runs(~np.asarray(support_flags))))
    # A regrip can change drivers, while support must persist at the detent.
    middle = range(phases[0][-1]+1, phases[1][0]) if half else ()
    supported &= all(samples[turn.start+int(k)]['supported'] for k in middle)
    active_rows = samples[turn.start:turn.stop + 1]
    separation = all(row['depth_m']['hand_cube'] <= CUBE_INTERSECTION_DEPTH for row in active_rows)
    visible = True
    for i, phase in enumerate(phases):
        row = samples[turn.start+int(phase[len(phase)//2])]
        visible_modes = set()
        for mode in phase_modes[i]:
            side, technique = mode.split(':')
            fingers = {flags[side]['summary']['flick_fingers'][i]} if technique == 'flick' else None
            if driver_visible(row, side, fingers):
                visible_modes.add(mode)
        visible &= not phase_modes[i] or bool(visible_modes)
        phase_modes[i] = visible_modes
    # A mode listed for the whole turn must work in every phase. A mixed
    # regrip can also pass, with its techniques recorded in phase_modes.
    modes = sorted(set.intersection(*phase_modes))
    return {'pass': all(phase_modes) and separation and visible and supported, 'modes': modes,
            'phase_modes': [sorted(modes) for modes in phase_modes], 'supported': bool(supported),
            'separation': separation, 'visible': visible, 'sides': {s: d['summary'] for s, d in flags.items()},
            **({'wide_samples': wide_samples} if wide_samples is not None else {})}


def aggregate(turns, samples):
    primary = samples[::2]
    totals = {}
    for key in QUALITY:
        rows = samples if key in ('hand_cube_separation', 'hand_self_separation') else primary
        totals[key] = coverage([row['quality'].get(key, False) for row in rows])
    suspended = [i for i, row in enumerate(samples) if not row['supported']]
    totals['motion_continuity'] = coverage([row['quality']['motion_continuity'] and row['supported'] for row in samples])
    result = []
    for turn in turns:
        report = turn.report()
        report['contact'] = contact_report(turn, samples)
        result.append(report)
    return {'quality': totals, 'unsupported_samples_60hz': suspended, 'turns': result,
            'depth_m': {'hand_cube': max(row['depth_m']['hand_cube'] for row in samples),
                        'hand_self': max(row['depth_m']['hand_self'] for row in samples)}}


def driver_visible(row, side, fingers=None):
    # Each view couples cubie and driver visibility in the same displayed ROI.
    if 'views' not in row:  # historical projection control
        return row['visible_cube'] >= RULE["min_driver_visible_fraction"] and row['visible_fingers'][side] >= RULE["min_driver_visible_fraction"]
    for view in row['views']:
        if view['cube'] < RULE["min_driver_visible_fraction"]:
            continue
        selected = fingers or set(FINGERS)
        if sum(view['fingers'][side][f] for f in selected) / len(selected) >= RULE["min_driver_visible_fraction"]:
            return True
    return False


def bilateral(contacts, max_gap=None):
    if max_gap is None:
        max_gap = RULE['grip_gap_m']
    left = close_regions(contacts, 'L', max_gap)
    right = close_regions(contacts, 'R', max_gap)
    return any(np.dot(a['normal'], b['normal']) <= RULE['opposing_normal_dot_max'] for _, a in left for _, b in right)


def whole_cube_contact(turn, samples, axis):
    angle = np.abs(turn.angles)
    phase = np.flatnonzero((angle >= 5.) & (angle <= 85.))
    flags = {'grip': [], 'left_drive': [], 'right_drive': [], 'separation': [], 'visible': []}
    for k in phase:
        i = turn.start + int(k)
        before, row, after = samples[i - 1:i + 2]
        angular = np.radians(angle[k + 1] - angle[k - 1]) * SAMPLE_HZ / 2
        flags['grip'].append(bilateral(row['contacts']))
        moving = {}
        for side, key in (('L', 'left_drive'), ('R', 'right_drive')):
            moving[side] = set()
            for region, hit in close_regions(row['contacts'], side, RULE['wrist_gap_m']):
                tangent = np.cross(axis, row.get('body_rotation', row.get('core_rotation')) @ hit['point'])
                speed = SAMPLE_HZ / 2 * (after.get('body_rotation', after.get('core_rotation')) @ after['centers'][region] -
                                         before.get('body_rotation', before.get('core_rotation')) @ before['centers'][region])
                arm = np.linalg.norm(tangent)
                low, high = RULE['reorientation_speed_ratio']
                if arm >= RULE['minimum_lever_arm_m'] and low * angular * arm <= speed @ tangent / arm <= high * angular * arm:
                    moving[side].add(region.split('_', 1)[1])
            flags[key].append(bool(moving[side]))
        flags['separation'].append(row['depth_m']['hand_cube'] <= CUBE_INTERSECTION_DEPTH)
        flags['visible'].append(any(driver_visible(row, side, moving[side] - {'palm'})
                                    for side in ('L', 'R') if moving[side] - {'palm'}))
    rates = {key: coverage(values) for key, values in flags.items()}
    return {'pass': (rates['grip'] >= RULE['min_reorientation_grip_fraction'] and min(rates['left_drive'], rates['right_drive']) >= RULE['min_reorientation_drive_fraction'] and
                     rates['separation'] == 1. and rates['visible'] >= RULE['min_driver_visible_fraction']), 'rates': rates,
            'modes': ['two_hand_yaw'] if phase.size else []}


def desk_report(rows, turns, state):
    """Recover supported rest, pickup, elevated work and release from evaluated samples."""
    count = len(rows)
    desk = np.asarray([r['desk_support'] for r in rows])
    clean = np.asarray([r['depth_m']['table'] <= TABLE_PENETRATION_M for r in rows])
    clean_hands = np.asarray([r['depth_m']['hand_cube'] <= CUBE_INTERSECTION_DEPTH for r in rows])
    grip = np.asarray([r['bilateral'] for r in rows])
    held = np.asarray([r['supported'] and r['quality']['motion_continuity'] for r in rows])
    height = np.asarray([r['bottom_z'] for r in rows])
    movement = np.asarray([r.get('body_center', r.get('core_center')) for r in rows])
    head, tail = slice(0, TAIL_SAMPLES), slice(-TAIL_SAMPLES, None)

    def still(span):
        return float(np.max(np.ptp(movement[span], axis=0))) <= RULE["rest_translation_m"]

    def crossing(index):
        a, b = height[index - 1:index + 1]
        ratio = np.clip((TABLE_CONTACT_M - a) / (b - a), 0., 1.) if a != b else 1.
        return float((index - 1 + ratio) / SAMPLE_HZ)

    opening = bool(state['initial_state'] and np.all(desk[head] & clean[head]) and still(head))
    first_turn = min((turn.start for turn in turns), default=count)
    last_turn = max((turn.stop for turn in turns), default=0)
    flights = [(int(lo), int(hi)) for lo, hi in runs(~desk) if
               0 < lo < first_turn and max(height[lo:hi], default=0.) >= LIFT_CLEARANCE_M]
    lift, land = flights[0] if flights else (None, None)
    pickup_contact = bool(lift is not None and coverage(list(grip[max(0, lift-4):lift+6])) >= RULE["min_desk_contact_fraction"] and
                          np.all(clean[max(0, lift-4):lift+6] & clean_hands[max(0, lift-4):lift+6]))
    pickup = bool(pickup_contact and land > last_turn and np.all(held[lift:first_turn]))
    release = bool(count >= SUPPORT_HOLD_SAMPLES and np.all(desk[-SUPPORT_HOLD_SAMPLES:]) and
                   all(row['free_hands'] for row in rows[-SUPPORT_HOLD_SAMPLES:]))
    land_contact = bool(land is not None and last_turn < land < count - SUPPORT_HOLD_SAMPLES and
                        coverage(list(grip[max(0, land-6):land+1])) >= RULE["min_desk_contact_fraction"] and np.all(clean[land-6:land+1]))
    putdown = bool(land_contact and state['solved_tail'] and still(tail) and release and
                   np.all(desk[tail] & clean[tail] & clean_hands[tail]) and np.all(desk[land:]))
    continuity = float(np.mean(held)) if np.all(clean) else 0.
    points = RUBRIC['layer1']['desk_points']
    parts = {key: points[key] * success for key, success in (('opening', opening), ('pickup', pickup), ('putdown', putdown), ('continuity', continuity))}
    return {'scores': parts, 'score': sum(parts.values()), 'pickup_s': crossing(lift) if pickup_contact else None,
            'putdown_s': crossing(land) if land_contact else None, 'max_table_penetration_m':
            float(max(row['depth_m']['table'] for row in rows)), 'support_continuity': float(np.mean(held))}
