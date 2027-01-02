"""Verify the sealed Blender evidence and compare independent project replay."""
import math
from pathlib import Path
import subprocess

import numpy as np
from PIL import Image

from common import manifest, read, sha
from . import media


def extraction_error(reason):
    return {'status': 'extraction_error', 'reason': reason}


def sealed_files(evidence, submission):
    record = read(evidence / 'manifest.json')
    if record['status'] != 'extracted' or record['sealed_unchanged'] is not True:
        raise ValueError('Unfinished extraction or changed seal')
    rows = record['sealed_files']
    files = {row['path']: row['sha256'] for row in rows}
    if len(files) != len(rows) or files != manifest(submission):
        raise ValueError('Sealed submission hashes differ from current files')
    return files


def probe_plan(sampled, rule):
    """Keep the six original probes. Preselect alternatives within each time third."""
    mid = len(sampled) // 2
    groups = ((sampled[0],), (sampled[mid],), (sampled[-1],))
    if len(sampled) >= 6:
        groups = (sampled[:2], sampled[mid-1:mid+1], sampled[-2:])
    primary = {f for group in groups for f in group}
    count = rule['frame_end'] - rule['frame_start'] + 1
    reserve = []
    for i in range(3):
        available = [f for f in sampled if f not in primary and 3 * f // count == i]
        picks = []
        for numerator in (3 * i + 1, 3 * i + 2):
            if available:
                frame = min(available, key=lambda f: abs(9 * f - numerator * count))
                available.remove(frame)
                picks.append(frame)
        reserve.append(sorted(picks))
    return {'groups': [list(group) for group in groups], 'reserve': reserve,
            'delta': rule['ablation_pixel_delta'], 'fraction': rule['minimum_changed_pixel_fraction']}


def contribution(evidence, sampled, rule, intervention=None):
    plan = probe_plan(sampled, rule)
    groups = plan['groups']
    required = {f for group in groups for f in group}
    paths = list((evidence / 'intervention').glob('*.png'))
    rendered = {int(path.stem): path for path in paths}
    extra = set(rendered) - required
    if (len(rendered) != len(paths) or len(required) < 3 or not required.issubset(rendered)
            or extra - {f for group in plan['reserve'] for f in group}
            or (extra and intervention is None)):
        raise ValueError('Missing or unexpected Blender ablation frames')
    if intervention is not None:
        bound = {row['frame']: row for row in intervention}
        if (len(bound) != len(intervention) or bound.keys() != rendered.keys()
                or any(not isinstance(row.get('hidden'), list)
                       or not all(isinstance(name, str) and name for name in row['hidden'])
                       or len(set(row['hidden'])) != len(row['hidden']) for row in intervention)
                or any(sha(path) != bound[f]['sha256'] for f, path in rendered.items())):
            raise ValueError('Unbound Blender ablation evidence')
    rows = []
    for frame, path in sorted(rendered.items()):
        with Image.open(evidence / 'frames' / path.name) as baseline, Image.open(path) as hidden:
            a = np.asarray(baseline.convert('RGB'), dtype=np.float32)
            b = np.asarray(hidden.convert('RGB'), dtype=np.float32)
        difference = np.abs(a - b).mean(axis=2)
        rows.append({'frame': frame, 'mean_error': float(difference.mean()),
                     'hidden': bound[frame]['hidden'] if intervention is not None else None,
                     'changed_pixel_fraction': float(np.mean(difference > rule['ablation_pixel_delta']))})
    threshold = rule['minimum_changed_pixel_fraction']
    visible = {row['frame'] for row in rows if row['changed_pixel_fraction'] >= threshold and row['hidden'] != []}
    missed = [i for i, group in enumerate(groups) if not visible.intersection(group)]
    if intervention is not None and any(not set(plan['reserve'][i]).issubset(extra) for i in missed):
        raise ValueError('Missing supplemental Blender ablation evidence')
    return {'rows': rows, 'minimum_changed_pixel_fraction': threshold,
            'sample_groups': groups, 'reserve_groups': plan['reserve'], 'missed_groups': missed,
            'visible_native_contribution': not missed}


def corroborate(native, evidence, rows, load_pair, rule):
    """Only recover missed sections through film-matched, independently rendered evidence."""
    matched = {r['frame'] for r in rows if r['passed']}
    seen = {r['frame']: r['changed_pixel_fraction'] for r in native['rows'] if r['hidden']}
    threshold, delta = rule['minimum_changed_pixel_fraction'], rule['ablation_pixel_delta']
    recovered = []
    for i in native['missed_groups']:
        primary, reserve = native['sample_groups'][i], native['reserve_groups'][i]
        witnesses = [f for f in reserve if f in matched and seen.get(f, 0) >= threshold]
        if witnesses:
            recovered.append({'section': i, 'additional_visible_frames': witnesses})
            continue
        # A small moving subject can occupy different pixels in different frames.
        # Count only motion also present in the film that vanishes with the cast.
        frames = sorted(f for f in primary + reserve if f in matched and seen.get(f, 0) > 0)
        if len(frames) < 2:
            continue
        previous = None
        covered = None
        for frame in frames:
            film, normal = load_pair(frame)
            with Image.open(evidence / 'intervention' / f'{frame:04d}.png') as image:
                hidden = np.asarray(image.convert('RGB'), dtype=np.float32)
            mask = np.abs(normal - hidden).mean(axis=2) > delta
            if previous is not None:
                last_film, last_normal, last_hidden, last_mask = previous
                motion = ((mask | last_mask) & (np.abs(normal - last_normal).mean(axis=2) > delta)
                          & (np.abs(film - last_film).mean(axis=2) > delta)
                          & (np.abs(hidden - last_hidden).mean(axis=2) <= delta))
                covered = motion if covered is None else (covered | motion)
            previous = film, normal, hidden, mask
        fraction = float(covered.mean())
        if fraction >= threshold:
            recovered.append({'section': i, 'motion_frames': frames, 'moving_pixel_fraction': fraction})
    native['corroboration'] = recovered
    native['visible_native_contribution'] = len(recovered) == len(native['missed_groups'])


def compare_picture(frame, actual, rendered, rule):
    difference = np.asarray(actual, dtype=np.float32) - np.asarray(rendered, dtype=np.float32)
    error = np.abs(difference).mean(axis=2)
    tiles = error[:528, :1280].reshape(33, 16, 80, 16).mean(axis=(1, 3))
    bottom_tiles = error[520:536, :1280].reshape(1, 16, 80, 16).mean(axis=(1, 3))
    mean, tile = float(error.mean()), float(max(tiles.max(), bottom_tiles.max()))
    return {'frame': frame, 'mean_error': mean, 'max_tile_error': tile, 'signed_mean': float(difference.mean()),
            'passed': mean <= rule['video_mean_error'] and tile <= rule['video_tile_error']}


def direct_section_match(rows):
    # One coincidentally held pose is insufficient for a whole section.
    return bool(rows) and 2 * sum(row['passed'] is True for row in rows) >= len(rows)


def motion_confirmation(rows, load_pair, rule):
    """Corroborate source at fixed times. Never change the raw replay verdict."""
    third = len(rows) // 3
    if third < 2:
        return {'verified': False, 'reason': 'Too few samples for motion comparison'}
    # One small additive brightness difference for the entire film. Do not
    # fit individual frames, channels, crops, gain or timing.
    bias = float(np.median([row['signed_mean'] for row in rows]))
    result = {'verified': False, 'brightness_offset': bias, 'sections': []}
    if not math.isfinite(bias) or abs(bias) > rule['video_mean_error']:
        return result
    for section in (rows[:third], rows[third:2*third], rows[2*third:]):
        if direct_section_match(section):
            result['sections'].append({'direct_frames': [r['frame'] for r in section if r['passed']]})
            continue
        previous = witness = None
        for row in section:
            frame = row['frame']
            film, render = load_pair(frame)
            adjusted = compare_picture(frame, film, render + bias, rule)
            if not adjusted['passed']:
                previous = None
                continue
            if previous is not None:
                last, old_film, old_render = previous
                df, dr = film - old_film, render - old_render
                # Held frames and uniform flashes provide no spatial motion.
                change = min(float(np.abs(delta - delta.mean(axis=(0, 1))).mean())
                             for delta in (df, dr))
                if change > rule['video_mean_error']:
                    motion = compare_picture(frame, df, dr, rule)
                    if motion['passed']:
                        witness = {'adjacent_frames': [last, adjusted],
                                   'minimum_change': change, 'motion': motion}
                        break
            previous = adjusted, film, render
        result['sections'].append(witness)
    result['verified'] = all(result['sections'])
    return result


def evaluate(evidence, film, policy, frames):
    evidence, film = Path(evidence), Path(film)
    try:
        seal = sealed_files(evidence, film.parent)['scene.blend']
        raw = read(evidence / 'project.json')
        if seal != raw['project_sha256']:
            raise ValueError('Project and sealed hash differ')
        if raw['status'] == 'invalid_project':
            return {'status': 'measured', 'editable_pass': False, 'reason': raw['reason']}
        rule = policy['project_rule']
        settings = raw['original_settings']
        fps = settings['fps'] / settings['fps_base'] if settings['fps_base'] > 0 else 0
        timebase = math.isclose(fps, rule['fps'], rel_tol=0, abs_tol=1e-6) and (
            settings['frame_start'], settings['frame_end']) == (rule['frame_start'], rule['frame_end'])
        width, height, percent = settings['resolution']
        resolution = percent > 0 and (width * percent // 100, height * percent // 100) == (1280, 536)
        timebase = timebase and resolution
        editable = bool(raw['has_camera'] and raw['dependency_pass'])
        varying = set(raw['observed_varying_rigs']) & {rig['name'] for rig in raw['rigs'] if rig['bones'] > 0}
        animated_skin = len(varying) >= rule['minimum_varying_rigs'] and raw['rigged_meshes'] >= rule['minimum_rigged_meshes']
        compositor_clear = raw['compositor_image_nodes'] == rule['compositor_image_nodes']
        result = {'status': 'measured', 'editable_pass': editable, 'timebase_pass': timebase,
                  'native_resolution_pass': resolution, 'original_settings': settings, 'project_sha256': seal, 'animated_skin_pass': animated_skin,
                  'varying_rig_count': len(varying), 'rigged_mesh_count': raw['rigged_meshes'],
                  'compositor_clear': compositor_clear, 'screen_media_flags': raw['screen_media_flags'],
                  'scene_sources': raw.get('scene_sources', {}), 'isolated_sounds': raw.get('isolated_sounds', []),
                  'envelope_meshes': raw.get('envelope_meshes', []),
                  'articulated_meshes': raw.get('articulated_meshes', []),
                  'grounding_pass': False}
        if not (editable and timebase and animated_skin and compositor_clear and not raw['screen_media_flags']):
            return result
        expected = {int(path.stem): path for path in (evidence / 'frames').glob('*.png')}
        bound = {row['frame']: row['sha256'] for row in raw['renders']}
        if len(raw['renders']) != len(bound) or set(expected) != set(bound) or set(expected) != set(frames) or any(
                sha(path) != bound[frame] for frame, path in expected.items()):
            raise ValueError('Rendered frames not exactly bound to extractor output')
        native = contribution(evidence, frames, rule, raw.get('intervention'))
        result.update(native=native, grounding_pass=native['visible_native_contribution'])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return extraction_error(str(exc))
    if not result['grounding_pass'] and not raw.get('intervention'):
        return result
    actual = media.picture_frames(film, frames)

    def load_pair(frame):
        with Image.open(expected[frame]) as image:
            return np.asarray(actual[frame], dtype=np.float32), np.asarray(image.convert('RGB'), dtype=np.float32)

    rows = [compare_picture(frame, *load_pair(frame), rule) for frame in frames]
    if not result['grounding_pass']:
        corroborate(native, evidence, rows, load_pair, rule)
        result['grounding_pass'] = native['visible_native_contribution']
        if not result['grounding_pass']:
            return result
    replay = {'passed': all(row['passed'] for row in rows), 'rows': rows}
    if not replay['passed']:
        replay['motion_confirmation'] = motion_confirmation(rows, load_pair, rule)
    result['video_replay'] = replay
    mixed = evidence / 'project_audio.wav'
    if result['isolated_sounds']:
        result['audio_replay'] = {'passed': False, 'reason': 'Nonportable sound dependencies isolated'}
    elif mixed.is_file():
        try:
            metric = media.score_audio(film, mixed, policy['identity_limits'])
        except subprocess.CalledProcessError:
            result['audio_replay'] = {'passed': False, 'reason': 'Undecodable audio replay'}
        else:
            result['audio_replay'] = {'passed': metric['identity_pass'] and metric['sync_pass'], 'metrics': metric}
    else:
        result['audio_replay'] = {'passed': False, 'reason': 'No independently mixed scene audio'}
    return result
