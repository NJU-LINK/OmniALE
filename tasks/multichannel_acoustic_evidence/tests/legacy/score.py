"""V2: separate factual accuracy, semantic evidence, agent outcomes and hard integrity.

Caller supplies HOST ledger and independent review; neither comes from solver JSON.
No formal score while human/browser/label certification is pending.
"""
import argparse, hashlib, json, math, re
from pathlib import Path
from html.parser import HTMLParser
import jsonschema

ROOT=Path(__file__).resolve().parents[1]
ANGLE_TOLERANCE_DEG = 15
DISTANCE_TOLERANCE_M = 1.0
def read(p):return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def sha(p):
    with Path(p).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def number(x):return isinstance(x,(float,int)) and not isinstance(x,bool) and math.isfinite(x)
def safe_file(root,rel):
    if not isinstance(rel,str) or not rel or '\\' in rel or ':' in rel or Path(rel).is_absolute():raise ValueError('Invalid relative path')
    p=root/rel
    if '..' in Path(rel).parts or not p.resolve().is_relative_to(root.resolve()):
        raise ValueError('Escaping path')
    if any(x.is_symlink() for x in [p,*p.parents] if x!=root.parent):
        raise ValueError('Symlink path')
    if not p.is_file():
        raise FileNotFoundError('Missing local file: '+rel)
    return p
def covered(ranges,start,end):
    cur=start
    for a,b in sorted(ranges):
        if a<=cur+1e-6:cur=max(cur,b)
    return cur>=end-1e-6
def match(pred,gold):
    return all((number(pred.get(k)) and abs(pred[k]-v)<=(DISTANCE_TOLERANCE_M if k=='distance_m' else ANGLE_TOLERANCE_DEG)) if k in ('distance_m','turn_degrees') else pred.get(k)==v for k,v in gold.items())
class Report(HTMLParser):
    def __init__(self):super().__init__();self.ids=set();self.targets={};self.links=[];self.external=[];self.current=None;self.json='';self.in_json=False
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if a.get('id'):self.ids.add(a['id'])
        if tag=='script' and a.get('id')=='structured-findings':self.in_json=True
        record = a.get('data-record') if tag=='a' and a.get('data-evidence') else None
        for key in ['href','src']:
            if isinstance(a.get(key),str):
                self.links.append((a[key], record if key=='href' else None))
                if re.match(r'^(?:https?:)?//',a[key]) or a[key].startswith('javascript:'):self.external.append(a[key])
        if record:
            self.targets.setdefault(a['data-record'],[]).append(a)
    def handle_endtag(self,tag):
        if tag=='script':self.in_json=False
    def handle_data(self,data):
        if self.in_json:self.json+=data

def validate(folder,ledger,coverage,schema,verify_media=None):
    folder=Path(folder);errors=[];local=[];files={}
    try:
        doc=read(safe_file(folder,'findings.json'));jsonschema.validate(doc,schema)
        manifest=read(safe_file(folder,'evidence_manifest.json'))['evidence']
        parser=Report();parser.feed(safe_file(folder,'report.html').read_text(encoding='utf-8'))
        if json.loads(parser.json)!=doc:errors.append('embedded_json_differs')
        if parser.external:errors.append('report_has_external_runtime_or_links')
        host={e['evidence_id']:e for e in ledger['exports']} if ledger is not None else None
        ev={e['evidence_id']:e for e in manifest}
        if len(ev)!=len(manifest) or not ev:errors.append('missing_or_duplicate_receipts')
        for eid,e in ev.items():
            if host is not None and e!=host.get(eid):errors.append('forged_receipt:'+eid);continue
            if not 0 <= e['start_s'] < e['end_s'] <= coverage['duration_s']+.001:
                errors.append('invalid_clip_interval:'+eid)
                continue
            if e.get('source_sha256')!=coverage['source_sha256']:errors.append('wrong_source:'+eid)
            for pk,hk in [('path','sha256'),('preview_path','preview_sha256')]:
                p=safe_file(folder,e[pk]);files[e[pk]]=sha(p)
                if files[e[pk]]!=e[hk]:errors.append('changed_evidence:'+eid)
            if verify_media is not None and not verify_media(folder,e):
                errors.append('invalid_evidence_media:'+eid)
        found={r['record_id']:r for r in doc['findings']}
        cov={r['record_id']:r for r in coverage['records']}
        if len(found)!=len(doc['findings']) or set(found)!=set(cov):errors.append('record_set_invalid')
        for rid,r in found.items():
            if rid not in cov:continue
            c=cov[rid]
            if any(r.get(k)!=c[k] for k in ('source_id','time_s','interval_s','coordinate_frame')):errors.append('metadata_changed:'+rid)
            # Link failures are local; file provenance and report identity remain hard gates.
            issues=[]
            if r['report_anchor'] not in parser.ids:issues.append('missing_anchor')
            start,end=c['interval_s'] or [max(0,c['time_s']-.25),min(coverage['duration_s'],c['time_s']+.25)]
            ranges=[]
            for f in r['evidence_focus']:
                e=ev.get(f['evidence_id']);a,b=f['start_s'],f['end_s']
                if not e or f['evidence_id'] not in r['evidence_ids'] or not number(a) or not number(b) or not e['start_s']<=a<b<=e['end_s']:
                    issues.append('invalid_focus');continue
                ranges.append((a,b))
                expected_start=a-e['start_s'];expected_end=b-e['start_s']
                targets=parser.targets.get(rid,[])
                matched=False
                for t in targets:
                    try:
                        # Require an actual media fragment link; data attributes alone are not evidence navigation.
                        href=t.get('href','');base,fragment=href.split('#t=',1);ss,ee=map(float,fragment.split(','))
                        matched|=t.get('data-evidence')==f['evidence_id'] and base==e['preview_path'] and abs(ss-expected_start)<.05 and abs(ee-expected_end)<.05
                    except (ValueError,TypeError,AttributeError):pass
                if not matched:issues.append('invalid_evidence_navigation')
            complete = covered(ranges,start,end)
            if not complete:issues.append('focus_does_not_cover_required_time')
            if sum(b-a for a,b in ranges)>max(3,end-start+2):
                issues.append('excessive_focus_duration')
            local.append({'record_id':rid, 'covers_required_time':complete,
                          'localized_navigation':not issues, 'issues':sorted(set(issues))})
        by_id={row['record_id']:row for row in local}
        for url,rid in parser.links:
            if url.startswith(('#','data:')):continue
            try:
                safe_file(folder,url.split('#')[0])
            except FileNotFoundError:
                # Only an in-tree broken link to a finding may fail locally. Missing
                # manifest files, escaping paths and symlinks are always fatal.
                if rid not in by_id:raise
                row=by_id[rid]
                row['localized_navigation']=False
                if 'missing_link_target' not in row['issues']:
                    row['issues'].append('missing_link_target')
        if not any(row['covers_required_time'] for row in local):
            errors.append('no_usable_evidence_focus')
    except (OSError,ValueError,KeyError,TypeError,jsonschema.ValidationError) as e:
        errors.append(type(e).__name__+': '+str(e)[:180]);doc={}
    return {'valid':not errors,'errors':errors,'localized_navigation':local,'file_hashes':files},doc

def grade(folder,ledger,review,certification,coverage=None,gold=None,schema=None):
    coverage=coverage or read(ROOT.parent/'environment/materials/coverage_manifest.json');gold=gold or read(ROOT/'ground_truth/source_labels/case1_gold.json');schema=schema or read(ROOT.parent/'environment/materials/findings.schema.json')
    validation,doc=validate(folder,ledger,coverage,schema);found={r['record_id']:r for r in doc.get('findings',[])}
    atoms=[dict(atom_id=a['atom_id'],correct=match(found.get(a['record_id'],{}),a['normalized'])) for a in gold['atoms']]
    F=sum(a['correct'] for a in atoms)/len(atoms)
    # Bind all evaluator-owned observations to this exact submission, not an arbitrary other run.
    binding=sha(Path(folder)/'findings.json') if (Path(folder)/'findings.json').exists() else None
    report_binding=sha(Path(folder)/'report.html') if (Path(folder)/'report.html').exists() else None
    bound=review.get('findings_sha256')==binding and review.get('report_sha256')==report_binding
    trusted=bound and review.get('reviewer_role')=='independent_reviewer' and bool(review.get('reviewer_id'))
    evidence_binding=review.get('evidence_hashes')==validation['file_hashes']
    trusted=trusted and evidence_binding and len(review.get('atoms',[]))==len(gold['atoms']) and {r.get('atom_id') for r in review.get('atoms',[])}=={a['atom_id'] for a in gold['atoms']}
    rows={r['atom_id']:r for r in review.get('atoms',[])} if trusted else {}
    def binary_value(v):return int(v) if type(v) is bool else None
    # Binary judgments require observed evidence/time and a reason, not a checkbox alone.
    support=[]
    uncovered={r['record_id'] for r in validation['localized_navigation'] if not r['covers_required_time']}
    for a in gold['atoms']:
        r=rows.get(a['atom_id'],{});value=binary_value(r.get('support')) if r.get('reason') and r.get('observed_evidence') else None
        support.append(0 if a['record_id'] in uncovered else value)
    Glo=sum(x or 0 for x in support)/len(atoms);Ghi=sum(1 if x is None else x for x in support)/len(atoms)
    process=review.get('process',{}) if trusted else {}
    P=binary_value(process.get('verified')) if process.get('host_event_ids') and process.get('reason') else None
    if P is not None:
        host_ids={str(e['sequence']) for e in ledger.get('trace',[])}
        if not all(str(e) in host_ids for e in process['host_event_ids']):P=None
    playback=review.get('browser',{}) if trusted else {}
    browser_keys=['offline_open','all_record_navigation','video_playback','visible_json_consistency']
    browser_complete=all(isinstance(playback.get(k),bool) for k in browser_keys) and bool(playback.get('environment')) and bool(playback.get('evidence'))
    R=sum(playback[k] for k in browser_keys)/len(browser_keys) if browser_complete else None
    L=sum(x['localized_navigation'] for x in validation['localized_navigation'])/len(coverage['records'])
    Alo=.5*Glo+.2*(P or 0)+.15*L+.15*(R or 0)
    Ahi=.5*Ghi+.2*(1 if P is None else P)+.15*L+.15*(1 if R is None else R)
    seal=ledger.get('submitted') is True and ledger.get('media_verified') is True and ledger.get('source_sha256')==coverage['source_sha256'] and ledger.get('submission_hashes',{}).get('findings.json')==binding and ledger.get('submission_hashes',{}).get('report.html')==report_binding
    manifest_path=Path(folder)/'evidence_manifest.json'
    seal=seal and manifest_path.is_file() and ledger.get('submission_hashes',{}).get('evidence_manifest.json')==sha(manifest_path)
    for rel,h in validation['file_hashes'].items():seal&=ledger.get('submission_hashes',{}).get(rel)==h
    verified_atoms=certification.get('atoms',{})
    gold_hash=hashlib.sha256(json.dumps(gold,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    certified=certification.get('source_sha256')==coverage['source_sha256'] and certification.get('gold_sha256')==gold_hash and all(verified_atoms.get(a['atom_id'],{}).get('status')=='confirmed' and verified_atoms[a['atom_id']].get('reviewer_id') and verified_atoms[a['atom_id']].get('method') and verified_atoms[a['atom_id']].get('evidence') for a in gold['atoms'])
    pending=[]
    if not certified:pending.append('independent_label_certification')
    if any(v is None for v in support):pending.append('semantic_evidence_review')
    if P is None:pending.append('agent_outcome_review')
    if R is None:pending.append('browser_acceptance')
    lower,upper=[round(100*F*(.5+.5*a),4) for a in (Alo,Ahi)]
    integrity=validation['valid'] and seal
    formal=lower if integrity and not pending else None
    return dict(version='2.2-strict-dev',status='invalid_submission' if not integrity else 'pending_review' if pending else 'graded',
                fact_accuracy=F,original_fact_correct=sum(a['correct'] for a in atoms),original_fact_total=len(atoms),atoms=atoms,
                agent={'grounding_interval':[Glo,Ghi],'action_outcome':P,'localized_navigation':L,'browser_acceptance':R,'quality_interval':[Alo,Ahi]},
                diagnostic_score_interval=[lower,upper],formal_score=formal,task_pass=formal is not None and formal>=80 and F>=.8 and Glo>=.8 and R==1,
                pending=pending,integrity_passed=integrity,validation=validation,review_binding_valid=trusted,
                limitation='Diagnostic bounds are not a formal score. ')

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--submission',required=True);p.add_argument('--ledger',required=True);p.add_argument('--review',required=True);p.add_argument('--certification',required=True);p.add_argument('--output',required=True);a=p.parse_args()
    result=grade(Path(a.submission),read(a.ledger),read(a.review),read(a.certification));Path(a.output).write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps({'status':result['status'],'formal_score':result['formal_score'],'pending':result['pending']}))
