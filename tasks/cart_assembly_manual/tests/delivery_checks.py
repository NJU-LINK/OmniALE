"""Read-only delivery preflight. It never assigns a task score or invokes a judge."""
import argparse
from fractions import Fraction
import json
import math
import posixpath
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import zipfile
import xml.etree.ElementTree as ET
from gate_errors import InfrastructureError, run_tool



def strict_json(path):
    def constant(value):
        raise ValueError('Nonfinite JSON constant: ' + value)
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError('Duplicate JSON key: ' + key)
            result[key] = value
        return result
    result = json.loads(path.read_text(encoding='utf-8-sig'), parse_constant=constant, object_pairs_hook=pairs)
    def finite(value):
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError('Nonfinite JSON number')
        if isinstance(value, dict):
            for child in value.values(): finite(child)
        elif isinstance(value, list):
            for child in value: finite(child)
    finite(result)
    return result


def inside(root, relative):
    if not isinstance(relative, str) or not relative or '\\' in relative or ':' in relative:
        raise ValueError('Expected output-relative POSIX path')
    p = PurePosixPath(relative)
    if p.is_absolute() or any(x in ('', '.', '..') for x in relative.rstrip('/').split('/')):
        raise ValueError('Invalid output-relative path')
    target = root.joinpath(*p.parts)
    if not target.resolve().is_relative_to(root.resolve()):
        raise ValueError('Path leaves output directory')
    return target


def schema_check(value, schema, document, label='$'):
    """Subset used by the shipped changes.schema.json; rejects unsupported keywords."""
    if '$ref' in schema:
        node = document
        for part in schema['$ref'].removeprefix('#/').split('/'): node = node[part]
        return schema_check(value, node, document, label)
    types = {'object': dict, 'array': list, 'string': str, 'number': (int, float), 'integer': int}
    kind = schema.get('type')
    if kind and (not isinstance(value, types[kind]) or (kind in ('number','integer') and isinstance(value, bool))):
        raise ValueError(label + ': wrong type')
    if 'const' in schema and value != schema['const']: raise ValueError(label + ': wrong constant')
    if 'enum' in schema and value not in schema['enum']: raise ValueError(label + ': unknown code')
    if isinstance(value, dict):
        if not set(schema.get('required', [])).issubset(value): raise ValueError(label + ': missing keys')
        props = schema.get('properties', {})
        if schema.get('additionalProperties') is False and set(value) - set(props): raise ValueError(label + ': unexpected keys')
        for key, child in value.items():
            if key in props: schema_check(child, props[key], document, label+'.'+key)
    elif isinstance(value, list):
        for i, child in enumerate(value): schema_check(child, schema.get('items', {}), document, f'{label}[{i}]')
    elif isinstance(value, str):
        if len(value) < schema.get('minLength', 0): raise ValueError(label + ': empty text')
        if 'pattern' in schema and not re.search(schema['pattern'], value): raise ValueError(label + ': invalid pattern')
    elif isinstance(value, (int, float)):
        for key, bad in [('minimum', lambda x: value < x), ('maximum', lambda x: value > x),
                         ('exclusiveMinimum', lambda x: value <= x), ('exclusiveMaximum', lambda x: value >= x)]:
            if key in schema and bad(schema[key]): raise ValueError(label + ': out of range')


def interval(entry, duration):
    start, end = entry['start_s'], entry['end_s']
    if any(isinstance(t, bool) or not isinstance(t, (int,float)) or not math.isfinite(t) for t in (start,end)):
        raise ValueError('Interval times must be finite numbers')
    if not 0 <= start < end <= duration: raise ValueError('Invalid interval')


def dashboard(root, contract):
    data = strict_json(root/'timeline.json')
    players = contract['players']
    duration = contract['reference_duration_s']
    points = data['points']
    if not isinstance(points, list) or not points: raise ValueError('Timeline points must be nonempty')
    previous = {p:{'damage_dealt':0,'damage_taken':0} for p in players}
    last = -1
    for index, point in enumerate(points):
        t = point['t_s']
        if isinstance(t,bool) or not isinstance(t,(int,float)) or not last < t < duration:
            raise ValueError('Timeline times must increase within reference duration')
        if index == 0 and t != 0: raise ValueError('Timeline must start at zero')
        if set(point['players']) != set(players): raise ValueError('Wrong player IDs')
        for p in players:
            if set(point['players'][p]) != {'damage_dealt','damage_taken'}: raise ValueError('Wrong metric keys')
            for metric, value in point['players'][p].items():
                if type(value) is not int or value < previous[p][metric] or (index == 0 and value != 0):
                    raise ValueError('Damage must be nonnegative, integer, cumulative and initially zero')
        previous, last = point['players'], t
    if data['final'] != previous: raise ValueError('Final values differ from final timeline point')
    commentary = strict_json(root/'commentary.json')
    subtitles, highlights = commentary['subtitles'], commentary['highlights']
    if not isinstance(subtitles,list) or not isinstance(highlights,list): raise ValueError('Commentary fields must be arrays')
    last = 0
    for s in subtitles:
        interval(s,duration)
        if s['start_s'] < last or not isinstance(s['text'],str) or not s['text'].strip(): raise ValueError('Overlapping/empty captions')
        last = s['end_s']
    for h in highlights:
        interval(h,duration)
        index = h['subtitle_index']
        if type(index) is not int or not 0 <= index < len(subtitles): raise ValueError('Invalid subtitle reference')
        if not h['players'] or len(set(h['players'])) != len(h['players']) or not set(h['players']).issubset(players): raise ValueError('Invalid highlight players')
        if not isinstance(h['visual_evidence'],str) or not h['visual_evidence'].strip(): raise ValueError('Missing visual evidence')
        if isinstance(h['event_start_s'],bool) or not isinstance(h['event_start_s'],(int,float)) or not 0 <= h['event_start_s'] <= duration:
            raise ValueError('Invalid action time')


def rpp(root, relative):
    path = inside(root, relative)
    text = path.read_text(encoding='utf-8-sig')
    if not text.lstrip().startswith('<REAPER_PROJECT'): raise ValueError('Invalid REAPER project header')
    references = re.findall(r'^\s*FILE\s+(?:"([^"]+)"|(\S+))', text, re.M)
    for quoted, plain in references:
        name = quoted or plain
        relative = posixpath.normpath((path.parent.relative_to(root)/name).as_posix())
        target = inside(root, relative)
        if not target.is_file() or not target.stat().st_size: raise ValueError('Unresolved REAPER media: '+name)
    return len(references)


def media(path, spec, ffprobe, timeout=120, attempts=3):
    result = run_tool([ffprobe,'-v','error','-show_format','-show_streams','-of','json',str(path)], timeout=timeout, attempts=attempts)
    try:
        data = json.loads(result.stdout)
    except ValueError as exc:
        raise InfrastructureError('FFprobe returned malformed JSON') from exc
    streams = data['streams']
    video = next((s for s in streams if s['codec_type']=='video'), None)
    audio = next((s for s in streams if s['codec_type']=='audio'), None)
    if video is not None:
        try:
            rate = float(Fraction(video.get('avg_frame_rate') or video.get('r_frame_rate') or '0'))
        except (ValueError, ZeroDivisionError):
            raise ValueError('Unreadable frame-rate metadata')
        if not math.isfinite(rate) or rate <= 0:
            raise ValueError('Video frame-rate metadata must be positive')
    if audio is not None:
        if int(audio.get('sample_rate', 0)) <= 0 or int(audio.get('channels', 0)) <= 0:
            raise ValueError('Audio sample-rate/channel metadata must be positive')
    for key in ('width','height','min_width','min_height'):
        if key not in spec: continue
        if video is None: raise ValueError('Missing video stream')
        actual = video[key.removeprefix('min_')]
        if (actual < spec[key] if key.startswith('min_') else actual != spec[key]): raise ValueError('Wrong '+key)
    if 'fps' in spec and (not video or abs(float(Fraction(video['avg_frame_rate']))-spec['fps']) > 0.0001): raise ValueError('Wrong fps')
    if 'frames' in spec and (not video or int(video.get('nb_frames',-1)) != spec['frames']): raise ValueError('Wrong/unreported frame count')
    if spec.get('audio_required') and audio is None: raise ValueError('Missing audio track')
    for key, probe_key in [('sample_rate','sample_rate'),('channels','channels'),('codec','codec_name'),('audio_codec','codec_name')]:
        if key in spec:
            actual = audio.get(probe_key) if audio else None
            if key in ('sample_rate','channels') and actual is not None: actual = int(actual)
            if actual != spec[key]: raise ValueError('Wrong audio '+key)
    if 'duration_s' in spec:
        actual = float(data['format']['duration'])
        if abs(actual-spec['duration_s']) > spec['duration_tolerance_s']: raise ValueError('Wrong duration')
    return {'streams': len(streams), 'duration_s': data['format'].get('duration')}



def check(root, contract, ffprobe=None, schema=None, ffmpeg=None, timeout=120, attempts=3):
    from delivery_runtime import check_delivery
    return check_delivery(root, contract, (strict_json, inside, schema_check, interval, dashboard, rpp, media),
                          ffprobe, schema, ffmpeg, timeout, attempts)
