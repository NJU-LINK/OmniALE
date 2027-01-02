"""Bind picture and sound to the opened scene or a directly connected full-length edit."""
import math


def timeline(scene, frame_count):
    render = scene.render
    return ((scene.frame_start, scene.frame_end) == (1, frame_count)
            and render.fps_base > 0
            and math.isclose(render.fps / render.fps_base, 24, abs_tol=1e-6, rel_tol=0))


def active_strips(scene, frame_count):
    editor = scene.sequence_editor
    if not editor:
        return []
    return [s for s in editor.strips if not s.mute and not editor.channels[s.channel].mute
            and s.left_handle < frame_count + 1 and s.right_handle > 1]


def camera_strip(master, frame_count):
    """Only accept an unambiguous, real-time reference to a camera, never another edit."""
    if not master.render.use_sequencer or not timeline(master, frame_count):
        return None
    pictures = [s for s in active_strips(master, frame_count) if s.type != 'SOUND']
    if len(pictures) != 1:
        return None
    strip = pictures[0]
    if (strip.type != 'SCENE' or strip.scene_input != 'CAMERA' or not strip.scene
            or strip.scene == master or not timeline(strip.scene, frame_count)
            or (strip.left_handle, strip.right_handle) != (1, frame_count + 1)
            or strip.content_start != 1 or strip.content_duration != frame_count
            or strip.content_trim_start or strip.content_trim_end or strip.retiming_keys
            or strip.use_reverse_frames or strip.strobe > 1 or strip.blend_alpha < 1
            or strip.use_flip_x or strip.use_flip_y or strip.modifiers):
        return None
    trans, crop = strip.transform, strip.crop
    if (trans.offset_x or trans.offset_y or trans.rotation or trans.scale_x != 1 or trans.scale_y != 1
            or crop.min_x or crop.min_y or crop.max_x or crop.max_y):
        return None
    camera = strip.scene_camera or strip.scene.camera
    if not camera or camera.type != 'CAMERA' or strip.scene.objects.get(camera.name) != camera:
        return None
    return strip


def has_sound(scene, frame_count):
    return any(s.type == 'SOUND' and s.sound for s in active_strips(scene, frame_count))


def scene_sources(opened, scenes, frame_count):
    """An editable full-length scene strip may hold the supplied character bodies."""
    picture = sound = opened
    link = camera_strip(opened, frame_count)
    bodies = {'Koro.body', 'Oti.body'}
    if (link and not (opened.camera and bodies.issubset(opened.objects.keys()))
            and bodies.issubset(link.scene.objects.keys())):
        picture = link.scene
        if not has_sound(opened, frame_count):
            sound = picture
        return picture, sound, link.scene_camera

    # Never take audio from an arbitrary sibling scene or choose among several edits.
    if not has_sound(opened, frame_count):
        masters = []
        for candidate in scenes:
            if candidate == opened or not has_sound(candidate, frame_count):
                continue
            link = camera_strip(candidate, frame_count)
            if (link and link.scene == opened
                    and (not link.scene_camera or link.scene_camera == opened.camera)):
                masters.append(candidate)
        if len(masters) == 1:
            sound = masters[0]
    return picture, sound, None
