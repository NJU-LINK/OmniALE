"""Carry independently identified surfaces through the native VSE composition.

Two complementary ID renders cancel unchanged text/images. Their difference
recovers each surface's ID and opacity after native crop/transform/alpha-over.
The final RGB and object-removal contribution renders retain submitted settings.
"""
from contextlib import contextmanager, ExitStack
from pathlib import Path

import bpy
import numpy as np

from scene_timeline import invalidate_sequences, performance_scenes, SceneMappingError


def palette(index, positive):
    if not index:
        return (0., 0., 0., 1.)
    row, column = divmod(index-1, 11)
    vector = (1., row/9*1.75-.875, column/10*1.75-.875)
    sign = 1 if positive else -1
    return (*((1+sign*v)/2 for v in vector), 1.)


def decode_pair(positive, negative):
    delta = positive[:, :3]-negative[:, :3]
    alpha = delta[:, 0]
    dominant = (alpha > .5) & (alpha <= 1.01)
    scaled = delta[:, 1:]/np.maximum(alpha[:, None], 1e-8)
    cells = (scaled+.875)/1.75*np.array([9,10])
    rounded = np.rint(cells)
    valid = dominant & np.all(np.abs(cells-rounded)<.03, axis=1)
    valid &= (rounded[:,0]>=0)&(rounded[:,0]<=9)&(rounded[:,1]>=0)&(rounded[:,1]<=10)
    return np.where(valid, rounded[:,0]*11+rounded[:,1]+1, 0)


def pixels(path):
    image = bpy.data.images.load(str(path), check_existing=False)
    try:
        return np.array(image.pixels[:], dtype=np.float32).reshape(-1,4)
    finally:
        bpy.data.images.remove(image)


@contextmanager
def visibility_tree(scene):
    group = scene.compositing_node_group
    compositing = scene.render.use_compositing
    indices = [(obj, obj.pass_index) for obj in bpy.data.objects]
    passes = [(layer, layer.use_pass_object_index, layer.use_pass_cryptomatte_object,
               layer.pass_cryptomatte_depth) for layer in scene.view_layers]
    tree = bpy.data.node_groups.new('Visibility evidence', 'CompositorNodeTree')
    try:
        tree.interface.new_socket(name='Image', in_out='OUTPUT', socket_type='NodeSocketColor')
        output = tree.nodes.new('NodeGroupOutput')
        scene.compositing_node_group = tree
        scene.render.use_compositing = True
        yield tree, output.inputs['Image']
    finally:
        scene.compositing_node_group = group
        scene.render.use_compositing = compositing
        for obj, index in indices:
            obj.pass_index = index
        for layer, index, crypto, depth in passes:
            layer.use_pass_object_index = index
            layer.use_pass_cryptomatte_object = crypto
            layer.pass_cryptomatte_depth = depth
        bpy.data.node_groups.remove(tree)


def check_palette_compositor(scene):
    # Transformed compositor output needs an explicit visibility mapping.
    tree = scene.compositing_node_group
    if tree is not None and scene.render.use_compositing:
        for node in tree.nodes:
            if node.type == 'GROUP_OUTPUT' and node.is_active_output:
                if any(link.from_node.type != 'R_LAYERS' for link in node.inputs[0].links):
                    raise SceneMappingError('Source compositor transforms require explicit visibility mapping')


def native_palette(scene, tree, output, positive, visibility_ids):
    value = visibility_ids(scene, tree)
    def mathnode(op, first, second):
        node=tree.nodes.new('ShaderNodeMath');node.operation=op
        for i, v in enumerate((first,second)):
            if isinstance(v,(int,float)):node.inputs[i].default_value=v
            else:tree.links.new(v,node.inputs[i])
        return node.outputs[0]
    valid=mathnode('GREATER_THAN',value,.5)
    zero=mathnode('SUBTRACT',value,1)
    row=mathnode('FLOOR',mathnode('DIVIDE',zero,11),0)
    col=mathnode('MODULO',zero,11)
    y=mathnode('SUBTRACT',mathnode('MULTIPLY',row,1.75/9),.875)
    z=mathnode('SUBTRACT',mathnode('MULTIPLY',col,1.75/10),.875)
    sign=1 if positive else -1
    channels=[valid if positive else mathnode('MULTIPLY',valid,0)]
    for v in (y,z):
        channels.append(mathnode('MULTIPLY',mathnode('MULTIPLY',mathnode('ADD',mathnode('MULTIPLY',v,sign),1),.5),valid))
    combine=tree.nodes.new('CompositorNodeCombineColor')
    for i, socket in enumerate(channels):tree.links.new(socket,combine.inputs[i])
    layer=tree.nodes.new('CompositorNodeRLayers')
    layer.scene=scene
    tree.links.new(layer.outputs['Alpha'],combine.inputs[3])
    tree.links.new(combine.outputs[0], output)


def mute_color_curves():
    saved=[];seen=set()
    for action in bpy.data.actions:
        if getattr(action,'is_action_layered',False):
            curves=[c for layer in action.layers for strip in layer.strips
                    for bag in getattr(strip,'channelbags',[]) for c in bag.fcurves]
        else:curves=list(getattr(action, 'fcurves', ()))
        for curve in curves:
            if curve.data_path=='color' and curve.as_pointer() not in seen:
                seen.add(curve.as_pointer());saved.append((curve,curve.mute));curve.mute=True
    for obj in bpy.data.objects:
        if obj.animation_data:
            for curve in obj.animation_data.drivers:
                if curve.data_path=='color':saved.append((curve,curve.mute));curve.mute=True
    return saved


def composed_mask(root, out, frame, object_index, visibility_ids):
    candidates=performance_scenes()
    colors={o.name:o.color[:] for o in bpy.data.objects}
    curves=mute_color_curves()
    scenes=[];shadings=[]
    image = root.render.image_settings
    root_settings = (image.media_type, image.file_format, image.color_mode,
                     image.color_depth, root.render.filepath)
    original_scene=bpy.context.window.scene
    fields=('light','color_type','show_shadows','show_cavity','show_specular_highlight',
            'show_object_outline','background_type','background_color')
    for scene in bpy.data.scenes:
        scenes.append((scene,scene.view_settings.view_transform,scene.view_settings.look,
                       scene.view_settings.exposure,scene.view_settings.gamma,
                       scene.sequencer_colorspace_settings.name))
    try:
        for scene, *_ in scenes:
            scene.view_settings.view_transform='Raw';scene.view_settings.look='None'
            scene.view_settings.exposure=0;scene.view_settings.gamma=1
            scene.sequencer_colorspace_settings.name='Linear Rec.709'
        for scene in candidates:
            if scene.render.engine!='BLENDER_WORKBENCH':continue
            shading=scene.display.shading
            shadings.append((shading,{f:tuple(getattr(shading,f)) if f=='background_color'
                                      else getattr(shading,f) for f in fields}))
            shading.light='FLAT';shading.color_type='OBJECT'
            shading.show_shadows=False;shading.show_cavity=False
            shading.show_specular_highlight=False;shading.show_object_outline=False
            shading.background_type='VIEWPORT';shading.background_color=(0,0,0)
        image.media_type = 'IMAGE'
        image.file_format = 'OPEN_EXR'
        image.color_mode = 'RGBA'
        image.color_depth = '32'
        values=[]
        for positive in (True,False):
            folder=out/'visibility'/('positive' if positive else 'negative')
            folder.mkdir(parents=True,exist_ok=True)
            with ExitStack() as stack:
                for scene in candidates:
                    if scene.render.engine!='BLENDER_WORKBENCH':
                        check_palette_compositor(scene)
                        tree, output = stack.enter_context(visibility_tree(scene))
                        native_palette(scene, tree, output, positive, visibility_ids)
                for obj in bpy.data.objects:obj.color=palette(object_index(obj),positive)
                bpy.context.window.scene=root;root.frame_set(frame)
                invalidate_sequences()
                path=folder/f'mask_{frame:04d}.exr'
                root.render.filepath=str(path)
                bpy.ops.render.render(write_still=True)
                values.append(pixels(path))
        if values[0].shape!=values[1].shape:
            raise SceneMappingError('Visibility pair dimensions differ')
        return decode_pair(*values)
    finally:
        for obj in bpy.data.objects:obj.color=colors[obj.name]
        for curve,muted in curves:curve.mute=muted
        for shading,attributes in shadings:
            for name,value in attributes.items():setattr(shading,name,value)
        for scene,transform,look,exposure,gamma,space in scenes:
            scene.view_settings.view_transform=transform;scene.view_settings.look=look
            scene.view_settings.exposure=exposure;scene.view_settings.gamma=gamma
            scene.sequencer_colorspace_settings.name=space
        (image.media_type, image.file_format, image.color_mode, image.color_depth,
         root.render.filepath) = root_settings
        bpy.context.window.scene=original_scene
        invalidate_sequences()
