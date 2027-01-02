"""Offline Shotcut evidence for Sprite. The renderer receives no reference data."""
import copy
import json
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET

import mlt

BACKGROUNDS = {
    '': 'transparent', '#00000000': 'transparent', '0x00000000': 'transparent', '0': 'transparent',
    '#ff000000': 'black', '#000000': 'black', '#000000ff': 'black',
    '0xff000000': 'black', '0x000000': 'black', 'black': 'black',
}
BASELINES = {'transparent': '#00000000', 'black': '#ff000000'}


def baseline(srt, path, background, frame_count):
    mlt.baseline(srt, path, frame_count)
    tree = ET.parse(path)
    burn = next(f for f in tree.findall('./tractor/filter') if mlt.props(f).get('mlt_service') == 'subtitle')
    mlt.prop(burn, 'bgcolour', background)
    tree.write(path, encoding='utf-8', xml_declaration=True)


def inspect(project, submission, frame_count):
    root, facts = mlt.inspect(project, submission, frame_count)
    timeline = next((n for n in root.findall('tractor') if n.get('id') == root.get('producer')),
                    root.findall('tractor')[-1])
    nodes = {node.get('id'): node for node in root if node.get('id')}
    pending, visited, backgrounds = [timeline], set(), []
    while pending:
        node = pending.pop()
        if node in visited:
            continue
        visited.add(node)
        for edge in node.findall('track') + node.findall('entry'):
            pending.append(nodes[edge.get('producer')])
        for filt in node.findall('filter'):
            p = mlt.props(filt)
            if p.get('mlt_service') != 'subtitle' or p.get('disable', '0') == '1':
                continue
            color = p.get('bgcolour', '').strip().lower()
            if color not in BACKGROUNDS:
                raise ValueError('Active subtitle filter background must be black or transparent')
            backgrounds.append(BACKGROUNDS[color])
    facts['subtitle_backgrounds'] = sorted(set(backgrounds))
    return root, facts


def execute(submission, output, frame_count, *, verified_font=True):
    submission, output = Path(submission).resolve(), Path(output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    record = {'status': 'measured', 'structural_pass': False, 'replay_available': False,
              'baselines_generated': []}
    project, srt = submission / 'post/film.mlt', submission / 'subtitles.srt'
    try:
        root, facts = inspect(project, submission, frame_count)
    except (ValueError, ET.ParseError, UnicodeError, subprocess.CalledProcessError, ZeroDivisionError,
            IsADirectoryError, NotADirectoryError) as exc:
        record['reason'] = str(exc)
    else:
        record.update(facts)
    if verified_font and record['structural_pass'] and srt.is_file() and 0 < srt.stat().st_size < 1_000_000:
        try:
            text = srt.read_text(encoding='utf-8-sig')
        except UnicodeError:
            record['baseline_input_error'] = 'Invalid UTF-8 SRT'
        else:
            baseline_failures = {}
            for name, background in BASELINES.items():
                stem = f'baseline_{name}'
                try:
                    baseline(text, output / f'{stem}.mlt', background, frame_count)
                    mlt.run_mlt(output / f'{stem}.mlt', output / f'{stem}.mp4')
                except mlt.MltEnvironmentError as exc:
                    record['environment_error'] = str(exc)
                    break
                except (ValueError, subprocess.CalledProcessError) as exc:
                    baseline_failures[name] = str(exc)
                else:
                    record['baselines_generated'].append(name)
            if baseline_failures:
                record['baseline_failures'] = baseline_failures
    if record['structural_pass'] and 'environment_error' not in record:
        stripped = copy.deepcopy(root)
        for parent in stripped.iter():
            for child in list(parent):
                if child.tag == 'filter' and mlt.props(child).get('mlt_service') == 'subtitle':
                    parent.remove(child)
        if not verified_font:
            # Preserve picture and sound evidence without using a substitute font.
            root = stripped
            record['caption_replay_skipped'] = True
        silent = copy.deepcopy(root)
        for node in silent:
            if node.get('id') in facts['audio_ids']:
                mlt.prop(node, 'set.test_audio', 1)
                mlt.prop(node, 'audio_index', -1)
        failures = {}
        options = {'serial_images': True} if facts.get('serial_image_replay') else {}
        for name, tree in [('replay', root), ('without_subtitles', stripped), ('without_audio', silent)]:
            path = output / f'{name}.mlt'
            ET.ElementTree(tree).write(path, encoding='utf-8', xml_declaration=True)
            try:
                mlt.run_mlt(path, output / f'{name}.mp4', lossless_audio=True, **options)
            except mlt.MltEnvironmentError as exc:
                record['environment_error'] = str(exc)
                break
            except (ValueError, subprocess.CalledProcessError) as exc:
                failures[name] = str(exc)
        record.update(replay_available='replay' not in failures and 'environment_error' not in record,
                      replay_failures=failures)
    (output / 'postproduction.json').write_text(json.dumps(record, indent=2) + '\n', encoding='utf-8')
