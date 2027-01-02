from pathlib import Path
import argparse, csv, json, math, hashlib
import cv2
import numpy as np
cv2.setNumThreads(2)

# Frame boundaries are zero-based, end exclusive, at 24 fps.
PHASES = [('Grid assembly',0,36,10),('3D UI',36,72,12),('Curved lettering and illustration',72,106,14),
          ('Slices and window',106,150,10),('Hand and buildings',150,192,12),('Plants and cycling',192,240,14)]
def read(p):
    return json.loads(Path(p).read_text())
def digest(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def load_frames(path):
    cap=cv2.VideoCapture(str(path))
    props=[int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)),int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)),cap.get(cv2.CAP_PROP_FPS)]
    if props[:2]!=[1920,1080] or abs(props[2]-24)>.001:
        raise ValueError(f'{path}: expected 1920x1080 at 24 fps, got {props}')
    while True:
        ok,im=cap.read()
        if not ok:break
        yield cv2.resize(im,(960,540),interpolation=cv2.INTER_AREA)
    cap.release()
def feature(im):
    a=im.astype(np.int16)
    # Use a robust per-frame corner background; allow a small encoding variation.
    bg=np.median(np.vstack([a[:12,:12].reshape(-1,3),a[-12:,-12:].reshape(-1,3),a[:12,-12:].reshape(-1,3),a[-12:,:12].reshape(-1,3)]),axis=0).astype(np.int16)
    fg=np.max(abs(a-bg),axis=2)>16
    edges=cv2.Canny(im,40,100)>0
    return a,bg,fg,edges
def near(a,b,mask,r=1):
    x=a&mask;y=b&mask
    if not(x.any() or y.any()):return 1.
    kernel=cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(2*r+1,2*r+1))
    dx=cv2.dilate(x.astype(np.uint8),kernel)>0;dy=cv2.dilate(y.astype(np.uint8),kernel)>0
    return float(((x&dy).sum()+(y&dx).sum())/(x.sum()+y.sum()))
def frame_score(i,a,b,prev):
    x,bgx,fx,ex=a;y,bgy,fy,ey=b
    valid=np.ones(fx.shape,bool)
    if 100<=i<155:valid[36:470,335:735]=False  # author-side subject exclusion on the half-size grid
    active=(fx|fy)&valid
    delta=np.max(np.abs(x-y),axis=2)
    color=float((delta[active]<=12).mean()) if active.any() else float(np.max(np.abs(bgx-bgy))<=12)
    edge=near(ex,ey,valid)
    motion=None
    if prev:
        ux,uy=prev
        mdx=x-ux;mdy=y-uy
        mx=np.max(np.abs(mdx),axis=2)>12;my=np.max(np.abs(mdy),axis=2)>12
        moving=(mx|my)&valid
        if moving.sum()>=20:
            # Signed color changes must occur at the same pixel in the same frame.
            motion=float((np.max(np.abs(mdx-mdy),axis=2)[moving]<=12).mean())
    valid_count=int(active.sum())
    return dict(frame=i,active=valid_count,color=color,edge=edge,motion=motion)
def summarize(rows):
    components={}
    for k in ('color','edge','motion'):
        values=[r[k] for r in rows if r[k] is not None and r['active']>=30]
        if not values:
            if k=='motion':continue
            values=[r[k] for r in rows if r[k] is not None]
        components[k]=.75*float(np.mean(values))+.25*float(np.quantile(values,.1))
    weights={'color':.45,'edge':.35,'motion':.20}
    q=sum(weights[k]*v for k,v in components.items())/sum(weights[k] for k in components)
    return q,components
def measure(ref,video):
    from itertools import zip_longest
    rows=[];prev=None
    for i,(x,y) in enumerate(zip_longest(load_frames(ref),load_frames(video))):
        if x is None or y is None:raise ValueError('unequal frame counts')
        a,b=feature(x),feature(y)
        rows.append(frame_score(i,a,b,prev))
        prev=a[0],b[0]
    if len(rows)!=240:raise ValueError('expected 240 frames')
    return rows
def grade(ref,r,e,observations,output,*,available=None):
    available = available or {'reconstruction': True, 'revision': True}
    rows=measure(ref,r) if available['reconstruction'] else []
    erows=measure(ref,e) if available['revision'] else []
    obs=read(observations)['observations'];detail=[]
    def row(name,weight,ratio,why):
        detail.append(dict(name=name,weight=weight,ratio=float(ratio),points=float(weight*ratio),basis=why))
    chapters={}
    for name,i,j,w in PHASES:
        q,parts=summarize(rows[i:j]) if rows else (0,{})
        chapters[name]=dict(first=i,last=j-1,quality=q,components=parts)
        row(name,w,q,'Frame-aligned R and source: content color, fine edges and interframe change')
    def binary(prefix):
        ids=[k for k in obs if k.startswith(prefix)]
        if not ids or any(type(obs[k]['value'])!=bool for k in ids):raise ValueError(prefix)
        return ids
    def group_fraction(names):
        items=read((Path(__file__).parent / 'judge_prompts/checklist.json' if (Path(__file__).parent / 'judge_prompts/checklist.json').exists() else Path(__file__).with_name('checklist.json')))['items']
        selected=[i for i in items if i.get('score_group') in names]
        return sum(i['weight']*int(obs[i['id']]['value']) for i in selected)/sum(i['weight'] for i in selected)
    row('Red deer, window overflow and occlusion',3,group_fraction(['V_deer']),'Sealed output and diagnostics')
    row('Specified revisions',3,group_fraction(['V_text','V_material','V_local']),'Object edits, per-frame time mapping and visible preservation')
    q,_=summarize(erows[150:]) if erows else (0,{})
    row('Later revision fidelity',2,q,'Compare E frames 150–239 with the same source frames')
    row('Audio peaks and control envelope',3,group_fraction(['A_analysis']),'Three peak errors and full low-frequency control signal')
    row('Audio track and timebase',3,group_fraction(['A_track']),'Actual PCM gain, alignment, speed, length and clipping')
    for i,n in enumerate('ABC',1):
        row(n+' visual completion',2,obs[f'07-A_events-{i}-1']['value'],'First visible completion in the revision is within one frame of the measured organizer peak')
    row('Local low-frequency response',3,group_fraction(['A_pulse']),'Frame differences between the revision and submitted pulse-off version, organizer audio envelope and assessment of local changes')
    row('Project completeness and editability',5,group_fraction(['ENG']),'Static entry point, mode branches, resources and dependencies, configuration use and diagnostics')
    picture=sum(x['points'] for x in detail[:9]);audio=sum(x['points'] for x in detail[9:-1]);engineering=detail[-1]['points']
    raw=picture+audio+engineering
    total=raw
    output.mkdir(exist_ok=True,parents=True)
    for filename,data in [('R-frames.csv',rows),('E-frames.csv',erows)]:
        if not data:continue
        with (output/filename).open('w',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=data[0].keys());writer.writeheader();writer.writerows(data)
    result=dict(version='deer-A-strict-80-15-5-v3',picture=picture,audio=audio,engineering=engineering,total=total,raw=raw,chapters=chapters,items=detail,inputs={str(p.name):digest(p) for p in (ref,r,e,observations) if p.is_file()})
    (output/'strict-score.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
    return result
if __name__=='__main__':
    cli=argparse.ArgumentParser()
    for arg in ['reference','reconstruction','revision','observations','output']:cli.add_argument(arg,type=Path)
    a=cli.parse_args();print(grade(a.reference,a.reconstruction,a.revision,a.observations,a.output)['total'])
