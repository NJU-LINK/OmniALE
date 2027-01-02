"""Score measured key and actual fingertip-surface events, never self labels."""
from bisect import bisect_left, bisect_right
import math

import numpy as np
from scipy.optimize import linear_sum_assignment
from .ramps import ramp, ramp_down
from settings import RUBRIC
from .symbolic import event_matches, prf


RULE = RUBRIC["layer1"]["key_contact"]

def assign_fingers(keys, release_depth):
    eligible = {pitch: key for pitch, key in keys.items()
                if key['depression_m'] is not None and key['depression_m'] >= release_depth
                and key['contact_fingers']}
    fingers = sorted({f for key in eligible.values() for f in key['contact_fingers']})
    pitches = sorted(eligible)
    if not pitches:
        return {}
    # An invalid edge outweighs the sum of every legal edge, so assignments
    # maximize cardinality before minimizing absolute fingertip clearance.
    cost = np.full((len(fingers), len(pitches)), 1e6)
    for j, pitch in enumerate(pitches):
        key = eligible[pitch]
        for i, finger in enumerate(fingers):
            if finger in key['contact_fingers']:
                evidence = key.get('surface_evidence', {}).get(finger, {})
                cost[i, j] = abs(evidence.get('palmar_gap_m', 0.))
    rows, cols = linear_sum_assignment(cost)
    return {pitches[j]: fingers[i] for i, j in zip(rows, cols) if cost[i, j] < 1e6}


def detect_presses(frames, fps=RULE['sample_fps'], down_m=RULE['press_depth_m'], up_m=RULE['release_depth_m'],
                   minimum_frames=RULE['minimum_pressed_samples']):
    events=[]
    for frame in frames:
        assigned = assign_fingers(frame['keys'], up_m)
        for pitch, key in frame['keys'].items():
            key['assigned_finger'] = assigned.get(pitch)
    for pitch in sorted({int(p) for row in frames for p in row['keys']}):
        held=None
        for i,row in enumerate(frames):
            depth=row['keys'][str(pitch)]['depression_m']
            if held is None and depth is not None and depth>=down_m: held=i
            released=depth is not None and depth<=up_m
            if held is not None and (released or depth is None or i==len(frames)-1):
                end=i if released or depth is None else i+1
                if end-held>=minimum_frames:
                    keys=[f['keys'][str(pitch)] for f in frames[held:end]]
                    # Keep interior dips in the hold. Only the final rebound is
                    # outside the release boundary used for contact coverage.
                    last_down=max(k for k,row_key in enumerate(keys) if row_key['depression_m']>=down_m)
                    assignments = [k['assigned_finger'] for k in keys[:last_down+1]]
                    contact = [bool(finger) for finger in assignments]
                    measured = contact[:-1] if len(contact) >= 5 and not contact[-1] else contact
                    mechanics = keys + [row['keys'][str(pitch)]] if released else keys
                    maximum_depth = max(k['depression_m'] for k in mechanics)
                    pivot = max(k.get('pivot_drift_m', 0.) for k in mechanics)
                    lateral = max(k.get('lateral_drift_m', 0.) for k in mechanics)
                    # A penetration during rebound still fails the event.
                    penetration=any(r.get('deep_penetration',False) for k in mechanics for r in k.get('surface_evidence',{}).values())
                    release_time=frames[held+last_down]['time']+1/fps
                    events.append({'pitch':pitch,'onset':frames[held]['time'],'offset':release_time,
                                   'attack_contact':contact[0],'contact_coverage':sum(measured)/len(measured),
                                   'assigned_finger': assignments[0], 'hold_end_frame_exclusive': held + len(measured),
                                   'max_depression_m': maximum_depth, 'max_pivot_drift_m': pivot,
                                   'max_lateral_drift_m': lateral,
                                   'penetration':penetration,'released':released,
                                   'rebound_time':row['time'] if released else None,
                                   'start_frame_index':held,'end_frame_index_exclusive':end})
                held=None
    return sorted(events,key=lambda n:(n['onset'],n['pitch']))


def release_check(planned, actual, next_onset, fps):
    symbolic = RUBRIC['layer1']['symbolic']
    # A repeated pitch needs a mechanical lift by its next attack even when
    # a MIDI editor overlaps two notes. Pedal tails do not extend MIDI key hold.
    target = min(planned['offset'], next_onset) if next_onset is not None else planned['offset']
    duration = target - planned['onset']
    frame_seconds = 1 / fps
    tolerance = max(symbolic['release_min_seconds'], symbolic['release_ratio'] * duration) + frame_seconds
    held = actual['offset'] - actual['onset']
    # A discrete sample phase can hide up to a frame of continuous key hold.
    minimum_hold = max(frame_seconds, RULE['minimum_midi_hold_ratio'] * duration - frame_seconds)
    hold_ok = held + 1e-9 >= minimum_hold
    rebound = actual['rebound_time']
    release_ok = (actual['released'] and abs(actual['offset'] - target) <= tolerance + 1e-9
                  and rebound <= target + tolerance + 1e-9)
    return hold_ok, release_ok


def measure(extraction, performance, origin=0., duration=None, presentation=None):
    frames=extraction['frames']; fps=extraction['fps']
    if not frames: raise ValueError('Geometry extraction has no frames')
    observed=detect_presses(frames,fps)
    for event in observed:
        event['onset']-=origin;event['offset']-=origin
        if event['rebound_time'] is not None:
            event['rebound_time'] -= origin
    observed=[n for n in observed if n['onset']>=0 and (duration is None or n['onset']<duration)]
    pairs=event_matches(performance,observed)
    if presentation is not None:
        pairs=[(i,j) for i,j in pairs if presented(presentation,observed[j]['onset'],observed[j]['pitch'])]
    event_checks=[]
    next_attacks = {}
    by_pitch = {}
    for index in sorted(range(len(performance)), key=lambda i: performance[i]['onset'], reverse=True):
        note = performance[index]
        previous, next_onset = by_pitch.get(note['pitch'], (None, None))
        if note['onset'] != previous:
            next_onset = previous
        next_attacks[index] = next_onset
        by_pitch[note['pitch']] = (note['onset'], next_onset)
    for i,j in pairs:
        planned,actual=performance[i],observed[j]
        hand_shown=presentation is None or presented(presentation,actual['onset'],None)
        contact_ok=bool(actual['attack_contact'] and actual['contact_coverage']>=RULE['minimum_hold_coverage']
                        and not actual['penetration'] and hand_shown)
        hold_ok, release_ok = release_check(planned, actual, next_attacks[i], fps)
        event_checks.append({'performance_index':i,'observed_index':j,'pitch':planned['pitch'],
            'planned_onset':planned['onset'],'key_onset_delta_seconds':actual['onset']-planned['onset'],
            'key_offset_delta_seconds':actual['offset']-planned['offset'],
            'attack_contact':actual['attack_contact'],'contact_coverage':actual['contact_coverage'],
            'penetration':actual['penetration'],'hand_shown':hand_shown,
            'contact_pass':contact_ok, 'key_hold_pass':hold_ok, 'key_release_pass':release_ok,
            'performed_cycle_pass':contact_ok and hold_ok and release_ok})
    contacts=sum(r['contact_pass'] for r in event_checks)
    key_cycles=sum(r['key_hold_pass'] and r['key_release_pass'] for r in event_checks)
    cycles=sum(r['performed_cycle_pass'] for r in event_checks)
    return {'key_f1':prf(len(pairs),len(performance),len(observed))['f1'],
            'contact_f1':prf(contacts,len(performance),len(observed))['f1'],
            'cycle_f1':prf(cycles,len(performance),len(observed))['f1'],
            'diagnostic_key_cycle_f1':prf(key_cycles,len(performance),len(observed))['f1'],
            'event_checks':event_checks,
            'counts':{'planned':len(performance),'observed':len(observed),'key_matches':len(pairs),
                'contact_matches':contacts,'performed_cycles':cycles,'key_cycles':key_cycles,
                'no_contact_observed':sum(n['contact_coverage']==0 for n in observed)},
            'events':observed,'pairs':pairs,'fps':fps}

HAND = RUBRIC['layer1']['hand_geometry']


def resting_finger_score(bend):
    return min(ramp_down(bend, *HAND['resting_finger_hyperext_deg_range']),
               ramp_down(bend, *HAND['resting_finger_flat_deg_range']))


def biomechanics(extraction, observed, reference_rows, origin, duration):
    frames = extraction['frames']
    times = [f['time'] for f in frames]
    slip, attack, resting, spans = [], [], [], []
    counts = {'L': 0, 'R': 0}
    for row in reference_rows:
        if row['observed_index'] is None:
            continue
        event = observed[row['observed_index']]
        finger = event['assigned_finger']
        if not finger:
            continue
        counts[finger[0]] += 1
        pitch = str(event['pitch'])
        hold = frames[event['start_frame_index']:event['hold_end_frame_exclusive']]
        contacts = [f['keys'][pitch] for f in hold]
        if all(key['assigned_finger'] == finger for key in contacts):
            points = [key['surface_evidence'].get(finger, {}).get('best') for key in contacts]
            if all(points):
                xy = [p['finger_point'][:2] for p in points]
                drift = max(math.dist(xy[0], point) for point in xy)
                slip.append(ramp_down(drift, *HAND['hold_slip_m_range']))
        elif len(hold) >= 2:
            slip.append(0.)
        onset = event['onset'] + origin
        start, end = HAND['attack_articulation_window_seconds']
        window = frames[bisect_left(times, onset+start):bisect_right(times, onset+end)]
        positions = [f['fingertip_palm_local'][finger] for f in window
                     if finger in f.get('fingertip_palm_local', {})]
        angles = [bends[finger] for f in window
                  if finger in (bends := f.get('hand_quality', {}).get('anatomy_details', {}).get('finger_bend_deg', {}))]
        displacement = max((math.dist(a, b) for i, a in enumerate(positions) for b in positions[i+1:]), default=0.)
        angle = max(angles)-min(angles) if angles else 0.
        attack.append(max(ramp(displacement, *HAND['attack_local_disp_m_range']),
                          ramp(angle, *HAND['attack_angle_delta_deg_range'])))
    for frame in frames[bisect_left(times, origin):bisect_left(times, origin+duration)]:
        keys = frame['keys'].values()
        active = {k['assigned_finger'] for k in keys if k.get('assigned_finger')}
        bends = frame.get('hand_quality', {}).get('anatomy_details', {}).get('finger_bend_deg', {})
        if active:
            resting.extend(resting_finger_score(bend) for finger, bend in bends.items() if finger not in active)
        for side in counts:
            xs = [k['rest_x_m'] for k in keys if (k.get('assigned_finger') or '').startswith(side) and 'rest_x_m' in k]
            if xs:
                spans.append(max(xs)-min(xs))
    return {'hold_slip_scores': slip, 'attack_articulation_scores': attack,
            'resting_finger_curl_scores': resting, 'bimanual_counts': counts, 'max_same_hand_span_m': spans}


def presented(frames,time,pitch):
    if not frames:return False
    closest=sorted(frames,key=lambda f:abs(f['time']-time))[:RULE['visibility_frame_count']]
    if not all(abs(f['time']-time)<=RULE['visibility_radius_seconds'] and f.get('replay_match', f.get('presentation_supported', False)) for f in closest):return False
    # A fingertip can naturally cover a narrow black key at attack. Its identity
    # may be established in either adjacent authentic frame; actual contact is
    # still measured on every frame and cannot be inferred from this visibility.
    if pitch is not None:return any(pitch in f.get('visible_keys',[]) for f in closest)
    return all(f.get('hands_visible',False) for f in closest)
