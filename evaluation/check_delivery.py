"""Run the deterministic delivery checks for one task outside the agent container."""
import argparse
import csv
from decimal import Decimal
import json
import math
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import zipfile


def read_json(path, *, parse_int=int):
    def invalid_constant(value):
        raise ValueError(f'Invalid JSON constant {value}')
    return json.loads(path.read_text(encoding='utf-8-sig'), parse_int=parse_int, parse_constant=invalid_constant)


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def arrays(data, *keys):
    require(isinstance(data, dict), 'Expected an object')
    for key in keys:
        require(isinstance(data.get(key), list), f'Expected a {key} array')


def fields(data, *keys):
    require(isinstance(data, dict), 'Expected an object')
    require(all(key in data for key in keys), f'Missing required field in {keys}')


def interval(start, end):
    require(finite(start) and finite(end) and 0 <= start < end, 'Expected increasing, nonnegative seconds')


def subtitle_time(value):
    hours, minutes, seconds, milliseconds = (int(x) for x in re.split('[:,]', value))
    require(minutes < 60 and seconds < 60, 'Invalid subtitle time')
    return ((hours * 60 + minutes) * 60 + seconds) * 1000 + milliseconds


def check_srt(text, max_lines=None, max_chars=None, *, inclusive_end=False):
    pattern = r'(\d{2,}:\d\d:\d\d,\d{3})[ \t]+-->[ \t]+(\d{2,}:\d\d:\d\d,\d{3})'
    previous_end = None
    for index, block in enumerate(re.split(r'\n\s*\n', text.strip()), 1):
        lines = block.splitlines()
        require(len(lines) >= 3 and lines[0].strip() == str(index), 'Invalid subtitle cue numbering or empty cue')
        stamp = re.fullmatch(pattern, lines[1].strip())
        require(stamp is not None, f'Cue {index} has an invalid timecode')
        start, end = map(subtitle_time, stamp.groups())
        require(start <= end if inclusive_end else start < end, f'Cue {index} has an invalid time range')
        if previous_end is not None and (inclusive_end or max_lines is not None):
            require(start > previous_end if inclusive_end else start >= previous_end, f'Cue {index} overlaps')
        if max_lines is not None:
            require(len(lines[2:]) <= max_lines, f'Cue {index} has too many lines')
        if max_chars is not None:
            require(all(len(re.sub(r'\s', '', line)) <= max_chars for line in lines[2:]), f'Cue {index} has an overlong line')
        previous_end = end
    return index


def probe(path):
    program = shutil.which('ffprobe')
    if program is None:
        return None
    result = subprocess.run(
        [program, '-v', 'error', '-show_format', '-show_streams', '-of', 'json', str(path)],
        capture_output=True, text=True, check=True, timeout=30,
    )
    return json.loads(result.stdout)


def check_media(path, rule):
    data = probe(path)
    if data is None:
        return 'pending', 'FFprobe is unavailable in the evaluator environment'
    if 'container' in rule:
        require(data['format']['format_name'] == rule['container'], f"Expected {rule['container']} container")
    specs = data['streams']
    for kind in ('audio', 'video', 'subtitle'):
        wanted = rule.get(kind)
        if wanted is None:
            continue
        stream = next((s for s in specs if s['codec_type'] == kind), None)
        require(stream is not None, f'Missing {kind} stream')
        for field, expected in wanted.items():
            if field == 'codec_prefix':
                require(stream.get('codec_name', '').startswith(expected), f'Expected {kind} codec beginning with {expected}')
            else:
                require(str(stream.get(field)) == str(expected), f'{kind} {field}: expected {expected}, got {stream.get(field)}')
    if prefix := rule.get('audio_codec_prefix'):
        require(any(stream['codec_type'] == 'audio' and stream.get('codec_name', '').startswith(prefix)
                    for stream in specs), f'Expected audio codec beginning with {prefix}')
    if 'seconds' in rule:
        low, high = rule['seconds']
        duration = float(data['format']['duration'])
        require(low <= duration <= high, f'Duration {duration:.3f}s outside {low} to {high}s')
    return 'ok', 'Container and required streams parsed'


def check_json(relpath, content, contract):
    mode = contract['mode']
    root_type = contract.get('json_roots', {}).get(relpath)
    if root_type:
        require(isinstance(content, {'object': dict, 'array': list}[root_type]), f'Expected JSON {root_type}')
    generic = contract.get('json_keys', {}).get(relpath, [])
    if generic:
        fields(content, *generic)
    if mode == 'dialect' and relpath == 'qc_report.json':
        arrays(content, 'shots')
        for row in content['shots']:
            fields(row, 'segment_id', 'dialect', 'start', 'end', 'has_lower_third', 'fault_type', 'audio_offset_sec', 'swapped_with_segment_id')
            interval(row['start'], row['end'])
            require(isinstance(row['has_lower_third'], bool), 'Expected boolean has_lower_third')
    elif mode == 'dialect' and relpath == 'segments.json':
        arrays(content, 'segments')
        for row in content['segments']:
            fields(row, 'segment_id', 'cue_ids')
            require(isinstance(row['cue_ids'], list), 'Expected a cue_ids array')
    elif mode == 'mv-review' and relpath == 'review.json':
        arrays(content, 'checks', 'uncertain_observations')
        for row in content['checks']:
            fields(row, 'id', 'source_id', 'dimension', 'decision', 'intervals', 'finding', 'audio_evidence',
                   'visual_evidence', 'reason', 'priority', 'suggestion')
            require(row['source_id'] == contract['source_id'] and row['decision'] == 'revise', 'Invalid source ID or decision')
            require(isinstance(row['intervals'], list) and row['intervals'], 'Finding requires evidence intervals')
            for evidence in row['intervals']:
                fields(evidence, 'start_s', 'end_s')
                interval(evidence['start_s'], evidence['end_s'])
    elif mode == 'caption' and relpath == 'captions.json':
        arrays(content, 'items')
        for row in content['items']:
            fields(row, 'target_id', 'start_s', 'end_s', 'caption', 'uncertainty')
            interval(row['start_s'], row['end_s'])
    elif mode == 'aerobics' and relpath == 'review.json':
        arrays(content, 'elements', 'requests')
        require(len(content['elements']) == 8 and len(content['requests']) == 12, 'Expected eight elements and 12 requests')
        fields(content['totals'], 'A', 'B')
    elif mode == 'previs' and relpath == 'sync_report.json':
        arrays(content, 'anchors')
        require(finite(content['audio_offset_s']) and content['audio_offset_s'] >= 0, 'Invalid audio offset')
        for row in content['anchors']:
            fields(row, 'video_t_s', 'audio_t_s', 'cue')
    elif mode == 'roomsound' and relpath == 'events.json':
        arrays(content, 'events')
        require(content['version'] == 1, 'Expected version 1')
        for row in content['events']:
            fields(row, 'id', 'class', 'source', 'start', 'end', 'trajectory')
            interval(row['start'], row['end'])
            require(isinstance(row['trajectory'], list) and row['trajectory'], 'Expected event trajectory keyframes')
    elif mode == 'assembly' and relpath == 'actions.json':
        arrays(content, 'events')
        for row in content['events']:
            fields(row, 'id', 'hand', 'start_s', 'end_s', 'action', 'object', 'evidence', 'note')
            interval(row['start_s'], row['end_s'])


def checked_path(root, name, *, allow_relative_links=False):
    path = root / name
    require(path.resolve().is_relative_to(root), 'Path leaves the delivery directory')
    if path.is_symlink():
        require(allow_relative_links and not path.readlink().is_absolute(), 'Disallowed symbolic link')
    return path


def valid_links(root, allow_relative_links):
    for path in root.rglob('*'):
        if not path.is_symlink():
            continue
        if not allow_relative_links or path.readlink().is_absolute():
            return False
        try:
            if not path.resolve(strict=True).is_relative_to(root):
                return False
        except (OSError, RuntimeError):
            return False
    return True


def check_piano_clips(root):
    feedback = read_json(checked_path(root, 'feedback.json'))
    arrays(feedback, 'issues', 'patterns')
    for issue in feedback['issues']:
        fields(issue, 'clip')
        name = issue['clip']
        require(isinstance(name, str) and '\\' not in name, 'Clip must be a relative WAV path under clips/')
        clip = PurePosixPath(name)
        require(len(clip.parts) >= 2 and clip.parts[0] == 'clips' and '..' not in clip.parts
                and clip.suffix.lower() == '.wav', 'Clip must be a relative WAV path under clips/')
        path = checked_path(root, clip.as_posix())
        require(path.is_file() and path.stat().st_size > 0, f'Missing clip: {name}')
        data = probe(path)
        if data is None:
            continue
        require(data['format']['format_name'] == 'wav' and any(row['codec_type'] == 'audio' for row in data['streams']),
                f'Invalid evidence WAV: {name}')
        require(2.0 <= float(data['format']['duration']) <= 15.0, f'Clip outside 2 to 15 seconds: {name}')
    if feedback['issues'] and not shutil.which('ffprobe'):
        return 'pending', 'Referenced clips resolve; FFprobe is unavailable'
    return 'ok', f"Verified {len(feedback['issues'])} evidence clip paths and formats"


def check_advisory_log(path, relpath, contract, array_key):
    # This exception is opt-in for descriptive logs only. Never rewrite the
    # submission or reuse the parsed log as evidence for scoring.
    warnings = []
    def log_constant(value):
        require(value == 'NaN', f'Invalid JSON constant {value}')
        warnings.append(value)
        return float('nan')

    data = json.loads(path.read_text(encoding='utf-8-sig'), parse_constant=log_constant)
    check_json(relpath, data, contract)
    arrays(data, array_key)
    if warnings:
        # The log's identity fields must still be valid JSON.
        for row in data[array_key]:
            require(isinstance(row, dict), 'Expected log records')
            json.dumps({k: row[k] for k in ('shot', 'id', 'role', 'candidate_ids') if k in row}, allow_nan=False)
        return 'ok', f'Warning: {len(warnings)} NaN value(s) in non-scoring log; original preserved'
    return 'ok', 'Structural check passed'


def check_deliverable(root, relpath, contract):
    path = checked_path(root, relpath, allow_relative_links=contract.get('mode') == 'reaper-rebuild')
    if relpath.endswith('/'):
        require(path.is_dir() and any(item.is_file() for item in path.rglob('*')), 'Missing or empty directory')
        if contract['mode'] == 'piano' and relpath == 'clips/':
            return check_piano_clips(root)
        return 'ok', 'Directory has files'
    allow_empty = relpath in contract.get('allow_empty', ())
    require(path.is_file() and (allow_empty or path.stat().st_size > 0), 'Missing or empty file')
    if relpath in contract.get('media', {}):
        return check_media(path, contract['media'][relpath])
    if path.suffix == '.json':
        if array_key := contract.get('advisory_log_arrays', {}).get(relpath):
            return check_advisory_log(path, relpath, contract, array_key)
        # Contracts with json_roots leave numeric field validation to the scorer.
        parse_int = Decimal if relpath in contract.get('json_roots', {}) else int
        check_json(relpath, read_json(path, parse_int=parse_int), contract)
    elif relpath in contract.get('csv_headers', {}):
        with path.open(encoding='utf-8-sig', newline='') as stream:
            rows = csv.reader(stream, strict=True)
            require(next(rows, None) == contract['csv_headers'][relpath], 'Incorrect CSV header or column order')
            for _ in rows:
                pass
    elif path.suffix == '.srt':
        dialect = contract['mode'] == 'dialect'
        check_srt(path.read_text(encoding='utf-8-sig'), max_lines=2 if dialect else None,
                  max_chars=22 if dialect else None,
                  inclusive_end=contract.get('allow_equal_srt_endpoints', False))
    elif path.suffix == '.xlsx':
        with zipfile.ZipFile(path) as workbook:
            require('xl/workbook.xml' in workbook.namelist() and workbook.testzip() is None, 'Invalid workbook container')
    elif path.suffix == '.blend':
        return 'pending', 'File is present; opening the scene and rendering require Blender'
    elif path.suffix == '.ass':
        text = path.read_text(encoding='utf-8-sig')
        require('[Events]' in text and 'Dialogue:' in text, 'Invalid or empty ASS subtitle file')
    elif path.suffix in {'.html', '.md', '.css', '.js', '.py'}:
        text = path.read_text(encoding='utf-8-sig')
        require(allow_empty or text.strip(), 'Empty text file')
        if relpath == 'js/data.js' and contract['mode'] == 'research':
            match = re.fullmatch(r'\s*window\.DATA\s*=\s*(.*?)\s*;?\s*', text, re.DOTALL)
            require(match is not None, 'Expected a window.DATA assignment')
            require(isinstance(json.loads(match[1]), dict), 'Expected a JSON object in the window.DATA assignment')
    return 'ok', 'Structural check passed'


def evaluate(root, task_id, contract):
    root = root.resolve(strict=True)
    require(root.is_dir(), 'Delivery must be a directory')
    checks = []
    if not valid_links(root, contract.get('mode') == 'reaper-rebuild'):
        checks.append({'id': 'delivery_links', 'status': 'fail', 'detail': 'Delivery contains disallowed symlinks'})
    else:
        for relpath in contract['required']:
            try:
                status, detail = check_deliverable(root, relpath, contract)
            except (OSError, ValueError, KeyError, TypeError, csv.Error, subprocess.SubprocessError, zipfile.BadZipFile) as exc:
                status, detail = 'fail', str(exc)
            checks.append({'id': relpath, 'status': status, 'detail': detail})
        for alternatives in contract.get('one_of', ()):
            accepted = None
            for relpath in alternatives:
                try:
                    path = checked_path(root, relpath)
                    if path.is_file() and path.stat().st_size > 0:
                        accepted = relpath
                        break
                except (OSError, ValueError, RuntimeError):
                    continue
            checks.append({'id': 'one_of:' + '|'.join(alternatives),
                           'status': 'ok' if accepted else 'fail',
                           'detail': accepted or 'At least one nonempty file is required'})
    failed = any(item['status'] == 'fail' for item in checks)
    return {'task_id': task_id, 'rubric_status': 'delivery_only', 'score': None,
            'passed': False if failed else None, 'checks': checks,
            'pending': ['full reference replay and objective metrics', 'frozen per-task acceptance criteria']}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--contract', type=Path, required=True)
    ap.add_argument('--output-dir', type=Path, required=True)
    ap.add_argument('--result', type=Path, required=True)
    args = ap.parse_args()
    rubric = read_json(args.contract)
    result = evaluate(args.output_dir, rubric['task_id'], rubric['delivery'])
    with args.result.open('x', encoding='utf-8') as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write('\n')
    return 1 if result['passed'] is False else 0


if __name__ == '__main__':
    raise SystemExit(main())
