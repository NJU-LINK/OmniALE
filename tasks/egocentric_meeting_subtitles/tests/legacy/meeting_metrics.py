import json,re
from array import array
from pathlib import Path
def stamp(t):
 ms=round(t*1000);h,ms=divmod(ms,3600000);m,ms=divmod(ms,60000);s,ms=divmod(ms,1000)
 return f'{h:02}:{m:02}:{s:02}.{ms:03}'

def read_cues(path, issues=None):
 text=Path(path).read_text(encoding='utf-8-sig').replace('\r','')
 cues=[]
 def record(error):
  if issues is None:raise ValueError(error)
  issues.append(error)
 if Path(path).suffix.lower()=='.ass':
  index=0
  for line in text.splitlines():
   if line.startswith('Dialogue:'):
    index+=1
    try:
     a=line[len('Dialogue:'):].strip().split(',',9)
     if len(a)!=10:raise ValueError('Malformed ASS Dialogue')
     body=re.sub(r'\{[^}]*\}','',a[9]).replace('\\N','\n').replace('\\n','\n')
     cue={'start':secs(a[1]),'end':secs(a[2]),'text':body,'speaker':a[4].strip(),'style':a[3]}
     if issues is not None:cue['cue_id']=str(index)
     cues.append(cue)
    except ValueError as exc:record(f'ASS {index}: {exc}')
 else:
  lines=text.splitlines()
  for i,line in enumerate(lines):
   if '-->' not in line:continue
   try:
    a,b=line.split('-->');body=[]
    for value in lines[i+1:]:
     if not value.strip():break
     body.append(value)
    cue={'start':secs(a.strip()),'end':secs(b.strip().split()[0]),'text':'\n'.join(body)}
    if Path(path).suffix.lower()=='.srt':
     number=lines[i-1].strip() if i else ''
     if not number.isdigit():raise ValueError('SRT requires numeric cue IDs')
     cue['cue_id']=number
    cues.append(cue)
   except (IndexError, ValueError) as exc:record(f'SRT timing line {i+1}: {exc}')
 usable=[]
 for i,c in enumerate(cues,1):
  if not (0<=c['start']<c['end']) or not c['text'].strip():
   record(f'Invalid cue {c.get("cue_id",i)}')
  elif Path(path).suffix.lower()=='.ass' and c['speaker'] not in {'A','B','C','D'}:
   record(f'ASS {c.get("cue_id",i)}: requires speaker ID A, B, C or D')
  else:usable.append(c)
 cues=usable
 if not cues:raise ValueError('No timed subtitles')
 if Path(path).suffix.lower()=='.srt' and issues is None:
  if len({c['cue_id'] for c in cues})!=len(cues):raise ValueError('Duplicate SRT cue ID')
  ordered=sorted(cues,key=lambda c:c['start'])
  if any(a['end'] > b['start'] for a,b in zip(ordered,ordered[1:])):raise ValueError('Overlapping SRT cues')
 return cues
def tokens(s):return re.findall(r"[a-z0-9]+(?:'[a-z]+)?|[\u4e00-\u9fff]",s.lower().replace('’',"'"))

def spans_intersection(a,b):return max(0.,min(a[1],b[1])-max(a[0],b[0]))

def cue_speakers(cues,continuation_breaks=None):
 is_ass=any(c.get('speaker','') in {'A','B','C','D'} for c in cues)
 out=[]
 for c in cues:
  if c.get('speaker','') in 'ABCD' and c.get('speaker',''):
   out.append(dict(c,text=re.sub(r'^\s*\[?[ABCD]\]?\s*[:：]\s*','',c['text'])));continue
  lines=[]
  for line in c['text'].splitlines():
   match=re.match(r'^\s*\[?([ABCD])\]?\s*[:：]\s*(.*)',line)
   if not match and lines:lines[-1]['text']+='\n'+line
   elif match and lines and lines[-1]['speaker']==match.group(1):lines[-1]['text']+='\n'+match.group(2)
   else:lines.append(dict(c,speaker=match.group(1) if match else '?',text=match.group(2) if match else line))
  out.extend(lines)
 # SRT transition slices: merge exactly identical continuing text, not later re-utterances.
 merged=[]
 for c in sorted(out,key=lambda v:(v['speaker'],v['start'],v['end'])):
  boundary=(c['speaker'],round(c['start'],3),tuple(tokens(c['text'])))
  is_repeat=any(sp==boundary[0] and text==boundary[2] and abs(t-boundary[1])<=.02 for sp,t,text in (continuation_breaks or set()))
  if not is_ass and not is_repeat and merged and c['speaker']==merged[-1]['speaker'] and tokens(c['text'])==tokens(merged[-1]['text']) and abs(c['start']-merged[-1]['end'])<.02:merged[-1]['end']=c['end']
  else:merged.append(c.copy())
 return merged

def repeated_ass_boundaries(cues):
 boundaries=set()
 for speaker in 'ABCD':
  rows=sorted([c for c in cues if c.get('speaker')==speaker],key=lambda c:c['start'])
  for a,b in zip(rows,rows[1:]):
   if abs(a['end']-b['start'])<.02 and tokens(a['text'])==tokens(b['text']):boundaries.add((speaker,round(b['start'],3),tuple(tokens(b['text']))))
 return boundaries

def align_tokens(gold, predicted, words, cue_indices, cues):
 # Monotonic alignment prioritizes hits, then minimizes timing distance.
 width=len(predicted)+1
 directions=bytearray((len(gold)+1)*width)
 previous=array('d',[0.])*width
 reward=len(gold)+len(predicted)+1
 for i, token in enumerate(gold,1):
  current=array('d',[0.])*width
  word=words[i-1]
  midpoint=(word['start']+word['end'])/2
  for j, candidate in enumerate(predicted,1):
   best,direction=previous[j],1
   if current[j-1]>best:
    best,direction=current[j-1],2
   if token==candidate:
    cue=cues[cue_indices[j-1]]
    distance=max(0,cue['start']-midpoint,midpoint-cue['end'])
    if distance<=2:
     matched=previous[j-1]+reward-distance
     if matched>=best:best,direction=matched,3
   current[j]=best
   directions[i*width+j]=direction
  previous=current
 i,j=len(gold),len(predicted)
 while i and j:
  direction=directions[i*width+j]
  if direction==3:
   yield i-1,j-1
  if direction in (1,3):i-=1
  if direction in (2,3):j-=1

def subtitle_metrics(cues,gold,continuation_breaks=None):
 pred=cue_speakers(cues,continuation_breaks);matched=0;emitted=0;timings=[];mapped={};format_ok=[];speaker_recall={}
 for speaker in 'ABCD':
  g=sorted([w for w in gold if w['speaker']==speaker],key=lambda w:w['start'])
  gt=[];gowner=[]
  for w in g:
   for t in tokens(w['text']):gt.append(t);gowner.append(w)
  ps=sorted([c for c in pred if c['speaker']==speaker],key=lambda c:c['start']);pt=[];po=[]
  for ci,c in enumerate(ps):
   for t in tokens(c['text']):pt.append(t);po.append(ci)
  emitted+=len(pt);bycue={};speaker_matched=0
  for gold_index,predicted_index in align_tokens(gt,pt,gowner,po,ps):
   w=gowner[gold_index];ci=po[predicted_index]
   matched+=1;speaker_matched+=1;bycue.setdefault(ci,[]).append(w);mapped[w['id']]=ps[ci]
  if gt:speaker_recall[speaker]=speaker_matched/len(gt)
  for ci,c in enumerate(ps):
   ws=bycue.get(ci,[]);chars=len(c['text'].replace('\n',''));dur=c['end']-c['start']
   format_ok.append(dur<=6 and chars/max(dur,.01)<=24 and len(c['text'].splitlines())<=2 and all(len(line)<=42 for line in c['text'].splitlines()))
   if ws:
    e=max(abs(c['start']-min(w['start'] for w in ws)),abs(c['end']-max(w['end'] for w in ws)))
    timings.append((max(0,min(1,(.50-e)/.35)),min(len(ws),5)))
 emitted+=sum(len(tokens(c['text'])) for c in pred if c['speaker'] not in {'A','B','C','D'})
 total=sum(len(tokens(w['text'])) for w in gold);precision=matched/max(emitted,1);recall=matched/max(total,1)
 timing=sum(a*w for a,w in timings)/max(sum(w for a,w in timings),1)
 # All annotated overlapping word pairs, not a few cherry-picked examples.
 pairs=[]
 for i,a in enumerate(gold):
  for b in gold[i+1:]:
   if a['speaker']!=b['speaker'] and spans_intersection([a['start'],a['end']],[b['start'],b['end']])>=.08:pairs.append((a,b))
 ovok=0;overlap_seconds=0.;preserved_seconds=0.
 for a,b in pairs:
  ca,cb=mapped.get(a['id']),mapped.get(b['id'])
  lo=max(a['start'],b['start']);hi=min(a['end'],b['end']);overlap_seconds+=hi-lo
  if ca and cb:preserved_seconds+=max(0,min(hi,ca['end'],cb['end'])-max(lo,ca['start'],cb['start']))
  if ca and cb and spans_intersection([ca['start'],ca['end']],[cb['start'],cb['end']])>=.05:ovok+=1
 return {'precision':precision,'recall':recall,'speaker_recall':speaker_recall,'f1':2*precision*recall/max(precision+recall,1e-9),'timing':timing,'overlap':ovok/max(len(pairs),1) if pairs else 1.,'overlap_duration_recall':preserved_seconds/overlap_seconds if overlap_seconds else 1.,'format':sum(format_ok)/max(len(format_ok),1),'matched_tokens':matched,'reference_tokens':total,'overlap_pairs':len(pairs),'unmatched_speaker_cues':sum(c['speaker']=='?' for c in pred)}

def subtitle_equivalence(ass,srt):
 """Time-weighted agreement of visible role/text; excludes jointly blank time."""
 left=cue_speakers(ass);right=cue_speakers(srt)
 boundaries=sorted({c[k] for c in left+right for k in ['start','end']})
 agree=total=0.
 for a,b in zip(boundaries,boundaries[1:]):
  t=(a+b)/2
  def visible(cues):
   groups={}
   for c in sorted(cues,key=lambda c:(c['start'],c['end'])):
    if c['start']<=t<c['end']:groups.setdefault(c['speaker'],[]).extend(tokens(c['text']))
   return sorted((speaker,tuple(words)) for speaker,words in groups.items())
  x,y=visible(left),visible(right)
  if x or y:
   total+=b-a
   if x==y:agree+=b-a
 return agree/total if total else 0.
def secs(s):
    h,m,v=s.strip().replace(',','.').split(':');return int(h)*3600+int(m)*60+float(v)
