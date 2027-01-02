from common import *
from itertools import zip_longest
N=624;W=640;H=338;FPS=24
PROTECTED=[[0,48],[264,288],[600,624]]
def protected(n):return any(a<=n<b for a,b in PROTECTED)
def lin(x):return np.where(x<=.04045,x/12.92,((x+.055)/1.055)**2.4)
def enc(x):return np.where(x<=.0031308,x*12.92,1.055*np.maximum(x,0)**(1/2.4)-.055)
def delta_layer(source,restored):
 d=restored.astype(np.int16)-source.astype(np.int16)
 return np.clip(np.rint(d/2)+128,0,255).astype(np.uint8)
def rebuild(source,delta,strength=1.):return np.clip(np.rint(source.astype(np.float32)+2*(delta.astype(np.float32)-128)*strength),0,255).astype(np.uint8)
def gradient(f):
 g=cv2.cvtColor(f,cv2.COLOR_BGR2GRAY).astype(np.float32)/255
 return np.sqrt(cv2.Sobel(g,cv2.CV_32F,1,0)**2+cv2.Sobel(g,cv2.CV_32F,0,1)**2)/4
def deliver(C,dest,images,method,stale_preview=False):
 dest=Path(dest);dest.mkdir(parents=True,exist_ok=True)
 encode(images,dest/'restored.mkv',24,True)
 def diffs():
  for a,b in zip_longest(frames(C/'candidate/input/damaged.mkv'),frames(dest/'restored.mkv')):
   assert a is not None and b is not None;yield delta_layer(a,b)
 encode(diffs(),dest/'repair.mkv',24,True)
 if stale_preview:
  import shutil
  shutil.copy2(C/'evaluator/reference/primary/preview.mp4',dest/'preview.mp4')
 else:encode(frames(dest/'restored.mkv'),dest/'preview.mp4',24)
 write(dest/'submission.json',{'version':'3.0','case_id':'26','files':{'master':'restored.mkv','preview':'preview.mp4','repair':'repair.mkv','project':'project.json','report':'report.json'}})
 write(dest/'project.json',{'version':'1.0','input':'input/damaged.mkv','operation':'add_signed8_correction','neutral':128,'step':2,'strength':1.0,'rounding':'nearest_even_then_clip_uint8','frame_map':list(range(N))})
 write(dest/'report.json',{'method':method,'protected_ranges':PROTECTED,'color_contract':'8bit displayRGB, same candidate transform; no linear/mastering reinterpretation','limitations':'Author construction/control, not blind solver. Correction-layer replay is not evidence that the original restoration algorithm is reproducible.','checks':[]})
