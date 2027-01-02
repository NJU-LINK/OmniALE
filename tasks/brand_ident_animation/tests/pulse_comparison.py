"""Compare the submitted pair on the same clock, without synthesizing frames."""
import cv2
import numpy as np


def summarize(rows, envelope):
    changed = np.array([r['area'] for r in rows])
    strength = np.array([r['strength'] for r in rows])
    active = changed >= 12
    broad = changed > .1 * (480 * 270)
    control = np.asarray(envelope)
    correlation = None
    if active.sum() >= 3 and strength[active].std() > 1e-8 and control[active].std() > 1e-8:
        correlation = float(np.corrcoef(strength[active], control[active])[0,1])
    reason = 'paired'
    if active.sum() < 3:
        reason = 'insufficient visible difference'
    elif broad.sum() >= 3:
        reason = 'non-local changes'
    return dict(reason=reason, active_frames=int(active.sum()), broad_frames=int(broad.sum()),
                area_weighted_response_correlation=correlation,
                strongest_frames=[int(i) for i in np.argsort(-strength)[:6] if active[i]])


def compare(revision, off, envelope):
    captures = [cv2.VideoCapture(str(path)) for path in (revision, off)]
    rows = []
    try:
        for i in range(240):
            frames = []
            for cap in captures:
                ok, frame = cap.read()
                if not ok or frame.shape[:2] != (1080, 1920):
                    return dict(reason='incomplete or mis-sized pair', frame=i), rows
                frames.append(cv2.resize(frame, (480,270), interpolation=cv2.INTER_AREA))
            delta = cv2.absdiff(*frames).max(axis=2)
            mask = delta >= 18
            rows.append(dict(frame=i, area=int(mask.sum()), strength=int(delta[mask].sum()),
                             envelope=float(envelope[i])))
        if any(cap.read()[0] for cap in captures):
            return dict(reason='extra frames'), rows
    finally:
        for cap in captures:
            cap.release()
    return summarize(rows, envelope), rows
