"""Rebuild case 05 checks from reviewed cue-relative speech, never from a submission."""
import argparse
import hashlib
import json
import math
from pathlib import Path


def rebuild(oracle, roles):
    cues = oracle['cues']
    if oracle['case'] != '05' or len(cues) != 34:
        raise ValueError('Expected 34 scene cues')
    voiced = {c['id']: [(c['start_s'] + a, c['start_s'] + b)
                        for a, b in c['voice_intervals_s']] for c in cues}
    occupied = {}
    for c in cues:
        role = roles.get(c['id'], c['accepted_roles'][0])
        occupied.setdefault(role, []).extend(voiced[c['id']])
    for c in cues:
        fps, start = c['fps'], c['start_s']
        if fps != 24:
            raise ValueError('Expected 24 fps')
        spans = voiced[c['id']]
        end = start + c['duration_s']
        role = roles.get(c['id'], c['accepted_roles'][0])
        # An internal pause is preferable to a leading/trailing gap. Never
        # count another reviewed utterance on the same role as a pause.
        gaps = []
        cursor = start
        for a, b in sorted(occupied[role]):
            if b <= start or a >= end:
                continue
            if cursor < a:
                gaps.append((cursor, a))
            cursor = max(cursor, b)
        if cursor < end:
            gaps.append((cursor, end))
        for check in c['continuity_checks']:
            if check['kind'] not in ('covered', 'quiet'):
                raise ValueError(check['id'])
            quiet = check['kind'] == 'quiet'
            # Use the editorial cut/pause as a location hint only. Preserve
            # the original hint so regeneration is stable after re-freezing.
            hint = check.setdefault('hint_s', check['window_s'])
            target = sum(hint) * fps / 2
            options = []
            for a, b in gaps if quiet else spans:
                # One full guard frame on both sides; at least 3 test frames.
                lo = math.ceil(a*fps - 1e-7) + 1
                hi = math.floor(b*fps + 1e-7) - 1
                width = min(hi-lo, 6 if not quiet else max(3, round((hint[1]-hint[0])*fps)))
                if width < 3:
                    continue
                left = max(lo, min(hi-width, round(target-width/2)))
                edge = quiet and (a < spans[0][0] or b > spans[-1][1])
                options.append((edge, abs(left+width/2-target), left, left+width, a, b))
            if not options:
                raise ValueError('No unambiguous window for ' + check['id'])
            _, _, left, right, a, b = min(options)
            check['window_s'] = [left/fps, right/fps]
            if quiet:
                gaps.remove((a, b))
    rows = {c['id']: c['continuity_checks'] for c in cues}
    oracle['continuity_baseline_sha256'] = hashlib.sha256(
        json.dumps(rows, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    return oracle


if __name__ == '__main__':
    root = Path(__file__).resolve().parents[1] / 'ground_truth'
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write', action='store_true')
    args = parser.parse_args()
    path = root / 'oracle.json'
    records = json.loads((root / 'human-annotations.json').read_bytes())['records']
    roles = {x['id']: x['fields']['role'] for x in records if 'role' in x['fields']}
    original = json.loads(path.read_bytes())
    rebuilt = rebuild(json.loads(path.read_bytes()), roles)
    if args.write:
        path.write_bytes((json.dumps(rebuilt, ensure_ascii=False, indent=2) + '\n').encode())
    elif original != rebuilt:
        raise SystemExit('Stale continuity windows: run with --write')
