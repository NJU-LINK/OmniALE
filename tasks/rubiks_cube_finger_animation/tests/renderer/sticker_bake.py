"""Sample linked color sockets in Blender, independent of scene lights and display transforms."""
from contextlib import ExitStack

import bpy
import numpy as np

from cycles_device import configure_cycles


# Each original triangle gets a separate tile. Interior texels avoid seams and
# the outer band where rounded corners and the dark plastic surround can meet.
TILE = 16
COLS = 8
Y, X = np.indices((TILE, TILE))
INTERIOR = (X >= 2) & (Y >= 2) & (X + Y <= TILE - 3)


def bake_colors(obj, slots, target, color_socket):
    """Return linear RGB samples indexed by original triangle, then interior pixel."""
    with ExitStack() as cleanup:
        def temporary(collection, block):
            cleanup.callback(collection.remove, block, do_unlink=True)
            return block

        stage = temporary(bpy.data.scenes, bpy.data.scenes.new('Sticker measurement'))
        stage.render.engine = 'CYCLES'
        configure_cycles(bpy, stage)
        stage.cycles.samples = 1
        stage.cycles.use_denoising = False
        stage.render.threads_mode = 'FIXED'
        stage.render.threads = 4
        stage.frame_set(bpy.context.scene.frame_current)
        mesh = temporary(bpy.data.meshes, obj.data.copy())
        probe = temporary(bpy.data.objects, bpy.data.objects.new(obj.name, mesh))
        stage.collection.objects.link(probe)
        probe.matrix_world = obj.matrix_world
        probe.color = obj.color
        probe.pass_index = obj.pass_index

        count = len(mesh.polygons)
        rows = (count + COLS - 1) // COLS
        width, height = COLS * TILE, rows * TILE
        image = temporary(bpy.data.images, bpy.data.images.new(
            'Sticker samples', width, height, float_buffer=True, alpha=True))
        # Keep the submission's render UV for texture lookups. The extra UV is
        # only the destination of the bake, never a replacement texture mapping.
        if not mesh.uv_layers:
            # Without a submitted UV map the shader should see zero UVs, not
            # the coordinates of the measurement atlas.
            mesh.uv_layers.new(name='Missing source UV', do_init=False)
        uv = mesh.uv_layers.new(name='Sticker destination', do_init=False)
        if uv is None:
            raise RuntimeError('No free UV layer for sticker measurement')
        for face in mesh.polygons:
            x, y = face.index % COLS, face.index // COLS
            for loop, (dx, dy) in zip(face.loop_indices, ((0, 0), (1, 0), (0, 1))):
                uv.uv[loop].vector = ((x + dx) / COLS, (y + dy) / rows)

        # A private material copy keeps the actual node graph and input links.
        # Feed only the active base color to emission to exclude lighting/Fresnel.
        for index, material in slots.items():
            copy = temporary(bpy.data.materials, material.copy())
            mesh.materials[index] = copy
            tree = copy.node_tree
            socket = color_socket(copy, target)
            emit = tree.nodes.new('ShaderNodeEmission')
            tree.links.new(socket, emit.inputs['Color'])
            output = tree.get_output_node('CYCLES')
            if output is None:
                output = tree.nodes.new('ShaderNodeOutputMaterial')
                output.target = 'CYCLES'
                output.is_active_output = True
            tree.links.new(emit.outputs[0], output.inputs['Surface'])
            texture = tree.nodes.new('ShaderNodeTexImage')
            texture.image = image
            tree.nodes.active = texture
        # Never bake to an active image in a different submitted material.
        # Only the requested faces are read from the resulting atlas.
        fallback = mesh.materials[next(iter(slots))]
        for index in range(len(mesh.materials)):
            if index not in slots:
                mesh.materials[index] = fallback

        view = stage.view_layers[0]
        with bpy.context.temp_override(scene=stage, view_layer=view, active_object=probe,
                                       object=probe, selected_objects=[probe], selected_editable_objects=[probe]):
            view.update()
            view.objects.active = probe
            probe.select_set(True, view_layer=view)
            status = bpy.ops.object.bake(type='EMIT', margin=0, uv_layer=uv.name)
            if 'FINISHED' not in status:
                raise RuntimeError('Could not bake sticker colors')
        pixels = np.empty(width * height * 4, dtype=np.float32)
        image.pixels.foreach_get(pixels)
        tiles = pixels.reshape(rows, TILE, COLS, TILE, 4).swapaxes(1, 2).reshape(-1, TILE, TILE, 4)
        samples = tiles[:count, INTERIOR]
        if not np.isfinite(samples).all() or not np.all(samples[..., 3] > 0):
            raise RuntimeError(f'Incomplete sticker measurement: {obj.name}')
        return samples[..., :3]
