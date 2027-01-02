"""Trusted vertex sampling for surface contact, anatomy and collision in Blender."""
from collections import Counter
from itertools import combinations

from mathutils import Vector
from mathutils.bvhtree import BVHTree
import numpy as np

from contact import FINGERS, REGIONS
from settings import RUBRIC

RULE = RUBRIC['layer1']['hand_geometry']
CONTACT = RUBRIC['layer1']['contact_and_desk']


def lock_rest_scale(lengths, rest_lengths):
    """Fit a single scale using both anatomical segments of every finger."""
    current = np.concatenate([lengths[finger][1:] for finger in rest_lengths])
    neutral = np.concatenate([rest_lengths[finger][1:] for finger in rest_lengths])
    if len(neutral) != 20 or not np.all(np.isfinite(current)) or not np.all(np.isfinite(neutral) & (neutral > 0)):
        raise ValueError('Invalid finger lengths for rest scale')
    scale = float(np.median(current / neutral))
    # Uniform hand scaling is allowed. Preserve the measured scale even
    # outside the advisory band. Degenerate fingers cannot define a unit.
    if not np.isfinite(scale) or scale <= EPS:
        raise ValueError('Hand rest scale is degenerate')
    return scale


EPS = 1e-7
RAYS = tuple(Vector(x).normalized() for x in ((1, .19, .37), (.21, 1, .29), (.31, .13, 1)))


def vertices(mesh):
    result = np.empty(3 * len(mesh.vertices), dtype=np.float32)
    mesh.vertices.foreach_get('co', result)
    return result.reshape(-1, 3).astype(float)


def transform(points, mat):
    return points @ mat[:3, :3].T + mat[:3, 3]


def fit_similarity(original, actual, *, allow_scale):
    a, b = original - original.mean(0), actual - actual.mean(0)
    u, s, vt = np.linalg.svd(a.T @ b)
    correction = np.diag([1., 1., np.linalg.det(u @ vt)])
    rotation = vt.T @ correction @ u.T
    scale = float(s @ np.diag(correction) / np.sum(a * a)) if allow_scale else 1.
    matrix = np.eye(4)
    matrix[:3, :3] = scale * rotation
    matrix[:3, 3] = actual.mean(0) - matrix[:3, :3] @ original.mean(0)
    residual = np.max(np.linalg.norm(transform(original, matrix) - actual, axis=1))
    return matrix, float(residual), scale


def weights_for(obj, group_names):
    names = {g.index for g in obj.vertex_groups if g.name in group_names}
    return np.asarray([sum(g.weight for g in vert.groups if g.group in names) for vert in obj.data.vertices])


def unit(axis):
    return axis / max(np.linalg.norm(axis), EPS)


def direction_angle(a, b):
    return np.degrees(np.arccos(np.clip(unit(a) @ unit(b), -1, 1)))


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


class HandSampler:
    """Derive identities and weights from the original mesh before opening the submission."""
    def __init__(self, obj):
        self.rest = vertices(obj.data)
        self.skins = skin_triangles(obj.data)
        self.group = {}
        self.weights = {}
        self.tips = {}
        self.segment = {}
        for side in ('L', 'R'):
            palm = f'{side}_palm'
            self.weights[palm] = weights_for(obj, {f'DEF-hand.{side}'})
            for finger in FINGERS:
                region = f'{side}_{finger}'
                key = 'thumb' if finger == 'thumb' else 'f_' + finger
                segment = [weights_for(obj, {f'DEF-{key}.{i:02}.{side}'}) for i in (1, 2, 3)]
                if not all(a.sum() for a in segment):
                    # Rigify may name the two deformation subdivisions 01 and 01.001.
                    segment = [weights_for(obj, {name.name for name in obj.vertex_groups
                               if name.name.startswith(f'DEF-{key}.{i:02}.') and name.name.endswith(f'.{side}')})
                               for i in (1, 2, 3)]
                if not all(a.sum() for a in segment):
                    raise RuntimeError(f'Missing trusted original phalanges for {region}')
                self.segment[region] = np.asarray(segment)
                self.weights[region] = sum(segment)
                self.tips[region] = segment[1] + segment[2]
            self.tips[palm] = self.weights[palm]
        weight_table = np.array([self.weights[r] for r in REGIONS])
        labels = np.argmax(weight_table, axis=0)
        labeled = np.max(weight_table, axis=0) > .35
        relevant = np.all(labeled[np.array([list(e.vertices) for e in obj.data.edges])], axis=1)
        self.edges = np.array([list(e.vertices) for e in obj.data.edges])[relevant]
        self.rest_lengths = np.linalg.norm(self.rest[self.edges[:, 0]] - self.rest[self.edges[:, 1]], axis=1)
        self.regions = {}
        for k, name in enumerate(REGIONS):
            faces = self.skins[np.sum((labels == k)[self.skins] & labeled[self.skins], axis=1) >= 2]
            area_ids = np.flatnonzero((labels == k) & labeled)
            tip_faces = faces[np.mean(self.tips[name][faces], axis=1) >= .45]
            # Distal regions have real closed tips. Cap only cut boundaries at the root;
            # intersecting caps never count for palm-to-own-finger pairs.
            self.regions[name] = (area_ids, faces, tip_faces)
        self.adjacent = set()
        for a, b in combinations(REGIONS, 2):
            if a[0] == b[0] and ('palm' in a or 'palm' in b):
                self.adjacent.add((a, b))
        centers, _, self.rest_length, segments = self.landmarks(self.rest)
        self.rest_angles = self.articulation(centers, segments)

    def landmarks(self, points):
        centers = {r: self.weights[r] @ points / self.weights[r].sum() for r in REGIONS}
        tips = {r: self.tips[r] @ points / self.tips[r].sum() for r in REGIONS}
        segments = {r: (w / w.sum(axis=1, keepdims=True)) @ points for r, w in self.segment.items()}
        lengths = {r: np.linalg.norm(np.diff(np.vstack((centers[f'{r[0]}_palm'], seg)), axis=0), axis=1)
                   for r, seg in segments.items()}
        return centers, tips, lengths, segments

    @staticmethod
    def articulation(centers, segments):
        values = {}
        for region, seg in segments.items():
            side = region[0]
            palm = centers[f'{side}_palm']
            lateral = segments[f'{side}_index'][0] - segments[f'{side}_pinky'][0]
            forward = segments[f'{side}_middle'][0] - palm
            # The neutral asset's palmar side is below the knuckles. The two
            # hands have opposite lateral axes in the anatomical frame.
            palmar = unit(np.cross(lateral, forward)) * (-1 if side == 'L' else 1)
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

    def anatomy(self, centers, lengths, segments, scale):
        severities = []
        for region, (angle, bend) in self.articulation(centers, segments).items():
            # Normalize against the trusted neutral cage.
            length_error = np.abs(lengths[region][1:] / (self.rest_length[region][1:] * scale) - 1)
            extension = RULE['anatomy_extension_degrees']
            minimum = np.minimum(self.rest_angles[region][1] - extension, -extension)
            severity = max(np.max(length_error / RULE['anatomy_length_tolerance']),
                           np.max(angle / RULE['anatomy_angle_degrees']), np.max(bend/minimum))
            severities.append(severity)
        # A slight outlier affects its own finger. A gross bend or length error
        # still affects the plausibility of the entire grip.
        fingers = np.clip((2 - np.asarray(severities)), 0., 1.)
        gross_failure = np.clip((4 - max(severities))/2, 0., 1.)
        return float(fingers.mean() * gross_failure)

    def shape(self, points, scale):
        current = np.linalg.norm(points[self.edges[:, 0]] - points[self.edges[:, 1]], axis=1)
        ratio = current / np.maximum(self.rest_lengths * scale, EPS)
        valid = self.rest_lengths > EPS
        low, high = RULE['shape_edge_ratio_range']
        fraction = np.mean((ratio[valid] < low) | (ratio[valid] > high))
        full, zero = RULE['shape_bad_edge_fraction_range']
        return float(np.clip((zero - fraction) / (zero - full), 0., 1.))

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

    def crossing(self, points, patches):
        """Cage depth for historical author controls."""
        regions = {name: entry[1:] for name, entry in self.regions.items()}
        return max((depth for _, _, depth in self.crossings(points, regions, patches)), default=0.)

    def self_separation(self, points, regions, scale):
        depth, quality = 0., 1.
        # Soft tissue on adjacent digits can meet under a grip. Use a limited
        # hand-size adjustment for this allowance only. Cross-hand and distant
        # digit penetrations retain a near-zero allowance at all hand sizes.
        relative_scale = float(np.clip(scale / .38, .8, 1.15))
        for a, b, penetration in self.crossings(points, regions):
            first, second = a[2:], b[2:]
            neighboring = (a[0] == b[0] and first in FINGERS and second in FINGERS
                           and abs(FINGERS.index(first) - FINGERS.index(second)) == 1)
            if neighboring:
                start, end = (depth * relative_scale for depth in RULE['self_neighbor_depth_m'])
            else:
                start, end = RULE['self_other_depth_m']
            depth = max(depth, penetration)
            quality = min(quality, float(np.clip((end - penetration) / (end - start), 0., 1.)))
        return depth, quality

    def patches(self, points):
        return {r: (sample_patch(points, area), sample_patch(points, tip))
                for r, (_, area, tip) in self.regions.items()}


    def install_surface_weights(self, mesh):
        """Propagate source labels through Blender's render-level subdivision."""
        attributes = []
        for i, region in enumerate(REGIONS):
            # Always create a new layer. Blender names it uniquely if an input
            # mesh already has a layer with this name.
            layer = mesh.attributes.new(f'omniale_surface_region_{i}', 'FLOAT_VECTOR', 'POINT')
            weights = np.zeros((len(mesh.vertices), 3), dtype=np.float32)
            weights[:, 0] = self.weights[region]
            weights[:, 1] = self.tips[region]
            layer.data.foreach_set('vector', weights.ravel())
            attributes.append(layer.name)
        return tuple(attributes)

    @staticmethod
    def surface_regions(mesh, points, attributes):
        """Return trusted, untrimmed render-surface triangles for each region."""
        faces = skin_triangles(mesh)
        table = np.empty((len(REGIONS), len(points), 3), dtype=np.float32)
        for i, name in enumerate(attributes):
            layer = mesh.attributes.get(name)
            if layer is None or (layer.domain, layer.data_type, len(layer.data)) != ('POINT', 'FLOAT_VECTOR', len(points)):
                raise ValueError('Evaluated hand surface lost its trusted region weights')
            layer.data.foreach_get('vector', table[i].ravel())
        weights = table[:, :, 0]
        labels = weights.argmax(axis=0)
        labeled = weights.max(axis=0) > .35
        result = {}
        for i, region in enumerate(REGIONS):
            area = faces[np.sum(((labels == i) & labeled)[faces], axis=1) >= 2]
            tips = area[np.mean(table[i, area, 1], axis=1) >= .45]
            result[region] = area, tips
        return result

    def surface_patches(self, mesh, points, attributes, cubies, *, regions=None):
        """Only the cubie contact query may discard triangles far from the cube."""
        if regions is None:
            regions = self.surface_regions(mesh, points, attributes)
        centers = np.asarray([matrix[:3, 3] for matrix, _, _ in cubies])
        lo, hi = centers.min(axis=0) - .025, centers.max(axis=0) + .025
        result = {}
        for region, triangles in regions.items():
            patches = []
            for faces in triangles:
                poly = points[faces]
                nearby = np.all((poly.max(axis=1) >= lo) & (poly.min(axis=1) <= hi), axis=1)
                patches.append(sample_patch(points, faces[nearby]))
            result[region] = tuple(patches)
        return result


def cubie_contacts(patches, cubies):
    """Measure the closest cubie surface to each trusted skin sample."""
    regions = {}
    maximum = 0.
    for name, (hand_points, tips) in patches.items():
        points = np.vstack((hand_points, tips))
        if len(points) == 0:
            regions[name] = []
            continue
        middle = points.mean(axis=0)
        radius = np.linalg.norm(points - middle, axis=1).max()
        closest = {}
        for index, (matrix, inverse, surface) in enumerate(cubies):
            if np.linalg.norm(matrix[:3, 3] - middle) > radius + .025:
                continue
            local = transform(points, inverse)
            for j in np.flatnonzero(surface.within(local, CONTACT['grip_gap_m'])):
                gap = surface.query(local[j], .055)
                if gap is None:
                    continue
                distance, nearest, normal = gap
                maximum = max(maximum, -distance)
                if distance > CONTACT['grip_gap_m']:
                    continue
                if j not in closest or distance < closest[j][0]:
                    closest[j] = (distance, nearest, normal, index, local[j])
        contacts = {}
        for j, (distance, nearest, normal, index, sample) in closest.items():
            if distance < -.0025:
                continue
            # Reject an edge hit if the sample approaches it obliquely from
            # above a neighboring sticker. Permitting each nearby cubie to
            # independently contribute its side wall fakes an opposing grip.
            if distance > EPS and (sample - nearest) @ normal < .72 * distance:
                continue
            matrix = cubies[index][0]
            normal = unit(matrix[:3, :3] @ normal)
            point = transform(nearest, matrix)
            side = int(np.argmax(np.abs(normal)))
            tip = bool(j >= len(hand_points))
            key = (index, side, normal[side] > 0, tip)
            if key not in contacts or abs(distance) < abs(contacts[key]['gap']):
                contacts[key] = {'index': index, 'gap': distance, 'normal': normal, 'point': point, 'tip': tip}
        regions[name] = list(contacts.values())
    return regions, maximum


def evaluated_cube_depth(points, cubies):
    """Compare the rendered hand surface with the same trusted cubie solids."""
    centers = np.asarray([matrix[:3, 3] for matrix, _, _ in cubies])
    points = points[np.all((points >= centers.min(axis=0)-.02) & (points <= centers.max(axis=0)+.02), axis=1)]
    maximum = 0.
    for _, inverse, surface in cubies:
        local = transform(points, inverse)
        for point in local[surface.within(local)]:
            nearest = surface.query(point, .055)
            if nearest is not None:
                maximum = max(maximum, -nearest[0])
    return maximum
