"""Host-side evaluator for a sealed output directory. Replays a delivery only inside Docker."""
import argparse, importlib.util, json, math, subprocess, sys
import os
sys.dont_write_bytecode = True
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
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
def assess_preview(sub, ass, recipe, metrics, record):
    import numpy as np
    import rebuild_delivery as render

    def pcm(path):
        args = ['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-i', str(path),
                '-map', '0:a:0', '-t', '151', '-ac', '1', '-ar', '8000', '-f', 's16le', '-']
        return np.frombuffer(subprocess.run(args, check=True, capture_output=True,
                                            timeout=90).stdout, dtype='<i2')

    source, preview = M/'input/source.mp4', sub/'preview.mp4'
    if not preview.is_file() or not preview.stat().st_size:
        record('preview_media_contract', False, 'Missing preview.mp4')
        return False
    source_v = next(s for s in probe(source)['streams'] if s['codec_type'] == 'video')
    count = int(source_v['nb_frames'])

    def contract(path):
        try:
            info = probe(path)
            video = [s for s in info['streams'] if s['codec_type'] == 'video']
            audio = [s for s in info['streams'] if s['codec_type'] == 'audio']
            return (len(video) == 1 and video[0]['codec_name'] == 'h264'
                    and video[0].get('pix_fmt') == 'yuv420p'
                    and all(video[0].get(k) == source_v[k]
                            for k in ('width', 'height', 'avg_frame_rate', 'nb_frames'))
                    and len(audio) == 1 and audio[0]['codec_name'] == 'aac'
                    and audio[0]['sample_rate'] == '48000' and audio[0]['channels'] == 2
                    and abs(float(info['format']['duration']) - count/25) <= .08)
        except (KeyError, ValueError, subprocess.CalledProcessError):
            return False

    if not record('preview_media_contract', contract(preview), 'H.264, source timing, stereo AAC'):
        return False
    sound = pcm(source)
    try:
        audio = pcm(preview)
        candidate = render.frames(preview, count=count)
    except subprocess.CalledProcessError:
        record('preview_decode', False, 'Invalid video or audio stream')
        return False
    n = min(len(audio), len(sound))
    corr = (float(np.corrcoef(sound[:n], audio[:n])[0,1])
            if n and np.std(audio[:n]) and np.std(sound[:n]) else None)
    metrics['zero_lag_audio_corr'] = corr
    matched = record('source_audio_present', corr is not None and corr >= .98
                     and abs(len(audio)-len(sound)) <= 640, corr)
    if not ass:
        record('ass_burn_in', False, 'No usable ASS events')
        return False
    clean = render.frames(source, count=count)
    if len(clean) != count:
        raise RuntimeError('Organizer source frame count mismatch')
    try:
        expected = render.frames(source, ass=sub/'interview.ass', count=count)
    except subprocess.CalledProcessError as exc:
        if b'No such filter' in exc.stderr:
            raise RuntimeError('Host FFmpeg lacks libass') from exc
        record('ass_burn_in', False, 'Delivered ASS could not be rendered')
        return False
    evidence = render.preview_evidence(clean, expected, candidate, ass)
    metrics['preview_comparison'] = evidence
    picture = record('source_picture', evidence['source_picture'], evidence)
    burned = record('ass_burn_in', evidence['burn_in'], evidence.get('burn_coverage'))
    if not (matched and picture and burned and recipe):
        return False

    def verify(out):
        path = out/'preview.mp4'
        if not contract(path):
            return False, 'Rebuilt media contract mismatch'
        try:
            rebuilt = render.frames(path, count=count)
            audio_equal = np.array_equal(pcm(path), audio)
        except subprocess.CalledProcessError:
            return False, 'Rebuilt preview could not be decoded'
        similarity = render.picture_correlation(rebuilt, candidate)
        replayed = render.preview_evidence(clean, expected, rebuilt, ass)
        detail = dict(picture_correlation=similarity, pcm_equal=audio_equal, preview=replayed)
        return (similarity is not None and similarity >= .99 and audio_equal
                and replayed['source_picture'] and replayed['burn_in']), detail

    return record('offline_reconstruction', *render.replay(sub, M, ('preview.mp4',), verify))


def inspect(sub):
    from subtitle_delivery import (objective_points, reference_alignment_coverage,
                                   scoreable_cues, validate_alignment)
    checks, measures, errors = [], {'delivery_checks': []}, []

    def record(key, ok, detail):
        measures['delivery_checks'].append(dict(id=key, passed=bool(ok), detail=detail))
        return bool(ok)

    if not sub.is_dir() or sub.is_symlink():
        checks.append(dict(id='submission_directory', passed=False, detail='Expected a regular directory'))
        return finish(checks, measures, errors)
    links = [str(p.relative_to(sub)) for p in sub.rglob('*')
             if p.is_symlink() or (not p.is_file() and not p.is_dir())]
    checks.append(dict(id='regular_files', passed=not links, detail=links))
    if links:
        return finish(checks, measures, errors)
    try:
        legacy = module('meeting_metrics')
        issues = {'ass': [], 'srt': [], 'alignment': []}
        measures['subtitle_issues'] = issues

        def parse(fmt):
            path = sub/('interview.' + fmt)
            if not path.is_file():
                issues[fmt].append('Missing '+path.name)
                return []
            try:
                return legacy.read_cues(path, issues[fmt])
            except (ValueError, OverflowError) as exc:
                issues[fmt].append(str(exc))
                return []

        boundaries = read(M/'input/edit_boundaries.json')
        ass, srt = scoreable_cues(parse('ass'), parse('srt'), boundaries, issues)
        checks.append(dict(id='subtitle_usable', passed=bool(ass or srt),
                           detail={'ass': len(ass), 'srt': len(srt)}))
        if not ass and not srt:
            return finish(checks, measures, errors)
        schemas = read(M/'submission_schema.json')['file_schemas']
        event_schema = schemas['alignment.json']['properties']['events']['items']
        validator = jsonschema.Draft202012Validator(event_schema)

        def document(name):
            path = sub/name
            if not path.is_file():
                record(name+'/schema', False, 'Missing document')
                return {}
            try:
                value = read(path)
                if name == 'alignment.json':
                    # Validate each event separately so malformed rows only lose their own links.
                    rows = value.get('events') if isinstance(value, dict) else None
                    if not isinstance(rows, list) or not rows:
                        raise ValueError('Expected a nonempty events array')
                else:
                    jsonschema.validate(value, schemas[name])
            except (ValueError, jsonschema.ValidationError) as exc:
                record(name+'/schema', False, str(exc)[:300])
                return {}
            record(name+'/schema', True, 'Valid document structure')
            return value

        manifest = document('alignment.json')
        events = (validate_alignment(manifest, ass, srt, boundaries, issues['alignment'], validator)
                  if manifest and ass and srt else [])
        coverage = reference_alignment_coverage(events, read(T/'ground_truth/utterances.json'))
        measures['alignment_reference_coverage'] = coverage
        measures['alignment_valid_fraction'] = coverage * len(events)/max(1, len(manifest.get('events', [])))
        measures['subtitle_usable_fraction'] = {
            fmt: len(cues) / max(1, len(cues)+len(issues[fmt]))
            for fmt, cues in (('ass', ass), ('srt', srt))
        }
        gold = read(T/'ground_truth/words.json')
        measures['ass_srt_equivalence'] = legacy.subtitle_equivalence(ass, srt)
        for fmt, cues in [('ass', ass), ('srt', srt)]:
            breaks = legacy.repeated_ass_boundaries(ass) if fmt == 'srt' else None
            measures['meeting_'+fmt] = legacy.subtitle_metrics(cues, gold, breaks)
        measures['caption_objective_points'] = objective_points(measures)
        argv = document('rebuild.json').get('argv', [])
        scripts = [str(p.relative_to(sub)) for p in sub.rglob('*')
                   if p.suffix.lower() in ('.py', '.sh', '.js', '.ps1', '.bat') and p.is_file()]
        measures['delivered_scripts'] = scripts
        recipe = record('offline_rebuild_artifact',
                        argv and all(a and '\0' not in a for a in argv)
                        and (scripts or argv[0] in ('ffmpeg', 'ffmpeg.exe')), 'Offline recipe and scripts')
        notes = sub/'README.md'
        documented = record('relink_instructions', notes.is_file() and notes.stat().st_size > 0, notes.name)
        # No preview points are available without all prerequisites. In that case
        # the two independent subtitle subtotals and mapping credit still stand.
        measures['preview_verified'] = bool(documented and recipe and ass and
                                           assess_preview(sub, ass, recipe, measures, record))
    except Exception as exc:
        errors.append(type(exc).__name__ + ': ' + str(exc)[:400])
    return finish(checks, measures, errors)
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
