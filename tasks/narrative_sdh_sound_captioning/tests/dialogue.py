"""Compare words, display timing and speaker attributions on the released timelines."""
from collections import Counter, defaultdict
import re
import unicodedata

import numpy as np
from scipy.optimize import linear_sum_assignment
import sdh_v4 as sdh


def clean(s):
    return ' '.join(unicodedata.normalize('NFKC', s).casefold().split()) if isinstance(s, str) else ''


def name_ok(value, reel, person, gt):
    variants = gt.get('name_variants', {}).get(reel, {}).get(person)
    if variants:
        return clean(value) in {clean(n) for n in variants}
    return isinstance(value,str) and bool(re.fullmatch(gt['named_speakers'][reel][person], value, re.I))


def roster(submitted):
    people, invalid = {}, []
    for i, row in enumerate(submitted, 1):
        sid = row.get('id') if isinstance(row, dict) else None
        if not clean(sid) or clean(sid) in people:
            invalid.append(i)
            continue
        people[clean(sid)] = row
    return people, invalid


def timed_rows(rows, limit):
    valid, invalid = [], []
    for i, row in enumerate(rows, 1):
        if isinstance(row, dict):
            a, b = row.get('t_start'), row.get('t_end')
            if (type(a) in (int, float) and type(b) in (int, float)
                    and 0 <= a < b <= limit and clean(row.get('speaker'))):
                valid.append((a, b, row['speaker'].strip(), row.get('text'), i))
                continue
        invalid.append(i)
    return sorted(valid, key=lambda x: x[0]), invalid


def diarize(turns, rows, duration):
    # Frame collars are local to one voice. Another speaker's cut cannot erase it.
    frame = sdh.FRAME_S
    frames = int(np.ceil(duration / frame)) + 1
    ref = sorted({t['speaker'] for t in turns})
    hyp = sorted({v[2] for v in rows})
    active = np.zeros((len(ref), frames), dtype=bool)
    tolerant = np.zeros_like(active)
    reported = np.zeros((len(hyp), frames), dtype=bool)
    spans = []
    for t in turns:
        idx = ref.index(t['speaker'])
        a, b = (round(t[k] / frame) for k in ('start','end'))
        collar = min(round(sdh.DER_COLLAR_S / frame), (b-a)//4)
        active[idx, a+collar:b-collar] = True
        tolerant[idx, max(0,a-collar):b+collar] = True
        spans.append((idx, a+collar, b-collar))
    for a,b,s,_,_ in rows:
        reported[hyp.index(s), round(a/frame):round(b/frame)] = True
    overlap = active.astype(float) @ reported.astype(float).T
    mapping = {}
    for i,j in zip(*linear_sum_assignment(overlap, maximize=True)):
        if overlap[i,j] > 0:
            mapping[hyp[j]] = ref[i]
    # A wrong speaker in a reference core is a substitution, never miss + false alarm.
    correct = np.zeros_like(active)
    extras = np.zeros(frames, dtype=int)
    for j, sid in enumerate(hyp):
        if sid in mapping:
            k = ref.index(mapping[sid])
            correct[k] = active[k] & reported[j]
            extras += reported[j] & ~tolerant[k]
        else:
            extras += reported[j]
    remaining = (active & ~correct).sum(0)
    confusion = np.minimum(remaining, extras)
    miss = int((remaining-confusion).sum())
    fa = int((extras-confusion).sum())
    conf = int(confusion.sum())
    total = int(active.sum())
    trouble = {i for i,(k,a,b) in enumerate(spans) if not correct[k,a:b].all()}
    return mapping, dict(ref_speech_s=round(total*frame,2), miss_s=round(miss*frame,2),
                         false_alarm_s=round(fa*frame,2), confusion_s=round(conf*frame,2),
                         ref_speakers=ref, hyp_speakers=hyp, mapping=mapping,
                         turn_core_frames=[b-a for _,a,b in spans],
                         der=round((miss+fa+conf)/max(1,total),6)), trouble


def align(ref, pred):
    """Unit edit costs. Backtracking keeps shared errors at their reference position."""
    if ref == pred:
        return dict(enumerate(range(len(ref)))), Counter()
    a = np.empty((len(ref)+1, len(pred)+1), dtype=np.int32)
    a[:,0] = np.arange(len(ref)+1)
    a[0] = np.arange(len(pred)+1)
    # Vectorize substitution and deletion. Prefix minimum allows any run of insertions.
    ids = {w:i for i,w in enumerate(set(ref+pred))}
    h = np.array([ids[x] for x in pred])
    idx = np.arange(len(pred)+1)
    for i, token in enumerate(ref,1):
        a[i,1:] = np.minimum(a[i-1,1:] + 1, a[i-1,:-1] + (h != ids[token]))
        a[i] = np.minimum.accumulate(a[i]-idx)+idx
    i,j = len(ref),len(pred)
    same, surplus = {}, Counter()
    while i or j:
        if i and j and a[i,j] == a[i-1,j-1]+int(ref[i-1]!=pred[j-1]):
            i,j = i-1,j-1
            if ref[i]==pred[j]:
                same[i] = j
        elif j and a[i,j] == a[i,j-1]+1:
            j -= 1
            surplus[i] += 1
        else:
            i -= 1
    return same, surplus


def token_rows(turns):
    words, indices = [], []
    for i, turn in enumerate(turns):
        part = sdh.normalize_en(turn['text'])
        words.extend(part)
        indices.extend([i] * len(part))
    return words, indices


def order_overlaps(tokens, locations, turns, by_turn, display=False):
    """Accept either display order of two overlapping speakers, including partial turns."""
    for i, (a, b) in enumerate(zip(turns, turns[1:])):
        if a['end'] <= b['start'] or a['speaker'] == b['speaker']:
            continue
        left, right = sdh.normalize_en(a['text']), sdh.normalize_en(b['text'])
        if not left or not right or left == right:
            continue
        middle = by_turn[i+1][0]
        if tokens[middle-len(left):middle+len(right)] == left+right:
            continue
        if display:
            for j in range(max(0,middle-32),min(len(tokens),middle)):
                if j and locations[j-1][0]==locations[j][0]:
                    continue
                end=j+1
                while end<len(tokens) and locations[end][0]==locations[j][0]:
                    end+=1
                if end<=middle:
                    continue
                x,y = middle-j,end-middle
                if x<=len(left) and y<=len(right) and tokens[j:end]==right[:y]+left[-x:]:
                    for seq in (tokens,locations):
                        seq[j:end]=seq[j+y:end]+seq[j:j+y]
                    break
        else:
            start=middle-len(left)
            end=middle+len(right)
            if tokens[start:end]==right+left:
                for seq in (tokens,locations):
                    seq[start:end]=seq[start+len(right):end]+seq[start:start+len(right)]


def cue_words(cues):
    tokens, locations = [], []
    for i,cue in enumerate(cues):
        label = []
        for line,labels in cue['pieces']:
            if labels:
                label = labels
            words = sdh.normalize_en(line)
            tokens.extend(words)
            locations.extend([(i,label)]*len(words))
    return tokens, locations


def resolve_label(label, people, mapping, gt, reel):
    identity = clean(label)
    for sid, ref in mapping.items():
        if clean(sid) == identity:
            return ref
    for ref in gt['named_speakers'].get(reel, {}):
        if name_ok(label,reel,ref,gt):
            return ref
    matches = {ref for sid,ref in mapping.items() if identity and
               identity == clean(people.get(clean(sid),{}).get('name'))}
    return next(iter(matches)) if len(matches)==1 else None


def compare(cues, gt, manifest, durations):
    per, diar, named = {}, {}, []
    errors = total = active = wrong = 0
    for reel, limit in durations.items():
        reel_rows = manifest['reels'][reel]
        people, bad_people = roster(reel_rows['speakers'])
        turns = sorted([u for u in gt['dialogue'] if u['reel']==reel], key=lambda u:u['start'])
        rows, bad_rows = timed_rows(reel_rows['dialogue'], limit)
        mapping, meta, trouble = diarize(turns, rows, limit)
        identities = {ref: sid for sid,ref in mapping.items()}
        for person in gt.get('named_speakers',{}).get(reel,{}):
            sid = identities.get(person)
            value = people.get(clean(sid),{}).get('name')
            named.append(dict(reel=reel, ref=person, mapped_hyp=sid, hyp_name=value,
                              correct=name_ok(value,reel,person,gt)))
        meta.update(invalid_turns=len(bad_rows), invalid_indices=bad_rows, invalid_speakers=bad_people)
        diar[reel] = meta
        active += meta['ref_speech_s']
        wrong += sum(meta[k] for k in ('miss_s','false_alarm_s','confusion_s'))
        blocks = sorted(cues[reel], key=lambda c:c['start'])
        ref, timing = token_rows(turns)
        display, positions = cue_words(blocks)
        entries = [(word,a,b) for a,b,sid,txt,_ in rows
                   for word in sdh.normalize_en(txt if isinstance(txt,str) else '')]
        words = [e[0] for e in entries]
        by_turn = defaultdict(list)
        for k,i in enumerate(timing):
            by_turn[i].append(k)
        order_overlaps(display, positions, turns, by_turn, display=True)
        order_overlaps(words, entries, turns, by_turn)
        sm, si = align(ref,display)
        mm, mi = align(ref,words)
        windows = []
        for u in turns:
            default = [(u['start'],u['end'],len(sdh.normalize_en(u['text'])))]
            for a,b,n in u.get('display_spans',default):
                # A display cue may extend beyond one speaker's acoustic turn.
                lo, hi = max(a,u['start']), min(b,u['end'])
                if hi <= lo:
                    raise ValueError('Display span outside the corresponding speech')
                windows.extend([(lo,hi)]*n)
        if len(windows)!=len(ref):
            raise ValueError('Display span count disagrees with transcript')
        text_loss = (set(range(len(ref))) - sm.keys()) | (set(range(len(ref))) - mm.keys())
        drift, identity = set(), set()
        details = []
        shared = defaultdict(set)
        for k, j in sm.items():
            shared[positions[j][0]].add(turns[timing[k]]['speaker'])
        # Identical simultaneous speech can be listed in either voice order.
        concurrent = defaultdict(set)
        for i,t in enumerate(turns):
            for other in turns:
                if (other['speaker'] != t['speaker'] and other['text']==t['text']
                        and min(t['end'],other['end'])>max(t['start'],other['start'])):
                    concurrent[i].add(other['speaker'])
        for i, keys in by_turn.items():
            t = turns[i]
            person = t['speaker']
            first = next((k for k in keys if k in sm),None)
            groups = defaultdict(list)
            for k in keys:
                a,b = windows[k]
                if k in mm:
                    _, x,y = entries[mm[k]]
                    if min(y,b)+.50 < max(x,a) and i not in trouble:
                        drift.add(k)
                if k not in sm:
                    continue
                ci,labels = positions[sm[k]]
                groups[ci].append(k)
                if labels:
                    given = {resolve_label(z,people,mapping,gt,reel) for z in labels}
                    choices = {person} | concurrent[i]
                    if concurrent[i] and given and person not in given:
                        others = {resolve_label(z,people,mapping,gt,reel)
                                  for j in by_turn if j!=i and turns[j]['speaker'] in concurrent[i]
                                  for x in by_turn[j] if x in sm
                                  for z in positions[sm[x]][1]}
                        if person not in others:
                            choices = {person}
                    if i not in trouble and (len(given)!=1 or not given.intersection(choices)):
                        identity.add(k)
                elif k == first and (t.get('requires_label') or len(shared[ci])>1) and i not in trouble:
                    identity.add(k)
            for ci, ks in groups.items():
                cue = blocks[ci]
                a = min(windows[k][0] for k in ks)
                b = max(windows[k][1] for k in ks)
                x,y = cue['start'],cue['end']
                overlap = min(y,b)-max(x,a)
                if overlap < min(.50, .25*min(b-a,y-x)) - 1e-6 and (
                        abs(x-a) > .5 and abs(y-b) > .5):
                    drift.update(ks)
            bad = set(keys) & (text_loss|drift|identity)
            if bad:
                details.append(dict(turn=t.get('id',str(i+1)), affected_words=len(bad),
                                    wording=len(set(keys)&text_loss), timing=len(set(keys)&drift),
                                    labels=len(set(keys)&identity)))
        missed = text_loss|drift|identity
        insertions = sum((si|mi).values())
        spoken_ids = {clean(sid) for sid in meta['hyp_speakers']}
        roster_errors = {sid: 'unused_id' for sid in people.keys() - spoken_ids}
        named_refs = gt.get('named_speakers', {}).get(reel, {})
        invented_names = [sid for person, sid in identities.items()
                          if person not in named_refs and
                          people.get(clean(sid), {}).get('name') is not None]
        roster_errors.update({clean(sid): 'name_not_established' for sid in invented_names})
        missing_info = [sid for sid in meta['hyp_speakers'] if
                        not clean(people.get(clean(sid), {}).get('description'))]
        for sid in missing_info:
            roster_errors.setdefault(clean(sid), 'missing_roster_or_description')
        extra = len(bad_rows) + len(bad_people) + len(roster_errors)
        err = len(missed)+insertions+extra
        errors += err
        total += len(ref)
        per[reel] = dict(ref_words=len(ref),word_errors=len(text_loss),insertions=insertions,
                         mistimed_words=len(drift),mislabelled_words=len(identity),
                         invalid_rows=extra, missing_descriptions=missing_info,
                         roster_errors=dict(sorted(roster_errors.items())), errors=err, affected=details)
    der = wrong/max(active,1e-9)
    names = sum(x['correct'] for x in named)
    return (min(1,errors/max(1,total)),dict(per_reel=per,pooled=dict(ref_words=total,errors=errors,
            error_rate=errors/max(1,total))),der,dict(per_reel=diar,pooled_der=der,collar_s=sdh.DER_COLLAR_S),
            names/len(named) if named else 1.,dict(named_refs=len(named),correct=names,rows=named))
