"""Deterministic strict lead-vocal reference comparison at fixed presentation times."""
import argparse
import json
from pathlib import Path
import numpy as np
from scipy.signal import stft
from media import FS, ROOT, SOURCE, ff, media_gate, packet_signature, OrganizerMediaError
GT=ROOT/'tests/ground_truth/lead_vocal.wav'

def decode(path):
    raw=ff(path,['-vn','-ac','2','-ar',str(FS),'-f','f32le'])
    return np.frombuffer(raw,'<f4').reshape(-1,2)[:30*FS]

def spec(x,n):
    return abs(stft(x.T,fs=FS,nperseg=n,noverlap=n-256,axis=-1)[2])

def power(x):
    return np.sum(x*x,dtype='d')

def similarity(error, full, zero):
    return float(100*np.clip((zero-error)/(zero-full),0,1))

def level(numerator,denominator):
    return 10*np.log10((numerator+1e-15)/(denominator+1e-15))

def aggregate(rows,field):
    scores=sorted(r[field] for r in rows if r[field] is not None)
    return .50*np.mean(scores)+.30*np.mean(scores[:max(1,len(scores)//5)])+.20*min(scores)

def measure(y,g,m):
    # Half-second windows with two frequency resolutions. No gain fit or candidate-specific lag search.
    rows=[{'start_s':i*.5,'end_s':(i+1)*.5,'R':[],'C':[]} for i in range(60)]
    for n in (512,2048):
        Y,G,M=[spec(x,n) for x in (y,g,m)]
        times=np.arange(G.shape[-1])*256/FS
        for row in rows:
            a,b=row['start_s'],row['end_s']
            idx=(times>=a)&(times<b)
            cand,ref,mix=Y[:,:,idx],G[:,:,idx],M[:,:,idx]
            sl=slice(int(a*FS),int(b*FS))
            ref_rms=float(np.sqrt(np.mean(g[sl]**2)))
            if ref_rms>10**(-45/20):
                # Missing reference magnitude and under-level envelope separately capture deleted syllables.
                miss=level(power(np.maximum(ref-cand,0)),power(ref))
                re=np.sqrt(np.mean(ref**2,axis=(0,1)))
                ce=np.sqrt(np.mean(cand**2,axis=(0,1)))
                env=level(power(np.maximum(re-ce,0)),power(re))
                retention=.75*similarity(miss,-25,0)+.25*similarity(env,-25,0)
                row['R'].append(retention)
            # Emphasize bins dominated by the original background, parameterized by the approved GT.
            bg=ref<.4*mix
            extra=np.maximum(cand-1.10*ref,0)
            leaked=power(extra)+power(extra[bg])
            floor=10**(-40/10)*power(mix)
            # -30 dB vs original bed is transparent under ordinary AAC encoding.
            leakage=level(leaked,max(power(mix),floor,1e-12))
            row['C'].append(similarity(leakage,-30,-2))
    for row in rows:
        for k in ['R','C']:
            row[k]=round(float(np.mean(row[k])),4) if row[k] else None
    R,C=[float(aggregate(rows,k)) for k in ('R','C')]
    return dict(R=round(R,4),C=round(C,4),score=round(min(R,C),2),windows=rows)

def evaluate(sub):
    out={'schema_version':'1.0','task_id':'concert_lead_vocal_extraction','revision':'2.0.0','passed':None}
    # Organizer failures are checked independently of the candidate.
    try:
        from host_preflight import check_environment
        check_environment(ROOT)
        source_signature=packet_signature(SOURCE)
        reference,source=decode(GT),decode(SOURCE)
        for name,signal in (('GT',reference),('source',source)):
            if signal.shape!=(30*FS,2) or not np.isfinite(signal).all():
                raise ValueError('Organizer '+name+' audio is incomplete or invalid')
    except (OSError,ValueError,IndexError,KeyError,RuntimeError,subprocess.SubprocessError) as ex:
        return dict(out,status='infrastructure_error',error=str(ex),score=None,R=None,C=None)
    try:
        if not sub.is_dir() or sub.is_symlink():
            raise ValueError('Expected a regular submission directory')
        if {f.name for f in sub.iterdir()}!={'lead_vocal.mp4'}:
            raise ValueError('Expected exactly lead_vocal.mp4')
        y=media_gate(sub/'lead_vocal.mp4',source_signature)
    except (FileNotFoundError,PermissionError,subprocess.TimeoutExpired,OrganizerMediaError) as ex:
        return dict(out,status='infrastructure_error',error=str(ex),score=None,R=None,C=None)
    except (OSError,ValueError,IndexError,KeyError,subprocess.SubprocessError) as ex:
        return dict(out,status='hard_gate_failed',reason=str(ex),score=0.,R=None,C=None)
    try:
        return dict(out,status='scored',**measure(y,reference,source))
    except (ValueError,IndexError,KeyError,ArithmeticError) as ex:
        return dict(out,status='infrastructure_error',error=str(ex),score=None,R=None,C=None)

import subprocess
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('--submission',required=True,type=Path);ap.add_argument('--report','--output',type=Path,default=Path('eval_result.json'))
    a=ap.parse_args();out=evaluate(a.submission);a.report.parent.mkdir(parents=True,exist_ok=True);a.report.write_text(json.dumps(out,indent=2)+'\n');print(out['status'],out['score'],flush=True)
