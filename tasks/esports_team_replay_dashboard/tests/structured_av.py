"""Code-only AV linkage from the canonical overlay schedule and verified view frames."""

from bisect import bisect_left
from decimal import Decimal
from functools import lru_cache
from math import fsum
from pathlib import Path
import sys

POINTS_PER_NODE = 8
POINTS_PER_CHECK = POINTS_PER_NODE / 3

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'environment' / 'materials'))
from av_overlays import ass_boundary, load_commentary, overlap, player_intervals, read_json


@lru_cache(maxsize=1)
def rules():
    return read_json(HERE / 'ground_truth' / 'structured-av.json')


def _fact_key(fact, aliases):
    fields = []
    for name, value in sorted(fact.items()):
        if isinstance(value, dict):
            value = aliases.get(f"{value['kind']}:{value['id']}", value)
            value = (value['kind'], value['id'])
        fields.append((name, value))
    return tuple(fields)


def _facts_match(observed, combinations, aliases):
    observed = {_fact_key(fact, aliases) for fact in observed}
    for combo in combinations:
        required = {_fact_key(fact, aliases) for fact in combo['required']}
        optional = {_fact_key(fact, aliases) for fact in combo['optional']}
        if required <= observed <= required | optional:
            return True
    return False


def _speech_interval(node):
    return (node['speech_start_s'][0], node['speech_end_s'][1])


def _iou(a, b):
    common = overlap(*a, *b)
    return Decimal(common) / (max(a[1], b[1]) - min(a[0], b[0])) if common else Decimal(0)


def _match(nodes, rows, eligible):
    """Maximum cardinality then summed time IoU. Nodes are fixed and few."""
    empty = (len(rows),) * len(nodes)
    states = {0: (Decimal(0), empty)}

    def rank(state):
        score, assignments = state
        return score, tuple(-index for index in assignments)

    for index, row in enumerate(rows):
        if row is None:
            continue
        candidates = []
        for i, node in enumerate(nodes):
            iou = _iou(_speech_interval(node), row['interval'])
            if iou and eligible(node, row):
                candidates.append((i, iou))
        if not candidates:
            continue
        for taken, (quality, assignments) in list(states.items()):
            for i, iou in candidates:
                bit = 1 << i
                if taken & bit:
                    continue
                next_taken = taken | bit
                next_assignments = assignments[:i] + (index,) + assignments[i + 1:]
                proposal = (quality + iou, next_assignments)
                if next_taken not in states or rank(proposal) > rank(states[next_taken]):
                    states[next_taken] = proposal
    _, (_, chosen) = max(states.items(), key=lambda kv: (kv[0].bit_count(), *rank(kv[1])))
    return [None if index == len(rows) else index for index in chosen]


def _frame_grid(frame_times):
    if frame_times is None:
        return ass_boundary
    times = tuple(Decimal(str(t)) for t in frame_times)
    if not times or times[0] != 0 or any(b <= a for a, b in zip(times, times[1:])):
        raise ValueError('Canonical frame PTS must start at zero and increase strictly')
    fallback = times[-1] + (times[-1] - times[-2] if len(times) > 1 else Decimal('0.04'))

    def on_frame(value):
        index = bisect_left(times, ass_boundary(value))
        return times[index] if index < len(times) else fallback

    return on_frame


def _project_render(data, to_frame):
    visible_players = {}
    for player, intervals in player_intervals(data).items():
        result = []
        for start, end in intervals:
            start, end = to_frame(start), to_frame(end)
            if start >= end:
                continue
            if result and start <= result[-1][1]:
                result[-1] = result[-1][0], max(result[-1][1], end)
            else:
                result.append((start, end))
        visible_players[player] = result
    subtitles = []
    for row in data['subtitles']:
        interval = to_frame(row['start_s']), to_frame(row['end_s'])
        subtitles.append(dict(row, interval=interval) if interval[0] < interval[1] else None)
    highlights = []
    for row in data['highlights']:
        interval = to_frame(row['start_s']), to_frame(row['end_s'])
        per_player = {}
        for player in row['players']:
            per_player[player] = next((r for r in visible_players[player]
                                       if r[0] <= interval[0] < interval[1] <= r[1]), None)
        if any(bounds is None for bounds in per_player.values()):
            highlights.append(None)
        else:
            rendered = (min(bounds[0] for bounds in per_player.values()),
                        max(bounds[1] for bounds in per_player.values()))
            highlights.append(dict(row, interval=interval, rendered=rendered, player_bounds=per_player))

    # Several metadata rows can describe the same continuous screen highlight.
    # Their common merged render can be assigned to only one reference node.
    group = {}
    for index, row in enumerate(highlights):
        if row is None:
            continue
        key = tuple(sorted(row['player_bounds'].items()))
        group.setdefault(key, []).append(index)
    return visible_players, subtitles, highlights, list(group.values())


def _timing_matches(rendered, node, tolerance):
    intervals = (node['speech_start_s'], node['speech_end_s'])
    return all(start - tolerance <= time <= end + tolerance
               for time, (start, end) in zip(rendered, intervals, strict=True))


def _selection_matches(highlight, node, visible_players):
    speech = _speech_interval(node)
    start, end = max(speech[0], highlight['interval'][0]), min(speech[1], highlight['interval'][1])
    actual = {player for player, rows in visible_players.items()
              if any(overlap(start, end, *interval) for interval in rows)}
    return actual == set(highlight['players']) and any(
        actual == set(acceptable) for acceptable in node['acceptable_player_sets'])


def score_av(data, evidence_matches, *, frame_times=None, view_matches=None):
    """Use an evaluator-owned callback to confirm view/time against source pixels."""
    reference = rules()
    if data['task_id'] != reference['task_id']:
        raise ValueError('Commentary and private AV reference task differ')
    nodes = reference['nodes']
    aliases = reference['aliases']
    tolerance = reference['timing_tolerance_s']
    visible_players, subtitles, highlights, groups = _project_render(data, _frame_grid(frame_times))

    caption_indexes = _match(nodes, subtitles, lambda node, row: _facts_match(row['facts'], node['subtitle'], aliases))

    # Assign each visible highlight interval at most once, retaining its best
    # declared constituent row for each hypothesized node.
    group_rows = [dict(index=index, indexes=indexes,
                       interval=(min(highlights[i]['interval'][0] for i in indexes),
                                 max(highlights[i]['interval'][1] for i in indexes)))
                  for index, indexes in enumerate(groups)]

    def selection_qualifies(highlight, node):
        if not _selection_matches(highlight, node, visible_players):
            return False
        if view_matches is None:
            return True
        speech_start, speech_end = _speech_interval(node)
        start, end = highlight['interval']
        sample = (max(speech_start, start) + min(speech_end, end)) / 2
        return all(view_matches(player, sample) for player in highlight['players'])

    # Only highlights meeting the player requirement may claim a node.
    eligible = {}
    for node in nodes:
        speech = _speech_interval(node)
        for group_index, group_row in enumerate(group_rows):
            options = [index for index in group_row['indexes']
                       if _iou(speech, highlights[index]['interval']) and selection_qualifies(highlights[index], node)]
            if options:
                chosen = max(options, key=lambda i: (_iou(speech, highlights[i]['interval']), -i))
                eligible[node['id'], group_index] = chosen
    group_indexes = _match(nodes, group_rows, lambda node, row: (node['id'], row['index']) in eligible)
    rows = []
    for node, subtitle_index, group_index in zip(nodes, caption_indexes, group_indexes):
        row = {'id': node['id'], 'target_player': node['target_player'], 'caption': 0,
               'subtitle_index': subtitle_index, 'highlight_index': None, 'rendered_player': False,
               'visual_event': 0, 'timing': 0}
        if group_index is not None:
            chosen = eligible[node['id'], group_index]
            highlight = highlights[chosen]
            row['highlight_index'] = chosen
            row['rendered_interval_s'] = list(map(float, highlight['rendered']))
            row['rendered_player'] = True
            row['caption'] = POINTS_PER_CHECK if subtitle_index is not None else 0
            row['timing'] = POINTS_PER_CHECK if _timing_matches(highlight['rendered'], node, tolerance) else 0
            action = highlight['event_start_s']
            view = highlight['event_view']
            low, high = node['event_window_s']
            if (view in node['event_views'] and low <= action <= high
                    and _facts_match(highlight['visual_facts'], node['visual'], aliases)):
                verified = evidence_matches(view, action)
                if type(verified) is not bool:
                    raise ValueError('Source view verification must return an explicit boolean')
                row['visual_event'] = POINTS_PER_CHECK if verified else 0
        row['points'] = row['caption'] + row['visual_event'] + row['timing']
        rows.append(row)

    return {'points': fsum(row['points'] for row in rows), 'maximum_points': POINTS_PER_NODE * len(nodes), 'nodes': rows}
