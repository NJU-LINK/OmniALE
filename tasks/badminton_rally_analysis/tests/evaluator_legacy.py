"""Host-side evaluator for a sealed output directory. Does not execute submitted code."""
import argparse, importlib.util, json, math, re, subprocess, sys, tempfile, wave
import os
sys.dont_write_bytecode = True
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
from collections import Counter
from pathlib import Path
import jsonschema
from binary_review import aggregate, read_checklist, total_score
from sport_score import score_appendix, review_points, source_bound_review
from audio_events import evaluate as evaluate_audio_events, read_candidate
P=Path(__file__).resolve().parents[1]
T=P/'tests'
M=P/'environment/materials'
R=json.loads((T/'legacy_rubric.json').read_text(encoding='utf-8-sig'))
N=R['case_number']
def read(p):
    def reject_constant(value):
        raise ValueError('Non-finite JSON value: ' + value)
    return json.loads(p.read_text(encoding='utf-8-sig'), parse_constant=reject_constant)
def module(name):
    spec=importlib.util.spec_from_file_location(name,T/'legacy'/(name+'.py'))
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod);return mod
def probe(p):
    args=['ffprobe','-v','error','-show_entries','stream=codec_type,codec_name,channels,width,height,sample_rate,nb_frames:format=duration','-of','json',str(p)]
    return json.loads(subprocess.run(args,capture_output=True,timeout=45,check=True).stdout)
def inspect(sub):
    source = M / 'match.mp4'
    if not source.is_file():
        return finish([], {}, ['Organizer input missing: the full matching broadcast is required at /workspace/materials/match.mp4.'])
    try:
        description = probe(source)
        kinds = {stream['codec_type'] for stream in description['streams']}
        if not {'audio', 'video'} <= kinds or float(description['format']['duration']) < 2580:
            return finish([], {}, ['Organizer input lacks the required original audiovisual timeline.'])
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        return finish([], {}, ['Organizer input cannot be read: ' + str(error)])
    checks=[]; media={}; measures={}; errors=[]
    def check(k,ok,detail):checks.append(dict(id=k,passed=bool(ok),detail=detail))
    if not sub.is_dir() or sub.is_symlink():
        check('submission_directory',False,'Expected a regular submission directory.')
        return finish(checks,measures,errors)
    links=[str(p.relative_to(sub)) for p in sub.rglob('*') if p.is_symlink() or (not p.is_file() and not p.is_dir())]
    check('regular_files',not links,links)
    if links:return finish(checks,measures,errors)
    for name in R['required_outputs']:
        if name == 'audio_events.json':
            continue  # Scored independently below, including missing or unparseable logs.
        p=sub/name
        if not (p.is_dir() and any(x.is_file() and x.stat().st_size for x in p.rglob('*')) if name.endswith('/') else p.is_file() and p.stat().st_size):
            check('output/'+name,False,'Missing or empty');continue
        try:
            ext=p.suffix.lower()
            if ext=='.json':read(p)
            if ext in ('.mp4','.mkv','.wav'):
                info=probe(p);types=[s['codec_type'] for s in info['streams']]
                expected='audio' if ext=='.wav' else 'video'
                if expected not in types:raise ValueError('Missing '+expected+' stream')
                media[name]=dict(types=types,duration=float(info['format']['duration']),streams=info['streams'])
            if ext=='.pdf':
                import fitz
                with fitz.open(p) as doc:
                    if not doc.page_count:raise ValueError('Empty PDF')
            if ext in ('.srt','.vtt') and not re.search(r'\d{2}:\d{2}[.,]\d{3}\s*-->',p.read_text(encoding='utf-8-sig')):raise ValueError('Missing timed cue')
            if ext=='.ass' and 'Dialogue:' not in p.read_text(encoding='utf-8-sig'):raise ValueError('Missing ASS dialogue event')
            check('output/'+name,True,'Present and parseable where applicable')
        except (subprocess.TimeoutExpired, PermissionError, FileNotFoundError) as error:
            errors.append(f"{name}: {error}")
        except (ValueError,OSError,RuntimeError,subprocess.SubprocessError,KeyError) as e:check('output/'+name,False,str(e))
    if N in ('09','18','10','20','12','19') and (sub/'rebuild.json').is_file():
        manifest=read(sub/'rebuild.json') if any(c['id']=='output/rebuild.json' and c['passed'] for c in checks) else {}
        scripts=[str(p.relative_to(sub)) for p in sub.rglob('*') if p.suffix.lower() in ('.py','.sh','.js','.ps1','.bat') and p.is_file()]
        measures['delivered_scripts']=scripts
        argv = manifest.get('argv') if isinstance(manifest, dict) else None
        valid_argv = isinstance(argv, list) and bool(argv) and all(isinstance(arg, str) and arg and chr(0) not in arg for arg in argv)
        check('offline_rebuild_artifact', valid_argv and (bool(scripts) or argv[0] in ('ffmpeg','ffmpeg.exe')),
              'Expected an argv string array and a delivered script or direct FFmpeg command.')
    if not all(c['passed'] for c in checks):return finish(checks,measures,errors)
    try:
        for name,expected in R['media_contracts'].items():
            if name in media:
                m=media[name];tt=m['types']
                if 'audio' in expected:check(name+'/audio_stream',('audio' in tt)==expected['audio'],tt)
                if 'duration' in expected:check(name+'/duration',abs(m['duration']-expected['duration'])<=expected.get('tolerance',0.08),m['duration'])
                if 'width' in expected:
                    v=next(s for s in m['streams'] if s['codec_type']=='video')
                    check(name+'/resolution',(v['width'],v['height'])==(expected['width'],expected['height']),[v['width'],v['height']])
                if 'frames' in expected:
                    v=next(s for s in m['streams'] if s['codec_type']=='video')
                    if v.get('nb_frames') is not None:check(name+'/frames',int(v['nb_frames'])==expected['frames'],v['nb_frames'])
        schema=M/'submission_schema.json'
        if schema.is_file():
            for name,rules in read(schema).get('file_schemas',{}).items():
                if (sub/name).is_file() and isinstance(rules,dict) and 'type' in rules:
                    try:jsonschema.validate(read(sub/name),rules)
                    except jsonschema.ValidationError as e:check(name+'/schema',False,e.message[:500])
                    else:check(name+'/schema',True,'Published JSON schema')
        if not all(c['passed'] for c in checks):return finish(checks,measures,errors)
        if N=='04':
            adapter=module('evaluate_mix');tech=adapter.evaluate(sub);result=adapter.result_for(tech);measures['anonymization']=result
            for c in tech['checks']:check('privacy/'+c['id'],c['passed'],str(c.get('detail',''))[:400])
        elif N in ('05','15'):
            legacy=module('audio_metrics');c=T/'ground_truth/source_labels';events=read(c/'audio_construction.json')['events']
            if N=='15':extra=[[row['time'] for row in read(c/'score_onsets.json')['entries']]]
            else:extra=[]
            score=legacy.evaluate(c/'music_clean.wav',M/'input/music_damaged.wav',sub/'restored_audio.wav',events,*extra)
            measures['restoration_audio']=score
            for f in score['hard_failures']:check('audio/'+f,False,f)
        elif N=='17':
            legacy=module('grade');measures['role_stems']=legacy.audio_grade(legacy.audio(sub/'voice_A.wav'),legacy.audio(sub/'voice_B.wav'))
        elif N=='06':
            legacy=module('score');doc=read(sub/'findings.json')
            jsonschema.validate(doc,read(M/'findings.schema.json'));pred={x['record_id']:x for x in doc['findings']};atoms=read(T/'ground_truth/source_labels/case1_gold.json')['atoms']
            matches=sum(legacy.match(pred.get(x['record_id'],{}),x['normalized']) for x in atoms);measures['fact_accuracy']=matches/len(atoms)
            check('factual_floor',matches/len(atoms)>=.8,{'matched':matches,'total':len(atoms)})
        elif N=='01':
            data=read(sub/'findings.json');jsonschema.validate(data,read(M/'submission.schema.json'));truth=read(T/'ground_truth/source_labels/answer_key.json')
            def event(k,x):return k,x['kind'],tuple(sorted(x['step_ids']))
            actual=Counter(event(r['recording'],x) for r in data['recordings'] for x in r['findings']); gold=Counter(event(k,x) for k,l in truth.items() for x in l)
            tp=sum((actual&gold).values());measures['event_f1']=2*tp/(sum(actual.values())+sum(gold.values()))
            check('training_duration',90<=media['training.mp4']['duration']<=150,media['training.mp4']['duration'])
            check('narration_alignment',abs(media['training.mp4']['duration']-media['narration.wav']['duration'])<=.35,'<=0.35 s')
        elif N=='03':
            settings = R['layers']['L1']['audio_events']
            measures['audio_events'] = evaluate_audio_events(
                read_candidate(sub/'audio_events.json'), read(M/'audio_events.schema.json'), M/settings['source'],
                T/'ground_truth/audio_events.reviewed.json', settings)
            if measures['audio_events']['state'] != 'measured':
                raise RuntimeError('Missing verified host audio source or reference')
            import fitz
            with fitz.open(sub/'match_report.pdf') as doc:text='\n'.join(p.get_text() for p in doc)
            measures['shot_appendix'] = score_appendix(text, read(T/'ground_truth/source_labels/upstream_shots.json'), contact_reference=read(T/'ground_truth/contact.reviewed.json'))
            measures['scoring_layers'] = {'L1_max': 82, 'L2_max': 18, 'contact_truth': 'available' if (T/'ground_truth/contact.reviewed.json').exists() else 'missing', 'contact_points': None, 'report_points': None}
            shots=re.findall(r'(?m)^\s*\d+\s*\|\s*\d+\s*\|[^\n]*',text);measures['searchable_shot_rows']=len(shots);measures['searchable_position_markers']=len(re.findall(r'POS\s+R\d+S\d+',text))
        elif N=='08':
            gold=read(T/'ground_truth/source_labels/bird_reference.json')['segments'];subs=read(sub/'segments.json')['segments'];measures['written_name_matches']=sum(any(x.get('segment')==g['segment'] and x.get('chinese_name') in [g['zh'],*g.get('aliases',[])] for x in subs) for g in gold)
            check('six_chapters',len(subs)==6,len(subs));check('natural_sound_window_per_chapter',all(any(w['end']-w['start']>=2 for w in x.get('original_sound_windows',[])) for x in subs),'Declared windows; audible sound is independently reviewed.')
        elif N in ('13','16'):
            import hashlib
            def video_packets(path):
                args=['ffprobe','-v','error','-select_streams','v:0','-show_packets','-show_entries','packet=data_hash','-show_data_hash','sha256','-of','csv=p=0',str(path)]
                raw=subprocess.run(args,capture_output=True,check=True,timeout=90).stdout
                hashes=re.findall(rb'SHA256:[0-9a-fA-F]{64}',raw)
                if not hashes:raise ValueError('Missing video packets')
                return hashlib.sha256(b'\n'.join(hashes)).hexdigest()
            candidate_hash=video_packets(sub/'subtitled.mkv')
            check('original_video_stream_copy',candidate_hash==video_packets(M/'input/source.mp4'),candidate_hash)
            info=probe(sub/'subtitled.mkv');check('two_subtitle_tracks',sum(s['codec_type']=='subtitle' for s in info['streams'])==2,info['streams'])
        if N in ('09','18'):
            measures['role_stems']=[str(p.relative_to(sub)) for p in sub.rglob('*.wav') if p.name not in R['required_outputs']]
            check('role_stems_delivered',bool(measures['role_stems']),measures['role_stems'])
        if N in ('10','20'):
            from scipy.io import wavfile
            import numpy as np
            ra,ad=wavfile.read(sub/'ad_track.wav');rb,bed=wavfile.read(sub/'ducked_base_track.wav');rc,mix=wavfile.read(sub/'mix.wav')
            check('aligned_mix_stems',ra==rb==rc and len(ad)==len(bed)==len(mix),[ra,rb,rc,len(ad),len(bed),len(mix)])
            check('audible_ad_stem',bool(np.any(ad)),float(np.max(np.abs(ad.astype(float)))))
        if N in ('12','19'):
            import numpy as np
            legacy=module('meeting_metrics')
            ass=legacy.read_cues(sub/'interview.ass');srt=legacy.read_cues(sub/'interview.srt');gold=read(T/'ground_truth/source_labels/words.json')
            agreement=legacy.subtitle_equivalence(ass,srt);check('ass_srt_equivalence',agreement>=.98,agreement)
            for fmt,cues in [('ass',ass),('srt',srt)]:
                boundaries=legacy.repeated_ass_boundaries(ass) if fmt=='srt' else None
                val=legacy.subtitle_metrics(cues,gold,boundaries);measures['meeting_'+fmt]=val
                for key,floor in dict(recall=.97,precision=.99,timing=.75,overlap=.90,overlap_duration_recall=.85,format=.95).items():
                    check(fmt+'/'+key,val[key]>=floor,val[key])
                check(fmt+'/role_coverage',all(v>=.95 for v in val['speaker_recall'].values()),val['speaker_recall'])
            def pcm(p):
                args=['ffmpeg','-nostdin','-v','error','-i',str(p),'-vn','-ac','1','-ar','8000','-f','s16le','-']
                return np.frombuffer(subprocess.run(args,check=True,capture_output=True,timeout=120).stdout,dtype='<i2')
            # Diagnostic only: local zero-lag reference, preserve private legacy alignment tolerance.
            a,b=pcm(M/'input/source.mp4'),pcm(sub/'preview.mp4');ln=min(len(a),len(b));corr=float(np.corrcoef(a[:ln],b[:ln])[0,1]);measures['zero_lag_audio_corr']=corr if math.isfinite(corr) else None
    except (KeyError, TypeError, ValueError) as e:errors.append(type(e).__name__+': '+str(e)[:400])
    except jsonschema.ValidationError as e:check('input_schema',False,e.message[:400])
    except Exception as e:errors.append(type(e).__name__+': '+str(e)[:400])
    return finish(checks,measures,errors)
def finish(checks,measures,errors):
    failure=any(not c['passed'] for c in checks)
    status='evaluation_error' if errors else 'hard_gate_failed' if failure else 'held' if R['admission_state']=='held' else 'pending_content_review'
    return dict(task_id=R['task_id'],status=status,passed=False if failure else None,score=None,hard_checks=checks,objective_metrics=measures,evaluation_errors=errors,formal_eligible=False,unresolved=R['remaining_evidence'])


def score_automatic(sub, result, observations, extras, work):
    truth = source_bound_review(M / "match.mp4", read(T / "ground_truth/contact.reviewed.json"))
    detail = review_points(truth, extras["sports_review"])
    objective = result["objective_metrics"]
    objective["scoring_layers"].update(
        contact_points=detail["contact"],
        report_points=sum(detail.values()) - detail["contact"],
        details=detail,
    )
    score = .9 * (objective["shot_appendix"]["points"] + sum(detail.values()))
    score += objective["audio_events"]["points"]
    return dict(result, status="completed", score=score, unresolved=[])
