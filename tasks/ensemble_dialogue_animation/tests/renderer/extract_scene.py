"""Trusted Blender-only extractor; run with just a sealed submission mounted read-only."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import sys
import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from wav_mixdown import mixdown_wav
from render_sources import active_compositor_images, active_movie_textures, picture_objects
from scene_selection import scene_sources
from render_visibility import enable_geometry_evaluation, hidden_for_render
from cycles_device import configure_cycles


def migrate_material_drivers():
    """Keep the legacy Cycles displacement driver on its current RNA property."""
    migrated = []
    for material in bpy.data.materials:
        if material.library or material.animation_data is None:
            continue
        for curve in material.animation_data.drivers:
            if curve.data_path == 'cycles.displacement_method':
                curve.data_path = 'displacement_method'
                migrated.append(material.name)
    return migrated

def digest(path):
    h=hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda:stream.read(1048576),b''):h.update(chunk)
    return h.hexdigest()

def scene_rigs(scene):
    # Armatures are controls. Only the driven mesh and its enabled modifier must render.
    return [obj for obj in scene.objects if obj.type == 'ARMATURE']


def isolate_sound(item):
    """Detach a nonportable local sound datablock before rendering, never follow or relink it."""
    if item.library or not item.is_editable:
        return False
    try:
        item.filepath = ''
    except (AttributeError, RuntimeError, TypeError):
        return False
    return not item.filepath


def has_deform_data(mesh):
    """Check before reading MeshVertex.groups, which can allocate an empty weight layer.

    In Blender 5.2 the allocation itself changes envelope deformation when a
    named modifier mask has no stored weights. Inspect a separate BMesh first.
    """
    if not mesh.vertex_groups:
        return False
    if not hasattr(mesh.data, 'bl_rna'):
        return True  # Detached geometry snapshots already store explicit vertex weights.
    import bmesh
    copy = bmesh.new(use_operators=False)
    try:
        copy.from_mesh(mesh.data)
        return copy.verts.layers.deform.active is not None
    finally:
        copy.free()


def mask_filter(mesh, mod):
    """Blender applies a named modifier mask only when that vertex group exists."""
    name = getattr(mod, 'vertex_group', '')
    mask = mesh.vertex_groups.get(name) if name else None
    if mask is None:
        return None

    def influenced(vertex):
        weight = next((g.weight for g in vertex.groups if g.group == mask.index), 0.)
        return weight < 1. if mod.invert_vertex_group else weight > 0.

    return influenced


def skin_bindings(mesh, rigs):
    """Identify the bones that can deform this mesh in the render."""
    drivers = [mod for mod in mesh.modifiers if mod.type == 'ARMATURE'
               and mod.show_render and mod.use_vertex_groups and mod.object in rigs]
    if not drivers or not has_deform_data(mesh):
        return set()
    groups = {g.index: g.name for g in mesh.vertex_groups}
    bindings = set()
    for mod in drivers:
        influenced = mask_filter(mesh, mod)
        weighted = {groups.get(w.group) for vertex in mesh.data.vertices
                    if influenced is None or influenced(vertex)
                    for w in vertex.groups if w.weight > 0}
        bindings.update((mod.object.name, bone.name) for bone in mod.object.data.bones
                        if bone.use_deform and bone.name in weighted)
    return bindings


def envelope_bindings(mesh, rigs, moving):
    """Check the envelope weights of a mesh without a usable vertex-group binding."""
    for mod in mesh.modifiers:
        if (mod.type != 'ARMATURE' or not mod.show_render or not mod.use_bone_envelopes
                or mod.object not in rigs):
            continue
        stored = has_deform_data(mesh)
        influenced = mask_filter(mesh, mod) if stored else None
        rig = mod.object
        inverse = rig.matrix_world.inverted_safe() @ mesh.matrix_world
        # Envelope fallback is per vertex. A named but unassigned bone group
        # does not disable it. Even an explicit zero in a deform group does.
        groups = set()
        if stored and mod.use_vertex_groups:
            names = {b.name for b in rig.data.bones if b.use_deform}
            groups = {g.index for g in mesh.vertex_groups if g.name in names}
        for bone in rig.data.bones:
            key = (rig.name, bone.name)
            if key not in moving or not bone.use_deform or bone.envelope_weight <= 0:
                continue
            if any((influenced is None or influenced(v))
                   and (not groups or not any(w.group in groups for w in v.groups))
                   and bone.evaluate_envelope(inverse @ v.co) > 0
                   for v in mesh.data.vertices):
                yield key
                break


def volume_part(mesh):
    """Require noncoplanar 3D parts, not flat cards on a moving bone."""
    data = mesh.data
    if len(data.vertices) < 4 or len(data.polygons) < 4:
        return False
    xyz = np.empty((len(data.vertices), 3), dtype=np.float32)
    data.vertices.foreach_get('co', xyz.ravel())
    if not np.isfinite(xyz).all():
        return False
    xyz -= xyz.mean(axis=0)
    return np.linalg.matrix_rank(xyz.T @ xyz) == 3


def articulated_bindings(samples, moving):
    """Verify directly bone-parented parts only when the regular skin route is unavailable.

    A single moving prop, a still hierarchy and a rigid translation of the entire rig
    cannot establish articulation. Both the relative bone pose and the relative
    placement of the corresponding volumes must actually change in the same shot.
    """
    volumes, previous, result = {}, {}, {}
    for sample in samples:
        first = {}
        for obj, (bone, world) in sample.items():
            if obj not in volumes:
                volumes[obj] = volume_part(obj)
            if not volumes[obj]:
                continue
            rig = obj.parent
            other = first.setdefault(rig, obj)
            if other.parent_bone == obj.parent_bone:
                continue
            base_bone, base_world = sample[other]
            relative = (base_bone.inverted_safe() @ bone, base_world.inverted_safe() @ world)
            prior = previous.setdefault((other, obj), relative)
            if all(not np.allclose(before, now, rtol=0, atol=1e-6) for before, now in zip(prior, relative)):
                for part in (other, obj):
                    key = (rig.name, part.parent_bone)
                    if key in moving:
                        result[part] = {key}
    return result


def changed_fraction(output, frame, delta):
    """Decide only whether to render more probes. The verifier remeasures the sealed PNGs."""
    def rgb(folder):
        image = bpy.data.images.load(str(output / folder / f'{frame:04d}.png'), check_existing=False)
        try:
            image.colorspace_settings.name = 'Non-Color'
            values = np.empty(len(image.pixels), dtype=np.float32)
            image.pixels.foreach_get(values)
            # Pillow converts 16-bit RGB PNGs to their high bytes. For an
            # 8-bit input, x * 257 has the same high byte as x.
            return np.rint(values.reshape(-1, 4)[:, :3] * 65535) // 256
        finally:
            bpy.data.images.remove(image)
    return float(np.mean(np.abs(rgb('frames') - rgb('intervention')).mean(axis=1) > delta))


def main():
    p=argparse.ArgumentParser();p.add_argument('--submission',type=Path,default=Path('/submission'))
    p.add_argument('--out',type=Path,default=Path('/evidence'));p.add_argument('--frames',required=True);p.add_argument('--frame-count',type=int,required=True)
    p.add_argument('--render-device',choices=['auto','cpu','cuda'],default='auto')
    p.add_argument('--ablation', type=json.loads)
    p.add_argument('--render',action='store_true');a=p.parse_args(sys.argv[sys.argv.index('--')+1:])
    a.out.mkdir(parents=True,exist_ok=True)
    project=a.submission/'scene.blend'
    report={'schema':'sprite-project-v05','blender':bpy.app.version_string,
            'status':'measured','project_sha256':digest(project),
            'comparison':'submission project replay vs its own film; not reference reconstruction quality'}
    try:
        bpy.ops.wm.open_mainfile(filepath=str(project), load_ui=False, use_scripts=False)
    except RuntimeError as exc:
        report.update(status='invalid_project', reason=str(exc))
        (a.out / 'project.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
        return
    opened = bpy.context.scene
    scene, audio_scene, override = scene_sources(opened, bpy.data.scenes, a.frame_count)
    report['scene_sources'] = {'opened': opened.name, 'picture': scene.name, 'sound': audio_scene.name,
                               'camera_override': override.name if override else None}
    if scene != opened:
        bpy.context.window.scene = scene
        if override:
            # A CAMERA strip overrides the source's marker cuts. Standalone
            # Blender renders would otherwise reapply them during render().
            for marker in scene.timeline_markers:
                marker.camera = None
            scene.camera = override
    enable_geometry_evaluation(scene)
    report['migrated_material_drivers'] = migrate_material_drivers()
    report['original_settings']={'frame_start':scene.frame_start,'frame_end':scene.frame_end,
        'fps':scene.render.fps,'fps_base':scene.render.fps_base,
        'resolution':[scene.render.resolution_x,scene.render.resolution_y,scene.render.resolution_percentage],
        'camera':scene.camera.name if scene.camera else None,'engine':scene.render.engine}
    report['text_modules']=[t.name for t in bpy.data.texts if t.use_module]
    dependencies=[]
    isolated_sounds = []
    for blocktype in ('images','sounds','movieclips','libraries','fonts','cache_files','volumes'):
        for item in getattr(bpy.data,blocktype,[]):
            raw=getattr(item,'filepath','')
            packed=bool(getattr(item,'packed_file',None) or getattr(item,'packed_files',[]))
            if not raw or raw.startswith('<') or packed or item.users == 0:continue
            if blocktype == 'images' and item.source in {'GENERATED','VIEWER'}:continue
            path=Path(bpy.path.abspath(raw,library=getattr(item,'library',None))).resolve()
            confined=path==a.submission.resolve() or a.submission.resolve() in path.parents
            entry = {'kind':blocktype,'name':item.name,'raw_path':raw,'confined':confined,
                     'relative':raw.startswith('//'),'exists':path.is_file() if confined else False}
            if blocktype == 'sounds' and not (confined and entry['relative']) and isolate_sound(item):
                isolated_sounds.append(item.name)
                entry['isolated'] = True
            dependencies.append(entry)
    strips=list(audio_scene.sequence_editor.strips_all) if audio_scene.sequence_editor else []
    for strip in strips:
        paths=([strip.filepath] if strip.type=='MOVIE' else
               [str(Path(strip.directory)/element.filename) for element in strip.elements] if strip.type=='IMAGE' else [])
        for raw in paths:
            path=Path(bpy.path.abspath(raw)).resolve()
            confined=path==a.submission.resolve() or a.submission.resolve() in path.parents
            dependencies.append({'kind':'sequencer','name':strip.name,'raw_path':raw,'confined':confined,
                'relative':raw.startswith('//'),'exists':path.is_file() if confined else False})
    report['dependencies']=dependencies
    report['isolated_sounds'] = isolated_sounds
    safe_paths = all((d['confined'] and d['relative']) or (d['kind'] == 'sounds' and d.get('isolated'))
                     for d in dependencies)
    report['dependency_pass'] = safe_paths and all(d['exists'] for d in dependencies if d['kind'] != 'sounds')
    report['sound_dependencies_present'] = not isolated_sounds and all(
        d['exists'] for d in dependencies if d['kind'] == 'sounds')
    report['strips']=[{'name':s.name,'type':s.type,'start':s.frame_final_start,'end':s.frame_final_end,
                       'mute':s.mute,'sound':s.sound.filepath if s.type=='SOUND' and s.sound else None} for s in strips]
    report['image_sources']=[{'name':i.name,'source':i.source,'size':list(i.size),
                             'packed':bool(i.packed_file)} for i in bpy.data.images]
    report['compositor_image_nodes'] = active_compositor_images(scene, moving_only=True)
    visible_objects = set()
    report['vse_picture_flags']=[s.name for s in strips if s.type in ('MOVIE','IMAGE') and not s.mute]
    rigs = scene_rigs(scene)
    meshes=[o for o in scene.objects if o.type=='MESH']
    bone_parts = [o for o in meshes if o.parent_type == 'BONE' and o.parent in rigs
                  and o.parent_bone in o.parent.pose.bones]
    joint_samples = []
    report['rigs']=[{'name':o.name,'bones':len(o.data.bones),'action':o.animation_data.action.name
                     if o.animation_data and o.animation_data.action else None} for o in rigs]
    bindings, weight_cache, envelope_frames = {}, {}, {}
    initial_pose, moving = {}, set()
    frames=sorted(set(map(int,a.frames.split(','))))
    scene_fps=scene.render.fps/scene.render.fps_base

    def weights(mesh):
        enabled = tuple((mod.object, mod.vertex_group, mod.invert_vertex_group) for mod in mesh.modifiers
                        if mod.type == 'ARMATURE' and mod.show_render and mod.use_vertex_groups)
        key = (mesh, enabled)
        if key not in weight_cache:
            weight_cache[key] = skin_bindings(mesh, rigs)
        return weight_cache[key]

    def set_time(frame):
        value=1+frame*scene_fps/24
        scene.frame_set(math.floor(value),subframe=value-math.floor(value))
        if override:
            scene.camera = override
    observations=[]
    for frame in frames:
        set_time(frame);bpy.context.view_layer.update()
        # A saved frame may precede an entrance or follow an exit. Include the
        # union of visible meshes, still requiring a moving weighted bone.
        visible = picture_objects(scene)
        visible_objects.update(visible)
        if len(bone_parts) > 1:
            joint_samples.append({o: (o.parent.pose.bones[o.parent_bone].matrix.copy(), o.matrix_world.copy())
                                  for o in bone_parts if o in visible})
        for mesh in meshes:
            if mesh not in visible:
                continue
            # A modifier may also be switched on at the character's entrance.
            # Do not rescan the weights unless the active armature binding changed.
            bindings.setdefault(mesh, set()).update(weights(mesh))
            if mesh not in envelope_frames and any(mod.type == 'ARMATURE' and mod.show_render
                    and mod.use_bone_envelopes for mod in mesh.modifiers):
                envelope_frames[mesh] = frame
        bones={o.name:{b.name:[round(float(x),6) for row in b.matrix for x in row]
                 for b in o.pose.bones if b.name in ('Jaw','FK-Head','FK-Neck','MSTR-Mouth','FK-UpperArm.L','FK-UpperArm.R')}
               for o in rigs}
        pose_hashes = {}
        for rig in rigs:
            pose = []
            for bone in rig.pose.bones:
                key = rig.name, bone.name
                matrix = [round(float(x), 6) for row in bone.matrix for x in row]
                if initial_pose.setdefault(key, matrix) != matrix:
                    moving.add(key)
                pose.append(matrix)
            pose_hashes[rig.name] = hashlib.sha256(json.dumps(pose).encode()).hexdigest()
        observations.append({'frame':frame,'bones':bones,'all_pose_sha256':pose_hashes})
    report['animation_observations']=observations
    report['screen_media_flags'] = active_movie_textures(scene, visible_objects)
    report['mesh_count']=len(bindings)
    # Hide only meshes with moving, weighted bones. A detached animated armature
    # cannot establish the contribution of unrelated static geometry.
    report['has_camera']=bool(scene.camera)
    skinned = {mesh: keys & moving for mesh, keys in bindings.items() if keys & moving}
    envelopes, articulated = set(), set()

    def record_cast():
        report['envelope_meshes'] = sorted(o.name for o in envelopes)
        report['articulated_meshes'] = sorted(o.name for o in articulated)
        report['rigged_meshes'] = len(skinned)
        report['observed_varying_rigs'] = sorted({rig for keys in skinned.values() for rig, _ in keys})
        report['has_native_geometry'] = bool(rigs and skinned)

    def include_alternatives():
        # A weighted accessory must not suppress the rest of an articulated cast.
        # Keep the original six interventions if their evidence was sufficient.
        saved = scene.frame_current, scene.frame_subframe
        try:
            for mesh, frame in envelope_frames.items():
                if mesh in skinned:
                    continue
                if scene.frame_current != frame + 1:
                    set_time(frame)
                influences = set(envelope_bindings(mesh, rigs, moving))
                if influences:
                    skinned[mesh] = influences
                    envelopes.add(mesh)
        finally:
            if (scene.frame_current, scene.frame_subframe) != saved:
                scene.frame_set(saved[0], subframe=saved[1])
        for mesh, keys in articulated_bindings(joint_samples, moving).items():
            if mesh not in skinned:
                skinned[mesh] = keys
                articulated.add(mesh)

    primary_skin = bool(skinned)
    if not primary_skin and moving:
        include_alternatives()
    record_cast()
    report['evidence_limits']=['Geometry presence alone does not prove the rendered picture comes from it.',
        'Static source images, indirect texture graphs, and full-scene plagiarism require intervention/render checks.',
        'No original reference scene is available; extracted bone curves cannot be compared to original curves.']
    valid_timeline = (scene.frame_start, scene.frame_end) == (1, a.frame_count) and math.isclose(
        scene_fps, 24, rel_tol=0, abs_tol=1e-6)
    width, height, percent = report['original_settings']['resolution']
    valid_resolution = percent > 0 and (width * percent // 100, height * percent // 100) == (1280, 536)
    if (a.render and valid_timeline and valid_resolution and report['has_camera']
            and report['dependency_pass'] and report['has_native_geometry']):
        if scene.render.engine=='CYCLES':
            backend = configure_cycles(bpy, scene, a.render_device)
            print('Cycles replay device:', backend, flush=True)
            report['cycles_device'] = scene.cycles.device
        # Picture is rendered from the editable scene, never VSE/image-based presentation.
        scene.render.use_sequencer=False
        scene.render.resolution_x=1280;scene.render.resolution_y=536;scene.render.resolution_percentage=100
        scene.render.image_settings.media_type = 'IMAGE'
        scene.render.image_settings.file_format='PNG';scene.render.film_transparent=False
        rendered=[]
        for frame in frames:
            set_time(frame);scene.render.filepath=str(a.out/f'frames/{frame:04d}.png')
            Path(scene.render.filepath).parent.mkdir(exist_ok=True)
            bpy.ops.render.render(write_still=True)
            rendered.append({'frame':frame,'sha256':digest(Path(scene.render.filepath))})
        report['renders']=rendered
        # Intervention: hide editable characters. A video/card standing in for them stays visible.
        mid = len(frames) // 2
        probes = (frames[0], frames[mid], frames[-1])
        if len(frames) >= 6:
            probes = frames[:2] + frames[mid-1:mid+1] + frames[-2:]
        report['intervention'] = []
        def intervene(frame):
            set_time(frame);scene.render.filepath=str(a.out/f'intervention/{frame:04d}.png')
            Path(scene.render.filepath).parent.mkdir(exist_ok=True)
            on_screen = picture_objects(scene)
            active = [obj for obj in skinned if obj in on_screen and (
                obj in articulated or weights(obj) & moving or
                (obj in envelopes and any(envelope_bindings(obj, rigs, moving))))]
            visible = [obj.name for obj in active]
            with hidden_for_render(active):
                bpy.ops.render.render(write_still=True)
            report['intervention'].append({'frame': frame, 'hidden': visible,
                                           'sha256': digest(Path(scene.render.filepath))})
            return visible

        hidden = {frame: intervene(frame) for frame in probes}
        if a.ablation:
            supplemental = []
            for group, reserve in zip(a.ablation['groups'], a.ablation['reserve'], strict=True):
                if reserve and not any(hidden[f] and changed_fraction(a.out, f, a.ablation['delta'])
                                       >= a.ablation['fraction'] for f in group):
                    supplemental.extend(reserve)
            if supplemental and primary_skin:
                include_alternatives()
                record_cast()
            for frame in supplemental:
                intervene(frame)
        if report['sound_dependencies_present'] and any(s.type=='SOUND' and not s.mute for s in strips):
            if audio_scene != scene:
                bpy.context.window.scene = audio_scene
            audio_scene.frame_start=1;audio_scene.frame_end=a.frame_count
            mixdown_wav(a.out/'project_audio.wav', channels='STEREO', mixrate=48000)
            report['mixed_audio']='project_audio.wav'
    (a.out/'project.json').write_text(json.dumps(report,indent=2)+'\n')
    print('PROJECT_EXTRACTION='+json.dumps({k:report[k] for k in ('status','dependency_pass','has_native_geometry','observed_varying_rigs')}))

if __name__=='__main__':main()
