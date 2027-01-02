"""Index report evidence and prepare bounded host attachments."""
from collections import Counter, defaultdict
import json
import math
import re

import fitz

from sport_score import POSITIONS, ROWS

CLAIMS = re.compile(r"战术|戰術|tactic|观察|觀察|observation", re.I)
CITATION = re.compile(r"(?<![A-Za-z0-9_])R(\d+)(?:S\d+)?(?![A-Za-z0-9_])|\brall(?:y|ies)\s*#?\s*(\d+)|第?\s*(\d+)\s*(?:回合|拍回合)|回合\s*(\d+)", re.I)


def text_lines(page):
    for block in page.get_text("dict", flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES)["blocks"]:
        for line in block.get("lines", ()):
            yield "".join(s["text"] for s in line["spans"]), fitz.Rect(line["bbox"])


def shot_key(rally, shot):
    return f"R{int(rally)}S{int(shot)}"


def panel(rect):
    return all(math.isfinite(value) for value in rect) and rect.width >= 20 and rect.height >= 15


def shot_regions(anchors, bounds):
    """Split equal-baseline columns before clipping. Coordinates are unrotated."""
    bands = []
    for item in anchors:
        box = item[2]
        if not bands or box.y0 - bands[-1][0][2].y0 > 2:
            bands.append([])
        bands[-1].append(item)
    for i, band in enumerate(bands):
        band.sort(key=lambda a: a[2].x0)
        top = min(a[2].y0 for a in band) if i else bounds.y0
        bottom = min(a[2].y0 for a in bands[i+1]) if i+1 < len(bands) else bounds.y1
        for col, (key, row, box) in enumerate(band):
            left = box.x0 if col else bounds.x0
            right = band[col+1][2].x0 if col+1 < len(band) else bounds.x1
            region = fitz.Rect(left, top, right, bottom) & bounds
            # Overprinted text is still a row, but neither adjacent panel may be
            # attributed to it. Retain duplicates for the uniqueness check.
            ambiguous = ((col and band[col-1][2].x1 > box.x0)
                         or (col+1 < len(band) and box.x1 > right)
                         or region.is_empty or region.height < box.height * .5)
            if ambiguous:
                region = box & bounds
            if region.is_empty or not all(math.isfinite(v) for v in region):
                continue
            yield key, row, region, ambiguous


def page_evidence(page, anchors):
    """Locate independent evidence objects in vertically ordered appendix rows."""
    bounds = page.rect * page.derotation_matrix
    images = []
    for image in page.get_image_info(hashes=True):
        rect = fitz.Rect(image["bbox"]) & bounds
        if panel(rect) and image["width"] >= 40 and image["height"] >= 30:
            images.append((rect, image["digest"].hex()))
    # A court drawn with vector paths is valid. Group adjacent paths to find its bounding region.
    drawings = [drawing["rect"] for drawing in page.get_drawings()
                if drawing["items"] and drawing["type"] in ("s", "fs")]
    for key, row, region, ambiguous in shot_regions(anchors, bounds):
        raster = [] if ambiguous else [(rect, digest) for rect, digest in images if region.contains(rect)]
        # An image-only diagram and a vector diagram use the same visible review protocol.
        # For vector coverage look for court-sized, independent line work away from photos.
        vector = [] if ambiguous else [r for r in drawings if region.contains(r) and
                  not any((r & rect).get_area() > 0 for rect, _ in raster)]
        vector_diagram = len(vector) >= 2 and any(panel(r) for r in vector) and panel(fitz.Rect(
            min(r.x0 for r in vector), min(r.y0 for r in vector),
            max(r.x1 for r in vector), max(r.y1 for r in vector)))
        # Favor the video-shaped object where there are several graphics. Every image
        # remains visible in the clip so the judge can identify the correct panel.
        image = min(raster, key=lambda it: abs(math.log((it[0].width / it[0].height) / (16 / 9))),
                    default=None)
        yield key, {"page": page.number + 1, "row": row, "region": tuple(region * page.rotation_matrix),
                    "contact_image": image[1] if image else None,
                    "diagram_candidate": vector_diagram or len({d for _, d in raster}) >= 2}


def inspect_report(doc, expected):
    entries = defaultdict(list)
    positions = defaultdict(list)
    page_texts = []
    for page in doc:
        text = page.get_text(sort=True)
        page_texts.append(text)
        # Sorted text can merge side-by-side POS lines. Use each actual line,
        # as for shot anchors, to keep the marker bound to its own shot.
        lines = list(text_lines(page))
        for rally, shot, values in POSITIONS.findall("\n".join(line for line, _ in lines)):
            fields = [part.strip() for part in values.split("|")]
            if len(fields) == 4 and all(re.fullmatch(
                    rf"{role}\s*=\s*(?:NA|\(\s*[-+\d.eE]+\s*,\s*[-+\d.eE]+\s*\))", value, re.I)
                    for role, value in zip("ABCD", fields)):
                positions[shot_key(rally, shot)].append((page.number + 1, values))
        anchors = []
        for line, box in lines:
            if ROWS.fullmatch(line) and len(fields := line.split("|")) == 9:
                anchors.append((shot_key(*fields[:2]), line, box))
        anchors.sort(key=lambda row: (row[2].y0, row[2].x0))
        if anchors:
            for key, record in page_evidence(page, anchors):
                entries[key].append(record)

    unique = {key: records[0] for key, records in entries.items()
              if key in expected and len(records) == 1}
    reused = Counter(item["contact_image"] for item in unique.values() if item["contact_image"])
    for key, record in unique.items():
        marker = positions.get(key, [])
        record["position"] = marker[0][1] if len(marker) == 1 and marker[0][0] == record["page"] else None
        record["repeated_contact"] = reused[record["contact_image"]] > 1
        record["contact_available"] = bool(record["contact_image"]) and not record["repeated_contact"]
        record["diagram_available"] = bool(record["position"] and record["diagram_candidate"])
    counts = {
        "shots_expected": len(expected), "unique_shot_rows": len(unique),
        "duplicate_shot_ids": sorted(key for key, records in entries.items() if len(records) > 1),
        "unexpected_shot_ids": sorted(entries.keys() - expected),
        "missing_contact_ids": sorted(expected - {key for key, r in unique.items() if r["contact_image"]}),
        "repeated_contact_ids": sorted(key for key, r in unique.items() if r["repeated_contact"]),
        "missing_position_diagram_ids": sorted(expected - {key for key, r in unique.items() if r["diagram_available"]}),
        "usable_contact_images": sum(r["contact_available"] for r in unique.values()),
        "usable_diagrams": sum(r["diagram_available"] for r in unique.values()),
    }
    return unique, counts, page_texts


def tactical_passages(page_texts):
    """Find candidate passages and the rally IDs they visibly cite."""
    passages = []
    for number, page in enumerate(page_texts, 1):
        # Ignore pages containing only ledger evidence. A tactical discussion can
        # also appear under a general analysis heading, without a magic label.
        if not (CLAIMS.search(page) or CITATION.search(page)):
            continue
        lines = [line.strip() for line in page.splitlines() if line.strip()]
        for index, line in enumerate(lines):
            if (ROWS.fullmatch(line) or re.match(r"^(?:POS\s+R\d+S\d+|COUNT\s*\|)", line, re.I)
                    or re.fullmatch(r"(?:shot\s*)?R\d+S\d+[\s:：.]*", line, re.I)
                    or not CITATION.search(line)):
                continue
            context = "\n".join(lines[max(0, index - 1):index + 2])
            ids = list(dict.fromkeys(int(next(g for g in match.groups() if g))
                                     for match in CITATION.finditer(line)))
            passages.append({"page": number, "text": context[:1500], "rallies": ids})
    return passages


def fit_inline(prompt, media, *, limit=16 * 1024 * 1024):
    """Budget the native inline request before hashing or calling the Judge.

    The host owns these temporary renditions. Keep the original audio, all
    frames/boards, clip intervals, labels and order. Reduce JPEG size first.
    """
    import subprocess
    from PIL import Image

    # JSON-escaped text, per-part wrappers and margin for generation settings.
    overhead = 4096 + len(json.dumps(prompt)) + sum(256 + len(json.dumps(label)) for label, _ in media)

    packed = list(media)

    def size():
        return overhead + sum(4 * ((p.stat().st_size + 2) // 3) for _, p in packed)

    if any(not p.is_file() or not p.stat().st_size for _, p in media):
        raise ValueError("Missing or empty evidence attachment")
    if size() <= limit:
        return media, size()
    if overhead >= limit:
        raise ValueError("Judge text alone exceeds the inline limit")

    for quality, edge in ((78, 1600), (68, 1400), (60, 1280)):
        for i, (label, original) in enumerate(media):
            if original.suffix != ".jpg":
                continue
            dest = original.with_suffix(f".q{quality}.jpg")
            with Image.open(original) as image:
                image.thumbnail((edge, edge), Image.Resampling.LANCZOS)
                image.save(dest, quality=quality, optimize=True)
            if dest.stat().st_size < packed[i][1].stat().st_size:
                packed[i] = label, dest
        if size() <= limit:
            return packed, size()
    # Only silent tactical clips are MP4s. Retain all of each rally at 12 fps.
    for i, (label, original) in enumerate(media):
        if original.suffix != ".mp4":
            continue
        dest = original.with_suffix(".compact.mp4")
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-y", "-threads", "1",
                        "-i", str(original), "-map", "0:v:0", "-an", "-vf", "scale=640:-2",
                        "-c:v", "libx264", "-crf", "32", "-maxrate", "200k", "-bufsize", "400k",
                        "-threads", "2", str(dest)], check=True, capture_output=True, timeout=90)
        if 0 < dest.stat().st_size < original.stat().st_size:
            packed[i] = label, dest
    if size() > limit:
        raise ValueError("Complete audiovisual evidence exceeds the Judge inline limit")
    return packed, size()
