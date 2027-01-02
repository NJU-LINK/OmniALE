from pathlib import Path
import argparse,json,math,subprocess
import numpy as np
import soundfile as sf

ROOT=Path(__file__).resolve().parents[1]
SOURCE=ROOT/'environment/materials/source.mp4'

def pipe(args):
    return subprocess.check_output(args,stderr=subprocess.PIPE)

def probe(p):
    data=json.loads(pipe(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(p)]))
    return {k:next(s for s in data['streams'] if s['codec_type']==k) for k in ['audio','video']}

def probe_all(p):
    return json.loads(pipe(['ffprobe','-v','error','-show_streams','-of','json',str(p)]))['streams']

def ff(p,args):
    return pipe(['ffmpeg','-nostdin','-v','error','-xerror','-threads','3','-i',str(p)]+args+['pipe:1'])

def vhash(p):
    return ff(p,['-map','0:v:0','-c','copy','-f','hash'])

def pictures(p):
    return np.frombuffer(ff(p,['-map','0:v:0','-vf','fps=3,scale=128:72,format=gray','-f','rawvideo']),np.uint8).reshape(-1,128*72)

def band(value,bad,good):
    return float(np.clip((value-bad)/(good-bad),0,1))

def db(v):
    return 20*math.log10(max(abs(v),1e-8))

def energy(x):
    return float(np.sum(x*x,dtype=np.float64))

def sound_scores(y,x,w):
    target=x@w
    delta=target-x.sum(axis=1)
    diff=y-target
    edb=10*math.log10(max(energy(delta),1e-15)/max(energy(diff),1e-15))
    # Compute Gram matrices in double precision for joint, absolute-gain estimates.
    def fit(xx,yy):
        a=xx.astype(np.float64)
        return np.linalg.solve(a.T@a,a.T@yy)
    coef=fit(x,y)
    def matches(a):
        scores=[]
        for g,t in zip(a,w):
            if t==0: scores.append(band(db(g),-14,-36))
            elif g<=0: scores.append(0.)
            else: scores.append(band(abs(db(g/t)),1.5,.35))
        return min(scores)
    local=[]
    for start in range(0,len(y)-FS*2,FS*2):
        z=x[start:start+2*FS]
        gram=z.T@z
        if np.min(np.diag(gram))>1 and np.linalg.cond(gram)<150:
            local.append(matches(fit(z,y[start:start+2*FS])))
    # The SDR floor applies only to the 60-point edit criterion. Do not
    # discard independently verified level changes when residual noise is high.
    edit_points = 60 * band(edb, 0, 22)
    gain_points = 25 * matches(coef)
    window_points = 15 * float(np.mean(local)) if local else 0.0
    return dict(gain_db=[round(db(a),2) for a in coef], edit_sdr_db=round(edb,2),
                active_windows=len(local), gain_points=round(gain_points,3),
                window_points=round(window_points,3), edit_points=round(edit_points,3),
                audio_score=round(edit_points + gain_points + window_points,2))

def file_score(path,x,w,source_info,source_hash,source_pictures=None):
    if not path.is_file():return dict(score=0,reason='缺少视频')
    info=probe(path)
    v,a=info['video'],info['audio']
    if v['codec_name']!='h264' or a['codec_name']!='aac' or int(a['sample_rate'])!=48000:
        return dict(score=0,reason='Expected H.264 and 48 kHz AAC')
    if len(probe_all(path))!=2:
        return dict(score=0,reason='Exactly one video and one audio stream are required')
    if max(abs(float(info[k]['duration'])-float(source_info[k]['duration'])) for k in info)>.080:
        return dict(score=0,reason='音频或视频时长误差超过 80 ms')
    if abs(float(v.get('start_time',0))-float(a.get('start_time',0)))>.040:
        return dict(score=0,reason='音画起点偏差超过 40 ms')
    if (v['width'],v['height'])!=(source_info['video']['width'],source_info['video']['height']):
        # Resolution may change by re-encoding. The decoded-content check below still applies.
        same=False
    else:same=vhash(path)==source_hash
    if not same:
        a0,b=source_pictures if source_pictures is not None else pictures(SOURCE),pictures(path)
        if len(a0)!=len(b):return dict(score=0,reason='画面时间轴不匹配')
        rmse=np.sqrt(np.mean((a0.astype('f')-b)**2,axis=1))
        if np.percentile(rmse,99)>6 or rmse.max()>18:return dict(score=0,reason='画面抽样比对失败')
    channels=int(a['channels'])
    if channels not in (1,2):return dict(score=0,reason='声道格式无法匹配原素材')
    samples=np.frombuffer(ff(path,['-map','0:a:0','-ar',str(FS),'-f','f32le']),'<f4').reshape(-1,channels)
    if abs(len(samples)-len(x))>FS*.080:return dict(score=0,reason='解码音频长度不匹配')
    if not np.isfinite(samples).all() or energy(samples)<1e-8:
        return dict(score=0,reason='The submitted audio is silent or invalid')
    y=np.zeros((len(x),channels),dtype='f')
    n=min(len(x),len(samples)); y[:n]=samples[:n]
    results=[sound_scores(y[:,i],x,w) for i in range(channels)]
    worst=min(results,key=lambda d:d['audio_score'])
    return dict(**worst,score=worst['audio_score'],video='编码画面一致' if same else '解码抽帧通过',channels=channels)
    
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--submission',required=True,type=Path)
    parser.add_argument('--report','--output',type=Path,default=Path('eval_result.json'))
    args=parser.parse_args()
    global SPEC, FS
    spec = ROOT / 'tests/ground_truth/spec.json'
    if not spec.is_file():
        parser.error('Missing host GT. Install the evaluator assets before scoring.')
    SPEC = json.loads(spec.read_text(encoding='utf-8'))
    FS = SPEC['fs']
    stems=sorted((ROOT/'tests/ground_truth').glob('AuSep*.wav'))
    if len(stems)!=3:
        raise RuntimeError('Organizer stems unavailable')
    x=np.column_stack([sf.read(p,dtype='float32')[0] for p in stems])*SPEC['scale']
    ref=probe(SOURCE)
    picture_hash=vhash(SOURCE)
    source_pictures=pictures(SOURCE)
    rows=[]
    for name,weights in zip(SPEC['names'],SPEC['weights']):
        p=args.submission/(name+'.mp4')
        try:
            if p.is_symlink():
                raise ValueError('Symlink is not a delivered file')
            row=file_score(p,x,np.array(weights,'f'),ref,picture_hash,source_pictures)
        except (FileNotFoundError,PermissionError,subprocess.TimeoutExpired):
            raise
        except (ValueError,KeyError,StopIteration,OSError,subprocess.CalledProcessError) as exc:
            row={'score':0.,'reason':type(exc).__name__}
        rows.append(dict(name=name,**row))
    valid=[not bool(x.get('reason')) for x in rows]
    out={'schema_version':'1.0','task_id':'woodwind_trio_part_remixing',
         'status':'scored' if any(valid) else 'hard_gate_failed',
         'score':round(sum(x['score'] for x in rows)/len(rows),2),'passed':None,
         'hard_gates':dict(zip(SPEC['names'],valid)),'layers':{'L1':rows,'L2':None}}
    args.report.parent.mkdir(parents=True,exist_ok=True)
    args.report.write_text(json.dumps(out,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'status':out['status'],'score':out['score']},ensure_ascii=False))

if __name__=='__main__':
    main()
