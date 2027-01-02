"""Evaluate native Blender data in the offline renderer, never execute submitted scripts."""
from collections import Counter
import json
import math
import sys
from pathlib import Path

import bpy
import numpy as np
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

# Prefer the metrics bundled with this renderer.
# The packaged renderer flattens its dependencies into the renderer directory.
_RENDERER = Path(__file__).resolve().parent
sys.path[:0] = [str(_RENDERER), str(_RENDERER.parent / 'metrics')]
sys.path.insert(0, str(_RENDERER.parent / 'scoring'))
sys.path.insert(0, str(_RENDERER.parent / 'scoring/metrics'))
from contact import (
    aggregate, bilateral, close_regions, desk_report, paired, FINGERS, REGIONS,
    CUBE_TOUCH_DEPTH, CUBE_INTERSECTION_DEPTH, TABLE_CONTACT_M, TABLE_PENETRATION_M,
)
from cube import CUBIES, FRAME_COUNT, FPS, SAMPLE_HZ, body_frames, mechanics
from hands import (HandSampler, Surface, cubie_contacts, evaluated_cube_depth, fit_similarity,
                   lock_rest_scale, skin_triangles, transform, vertices)
from settings import RUBRIC
from render_sources import active_compositor_images, active_movie_textures, picture_objects
from render_visibility import enable_geometry_evaluation, hidden_for_render
from cycles_device import configure_cycles
from sticker_bake import bake_colors
import sticker_render

HAND = RUBRIC['layer1']['hand_geometry']
CONTACT = RUBRIC['layer1']['contact_and_desk']


RIGID = (*CUBIES, 'cube_core', 'table_surface')
OWNED = ('hands_mesh', *RIGID)
SOURCE = Path(__file__).resolve().parents[2] / 'environment/materials/assets'
BEVEL_WIDTH_M = .001
BEVEL_BOUNDS_MARGIN_M = .0002


class InvalidScene(ValueError):
    pass


class StickerMeasurementError(RuntimeError):
    """An unavailable measurement is not evidence of changed sticker ownership."""


def open_file(path):
    try:
        bpy.ops.wm.open_mainfile(filepath=str(path), use_scripts=False, load_ui=False)
    except RuntimeError as exc:
        raise InvalidScene('Cannot open the Blender file') from exc


def production_scene(opened):
    """A full-length camera strip may be the entry point to the editable demonstration."""
    editor = opened.sequence_editor
    if (not editor or not opened.render.use_sequencer or set(OWNED).issubset(opened.objects.keys())
            or (opened.frame_start, opened.frame_end) != (1, FRAME_COUNT)
            or opened.render.fps != FPS * opened.render.fps_base):
        return opened
    pictures = [s for s in editor.strips if s.type != 'SOUND' and not s.mute
                and not editor.channels[s.channel].mute and s.left_handle <= FRAME_COUNT and s.right_handle > 1]
    if len(pictures) != 1:
        return opened
    strip = pictures[0]
    if (strip.type != 'SCENE' or strip.scene_input != 'CAMERA' or not strip.scene or strip.scene == opened
            or (strip.left_handle, strip.right_handle) != (1, FRAME_COUNT + 1)
            or strip.content_start != 1 or strip.content_duration != FRAME_COUNT
            or strip.content_trim_start or strip.content_trim_end or strip.retiming_keys
            or strip.use_reverse_frames or strip.strobe > 1 or strip.blend_alpha <= 0
            or not set(OWNED).issubset(strip.scene.objects.keys())):
        return opened
    # The named cameras in delivery.json are independently sampled on this scene.
    return strip.scene


def topology(mesh):
    return [tuple(face.vertices) for face in mesh.polygons]


def linked_source(socket):
    """Follow the active connection, ignoring unused socket defaults."""
    visited = set()
    while socket.is_linked:
        link = next((link for link in socket.links if not link.is_muted), None)
        if link is None:
            break
        node = link.from_node
        if node in visited:
            raise InvalidScene('Cyclic sticker shader')
        visited.add(node)
        if node.type != 'REROUTE':
            return link.from_socket
        socket = node.inputs[0]
    return None


def color_socket(material, target):
    """Locate the live albedo socket, including a color connected directly to Surface."""
    tree = material.node_tree
    if tree is None:
        return None
    output = tree.get_output_node(target)
    surface = linked_source(output.inputs['Surface']) if output else None
    if surface is None:
        raise StickerMeasurementError(f'No connected sticker surface: {material.name}')
    if surface.type == 'RGBA':
        return surface
    if surface.node.type not in {'BSDF_PRINCIPLED', 'BSDF_DIFFUSE', 'EMISSION'} or surface.node.mute:
        raise StickerMeasurementError(f'Render sticker surface: {surface.node.type}')
    if surface.node.type == 'BSDF_PRINCIPLED':
        alpha = surface.node.inputs['Alpha']
        transmission = surface.node.inputs['Transmission Weight']
        if (linked_source(alpha) is not None or alpha.default_value < .999
                or linked_source(transmission) is not None or transmission.default_value > .001):
            raise StickerMeasurementError('Render sticker opacity')
    name = 'Base Color' if surface.node.type == 'BSDF_PRINCIPLED' else 'Color'
    color = surface.node.inputs.get(name)
    if color is None:
        raise StickerMeasurementError(f'Cannot measure sticker surface: {material.name} ({surface.node.type})')
    return linked_source(color) or color


def polygon_colors(obj, unresolved=None):
    """Resolve object overrides and sample procedural inputs on the actual cubie."""
    target = 'CYCLES' if bpy.context.scene.render.engine == 'CYCLES' else 'EEVEE'
    indices = np.array([p.material_index for p in obj.data.polygons])
    colors = np.zeros((len(indices), 3))
    procedural = {}
    for i, slot in enumerate(obj.material_slots):
        material = slot.material
        if material is None or i not in indices:
            continue
        try:
            socket = color_socket(material, target)
        except StickerMeasurementError:
            if unresolved is None:
                raise
            unresolved[i] = material
            continue
        if socket is None:
            colors[indices == i] = material.diffuse_color[:3]
        elif not socket.is_output or socket.node.type == 'RGB':
            colors[indices == i] = socket.default_value[:3]
        else:
            procedural[i] = material
    if not procedural:
        return colors[:, None, :]
    try:
        samples = bake_colors(obj, procedural, target, color_socket)
    except (RuntimeError, ValueError, TypeError) as exc:
        if unresolved is None:
            raise StickerMeasurementError(f'Sticker bake failed for {obj.name}: {exc}') from exc
        print(f'{obj.name}: sticker bake unavailable, using render: {exc}', flush=True)
        unresolved.update(procedural)
        return colors[:, None, :]
    constant = ~np.isin(indices, list(procedural))
    samples[constant] = colors[constant, None, :]
    return samples


def colors_preserved(before, after):
    magnitude = np.linalg.norm(before, axis=-1)
    proposed = np.linalg.norm(after, axis=-1)
    chroma = np.linalg.norm(before / np.maximum(.03, magnitude[..., None]) -
                            after / np.maximum(.03, proposed[..., None]), axis=-1)
    return bool(np.all(np.where(magnitude < .04, proposed < .14, (chroma <= .26) & (proposed > .12))))


def trust():
    open_file(SOURCE / 'hands.blend')
    hand = bpy.data.objects['hands_mesh']
    sampler = HandSampler(hand)
    source = {'hands_mesh': {'vertices': vertices(hand.data), 'topology': topology(hand.data)}}
    open_file(SOURCE / 'cube.blend')
    for name in (*CUBIES, 'cube_core'):
        obj = bpy.data.objects[name]
        rest = vertices(obj.data)
        colors = polygon_colors(obj)[:, 0]
        # The original sticker is a thin closed solid. Its two outward
        # triangles lie on the cubie's supporting plane. Exclude its rim and
        # buried back, but retain every polygon of the dark plastic body.
        protected = np.array([np.isclose(p.center.dot(p.normal), (rest @ p.normal).max(), atol=1e-7)
                              for p in obj.data.polygons])
        protected |= np.linalg.norm(colors, axis=1) < .04
        source[name] = {'vertices': rest, 'topology': topology(obj.data),
                        'surface': Surface(rest, skin_triangles(obj.data).tolist()),
                        'colors': colors, 'protected_faces': protected}
    open_file(SOURCE / 'table.blend')
    table = bpy.data.objects['table_surface']
    rest = vertices(table.data)
    source['table_surface'] = {'vertices': rest, 'topology': topology(table.data),
                               'world': transform(rest, np.asarray(table.matrix_world))}
    mapping = json.loads((Path(__file__).resolve().parents[1] / 'ground_truth/cubie_initial_map.json').read_text(encoding='utf-8'))
    return sampler, source, mapping


def check_dependencies(scene, delivery):
    if active_movie_textures(scene, picture_objects(scene)):
        raise InvalidScene('Movie or frame-sequence texture in the Blender scene')
    for image in bpy.data.images:
        if image.source in ('FILE', 'MOVIE', 'SEQUENCE') and image.users and not image.packed_files:
            path = image.filepath
            if not path.startswith('//') or not Path(bpy.path.abspath(path, library=image.library)).resolve().is_relative_to(delivery):
                raise InvalidScene('Blender image must use a packed or portable dependency')
            if not Path(bpy.path.abspath(path, library=image.library)).is_file():
                raise InvalidScene('Blender image dependency is missing')
    for lib in bpy.data.libraries:
        target = Path(bpy.path.abspath(lib.filepath)).resolve()
        if not lib.filepath.startswith('//') or not target.is_relative_to(delivery) or not target.is_file():
            raise InvalidScene('Linked Blender project is not portable')
    if active_compositor_images(scene):
        raise InvalidScene('Image substitution in the render compositor')
    scene.render.use_sequencer = False


def bound_action_curves(binding):
    action = binding.action
    if action is None:
        return
    if not getattr(action, 'is_action_layered', False):
        yield from getattr(action, 'fcurves', ())
        return
    slot = binding.action_slot
    if slot is None:
        return
    for layer in action.layers:
        for strip in layer.strips:
            if strip.type == 'KEYFRAME':
                bag = strip.channelbag(slot)
                if bag is not None:
                    yield from bag.fcurves


def modifier_animation_paths(obj):
    animation = obj.animation_data
    if animation is None:
        return set()
    paths = {curve.data_path for curve in animation.drivers}
    paths.update(curve.data_path for curve in bound_action_curves(animation))
    strips = [strip for track in animation.nla_tracks for strip in track.strips]
    while strips:
        strip = strips.pop()
        paths.update(curve.data_path for curve in bound_action_curves(strip))
        strips.extend(strip.strips)
    return paths


def legacy_auto_smooth(modifier):
    """Recognize the shading-only graph Blender generates for legacy auto smooth."""
    group = modifier.node_group
    if group is None or Counter(node.bl_idname for node in group.nodes) != {
        'NodeGroupOutput': 1,
        'NodeGroupInput': 2,
        'GeometryNodeSetShadeSmooth': 2,
        'GeometryNodeInputMeshEdgeAngle': 1,
        'GeometryNodeInputEdgeSmooth': 1,
        'GeometryNodeInputShadeSmooth': 1,
        'FunctionNodeBooleanMath': 1,
        'FunctionNodeCompare': 1,
    }:
        return False

    def upstream_geometry(node):
        socket = next((item for item in node.inputs if item.type == 'GEOMETRY'), None)
        if socket is not None and len(socket.links) == 1:
            link = socket.links[0]
            if link.is_valid and not link.is_muted and link.from_socket.type == 'GEOMETRY':
                return link.from_node
        return None

    # Verify the sole geometry route traverses only the two shading nodes.
    domains = set()
    node = next(node for node in group.nodes if node.type == 'GROUP_OUTPUT')
    for _ in range(2):
        node = upstream_geometry(node)
        if node is None or node.bl_idname != 'GeometryNodeSetShadeSmooth':
            return False
        domains.add(node.domain)
    source = upstream_geometry(node)
    return domains == {'EDGE', 'FACE'} and source is not None and source.type == 'GROUP_INPUT'


def check_rigid_modifiers(obj, scene_scale):
    if not obj.modifiers:
        return
    # Check the whole RNA collection so named and indexed animation paths are covered.
    if any(path.startswith(('modifiers[', 'modifiers.')) for path in modifier_animation_paths(obj)):
        raise InvalidScene(f'Animated rigid modifier: {obj.name}')
    for mod in obj.modifiers:
        if not mod.show_render:
            continue
        label = f'{obj.name}/{mod.name}'
        if mod.type == 'SUBSURF':
            # The rendered surface is verified before sampling the original cage.
            if mod.subdivision_type not in {'SIMPLE', 'CATMULL_CLARK'}:
                raise InvalidScene(f'Unsupported rigid subdivision: {label}')
            continue
        if mod.type == 'NODES' and legacy_auto_smooth(mod):
            continue
        if mod.type not in {'BEVEL', 'WEIGHTED_NORMAL', 'NORMAL_EDIT'}:
            raise InvalidScene(f'Unsupported rigid modifier: {label} ({mod.type})')
        if mod.type == 'BEVEL':
            # The RNA width is a float32, including when authored as exactly 1 mm.
            width = mod.width * scene_scale
            if (mod.affect != 'EDGES' or mod.offset_type != 'OFFSET' or mod.profile_type != 'SUPERELLIPSE'
                    or not 0. <= width <= BEVEL_WIDTH_M + 1e-10):
                raise InvalidScene(f'Unsupported rigid edge bevel: {label}')


def mesh_surface(points, mesh):
    triangles = skin_triangles(mesh)
    sides = points[triangles[:, 1:]] - points[triangles[:, :1]]
    area = .5 * np.linalg.norm(np.cross(sides[:, 0], sides[:, 1]), axis=1).sum()
    return area, BVHTree.FromPolygons(points.tolist(), triangles.tolist(), all_triangles=True)


def check_rigid_surface(obj, graph, scene_scale):
    """Bound the render-enabled stack before sampling the original vertex identities."""
    value = obj.evaluated_get(graph)
    mesh = value.data
    message = f'Rigid surface exceeds geometry bounds or collapses: {obj.name}'
    if not value.is_evaluated or not (len(mesh.vertices) and len(mesh.polygons)):
        raise InvalidScene(message)
    before, after = vertices(obj.data) * scene_scale, vertices(mesh) * scene_scale
    if not (np.isfinite(before).all() and np.isfinite(after).all()):
        raise InvalidScene(message)
    for expansion in (before.min(axis=0) - after.min(axis=0), after.max(axis=0) - before.max(axis=0)):
        if np.any(expansion > BEVEL_BOUNDS_MARGIN_M) or np.any(expansion < -BEVEL_WIDTH_M):
            raise InvalidScene(message)

    # An object scale cannot amplify the actual bevel in meters. Drop translation
    # to preserve BVH precision.
    linear = np.asarray(value.matrix_world)[:3, :3]
    before, after = before @ linear.T, after @ linear.T
    if not (np.isfinite(before).all() and np.isfinite(after).all()):
        raise InvalidScene(message)
    base_area, base_surface = mesh_surface(before, obj.data)
    area, surface = mesh_surface(after, mesh)
    if not (base_area > 0. and area >= .75 * base_area):
        raise InvalidScene(message)
    # Check in both directions to also detect loss of a region of the base mesh.
    limit = BEVEL_WIDTH_M + 1e-7
    for points, other in ((after, base_surface), (before, surface)):
        if any(other.find_nearest(Vector(point), limit)[0] is None for point in points):
            raise InvalidScene(message)


def check_project(scene, cameras=()):
    render = scene.render
    if ((scene.frame_start, scene.frame_end) != (1, FRAME_COUNT)
            or render.fps != FPS * render.fps_base):
        raise InvalidScene('Incorrect Blender timeline')
    # Check the actual raster, including projects saved at e.g. 2560×1232 / 50%.
    size = tuple(n * render.resolution_percentage // 100 for n in (render.resolution_x, render.resolution_y))
    if size != (1280, 616) or (scene.camera is None and not cameras):
        raise InvalidScene('Incorrect Blender image format or missing camera')


def check_sticker_frame(scene, objects, sources, names, inspection):
    """Validate measured faces first, then render only the remaining protected faces."""
    frame = scene.frame_current
    requests, expected, variable = [], [], set()
    for name in names:
        obj = objects[name]
        unresolved = {}
        samples = polygon_colors(obj, unresolved)
        if samples.shape[1] > 1 or unresolved:
            variable.add(name)
        if frame == 1:
            inspection[name] = np.median(samples, axis=1)
        source = sources[name]
        mask = source['protected_faces'].copy()
        if unresolved:
            for face in obj.data.polygons:
                if mask[face.index] and face.material_index in unresolved:
                    requests.append((obj, face.index, unresolved[face.material_index]))
                    expected.append(source['colors'][face.index])
                    mask[face.index] = False
        if not colors_preserved(source['colors'][mask, None, :], samples[mask]):
            raise InvalidScene(f'Protected sticker colors changed: {name} at frame {frame}')
    if requests:
        target = 'CYCLES' if scene.render.engine == 'CYCLES' else 'EEVEE'
        try:
            evidence = sticker_render.render_tiles(requests, SOURCE / 'cube.blend', target)
            coverage, colors = sticker_render.classify(np.asarray(expected), *evidence)
        except (RuntimeError, OSError, ValueError, TypeError) as exc:
            raise StickerMeasurementError(f'Sticker render failed at frame {frame}: {exc}') from exc
        print(f'Sticker render frame {frame}: {len(requests)} triangles, min coverage {min(coverage):.3f}',
              flush=True)
        for (obj, index, _), share, rgb in zip(requests, coverage, colors):
            if share < .9:
                raise InvalidScene(f'Protected sticker colors changed: {obj.name} at frame {frame}'
                                   f' (rendered face {index}, matching coverage {share:.1%})')
            if frame == 1:
                inspection[obj.name][index] = rgb
    return variable


def material_owners(material):
    """Include keyframes inside shader groups, even between periodic probes."""
    yield material
    pending = [material.node_tree]
    seen = set()
    while pending:
        tree = pending.pop()
        if tree is None or tree in seen:
            continue
        seen.add(tree)
        yield tree
        pending.extend(node.node_tree for node in tree.nodes if node.type == 'GROUP')


def check_stickers(scene, objects, sources):
    """Check the start pose, then sample variable shaders throughout the clip."""
    scene.frame_set(1)
    inspection = {}
    variable = check_sticker_frame(scene, objects, sources, (*CUBIES, 'cube_core'), inspection)
    periodic = {*range(1 + FPS, FRAME_COUNT, FPS), FRAME_COUNT}
    schedule = {}
    for name in (*CUBIES, 'cube_core'):
        obj = objects[name]
        frames = periodic.copy() if name in variable else set()
        used = {p.material_index for p in obj.data.polygons}
        for i, slot in enumerate(obj.material_slots):
            if i not in used or not slot.material:
                continue
            for owner in material_owners(slot.material):
                if owner.animation_data:
                    frames.update(periodic)
                    for curve in bound_action_curves(owner.animation_data):
                        frames.update(round(k.co.x) for k in curve.keyframe_points
                                      if 1 < round(k.co.x) <= FRAME_COUNT)
        for frame in frames:
            schedule.setdefault(frame, []).append(name)

    try:
        for frame, names in sorted(schedule.items()):
            scene.frame_set(frame)
            check_sticker_frame(scene, objects, sources, names, inspection)
    finally:
        scene.frame_set(1)
    return {name: colors.tolist() for name, colors in inspection.items()}


def geometry_setup(scene, sources, inspection=None):
    scene.frame_set(scene.frame_start)
    scene_scale = scene.unit_settings.scale_length or 1.
    objects = {}
    surface_stacks = []
    for name in OWNED:
        obj = scene.objects.get(name)
        if obj is None or obj.type != 'MESH' or obj.hide_render:
            raise InvalidScene(f'Missing or hidden protected object: {name}')
        source = sources[name]
        if source['topology'] != topology(obj.data):
            raise InvalidScene(f'Protected topology changed: {name}')
        _, err, _ = fit_similarity(source['vertices'], vertices(obj.data),
                                   allow_scale=name in {'hands_mesh', 'table_surface'})
        if err > (.0005 if name == 'hands_mesh' else .0001):
            raise InvalidScene(f'Protected vertex order or base shape changed: {name}')
        objects[name] = obj
        if name in RIGID:
            check_rigid_modifiers(obj, scene_scale)
            active = [mod for mod in obj.modifiers if mod.type in {'BEVEL', 'SUBSURF'} and mod.show_render]
            if active:
                surface_stacks.append((obj, active))
        for mod in obj.modifiers:
            if name == 'hands_mesh' and mod.type == 'SUBSURF':
                mod.show_viewport = False
            else:
                mod.show_viewport = mod.show_render
                if name in RIGID and mod.type == 'SUBSURF' and mod.show_render:
                    mod.levels = mod.render_levels
        attr_name = 'omniale_trusted_source_id'
        if obj.data.attributes.get(attr_name) is not None:
            obj.data.attributes.remove(obj.data.attributes[attr_name])
        attr = obj.data.attributes.new(attr_name, 'INT', 'POINT')
        attr.data.foreach_set('value', np.arange(len(obj.data.vertices), dtype=np.int32) + 1)
    colors = check_stickers(scene, objects, sources)
    if inspection is not None:
        inspection.update(colors)
    if surface_stacks:
        graph = bpy.context.evaluated_depsgraph_get()
        for obj, _ in surface_stacks:
            check_rigid_surface(obj, graph, scene_scale)
        for _, modifiers in surface_stacks:
            for mod in modifiers:
                mod.show_viewport = False
    return objects


def evaluated(obj, graph):
    value = obj.evaluated_get(graph)
    mesh = value.data
    attr = mesh.attributes.get('omniale_trusted_source_id')
    ids = np.empty(len(mesh.vertices), dtype=np.int32)
    if attr is None or len(ids) != len(obj.data.vertices):
        raise InvalidScene(f'Evaluated source identity lost: {obj.name}')
    attr.data.foreach_get('value', ids)
    if not np.array_equal(ids, np.arange(1, len(ids) + 1)):
        raise InvalidScene(f'Evaluated source order changed: {obj.name}')
    return value, vertices(mesh), np.array(value.matrix_world)


def camera_coordinates(scene, camera, xyz):
    return np.asarray([tuple(world_to_camera_view(scene, camera, Vector(point))) for point in xyz]).reshape(-1, 3)


def view_mask(points, placement, occluders):
    x, y, w, h = placement
    pixels = np.column_stack((x + points[:, 0] * w, y + (1. - points[:, 1]) * h))
    visible = ((points[:, 2] > 0.) & np.all((points[:, :2] >= 0.) & (points[:, :2] <= 1.), axis=1) &
               np.all((pixels >= 0.) & (pixels < (1280, 616)), axis=1))
    for ox, oy, ow, oh in occluders:
        covered = np.all((pixels >= (ox, oy)) & (pixels < (ox + ow, oy + oh)), axis=1)
        visible &= ~covered
    return float(np.mean(visible)) if len(visible) else 0.


def subject_view(scene, camera, hand_patches, cube_points, placement, occluders, *, hidden_hands, hidden_cube):
    fingers = {
        side: {finger: 0. if hidden_hands else view_mask(
            camera_coordinates(scene, camera, hand_patches[f'{side}_{finger}']), placement, occluders)
            for finger in FINGERS}
        for side in ('L', 'R')
    }
    cube_share = 0. if hidden_cube else view_mask(
        camera_coordinates(scene, camera, cube_points[::8]), placement, occluders)
    return {'camera': camera.name, 'cube': cube_share, 'fingers': fingers}


def checked_camera(scene, name):
    camera = scene.objects.get(name)
    if camera is None or camera.type != 'CAMERA':
        raise InvalidScene(f'Missing named production camera: {name}')
    return camera


def fixed_table(original, actual, height):
    """Allow a stationary uniform extension of the supplied support surface around its top centre."""
    top = np.isclose(original[:, 2], height, atol=.0001)
    if np.count_nonzero(top) < 4:
        raise ValueError('Trusted table asset has no support plane')
    xy = original[top, :2]
    centre = np.r_[(xy.min(0) + xy.max(0)) / 2, height]
    offsets = original - centre
    scale = 1.
    if np.max(np.linalg.norm(actual - original, axis=1)) > .0001:
        scale = float(np.sum((actual - centre) * offsets) / np.sum(offsets * offsets))
        if not math.isfinite(scale) or scale < 1.:
            raise InvalidScene('Protected tabletop lost its fixed support surface')
    reference = original if scale == 1. else centre + scale * offsets
    check_table(reference, actual)
    xy = reference[top, :2]
    return reference, (xy.min(0), xy.max(0)), scale


def check_table(reference, actual):
    if not np.isfinite(actual).all() or np.max(np.linalg.norm(actual - reference, axis=1)) > .0001:
        raise InvalidScene('Protected tabletop moved or deformed')


def table_support(points, bounds, height):
    low, high = bounds
    z = float(points[:, 2].min() - height)
    bottom = points[points[:, 2] <= height + TABLE_CONTACT_M]
    covered = bottom[np.all((bottom[:, :2] >= low) & (bottom[:, :2] <= high), axis=1)]
    supported = (z >= -TABLE_PENETRATION_M and len(covered) >= 3 and
                 np.all(np.ptp(covered[:, :2], axis=0) >= .008))
    return bool(supported), z


def table_depth(points, bounds, height):
    low, high = bounds
    inside = np.all((points[:, :2] >= low) & (points[:, :2] <= high), axis=1)
    return max(0., float(height - points[inside, 2].min())) if np.any(inside) else 0.


def collision_subdivisions(hand):
    # The cage is verified separately. Cap the sampling density of the
    # rendered smoothing to bound the cost of arbitrary submissions.
    remaining = 2
    enabled = []
    for mod in hand.modifiers:
        if mod.type == 'SUBSURF' and mod.show_render and mod.render_levels > 0 and remaining:
            mod.levels = min(remaining, mod.render_levels)
            remaining -= mod.levels
            enabled.append(mod)
    return enabled


def rendered_hand_surface(hand, modifiers, attributes, graph, scene_scale, to_body, cubies, sampler,
                          *, include_regions=False):
    for mod in modifiers:
        mod.show_viewport = True
    try:
        graph.update()
        value = hand.evaluated_get(graph)
        world = transform(vertices(value.data), np.asarray(value.matrix_world)) * scene_scale
        points = transform(world, to_body)
        try:
            regions = sampler.surface_regions(value.data, points, attributes)
            patches = sampler.surface_patches(value.data, points, attributes, cubies, regions=regions)
        except ValueError as exc:
            raise InvalidScene(str(exc)) from exc
        return (points, patches, regions) if include_regions else (points, patches)
    finally:
        for mod in modifiers:
            mod.show_viewport = False
        graph.update()


def frame_at(scene, index):
    scene.frame_set(index // 2 + 1, subframe=(index % 2) * .5)
    return bpy.context.evaluated_depsgraph_get()


def cube_trajectory(scene, objects, sources, mapping, scene_scale, count):
    cores, poses, deforms, vertices_world, hidden = [], [], [], [], []
    visible_objects = set()
    for i in range(count):
        graph = frame_at(scene, i)
        if i % 2 == 0:
            visible_objects.update(picture_objects(scene))
        core_object, xyz, matrix = evaluated(objects['cube_core'], graph)
        fit, error, _ = fit_similarity(sources['cube_core']['vertices'], xyz, allow_scale=False)
        core = matrix @ fit
        core[:3, :] *= scene_scale
        rotation = core[:3, :3]
        if (core_object.hide_render or not np.isfinite(core).all() or not np.isfinite(error)
                or abs(np.linalg.det(rotation) - 1) > .003 or error * scene_scale > .0001
                or np.linalg.norm(rotation.T @ rotation - np.eye(3)) > .001):
            raise InvalidScene('Core is not rigid or visible')
        cores.append(core)
        pieces, errors, points = [], [], []
        hidden_cube = False
        for name in CUBIES:
            obj, xyz, matrix = evaluated(objects[name], graph)
            fit, error, _ = fit_similarity(sources[name]['vertices'], xyz, allow_scale=False)
            matrix[:3, :] *= scene_scale
            pose = matrix @ fit
            if not np.isfinite(pose).all() or abs(np.linalg.det(pose[:3, :3])) < 1e-6:
                raise InvalidScene(f'Collapsed or invalid cubie {name}')
            pieces.append(pose)
            errors.append(error * scene_scale)
            points.append(transform(xyz, matrix))
            hidden_cube |= bool(obj.hide_render)
        poses.append(pieces)
        deforms.append(errors)
        vertices_world.append(np.concatenate(points))
        hidden.append(hidden_cube)
    if active_movie_textures(scene, visible_objects):
        raise InvalidScene('Movie or frame-sequence texture in the Blender scene')
    body, local, body_motion, valid_core = body_frames(np.asarray(poses), np.asarray(cores), mapping)
    if not valid_core.all():
        index = int(np.flatnonzero(~valid_core)[0])
        raise InvalidScene(f'Core detached from the cube body or its middle layer at frame {1 + index / 2:g}')
    return body, local, np.asarray(deforms), body_motion, vertices_world, hidden


def record_camera_poses(camera_poses, evaluated_cameras, sample_index):
    if sample_index % 2 == 0:
        for name, camera in evaluated_cameras.items():
            camera_poses.setdefault(name, {})[sample_index // 2 + 1] = np.asarray(camera.matrix_world).tolist()


def sample(scene, objects, sampler, sources, mapping, plan, declared_cameras=()):
    rows = []
    rest_scale = None
    previous = None
    scene_scale = scene.unit_settings.scale_length or 1.
    hand = objects['hands_mesh']
    table = objects['table_surface']
    height = float(mapping['table_z_m'])
    placements = plan or [[] for _ in range(FRAME_COUNT)]
    names = set(declared_cameras).union(layer['camera'] for frame in placements for layer in frame)
    cameras = {name: checked_camera(scene, name) for name in sorted(names)}
    camera_poses = {}
    subdiv = collision_subdivisions(hand)
    weights = sampler.install_surface_weights(hand.data) if subdiv else ()
    count = FRAME_COUNT * 2 - 1
    body_poses, positions, deforms, body_motion, cube_points, cube_hidden = cube_trajectory(
        scene, objects, sources, mapping, scene_scale, count)
    cage_regions = {name: entry[1:] for name, entry in sampler.regions.items()}
    for i, body in enumerate(body_poses):
        graph = frame_at(scene, i)
        native_hands, hand_coords, hand_mat = evaluated(hand, graph)
        hidden_hands = bool(native_hands.hide_render)
        world = transform(hand_coords, hand_mat) * scene_scale
        to_body = np.linalg.inv(body)
        hands = transform(world, to_body)
        centers, tips, lengths, segments = sampler.landmarks(hands)
        if i == 0:
            try:
                rest_scale = lock_rest_scale(lengths, sampler.rest_length)
            except ValueError as exc:
                raise InvalidScene(str(exc)) from exc
        patches = sampler.patches(hands)
        cubies = [(pose, np.linalg.inv(pose), sources[name]['surface'])
                  for name, pose in zip(CUBIES, positions[i])]
        points = cube_points[i]
        hidden_cube = cube_hidden[i]
        native_table, coordinates, table_pose = evaluated(table, graph)
        actual_table = transform(coordinates, table_pose) * scene_scale
        if native_table.hide_render:
            raise InvalidScene('Protected tabletop was hidden')
        if i == 0:
            table_world, bounds, table_scale = fixed_table(sources['table_surface']['world'], actual_table, height)
        else:
            check_table(table_world, actual_table)
        surface, surface_patches, regions = hands, patches, cage_regions
        if subdiv:
            surface, surface_patches, regions = rendered_hand_surface(
                hand, subdiv, weights, graph, scene_scale, to_body, cubies, sampler, include_regions=True)
        contacts, patch_depth = cubie_contacts(surface_patches, cubies)
        depth = max(patch_depth, evaluated_cube_depth(surface, cubies))
        self_depth, self_quality = sampler.self_separation(surface, regions, rest_scale)
        separation = float(np.clip((CUBE_INTERSECTION_DEPTH-depth) /
                                   (CUBE_INTERSECTION_DEPTH-CUBE_TOUCH_DEPTH), 0., 1.))
        hand_centers = transform(np.array([centers[r] for r in REGIONS]), body)
        continuous = previous is None or (np.linalg.norm(hand_centers - previous[0], axis=1).max() <= HAND['maximum_hand_speed_m_s'] / SAMPLE_HZ
                                           and np.linalg.norm(body[:3, 3] - previous[1]) <= HAND['maximum_cube_speed_m_s'] / SAMPLE_HZ)
        previous = (hand_centers, body[:3, 3])
        grip = bilateral(contacts)
        single_grip = any(paired(contacts, side, CONTACT['grip_gap_m']) for side in ('L', 'R'))
        supported_desk, bottom_z = table_support(points, bounds, height)
        table_penetration = max(table_depth(points, bounds, height),
                                table_depth(transform(surface, body), bounds, height))
        hand_patches = {region: transform(patches[region][0], body) / scene_scale for region in REGIONS
                        if not region.endswith('_palm')}
        views = []
        layout = placements[i // 2]
        evaluated_cameras = {name: camera.evaluated_get(graph) for name, camera in cameras.items()}
        record_camera_poses(camera_poses, evaluated_cameras, i)
        for index, layer in enumerate(layout):
            camera = evaluated_cameras[layer['camera']]
            rectangle = layer['rect']
            occluders = [item['rect'] for item in layout[index + 1:]]
            views.append(subject_view(scene, camera, hand_patches, points / scene_scale, rectangle, occluders,
                                      hidden_hands=hidden_hands, hidden_cube=hidden_cube))
        rows.append({'quality': {'hand_cube_separation': separation, 'hand_self_separation': self_quality,
                                 'shape_integrity': sampler.shape(hands, rest_scale),
                                 'anatomical_kinematics': sampler.anatomy(centers, lengths, segments, rest_scale),
                                 'motion_continuity': bool(continuous)},
                     'depth_m': {'hand_cube': depth, 'hand_self': self_depth, 'table': table_penetration},
                     'supported': bool(grip or single_grip or supported_desk) and not (hidden_hands or hidden_cube),
                     'desk_support': supported_desk, 'bottom_z': bottom_z, 'bilateral': bool(grip),
                     'free_hands': not any(close_regions(contacts, side, CONTACT['release_distance_m']) for side in ('L', 'R')),
                     'body_center': body[:3, 3], 'body_rotation': body[:3, :3],
                     'contacts': contacts, 'centers': centers, 'tip_centers': tips, 'views': views})
        if i % 120 == 0:
            print(f'Geometry sample {i + 1}/{count}', flush=True)
    turns, state = mechanics(positions, mapping, deforms, body_poses=body_poses, body_motion=body_motion)
    if rows[0]['depth_m']['table'] > TABLE_PENETRATION_M:
        state['initial_state'] = False
    return {'status': 'measured', 'protected': True, 'project_editable': True, 'state': state, 'camera_poses': camera_poses,
            'body_poses': [{'origin': body[:3, 3].tolist(), 'rotation': body[:3, :3].tolist()}
                           for body in body_poses[::2]],
            'desk': desk_report(rows, turns, state), 'hand_rest_scale': rest_scale, 'table_scale': table_scale,
            'hand_cube_surface': 'subdivided' if subdiv else 'control_cage',
            'hand_self_surface': 'subdivided' if subdiv else 'control_cage',
            'penetration_samples': {kind: [[i, round(float(row['depth_m'][kind]), 7)]
                                           for i, row in enumerate(rows) if row['depth_m'][kind] > limit]
                                    for kind, limit in (('hand_cube', CUBE_TOUCH_DEPTH),
                                                        ('hand_self', .0025), ('table', TABLE_PENETRATION_M))},
            **aggregate(turns, rows)}


def render_still(scene, path):
    scene.render.image_settings.media_type = 'IMAGE'
    scene.render.image_settings.file_format = 'PNG'
    scene.render.image_settings.color_mode = 'RGB'
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)
    if not path.is_file():
        raise RuntimeError(f'Blender renderer did not write {path.name}')


def inspection_colors(scene, measured):
    # Workbench needs diffuse colors. A single shader may produce different
    # stickers on different triangles, so never recolor the shared material.
    palette = {}
    scene.frame_set(1)
    for name in (*CUBIES, 'cube_core'):
        obj = scene.objects[name]
        colors = measured[name] if measured else np.median(polygon_colors(obj), axis=1)
        obj.data = obj.data.copy()
        obj.data.materials.clear()
        slots = {}
        for polygon, rgb in zip(obj.data.polygons, colors):
            key = tuple(rgb)
            if key not in palette:
                mat = bpy.data.materials.new('Offline cube inspection')
                mat.diffuse_color = (*key, 1.)
                palette[key] = mat
            if key not in slots:
                slots[key] = len(slots)
                obj.data.materials.append(palette[key])
            polygon.material_index = slots[key]


def replay(scene, output, spec, *, auxiliary):
    # Blender reapplies marker cuts at render time, overriding scene.camera.
    for marker in scene.timeline_markers:
        marker.camera = None
    if scene.render.engine == 'CYCLES':
        backend = configure_cycles(bpy, scene)
        print('Cycles replay device:', backend, flush=True)
        # Normal and hidden stills alternate object visibility between renders.
        scene.render.use_persistent_data = False
    scene.render.use_stamp = False
    scene.render.threads_mode = 'FIXED'
    scene.render.threads = 4
    scene.render.use_border = False
    scene.render.use_multiview = False
    if auxiliary:
        inspection_colors(scene, spec.get('inspection_colors'))
        original = scene.camera
        camera_data = bpy.data.cameras.new('Offline contact camera')
        camera = bpy.data.objects.new('Offline contact camera', camera_data)
        scene.collection.objects.link(camera)
        scene.camera = camera
        scene.render.engine = 'BLENDER_WORKBENCH'
        scene.render.use_compositing = False
        scene.render.resolution_x = 432
        scene.render.resolution_y = 304
        shading = scene.display.shading
        shading.light = 'STUDIO'
        shading.studio_light = 'paint.sl'
        shading.color_type = 'MATERIAL'
        skin = bpy.data.materials.new('Offline hand inspection')
        skin.diffuse_color = (.67, .47, .33, 1.)
        hand = scene.objects['hands_mesh']
        if not hand.material_slots:
            hand.data.materials.append(skin)
        for slot in hand.material_slots:
            slot.link = 'OBJECT'
            slot.material = skin
        shading.background_type = 'WORLD'
        if scene.world is None:
            scene.world = bpy.data.worlds.new('Inspection background')
        scene.world.color = (.047, .047, .047)
        shading.show_shadows = True
        shading.show_cavity = True
        shading.cavity_type = 'BOTH'
        scene.view_settings.view_transform = 'Standard'
        scene.view_settings.look = 'None'
        scene.view_settings.exposure = 0.0
        scene.view_settings.gamma = 1.0
        scene.render.resolution_percentage = 100
        scene.render.film_transparent = False
        scene.render.use_sequencer = False
        camera_data.type = 'ORTHO'
        meters_per_unit = scene.unit_settings.scale_length or 1.
        camera_data.ortho_scale = .205 / meters_per_unit
        table = bpy.data.objects['table_surface']
        for slot in table.material_slots:
            if slot.material is not None:
                slot.material.diffuse_color = (.38, .28, .16, 1.)
        camera_data.clip_start = .002 / meters_per_unit
        camera_data.clip_end = max(100., 6. / meters_per_unit)
        for frame in spec['frames']:
            scene.frame_set(frame)
            if 'body_poses' in spec:
                pose = spec['body_poses'][str(frame)]
                origin = Vector(pose['origin']) / meters_per_unit
                tilt = Matrix(pose['rotation'])
            else:
                core = scene.objects['cube_core'].evaluated_get(bpy.context.evaluated_depsgraph_get()).matrix_world
                origin = core.translation.copy()
                tilt = core.to_3x3().normalized()
            for name, off in [('front_right', (.13, -.13, .18)), ('back_left', (-.13, .13, .18)), ('top', (0., 0., .27))]:
                direction = tilt @ Vector(off) / meters_per_unit
                # Keep the orthographic framing while moving the near plane
                # behind the source forearms in every calibrated view.
                camera.location = origin + 4 * direction
                camera.rotation_euler = (-direction).to_track_quat('-Z', 'Y').to_euler()
                render_still(scene, output / f'{name}_{frame:03}.png')
        scene.camera = original
    else:
        for anchor in spec['anchors']:
            frame = anchor['frame']
            scene.frame_set(frame)
            scene.camera = checked_camera(scene, anchor['camera'])
            name = f"view_{anchor['id']:04}"
            render_still(scene, output / f'{name}.png')
            if anchor.get('occlusion'):
                with hidden_for_render(scene.objects[obj] for obj in ('hands_mesh', *CUBIES, 'cube_core')):
                    render_still(scene, output / f'{name}_hidden.png')


def main(delivery, output, mode, spec):
    result = {'status': 'invalid_submission', 'protected': False}
    try:
        file = delivery / 'scene.blend'
        if not file.is_file():
            raise InvalidScene('Missing scene.blend')
        sampler, sources, mapping = trust() if mode == 'geometry' else (None, None, None)
        open_file(file)
        opened = bpy.context.scene
        scene = production_scene(opened)
        if scene != opened:
            bpy.context.window.scene = scene
        check_dependencies(scene, delivery)
        if mode == 'geometry':
            enable_geometry_evaluation(scene)
            check_project(scene, spec.get('cameras', ()))
            for name in spec.get('cameras', ()):
                checked_camera(scene, name)
            result['project_editable'] = True
            inspection = {}
            objects = geometry_setup(scene, sources, inspection)
            result = sample(scene, objects, sampler, sources, mapping, spec.get('views'), spec.get('cameras', ()))
            result['inspection_colors'] = inspection
        else:
            replay(scene, output, spec, auxiliary=mode == 'auxiliary')
            result = {'status': 'measured'}
        result['scene_sources'] = {'opened': opened.name, 'picture': scene.name}
    except InvalidScene as exc:
        result['reason'] = str(exc)
    except StickerMeasurementError as exc:
        result = {'status': 'sticker_measurement_unavailable', 'reason': str(exc)}
    (output / f'{mode}.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    source, output, mode, spec = sys.argv[sys.argv.index('--') + 1:]
    main(Path(source).resolve(), Path(output), mode, json.loads(Path(spec).read_text(encoding='utf-8')))
