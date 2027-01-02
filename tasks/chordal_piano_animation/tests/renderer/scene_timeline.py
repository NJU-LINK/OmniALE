"""Observe native VSE scene evaluation; do not guess strip time transforms."""
from contextlib import contextmanager
import math

import bpy


class SceneMappingError(RuntimeError):
    """An evaluator limitation, never a content-based zero score."""


def has_visual_strips(scene):
    return bool(scene.render.use_sequencer and scene.sequence_editor and
                any(s.type != 'SOUND' for s in scene.sequence_editor.strips))


def performance_scenes():
    required = {'hands_mesh', *(f'key_{p:03d}' for p in range(21, 109))}
    return [scene for scene in bpy.data.scenes if required <= set(scene.objects.keys())]


def invalidate_sequences():
    # Re-renders after changing object visibility/colors must not reuse an old
    # scene-strip image. Invalidate source strips too, including nested scenes.
    for scene in bpy.data.scenes:
        if scene.sequence_editor:
            for strip in scene.sequence_editor.strips_all:
                if strip.type != 'SOUND':
                    strip.invalidate_cache('RAW')


@contextmanager
def observe_scenes(candidates):
    events = []
    names = {scene.name for scene in candidates}
    def capture(scene, *args):
        if scene.name in names:
            events.append({'scene': scene.name, 'source_frame': float(scene.frame_current_final),
                           'camera': scene.camera.name if scene.camera else None})
    bpy.app.handlers.render_pre.append(capture)
    try:
        yield events
    finally:
        bpy.app.handlers.render_pre.remove(capture)


def source_mappings(events):
    distinct = {(row['scene'], row['source_frame'], row['camera']) for row in events}
    return [{'scene': scene, 'source_frame': frame, 'camera': camera}
            for scene, frame, camera in sorted(distinct, key=lambda row: (row[0], row[1], row[2] or ''))]


def select_geometry_mapping(sources, previous=None, step=1):
    if previous is None:
        return sources[0] if sources else None
    expected = previous['source_frame'] + step
    return min(sources, default=None, key=lambda row: (
        row['scene'] != previous['scene'], abs(row['source_frame'] - expected),
        row['camera'] != previous['camera']))


def set_scene_frame(scene, frame):
    bpy.context.window.scene = scene
    whole = math.floor(frame)
    scene.frame_set(whole, subframe=frame-whole)


def resolve_timeline(root, frames, *, overlap_sources=None):
    """A tiny native render probes the same sequencer's source frame selection.

    Using Blender itself preserves trims, reversal, speed effects, nesting and
    source start frames. Only image quality is lowered for this scheduling pass;
    full-resolution, original-engine replay separately establishes visibility.
    """
    candidates = performance_scenes()
    if not has_visual_strips(root):
        return {frame: ({'scene':root.name, 'source_frame':float(frame),
                        'camera':root.camera.name if root.camera else None} if root in candidates else None)
                for frame in frames}
    saved = []
    original = bpy.context.window.scene
    for scene in bpy.data.scenes:
        image = scene.render.image_settings
        saved.append((scene, scene.render.engine, scene.render.resolution_percentage,
                      (image.media_type, image.file_format, image.color_mode, image.color_depth),
                      scene.render.use_compositing, scene.display.render_aa,
                      scene.frame_current, scene.frame_subframe))
    result = {}
    try:
        for scene, *_ in saved:
            scene.render.engine = 'BLENDER_WORKBENCH'
            scene.render.resolution_percentage = max(1, min(100, math.ceil(64 / max(
                scene.render.resolution_x, scene.render.resolution_y) * 100)))
            scene.render.image_settings.media_type = 'IMAGE'
            scene.render.image_settings.file_format = 'PNG'
            scene.render.use_compositing = False
            scene.display.render_aa = 'OFF'
        previous = None
        prior_output_frame = None
        with observe_scenes(candidates) as events:
            for index, frame in enumerate(frames):
                set_scene_frame(root, frame)
                invalidate_sequences()
                events.clear()
                bpy.ops.render.render()
                sources = source_mappings(events)
                if overlap_sources is not None and len(sources) > 1:
                    overlap_sources[frame] = sources
                step = frame - prior_output_frame if prior_output_frame is not None else 1
                result[frame] = previous = select_geometry_mapping(sources, previous, step)
                prior_output_frame = frame
                if index % 60 == 0:
                    print('Native timeline frame', frame, flush=True)
    finally:
        for scene, engine, percent, image_state, compositing, aa, frame, subframe in saved:
            scene.render.engine = engine
            scene.render.resolution_percentage = percent
            image = scene.render.image_settings
            image.media_type, image.file_format, image.color_mode, image.color_depth = image_state
            scene.render.use_compositing = compositing
            scene.display.render_aa = aa
            scene.frame_set(frame, subframe=subframe)
        bpy.context.window.scene = original
        invalidate_sequences()
    return result
