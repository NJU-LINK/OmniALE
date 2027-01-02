"""Host-side evaluator for a sealed output directory. Does not execute submitted code."""
import argparse, importlib.util, json, math, re, subprocess, sys, tempfile, wave
import os
sys.dont_write_bytecode = True
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
from collections import Counter
from pathlib import Path
import jsonschema
from binary_review import aggregate, read_checklist, total_score
from audio_events import evaluate as evaluate_audio_events, read_candidate
P=Path(__file__).resolve().parents[1]
T=P/'tests'
M=P/'environment/materials'
R=json.loads((T/'legacy_rubric.json').read_text())
N=R['case_number']
def read(p):return json.loads(p.read_text(encoding='utf-8-sig'))
def module(name):
    spec=importlib.util.spec_from_file_location(name,T/'legacy'/(name+'.py'))
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod);return mod
def probe(p):
    args=['ffprobe','-v','error','-show_entries','stream=codec_type,codec_name,channels,width,height,sample_rate,nb_frames,avg_frame_rate,pix_fmt:format=duration','-of','json',str(p)]
    return json.loads(subprocess.run(args,capture_output=True,timeout=45,check=True).stdout)
def filter_windows(recordings, durations, output_duration):
    """Keep only usable windows for both host extraction and evidence scoring."""
    issued, usable = set(), set()
    invalid = []
    for row in recordings:
        recording = row['recording']
        for j, finding in enumerate(row['findings'], 1):
            key = recording, finding['kind'], tuple(sorted(finding['step_ids']))
            issued.add(key)
            valid = []
            for k, evidence in enumerate(finding['evidence'], 1):
                start, end = evidence['source_seconds']
                left, right = evidence['output_seconds']
                if (0 <= start < end <= durations[recording] and 2 <= end - start <= 20
                        and 0 <= left < right <= output_duration
                        and abs((end-start) - (right-left)) <= .35):
                    valid.append(evidence)
                    usable.add(key)
                else:
                    invalid.append(dict(recording=recording, finding=j, window=k))
            finding['evidence'] = valid
    criteria = {('A', 'technique', (275,)): '01-other_source_evidence-A-275',
                ('A', 'order', (280, 285)): '01-other_source_evidence-A-order',
                ('B', 'omission', (267,)): '01-other_source_evidence-B-267'}
    return invalid, sorted(criteria[k] for k in issued - usable if k in criteria)


def inspect(sub):
    checks=[]; media={}; measures={}; errors=[]
    try:
        from source_metadata import source_durations
        source_duration = source_durations(M, probe)
    except Exception as exc:
        errors.append(type(exc).__name__ + ': ' + str(exc)[:600])
        return finish(checks, measures, errors)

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
            data = read(sub/'findings.json')
            schema = read(M/'submission.schema.json')
            # Shape is required; bounds are evaluated for each window below.
            record = schema['properties']['recordings']['items']['properties']
            evidence_schema = record['findings']['items']['properties']['evidence']['items']
            for field in ('source_seconds', 'output_seconds'):
                evidence_schema['properties'][field]['items'].pop('minimum', None)
            jsonschema.validate(data, schema)
            truth = read(T/'ground_truth/source_labels/answer_key.json')
            def event(recording, finding):
                return recording, finding['kind'], tuple(sorted(finding['step_ids']))
            recordings = data['recordings']
            ids = [row['recording'] for row in recordings]
            check('unique_recordings', sorted(ids) == ['A', 'B', 'C'], ids)
            check('recording_conclusions', all(
                (row['status'] == 'issues_found') == bool(row['findings'])
                for row in recordings), 'Each recording conclusion must agree with its findings.')
            actual = Counter(event(row['recording'], f) for row in recordings for f in row['findings'])
            gold = Counter(event(k, f) for k, items in truth.items() for f in items)
            tp = sum((actual & gold).values())
            measures['event_f1'] = 2 * tp / (sum(actual.values()) + sum(gold.values()))
            import numpy as np
            training = media['training.mp4']
            video = next(s for s in training['streams'] if s['codec_type']=='video')
            audio = [s for s in training['streams'] if s['codec_type']=='audio']
            stem = next(s for s in media['narration.wav']['streams'] if s['codec_type']=='audio')
            check('training_format', video['codec_name']=='h264' and video['pix_fmt']=='yuv420p'
                  and video['width']>=640 and video['height']>=360
                  and video['width']*9==video['height']*16
                  and len(audio)==1 and audio[0]['codec_name']=='aac',training['types'])
            check('narration_format',stem['codec_name'].startswith('pcm_') and stem['sample_rate'] in
                  ('44100','48000'),stem['codec_name'])
            for name in ('training.mp4','narration.wav'):
                args=['ffmpeg','-nostdin','-v','error','-i',str(sub/name),'-map','0:a:0',
                      '-ac','1','-ar','8000','-f','s16le','-']
                raw=subprocess.run(args,capture_output=True,check=True,timeout=120).stdout
                check(name+'/audible',bool(np.any(np.abs(np.frombuffer(raw,'<i2').astype(int))>3)), 'Decoded audio')
            output_duration = training['duration']
            invalid, blocked = filter_windows(recordings, source_duration, output_duration)
            measures['invalid_evidence_windows'] = invalid
            measures['unavailable_evidence_criteria'] = blocked
            reference = next(f for f in truth['B'] if f.get('id') == '01-B-260')
            step_start, step_end = reference['step_interval_seconds']
            evidence = [e for row in recordings for f in row['findings']
                        if event(row['recording'], f) == ('B', 'technique', (260,))
                        for e in f['evidence']]
            valid = [e for e in evidence if all(e.get(k, '').strip() for k in ('audio_observation','visual_observation'))
                     and min(e['source_seconds'][1], step_end) > max(e['source_seconds'][0], step_start)]
            # A valid delivery can still receive a score for its other work when this content gate fails.
            measures['step260_review_windows'] = valid
            measures['step260_content_verification'] = 'pending' if valid else 'missing_required_evidence'
            settings = R['layers']['L1']['audio_events']
            measures['audio_events'] = evaluate_audio_events(
                read_candidate(sub/'audio_events.json'), read(M/'audio_events.schema.json'), M/settings['source'],
                T/'ground_truth/audio_events.reviewed.json', settings)
            if measures['audio_events']['state'] != 'measured':
                raise RuntimeError('Missing verified host audio source or reference')
            check('training_duration',90<=output_duration<=150,output_duration)
            check('narration_alignment',abs(output_duration-media['narration.wav']['duration'])<=.35,
                  '<=0.35 s')
        elif N=='03':
            import fitz
            with fitz.open(sub/'match_report.pdf') as doc:text='\n'.join(p.get_text() for p in doc)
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
def score_cooking_review(result, review, observed):
    """Compute the agreed case-01 score from independent, bounded component awards."""
    groups = result['judge_results']['groups']
    maximum = R['certified_component_maxima']
    if groups.keys() != maximum.keys() or any(
        abs(row['maximum'] - maximum[key]) > 1e-8 for key, row in groups.items()
    ):
        return None
    scores = {key:component['awarded'] for key,component in groups.items()}
    metrics = result['objective_metrics']
    core = bool(metrics['step260_review_windows']) and all(
        observed[k]['value'] for k in ('01-260-source-sound', '01-260-source-attribution'))
    clip = core and observed['01-260-output-reproduction']['value']
    metrics['step260_content_verification'] = ('verified' if core else 'not_verified'
        if metrics['step260_review_windows'] else 'missing_required_evidence')
    evidence = scores['other_source_evidence'] + (6.25 if clip else 0)
    # A positive judgment cannot restore an unavailable source window.
    if metrics.get('unavailable_evidence_criteria'):
        answers = result['judge_results']['answers']
        for item in read(T/'judge_prompts/checklist.json')['items']:
            if item['id'] in metrics['unavailable_evidence_criteria'] and answers[item['id']]['value']:
                evidence -= item['weight']
    observation = scores['other_observation_and_correction']
    observation += scores['step260_standard'] + scores['step260_remedy'] + (1.5 if core else 0)
    if not observed['01-260-narration']['value']:
        passed_teaching = scores['quality_mandarin_other_events']
    else:
        passed_teaching = scores['quality_mandarin_other_events'] + scores['quality_mandarin_step260']
    quality = (scores['quality_visual'] + passed_teaching + scores['quality_sync']
               + scores['quality_mix'] + scores['quality_edit'])
    content = 45 * metrics['event_f1'] + evidence + observation
    metrics['original_content_85'] = content
    audio = metrics['audio_events']
    content = 75 * (content / 85) + audio['points']
    metrics['content_85'] = content
    metrics['quality_15'] = quality
    metrics['step260_awards'] = {'source_evidence': 6.25 if clip else 0,
                                'observation': 1.5 if core else 0}
    metrics['score_formula'] = 'content_85 + quality_15'
    return content + quality

def certify(sub,result):
    """Finalize only a host-owned, independently adjudicated result of a frozen rubric."""
    import hashlib,tomllib
    if result.get('objective_metrics', {}).get('audio_events', {}).get('state') != 'measured':
        return result
    if any(not check['passed'] for check in result['hard_checks']) or result['evaluation_errors'] or R['admission_state']=='held':return result
    def digest_file(p):
        with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
    items={p.relative_to(sub).as_posix():digest_file(p) for p in sorted(sub.rglob('*')) if p.is_file()}
    submission_sha=hashlib.sha256(json.dumps(items,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    manifest=P/'environment/materials-manifest.json'
    path=T/'ground_truth/certified_runs'/(submission_sha+'.json')
    if not path.is_file():return result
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
        if N=='01':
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
    result.update(score=score,passed=bool(passed),status='completed',formal_eligible=True,certified_run=str(path.relative_to(P)),unresolved=[])
    return result

if __name__=='__main__':
    cli=argparse.ArgumentParser();cli.add_argument('submission',type=Path);cli.add_argument('--output',type=Path,default=Path('eval_result.json'));args=cli.parse_args()
    if args.output.resolve().is_relative_to(args.submission.resolve()):cli.error('Output report must be external to the submitted files')
    r=inspect(args.submission);args.output.parent.mkdir(exist_ok=True,parents=True);args.output.write_text(json.dumps(r,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
