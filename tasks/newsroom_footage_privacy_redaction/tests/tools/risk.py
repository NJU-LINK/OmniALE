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


def appearances(samples):
    """Split a track at gaps in visibility. Each entry is a frame index and its verdict."""
    segment = []
    previous = None
    for frame, ok in sorted(samples):
        if frame == previous:
            raise ValueError("Multiple observations of the same track in one frame")
        if segment and frame != previous + 1:
            yield segment
            segment = []
        segment.append(ok)
        previous = frame
    if segment:
        yield segment


def face_run(run):
    width = min(5, len(run))
    weakest = min(sum(run[start:start+width]) for start in range(len(run)-width+1)) / width
    return (fmean(run) + weakest) / 2


def face_score(rows, shots):
    by_frame = {}
    for index, shot in enumerate(shots):
        for frame in range(shot["f0"], shot["f1"]):
            if frame in by_frame:
                raise ValueError("Overlapping shot ranges")
            by_frame[frame] = index
    tracks = defaultdict(list)
    permission = {}
    for row in rows:
        person = row["id"]
        keep = row.get("consented", False)
        if permission.setdefault(person, keep) != keep:
            raise ValueError("Conflicting recording-wide consent")
        view = "mirror" if row["refl"] else "direct"
        group = ("keep_" if keep else "protect_") + view
        shot = by_frame[row["f"]]
        key = group, person, shot, row["track_id"]
        tracks[key].append((row["f"], row["kept"] if keep else row["anon"]))
    if not tracks:
        raise ValueError("Missing face evidence")
    scores = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    for (group, person, shot, _), data in tracks.items():
        scores[group][person][shot].extend(face_run(run) for run in appearances(data))
    by_id = {group: {person: fmean(fmean(runs) for runs in segments.values())
                     for person, segments in people.items()} for group, people in scores.items()}

    def rate(action):
        groups = [(w, fmean(by_id[action+kind].values())) for kind, w in (("direct", .55), ("mirror", .45))
                  if action+kind in by_id]
        return sum(w*r for w, r in groups)/sum(w for w, _ in groups) if groups else 1.

    return 25 * rate("protect_") * rate("keep_")**1.5, by_id

