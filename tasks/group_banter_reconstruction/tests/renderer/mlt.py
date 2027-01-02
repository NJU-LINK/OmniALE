import json
import os
from pathlib import Path
import re
import subprocess
import xml.etree.ElementTree as ET
from fractions import Fraction


QT_STARTUP_ERRORS = (
    'mlt qt module requires',
    'could not connect to display',
    'could not load the qt platform plugin',
    'could not find the qt platform plugin',
    'no qt platform plugin could be initialized',
)


class MltEnvironmentError(RuntimeError):
    """The Qt runtime could not initialize for native MLT export."""


def props(node):
    return {p.get('name'): p.text or '' for p in node.findall('property')}


def prop(node, name, value):
    p = next((p for p in node.findall('property') if p.get('name') == name), None)
    if p is None:
        p = ET.SubElement(node, 'property', name=name)
    p.text = str(value)


def profile(root):
    ET.SubElement(root, 'profile', description='Sprite 24 fps', width='1280', height='640',
                  frame_rate_num='24', frame_rate_den='1', progressive='1',
                  sample_aspect_num='1', sample_aspect_den='1', display_aspect_num='2',
                  display_aspect_den='1', colorspace='709')


def subtitle_filters(tractor, srt, frame_count):
    feed = ET.SubElement(tractor, 'filter', **{'in': '0', 'out': str(frame_count - 1)})
    for k, v in {'mlt_service': 'subtitle_feed', 'feed': 'English', 'lang': 'eng',
                 'shotcut:filter': 'subtitle_feed', 'shotcut:internal': '1', 'text': srt}.items():
        prop(feed, k, v)
    burn = ET.SubElement(tractor, 'filter', **{'in': '0', 'out': str(frame_count - 1)})
    for k, v in {'mlt_service': 'subtitle', 'shotcut:filter': 'subtitle', 'feed': 'English',
                 'geometry': '0 536 1280 104', 'family': 'DejaVu Sans', 'size': '28',
                 'weight': '400', 'style': 'normal', 'fgcolour': '#ffffffff',
                 'bgcolour': '#00000000', 'olcolour': '#00000000', 'outline': '0',
                 'pad': '0', 'halign': 'center', 'valign': 'middle', 'opacity': '1',
                 'shotcut:usePointSize': '1'}.items():
        prop(burn, k, v)


def baseline(srt, path, frame_count):
    root = ET.Element('mlt', producer='tractor', version='7.26.0')
    profile(root)
    producer = ET.SubElement(root, 'producer', id='black', **{'in': '0', 'out': str(frame_count - 1)})
    prop(producer, 'mlt_service', 'color'); prop(producer, 'resource', '#000000')
    tractor = ET.SubElement(root, 'tractor', id='tractor', **{'in': '0', 'out': str(frame_count - 1)})
    ET.SubElement(tractor, 'track', producer='black')
    subtitle_filters(tractor, srt, frame_count)
    ET.ElementTree(root).write(path, encoding='utf-8', xml_declaration=True)


def run_mlt(project, movie, *, lossless_audio=False, serial_images=False):
    # An explicit consumer ignores output destinations in the submitted project.
    # MLT's AAC encoder can damage the right channel at the end of this timeline.
    # MOV preserves exact video timestamps and carries PCM for the FFmpeg encode.
    intermediate = movie.with_suffix('.pcm.mov') if lossless_audio else movie
    audio_args = (['acodec=pcm_s16le', 'f=mov'] if lossless_audio else
                  ['acodec=aac', 'ab=192k', 'f=mp4', 'movflags=+faststart'])
    # Concurrent pixbuf reads can return another worker's image. Do not alter
    # the producer, its native rate or the submitted trim.
    scheduling = 'real_time=0' if serial_images else 'real_time=-2'
    command = ['shotcut-melt', str(project), '-consumer',
               'avformat:' + str(intermediate), 'vcodec=libx264', 'crf=18', 'preset=fast',
               'pix_fmt=yuv420p', 'ar=48000', 'ac=2', 'threads=2', scheduling, *audio_args]
    env = os.environ.copy()
    env['QT_QPA_PLATFORM'] = 'offscreen'
    log_path = movie.with_suffix('.log')
    try:
        with log_path.open('w', encoding='utf8') as log:
            done = subprocess.run(command, cwd=project.parent, env=env, stdout=log,
                                  stderr=subprocess.STDOUT, timeout=600)
        errors = log_path.read_text(encoding='utf8', errors='replace').lower()
        for message in QT_STARTUP_ERRORS:
            if message in errors:
                raise MltEnvironmentError(f'Native MLT Qt startup failed for {movie.name}: {message}')
        failures = ('failed to load filter', 'failed to load transition')
        if done.returncode or not intermediate.is_file() or any(s in errors for s in failures):
            raise ValueError('Native MLT export failed: ' + movie.name)
        if lossless_audio:
            with log_path.open('a', encoding='utf8') as log:
                subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-i', str(intermediate),
                                '-map', '0:v:0', '-map', '0:a:0?', '-c:v', 'copy', '-c:a', 'aac',
                                '-b:a', '192k', '-movflags', '+faststart', str(movie)],
                               stdout=log, stderr=subprocess.STDOUT, check=True, timeout=120)
    finally:
        if lossless_audio:
            intermediate.unlink(missing_ok=True)


def stream_types(path):
    data = subprocess.check_output(['ffprobe', '-v', 'error', '-show_streams', '-of', 'json', str(path)], timeout=30)
    return {s['codec_type'] for s in json.loads(data)['streams']}


def media_length(path, speed=1):
    data = subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
                                    '-of', 'json', str(path)], timeout=30)
    duration = json.loads(data).get('format', {}).get('duration')
    if not duration or duration == 'N/A':
        return None
    return round(Fraction(duration) * 24 / abs(speed))


def frame_number(value, default=None):
    if value is None:
        if default is None:
            raise ValueError('Missing native timeline extent')
        return default
    if value.isdecimal():
        return int(value)
    # Shotcut can serialize non-drop timecode as HH:MM:SS:FF.
    timecode = re.fullmatch(r'(\d+):([0-5]\d):([0-5]\d):(\d{2})', value)
    if timecode:
        hours, minutes, seconds, frames = map(int, timecode.groups())
        if frames >= 24:
            raise ValueError('Invalid frame field in 24 fps timecode')
        return (hours * 3600 + minutes * 60 + seconds) * 24 + frames
    stamp = re.fullmatch(r'(\d+):([0-5]\d):([0-5]\d)(?:[.,](\d+))?', value)
    if stamp:
        hours, minutes, seconds = map(int, stamp.groups()[:3])
        fraction = stamp[4] or '0'
        return round((hours * 3600 + minutes * 60 + seconds) * 24 + int(fraction) * 24 / 10**len(fraction))
    raise ValueError('Invalid native timeline extent')


def timeline_length(node, ids, ancestors=frozenset(), *, media_lengths=None):
    if media_lengths is None:
        media_lengths = {}

    def source_length(link):
        return timeline_length(ids[link.get('producer')], ids, ancestors, media_lengths=media_lengths)

    ident = node.get('id')
    if ident in ancestors:
        raise ValueError('Cyclic timeline reference')
    ancestors = ancestors | {ident}
    links = node.findall('track')
    if links:
        length = max(source_length(link) for link in links)
        if node.get('out') is not None:
            length = max(length, frame_number(node.get('out')) + 1)
        return length - frame_number(node.get('in'), 0)
    if node.tag == 'playlist':
        length = 0
        for entry in node:
            if entry.tag == 'blank':
                length += frame_number(entry.get('length'))
            elif entry.tag == 'entry':
                start = frame_number(entry.get('in'), 0)
                stop = (frame_number(entry.get('out')) if entry.get('out') is not None
                        else source_length(entry) - 1)
                if stop < start:
                    raise ValueError('Invalid native timeline clip range')
                length += stop - start + 1
        return length
    properties = props(node)
    start = frame_number(node.get('in'), 0)
    stop = node.get('out') or properties.get('out')
    if stop is not None:
        return frame_number(stop) - start + 1
    length = node.get('length') or properties.get('length')
    if length is not None:
        return frame_number(length) - start
    if ident in media_lengths:
        path, speed = media_lengths[ident]
        length = media_length(path, speed)
        if length is not None:
            return length - start
    raise ValueError('Missing native timeline extent')


def ratio_matches(profile, field, expected):
    num, den = (profile.get(field + '_' + suffix, '') for suffix in ('num', 'den'))
    return (all(re.fullmatch('[0-9]{1,10}', value) for value in (num, den))
            and 0 < int(num) == expected * int(den) <= 2**31 - 1)


def sequence_resource(value, service, field):
    """Only the native numeric starting index can follow a local image template."""
    filename, mark, parameter = value.partition('?')
    if not mark:
        return filename, ''
    path = Path(filename)
    if (field != 'resource' or service not in ('qimage', 'pixbuf')
            or path.suffix.lower() not in ('.png', '.jpeg', '.jpg', '.exr', '.tif', '.tiff', '.webp', '.bmp')
            or not re.fullmatch(r'[^%]*%(?:0[1-9][0-9]?)?d[^%]+', path.name)
            or not re.fullmatch(r'begin=[0-9]{1,10}', parameter) or int(parameter[6:]) > 2**31 - 1):
        raise ValueError('Invalid image sequence parameter')
    return filename, mark + parameter


def sequence_files(target, query):
    template = re.fullmatch(r'([^%]*)%(?:0([1-9][0-9]?))?d([^%]+)', target.name)
    if not template or not target.parent.is_dir():
        return []
    prefix, width, suffix = template.groups()
    pattern = re.compile(re.escape(prefix) + r'([0-9]+)' + re.escape(suffix))
    numbered = {}
    for path in target.parent.iterdir():
        frame = pattern.fullmatch(path.name)
        if frame and frame[1] == str(int(frame[1])).zfill(int(width or 0)):
            numbered[int(frame[1])] = path
    start = int(query[len('?begin='):]) if query else None
    if start is not None and start not in numbered:
        raise ValueError('Missing image sequence start')
    return [numbered[i] for i in sorted(numbered) if start is None or i >= start]


def inspect(project, submission, frame_count):
    raw = project.read_bytes()
    if len(raw) > 16_000_000 or b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper():
        raise ValueError('Unsafe or oversized XML')
    root = ET.fromstring(raw)
    if root.tag != 'mlt' or root.find('.//consumer') is not None:
        raise ValueError('Not an editable MLT project or embedded consumer present')
    expected = {'width': '1280', 'height': '640', 'progressive': '1'}
    profiles = root.findall('profile')
    if (len(profiles) != 1 or any(profiles[0].get(key) != value for key, value in expected.items())
            or not ratio_matches(profiles[0], 'frame_rate', 24)
            or not ratio_matches(profiles[0], 'sample_aspect', 1)):
        raise ValueError('Incorrect native MLT profile')
    declared = root.get('root', '.')
    if Path(declared).is_absolute() or re.match(r'^[A-Za-z]:', declared):
        raise ValueError('Project contains an absolute root')
    base = (project.parent / declared).resolve()
    if not base.is_relative_to(submission.resolve()):
        raise ValueError('Project root escapes delivery')
    ids = {n.get('id'): n for n in root if n.get('id')}
    tractors = root.findall('tractor')
    if not tractors:
        raise ValueError('Missing editable timeline')
    main = next((node for node in tractors if node.get('id') == root.get('producer')), tractors[-1])
    if len(ids) != sum(n.get('id') is not None for n in root):
        raise ValueError('Invalid editable main timeline or duplicate IDs')
    def reachable_from(starts):
        reachable = set()
        pending = list(starts)
        while pending:
            node = pending.pop()
            ident = node.get('id')
            if ident in reachable:
                continue
            reachable.add(ident)
            for ref in node.findall('track') + node.findall('entry'):
                if ref.get('producer') not in ids:
                    raise ValueError('Broken timeline reference')
                pending.append(ids[ref.get('producer')])
        return reachable

    reachable = reachable_from([main])
    # Only a top-level track that explicitly hides video can lose a source
    # without changing the visible edit. A shared source stays mandatory.
    visible = reachable_from(ids[t.get('producer')] for t in main.findall('track')
                             if t.get('hide') not in ('video', 'both'))
    missing = set()
    resources, audio_ids, video_ids = [], [], []
    serial_images = False
    media_lengths = {}
    # All file references are checked, including unused bin items. Resolve relative paths only.
    for node in root.iter():
        p = props(node)
        service = p.get('mlt_service', '')
        if node.tag in ('producer', 'chain') and service not in ('color', 'colour', 'avformat', 'avformat-novalidate', 'qimage', 'pixbuf', 'timewarp'):
            raise ValueError('Only local media producers are supported in the single timeline')
        for field in ('resource', 'warp_resource', 'filename', 'luma', 'av.file', 'fontfile'):
            value = p.get(field, '')
            if not value: continue
            if service in ('color', 'colour') and field == 'resource': continue
            if field == 'resource' and service == 'timewarp':
                value = value.split(':', 1)[-1]
            value, query = sequence_resource(value, service, field)
            if re.match(r'^[A-Za-z][A-Za-z0-9+.-]*:', value) or Path(value).is_absolute():
                raise ValueError('Nonportable resource: ' + field)
            target = (base / value).resolve()
            if not target.is_relative_to(submission.resolve()):
                raise ValueError('Resource escapes delivery')
            candidates = sequence_files(target, query) if '%' in target.name else [target]
            if not candidates or any(not p.is_file() or p.is_symlink() for p in candidates):
                ident = node.get('id')
                if (ids.get(ident) is node and ident not in visible and field == 'resource'
                        and node.tag in ('producer', 'chain') and service in ('avformat', 'avformat-novalidate')):
                    missing.add(ident)
                    continue
                raise ValueError('Missing resource')
            if any(p == (submission / 'film.mp4').resolve() for p in candidates):
                raise ValueError('The final film is not editable picture material')
            if any(p.suffix.lower() in ('.mlt', '.xml', '.html', '.htm', '.js', '.py', '.sh') for p in candidates):
                raise ValueError('Nested executable/resource document is not accepted')
            # Rewrite only for the isolated copy, after verifying original portability.
            prop(node, field, str(target) + query if service != 'timewarp' or field != 'resource'
                 else p[field].split(':', 1)[0] + ':' + str(target))
            if field == 'resource' and service in ('avformat', 'avformat-novalidate', 'timewarp'):
                speed = Fraction(p[field].split(':', 1)[0]) if service == 'timewarp' else 1
                if not speed:
                    raise ValueError('Invalid timewarp speed')
                media_lengths[node.get('id')] = (candidates[0], speed)
            if field == 'resource' and node.get('id') in reachable and service in ('avformat', 'avformat-novalidate', 'qimage', 'pixbuf'):
                try:
                    types = stream_types(candidates[0])
                except subprocess.CalledProcessError:
                    if node.get('id') in visible:
                        raise
                    missing.add(node.get('id'))
                    continue
                resources.append({'node': node.get('id'), 'path': candidates[0].relative_to(submission).as_posix(), 'types': sorted(types)})
                if types == {'audio'}: audio_ids.append(node.get('id'))
                if 'video' in types and node.get('id') in visible:
                    video_ids.append(node.get('id'))
                    if service == 'pixbuf' and '%' in target.name:
                        serial_images = True
    # Preserve track indices for native filters. Never synthesize sound or
    # credit the muted track as independently verified audio.
    for ident in missing:
        leaf = ids[ident]
        leaf.clear()
        leaf.tag = 'playlist'
        leaf.set('id', ident)
        ET.SubElement(leaf, 'blank', length=str(frame_count))
    if (frame_number(main.get('in'), 0) != 0
            or frame_number(main.get('out'), frame_count - 1) != frame_count - 1
            or not main.findall('track')
            or max(timeline_length(ids[track.get('producer')], ids, media_lengths=media_lengths)
                   for track in main.findall('track')) != frame_count):
        raise ValueError('Incorrect native MLT timeline length')
    feeds = [f for f in main.findall('filter') if props(f).get('mlt_service') == 'subtitle_feed' and props(f).get('disable', '0') != '1']
    burns = [f for f in main.findall('filter') if props(f).get('mlt_service') == 'subtitle' and props(f).get('disable', '0') != '1']
    native = []
    for burn in burns:
        bp = props(burn)
        if bp.get('resource') or bp.get('text'): continue
        native.extend(props(f).get('text', '') for f in feeds if props(f).get('feed', '0') == bp.get('feed', '0'))
    if not video_ids: raise ValueError('No active picture media')
    root.set('root', str(base))
    facts = {'native_frame_count': frame_count, 'native_srts': native, 'resources': resources, 'audio_ids': audio_ids,
             'video_ids': video_ids, 'missing_audio_clips': sorted(missing & reachable),
             'missing_unused_clips': sorted(missing - reachable), 'structural_pass': True}
    if serial_images:
        facts['serial_image_replay'] = True
    return root, facts
