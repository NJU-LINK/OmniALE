"""Grade code-scored assembly answers and independently reviewed manuals."""
from fractions import Fraction
import json
from pathlib import Path
import re
import shutil
import sys
from gate_errors import InfrastructureError, ReviewError, run_tool
from review_io import HERE, arguments, load, hashes, independent_review, binary, evidence, finish, preflight, dump
from answer_parser import extract_sections
from identity_input import input_for
from score_time import evaluate_interval
from structured_scoring import TIME_POINTS_PER_QUESTION, match_facts, read_questions, score_facts, score_time


COMMON = Path(__file__).resolve().parent / "../../../evaluation/common"
helium = None
if (COMMON / "helium_review.py").is_file():
    sys.path.insert(0, str(COMMON.resolve()))
    import helium_review as helium


def time_intervals(row):
    # Never take a timestamp from a conclusion, phase or observation cell.
    intervals = [r for r in row['intervals'] if r.get('columnHeader') == '源录像时间']
    if intervals:
        return intervals
    headers = row.get('_headers', [])
    cell = next((c['rawText'] for c in row['cells']
                 if c['columnIndex'] <= len(headers) and headers[c['columnIndex'] - 1] == '源录像时间'), '')
    pattern = r'(?<![\d.:])(\d+(?:\.\d+)?)\s*(?:秒|s)?\s*[–—−\-~～至到]\s*(\d+(?:\.\d+)?)\s*(?:秒|s)?(?![\d.:])'
    return [{'start': float(m.group(1)), 'end': float(m.group(2)), 'point': False,
             'token': m.group(0), 'columnHeader': '源录像时间'} for m in re.finditer(pattern, cell)]


def parsed_answers(path):
    _, sections = extract_sections(path.read_text(encoding='utf-8-sig'))
    for section in sections.values():
        headers = []
        for row in section['rowEvidence']:
            if row['rowType'] == 'header':
                headers = [c['rawText'].strip() for c in row['cells']]
            if row['rowType'] == 'data':
                row['_headers'] = headers
    return sections


def judgments(rows, expected, kind, sections):
    if rows is None:
        return None
    if len(rows) != len(expected) or {r['id'] for r in rows} != {r['id'] for r in expected}:
        raise ValueError('Review exact frozen ' + kind + ' IDs once each')
    specs = {r['id']: r for r in expected}
    values = {}
    for row in rows:
        if row.get('value') is None:
            return None
        value = binary(row['value'])
        evidence(row)
        spec = specs[row['id']]
        if kind == 'facts' and value:
            quote = row.get('answerQuote', '')
            if not quote or quote not in sections[spec['question']]['answer']:
                raise ValueError('Positive fact requires an exact answer quote')
        if kind == 'manual':
            if not row.get('manualPages') or not row.get('manualEvidence', '').strip():
                raise ValueError('Each manual judgment needs actually inspected pages and evidence')
            if any(type(p) is not int or p < 1 for p in row['manualPages']):
                raise ValueError('Manual pages must be positive integers')
        values[row['id']] = value
    return values


def manual_score(rows, manual_atoms):
    values = judgments(rows, manual_atoms, 'manual', None)
    if values is None:
        return None
    return sum(values[atom['id']] * Fraction(str(atom['weight'])) for atom in manual_atoms)


def time_score(mappings, truth, sections, duration):
    if mappings is None:
        return None, []
    expected = {e['id'] for q in truth['questions'] for e in q['events']}
    if len(mappings) != len(expected) or {r['id'] for r in mappings} != expected:
        raise ValueError('Map every frozen event exactly once')
    mapped = {r['id']: r for r in mappings}
    total = Fraction(0)
    details = []
    for question in truth['questions']:
        qid = question['question']
        source_rows = {r['rowId']: r for r in sections[qid]['rowEvidence'] if r['rowType'] == 'data'}
        blinded = input_for(question, list(source_rows.values()), '')
        blind_rows = {r['rowId']: r for r in blinded['submittedRows']}
        hits = 0
        for event in question['events']:
            match = mapped[event['id']]
            row_ids = match.get('rowIds')
            if row_ids is None:
                return None, details
            if not isinstance(row_ids, list) or len(row_ids) != len(set(row_ids)) or not set(row_ids) <= set(source_rows):
                raise ValueError('Identity mapping may use only unchanged rows from this question')
            if not match.get('reason', '').strip():
                raise ValueError('Time-blind identity reasoning required')
            quote = match.get('quote', '')
            # Historical reviews quoted the old mask labels verbatim.
            if quote:
                quote = quote.replace('[时间隐藏]', '[TIME_MASKED]').replace('[数值隐藏]', '[VALUE_MASKED]')
            if row_ids and (not quote or not any(quote in blind_rows[r]['conclusion'] or
                quote in blind_rows[r]['observation'] for r in row_ids)):
                raise ValueError('Identity quote must match time-blind text')
            checks = []
            for row_id in row_ids:
                for interval in time_intervals(source_rows[row_id]):
                    for reference in [event['reference']] + event.get('alternativeReferences', []):
                        result = evaluate_interval(interval['start'], interval['end'], reference)
                        valid = 0 <= interval['start'] < interval['end'] <= duration and not interval['point']
                        checks.append({'rowId': row_id, 'interval': interval, 'reference': reference,
                                       **result, 'sourceValid': valid, 'pass': valid and result['tiouPass']})
            value = int(any(r['pass'] for r in checks))
            hits += value
            details.append({'id': event['id'], 'value': value, 'identityMapping': match, 'intervalChecks': checks})
        total += TIME_POINTS_PER_QUESTION * Fraction(hits, len(question['events']))
    return total, details


def extra(parser):
    if helium:
        helium.add_evaluator_arguments(parser)
    parser.add_argument('--legacy-review', action='store_true',
                        help='Score a historical answers.md delivery using legacy Helium observations')
    parser.add_argument('--prepare-identity', type=__import__('pathlib').Path,
                        help='Write time-blind payloads only; never invoke a judge')


def evaluate_legacy_submission(args, manifest, checks):
    sections = parsed_answers(args.submission / 'answers.md')
    atoms = load(HERE / 'ground_truth/fact-and-manual-atoms.json')
    truth = load(HERE / 'ground_truth/time-events.json')
    if args.prepare_identity:
        target = args.prepare_identity.resolve()
        if target.is_relative_to(args.submission):
            raise ValueError('Prepared payloads must stay outside candidate files')
        for question in truth['questions']:
            rows = [r for r in sections[question['question']]['rowEvidence'] if r['rowType'] == 'data']
            payload = input_for(question, rows, '')
            dump(target / (question['question'] + '.json'), payload)
        dump(target / 'submission-manifest.json', manifest)
        return
    payload = independent_review(args, manifest)
    fact_values = judgments(payload.get('facts'), atoms['answer_atoms'], 'facts', sections)
    facts, fact_details = (None, []) if fact_values is None else score_facts(atoms['answer_atoms'], fact_values)
    manual = manual_score(payload.get('manual'), atoms['manual_atoms'])
    time, details = time_score(payload.get('mappings'), truth, sections, atoms['source']['duration'])
    components = {'answer_facts': None if facts is None else float(facts),
                  'event_time': None if time is None else float(time),
                  'manual': None if manual is None else float(manual)}
    fractions = {k: None if value is None else str(value)
                 for k, value in [('answer_facts', facts), ('event_time', time), ('manual', manual)]}
    exact = None if None in (facts, time, manual) else str(facts + time + manual)
    finish(args, manifest, components, {'exact_fractions': fractions, 'exact_total': exact,
                                      'answer_questions': fact_details, 'time_events': details}, checks)


def prepare_manual_review(args, atoms):
    renderer = shutil.which('pdftoppm')
    if renderer is None:
        raise InfrastructureError('pdftoppm from Poppler is required to render the manual PDF')

    root, key = helium.start_evaluator_review(args)
    packet = root / 'packet'
    packet.mkdir()
    run_tool([renderer, '-r', '120', '-jpeg', '-jpegopt', 'quality=92',
              args.submission / 'manual.pdf', packet / 'page'],
             args.tool_timeout, args.infrastructure_attempts)
    pages = sorted(packet.glob('page-*.jpg'), key=lambda path: int(path.stem.split('-')[-1]))
    if not pages or any(int(path.stem.split('-')[-1]) != index or path.stat().st_size == 0
                        for index, path in enumerate(pages, 1)):
        raise ReviewError('The manual PDF did not yield a complete sequence of review pages')
    manual = load(HERE / 'judge_prompts/MANUAL.json')
    # Translate only the judge's display text. Keep IDs, weights and evidence links from ground truth.
    atoms = [dict(atom, **manual['criteria'][atom['id']], zeroCondition=manual['zeroCondition'])
             for atom in atoms]
    prompt = '\n'.join(manual['instructions'])
    prompt += '\nFixed criteria follow.\n' + json.dumps(atoms, ensure_ascii=False)
    prompt += (
        '\nReturn a JSON object with a manual array. Each entry must contain id, value (0, 1 or null), '
        'manualPages, manualEvidence and reason. Use the page numbers on the attached pages.\n'
    )
    (packet / 'prompt.txt').write_text(prompt, encoding='utf-8')
    dump(packet / 'judge-plan.json', {'units': [{
        'id': 'manual', 'prompt': 'prompt.txt',
        'media': [{'label': f'Submitted manual PDF page {index}', 'path': path.name}
                  for index, path in enumerate(pages, 1)],
    }]})
    return helium.review_from_packet(args, 'cart_assembly_manual', root, key)


def check_ok(checks, name):
    return any(row['check'] == name and row['status'] == 'ok' for row in (checks or {}).get('checks', []))


def evaluate_submission(args, manifest, checks):
    if args.legacy_review or args.prepare_identity:
        return evaluate_legacy_submission(args, manifest, checks)

    atoms = load(HERE / 'ground_truth/fact-and-manual-atoms.json')
    truth = load(HERE / 'ground_truth/time-events.json')
    rules = load(HERE / 'ground_truth/structured-rules.json')
    schema = load(HERE.parent / 'environment/materials/answers.schema.json')

    answers_ok = check_ok(checks, 'required:answers.json') and check_ok(checks, 'answers_structure')
    if answers_ok:
        questions = read_questions(args.submission / 'answers.json', schema)
        fact_values = match_facts(questions, atoms['answer_atoms'], rules['facts'])
        facts, fact_details = score_facts(atoms['answer_atoms'], fact_values)
        time, time_details = score_time(questions, truth, rules['time_roles'])
    else:
        fact_values, fact_details, time_details = {}, [], []
        facts, time = Fraction(0), Fraction(0)

    manual_ok = (check_ok(checks, 'required:manual.docx')
                 and check_ok(checks, 'required:manual.pdf')
                 and check_ok(checks, 'required:screenshots/')
                 and check_ok(checks, 'manual_containers'))
    error = None
    if not manual_ok:
        manual = Fraction(0)
    else:
        try:
            if helium and helium.should_auto_review(args):
                args.review = prepare_manual_review(args, atoms['manual_atoms'])
            payload = independent_review(args, manifest)
            manual = manual_score(payload.get('manual'), atoms['manual_atoms'])
        except (ReviewError, InfrastructureError, ValueError, OSError, TypeError, KeyError, AttributeError) as exc:
            manual = None
            error = {'type': 'review_error', 'message': str(exc)}
    components = {
        'answer_facts': float(facts), 'event_time': float(time),
        'manual': None if manual is None else float(manual),
    }
    details = {
        'protocol': 'structured-answers-1.0',
        'answers_delivered': answers_ok,
        'manual_delivered': manual_ok,
        'exact_fractions': {'answer_facts': str(facts), 'event_time': str(time),
                            'manual': None if manual is None else str(manual)},
        'exact_total': None if manual is None else str(facts + time + manual),
        'answer_atoms': [{'id': atom_id, 'value': value} for atom_id, value in fact_values.items()],
        'answer_questions': fact_details, 'time_events': time_details,
    }
    finish(args, manifest, components, details, checks, error=error)


def main():
    from review_io import run_evaluation
    args = arguments(extra)
    if getattr(args, 'judge_dir', None) and (args.legacy_review or args.prepare_identity):
        raise SystemExit('--judge-dir requires a current structured submission')
    return run_evaluation(args, evaluate_submission)


if __name__ == '__main__':
    main()
