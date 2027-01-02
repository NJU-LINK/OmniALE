"""Host-side evaluator for a sealed output directory. Replays only in offline Docker."""
import argparse, importlib.util, json, math, re, subprocess, sys, tempfile, wave
import os
sys.dont_write_bytecode = True
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
from collections import Counter
from pathlib import Path
import jsonschema
from binary_review import aggregate, read_checklist, total_score
P=Path(__file__).resolve().parents[1]
T=P/'tests'
from material_root import resolve as resolve_materials
M=resolve_materials(P)
R=json.loads((T/'legacy_rubric.json').read_text())
N=R['case_number']
def read(p):return json.loads(p.read_text(encoding='utf-8-sig'))
def module(name):
    spec=importlib.util.spec_from_file_location(name,T/'legacy'/(name+'.py'))
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod);return mod
def probe(p):
    args=['ffprobe','-v','error','-show_entries','stream=codec_type,codec_name,channels,width,height,sample_rate,nb_frames,avg_frame_rate,pix_fmt:format=duration','-of','json',str(p)]
    return json.loads(subprocess.run(args,capture_output=True,timeout=45,check=True).stdout)
def inspect(sub):
    checks=[]; media={}; measures={}; errors=[]
    def check(k,ok,detail):checks.append(dict(id=k,passed=bool(ok),detail=detail))
    if not sub.is_dir() or sub.is_symlink():
        check('submission_directory',False,'Expected a regular submission directory.')
        return finish(checks,measures,errors)
    links=[str(p.relative_to(sub)) for p in sub.rglob('*') if p.is_symlink() or (not p.is_file() and not p.is_dir())]
    check('regular_files',not links,links)
    if links:return finish(checks,measures,errors)
    # Parse subtitle formats independently before inspecting the joint artifacts.
    # One usable format earns only its own 40 points, even if no preview exists.
    try:
        legacy = module('meeting_metrics')
        from subtitle_delivery import objective_points, scoreable_cues, validate_alignment
        issues = {'ass': [], 'srt': [], 'alignment': []}
        measures['subtitle_issues'] = issues

        def parse(fmt):
            path = sub/('interview.' + fmt)
            if not path.is_file():
                issues[fmt].append('Missing ' + path.name)
                return []
            try:
                return legacy.read_cues(path, issues[fmt])
            except (ValueError, OverflowError) as exc:
                issues[fmt].append(str(exc))
                return []

        edit_boundaries = read(M/'input/edit_boundaries.json')
        ass, srt = scoreable_cues(parse('ass'), parse('srt'), edit_boundaries, issues)
        check('subtitle_usable', bool(ass or srt), {'ass': len(ass), 'srt': len(srt)})
        if not ass and not srt:
            return finish(checks, measures, errors)
        measures['subtitle_usable_fraction'] = {
            fmt: len(cues) / max(1, len(cues) + len(issues[fmt]))
            for fmt, cues in (('ass', ass), ('srt', srt))
        }
        gold = read(T/'ground_truth/words.json')
        for fmt, cues in [('ass', ass), ('srt', srt)]:
            boundaries = legacy.repeated_ass_boundaries(ass) if fmt == 'srt' else None
            measures['meeting_'+fmt] = legacy.subtitle_metrics(cues, gold, boundaries)
        if not ass or not srt:
            measures.update(single_usable_format='ass' if ass else 'srt', preview_verified=False,
                            alignment_valid_fraction=0., ass_srt_equivalence=0.)
            measures['caption_objective_points'] = objective_points(measures)
            return finish(checks, measures, errors)
    except Exception as exc:
        errors.append(type(exc).__name__ + ': ' + str(exc)[:400])
        return finish(checks, measures, errors)
    for name in R['required_outputs']:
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
        except (subprocess.TimeoutExpired, PermissionError, FileNotFoundError) as exc:
            errors.append(f'{name}: {type(exc).__name__}: {exc}')
            return finish(checks,measures,errors)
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
        event_validator = None
        if schema.is_file():
            for name,rules in read(schema).get('file_schemas',{}).items():
                if (sub/name).is_file() and isinstance(rules,dict) and 'type' in rules:
                    if N in ('12','19') and name == 'alignment.json':
                        events_schema = dict(rules['properties']['events'])
                        event_validator = jsonschema.Draft202012Validator(events_schema.pop('items'))
                        rules = {**rules, 'properties': {**rules['properties'], 'events': events_schema}}
                    try:jsonschema.validate(read(sub/name),rules)
                    except jsonschema.ValidationError as e:check(name+'/schema',False,e.message[:500])
                    else:check(name+'/schema',True,'Published JSON schema')
        if not all(c['passed'] for c in checks):return finish(checks,measures,errors)
        if N=='04':
            adapter=module('evaluate_mix');tech=adapter.evaluate(sub);result=adapter.result_for(tech);measures['anonymization']=result
            for c in tech['checks']:check('privacy/'+c['id'],c['passed'],str(c.get('detail',''))[:400])
        elif N in ('05','15'):
            legacy=module('audio_metrics');c=T/'ground_truth';events=read(c/'audio_construction.json')['events']
            if N=='15':extra=[[row['time'] for row in read(c/'score_onsets.json')['entries']]]
            else:extra=[]
            score=legacy.evaluate(c/'music_clean.wav',M/'input/music_damaged.wav',sub/'restored_audio.wav',events,*extra)
            measures['restoration_audio']=score
            for f in score['hard_failures']:check('audio/'+f,False,f)
        elif N=='17':
            legacy=module('grade');measures['role_stems']=legacy.audio_grade(legacy.audio(sub/'voice_A.wav'),legacy.audio(sub/'voice_B.wav'))
        elif N=='06':
            legacy=module('score');doc=read(sub/'findings.json')
            jsonschema.validate(doc,read(M/'findings.schema.json'));pred={x['record_id']:x for x in doc['findings']};atoms=read(T/'ground_truth/case1_gold.json')['atoms']
            matches=sum(legacy.match(pred.get(x['record_id'],{}),x['normalized']) for x in atoms);measures['fact_accuracy']=matches/len(atoms)
            check('factual_floor',matches/len(atoms)>=.8,{'matched':matches,'total':len(atoms)})
        elif N=='01':
            data=read(sub/'findings.json');jsonschema.validate(data,read(M/'submission.schema.json'));truth=read(T/'ground_truth/answer_key.json')
            def event(k,x):return k,x['kind'],tuple(sorted(x['step_ids']))
            actual=Counter(event(r['recording'],x) for r in data['recordings'] for x in r['findings']); gold=Counter(event(k,x) for k,l in truth.items() for x in l)
            tp=sum((actual&gold).values());measures['event_f1']=2*tp/(sum(actual.values())+sum(gold.values()))
            check('training_duration',90<=media['training.mp4']['duration']<=150,media['training.mp4']['duration'])
            check('narration_alignment',abs(media['training.mp4']['duration']-media['narration.wav']['duration'])<=.35,'<=0.35 s')
        elif N=='03':
            import fitz
            with fitz.open(sub/'match_report.pdf') as doc:text='\n'.join(p.get_text() for p in doc)
            shots=re.findall(r'(?m)^\s*\d+\s*\|\s*\d+\s*\|[^\n]*',text);measures['searchable_shot_rows']=len(shots);measures['searchable_position_markers']=len(re.findall(r'POS\s+R\d+S\d+',text))
        elif N=='08':
            gold=read(T/'ground_truth/bird_reference.json')['segments'];subs=read(sub/'segments.json')['segments'];measures['written_name_matches']=sum(any(x.get('segment')==g['segment'] and x.get('chinese_name') in [g['zh'],*g.get('aliases',[])] for x in subs) for g in gold)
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
            manifest = read(sub/'alignment.json')
            validate_alignment(manifest, ass, srt, edit_boundaries, issues['alignment'], event_validator)
            event_count = len(manifest['events'])
            measures['alignment_valid_fraction'] = 1 - len(issues['alignment']) / event_count
            measures['ass_srt_equivalence'] = legacy.subtitle_equivalence(ass, srt)
            def pcm(p):
                args=['ffmpeg','-nostdin','-v','error','-i',str(p),'-vn','-ac','1','-ar','8000','-f','s16le','-']
                return np.frombuffer(subprocess.run(args,check=True,capture_output=True,timeout=120).stdout,dtype='<i2')
            # Diagnostic only: local zero-lag reference, preserve private legacy alignment tolerance.
            a = pcm(M/'input/source.mp4')
            try:
                b = pcm(sub/'preview.mp4')
            except subprocess.CalledProcessError:
                check('source_audio_present', False, 'Undecodable submitted preview audio')
                return finish(checks, measures, errors)
            ln = min(len(a), len(b))
            corr = float(np.corrcoef(a[:ln], b[:ln])[0,1]) if ln > 1 else math.nan
            measures['zero_lag_audio_corr'] = corr if math.isfinite(corr) else None
            check('source_audio_present',bool(np.any(b)) and math.isfinite(corr) and corr>=.98,
                  measures['zero_lag_audio_corr'])
            source_v=next(s for s in probe(M/'input/source.mp4')['streams'] if s['codec_type']=='video')
            output_v=next(s for s in media['preview.mp4']['streams'] if s['codec_type']=='video')
            audio=[s for s in media['preview.mp4']['streams'] if s['codec_type']=='audio']
            check('preview_media_contract',output_v['codec_name']=='h264' and output_v.get('pix_fmt')=='yuv420p'
                  and all(output_v.get(k)==source_v.get(k) for k in ('width','height','avg_frame_rate','nb_frames'))
                  and len(audio)==1 and audio[0]['codec_name']=='aac' and audio[0]['sample_rate']=='48000'
                  and audio[0]['channels']==2, 'Source video specifications and 48 kHz stereo AAC')
            measures['caption_objective_points']=objective_points(measures)
            if not all(row['passed'] for row in checks):
                return finish(checks, measures, errors)
            import rebuild_delivery as render

            def verify(out):
                rebuilt = out/'preview.mp4'
                try:
                    picture = render.matching_picture(rebuilt, sub/'preview.mp4')
                    sound = picture and bool(np.array_equal(pcm(rebuilt), b))
                except subprocess.CalledProcessError:
                    return False, 'Rebuilt preview could not be decoded'
                return bool(picture and sound), dict(picture_match=picture, pcm_equal=sound)

            rebuilt, message = render.replay(sub, M, ('preview.mp4',), verify)
            check('offline_reconstruction', rebuilt, message)
            measures['preview_verified'] = bool(rebuilt)

    except (KeyError, TypeError, ValueError) as e:errors.append(type(e).__name__+': '+str(e)[:400])
    except jsonschema.ValidationError as e:check('input_schema',False,e.message[:400])
    except Exception as e:errors.append(type(e).__name__+': '+str(e)[:400])
    return finish(checks,measures,errors)
def finish(checks,measures,errors):
    failure=any(not c['passed'] for c in checks)
    status='hard_gate_failed' if failure else 'evaluation_error' if errors else 'held' if R['admission_state']=='held' else 'pending_content_review'
    return dict(task_id=R['task_id'],status=status,passed=False if failure else None,score=None,hard_checks=checks,objective_metrics=measures,evaluation_errors=errors,formal_eligible=False,unresolved=R['remaining_evidence'])
def certify(sub,result):
    """Finalize only a host-owned, independently adjudicated result of a frozen rubric."""
    import hashlib,tomllib
    if result['passed'] is False or result['evaluation_errors'] or R['admission_state']=='held':return result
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
