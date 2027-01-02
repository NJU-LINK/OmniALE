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
R=json.loads((T/'legacy_rubric.json').read_text())
N=R.get('scoring_family',R['case_number'])
def read(p):return json.loads(p.read_text(encoding='utf-8-sig'))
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
        if not {'audio', 'video'} <= kinds or float(description['format']['duration']) < R['layers']['L1']['audio_events']['window_s'][1]:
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
        elif N=='14':
            import os,shutil
            python=os.environ.get('OMNIALE_PIANO_PYTHON') or shutil.which('python3') or sys.executable
            local=Path(__import__('os').environ.get('OMNIALE_PIANO_PYTHON',sys.executable))
            if local.is_file() and not os.environ.get('OMNIALE_PIANO_PYTHON'):python=str(local)
            with tempfile.TemporaryDirectory() as td:
                out=Path(td)/'grade.json';subprocess.run([python,str(T/'legacy/grade.py'),str(sub),'--truth',str(T/'ground_truth/source_labels/notes.json'),'--output',str(out)],check=True,timeout=250,capture_output=True)
                d=read(out);measures['piano_v1']={k:d[k] for k in ['automatic_score','automatic_max','metrics','errors','points','rubric_version']}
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
            import hashlib
            truth = read(T/'ground_truth/contact.reviewed.json')
            labels_file = T/'ground_truth/source_labels/upstream_shots.json'
            with labels_file.open('rb') as stream:
                if hashlib.file_digest(stream,'sha256').hexdigest()!=truth['upstream_labels_sha256']:
                    raise RuntimeError('Upstream shot digest mismatch')
            if truth['source_sha256']!=read(T/'ground_truth/audio_events.reviewed.json')['source_sha256']:
                raise RuntimeError('Contact and audio source mismatch')
            measures['audio_events'] = evaluate_audio_events(
                read_candidate(sub/'audio_events.json'), read(M/'audio_events.schema.json'), M/settings['source'],
                T/'ground_truth/audio_events.reviewed.json', settings)
            if measures['audio_events']['state'] != 'measured':
                raise RuntimeError('Missing verified host audio source or reference')
            import fitz
            with fitz.open(sub/'match_report.pdf') as doc:text='\n'.join(p.get_text() for p in doc)
            measures['shot_appendix'] = score_appendix(text, read(T/'ground_truth/source_labels/upstream_shots.json'), contact_reference=truth)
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
    status='hard_gate_failed' if failure else 'evaluation_error' if errors else 'held' if R['admission_state']=='held' else 'pending_content_review'
    return dict(task_id=R['task_id'],status=status,passed=False if failure else None,score=None,hard_checks=checks,objective_metrics=measures,evaluation_errors=errors,formal_eligible=False,unresolved=R['remaining_evidence'])
def certify(sub,result,review_path=None):
    """Finalize only a host-owned, independently adjudicated result of a frozen rubric."""
    import hashlib,tomllib
    if result.get('objective_metrics',{}).get('audio_events',{}).get('state')!='measured':return result
    if result['passed'] is False or result['evaluation_errors'] or R['admission_state']=='held':return result
    def digest_file(p):
        with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
    items={p.relative_to(sub).as_posix():digest_file(p) for p in sorted(sub.rglob('*')) if p.is_file()}
    submission_sha=hashlib.sha256(json.dumps(items,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    manifest=P/'environment/materials-manifest.json'
    path=review_path if review_path is not None else T/'ground_truth/certified_runs'/(submission_sha+'.json')
    if not path.is_file():return result
    if review_path is not None:
        import runpy
        try:
            d=runpy.run_path(str(P/'organizer/review_submission.py'))['external_receipt'](path,sub)
        except (ValueError,KeyError,OSError) as exc:
            result.update(status='infrastructure_error',score=None,passed=None,unresolved=[],
                          infrastructure_error_reason='Automatic review receipt rejected: '+str(exc)[:300])
            return result
    else:
        d=read(path)
    if d.get('task_id')!=R['task_id'] or d.get('submission_sha256')!=submission_sha or d.get('rubric_sha256')!=digest_file(T/'legacy_rubric.json') or d.get('evaluator_sha256')!=digest_file(Path(__file__)) or d.get('materials_manifest_sha256')!=digest_file(manifest):return result
    gates=R['decision_conditions'];observed=d.get('observations',{})
    keys={x['id'] for x in gates}
    signers=d.get('reviewers',{})
    if not isinstance(signers.get('A'),str) or not isinstance(signers.get('B'),str) or not signers['A'].strip() or not signers['B'].strip() or signers['A'].strip()==signers['B'].strip():return result
    checklist_path = T/'judge_prompts/checklist.json'
    if d.get('checklist_sha256') != digest_file(checklist_path):
        return result
    checklist = read_checklist(checklist_path)
    try:
        binary = aggregate(checklist, d.get('binary_observations', {}))
    except ValueError as exc:
        result['evaluation_errors'].append(str(exc))
        result['status'] = 'evaluation_error'
        return result
    result['judge_results'] = binary
    if not binary['complete']:
        return result
    binary_gates = binary['gates']
    if 'component_scores' in d or 'total_score' in d:
        return result
    derived_keys = {'total_score'} | {
        '05': {'picture_points', 'audio_points'},
        '06': {'fact_accuracy', 'evidence_grounding', 'browser_acceptance'},
        '15': {'picture_points', 'audio_points'},
    }.get(N, set())
    wanted = keys - binary_gates.keys() - derived_keys
    if not isinstance(observed, dict) or set(observed) != wanted:
        return result
    values = {}
    for cond in gates:
        key = cond['id']
        if key not in wanted:
            continue
        row = observed[key]
        if not isinstance(row, dict) or not isinstance(row.get('evidence'),str) or not row['evidence'].strip():
            return result
        value = row.get('value')
        if cond['op']=='verified':
            if type(value) is not bool:
                return result
        elif type(value) not in (float,int) or not math.isfinite(value):
            return result
        values[key] = value
    derived = dict(values)
    try:
        if N == '03':
            gold_file = T/'ground_truth/contact.reviewed.json'
            gold = source_bound_review(M/'match.mp4', read(gold_file) if gold_file.exists() else None)
            l2 = review_points(gold, d.get('sports_review'))
            result['objective_metrics']['scoring_layers'].update(contact_points=l2['contact'], report_points=sum(l2.values())-l2['contact'], details=l2)
            score = .9 * (result['objective_metrics']['shot_appendix']['points'] + sum(l2.values()))
            score += result['objective_metrics']['audio_events']['points']
        elif N=='01':
            sound = {key: dict(value=value) for key,value in binary_gates.items()}
            score = score_cooking_review(result, d, sound)
        else:
            objective = d.get('objective_measurements', {})
            if not isinstance(objective, dict):
                raise ValueError('Objective measurements must be a mapping.')
            if N in ('09','18'):
                previous = read(T/'source_contract/rules.json')
                objective = {**objective, 'rubric_maxima': {k:v['maximum'] for k,v in previous['subcriteria'].items()}}
            score = total_score(N, result['objective_metrics'], binary, objective, derived)
    except (ValueError, KeyError, ZeroDivisionError) as exc:
        result['unresolved'] = [str(exc)]
        return result
    if score is None or not math.isfinite(score) or not -.000001<=score<=100.000001:
        return result
    score = min(100.0,max(0.0,score))
    derived.update(binary_gates, total_score=score)
    passed = not binary['critical_failures'] and all(
        derived[c['id']] is True if c['op']=='verified' else derived[c['id']] >= c['minimum']
        for c in gates)
    if N == '01' and not result['objective_metrics']['step260_review_windows']:
        passed = False
    result.update(score=score,passed=bool(passed),status='completed',formal_eligible=True,certified_run=str(path.resolve()) if review_path is not None else str(path.relative_to(P)),unresolved=[])
    return result

if __name__=='__main__':
    cli=argparse.ArgumentParser();cli.add_argument('submission',type=Path);cli.add_argument('--output',type=Path,default=Path('eval_result.json'));cli.add_argument('--certified-review',type=Path,help='External host review; never inside submission or frozen GT');args=cli.parse_args()
    if args.output.resolve().is_relative_to(args.submission.resolve()):cli.error('Output report must be external to the submitted files')
    r=certify(args.submission,inspect(args.submission),args.certified_review);args.output.parent.mkdir(exist_ok=True,parents=True);args.output.write_text(json.dumps(r,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
