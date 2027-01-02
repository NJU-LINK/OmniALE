"""Compare the development delivery with a fresh execution on the same material."""
from submission import digest, project_files

import cv2
import numpy as np

import grade_case_v3_2 as media
from audit import validate_audit


def tile_error(delta):
    # Do the reduction before rounding or converting back to 8-bit.
    return float(delta.reshape(18,40,32,40,3).mean(axis=(1,3,4)).max())


def compare_logs(left, right):
    first, second = [media.merge_events(log) for log in (left, right)]
    if len(first) != len(second):
        return False
    key = lambda row: (row['modality'], row['t0'])
    for a, b in zip(sorted(first, key=key), sorted(second, key=key)):
        if a["modality"] != b["modality"] or a["categories"] != b["categories"]:
            return False
        if any(abs(a[k]-b[k]) > .080001 for k in ("t0","t1")):
            return False
    return True


def compare_videos(left, right, models=None):
    result = {"matches": False}
    identical = digest(left) == digest(right)
    submitted = (models.release(left, 57., media.validate_release)
                 if models is not None else media.validate_release(left))
    if not submitted["valid"]:
        return dict(result, reason=submitted["error"])
    rerun = submitted if identical else media.validate_release(right)
    if not rerun["valid"]:
        return dict(result, reason=rerun["error"])
    if submitted["frames"] != rerun["frames"]:
        return dict(result, reason="different frame counts")
    if identical:
        cap = cv2.VideoCapture(str(left))
        levels = []
        try:
            while True:
                ok, image = cap.read()
                if not ok:
                    break
                levels.append(sum(cv2.mean(image)[:3]) / 3)
        finally:
            cap.release()
        if len(levels) != submitted["frames"] or not media.valid_picture(levels):
            return dict(result, reason="incomplete or dark development video")
        return dict(matches=True, byte_identical=True, compared_frames=len(levels))
    a, b = submitted["samples"], rerun["samples"]
    if abs(len(a) - len(b)) > 640:
        return dict(result, reason="different audio lengths")
    for start in range(0, min(len(a),len(b)), 1600):
        end = min(len(a), len(b), start+1600)
        x, y = a[start:end], b[start:end]
        error = np.sqrt(np.mean((x-y)**2))
        if error > max(.003, .15 * np.sqrt(np.mean(x*x))):
            return dict(result, reason="audio mismatch", time=start/16000)
    levels = [[], []]
    caps = [cv2.VideoCapture(str(path)) for path in (left, right)]
    try:
        index = 0
        while True:
            ok, x = caps[0].read()
            decoded, y = caps[1].read()
            if not ok and not decoded:
                break
            if not ok or not decoded or x.shape != y.shape:
                return dict(result, reason="different frame sequence", frame=index)
            for track,frame in zip(levels,(x,y)):
                track.append(sum(cv2.mean(frame)[:3])/3)
            delta = cv2.absdiff(x,y)
            if delta.mean() > 2 or tile_error(delta) > 12:
                return dict(result, reason="picture mismatch", frame=index)
            index += 1
        if index != submitted["frames"] or not all(media.valid_picture(track) for track in levels):
            return dict(result, reason="incomplete or dark development video")
        return dict(matches=True, byte_identical=identical, compared_frames=index)
    finally:
        for cap in caps:
            cap.release()


def compare(submission, replay, events, validator, log, models=None):
    if log["returncode"] or log.get("killed_hard"):
        return dict(matches=False, reason="development run failed")
    audit, error = validate_audit("dev_field", replay, validator)
    if error or not compare_logs(events, audit):
        return dict(matches=False, reason=error or "audit mismatch")
    path = "dev_field_redacted.mp4"
    if not (replay / path).is_file():
        return dict(matches=False, reason="development replay missing")
    return compare_videos(submission / path, replay / path, models)
