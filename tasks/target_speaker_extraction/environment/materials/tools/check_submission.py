"""Structural preflight only. Does not award content points or confirm native DAW loading."""
from pathlib import Path
import argparse,json,re,subprocess
import numpy as np,soundfile as sf

def check(task,submission):
    task=Path(task);root=Path(submission);manifest=json.loads((task/'INPUT-MANIFEST.json').read_text());errors=[];records=[]
    for clip in manifest['clips']:
        name=clip['id'];n=clip['samples'];wave={}
        for stem in ['target','residual']:
            p=root/name/(stem+'.wav')
            try:
                info=sf.info(p);x,rate=sf.read(p,dtype='float64',always_2d=True)
                if rate!=48000 or info.channels!=1 or info.frames!=n or info.subtype!='FLOAT':raise ValueError(f'expected 48000 Hz mono FLOAT, {n} frames; got {info}')
                if not np.isfinite(x).all():raise ValueError('non-finite samples')
                wave[stem]=x[:,0]
            except Exception as e:errors.append(f'{name}/{stem}.wav: {e}')
        if len(wave)==2:
            raw,_=sf.read(task/'input'/name/'monitor.wav',dtype='float64');err=wave['target']+wave['residual']-raw;rms=float(np.sqrt(np.mean(err**2)));peak=float(np.max(np.abs(err)))
            records.append({'id':name,'reconstruction_rms':rms,'reconstruction_peak':peak,'target_rms':float(np.sqrt(np.mean(wave['target']**2)))})
            if rms>1e-5 or peak>1e-4:errors.append(f'{name}: target+residual does not reconstruct monitor')
        p=root/name/'review.mp4'
        try:
            probe=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-of','json',str(p)],stderr=subprocess.PIPE));v=[x for x in probe['streams'] if x['codec_type']=='video'];a=[x for x in probe['streams'] if x['codec_type']=='audio']
            if len(v)!=1 or len(a)!=1:raise ValueError('expected one video and one audio stream')
            if abs(float(v[0].get('duration',0))-n/48000)>.051:raise ValueError('video length mismatch')
            if v[0].get('r_frame_rate')!='20/1':raise ValueError('expected 20 fps')
        except Exception as e:errors.append(f'{name}/review.mp4: {e}')
    rpp=root/'session.rpp'
    if not rpp.exists():errors.append('session.rpp missing')
    else:
        text=rpp.read_text(encoding='utf-8-sig',errors='replace');refs=re.findall(r'^\s*FILE\s+"([^"]+)"',text,re.M)
        if not refs:errors.append('session.rpp has no media references')
        for ref in refs:
            if ref.startswith(('/','\\')) or re.match(r'^[a-zA-Z]:',ref):errors.append('absolute project reference: '+ref);continue
            p=(root/ref).resolve()
            if not p.is_relative_to(root.resolve()) or not p.is_file():errors.append('missing/outside project media: '+ref)
    for p in ['edit-notes.md','asset-use.json','CREDITS.txt','source']:
        if not (root/p).exists():errors.append('missing handoff item: '+p)
    return {'structural_preflight':not errors,'native_reaper_open':'not_checked_by_this_script','content_score':None,'errors':errors,'clips':records}
if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--task',required=True);parser.add_argument('--submission',required=True);parser.add_argument('--out');a=parser.parse_args();result=check(a.task,a.submission);text=json.dumps(result,ensure_ascii=False,indent=2);print(text)
    if a.out:Path(a.out).write_text(text,encoding='utf-8')
    raise SystemExit(0 if result['structural_preflight'] else 1)
