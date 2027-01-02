"""Layer 0 checks shared by the five task-local delivery front ends."""
import json
import math
from pathlib import Path
import re
import zipfile
import xml.etree.ElementTree as ET

from gate_errors import CandidateError, InfrastructureError, run_tool


WORD_NAMESPACES = (
    'http://schemas.openxmlformats.org/wordprocessingml/2006/main',
    'http://purl.oclc.org/ooxml/wordprocessingml/main',
)
VML = '{urn:schemas-microsoft-com:vml}'
VML_SHAPES = {VML + name for name in ('arc', 'curve', 'line', 'oval', 'polyline', 'rect', 'roundrect', 'shape')}


def has_native_shapes(document):
    if any(node.tag.endswith(('}wsp', '}sp')) for node in document.iter()):
        return True
    for namespace in WORD_NAMESPACES:
        for picture in document.iter('{' + namespace + '}pict'):
            for node in picture.iter():
                if node.tag in VML_SHAPES and node.find('.//' + VML + 'imagedata') is None:
                    return True
    return False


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


def check_delivery(root, contract, helpers, ffprobe=None, schema=None, ffmpeg=None, timeout=120, attempts=3):
    root = Path(root).resolve()
    results = []
    strict_json, inside, schema_check, interval, dashboard, rpp, media = helpers

    def run(name, action, critical=True):
        try:
            detail = action()
            results.append({'check': name, 'status': 'ok', 'critical': critical, 'detail': detail})
        except InfrastructureError as exc:
            results.append({'check': name, 'status': 'infrastructure_error', 'critical': critical, 'detail': str(exc)[:3000]})
        except (PermissionError, OSError) as exc:
            # Missing declared files are checked separately; unexpected OS failures are infrastructure.
            results.append({'check': name, 'status': 'infrastructure_error', 'critical': critical, 'detail': str(exc)[:3000]})
        except (ValueError, KeyError, TypeError, IndexError, zipfile.BadZipFile, ET.ParseError, UnicodeError) as exc:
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

    for name, spec in contract.get('media', {}).items():
        if not present.get(name, True):
            continue
        if ffprobe:
            run('media:' + name, lambda name=name, spec=spec: media(inside(root, name), spec, ffprobe, timeout, attempts), critical=False)
        else:
            results.append({'check': 'media:' + name, 'status': 'infrastructure_error', 'critical': True,
                            'detail': 'FFprobe unavailable; media specifications were not checked'})

    mode = contract['mode']
    if mode == 'manual':
        answer_file = 'answers.md' if schema is None else 'answers.json'
        if present.get(answer_file):
            def check_answers():
                if schema is None:
                    answers = (root / 'answers.md').read_text(encoding='utf-8-sig')
                    for i in range(1, 11):
                        if not re.search(r'(?m)^#{1,6}\s+Q' + f'{i:02d}' + r'\b', answers):
                            raise CandidateError('Missing answer heading Q' + f'{i:02d}')
                else:
                    from structured_scoring import read_questions
                    read_questions(root / 'answers.json', schema)
            run('answers_structure', check_answers, critical=False)

        if present.get('manual.docx') and present.get('manual.pdf') and present.get('screenshots/'):
            def check_manual():
                with zipfile.ZipFile(root / 'manual.docx') as archive:
                    if 'word/document.xml' not in archive.namelist():
                        raise CandidateError('DOCX document.xml is missing')
                    doc = ET.fromstring(archive.read('word/document.xml'))
                    if not any(n.tag.endswith('}t') and n.text and n.text.strip() for n in doc.iter()):
                        raise CandidateError('DOCX has no editable text')
                    annotations = root / 'annotations'
                    native = has_native_shapes(doc)
                    if not native and not (annotations.is_dir() and any(p.is_file() and p.stat().st_size for p in annotations.rglob('*'))):
                        raise CandidateError('No annotation files or native editable shapes detected')
                with (root / 'manual.pdf').open('rb') as stream:
                    if stream.read(5) != b'%PDF-':
                        raise CandidateError('Invalid PDF header')
            run('manual_containers', check_manual, critical=False)
        else:
            missing_manual = [k for k in ('manual.docx', 'manual.pdf', 'screenshots/') if not present.get(k)]
            results.append({'check': 'manual_containers', 'status': 'fail', 'critical': False,
                            'detail': 'Incomplete manual package: missing ' + ', '.join(missing_manual)})
    else:
        raise InfrastructureError('Unsupported delivery contract mode')
    return report(results)


def report(results):
    critical_rows = [row for row in results if row.get('critical', True)]
    failed = any(row['status'] == 'fail' for row in critical_rows)
    infrastructure = any(row['status'] == 'infrastructure_error' for row in critical_rows)
    return {'checker_version': 'layer0', 'score': None, 'passed': None,
            'status': 'hard_gate_failed' if failed else ('infrastructure_error' if infrastructure else 'automated_checks_complete'),
            'checks': results}
