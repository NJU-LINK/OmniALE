"""Independent native-project audit; no solver scripts are executed."""
import argparse
import bpy
import json
from pathlib import Path
import sys
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from phoenix_camera import target_camera

p=argparse.ArgumentParser();p.add_argument('--scene',required=True,type=Path);p.add_argument('--cameras',required=True,type=Path);p.add_argument('--output',required=True,type=Path);p.add_argument('--protocol',required=True,type=Path)
a=p.parse_args(sys.argv[sys.argv.index('--')+1:])
bpy.ops.wm.open_mainfile(filepath=str(a.scene),use_scripts=False,load_ui=False)
s=bpy.context.scene;root=a.scene.parent.resolve();cal=json.loads(a.cameras.read_text(encoding='utf-8'))
def dependency(item,kind):
    raw=getattr(item,'filepath','')
    path=Path(bpy.path.abspath(raw)).resolve()
    packed=bool(getattr(item,'packed_file',None))
    try:path.relative_to(root);inside=True
    except ValueError:inside=False
    return {'name':item.name,'kind':kind,'raw_path':raw,'resolved_path':str(path),'packed':packed,'exists':path.exists(),'inside_submission':inside,'standalone_resolved':packed or (path.exists() and inside)}
resources=[dependency(i,'image') for i in bpy.data.images if i.source in ['FILE','SEQUENCE','MOVIE','TILED']]
resources += [dependency(i,'sound') for i in bpy.data.sounds]
resources += [dependency(i,'library') for i in bpy.data.libraries]
frames=json.loads(a.protocol.read_text(encoding='utf-8'))['frames']
camera=target_camera(s, cal, frames)
matrix_error=float(np.max(np.abs(np.asarray(camera.matrix_world)-np.asarray(cal['cameras']['T1']['camera_to_world_blender'])))) if camera and camera.type=='CAMERA' else None
armatures=[o for o in s.objects if o.type=='ARMATURE']
skinned=[o for o in s.objects if o.type=='MESH' and any(m.type=='ARMATURE' and m.object for m in o.modifiers)]
counts=[]
for frame in frames:
    s.frame_set(frame)
    ds=bpy.context.evaluated_depsgraph_get()
    coords=[]
    for o in skinned:
        eo=o.evaluated_get(ds);mesh=eo.to_mesh();coords.extend(tuple(eo.matrix_world@v.co) for v in mesh.vertices);eo.to_mesh_clear()
    ar=np.asarray(coords,dtype=np.float64)
    import hashlib
    counts.append({'frame':frame,'vertices':len(ar),'geometry_sha256':hashlib.sha256(ar.tobytes()).hexdigest()})
changes=len(set(x['geometry_sha256'] for x in counts))
result={'opened_without_scripts':True,'scene':s.name,'blender':bpy.app.version_string,'render_resolution':[s.render.resolution_x,s.render.resolution_y,s.render.resolution_percentage],'fps':s.render.fps/s.render.fps_base,'frame_range':[s.frame_start,s.frame_end],'engine':s.render.engine,'cycles_device':s.cycles.device,'camera_T1_present':bool(camera and camera.type=='CAMERA'),'camera_T1_matrix_max_abs_difference':matrix_error,'camera_lens':camera.data.lens if camera and camera.type=='CAMERA' else None,'armatures':[{'name':o.name,'bones':len(o.data.bones)} for o in armatures],'skinned_meshes':[{'name':o.name,'vertices':len(o.data.vertices),'vertex_groups':len(o.vertex_groups)} for o in skinned],'sampled_skinned_geometry_states':counts,'unique_skinned_geometry_states':changes,'actions':[{'name':action.name,'frame_range':list(action.frame_range)} for action in bpy.data.actions],'resources':resources,'resources_standalone_resolved':all(r['standalone_resolved'] for r in resources),'note':'Reports editability/resource/calibration evidence; no independent score allocation and no sound-quality assessment.'}
result['replay_camera'] = camera.name if camera else None
a.output.write_text(json.dumps(result,indent=2,ensure_ascii=False),encoding='utf-8')
print(json.dumps({k:result[k] for k in ['camera_T1_present','camera_T1_matrix_max_abs_difference','unique_skinned_geometry_states','resources_standalone_resolved']}),flush=True)
