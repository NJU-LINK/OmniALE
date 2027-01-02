"""Layer 0 checks shared by the five task-local delivery front ends."""
import json
import math
from pathlib import Path
import re
import zipfile
import xml.etree.ElementTree as ET

from gate_errors import CandidateError, InfrastructureError, run_tool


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
        if not present.get(name, False):
            continue
        if ffprobe:
            video_only = {k: v for k, v in spec.items() if k != 'audio_required'}
            run('media:' + name + ':video', lambda name=name, spec=video_only: media(inside(root, name), spec, ffprobe, timeout, attempts), critical=False)
            run('media:' + name, lambda name=name, spec=spec: media(inside(root, name), spec, ffprobe, timeout, attempts), critical=False)
        else:
            results.append({'check': 'media:' + name, 'status': 'infrastructure_error', 'critical': True,
                            'detail': 'FFprobe unavailable; media specifications were not checked'})

    mode = contract['mode']
    if mode == 'phoenix':
        if present.get('delivery.json'):
            def phoenix():
                delivery = strict_json(root / 'delivery.json')
                if not isinstance(delivery['stems'], list) or not delivery['stems']:
                    raise CandidateError('Nonempty stems array required')
                names = [delivery['reaper_project'], delivery['mix'], *delivery['stems']]
                if len(set(names)) != len(names):
                    raise CandidateError('Duplicate delivery paths')
                for name in names:
                    target = inside(root, name)
                    if not target.is_file() or not target.stat().st_size:
                        raise CandidateError('Missing declared file: ' + name)
                if not delivery['reaper_project'].lower().endswith('.rpp'):
                    raise CandidateError('Expected .rpp')
                for name in names[1:]:
                    if Path(name).suffix.lower() not in ('.wav', '.flac'):
                        raise CandidateError('Mix/stems must use lossless WAV/FLAC')
                    if not ffprobe:
                        raise InfrastructureError('FFprobe unavailable for mix/stems')
                    media(inside(root, name), {'audio_required': True}, ffprobe, timeout, attempts)
                rpp(root, delivery['reaper_project'])
                return delivery
            run('phoenix_delivery_index_and_project_paths', phoenix, critical=False)
            if results[-1]['status'] == 'ok':
                run('finite_nonzero_lossless_mix', lambda: audio_signal(inside(root, strict_json(root / 'delivery.json')['mix']), ffmpeg, timeout, attempts), critical=False)
        if present.get('T1.mp4'):
            run('audible_soundtrack', lambda: audio_signal(inside(root, 'T1.mp4'), ffmpeg, timeout, attempts), critical=False)
    else:
        raise InfrastructureError('Unsupported delivery contract mode')
    return report(results)


def report(results):
    critical_rows = [row for row in results if row.get('critical', True)]
    failed = any(row['status'] == 'fail' for row in critical_rows)
    infrastructure = any(row['status'] == 'infrastructure_error' for row in results)
    return {'checker_version': 'layer0', 'score': None, 'passed': None,
            'status': 'hard_gate_failed' if failed else ('infrastructure_error' if infrastructure else 'automated_checks_complete'),
            'checks': results}
