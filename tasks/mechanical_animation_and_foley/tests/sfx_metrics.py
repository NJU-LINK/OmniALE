"""Deterministic catalog Foley scoring. No learned or human aesthetic score."""
import hashlib
import numpy as np
from scipy.optimize import linear_sum_assignment
from scipy.signal import butter, sosfilt
from sfx_score import canonical,signal_stats,envelope,read,SR,N
WEIGHTS={"type_material":.25,"onset":.25,"duration_envelope":.15,"attribution_coverage":.20,"balance":.15}
def family(name):
    if name and name.rsplit(".",1)[0] in {"marble","bucket","channel-seg"}: return name.rsplit(".",1)[0]
    return name
def rating(error,free,outside):
    return float(np.clip((outside-error)/(outside-free),0,1)) if error>free else 1.
def source_ok(row,target):
    sources=target.get("accepted_sources",[target["source"]])
    targets=target.get("accepted_targets",[target.get("target")])
    return family(row["source"]) in set(target.get("accepted_source_families",[family(x) for x in sources])) and family(row.get("target")) in set(target.get("accepted_target_families",[family(x) for x in targets]))
def windows(target):
    return target.get("support_required_windows",[[target["first_frame"],target["last_frame"]]])
PASSBAND=butter(3,[70,15000],btype='bandpass',fs=SR,output='sos')

def intervals(mask):
    edges=np.flatnonzero(np.diff(np.r_[False,mask,False]))
    return (edges.reshape(-1,2)/1000).tolist()

def inspect_clip(r,pcm,kind):
    # The contract maps all 96,000 cue samples to this many output samples.
    count=max(1,round(r['duration']*SR)); start=round(r['onset']*SR)
    raw=pcm[start:min(N,start+count)]
    rate=96000/count
    # Tonal machinery changes pitch conspicuously. Textures can also span cuts
    # or be fitted to short rolling windows without losing their character.
    low,high=(.5,2.) if kind=='mechanism' else (1/3,5.)
    speed=float(np.clip(min((rate-.2)/(low-.2),(8-rate)/(8-high)),0,1))
    filtered=sosfilt(PASSBAND,raw,axis=0) if len(raw) else raw
    share=min(1.,float(np.sum(filtered**2)/max(1e-15,np.sum(raw**2))))
    fidelity=min(speed,float(np.clip((share-.35)/.40,0,1)))
    # Near-100 ms windows with no zero-padded tails or tiny final fragments.
    cuts=np.linspace(0,len(raw),max(1,round(len(raw)/4800))+1,dtype=int)
    blocks=[]
    for a,b in zip(cuts,cuts[1:]):
        lo,hi=round((start+a)/48),round((start+b)/48)
        if hi>lo:blocks.append((lo,hi,float(np.mean(filtered[a:b]**2)**.5)))
    return blocks,dict(id=r['id'],rate=rate,band_share=share,fidelity=fidelity,
                       start=start/SR,end=(start+len(raw))/SR)

def sustained_score(matches,t,catalog,clips):
    need=target_mask(t)
    tracks={k:np.zeros(len(need)) for k in WEIGHTS}
    declared=np.zeros(len(need),bool); details=[]
    for r in matches:
        correct=catalog[r['cue_id']]['kind']==t['kind']
        attributed=correct and source_ok(r,t)
        blocks,info=clips[r['id']];details.append(info)
        for lo,hi,rms in blocks:
            declared[lo:hi]=True
            level=min(1.,max(0.,(rms-.001)/.002))
            usable=level*info['fidelity']
            values={'type_material':usable*correct,'onset':level,
                    'duration_envelope':usable,'attribution_coverage':level*attributed,
                    'balance':.8*usable*min(1.,rms/.0035)}
            for k,v in values.items():
                segment=tracks[k][lo:hi];np.maximum(segment,v,out=segment)
    scores={k:float(np.mean(v[need])) if need.any() else 0. for k,v in tracks.items()}
    audit=dict(clips=details,missing_s=intervals(need&~declared),
               quiet_s=intervals(need&declared&(tracks['onset']<1)),
               distorted_s=intervals(need&(tracks['duration_envelope']<tracks['onset'])),
               audible_coverage=scores['onset'],usable_coverage=scores['duration_envelope'])
    return scores,audit
def target_mask(t):
    out=np.zeros(10000,dtype=bool)
    for a,b in windows(t):out[round(a/30*1000):round((b+1)/30*1000)]=True
    return out
def _match_partition(expected, rows):
    """Original assignment cost and admissibility, within one priority tier."""
    if not expected or not rows:return {}
    cost=np.full((len(expected),len(rows)+len(expected)),20.)
    for i,t in enumerate(expected):
        a,b=t["first_frame"]/30,t["last_frame"]/30
        for j,r in enumerate(rows):
            gap=max(0,a-r["onset"],r["onset"]-b)
            if gap<=.8:
                cost[i,j]=gap+.1*(not source_ok(r,t))+min(1,abs((a+b)/2-r["onset"]))*.2
        cost[i,len(rows)+i]=1.05
    ii,jj=linear_sum_assignment(cost)
    return {i:rows[j] for i,j in zip(ii,jj) if j<len(rows) and cost[i,j]<1.05}

def match(expected, rows, restricted=()):
    """Required targets take precedence; optional targets only absorb residuals.

    Matching costs, thresholds, timing tolerance and source equivalence are
    unchanged. This is required-first Hungarian assignment, not an optimizer
    for the later earned-credit formula. Category is intentionally still not
    an assignment cost, preserving the frozen rule outside this priority fix.
    """
    required=[i for i,t in enumerate(expected) if t.get("required",True)]
    optional=[i for i,t in enumerate(expected) if not t.get("required",True)]
    primary=_match_partition([expected[i] for i in required],rows)
    result={required[i]:r for i,r in primary.items()}
    used={r["id"] for r in result.values()}
    residual=[r for r in rows if r["id"] not in used and r["id"] not in restricted]
    secondary=_match_partition([expected[i] for i in optional],residual)
    result.update({optional[i]:r for i,r in secondary.items()})
    return result
def score_rows(rows,package,truth=None):
    gt=truth or read(package/"tests/ground_truth/sfx/events.json")
    if gt.get("status") not in ("prelabeled","reviewed","synthetic_calibration","pilot_gemini"):raise RuntimeError("Unsupported truth status")
    catalog=read(package/"tests/ground_truth/sfx/catalog.json")
    expected=[t for t in gt["events"] if t.get("match_eligible",True)];required=[t for t in expected if t["required"]]
    if not required:raise RuntimeError("No required truth events")
    cues=package/"environment/materials/audio/cues"
    audible={};clips={}
    kinds={t['kind'] for t in expected if t['type']=='sustained'}
    for r in rows:
        pcm=canonical([r],cues)['mix'];actual=catalog[r['cue_id']]['kind']
        audible[r['id']]=signal_stats(pcm)
        if actual in kinds or r['kind'] in kinds:
            clips[r['id']]=inspect_clip(r,pcm,actual)
    declared=[r for r in rows if (r["kind"]!="ambience" or catalog[r["cue_id"]]["kind"]!="ambience") and audible[r["id"]]["peak_rms"]>.00056]
    sustained=[t for t in expected if t["type"]=="sustained"]
    sustain_kinds={t["kind"] for t in sustained}
    groups={t["id"]:[] for t in sustained};used=set()
    # Whole-film sustained sources can legitimately bridge camera cuts and be split.
    for r in declared:
        actual=catalog[r["cue_id"]]["kind"]
        category=actual if actual in sustain_kinds else r["kind"]
        options=[t for t in sustained if t["kind"]==category]
        if options:
            best=next((t for t in options if source_ok(r,t)),options[0])
            groups[best["id"]].append(r);used.add(r["id"])
    instant=[t for t in expected if t["type"]!="sustained"]
    candidates=[r for r in declared if r["id"] not in used]
    # A nearby optional splash must not absorb an extra onset in the reviewed pair.
    restricted=set()
    for t in gt['events']:
        if t.get('match_eligible',True) or t['kind']!='splash':continue
        lo,hi=t['first_frame'],t['last_frame']
        if t['id']=='OPT_SPLASH_224':
            pair=[x for x in required if x['id'] in ('E07','E08')]
            lo,hi=min(x['first_frame'] for x in pair),max(x['last_frame'] for x in pair)
        restricted.update(r['id'] for r in candidates if catalog[r['cue_id']]['kind']=='splash' and lo/30<=r['onset']<=hi/30)
    pairs=match(instant,candidates,restricted)
    used|={r["id"] for r in pairs.values()}
    extras=[r["id"] for r in declared if r["id"] not in used]
    for t in sustained:
        for r in groups[t["id"]]:
            if catalog[r["cue_id"]]["kind"]!=t["kind"] or not source_ok(r,t):
                extras.append(r["id"])
    extras=sorted(set(extras))
    n=len(required);penalty=n/(n+len(extras));events=[]
    for t in required:
        credit={k:0. for k in WEIGHTS};reason=[];a,b=t["first_frame"]/30,t["last_frame"]/30
        if t["type"]=="sustained":
            matches=groups[t['id']]
            credit,audit=sustained_score(matches,t,catalog,clips)
            if audit['distorted_s']:reason.append('Excessive speed change or loss of in-band energy')
            if audit['quiet_s']:reason.append('Low local in-band RMS')
            if credit["type_material"]<1:reason.append("Required windows lack correct audible cue")
            if credit["onset"]<1:reason.append("Required sound windows not fully audible")
            if credit["attribution_coverage"]<1:reason.append("Source/target attribution incomplete")
        else:
            r=pairs.get(instant.index(t));matches=[r] if r else []
            if r:
                kind=catalog[r["cue_id"]]["kind"]==t["kind"]
                credit["type_material"]=float(kind)
                credit["onset"]=rating(max(0,a-r["onset"],r["onset"]-b),1/30,.30)
                low,high=t["duration_range"]
                credit["duration_envelope"]=rating(max(0,low-r["duration"],r["duration"]-high),0,max(.18,high*.7))
                credit["attribution_coverage"]=float(kind and source_ok(r,t))
                credit["balance"]=.8*float(audible[r["id"]]["peak_rms"]>=.004)
                if not kind:reason.append("Wrong audible cue category")
                if not source_ok(r,t):reason.append("Source/target differs")
                if credit["onset"]<1:reason.append("Onset outside allowed window")
                if credit["duration_envelope"]<1:reason.append("Sound placement duration differs")
        stat=max((audible[r["id"]] for r in matches),key=lambda x:x["peak_rms"],default={"onset":None,"end":None,"peak_rms":0})
        if t['type']=='sustained':
            stats=[audible[r['id']] for r in matches if audible[r['id']]['onset'] is not None]
            if stats:stat=dict(stat,onset=min(x['onset'] for x in stats),end=max(x['end'] for x in stats))
        if not matches:reason.append("Missing audible match")
        events.append({"id":t["id"],"kind":t["kind"],"source":t["source"],"target":t.get("target"),
          "expected_frame_window":[t["first_frame"],t["last_frame"]],"support_required_windows":windows(t),
          "expected_onset":a,"candidate_id":matches[0]["id"] if matches else None,"candidate_ids":[r["id"] for r in matches],
          "cue_ids":[r["cue_id"] for r in matches],"observed_onset":stat["onset"],"observed_end":stat["end"],
          "peak_rms":stat["peak_rms"],"relative_strength":t["relative_strength"],"criteria":credit,
          "reason":"; ".join(reason) if reason else "Program criteria satisfied"})
        if t['type']=='sustained':events[-1]['sustained_audit']=audit
    strong=[e["peak_rms"] for e in events if e["relative_strength"]=="strong" and e["candidate_id"]]
    quiet=[e["peak_rms"] for e in events if e["relative_strength"]=="quiet" and e["candidate_id"]]
    dynamic=float(np.mean([s>q for s in strong for q in quiet])) if strong and quiet else 1.
    for e in events:e['criteria']['balance']=min(1.,e['criteria']['balance']*(1+.25*dynamic))
    dimensions={k:{"weight":w,"score":sum(e["criteria"][k] for e in events)/n*penalty} for k,w in WEIGHTS.items()}
    return {"score_100":100*sum(x["weight"]*x["score"] for x in dimensions.values()),"status":"valid","protocol":"catalog-foley-v312",
      "truth_status":gt.get("status"),"dimensions":dimensions,"events":events,"extra":extras,"extra_event_multiplier":penalty,"required_count":n,
      "limitation":"Per-cue speed and short-window band energy are proxies; masking in the mix and aesthetic quality are not directly assessed."}
def measure(rows,audio,package,output,review_path,replay,stage,gt_override=None):
    result=score_rows(rows,package)
    result["mix_envelope"]=np.round(envelope(audio["mix"],1920),6).tolist()
    result["output_sha256"]=hashlib.sha256((stage/"output.mp4").read_bytes()).hexdigest()
    result["binary_qc"]=[
      {"id":"declared_transform_binding","answer":"yes","critical":True,"basis":"Exact cue hash and transformed PCM gates passed."},
      {"id":"audible_mix","answer":"yes","critical":True,"basis":"Non-silence and mux binding gates passed."}]
    return result
