"""Use delivered frames between independently reproduced endpoints of stable shots.

The renderer calls this in the offline system Python (Pillow/FFmpeg live there).
An uncertain interval schedules its original 2 Hz samples for native replay.
"""
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
from metrics.media import frame_at, image_error, visible_surfaces


def decode_overview(video, start, duration):
    # Sampling at 30 Hz and 96x64 bounds memory and catches brief cuts between audit times.
    # Normalize VFR to a fixed clock, at the source's minimum required presentation rate.
    args = ['ffmpeg','-nostdin','-v','error','-ss',str(start),'-i',str(video),'-t',str(duration),
            '-vf','fps=30,scale=96:64','-an','-f','rawvideo','-pix_fmt','rgb24','-']
    data = subprocess.run(args, capture_output=True, check=True).stdout
    return np.frombuffer(data, np.uint8).reshape(-1,64,96,3)


def risk_reason(a, b, clip):
    if not a['match'] or not b['match']:
        return 'endpoint_mismatch'
    if not a['mapping'] or a['mapping'] != b['mapping']:
        return 'changed_source_or_camera'
    if not a['hands'] or not a['keys'] or (a['hands'],a['keys']) != (b['hands'],b['keys']):
        return 'uncertain_surface_visibility'
    if len(clip) < 2:
        return 'missing_video_interval'
    # Fingers normally move across neighboring tiles within a stable shot. A broad
    # layout displacement or a sharp local edit needs an independent interior view.
    x = clip.astype(np.int16)
    def tile_errors(delta):
        return np.abs(delta).reshape(len(delta),8,8,8,12,3).mean(axis=(2,4,5))
    if np.max((tile_errors(x-x[:1]) > 40).sum(axis=(1,2))) >= 8:
        return 'layout_change'
    steps = tile_errors(np.diff(x,axis=0))
    if steps.max() > 40:
        return 'abrupt_local_change'
    flat = 0
    for movement in steps.max(axis=(1,2)):
        flat = flat + 1 if movement < .5 else 0
        if flat >= 15:
            return 'possible_freeze'
    return None


def plan(submission, output, spec, grid):
    meta = json.loads((output/'replay.json').read_text()); video = submission/'tutorial.mp4'
    fps, first = meta['fps'], meta['first_frame']; lead = spec['scene_lead_in_seconds']
    def time_of(frame): return (frame-first)/fps-lead
    overview = decode_overview(video, spec['video_lead_in_seconds'],spec['duration_seconds'])
    endpoints = {}; audit = output/'audit'; audit.mkdir(exist_ok=True)
    for item in meta['frames']:
        frame = item['frame']; target = audit/f'delivered-{frame}.png'
        found = frame_at(video,time_of(frame)+spec['video_lead_in_seconds'],target)
        error = image_error(output/item['image'], target) if found else {}
        hands, keys, hand_area, key_area = visible_surfaces(item); mapping = item['source_mapping'] or {}
        endpoints[frame] = dict(match=bool(error) and error['mae']<=.025 and error['rmse']<=.065,
                                hands=hands, keys=keys, hand_pixel_fraction=hand_area, key_pixel_fraction=key_area, mapping=[mapping['scene'],mapping['camera']] if mapping else None)
    additional = []; direct = []; intervals = []
    anchors = sorted(endpoints)
    for left, right in zip(anchors, anchors[1:]):
        inside = [k for k in grid if left<k<right]
        if not inside: continue
        start, end = round(time_of(left)*30), round(time_of(right)*30)
        reason = ('missing_video_interval' if end >= len(overview) else
                  risk_reason(endpoints[left], endpoints[right], overview[start:end+1]))
        if reason: additional.extend(inside)
        else:
            for frame in inside:
                direct.append(dict(frame=frame,time=time_of(frame),presentation_supported=True,
                                   hands_visible=True,visible_keys=endpoints[left]['keys'],
                                   hand_pixel_fraction=endpoints[left]['hand_pixel_fraction'],
                                   key_pixel_fraction=endpoints[left]['key_pixel_fraction'],
                                   evidence='delivered_video_between_verified_views',bounding_frames=[left,right]))
        intervals.append(dict(left=left,right=right,reason=reason or 'stable_delivered_view',interior=len(inside)))
    return dict(anchors=anchors,additional=additional,direct=direct,intervals=intervals,grid_frames=len(grid))


if __name__ == '__main__':
    submission, output, spec, grid = map(Path,sys.argv[1:])
    result = plan(submission,output,json.loads(spec.read_text()),json.loads(grid.read_text()))
    (output/'audit-plan.json').write_text(json.dumps(result))
