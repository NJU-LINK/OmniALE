import json
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

args = sys.argv[sys.argv.index("--") + 1 :]
out = Path(args[0])
out.mkdir(exist_ok=True, parents=True)
ref = args[1] == "reference"
s = bpy.context.scene
O = s.objects
T = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(T / "scripts"))
from contacts import LIMIT, impact, penetrates_hand
from delivery_layout import normalize_capture_layout

cams = json.loads((T / "cameras.json").read_text())["cameras"]
frames = json.loads((T / "timeline.json").read_text())["eval_10_frames"]
config = json.loads((T / "scene_setup.json").read_text())
if ref:
    d = {
        "robot": ["0"],
        "armature": "Object_4",
        "pelvis_bone": "CC_Base_Hip_02",
        "crate": ["MetalCrate"],
        "handle": ["CrateHandle_PostL", "CrateHandle_PostR", "CrateHandle_Bar"],
    }
else:
    d = normalize_capture_layout(
        json.loads((Path(bpy.data.filepath).parent / "delivery.json").read_text())
    )
names = d["robot"] + d["crate"] + d["handle"]
assert len(names) == len(set(names)) and all(d[k] for k in ["robot", "crate", "handle"])
arm = O[d["armature"]]
assert arm.type == "ARMATURE"


def tree(v, t):
    return BVHTree.FromPolygons(v.tolist(), t.tolist(), all_triangles=True)


def bounds(v):
    return np.array([v.min(0), v.max(0)])


def hit(v, t, center, half):
    # Separating axes of triangles and an inset collision box.
    low, high = center - half, center + half
    if (v.max(0) <= low).any() or (v.min(0) >= high).any():
        return False
    q = v[t] - center
    q = q[((q.min(1) < half) & (q.max(1) > -half)).all(1)]
    if not len(q):
        return False
    e = q - np.roll(q, 1, axis=1)
    axes = np.concatenate(
        [np.cross(e[:, 0], e[:, 1])[:, None, :]] + [np.cross(e, a) for a in np.eye(3)], axis=1
    )
    p = q @ axes.transpose(0, 2, 1)
    r = abs(axes) @ half
    return bool(((r == 0) | ((p.min(1) < r) & (p.max(1) > -r))).all(1).any())


def merge(ids):
    vs = []
    ts = []
    i = 0
    for n in ids:
        v, t = meshes[n]
        vs.append(v)
        ts.append(t + i)
        i += len(v)
    return np.vstack(vs), np.vstack(ts)


def region(k, with_faces=False):
    faces = []
    offset = 0
    ids = d[k]
    points = []
    assert isinstance(ids, list) and ids
    for n in d["robot"]:
        v, t = meshes[n]
        if n in ids:
            points.append(v)
            if with_faces:
                faces.append(t + offset)
            offset += len(v)
            continue
        g = {a.index for a in O[n].vertex_groups if a.name in ids}
        if g:
            mask = np.fromiter(
                (
                    any(w.group in g and w.weight >= 0.5 for w in p.groups)
                    for p in O[n].evaluated_get(dg).data.vertices
                ),
                bool,
            )
            if mask.any():
                points.append(v[mask])
                if with_faces:
                    remap = mask.cumsum() - 1 + offset
                    faces.append(remap[t[mask[t].all(1)]])
                offset += int(mask.sum())
    if with_faces:
        return np.vstack(points), np.vstack(faces)
    return np.vstack(points)


rows = []
for f in range(210):
    s.frame_set(f)
    dg = bpy.context.evaluated_depsgraph_get()
    meshes = {}
    for n in names:
        obj = O[n].evaluated_get(dg)
        assert obj.type == "MESH" and not obj.hide_render
        m = obj.data
        m.calc_loop_triangles()
        v = np.empty((len(m.vertices), 3), np.float32)
        t = np.empty((len(m.loop_triangles), 3), np.int32)
        m.vertices.foreach_get("co", v.ravel())
        m.loop_triangles.foreach_get("vertices", t.ravel())
        M = np.asarray(obj.matrix_world)
        v = v @ M[:3, :3].T + M[:3, 3]
        assert np.isfinite(v).all() and len(t) > 0
        meshes[n] = v, t
    v, t = merge(d["robot"])
    c, ct = merge(d["crate"])
    h, ht = merge(d["handle"])
    allv, allt = merge(names)
    np.savez(out / f"{f}.npz", v=allv, t=allt, robot_diag=np.linalg.norm(np.ptp(v, axis=0)))
    a = arm.evaluated_get(dg)
    row = {
        "frame": f,
        "hip": list(a.matrix_world @ a.pose.bones[d["pelvis_bone"]].head),
        "box": bounds(c).mean(0).tolist(),
        "bottom": float(c[:, 2].min()),
        "bounds": bounds(allv).tolist(),
    }
    events = []
    for key, sign in [("left_foot", 1), ("right_foot", -1)]:
        foot = v[v[:, 1] * sign > 0] if ref else region(key)
        z = foot[:, 2].min()
        if z < -LIMIT:
            events.append(key.replace("foot", "ground"))
        row[key] = [*bounds(foot[foot[:, 2] <= z + 0.025]).mean(0)[:2], z]
    if row["bottom"] < -LIMIT:
        events.append(impact(f))
    for label, key, vertices, triangles in (
        ("barrier", "LowBarrier_Beam", v, t),
        ("robot_stand", "CrateStand", v, t),
        ("crate_stand", "CrateStand", c, ct),
        ("boundary", "ZoneBoundary_Strip", v, t),
    ):
        spec = config["static_obstacles"][key]
        half = np.array(spec["size"]) / 2 - LIMIT
        if min(half) > 0 and hit(vertices, triangles, np.array(spec["center"]), half):
            events.append(label)
    if not ((v.max(0) < h.min(0)).any() or (v.min(0) > h.max(0)).any()):
        hand_v, hand_t = (v, t) if ref else region("right_hand", with_faces=True)
        if penetrates_hand(hand_v, hand_t, [meshes[n] for n in d["handle"]], tree):
            events.append("grip_handle")
    row["penetrations"] = events
    row["collision"] = bool(events)
    if 120 <= f <= 162:
        hand = v[(v[:, 1] < 0) & (v[:, 2] > 0.75)] if ref else region("right_hand")
        hb = tree(h, ht)
        near = hand[(np.maximum(h.min(0) - hand, hand - h.max(0)) < 0.25).all(1)]
        row["gap"] = min([0.25] + [hb.find_nearest(Vector(pt))[3] for pt in near])
    rows.append(row)
missing = [
    p for p in bpy.utils.blend_paths(absolute=True, packed=False) if p and not Path(p).exists()
]
(out / "track.json").write_text(json.dumps(rows, allow_nan=False, default=float))
(out / "scene.json").write_text(
    json.dumps(
        {
            "missing": missing,
            "armature": arm.name,
            "bones": len(arm.data.bones),
            "camera": "T1" in O and O["T1"].type == "CAMERA",
            "range": [s.frame_start, s.frame_end],
            "fps": s.render.fps / s.render.fps_base,
        }
    )
)
