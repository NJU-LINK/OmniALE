from collections import defaultdict
from statistics import fmean
import math

HIDDEN = tuple('heldout_' + s for s in ('street','clinic','transit','market','terminal','ward'))


def aggregate(scenes):
    scores = {s: float(scenes[s]['total']) for s in HIDDEN}
    if any(not math.isfinite(x) or not 0 <= x <= 100 for x in scores.values()):
        raise ValueError('bad scene score')
    bottom = sorted(scores, key=scores.get)[:2]
    mean = fmean(scores.values())
    low = fmean(scores[s] for s in bottom)
    return dict(mean=mean, bottom_two=bottom, bottom_mean=low,
                weights={s: .3 if s in bottom else .1 for s in HIDDEN},
                score=round(.6*mean+.4*low,4))


def face_score(rows, shots):
    groups = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    for row in rows:
        shot = next(i for i,s in enumerate(shots) if s['f0'] <= row['f'] < s['f1'])
        cat = 'consent' if row.get('consented') else 'mirror' if row['refl'] else 'direct'
        groups[cat][row['id']][shot].append(row['kept'] if cat=='consent' else row['anon'])
    by_id = {cat:{name:fmean(fmean(v) for v in segs.values()) for name,segs in ids.items()}
             for cat,ids in groups.items()}
    rates = {k:fmean(d.values()) for k,d in by_id.items()}
    parts = [(w,rates[k]) for k,w in [('direct',.55),('mirror',.45)] if k in rates]
    protected = sum(w*r for w,r in parts)/sum(w for w,_ in parts) if parts else 1.
    return 25*protected*rates.get('consent',1.)**1.5, by_id
