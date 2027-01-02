"""Publicly specified time origins, with no hidden alignment fitting."""
import math,json
from settings import RUBRIC
class InvalidDelivery(ValueError):pass
RULE = RUBRIC["layer1"]["delivery"]

def valid_software(value):
    software = value.get('software')
    return (isinstance(software, list) and bool(software)
            and all(isinstance(row, dict) and all(isinstance(row.get(key), str)
                    and row[key].strip() for key in ('name', 'purpose')) for row in software))


def parse(value,reference_duration, *, require_software=True):
    if not isinstance(value,dict) or type(value.get('schema_version')) is not int or value['schema_version']!=RULE['schema_version']:raise InvalidDelivery('schema_version must be 1')
    if require_software and not valid_software(value):
        raise InvalidDelivery('software must list nonempty names and purposes')
    keys=('duration_seconds','video_lead_in_seconds','scene_lead_in_seconds','soundtrack_lead_in_seconds')
    for key in keys:
        x=value.get(key)
        if type(x) not in (int,float) or not math.isfinite(x) or x<0 or x>RULE['maximum_seconds']:raise InvalidDelivery('Invalid '+key)
    if abs(value['duration_seconds']-reference_duration)>RUBRIC['layer1']['full_segment_grace_seconds']:raise InvalidDelivery('Original-speed segment must cover the complete input')
    synth=value.get('synthesis',{})
    if not isinstance(synth,dict) or synth.get('engine') not in RULE['allowed_synthesis_engines']:raise InvalidDelivery('Unsupported synthesis route')
    if synth['engine']=='fluidsynth':
        if synth.get('soundfont') not in RULE['allowed_soundfonts']:raise InvalidDelivery('Unsupported soundfont')
        gain=synth.get('gain')
        if type(gain) not in (int,float) or not math.isfinite(gain) or not 0<gain<=RULE['maximum_synth_gain']:raise InvalidDelivery('Invalid gain')
    return {key:float(value[key]) for key in keys}|{'synthesis':synth}

def timing_usable(problem):
    """Only descriptive discrepancies leave all three declared origins intact."""
    # The offline controls and legacy callers use False for a valid manifest.
    return problem is False or problem in (None, 'InvalidSoftware', 'InvalidMetadata')


def read_delivery(path, reference_duration):
    try:
        value = json.loads(path.read_text(encoding='utf-8-sig'))
        if not isinstance(value, dict):
            raise InvalidDelivery('Expected a metadata object')
        # The reference determines the entire measurement interval. Never fit
        # any lead-in, use a submitted shorter excerpt, or guess synthesis.
        canonical = {**value, 'schema_version': RULE['schema_version'], 'duration_seconds': reference_duration}
        spec = parse(canonical, reference_duration, require_software=False)
        duration = value.get('duration_seconds')
        if (type(value.get('schema_version')) is not int or value['schema_version'] != RULE['schema_version']
                or type(duration) not in (int, float) or not 0 <= duration <= RULE['maximum_seconds']
                or abs(duration - reference_duration) > RUBRIC['layer1']['full_segment_grace_seconds']):
            return spec, 'InvalidMetadata'
        return spec, None if valid_software(value) else 'InvalidSoftware'
    except (ValueError, FileNotFoundError, IsADirectoryError, OverflowError, RecursionError) as exc:
        # Continue untimed score/project checks; do not guess a favorable origin.
        fallback={'duration_seconds':reference_duration,'video_lead_in_seconds':0.,
            'scene_lead_in_seconds':0.,'soundtrack_lead_in_seconds':0.,'synthesis':{'engine':'musescore'}}
        return fallback,type(exc).__name__
