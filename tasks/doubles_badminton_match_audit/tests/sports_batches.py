"""Deterministic transport partitions for the frozen Indonesian match review."""
import re

VERSION = 'sports-batched-v1'
SECTIONS = ('visual', 'audio', 'extras')


def plan(frozen, visual, audio, extras, media):
    """Partition by source unit, never by candidate index or audio playback time."""
    boards, clips, wav = {}, {}, []
    for label, path in media:
        item = (label, path)
        match = re.match(r'Original rally R(\d+) at ', label)
        if match:
            clips[int(match[1])] = item
        elif label.startswith('Original audio,'):
            wav.append(item)
        else:
            boards[label.split(':', 1)[0]] = item
    if len(boards) + len(clips) + len(wav) != len(media) or len(wav) != 1:
        raise ValueError('Duplicate or missing batch evidence')

    batches = []

    def add(name, section, rows, attachments):
        if rows:
            units = {key: {} for key in SECTIONS}
            units[section] = rows
            batches.append(dict(id=name, units=units, media=attachments))

    for index, group in enumerate(frozen['batches'], 1):
        ids = [s['id'] for s in group['shots']]
        rows = {k: v for k, v in visual.items() if v.get('shot') in ids}
        needed = {row['shot'] for row in rows.values()}
        add(f'shots-{index:02d}', 'visual', rows, [boards[k] for k in ids if k in needed])

    claims = {k: v for k, v in visual.items() if v['category'] == 'tactical_evidence'}
    rallies = sorted({r for row in claims.values() for r in row['rallies']})
    add('tactics', 'visual', claims, [clips[r] for r in rallies])
    for section, mapping, size in [('audio', audio, 7), ('extras', extras, 10)]:
        items = list(mapping.items())
        for i in range(0, len(items), size):
            add(f'{section}-{i // size + 1:02d}', section, dict(items[i:i + size]), wav)

    for section, expected in zip(SECTIONS, (visual, audio, extras)):
        ids = [key for batch in batches for key in batch['units'][section]]
        if len(ids) != len(expected) or set(ids) != expected.keys():
            raise ValueError('Invalid batch partition: ' + section)
    return batches
