"""Frozen v2 reference metrics: absolute and relative quality, local events, stereo."""
from pathlib import Path
import json
import numpy as np
from scipy.io import wavfile
from scipy import signal,ndimage
SR=48000;N=1248000;BLOCKS=[(2,8),(8,13),(13,19),(19,24)];PROTECTED=[(0,2),(24,26)]
def read_audio(p):
 sr,x=wavfile.read(p)
 if sr!=SR or x.shape!=(N,2) or x.dtype!=np.int16:raise ValueError('Requires 26 seconds, 48000Hz stereo PCM16')
 return x.astype(np.float64)/32768
def snr(x,y):return float(10*np.log10(max(np.mean(x*x),1e-15)/max(np.mean((x-y)**2),1e-15)))
def high(x,a,b):return float(np.clip((x-a)/(b-a),0,1))
def low(x,a,b):return 1-high(x,a,b)
def pool(values):
 x=np.asarray(values);return float(.75*np.mean(x)+.25*np.mean(np.sort(x)[:max(1,int(np.ceil(len(x)/4)))]))
def spectral_distance(x,y):
 values=[]
 for n in [512,2048,4096]:
  _,_,a=signal.stft(x,SR,nperseg=n,noverlap=n//2,axis=0);_,_,b=signal.stft(y,SR,nperseg=n,noverlap=n//2,axis=0)
  a=abs(a);b=abs(b);w=np.sqrt(a+1e-5)
  values.append(float(np.sum(w*np.abs(20*np.log10((b+1e-5)/(a+1e-5))))/np.sum(w)))
 return float(np.mean(values))
def evaluate_arrays(clean,damaged,output,events=None,onset_times=None):
 if output.shape!=clean.shape or not np.isfinite(output).all():return {'hard_failures':['audio_format_or_nonfinite'],'automatic_total':0.,'automatic_scores':{},'metrics':{}}
 rows=[];hard=[]
 for a,b in BLOCKS:
  sl=slice(a*SR,b*SR);x,y,z=clean[sl],damaged[sl],output[sl];inp=snr(x,y);out=snr(x,z);gain=out-inp;spec=spectral_distance(x,z)
  rows.append({'start':a,'end':b,'input_snr_db':inp,'output_snr_db':out,'improvement_db':gain,'spectral_distance_db':spec})
 protection=[snr(clean[a*SR:b*SR],output[a*SR:b*SR]) for a,b in PROTECTED]
 corr=float(np.corrcoef(clean.ravel(),output.ravel())[0,1]) if np.std(output)>1e-10 else 0
 if np.max(abs(output))<.0001:hard.append('silent_audio')
 # True musical attacks are fixed before seeing submissions (authored note/drum times).
 if onset_times is None:
  onset_times=sorted(set(t for bar in range(12) for t in [bar*2+v for v in [0,.1,.38,.5,.7,1.,1.03,1.38,1.5,1.69]] if 2.05<t<23.9))
 onset_errors=[]
 for t in onset_times:
  a=round((t-.012)*SR);b=round((t+.065)*SR);x=clean[a:b];z=output[a:b]
  def env(v):return np.sqrt(ndimage.uniform_filter1d(np.mean(v*v,axis=1),240)+1e-12)
  ex,ez=env(x),env(z);onset_errors.append(float(np.mean(abs(ex-ez))/max(np.mean(ex),1e-8)))
 local=[]
 for e in events or []:
  a=max(0,round((e['start']-.008)*SR));end=e.get('end',e['start']+e.get('duration_ms',1)/1000*1.35)
  b=min(N,round((end+.015)*SR));local.append({'kind':e.get('kind'),'start':e['start'],'end':end,'snr_db':snr(clean[a:b],output[a:b])})
 stereo=[]
 for a in np.arange(2,24,.5):
  sl=slice(int(a*SR),int((a+.5)*SR));x=clean[sl];z=output[sl]
  def features(v):
   l,r=v.T;balance=np.mean(l*l)/(np.mean(v*v)*2+1e-12);width=np.mean((l-r)**2)/(np.mean((l+r)**2)+1e-12)
   return balance,width
  bl,wl=features(x);bz,wz=features(z);stereo.append(abs(bl-bz)+abs(wl-wz)/(1+wl))
 scores={'relative_improvement':6*pool([high(r['improvement_db'],0,15) for r in rows]),'absolute_waveform':6*pool([high(r['output_snr_db'],3,35) for r in rows]),'spectral_fidelity':6*pool([low(r['spectral_distance_db'],.75,12) for r in rows]),'musical_onsets':2*pool([low(v,.03,.6) for v in onset_errors]),'damage_events':pool([high(v['snr_db'],3,30) for v in local]) if local else 0.,'stereo_preservation':pool([low(v,.01,.25) for v in stereo]),'normal_protection':2*high(min(protection),30,50)}
 return {'hard_failures':hard,'automatic_total':sum(scores.values()),'automatic_scores':scores,'metrics':{'blocks':rows,'protected_snr_db':protection,'correlation':corr,'onset_relative_errors':onset_errors,'event_windows':local,'stereo_errors':stereo,'sample_frames':N,'sample_rate':SR,'channels':2}}
def evaluate(clean,damaged,output,events=None,onset_times=None):
 clean_audio, damaged_audio = read_audio(clean), read_audio(damaged)
 try:
  candidate_audio = read_audio(output)
 except (ValueError, OSError) as e:
  return {'hard_failures':['audio_invalid:'+str(e)],'automatic_total':0.,'automatic_scores':{},'metrics':{}}
 return evaluate_arrays(clean_audio,damaged_audio,candidate_audio,events,onset_times)
