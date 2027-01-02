"""Blender 5.2 visibility controls in the verifier's private, unsaved project copy."""
from contextlib import contextmanager

import bpy


def property_curves(owner, path):
    """Read only the bound slot, including drivers and actions nested inside NLA strips."""
    data = getattr(owner, 'animation_data', None)
    if not data:
        return
    yield from (curve for curve in data.drivers if curve.data_path == path)
    pending = [data] + [strip for track in data.nla_tracks for strip in track.strips]
    while pending:
        binding = pending.pop()
        if getattr(binding, 'type', '') == 'META':
            pending.extend(binding.strips)
        action = getattr(binding, 'action', None)
        slot = getattr(binding, 'action_slot', None)
        if action is not None and slot is not None:
            for layer in action.layers:
                for strip in layer.strips:
                    if strip.type == 'KEYFRAME':
                        bag = strip.channelbag(slot)
                        if bag is not None:
                            yield from (curve for curve in bag.fcurves if curve.data_path == path)


@contextmanager
def hidden_for_render(objects):
    """A frame update during rendering can undo a plain hide_render assignment."""
    states = [(obj, obj.hide_render) for obj in objects]
    muted = []

    def verify():
        if any(not obj.hide_render for obj, _ in states):
            raise RuntimeError('Blender did not retain the requested visibility intervention')

    try:
        for obj, _ in states:
            for curve in property_curves(obj, 'hide_render'):
                if not curve.mute:
                    curve.mute = True
                    muted.append(curve)
            obj.hide_render = True
        bpy.context.view_layer.update()
        verify()
        yield
        verify()
    finally:
        for obj, saved in states:
            obj.hide_render = saved
        for curve in muted:
            curve.mute = False


def enable_geometry_evaluation(scene):
    """Viewport switches can remove a rendered object's animation from the evaluation graph."""
    # Do not enable sources disabled in the render, including excluded collections.
    collections = render_collections(scene)
    disabled = [c for c in collections if c.hide_viewport]
    disabled.extend(o for o in scene.objects if o.hide_viewport and render_member(o, collections))
    for owner in disabled:
        owner.hide_viewport = False
    if disabled:
        bpy.context.view_layer.update()


def render_collections(scene):
    """Respect excluded and render-hidden collection paths, independently of viewport eyes."""
    result = set()
    pending = [layer.layer_collection for layer in scene.view_layers if layer.use]
    while pending:
        branch = pending.pop()
        if branch.exclude or branch.collection.hide_render:
            continue
        result.add(branch.collection)
        pending.extend(branch.children)
    return result


def render_member(obj, collections):
    return not obj.hide_render and any(c in collections for c in obj.users_collection)
