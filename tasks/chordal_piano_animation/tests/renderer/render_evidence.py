"""Render RGB replay and object visibility evidence for each supported engine.

Cycles uses its native IndexOB pass. Eevee uses native object Cryptomatte.
Workbench uses a second flat object-color render with the same camera/geometry.
Only the separate visibility evidence changes; RGB replay keeps submitted settings.
"""
import argparse
import json
import os
from pathlib import Path
import sys

sys.dont_write_bytecode = True

import bpy
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parent))
from content_error import ContentError
from scene_timeline import (has_visual_strips, invalidate_sequences, observe_scenes,
                            performance_scenes, source_mappings)
from vse_visibility import composed_mask, mute_color_curves, visibility_tree
from wav_mixdown import mixdown_wav
from render_visibility import hidden_for_render
from cycles_device import configure_cycles


def object_index(obj):
    if obj.name == 'hands_mesh':
        return 1
    if obj.name.startswith('key_') and obj.name[4:].isdigit():
        return int(obj.name[4:]) + 2
    return 0


def visibility_ids(scene, tree):
    if scene.render.engine == 'CYCLES':
        for obj in bpy.data.objects:
            obj.pass_index = object_index(obj)
        for layer in scene.view_layers:
            layer.use_pass_object_index = True
        layer_node = tree.nodes.new('CompositorNodeRLayers')
        layer_node.scene = scene
        value = layer_node.outputs['Object Index']
    else:
        for layer in scene.view_layers:
            layer.use_pass_cryptomatte_object = True
            layer.pass_cryptomatte_depth = 6
        value = None
        for obj in bpy.data.objects:
            index = object_index(obj)
            if not index:
                continue
            crypto = tree.nodes.new('CompositorNodeCryptomatteV2')
            crypto.source = 'RENDER'
            crypto.scene = scene
            crypto.matte_id = obj.name
            # Use the dominant surface, so antialiased edges cannot numerically
            # turn a high key ID into a phantom hand ID near zero coverage.
            dominant = tree.nodes.new('ShaderNodeMath')
            dominant.operation = 'GREATER_THAN'
            dominant.inputs[1].default_value = .5
            tree.links.new(crypto.outputs['Matte'], dominant.inputs[0])
            multiply = tree.nodes.new('ShaderNodeMath')
            multiply.operation = 'MULTIPLY'
            multiply.inputs[1].default_value = index
            tree.links.new(dominant.outputs[0], multiply.inputs[0])
            if value is None:
                value = multiply.outputs[0]
            else:
                add = tree.nodes.new('ShaderNodeMath')
                add.operation = 'ADD'
                tree.links.new(value, add.inputs[0])
                tree.links.new(multiply.outputs[0], add.inputs[1])
                value = add.outputs[0]
        if value is None:
            raise ValueError('No required surfaces for visibility evidence')
    return value


def read_mask(path):
    image = bpy.data.images.load(str(path), check_existing=False)
    try:
        return np.array(image.pixels[:], dtype=np.float32).reshape(-1, 4)[:, 0]
    finally:
        bpy.data.images.remove(image)


def native_mask(scene, out, frame):
    """Write the native ID pass as a float EXR using a temporary compositor."""
    settings = scene.render.image_settings
    saved = (settings.media_type, settings.file_format, settings.color_mode, settings.color_depth,
             scene.render.filepath, scene.render.use_sequencer)
    path = out / 'index' / f'mask_{frame:04d}.exr'
    path.parent.mkdir(exist_ok=True)
    try:
        with visibility_tree(scene) as (tree, output):
            tree.links.new(visibility_ids(scene, tree), output)
            settings.media_type = 'IMAGE'
            settings.file_format = 'OPEN_EXR'
            settings.color_mode = 'RGB'
            settings.color_depth = '32'
            scene.render.use_sequencer = False
            scene.render.filepath = str(path)
            bpy.ops.render.render(write_still=True)
            return read_mask(path)
    finally:
        (settings.media_type, settings.file_format, settings.color_mode, settings.color_depth,
         scene.render.filepath, scene.render.use_sequencer) = saved


def workbench_mask(scene, out, frame):
    """Measure visible opaque surfaces without changing the saved RGB replay."""
    shading = scene.display.shading
    attributes = ('light', 'color_type', 'show_shadows', 'show_cavity',
                  'show_specular_highlight', 'show_object_outline', 'background_type', 'background_color')
    saved = {name: getattr(shading, name)[:] if name == 'background_color'
             else getattr(shading, name) for name in attributes}
    colors = {obj.name: obj.color[:] for obj in bpy.data.objects}
    view = (scene.view_settings.view_transform, scene.view_settings.look,
            scene.view_settings.exposure, scene.view_settings.gamma)
    image_settings = scene.render.image_settings
    settings = (image_settings.media_type, image_settings.file_format, image_settings.color_mode,
                image_settings.color_depth, scene.render.filepath)
    # Object-color animation is a legitimate presentation choice. Disable only
    # color F-curves for this separate ID pass, including layered actions/NLA;
    # preserve all transformations and restore original animation afterward.
    color_curves = mute_color_curves()
    try:
        shading.light = 'FLAT'; shading.color_type = 'OBJECT'
        shading.show_shadows = False; shading.show_cavity = False
        shading.show_specular_highlight = False; shading.show_object_outline = False
        shading.background_type = 'VIEWPORT'; shading.background_color = (0, 0, 0)
        for obj in bpy.data.objects:
            index = object_index(obj)
            # Widely spaced RGB codes avoid half-float/dither error in grey IDs.
            obj.color = ((index // 64 + 1) / 8, (index // 8 % 8) / 8,
                         (index % 8) / 8, 1) if index else (0, 0, 0, 1)
        scene.view_settings.view_transform = 'Raw'; scene.view_settings.look = 'None'
        scene.view_settings.exposure = 0; scene.view_settings.gamma = 1
        image_settings.media_type = 'IMAGE'
        image_settings.file_format = 'OPEN_EXR'
        image_settings.color_depth = '32'
        path = out / 'index' / f'mask_{frame:04d}.exr'
        path.parent.mkdir(exist_ok=True)
        scene.render.filepath = str(path)
        bpy.ops.render.render(write_still=True)
        image = bpy.data.images.load(str(path), check_existing=False)
        try:
            rgb = np.array(image.pixels[:], dtype=np.float32).reshape(-1, 4)[:, :3]
        finally:
            bpy.data.images.remove(image)
        channels = np.rint(rgb * 8)
        valid = np.max(np.abs(rgb * 8 - channels), axis=1) < .03
        values = (channels[:, 0] - 1) * 64 + channels[:, 1] * 8 + channels[:, 2]
        valid &= (channels[:, 0] >= 1) & (channels[:, 0] <= 2) & (values >= 1) & (values <= 110)
        return np.where(valid, values, 0)
    finally:
        for name, value in saved.items():
            setattr(shading, name, value)
        for obj in bpy.data.objects:
            obj.color = colors[obj.name]
        for curve,muted in color_curves:curve.mute=muted
        scene.view_settings.view_transform, scene.view_settings.look = view[:2]
        scene.view_settings.exposure, scene.view_settings.gamma = view[2:]
        (image_settings.media_type, image_settings.file_format, image_settings.color_mode,
         image_settings.color_depth, scene.render.filepath) = settings


def contribution(scene, out, frame, names, original):
    """Verify the evaluated objects affect the final composited image."""
    objects=[bpy.data.objects[name] for name in names if name in bpy.data.objects]
    filepath=scene.render.filepath
    target=out/'contribution'/f'{names[0]}_{frame:04d}.png'
    target.parent.mkdir(exist_ok=True)
    try:
        with hidden_for_render(objects):
            invalidate_sequences()
            scene.render.filepath=str(target);bpy.ops.render.render(write_still=True)
        image=bpy.data.images.load(str(target),check_existing=False)
        try:changed=np.array(image.pixels[:],dtype=np.float32).reshape(-1,4)[:,:3]
        finally:bpy.data.images.remove(image)
        return int(np.sum(np.max(np.abs(changed-original),axis=1)>.02))
    finally:
        scene.render.filepath=filepath
        invalidate_sequences()

def render(blend, out, frames, inputs, mix_audio=True):
    bpy.ops.wm.open_mainfile(filepath=str(blend), use_scripts=False, load_ui=False)
    scene = bpy.context.scene
    out.mkdir(parents=True, exist_ok=True)
    dependencies = []
    for kind, blocks in [('image', bpy.data.images), ('sound', bpy.data.sounds), ('font', bpy.data.fonts)]:
        for block in blocks:
            path = getattr(block, 'filepath', '')
            if not path or path.startswith('<') or getattr(block, 'packed_file', None):
                continue
            if path.startswith('/input/'):
                block.filepath = str(inputs / path.removeprefix('/input/'))
            if path.startswith('/output/'):
                block.filepath = str(blend.parent / path.removeprefix('/output/'))
            dependencies.append({'kind': kind, 'name': block.name,
                                 'exists': Path(bpy.path.abspath(block.filepath)).is_file()})
    if not all(row['exists'] for row in dependencies):
        raise ContentError('Unresolved external scene dependencies')
    for render_scene in bpy.data.scenes:
        if render_scene.render.engine != 'CYCLES':continue
        mode = os.environ.get('PC_RENDER_DEVICE', '').lower()
        backend = configure_cycles(bpy, render_scene, mode if mode in ('cpu', 'cuda') else 'auto')
        print('Cycles replay device:', backend, flush=True)
    metadata = {'kind': 'independent_scene_replay', 'engine': scene.render.engine,
                'extraction_revision': 'native-vse',
                'root_scene':scene.name,
                'width': scene.render.resolution_x, 'height': scene.render.resolution_y,
                'percentage': scene.render.resolution_percentage,
                'fps': scene.render.fps / scene.render.fps_base,
                'first_frame': scene.frame_start, 'last_frame': scene.frame_end,
                'dependencies': dependencies,
                'external_movie_images': [im.name for im in bpy.data.images if im.source in ('MOVIE', 'SEQUENCE')],
                'object_visibility': {obj.name: {'hidden_render': obj.hide_render}
                                      for obj in bpy.data.objects if obj.type == 'MESH'}, 'frames': []}
    composed=has_visual_strips(scene)
    candidates=performance_scenes()
    scene.render.image_settings.media_type = 'IMAGE'
    scene.render.image_settings.file_format = 'PNG'
    scene.render.image_settings.color_mode = 'RGB'; scene.render.use_file_extension = True
    for frame in frames:
        scene.frame_set(frame); scene.render.filepath = str(out / f'frame_{frame:04d}.png')
        invalidate_sequences()
        with observe_scenes(candidates) as events:
            bpy.ops.render.render(write_still=True)
        mappings = source_mappings(events)
        if composed:
            values=composed_mask(scene,out,frame,object_index,visibility_ids)
        elif scene.render.engine == 'BLENDER_WORKBENCH':
            values=workbench_mask(scene,out,frame)
        else:
            values=native_mask(scene,out,frame)
        counts = {str(i): int(np.sum(np.abs(values - i) < .05)) for i in range(1, 111)}
        image=bpy.data.images.load(str(out/f'frame_{frame:04d}.png'),check_existing=False)
        try:original=np.array(image.pixels[:],dtype=np.float32).reshape(-1,4)[:,:3]
        finally:bpy.data.images.remove(image)
        hand_changes=contribution(scene,out,frame,['hands_mesh'],original)
        key_changes=contribution(scene,out,frame,[f'key_{p:03d}' for p in range(21,109)],original)
        metadata['frames'].append({'frame': frame, 'relative_time': (frame - scene.frame_start) / metadata['fps'],
                                   'source_mapping':mappings[0] if len(mappings) == 1 else None,
                                   'source_mappings':mappings,
                                   'image': f'frame_{frame:04d}.png', 'pixels': len(values),
                                   'final_hand_pixel_changes':hand_changes,'final_key_pixel_changes':key_changes,
                                   'object_pixel_counts': counts})
    if mix_audio and scene.sequence_editor and any(s.type == 'SOUND' for s in scene.sequence_editor.strips_all):
        mixdown_wav(out / 'scene_audio.wav')
        metadata['scene_audio'] = 'scene_audio.wav'
    (out / 'replay.json').write_text(json.dumps(metadata, indent=2))
    print(json.dumps({'rendered_frames': len(frames), 'replay': str(out / 'replay.json')}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--blend', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--frames', required=True)
    parser.add_argument('--inputs', type=Path, required=True)
    args = parser.parse_args(sys.argv[sys.argv.index('--') + 1:])
    render(args.blend, args.out, [int(x) for x in args.frames.split(',')], args.inputs)
