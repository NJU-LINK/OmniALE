"""Shared page, answer and evidence checks for the two illustrated manuals."""
import argparse
import json
import math
from pathlib import Path
import re
import sys
import unicodedata

# Loaded only by the trusted manual verifier, never from the submission directory.
PDF_VERSION = '1.27.2.3'
_overlay = Path(sys.prefix) / 'manual-pdf'
if _overlay.is_dir():
    sys.path.insert(0, str(_overlay))
import fitz

from semantic_verifier import candidate


WEIGHTS = {'09': {'steps': 30, 'cards': 20, 'topology': 15, 'evidence': 10},
           '13': {'rounds': 30, 'anchors': 20, 'cards': 20, 'evidence': 5}}


class ParserUnavailable(Exception):
    """A parser mismatch must not be charged to the author of a PDF."""


class InvalidDelivery(ValueError):
    pass


def normalized(text):
    text = unicodedata.normalize('NFKC', text).casefold()
    text = re.sub('[’‘ʼ]', "'", text)
    text = re.sub('[‐‑–—]', '-', text)
    text = re.sub(r'(?<=\d)\s*(?:至|到|~)\s*(?=\d)', '-', text)
    return re.sub(r'[\s\u200b\u00ad]+', '', text).rstrip('。')


def length_values(text):
    """Return explicit length quantities in centimetres; never infer bare numbers."""
    value = unicodedata.normalize('NFKC', text).casefold()
    pattern = re.compile(r'(?<![\da-z.])(\d+(?:\.\d+)?)\s*(inches|inch|in|英寸|cm|厘米|mm|毫米|\")(?=$|[^a-z])')
    units = {'in': 2.54, 'inch': 2.54, 'inches': 2.54, '英寸': 2.54,
             'cm': 1.0, '厘米': 1.0, 'mm': .1, '毫米': .1, '\"': 2.54}
    return [float(match[1]) * units[match[2]] for match in pattern.finditer(value)]


def accepted_answer(item, answer):
    if not isinstance(answer, str):
        return False
    candidate = normalized(answer)
    choices = {normalized(value) for value in item['accepted']}
    if candidate in choices:
        return True
    if item.get('id','').endswith('-round'):
        number = re.fullmatch(r'(?:round|r|第)?0*(\d+)(?:圈)?', candidate)
        return bool(number and number[1].lstrip('0') in choices)
    if item.get('id','').endswith('-orientation'):
        orientation = {'水平镜像':'mirror_h','左右翻转':'mirror_h','horizontalflip':'mirror_h',
                       '旋转180度':'rotate180','旋转180°':'rotate180','180°':'rotate180',
                       '不变':'none','原方向':'none','无需旋转或翻转':'none'}
        return orientation.get(candidate) in choices
    # Allow explicitly equivalent inches/metric conversions, but reject answers
    # that add a conflicting measurement (e.g. 8.5 in / 18 cm).
    targets = [v for text in item['accepted'] for v in length_values(text)]
    observed = length_values(answer)
    if targets and observed:
        target = targets[0]
        tolerance = max(.05, abs(target) * .01)
        residue = re.sub(r'(\d+(?:\.\d+)?)\s*(?:inches|inch|in|英寸|cm|厘米|mm|毫米|")', '',
                         unicodedata.normalize('NFKC',answer).casefold())
        return (not re.search(r'\d|不是|错误|不对|\bnot\b|[-−]',residue)
                and all(abs(value - target) <= tolerance for value in observed))
    return False


def load_submission(path):
    def invalid(token):
        raise InvalidDelivery(f'Non-finite value in {path.name}: {token}')
    try:
        return json.loads(path.read_text('utf-8-sig'), parse_constant=invalid)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise InvalidDelivery(f'Invalid {path.name}') from exc


def records(values, key='id', key_type=str, limit=2048):
    if not isinstance(values, list) or len(values) > limit:
        raise InvalidDelivery(f'Expected an array of up to {limit} records')
    result = {}
    for row in values:
        if not isinstance(row, dict) or type(row.get(key)) is not key_type or row[key] in result:
            raise InvalidDelivery(f'Missing, invalid or duplicate {key}')
        result[row[key]] = row
    return result


def visible_lines(page):
    # Text extraction alone includes invisible OCR and render-mode 3 glyphs.
    hidden = set()
    for span in page.get_texttrace():
        if span['type'] == 3 or span['opacity'] < .05:
            hidden.update((round(pt[0], 1), round(pt[1], 1)) for _, _, pt, _ in span['chars'])
    lines = []
    for block in page.get_text('dict', flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES, sort=True)['blocks']:
        for line in block.get('lines', []):
            parts = []
            for span in line['spans']:
                if (span['size'] < 4 or span.get('alpha', 255) < 13 or
                        tuple(round(x, 1) for x in span['origin']) in hidden or
                        not span.get('char_flags', 16) & 24):
                    continue
                parts.append(span['text'])
            if not parts:
                continue
            clip = fitz.Rect(line['bbox']) & page.rect
            if clip.is_empty:
                continue
            scale = min(1.0, 1800 / max(clip.width, clip.height))
            pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), clip=clip, colorspace=fitz.csGRAY, annots=False)
            if pix.width and pix.height and not pix.is_unicolor:
                lines.append(''.join(parts))
    return lines


def illustrated(page):
    # Accept embedded frames and vector diagrams, not a single border or divider.
    boxes = [fitz.Rect(image['bbox']) for image in page.get_image_info()]
    drawings = page.get_drawings()
    if sum(len(d['items']) for d in drawings) >= 3:
        area = fitz.Rect()
        for d in drawings:
            area |= d['rect'] + (-.5, -.5, .5, .5)
        boxes.append(area)
    for box in boxes:
        box &= page.rect
        if min(box.width, box.height) < 24:
            continue
        scale = min(1, 350 / max(box.width, box.height))
        thumb = page.get_pixmap(matrix=fitz.Matrix(scale, scale), clip=box, annots=False)
        if not thumb.is_unicolor:
            return True
    return False


def pdf_pages(path):
    try:
        with fitz.open(path) as doc:
            if not doc.is_pdf or doc.needs_pass or not 1 <= len(doc) <= 1000:
                raise InvalidDelivery('Expected a readable PDF of 1 to 1000 pages')
            if fitz.VersionBind != PDF_VERSION:
                # 1.26.3 reports *visible* Type 3 glyphs as ignore-text, alpha=0,
                # char_flags=0. Do not guess visibility from a JSON answer or from
                # neighbouring ink. Other font families retain their usual checks.
                for page in doc:
                    if any(font[2] == 'Type3' for font in page.get_fonts(full=True)):
                        raise ParserUnavailable(
                            f'Type 3 font on page {page.number + 1}: PyMuPDF {fitz.VersionBind}; '
                            f'replay with PyMuPDF=={PDF_VERSION} (tests/requirements.txt).')
            return [(visible_lines(page), illustrated(page)) for page in doc]
    except (fitz.FileDataError, fitz.EmptyFileError, RuntimeError, ValueError) as exc:
        raise InvalidDelivery('Unreadable or damaged tutorial.pdf') from exc


def printed_answers(pages, checks, expected_answers=None):
    # Find known checkpoint tags inside table rows or prose lines, not only when
    # a PDF extractor happens to return the tag as a standalone line.
    found = {}
    ids = '|'.join(re.escape(key) for key in sorted(checks, key=len, reverse=True))
    marker = re.compile(rf'(?<![A-Za-z0-9_-])(?P<id>{ids})\s*[|｜]')
    for number, (lines, _) in enumerate(pages, 1):
        for pos, line in enumerate(lines):
            matches = list(marker.finditer(line))
            for index, match in enumerate(matches):
                stop = matches[index+1].start() if index+1 < len(matches) else len(line)
                answer = line[match.end():stop].strip(' \t|｜:：;；')
                # Rejoin wrapped answers (some references exceed 900 characters) only while the accumulated text
                # is a prefix of an oracle answer. Never consume a later tagged item.
                choices = [normalized(value) for value in checks[match['id']]['accepted']]
                if expected_answers and isinstance(expected_answers.get(match['id']), str):
                    choices.append(normalized(expected_answers[match['id']]))
                for extra in lines[pos+1:pos+65]:
                    if marker.search(extra):
                        break
                    combined = normalized(answer + extra)
                    if any(choice.startswith(combined) and len(combined) <= len(choice) for choice in choices):
                        answer += extra
                    else:
                        break
                found.setdefault(match['id'], []).append((number, answer))
    return found


def printed_contains_answer(printed, answer):
    """Require the submitted concise answer to be visibly present after its tag."""
    haystack, needle = normalized(printed), normalized(answer)
    if not needle:
        return False
    start = 0
    while (at := haystack.find(needle, start)) >= 0:
        before = haystack[at-1] if at else ''
        after_at = at + len(needle)
        after = haystack[after_at] if after_at < len(haystack) else ''
        if (not needle[0].isdigit() or not before.isdigit()) and (not needle[-1].isdigit() or not after.isdigit()):
            return True
        start = at + 1
    return False


def interval_answer(text):
    value = normalized(text)
    pattern = re.compile(r'(?<![\d.])(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)(?:秒|s|sec(?:onds?)?)?')
    matches = list(pattern.finditer(value))
    if len(matches) != 1:
        return None
    match = matches[0]
    remainder = value[:match.start()] + value[match.end():]
    # Extra prose is fine; a second unrelated number/range is ambiguous and fails closed.
    if re.search(r'\d', remainder):
        return None
    start, stop = float(match[1]), float(match[2])
    return [start, stop] if start < stop <= 798 else None


def number(x):
    return type(x) in (int, float) and 0 <= x <= 1e7 and math.isfinite(x)


def span_ok(start, stop, duration):
    return number(start) and number(stop) and start < stop <= duration


def cited(row, page, field='pages'):
    pages = row.get(field)
    return isinstance(pages, list) and all(type(p) is int and p > 0 for p in pages) and page in pages


def intervals(row):
    spans = row.get('source_intervals')
    if not isinstance(spans, list) or not spans or not all(
            isinstance(s, list) and len(s) == 2 and span_ok(*s, 798) for s in spans):
        return []
    return spans


def weaving_evidence(data, figures, iou):
    steps = records(data.get('steps', []))
    cards = records(data.get('resume_cards', []))
    if any(not isinstance(row.get('figures', []), list) for row in steps.values()):
        raise InvalidDelivery('Expected steps[].figures to be an array')
    images = records([f for row in steps.values() for f in row.get('figures', [])])
    def check(item, page, answer):
        if data.get('source') != 'input/tutorial.mp4':
            return 0
        if item['group'] == 'cards':
            card = cards.get(item['id'].split('-')[1], {})
            refs = card.get('figure_ids')
            if not cited(card, page, 'pdf_pages') or not intervals(card) or not isinstance(refs, list):
                return 0
            # The card may span pages. Its figure and its answer must both be cited.
            for ref in refs:
                image = images.get(ref, {}) if isinstance(ref, str) else {}
                p = image.get('pdf_page')
                if (type(p) is int and p in figures and cited(card, p, 'pdf_pages') and
                        image.get('kind') in ('frame','annotated_frame','learner_frame','schematic')):
                    return 1
            return 0
        mapped = [s for step in steps.values() if cited(step, page, 'pdf_pages') for s in intervals(step)]
        if item['group'] != 'evidence':
            return int(bool(mapped))
        span = interval_answer(answer)
        if span is None:
            return 0
        if not any(a <= span[0] and b >= span[1] for a,b in mapped):
            return 0
        return iou([item['source_s']], [span])
    return check


def crochet_evidence(data, figures, iou, parts):
    rounds = records(data.get('rounds', []), 'round', int, 113)
    cards = records(data.get('cards', []), limit=4)
    def check(item, page, answer):
        code = item['id'][:4]
        row = rounds.get(int(code[1:]), {}) if code.startswith('R') else cards.get(code[:3], {})
        if not cited(row, page):
            return 0
        part = row.get('part')
        if type(part) is not int or part not in parts:
            return 0
        episode = parts[part]
        a, b = row.get('start_sec'), row.get('end_sec')
        if not span_ok(a, b, episode['duration_sec']):
            return 0
        if code.startswith('R'):
            return int(episode['first'] <= row['round'] <= episode['last'])
        if item['group'] == 'evidence':
            return iou([item['source_s']], [[a, b]]) if part == int(item['accepted'][0]) else 0
        return int(page in figures)
    return check


def score(oracle, root, iou, parts, semantic_reviews=None):
    case = oracle['case']
    checks = {row['id']: row for row in oracle['checks']}
    pages = pdf_pages(root / 'tutorial.pdf')
    figures = {i for i, (_, ok) in enumerate(pages, 1) if ok}
    sidecar = root / 'answers.json'
    rows = records(load_submission(sidecar), limit=len(checks)) if sidecar.exists() else {}
    for key, row in rows.items():
        if key not in checks or not isinstance(row.get('answer'), str):
            raise InvalidDelivery('Unknown answer ID or invalid answer text')
        if row['answer'] and (type(row.get('page')) is not int or not 1 <= row['page'] <= len(pages)):
            raise InvalidDelivery('Invalid answer page')
    printed = printed_answers(pages, checks, {key:row['answer'] for key,row in rows.items()})
    data = load_submission(root / ('evidence_map.json' if case == '09' else 'evidence.json'))
    if not isinstance(data, dict):
        raise InvalidDelivery('Expected evidence object')
    evidence = weaving_evidence(data, figures, iou) if case == '09' else crochet_evidence(data, figures, iou, parts)
    semantic_reviews = semantic_reviews or {}
    details = []
    unresolved_semantics = []
    for key, item in checks.items():
        hits = printed.get(key, [])
        row = rows.get(key)
        valid = len({normalized(text) for _, text in hits}) == 1
        if row and isinstance(row.get('answer'), str) and row['answer'].strip():
            hits = [(p,t) for p,t in hits if p == row.get('page') and printed_contains_answer(t, row['answer'])]
        else:
            row = None  # A blank optional sidecar row must not hide a visible PDF answer.
        fraction = 0
        reason = 'missing_or_conflicting_print'
        if valid and hits:
            # The sidecar can locate an answer, but cannot omit a contradictory qualifier.
            answer = hits[0][1]
            available = max(evidence(item, p, answer) for p,_ in hits)
            if not available:
                reason = 'missing_or_mismatched_evidence'
            elif accepted_answer(item, answer) or (case == '09' and item['group'] == 'evidence'):
                fraction, reason = available, 'matched'
            else:
                request = candidate('paracord_tutorial_illustration' if case == '09' else 'crochet_pattern_guide', item, answer)
                reason = 'answer_mismatch'
                if request:
                    verdict = semantic_reviews.get(key)
                    if verdict is None:
                        unresolved_semantics.append(request)
                        reason = 'semantic_pending'
                    elif verdict == 'equivalent':
                        fraction, reason = available, 'semantic_equivalent'
                    else:
                        reason = 'semantic_' + verdict
        details.append(dict(id=key, group=item['group'], fraction=fraction, reason=reason))
    points = {}
    for group, weight in WEIGHTS[case].items():
        values = [r['fraction'] for r in details if r['group'] == group]
        points[group] = weight * sum(values) / len(values)
    score = sum(points.values()) if oracle['status'] == 'frozen' else None
    report = dict(code_max=75, component_points=points, details=details, illustrated_pages=sorted(figures),
                  status=oracle['status'], code_points=score,
                  pdf_parser={'pymupdf': fitz.VersionBind, 'pages': len(pages),
                              'tagged_ids': len(printed), 'expected_ids': len(checks),
                              'print_checks_passed': sum(row['reason'] != 'missing_or_conflicting_print'
                                                         for row in details)})
    if unresolved_semantics:
        report['diagnostic_code_points'] = score
        report['code_points'] = None
        report['semantic_candidates'] = unresolved_semantics
        report['pending'] = ['Semantic review required for ' + ', '.join(x['id'] for x in unresolved_semantics)]
    return report


def main(iou, task):
    parser = argparse.ArgumentParser()
    parser.add_argument('oracle', type=Path)
    parser.add_argument('submission', type=Path)
    parser.add_argument('--semantic-decisions', type=json.loads, default={})
    args = parser.parse_args()
    oracle = json.loads(args.oracle.read_bytes())
    parts = {}
    if oracle['case'] == '13':
        index = json.loads((task / 'environment/materials/input/source_index.json').read_bytes())
        parts = {ep['part']: ep for ep in index['parts']}
    try:
        report = score(oracle, args.submission, iou, parts, args.semantic_decisions)
    except ParserUnavailable as error:
        report = dict(code_points=None, pending=[str(error)],
                      pdf_parser={'pymupdf': fitz.VersionBind, 'required': PDF_VERSION})
    except InvalidDelivery as error:
        report = dict(delivery_error=str(error), code_points=0)
    print(json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2))
