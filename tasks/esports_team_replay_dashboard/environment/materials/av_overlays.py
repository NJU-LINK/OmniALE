"""Render KPL commentary facts and player borders from the submitted JSON."""

import argparse
from decimal import Decimal, ROUND_CEILING
from functools import lru_cache
from itertools import combinations
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unicodedata import east_asian_width


MATERIALS = Path(__file__).resolve().parent
TASK_ID_ALIASES = {
    'coach-review': 'esports_team_replay_dashboard',
    'mid-duel': 'mid_lane_duel_analysis',
}
PLAYERS = {
    'esports_team_replay_dashboard': ('xuanran', 'zhongyi', 'changsheng', 'yinuo', 'dashuai'),
    'mid_lane_duel_analysis': ('changsheng', 'xiangyu'),
    'coach-review': ('xuanran', 'zhongyi', 'changsheng', 'yinuo', 'dashuai'),
    'mid-duel': ('changsheng', 'xiangyu'),
}
REFERENCE_DURATIONS = {
    'esports_team_replay_dashboard': Decimal('1023.622563'),
    'mid_lane_duel_analysis': Decimal('951.515215'),
    'coach-review': Decimal('1023.622563'),
    'mid-duel': Decimal('951.515215'),
}


def canonical_task_id(task_id):
    return TASK_ID_ALIASES.get(task_id, task_id)
CENTISECOND = Decimal('0.01')
ENTITY_FIELDS = ('actor', 'target', 'via', 'location', 'when_without')
REQUIRED_FACT = {'actor', 'predicate', 'polarity', 'mode'}
OPTIONAL_FACT = {'target', 'via', 'location', 'timing', 'position', 'when_without'}


def read_json(path):
    def reject_constant(value):
        raise ValueError(f'Nonfinite JSON constant: {value}')

    def unique_object(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError(f'Duplicate JSON key: {key}')
            result[key] = value
        return result

    return json.loads(Path(path).read_text(encoding='utf-8-sig'), parse_float=Decimal,
                      parse_constant=reject_constant, object_pairs_hook=unique_object)


@lru_cache(maxsize=1)
def vocabulary():
    return read_json(MATERIALS / 'game-vocabulary.json')


def fields(value, required, label, optional=()):
    if type(value) is not dict or not required <= value.keys() <= required | set(optional):
        raise ValueError(f'{label}: invalid object fields')


def time_value(value, label):
    if type(value) not in (int, Decimal) or not Decimal(value).is_finite() or value < 0:
        raise ValueError(f'{label}: expected a finite nonnegative time')
    return Decimal(value)


def ass_boundary(value):
    """ASS has centisecond precision. Keep the first display time at or after the cue."""
    return time_value(value, 'ASS timestamp').quantize(CENTISECOND, rounding=ROUND_CEILING)


def overlap(start, end, other_start, other_end):
    return max(Decimal(0), min(end, other_end) - max(start, other_start))


def check_interval(row, duration, label):
    start = time_value(row['start_s'], label)
    end = time_value(row['end_s'], label)
    if not start < end <= duration or ass_boundary(start) >= ass_boundary(end):
        raise ValueError(f'{label}: empty or out-of-range interval')
    row['start_s'], row['end_s'] = start, end


def check_rect(rect, width, height, label):
    fields(rect, {'x', 'y', 'width', 'height'}, label)
    if any(type(value) is not int for value in rect.values()):
        raise ValueError(f'{label}: rectangle entries must be integers')
    x, y, w, h = (rect[key] for key in ('x', 'y', 'width', 'height'))
    if not (0 <= x < x+w <= width and 0 <= y < y+h <= height):
        raise ValueError(f'{label}: rectangle must have positive area inside the frame')


def _intersects(a, b):
    return (a['x'] < b['x'] + b['width'] and b['x'] < a['x'] + a['width']
            and a['y'] < b['y'] + b['height'] and b['y'] < a['y'] + a['height'])


def validate_facts(facts, label, *, visual=False):
    lexicon = vocabulary()
    if type(facts) is not list or not facts:
        raise ValueError(f'{label}: expected a nonempty fact list')
    for index, fact in enumerate(facts):
        name = f'{label}[{index}]'
        fields(fact, REQUIRED_FACT, name, OPTIONAL_FACT)
        if any(type(fact[key]) is not str or fact[key] not in lexicon[values]
               for key, values in [('predicate', 'predicates'), ('mode', 'modes'), ('polarity', 'polarities')]):
            raise ValueError(f'{name}: unknown action, mode, or polarity')
        if visual and fact['mode'] == 'counterfactual':
            raise ValueError(f'{name}: visual evidence cannot be counterfactual')
        if ('when_without' in fact) != (fact['mode'] == 'counterfactual'):
            raise ValueError(f'{name}: counterfactuals require when_without')
        for key in ('timing', 'position'):
            if key in fact and (type(fact[key]) is not str or fact[key] not in lexicon[key]):
                raise ValueError(f'{name}: unknown {key}')
        for key in ENTITY_FIELDS:
            if key in fact:
                entity = fact[key]
                fields(entity, {'kind', 'id'}, f'{name}.{key}')
                kind, identifier = entity['kind'], entity['id']
                if (type(kind) is not str or type(identifier) is not str
                        or identifier not in lexicon['entities'].get(kind, {})):
                    raise ValueError(f'{name}.{key}: unknown entity')
        if fact in facts[:index]:
            raise ValueError(f'{name}: duplicate fact')


def load_commentary(path, task_id, duration, width, height):
    """Validate the public contract and return the parsed playback schedule."""
    data = read_json(path)
    duration = time_value(Decimal(str(duration)), 'video duration')
    fields(data, {'schema_version', 'task_id', 'view_rects', 'caption_rect', 'subtitles', 'highlights'},
           'commentary')
    expected_id = canonical_task_id(task_id)
    submitted_id = canonical_task_id(data['task_id'])
    if data['schema_version'] != '2.0' or submitted_id != expected_id or expected_id not in PLAYERS:
        raise ValueError('Wrong commentary schema version or task_id')
    data['task_id'] = expected_id
    players = set(PLAYERS[expected_id])
    fields(data['view_rects'], players, 'view_rects')
    rects = {'caption_rect': data['caption_rect'], **data['view_rects']}
    for name, rect in rects.items():
        check_rect(rect, width, height, name)
        if name == 'caption_rect' and (rect['width'] < 300 or rect['height'] < 52):
            raise ValueError('caption_rect must be at least 300 by 52 pixels')
        if name != 'caption_rect' and (rect['width'] <= 12 or rect['height'] <= 12):
            raise ValueError(f'{name}: the window must be larger than the border')
    for (a_name, a), (b_name, b) in combinations(rects.items(), 2):
        if _intersects(a, b):
            raise ValueError(f'{a_name} intersects {b_name}')
    subtitles, highlights = data['subtitles'], data['highlights']
    if type(subtitles) is not list or type(highlights) is not list:
        raise ValueError('subtitles and highlights must be arrays')
    previous = Decimal(0)
    for index, row in enumerate(subtitles):
        label = f'subtitles[{index}]'
        fields(row, {'start_s', 'end_s', 'facts'}, label)
        check_interval(row, duration, label)
        if row['start_s'] < previous:
            raise ValueError(f'{label}: captions must be chronological and nonoverlapping')
        previous = row['end_s']
        validate_facts(row['facts'], label)
        _caption_lines(row['facts'], data['caption_rect'])
    for index, row in enumerate(highlights):
        label = f'highlights[{index}]'
        fields(row, {'start_s', 'end_s', 'players', 'subtitle_index', 'event_view',
                     'event_start_s', 'visual_facts'}, label)
        check_interval(row, duration, label)
        declared = row['players']
        if (type(declared) is not list or not declared
                or any(type(player) is not str or player not in players for player in declared)
                or len(set(declared)) != len(declared)):
            raise ValueError(f'{label}: invalid player set')
        if type(row['event_view']) is not str or row['event_view'] not in players:
            raise ValueError(f'{label}: invalid event_view')
        row['event_start_s'] = time_value(row['event_start_s'], label)
        if row['event_start_s'] >= duration:
            raise ValueError(f'{label}: action is outside the video')
        subtitle_index = row['subtitle_index']
        if type(subtitle_index) is not int or not 0 <= subtitle_index < len(subtitles):
            raise ValueError(f'{label}: subtitle_index is outside subtitles')
        subtitle = subtitles[subtitle_index]
        if not overlap(row['start_s'], row['end_s'], subtitle['start_s'], subtitle['end_s']):
            raise ValueError(f'{label}: highlight and associated subtitle must overlap')
        validate_facts(row['visual_facts'], label, visual=True)
    return data


def _entity_name(entry):
    return vocabulary()['entities'][entry['kind']][entry['id']]


def render_fact(fact):
    """Turn one typed fact into the Chinese sentence that appears on screen."""
    lexicon = vocabulary()
    names = {key: _entity_name(fact[key]) for key in ENTITY_FIELDS if key in fact}
    actor = names['actor']
    target = names.get('target', '')
    predicate = fact['predicate']
    action, with_target = lexicon['predicates'][predicate]
    if target:
        action = with_target.format(target=target)
    if fact.get('timing'):
        action = lexicon['timing'][fact['timing']] + action
    negative = fact['polarity'] == 'negated'
    location = '在' + names['location'] if 'location' in names else ''
    via = ('靠' if predicate == 'heal' else '用') + names['via'] if 'via' in names else ''
    position = lexicon['position'].get(fact.get('position'), '')
    subject = actor + location + via + position
    if fact['mode'] == 'counterfactual':
        condition = names['when_without']
        modal = '就无法' if negative else '就会'
        return f'若没有{condition}，{subject}{modal}{action}'
    tried = '尝试' if fact['mode'] == 'attempted' else ''
    return subject + ('未' if negative else '') + tried + action


def _caption_lines(facts, rect):
    text = '，'.join(render_fact(fact) for fact in facts)
    # Use explicit line breaks and keep actual text inside the reserved box.
    lines = []
    width = rect['width'] - 20
    height = rect['height'] - 12
    for size in range(min(38, int(height / 1.45)), 19, -1):
        line = ''
        used = 0
        lines = []
        for char in text:
            cell = size if east_asian_width(char) in 'WFA' else size * 0.65
            if used + cell > width and line:
                lines.append(line)
                line, used = '', 0
            line += char
            used += cell
        lines.append(line)
        if len(lines) * size * 1.35 <= height:
            return size, lines
    raise ValueError('Chinese caption does not fit caption_rect at a readable size')


def _ass_clock(value):
    ticks = int(ass_boundary(value) * 100)
    hours, ticks = divmod(ticks, 360000)
    minutes, ticks = divmod(ticks, 6000)
    seconds, hundredths = divmod(ticks, 100)
    return f'{hours}:{minutes:02d}:{seconds:02d}.{hundredths:02d}'


def ass_event(start, end, style, payload, *, layer=0):
    return f'Dialogue: {layer},{_ass_clock(start)},{_ass_clock(end)},{style},,0,0,0,,{payload}'


def ass_lines(data, width, height, *, font='Noto Sans CJK SC'):
    if not font or any(char in font for char in ',\r\n'):
        raise ValueError('Invalid ASS font family')
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,{font},36,&H00FFFFFF,&H00FFFFFF,&H00100802,&H70100802,-1,0,0,0,100,100,0,0,1,2,0,5,0,0,0,1
Style: Border,{font},36,&H0024D9FF,&H0024D9FF,&H0024D9FF,&H0024D9FF,0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"""
    events = []
    rect = data['caption_rect']
    x, y, w, h = (rect[key] for key in ('x', 'y', 'width', 'height'))
    for subtitle in data['subtitles']:
        size, lines = _caption_lines(subtitle['facts'], rect)
        tags = (rf'{{\an5\q2\fs{size}\pos({x+w//2},{y+h//2})'
                rf'\clip({x},{y},{x+w},{y+h})}}')
        events.append(ass_event(subtitle['start_s'], subtitle['end_s'], 'Caption',
                                tags + r'\N'.join(lines), layer=1))
    for player, intervals in player_intervals(data).items():
        rect = data['view_rects'][player]
        x, y, w, h = (rect[key] for key in ('x', 'y', 'width', 'height'))
        t = 6
        # Four inward rails cannot obscure a neighboring window.
        polygon = (f'm 0 0 l {w} 0 {w} {t} 0 {t} '
                   f'm 0 {h-t} l {w} {h-t} {w} {h} 0 {h} '
                   f'm 0 {t} l {t} {t} {t} {h-t} 0 {h-t} '
                   f'm {w-t} {t} l {w} {t} {w} {h-t} {w-t} {h-t}')
        drawing = rf'{{\an7\pos({x},{y})\p1}}{polygon}'
        for start, end in intervals:
            events.append(ass_event(start, end, 'Border', drawing))
    return header, events


def player_intervals(data):
    """Union all touching rendered intervals for each player."""
    result = {player: [] for player in data['view_rects']}
    for row in data['highlights']:
        start, end = ass_boundary(row['start_s']), ass_boundary(row['end_s'])
        for player in row['players']:
            result[player].append((start, end))
    for player, intervals in result.items():
        merged = []
        for start, end in sorted(intervals):
            if merged and start <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(merged[-1][1], end))
            else:
                merged.append((start, end))
        result[player] = merged
    return result


def write_ass(data, width, height, output, *, font='Noto Sans CJK SC'):
    header, events = ass_lines(data, width, height, font=font)
    Path(output).write_text('\n'.join([header, *events]) + '\n', encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', required=True, type=Path)
    parser.add_argument('--commentary', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--ffmpeg', default='ffmpeg')
    parser.add_argument('--ffprobe', default='ffprobe')
    parser.add_argument('--font', default='Noto Sans CJK SC')
    args = parser.parse_args()
    base, output = args.base.resolve(), args.output.resolve()
    ffmpeg = Path(args.ffmpeg).resolve() if Path(args.ffmpeg).is_file() else args.ffmpeg
    if base == output or output == args.commentary.resolve():
        parser.error('Output cannot overwrite an input file')
    source = subprocess.check_output(
        [args.ffprobe, '-v', 'error', '-show_streams', '-show_format', '-of', 'json', str(base)])
    probe = json.loads(source)
    video = next(stream for stream in probe['streams'] if stream['codec_type'] == 'video')
    width, height = video['width'], video['height']
    commentary = read_json(args.commentary)
    task_id = commentary.get('task_id')
    if task_id not in REFERENCE_DURATIONS:
        parser.error('Unknown commentary task_id')
    data = load_commentary(args.commentary, task_id, REFERENCE_DURATIONS[task_id], width, height)
    with TemporaryDirectory() as folder:
        write_ass(data, width, height, Path(folder) / 'overlays.ass', font=args.font)
        subprocess.run([ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin', '-n',
                        '-i', str(base), '-map', '0:v:0', '-map', '0:a:0',
                        '-vf', 'ass=overlays.ass', '-c:v', 'libx264', '-preset', 'fast',
                        '-crf', '19', '-c:a', 'copy', '-fps_mode', 'passthrough',
                        '-movflags', '+faststart', str(output)], check=True, cwd=folder)


if __name__ == '__main__':
    main()
