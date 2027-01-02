"""Trusted Blender extraction of posed alpha-valid geometry and calibrated masks."""
import argparse
import bpy
import json
import math
import numpy as np
from pathlib import Path
import sys
from mathutils import Euler, Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
from phoenix_camera import target_camera

P=argparse.ArgumentParser()
P.add_argument('--scene',required=True,type=Path)
P.add_argument('--output',required=True,type=Path)
P.add_argument('--cameras',required=True,type=Path)
P.add_argument('--protocol',required=True,type=Path)
P.add_argument('--render-masks',action='store_true')
P.add_argument('--render-replay', action='store_true')
P.add_argument('--gpu',action='store_true')
P.add_argument('--alpha-subdivisions',type=int,default=4)
args=P.parse_args(sys.argv[sys.argv.index('--')+1:])
protocol=json.loads(args.protocol.read_text(encoding='utf-8'))
cal=json.loads(args.cameras.read_text(encoding='utf-8'))
args.output.mkdir(parents=True,exist_ok=True)
bpy.ops.wm.open_mainfile(filepath=str(args.scene),use_scripts=False,load_ui=False)
scene=bpy.context.scene
image_cache={}
alpha_audit={}


def image_pixels(image, uv, extension):
    key=image.as_pointer()
    if key not in image_cache:
        w,h=image.size
        if not w or not h:raise ValueError('Missing/unloaded alpha texture '+image.name)
        pixels=np.empty(len(image.pixels),dtype=np.float32);image.pixels.foreach_get(pixels)
        image_cache[key]=pixels.reshape(h,w,4)
    a=image_cache[key];h,w=a.shape[:2]
    # Nearest texel is deterministic; transparency approximation is audited.
    uv = uv[:, :2]
    outside = None
    if extension == 'REPEAT':
        uv = np.mod(uv, 1)
    elif extension == 'MIRROR':
        uv = 1 - np.abs(np.mod(uv, 2) - 1)
    else:
        if extension == 'CLIP':
            outside = np.any((uv < 0) | (uv > 1), axis=1)
        uv = np.clip(uv, 0, 1)
    u, v = uv.T
    x=np.minimum((u*w).astype(int),w-1);y=np.minimum((v*h).astype(int),h-1)
    sampled = a[y, x]
    if outside is not None:
        sampled[outside] = 0
    return sampled


class SpatialOpacity(Exception):
    """Opacity needs texture coordinates and cannot use the constant shortcut."""


def grayscale(rgba):
    return np.asarray(rgba)[..., :3] @ [0.2126, 0.7152, 0.0722]


def group_output(node, source):
    output = next(
        item for item in node.node_tree.nodes
        if item.type == 'GROUP_OUTPUT' and item.is_active_output
    )
    return next(socket for socket in output.inputs if socket.identifier == source.identifier)


def group_input(group, source):
    return next(socket for socket in group.inputs if socket.identifier == source.identifier)


def texture_coordinates(socket, uv, groups, depth):
    if depth > 15:
        raise ValueError('Alpha coordinate graph too deep')
    if not socket.is_linked:
        return np.broadcast_to(np.asarray(socket.default_value, dtype=np.float64), (len(uv), 3))

    link = socket.links[0]
    node, source = link.from_node, link.from_socket
    if node.type == 'GROUP':
        return texture_coordinates(group_output(node, source), uv, (*groups, node), depth + 1)
    if node.type == 'GROUP_INPUT':
        return texture_coordinates(group_input(groups[-1], source), uv, groups[:-1], depth + 1)
    if node.type == 'REROUTE':
        return texture_coordinates(node.inputs[0], uv, groups, depth + 1)
    if node.type == 'UVMAP' or (node.type == 'TEX_COORD' and source.name == 'UV'):
        return np.column_stack((uv, np.zeros(len(uv))))
    if node.type == 'MAPPING':
        base = texture_coordinates(node.inputs['Vector'], uv, groups, depth + 1)
        return map_coordinates(node, base)
    raise ValueError(f'Unsupported alpha coordinates: {node.type}.{source.name}')


def safe_divide(numerator, denominator):
    return np.divide(numerator, denominator, out=np.zeros_like(numerator), where=denominator != 0)


def map_coordinates(node, coordinates):
    mode = node.vector_type
    transform_inputs = ('Rotation', 'Scale') if mode in ('VECTOR', 'NORMAL') else ('Location', 'Rotation', 'Scale')
    if any(node.inputs[name].is_linked for name in transform_inputs):
        raise ValueError('Alpha Mapping requires constant translation, rotation and scale inputs')
    scale = np.asarray(node.inputs['Scale'].default_value, dtype=np.float64)
    rotation = np.asarray(Euler(node.inputs['Rotation'].default_value, 'XYZ').to_matrix(), dtype=np.float64)

    # Row-vector representation of Blender's Mapping node operations.
    if mode == 'TEXTURE':
        return safe_divide((coordinates - node.inputs['Location'].default_value) @ rotation, scale)
    if mode == 'NORMAL':
        transformed = safe_divide(coordinates, scale) @ rotation.T
        return safe_divide(transformed, np.linalg.norm(transformed, axis=1, keepdims=True))
    transformed = (coordinates * scale) @ rotation.T
    if mode == 'POINT':
        transformed += node.inputs['Location'].default_value
    return transformed


def socket_alpha(socket,uv,depth=0,groups=(),constant_only=False):
    if depth>15:raise ValueError('Alpha graph too deep')
    def evaluate(inner, context=groups):
        return socket_alpha(inner, uv, depth + 1, context, constant_only)

    if not socket.is_linked:
        value=socket.default_value
        scalar = float(value) if isinstance(value, (int, float)) else (
            grayscale(value) if socket.type == 'RGBA' else float(value[0])
        )
        return np.full(len(uv), scalar)
    link = socket.links[0]
    node, source = link.from_node, link.from_socket
    if node.type == 'GROUP':
        return evaluate(group_output(node, source), (*groups, node))
    if node.type == 'GROUP_INPUT':
        return evaluate(group_input(groups[-1], source), groups[:-1])
    if node.type == 'REROUTE':
        return evaluate(node.inputs[0])
    if node.type=='TEX_IMAGE':
        if constant_only:
            raise SpatialOpacity
        vector = node.inputs['Vector']
        coordinates = texture_coordinates(vector, uv, groups, depth + 1) if vector.is_linked else uv
        pixels = image_pixels(node.image, coordinates, node.extension)
        return pixels[:, 3] if source.name == 'Alpha' else grayscale(pixels)
    if node.type == 'VALTORGB':
        values, indices = np.unique(evaluate(node.inputs['Fac']), return_inverse=True)
        colors = np.array([node.color_ramp.evaluate(float(value)) for value in values])
        return (colors[:, 3] if source.name == 'Alpha' else grayscale(colors))[indices]
    if node.type == 'RGB':
        return np.full(len(uv), grayscale(source.default_value))
    if node.type=='VALUE':return np.full(len(uv),node.outputs[0].default_value)
    if node.type=='MATH':
        a = evaluate(node.inputs[0])
        b = evaluate(node.inputs[1])
        if node.operation=='MULTIPLY':r=a*b
        elif node.operation=='ADD':r=a+b
        elif node.operation=='SUBTRACT':r=a-b
        elif node.operation=='GREATER_THAN':r=(a>b).astype(float)
        elif node.operation=='LESS_THAN':r=(a<b).astype(float)
        else:raise ValueError('Unsupported alpha math '+node.operation)
        return np.clip(r,0,1) if node.use_clamp else r
    raise ValueError('Unsupported opacity node '+node.type)


def shader_alpha(socket,uv,depth=0,groups=(),constant_only=False):
    if depth>15:raise ValueError('Opacity shader graph too deep')
    def evaluate(inner, context=groups):
        return shader_alpha(inner, uv, depth + 1, context, constant_only)

    if not socket.is_linked:
        return np.zeros(len(uv))
    link = socket.links[0]
    shader, source = link.from_node, link.from_socket
    if shader.type == 'GROUP':
        return evaluate(group_output(shader, source), (*groups, shader))
    if shader.type == 'GROUP_INPUT':
        return evaluate(group_input(groups[-1], source), groups[:-1])
    if shader.type == 'REROUTE':
        return evaluate(shader.inputs[0])
    if shader.type=='BSDF_PRINCIPLED':
        return socket_alpha(shader.inputs['Alpha'], uv, depth + 1, groups, constant_only)
    if shader.type in ['EMISSION','BSDF_DIFFUSE','BSDF_GLOSSY']:return np.ones(len(uv))
    if shader.type=='BSDF_TRANSPARENT':return np.zeros(len(uv))
    if shader.type=='MIX_SHADER':
        factor = np.clip(socket_alpha(shader.inputs[0], uv, depth + 1, groups, constant_only), 0, 1)
        left = evaluate(shader.inputs[1]) if np.any(factor < 1) else 0
        right = evaluate(shader.inputs[2]) if np.any(factor > 0) else 0
        return (1 - factor) * left + factor * right
    if shader.type == 'ADD_SHADER':
        left = evaluate(shader.inputs[0])
        right = evaluate(shader.inputs[1])
        # Opaque diffuse + emission is opaque in Cycles. Do not guess the
        # semantics of partially transparent additive closure combinations.
        if np.all(left == 1) and np.all(right == 1):
            return np.ones(len(uv))
        raise ValueError('Add Shader with non-opaque branches requires explicit opacity support')
    raise ValueError('Unsupported alpha shader '+shader.type)


def material_alpha(material,uv,constant_only=False):
    if material is None:return np.ones(len(uv))
    if not material.use_nodes:return np.full(len(uv),material.diffuse_color[3])
    outputs=[n for n in material.node_tree.nodes if n.type=='OUTPUT_MATERIAL' and n.is_active_output]
    if not outputs or not outputs[0].inputs['Surface'].is_linked:return np.zeros(len(uv))
    return shader_alpha(outputs[0].inputs['Surface'], uv, constant_only=constant_only)


def barycentric_micro(n=4):
    cells=[]
    def b(i,j):return [1-(i+j)/n,i/n,j/n]
    for i in range(n):
        for j in range(n-i):
            cells.append([b(i,j),b(i+1,j),b(i,j+1)])
            if i+j<n-1:cells.append([b(i+1,j),b(i+1,j+1),b(i,j+1)])
    return np.asarray(cells,dtype=np.float64)


def capture(frame):
    scene.frame_set(frame)
    deps=bpy.context.evaluated_depsgraph_get()
    all_tris=[];audit=[]
    bary=barycentric_micro(args.alpha_subdivisions)
    for instance in deps.object_instances:
        obj=instance.object
        if obj.type!='MESH' or obj.hide_render:continue
        # hide_viewport is an editing setting; render visibility is the contract.
        mesh=obj.to_mesh(preserve_all_data_layers=True,depsgraph=deps)
        try:
            mesh.calc_loop_triangles()
            if not mesh.loop_triangles:continue
            xyz=np.asarray([list(instance.matrix_world@v.co) for v in mesh.vertices],dtype=np.float64)
            indices=np.asarray([list(t.vertices) for t in mesh.loop_triangles],dtype=np.int32)
            uv_layer=mesh.uv_layers.active
            uv=np.asarray([[list(uv_layer.data[i].uv) for i in t.loops] for t in mesh.loop_triangles],dtype=np.float64) if uv_layer else np.zeros((len(indices),3,2))
            material_indices=np.asarray([t.material_index for t in mesh.loop_triangles])
            accepted=[]
            for index in np.unique(material_indices):
                mask=material_indices==index
                mat=obj.material_slots[int(index)].material if index<len(obj.material_slots) else None
                positions=xyz[indices[mask]]
                uvs=uv[mask]
                try:
                    constant = material_alpha(mat, uvs[0, :1], constant_only=True)[0]
                    triangles = positions if constant >= .5 else positions[:0]
                except SpatialOpacity:
                    micro=np.einsum('mij,njk->nmik',bary,positions).reshape(-1,3,3)
                    micro_uv=np.einsum('mij,njk->nmik',bary,uvs).reshape(-1,3,2)
                    opacity=material_alpha(mat,micro_uv.mean(axis=1))
                    triangles=micro[opacity>=.5]
                accepted.append(triangles)
                alpha_audit[(mat.name if mat else '(none)')]={'alpha_supported':True,'uv_layer':uv_layer.name if uv_layer else None}
            tris=np.concatenate(accepted) if accepted else np.empty((0,3,3))
            all_tris.append(tris)
            audit.append({'name':obj.name,'source_vertices':len(xyz),'source_triangles':len(indices),'alpha_valid_triangles':len(tris),'armature_modifiers':[m.object.name for m in obj.modifiers if m.type=='ARMATURE' and m.object],'world_bounds':[xyz.min(axis=0).tolist(),xyz.max(axis=0).tolist()]})
        finally:obj.to_mesh_clear()
    triangles=np.concatenate(all_tris) if all_tris else np.empty((0,3,3))
    assert np.isfinite(triangles).all()
    np.savez_compressed(args.output/f'mesh-{frame:04d}.npz',triangles=triangles)
    return audit


def configure_cycles():
    if args.gpu:
        preferences = bpy.context.preferences.addons['cycles'].preferences
        preferences.compute_device_type = 'CUDA'
        # The general device refresh probes all backends, even with CUDA selected.
        for device in preferences.get_devices_for_type('CUDA'):
            device.use = device.type == 'CUDA'
    scene.cycles.device = 'GPU' if args.gpu else 'CPU'
    # Apply the supplied scene's no-denoising policy to every evaluator render.
    scene.cycles.use_denoising = False


def render_replay():
    """Render the relocated project's delivery frames with its native output settings."""
    camera = target_camera(scene, cal, protocol['frames'])
    if camera is None:
        raise ValueError('No submitted camera matches the T1 calibration across all sampled frames')
    audit['replay_camera'] = camera.name
    scene.camera = camera
    if scene.render.engine == 'CYCLES':
        configure_cycles()
    replay = args.output / 'replay'
    replay.mkdir()
    scene.render.image_settings.file_format = 'PNG'
    scene.render.image_settings.color_mode = 'RGBA'
    scene.render.image_settings.color_depth = '8'
    scene.render.use_file_extension = True
    # Render the camera rather than replaying a possibly imported video sequence.
    scene.render.use_sequencer = False
    compositor = getattr(scene, 'compositing_node_group', None) or getattr(scene, 'node_tree', None)
    if compositor is not None:
        trees = [compositor]
        visited = set()
        while trees:
            tree = trees.pop()
            key = tree.as_pointer()
            if key in visited:
                continue
            visited.add(key)
            for node in tree.nodes:
                if node.type == 'OUTPUT_FILE':
                    node.mute = True
                if node.type == 'GROUP' and node.node_tree is not None:
                    trees.append(node.node_tree)
    for frame in protocol['frames']:
        scene.frame_set(frame)
        scene.camera = camera
        scene.render.filepath = str(replay / f'{frame:04d}.png')
        bpy.ops.render.render(write_still=True)
        print('DELIVERY_FRAME_REPLAYED', frame, flush=True)


def setup_masks():
    scene.render.engine='CYCLES';scene.cycles.samples=64
    scene.cycles.use_adaptive_sampling=False;scene.cycles.seed=17;scene.cycles.use_animated_seed=False
    scene.cycles.transparent_max_bounces=16
    scene.render.resolution_x=1280;scene.render.resolution_y=720;scene.render.resolution_percentage=100
    scene.render.pixel_aspect_x=scene.render.pixel_aspect_y=1
    scene.render.film_transparent=True;scene.render.use_motion_blur=False;scene.render.use_border=False
    scene.render.use_compositing=False;scene.render.use_sequencer=False;scene.render.use_multiview=False
    scene.render.image_settings.file_format='PNG';scene.render.image_settings.color_mode='RGBA';scene.render.image_settings.color_depth='8'
    scene.render.use_persistent_data=True
    configure_cycles()
    for view,data in cal['cameras'].items():
        camera=bpy.data.objects.new('Evaluation-'+view,bpy.data.cameras.new('Evaluation-'+view))
        scene.collection.objects.link(camera);camera.data.type='PERSP';camera.data.lens=50;camera.data.sensor_width=36;camera.data.sensor_fit='HORIZONTAL'
        camera.data.clip_start=.01;camera.data.clip_end=100;camera.data.dof.use_dof=False
        camera.matrix_world=Matrix(data['camera_to_world_blender'])
        yield view,camera


audit={'scene_file':str(args.scene),'opened_without_scripts':True,'blender':bpy.app.version_string,'alpha_subdivisions':args.alpha_subdivisions,'frames':{},'resources':[{'name':i.name,'packed':bool(i.packed_file),'size':list(i.size),'path':bpy.path.abspath(i.filepath)} for i in bpy.data.images if i.source in ['FILE','SEQUENCE','MOVIE']]}
for frame in protocol['frames']:
    audit['frames'][str(frame)]=capture(frame)
    print('GEOMETRY_CAPTURED',frame,flush=True)
if args.render_replay:
    render_replay()
if args.render_masks:
    for view,camera in setup_masks():
        scene.camera=camera;(args.output/'masks'/view).mkdir(parents=True,exist_ok=True)
        for frame in protocol['frames']:
            scene.frame_set(frame);scene.camera=camera
            scene.render.filepath=str(args.output/f'masks/{view}/{frame:04d}.png')
            bpy.ops.render.render(write_still=True)
            print('MASK_CAPTURED',view,frame,flush=True)
audit['alpha_materials']=alpha_audit
(args.output/'capture-audit.json').write_text(json.dumps(audit,indent=2),encoding='utf-8')
