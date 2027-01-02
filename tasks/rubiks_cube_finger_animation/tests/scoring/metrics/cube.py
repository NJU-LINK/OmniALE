"""Recover timed cubie turns and the whole-cube yaw from evaluated Blender poses."""
import math
from dataclasses import dataclass, field

import numpy as np


from settings import RUBRIC

RULE = RUBRIC["layer1"]["cube_geometry"]

FPS = 30
SAMPLE_HZ = RULE["extract_samples_per_second"]
FRAME_COUNT = 600
REGRIP_SAMPLES = RULE["regrip_samples"]
TAIL_SAMPLES = RULE["solved_hold_samples"]
QUALITY = ('hand_cube_separation', 'hand_self_separation', 'shape_integrity',
           'anatomical_kinematics', 'motion_continuity')
CUBIES = tuple(f'cubie_{index:02d}' for index in range(26))
NORMALS = {face: np.array(axis) for face, axis in {
    'U': (0, 0, 1), 'D': (0, 0, -1), 'R': (1, 0, 0), 'L': (-1, 0, 0),
    'F': (0, -1, 0), 'B': (0, 1, 0)}.items()}
TARGET = tuple("R2 u R' U R' U' R u' R2 y' R' U R".split())
WORLD_UP = NORMALS['U']
PULSE_DEG = RULE["angular_pulse_deg_per_second"] / SAMPLE_HZ
EASE_DEG = RULE["easing_deg_per_second"] / SAMPLE_HZ
# Compare rotation chords directly, below the slow easing threshold and above
# the precision of Blender's evaluated matrices.
CLUSTER_CHORD = math.sqrt(2) * math.radians(RULE["cluster_chord_degrees"])


def rotation(axis, theta):
    """Right-handed axis-angle rotation for scalar or vector angles."""
    x, y, z = axis
    cross = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
    theta = np.asarray(theta)[..., None, None]
    return np.eye(3) + np.sin(theta) * cross + (1 - np.cos(theta)) * (cross @ cross)


def angular_error(actual, expected):
    cosine = (np.sum(actual * expected, axis=(-1, -2)) - 1) * .5
    return np.degrees(np.arccos(np.clip(cosine, -1, 1)))


def runs(mask):
    changes = np.flatnonzero(np.diff(np.r_[False, mask, False]))
    return list(zip(changes[::2], changes[1::2]))


def signed_angles(matrices, axis):
    """Measure signed rotation around one nominated axis, including through 180."""
    sine = (skew(matrices) @ axis) * .5
    cosine = (np.trace(matrices, axis1=-2, axis2=-1) - 1.) * .5
    return np.degrees(np.unwrap(np.arctan2(sine, cosine), axis=0))


def skew(matrices):
    return np.stack((matrices[..., 2, 1] - matrices[..., 1, 2],
                     matrices[..., 0, 2] - matrices[..., 2, 0],
                     matrices[..., 1, 0] - matrices[..., 0, 1]), axis=-1)


@dataclass
class Turn:
    face: str
    start: int
    stop: int  # inclusive rest sample
    angles: np.ndarray
    token: str | None = None
    indices: list = field(default_factory=list)
    faults: list = field(default_factory=list)
    axis_local: tuple = ()

    def report(self):
        return {'face': self.face, 'token': self.token, 'start_sample': int(self.start),
                'stop_sample': int(self.stop), 'start_s': self.start / SAMPLE_HZ,
                'stop_s': self.stop / SAMPLE_HZ, 'layer': self.indices,
                'angles_deg': self.angles.tolist(), 'faults': sorted(set(self.faults))}


def source_state(mapping):
    parts = [mapping['parts'][name] for name in CUBIES]
    return (np.asarray([p['initial_slot'] for p in parts]),
            np.asarray([p['initial_orientation'] for p in parts]),
            np.asarray([p['solved_slot'] for p in parts]))


def nearest_rotation(matrix):
    u, _, vt = np.linalg.svd(matrix)
    u[..., :, -1] *= np.linalg.det(u @ vt)[..., None]
    return u @ vt


def body_frames(world, core, mapping):
    """Recover the cube body from its cubies and independently constrain the core."""
    slots, initial, solved = source_state(mapping)
    # The D centre stays with the supporting hand throughout R, U and u,
    # including after y'. The support can counter-rotate faster than the
    # moving layer in world space, especially while easing into a turn.
    bottom, = np.flatnonzero(np.all(slots == NORMALS['D'], axis=1))
    rotations = nearest_rotation(world[..., :3, :3])
    increments = rotations[1:] @ np.swapaxes(rotations[:-1], -1, -2)
    body = core.copy()
    body[0, :3, :3] = nearest_rotation(core[0, :3, :3])
    supported = np.ones(len(body), dtype=bool)
    for i, delta in enumerate(increments, 1):
        distance = np.linalg.norm(delta - delta[bottom], axis=(-2, -1))
        first = distance <= CLUSTER_CHORD
        groups = [delta] if first.all() else [delta[first], delta[~first]]
        means = [nearest_rotation(group.mean(axis=0)) for group in groups]
        if (len(groups) == 2 and sorted(map(len, groups)) != [9, 17]) or any(
            np.linalg.norm(group - mean, axis=(-2, -1)).max() > CLUSTER_CHORD
            for group, mean in zip(groups, means)
        ):
            # Keep a usable frame for diagnostics, but fail the trajectory
            # check on both sides of this unsupported increment.
            supported[i-1:i+1] = False
            increment = nearest_rotation(core[i, :3, :3] @ core[i-1, :3, :3].T)
        else:
            increment = means[0]
        body[i, :3, :3] = increment @ body[i-1, :3, :3]

    local = np.linalg.inv(body[:, None]) @ world
    center_error = np.linalg.norm(local[..., :3, 3].mean(axis=1), axis=-1)
    local_core = body[:, :3, :3].transpose(0, 2, 1) @ nearest_rotation(core[:, :3, :3])
    side_centers = (solved[:, 2] == 0) & (np.abs(solved).sum(axis=1) == 1)
    # Compare all four outward normals. A legal face turn may have spun a
    # center sticker around its own normal independently of the E layer.
    centers = nearest_rotation(local[:, side_centers, :3, :3] @ initial[side_centers].transpose(0, 2, 1))
    initial_normals = slots[side_centers, :, None]
    center_normals = (centers @ initial_normals)[..., 0]
    core_yaw = np.arctan2(local_core[:, 1, 0], local_core[:, 0, 0])
    core_yaw_only = rotation(WORLD_UP, core_yaw)
    core_tolerance = RULE["core_rotation_tolerance_degrees"]
    follows_body = angular_error(local_core, np.eye(3)) <= core_tolerance
    expected_normals = (core_yaw_only[:, None] @ initial_normals)[..., 0]
    normal_alignment = np.sum(center_normals * expected_normals, axis=-1)
    follows_middle = ((angular_error(local_core, core_yaw_only) <= core_tolerance) &
                      np.all(normal_alignment >= math.cos(math.radians(core_tolerance)), axis=1))
    valid_core = (center_error <= RULE["position_tolerance_m"]) & (follows_body | follows_middle)
    return body, local, supported, valid_core


def layer_mask(slots, axis, wide=False):
    return (slots @ axis >= 0) if wide else (slots @ axis == 1)


def layer_spans(orientation):
    """Detect intervals from moving piece identities, not fixed center indices.

    A wide turn moves the side centers off their original faces. Local rotor
    increments identify the affected pieces even after those centers move.
    """
    increments = orientation[1:] @ np.swapaxes(orientation[:-1], -1, -2)
    velocities = np.degrees(skew(increments) * .5)
    speed = np.max(np.abs(velocities), axis=2)
    strongest = np.argmax(speed, axis=1)
    primary = velocities[np.arange(len(strongest)), strongest]
    axes = np.argmax(np.abs(primary), axis=1)
    signs = np.sign(primary[np.arange(len(axes)), axes]).astype(int)
    bit = 1 << np.arange(len(CUBIES), dtype=np.int64)
    moving = speed > PULSE_DEG
    codes = (moving @ bit) * 8 + 2 * axes + (signs > 0)
    codes[~np.any(moving, axis=1)] = 0
    boundaries = np.flatnonzero(np.r_[True, codes[:-1] != codes[1:], True])
    result = []
    for left, right in zip(boundaries[:-1], boundaries[1:]):
        if not codes[left]:
            continue
        index = (left + right - 1) // 2
        axis = np.eye(3)[axes[index]]
        selected = np.flatnonzero(moving[index])
        representative = strongest[index]
        # Include slow easing on either side until a different mover starts.
        start, stop = int(left), int(right)
        rate = (velocities[:, representative] @ axis) * signs[index]
        while start > 0 and not codes[start - 1] and rate[start - 1] > EASE_DEG:
            start -= 1
        while stop < len(codes) and not codes[stop] and rate[stop] > EASE_DEG:
            stop += 1
        poses = orientation[start:stop + 1, representative]
        angles = signed_angles(poses @ poses[0].T, axis)
        if abs(angles[-1]) >= 15 or (right - left >= 2 and abs(angles[-1]) >= RULE['minimum_partial_turn_degrees']):
            result.append(Turn('', start, stop, angles, indices=selected.tolist(), axis_local=tuple(axis)))
    return result


def yaw_spans(body_rotation):
    headings = np.degrees(np.unwrap(np.arctan2(body_rotation[:, 1, 0], body_rotation[:, 0, 0])))
    speed = np.diff(headings)
    result = []
    for direction in (-1, 1):
        for start, stop in runs(direction * speed > PULSE_DEG):
            while start > 0 and EASE_DEG < direction * speed[start - 1] <= PULSE_DEG:
                start -= 1
            while stop < len(speed) and EASE_DEG < direction * speed[stop] <= PULSE_DEG:
                stop += 1
            angles = headings[start:stop + 1] - headings[start]
            if abs(angles[-1]) >= 15:
                result.append(Turn('y', int(start), int(stop), angles, indices=list(range(len(CUBIES))),
                                   axis_local=tuple(WORLD_UP)))
    return result, headings


def merge_half_turns(turns, position, orientation, rigid):
    """Merge two identical quarter turns only across a rest at the detent."""
    merged = []
    for second in turns:
        if merged and not second.face:
            first = merged[-1]
            gap = second.start - first.stop
            left, right = first.angles[-1], second.angles[-1]
            if (not first.face and 0 <= gap <= REGRIP_SAMPLES and first.indices == second.indices
                    and first.axis_local == second.axis_local and left * right > 0
                    and abs(abs(left) - 90) <= RULE["detent_tolerance_degrees"]
                    and abs(abs(right) - 90) <= RULE["detent_tolerance_degrees"]):
                rest = slice(first.stop, second.start + 1)
                at_rest = (np.all(rigid[rest]) and
                           np.max(np.linalg.norm(position[rest] - position[first.stop], axis=-1)) <= RULE["rest_translation_tolerance_m"] and
                           np.max(angular_error(orientation[rest], orientation[first.stop])) <= RULE["rest_rotation_tolerance_degrees"])
                if at_rest:
                    angles = np.r_[first.angles, np.full(gap, left), left + second.angles[1:]]
                    merged[-1] = Turn('', first.start, second.stop, angles, indices=first.indices,
                                      axis_local=first.axis_local)
                    continue
        merged.append(second)
    return merged


def identify_layer(turn, state, world_yaw):
    """Resolve the moving set in its pre-turn slots, then name the world face."""
    axis = np.asarray(turn.axis_local)
    for normal in (axis, -axis):
        for wide in (False, True):
            if np.flatnonzero(layer_mask(state, normal, wide)).tolist() != turn.indices:
                continue
            world = rotation(WORLD_UP, math.radians(round(world_yaw / 90) * 90)) @ normal
            face = next(name for name, candidate in NORMALS.items() if np.allclose(world, candidate))
            turn.face = face.lower() if wide else face
            turn.axis_local = tuple(normal)
            turn.angles = turn.angles * float(normal @ axis)
            return
    turn.faults.append('invalid_moving_layer')


def set_token(turn):
    end = turn.angles[-1]
    magnitude = abs(end)
    legal_angles = (90,) if turn.face == 'y' else (90, 180)
    nearest = min(legal_angles, key=lambda angle: abs(magnitude - angle))
    if abs(magnitude - nearest) > RULE['detent_tolerance_degrees']:
        turn.faults.append('did_not_settle_to_quarter_or_half_turn')
        return
    turn.token = turn.face + ('2' if nearest == 180 else "'" if end > 0 else '')
    if np.any(np.sign(end) * np.diff(turn.angles) < -RULE['maximum_reverse_degrees']):
        turn.faults.append('reversed_during_turn')


def mechanics(poses, mapping, deform=None, *, body_poses=None, body_motion=None, core_poses=None):
    """Recover attempts, replay legal layers, and verify the world-space solved tail."""
    slots, start_rotation, solved = source_state(mapping)
    pitch = mapping['pitch_m']
    position = poses[..., :3, 3]
    orientation = poses[..., :3, :3]
    # Older pure-array controls supply already-local poses and a core frame.
    frame = body_poses if body_poses is not None else core_poses
    body_rotation = np.repeat(np.eye(3)[None], len(poses), axis=0) if frame is None else frame[:, :3, :3]
    orthogonal = np.linalg.norm(np.swapaxes(orientation, -1, -2) @ orientation - np.eye(3), axis=(-2, -1))
    scale = np.cbrt(np.linalg.det(orientation))
    rigid = np.all((orthogonal <= RULE["rigidity_error"]) & (np.abs(scale - 1) <= RULE["rigidity_error"]), axis=1)
    if deform is not None:
        rigid &= np.max(deform, axis=1) <= RULE["max_deformation_m"]
    first, second = np.triu_indices(len(CUBIES), 1)
    spacing = np.min(np.linalg.norm(position[:, first] - position[:, second], axis=-1), axis=1)
    rigid &= spacing >= RULE["minimum_spacing_m"]
    whole_turns, headings = yaw_spans(body_rotation)
    detected = sorted([*layer_spans(orientation), *whole_turns], key=lambda turn: (turn.start, turn.stop))
    turns = merge_half_turns(detected, position, orientation, rigid)
    expected_position = np.repeat((slots * pitch)[None], len(poses), axis=0)
    expected_rotation = np.repeat(start_rotation[None], len(poses), axis=0).astype(float)
    state = slots.copy()
    for turn in turns:
        if turn.face == 'y':
            span = slice(turn.start, turn.stop + 1)
            yaw_rotation = rotation(WORLD_UP, np.radians(turn.angles))
            expected_body = yaw_rotation @ body_rotation[turn.start]
            if np.max(angular_error(body_rotation[span], expected_body)) > RULE['maximum_body_yaw_error_degrees']:
                turn.faults.append('body_not_world_yaw')
            set_token(turn)
            continue
        identify_layer(turn, state, headings[turn.start])
        if not turn.face:
            continue
        set_token(turn)
        axis = np.asarray(turn.axis_local)
        terminal = turn.angles[-1]
        if turn.token:
            terminal = math.copysign(180 if turn.token.endswith('2') else 90, terminal)
            state[turn.indices] = np.rint(state[turn.indices] @ rotation(axis, math.radians(terminal)).T).astype(int)
        angles = np.r_[turn.angles, np.full(len(poses) - turn.stop - 1, terminal)]
        matrices = rotation(axis, np.radians(angles))[:, None]
        indices = turn.indices
        expected_position[turn.start:, indices] = (matrices @ expected_position[turn.start:, indices, :, None])[..., 0]
        expected_rotation[turn.start:, indices] = matrices @ expected_rotation[turn.start:, indices]
    position_error = np.linalg.norm(position - expected_position, axis=-1)
    orientation_error = angular_error(orientation, expected_rotation)
    coherent = np.all((position_error <= RULE["position_tolerance_m"]) & (orientation_error <= RULE["slot_rotation_tolerance_degrees"]), axis=1)
    if body_motion is not None:
        coherent &= body_motion
    covered = np.zeros(len(poses), dtype=bool)
    for index, turn in enumerate(turns):
        span = slice(turn.start, turn.stop + 1)
        covered[span] = True
        if not np.all(rigid[span]):
            turn.faults.append('non_rigid_or_cubie_center_overlap')
        if not np.all(coherent[span]):
            turn.faults.append('layer_or_base_drift')
        if turn.stop == len(poses) - 1:
            turn.faults.append('rotation_does_not_come_to_rest')
        for following in turns[index + 1:]:
            if following.start >= turn.stop:
                break
            remainder = abs(turn.angles[-1] - turn.angles[following.start - turn.start])
            if ('y' in (turn.face, following.face) or
                    turn.stop - following.start > RULE['maximum_overlap_samples'] or
                    remainder > RULE['maximum_overlap_degrees']):
                turn.faults.append('two_moves_overlap')
                following.faults.append('two_moves_overlap')
    for lo, hi in runs(~covered & (~coherent | ~rigid)):
        if hi - lo >= 2:
            turns.append(Turn('', int(lo), int(hi - 1), np.zeros(hi - lo), faults=['unsupported_motion_or_state']))
    turns.sort(key=lambda turn: (turn.start, turn.stop))
    initial_ok = bool(coherent[0] and rigid[0] and angular_error(body_rotation[0], np.eye(3)) <= RULE["cube_body_rotation_tolerance_degrees"])
    tail_start = len(poses) - TAIL_SAMPLES
    tail = slice(tail_start, None)
    final_slots = np.linalg.norm(position[tail] - solved * pitch, axis=-1) <= RULE["position_tolerance_m"]
    final_stickers = np.ones_like(final_slots)
    for index, name in enumerate(CUBIES):
        for face in mapping['parts'][name]['initial_stickers']:
            direction = NORMALS[face]
            final_stickers[:, index] &= ((orientation[tail, index] @ direction) @ direction
                                          >= math.cos(math.radians(RULE['sticker_tolerance_degrees'])))
    expected_yaw = rotation(WORLD_UP, math.pi / 2)
    final_world_yaw = bool(np.max(angular_error(body_rotation[tail], expected_yaw)) <= RULE["cube_body_rotation_tolerance_degrees"])
    final_ok = bool(final_world_yaw and np.all(final_slots & final_stickers) and np.all(rigid[tail]) and
                    np.all(coherent[tail]) and all(turn.stop <= tail_start for turn in turns))
    return turns, {'initial_state': initial_ok, 'solved_tail': final_ok, 'final_world_yaw': final_world_yaw,
                   'rigid_frames': int(np.count_nonzero(rigid)), 'coherent_frames': int(np.count_nonzero(coherent)),
                   'minimum_cubie_spacing_m': float(np.min(spacing))}


def match(turns, eligible=lambda turn: True):
    """Monotone maximum exact-token correspondence. Extras count in P."""
    m, n = len(TARGET), len(turns)
    table = [[[] for _ in range(n + 1)] for _ in range(m + 1)]
    for i in range(m - 1, -1, -1):
        for j in range(n - 1, -1, -1):
            ways = [table[i][j + 1], table[i + 1][j]]
            if turns[j]['token'] == TARGET[i] and not turns[j]['faults'] and eligible(turns[j]):
                ways.insert(0, [(i, j)] + table[i + 1][j + 1])
            table[i][j] = max(ways, key=len)
    return dict(table[0][0])
