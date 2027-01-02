"""Find verifiable musical changes in the rendered cut and its source timeline."""
from statistics import median

from interval_iou import interval_iou

BIN = .10
TIMING_IOU = .35
SILENT_DB = -46
AUDIBLE_DB = -43
BEAT_RADIUS = .35


def repeated_items(items):
    """Treat three or more uses of substantially the same excerpt as a loop."""
    return {
        index for index, item in enumerate(items)
        if sum(
            item['id'] == other['id'] and abs(item['offset'] - other['offset']) <= .18
            and abs(item['rate'] - other['rate']) <= .05
            for other in items
        ) >= 3
    }


def dominant_item(rows):
    ids = [row['item'] for row in rows if row['item'] is not None and row['db'] > AUDIBLE_DB]
    if not ids:
        return None
    strongest = max(dict.fromkeys(ids), key=ids.count)
    return strongest if ids.count(strongest) >= 3 else None


def project_changes(features, items, loops):
    candidates = []
    boundaries = sorted({t for item in items for t in (item['start'], item['end'])})
    for t in boundaries:
        center = round(t / BIN)
        if center < 6 or center + 6 > len(features):
            continue
        before, after = features[center-6:center-1], features[center+1:center+6]
        old, new = dominant_item(before), dominant_item(after)
        quiet_before = sum(row['db'] < SILENT_DB for row in before) >= 4
        quiet_after = sum(row['db'] < SILENT_DB for row in after) >= 4
        if quiet_before and new is not None and new not in loops and abs(items[new]['start'] - t) <= .15:
            candidates.append(('enter', t, 'source_entry', new))
        if quiet_after and old is not None and old not in loops and abs(items[old]['end'] - t) <= .15:
            candidates.append(('stop', t, 'source_exit', old))
        if old is None or new is None or old == new or (old in loops and new in loops):
            continue
        if min(abs(items[old]['end'] - t), abs(items[new]['start'] - t)) > .15:
            continue
        if items[old]['id'] != items[new]['id']:
            candidates.append(('switch', t, 'audible_source_change', new))
            continue
        old_regions = {r['part'] for r in before if r['item'] == old and r['part'] is not None}
        new_regions = {r['part'] for r in after if r['item'] == new and r['part'] is not None}
        old_position = items[old]['offset'] + (t - items[old]['start']) * items[old]['rate']
        new_position = items[new]['offset'] + (t - items[new]['start']) * items[new]['rate']
        if old_regions and new_regions and old_regions.isdisjoint(new_regions) and abs(old_position - new_position) >= .35:
            candidates.append(('switch', t, 'audible_source_section_jump', new))
    return candidates


def phrase_changes(features, loops):
    candidates = []
    for index in range(6, len(features) - 6):
        at = features[index]
        owner = at['item']
        if owner is None or owner in loops or at['db'] <= AUDIBLE_DB:
            continue
        before, after = features[index-5:index-1], features[index+2:index+6]
        if dominant_item(before) != owner or dominant_item(after) != owner:
            continue
        src_before = median(r['source_db'] for r in before if r['item'] == owner)
        src_after = median(r['source_db'] for r in after if r['item'] == owner)
        mix_before = median(r['db'] for r in before)
        mix_after = median(r['db'] for r in after)
        # Both the mix and the same source passage must contain the accent.
        local = [r for r in features[index-2:index+3] if r['item'] == owner]
        if (at['source_db'] == max(r['source_db'] for r in local)
                and at['source_db'] >= max(src_before, src_after) + 5
                and at['db'] >= max(mix_before, mix_after) + 4):
            candidates.append(('accent', at['t'], 'source_and_mix_accent', owner))
        # A coarse tag boundary alone is insufficient. Confirm the same direction
        # of change in the actual source and the mix around that boundary.
        previous = features[index-1]
        if (at['part'] is None or previous['part'] is None or at['item'] != previous['item']
                or at['part'] == previous['part']):
            continue
        if src_after >= src_before + 3 and mix_after >= mix_before + 3:
            candidates.append(('build', at['t'], 'rising_source_phrase', owner))
        if src_before >= src_after + 3 and mix_before >= mix_after + 3:
            candidates.append(('drop', at['t'], 'falling_source_phrase', owner))
            if 'resolution' in at['tags'][0]['functions']:
                candidates.append(('cadence', at['t'], 'resolving_source_phrase', owner))
    return candidates


def envelope_changes(features, loops):
    """Find audible starts and decays even when the source file contains quiet handles."""
    changes = []
    for index in range(5, len(features)-5):
        previous, current = features[index-1:index+1]
        if (previous['db'] < SILENT_DB) == (current['db'] < SILENT_DB):
            continue
        before = features[index-5:index]
        after = features[index:index+5]
        quiet = after if current['db'] < SILENT_DB else before
        active = before if quiet is after else after
        if sum(row['db'] < SILENT_DB for row in quiet) < 4:
            continue
        owner = dominant_item(active)
        if owner is None or owner in loops:
            continue
        action = 'stop' if quiet is after else 'enter'
        at = (previous['t'] + current['t']) / 2
        changes.append((action, at, 'verified_audible_envelope', owner))
    return changes


def transition_evidence(features, items, loops=None):
    if loops is None:
        loops = repeated_items(items)
    return project_changes(features, items, loops) + phrase_changes(features, loops) + envelope_changes(features, loops)


def beat_span(time):
    return [round(max(0.,time-BEAT_RADIUS),4),round(time+BEAT_RADIUS,4)]


ACTION_PHASES = {
    'enter': ('after',), 'switch': ('after',), 'build': ('after',),
    'stop': ('before',), 'drop': ('before',), 'cadence': ('before',),
    'accent': ('before', 'after'),
}


def timing_result(targets, changes, phases=None):
    """A detected cue must fit both the beat and its musical role."""
    candidates = []
    for target in targets:
        picture_span=beat_span(target['center_s'])
        for action,time,reason,owner in changes:
            if action not in target['actions']:
                continue
            span = beat_span(time)
            iou=interval_iou([picture_span],[span])
            if not iou:
                continue
            outcomes = [phases[side]['result'] for side in ACTION_PHASES[action] if side in phases] if phases is not None else [1]
            fit = 1 if 1 in outcomes else None if None in outcomes else 0
            candidates.append(dict(action=action,time_s=round(time,4),iou=iou,span_s=span,
                                   picture_span_s=picture_span,target=target,evidence=reason,item_index=owner,
                                   phase_fit=fit))
    on_beat = [row for row in candidates if row['iou'] + 1e-9 >= TIMING_IOU]
    for outcome in (1, None):
        best = max((row for row in on_beat if row['phase_fit'] == outcome),key=lambda row: row['iou'],default=None)
        if best is not None:
            return outcome, best
    return 0, max(candidates,key=lambda row: row['iou'],default=None)
