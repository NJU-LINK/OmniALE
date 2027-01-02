from collections import Counter
from pathlib import Path
import re
import unicodedata

from . import captions as cap

def affected_units(start, end, timing):
    """Assign unmatched content to greatest speech overlap, or nearest in a gap.

    This assigns failures only. It never matches incorrect text for credit.
    """
    spans = [(w['id'], w['acoustic_start_seconds'][0], w['acoustic_end_seconds'][1])
             for w in timing['windows']]
    overlaps = [(ident, max(0, min(end, b) - max(start, a))) for ident, a, b in spans]
    if any(length > 0 for _, length in overlaps):
        return [min(overlaps, key=lambda row: (-row[1], row[0]))[0]]
    return [min(spans, key=lambda row: (max(row[1] - end, start - row[2], 0), row[0]))[0]]


def inspect_cues(cues, spec, reference, timing):
    truths = reference['cues']
    ids = [r['id'] for r in truths]
    keys = [tuple(r['normalized'].split()) for r in truths]
    if (not ids or len(set(ids)) != len(ids) or len(set(keys)) != len(keys)
            or ids != [w['id'] for w in timing['windows']] or timing['fps'] != spec['fps']):
        raise ValueError('Private subtitle units must be unique and agree with timing')
    expected = dict(zip(keys, ids))
    owners, exact, unmatched = {}, {ident: [] for ident in ids}, []
    extra = {ident: [] for ident in ids}
    for pos, cue in enumerate(cues):
        ident = expected.get(tuple(cue['normalized'].split()))
        if ident is not None:
            owners[pos] = [ident]
            exact[ident].append(pos)
        else:
            owners[pos] = affected_units(cue['start_frame']/spec['fps'], cue['end_frame']/spec['fps'], timing)
            unmatched.append(pos)
            for ident in owners[pos]:
                extra[ident].append(pos)
    counts = Counter(c['id'] for c in cues)
    overlaps, inversions, bad_order, bad_overlap = [], [], set(), set()
    for i, a in enumerate(cues):
        for j in range(i+1, len(cues)):
            b = cues[j]
            raw = max(a.get('start_ms', a['start_frame']*1000/spec['fps']), b.get('start_ms', b['start_frame']*1000/spec['fps'])) < min(a.get('end_ms', a['end_frame']*1000/spec['fps']), b.get('end_ms', b['end_frame']*1000/spec['fps']))
            frames = max(a['start_frame'], b['start_frame']) < min(a['end_frame'], b['end_frame'])
            involved = set(owners[i] + owners[j])
            if raw or frames:
                overlaps.append([i, j]); bad_overlap.update(involved)
            a_id = expected.get(tuple(a['normalized'].split()))
            b_id = expected.get(tuple(b['normalized'].split()))
            if a['start_frame'] >= b['start_frame'] or (a_id is not None and b_id is not None and ids.index(a_id) > ids.index(b_id)):
                inversions.append([i, j]); bad_order.update(involved)
    rows = []
    for truth, window in zip(truths, timing['windows']):
        ident = truth['id']; matches = exact[ident]
        gates = {'unique_cue': len(matches) == 1, 'no_extra_content': not extra[ident],
                 'words_and_word_order': len(matches) == 1, 'sentence_order': ident not in bad_order,
                 'consecutive_numbering': False, 'start_in_window': False, 'end_in_window': False,
                 'nonoverlap': ident not in bad_overlap, 'valid_interval': False,
                 'canonical_design': False, 'visible_in_film': None}
        row = {'id': ident, 'weight': 3, 'gates': gates, 'candidate_indices': matches,
               'extra_candidate_indices': extra[ident]}
        if len(matches) == 1:
            pos = matches[0]; cue = cues[pos]
            row.update(candidate_index=pos, submitted_id=cue['id'], start_frame=cue['start_frame'], end_frame=cue['end_frame'])
            gates.update(consecutive_numbering=cue['id'] == pos+1 and counts[cue['id']] == 1,
                         start_in_window=window['start'][0] <= cue['start_frame'] <= window['start'][1],
                         end_in_window=window['end'][0] <= cue['end_frame'] <= window['end'][1],
                         valid_interval=0 <= cue['start_frame'] < cue['end_frame'] <= spec['frame_count'])
            try:
                gates['canonical_design'] = cue['text'] == cap.wrap(cue['text'], spec)
            except ValueError:
                pass
        rows.append(row)
    return {'rows': rows, 'overlapping_pairs': overlaps, 'inverted_pairs': inversions,
            'unmatched_candidate_indices': unmatched, 'candidate_owners': owners,
            'matching': 'Exact normalized word sequences, unique occurrences only; never use SRT IDs as answer IDs or retime/reorder delivery.'}

def parse_srt(path, public_spec):
    text = Path(path).read_text(encoding='utf-8-sig').replace('\r\n', '\n').replace('\r', '\n')
    if len(text) > 1_000_000: raise ValueError('Oversized SRT')
    cues = []
    for block in re.split(r'\n[ \t]*\n', text.strip()):
        lines = block.splitlines()
        if len(lines) < 3 or not re.fullmatch(r'[1-9]\d*', lines[0]): raise ValueError('Invalid SRT block')
        times = lines[1].split(' --> ')
        if len(times) != 2: raise ValueError('Invalid SRT timestamps')
        start, end = map(cap.stamp_ms, times)
        if start > end: raise ValueError('Native end precedes start')
        raw = '\n'.join(lines[2:]); cleaned = unicodedata.normalize('NFKC', raw)
        if any(ord(c) > 127 and not unicodedata.category(c).startswith('P') for c in cleaned):
            raise ValueError('Only English words and punctuation are permitted')
        cues.append({'id': int(lines[0]), 'text': raw, 'normalized': cap.normalize(raw),
                     'start_ms': start, 'end_ms': end})
    # MLT compares floor(frame*1000/fps) with an inclusive millisecond end.
    # Convert the native export to the inherited exclusive frame intervals.
    fps = public_spec['fps']
    for cue in cues:
        cue['start_frame'] = (cue['start_ms'] * fps + 999) // 1000
        cue['end_frame'] = ((cue['end_ms'] + 1) * fps + 999) // 1000
    return cues
