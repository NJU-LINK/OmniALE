"""Render neutral board-relative inspection views of original-speed geometry."""
from contextlib import ExitStack, contextmanager
import json
from itertools import groupby
from math import ceil
from pathlib import Path
import sys

import bpy
import numpy as np
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evidence_windows import sample_times, windows
from scene_timeline import resolve_timeline, set_scene_frame
from render_visibility import enable_geometry_evaluation, hidden_for_render
from surface_geometry import mesh_arrays, transform, vertex_array

VIEWS = {'side_oblique': (.62, -.42, .22), 'player_34': (.22, -.78, .62), 'top_close': (0., -.02, 1.05)}
SIZE = (480, 270)


@contextmanager
def temporary_properties(obj, **properties):
    saved = {}
    for name in properties:
        value = getattr(obj, name)
        if not isinstance(value, (str, bytes)):
            # RNA vectors and colors can alias the property being overwritten.
            try:
                value = tuple(value[:])
            except (TypeError, KeyError):
                pass
        saved[name] = value
    try:
        for name, value in properties.items():
            setattr(obj, name, value)
        yield
    finally:
        for name, value in saved.items():
            setattr(obj, name, value)


def colors(scene, base):
    result = {'hands_mesh': (.76, .56, .44, 1.), base: (.24, .18, .14, 1.)}
    for p in range(21, 109):
        result[f'key_{p:03d}'] = ((.14, .14, .16, 1.) if p % 12 in (1, 3, 6, 8, 10)
                                  else (.92, .91, .88, 1.))
    return {obj: result[obj.name] for obj in scene.objects if obj.name in result}


@contextmanager
def inspection_materials(palette):
    # Animated object colors may be reapplied when Blender evaluates the render.
    with ExitStack() as stack:
        materials = {}
        for color in dict.fromkeys(palette.values()):
            material = bpy.data.materials.new('Inspection palette')
            stack.callback(bpy.data.materials.remove, material)
            material.diffuse_color = color
            materials[color] = material
        for obj, color in palette.items():
            material = materials[color]
            if not obj.material_slots:
                obj.data.materials.append(material)
                stack.callback(obj.data.materials.pop, index=0)
            for slot in obj.material_slots:
                if slot.link == 'OBJECT':
                    stack.callback(setattr, slot, 'material', slot.material)
                else:
                    stack.callback(setattr, slot, 'link', slot.link)
                slot.link = 'OBJECT'
                slot.material = material
        yield


def render_views(scene, output, board, center, width, key_top, base, names):
    data = bpy.data.cameras.new('Inspection camera')
    camera = bpy.data.objects.new('Inspection camera', data)
    scene.collection.objects.link(camera)
    data.type = 'ORTHO'
    data.clip_end = 20.
    data.ortho_scale = width
    target = Vector((center, -.095, key_top))
    palette = colors(scene, base)
    shading = scene.display.shading
    try:
        with ExitStack() as stack:
            stack.enter_context(temporary_properties(scene, camera=camera))
            for marker in scene.timeline_markers:
                if marker.camera is not None:
                    stack.enter_context(temporary_properties(marker, camera=None))
            stack.enter_context(temporary_properties(scene.render, engine='BLENDER_WORKBENCH',
                use_compositing=False, use_sequencer=False, resolution_x=SIZE[0], resolution_y=SIZE[1],
                resolution_percentage=100, use_border=False, use_crop_to_border=False, use_multiview=False,
                pixel_aspect_x=1., pixel_aspect_y=1., film_transparent=False, filepath=''))
            stack.enter_context(temporary_properties(scene.render.image_settings, media_type='IMAGE',
                                                     file_format='PNG', color_mode='RGB'))
            stack.enter_context(temporary_properties(scene.view_settings, view_transform='Standard',
                                                     look='None', exposure=0., gamma=1.))
            stack.enter_context(temporary_properties(scene.display, render_aa='FXAA'))
            stack.enter_context(temporary_properties(shading, light='STUDIO', studio_light='paint.sl',
                color_type='MATERIAL', show_shadows=True, show_cavity=True, cavity_type='BOTH',
                background_type='VIEWPORT', background_color=(.075, .075, .075), show_specular_highlight=True, show_xray=False,
                show_object_outline=False))
            stack.enter_context(inspection_materials(palette))
            extras = []
            for obj in scene.objects:
                if obj not in palette and (obj.type in {'MESH', 'CURVE', 'SURFACE', 'META', 'FONT', 'VOLUME',
                                                       'POINTCLOUD', 'CURVES', 'GREASEPENCIL'}
                                           or obj.instance_type != 'NONE'):
                    extras.append(obj)
            stack.enter_context(hidden_for_render(extras))
            for view, offset in VIEWS.items():
                camera.location = board @ (target + width * Vector(offset))
                direction = board @ target - camera.location
                camera.rotation_euler = direction.to_track_quat('-Z', 'Y').to_euler()
                scene.render.filepath = str(output / names[view])
                bpy.ops.render.render(write_still=True)
    finally:
        bpy.data.objects.remove(camera, do_unlink=True)
        bpy.data.cameras.remove(data)


def render_inspection_views(scene, output, spec, materials):
    from extract_performance import fit_similarity, resolve_keyboard_shell, subdivision_cages, topology
    from content_error import ContentError
    # Append only temporary source meshes so the submitted scene stays open.
    with bpy.data.libraries.load(str(materials/'assets/keybed.blend'), link=False) as (available, loaded):
        base_name = next(name for name in available.objects if name.startswith('Base'))
        loaded.objects = [base_name, 'key_060']
    source_base, source_key = loaded.objects
    try:
        coords = vertex_array(source_base.data)
        faces = topology(source_base.data)
        rest = transform(coords, source_base.matrix_world)
        top = float(transform(vertex_array(source_key.data), source_key.matrix_world)[:, 2].max())
    finally:
        for obj in (source_base, source_key):
            mesh = obj.data
            bpy.data.objects.remove(obj, do_unlink=True)
            if mesh.users == 0:
                bpy.data.meshes.remove(mesh)
    # Resolve only after removing the temporary library objects. A missing
    # shell leaves the inspection views unavailable without discarding replay.
    try:
        base_name = resolve_keyboard_shell(bpy.data.objects, base_name, coords, faces).name
    except ContentError:
        base_name = None
    rules = json.loads((Path(__file__).resolve().parents[1]/'rubric.yaml').read_text())['layer2']
    seconds = rules['channel_b_window_seconds']
    count = rules['channel_b_samples_per_window']
    fps = scene.render.fps / scene.render.fps_base
    lead = spec['scene_lead_in_seconds']
    schedule = [(w, i, time, min(scene.frame_start + ceil((lead+time)*fps - 1e-9), scene.frame_end))
                for w, start, length in windows(spec['duration_seconds'], seconds)
                for i, time in enumerate(sample_times(start, length, seconds, count))]
    previous_frame = scene.frame_current_final
    mapping = resolve_timeline(scene, sorted({frame for _, _, _, frame in schedule
                                             if scene.frame_start <= frame <= scene.frame_end}))
    # Fit the inspection cameras to the rendered hand pose, even when the
    # animator disabled the meshes in the viewport before saving.
    for name in {row['scene'] for row in mapping.values() if row is not None}:
        enable_geometry_evaluation(bpy.data.scenes[name])
    output.mkdir(parents=True, exist_ok=True)
    manifest = []
    for _, samples in groupby(schedule, key=lambda row: row[0]):
        collected, bounds = [], []
        for window, index, time, frame in samples:
            row = {'window_index': window, 'sample_index': index, 'time_seconds': time, 'frame': frame, 'views': {}}
            manifest.append(row)
            info = mapping.get(frame)
            if info is None:
                continue
            source = bpy.data.scenes[info['scene']]
            set_scene_frame(source, info['source_frame'])
            base = source.objects.get(base_name) if base_name is not None else None
            hands = source.objects.get('hands_mesh')
            if base is None or hands is None:
                continue
            dg = bpy.context.evaluated_depsgraph_get()
            points = subdivision_cages([base], dg).get(base.name)
            if points is None:
                evaluated, mesh = mesh_arrays(base, dg)
                try:
                    points = transform(vertex_array(mesh), evaluated.matrix_world)
                finally:
                    evaluated.to_mesh_clear()
            if points.shape != rest.shape:
                continue
            board = fit_similarity(rest, points)['matrix']
            with ExitStack() as stack:
                for modifier in hands.modifiers:
                    if modifier.show_viewport != modifier.show_render:
                        stack.enter_context(temporary_properties(modifier, show_viewport=modifier.show_render))
                dg = bpy.context.evaluated_depsgraph_get()
                evaluated, mesh = mesh_arrays(hands, dg)
                try:
                    xyz = transform(vertex_array(mesh), board.inverted() @ evaluated.matrix_world)
                    bounds.append((float(xyz[:, 0].min()), float(xyz[:, 0].max())))
                finally:
                    evaluated.to_mesh_clear()
            collected.append((row, source, info['source_frame'], board))
        if not bounds:
            continue
        lo, hi = min(a for a, _ in bounds), max(b for _, b in bounds)
        center, width = (lo+hi)/2, min(.78, max(.55, hi-lo+.14))
        for row, source, frame, board in collected:
            set_scene_frame(source, frame)
            names = {view: f"w{row['window_index']:02d}_s{row['sample_index']:02d}_{view}.png" for view in VIEWS}
            render_views(source, output, board, center, width, top, base_name, names)
            row['views'] = names
    set_scene_frame(scene, previous_frame)
    (output/'manifest.json').write_text(json.dumps(manifest, indent=2))
