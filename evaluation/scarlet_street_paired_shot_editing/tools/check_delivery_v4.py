"""Deterministic delivery gates: no additive format points and no semantic grading."""
import argparse,csv,json,re,subprocess
import io
from pathlib import Path

VIDEO_EXT={'.mp4','.mkv','.mov','.webm'}
def run(cmd):return subprocess.run(cmd,capture_output=True,text=True,encoding='utf-8',errors='replace')
def probe(path):
    p=run(['ffprobe','-v','error','-show_format','-show_streams','-of','json',str(path)])
    return json.loads(p.stdout) if p.returncode==0 else None
def textread(path):return path.read_text(encoding='utf-8-sig',errors='replace')
def captions(root,video,info):
    for p in sorted(root.rglob('*')):
        if p.suffix.lower() in ['.srt','.vtt','.ass'] and p.stat().st_size>20:
            text=textread(p)
            if re.search(r'[\u4e00-\u9fff]',text):return {'path':str(p),'text':text,'method':'sidecar'}
    if any(s['codec_type']=='subtitle' for s in info['streams']):
        p=run(['ffmpeg','-v','error','-i',str(video),'-map','0:s:0','-f','srt','-'])
        if p.returncode==0 and re.search(r'[\u4e00-\u9fff]',p.stdout):return {'path':'embedded','text':p.stdout,'method':'embedded'}
    return None
def rows_from_file(path):
    if path.suffix=='.csv':return list(csv.DictReader(io.StringIO(textread(path))))
    if path.suffix=='.tsv':return list(csv.DictReader(io.StringIO(textread(path)),delimiter='\t'))
    obj=json.loads(textread(path))
    if isinstance(obj,list):return obj
    return obj.get('segments',obj.get('clips',obj.get('source_map',[])))
def mapping(root,duration):
    candidates=[p for p in root.rglob('*') if p.suffix.lower() in ['.json','.csv','.tsv'] and any(x in p.stem.lower() for x in ['map','timeline','edit','project'])]
    candidates.sort(key=lambda p:(p.stem.lower() not in ['source_map','sourcemap','clip_map'],p.name.lower()))
    issues=[]
    for p in candidates:
        try:
            rows=rows_from_file(p);out=[]
            for r in rows:
                o=r.get('output',{});s=r.get('source',{})
                vals=[r.get('output_start_s',r.get('output_start',o.get('start',r.get('out_start')))),
                      r.get('output_end_s',r.get('output_end',o.get('end',r.get('out_end')))),
                      r.get('source_start_s',r.get('source_start',s.get('start',r.get('src_start')))),
                      r.get('source_end_s',r.get('source_end',s.get('end',r.get('src_end'))))]
                a,b=float(vals[0]),float(vals[1])
                if not -.5<=a<b<=duration+1:raise ValueError('output_bounds')
                if vals[2] in [None,'','null'] and vals[3] in [None,'','null']:src=[None,None]
                else:
                    lo,hi=float(vals[2]),float(vals[3])
                    if not 0<=lo<hi<=6137.239819:raise ValueError('source_bounds')
                    src=[lo,hi]
                out.append({'output_start_s':a,'output_end_s':b,'source_start_s':src[0],'source_end_s':src[1]})
            if not out:raise ValueError('no_rows')
            intervals=sorted((r['output_start_s'],r['output_end_s']) for r in out);end=0;covered=0
            for a,b in intervals:covered+=max(0,b-max(a,end));end=max(end,b)
            # Coverage is diagnostic. Do not create an undisclosed numeric format
            # threshold; evaluator recovery decides whether omissions are material.
            return {'path':str(p),'rows':out,'coverage_ratio':covered/duration},issues
        except Exception as e:issues.append({'file':p.name,'reason':type(e).__name__+':'+str(e)[:100]})
    return None,issues
def check(root,decode=True):
    root=Path(root);reasons=[];notes=[]
    videos=[p for p in root.iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXT] if root.exists() else []
    videos.sort(key=lambda p:(p.stem.lower() not in ['commentary','final','recap','output'], -p.stat().st_size))
    chosen=None;info=None
    for p in videos:
        q=probe(p)
        if q and any(s['codec_type']=='video' for s in q['streams']):chosen,info=p,q;break
    if not chosen:return {'state':'no_playable_video','score_cap':0,'reasons':['no_playable_video'],'semantic_score':None}
    duration=float(info['format'].get('duration',0))
    if duration<=0:return {'state':'no_playable_video','score_cap':0,'reasons':['nonpositive_duration'],'semantic_score':None}
    if decode:
        p=run(['ffmpeg','-nostdin','-v','error','-i',str(chosen),'-map','0:v:0','-map','0:a:0?','-f','null','-'])
        if p.returncode:reasons.append('incomplete_decode');notes.append(p.stderr[-300:])
    if not any(s['codec_type']=='audio' for s in info['streams']):reasons.append('missing_audio_stream')
    if not 470<=duration<=730:reasons.append('duration_outside_tolerance')
    capts=captions(root,chosen,info)
    if not capts:reasons.append('subtitles_need_visual_recovery')
    scripts=[p for p in root.glob('*') if p.suffix.lower() in ['.md','.txt'] and any(x in p.stem.lower() for x in ['script','narrat','解说','文稿']) and len(re.findall(r'[\u4e00-\u9fff]',textread(p)))>=40]
    if not scripts:
        if capts:notes.append('Narration text recoverable from captions; no filename penalty')
        else:reasons.append('script_needs_recovery')
    source_map,map_issues=mapping(root,duration)
    if not source_map:reasons.append('source_map_needs_recovery')
    # Burned subtitles / alternative edit projects require evaluator recovery before a final cap.
    pending=any(x.endswith('needs_recovery') or x.endswith('need_visual_recovery') for x in reasons)
    definite=[x for x in reasons if 'recovery' not in x]
    return {'state':'pending_recovery' if pending else 'checked','video':str(chosen),'duration_s':duration,
            'score_cap':60 if definite else 100,'provisional':pending,'reasons':reasons,'notes':notes,
            'captions':capts,'script':str(scripts[0]) if scripts else None,'source_map':source_map,'mapping_parse_notes':map_issues,
            'probe':info,'semantic_score':None}
def finalize_gate(result,recovery):
    result=dict(result);reasons=list(result['reasons'])
    for key,reason in [('visible_chinese_subtitles','subtitles_need_visual_recovery'),('recoverable_script','script_needs_recovery'),('recoverable_source_map','source_map_needs_recovery')]:
        if reason in reasons:
            if key not in recovery:raise ValueError('Recovery decision missing: '+key)
            reasons.remove(reason)
            if recovery[key] is not True:reasons.append(reason.replace('_needs_recovery','_missing').replace('_need_visual_recovery','_missing'))
    result.update(reasons=reasons,provisional=False,state='checked',score_cap=0 if result['score_cap']==0 else 60 if reasons else 100,recovery=recovery)
    return result
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('submission',type=Path);p.add_argument('--out',type=Path,required=True);a=p.parse_args()
    data=check(a.submission);a.out.parent.mkdir(parents=True,exist_ok=True);a.out.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps({k:data.get(k) for k in ['state','score_cap','duration_s','reasons']},ensure_ascii=False))
