"""Identify the calibrated target in a submitted Blender scene."""
import bpy
import numpy as np


def target_camera(scene, cal, frames):
    """Match one submitted camera to T1 across all samples, including constraints."""
    target = cal['cameras']['T1']['camera_to_world_blender']
    width, height = (cal['image_size'][key] for key in ('width', 'height'))
    k = cal['K']
    expected = [[2*k[0][0]/width, 0, 1-2*k[0][2]/width, 0],
                [0, 2*k[1][1]/height, 2*k[1][2]/height-1, 0]]
    candidates = [obj for obj in scene.objects if obj.type == 'CAMERA']
    candidates.sort(key=lambda obj: (obj.name != 'T1', obj != scene.camera, obj.name))
    for frame in frames:
        scene.frame_set(frame)
        deps = bpy.context.evaluated_depsgraph_get()
        matches = []
        for obj in candidates:
            camera = obj.evaluated_get(deps)
            if camera.data.type != 'PERSP':
                continue
            # Compare the effective projection, allowing equivalent lens/sensor pairs.
            projection = camera.calc_matrix_camera(deps, x=width, y=height)
            if (np.allclose(camera.matrix_world.normalized(), target, rtol=0, atol=1e-5)
                    and np.allclose(np.asarray(projection)[:2], expected, rtol=0, atol=1e-5)):
                matches.append(obj)
        if not matches:
            return None
        candidates = matches
    return candidates[0]
