"""Cross-format musical correspondence without fitting performance to reference."""
from collections import defaultdict
from settings import RUBRIC
import bisect
import statistics
from .symbolic import event_matches, notation_score

RULE = RUBRIC["layer1"]["symbolic"]

def score_to_performance(score,performance):
    if not score or not performance or len(score)!=len(performance):return False
    a=defaultdict(list);b=defaultdict(list)
    for n in score:a[n['pitch']].append(n)
    for n in performance:b[n['pitch']].append(n)
    if set(a)!=set(b) or any(len(a[p])!=len(b[p]) for p in a):return False
    mapping=[]
    for p in a:
        mapping += list(zip(sorted(a[p],key=lambda n:n['onset']),sorted(b[p],key=lambda n:n['onset'])))
    # Rubato is legal; materially reversed non-simultaneous score events are not.
    for s,p in mapping:
        for t,q in mapping:
            if t['onset']-s['onset']>RULE['notation_tolerance_beats'] and p['onset']-q['onset']>RULE['onset_seconds']:return False
    return True

def normalized_equal(a,b):
    return bool(a and b and notation_score(a,b,beat_scales=(1.,),allow_pickup=False)['f1']==1)


def duration_diagnostics(native,performance):
    """Compare notation playback and declared MIDI under their own tempo map.

    Native playback retains written articulations. This is diagnostic only:
    local tempo and legitimate articulation are not uniquely inferable from
    onset anchors. No private reference offsets or fixed fingering enter it.
    """
    result={'scored':False,'mapping_available':False,'events':[],
            'scope':'Reopened notation playback versus declared performance; onset-derived local tempo mapping, not reference recording matching.'}
    if not score_to_performance(native,performance):
        result['reason']='Pitch multiplicity or ordering differs';return result
    a=defaultdict(list);b=defaultdict(list)
    for n in native:a[n['pitch']].append(n)
    for n in performance:b[n['pitch']].append(n)
    pairs=[]
    for pitch in sorted(a):pairs.extend(zip(sorted(a[pitch],key=lambda n:n['onset']),sorted(b[pitch],key=lambda n:n['onset'])))
    grouped=defaultdict(list)
    for x,y in pairs:grouped[round(x['onset'],6)].append(y['onset'])
    anchors=sorted((x,statistics.median(y)) for x,y in grouped.items())
    if len(anchors)<2 or any(y[1]<=x[1] for x,y in zip(anchors,anchors[1:])):
        result['reason']='Insufficient strictly ordered tempo anchors';return result
    positions=[x[0] for x in anchors]
    def warp(value):
        i=max(0,min(len(anchors)-2,bisect.bisect_right(positions,value)-1))
        x,y=anchors[i];xx,yy=anchors[i+1]
        return y+(value-x)*(yy-y)/(xx-x)
    for x,y in pairs:
        expected=warp(x['offset'])-warp(x['onset']);actual=y['offset']-y['onset']
        result['events'].append({'pitch':y['pitch'],'onset':y['onset'],
            'mapped_native_duration':expected,'declared_duration':actual,
            'duration_ratio':actual/expected if expected>0 else None})
    result['mapping_available']=True
    result['reason']='Duration differences reported without assuming unique articulation'
    return result
