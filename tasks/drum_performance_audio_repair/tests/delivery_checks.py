"""Validate drum deliveries, measure edits and derive audio evidence windows."""
from copy import deepcopy
from fractions import Fraction
import hashlib
import json
import math
from math import ceil
from pathlib import Path, PurePosixPath
import posixpath
import re
import subprocess
from tempfile import TemporaryDirectory


HERE = Path(__file__).resolve().parent
PUBLIC_MATERIALS = HERE.parent / 'environment/materials'
CHANGES_SCHEMA = PUBLIC_MATERIALS / 'changes.schema.json'
SAMPLE_RATE = 48_000
FRAME_BYTES = 6
SAMPLE_FRAMES = 87 * SAMPLE_RATE
LOCAL_EXTENSION_S = Fraction(1, 2)
SOURCE_DURATION_TOLERANCE_S = Fraction(1, 1000)
CONTEXT_FRAMES = 3 * SAMPLE_RATE // 2
REGIONS = tuple(f'E{i}' for i in range(1, 6))
MIN_SILENCE_S = 0.25
ZERO_RUN = re.compile(rb'\0{%d,}' % (int(MIN_SILENCE_S * SAMPLE_RATE) * FRAME_BYTES))


class CandidateError(ValueError):
    """An observed defect in the submitted delivery."""


class InfrastructureError(RuntimeError):
    """A missing tool, timeout, or evaluator-side execution failure; never a zero."""


class ReviewError(ValueError):
    """Invalid/mismatched independent review; not a candidate defect."""


def run_tool(command, timeout=120, attempts=3):
    """Retry only infrastructure failures; decoded bad media is a candidate error."""
    if type(attempts) is not int or not 1 <= attempts <= 3:
        raise ValueError('Infrastructure attempts must be an integer in [1, 3]')
    for attempt in range(1, attempts + 1):
        try:
            result = subprocess.run([str(v) for v in command], capture_output=True,
                                    text=True, encoding='utf-8', errors='replace', timeout=timeout)
        except (FileNotFoundError, PermissionError) as exc:
            raise InfrastructureError(str(exc)) from exc
        except (subprocess.TimeoutExpired, OSError) as exc:
            if attempt == attempts:
                raise InfrastructureError(f'Tool infrastructure failure after {attempt} attempts: {exc}') from exc
            continue
        if result.returncode:
            message = (result.stderr or result.stdout or 'No diagnostic output')[-3000:]
            unavailable = ('No such filter', 'error while loading shared libraries',
                           'Unknown decoder', 'Decoder not found', 'Cannot load lib',
                           'not compiled', 'No device available', 'Cannot allocate memory',
                           'No space left', 'Resource temporarily unavailable',
                           'Failed to allocate', 'Failed allocating', 'Unable to allocate',
                           'Out of memory', 'Memory allocation failed', 'std::bad_alloc')
            # Signals and host resource exhaustion do not establish bad media.
            if result.returncode < 0 or any(token.lower() in message.lower() for token in unavailable):
                if attempt == attempts:
                    raise InfrastructureError(f'Tool infrastructure failure after {attempt} attempts (exit {result.returncode}): {message}')
                continue
            raise CandidateError(f'Media cannot be decoded/probed (exit {result.returncode}): {message}')
        result.infrastructure_attempts = attempt
        return result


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
    result = json.loads(Path(path).read_text(encoding='utf-8-sig'), parse_constant=constant, object_pairs_hook=pairs)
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
    if 'enum' in schema and value not in schema['enum']: raise ValueError(label + ': not an allowed value')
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


def bounds(row):
    return row['start_s'], row['end_s']


def sample_bounds(seconds):
    return tuple(ceil(Fraction(str(time)) * SAMPLE_RATE) for time in seconds)


def interval_union(ranges):
    merged = []
    for start, end in sorted(ranges):
        if merged and start <= merged[-1][1]:
            merged[-1] = merged[-1][0], max(merged[-1][1], end)
        else:
            merged.append((start, end))
    return merged


def trusted_media(materials, name, submission):
    spec = next(item for item in strict_json(HERE.parent / 'materials.json')['files']
                if item['path'] == name)
    path = (Path(materials) / name).resolve() if materials is not None else None
    if path is None or path.is_relative_to(submission) or not path.is_file():
        raise InfrastructureError('Supply the organizer materials with --materials: ' + name)
    with path.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    if path.stat().st_size != spec['bytes'] or digest != spec['sha256']:
        raise InfrastructureError('Organizer material does not match its manifest: ' + name)
    return path


def source_duration(path, ffprobe, timeout, attempts):
    result = run_tool([ffprobe, '-v', 'error', '-select_streams', 'a:0',
                       '-show_streams', '-show_format', '-of', 'json', path],
                      timeout=timeout, attempts=attempts)
    metadata = json.loads(result.stdout)
    streams = metadata.get('streams', [])
    if not streams:
        raise CandidateError('Declared source contains no audio stream: ' + path.name)
    stream = streams[0]
    if 'duration_ts' in stream and 'time_base' in stream:
        return int(stream['duration_ts']) * Fraction(stream['time_base'])
    for value in (stream.get('duration'), metadata.get('format', {}).get('duration')):
        if value not in (None, 'N/A'):
            return Fraction(value)
    raise CandidateError('Could not determine declared source duration: ' + path.name)


def allowed_repair_windows():
    limits = {}
    for region, (left, right) in strict_json(PUBLIC_MATERIALS / 'repair-windows.json').items():
        start, end = Fraction(str(left)), Fraction(str(right))
        limits[region] = max(0, start - LOCAL_EXTENSION_S), min(87, end + LOCAL_EXTENSION_S)
    return limits


def inside_repair_window(entry, limits):
    start, end = (Fraction(str(time)) for time in bounds(entry))
    return limits[0] <= start < end <= limits[1]


def read_changes(root, schema, ffprobe, timeout, attempts):
    """Validate scoring inputs, independently of the separately reported prose checks."""
    data = strict_json(root / 'changes.json')
    limits = allowed_repair_windows()
    # Preserve the original data and strict schema for technical acceptance. Both
    # the score and the blind listening packet use these same safety checks.
    inputs = deepcopy(schema)
    for node in (inputs, *inputs['$defs'].values()):
        if 'additionalProperties' in node:
            node['additionalProperties'] = True
    for node, fields in (
        (inputs, ('uncertainties',)),
        (inputs['$defs']['repair'], ('diagnosis', 'foley_method', 'uncertainties')),
    ):
        for field in fields:
            node['required'].remove(field)
            node['properties'][field] = {}
    schema_check(data, inputs, inputs)
    declared = data['actual_modified_intervals']
    for entry in declared:
        interval(entry, 87)
    actual_bounds = [bounds(entry) for entry in declared]
    if actual_bounds != sorted(actual_bounds) or any(
            next_start < end for (_, end), (next_start, _) in zip(actual_bounds, actual_bounds[1:])):
        raise CandidateError('Top-level modified intervals must be sorted and non-overlapping')

    repair_ids = set()
    edits = []
    durations = {'materials/test_corrupted.wav': Fraction(87),
                 'materials/test_corrupted.mp4': Fraction(87)}
    for repair in data['repairs']:
        if repair['id'] in repair_ids:
            raise CandidateError('Duplicate repair ID')
        repair_ids.add(repair['id'])
        for entry in repair['modified_intervals']:
            interval(entry, 87)
            if not inside_repair_window(entry, limits[repair['id']]):
                raise CandidateError(f"Declared edit exceeds the allowed window for {repair['id']}")
            edits.append(bounds(entry))
        for source in repair['sources']:
            name = source['path']
            if ':' in name or any(part in ('', '.', '..') for part in name.split('/')):
                raise CandidateError('Unsafe source path')
            if name not in durations:
                if not name.startswith('output/assets/'):
                    raise CandidateError('Source is not supplied audio or a collected asset: ' + name)
                target = inside(root, name.removeprefix('output/'))
                if not target.is_file():
                    raise CandidateError('Missing source asset: ' + name)
                durations[name] = source_duration(target, ffprobe, timeout, attempts)
            interval(source, float('inf'))
            if Fraction(str(source['end_s'])) > durations[name] + SOURCE_DURATION_TOLERANCE_S:
                raise CandidateError('Source interval exceeds source audio duration: ' + name)

    if interval_union(actual_bounds) != interval_union(edits):
        raise CandidateError('Per-repair modification union differs from the top-level list')
    return data


def read_s24(path, output, ffmpeg, timeout, attempts):
    run_tool([ffmpeg, '-nostdin', '-v', 'error', '-xerror', '-y', '-i', path,
              '-map', '0:a:0', '-c:a', 'pcm_s24le', '-f', 's24le', output],
             timeout=timeout, attempts=attempts)
    return output.read_bytes()


def first_difference(source, repaired, frames):
    for frame in frames:
        offset = frame * FRAME_BYTES
        if source[offset:offset + FRAME_BYTES] != repaired[offset:offset + FRAME_BYTES]:
            return frame
    return None


def same_samples(source, repaired, start, end):
    begin, finish = start * FRAME_BYTES, end * FRAME_BYTES
    return source[begin:finish] == repaired[begin:finish]


def compare_outside(source, repaired, allowed, message):
    cursor = 0
    for start, end in [*allowed, (SAMPLE_FRAMES, SAMPLE_FRAMES)]:
        if not same_samples(source, repaired, cursor, start):
            raise CandidateError(message)
        cursor = end


def measure_edits(root, materials, data, ffmpeg, timeout, attempts, *, audio_name='repaired.wav'):
    original = trusted_media(materials, 'test_corrupted.wav', root)
    if not ffmpeg:
        raise InfrastructureError('FFmpeg is required to compare lossless samples')
    with TemporaryDirectory(prefix='omniale-drum-') as directory:
        raw = Path(directory) / 'audio.pcm'
        try:
            source = read_s24(original, raw, ffmpeg, timeout, attempts)
        except CandidateError as exc:
            raise InfrastructureError('Unable to decode verified organizer WAV') from exc
        repaired = read_s24(root / audio_name, raw, ffmpeg, timeout, attempts)
    expected_bytes = SAMPLE_FRAMES * FRAME_BYTES
    if len(source) != expected_bytes:
        raise InfrastructureError('Verified organizer WAV has an unexpected sample count')
    if len(repaired) != expected_bytes:
        raise CandidateError('Expected exactly 4,176,000 stereo sample frames')

    windows = {region: sample_bounds(window) for region, window in allowed_repair_windows().items()}
    allowed = interval_union(windows.values())
    declared = [sample_bounds(bounds(entry)) for entry in data['actual_modified_intervals']]
    if any(not any(begin <= start < end <= finish for begin, finish in allowed)
           for start, end in declared):
        raise CandidateError('Declared edit extends outside a permitted local repair window')
    compare_outside(source, repaired, allowed, 'Audio samples changed in the protected recording')
    compare_outside(source, repaired, declared, 'Audio samples changed outside the declared edits')

    edges = {}
    for spot_id, (start, end) in windows.items():
        first = first_difference(source, repaired, range(start, end))
        last = first_difference(source, repaired, range(end - 1, first - 1, -1)) if first is not None else None
        edges[spot_id] = (first, last + 1) if last is not None else None
    return edges, repaired


def review_window(support, edit):
    start, end = sample_bounds(support)
    if edit is not None:
        start = min(start, edit[0])
        end = max(end, edit[1])
    return max(0, start - CONTEXT_FRAMES), min(SAMPLE_FRAMES, end + CONTEXT_FRAMES)


def silent_intervals(pcm, start, end):
    """Find interior runs of at least 250 ms of exact zero stereo frames."""
    data = pcm[start * FRAME_BYTES:end * FRAME_BYTES]
    intervals = []
    for match in ZERO_RUN.finditer(data):
        left = (match.start() + FRAME_BYTES - 1) // FRAME_BYTES
        right = match.end() // FRAME_BYTES
        if 0 < left < right < end - start and (right - left) / SAMPLE_RATE >= MIN_SILENCE_S:
            intervals.append(((start + left) / SAMPLE_RATE, (start + right) / SAMPLE_RATE))
    return intervals


def windows(spec, edit, frames):
    start, end = sample_bounds(spec['support_sec'])
    left, right = edit or (start, end)
    return {
        'entry': (max(0, left - CONTEXT_FRAMES), min(frames, left + CONTEXT_FRAMES)),
        'exit': (max(0, right - CONTEXT_FRAMES), min(frames, right + CONTEXT_FRAMES)),
        'inside': (left, right),
        'before': (max(0, left - CONTEXT_FRAMES), left),
        'after': (right, min(frames, right + CONTEXT_FRAMES)),
    }


def audio_signal(path, ffmpeg, timeout=120, attempts=3):
    """Decode the complete audio; require finite, nonzero samples, not a loudness cutoff."""
    if not ffmpeg:
        raise InfrastructureError('FFmpeg is unavailable; audio signal was not checked')
    result = run_tool([ffmpeg, '-hide_banner', '-nostats', '-v', 'info', '-xerror', '-i', str(path),
        '-map', '0:a:0', '-vn', '-af', 'aformat=sample_fmts=dbl,astats=metadata=0:reset=0', '-f', 'null', '-'],
        timeout=timeout, attempts=attempts)
    output = result.stderr
    peaks = re.findall(r'Peak level dB:\s*([^\s]+)', output, re.I)
    sample_counts = re.findall(r'Number of samples:\s*([0-9.]+)', output, re.I)
    nan_counts = re.findall(r'Number of NaNs:\s*([0-9.]+)', output, re.I)
    inf_counts = re.findall(r'Number of Infs:\s*([0-9.]+)', output, re.I)
    if not peaks or not sample_counts or not nan_counts or not inf_counts:
        raise InfrastructureError('FFmpeg astats did not return a complete signal summary')
    try:
        peak_values = [float(v) for v in peaks]
        count = max(float(v) for v in sample_counts)
        nonfinite = sum(float(v) for v in [*nan_counts, *inf_counts])
    except ValueError as exc:
        raise InfrastructureError('Unrecognized FFmpeg astats response') from exc
    if nonfinite or any(math.isnan(v) or v == math.inf for v in peak_values):
        raise CandidateError('Decoded audio contains nonfinite samples')
    if not math.isfinite(count):
        raise InfrastructureError('Unrecognized FFmpeg sample count')
    if count <= 0 or all(v == -math.inf for v in peak_values):
        raise CandidateError('Decoded audio is empty or all samples are exactly zero')
    finite_peaks = [v for v in peak_values if math.isfinite(v)]
    return {'decoded_signal_present': True, 'finite_samples': True,
            'nonzero_samples_present': True, 'sample_count': int(count),
            'peak_dbfs': max(finite_peaks), 'loudness_threshold_applied': False,
            'infrastructure_attempts': result.infrastructure_attempts}


def check(root, contract, ffprobe=None, schema=None, ffmpeg=None, timeout=120, attempts=3, materials=None):
    root = Path(root).resolve()
    results = []

    def run(name, action, critical=True):
        try:
            detail = action()
            results.append({'check': name, 'status': 'ok', 'critical': critical, 'detail': detail})
        except InfrastructureError as exc:
            results.append({'check': name, 'status': 'infrastructure_error', 'critical': critical, 'detail': str(exc)[:3000]})
        except OSError as exc:
            # Missing declared files are checked separately; unexpected OS failures are infrastructure.
            results.append({'check': name, 'status': 'infrastructure_error', 'critical': critical, 'detail': str(exc)[:3000]})
        except (ValueError, KeyError, TypeError, IndexError) as exc:
            results.append({'check': name, 'status': 'fail', 'critical': critical, 'detail': str(exc)[:3000]})

    def boundary():
        if not root.is_dir():
            raise CandidateError('Missing output directory')
        for p in root.rglob('*'):
            if p.is_symlink() or (hasattr(p, 'is_junction') and p.is_junction()) or not p.resolve().is_relative_to(root):
                raise CandidateError('Links/outside paths are not accepted')
    run('output_boundary', boundary, critical=True)
    if results[-1]['status'] != 'ok':
        return report(results)

    present = {}
    for name in contract['required']:
        def required(name=name):
            path = inside(root, name)
            if name.endswith('/'):
                if not path.is_dir() or not any(p.is_file() and p.stat().st_size for p in path.rglob('*')):
                    raise CandidateError('Missing/empty directory: ' + name)
            elif not path.is_file() or not path.stat().st_size:
                raise CandidateError('Missing/empty file: ' + name)
        run('required:' + name, required, critical=False)
        present[name] = results[-1]['status'] == 'ok'

    media_ok = {}
    for name, spec in contract.get('media', {}).items():
        if not present.get(name, False):
            media_ok[name] = False
            continue
        if ffprobe:
            run('media:' + name, lambda name=name, spec=spec: media(inside(root, name), spec, ffprobe, timeout, attempts), critical=False)
            media_ok[name] = results[-1]['status'] == 'ok'
        else:
            results.append({'check': 'media:' + name, 'status': 'infrastructure_error', 'critical': False,
                            'detail': 'FFprobe unavailable; media specifications were not checked'})
            media_ok[name] = False

    if contract['mode'] != 'drum':
        raise InfrastructureError('Unsupported delivery contract mode')
    if schema is None:
        schema = strict_json(CHANGES_SCHEMA)

    if present.get('repair.rpp'):
        run('reaper_project_paths', lambda: rpp(root, 'repair.rpp'), critical=False)
    change_log = None

    if present.get('changes.json'):
        def changes():
            nonlocal change_log
            change_log = read_changes(root, schema, ffprobe, timeout, attempts)

        run('change_log_measurement_inputs', changes, critical=False)
        if change_log is not None:
            run('change_log_schema_and_intervals',
                lambda: schema_check(change_log, schema, schema), critical=False)
        else:
            results.append({
                'check': 'change_log_schema_and_intervals',
                'status': results[-1]['status'],
                'critical': False,
                'detail': results[-1]['detail'],
            })

    def preservation(audio_name):
        boundaries, repaired = measure_edits(root, materials, change_log, ffmpeg, timeout, attempts, audio_name=audio_name)
        truth = strict_json(HERE / 'ground_truth/event_checklist_50.json')['regions']
        silence = {}
        for region, edit in boundaries.items():
            inside_win = windows(truth[region], edit, SAMPLE_FRAMES)['inside']
            silence[region] = silent_intervals(repaired, *inside_win)
        return {'edited_sample_frames': boundaries, 'interior_silence_s': silence}

    if change_log is not None:
        if media_ok.get('repaired.wav'):
            run('normal_region_preservation', lambda: preservation('repaired.wav'), critical=False)
        if media_ok.get('repaired.mp4'):
            run('mp4_normal_region_preservation', lambda: preservation('repaired.mp4'), critical=False)
    if present.get('repaired.wav'):
        run('finite_nonzero_repaired_wav', lambda: audio_signal(inside(root, 'repaired.wav'), ffmpeg, timeout, attempts), critical=False)
    if present.get('repaired.mp4'):
        run('audible_soundtrack', lambda: audio_signal(inside(root, 'repaired.mp4'), ffmpeg, timeout, attempts), critical=False)
    return report(results)


def report(results):
    critical_rows = [row for row in results if row.get('critical', True)]
    failed = any(row['status'] == 'fail' for row in critical_rows)
    infrastructure = any(row['status'] == 'infrastructure_error' for row in critical_rows)
    return {'checker_version': 'layer0', 'score': None, 'passed': None,
            'status': 'hard_gate_failed' if failed else ('infrastructure_error' if infrastructure else 'automated_checks_complete'),
            'checks': results}
