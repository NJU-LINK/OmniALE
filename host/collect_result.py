"""Collect one finished evaluator directory into a separate, self-contained report."""
import argparse
import json
import math
from pathlib import Path
import re


PRIMARY = re.compile(r'(?:eval_result|evaluation|score|result)(?:[-_]v?\d[\w.-]*|[-_]hungarian[-_][\w.-]+)?\.json', re.I)
SCORE_FIELDS = ('score', 'final_score', 'total_score', 'score_100', 'total_score_100')
UNAVAILABLE = {'held', 'unscorable', 'not_run', 'in_flight', 'unresolved', 'timeout', 'scoring_incomplete',
               'provisional_diagnostic_only', 'objective_subtotal', 'environment_or_evaluator_failure'}


def unique_object(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError(f'Duplicate JSON key: {key}')
        result[key] = value
    return result


def read_reports(source):
    # Only a dedicated single-run evaluator directory is valid, never a candidate tree.
    reports = {}
    for path in sorted(source.rglob('*')):
        if path.is_symlink() or not path.resolve().is_relative_to(source):
            raise ValueError('Links are not supported in evaluator reports')
        if path.suffix.lower() != '.json' or not path.is_file():
            continue
        name = path.relative_to(source).as_posix()
        try:
            reports[name] = json.loads(path.read_bytes().decode('utf-8-sig'), object_pairs_hook=unique_object)
        except ValueError as exc:
            raise ValueError(f'Invalid report {name}: {exc}') from exc
    return reports


def select_primary(reports, primary):
    if primary is not None:
        name = Path(primary).as_posix()
        if name not in reports:
            raise ValueError('--primary must identify a JSON file relative to the evaluator directory')
        return name
    names = [k for k in reports if PRIMARY.fullmatch(k)]
    if len(names) != 1:
        raise ValueError(f'Expected one main report, found {names}. Specify --primary explicitly.')
    return names[0]


def summarize(report, field=None):
    if not isinstance(report, dict):
        raise ValueError('The primary report must be an object')
    status = report.get('status')
    if status is not None and not isinstance(status, str):
        raise ValueError('Invalid status')
    keys = [key for key in SCORE_FIELDS if key in report]
    if field is not None:
        if field not in report:
            raise ValueError('Missing --score-field in primary report')
        keys = [field]
    if not keys and not status:
        raise ValueError('No status or recognized score; specify --score-field')
    if any(report[k] != report[keys[0]] for k in keys):
        raise ValueError('Conflicting score fields; specify --score-field')
    field = keys[0] if keys else None
    value = report.get(field)
    if value is not None and (type(value) not in (int, float) or not 0 <= value <= 100 or not math.isfinite(value)):
        raise ValueError('Expected points in [0, 100] or null')
    state = (status or '').lower()
    if (state in UNAVAILABLE or state.startswith(('pending', 'offline_mock', 'provisional', 'infra_'))
            or state.endswith(('_error', '_timeout')) or state == 'error'
            or report.get('evaluation_errors') or report.get('score_complete') is False or report.get('pending')
            or report.get('validation_only') or report.get('formal_eligible') is False
            or report.get('score_kind') in ('diagnostic', 'objective_subtotal')):
        value = None
    return {'task_id': report.get('task_id'), 'status': status, 'score': value, 'score_field': field}


def collect(source, destination, *, primary=None, score_field=None):
    source = Path(source).resolve(strict=True)
    destination = Path(destination).resolve()
    if not source.is_dir() or destination.is_relative_to(source) or source.is_relative_to(destination):
        raise ValueError('Use separate evaluator and archive directories')
    reports = read_reports(source)
    name = select_primary(reports, primary)
    summary = summarize(reports[name], score_field)
    bundle = {'schema': 'omniale.result.v1', **summary, 'primary': name, 'reports': reports}
    data = json.dumps(bundle, ensure_ascii=False, allow_nan=False, indent=2) + '\n'
    # A fresh destination prevents mixing retries or overwriting an existing result.
    destination.mkdir(parents=True, exist_ok=False)
    target = destination / 'result.json'
    with target.open('x', encoding='utf-8', newline='\n') as out:
        out.write(data)
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='one completed run, evaluator JSON files only')
    parser.add_argument('--out', required=True, type=Path, help='new archive directory outside the source')
    parser.add_argument('--primary', help='relative path to the authoritative report')
    parser.add_argument('--score-field', help='top-level points field in the primary report (no scaling)')
    args = parser.parse_args()
    try:
        print(collect(args.source, args.out, primary=args.primary, score_field=args.score_field))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
