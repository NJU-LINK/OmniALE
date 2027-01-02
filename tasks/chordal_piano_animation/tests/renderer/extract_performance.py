"""Read sealed Blender geometry on its original timeline in the Linux evaluator."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True

import bpy
import numpy as np
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

sys.path.insert(0, str(Path(__file__).resolve().parent))
from content_error import ContentError
from hand_anatomy import HandAnatomy
from hand_quality import HandSampler, source_regions, solid_penetration
from scene_timeline import resolve_timeline, set_scene_frame
from render_visibility import enable_geometry_evaluation, render_collections, render_member
from surface_geometry import (TipSampler, gap_to_top, install_tip_attributes, mesh_arrays,
                              key_surface, source_tip_ids, transform, vertex_array)


def topology(mesh):
    return [list(p.vertices) for p in mesh.polygons]


def subdivision_cages(objects, depsgraph):
    """Sample the rigid source cages together, leaving rendered contact surfaces intact."""
    targets = {}
    for obj in objects:
        active = [m for m in obj.modifiers if m.type == 'SUBSURF' and m.show_render and m.render_levels]
        if active:
            targets[obj] = active
    if not targets:
        return {}
    disabled = [m for modifiers in targets.values() for m in modifiers if m.show_viewport]
    cages = {}
    try:
        for modifier in disabled:
            modifier.show_viewport = False
        if disabled:
            bpy.context.view_layer.update()
        for obj in targets:
            evaluated, mesh = mesh_arrays(obj, depsgraph)
            try:
                if len(mesh.vertices) != len(obj.data.vertices) or topology(mesh) != topology(obj.data):
                    raise ContentError(f'{obj.name} must retain the original control cage')
                cages[obj.name] = transform(vertex_array(mesh), evaluated.matrix_world)
            finally:
                evaluated.to_mesh_clear()
    finally:
        for modifier in disabled:
            modifier.show_viewport = True
        if disabled:
            bpy.context.view_layer.update()
    return cages


def check_rigid_surface(rest, current, limit, name):
    """The final subdivision may smooth a cage but must travel rigidly with it."""
    if (len(current) < 4 or current.shape != rest.shape
            or not np.isfinite(current).all() or not np.isfinite(rest).all()
            or np.max(np.linalg.norm(current - rest, axis=1)) > limit):
        raise ContentError(f'{name} rendered surface changed relative to its control cage')


def fit_similarity(original, current):
    """Recognize equivalent static transforms applied into the source mesh."""
    a = original-original.mean(axis=0); b = current-current.mean(axis=0)
    u, singular, vt = np.linalg.svd(a.T @ b)
    correction = np.diag([1., 1., np.linalg.det(u @ vt)])
    rotation = u @ correction @ vt
    scale = float(np.sum(singular * np.diag(correction))/np.sum(a*a))
    translation = current.mean(axis=0)-scale*original.mean(axis=0) @ rotation
    error = float(np.max(np.linalg.norm(scale*original @ rotation+translation-current, axis=1)))
    matrix = np.eye(4); matrix[:3, :3] = scale*rotation.T; matrix[:3, 3] = translation
    return {'scale': scale, 'maximum_residual_m': error, 'matrix': Matrix(matrix)}


def resolve_keyboard_shell(objects, source_name, coords, faces):
    """Recover a renamed shell only from a unique, unchanged source cage."""
    original = objects.get(source_name)
    if original is not None and original.type == 'MESH':
        # The regular preservation and evaluated-world checks still apply.
        return original
    match = None
    for obj in objects:
        if obj.type != 'MESH' or obj.hide_render or obj.name == 'hands_mesh':
            continue
        mesh = obj.data
        if len(mesh.vertices) != len(coords) or len(mesh.polygons) != len(faces):
            continue
        if topology(mesh) != faces or not obj.users_scene:
            continue
        points = vertex_array(mesh)
        if not np.isfinite(points).all():
            continue
        fit = fit_similarity(coords, points)
        if not (fit['scale'] > 0 and fit['maximum_residual_m'] <= 1e-6):
            continue
        if match is not None:
            raise ContentError('Ambiguous keyboard shell: multiple matching source meshes')
        match = obj
    if match is None:
        raise ContentError('Required keyboard shell absent or source geometry changed')
    return match


def read_sources(root, hand_geometry):
    bpy.ops.wm.open_mainfile(filepath=str(root/'assets/keybed.blend'), use_scripts=False, load_ui=False)
    sources = {}
    for obj in bpy.data.objects:
        if obj.type != 'MESH':
            continue
        coords = vertex_array(obj.data)
        world = transform(coords, obj.matrix_world)
        sources[obj.name] = {'coords': coords, 'topology': topology(obj.data),
                             'world': world, 'matrix': obj.matrix_world.copy()}
    bpy.ops.wm.open_mainfile(filepath=str(root/'assets/hands.blend'), use_scripts=False, load_ui=False)
    hands = bpy.data.objects['hands_mesh']
    hand_groups = {g.index for g in hands.vertex_groups
                   if g.name.startswith(('DEF-hand.', 'DEF-f_', 'DEF-thumb.'))}
    hand_ids = {v.index for v in hands.data.vertices
                if sum(g.weight for g in v.groups if g.group in hand_groups) >= .5}
    hand_world = transform(vertex_array(hands.data), hands.matrix_world)
    edges = [list(e.vertices) for e in hands.data.edges if all(i in hand_ids for i in e.vertices)]
    lengths = np.array([np.linalg.norm(hand_world[a]-hand_world[b]) for a,b in edges])
    nonzero = lengths > 1e-6
    sources['hands_mesh'] = {'coords': vertex_array(hands.data), 'topology': topology(hands.data),
                             'tips': source_tip_ids(hands), 'regions':source_regions(hands), 'edges': np.array(edges)[nonzero],
                             'edge_lengths': lengths[nonzero],
                             'world_scale': abs(hands.matrix_world.to_3x3().determinant())**(1/3)}
    anatomy = HandAnatomy(hands, hand_geometry)
    sources['hands_mesh']['regions'].update(anatomy.forearm_ids)
    return sources, anatomy


def linear_skinning_cage(hands, depsgraph, to_board, cage_points):
    """Sample the same pose with linear blend weights for the axial probes."""
    volume = [mod for mod in hands.modifiers if mod.type == 'ARMATURE'
              and mod.show_viewport and mod.use_deform_preserve_volume]
    if not volume:
        return cage_points
    # Preserve-volume blending changes the mesh even for rigid bone transforms.
    # All other geometry measurements use the original evaluated cage/surface.
    for modifier in volume:
        modifier.use_deform_preserve_volume = False
    try:
        bpy.context.view_layer.update()
        evaluated, mesh = mesh_arrays(hands, depsgraph)
        try:
            points = transform(vertex_array(mesh), to_board @ evaluated.matrix_world)
            if points.shape != cage_points.shape:
                raise ContentError('Linear skinning must retain the hand control cage')
            return points
        finally:
            evaluated.to_mesh_clear()
    finally:
        for modifier in volume:
            modifier.use_deform_preserve_volume = True
        bpy.context.view_layer.update()


def extract(blend, inputs, output, frame_start=None, frame_end=None):
    # rubric.yaml is JSON-compatible so Blender's Python needs no extra package.
    rules = json.loads((Path(__file__).resolve().parents[1] / 'rubric.yaml').read_text(encoding='utf-8'))
    hand_geometry = rules['layer1']['hand_geometry']
    edge_min, edge_max = hand_geometry['edge_ratio_range']
    contact_rules = rules['layer1']['key_contact']
    source, anatomy = read_sources(inputs, hand_geometry)
    try:
        opened = bpy.ops.wm.open_mainfile(filepath=str(blend), use_scripts=False, load_ui=False)
    except RuntimeError as exc:
        raise ContentError('Cannot open submitted Blender project: ' + str(exc)) from exc
    if 'FINISHED' not in opened:
        raise ContentError('Blender rejected the submitted project')
    root_scene = bpy.context.scene
    start = root_scene.frame_start if frame_start is None else frame_start
    end = root_scene.frame_end if frame_end is None else frame_end
    root_start = root_scene.frame_start
    fps = root_scene.render.fps/root_scene.render.fps_base
    if not 0 < (end-start+1)/fps <= 180:
        raise ContentError('Invalid scene duration')
    base_name = next(name for name in source if name.startswith('Base'))
    shell_source = source[base_name]
    base = resolve_keyboard_shell(bpy.data.objects, base_name, shell_source['coords'], shell_source['topology'])
    required = ['hands_mesh', base_name]+[f'key_{pitch:03d}' for pitch in range(21, 109)]
    preservation = []
    for name in required:
        obj = base if name == base_name else bpy.data.objects.get(name)
        if obj is None or obj.type != 'MESH':
            raise ContentError('Required source surface absent: ' + name)
        baseline = source[name]
        current = vertex_array(obj.data)
        same_topology = topology(obj.data) == baseline['topology']
        fit = fit_similarity(baseline['coords'], current) if current.shape == baseline['coords'].shape else None
        preservation.append({'object': obj.name, 'same_topology': same_topology,
                             'static_similarity_residual_m': fit['maximum_residual_m'] if fit else None,
                             'base_mesh_uniform_scale': fit['scale'] if fit else None,
                             'hidden_render': obj.hide_render})
    # Do not calculate a deceptively valid number from substituted base surfaces.
    if any(not p['same_topology'] or p['static_similarity_residual_m'] is None or
           p['static_similarity_residual_m'] > 1e-6 for p in preservation):
        raise ContentError('Source control-cage geometry changed; extraction requires equivalent-geometry review')
    overlaps = {}
    timeline = resolve_timeline(root_scene, range(start, end+1), overlap_sources=overlaps)
    first = next((row for row in timeline.values() if row is not None), None)
    def blank(frame):
        return {'frame':frame, 'time':(frame-root_start)/fps, 'source_mapping':None,
                'keys':{str(p):{'depression_m':None,'contact_fingers':[], 'surface_evidence':{}}
                        for p in range(21,109)}, 'fingertip_centers':{}, 'camera_projection':{}}
    if first is None:
        report = {'stage':'piano-stage3-geometry', 'overlapping_sources':overlaps, 'blend_sha256':hashlib.sha256(blend.read_bytes()).hexdigest(),
                  'fps':fps, 'frame_start':start, 'frame_end':end, 'source_preservation':preservation,
                  'root_scene':root_scene.name, 'timeline_method':'native-sequencer-probe',
                  'frames':[blank(frame) for frame in range(start,end+1)]}
        output.parent.mkdir(parents=True,exist_ok=True)
        output.write_text(json.dumps(report,separators=(',',':')))
        return report
    for name in {row['scene'] for row in timeline.values() if row is not None}:
        enable_geometry_evaluation(bpy.data.scenes[name])
    scene = bpy.data.scenes[first['scene']]
    set_scene_frame(scene, first['source_frame'])
    dg = bpy.context.evaluated_depsgraph_get()
    def board_transform(cages):
        current = cages.get(base.name)
        if current is None:
            evaluated, mesh = mesh_arrays(base, bpy.context.evaluated_depsgraph_get())
            try:
                current = transform(vertex_array(mesh), evaluated.matrix_world)
            finally:
                evaluated.to_mesh_clear()
        if current.shape != shell_source['world'].shape:
            raise ContentError('Keyboard shell must retain source vertex count')
        fitted = fit_similarity(shell_source['world'], current)
        if fitted['maximum_residual_m'] > 1e-5 or abs(fitted['scale']-1) > 1e-4:
            raise ContentError('Keyboard shell must retain source geometry and metre scale')
        return fitted['matrix']
    hands = bpy.data.objects['hands_mesh']
    hand_base_scale = next(p['base_mesh_uniform_scale'] for p in preservation if p['object']=='hands_mesh')
    install_tip_attributes(hands, source['hands_mesh']['tips'])
    # Viewport evaluation must use the actual render subdivision level.
    for obj in bpy.data.objects:
        for modifier in obj.modifiers:
            modifier.show_viewport = modifier.show_render
            if modifier.type == 'SUBSURF':
                modifier.levels = modifier.render_levels
    bpy.context.view_layer.update()
    keys = {p: bpy.data.objects[f'key_{p:03d}'] for p in range(21, 109)}
    subdivided = {obj for obj in (base, *keys.values()) if any(m.type == 'SUBSURF' for m in obj.modifiers)}
    surface_rest = {}
    reference_base_matrix = board_transform(subdivision_cages([base], dg))
    to_board = reference_base_matrix.inverted()
    shell = key_surface(base, dg, to_board)
    sampler = TipSampler(hands, source['hands_mesh']['tips'], dg, to_board)
    hand_sampler = HandSampler(hands, source['hands_mesh']['regions'], dg, to_board)
    # Rest upper-face probes come from the acquired source, independently of
    # any animation or custom properties in the submission.
    probes = {}
    pivots = {}
    for p, obj in keys.items():
        points = source[obj.name]['world']; low, high = points.min(axis=0), points.max(axis=0)
        # The stock key's hinge is outside its visible mesh extent.
        pivots[p] = source[obj.name]['matrix'].translation
        black = p % 12 in (1, 3, 6, 8, 10)
        probes[p] = (float((low[0]+high[0])/2), -.085 if black else -.13,
                     float(high[2]))
    frames = []
    for frame in range(start, end+1):
        mapping = timeline[frame]
        if mapping is None:
            frames.append(blank(frame))
            continue
        scene = bpy.data.scenes[mapping['scene']]
        set_scene_frame(scene, mapping['source_frame'])
        dg = bpy.context.evaluated_depsgraph_get()
        cages = subdivision_cages(subdivided, dg)
        current_base = board_transform(cages)
        if max(abs(current_base[i][j]-reference_base_matrix[i][j]) for i in range(4) for j in range(4)) > 1e-6:
            raise ContentError('Animated keyboard reference frame violates static whole-keyboard placement')
        to_board = current_base.inverted()
        if base.name in cages:
            evaluated, mesh = mesh_arrays(base, dg)
            try:
                rendered = transform(vertex_array(mesh), to_board @ evaluated.matrix_world)
                check_rigid_surface(shell['vertices'], rendered, 1e-5, base.name)
            finally:
                evaluated.to_mesh_clear()
        tips = sampler.sample(dg, to_board)
        hand_regions = hand_sampler.sample(dg, to_board)
        render_points, render_regions = anatomy.final_surface(hands, dg, to_board)
        shell_hits = solid_penetration(hand_regions, shell, 0.)
        penetrations = {'Base': shell_hits} if shell_hits else {}
        # A separate control-cage measurement checks shape preservation. Contact
        # itself always uses the fully subdivided final surface sampled above.
        subdivision = [m for m in hands.modifiers if m.type == 'SUBSURF' and m.show_viewport]
        for modifier in subdivision: modifier.show_viewport = False
        if subdivision: bpy.context.view_layer.update()
        try:
            hand_eval, cage = mesh_arrays(hands, dg)
            try:
                cage_points = transform(vertex_array(cage), to_board @ hand_eval.matrix_world)
                uniform_scale = (hand_base_scale * abs(hand_eval.matrix_world.to_3x3().determinant())**(1/3)
                                 /source['hands_mesh']['world_scale'])
            finally:
                hand_eval.to_mesh_clear()
            if len(cage_points) != len(source['hands_mesh']['coords']):
                raise ContentError('Source control cage must retain vertex order through deformation')
            edges = source['hands_mesh']['edges']
            lengths = np.linalg.norm(cage_points[edges[:,0]]-cage_points[edges[:,1]], axis=1)
            ratios = lengths / (source['hands_mesh']['edge_lengths']*uniform_scale)
            axial_cage = linear_skinning_cage(hands, dg, to_board, cage_points)
            anatomy_score, anatomy_details, palm_frames = anatomy.kinematics(cage_points, uniform_scale, axial_cage)
            self_depth, self_score = anatomy.self_separation(render_points, render_regions, uniform_scale)
            shape = {'minimum_edge_ratio': float(ratios.min()), 'maximum_edge_ratio': float(ratios.max()),
                     'outlier_fraction': float(np.mean((ratios < edge_min) | (ratios > edge_max))),
                     'uniform_scale': uniform_scale}
        finally:
            for modifier in subdivision: modifier.show_viewport = True
            if subdivision: bpy.context.view_layer.update()
        # This measures framing only. Visibility, lighting and replay are kept
        # explicit in the eventual presentation/media checks, not inferred here.
        camera = bpy.data.objects.get(mapping['camera']) if mapping['camera'] else None
        camera_points = {f: world_to_camera_view(scene, camera, current_base @ Vector(data['center']))[:]
                         for f,data in tips.items()} if camera else {}
        key_rows = {}
        for pitch, obj in keys.items():
            evaluated, mesh = mesh_arrays(obj, dg)
            try:
                vertices = transform(vertex_array(mesh), to_board @ evaluated.matrix_world)
                mesh.calc_loop_triangles()
                tree = BVHTree.FromPolygons(vertices.tolist(), [t.vertices[:] for t in mesh.loop_triangles], all_triangles=True)
                x, y, rest_z = probes[pitch]
                hit, normal, _, _ = tree.ray_cast(Vector((x, y, rest_z+.15)), Vector((0, 0, -1)), .4)
                depression = float(rest_z-hit.z) if hit is not None else None
                surface = {'tree': tree, 'bounds': [vertices.min(axis=0), vertices.max(axis=0)]}
                solid = solid_penetration(hand_regions, surface, 0.)
                # Recover rigid motion from source coordinates, including transforms
                # baked into the current data-block rather than just object channels.
                baseline = source[obj.name]['world']
                control = transform(cages[obj.name], to_board) if obj.name in cages else vertices
                if len(control) == len(baseline):
                    rigid = fit_similarity(baseline, control)
                    key_transform = rigid['matrix']
                    if rigid['maximum_residual_m'] > 1e-6 or abs(rigid['scale']-1.) > 1e-4:
                        raise ContentError(f'Key {pitch} must remain rigid at source scale')
                else:
                    raise ContentError(f'Key {pitch} evaluated topology changed')
                if obj.name in cages or pitch in surface_rest:
                    restored = transform(vertices, key_transform.inverted())
                    check_rigid_surface(surface_rest.setdefault(pitch, restored), restored, 1e-6, obj.name)
                pivot_drift = (key_transform @ pivots[pitch] - pivots[pitch]).length
                front = Vector((x, y, rest_z))
                lateral = abs((key_transform @ front).x - x)
                if solid:penetrations[str(pitch)] = solid
                contacts = {}
                low, high = surface['bounds']
                for finger, data in tips.items():
                    points = data['points']
                    if (points[:, 0].max() < low[0] or points[:, 0].min() > high[0] or
                            points[:, 1].max() < low[1] or points[:, 1].min() > high[1]):
                        continue
                    contacts[finger] = gap_to_top(points, data['normals'], surface, contact_rules)
                key_rows[str(pitch)] = {'depression_m': depression,
                                        'pivot_drift_m': pivot_drift, 'lateral_drift_m': lateral, 'rest_x_m': x,
                                        'contact_fingers': [f for f, r in contacts.items() if r['contact']],
                                        'surface_evidence': contacts}
            finally:
                evaluated.to_mesh_clear()
        enabled = render_collections(scene)
        if not render_member(hands, enabled):
            for key in key_rows.values(): key['contact_fingers'] = []
        for pitch,obj in keys.items():
            if not render_member(obj, enabled): key_rows[str(pitch)]['depression_m'] = None
        local_tips = {}
        for finger, data in tips.items():
            palm, axes = palm_frames[finger[0]]
            local_tips[finger] = (axes @ (data['center']-palm)).tolist()
        frames.append({'frame': frame, 'time': (frame-root_start)/fps, 'keys': key_rows,
                       'source_mapping':mapping,
                       'fingertip_centers': {f: data['center'].tolist() for f, data in tips.items()},
                       'fingertip_palm_local': local_tips,
                       'shape_measurement': shape, 'camera_projection': camera_points,
                       'hand_quality':{'key_penetrations':penetrations,
                           'key_body_depth_m': max((row['maximum_depth_m'] for regions in penetrations.values()
                                                    for row in regions.values()),default=0.),
                           'self_depth_m': self_depth, 'self_separation_score': self_score,
                           'anatomy_score': anatomy_score, 'anatomy_details': anatomy_details,
                           'palm_frames': {side: {'origin': palm.tolist(), 'axes': axes.tolist()}
                                           for side, (palm, axes) in palm_frames.items()},
                           'region_centers':{k:v['center'].tolist() for k,v in hand_regions.items()}}})
        if (frame-start) % 60 == 0:
            print(json.dumps({'geometry_frame': frame, 'end': end}), flush=True)
    report = {'stage': 'piano-stage3-geometry', 'overlapping_sources': overlaps,
              'blend_sha256': hashlib.sha256(blend.read_bytes()).hexdigest(),
              'fps': fps, 'frame_start': start, 'frame_end': end,
              'root_scene':root_scene.name, 'timeline_method':'native-scene-evaluation',
              'source_preservation': preservation, 'frames': frames}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, separators=(',', ':')))
    print(json.dumps({'frames': len(frames)}))
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--blend', type=Path, required=True)
    parser.add_argument('--inputs', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--start', type=int); parser.add_argument('--end', type=int)
    args = parser.parse_args(sys.argv[sys.argv.index('--')+1:])
    try:
        extract(args.blend, args.inputs, args.output, args.start, args.end)
    except ContentError as exc:
        args.output.parent.mkdir(parents=True,exist_ok=True)
        (args.output.parent/'content-failure.json').write_text(json.dumps({'reason':str(exc)}))
