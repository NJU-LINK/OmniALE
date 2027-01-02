"""Run real-reference trace permutation controls; no candidate code is imported."""
from pathlib import Path
import argparse,copy,gzip,hashlib,importlib.util,json,sys,tarfile,time
import numpy as np
Q=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(Q/'tests/visual_native'))
import score_v2 as native
from evaluation_levels import code_measurement_scope
from four_dimensions import motion3d_result

def run(work):
    work=Path(work);work.mkdir(parents=True,exist_ok=True)
    raw={};meta=None
    with tarfile.open(Q/'tests/ground_truth/visual/gt-trace.tar') as t:
        for m in t.getmembers():
            if m.name.endswith('/meta.json'):meta=json.load(t.extractfile(m))
            elif m.name.endswith('.json.gz'):
                r=json.loads(gzip.decompress(t.extractfile(m).read()));raw[r['frame']]=r
    base=json.loads((Q/'tests/ground_truth/visual/sheet.json').read_text())
    base,_=code_measurement_scope(base)
    classes={}
    for e in base['elements']:
        g=native.group_of(e)
        if g:classes.setdefault(g,[]).append(e)
    perm={e:members[(i+1)%len(members)] for members in classes.values() for i,e in enumerate(members)}
    cases={"reference":raw,"permuted_all_classes":native.relabel(raw,perm)}
    missing=native.relabel(raw,perm)
    victim=perm['marble/00']
    def drop_member(row):
        out=dict(row);out['el']={k:v for k,v in row.get('el',{}).items() if k.split('@')[0]!=victim}
        if row.get('calls'):out['calls']=[{**c,'capture':{k:v for k,v in c.get('capture',{}).items() if k.split('@')[0]!=victim}} for c in row['calls']]
        return out
    cases['missing_member']={f:drop_member(r) for f,r in missing.items()}
    cases['cross_class_swap']=native.relabel(raw,{'marble/00':'bucket/00','bucket/00':'marble/00'})
    results={};reference_score=None
    for name,candidate in cases.items():
        start=time.time();sheet=copy.deepcopy(base)
        G,C=native.build(sheet,None,None,raw_override=candidate,gt_loaded=(raw,meta))
        # Record one assignment and validate its invariants for every class.
        pairing=C.group_matching
        invariants={}
        for g,record in pairing['groups'].items():
            pairs=record.get('pairs',[])
            invariants[g]={"one_to_one":len({p['gt'] for p in pairs})==len(pairs)==len({p['cand'] for p in pairs}),"within_class":all(native.group_of(p['gt'])==native.group_of(p['cand']) for p in pairs),"single_global_assignment":native.relabel(candidate,C.pair_ren)==C.raw}
        result=native.score(sheet,G,C)
        result=motion3d_result(result,Q/'tests/visual_native/run_verifier.py')
        results[name]={"total":result['total'],"object_gates":result['object_gates'],"group_matching":pairing,"invariants":invariants,"seconds":time.time()-start}
        (work/(name+'.json')).write_text(json.dumps(results[name],indent=2,default=native._js)+'\n')
        print(json.dumps({"case":name,"score":result['total'],"seconds":time.time()-start}),flush=True)
    ref=results['reference']['total'];perm_score=results['permuted_all_classes']['total']
    checks={"permuted_reference_unchanged":abs(ref-perm_score)<1e-6,"missing_member_loses_score":results['missing_member']['total']<ref,"cross_class_swap_loses_score":results['cross_class_swap']['total']<ref,"one_to_one_and_within_class":all(all(i['one_to_one'] and i['within_class'] and i['single_global_assignment'] for i in r['invariants'].values()) for r in results.values())}
    summary={"protocol":"sightline-whole-film-class-permutation-v2","scope":"Actual frozen reference trace observations transformed only by identity permutation/deletion; not a fresh browser render.","checks":checks,"scores":{k:v['total'] for k,v in results.items()},"passed":all(checks.values())}
    (work/'summary.json').write_text(json.dumps(summary,indent=2)+'\n');print(json.dumps(summary),flush=True)
    return 0 if summary['passed'] else 1
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--work',required=True);raise SystemExit(run(p.parse_args().work))
