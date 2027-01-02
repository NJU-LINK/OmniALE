"""Author-side actual-surface measurements; never reads submission contact labels.

Tip membership is derived once from the acquired mesh, then injected by the
extractor as a point attribute. Blender carries it through permitted subdivision;
the coordinates sampled below are evaluated triangles, not bone endpoints.
"""
import math

import bpy
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree


def mesh_arrays(obj, depsgraph):
    evaluated = obj.evaluated_get(depsgraph)
    mesh = evaluated.to_mesh(preserve_all_data_layers=True, depsgraph=depsgraph)
    return evaluated, mesh


def vertex_array(mesh):
    array = np.empty(len(mesh.vertices) * 3, dtype=np.float64)
    mesh.vertices.foreach_get('co', array)
    return array.reshape(-1, 3)


def transform(points, matrix):
    matrix = np.array(matrix, dtype=float)
    return points @ matrix[:3, :3].T + matrix[:3, 3]


def source_tip_ids(obj):
    tips = {}
    for side in ('L', 'R'):
        for finger in ('thumb', 'index', 'middle', 'ring', 'pinky'):
            name = 'thumb' if finger == 'thumb' else 'f_' + finger
            group = obj.vertex_groups[f'DEF-{name}.03.{side}'].index
            tips[f'{side}_{finger}'] = [v.index for v in obj.data.vertices
                                       if any(g.group == group and g.weight > .95 for g in v.groups)]
    assert all(len(ids) >= 5 for ids in tips.values())
    return tips


def install_tip_attributes(obj, source_ids):
    # Values are assigned by trusted original vertex IDs, independent of current
    # deform groups. A rebind cannot redefine what counts as the fingertip.
    for finger, ids in source_ids.items():
        name = '__pc_tip_' + finger
        if name in obj.data.attributes:
            obj.data.attributes.remove(obj.data.attributes[name])
        attr = obj.data.attributes.new(name, 'FLOAT', 'POINT')
        values = np.zeros(len(obj.data.vertices), dtype=np.float32)
        values[ids] = 1
        attr.data.foreach_set('value', values)
    obj.data.update()
    bpy.context.view_layer.update()


def evaluated_tips(obj, source_ids, depsgraph, to_board=None, spacing=.002):
    sampler = TipSampler(obj, source_ids, depsgraph, to_board, spacing)
    return sampler.sample(depsgraph, to_board)


class TipSampler:
    """Reuse barycentric sampling locations while evaluating new surface positions."""
    def __init__(self, obj, source_ids, depsgraph, to_board=None, spacing=.0015):
        self.obj = obj
        evaluated, mesh = mesh_arrays(obj, depsgraph)
        try:
            mesh.calc_loop_triangles()
            matrix = (to_board or Matrix.Identity(4)) @ evaluated.matrix_world
            vertices = transform(vertex_array(mesh), matrix)
            triangles = np.array([t.vertices[:] for t in mesh.loop_triangles], dtype=int)
            self.vertex_count = len(vertices)
            self.fingers = {}
            for finger in source_ids:
                attr = mesh.attributes.get('__pc_tip_' + finger)
                if not attr:
                    raise ValueError('Source membership lost in modifier evaluation')
                membership = np.empty(len(vertices), dtype=np.float32)
                attr.data.foreach_get('value', membership)
                selected = triangles[np.max(membership[triangles], axis=1) >= .5]
                indices, bary = [], []
                for tri_ids in selected:
                    tri = vertices[tri_ids]
                    longest = max(np.linalg.norm(tri[0]-tri[1]), np.linalg.norm(tri[1]-tri[2]),
                                  np.linalg.norm(tri[2]-tri[0]))
                    steps = max(1, int(math.ceil(longest / spacing)))
                    coords = np.array([(i/steps, j/steps, 1-(i+j)/steps)
                                       for i in range(steps+1) for j in range(steps+1-i)])
                    coords = coords[coords @ membership[tri_ids] >= .5]
                    indices.extend([tri_ids] * len(coords)); bary.extend(coords)
                self.fingers[finger] = (np.array(indices, dtype=int), np.array(bary),
                                        np.flatnonzero(membership >= .5))
        finally:
            evaluated.to_mesh_clear()

    def sample(self, depsgraph, to_board=None):
        evaluated, mesh = mesh_arrays(self.obj, depsgraph)
        try:
            if len(mesh.vertices) != self.vertex_count:
                raise ValueError('Animated topology is outside the preserved-source contract')
            matrix = (to_board or Matrix.Identity(4)) @ evaluated.matrix_world
            vertices = transform(vertex_array(mesh), matrix)
            samples = {}
            for finger, (indices, bary, ids) in self.fingers.items():
                triangles = vertices[indices]
                normals = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
                lengths = np.linalg.norm(normals, axis=1)
                valid = lengths > 1e-12
                # An invalid/degenerate triangle cannot provide credible pad contact.
                normals[valid] /= lengths[valid, None]
                normals[~valid] = (0., 0., 1.)
                samples[finger] = {'points': np.sum(triangles * bary[:, :, None], axis=1),
                                   'normals': normals, 'center': vertices[ids].mean(axis=0),
                                   'surface_samples': len(indices), 'evaluated_vertices': len(ids)}
            return samples
        finally:
            evaluated.to_mesh_clear()


def key_surface(obj, depsgraph, to_board=None):
    evaluated, mesh = mesh_arrays(obj, depsgraph)
    try:
        mesh.calc_loop_triangles()
        matrix = (to_board or Matrix.Identity(4)) @ evaluated.matrix_world
        vertices = transform(vertex_array(mesh), matrix)
        triangles = [t.vertices[:] for t in mesh.loop_triangles]
        tree = BVHTree.FromPolygons(vertices.tolist(), triangles, all_triangles=True)
        return {'tree': tree, 'bounds': [vertices.min(axis=0), vertices.max(axis=0)],
                'vertices': vertices}
    finally:
        evaluated.to_mesh_clear()


def gap_to_top(points, normals, surface, rules):
    """Measure pad contact and detect penetration independently of pad orientation."""
    low, high = surface['bounds']
    inside = ((points[:, 0] >= low[0]) & (points[:, 0] <= high[0]) &
              (points[:, 1] >= low[1]) & (points[:, 1] <= high[1]))
    minimum = math.inf
    overlap = 0
    best = None
    for point, finger_normal in zip(points[inside], normals[inside]):
        location, key_normal, _, _ = surface['tree'].ray_cast(
            Vector((float(point[0]), float(point[1]), float(high[2]+.1))), Vector((0, 0, -1)), .5)
        if location is None or abs(key_normal.z) < .8:
            continue
        gap = float(point[2]-location.z)
        minimum = min(minimum, gap)
        overlap += 1
        if finger_normal[2] <= rules['palmar_normal_z_max'] and (best is None or gap < best['gap_m']):
            best = {'gap_m': gap, 'finger_point': point.tolist(), 'key_point': list(location)}
    palmar = best['gap_m'] if best else None
    low_gap, high_gap = rules['contact_gap_range_m']
    return {'minimum_gap_m': minimum if overlap else None, 'overlap_samples': overlap,
            'palmar_gap_m': palmar, 'best': best, 'contact': palmar is not None and low_gap <= palmar <= high_gap,
            'deep_penetration': minimum < -rules['deep_penetration_m']}


def measure_contact(obj, source_ids, pitch, depsgraph, to_board=None):
    import json
    from pathlib import Path
    rules = json.loads((Path(__file__).resolve().parents[1] / 'rubric.yaml').read_text())['layer1']['key_contact']
    tips = evaluated_tips(obj, source_ids, depsgraph, to_board)
    surface = key_surface(bpy.data.objects[f'key_{pitch:03d}'], depsgraph, to_board)
    return {finger: {**gap_to_top(data['points'], data['normals'], surface, rules),
                     'surface_samples': data['surface_samples'],
                     'evaluated_vertices': data['evaluated_vertices']}
            for finger, data in tips.items()}
