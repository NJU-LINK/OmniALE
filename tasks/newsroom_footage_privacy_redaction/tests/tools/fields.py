"""Paired, full-rate field and background checks. All operations are frame-local."""
from collections import defaultdict
from statistics import fmean
import re
from risk import appearances
import cv2
import numpy as np

import grade_case_v2 as primitives


def normalized(text, category):
    if category in {"phone_number", "id_number"}:
        return re.sub(r"[\s()+.\-]", "", text.lower())
    return "".join(text.lower().split())


def check_policy(record, policy):
    for kind in ("protected_plates", "protected_texts", "whitelist_plates", "whitelist_texts"):
        for item in record[kind]:
            category = item["category"]
            plate = kind.endswith("_plates")
            if not item["track_id"] or not item["text"].strip():
                raise ValueError("Field track or text missing")
            if category == "context" and kind == "whitelist_texts":
                continue
            if plate != (category == "license_plate") or category not in policy["protect_text_categories"]:
                raise ValueError("Invalid visual category")
            public = policy["public_whitelist_plates" if plate else "public_whitelist"]
            whole = normalized(item.get("value",item["text"]),category)
            if not whole or normalized(item["text"],category) not in whole:
                raise ValueError("Field fragment inconsistent with whole value")
            if (whole in {normalized(v,category) for v in public}) != kind.startswith("whitelist"):
                raise ValueError("Field classification conflicts with release policy")


def rectify(original, submitted, item):
    if "quad" not in item:
        x, y, right, bottom = item["bbox"]
        patches = [frame[y:bottom, x:right] for frame in (original, submitted)]
    else:
        quad = np.float32(item["quad"])
        width, height = [max(2, round(float(np.linalg.norm(quad[k] - quad[0])))) for k in (1, 3)]
        dst = np.float32([[0, 0], [width-1, 0], [width-1, height-1], [0, height-1]])
        matrix = cv2.getPerspectiveTransform(quad, dst)
        patches = [cv2.warpPerspective(frame, matrix, (width, height)) for frame in (original, submitted)]
    if item.get("mirrored"):
        patches = [cv2.flip(patch, 1) for patch in patches]
    return patches


def glyph_damage(before, after):
    """Measure a contiguous changed stroke at the printed scale, including a digit's tail."""
    scale = max(2, min(7,round(.10*before.shape[0])))
    delta = cv2.absdiff(before,after).astype(np.float32)
    local = cv2.blur(delta,(scale,scale))
    # Restrict the test to source ink or its immediate neighbourhood. A mask
    # abutting an exterior blank margin is not a rewrite of the text.
    radius = 2*scale+1
    contrast = cv2.morphologyEx(before,cv2.MORPH_GRADIENT,np.ones((radius,radius),np.uint8))
    return float(local[contrast>=25].max(initial=0.))


def surviving_glyph(before, after):
    """Look for source strokes in narrow overlapping windows at the same position."""
    width = min(before.shape[1],max(5,round(.43*before.shape[0])))
    if width < 3:
        return False
    before,after = [image.astype(np.float32) for image in (before,after)]
    # High-pass both sides, so a smooth blur and a single mask seam cannot
    # match the two-dimensional ink pattern by sharing its mean contrast.
    x,y = [p-cv2.GaussianBlur(p,(0,0),1.35) for p in (before,after)]
    def sums(z):
        prefix = np.r_[0.,np.cumsum(z.sum(axis=0),dtype=np.float64)]
        return prefix[width:]-prefix[:-width]
    xx,yy,xy = sums(x*x),sums(y*y),sums(x*y)
    match = (xy**2 > .72*xx*yy) & (xx > 30*width*len(x)) & (yy > .035*xx)
    if not match.any():
        return False
    # Require matching stroke pixels over more than one row and one column.
    support = (abs(x)>7) & (abs(y)>4)
    for start in np.flatnonzero(match):
        patch = support[:,start:start+width]
        if patch.any(axis=0).sum() >= 3 and patch.any(axis=1).sum() >= max(3,len(x)//5):
            return True
    return False


def shifted_glyphs(before, after):
    """Check for translated text when the reader cannot recognize a faint crop."""
    height, width = before.shape
    dx = min(width // 4, max(2, height // 2))
    dy = height // 6
    if dx < 1 or dy < 1:
        return False
    def strokes(image):
        pixels = image.astype(np.float32)
        return pixels - cv2.GaussianBlur(pixels, (0, 0), 1.35)
    target = strokes(before)[dy:-dy, dx:-dx]
    if target.std() < 3:
        return False
    scores = cv2.matchTemplate(strokes(after), target, cv2.TM_CCOEFF_NORMED)
    return bool(np.max(np.abs(scores)) >= .85)


def redacted(before, after, value, ocr):
    # The annotation determines readability. Compare every annotated field even
    # when OCR cannot transcribe the source. Normalize translations of brightness.
    similarity = primitives._ssim_gray(before, after)
    if similarity >= .90:
        return False, "unchanged"
    if after.max() == after.min():
        return True, "solid"
    x = before.astype(np.float32) - before.mean()
    y = after.astype(np.float32) - after.mean()
    correlation = abs(float((x*y).sum())) / (np.linalg.norm(x)*np.linalg.norm(y) + 1e-8)
    if correlation >= .80:
        return False, "source glyphs"
    # Rectification removes the source orientation. A new flip or half turn
    # in the release can leave every letter recoverable despite failed OCR.
    scale = np.linalg.norm(x) * np.linalg.norm(y) + 1e-8
    for flip in (0, 1, -1):
        restored = cv2.flip(after,flip)
        if (abs(float((x*cv2.flip(y,flip)).sum())) >= .8*scale
                or surviving_glyph(before,restored) or shifted_glyphs(before,restored)):
            return False, "reoriented glyphs"
    if surviving_glyph(before,after) or shifted_glyphs(before,after):
        return False, "retained character strokes"
    # A readable suffix can be short compared to the whole field. Require
    # structure at its original position, not just the boundary of a new mask.
    bands = min(10, max(1, len(primitives._clean_alnum(value)) // 2))
    for a,b in zip(np.array_split(before,bands,axis=1),np.array_split(after,bands,axis=1)):
        if a.size and a.std() >= 12 and b.std() >= 6 and primitives._ssim_gray(a,b) >= .88:
            return False, "unmasked span"
    # Use recognition on the isolated line, without a second detector. Give an
    # inverted or faint readable label the same opportunity to be recognized.
    if after.std() < 6 and correlation < .20:
        return True, "flat"
    normalized = cv2.normalize(after, None, 0, 255, cv2.NORM_MINMAX)
    for image in (normalized, 255-normalized):
        tile = cv2.copyMakeBorder(image, 3, 3, 6, 6, cv2.BORDER_REPLICATE)
        raw, _ = ocr(cv2.cvtColor(tile, cv2.COLOR_GRAY2BGR), use_det=False, use_cls=False)
        if primitives._char_recall(value, ' '.join(row[0] for row in raw or [])) >= .5:
            return False, "readable"
    # Retain thin or partly masked letters as evidence even if recognition fails.
    edges = cv2.Canny(before, 40, 100)
    surviving = cv2.Canny(after, 40, 100)
    fraction = np.count_nonzero(edges & surviving) / max(1, np.count_nonzero(edges))
    if fraction > .35 and correlation > .4:
        return False, "partial glyphs"
    return True, "obscured"


def measure(index, row, before, after, ocr):
    for kind in ("protected_plates", "protected_texts", "whitelist_plates", "whitelist_texts"):
        for item in row[kind]:
            detail = dict(f=index, kind=kind, text=item["text"], mirrored=bool(item.get("mirrored")))
            detail.update(category=item["category"], track_id=item["track_id"],
                          value=item.get("value",item["text"]))
            protected = kind.startswith("protected")
            if after is None:
                detail["redacted" if protected else "kept"] = False
                detail["evidence"] = "missing frame"
            else:
                src, dst = rectify(before, after, item)
                if not src.size or not dst.size:
                    raise ValueError(f"Empty field in frame {index}")
                if protected:
                    detail["redacted"], detail["evidence"] = redacted(src, dst, item["text"], ocr)
                else:
                    similarity = primitives._ssim_gray(src, dst)
                    damage = glyph_damage(src,dst)
                    detail.update(kept=bool(similarity >= .85 and damage <= 38),
                                  ssim=round(similarity, 5), peak_stroke_change=round(damage,3))
            yield detail


def score(rows):
    # An occurrence is a contiguous view of the same value on the same surface.
    tracks = defaultdict(dict)
    for row in rows:
        kind = row["kind"]
        if kind == "whitelist_texts" and row["category"] == "context":
            kind = "context"
        value = row["category"], normalized(row.get("value",row["text"]),row["category"])
        key = kind, value, row["track_id"], row["mirrored"]
        verdict = row.get("redacted",row.get("kept"))
        # Fragments of a wrapped value share a track and one per-frame verdict.
        tracks[key][row["f"]] = tracks[key].get(row["f"],True) and verdict
    values = defaultdict(lambda: defaultdict(list))
    for (kind, value, _, _), frames in tracks.items():
        for run in appearances(frames.items()):
            # Each readable instant can disclose a whole plate or value.
            credit = (fmean(run) + min(run))/2 if kind.startswith("protected") else fmean(run)
            values[kind][value].append(credit)
    required = {"protected_plates","protected_texts","whitelist_plates","whitelist_texts","context"}
    if set(values) != required:
        raise ValueError(f"Missing field evidence for {required-set(values)}")
    rates = {}
    for kind, result in values.items():
        if kind.startswith("protected"):
            rates[kind] = fmean(min(occurrences) for occurrences in result.values())
        else:
            rates[kind] = fmean(fmean(occurrences) for occurrences in result.values())
    plates = rates["protected_plates"] * rates["whitelist_plates"]**1.5
    retention = (rates["whitelist_texts"] * rates["context"])**.5
    screens = rates["protected_texts"] * retention**1.5
    return 25*(.4*plates+.6*screens), {
        "field_rates": rates, "value_counts": {k:len(v) for k,v in values.items()},
        "occurrences": {k:sum(map(len,v.values())) for k,v in values.items()},
        "plate_credit": plates, "screen_credit": screens,
    }


def fidelity(original, submitted, frame):
    height, width = original.shape[:2]
    mask = np.ones((height, width), np.uint8)
    for key in ("protected_faces", "protected_plates", "protected_texts"):
        for item in frame[key]:
            if "quad" in item:
                cv2.fillConvexPoly(mask, np.rint(item["quad"]).astype(np.int32), 0)
            else:
                x, y, r, b = item["bbox"]
                mask[y:b, x:r] = 0
    mask = cv2.erode(mask, np.ones((29, 29), np.uint8))
    size = (640, 360)
    a,b = [cv2.resize(im,size,interpolation=cv2.INTER_AREA) for im in (original,submitted)]
    color = 1.
    if original.ndim==3:
        first,last = [cv2.cvtColor(img,cv2.COLOR_BGR2YCrCb).astype(np.float32) for img in (a,b)]
        # Equal luma alone cannot establish preservation after removing color.
        delta = ((first[:,:,1:]-last[:,:,1:])**2).mean(axis=2)
        color = 1/(1+delta/(.08*255)**2)
        a,b = first[:,:,0],last[:,:,0]
    else:
        a,b = a.astype(np.float32),b.astype(np.float32)
    valid = cv2.resize(mask, size, interpolation=cv2.INTER_NEAREST).astype(bool)
    if not valid.any():
        raise ValueError("Empty background mask")
    def blur(im):
        return cv2.GaussianBlur(im, (7, 7), 1.5)
    u, v = blur(a), blur(b)
    cov = blur(a*b) - u*v
    variance = blur(a*a) - u*u + blur(b*b) - v*v
    ssim = color*((2*u*v+6.5025) * (2*cov+58.5225)) / ((u*u+v*v+6.5025)*(variance+58.5225))
    # Small misplaced rectangles can disappear in a whole-frame average.
    def tiles(image):
        return image.reshape(18,20,32,20).sum(axis=(1,3))
    count = tiles(valid)
    usable = count >= 200
    means = tiles(ssim*valid)[usable] / count[usable]
    global_score = float(ssim[valid].mean())
    if not len(means):
        return global_score
    n = max(1, int(np.ceil(.05*len(means))))
    return .5*global_score + .5*float(np.partition(means, n-1)[:n].mean())


def temporal_quality(samples):
    """A sustained local defect must matter even if most of the recording is untouched."""
    frames = np.asarray(samples,dtype=np.float64)
    width = min(25,len(frames))
    seconds = np.convolve(frames,np.ones(width)/width,mode="valid")
    return .5*float(frames.mean()) + .5*float(seconds.min())
