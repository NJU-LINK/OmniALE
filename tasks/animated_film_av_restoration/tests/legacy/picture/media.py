from pathlib import Path
import subprocess,json,hashlib,cv2,numpy as np
cv2.setNumThreads(1)
R=Path(__file__).resolve().parents[1]
def write(p,x):
 p=Path(p);p.parent.mkdir(parents=True,exist_ok=True)
 p.write_text(json.dumps(x,ensure_ascii=False,indent=2) if not isinstance(x,str) else x,encoding='utf-8')
def run(args):subprocess.run([str(x) for x in args],check=True,stdout=subprocess.DEVNULL)
def sha(p):
 h=hashlib.sha256()
 with open(p,'rb') as f:
  for b in iter(lambda:f.read(1048576),b''):h.update(b)
 return h.hexdigest()
def probe(p):return json.loads(subprocess.check_output(['ffprobe','-v','error','-show_format','-show_streams','-of','json',str(p)]))
def encode(frames,out,fps=25,lossless=False):
 out=Path(out);out.parent.mkdir(parents=True,exist_ok=True)
 it=iter(frames);first=next(it);h,w=first.shape[:2]
 args=['ffmpeg','-v','error','-y','-f','rawvideo','-pix_fmt','bgr24','-s',f'{w}x{h}','-r',str(fps),'-i','-','-an']
 args+=['-c:v','ffv1','-level','3','-threads','2'] if lossless else ['-c:v','libx264','-crf','16','-preset','fast','-pix_fmt','yuv420p','-threads','2']
 p=subprocess.Popen(args+[str(out)],stdin=subprocess.PIPE)
 try:
  p.stdin.write(first.tobytes())
  for f in it:p.stdin.write(np.ascontiguousarray(f).tobytes())
 finally:p.stdin.close()
 if p.wait():raise RuntimeError('encode failed')
def capture(p):return cv2.VideoCapture(str(p),cv2.CAP_FFMPEG,[cv2.CAP_PROP_N_THREADS,1])
def frames(p):
 cap=capture(p)
 while True:
  ok,a=cap.read()
  if not ok:break
  yield a
 cap.release()
def exr_video(src,start,count,out,width=960):
 vf=f'format=rgb48le,lutrgb=r=pow(val/maxval\\,1/2.2)*maxval:g=pow(val/maxval\\,1/2.2)*maxval:b=pow(val/maxval\\,1/2.2)*maxval,scale={width}:-2'
 run(['ffmpeg','-v','error','-y','-framerate','24','-start_number',start,'-i',src,'-frames:v',count,'-vf',vf,'-c:v','ffv1','-level','3',out])
def wav(path,duration,pulses=(),ambient=False):
 import wave
 sr=48000;t=np.arange(round(duration*sr))/sr
 a=.008*np.sin(2*np.pi*90*t) if ambient else np.zeros_like(t)
 for time in pulses:
  dt=t-time;m=(dt>=0)&(dt<.12)
  a[m]+=.3*np.exp(-dt[m]*50)*np.sin(2*np.pi*(900*dt[m]+800*dt[m]**2))
 with wave.open(str(path),'wb') as w:w.setparams((2,2,sr,0,'NONE','not compressed'));w.writeframes(np.repeat((np.clip(a,-1,1)*32767).astype('<i2')[:,None],2,axis=1).tobytes())
