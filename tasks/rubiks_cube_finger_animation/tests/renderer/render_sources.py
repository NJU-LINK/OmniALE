"""Follow render inputs through enabled links, group sockets and mute bypasses."""


def active_compositor_images(scene, *, moving_only=False):
    if not scene.render.use_compositing:
        return []
    tree = getattr(scene, 'compositing_node_group', None)
    if tree is None and getattr(scene, 'use_nodes', True):
        tree = getattr(scene, 'node_tree', None)
    if tree and _render_over_background(scene, tree):
        return []
    return _sources(tree, ('COMPOSITE', 'GROUP_OUTPUT'), moving_only)


def _render_over_background(scene, tree):
    """An unmodified render over a still backplate cannot use it as a foreground replacement."""
    def image_source(socket):
        if socket is None or len(socket.links) != 1:
            return None
        link = socket.links[0]
        if (link.is_valid and not link.is_muted and not link.from_node.mute
                and link.from_socket.identifier == 'Image'):
            return link.from_node

    if getattr(tree, 'animation_data', None):
        return False
    outputs = [n for n in tree.nodes if n.type == 'GROUP_OUTPUT' and getattr(n, 'is_active_output', False)]
    if len(outputs) != 1 or not outputs[0].inputs or any(s.links for s in list(outputs[0].inputs)[1:]):
        return False
    over = image_source(outputs[0].inputs[0])
    if not over or over.type != 'ALPHAOVER':
        return False
    ports = {s.identifier: s for s in over.inputs}
    if (not {'Background', 'Foreground', 'Fac', 'Type'} <= ports.keys()
            or any(s.links for k, s in ports.items() if k not in ('Background', 'Foreground'))
            or ports['Fac'].default_value != 1 or ports['Type'].default_value != 'Over'):
        return False
    front, back = image_source(ports['Foreground']), image_source(ports['Background'])
    if (not front or front.type != 'R_LAYERS' or front.scene != scene or not back
            or not any(layer.use and layer.name == front.layer for layer in scene.view_layers)):
        return False
    return ((back.type == 'MOVIECLIP' and back.clip is None)
            or (back.type == 'IMAGE' and (back.image is None or back.image.source in {'FILE', 'GENERATED'})))


def picture_objects(scene, *, layers=None, include_hidden=False):
    """Respect render exclusions, including objects reachable via collection instances."""
    if layers is None:
        layers = scene.view_layers
    branches = [layer.layer_collection for layer in layers if layer.use]
    pending = []
    while branches:
        layer = branches.pop()
        if layer.exclude or (not include_hidden and layer.collection.hide_render):
            continue
        pending.extend(layer.collection.objects)
        branches.extend(layer.children)
    objects = set()
    while pending:
        obj = pending.pop()
        if obj in objects or (not include_hidden and obj.hide_render):
            continue
        objects.add(obj)
        if obj.instance_type == 'COLLECTION' and obj.instance_collection:
            collections = [obj.instance_collection]
            while collections:
                collection = collections.pop()
                if include_hidden or not collection.hide_render:
                    pending.extend(collection.objects)
                    collections.extend(collection.children)
    return objects


def _uses_slot(obj, index):
    """Ignore a spare mesh slot only when its face assignments are stable."""
    mesh = getattr(obj, 'data', None)
    if (obj.type != 'MESH' or not hasattr(mesh, 'polygons') or getattr(mesh, 'animation_data', None)
            or getattr(obj, 'particle_systems', None)
            or any(mod.type not in {'ARMATURE', 'SUBSURF', 'SMOOTH', 'LATTICE', 'CORRECTIVE_SMOOTH'}
                   for mod in getattr(obj, 'modifiers', ()))):
        return True
    count = len(obj.material_slots)
    return any(face.material_index == index or face.material_index >= count for face in mesh.polygons)


def active_movie_textures(scene, objects=None):
    engine = getattr(getattr(scene, 'render', None), 'engine', None)
    target = {'CYCLES': 'CYCLES', 'BLENDER_EEVEE': 'EEVEE', 'BLENDER_EEVEE_NEXT': 'EEVEE'}.get(engine)
    cache, active = {}, set()

    def add(owner, obj=None, index=0):
        tree = owner.node_tree
        if not tree:
            return
        key = tree.as_pointer()
        if key not in cache:
            sources = _sources(tree, ('OUTPUT_MATERIAL', 'OUTPUT_WORLD', 'OUTPUT_LIGHT'), True, target)
            cache[key] = [f'{tree.name}/{source}' for source in sources]
        if cache[key] and (obj is None or _uses_slot(obj, index)):
            active.update(cache[key])

    if scene.world:
        add(scene.world)
    if objects is None:
        objects = [obj for obj in scene.objects if not obj.hide_render]
    overridden, ordinary = set(), set()
    layers = [layer for layer in getattr(scene, 'view_layers', ()) if layer.use]
    if target and any(getattr(layer, 'material_override', None) for layer in layers):
        # The caller may have sampled visibility on several frames. Recover
        # layer membership without filtering those objects by the last frame.
        objects = set(objects)
        for layer in layers:
            members = objects & picture_objects(scene, layers=[layer], include_hidden=True)
            if layer.material_override:
                overridden.update(members)
                if any(obj.type in {'MESH', 'CURVE', 'SURFACE', 'FONT', 'META', 'CURVES',
                                    'VOLUME', 'POINTCLOUD'} for obj in members):
                    add(layer.material_override)
            else:
                ordinary.update(members)
        overridden.difference_update(ordinary)
    for obj in objects:
        if obj.type == 'LIGHT':
            add(obj.data)
        if overridden and obj in overridden:
            continue
        for index, slot in enumerate(obj.material_slots):
            if slot.material:
                add(slot.material, obj, index)
    return sorted(active)


def _sources(tree, output_types, moving_only, target=None):
    if tree is None:
        return []

    def outputs(nodes, kind):
        matching = [node for node in nodes if node.type == kind and (kind == 'GROUP_OUTPUT' or not node.mute)]
        active = [node for node in matching if getattr(node, 'is_active_output', False)]
        return active or matching[:1]

    def socket_for(sockets, source):
        return next((socket for socket in sockets if socket.identifier == source.identifier), None)

    found, visited = set(), set()

    def trace_input(socket, groups):
        if socket is None or getattr(socket, 'is_unavailable', False):
            return
        for link in socket.links:
            if not link.is_muted and link.is_valid:
                trace_output(link.from_node, link.from_socket, groups)

    def trace_output(node, output, groups):
        key = (tuple(group.as_pointer() for group in groups), output.as_pointer())
        if key in visited:
            return
        visited.add(key)
        if node.mute:
            for link in node.internal_links:
                if link.to_socket == output:
                    trace_input(link.from_socket, groups)
        elif (node.type == 'MOVIECLIP'
              or (node.type == 'IMAGE' and not moving_only)
              or getattr(getattr(node, 'image', None), 'source', None) in ('MOVIE', 'SEQUENCE')):
            found.add('/'.join([*(group.name for group in groups), node.name]))
        elif node.type == 'GROUP' and node.node_tree is not None:
            for group_output in outputs(node.node_tree.nodes, 'GROUP_OUTPUT'):
                trace_input(socket_for(group_output.inputs, output), groups + (node,))
        elif node.type == 'GROUP_INPUT' and groups:
            trace_input(socket_for(groups[-1].inputs, output), groups[:-1])
        else:
            for socket in node.inputs:
                trace_input(socket, groups)

    if target and callable(getattr(tree, 'get_output_node', None)):
        node = tree.get_output_node(target)
        selected = [node] if node and not node.mute else []
    else:
        selected = [node for kind in output_types for node in outputs(tree.nodes, kind)]
    for node in selected:
        for socket in node.inputs:
            trace_input(socket, ())
    return sorted(found)
