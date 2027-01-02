"""Strictly portable Shotcut replay and native subtitle/track counterfactuals."""
from bisect import bisect_right
import copy
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

from PIL import Image

from common import read, sha
from portable_media import (InvalidProject, MEDIA_SUFFIXES, clip_camera, mapped_cameras,
                            path_value, sequence_frames, split_resource)
from cube import FPS, FRAME_COUNT

FRAMES = FRAME_COUNT
PICTURE = 616
FILE_SERVICES = {'avformat', 'avformat-novalidate', 'qimage', 'pixbuf'}
GENERATORS = {'color', 'colour', 'tractor', 'playlist', ''}
FILTERS = {'subtitle_feed', 'subtitle', 'affine', 'qtblend', 'volume', 'panner', 'fadein', 'fadeout',
           'audiolevel', 'audioconvert', 'autofade', 'brightness', 'resize', 'crop', 'swscale',
           'resample', 'avfilter.afade', 'avfilter.highpass', 'avfilter.lowpass', 'avfilter.alimiter',
           'avfilter.equalizer', 'avfilter.acompressor', 'movit.convert', 'deinterlace', 'avfilter.apad'}
TRANSITIONS = {'mix', 'qtblend', 'frei0r.cairoblend', 'affine', 'composite'}
PICTURE_TRANSFORMS = {'affine', 'qtblend', 'composite'}
DEFAULT_PICTURE_RECT = (0, (720 - PICTURE) / 2, 1280, PICTURE)
ALIGNMENT = {'left': 0., 'top': 0., 'center': .5, 'centre': .5, 'middle': .5,
             'right': 1., 'bottom': 1., '0': 0., '1': .5, '2': 1.}
COMPLEX_TRANSFORM_OPTIONS = {
    'affine': ('ox', 'oy', 'rotate_x', 'rotate_y', 'rotate_z', 'fix_rotate_x', 'fix_rotate_y',
               'fix_rotate_z', 'shear_x', 'shear_y', 'shear_z', 'fix_shear_x', 'fix_shear_y',
               'fix_shear_z', 'invert_scale', 'mirror', 'cycle'),
    'qtblend': ('rotation', 'compositing'),
    'composite': ('invert', 'crop', 'crop_to_fill', 'cycle'),
}
PATH_FIELDS = {'resource', 'filename', 'warp_resource', 'luma', 'av.file', 'fontfile'}
PURE_COLOR = re.compile(r'0|0[xX][0-9a-fA-F]{6,8}|#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?|black', re.ASCII)
FONT_NAME = 'DejaVuSans.ttf'
FONT_FAMILY = 'DejaVu Sans'
QT_STARTUP_FAILURES = ('mlt qt module requires', 'could not connect to display',
                       'could not load the qt platform plugin', 'could not find the qt platform plugin',
                       'no qt platform plugin could be initialized')


class MltEnvironmentError(RuntimeError):
    pass


class UnreadableExport(MltEnvironmentError):
    """The encoder reported success but produced no usable media index."""


def props(node):
    return {p.get('name'): p.text or '' for p in node.findall('property')}


def prop(node, name, value):
    row = next((p for p in node.findall('property') if p.get('name') == name), None)
    if row is None:
        row = ET.SubElement(node, 'property', name=name)
    row.text = str(value)


def profile(root):
    ET.SubElement(root, 'profile', width='1280', height='720', frame_rate_num='30', frame_rate_den='1',
                  progressive='1', sample_aspect_num='1', sample_aspect_den='1', display_aspect_num='16',
                  display_aspect_den='9', colorspace='709')


def subtitle_filters(timeline, srt, background='#00000000', *, frames=FRAMES):
    feed = ET.SubElement(timeline, 'filter', **{'in': '0', 'out': str(frames-1)})
    for k, v in {'mlt_service': 'subtitle_feed', 'feed': 'English', 'lang': 'eng', 'shotcut:filter': 'subtitle_feed',
                 'shotcut:internal': '1', 'text': srt}.items():
        prop(feed, k, v)
    burn = ET.SubElement(timeline, 'filter', **{'in': '0', 'out': str(frames-1)})
    for k, v in {'mlt_service': 'subtitle', 'shotcut:filter': 'subtitle', 'feed': 'English',
                 'geometry': '0 616 1280 104', 'family': 'DejaVu Sans', 'size': '28', 'weight': '400',
                 'style': 'normal', 'fgcolour': '#ffffffff', 'bgcolour': background, 'outline': '0',
                 'olcolour': '#00000000', 'pad': '0', 'halign': 'center', 'valign': 'middle',
                 'opacity': '1', 'shotcut:usePointSize': '1'}.items():
        prop(burn, k, v)


def save(root, path):
    ET.ElementTree(root).write(path, encoding='utf-8', xml_declaration=True)


def baseline(srt, path, background, *, resource='#000000', frames=FRAMES):
    root = ET.Element('mlt', producer='tractor', version='7.27.0')
    profile(root)
    black = ET.SubElement(root, 'producer', id='black', **{'in': '0', 'out': str(frames - 1)})
    prop(black, 'mlt_service', 'color')
    prop(black, 'resource', resource)
    timeline = ET.SubElement(root, 'tractor', id='tractor', **{'in': '0', 'out': str(frames - 1)})
    ET.SubElement(timeline, 'track', producer='black')
    subtitle_filters(timeline, srt, background, frames=frames)
    save(root, path)


def composed_baseline(timeline_root, text, background, *, frames=FRAMES):
    """Render the fixed subtitle style through the audited picture composition.

    An isolated transparent producer retains different edge alpha from a
    fitted video layer over Shotcut's transparent canvas. Reuse the audited
    picture tracks and replace every submitted subtitle filter so the baseline
    keeps the canvas/compositor behavior but has independent glyphs and style.
    The uncaptioned render must also independently verify a blank panel.
    """
    result = copy.deepcopy(timeline_root)
    for parent in result.iter():
        for child in parent.findall('filter'):
            if props(child).get('mlt_service') in {'subtitle', 'subtitle_feed'}:
                parent.remove(child)
    subtitle_filters(result.find('tractor'), text, background, frames=frames)
    return result


def probe(source):
    command = ['ffprobe', '-v', 'error', '-show_streams', '-of', 'json', str(source)]
    try:
        return json.loads(subprocess.check_output(command, timeout=30))['streams']
    except subprocess.CalledProcessError as exc:
        raise InvalidProject(f'Cannot decode {source.name}') from exc


def frame_number(value, default=None):
    if value is None:
        if default is None:
            raise InvalidProject('Missing native frame position')
        return default
    if value.isdecimal():
        return int(value)
    timecode = re.fullmatch(r'(\d+):([0-5]\d):([0-5]\d):(\d{2})', value)
    if timecode:
        hours, minutes, seconds, frames = map(int, timecode.groups())
        if frames >= FPS:
            raise InvalidProject('Invalid frame field in native timecode')
        return (hours * 3600 + minutes * 60 + seconds) * FPS + frames
    match = re.fullmatch(r'(\d+):([0-5]\d):([0-5]\d)(?:[.,](\d{1,6}))?', value)
    if not match:
        raise InvalidProject('Unsupported native frame position')
    h, m, seconds = map(int, match.groups()[:3])
    fractional = float('0.' + (match[4] or '0'))
    return round((3600 * h + 60 * m + seconds + fractional) * FPS)


def rect_values(text):
    fields = re.split(r'[\s/:x]+', text.strip())
    if len(fields) not in (4, 5):
        raise InvalidProject('Invalid size/position rectangle')
    result = []
    try:
        for field, factor in zip(fields, (1280., 720., 1280., 720., 1.)):
            result.append(float(field[:-1]) * factor / 100 if field.endswith('%') else float(field))
    except ValueError as exc:
        raise InvalidProject('Invalid size/position units') from exc
    if not all(math.isfinite(value) for value in result):
        raise InvalidProject('Non-finite size/position value')
    return tuple(result) if len(result) == 5 else (*result, 1.)


def fit_rect(rect, horizontal, vertical, distort, fill, source_height=PICTURE):
    if not all(math.isfinite(value) for value in rect):
        raise InvalidProject('Non-finite interpolated size/position value')
    x, y, width, height, opacity = rect
    if width <= 0 or height <= 0 or opacity < .98:
        return None
    if not distort:
        fit = min(width / 1280, height / source_height)
        if not fill:
            fit = min(fit, 1.)
        use_width, use_height = 1280 * fit, source_height * fit
        x += (width - use_width) * horizontal
        y += (height - use_height) * vertical
        width, height = use_width, use_height
    return x, y, width, height


def animated_rect(text, at, length, repeat, mirror):
    if '=' not in text:
        return rect_values(text)
    points = {}
    for term in text.split(';'):
        if not term.strip():
            continue
        key, value = term.split('=', 1)
        key = key.strip()
        method = key[-1:] if key.endswith(('~', '|', '!')) else ''
        position = key[:-1] if method else key
        frame = frame_number(position.removeprefix('-'))
        if position.startswith('-'):
            frame = length - frame
        if frame < 0 or frame in points:
            raise InvalidProject('Invalid or duplicate size/position keyframe')
        points[frame] = method, rect_values(value)
    if not points:
        raise InvalidProject('Missing size/position keyframes')
    times = sorted(points)
    period = length or times[-1]
    if repeat and period and at >= period:
        section, at = divmod(at, period)
        if mirror and section % 2:
            at = period - at
    index = max(0, bisect_right(times, at) - 1)
    left = times[index]
    method, start = points[left]
    if at <= left or index == len(times) - 1 or method in ('|', '!'):
        return start
    right = times[index + 1]
    end = points[right][1]
    t = (at - left) / (right - left)
    if method == '~':
        before = points[times[max(0, index - 1)]][1]
        after = points[times[min(len(times) - 1, index + 2)]][1]
        # Shotcut's loose smooth keys use a uniform Catmull–Rom spline.
        return tuple(
            a + t * (.5 * (b - p) + t * (p - 2.5 * a + 2 * b - .5 * q
                     + t * (.5 * (q - p) + 1.5 * (a - b))))
            for p, a, b, q in zip(before, start, end, after))
    return tuple(a + t * (b - a) for a, b in zip(start, end))


def picture_transform(effect, pp, frame, frames, source_height=PICTURE):
    service = pp['mlt_service']
    transition = effect.tag == 'transition'
    begin = frame_number(pp.get('in'), 0)
    has_out = pp.get('out') is not None
    end = frame_number(pp.get('out'), frames - 1)
    always = transition and int(pp.get('always_active', 0))
    if end < begin:
        raise InvalidProject('Invalid size/position time range')
    if not always and not begin <= frame <= end:
        return None, False
    if service == 'affine' and not transition:
        pp = {key.removeprefix('transition.'): value for key, value in pp.items() if key.startswith('transition.')}
    if (any(pp.get(key) and float(pp[key]) != 0 for key in COMPLEX_TRANSFORM_OPTIONS[service])
            or (service == 'composite' and any(float(pp.get(key, 1)) != 1 for key in ('scale_x', 'scale_y')))
            or pp.get('luma')):
        raise InvalidProject('Camera picture transform is not an axis-aligned edit')
    text = pp.get('geometry', pp.get('rect')) if service == 'composite' else pp.get('rect')
    distort = int(pp.get('distort', 0))
    if text is None and service == 'qtblend':
        if distort:
            raise InvalidProject('Missing qtblend rectangle for distorted scaling')
        return None, False
    # Qt centers the aspect fit internally. Affine and composite expose alignment.
    horizontal, vertical = .5, .5
    if service != 'qtblend':
        defaults = ('left', 'top') if service == 'composite' else ('center', 'middle')
        horizontal = ALIGNMENT[pp.get('halign', defaults[0])]
        vertical = ALIGNMENT[pp.get('valign', defaults[1])]
    repeat = service != 'qtblend' and not int(pp.get('repeat_off', 0))
    length = end - begin + 1
    if not has_out and (transition or service == 'affine'):
        length = 0
    rect = animated_rect(text if text is not None else '0 0 1280 720 1', frame - begin,
                         length, repeat, not int(pp.get('mirror_off', 0)))
    bounds = fit_rect(rect, horizontal, vertical, distort, service == 'qtblend' or int(pp.get('fill', 1)),
                      source_height)
    if service == 'affine' and bounds is not None:
        # In MLT's affine sampling mode these are inverse source-space scales.
        # With scale=1 the rect controls sizing alone, as it does in qtblend.
        mode = float(pp.get('scale', 0))
        sx, sy = (float(pp.get(axis, 1)) for axis in ('scale_x', 'scale_y'))
        if mode not in (0., 1.) or not (math.isfinite(sx) and sx == sy and sx > 0):
            raise InvalidProject('Cannot verify nonuniform or invalid affine scaling')
        if not mode and sx != 1:
            x, y, w, h = bounds
            width, height = w / sx, h / sy
            if width > 3 * 1280 or height > 3 * PICTURE:
                raise InvalidProject('Picture crop exceeds replay bounds')
            bounds = x + (w - width) / 2, y + (h - height) / 2, width, height
    return bounds, True


def picture_transforms(node, tag):
    for effect in node.findall(tag):
        pp = {**effect.attrib, **props(effect)}
        if pp.get('mlt_service') in PICTURE_TRANSFORMS and not int(pp.get('disable', 0)):
            yield effect, pp


def picture_at(effects, frame, frames):
    rect, active = None, False
    for effect, pp in effects:
        current, applies = picture_transform(effect, pp, frame, frames)
        if applies:
            if active:
                raise InvalidProject('Cannot establish picture geometry through stacked size/position transforms')
            rect, active = current, True
    return rect, active


def camera_sources(delivery):
    return mapped_cameras(read(delivery / 'delivery.json'), delivery)


def plain_affine(effects):
    # The affine *filter* forwards only transition.* geometry to MLT. A plain
    # geometry property does not transform the input to a later composite.
    return all(p['mlt_service'] == 'affine' and not any(k.startswith('transition.') for k in p)
               for _, p in effects)


def final_picture(layers, filters, timeline, frame, frames, already_framed):
    """Apply a tractor edit in profile coordinates, preserving the camera's aspect ratio."""
    edits = []
    for node, pp in filters:
        rect, active = picture_transform(node, pp, frame, frames, source_height=720)
        if active:
            edits.append((pp['mlt_service'], rect))
    if not edits:
        return layers
    if len(edits) != 1:
        raise InvalidProject('Cannot establish bounds of a reframed composition')
    service, rect = edits[0]
    if rect is None:
        return []
    blended = False
    for node in timeline.findall('transition'):
        pp = {**node.attrib, **props(node)}
        if pp.get('mlt_service') == 'mix' or int(pp.get('disable', 0)):
            continue
        if int(pp.get('always_active', 0)) or (
                frame_number(pp.get('in'), 0) <= frame <= frame_number(pp.get('out'), frames - 1)):
            if int(pp.get('b_track', 0)) in {layer['track'] for layer in layers}:
                blended = True
    # Qt and an active picture compositor receive the padded profile canvas.
    # A direct affine filter instead samples the unpadded camera into its rect.
    if service == 'affine' and not blended:
        if already_framed or len(layers) != 1:
            raise InvalidProject('Cannot establish bounds of a reframed composition')
        transformed = [dict(layers[0], rect=list(rect))]
    else:
        x, y, width, height = rect
        sx, sy = width / 1280, height / 720
        transformed = []
        for layer in layers:
            left, top, w, h = layer['rect']
            transformed.append(dict(layer, rect=[x + left*sx, y + top*sy, w*sx, h*sy]))
    if any(abs(row['rect'][2] - row['rect'][3] * 1280 / PICTURE) > 2 for row in transformed):
        raise InvalidProject('Nonuniform scaling of a reframed composition')
    return [layer for layer in transformed if picture_area(layer['rect']) >= 16]


def timeline_views(root, timeline, nodes, delivery, video_tracks, video_ids, *, frames):
    cameras, layout = camera_sources(delivery)
    video_ids = set(video_ids)
    tracks = timeline.findall('track')
    transitions = {index: [] for index in video_tracks}
    for effect, pp in picture_transforms(timeline, 'transition'):
        bottom, top = int(pp.get('a_track', 0)), int(pp.get('b_track', 0))
        if not 0 <= bottom < top < len(tracks):
            raise InvalidProject('Invalid picture transition tracks')
        if top in transitions:
            transitions[top].append((effect, pp))
    timeline_filters = list(picture_transforms(timeline, 'filter'))
    result = [[] for _ in range(frames)]
    framed = set()
    for index in video_tracks:
        playlist = nodes[tracks[index].get('producer')]
        track_effects = list(picture_transforms(playlist, 'filter'))
        entries = [(playlist.tag, playlist)] if playlist.tag != 'playlist' else [
            (item.tag, item) for item in playlist if item.tag in {'entry', 'blank'}]
        cursor = 0
        for tag, entry in entries:
            if tag == 'blank':
                cursor += frame_number(entry.get('length'))
                continue
            source = nodes[entry.get('producer')] if tag == 'entry' else entry
            first = frame_number(entry.get('in'), 0)
            last = frame_number(entry.get('out'), frame_number(source.get('out'), frames - 1))
            if last < first:
                raise InvalidProject('Invalid picture trim')
            if source.get('id') in video_ids and cursor < frames:
                count = min(last - first + 1, frames - cursor)
                camera = clip_camera(props(source), cameras, delivery / 'post/media', first, count)
                source_effects = list(picture_transforms(source, 'filter'))
                # MLT attaches entry filters to the cut, in the producer's timebase.
                if tag == 'entry':
                    source_effects.extend(picture_transforms(entry, 'filter'))
                playlist_effects = track_effects if playlist is not source else []
                source_frames = frame_number(source.get('out'), last) + 1
                for at in range(cursor, cursor + count):
                    source_frame = first + at - cursor
                    rect, active = picture_at(source_effects, source_frame, source_frames)
                    track_rect, track_active = picture_at(playlist_effects, at, frames)
                    transition_rect, transition_active = picture_at(transitions[index], at, frames)
                    if (transition_active and track_active and plain_affine(playlist_effects)
                            and all(p['mlt_service'] == 'composite' for _, p in transitions[index])):
                        track_active = False
                    if transition_active and (active or track_active):
                        raise InvalidProject('Cannot establish bounds of stacked reframing')
                    if active and track_active and (rect is None or any(
                            abs(a - b) > 1. for a, b in zip(rect, (0, 0, 1280, PICTURE)))):
                        raise InvalidProject('Cannot establish bounds of stacked reframing')
                    if transition_active:
                        rect = transition_rect
                    elif track_active:
                        rect = track_rect
                    elif not active:
                        rect = DEFAULT_PICTURE_RECT
                    if active or track_active or transition_active:
                        framed.add(at)
                    if rect is not None and picture_area(rect) >= 16:
                        result[at].append({'camera': camera, 'rect': list(rect), 'track': index})
            cursor += last - first + 1
    # Exclude pictures completely covered by a later, fully opaque track.
    for frame, layers in enumerate(result):
        if layers and timeline_filters:
            layers = final_picture(layers, timeline_filters, timeline, frame, frames, frame in framed)
        result[frame] = [layer for k, layer in enumerate(layers) if not any(
            top['rect'][0] <= layer['rect'][0] and top['rect'][1] <= layer['rect'][1] and
            top['rect'][0] + top['rect'][2] >= layer['rect'][0] + layer['rect'][2] and
            top['rect'][1] + top['rect'][3] >= layer['rect'][1] + layer['rect'][3] for top in layers[k + 1:])]
    return result, layout


def picture_area(rect):
    x, y, width, height = rect
    return (max(0., min(1280, x + width) - max(0., x))
            * max(0., min(PICTURE, y + height) - max(0., y)))


def inspect(project, delivery, font_sha256=None, *, frames=FRAMES, multiview=True):
    delivery = delivery.resolve()
    raw = project.read_bytes()
    if len(raw) > 8_000_000 or b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper():
        raise InvalidProject('Unsafe or oversized MLT XML')
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise InvalidProject('Invalid MLT XML') from exc
    if root.tag != 'mlt' or root.find('.//consumer') is not None:
        raise InvalidProject('Missing native MLT or embedded export location')
    declared = root.attrib.pop('root', '.')
    base = (project.parent / declared).resolve()
    if not base.is_relative_to(delivery) or re.match(r'(^[\\/]|^[A-Za-z]+:)', declared):
        raise InvalidProject('Absolute or escaping MLT root')
    allowed_tags = {'mlt','profile','producer','chain','playlist','tractor','entry','blank','track','property','filter','transition'}
    missing_audio = set()
    missing_media = set()
    audio_streams = {}
    invalid_font = False
    for node in root.iter():
        if node.tag not in allowed_tags:
            raise InvalidProject(f'Unsupported native MLT element {node.tag}')
        pp = props(node)
        if len(pp) != len(node.findall('property')):
            raise InvalidProject('Ambiguous MLT properties')
        if node.tag in {'filter', 'transition'}:
            attribute_service = node.get('mlt_service')
            if attribute_service in PICTURE_TRANSFORMS:
                if 'mlt_service' in pp:
                    raise InvalidProject('Ambiguous MLT service')
                prop(node, 'mlt_service', node.attrib.pop('mlt_service'))
                pp['mlt_service'] = attribute_service
            if pp.get('mlt_service') in PICTURE_TRANSFORMS:
                if node.attrib.keys() & pp.keys():
                    raise InvalidProject('Ambiguous MLT properties')
                pp = {**node.attrib, **pp}
        service = pp.get('mlt_service','')
        rules = {'producer': FILE_SERVICES | GENERATORS, 'chain': FILE_SERVICES,
                 'filter': FILTERS, 'transition': TRANSITIONS, 'playlist': GENERATORS, 'tractor': GENERATORS}
        if node.tag in rules and service not in rules[node.tag]:
            raise InvalidProject(f'Unsupported MLT service {service}')
        for field in (PATH_FIELDS & pp.keys()):
            value = pp[field]
            if not value:
                continue
            if service in {'color','colour'} and field == 'resource':
                if not PURE_COLOR.fullmatch(value):
                    raise InvalidProject('Unexpected color producer resource')
                continue
            soundtrack = delivery / 'soundtrack.wav' if field == 'resource' and service in FILE_SERVICES else None
            media_clip = soundtrack is not None and node.tag in ('producer', 'chain')
            caption_font = field == 'fontfile' and service == 'subtitle'
            _, begin = split_resource(value)
            if begin is not None and not (media_clip and service in ('qimage', 'pixbuf')):
                raise InvalidProject('Sequence parameters require an image producer')
            audio_resource = media_clip and Path(value).suffix.lower() in {'.wav', '.aif', '.aiff', '.flac', '.ogg'}
            resolved = path_value(value, base, delivery / ('fonts' if field == 'fontfile' else 'post/media'),
                                  {'.ttf'} if field == 'fontfile' else MEDIA_SUFFIXES, extra=soundtrack,
                                  allow_missing=caption_font or media_clip)
            if caption_font and not resolved.is_file():
                invalid_font = True
            if audio_resource:
                if resolved not in audio_streams:
                    try:
                        audio_streams[resolved] = probe(resolved) if resolved.is_file() else []
                    except InvalidProject:
                        audio_streams[resolved] = []
                if not audio_streams[resolved]:
                    # Only the graph check below can authorize muting. Never
                    # accept a broken source on a visible or shared track.
                    missing_audio.add(node)
            elif media_clip and '%' not in resolved.name and not resolved.is_file():
                missing_media.add(node)
            node.attrib.pop(field, None)
            # The offset belongs to the native producer, not the file extension.
            prop(node, field, str(resolved) + (f'?begin={begin}' if begin is not None else ''))
    cfg = root.find('profile')

    def ratio_matches(field, expected):
        num, den = (cfg.get(f'{field}_{part}', '') for part in ('num', 'den'))
        return (all(re.fullmatch('[0-9]{1,10}', v) for v in (num, den))
                and 0 < int(num) == expected * int(den) <= 2**31 - 1)

    if (cfg is None or cfg.get('width') != '1280' or cfg.get('height') != '720'
            or cfg.get('progressive') != '1' or not ratio_matches('frame_rate', FPS)
            or not ratio_matches('sample_aspect', 1)):
        raise InvalidProject('Incorrect postproduction timeline profile')
    tractors = root.findall('tractor')
    if len(tractors) != 1:
        raise InvalidProject('Exactly one native timeline is required')
    timeline = tractors[0]
    if (frame_number(timeline.get('in'), 0), frame_number(timeline.get('out'), frames - 1)) != (0, frames - 1):
        raise InvalidProject('Incorrect native timeline extent')
    nodes = {node.get('id'):node for node in root if node.get('id')}
    if len(nodes) != sum(node.get('id') is not None for node in root):
        raise InvalidProject('Duplicate timeline IDs')
    reachable = set()
    def walk(node, visiting):
        ident = node.get('id')
        if ident in visiting:
            raise InvalidProject('Cyclic producer graph')
        if ident in reachable:
            return
        for link in [*node.findall('track'), *node.findall('entry')]:
            name = link.get('producer')
            if name not in nodes:
                raise InvalidProject('Broken timeline resource reference')
            walk(nodes[name], visiting | {ident})
        reachable.add(ident)
    walk(timeline, set())
    # Keep native track indices and edit boundaries. Only remove unreachable or
    # explicitly video-hidden audio clips from the verifier's copy.
    def blank_clip(leaf, ident):
        leaf.clear()
        leaf.tag = 'playlist'
        leaf.set('id', ident)
        ET.SubElement(leaf, 'blank', length=str(frames))

    muted_clips, unused_clips = [], []
    for leaf in missing_audio | missing_media:
        ident = leaf.get('id')
        if not ident or nodes.get(ident) is not leaf:
            raise InvalidProject('Unidentified missing resource')
        if ident not in reachable:
            unused_clips.append(ident)
            blank_clip(leaf, ident)
            continue
        if leaf in missing_media:
            raise InvalidProject('Missing portable resource on the active timeline')
        parents = {node.get('id') for node in root.findall('playlist')
                   if any(e.get('producer') == ident for e in node.findall('entry'))}
        if any(t.get('producer') in parents | {ident} and t.get('hide') not in ('video', 'both')
               for t in timeline.findall('track')):
            raise InvalidProject('Missing resource on a visible track')
        if any(e.get('producer') in parents for e in root.iter('entry')):
            raise InvalidProject('Missing resource inside nested timeline')
        muted_clips.append(ident)
        blank_clip(leaf, ident)
    audio_tracks, video_tracks, video_ids = [], [], []
    serial_images = False
    for track_index, track in enumerate(timeline.findall('track')):
        node = nodes[track.get('producer')]
        stream_types = set()
        leaves = {leaf.get('id'): leaf for leaf in [node, *(nodes[e.get('producer')] for e in node.findall('entry'))]}
        for leaf in leaves.values():
            values = props(leaf)
            if values.get('mlt_service') not in FILE_SERVICES:
                continue
            target = Path(split_resource(values['resource'])[0])
            if '%' in target.name:
                if values.get('mlt_service') == 'pixbuf' and track.get('hide') not in ('video', 'both'):
                    serial_images = True
                for frame in sequence_frames(target, delivery / 'post/media'):
                    try:
                        if frame.suffix.lower() == '.exr':
                            sizes = [(s['width'], s['height']) for s in probe(frame) if s['codec_type'] == 'video']
                        else:
                            with Image.open(frame) as image:
                                sizes = [image.size]
                    except OSError as exc:
                        raise InvalidProject(f'Cannot read image sequence frame: {frame.name}') from exc
                    if sizes != [(1280, PICTURE)]:
                        raise InvalidProject(f'Incorrect image sequence frame size: {frame.name}')
                kinds = {'video'}
            elif target.is_file():
                streams = audio_streams.get(target) or probe(target)
                kinds = {s['codec_type'] for s in streams}
                if 'video' in kinds and not all((s['width'],s['height'])==(1280,616) for s in streams if s['codec_type']=='video'):
                    raise InvalidProject('Video input does not have the Blender picture size')
            else:
                kinds = {'video'}
            if 'video' in kinds:
                video_ids.append(leaf.get('id'))
                if 'audio' in kinds:
                    raise InvalidProject('Blender image track includes redundant audio')
            stream_types |= kinds
        if stream_types == {'audio'} and track.get('hide') != 'audio':
            audio_tracks.append(track_index)
        if stream_types == {'video'} and track.get('hide') not in ('video','both'):
            video_tracks.append(track_index)
    native = []
    active_burn = []
    font = delivery / 'fonts' / FONT_NAME
    verified_font = False
    if font.is_file() and font.resolve() == font and font_sha256:
        verified_font = sha(font) == font_sha256
    portable_burns = []
    for ident in reachable:
        for filt in nodes[ident].findall('filter'):
            info = props(filt)
            if info.get('disable') == '1':
                continue
            if info.get('mlt_service') == 'subtitle_feed' and info.get('text'):
                native.append({'feed': info.get('feed'), 'text': info.get('text')})
            if info.get('mlt_service') == 'subtitle':
                active_burn.append(info)
                explicit = info.get('fontfile', '')
                family = info.get('family', '')
                valid = (family == FONT_FAMILY and not explicit or
                         explicit == str(font) and family in ('', FONT_FAMILY))
                portable_burns.append(valid)
                if valid and explicit and not family:
                    prop(filt, 'family', FONT_FAMILY)
    portable_font = verified_font and not invalid_font and portable_burns == [True]
    facts = {'missing_audio_clips': sorted(muted_clips), 'missing_unused_clips': sorted(unused_clips),
             'portable_font': portable_font, 'verified_font': verified_font, 'structural_pass': bool(video_tracks),
             'audio_tracks': audio_tracks, 'video_ids': video_ids, 'native': native, 'burn': active_burn}
    if serial_images:
        facts['serial_image_replay'] = True
    if multiview:
        try:
            views, layout = timeline_views(root, timeline, nodes, delivery, video_tracks, video_ids, frames=frames)
            facts.update(views=views, layout=layout)
        except (InvalidProject, OSError, KeyError, TypeError, ValueError) as exc:
            # Preserve the independent audio/native-subtitle replay when the
            # multiview evidence is insufficient.
            facts.update(views=[], layout_error=str(exc))
    return root, facts


def run_mlt(project, movie, font_dir=None, *, frames=FRAMES, serial_images=False):
    # Concurrent pixbuf reads can return another worker's image. Preserve the
    # producer, its native rate and trim, but read numbered images in order.
    scheduling = 'real_time=0' if serial_images else 'real_time=-2'
    command = ['shotcut-melt', str(project), 'in=0', f'out={frames - 1}', '-consumer', 'avformat:' + str(movie),
               'vcodec=libx264', 'crf=15', 'preset=fast', 'pix_fmt=yuv420p', 'acodec=aac', 'ab=448k', 'aac_pns=0', 'aac_is=0',
               'ar=48000', 'ac=2', 'threads=3', scheduling, 'f=mp4', 'movflags=+faststart']
    log_path = movie.with_suffix('.log')
    env = os.environ.copy()
    env['QT_QPA_PLATFORM'] = 'offscreen'
    with tempfile.TemporaryDirectory(prefix='rubik-fonts-') as temporary:
        root = Path(temporary)
        config = root / 'fonts.conf'
        # Register only the approved family file. In particular, a second
        # font with the same family name cannot shadow the portable font.
        isolated_fonts = root / 'fonts'
        isolated_fonts.mkdir()
        if font_dir is not None and (font_dir / FONT_NAME).is_file():
            shutil.copyfile(font_dir / FONT_NAME, isolated_fonts / FONT_NAME)
        # Use the fixed renderer's rasterization rules without registering
        # its system font directories or the submitting user's font paths.
        rules = ('10-hinting-slight.conf', '10-sub-pixel-rgb.conf', '10-yes-antialias.conf',
                 '11-lcdfilter-default.conf', '20-unhint-small-dejavu-sans.conf')
        includes = ''.join(f'<include ignore_missing="yes">/etc/fonts/conf.d/{name}</include>' for name in rules)
        config.write_text(f'<fontconfig><dir>{escape(str(isolated_fonts))}</dir>'
                          f'<cachedir>{escape(str(root))}</cachedir>{includes}</fontconfig>', encoding='utf-8')
        env['FONTCONFIG_FILE'] = str(config)
        env['FONTCONFIG_PATH'] = str(root)
        timeout = None
        try:
            with log_path.open('w', encoding='utf-8') as log:
                done = subprocess.run(command, cwd=project.parent, env=env, stdout=log, stderr=subprocess.STDOUT, timeout=900)
        except subprocess.TimeoutExpired as exc:
            timeout = exc
    errors = log_path.read_text(encoding='utf-8', errors='replace').lower()
    if any(message in errors for message in QT_STARTUP_FAILURES):
        raise MltEnvironmentError(f'Native MLT could not initialize Qt for {movie.name}. See {log_path.name}.')
    if timeout is not None:
        raise InvalidProject(f'Native MLT export timed out: {movie.name}') from timeout
    if done.returncode or not movie.is_file() or any(s in errors for s in ('failed to load filter', 'failed to load transition')):
        raise InvalidProject('Native MLT export failed: ' + movie.name)


def verified_export(project, movie, fonts, *, frames, serial_images=False):
    """Retry only successful verifier exports whose MP4 index cannot be read."""
    for attempt in range(2):
        run_mlt(project, movie, fonts, frames=frames, serial_images=serial_images)
        try:
            streams = probe(movie)
        except InvalidProject:
            streams = []
        if any(s.get('codec_type') == 'video' for s in streams):
            # Frame count, content and agreement are checked separately.
            return attempt
        movie.unlink(missing_ok=True)
        if attempt == 0:
            log = movie.with_suffix('.log')
            if log.is_file():
                log.replace(movie.with_suffix('.first.log'))
    raise UnreadableExport(f'No readable video index after repeated successful MLT exports: {movie.name}')


def replay(submission, outcome, font_sha256=None, *, frames=FRAMES, multiview=True):
    result = {'status': 'measured', 'structural_pass': False, 'native': [], 'burn': []}
    with tempfile.TemporaryDirectory(prefix='rubik-portable-') as tmp:
        delivery = Path(tmp) / 'relocated'
        shutil.copytree(submission, delivery)
        project = delivery / 'post/tutorial.mlt'
        if not project.is_file():
            result['reason'] = 'Missing post/tutorial.mlt'
        else:
            try:
                root, facts = inspect(project, delivery, font_sha256, frames=frames, multiview=multiview)
            except (InvalidProject, KeyError, TypeError, UnicodeError, subprocess.TimeoutExpired) as exc:
                result['reason'] = str(exc)
            else:
                result.update(facts)
                stripped, silent = copy.deepcopy(root), copy.deepcopy(root)
                for parent in stripped.iter():
                    for child in parent.findall('filter'):
                        if props(child).get('mlt_service') == 'subtitle':
                            parent.remove(child)
                for i, track in enumerate(silent.find('tractor').findall('track')):
                    if i in facts['audio_tracks']:
                        track.set('hide','both')
                fonts = delivery / 'fonts' if facts['verified_font'] else None
                srt = delivery / 'subtitles.srt'
                captions_available = (facts['portable_font'] and srt.is_file() and 0 < srt.stat().st_size < 1_000_000)
                if not captions_available:
                    # Never register an unverified font or award credit for substituted glyphs.
                    root = stripped
                    for parent in silent.iter():
                        for child in parent.findall('filter'):
                            if props(child).get('mlt_service') == 'subtitle':
                                parent.remove(child)
                    result['caption_replay_skipped'] = True

                def export(path, name, *, independent_baseline=False):
                    movie = outcome / f'{name}.mp4'
                    try:
                        serial = facts.get('serial_image_replay', False) and not independent_baseline
                        if verified_export(path, movie, fonts, frames=frames, serial_images=serial):
                            result.setdefault('retried_exports', []).append(name)
                    except UnreadableExport as exc:
                        # The silent control measures track independence only.
                        # The film and submitted WAV are still measured directly.
                        if name != 'without_audio':
                            raise
                        result.setdefault('unavailable_controls', {})[name] = str(exc)
                    except MltEnvironmentError:
                        movie.unlink(missing_ok=True)
                        raise
                    except InvalidProject as exc:
                        movie.unlink(missing_ok=True)
                        if independent_baseline:
                            raise MltEnvironmentError(f'{exc}. See {movie.with_suffix(".log").name}.') from exc
                        result.setdefault('export_errors', {})[name] = str(exc)

                try:
                    for name, tree in [('replay', root), ('without_subtitles', stripped), ('without_audio', silent)]:
                        # Keep the rewritten verification copy in the temporary working folder.
                        path = Path(tmp) / f'{name}.mlt'
                        save(tree, path)
                        export(path, name)
                    # Compare the picture against the single editable feed's
                    # own timestamp representation. The score separately checks
                    # exported SRT and native cues for equal inclusive frame IDs.
                    if captions_available and len(facts['native']) == 1:
                        text = facts['native'][0]['text']
                        for name, resource, background in (
                            ('transparent', '#000000', '#00000000'),
                            ('black', '#000000', '#ff000000'),
                            ('gui_transparent', '0', '#00000000'),
                            ('gui_black', '0', '#ff000000'),
                        ):
                            path = Path(tmp) / f'baseline_{name}.mlt'
                            baseline(text, path, background, resource=resource, frames=frames)
                            export(path, f'baseline_{name}', independent_baseline=True)
                        path = Path(tmp) / 'baseline_composed.mlt'
                        save(composed_baseline(root, text, '#00000000', frames=frames), path)
                        export(path, 'baseline_composed')
                except MltEnvironmentError as exc:
                    # Keep the stage receipt and native logs when scoring cannot continue.
                    result.update(status='failed', environment_error=str(exc))
    (outcome / 'post.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
