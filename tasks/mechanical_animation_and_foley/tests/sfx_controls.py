#!/usr/bin/env python3
"""Reproducible catalog Foley controls, before any solver run."""
from pathlib import Path
import argparse,json,sys,tempfile,shutil
Q=Path(__file__).resolve().parent.parent
sys.path[:0]=[str(Q/'tests'),str(Q/'tests/runtime')]
import sfx_score as s
import sfx_metrics as m
import adapter
def controls(rows,out):
 variants={"reference":rows}
 variants["shifted_300ms"]=[{**r,"onset":r["onset"]+.3,"duration":min(r["duration"],10-r["onset"]-.3)} for r in rows if r["onset"]+.3<10]
 variants["swapped_cues"]=[{**r,"cue_id":"c04" if r["cue_id"]!="c04" else "c02"} for r in rows]
 variants['missing_event']=[r for r in rows if r['id']!='E12']
 wheel=[r for r in rows if r['kind']=='mechanism']
 rest=[r for r in rows if r not in wheel]
 variants['stretched']=rest+[dict(wheel[0],id='long',duration=10.)]
 variants['gap']=[r for r in rows if r!=wheel[2]]
 variants['quiet_middle']=[dict(r,gain=.006) if r==wheel[2] else r for r in rows]
 variants['fast_middle']=variants['gap']+[dict(wheel[2],id=f'fast{i}',duration=.25,onset=4+i*.25) for i in range(8)]
 variants['overlap_gap']=variants['gap']+[dict(wheel[0],id='overlap')]
 variants["alternate_gain"]=[{**r,"gain":r["gain"]*.73,"pan":.3} for r in rows]
 variants["blank"]=[]
 variants["equivalent_water_texture"]=[{**r,"cue_id":"c03"} if r["kind"]=="water_flow" else r for r in rows]
 split=[]
 truth=s.read(Q/"tests/ground_truth/sfx/events.json")
 targets={t["id"]:t for t in truth["events"]}
 for r in rows:
  if r in wheel:continue
  t=targets[r["id"]]
  if t["type"]=="sustained":
   for index,(a,b) in enumerate(m.windows(t)):
    split.append({**r,"id":r["id"]+"_split_"+str(index),"onset":a/30,"duration":(b+1-a)/30})
  else:split.append(r)
 variants['split_continuous']=split+[dict(wheel[0],id=f'part{i}',onset=i*1.25,duration=1.25) for i in range(8)]
 variants["extra_loop"]=rows+[dict(rows[0],id="noise_"+str(i),onset=i*.5,duration=.4,cue_id="c08") for i in range(20)]
 scores={}
 for name,rs in variants.items():
  d=out/name;d.mkdir(exist_ok=True)
  s.dump(d/"events.json",{"schema_version":1,"events":rs})
  audio=s.canonical(rs,Q/"environment/materials/audio/cues")
  s.write_wavs(d,audio)
  r=m.score_rows(rs,Q);s.dump(d/"score.json",r);scores[name]=r["score_100"]
 wrong=s.canonical(variants["swapped_cues"],Q/"environment/materials/audio/cues")
 good=s.canonical(rows,Q/"environment/materials/audio/cues")
 wrong_pcm=s.consistency(wrong,good)
 assert scores["reference"]>=99.99
 assert all(scores[k]<scores["reference"] for k in ["shifted_300ms","swapped_cues","missing_event","extra_loop","blank"])
 assert scores["alternate_gain"]>=99.99
 assert scores["split_continuous"]>=99.99
 assert scores["equivalent_water_texture"]>=99.99
 assert not all(x["passed"] for x in wrong_pcm.values())
 for name,field,span in [('stretched','distorted_s',[0,10]),('gap','missing_s',[4,6]),('quiet_middle','quiet_s',[4,6]),('fast_middle','distorted_s',[4,6])]:
  e=next(x for x in s.read(out/name/'score.json')['events'] if x['id']=='M01')
  assert e['sustained_audit'][field]==[span] and scores[name]<99.99,(name,e)
 assert scores['overlap_gap']==scores['gap']
 return scores,wrong_pcm,good

def main():
 parser=argparse.ArgumentParser(description='Run Foley controls on a sealed reference answer')
 parser.add_argument('reference',type=Path)
 parser.add_argument('--output',type=Path,required=True)
 args=parser.parse_args()
 reference=args.reference.resolve();out=args.output.resolve()
 if out==reference or reference in out.parents:parser.error('Output must be outside the answer')
 out.mkdir(parents=True,exist_ok=False)
 rows=s.read(reference/'audio/events.json')['events']
 scores,wrong_pcm,good=controls(rows,out)
 config=adapter.config()
 work=out/'work'
 checks={}
 def gate(name,ok,evidence):
  checks[name]={"passed":bool(ok),"evidence":evidence}
  if not ok:raise AssertionError(name)
 replay=s.Replay(reference,work,config,gate)
 actual=s.load_wavs(reference/"audio")
 s.check_consistency(gate,"reference_replay",s.consistency(actual,replay.run("replay")))
 s.check_consistency(gate,"reference_declared_transform",s.consistency(actual,good))
 object_ids={x["id"] for x in s.read(Q/"environment/materials/objects.json")["objects"]}
 s.editability(replay,rows,actual,object_ids,reference/"audio/cues")
 bad=out/"ignores-events-stage"
 shutil.copytree(reference/'audio',bad/'audio')
 (bad/"audio/render.py").write_text("import argparse,shutil\nfrom pathlib import Path\np=argparse.ArgumentParser();p.add_argument('--events');p.add_argument('--out-dir');a=p.parse_args();out=Path(a.out_dir);out.mkdir(parents=True,exist_ok=True)\nfor t in ['impacts','motion','ambience','mix']:shutil.copyfile(Path(__file__).parent/(t+'.wav'),out/(t+'.wav'))\n")
 bad_replay=s.Replay(bad,work/"bad",config,gate)
 nonempty=bad_replay.run("empty",[])
 ignored_rejected=not all(x["passed"] for x in s.consistency(nonempty,s.canonical([],Q/"environment/materials/audio/cues")).values())
 assert ignored_rejected
 summary={"status":"program_controls_passed","audio_scores":scores,"wrong_pcm_rejected":True,"ignores_event_edits_rejected":ignored_rejected,"wrong_pcm_details":wrong_pcm,
          "sandbox_checks":checks,"scope":"Actual isolated reference renderer. Objective catalog controls; no human or model judge.","truth_status":s.read(Q/'tests/ground_truth/sfx/events.json')['status']}
 s.dump(out/"summary.json",summary)
 print(json.dumps({"status":summary["status"],"audio_scores":scores,"sandbox_checks":len(checks)}))
if __name__=="__main__":main()
