import json
import sys
from pathlib import Path
import numpy as np
blocks=json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))['blocks']
freqs=np.array([317,431,557,683,911])
rows=[]
for b in blocks:
 t=np.arange(len(b['l']))/b['rate']
 phase=2*np.pi*t[:,None]*freqs[None,:]
 design=np.concatenate([np.cos(phase),np.sin(phase)],axis=1)
 coef=np.linalg.lstsq(design,np.array([b['l'],b['r']]).T,rcond=None)[0]
 # Coprime W tones recover source phase modulo one second without assuming
 # the browser/video callback timestamp is the audio sample timestamp.
 w317=coef[0].sum()+1j*coef[5].sum()
 w911=coef[4].sum()+1j*coef[9].sum()
 phi317=np.arctan2(w317.real,w317.imag)
 phi911=np.arctan2(w911.real,w911.imag)
 candidates=(phi317/(2*np.pi)+np.arange(317))/317
 errors=np.abs(np.angle(np.exp(1j*(2*np.pi*911*candidates-phi911))))
 at=candidates[np.argmin(errors)]
 phi=2*np.pi*freqs*at
 signed=coef[:5]*np.sin(phi[:,None])+coef[5:]*np.cos(phi[:,None])
 amp=np.hypot(coef[:5],coef[5:])
 rows.append({'left':signed[:,0].tolist(),'right':signed[:,1].tolist(),'amplitude_left':amp[:,0].tolist(),'amplitude_right':amp[:,1].tolist(),'phase_error':float(errors.min())})
result={'sample_count':sum(len(b['l']) for b in blocks),'blocks':len(blocks)}
for key in ['left','right','amplitude_left','amplitude_right','phase_error']:
 result[key]=np.median([r[key] for r in rows],axis=0).tolist() if rows else 0
print(json.dumps(result))
