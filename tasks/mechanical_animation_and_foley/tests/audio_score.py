"""Legacy v2 audio utilities retained for WAV parsing, numerical comparison and mux decoding.
The current evaluator imports only technical helpers; the music scoring functions below
are not used to evaluate the v3.1 sound-effect arrangement task.
"""
from pathlib import Path
import argparse,copy,hashlib,importlib.util,json,math,subprocess,tempfile,wave
import numpy as np
from scipy.optimize import linear_sum_assignment

ROOT=Path(__file__).resolve().parent.parent
TRACKS=('melody','bass','drums')
WEIGHTS={'pitch':.25,'onset':.25,'duration':.15,'attribution':.20,'balance':.15}
SR=48000;N=480000
class Invalid(Exception):pass
class Infrastructure(Exception):pass

def digest(p):
 with Path(p).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def finite(v):return isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v)
def validate(d):
 if not isinstance(d,dict):raise Invalid('events must be an object')
 d=copy.deepcopy(d)
 d.setdefault('sample_rate',SR);d.setdefault('duration',10)
 if d['sample_rate']!=SR or d['duration']!=10:raise Invalid('events must use sample_rate=48000 and duration=10')
 tracks=d.get('tracks');mix=d.setdefault('mix',{})
 if not isinstance(tracks,dict) or set(tracks)!=set(TRACKS):raise Invalid('events must contain exactly melody,bass,drums tracks')
 if not isinstance(mix,dict):raise Invalid('mix must be an object')
 for track in TRACKS:
  items=tracks[track]
  if not isinstance(items,list) or len(items)>2048:raise Invalid('events list invalid or exceeds 2048 per track')
  for e in items:
   if not isinstance(e,dict):raise Invalid('event is not an object')
   e.setdefault('velocity',.8)
   for k in ['onset','velocity']:
    if not finite(e.get(k)):raise Invalid('missing/nonfinite event '+k)
   if not 0<=e['onset']<=10 or not 0<=e['velocity']<=1:raise Invalid('onset/velocity out of range')
   if track=='drums':
    if e.get('instrument') not in ['kick','snare','hihat']:raise Invalid('unknown drum instrument')
   else:
    pitch=e.get('pitch')
    if not finite(pitch) or int(pitch)!=pitch or not 21<=pitch<=108:raise Invalid('invalid MIDI pitch')
    e['pitch']=int(pitch)
    if not finite(e.get('duration')) or not .02<=e['duration']<=10 or e['onset']+e['duration']>10+1e-9:raise Invalid('invalid note duration or key-down extends past output')
  cfg=mix.setdefault(track,{})
  if not isinstance(cfg,dict):raise Invalid('track mix must be an object')
  cfg.setdefault('gain',1);cfg.setdefault('pan',0)
  if not finite(cfg['gain']) or not finite(cfg['pan']) or not 0<=cfg['gain']<=2 or not -1<=cfg['pan']<=1:raise Invalid('invalid gain/pan')
 return d

def load_events(path):
 try:
  if path.stat().st_size>2_000_000:raise Invalid('events.json exceeds 2MB')
  return validate(json.loads(path.read_text()))
 except (OSError,ValueError,UnicodeError) as e:raise Invalid('missing or malformed events.json: '+str(e))

def wav(path):
 try:
  with wave.open(str(path),'rb') as w:
   spec=(w.getframerate(),w.getnchannels(),w.getsampwidth(),w.getnframes())
   if spec!=(SR,2,2,N):raise Invalid(str(path.name)+' must be 10s 48kHz stereo PCM16 WAV; got '+str(spec))
   x=np.frombuffer(w.readframes(N),dtype='<i2').astype(np.float64).reshape(N,2)/32768
  return x
 except (OSError,EOFError,wave.Error,ValueError) as e:raise Invalid('invalid WAV '+str(path.name)+': '+str(e))

def compare_pcm(actual,expected,label):
 delta=np.abs(actual-expected);maximum=float(delta.max());rms=float(np.sqrt(np.mean(delta**2)))
 ok=maximum<=4/32768 and rms<=1.5/32768
 return {'passed':ok,'max_absolute_error':maximum,'rms_error':rms,'max_allowed':4/32768,'rms_allowed':1.5/32768,'label':label}

def events(d,track):return [{**e,'track':track,'ordinal':i,'audible':e['velocity']*d['mix'][track]['gain']>0.001} for i,e in enumerate(d['tracks'][track])]
def identity(e):return ('drum',e['instrument']) if e['track']=='drums' else ('note',e['pitch'])
def match(reference,candidate):
 # Maximize a score that rewards nearby onset and identity. Explicit dummy
 # nodes make deletion/insertion cheaper than pairing beyond 350 ms.
 if not reference or not candidate:return []
 n,m=len(reference),len(candidate);utility=np.zeros((n+m,n+m))
 for i,r in enumerate(reference):
  for j,c in enumerate(candidate):
   dt=abs(r['onset']-c['onset'])
   if dt<=.35 and r.get('audible',True) and c.get('audible',True):
    id_penalty=0 if identity(r)==identity(c) else .15
    utility[i,j]=max(0,1-dt/.35-id_penalty)
 ri,ci=linear_sum_assignment(-utility)
 return [(int(i),int(j)) for i,j in zip(ri,ci) if i<n and j<m and utility[i,j]>0]
def smooth_error(error,full,zero):return 1 if error<=full else max(0,1-(error-full)/(zero-full))
def aggregate(reference,candidate,pairs,metric):
 denom=len(reference)+len(candidate)
 return 100*2*sum(metric(reference[i],candidate[j]) for i,j in pairs)/denom if denom else 100.0

def score_events(truth,cand,truth_audio,cand_audio):
 scores={};details={};ref_by={t:events(truth,t) for t in TRACKS};cand_by={t:events(cand,t) for t in TRACKS};pairs={t:match(ref_by[t],cand_by[t]) for t in TRACKS}
 def summarize(ts,metric):
  # Equal voice macro-average prevents dense hihats overpowering melody/bass.
  return float(np.mean([aggregate(ref_by[t],cand_by[t],pairs[t],metric) for t in ts]))
 scores['pitch']=summarize(('melody','bass'),lambda r,c:float(r['pitch']==c['pitch']))
 scores['onset']=summarize(TRACKS,lambda r,c:smooth_error(abs(r['onset']-c['onset']),.03,.30))
 scores['duration']=summarize(('melody','bass'),lambda r,c:smooth_error(abs(r['duration']-c['duration']),max(.05,.10*r['duration']),max(.20,.50*r['duration'])))
 ref_notes=ref_by['melody']+ref_by['bass'];cand_notes=cand_by['melody']+cand_by['bass']
 note_attr=aggregate(ref_notes,cand_notes,match(ref_notes,cand_notes),lambda r,c:float(r['track']==c['track'] and r['pitch']==c['pitch']))
 drum_attr=aggregate(ref_by['drums'],cand_by['drums'],pairs['drums'],lambda r,c:float(r['instrument']==c['instrument']))
 scores['attribution']=(note_attr+drum_attr)/2
 # 250 ms RMS envelopes retain per-track balance and dynamics, without global
 # gain or temporal normalization. Silence has zero score on active windows.
 envelopes={};balance_scores=[]
 for t in TRACKS:
  a=np.sqrt(np.mean(truth_audio[t].reshape(40,12000,2)**2,axis=(1,2)));b=np.sqrt(np.mean(cand_audio[t].reshape(40,12000,2)**2,axis=(1,2)))
  active=(a>1e-5)|(b>1e-5);db=np.abs(20*np.log10(np.maximum(a,1e-9)/np.maximum(b,1e-9)))
  values=np.clip(1-np.maximum(db-1,0)/11,0,1);values[(a<1e-5)^(b<1e-5)]=0
  score=float(values[active].mean()*100) if active.any() else 100.0
  balance_scores.append(score);envelopes[t]={'score':score,'mean_abs_db_error_active':float(db[active].mean()) if active.any() else 0,'truth_rms':a.tolist(),'candidate_rms':b.tolist()}
 scores['balance']=float(np.mean(balance_scores))
 for t in TRACKS:
  details[t]={'reference_count':len(ref_by[t]),'candidate_count':len(cand_by[t]),'matched_count':len(pairs[t]),'pairs':[{'reference_index':i,'candidate_index':j,'onset_error_ms':1000*(cand_by[t][j]['onset']-ref_by[t][i]['onset']),'reference':ref_by[t][i],'candidate':cand_by[t][j]} for i,j in pairs[t]]}
 components={k:{'score':round(v,8),'weight':WEIGHTS[k],'contribution':v*WEIGHTS[k]} for k,v in scores.items()}
 total=sum(v['contribution'] for v in components.values())
 return {'score_100':round(total,8),'components':components,'matches':details,'loudness':envelopes}

def decode_mux(path):
 if not path.is_file():raise Invalid('missing output.mp4')
 try:
  r=subprocess.run(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(path)],capture_output=True,text=True,timeout=30)
  if r.returncode:raise Invalid('unreadable output.mp4')
  info=json.loads(r.stdout);streams=[s for s in info['streams'] if s['codec_type']=='audio']
  if len(streams)!=1:raise Invalid('output.mp4 must contain exactly one audio stream')
  a=streams[0]
  if int(a.get('sample_rate',0))!=SR or a.get('channels')!=2:raise Invalid('output audio must be 48kHz stereo')
  duration=float(a.get('duration',info.get('format',{}).get('duration',0)))
  if abs(duration-10)>.05:raise Invalid('output audio duration differs from 10 seconds')
  r=subprocess.run(['ffmpeg','-v','error','-i',str(path),'-map','0:a:0','-vn','-ac','2','-ar',str(SR),'-t','10','-f','f32le','pipe:1'],capture_output=True,timeout=60)
  if r.returncode:raise Invalid('cannot decode final output audio')
  x=np.frombuffer(r.stdout,dtype='<f4').astype(float)
  if len(x)<N*2-2048:raise Invalid('final audio is truncated')
  x=np.pad(x,(0,max(0,N*2-len(x))))[:N*2].reshape(N,2)
  return x,{'codec':a.get('codec_name'),'duration':duration,'sample_rate':SR,'channels':2}
 except (subprocess.TimeoutExpired,OSError) as e:raise Infrastructure('ffmpeg/ffprobe infrastructure error: '+str(e))


def acoustic_features(audio, pitched=True):
 """No renderer/template dependence. 10-ms clock, YIN F0, broad-band attacks."""
 from scipy.signal import resample_poly,find_peaks
 from scipy.ndimage import gaussian_filter1d
 mono=np.mean(audio,axis=1)
 # Short energy clock for attacks and audible durations.
 rms=np.sqrt(np.mean(mono.reshape(1000,480)**2,axis=1))
 peak=float(rms.max());active=rms>max(1e-5,peak*.025)
 smoothed=gaussian_filter1d(rms,1.5)
 delta=np.maximum(0,smoothed-np.r_[0,smoothed[:-1]])
 peaks,_=find_peaks(delta,height=max(1e-5,float(delta.max())*.10),distance=8,prominence=max(1e-6,float(delta.max())*.04))
 ons=peaks.astype(float)*.01
 if active[0] or (len(delta)>1 and delta[0]>max(1e-5,float(delta.max())*.10)):ons=np.r_[0.,ons]
 ans={'time':np.arange(1000)*.01+.005,'rms':rms,'active':active,'onsets':ons}
 if pitched:
  down=resample_poly(mono,1,4);win=2048;pad=np.pad(down,(win//2,win//2));midi=np.full(1000,np.nan)
  lo=2;hi=440;offset=np.arange(hi+1);tau=np.arange(1,hi+1)
  for i in np.flatnonzero(active):
   a=pad[i*120:i*120+win].astype(float);a-=a.mean()
   # Difference function at a fixed effective support, FFT autocorrelation.
   fft=np.fft.rfft(a,n=4096);ac=np.fft.irfft(fft*np.conj(fft),n=4096)[:hi+1]
   cs=np.r_[0,np.cumsum(a*a)];d=cs[win-offset]+cs[win]-cs[offset]-2*ac
   d=np.maximum(d,0);cm=np.ones(hi+1);cm[1:]=d[1:]*tau/np.maximum(np.cumsum(d[1:]),1e-20)
   minima=np.flatnonzero((cm[1:-1]<cm[:-2])&(cm[1:-1]<=cm[2:]))+1
   minima=minima[(minima>=lo)&(cm[minima]<.20)]
   if not len(minima):continue
   k=int(minima[0]);den=cm[k-1]-2*cm[k]+cm[k+1];shift=.5*(cm[k-1]-cm[k+1])/den if abs(den)>1e-12 else 0
   hz=12000/(k+np.clip(shift,-.5,.5));note=69+12*np.log2(hz/440)
   if 20.5<=note<=108.5:midi[i]=note
  ans['midi']=midi
 else:
  # Unwindowed 20-ms blocks, 10-ms hop, three frequency roles. This detects
  # low drum attacks, mid-band snare attacks and high-band cymbal attacks.
  n=960;pad=np.pad(mono,(0,n));freq=np.fft.rfftfreq(n,1/SR);bands={'kick':(25,200),'snare':(200,4000),'hihat':(6000,20000)};ans['bands']={}
  spectra=np.array([np.abs(np.fft.rfft(pad[i*480:i*480+n]*np.hanning(n)))**2 for i in range(1000)])
  for name,(lohz,hihz) in bands.items():
   energy=np.sqrt(np.mean(spectra[:,(freq>=lohz)&(freq<hihz)],axis=1));delta=np.maximum(0,energy-np.r_[0,energy[:-1]])
   peaks,_=find_peaks(delta,height=max(1e-6,float(delta.max())*.12),distance=8,prominence=max(1e-7,float(delta.max())*.06))
   ons=peaks.astype(float)*.01
   if delta[0]>max(1e-6,float(delta.max())*.12):ons=np.r_[0.,ons]
   ans['bands'][name]={'energy':energy,'onsets':ons}
 return ans

def attack_score(expected,observed,full=.08,zero=.25):
 if not expected:return 100. if not len(observed) else 0.
 if not len(observed):return 0.
 utility=np.array([[smooth_error(abs(a-b),full,zero) for b in observed] for a in expected]);ri,ci=linear_sum_assignment(-utility)
 return float(200*utility[ri,ci].sum()/(len(expected)+len(observed)))

def acoustic_scores(truth,audio):
 features={t:acoustic_features(audio[t],t!='drums') for t in TRACKS};pitch=[];timing=[];coverage=[];evidence={}
 for track in ('melody','bass'):
  f=features[track];times=f['time'];active=f['active'];required=np.zeros(1000,bool);allowed=np.zeros(1000,bool);matches=np.zeros(1000,bool);note_rows=[]
  for e in truth['tracks'][track]:
   if e.get('velocity',.8)*truth['mix'][track]['gain']<=.001:continue
   on=e['onset'];end=on+e['duration'];margin=min(.08,e['duration']*.2)
   mask=(times>=on+margin)&(times<=end-margin);required|=mask
   permitted=(times>=max(0,on-.08))&(times<=min(10,end+.15));allowed|=permitted
   correct=active & np.isfinite(f['midi']) & (np.abs(f['midi']-e['pitch'])<=.5);matches|=mask&correct
   note_rows.append({'pitch':e['pitch'],'onset':on,'duration':e['duration'],'interior_frames':int(mask.sum()),'matched_frames':int((mask&correct).sum())})
  recall=float(matches.sum()/max(1,required.sum()));extra=float((active&~allowed).sum());precision=float(active.sum()/max(1,active.sum()+extra))
  pitch.append(100*recall*precision)
  covered=float((required&active).sum()/max(1,required.sum()));purity=float((allowed&active).sum()/max(1,active.sum()))
  coverage.append(100*min(covered,purity))
  attacks=attack_score([e['onset'] for e in truth['tracks'][track] if e.get('velocity',.8)*truth['mix'][track]['gain']>.001],f['onsets'])
  timing.append(attacks)
  evidence[track]={'pitch_support':pitch[-1],'duration_support':coverage[-1],'attack_support':attacks,'detected_onsets':f['onsets'].tolist(),'notes':note_rows,'extra_active_frames':int(extra)}
 drums=[]
 for kind in ['kick','snare','hihat']:
  expected=[e['onset'] for e in truth['tracks']['drums'] if e['instrument']==kind and e.get('velocity',.8)*truth['mix']['drums']['gain']>.001]
  # Band overlap (snare contains treble) makes extra cross-band peaks ambiguous.
  # Count a detected onset only once, but use recall for drum-role evidence;
  # symbolic insertion penalties and unbanded timing cover extra notes.
  observed=features['drums']['bands'][kind]['onsets'];u=np.array([[smooth_error(abs(a-b),.08,.25) for b in observed] for a in expected])
  if len(expected) and len(observed):
   ri,ci=linear_sum_assignment(-u);value=float(100*u[ri,ci].sum()/len(expected))
  else:value=100. if not expected else 0.
  drums.append(value);evidence[kind]={'band_attack_support':value,'detected_onsets':observed.tolist()}
 drum_onsets=[]
 for onset in sorted(x for b in features['drums']['bands'].values() for x in b['onsets']):
  if not drum_onsets or onset-drum_onsets[-1]>.08:drum_onsets.append(onset)
 drum_timing=attack_score(sorted(set(e['onset'] for e in truth['tracks']['drums'] if e.get('velocity',.8)*truth['mix']['drums']['gain']>.001)),drum_onsets)
 timing.append(drum_timing)
 scores={'pitch':float(np.mean(pitch)),'onset':float(np.mean(timing)),'duration':float(np.mean(coverage)),'attribution':float((np.mean(pitch)+np.mean(drums))/2)}
 return scores,{'tracks':evidence,'drum_attack_support':drum_timing,'method':'YIN absolute-pitch support, audible occupancy and independently detected broad-band attacks; no target timbre templates'}

def score_free_audio(truth,candidate,truth_audio,actual):
 result=score_events(truth,candidate,truth_audio,actual)
 acoustic,evidence=acoustic_scores(truth,actual);declared,_=acoustic_scores(candidate,actual)
 for key in ('pitch','onset','duration','attribution'):
  c=result['components'][key];c['symbolic_score']=c['score'];c['acoustic_score']=round(acoustic[key],8);c['score']=min(c['score'],c['acoustic_score']);c['contribution']=c['score']*c['weight']
 result['score_100']=round(sum(c['contribution'] for c in result['components'].values()),8)
 result['acoustic_evidence']=evidence;result['declared_event_audio_support']=declared
 return result

def verify_probe_audio(probe,audio):
 # Parent supplies simple isolated, non-overlapping editable probe events.
 d=validate(probe);scores,evidence=acoustic_scores(d,audio)
 active_tracks={t:float(np.sqrt(np.mean(audio[t]**2))) for t in TRACKS}
 checks={
  'pitched_notes_audible_at_declared_absolute_pitch':scores['pitch']>=75,
  'declared_note_gates_audible':scores['duration']>=70,
  'declared_onsets_audible':scores['onset']>=65,
  'drum_roles_have_expected_broad_frequency_attacks':all(evidence['tracks'][k]['band_attack_support']>=65 for k in ['kick','snare','hihat']),
  'all_tracks_audible':all(v>1e-5 for v in active_tracks.values())}
 drum_roles=[]
 for e in d['tracks']['drums']:
  start=round((e['onset']+.005)*SR);end=min(N,start+round(.07*SR));x=np.mean(audio['drums'][start:end],axis=1)
  power=np.abs(np.fft.rfft(x*np.hanning(len(x))))**2;freq=np.fft.rfftfreq(len(x),1/SR);total=max(float(power.sum()),1e-20)
  low=float(power[(freq>=25)&(freq<200)].sum()/total);body=float(power[(freq>=25)&(freq<1500)].sum()/total);high=float(power[(freq>=4000)&(freq<22000)].sum()/total)
  kind=e['instrument'];ok=(low>=.30) if kind=='kick' else (high>=.35 and body<.15) if kind=='hihat' else (body>=.015 and high>=.10)
  drum_roles.append({'instrument':kind,'low_fraction':low,'body_fraction':body,'high_fraction':high,'passed':bool(ok)})
 checks['isolated_drum_role_spectra']=all(x['passed'] for x in drum_roles)
 return {'passed':all(checks.values()),'checks':checks,'scores':scores,'evidence':evidence,'track_rms':active_tracks,'drum_role_spectra':drum_roles}

def main(args):
 out=Path(args.out);out.parent.mkdir(parents=True,exist_ok=True)
 result={'protocol':'sightline-music-v2-free-timbre','status':'evaluation_error','score_100':None,'weights':WEIGHTS,'alignment':'absolute sample timeline; no shifts or time warp','source_sha256':digest(__file__)}
 try:
  truth_path=Path(args.truth);sub=Path(args.submission);rep=Path(args.replay)
  try:truth=validate(json.loads(truth_path.read_text()))
  except (OSError,ValueError,Invalid) as e:raise Infrastructure('invalid private ground truth: '+str(e))
  candidate=load_events(sub/'audio/events.json')
  if not (sub/'audio/render.py').is_file():raise Invalid('missing audio/render.py')
  actual={t:wav(sub/'audio'/(t+'.wav')) for t in (*TRACKS,'mix')};replay={t:wav(rep/(t+'.wav')) for t in (*TRACKS,'mix')};consistency={}
  for t in (*TRACKS,'mix'):
   if np.max(np.abs(actual[t]))>=32767/32768:raise Invalid(t+' audio clips')
   if np.sqrt(np.mean(actual[t]**2))<=1e-5:raise Invalid(t+' audio is silent')
   consistency['code_replay_'+t]=compare_pcm(replay[t],actual[t],t)
  consistency['stem_sum']=compare_pcm(actual['mix'],sum(actual[t] for t in TRACKS),'mix equals quantized stem sum')
  result['consistency']=consistency
  if not all(x['passed'] for x in consistency.values()):raise Invalid('submitted WAV differs from isolated code replay or sum of stems')
  mux,meta=decode_mux(sub/'output.mp4');rms=float(np.sqrt(np.mean(actual['mix']**2)));err=float(np.sqrt(np.mean((mux-actual['mix'])**2)));den=float(np.linalg.norm(mux)*np.linalg.norm(actual['mix']));corr=float(np.sum(mux*actual['mix'])/den) if den else 0
  mux_ok=err<=max(.0005,.20*rms) and corr>=.97
  consistency['final_mux']={**meta,'passed':mux_ok,'rms_error':err,'normalized_rms_error':err/max(rms,1e-9),'cosine':corr,'max_nrmse':.20,'min_cosine':.97}
  if not mux_ok:raise Invalid('final MP4 audio does not match submitted mix without time alignment')
  try:gt_audio={t:wav(truth_path.parent/(t+'.wav')) for t in TRACKS}
  except Invalid as e:raise Infrastructure('ground-truth WAV unavailable: '+str(e))
  score=score_free_audio(truth,candidate,gt_audio,actual);result.update(score,status='valid',reward=score['score_100']/100)
  result['event_counts']={'truth':{t:len(truth['tracks'][t]) for t in TRACKS},'candidate':{t:len(candidate['tracks'][t]) for t in TRACKS}}
  result['artifacts_sha256']={str(f.relative_to(sub)):digest(f) for f in [sub/'audio/events.json',*[sub/'audio'/(t+'.wav') for t in (*TRACKS,'mix')],sub/'output.mp4']}
 except Invalid as e:result.update(status='invalid_submission',score_100=0.,reward=0.,reason=str(e))
 except Exception as e:result.update(status='evaluation_error',score_100=None,reward=None,reason=type(e).__name__+': '+str(e))
 out.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n');print(json.dumps({k:result.get(k) for k in ['status','score_100','reason']}))
 return 2 if result['status']=='evaluation_error' else 0
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--truth',required=True);p.add_argument('--submission',required=True);p.add_argument('--replay',required=True);p.add_argument('--out',required=True)
 raise SystemExit(main(p.parse_args()))
