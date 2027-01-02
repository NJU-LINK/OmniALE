"""Future-case format checker with bounds from the actual supplied source.

This entry point is not used by v9 or any historical frozen trial.
"""
import json
import math
from pathlib import Path

from check_delivery_v4 import check as legacy_check, probe, rows_from_file


def mapping(root, output_duration, source_duration):
    if not math.isfinite(source_duration) or source_duration <= 0:
        raise ValueError('Actual positive source duration required')
    candidates = [p for p in Path(root).rglob('*')
                  if p.suffix.lower() in {'.json', '.csv', '.tsv'}
                  and any(x in p.stem.lower() for x in ('map', 'timeline', 'edit', 'project'))]
    candidates.sort(key=lambda p: (p.stem.lower() not in ('source_map', 'sourcemap', 'clip_map'),
                                   p.name.lower()))
    issues = []
    for path in candidates:
        try:
            recovered = []
            for row in rows_from_file(path):
                output, source = row.get('output', {}), row.get('source', {})
                values = [row.get('output_start_s', row.get('output_start', output.get('start', row.get('out_start')))),
                          row.get('output_end_s', row.get('output_end', output.get('end', row.get('out_end')))),
                          row.get('source_start_s', row.get('source_start', source.get('start', row.get('src_start')))),
                          row.get('source_end_s', row.get('source_end', source.get('end', row.get('src_end'))))]
                a, b = float(values[0]), float(values[1])
                if not all(math.isfinite(v) for v in (a, b)) or not -.5 <= a < b <= output_duration + 1:
                    raise ValueError('output_bounds')
                if all(v in (None, '', 'null') for v in values[2:]):
                    lo, hi = None, None
                else:
                    lo, hi = float(values[2]), float(values[3])
                    if not all(math.isfinite(v) for v in (lo, hi)) or not 0 <= lo < hi <= source_duration + 1:
                        raise ValueError('actual_source_bounds')
                recovered.append(dict(output_start_s=a, output_end_s=b,
                                      source_start_s=lo, source_end_s=hi))
            if not recovered:
                raise ValueError('no_rows')
            covered, end = 0., 0.
            for a, b in sorted((r['output_start_s'], r['output_end_s']) for r in recovered):
                covered += max(0., b - max(a, end))
                end = max(end, b)
            return dict(path=str(path), rows=recovered, coverage_ratio=covered/output_duration,
                        actual_source_duration_s=source_duration), issues
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            issues.append(dict(file=path.name, reason=type(exc).__name__+':'+str(exc)[:100]))
    return None, issues


def check(root, source, decode=True):
    info = probe(Path(source))
    if not info or not any(s.get('codec_type') == 'video' for s in info.get('streams', [])):
        raise ValueError('Actual supplied source video required; no inferred bound')
    source_duration = float(info['format'].get('duration', 0))
    if not math.isfinite(source_duration) or source_duration <= 0:
        raise ValueError('Cannot measure supplied source duration')
    result = legacy_check(root, decode=decode)
    if result['score_cap'] == 0:
        return result
    recovered, issues = mapping(root, result['duration_s'], source_duration)
    reasons = [r for r in result['reasons'] if r != 'source_map_needs_recovery']
    if recovered is None:
        reasons.append('source_map_needs_recovery')
    pending = any(r.endswith('needs_recovery') or r.endswith('need_visual_recovery') for r in reasons)
    definite = [r for r in reasons if 'recovery' not in r]
    return dict(result, source_map=recovered, mapping_parse_notes=issues, reasons=reasons,
                provisional=pending, state='pending_recovery' if pending else 'checked',
                score_cap=60 if definite else 100, actual_source_duration_s=source_duration)
