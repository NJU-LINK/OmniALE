"""Independent orthographic evidence for sticker surfaces with no measurable albedo socket."""
from contextlib import ExitStack
from math import ceil, sqrt
from pathlib import Path
from tempfile import TemporaryDirectory

import bpy
from mathutils import Matrix, Vector
import numpy as np

from cycles_device import configure_cycles


# One view per original triangle, packed into a single render. Each tile has
# a four-pixel gutter and a 24-pixel right triangle. Stay inside all three edges.
TILE = 32
SIDE = .018
PITCH = SIDE * 32 / 24
Y, X = np.indices((TILE, TILE))
INTERIOR = (X >= 7) & (Y >= 7) & (X + Y <= 28)


def classify(expected, reference, swatches, pixels):
    """Compare in rendered space. Require the right hue family as well as coverage."""
    def unit(rgb):
        return rgb / np.maximum(1e-6, np.linalg.norm(rgb, axis=-1, keepdims=True))

    black = np.linalg.norm(reference, axis=1) < .04
    white = reference.sum(axis=1).argmax()
    scale = swatches[white].mean()
    if (len(reference) != 7 or black.sum() != 1 or scale < .1
            or np.linalg.norm(swatches[black]) > .14 * scale
            or np.any(np.linalg.norm(swatches[~black], axis=1) < .12 * scale)):
        raise RuntimeError('Invalid sticker reference swatches')
    mapping = np.linalg.norm(expected[:, None, :] - reference, axis=-1)
    if np.any(mapping.min(axis=1) > 1e-5):
        raise RuntimeError('Unknown reference sticker color')
    rgb = pixels[..., :3] / scale
    magnitude = np.linalg.norm(rgb, axis=-1)
    # Exclude plastic from the hue search: grey and white share a direction.
    diff = np.linalg.norm(unit(rgb)[:, :, None, :] - unit(swatches), axis=-1)
    diff[..., black] = np.inf
    index = mapping.argmin(axis=1)[:, None]
    match = (diff.argmin(axis=-1) == index) & (diff.min(axis=-1) <= .26) & (magnitude > .12)
    valid = np.where(black[index], magnitude < .14, match) & (pixels[..., 3] >= .9)
    return valid.mean(axis=1), np.median(rgb, axis=1)


def tile_pose(mesh, face, center):
    """Map the right angle to the lower left without mirroring the surface."""
    points = [mesh.vertices[i].co.copy() for i in face.vertices]
    i = max(range(3), key=lambda j: (points[j-1] - points[(j+1) % 3]).length)
    a, b, c = points[i], points[(i+1) % 3], points[i-1]
    x, y = b - a, c - a
    normal = x.cross(y).normalized()
    basis = Matrix((x, y, normal * SIDE)).transposed()
    return (Matrix.Translation(center) @ Matrix.Scale(SIDE, 4) @ basis.inverted().to_4x4()
            @ Matrix.Translation(-(b+c) / 2))


def render_tiles(requests, asset, target):
    """Render live materials alongside the original asset's six colors and plastic."""
    import bmesh

    with ExitStack() as cleanup:
        def keep(collection, block):
            cleanup.callback(collection.remove, block, do_unlink=True)
            return block

        stage = keep(bpy.data.scenes, bpy.data.scenes.new('Sticker evidence'))
        stage.frame_set(bpy.context.scene.frame_current)
        def place(data, name):
            obj = keep(bpy.data.objects, bpy.data.objects.new(name, data))
            stage.collection.objects.link(obj)
            return obj

        # Load trusted materials by library identity, never by a submitted name.
        libraries = set(bpy.data.libraries)
        with bpy.data.libraries.load(str(asset), link=False) as (library, loaded):
            loaded.materials = list(library.materials)
        for library in set(bpy.data.libraries) - libraries:
            keep(bpy.data.libraries, library)
        refs = [keep(bpy.data.materials, m) for m in loaded.materials]
        reference = np.array([next(n for n in m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
                              .inputs['Base Color'].default_value[:3] for m in refs])
        size = ceil(sqrt(len(refs) + len(requests)))
        def center(i):
            return Vector(((i % size + .5 - size/2) * PITCH, (i // size + .5 - size/2) * PITCH, 0.))

        camera = keep(bpy.data.cameras, bpy.data.cameras.new('Sticker orthographic'))
        camera.type = 'ORTHO'
        camera.ortho_scale = size * PITCH
        stage.camera = place(camera, 'Verifier camera')
        stage.camera.location.z = 1.
        sun = keep(bpy.data.lights, bpy.data.lights.new('Neutral light', 'SUN'))
        sun.energy = 2.
        sun.angle = 0.
        place(sun, 'Verifier light').rotation_euler.x = .95
        # A neutral surround keeps glossy stickers visible off the sun's axis.
        stage.world = keep(bpy.data.worlds, bpy.data.worlds.new('Neutral surround'))
        background = next(n for n in stage.world.node_tree.nodes if n.type == 'BACKGROUND')
        background.inputs['Color'].default_value = (.65, .65, .65, 1.)
        stage.render.engine = 'CYCLES'
        configure_cycles(bpy, stage)
        stage.cycles.samples = 16
        stage.cycles.use_denoising = False
        stage.cycles.max_bounces = 1
        stage.cycles.transparent_max_bounces = 16
        stage.render.threads_mode = 'FIXED'
        stage.render.threads = 4
        stage.render.use_compositing = stage.render.use_sequencer = False
        stage.render.film_transparent = True
        stage.render.resolution_x = stage.render.resolution_y = size * TILE
        stage.render.resolution_percentage = 100

        for i, material in enumerate(refs):
            mesh = keep(bpy.data.meshes, bpy.data.meshes.new('Reference'))
            mesh.from_pydata([(-SIDE/2, -SIDE/2, 0), (SIDE/2, -SIDE/2, 0), (-SIDE/2, SIDE/2, 0)],
                             [], [(0, 1, 2)])
            mesh.materials.append(material)
            place(mesh, 'Reference').location = center(i)

        # Keep vertices (including bounds for Generated coordinates) and UVs.
        # Remove other faces, including the sticker back coplanar with the body.
        copies = {}
        for i, (obj, index, mat) in enumerate(requests, len(refs)):
            if mat not in copies:
                copy = keep(bpy.data.materials, mat.copy())
                tree = copy.node_tree
                output = tree.get_output_node(target)
                if output is None:
                    raise RuntimeError(f'No active material output for {mat.name}')
                for node in list(tree.nodes):
                    if node.type == 'OUTPUT_MATERIAL' and node != output:
                        tree.nodes.remove(node)
                output.target = 'ALL'
                output.is_active_output = True
                copies[mat] = copy
            mesh = keep(bpy.data.meshes, obj.data.copy())
            pose = tile_pose(mesh, mesh.polygons[index], center(i))
            bm = bmesh.new()
            try:
                bm.from_mesh(mesh)
                bmesh.ops.delete(bm, geom=[f for f in bm.faces if f.index != index], context='FACES_ONLY')
                bm.to_mesh(mesh)
            finally:
                bm.free()
            mesh.materials.clear()
            mesh.materials.append(copies[mat])
            mesh.polygons[0].material_index = 0
            probe = place(mesh, 'Protected triangle')
            probe.visible_shadow = False
            probe.color, probe.pass_index = obj.color, obj.pass_index
            probe.matrix_world = pose

        stage.render.image_settings.file_format = 'OPEN_EXR'
        stage.render.image_settings.color_mode = 'RGBA'
        stage.render.image_settings.color_depth = '32'
        with bpy.context.temp_override(scene=stage, view_layer=stage.view_layers[0]):
            if 'FINISHED' not in bpy.ops.render.render(scene=stage.name):
                raise RuntimeError('Sticker evidence render failed')
            # EXR preserves scene-linear light and alpha without a display transform.
            folder = cleanup.enter_context(TemporaryDirectory(prefix='sticker-evidence-'))
            path = str(Path(folder) / 'tiles.exr')
            result = next((img for img in bpy.data.images if img.type == 'RENDER_RESULT'), None)
            if result is None:
                raise RuntimeError('Missing sticker render result')
            result.save_render(path, scene=stage)
            image = keep(bpy.data.images, bpy.data.images.load(path, check_existing=False))
            pixels = np.empty(size * size * TILE * TILE * 4, dtype=np.float32)
            image.pixels.foreach_get(pixels)
        tiles = pixels.reshape(size, TILE, size, TILE, 4).swapaxes(1, 2).reshape(-1, TILE, TILE, 4)
        values = tiles[:len(refs) + len(requests), INTERIOR]
        if not np.isfinite(values).all() or np.min(values[:len(refs), :, 3]) < .99:
            raise RuntimeError('Incomplete sticker render calibration')
        return reference, np.median(values[:len(refs), :, :3], axis=1), values[len(refs):]
