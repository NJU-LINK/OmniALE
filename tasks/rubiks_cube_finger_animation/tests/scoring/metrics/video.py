"""Bounded pixel comparisons of actual decoded films and replay anchors."""
from contextlib import ExitStack, contextmanager
from fractions import Fraction
import json
from pathlib import Path
import subprocess

import numpy as np
from PIL import Image
from scipy.ndimage import gaussian_filter

from .audio import decode, compare
from .cube import FPS, FRAME_COUNT
from .subtitles import active_span

from settings import RUBRIC

RULE = RUBRIC["layer1"]["video_measurement"]

WIDTH, HEIGHT, PICTURE, FRAMES = 1280, 720, 616, FRAME_COUNT


def square_pixels(value):
    if value in (None, '0:1', 'N/A'):
        return True
    try:
        # The existing two-pixel anchor border already excludes this rounding.
        ratio = Fraction(value.replace(':', '/'))
        return ratio > 0 and abs(ratio - 1) * WIDTH <= 2
    except (AttributeError, ValueError, ZeroDivisionError):
        return False


def checked_format(path):
    try:
        raw = subprocess.check_output([
            'ffprobe', '-v', 'error', '-select_streams', 'v', '-show_streams', '-show_frames',
            '-show_entries', 'stream=width,height,field_order,sample_aspect_ratio:frame=best_effort_timestamp_time',
            '-of', 'json', str(path)], timeout=90)
        data = json.loads(raw)
        if len(data['streams']) != 1 or len(data['frames']) != FRAMES:
            return False
        v = data['streams'][0]
        pts = [float(f['best_effort_timestamp_time']) for f in data['frames']]
        return ((v['width'], v['height']) == (WIDTH, HEIGHT)
                and v.get('field_order', 'progressive') in ('progressive', 'unknown')
                and square_pixels(v.get('sample_aspect_ratio'))
                and all(abs(t - pts[0] - i / FPS) <= 0.001 for i, t in enumerate(pts)))
    except (KeyError, TypeError, ValueError, subprocess.CalledProcessError):
        return False


@contextmanager
def reader(path, crop=None, frames=FRAMES):
    if crop:
        x,y,w,h = crop
        filters = ['-vf',f'crop={w}:{h}:{x}:{y}']
    else:
        w,h = WIDTH,HEIGHT
        filters=[]
    with subprocess.Popen(['ffmpeg','-v','error','-threads','2','-i',str(path),*filters,'-an',
                          '-frames:v',str(frames),'-threads','1','-pix_fmt','rgb24','-f','rawvideo','-'],
                          stdout=subprocess.PIPE,stderr=subprocess.DEVNULL) as proc:
        def stream():
            for i in range(frames):
                chunk=proc.stdout.read(w*h*3)
                if len(chunk)!=w*h*3:
                    raise ValueError(f'Missing decoded frame {i} of {Path(path).name}')
                yield np.frombuffer(chunk,dtype=np.uint8).reshape(h,w,3)
        try:
            yield stream()
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait(timeout=15)


def tile_max(delta):
    # Local averaging over the entire raster, including right/bottom edges.
    values = np.add.reduceat(np.add.reduceat(delta.sum(axis=2),np.arange(0,delta.shape[0],16),axis=0),
                            np.arange(0,delta.shape[1],16),axis=1)
    counts = np.minimum(16,delta.shape[0]-np.arange(0,delta.shape[0],16))[:,None] * np.minimum(16,delta.shape[1]-np.arange(0,delta.shape[1],16))[None,:] * delta.shape[2]
    return float(np.max(values/counts))


def delta(a,b):
    difference = np.abs(a.astype(np.int16)-b)
    return float(difference.mean()),tile_max(difference)


def panels(film, post):
    result = {'bad_frames':list(range(FRAMES)), 'stripped_blank':False, 'replay_video':False,
              'replay_audio':False, 'panel_outside_caption_failures':[]}
    replay, stripped, silent = (post / f'{name}.mp4' for name in ('replay', 'without_subtitles', 'without_audio'))
    references = [post / f'baseline_{name}.mp4' for name in ('transparent', 'black', 'gui_transparent', 'gui_black', 'composed')]
    crop = (0, PICTURE, WIDTH, HEIGHT-PICTURE)
    if replay.is_file():
        try:
            worst = [0.,0.]
            with reader(film) as submitted, reader(replay) as fresh:
                for source, rendered in zip(submitted, fresh, strict=True):
                    worst = [max(a,b) for a,b in zip(worst,delta(source,rendered))]
            result.update(replay_video=worst[0]<=RULE["maximum_replay_mae"] and worst[1]<=RULE["maximum_replay_tile_error"], replay_video_worst=worst)
        except ValueError as exc:
            result['replay_video_error'] = str(exc)
    if replay.is_file() and silent.is_file():
        try:
            agreement = compare(decode(film),decode(replay))
            silent_peak = float(np.max(np.abs(decode(silent,allow_silent=True))))
            result.update(audio_agreement=agreement, removed_track_peak=silent_peak,
                          replay_audio=agreement['pass'] and silent_peak <= RULE["maximum_muted_peak"])
        except (ValueError,subprocess.CalledProcessError,subprocess.TimeoutExpired) as exc:
            result['replay_audio_error'] = str(exc)
    if all(path.is_file() for path in (replay, stripped, *references)):
        try:
            bad, differences = [], [0., 0.]
            blank = True
            with ExitStack() as stack:
                videos = [stack.enter_context(reader(path, crop)) for path in (film, stripped, *references)]
                for frame, (source, off, *reference_frames) in enumerate(zip(*videos, strict=True)):
                    candidates = [delta(source, reference) for reference in reference_frames]
                    # A single baseline must satisfy both limits for a frame.
                    best = min(candidates, key=lambda error: max(error[0] / RULE['maximum_caption_mae'],
                                                                      error[1] / RULE['maximum_caption_tile_error']))
                    if best[0] > RULE["maximum_caption_mae"] or best[1] > RULE["maximum_caption_tile_error"]:
                        bad.append(frame)
                    differences = list(map(max, differences, best))
                    if float(off.mean()) > RULE["maximum_caption_mae"] or tile_max(off.astype(np.int16)) > RULE["maximum_caption_tile_error"]:
                        blank = False
            result.update(bad_frames=bad, stripped_blank=blank, panel_worst=differences)
        except ValueError as exc:
            result['panel_error'] = str(exc)
    return result


def ssim(a,b):
    x,y = (np.dot(img[..., :3],[.2126,.7152,.0722]).astype(np.float32) for img in (a,b))
    ux,uy = gaussian_filter(x,1.5),gaussian_filter(y,1.5)
    vx,vy = gaussian_filter(x*x,1.5)-ux*ux,gaussian_filter(y*y,1.5)-uy*uy
    cov = gaussian_filter(x*y,1.5)-ux*uy
    return float(np.mean((2*ux*uy+6.5025)*(2*cov+58.5225)/((ux*ux+uy*uy+6.5025)*(vx+vy+58.5225))))


def anchor_plan(views, turns):
    """Sample every visible camera, every edit boundary and every measured turn."""
    if len(views) != FRAMES:
        return []
    counts = {}
    moments = {1, FRAMES // 2, FRAMES}
    moments.update(range(1, FRAMES + 1, 15))
    for index, layers in enumerate(views):
        present = tuple(layer['camera'] for layer in layers)
        for name in set(present):
            counts[name] = counts.get(name, 0) + 1
        previous = () if not index else tuple(layer['camera'] for layer in views[index - 1])
        if present != previous:
            moments.update((max(1, index), index + 1))
    for turn in turns:
        start, stop = active_span(turn)
        moments.add(min(FRAMES, max(1, round(FPS * (start+stop)/2) + 1)))
    cameras = sorted(counts, key=lambda name: (-counts[name], name))
    primary = cameras[0] if cameras else None
    requests = []
    seen = set()
    for frame in sorted(moments):
        for layer in views[frame - 1]:
            key = frame, layer['camera']
            if key not in seen:
                requests.append({'id': len(requests), 'frame': frame, 'camera': layer['camera'],
                                 'occlusion': True, 'on_screen': True})
                seen.add(key)
        # Render the dominant camera at the same sampled instant as the
        # auxiliary camera, even during a cut away from it.
        if primary and views[frame - 1] and any(item['camera'] != primary for item in views[frame-1]):
            if (frame, primary) not in seen:
                requests.append({'id': len(requests), 'frame': frame, 'camera': primary, 'on_screen': False})
                seen.add((frame, primary))
    return requests


def anchor_image(folder, anchor, suffix=''):
    path = folder / f"view_{anchor['id']:04}{suffix}.png"
    try:
        with Image.open(path) as image:
            rgb = image.convert('RGB')
    except OSError as exc:
        # These files belong to a completed verifier job, not the submission.
        raise RuntimeError(f'Cannot read Blender replay evidence: {path.name}') from exc
    if rgb.size != (WIDTH, PICTURE):
        raise ValueError('Unexpected Blender render dimensions')
    return rgb


def layer_roi(image, layers, index):
    x, y, w, h = [round(value) for value in layers[index]['rect']]
    left, top = max(0, x), max(0, y)
    right, bottom = min(WIDTH, x + w), min(PICTURE, y + h)
    if min(right-left, bottom-top) < 16:
        return None
    if w > 3 * WIDTH or h > 3 * PICTURE:
        raise ValueError('Picture crop exceeds replay bounds')
    fill = [slice(top, bottom), slice(left, right)]
    shown = np.ones((bottom - top, right - left), dtype=bool)
    for layer in layers[index + 1:]:
        ox, oy, ow, oh = [round(value) for value in layer['rect']]
        l, r = max(ox-2, left), min(ox+ow+2, right)
        t, b = max(oy-2, top), min(oy+oh+2, bottom)
        if l < r and t < b:
            shown[t-top:b-top, l-left:r-left] = False
    # Ignore subpixel rounding and chroma interpolation at the picture edge.
    shown[[0, 1, -2, -1], :] = False
    shown[:, [0, 1, -2, -1]] = False
    if np.count_nonzero(shown) < 256:
        return None
    expected = np.asarray(image.resize((w,h), Image.Resampling.BILINEAR))[top-y:bottom-y, left-x:right-x]
    return expected, tuple(fill), shown


def region_difference(expected, actual, mask):
    error = float(np.abs(expected[mask].astype(np.int16)-actual[mask]).mean())
    # Equalize excluded pixels before SSIM to keep the occluding inset from
    # counting against the source underneath it.
    actual = np.where(mask[...,None], actual, expected)
    return {'mae': error, 'ssim': ssim(expected, actual)}


def multiview_windows(views, turns, distinct):
    windows = []
    for turn in turns:
        token = turn.get('token')
        if token not in ('u', "u'", "y'") or turn['faults']:
            continue
        start, stop = active_span(turn)
        begin = max(0, round(start * FPS))
        end = min(len(views), max(begin + 1, round(stop * FPS)))
        shown = sum(any(layer['camera'] in distinct for layer in frame) for frame in views[begin:end])
        windows.append({'token': token, 'start_s': start, 'stop_s': stop, 'distinct_frames': shown,
                        'covered': end > begin and shown >= min(3, end - begin)})
    return windows


def distinct_camera_poses(ap, bp):
    return ap is not None and bp is not None and not np.allclose(ap, bp, atol=RULE['camera_pose_atol'])


def anchor_matches(comparisons, cameras, key):
    by_camera = {}
    for row in comparisons:
        match = row[key]
        if not (match['mae'] <= RULE['maximum_anchor_mae'] and match['ssim'] >= RULE['minimum_anchor_ssim']):
            return False
        by_camera.setdefault(row['camera'], []).append(match['ssim'])
    # Keep occasional compression/sampling variation from vetoing a camera.
    # Each camera still needs strong typical agreement and a floor on every anchor.
    return bool(by_camera and by_camera.keys() == cameras and all(
        np.median(values) >= RULE['minimum_camera_median_anchor_ssim'] for values in by_camera.values()))


def anchors(film, replay, blender, plan, views, turns, layout, poses):
    result = {'anchors': [], 'show_hide': [], 'same_source': False, 'post_same_source': False,
              'visibility': False, 'multiview': False, 'distinct_cameras': [], 'layout': layout, 'key_windows': []}
    if not plan or not replay.is_file():
        return result
    entries = {(row['frame'], row['camera']): row for row in plan}
    frames = {f for f, _ in entries}
    counts = {name: sum(any(item['camera'] == name for item in layers) for layers in views) for _, name in entries}
    main = max(sorted(counts), key=counts.get)
    distinct = set()
    try:
        with reader(film, (0, 0, WIDTH, PICTURE), frames=max(frames)) as submitted, \
             reader(replay, (0, 0, WIDTH, PICTURE), frames=max(frames)) as rendered:
            for frame, (picture, post) in enumerate(zip(submitted, rendered, strict=True), 1):
                if frame not in frames:
                    continue
                layers = views[frame - 1]
                primary = anchor_image(blender, entries[frame, main]) if (frame, main) in entries else None
                for index, layer in enumerate(layers):
                    name = layer['camera']
                    anchor = entries[frame, name]
                    native = anchor_image(blender, anchor)
                    roi = layer_roi(native, layers, index)
                    if roi is None:
                        continue
                    expected, slc, shown = roi
                    actual = region_difference(expected, picture[slc], shown)
                    replay_check = region_difference(expected, post[slc], shown)
                    result['anchors'].append({'frame': frame, 'camera': name, 'film': actual, 'replay': replay_check})
                    hidden = layer_roi(anchor_image(blender, anchor, '_hidden'), layers, index)[0]
                    changed = np.max(np.abs(expected.astype(np.int16)-hidden), axis=2)
                    detected = float(np.mean(changed[shown] >= RULE["minimum_motion_pixel_change"]))
                    result['show_hide'].append({'frame': frame, 'camera': name, 'fraction': detected})
                    if name != main and primary is not None:
                        ap = poses.get(name, {}).get(str(frame), poses.get(name, {}).get(frame))
                        bp = poses.get(main, {}).get(str(frame), poses.get(main, {}).get(frame))
                        alternate = layer_roi(primary, layers, index)[0]
                        difference = region_difference(expected, alternate, shown)
                        pose_distinct = distinct_camera_poses(ap, bp)
                        if pose_distinct and detected >= RULE["minimum_visible_motion_fraction"] and difference['mae'] >= RULE['minimum_distinct_view_mae'] and difference['ssim'] < RULE['maximum_distinct_view_ssim_exclusive']:
                            distinct.add(name)
    except (ValueError, KeyError) as exc:
        return result | {'reason': str(exc)}
    comparisons = result['anchors']
    visible = result['show_hide']
    visible_cameras = {row['camera'] for row in visible if row['fraction'] >= RULE["minimum_visible_motion_fraction"]}
    cameras = set(counts)
    result.update(same_source=anchor_matches(comparisons, cameras, 'film'),
                  post_same_source=anchor_matches(comparisons, cameras, 'replay'),
                  visibility=visible_cameras == set(counts) and bool(counts), distinct_cameras=sorted(distinct))
    # Show both kinds of movement from a genuinely different teaching angle.
    result['key_windows'] = multiview_windows(views, turns, distinct)
    covered = {window['token'] for window in result['key_windows'] if window['covered']}
    composed = ((layout == 'cuts' and any(layers and layers[-1]['camera'] in distinct and
                                         len(layers) == 1 for layers in views)) or
                (layout == 'pip' and any(len({item['camera'] for item in layers}) >= 2 and
                                       any(item['camera'] in distinct for item in layers) for layers in views)))
    result['multiview'] = bool(distinct and composed and "y'" in covered
                               and covered.intersection(('u', "u'"))
                               and result['same_source'] and result['post_same_source'])
    return result
