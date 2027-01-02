"""Native inclusive-frame SRT and event correspondence."""
from dataclasses import dataclass
import re

from settings import RUBRIC

from .cube import FPS, FRAME_COUNT, SAMPLE_HZ, TARGET

FACES = dict(zip('RLUDFB', ('RIGHT','LEFT','UP','DOWN','FRONT','BACK')))
TIME = re.compile(r'(\d{2}):(\d{2}):(\d{2})[,.](\d{3})')
TARGET_NAMES = FACES | {letter.lower(): f'WIDE {name}' for letter, name in FACES.items()}
TARGET_NAMES.update({axis: f'CUBE {axis.upper()}' for axis in 'xyz'})


def frame_index(frame_count):
    """Accept the two native millisecond roundings of each inclusive frame."""
    result = {}
    for frame in range(frame_count):
        numerator = frame * 1000
        result[numerator // FPS] = frame
        result[(numerator + FPS - 1) // FPS] = frame
    return result


@dataclass(frozen=True)
class Cue:
    index: int
    start: int
    stop: int
    text: tuple


def millis(text):
    match = TIME.fullmatch(text)
    if not match:
        raise ValueError('Invalid SRT hours, minutes, seconds or milliseconds')
    h, m, s, ms = map(int,match.groups())
    if m >= 60 or s >= 60:
        raise ValueError('Invalid SRT minutes or seconds')
    return 3600000*h + 60000*m + 1000*s + ms


def parse(text, *, frame_count=FRAME_COUNT):
    frames = frame_index(frame_count)
    text = text.replace('\r\n','\n').replace('\r','\n').strip('\n')
    result = []
    for block in re.split(r'\n[ \t]*\n',text):
        if not block:
            continue
        lines = block.split('\n')
        if len(lines) < 3 or lines[0].strip() != str(len(result)+1):
            raise ValueError('Nonconsecutive SRT index or incomplete cue')
        start, sep, stop = lines[1].partition(' --> ')
        if not sep:
            raise ValueError('Missing cue time separator')
        start_msec, stop_msec = millis(start), millis(stop)
        try:
            lo, hi = frames[start_msec], frames[stop_msec] + 1
        except KeyError as exc:
            raise ValueError('Cue does not use inclusive native frame timing') from exc
        if hi <= lo or (result and result[-1].stop > lo):
            raise ValueError('Overlapping, negative or unordered cue')
        result.append(Cue(len(result)+1,lo,hi,tuple(lines[2:])))
    return result


def expected(step,token):
    direction = '180' if token.endswith('2') else '90 CCW' if token.endswith("'") else '90 CW'
    return (f'STEP {step:02}: {token}', f'{TARGET_NAMES[token[0]]} {direction}')


RULE = RUBRIC['layer1']['subtitle_measurement']


def active_span(event):
    angles = event['angles_deg']
    stop_angle = RULE['active_end_half_degrees'] if (event['token'] or '').endswith('2') else RULE['active_end_quarter_degrees']
    active = [i for i, angle in enumerate(angles) if RULE['active_start_degrees'] <= abs(angle) <= stop_angle]
    if not active:
        return event['start_s'], event['stop_s']
    return (event['start_s'] + active[0]/SAMPLE_HZ,
            event['start_s'] + (active[-1]+1)/SAMPLE_HZ)


def effective_fraction(steps, extra_cues):
    passed_steps = sum(step['pass'] is True for step in steps)
    return max(0, passed_steps - extra_cues) / len(TARGET)


def cue_errors(cue, step, token, turns, turn_index, spans, bad_frames):
    event = turns[turn_index]
    errors = []
    lines = cue.text
    if any(not line.isascii() or len(line) > RULE['maximum_line_characters'] for line in lines) or lines != expected(step, token):
        errors.append('incorrect notation or text')
    cue_start, cue_stop = cue.start / FPS, cue.stop / FPS
    start_error = cue_start - event['start_s']
    end_error = cue_stop - event['stop_s']
    # The same six-frame lead can round to either side of 0.2 seconds.
    eps = 1e-9
    if (start_error < -RULE['maximum_early_start_seconds'] - eps
            or start_error > RULE['maximum_late_start_seconds'] + eps
            or end_error < -RULE['maximum_early_end_seconds'] - eps):
        errors.append('timing not bound to turn')
    if turn_index + 1 == len(turns):
        # Allow native inclusive end framing without covering the solved hold.
        latest = min(event['stop_s'] + RULE['maximum_late_last_end_seconds'],
                     FRAME_COUNT / FPS - RULE['closing_hold_seconds'])
        if cue_stop > max(latest, event['stop_s'] + 1 / FPS) + 1e-9:
            errors.append('caption persists into the closing hold')
    if cue_start < RULE['opening_hold_seconds']:
        errors.append('caption overlaps the opening hold')
    if any(j != turn_index and cue_start < stop - 1e-9 and cue_stop > start + 1e-9
           for j, (start, stop) in enumerate(spans)):
        errors.append('overlaps another turn')
    if bad_frames.intersection(range(cue.start, cue.stop)):
        errors.append('pixels differ from native reference panel')
    return errors


def evaluate(text, post, turns, pairs, bad_frames, font_pass, stripped_pass):
    result = {'score': 0., 'native_export_matches': False, 'steps': [],
              'extra_cues': 0, 'effective_fraction': 0.}
    try:
        cues = parse(text)
    except ValueError:
        return result | {'reason': 'Invalid SRT or native track'}
    by_step = {}
    for cue in cues:
        label = re.match(r'^STEP ([0-9]{2}):', cue.text[0])
        if label and 1 <= int(label[1]) <= len(TARGET):
            by_step.setdefault(int(label[1]), []).append(cue)
    # Only one cue per target step can receive credit. Count all others as extras.
    result['extra_cues'] = len(cues) - len(by_step)
    try:
        native = post.get('native', [])
        burn = post.get('burn', [])
        editable_match = (len(native) == len(burn) == 1 and native[0]['feed'] == burn[0].get('feed')
                          and parse(native[0]['text']) == cues)
        result['native_export_matches'] = editable_match
    except (ValueError, KeyError):
        return result | {'reason': 'Invalid SRT or native track'}

    spans = [active_span(turn) for turn in turns]
    for i, token in enumerate(TARGET):
        step = i + 1
        step_cues = by_step.get(step, [])
        if i in pairs and step_cues:
            # A passing cue earns credit even when an earlier duplicate has errors.
            candidates = [cue_errors(cue, step, token, turns, pairs[i], spans, bad_frames) for cue in step_cues]
            detail = min(candidates, key=len)
        else:
            detail = ['no paired legal turn and caption']
        if not (editable_match and font_pass and stripped_pass):
            detail.append('native editability or font failed')
        result['steps'].append({'step': step, 'pass': not detail, 'reasons': detail})
    result['effective_fraction'] = effective_fraction(result['steps'], result['extra_cues'])
    result['score'] = RUBRIC['layer1']['presentation_points']['native_subtitles'] * result['effective_fraction']
    return result
