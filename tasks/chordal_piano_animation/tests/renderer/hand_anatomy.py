"""Hand landmarks and closed surface comparisons from the trusted source cage.

Surface parity and finger landmarks follow the shared Rubik hand asset evaluator.
"""
from collections import Counter
from itertools import combinations

import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from surface_geometry import mesh_arrays, transform, vertex_array

FINGERS = ('thumb', 'index', 'middle', 'ring', 'pinky')
REGIONS = tuple(f'{side}_{region}' for side in ('L', 'R') for region in (*FINGERS, 'palm'))


def ramp(value, full, zero):
    return float(np.clip((zero-value)/(zero-full), 0., 1.))

EPS = 1e-7
RAYS = tuple(Vector(x).normalized() for x in ((1, .19, .37), (.21, 1, .29), (.31, .13, 1)))


def weights_for(obj, group_names):
    names = {g.index for g in obj.vertex_groups if g.name in group_names}
    return np.asarray([sum(g.weight for g in vert.groups if g.group in names) for vert in obj.data.vertices])


def unit(axis):
    return axis / max(np.linalg.norm(axis), EPS)


def direction_angle(a, b):
    return np.degrees(np.arccos(np.clip(unit(a) @ unit(b), -1, 1)))


def palm_normal(centers, segments, side):
    lateral = segments[f'{side}_index'][0] - segments[f'{side}_pinky'][0]
    forward = segments[f'{side}_middle'][0] - centers[f'{side}_palm']
    return unit(np.cross(lateral, forward)) * (-1 if side == 'L' else 1)


def distal_lateral_angle(segments, normal):
    proximal, distal = np.diff(segments, axis=0)
    hinge = unit(np.cross(unit(proximal), normal))
    return float(np.degrees(np.arcsin(np.clip(unit(distal) @ hinge, -1., 1.))))


def axial_probes(obj, rest, phalanges):
    """Recover each phalanx's axial stretch from the source skinning weights."""
    rig = next(mod.object for mod in obj.modifiers if mod.type == 'ARMATURE')
    groups = {group.name for group in obj.vertex_groups}
    probes = {}
    for side in ('L', 'R'):
        # Arm twist bones can have a numeric suffix after the side (e.g. L.001).
        bones = [bone for bone in rig.data.bones if bone.use_deform
                 and bone.name in groups and side in bone.name.split('.')]
        weights = np.stack([weights_for(obj, {bone.name}) for bone in bones])
        active = weights.any(axis=1)
        weights = weights[active]
        bones = [bone for bone, used in zip(bones, active) if used]
        ids = np.flatnonzero(weights.any(axis=0))
        weights = weights[:, ids]
        weights /= weights.sum(axis=0)
        # Model the skin as a weighted sum of local affine maps. Solving from
        # the evaluated cage works even if the submission replaces the rig.
        blocks = []
        for bone, weight in zip(bones, weights):
            head = np.asarray(rig.matrix_world @ bone.head_local)
            local = (rest[ids] - head) * 100.
            blocks.append(np.column_stack((local, np.ones(len(ids)))) * weight[:, None])
        inverse = np.linalg.pinv(np.concatenate(blocks, axis=1)).reshape(len(bones), 4, -1)
        axes = {bone.name: unit(np.asarray(rig.matrix_world.to_3x3() @ (bone.tail_local - bone.head_local)))
                @ block[:3] * 100. for bone, block in zip(bones, inverse)}
        for region, names in phalanges.items():
            if region.startswith(side):
                rows = [np.mean([axes[name] for name in segment], axis=0) for segment in names]
                probes[region] = ids, np.stack(rows)
    return probes


def parity(surface, point, length=.20):
    votes = 0
    for direction in RAYS:
        cursor = Vector(point)
        remaining = length
        crossings = 0
        for _ in range(60):
            where, _, _, distance = surface.ray_cast(cursor, direction, remaining)
            if where is None:
                break
            crossings += 1
            remaining -= distance + EPS * 3
            cursor = where + direction * (EPS * 3)
            if remaining <= 0:
                break
        votes += crossings % 2
    return votes >= 2


class Surface:
    def __init__(self, xyz, faces):
        self.tree = BVHTree.FromPolygons(xyz.tolist(), faces, all_triangles=True)
        self.minimum = xyz.min(axis=0)
        self.maximum = xyz.max(axis=0)

    def within(self, point, gap=0.):
        return np.all((point >= self.minimum - gap) & (point <= self.maximum + gap), axis=-1)

    def query(self, point, cutoff):
        nearest, normal, _, distance = self.tree.find_nearest(Vector(point), cutoff)
        if nearest is None:
            return None
        inside = bool(distance > EPS * 5 and self.within(point) and parity(self.tree, point))
        return (-distance if inside else distance), np.array(nearest), np.array(normal)


def skin_triangles(mesh):
    mesh.calc_loop_triangles()
    return np.array([list(tri.vertices) for tri in mesh.loop_triangles], dtype=int)


def sample_patch(points, faces):
    if not len(faces):
        return points[:0]
    poly = points[faces]
    return np.vstack((points[np.unique(faces)], poly.mean(axis=1), ((poly + np.roll(poly, 1, axis=1)) / 2).reshape(-1, 3)))


class HandAnatomy:
    """Derive identities and weights from the original mesh before opening the submission."""
    def __init__(self, obj, rules):
        self.rules = rules
        self.rest = transform(vertex_array(obj.data), obj.matrix_world)
        self.skins = skin_triangles(obj.data)
        self.weights = {}
        self.tips = {}
        self.segment = {}
        phalanges = {}
        groups = {group.name for group in obj.vertex_groups}
        for side in ('L', 'R'):
            palm = f'{side}_palm'
            self.weights[palm] = weights_for(obj, {f'DEF-hand.{side}'})
            for finger in FINGERS:
                region = f'{side}_{finger}'
                key = 'thumb' if finger == 'thumb' else 'f_' + finger
                names = [{name for name in groups if name.startswith(f'DEF-{key}.{i:02}.')
                          and name.endswith(f'.{side}')} for i in (1, 2, 3)]
                segment = [weights_for(obj, group_names) for group_names in names]
                if not all(a.sum() for a in segment):
                    raise RuntimeError(f'Missing trusted original phalanges for {region}')
                self.segment[region] = np.asarray(segment)
                phalanges[region] = [sorted(group_names) for group_names in names]
                self.weights[region] = sum(segment)
                self.tips[region] = segment[1] + segment[2]
            self.tips[palm] = self.weights[palm]
        self.regions = self.classify_regions(self.skins, np.stack([self.weights[r] for r in REGIONS]))
        self.adjacent = set()
        for a, b in combinations(REGIONS, 2):
            if a[0] == b[0] and ('palm' in a or 'palm' in b):
                self.adjacent.add((a, b))
        self.axial_probes = axial_probes(obj, self.rest, phalanges)
        self.rest_length = self.axial_lengths(self.rest)
        centers, segments = self.landmarks(self.rest)
        self.rest_angles = self.articulation(centers, segments)
        self.rest_lateral = {region: distal_lateral_angle(seg, palm_normal(centers, segments, region[0]))
                             for region, seg in segments.items() if not region.endswith('_thumb')}
        self.forearm_ids = {}
        for side in ('L', 'R'):
            names = {g.name for g in obj.vertex_groups if g.name.startswith('DEF-forearm')
                     and side in g.name.split('.')}
            ids = np.flatnonzero(weights_for(obj, names) > .5)
            nearest = np.argsort(np.linalg.norm(self.rest[ids] - centers[f'{side}_palm'], axis=1))
            if not len(ids):
                raise ValueError(f'Missing trusted forearm for {side} hand')
            self.forearm_ids[f'{side}_forearm'] = ids[nearest[:max(1, int(np.ceil(len(ids)*.35)))]]

    @staticmethod
    def classify_regions(triangles, weights):
        labels = weights.argmax(axis=0)
        trusted = weights.max(axis=0) > .35
        return {name: (faces, None) for i, name in enumerate(REGIONS)
                if len(faces := triangles[np.sum(((labels == i) & trusted)[triangles], axis=1) >= 2])}

    def final_surface(self, obj, depsgraph, to_board):
        evaluated, mesh = mesh_arrays(obj, depsgraph)
        try:
            points = transform(vertex_array(mesh), to_board @ evaluated.matrix_world)
            if not hasattr(self, 'render_regions'):
                weights = np.empty((len(REGIONS), len(points)), dtype=np.float32)
                for i, region in enumerate(REGIONS):
                    layer = mesh.attributes.get('__pc_tip_quality_' + region)
                    if not layer or len(layer.data) != len(points):
                        raise ValueError('Evaluated hand mesh lost trusted collision labels')
                    layer.data.foreach_get('value', weights[i])
                self.render_regions = self.classify_regions(skin_triangles(mesh), weights)
                self.render_vertex_count = len(points)
            if len(points) != self.render_vertex_count:
                raise ValueError('Changing evaluated collision topology')
            return points, self.render_regions
        finally:
            evaluated.to_mesh_clear()

    def landmarks(self, points):
        centers = {r: self.weights[r] @ points / self.weights[r].sum() for r in REGIONS}
        segments = {r: (w / w.sum(axis=1, keepdims=True)) @ points for r, w in self.segment.items()}
        return centers, segments

    def axial_lengths(self, cage):
        return {region: np.linalg.norm(weights @ cage[ids], axis=1)
                for region, (ids, weights) in self.axial_probes.items()}

    @staticmethod
    def articulation(centers, segments):
        values = {}
        for region, seg in segments.items():
            side = region[0]
            palm = centers[f'{side}_palm']
            # The neutral asset's palmar side is below the knuckles. The two
            # hands have opposite lateral axes in the anatomical frame.
            palmar = palm_normal(centers, segments, side)
            if region.endswith('thumb'):
                opposition = unit(segments[f'{side}_index'][0] - seg[0])
                palmar = unit(.50 * opposition + palmar)
            directions = np.diff(np.vstack((palm, seg)), axis=0)
            angles, flexion = [], []
            for first, second in zip(directions, directions[1:]):
                axis = unit(first)
                movement = unit(second)
                flex = unit(palmar - (palmar @ axis) * axis)
                angles.append(direction_angle(first, second))
                flexion.append(np.degrees(np.arctan2(movement @ flex, movement @ axis)))
            values[region] = np.asarray(angles), np.asarray(flexion)
        return values

    @staticmethod
    def capped_surface(points, triangles):
        if not len(triangles):
            return None
        ids, local = np.unique(triangles, return_inverse=True)
        vertices = points[ids]
        faces = local.reshape(triangles.shape).tolist()
        directed = [(a, b) for triangle in faces for a, b in zip(triangle, triangle[1:] + triangle[:1])]
        counts = Counter(tuple(sorted(edge)) for edge in directed)
        border = [(a, b) for a, b in directed if counts[tuple(sorted((a, b)))] == 1]
        if border:
            root = vertices[np.unique(border)].mean(axis=0)
            faces += [(b, a, len(vertices)) for a, b in border]
            vertices = np.vstack((vertices, root))
        return Surface(vertices, faces)

    def crossings(self, points, regions, patches=None):
        """Yield penetrations between labeled surface regions, including inside a region."""
        bounds = {region: (xyz.min(axis=0), xyz.max(axis=0))
                  for region, (faces, _) in regions.items() if len(faces)
                  for xyz in (points[np.unique(faces)],)}
        surfaces, samples = {}, {}
        for a, b in combinations(bounds, 2):
            if (a, b) in self.adjacent:
                continue
            alo, ahi = bounds[a]
            blo, bhi = bounds[b]
            if np.any(np.minimum(ahi, bhi) <= np.maximum(alo, blo)):
                continue
            for name in (a, b):
                if name not in surfaces:
                    faces = regions[name][0]
                    surfaces[name] = self.capped_surface(points, faces)
                    samples[name] = patches[name][0] if patches is not None else sample_patch(points, faces)
            maximum = 0.
            for source, target in ((a, b), (b, a)):
                solid = surfaces[target]
                xyz = samples[source]
                for point in xyz[solid.within(xyz)]:
                    result = solid.query(point, .06)
                    if result is not None:
                        maximum = max(maximum, -result[0])
            if maximum:
                yield a, b, maximum

    def self_separation(self, points, regions, scale):
        maximum, score = 0., 1.
        relative_scale = float(np.clip(scale, .8, 1.15))
        for a, b, depth in self.crossings(points, regions):
            first, second = a[2:], b[2:]
            neighbors = (a[0] == b[0] and first in FINGERS and second in FINGERS
                         and abs(FINGERS.index(first) - FINGERS.index(second)) == 1)
            thresholds = self.rules['self_neighbor_depth_m' if neighbors else 'self_other_depth_m']
            full, zero = [v * relative_scale if neighbors else v for v in thresholds]
            maximum, score = max(maximum, depth), min(score, ramp(depth, full, zero))
        return maximum, score

    def kinematics(self, cage, scale, axial_cage=None):
        rules = self.rules
        centers, segments = self.landmarks(cage)
        lengths = self.axial_lengths(cage if axial_cage is None else axial_cage)
        values = self.articulation(centers, segments)
        frames, wrist, palm_z, order = {}, {}, {}, {}
        wrist_angles = {}
        for side in ('L', 'R'):
            palm = centers[f'{side}_palm']
            forward = unit(segments[f'{side}_middle'][0] - palm)
            lateral = segments[f'{side}_index'][0] - segments[f'{side}_pinky'][0]
            normal = palm_normal(centers, segments, side)
            across = unit(np.cross(forward, normal))
            frames[side] = (palm, np.stack((across, forward, normal)))
            forearm = unit(palm - cage[self.forearm_ids[f'{side}_forearm']].mean(axis=0))
            flexion = abs(np.degrees(np.arctan2(forearm @ normal, forearm @ forward)))
            deviation = abs(np.degrees(np.arctan2(forearm @ across, forearm @ forward)))
            wrist[side] = min(ramp(flexion, *rules['wrist_flexion_degrees']),
                              ramp(deviation, *rules['wrist_deviation_degrees']))
            wrist_angles[side] = [float(flexion), float(deviation)]
            palm_z[side] = float(normal[2])
            positions = [segments[f'{side}_{finger}'][-1] @ unit(lateral) for finger in FINGERS[1:]]
            order[side] = all(b <= a + .01 for a, b in zip(positions, positions[1:]))
        finger_scores, bends, joints = [], {}, {}
        max_severity = 0.
        for region, (angle, bend) in values.items():
            size = max(scale, EPS)
            error = abs(lengths[region] / (self.rest_length[region] * size) - 1)
            extension = rules['anatomy_extension_degrees']
            limit = np.minimum(self.rest_angles[region][1] - extension, -extension)
            severity = max(np.max(error / rules['anatomy_length_tolerance']),
                           np.max(angle / rules['anatomy_angle_degrees']), np.max(bend / limit))
            max_severity = max(max_severity, float(severity))
            lateral = []
            if region in self.rest_lateral:
                normal = frames[region[0]][1][2]
                offset = distal_lateral_angle(segments[region], normal) - self.rest_lateral[region]
                lateral.append(abs(offset))
            # Measure both distal bends from trusted cage segments. Compensate
            # for the neutral landmark bias of this particular skin mesh.
            bends[region] = float((bend - self.rest_angles[region][1]).sum())
            finger_scores.append(min(ramp(severity, 1., 2.),
                                     ramp(max(lateral, default=0.), rules['anatomy_lateral_degrees'], 45.)))
            joints[region] = {'length_error': error.tolist(), 'joint_bend_deg': angle.tolist(),
                              'signed_flexion_deg': bend.tolist(), 'lateral_deg': lateral}
        full_lo, full_hi = rules['uniform_scale_full_range']
        zero_lo, zero_hi = rules['uniform_scale_zero_range']
        scale_score = min(ramp(scale, full_lo, zero_lo), ramp(scale, full_hi, zero_hi))
        gross_failure = ramp(max_severity, 2., 4.)
        score = float(np.mean(finger_scores)) * min(wrist.values()) * gross_failure
        score *= min(ramp(z, *rules['palm_pronation_z_range']) for z in palm_z.values())
        score *= sum(order.values()) / len(order)
        details = {'wrist_score': min(wrist.values()), 'wrist_angles_deg': wrist_angles,
                   'palm_z': palm_z, 'finger_order_ok': order, 'finger_bend_deg': bends,
                   'uniform_scale': scale, 'scale_score': scale_score, 'joints': joints}
        details.update(gross_failure=gross_failure, max_severity=max_severity)
        return score, details, frames
