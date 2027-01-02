"""Replay fixed coverage from submitted scene without receiving any answer events."""
import json
import math
import subprocess
from pathlib import Path
import sys

sys.dont_write_bytecode = True
import bpy
sys.path.insert(0,str(Path(__file__).resolve().parent))
from render_evidence import render
from inspect_views import render_inspection_views
from content_error import ContentError

def scene_grid(first, last, fps, lead, duration):
    length = (last - first + 1) / fps
    times = [i / 2 for i in range(math.ceil(length * 2))] + [length - 1 / fps]
    return sorted({first + min(last-first, round(t*fps)) for t in times
                   if 0 <= min(last-first, round(t*fps))/fps - lead <= duration})



submission,output,spec_path=map(Path,sys.argv[sys.argv.index('--')+1:])
spec=json.loads(spec_path.read_text())
bpy.ops.wm.open_mainfile(filepath=str(submission/'scene.blend'),use_scripts=False,load_ui=False)
scene=bpy.context.scene;fps=scene.render.fps/scene.render.fps_base
duration=(scene.frame_end-scene.frame_start+1)/fps
if not 0<duration<=180:
    output.mkdir(parents=True,exist_ok=True)
    (output/'content-failure.json').write_text(json.dumps({'reason':'Invalid scene duration'}))
    sys.exit(0)
grid = scene_grid(scene.frame_start, scene.frame_end, fps, spec['scene_lead_in_seconds'], spec['duration_seconds'])
renderer = Path(__file__).resolve().parent
materials = renderer.parents[1] / 'environment/materials'
video = submission/'tutorial.mp4'
output.mkdir(parents=True, exist_ok=True)
# Key/hand evidence is required only inside the delivered performance. Complex VSE
# compositions retain dense native verification of overlays and strip visibility.
from scene_timeline import SceneMappingError, has_visual_strips
composed = has_visual_strips(scene)
try:
    if not composed and scene.camera is None and not any(m.camera for m in scene.timeline_markers):
        raise ContentError('No camera for scene replay')
    probe = (subprocess.run(['ffprobe','-v','error','-select_streams','v:0','-show_entries',
                             'stream=index','-of','csv=p=0',str(video)],capture_output=True)
             if video.is_file() else None)
    if not probe or probe.returncode or not probe.stdout.strip() or not grid:
        (output/'content-failure.json').write_text(json.dumps({'reason':'No performance video or scene overlap'}))
    else:
        anchors = grid if composed else sorted(set(grid[::4]+grid[-1:]))
        render(submission/'scene.blend',output,anchors,materials)
        first = json.loads((output/'replay.json').read_text())
        audit = dict(anchors=anchors, additional=[], direct=[], intervals=[], grid_frames=len(grid),
                     mode='dense_composition' if composed else 'product_first')
        if len(anchors) < len(grid):
            grid_path = output/'audit-grid.json'
            grid_path.write_text(json.dumps(grid))
            subprocess.run(['python3','-B',str(renderer/'product_audit.py'),str(submission),str(output),
                            str(spec_path),str(grid_path)],check=True)
            audit.update(json.loads((output/'audit-plan.json').read_text()))
            if audit['additional']:
                render(submission/'scene.blend',output,audit['additional'],materials,mix_audio=False)
                first['frames'].extend(json.loads((output/'replay.json').read_text())['frames'])
                first['frames'].sort(key=lambda row: row['frame'])
        first['audit'] = audit
        (output/'replay.json').write_text(json.dumps(first,indent=2))
        render_inspection_views(bpy.context.scene, output/'inspect', spec, materials)
except (ContentError, SceneMappingError) as exc:
    (output/'content-failure.json').write_text(json.dumps({'reason':str(exc)}))
    (output/'replay.json').unlink(missing_ok=True)
