"""Independent musical event extraction and one-to-one note matching."""
from bisect import bisect_right
from collections import defaultdict, deque
from settings import RUBRIC
import math
import numpy as np
from scipy.optimize import linear_sum_assignment
import mido
from scipy.stats import spearmanr
import mir_eval
from .ramps import ramp


RULE = RUBRIC["layer1"]["symbolic"]

# General MIDI defaults, in 14-bit Data Entry units.
RPN_DEFAULTS = {0: (2, 0), 1: (64, 0), 2: (64, 0), 3: (0, 0), 4: (0, 0),
                5: (0, 0), 6: (0, 0)}


def tuning_sysex(data):
    # Universal MIDI tuning and master fine/coarse tuning messages.
    if len(data) >= 4 and data[0] in (0x7e, 0x7f):
        if data[2] == 8:
            writes = (1, 2, 4, 5, 6, 7, 8, 9) if data[0] == 0x7e else (2, 7, 8, 9)
            return data[3] in writes
        return data[0] == 0x7f and data[2] == 4 and data[3] in (3, 4)
    # Roland GS DT1 and Yamaha XG parameter changes affecting pitch/map.
    if len(data) >= 8 and data[0] == 0x41 and data[2:4] == (0x42, 0x12):
        area, part, parameter = data[4:7]
        return area == 0x40 and (part == 0 and parameter in (0, 1, 2, 5)
                                 or 0x10 <= part < 0x20 and parameter in (0, 1, 2, 0x15, 0x16)
                                 or 0x10 <= part < 0x20 and 0x40 <= parameter <= 0x4b)
    if len(data) >= 7 and data[0] == 0x43 and data[1] & 0xf0 == 0x10 and data[2] == 0x4c:
        area, part, parameter = data[3:6]
        return (area == 0 and part == 0 and parameter in (0, 1, 2, 3, 6)
                or area == 8 and (1 <= parameter <= 4 or 7 <= parameter <= 9 or 0x41 <= parameter <= 0x4c))
    return False


def midi_events(path):
    active = defaultdict(deque)
    notes, pedals, programs, nonstandard = [], [], [], []
    clock = 0.0
    selected = defaultdict(lambda: [127, 127])
    nrpn_selected = {}
    parameters = defaultdict(dict)
    banks = defaultdict(lambda: [0, 0])
    for msg in mido.MidiFile(str(path)):
        clock += msg.time
        if msg.type == 'note_on' and msg.velocity > 0:
            active[(msg.channel, msg.note)].append((clock, msg.velocity))
        elif msg.type in ('note_off','note_on'):
            pending = active[(msg.channel, msg.note)]
            if not pending: continue
            onset, velocity = pending.popleft()
            if clock <= onset: raise ValueError('Nonpositive MIDI note duration')
            notes.append(dict(pitch=msg.note,onset=onset,offset=clock,velocity=velocity,channel=msg.channel))
        elif msg.type == 'control_change' and msg.control in (64,66,67):
            pedals.append(dict(time=clock,channel=msg.channel,control=msg.control,value=msg.value))
        elif msg.type == 'program_change':
            programs.append(dict(time=clock,channel=msg.channel,program=msg.program))
            if any(banks[msg.channel]):
                nonstandard.append(dict(time=clock, type='bank_program_change', channel=msg.channel))
        elif msg.type == 'pitchwheel' and msg.pitch:
            nonstandard.append(dict(time=clock, type=msg.type, channel=msg.channel))
        elif msg.type == 'sysex':
            data = tuple(msg.data)
            if tuning_sysex(data):
                nonstandard.append(dict(time=clock, type=msg.type))
            elif len(data) == 4 and data[0] == 0x7e and data[2] == 9 and data[3] in (1, 2, 3):
                selected.clear()
                nrpn_selected.clear()
                parameters.clear()
                banks.clear()
        elif msg.type == 'control_change':
            channel, control, value = msg.channel, msg.control, msg.value
            if control in (101, 100):
                nrpn_selected.pop(channel, None)
                selected[channel][101 - control] = value
            elif control == 99:
                nrpn_selected[channel] = (value, 0)
                selected[channel] = [127, 127]
            elif control == 98:
                msb, _ = nrpn_selected.get(channel, (0, 0))
                nrpn_selected[channel] = (msb, value)
                selected[channel] = [127, 127]
            elif control == 121:
                nrpn_selected.pop(channel, None)
                selected[channel] = [127, 127]
            elif control in (0, 32):
                banks[channel][int(control == 32)] = value
            elif control in (6, 38, 96, 97):
                if channel in nrpn_selected:
                    msb, lsb = nrpn_selected[channel]
                    if (msb, lsb) != (127, 127):
                        nonstandard.append(dict(time=clock, type='nrpn_write', channel=channel,
                                                parameter=[msb, lsb], control=control))
                    continue
                msb, parameter = selected[channel]
                if msb != 0 or parameter not in RPN_DEFAULTS:
                    continue
                default = RPN_DEFAULTS[parameter]
                previous = parameters[channel].get(parameter, default)
                if control in (6, 38):
                    if control == 38 and parameter in (2, 3, 4, 6):
                        continue  # These parameters use only the MSB.
                    updated = (value, previous[1]) if control == 6 else (previous[0], value)
                else:
                    current = previous[0] * 128 + previous[1]
                    step = 128 if parameter in (2, 3, 4, 6) else 1
                    updated = divmod(max(0, min(16383, current + (step if control == 96 else -step))), 128)
                parameters[channel][parameter] = updated
                if updated != default:
                    nonstandard.append(dict(time=clock, type='rpn_write', channel=channel, parameter=parameter))

    if any(active.values()): raise ValueError('MIDI contains unterminated notes')
    return {'notes':sorted(notes,key=lambda n:(n['onset'],n['pitch'])), 'pedals':pedals,'programs':programs,'duration':clock,'nonstandard_tuning':nonstandard}


def _opening_bar(score):
    """Require a shared, metered first bar and a real downbeat after it."""
    from music21 import stream
    bars = set()
    for part in score.parts:
        measures = part.getElementsByClass(stream.Measure)
        if len(measures) < 2:
            return None
        first = measures[0]
        if first.offset != 0 or first.timeSignature is None:
            return None
        length = float(first.timeSignature.barDuration.quarterLength)
        padding = float(first.paddingLeft)
        if not math.isclose(float(measures[1].offset) + padding, length, abs_tol=1e-9):
            return None
        bars.add((length, padding))
    if len(bars) == 1:
        length, padding = bars.pop()
        return dict(length=length, padding=padding)


def score_events(path):
    from music21 import converter, chord
    score = converter.parse(str(path))
    if hasattr(score, 'expandRepeats'): score = score.expandRepeats()
    opening = _opening_bar(score)
    score = score.stripTies(inPlace=False)
    events = []
    for part in score.parts:
        for item in part.recurse().notes:
            if not isinstance(item, chord.Chord) and not hasattr(item, 'pitch'):
                raise ValueError('Expected pitched piano notation')
            onset = float(item.getOffsetInHierarchy(part))
            offset = onset + float(item.duration.quarterLength)
            pitches = item.pitches if isinstance(item, chord.Chord) else [item.pitch]
            for pitch in pitches: events.append(dict(pitch=float(pitch.ps),onset=onset,offset=offset))
    events.sort(key=lambda n:(n['onset'],n['pitch'],n['offset']))
    # Keep the first-bar evidence once across the worker's JSON boundary.
    if events and opening and (opening['padding'] or events[0]['onset']):
        events[0]['opening_bar'] = opening
    return events


def validate_notes(notes, allow_zero_duration=False):
    if len(notes)>10000: raise ValueError('Note event resource limit exceeded')
    for note in notes:
        if any(not math.isfinite(float(note[x])) for x in ('pitch','onset','offset')): raise ValueError('Nonfinite event')
        if note['onset'] < 0 or note['offset'] < note['onset'] or (not allow_zero_duration and note['offset']==note['onset']):
            raise ValueError('Invalid event interval')


def prf(matches, references, estimates):
    return {'precision':matches/estimates if estimates else 0.,'recall':matches/references if references else 0.,
            'f1':2*matches/(references+estimates) if references+estimates else 0.,
            'matches':matches,'reference_count':references,'estimate_count':estimates}


def sustained_notes(notes, pedals, duration):
    """Extend only CC64 tails. Keep physical releases intact for the animation and synth."""
    attacks = defaultdict(list)
    for n in notes:
        attacks[n.get('channel', 0), n['pitch']].append(n['onset'])
    for times in attacks.values():
        times.sort()

    # MIDI order breaks ties between controls at the same timestamp.
    transitions = defaultdict(list)
    down = defaultdict(bool)
    for p in pedals:
        if p['control'] != 64:
            continue
        ch = p['channel']
        active = p['value'] >= RULE['sustain_threshold']
        if active != down[ch]:
            transitions[ch].append(p['time'])
            down[ch] = active

    result = []
    for n in notes:
        ch, off = n.get('channel', 0), n['offset']
        changes = transitions[ch]
        index = bisect_right(changes, off)
        if index % 2:  # An odd number of transitions means the pedal is down.
            end = min(duration, changes[index]) if index < len(changes) else duration
            times = attacks[ch, n['pitch']]
            j = bisect_right(times, n['onset'])
            if j < len(times):
                end = min(end, times[j])
            off = max(off, end)
        result.append(dict(n, offset=off))
    return result


def velocity_correlation(reference, estimate, pairs):
    velocities = [(reference[i].get('velocity'), estimate[j].get('velocity')) for i, j in pairs]
    known = [(a, b) for a, b in velocities if a is not None and b is not None]
    if len(known) < 3:
        return 0.
    actual, played = zip(*known)
    if len(set(actual)) < 2 or len(set(played)) < 2:
        return 0.
    return float(spearmanr(actual, played)[0])


def transcription_score(reference, performance, duration):
    """Score the recording transcription using each MIDI's own pedal stream."""
    return performance_score(reference['notes'], performance.get('notes', []),
                             reference_pedals=reference['pedals'],
                             estimate_pedals=performance.get('pedals', []), duration=duration)


def performance_score(reference, estimate, *, reference_pedals=(), estimate_pedals=(), duration=None):
    validate_notes(reference); validate_notes(estimate)
    if not reference or not estimate:
        return {**prf(0, len(reference), len(estimate)), 'onset_f1': 0., 'sustain_offset_f1': 0.,
                'diagnostic_offset_f1': 0., 'diagnostic_overlap': 0., 'velocity_weighted_f1': 0.,
                'velocity_corr': 0., 'velocity_corr_score': 0., 'composite_f1': 0., 'pairs': []}
    def arrays(notes):
        return (np.array([[n['onset'],n['offset']] for n in notes],dtype=float),
                440.*2.**((np.array([n['pitch'] for n in notes])-69)/12))
    ri,rp = arrays(reference); ei,ep = arrays(estimate)
    pairs = mir_eval.transcription.match_notes(ri,rp,ei,ep,onset_tolerance=RULE["onset_seconds"],pitch_tolerance=RULE["pitch_cents"],offset_ratio=None,strict=False)
    result = prf(len(pairs),len(reference),len(estimate))
    def interval_metrics(ref_intervals, est_intervals):
        return mir_eval.transcription.precision_recall_f1_overlap(
            ref_intervals, rp, est_intervals, ep, onset_tolerance=RULE['onset_seconds'],
            pitch_tolerance=RULE['pitch_cents'], offset_ratio=RULE['release_ratio'],
            offset_min_tolerance=RULE['release_min_seconds'], strict=False)

    offset = interval_metrics(ri, ei)
    sustain_f1 = float(offset[2])
    if reference_pedals or estimate_pedals:
        if duration is None or not math.isfinite(duration) or duration <= 0:
            raise ValueError('Pedal evaluation requires a positive excerpt duration')
        sustained_ref, _ = arrays(sustained_notes(reference, reference_pedals, duration))
        sustained_est, _ = arrays(sustained_notes(estimate, estimate_pedals, duration))
        sustain_f1 = float(interval_metrics(sustained_ref, sustained_est)[2])
    correlation = velocity_correlation(reference, estimate, pairs)
    velocity = ramp(correlation, *RULE['velocity_corr_range'])
    weights = RULE['performance_weights']
    velocity_f1 = result['f1'] * velocity
    result.update(onset_f1=result['f1'], sustain_offset_f1=sustain_f1, velocity_corr=correlation,
                  velocity_weighted_f1=velocity_f1,
                  velocity_corr_score=velocity, pairs=[(int(i), int(j)) for i, j in pairs],
                  composite_f1=weights['onset_f1'] * result['f1'] + weights['sustain_offset_f1'] * sustain_f1
                               + weights['velocity_weighted_f1'] * velocity_f1)
    result['diagnostic_offset_f1'] = float(offset[2]); result['diagnostic_overlap'] = float(offset[3])
    return result


def event_matches(reference, estimate, onset_tolerance=None, notated_offsets=False):
    """Maximum cardinality then minimum onset error; no contact-based rematching."""
    if onset_tolerance is None:
        onset_tolerance = RULE["onset_seconds"]
    validate_notes(reference,True); validate_notes(estimate,True)
    if not reference or not estimate: return []
    grace_spans={}
    if notated_offsets:
        counts=defaultdict(int)
        for n in reference:
            if n['offset']==n['onset']: counts[round(float(n['onset']),6)]+=1
        grace_spans={beat:min(count,4)*onset_tolerance for beat,count in counts.items()}
    pairs=[]
    for pitch in sorted({n['pitch'] for n in reference}):
        left=[(i,n) for i,n in enumerate(reference) if n['pitch']==pitch]
        right=[(i,n) for i,n in enumerate(estimate) if n['pitch']==pitch]
        if not right: continue
        cost=np.full((len(left),len(right)),1e9)
        for i,(_,a) in enumerate(left):
            a_dur=a['offset']-a['onset']
            a_on_key=round(float(a['onset']),6); a_off_key=round(float(a['offset']),6)
            for j,(_,b) in enumerate(right):
                delta=abs(a['onset']-b['onset'])
                if notated_offsets and a_dur==0:
                    span=grace_spans[a_on_key]
                    valid=(b['offset']-b['onset']<=onset_tolerance+1e-9
                           and a['onset']-span-1e-9<=b['onset']
                           and b['offset']<=a['onset']+span+1e-9)
                else:
                    late_on=min(grace_spans.get(a_on_key,0.),max(0.,a_dur-1e-6)) if notated_offsets else 0.
                    valid=a['onset']-onset_tolerance-1e-9<=b['onset']<=a['onset']+max(onset_tolerance,late_on)+1e-9
                    if notated_offsets:
                        off_tol=max(RULE["notation_tolerance_beats"],RULE["release_ratio"]*a_dur)
                        early_off=min(grace_spans.get(a_off_key,0.),max(0.,a_dur-1e-6))
                        valid &= a['offset']-max(off_tol,early_off)-1e-9<=b['offset']<=a['offset']+off_tol+1e-9
                if valid: cost[i,j]=delta
        rows,cols=linear_sum_assignment(cost)
        pairs.extend((left[i][0],right[j][0]) for i,j in zip(rows,cols) if cost[i,j]<1e8)
    return sorted(pairs)


def _pickup_rest(reference, estimate, factor):
    """Only a full opening bar that fills the reference pickup exactly."""
    if not reference or not estimate or reference[0]['onset'] != 0:
        return 0.
    ref = reference[0].get('opening_bar')
    est = estimate[0].get('opening_bar')
    if not ref or not est or est['padding'] != 0 or not 0 < ref['padding'] < ref['length']:
        return 0.
    rest = estimate[0]['onset'] * factor
    if (math.isclose(est['length'] * factor, ref['length'], abs_tol=1e-9)
            and math.isclose(rest, ref['padding'], abs_tol=1e-9)):
        return rest
    return 0.


def notation_score(reference, estimate, *, beat_scales=(1., .5, 2., .25, 4.), allow_pickup=True):
    choices=[]
    for factor in beat_scales:
        rest = _pickup_rest(reference, estimate, factor) if allow_pickup else 0.
        for shift in ((0., rest) if rest else (0.,)):
            normalized = [dict(n, onset=n['onset']*factor-shift, offset=n['offset']*factor-shift)
                          for n in estimate]
            pairs = event_matches(reference, normalized, onset_tolerance=RULE["notation_tolerance_beats"],
                                  notated_offsets=True)
            choices.append((len(pairs), -abs(math.log2(factor)), -shift, factor, pairs))
    count, _, neg_shift, factor, pairs = max(choices)
    return {**prf(count,len(reference),len(estimate)), 'global_beat_scale': factor,
            'pickup_rest_beats': -neg_shift, 'pairs': pairs}
