"""One blind 03A review, with source-bound evidence and deterministic scoring."""
import hashlib
import json
import math
import os
import re
import shlex
import subprocess
import sys
import tempfile
import wave
import time
from contextlib import contextmanager
from pathlib import Path

import pymupdf as fitz
from PIL import Image

from audio_events import read_candidate, candidate_events, measure, timing
from sports_batches import plan, VERSION, SECTIONS
from sports_report import fit_inline, inspect_report, tactical_passages

POLICY = 'sports-sampled-v2-03a'
VISUAL = {'contact': 8, 'source_frame': 3, 'position_diagram': 3}
CLAIMS = ('claim-1', 'claim-2')


def read(path):
    return json.loads(Path(path).read_bytes())


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def fingerprint(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,allow_nan=False).encode()).hexdigest()


def atomic_json(path, data):
    with tempfile.NamedTemporaryFile(mode="w",encoding="utf8",dir=path.parent,delete=False) as tmp:
        json.dump(data,tmp,ensure_ascii=False,indent=2,allow_nan=False)
    os.replace(tmp.name,path)


def contact_binding(tests, frozen, refs):
    gt = tests / 'ground_truth'
    actual = sha(gt / 'contact.reviewed.json')
    if frozen['contact_truth_sha256'] == actual:
        return True
    # The signed review updated provenance fields after the sampling manifest
    # was generated. Only this exact release has identical 662 contact rows.
    return (actual == '73bdee33ba33213117bb677967922a54b43e1b4c1affb5f68ddebaf95d3721a3'
            and frozen['contact_truth_sha256'] == 'ab8b845d957b51e66ff3e7888c821f42065abe737d0ac02b48569a01037e9f7c'
            and sha(gt / 'sampled_visual_review.json') == 'fe1151cebcf78def4c98cf3f6b47b8270ba56c50b5898a3e4dd852d2af6956b6'
            and sha(tests / 'GT_FREEZE.json') == '2b292aab1a0c94e6cf00bf840eb486a6799450f44f76c36be306c9120b551c06'
            and fingerprint(refs['contacts']) == '4da59f3b7566ef12551b0ac310825da749ae0eb22e8aca46dfb10582588b87ae')


def sample(tests):
    gt=tests/'ground_truth'
    refs=read(gt/'contact.reviewed.json')
    audio=read(gt/'audio_events.reviewed.json')
    frozen=read(gt/'sampled_visual_review.json')
    labels=gt/'source_labels/upstream_shots.json'
    if (frozen['policy']!=POLICY or not contact_binding(tests, frozen, refs)
            or frozen['reference_audio_sha256']!=sha(gt/'audio_events.reviewed.json')
            or frozen.get('review_status') not in {None, 'independently_verified', 'reviewed'}
            or refs['upstream_labels_sha256']!=sha(labels) or audio['status']!='reviewed'
            or len(audio['events'])!=13 or frozen['source_sha256']!=refs['source_sha256']
            or refs['source_sha256']!=audio['source_sha256']):
        raise ValueError('Frozen audiovisual reference mismatch')
    contacts={s['id']:s for s in refs['contacts']}
    source={f"R{x['rally_id']}S{x['shot_num']}":x for x in read(labels)}
    if len(contacts)!=662 or contacts.keys()!=source.keys() or frozen['game_rallies']!=[[1,31],[32,69]]:
        raise ValueError('Unexpected full match scope')
    if [(b['game'],b['segment']) for b in frozen['batches']]!=[(g,s) for g in (1,2) for s in (1,2,3)]:
        raise ValueError('Expected six game strata')
    seen=set()
    for batch in frozen['batches']:
        first,last=frozen['game_rallies'][batch['game']-1]
        n=last-first+1; segment=batch['segment']-1
        start,stop=first+n*segment//3,first+n*(segment+1)//3
        short=False
        for row in batch['shots']:
            contact=contacts[row['id']]; label=source[row['id']]; rally=contact['rally_id']
            if rally in seen or not start<=rally<stop or row['frame']!=contact['reference_contact_frame']:
                raise ValueError('Invalid sample rally or source frame')
            seen.add(rally)
            short |= label['ball_type'] in {'net shot','drive','push'} and 0<int(label['end_frame_num'])-int(label['start_frame_num'])<=24
        if len(batch['shots'])!=4 or not short:
            raise ValueError('Each stratum requires four independent rallies and a short exchange')
    return frozen,contacts,audio['events']


def ffmpeg(args):
    subprocess.run(['ffmpeg','-nostdin','-v','error','-y',*args],check=True,capture_output=True,timeout=75)


def make_shot(doc, entry, key, frame_number, source, work):
    # All frame offsets are exact on the registered 30 fps timeline.
    ffmpeg(['-ss',f'{(frame_number-3)/30:.8f}','-threads','1','-i',str(source),
            '-map','0:v:0','-vf',"select='eq(n,0)+eq(n,3)+eq(n,6)',scale=640:-2",
            '-vsync','vfr','-frames:v','3','-threads','1',str(work/f'{key}-%d.jpg')])
    page=doc[entry['page']-1]; region=fitz.Rect(entry['region']) & page.rect
    if region.is_empty: raise ValueError(f'Empty PDF evidence region for {key}')
    scale=min(2,1280/max(region.width,region.height))
    pix=page.get_pixmap(clip=region,matrix=fitz.Matrix(scale,scale),alpha=False)
    candidate=Image.frombytes('RGB',(pix.width,pix.height),pix.samples)
    candidate.thumbnail((1000,1080))
    board=Image.new('RGB',(640+candidate.width,max(1080,candidate.height)),'white')
    for i in range(3):
        with Image.open(work/f'{key}-{i+1}.jpg') as frame:
            board.paste(frame,(0,360*i))
    board.paste(candidate,(640,0))
    file=work/f'{key}.jpg'; board.save(file,quality=85); return file


def visual_inputs(doc, frozen, contacts, source, work):
    entries,coverage,pages=inspect_report(doc,set(contacts))
    units, media, zeros = {}, [], {}
    for batch in frozen['batches']:
        for shot in batch['shots']:
            sid=shot['id']; entry=entries.get(sid,{}); page=entry.get('page'); frame=shot['frame']
            for category in VISUAL:
                key=f'{category}:{sid}'
                available=bool(entry) if category=='contact' else entry.get('contact_available' if category=='source_frame' else 'diagram_available')
                if available:
                    units[key]=dict(category=category,shot=sid,source_frames=[frame-3,frame,frame+3],
                                    row=entry['row'],pos=entry['position'],allowed_citations=[f'p{page}'])
                else:
                    reason='Repeated screenshot from another strike' if category=='source_frame' and entry.get('repeated_contact') else 'Missing or duplicate required evidence'
                    zeros[key]=dict(value=0,citation=f'p{page}' if page else 'missing',reason=reason)
            if entry:
                media.append((f'{sid}: original frames {frame-3}, {frame}, {frame+3} top to bottom on left; candidate PDF p{page} on right',make_shot(doc,entry,sid,frame,source,work)))
    # Exclude framed appendix rows/POS and administrative notes about missing labels.
    appendix_pages={row['page'] for row in entries.values()}
    passages=tactical_passages([text if i not in appendix_pages or re.search(r'战术|戰術|tactic',text,re.I)
                                else '' for i,text in enumerate(pages,1)])
    passages=[p for p in passages if not re.search(r'失分原因无上游|缺失.*不计|no upstream record',p['text'],re.I)
              or re.search(r'网前|平抽|挑球|扣杀|压迫|攻防|rotation|formation|attack|defen',p['text'],re.I)]
    by_rally={}
    for item in contacts.values():
        by_rally.setdefault(item['rally_id'],[]).append(item['reference_contact_seconds'])
    selections=[]
    for passage in passages:
        ids=[rid for rid in passage['rallies'] if rid in by_rally][:2]
        item={**passage,'rallies':ids}
        if ids and item not in selections: selections.append(item)
        if len(selections)==2: break
    for idx,key in enumerate(CLAIMS):
        if idx>=len(selections):
            zeros[key]=dict(value=0,citation='missing',reason='Missing distinct searchable tactical observation with a specific rally citation')
            continue
        item=selections[idx]; page=item['page']
        units[key]=dict(category='tactical_evidence',text=item['text'],rallies=item['rallies'],allowed_citations=[f'p{page}'])
    for rid in sorted({rid for item in selections for rid in item['rallies']}):
        times=by_rally[rid]; start=max(0,min(times)-.5); length=max(times)+.8-start
        dest=work/f'tactic-R{rid}.mp4'
        ffmpeg(['-ss',str(start),'-threads','1','-i',str(source),'-t',str(length),'-map','0:v:0','-an',
                '-vf','fps=12,scale=768:-2','-c:v','libx264','-crf','29','-maxrate','320k',
                '-bufsize','640k','-threads','2',str(dest)])
        media.append((f'Original rally R{rid} at {start:.3f}–{start+length:.3f}s (picture only)',dest))
    return units,media,zeros,coverage


def audio_inputs(events, refs, settings):
    pre=measure(events,refs,settings,record_pairs=True)
    audio={}; matched={p for p,_ in pre.pop('matched_pairs')}
    for ref in refs:
        audio['audio:'+ref['review_id']]=dict(reference=ref,candidates={str(i+1):e for i,e in enumerate(events)
                                                  if timing(e,ref,settings) is not None})
    extras={f'extra:{i+1}':row for i,row in enumerate(events) if row is not None and i not in matched}
    return audio,extras


def citation(seconds, event, tolerance=.75):
    a,b=event['seconds'][0],event['seconds'][-1]
    return (type(seconds) in (int,float) and 2520<=seconds<2580 and
            a-tolerance<=seconds<=b+tolerance)


def has_reason(row):
    return isinstance(row.get('reason'),str) and 0<len(row['reason'].strip())<=500


def validate(response, visual, audio, extras):
    expected=dict(visual=visual,audio=audio,extras=extras)
    if not isinstance(response,dict) or response.keys()!=expected.keys():
        raise ValueError('Expected one complete visual, audio and extras judgment')
    for section,units in expected.items():
        rows=response[section]
        if not isinstance(rows,dict) or rows.keys()!=units.keys():
            raise ValueError('Missing or unexpected decision IDs: '+section)
        for key,row in rows.items():
            unit=units[key]
            if not isinstance(row,dict) or not has_reason(row):
                raise ValueError('Missing cited evidence: '+key)
            if section=='visual':
                if (row.keys()!={'value','citation','reason'} or type(row['value']) is not int
                        or row['value'] not in (0,1) or row['citation'] not in unit['allowed_citations']):
                    raise ValueError('Invalid visual decision: '+key)
                if row['value'] and unit['category']=='tactical_evidence':
                    cited={int(r) for r in re.findall(r'(?<![A-Za-z0-9_])R(\d+)(?![A-Za-z0-9_])',row['reason'])}
                    if not cited.intersection(unit['rallies']): raise ValueError('Unbound tactical evidence: '+key)
            elif section=='audio':
                if (row.keys()!={'audible','same_event','same_source','citation_seconds','reason'}
                        or type(row['audible']) is not bool or not citation(row['citation_seconds'],unit['reference'])):
                    raise ValueError('Invalid audio decision: '+key)
                for field in ('same_event','same_source'):
                    ids=row[field]
                    if (not isinstance(ids,list) or any(type(i) is not str or i not in unit['candidates'] for i in ids)
                            or len(set(ids))!=len(ids)):
                        raise ValueError('Unbound audio pair: '+key)
                if not set(row['same_source'])<=set(row['same_event']) or (not row['audible'] and row['same_event']):
                    raise ValueError('Contradictory audio decision: '+key)
            elif (row.keys()!={'value','citation_seconds','reason'} or type(row['value']) is not int
                  or row['value'] not in (0,1) or not citation(row['citation_seconds'],unit)):
                raise ValueError('Unbound extra audio evidence: '+key)
    return response


def finalize(result, response, zeros, coverage, events, refs, settings):
    visual={**zeros,**response['visual']}
    shares={group:sum(row['value'] for key,row in visual.items() if key.startswith(group+':'))/24 for group in VISUAL}
    shares['source_frame']=min(shares['source_frame'],coverage['usable_contact_images']/coverage['shots_expected'])
    shares['position_diagram']=min(shares['position_diagram'],coverage['usable_diagrams']/coverage['shots_expected'])
    details={key:VISUAL[key]*share for key,share in shares.items()}
    metrics=result['objective_metrics']
    details['counts']=2*metrics['shot_appendix']['count_agreement']
    details['tactical_evidence']=sum(visual[key]['value'] for key in CLAIMS)
    pairs={(int(i)-1,g):i in row['same_source'] for g,ref in enumerate(refs)
           for row in [response['audio']['audio:'+ref['review_id']]] for i in row['same_event']}
    points=measure(events,refs,settings,adjudicated=pairs,record_pairs=True)
    hit_refs={refs[g]['review_id'] for _,g in points['matched_pairs']}
    points['missing_reference_ids']=[ref['review_id'] for ref in refs if ref['review_id'] not in hit_refs]
    points['semantic_review']='validated'; metrics['audio_events'].update(points)
    metrics['scoring_layers'].update(contact_points=details['contact'],report_points=sum(details.values())-details['contact'],details=details)
    total=.9*(metrics['shot_appendix']['points']+sum(details.values()))+points['points']
    if not math.isfinite(total) or not 0<=total<=100.000001: raise ValueError('Invalid score')
    result.update(score=min(100,total),status='completed',unresolved=[],judge_results=dict(
        fixed_items=87, visual=visual,audio=response['audio'],extra_audio=response['extras'],local_zeros=len(zeros)))


@contextmanager
def one_of_three(folder):
    import fcntl
    folder.mkdir(parents=True,exist_ok=True)
    deadline=time.monotonic()+90
    while time.monotonic()<deadline:
        for i in range(3):
            with (folder/f'slot-{i}').open('a') as lock:
                try: fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                except BlockingIOError: continue
                yield
                return
        time.sleep(.25)
    raise RuntimeError('No Judge slot available; evaluation remains pending')


def submission_files(sub):
    return {p.relative_to(sub).as_posix(): sha(p) for p in sorted(sub.rglob('*')) if p.is_file()}


def run_judge(task, request):
    """Use the repository's one-shot transport by default. Never retry."""
    command = os.getenv('OMNIALE_JUDGE_COMMAND')
    if os.getenv('OMNIALE_JUDGE_MODEL', request['model']) != request['model']:
        raise ValueError('OMNIALE_JUDGE_MODEL must match the frozen model')
    argv = (shlex.split(command) if command else
            [sys.executable, '-B', str(task / 'tests/sports_judge_gateway.py')])
    if not argv:
        raise ValueError('Empty Judge command')
    with one_of_three(task.parents[1] / 'work/.sports-03a-judge-slots'):
        try:
            proc = subprocess.run(argv, input=json.dumps(request, ensure_ascii=False), encoding='utf8',
                                  capture_output=True, timeout=480, check=False)
        except subprocess.TimeoutExpired:
            raise RuntimeError('Judge timeout') from None
        except OSError:
            raise RuntimeError('Judge gateway unavailable') from None
    if proc.returncode:
        raise RuntimeError(f'Judge gateway or service failed (exit {proc.returncode})')
    try:
        return json.loads(proc.stdout)
    except ValueError:
        raise ValueError('Judge returned incomplete or invalid JSON') from None


def batch_request(config, batch, common):
    units = batch['units']
    ids = {key: list(rows) for key, rows in units.items()}
    prompt = (config['prompt'] + '\nThis independent batch contains only the IDs below. '
              'Apply only the instructions for the supplied evidence and nonempty maps. '
              'Use one short factual reason per ID. Do not restate the question or evidence. '
              'Include each listed ID exactly once. Return {} for every empty map. '
              'Required IDs by map: ' + json.dumps(ids, separators=(',', ':')))
    text = prompt + '\n' + json.dumps(units, ensure_ascii=False, separators=(',', ':'))
    media, estimate = fit_inline(text, batch['media'])
    attachments = [dict(label=label, sha256=sha(path)) for label, path in media]
    binding = dict(common, batch_id=batch['id'], units_sha256=fingerprint(units),
                   prompt_sha256=fingerprint(prompt), media=attachments)
    request = dict(model=config['model'], thinking=config['thinking'], temperature=0,
                   prompt=prompt, units=units, binding=binding,
                   media=[dict(meta, path=str(path)) for meta, (_, path) in zip(attachments, media)])
    return request, text, media, estimate


def verified_batch(task, request, text, media, root, custom, replay):
    """Only a complete validated batch gets a cache entry. Explicit replay never sends."""
    binding = request['binding']
    path = root / (fingerprint(binding) + '.batch.json')
    if path.is_symlink():
        raise ValueError('Invalid batch receipt path')
    reused = replay or path.exists()
    record = read(path) if reused else None
    if reused and (not isinstance(record, dict) or record['binding'] != binding or
                   fingerprint(record['response']) != record['response_sha256']):
        raise ValueError('Batch receipt binding mismatch')
    log = None
    if custom:
        response = record['response'] if record is not None else run_judge(task, request)
        attempt = None
    else:
        from variant_judge import judge
        # An invalid STOP/JSON answer can still have a client meta.json. Isolate
        # uncommitted attempts so it cannot poison subsequent retries.
        logs = root / 'gemini'
        if record is not None:
            attempt = record['attempt']
            if not re.fullmatch(r'call-[a-z0-9_]+', attempt):
                raise ValueError('Invalid batch evidence directory')
            response, log = judge(text, media, logs / attempt, replay=True)
            if (log['request_sha256'] != record['machine_log'] or
                    fingerprint(response) != record['response_sha256']):
                raise ValueError('Batch differs from verified machine evidence')
        else:
            logs.mkdir(parents=True, exist_ok=True)
            with one_of_three(task.parents[1] / 'work/.sports-03a-judge-slots'):
                attempt = Path(tempfile.mkdtemp(prefix='call-', dir=logs)).name
                response, log = judge(text, media, logs / attempt)
    validate(response, **request['units'])
    if record is None:
        record = dict(binding=binding, response=response, response_sha256=fingerprint(response),
                      attempt=attempt, machine_log=log['request_sha256'] if log else None)
        atomic_json(path, record)
    return response, log, fingerprint(record), reused


def review_batches(task, sub, out, result, config, common, batches, receipt, decide):
    """Serialize a submission, sharing the host's three live slots across submissions."""
    custom = os.getenv('OMNIALE_JUDGE_COMMAND', '')
    if os.getenv('OMNIALE_JUDGE_MODEL', config['model']) != config['model']:
        raise ValueError('Unexpected judge model')
    if not batches or len({b['id'] for b in batches}) != len(batches):
        raise ValueError('Missing or duplicate review batch')
    if decide is not None and receipt is not None:
        raise ValueError('Offline hooks cannot replay machine evidence')
    if not custom and decide is None:
        engine = str(task.parents[1] / 'evaluation')
        if engine not in sys.path:
            sys.path.insert(0, engine)
    common.update(transport=VERSION, max_output_tokens=32768 if not custom else None,
                  route='diagnostic-' + fingerprint(custom) if custom else 'gemini')
    prepared = [batch_request(config, batch, common) for batch in batches]
    manifest = dict(common, batches=[dict(id=req['binding']['batch_id'], sha256=fingerprint(req['binding']))
                                     for req, _, _, _ in prepared])
    cache = out / (fingerprint(manifest) + '.machine-v2.json')
    if receipt is not None:
        if receipt.is_symlink() or not receipt.is_file():
            raise ValueError('Expected a batch manifest file')
        cache = receipt
    root = cache.parent
    stats = result['judge_request']
    stats.update(transport=VERSION, batch_count=len(batches), reused_batches=0,
                 estimated_inline_bytes=max(size for _, _, _, size in prepared), batches=[])
    merged = {s: {} for s in SECTIONS}
    records, logs = {}, {}
    failures = {}
    # The lock covers all sidecars of a single submission. Separate submissions
    # have independent manifests and share only the live request slots.
    with review_lock(cache, decide):
        previous = None
        if decide is None and (receipt is not None or cache.exists()):
            if cache.is_symlink():
                raise ValueError('Invalid aggregate receipt path')
            previous = read(cache)
            if not isinstance(previous, dict) or previous['binding'] != manifest:
                raise ValueError('Expected matching sports-batched-v1 receipt')
        for request, text, media, size in prepared:
            key = request['binding']['batch_id']
            entry = dict(id=key, items=sum(map(len, request['units'].values())),
                         media_count=len(media), estimated_inline_bytes=size)
            stats['batches'].append(entry)
            if decide is not None:
                response = validate(decide(request), **request['units'])
            else:
                try:
                    response, log, records[key], reused = verified_batch(
                        task, request, text, media, root, custom, previous is not None)
                    if log is not None:
                        logs[key] = log
                    entry['reused'] = reused
                    stats['reused_batches'] += int(reused)
                except (OSError, TypeError, KeyError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
                    # Provider messages may contain private payloads. Retain only type and ID.
                    failures[key] = type(exc).__name__
                    entry['status'] = 'pending'
                    continue
            for section, rows in response.items():
                if merged[section].keys() & rows.keys():
                    raise ValueError('Duplicate decision across batches')
                merged[section].update(rows)
            entry['status'] = 'completed'
        if failures:
            result.update(retryable=True, pending_review_batches=failures)
            raise RuntimeError('Incomplete review batches: ' + ', '.join(failures))
        if submission_files(sub) != common['submission']:
            raise ValueError('Submission changed during evaluation')
        if decide is None:
            combined = dict(binding=manifest, receipts=records, response=merged,
                            response_sha256=fingerprint(merged))
            if previous is not None:
                if fingerprint(previous) != fingerprint(combined):
                    raise ValueError('Combined receipt differs from verified batches')
            else:
                atomic_json(cache, combined)
            result['judge_receipt'] = str(cache)
            stats['reused'] = stats['reused_batches'] == len(batches)
            if not custom and len(logs) == len(batches):
                result['machine_evidence'] = dict(
                    transport=VERSION, batches=logs, batch_count=len(logs),
                    actual_votes=1, votes=1, model=config['model'], modelVersion=config['model'],
                    thinkingLevel=config['thinking'], temperature=0, maxOutputTokens=32768)
    return merged


@contextmanager
def review_lock(cache, decide):
    if decide is not None:
        yield
        return
    import fcntl
    with cache.with_suffix('.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def score(task,sub,result,out,receipt=None,*,decide=None):
    tests=task/'tests'; config=read(tests/'judge_prompts/checklist.json')
    sync=read(task/'SYNC_VERSION.json')
    if (sha(tests/'judge_prompts/checklist.json') != sync['host_checklist_sha256']
            or sync['host_checklist_size'] != 87):
        raise ValueError('Unexpected private sports checklist')
    # Validate the exact legacy checklist, including its historical transport field.
    # The current rubric overrides only transport, not the policy or item set.
    if read(tests/'rubric.yaml')['review_transport'] != VERSION:
        raise ValueError("Wrong review transport")
    if (config.get('model')!='gemini-helium' or config.get('thinking')!='HIGH'
            or config['temperature']!=0 or config['max_requests_per_submission']!=1
            or config['fixed_items']!=87
            or config['policy']!=POLICY or type(config['votes']) is not int
            or config['votes']!=1 or config['max_concurrency']!=3):
        raise ValueError('Wrong review protocol')
    if receipt is not None and receipt.resolve().is_relative_to(sub.resolve()):
        raise ValueError('Receipt must be outside the submission')
    if result['objective_metrics']['audio_events']['state']!='measured':
        raise ValueError('Verified original audio timeline required')
    frozen,contacts,refs=sample(tests)
    files=submission_files(sub)
    settings=read(tests/'legacy_rubric.json')['layers']['L1']['audio_events']
    events, _ = candidate_events(read_candidate(sub / 'audio_events.json'),
                                 read(tests.parent / 'environment/materials/audio_events.schema.json'),
                                 *settings['window_s'])
    source=task/'environment/materials/match.mp4'; out.mkdir(parents=True,exist_ok=True)
    if sha(source) != frozen['source_sha256']:
        raise ValueError('Source broadcast does not match sampled evidence')
    with tempfile.TemporaryDirectory(dir=out,prefix='evidence-') as temp, fitz.open(sub/'match_report.pdf') as doc:
        work=Path(temp)
        visual,media,zeros,coverage=visual_inputs(doc,frozen,contacts,source,work)
        audio,extras=audio_inputs(events,refs,settings)
        expected = {x['id'] for x in config['items']}
        if (len(expected) != 87 or len(config['items']) != 87 or visual.keys() & zeros.keys()
                or expected != visual.keys() | zeros.keys() | audio.keys()):
            raise ValueError('Generated fixed decisions differ from frozen checklist')
        sound=work/'original-audio.wav'
        ffmpeg(['-ss','2520','-i',str(source),'-t','60','-map','0:a:0','-vn','-ar','16000','-ac','2','-c:a','pcm_s16le',str(sound)])
        with wave.open(str(sound), 'rb') as wav:
            if (wav.getframerate(), wav.getnchannels(), wav.getsampwidth(), wav.getnframes()) != (16000, 2, 2, 960000):
                raise ValueError('Incomplete one-minute original audio evidence')
        media.append(('Original audio, playback 0 = absolute source 2520.000s; exactly one minute',sound))
        batches = plan(frozen, visual, audio, extras, media)
        result['judge_request'] = dict(media_count=len(media),
            media_bytes=sum(path.stat().st_size for _, path in media),
            fixed_items=87, expected_judge_items=len(visual)+len(audio)+len(extras),
            extra_audio_items=len(extras), local_missing_evidence=len(zeros))
        common = dict(policy=POLICY, model=config['model'], thinking=config['thinking'], temperature=0,
                      checklist_sha256=sha(tests/'judge_prompts/checklist.json'), submission=files,
                      freeze_sha256=sha(tests/'GT_FREEZE.json'), source_sha256=frozen['source_sha256'],
                      local_zeros_sha256=fingerprint(zeros))
        response = review_batches(task, sub, out, result, config, common, batches, receipt, decide)
        validate(response, visual, audio, extras)
        result['objective_metrics']['report_evidence_coverage']=coverage
        finalize(result,response,zeros,coverage,events,refs,settings)
        verified = decide is None and 'machine_evidence' in result
        result.update(formal_eligible=verified,validation_only=not verified)
