"""Measure evaluated surfaces and independent render evidence. Never trust self reports."""
from pathlib import Path
import bpy, sys, json, math, hashlib
import numpy as np
from mathutils import Vector
from bpy_extras.object_utils import world_to_camera_view
sys.path.insert(0,str(Path(__file__).resolve().parent))
from scoring_metrics import view_discontinuity
from submission_checks import active_picture_strips, file_dependency
from blender_gpu import configure_gpu
from wav_mixdown import mixdown_wav
from render_visibility import enable_geometry_evaluation, hidden_for_render
from render_sources import active_compositor_images, active_movie_textures, picture_objects
from scene_selection import scene_sources

args=sys.argv[sys.argv.index('--')+1:];spec=Path(args[0]);out=Path(args[1]);out.mkdir(parents=True,exist_ok=True)
target=json.loads(spec.read_text())
opened = bpy.context.scene
s, sound_scene, override = scene_sources(opened, bpy.data.scenes, 180)
if s != opened:
    bpy.context.window.scene = s
    if override:
        s.camera = override
        for marker in s.timeline_markers:
            marker.camera = None
enable_geometry_evaluation(s)
BODY_PROBES = {
    'Koro': {'nose', 'skull', 'neck', 'shoulder', 'hip', 'ear_L', 'ear_R', 'front_R', 'front_L', 'back_R', 'back_L'},
    'Oti': {'head', 'belly', 'tail', 'wing_L', 'wing_R', 'foot_L', 'foot_R'},
}


def surface(name, *, required=True):
    o=bpy.data.objects.get(name)
    if not o or o.type != 'MESH':
        if not required:
            return None, {}
        raise ValueError('BERRY_PROJECT_CONTENT_FAILURE: required real mesh missing: '+name)
    ev=o.evaluated_get(bpy.context.evaluated_depsgraph_get());mesh=ev.to_mesh()
    if not mesh or len(mesh.vertices) < 3 or not mesh.polygons:
        ev.to_mesh_clear()
        if not required:
            return None, {}
        raise ValueError('BERRY_PROJECT_CONTENT_FAILURE: empty evaluated surface: '+name)
    local=np.empty(len(mesh.vertices)*3,dtype=float);mesh.vertices.foreach_get('co',local);local=local.reshape(-1,3)
    transform=np.array(ev.matrix_world);points=local@transform[:3,:3].T+transform[:3,3]
    wanted={group.index:group.name[6:] for group in o.vertex_groups if group.name.startswith('probe_')}
    selected={index:[] for index in wanted}
    for i,v in enumerate(mesh.vertices):
        for group in v.groups:
            if group.group in selected and group.weight>.5:selected[group.group].append(i)
    groups={}
    for index,name in wanted.items():
        if not selected[index]:
            continue
        groups[name]=points[selected[index]].mean(axis=0).tolist()
    ev.to_mesh_clear();return points,groups
def project(point):
    p=world_to_camera_view(s,s.camera,Vector(point));return [p.x*320,(1-p.y)*180,p.z]
def sample(t):
    f=1+t*24;s.frame_set(int(f),subframe=f-int(f));bpy.context.view_layer.update()
    row={'t':t,'camera':s.camera.name if s.camera else None,'actors':{}}
    if not s.camera:raise ValueError('BERRY_PROJECT_CONTENT_FAILURE: no active camera')
    for actor in ['Koro','Oti']:
        points,groups=surface(actor+'.body')
        centered=points-points.mean(axis=0);values=np.linalg.svd(centered,compute_uv=False)
        row['actors'][actor]={'points':{k:project(p) for k,p in groups.items()},'world':groups,
                              'center':project(points.mean(axis=0)),'count':len(points),'singular_values':values.tolist(),
                              'bounds':np.vstack([points.min(axis=0),points.max(axis=0)]).tolist()}
        data = row['actors'][actor]
        data['missing_probes'] = sorted(BODY_PROBES[actor] - groups.keys())
        data['points'].pop('eyes', None)
        data['points'].pop('beak', None)
        eyes=[]
        for side in ['L','R']:
            ep, _ = surface(f'{actor}.eye_{side}', required=False)
            pp, _ = surface(f'{actor}.pupil_{side}', required=False)
            if ep is None:
                continue
            pc = project(pp.mean(axis=0)) if pp is not None else None
            ec=project(ep.mean(axis=0));projected=np.array([project(p)[:2] for p in ep])
            eyes.append({'side':side,'center':ec,'pupil':pc,'bounds':np.vstack([projected.min(axis=0),projected.max(axis=0)]).tolist()})
        row['actors'][actor]['eyes']=eyes
        if len(eyes) == 2:
            data['points']['eyes'] = np.mean([eye['center'] for eye in eyes], axis=0).tolist()
        if actor=='Oti':
            beak, _ = surface('Oti.beak', required=False)
            if beak is not None:
                data['points']['beak'] = project(beak.mean(axis=0))
    return row

# Test the actual render paths over the whole camera timeline. An unused movie
# datablock or muted node is not evidence of a projected performance.
visible_objects = set()
strips=[]
if s.sequence_editor:
    for strip in s.sequence_editor.strips_all:
        strips.append({'name':strip.name,'type':strip.type,'mute':strip.mute,'start':strip.frame_final_start,'end':strip.frame_final_end})
spec_times=target['sample_times'];rows=[sample(t) for t in spec_times]
diagnostic=[sample(t) for t in np.arange(0,target.get('duration_seconds',7.5),1/12)]
camera_timeline=[]
previous_camera=None
def camera_view(camera):
    depsgraph=bpy.context.evaluated_depsgraph_get()
    evaluated=camera.evaluated_get(depsgraph)
    projection=evaluated.calc_matrix_camera(depsgraph,x=640,y=360,
        scale_x=s.render.pixel_aspect_x,scale_y=s.render.pixel_aspect_y)
    matrix=np.array(projection @ evaluated.matrix_world.inverted())
    return matrix/max(float(np.linalg.norm(matrix)),1e-12)
for frame in range(1,round(target.get('duration_seconds',7.5)*24)+1):
    s.frame_set(frame);bpy.context.view_layer.update()
    visible_objects.update(picture_objects(s))
    if not s.camera:raise ValueError('BERRY_PROJECT_CONTENT_FAILURE: no active camera at output frame '+str(frame))
    view=camera_view(s.camera)
    record={'frame':frame,'t':(frame-1)/24,'camera':s.camera.name}
    if previous_camera is not None and previous_camera!=s.camera:
        before=camera_view(previous_camera)
        record.update(view_changed=not bool(np.allclose(before,view,rtol=0,atol=1e-6)),
            previous_view_at_cut=before.tolist(),active_view_at_cut=view.tolist())
    current_camera=s.camera
    if frame>1:
        left=[]
        # 0.01 frames stays outside Blender's keyframe snapping epsilon.
        for step in (.1,.01):
            s.frame_set(frame-1,subframe=1-step);bpy.context.view_layer.update()
            left.append(camera_view(s.camera))
        record.update(view_discontinuity(view,*left))
        record['left_sample_steps_frames']=[.1,.01]
    s.frame_set(frame);bpy.context.view_layer.update()
    camera_timeline.append(record);previous_camera=current_camera
movie_textures = active_movie_textures(s, visible_objects)
movie_textures.extend(active_compositor_images(s, moving_only=True))
if opened != s:
    movie_textures.extend(active_compositor_images(opened, moving_only=True))
sound_dependencies=[]
if sound_scene.sequence_editor:
    for st in sound_scene.sequence_editor.strips_all:
        if st.type!='SOUND' or st.mute or st.frame_final_end<=sound_scene.frame_start or st.frame_final_start>sound_scene.frame_end:continue
        sound = st.sound
        if sound is None:
            sound_dependencies.append({'strip': st.name, 'portable': False, 'available': False})
            continue
        packed=bool(sound.packed_file)
        path=Path(bpy.path.abspath(sound.filepath)).resolve()
        relative=sound.filepath.startswith('//') and path.is_relative_to(Path(bpy.data.filepath).resolve().parent)
        sound_dependencies.append({'strip':st.name,'sound':sound.name,'filepath':sound.filepath,'packed':packed,'portable':bool(packed or relative),'available':bool(packed or path.is_file()),'frame_start':st.frame_start,'frame_final_start':st.frame_final_start,'frame_final_end':st.frame_final_end,'volume':st.volume})
image_dependencies=[]
for img in bpy.data.images:
    if img.type in {'RENDER_RESULT','COMPOSITING'}:continue
    raw=img.filepath
    entry=file_dependency(bpy.path.abspath(raw),Path(bpy.data.filepath).resolve().parent,
        packed=bool(img.packed_file or len(img.packed_files)),generated=img.source=='GENERATED',relative=raw.startswith('//'))
    entry.update(image=img.name,filepath=raw,source=img.source)
    image_dependencies.append(entry)
result={'extraction_schema':2,'blender':bpy.app.version_string,'fps':s.render.fps/s.render.fps_base,'start':s.frame_start,'end':s.frame_end,
        'scene_sources':{'opened':opened.name, 'picture':s.name, 'sound':sound_scene.name,
                         'camera_override':override.name if override else None},
        'size':[s.render.resolution_x,s.render.resolution_y,s.render.resolution_percentage],
        'movie_textures':sorted(set(movie_textures)),'video_strips':active_picture_strips(opened),'strips':strips,
        'rows':rows,'diagnostic':diagnostic,'camera_timeline':camera_timeline,'sound_dependencies':sound_dependencies,'actions':len(bpy.data.actions),'armatures':len(bpy.data.armatures),
        'extractor_disable_autoexec_requested':True,'image_dependencies':image_dependencies,
        'all_external_packed_or_relative':all(x['portable'] and x['available'] for x in image_dependencies)}
(out/'scene_measurements.json').write_text(json.dumps(result,separators=(',',':')),encoding='utf-8')
if target.get('measurement_only',False):
    # Author-side native fixtures only. evaluate.py never requests this mode.
    print('measurement-only extraction finished');sys.exit(0)
if sound_dependencies and all(d['available'] and d['portable'] for d in sound_dependencies):
    if sound_scene != s:
        bpy.context.window.scene = sound_scene
    try:
        mixdown_wav(out / 'scene_audio.wav', channels='STEREO', mixrate=48000)
    finally:
        if sound_scene != s:
            bpy.context.window.scene = s

# Independent beauty frames and object-color masks. All existing geometry occludes.
gpu = configure_gpu()
(out/'render_metadata.json').write_text(json.dumps({'blender':bpy.app.version_string,'render_engine':s.render.engine,**gpu}),encoding='utf-8')
s.render.resolution_x=640;s.render.resolution_y=360;s.render.resolution_percentage=100
image_settings = s.render.image_settings
if hasattr(image_settings, 'media_type'):
    image_settings.media_type = 'IMAGE'
image_settings.file_format = 'PNG'
s.render.use_sequencer = False
for i,t in enumerate(spec_times):
    # FFmpeg accurate seek chooses the first encoded frame at or after t.
    # Render that actual movie frame, rather than an unrelated subframe.
    s.frame_set(1+math.ceil(t*24-1e-7));bpy.context.view_layer.update()
    s.render.filepath=str(out/f'beauty_{i:03d}.png');bpy.ops.render.render(write_still=True)
def emission(name,rgb):
    mat=bpy.data.materials.new(name);mat.use_nodes=True;nodes=mat.node_tree.nodes;nodes.clear();output=nodes.new('ShaderNodeOutputMaterial');node=nodes.new('ShaderNodeEmission');node.inputs[0].default_value=(*rgb,1);mat.node_tree.links.new(node.outputs[0],output.inputs[0]);return mat
palette={'Koro.body':(0,0,1),'Koro.eye':(1,0,0),'Koro.iris':(1,1,0),'Koro.pupil':(0,1,0),'Oti.body':(0,.3,.3),'Oti.eye':(1,0,1),'Oti.iris':(1,1,1),'Oti.pupil':(.3,0,1),'black':(0,0,0)}
mats={key:emission('EVAL_'+key,value) for key,value in palette.items()}
for ob in s.objects:
    if ob.type!='MESH':continue
    actor=ob.name.split('.')[0];role=ob.name.split('.')[1].split('_')[0] if '.' in ob.name else None
    key=actor+'.'+role if actor+'.'+str(role) in palette else actor+'.body' if actor in ['Koro','Oti'] else 'black'
    for i in range(len(ob.data.materials)):ob.data.materials[i]=mats[key]
    if not ob.data.materials:ob.data.materials.append(mats[key])
s.world=bpy.data.worlds.new('EVAL_black_world');s.world.use_nodes=True;s.world.node_tree.nodes['Background'].inputs[0].default_value=(0,0,0,1)
s.render.engine='CYCLES';s.view_settings.view_transform='Standard';s.view_settings.look='None';s.view_settings.exposure=0;s.view_settings.gamma=1;s.cycles.samples=1;s.cycles.use_denoising=False
for i,t in enumerate(spec_times):
    sample(t);s.render.filepath=str(out/f'mask_{i:03d}.png');bpy.ops.render.render(write_still=True)
    # Denominator is independently rendered fully open eyes in this SAME pose/camera.
    with hidden_for_render(ob for ob in s.objects if '.lid_' in ob.name):
        s.render.filepath=str(out/f'bare_eyes_{i:03d}.png');bpy.ops.render.render(write_still=True)
    if t<1.6:
        with hidden_for_render(ob for ob in s.objects if ob.name.startswith('Oti.')):
            s.render.filepath=str(out/f'no_oti_{i:03d}.png');bpy.ops.render.render(write_still=True)
print('independent extraction and render finished')
