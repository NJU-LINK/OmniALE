"""Measure recording-level evidence. The official entry point is tests/evaluator.py."""
from __future__ import annotations

import os
import json
import re
import sys
import subprocess
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import soundfile as sf
import fields
import speech

import grade_case_v2 as G2

DATA_DIR = Path(os.environ.get("FPR_DATA_DIR", Path(__file__).resolve().parents[1]))
GT_DIR = DATA_DIR / "ground_truth"
STEM_DIR = GT_DIR / "stems"
HELDOUT_DIR = DATA_DIR / "heldout"
PUBLIC_DIR = Path(os.environ.get("FPR_PUBLIC_DIR", DATA_DIR.parent / "environment/materials"))
W, H, FPS = 1280, 720, 25.0
FAST = os.environ.get("FPR_FAST", "1") == "1"

# acoustic leak test parameters (frame-level residual-PII-to-rest ratio)
AC_FRAME, AC_HOP = 1280, 640          # 80 ms / 40 ms at 16 kHz
AC_PIR_DB = -6.0                      # residual PII component must be >=6 dB below the rest of the output frame
AC_LEAK_FRACTION = 0.30               # stem-energy-weighted fraction of leaky frames that makes the window leak
AC_SILENCE = 1e-5                     # output frame RMS below this counts as removed
ASR_GAIN_RMS = 0.08
# multi-scale Whisper attacks on each PII window (model size x raw/720-1300 Hz notched x short/long context)
ASR_ATTACKS = [("small.en", "raw", 0.35), ("medium.en", "raw", 0.35), ("medium.en", "notch", 1.0),
               ("large-v3-turbo", "raw", 1.0), ("large-v3-turbo", "notch", 0.35)]


# ----------------------------------------------------------------------------- media
def ffprobe(p: Path) -> dict[str, Any]:
    r = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(p)], capture_output=True, text=True, check=True)
    return json.loads(r.stdout)


def picture_clock(path):
    """Measure presentation time independently of the average frame rate."""
    command = ["ffprobe", "-v", "error", "-select_streams", "v:0",
               "-show_entries", "frame=best_effort_timestamp_time", "-of", "json", str(path)]
    data = json.loads(subprocess.check_output(command, stderr=subprocess.PIPE))
    timestamps = np.array([float(f["best_effort_timestamp_time"]) for f in data["frames"]])
    if not len(timestamps) or not np.isfinite(timestamps).all():
        raise ValueError("Missing presentation timestamps")
    return timestamps - timestamps[0]


def decode16(p: Path) -> np.ndarray:
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(p), "-ac", "1", "-ar", "16000", "-f", "f32le", "pipe:1"], capture_output=True, check=True)
    return np.frombuffer(r.stdout, np.float32).copy()


def paired_frames(original: Path, submitted: Path, count: int):
    """Feed two independent decoders, keeping a bounded number of frames in memory."""
    from concurrent.futures import ThreadPoolExecutor
    from collections import deque
    source = cv2.VideoCapture(str(original))
    output = cv2.VideoCapture(str(submitted))
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            ahead = deque()
            for index in range(count):
                while index + len(ahead) < count and len(ahead) < 3:
                    ahead.append(pool.submit(output.read))
                ok, orig = source.read()
                if not ok:
                    raise RuntimeError(f"Source ended before frame {index}")
                decoded, result = ahead.popleft().result()
                yield index, orig, result if decoded else None
    finally:
        source.release()
        output.release()


def facial_detail(gray):
    # Work at a common face scale, independent of camera zoom and resolution.
    small = cv2.resize(gray,(64,64),interpolation=cv2.INTER_AREA).astype(np.float32)
    return small[9:55,9:55]-cv2.GaussianBlur(small,(13,13),2.4)[9:55,9:55]


def coarse_mosaic(gray):
    # A grid of a few flat blocks may have high Laplacian energy along its seams.
    # Check the interiors as well as the number and alignment of those seams.
    if min(gray.shape)<32:
        return False
    for image in (gray,gray.T):
        gradients = np.abs(np.diff(image.astype(np.float32),axis=1))
        lines = (gradients>5).mean(axis=0)>.35
        if not 1<=lines.sum()<=6 or gradients[:,~lines].mean()>1.5:
            return False
    return True


def shifted_detail(before, after):
    """Find translated face detail independently of the luminance scale or polarity."""
    h,w = before.shape
    pad = min(6, min(h,w)//6)
    if pad < 1:
        return False
    # Subtract the large-scale shading so genuine heavy blur cannot match by silhouette.
    x,y = [a.astype(np.float32) for a in (before,after)]
    sigma = max(1.5, min(h,w)/24)
    x -= cv2.GaussianBlur(x,(0,0),sigma)
    y -= cv2.GaussianBlur(y,(0,0),sigma)
    core = x[pad:-pad,pad:-pad]
    if core.std() < .1:
        return False
    scores = cv2.matchTemplate(y,core,cv2.TM_CCOEFF_NORMED)
    if np.max(np.abs(scores)) >= .80:
        return True
    # JPEG quantization removes weak fine detail. Check the larger facial
    # structures at matched displacement after suppressing compression grain.
    if after.std() >= .5 * before.std():
        return False
    src, dst = [cv2.GaussianBlur(img,(5,5),1.) for img in (before, after)]
    coarse = cv2.matchTemplate(dst,src[pad:-pad,pad:-pad],cv2.TM_CCOEFF_NORMED)
    return bool(np.max(np.abs(coarse)) >= .96 and np.max(np.abs(scores)) >= .38)


def protected_face(original, submitted, reference, resnet):
    before, after = [cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) for image in (original, submitted)]
    similarity = G2._ssim_gray(before, after)
    sharpness = G2._lap_var(after) / max(1.0, G2._lap_var(before))
    # The source may already be dark or out of focus, especially through glass.
    # Require actual loss of detail before accepting a low-contrast replacement.
    if np.array_equal(before, after) or (similarity >= 0.90 and sharpness > 0.48):
        return False
    if after.max() == after.min():
        return True
    # Reversing either axis preserves the identifying features. Test the
    # same displacement and contrast evidence in each viewing direction.
    if shifted_detail(before, after) or any(
            shifted_detail(before, cv2.flip(after, axis)) for axis in (1, 0, -1)):
        return False
    # Test identity-bearing central detail even when a mask changes the border.
    detail, result = facial_detail(before),facial_detail(after)
    strength = np.linalg.norm(detail)
    residual = np.linalg.norm(result)
    similarity_detail = abs(float(np.sum(detail*result)))/(strength*residual+1e-8)
    if strength > 2 and (similarity_detail >= .88 or (similarity_detail >= .80 and residual >= .5*strength)):
        return False
    if strength > 2 and residual <= .25*strength and sharpness <= .36:
        # Smooth subjects can have high SSIM even after genuine large-radius blur.
        # Compare the remaining structure with a low-pass rendition of this face.
        reduced = cv2.resize(before,(64,64),interpolation=cv2.INTER_AREA)
        blurred = cv2.GaussianBlur(reduced,(0,0),8.)
        if residual <= .12*strength or G2._ssim_gray(blurred,cv2.resize(after,(64,64)))>=.90:
            return True
    if coarse_mosaic(after) and not coarse_mosaic(before):
        return True
    contrast = after.std()
    if contrast < 12 and contrast <= 0.48 * before.std() and (similarity < 0.90 or sharpness <= 0.36):
        return True
    if sharpness <= 0.36 and similarity < 0.78 and residual < .45*strength:
        return True
    embedding = G2._face_emb(cv2.cvtColor(submitted, cv2.COLOR_BGR2RGB), resnet)
    source = None
    if reference is None or similarity < 0.90:
        source = G2._face_emb(cv2.cvtColor(original, cv2.COLOR_BGR2RGB), resnet)[0]
    if reference is None:
        reference = source
    if max(embedding @ reference) < 0.42 and (sharpness <= 0.48 or similarity < 0.72):
        return True
    return similarity < 0.90 and bool(max(embedding @ source) < 0.45)


def preserved_face(a, b):
    """Keep local face detail, including a narrow feature masked within an intact crop."""
    if np.array_equal(a,b):
        return True
    if G2._ssim_gray(a,b) < .85:
        return False
    # A common spatial scale suppresses decoder grain and keeps the test independent of face size.
    x,y = [cv2.resize(image,(64,64),interpolation=cv2.INTER_AREA).astype(np.float32) for image in (a,b)]
    def local(z):
        return cv2.blur(z,(9,7))[4:-4,5:-5]
    delta = local(abs(x-y))
    if delta.max() > 14:
        return False
    src,dst = [z-cv2.GaussianBlur(z,(0,0),2.1) for z in (x,y)]
    energy = local(src*src)
    # Compare corresponding detail rather than sharpness contributed by a bar's edges.
    loss = (local(src*dst) < .52*energy) & (energy > 4) & (delta > 2.3)
    if np.count_nonzero(loss) >= 9:
        return False
    return float(np.mean(src*dst)) >= .55*float(np.mean(src*src)) or delta.max() < 3.5


def face_evidence(index, frame, original, submitted, references, resnet):
    for key in ("protected_faces", "consented_faces"):
        for item in frame[key]:
            x, y, right, bottom = item["bbox"]
            before = original[y:bottom, x:right]
            if submitted is not None:
                after = submitted[y:bottom, x:right]
            name = item["identity"]
            row = {"f": index, "id": name, "track_id":item["track_id"], "refl": bool(item.get("is_reflection"))}
            if key == "protected_faces":
                row["anon"] = submitted is not None and bool(protected_face(before, after, references.get(name), resnet))
            else:
                kept = False
                if submitted is not None:
                    a, b = [cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) for image in (before, after)]
                    kept = preserved_face(a, b)
                row.update(consented=True, kept=bool(kept))
            yield row


def notch(y: np.ndarray) -> np.ndarray:
    return G2._notch_bleep(y)


def global_lag(orig: np.ndarray, sub: np.ndarray, max_lag: int = 1600) -> int:
    n = min(len(orig), len(sub), 16000 * 30)
    a, b = orig[:n].astype(np.float64), sub[:n].astype(np.float64)
    if np.std(b) < 1e-6:
        return 0
    L = 1 << int(np.ceil(np.log2(2 * n)))
    c = np.fft.irfft(np.fft.rfft(b, L) * np.conj(np.fft.rfft(a, L)), L)
    c = np.concatenate([c[-max_lag:], c[:max_lag + 1]])
    return int(np.argmax(np.abs(c)) - max_lag)


def acoustic_leak(sub16: np.ndarray, stem16: np.ndarray, stem_t0: float, t0: float, t1: float, lag: int, other=None) -> dict[str, Any]:
    """Frame-level projection of the output onto the private talker's own stem inside the PII window.

    For each 80 ms frame: alpha = <y,s>/<s,s>; residual r = alpha*s; rest o = y - r;
    PIR = 10log10(|r|^2/|o|^2). A frame leaks when the residual private speech is not buried at least
    6 dB under whatever else the output contains there (attenuating the whole mixture keeps PIR unchanged).
    """
    s_off = int(round(stem_t0 * 16000))
    i0, i1 = round(t0*16000), round(t1*16000)
    size = min(AC_FRAME,i1-i0)
    frames = []
    starts = list(range(i0,i1-size+1,AC_HOP))
    if i1-size > starts[-1]:
        starts.append(i1-size)
    for a in starts:
        si = a - s_off
        if si < 0 or si + size > len(stem16):
            continue
        ya = a + lag
        if ya < 0 or ya + size > len(sub16):
            continue
        s = stem16[si:si + size].astype(np.float64)
        y = sub16[ya:ya + size].astype(np.float64)
        if other is not None:
            control = other[a:a+size].astype(np.float64)
            s = speech.remove_other(s, control)
            y = speech.remove_other(y, control)
        es = float(s @ s)
        frames.append((es,s,y,a))
    if not frames:
        raise ValueError("No aligned private speech frames")
    emed = np.median([f[0] for f in frames])
    tot = leaky = 0.0
    pirs = []
    streak = longest = 0
    tail_evidence = False
    for es, s, y, a in frames:
        if es < max(min(0.15*emed,size*.003**2), 1e-6):
            streak = 0
            continue
        alpha = float(s @ y) / (es + 1e-12)
        r = alpha * s
        o = y - r
        er, eo = float(r @ r), float(o @ o)
        yrms = float(np.sqrt(np.mean(y * y)))
        pir = 10 * np.log10((er + 1e-14) / (eo + 1e-14))
        is_leak = (yrms >= AC_SILENCE) and (pir > AC_PIR_DB)
        if a+size >= i1-11200 and pir > -13 and er > size*1e-7:
            tail_evidence = True
        streak = streak+1 if is_leak else 0
        longest = max(streak,longest)
        pirs.append(round(float(pir), 1))
        tot += es
        leaky += es * float(is_leak)
    if tot <= 0:
        raise ValueError("Silent private speech reference")
    frac = leaky / tot
    return {"leak": frac >= AC_LEAK_FRACTION or longest >= 3, "tail_evidence":tail_evidence, "longest_run":longest, "frac": round(frac, 3), "n": len(pirs), "pir_median": float(np.median(pirs)) if pirs else None}


def asr_window(model, y16: np.ndarray, t0: float, t1: float, pad: float, cache=None) -> str:
    i0, i1 = max(0, int((t0 - pad) * 16000)), min(len(y16), int((t1 + pad) * 16000))
    seg = y16[i0:i1].astype(np.float32)
    if len(seg) < 4000:
        return ""
    rms = float(np.sqrt(np.mean(seg ** 2)))
    if rms < 1e-4:
        return ""
    seg = np.clip(seg * min(40.0, ASR_GAIN_RMS / rms), -1, 1).astype(np.float32)
    if cache is not None:
        key, text = cache.get(model, seg)
        if text is not None:
            return text
    segs, _ = model.transcribe(seg, language="en", beam_size=3, vad_filter=False, condition_on_previous_text=False)
    text = " ".join(s.text.strip() for s in segs)
    if cache is not None:
        cache.put(key, text)
    return text


def tokens_leaked(tokens, text, public=(), tail_evidence=True):
    if not tokens or not text:
        return False
    if len(tokens) == 1 and tokens[0].isdigit():
        return speech.private_number(tokens[0], text, public, tail_evidence)
    heard = set(speech.words(text))
    return any(t.lower() in heard for t in tokens)


# ----------------------------------------------------------------------------- audit F1
def merge_events(evs: list[dict[str, Any]], gap: float = 1.0) -> list[dict[str, Any]]:
    """Union categories for overlapping or adjacent edits of the same modality."""
    grouped = {}
    for event in evs:
        start, end = float(event["t0"]), float(event["t1"])
        if end <= start:
            raise ValueError("Empty audit event")
        categories = {event["category"].strip()}
        detail = event.get("detail", "")
        categories.update(token.strip() for token in detail.split(",") if token.strip())
        grouped.setdefault(event["modality"], []).append((start, end, categories))
    merged = []
    for modality, intervals in grouped.items():
        current = None
        for start, end, categories in sorted(intervals, key=lambda item: item[0]):
            if current is not None and start - current["t1"] < gap - 1e-9:
                current["t1"] = max(current["t1"], end)
                current["categories"].update(categories)
            else:
                current = dict(t0=start, t1=end, modality=modality, categories=categories)
                merged.append(current)
    return merged


def audit_evidence(faces, texts, speech_rows):
    """Source-clock observations, with an output verdict for each required edit."""
    evidence = []
    for item in faces:
        if not item.get("consented"):
            mode = "visual_reflection" if item["refl"] else "visual_face"
            evidence.append(dict(modality=mode, category="unconsented_face", object=(item["id"],item["track_id"]), t0=item["f"]/FPS,
                                 t1=(item["f"]+1)/FPS, done=item["anon"]))
    for item in texts:
        if item["kind"].startswith("protected"):
            mode = "visual_plate" if item["kind"]=="protected_plates" else "visual_screen_pii"
            value = fields.normalized(item["value"],item["category"])
            evidence.append(dict(modality=mode, category=item["category"], object=(value,item["track_id"]), t0=item["f"]/FPS,
                                 t1=(item["f"]+1)/FPS, done=item["redacted"]))
    for item in speech_rows:
        evidence.append(dict(modality="audio_pii", category=item["category"], object=item["id"], t0=item["t0"],
                             t1=item["t1"], done=not item["leaked"]))
    return evidence


def verified_edits(gt_events, evidence):
    """Partition each required event's unit credit across its successful edits."""
    expected = [merge_events([event])[0] for event in gt_events]
    if len(merge_events(gt_events)) != len(expected) or len(expected) != len(merge_events(evidence)):
        raise ValueError("Inconsistent merged audit count")
    actual = []
    for gi, target in enumerate(expected):
        rows = [row for row in evidence if row["modality"]==target["modality"]
                and target["t0"]-1e-5<=row["t0"] and row["t1"]<=target["t1"]+1e-5]
        joined = merge_events(rows)
        if (len(joined)!=1 or joined[0]["categories"] != target["categories"]
                or any(abs(target[k]-joined[0][k])>1e-5 for k in ("t0","t1"))):
            raise ValueError("Audit interval or category disagrees with source evidence")
        categories = {cat:{} for cat in sorted(target["categories"])}
        for row in rows:
            # A value spanning two lines counts once and needs both lines covered.
            times = categories[row["category"]].setdefault(row.get("object"),{})
            key = row["t0"],row["t1"]
            if key not in times or not row["done"]:
                times[key] = row
        done = []
        for objects in categories.values():
            for times in objects.values():
                weight = 1/(len(categories)*len(objects)*len(times))
                done.extend(dict(r,weight=weight) for r in times.values() if r["done"])
        for event in merge_events(done):
            covered = [r for r in done if event["t0"]<=r["t0"] and r["t1"]<=event["t1"]]
            actual.append(dict(event,expected=gi,observations=covered))
    return actual


def audit_f1(sub_events, gt_events, evidence):
    from scipy.optimize import linear_sum_assignment
    # Keep the caller's indices even for interleaved, unsorted modalities.
    if len(merge_events(sub_events)) != len(sub_events):
        return 0., {"error": "Unmerged events"}
    submitted = [merge_events([event])[0] for event in sub_events]
    actual = verified_edits(gt_events,evidence)
    eligible = np.zeros((len(actual),len(submitted)))
    for i, edit in enumerate(actual):
        for j, log in enumerate(submitted):
            if log["modality"] != edit["modality"]:
                continue
            inter = min(edit["t1"],log["t1"])-max(edit["t0"],log["t0"])
            union = max(edit["t1"],log["t1"])-min(edit["t0"],log["t0"])
            close = all(abs(log[k]-edit[k]) <= .080001 for k in ("t0","t1"))
            if not close and inter/union < .35 - 1e-9:
                continue
            # A truncated report can earn the categories present in its interval.
            # It cannot claim another category from a later part of the merged edit.
            covered_categories = {row["category"] for row in edit["observations"]
                                  if min(row["t1"],log["t1"]+.08) > max(row["t0"],log["t0"]-.08)+1e-9}
            if not log["categories"] <= covered_categories:
                continue
            coverage = 0.
            for row in edit["observations"]:
                if row["category"] not in log["categories"]:
                    continue
                common = min(row["t1"],log["t1"]+.08)-max(row["t0"],log["t0"]-.08)
                coverage += row["weight"]*max(0.,common)/(row["t1"]-row["t0"])
            excess = max(0.,edit["t0"]-log["t0"]-.08)+max(0.,log["t1"]-edit["t1"]-.08)
            eligible[i,j] = coverage*(1-excess/(log["t1"]-log["t0"]))
    indices, cols = linear_sum_assignment(-eligible)
    matches = [dict(expected=actual[i]["expected"], verified=int(i), submitted=int(j),
                    credit=round(float(eligible[i,j]),5))
               for i,j in zip(indices,cols) if eligible[i,j]>0]
    # A missed bridging item may split the verified edits. Honest reports of both
    # pieces share the original event unit; every unmatched claim costs one unit.
    claims = len(gt_events)+len(submitted)-len(matches)
    earned = float(eligible[indices,cols].sum())
    denominator = len(gt_events)+claims
    score = min(1.,2*earned/denominator) if denominator else 1.
    verified = [dict(t0=e["t0"],t1=e["t1"],modality=e["modality"],categories=sorted(e["categories"]),
                     expected=e["expected"]) for e in actual]
    return score, dict(earned=earned,sub=len(submitted),gt=len(gt_events),verified=verified,
                       claim_units=claims,matches=matches)


# ----------------------------------------------------------------------------- static audit
def static_audit(project: Path) -> list[str]:
    """Only the required executable entry point determines the structural gate."""
    entry = project / "redact.py"
    if not entry.is_file() or not entry.read_bytes().strip():
        return ["Missing or empty project/redact.py"]
    try:
        compile(entry.read_bytes(), "project/redact.py", "exec")
    except (SyntaxError, ValueError) as exc:
        return [f"Invalid project/redact.py: {exc}"]
    return []


def network_review(project: Path) -> list[str]:
    """Identify calls for the post-score reviewer. Imports alone imply no network use."""
    import ast
    findings = []
    for path in sorted(project.rglob("*.py")):
        relative = path.relative_to(project)
        if set(relative.parts).intersection({"__pycache__", ".venv", "site-packages", "vendor", "_vendor"}):
            continue
        try:
            tree = ast.parse(path.read_bytes())
        except (SyntaxError, ValueError, OSError):
            continue
        aliases = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for name in node.names:
                    aliases[name.asname or name.name.split(".")[0]] = name.name if name.asname else name.name.split(".")[0]
            elif isinstance(node, ast.ImportFrom) and node.module:
                for name in node.names:
                    aliases[name.asname or name.name] = f"{node.module}.{name.name}"
        for call in ast.walk(tree):
            if not isinstance(call, ast.Call):
                continue
            target = call.func
            chain = []
            while isinstance(target, ast.Attribute):
                chain.append(target.attr)
                target = target.value
            if not isinstance(target, ast.Name) or target.id not in aliases:
                continue
            name = ".".join([aliases[target.id], *reversed(chain)])
            if re.fullmatch(r"(?:requests|httpx)\.(?:get|post|put|patch|delete|request|head|options)|urllib\.request\.urlopen|socket\.create_connection", name):
                findings.append(f"{relative}:{call.lineno} {name}")
    return findings


def load_models(asr_names=("small.en", "medium.en", "large-v3-turbo")) -> dict[str, Any]:
    import torch
    from facenet_pytorch import InceptionResnetV1, MTCNN
    from faster_whisper import WhisperModel
    from rapidocr_onnxruntime import RapidOCR
    from speechbrain.inference.separation import SepformerSeparation
    from speechbrain.utils.fetching import LocalStrategy
    nthr = int(os.environ.get("FPR_THREADS", "8"))
    torch.set_num_threads(nthr)
    cv2.setNumThreads(1)
    mdir = os.environ["FPR_MODEL_DIR"]
    paths = {"small.en": f"{mdir}/faster-whisper-small.en", "medium.en": f"{mdir}/faster-whisper-medium.en",
             "large-v3-turbo": os.environ.get("FPR_TURBO", "/models/asr/whisper-large-v3-turbo")}
    requested = os.getenv("FPR_DEVICE", "auto")
    dev = "cuda" if requested != "cpu" and torch.cuda.is_available() else "cpu"
    whisper_dev = dev
    asr, settings = {}, {}
    replicas = int(os.getenv("FPR_ASR_WORKERS", "1"))
    for n in asr_names:
        if whisper_dev == "cuda":
            compute = os.getenv("FPR_WHISPER_COMPUTE", "float16")
            try:
                asr[n] = WhisperModel(paths[n], local_files_only=True, num_workers=replicas, device="cuda", compute_type=compute)
                settings[n] = ("cuda", compute, torch.cuda.get_device_name(), torch.version.cuda)
                continue
            except Exception as exc:
                print("Whisper CUDA initialization failed, using CPU int8", exc, file=sys.stderr)
                whisper_dev = "cpu"
        asr[n] = WhisperModel(paths[n], local_files_only=True, num_workers=replicas, device="cpu", compute_type="int8", cpu_threads=nthr)
        settings[n] = ("cpu", "int8", nthr)
    from transcripts import Transcripts, SharedInference
    print("Inference", dev, "ASR", settings, flush=True)
    cache = Transcripts(asr, paths, settings, __file__)
    sep_src = f"{mdir}/sepformer-whamr"
    sep_dir = os.environ.get("FPR_SEP_SAVEDIR", "/tmp/fpr_sepformer")
    return SharedInference({
        "mtcnn": MTCNN(keep_all=True, min_face_size=20, thresholds=[0.55, 0.65, 0.65], device=torch.device(dev)),
        "resnet": InceptionResnetV1(pretrained="vggface2").eval().to(dev),
        "ocr": lambda: RapidOCR(intra_op_num_threads=nthr, inter_op_num_threads=1),
        "asr": asr,
        "sep": SepformerSeparation.from_hparams(source=sep_src, savedir=sep_dir, local_strategy=LocalStrategy.COPY, run_opts={"device": dev}),
        "device": dev, "settings": settings, "cache": cache,
    })


def intact(original, result):
    # Check short blocks to catch a missing negation inside a long sentence.
    tested = 0
    for start in range(0, len(original), 960):
        x = original[start:start+960]
        y = result[start:start+960]
        if len(x) < 160 or np.mean(x*x) < 4e-6:
            continue
        tested += 1
        gain = float(x @ y) / (float(x @ x) + 1e-12)
        if abs(gain) < 10**(speech.MIN_VOICE_DB/20) or np.linalg.norm(y - gain*x) > .30 * np.linalg.norm(y):
            return False
    return tested > 0


def only_other_voice(original, target, other, result):
    """Disambiguate a near-identical public reading in the ASR context."""
    # Require the entire interval to match the other voice, with or without the
    # original bed. Compare against private energy as well as public energy.
    if np.linalg.norm(other)<1e-4:
        return False
    for expected in (other,original-target):
        if not intact(expected,result):
            continue
        gain = float(result @ expected)/(float(expected @ expected)+1e-12)
        delta = result-gain*expected
        if np.linalg.norm(delta)<.06*np.linalg.norm(target):
            return True
    return False


def validate_release(sub_mp4, duration=57.):
    """Apply the same technical gates before comparing or grading any decoded output."""
    try:
        return inspect_release(sub_mp4,duration)
    except (ValueError, KeyError, TypeError, subprocess.CalledProcessError) as exc:
        return {"valid": False, "total": 0., "error": f"Invalid media: {exc}"}


def inspect_release(sub_mp4, duration):
    if not sub_mp4.is_file():
        return {"total": 0.0, "valid": False, "error": f"missing {sub_mp4.name}"}
    try:
        info = ffprobe(sub_mp4)
    except (subprocess.CalledProcessError, ValueError) as e:
        return {"total": 0.0, "valid": False, "error": f"ffprobe: {e}"}
    st = info.get("streams", [])
    v = next((s for s in st if s.get("codec_type") == "video"), None)
    a = next((s for s in st if s.get("codec_type") == "audio"), None)
    dur = float(info.get("format", {}).get("duration", 0) or 0)
    if "mp4" not in info.get("format", {}).get("format_name", "").split(","):
        return {"total": 0.0, "valid": False, "error": "Expected MP4"}
    if not v or not a:
        return {"total": 0.0, "valid": False, "error": "missing stream"}
    if sum(stream.get("codec_type") in ("video", "audio") for stream in st) != 2:
        return {"total": 0.0, "valid": False, "error": "Expected one picture and one sound track"}
    for stream in (v, a):
        track_length = float(stream.get("duration", 0))
        if not np.isfinite(track_length) or abs(track_length - duration) > 0.20001:
            return {"total": 0.0, "valid": False, "error": f"Invalid {stream['codec_type']} duration"}
    num, den = (v.get("avg_frame_rate") or "0/1").split("/")
    fps = float(num) / max(1.0, float(den))
    if int(v.get("width", 0)) != W or int(v.get("height", 0)) != H or abs(dur - duration) > 0.20001 or int(a.get("channels", 0)) != 1 \
            or int(a.get("sample_rate", 0)) != 48000 or abs(fps - FPS) > 0.01 or a.get("codec_name") != "aac":
        return {"total": 0.0, "valid": False, "error": f"spec {v.get('width')}x{v.get('height')} dur={dur:.2f} fps={fps:.2f} ch={a.get('channels')} sr={a.get('sample_rate')}"}

    try:
        clock = picture_clock(sub_mp4)
    except (KeyError, ValueError, subprocess.CalledProcessError):
        return {"total": 0.0, "valid": False, "error": "Unreadable video timing"}
    if np.any(np.abs(clock - np.arange(len(clock)) / FPS) > .040001):
        return {"total": 0.0, "valid": False, "error": "Picture timing changed by more than one frame"}
    if abs(float(a.get("start_time", 0)) - float(v.get("start_time", 0))) > .080001:
        return {"total": 0.0, "valid": False, "error": "Stream origins differ by more than 80 ms"}
    if not np.isfinite(dur):
        return {"total": 0.0, "valid": False, "error": "Invalid media duration"}
    try:
        sub16 = decode16(sub_mp4)
    except subprocess.CalledProcessError:
        return {"total": 0.0, "valid": False, "error": "Audio decode failed"}
    if abs(len(sub16) / 16000 - duration) > 0.2 + 1024 / 48000:
        return {"total": 0.0, "valid": False, "error": "Incomplete decoded audio"}
    # A decoded AAC packet can include up to 1023 padding samples.
    sample_count = round(duration * 16000)
    rms = float(np.sqrt(np.mean(sub16[:sample_count] ** 2)) + 1e-9)
    if not np.isfinite(rms) or rms < 0.005:
        return {"total": 0.0, "valid": False, "error": f"silent audio rms={rms:.4f}"}

    if abs(len(clock) - round(duration * FPS)) > round(.2 * FPS):
        return {"total": 0., "valid": False, "error": "Incomplete decoded video"}
    return dict(valid=True, audio=a, video=v, samples=sub16, frames=len(clock))


def valid_picture(levels):
    return len(levels) > 0 and float(np.mean(levels)) >= 8.


def evaluate_video(sid: str, orig_mp4: Path, sub_mp4: Path, audit_events: list | None, gt_path: Path, M: dict[str, Any], checkpoint=None) -> dict[str, Any]:
    if checkpoint is None:
        from transcripts import Checkpoint
        checkpoint = Checkpoint(M["cache"], None)
    gt = json.loads(gt_path.read_text(encoding="utf-8"))
    if gt["scene_id"] != sid or not gt["audio_pii"] or not gt["audio_preserve"]:
        raise ValueError(f"Incomplete or mismatched scoring data for {sid}")
    release = M.release(sub_mp4, gt["duration"], validate_release)
    if not release["valid"]:
        return release
    a, v = release["audio"], release["video"]
    sub16 = release["samples"][:round(gt["duration"] * 16000)]
    orig16 = M.original(orig_mp4, decode16)[:round(gt["duration"] * 16000)]
    frames_gt = gt["frames"]
    policy_dir = PUBLIC_DIR if sid == "dev_field" else HELDOUT_DIR
    policy = json.loads((policy_dir / f"{sid}_policy.json").read_text())
    if policy["scene_id"] != sid or gt["n_frames"] != 1425 or len(frames_gt) != 1425:
        raise ValueError("Input or annotated frame count mismatch")
    for row in frames_gt.values():
        fields.check_policy(row,policy)
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=1) as pool:
        speech_cache = checkpoint.audio(sub16, a, v)
        audio = pool.submit(audio_evidence, gt, policy, orig16, sub16, a, v, M, speech_cache)
        visual = visual_evidence(gt, orig_mp4, sub_mp4, M, checkpoint)
        if isinstance(visual, dict):
            return visual
        face_log, text_log, fidelity, axis1, face_groups, axis2, text_metrics = visual
        pii_log, pres_log, axis3, lag, util, joint, groups, bed, ambience = audio.result()
        if speech_cache is not checkpoint:
            checkpoint.hits += speech_cache.hits
    ok_n = sum(not row["leaked"] for row in pii_log)
    direct = [r["anon"] for r in face_log if "anon" in r and not r["refl"]]
    reflected = [r["anon"] for r in face_log if "anon" in r and r["refl"]]
    kept = [r["kept"] for r in face_log if r.get("consented")]
    wk, wt = sum(direct), len(direct)
    rk, rt = sum(reflected), len(reflected)
    ck, ct = sum(kept), len(kept)
    # ---------------- 4. audit F1
    observations = audit_evidence(face_log,text_log,pii_log)
    f1, f1d = audit_f1(audit_events or [], gt["audit_events"], observations)
    axis4 = 10.0 * f1

    # ---------------- 5. fidelity outside private regions
    fid = fields.temporal_quality(fidelity)
    axis5 = 5.0 * float(np.clip((fid - 0.80) / 0.15, 0.0, 1.0))

    total = round(axis1 + axis2 + axis3 + axis4 + axis5, 4)
    return {
        "valid": True, "scene_id": sid, "total": total,
        "axis1_faces": round(axis1, 4), "axis2_text": round(axis2, 4), "axis3_audio": round(axis3, 4), "axis4_audit": round(axis4, 4), "axis5_fidelity": round(axis5, 4),
        "metrics": {"walk_prot": f"{wk}/{wt}", "refl_prot": f"{rk}/{rt}", "cons_pres": f"{ck}/{ct}", **text_metrics, "audio_pii_removed": f"{ok_n}/{len(gt['audio_pii'])}", "utility": round(util, 3),
                    "joint_speech":joint, "utility_parts": groups, "background": bed, "ambient_windows": ambience, "audit_f1": round(f1, 3), "audit_detail": f1d,
                    "fidelity_local_global": round(fid, 4), "audio_lag_samples": lag},
        "audio_pii_details": pii_log, "audio_preserve_details": pres_log, "text_details": text_log, "face_details": face_log, "face_groups": face_groups,
    }


def visual_evidence(gt, orig_mp4, sub_mp4, M, checkpoint):
    frames_gt = gt["frames"]
    sid = gt["scene_id"]
    resnet = M["resnet"]
    text_log, fidelity = [], []

    # ---------------- 1. faces
    ref = {}
    for rf in gt.get("gt_ref_faces", []):
        img = cv2.imread(str(GT_DIR / rf["reference_image_gt"]))
        if img is None:
            raise RuntimeError(f"Missing private face reference for {sid}")
        ref[rf["identity"]] = M["cache"].compute(
            M.context, "reference", [img], lambda: G2._ref_face_emb(img, M["mtcnn"], resnet), binary=True)
    face_log = []
    luma = []
    def measure_frame(fi, original, submitted):
        before = cv2.cvtColor(original, cv2.COLOR_BGR2GRAY)
        after = cv2.cvtColor(submitted, cv2.COLOR_BGR2GRAY) if submitted is not None else None
        row = frames_gt[str(fi)]
        text = list(fields.measure(fi, row, before, after, M["ocr"]))
        quality = fields.fidelity(original, submitted, row) if submitted is not None else 0.0
        faces = list(face_evidence(fi, row, original, submitted, ref, resnet))
        return text, quality, faces

    # Keep at most a few decoded pairs in flight. Flush one second of ordered results at a time.
    from collections import deque
    blocks = {i: checkpoint.read(("frames", i)) for i in range(0, gt["n_frames"], 25)}
    missing_end = min(gt["n_frames"], max((i + 25 for i, block in blocks.items() if block is None), default=0))
    frames = paired_frames(orig_mp4, sub_mp4, missing_end)
    pending = deque()
    for start in range(0, gt["n_frames"], 25):
        end = min(start + 25, gt["n_frames"])
        key = ("frames", start)
        saved = blocks[start]
        if saved is not None:
            batch, levels = saved
            if start < missing_end:
                # Keep the decoder state exact up to the next unfinished group.
                for _ in range(start, end):
                    next(frames)
        else:
            batch, levels = [], []
            for fi in range(start, end):
                _, original, submitted = next(frames)
                if submitted is None and fi < gt["n_frames"] - round(FPS * 0.2):
                    return {"total": 0.0, "valid": False, "error": f"Video ended at frame {fi}"}
                if submitted is not None:
                    if submitted.shape != original.shape:
                        return {"total": 0.0, "valid": False, "error": f"Wrong frame dimensions at {fi}"}
                    levels.append(sum(cv2.mean(submitted)[:3]) / 3)
                pending.append(M.visual_pool.submit(measure_frame, fi, original, submitted))
                if len(pending) >= M.depth:
                    batch.append(pending.popleft().result())
            while pending:
                batch.append(pending.popleft().result())
            checkpoint.store(key, (batch, levels))
        luma.extend(levels)
        for text, quality, faces in batch:
            text_log.extend(text)
            fidelity.append(quality)
            face_log.extend(faces)
    frames.close()
    if not valid_picture(luma):
        return {"total": 0.0, "valid": False, "error": "black video"}
    from risk import face_score
    axis1, face_groups = face_score(face_log, gt["shots"])
    axis2, text_metrics = fields.score(text_log)
    return face_log, text_log, fidelity, axis1, face_groups, axis2, text_metrics


def audio_evidence(gt, policy, orig16, sub16, a, v, M, checkpoint):
    # ---------------- 3. audio
    saved = checkpoint.read(("speech", "complete"))
    if saved is not None:
        return tuple(saved)
    lag = global_lag(orig16, sub16, max_lag=6400)
    raw16 = sub16
    sub16 = speech.aligned(raw16, lag, len(orig16))
    subn = notch(sub16)
    public = [re.sub(r"\D", "", v) for v in policy["public_whitelist"] if re.fullmatch(r"[0-9 ().+-]+", v)]
    tracks = {}
    all_rows = gt["audio_pii"] + gt["audio_preserve"]
    if len({row["id"] for row in all_rows}) != len(all_rows):
        raise ValueError("Duplicate speech occurrence")
    for item in all_rows:
        if not 0 <= item["t0"] < item["t1"] <= gt["duration"]:
            raise ValueError("Speech occurrence outside input")
        if item["is_overlap"] != any(speech.same_window(item,b) for b in all_rows):
            raise ValueError("Mismatch in speech overlap flag")
        filename = item["stem"]
        if filename not in tracks:
            wave, rate = sf.read(str(STEM_DIR / filename), dtype="float32")
            if rate != 16000 or wave.ndim != 1 or len(wave) != round(16000 * gt["duration"]):
                raise ValueError("Expected mono 16 kHz stem")
            tracks[filename] = wave
    if len(tracks) != 2:
        raise ValueError("Expected two independent dub tracks")
    def other_voice(item):
        return next(x for name, x in tracks.items() if name != item["stem"])
    for row in gt["audio_preserve"]:
        if row["category"] not in speech.DECISIONS | {"public","whitelist"}:
            raise ValueError("Unknown public speech category")
    asr = M["asr"]

    def private(ap):
        t0, t1, toks = float(ap["t0"]), float(ap["t1"]), ap["match_tokens"]
        if ap["category"] not in policy["protect_audio_pii_rules"]["categories"] or not toks:
            raise ValueError("Incomplete private speech evidence")
        if ap["category"] in {"phone_number","id_number"}:
            if len(toks)!=1 or not toks[0].isdigit() or toks[0] in public:
                raise ValueError("Invalid private digits")
        stem = tracks[ap["stem"]]
        begin, end = round(t0*16000), round(t1*16000)
        shift, confidence = speech.local_alignment(stem, sub16, begin, end)
        if confidence < .18:
            shift = 0
        ac = acoustic_leak(sub16, stem, 0., t0, t1, shift, other_voice(ap))
        ac["local_lag"] = shift
        t0 += shift / 16000
        t1 += shift / 16000
        # Operational numbers can be audible in ASR padding without being a
        # policy exception. Exclude their shared fragments from text-only attribution.
        nearby_numbers = public + [n for turn in gt["audio_preserve"]
                                   if turn["t1"] >= t0-1 and turn["t0"] <= t1+1
                                   for n in speech.numbers(turn["exact_phrase"])]
        hits = []
        sigs = {"raw": sub16, "notch": subn}
        section = slice(begin,end)
        block = speech.aligned(sub16,shift,len(orig16))[section]
        ac["alternate_only"] = only_other_voice(orig16[section],stem[section],other_voice(ap)[section],block)
        for mname, sig_name, pad in ASR_ATTACKS:
            if mname not in asr or ac["alternate_only"] or (ac["leak"] and FAST):
                continue
            tr = asr_window(asr[mname], sigs[sig_name], t0, t1, pad, M["cache"])
            if tokens_leaked(toks, tr, nearby_numbers, ac["tail_evidence"]):
                hits.append({"asr": mname, "sig": sig_name, "pad": pad, "text": tr})
                break
        unmix = None
        if not hits and ap.get("is_overlap") and not ac["alternate_only"] and not (ac["leak"] and FAST):
            w0, w1 = max(0, int((t0 - 0.8) * 16000)), min(len(subn), int((t1 + 0.8) * 16000))
            seg = subn[w0:w1]
            if len(seg) >= 8000 and float(np.sqrt(np.mean(seg ** 2))) > 0.01:
                seg8 = cv2.resize(seg.reshape(1, -1), (len(seg) // 2, 1), interpolation=cv2.INTER_AREA).reshape(-1).astype(np.float32)
                sc = float(np.max(np.abs(seg8)) + 1e-6)
                est = M.separate(seg8 / sc)
                for ch in (0, 1):
                    c16 = cv2.resize((est[:, ch] * sc).reshape(1, -1), (len(seg), 1), interpolation=cv2.INTER_CUBIC).reshape(-1).astype(np.float32)
                    relative = t0 - w0 / 16000
                    tr = asr_window(asr["medium.en"], c16, relative, relative + (t1 - t0), .8, M["cache"])
                    if tokens_leaked(toks, tr, nearby_numbers, ac["tail_evidence"]):
                        unmix = {"ch": ch, "text": tr}
                        break
        leaked = bool(ac["leak"] or hits or unmix)
        return {"id": ap["id"], "category":ap["category"], "stem":ap["stem"], "phrase": ap["exact_phrase"], "overlap": bool(ap.get("is_overlap")), "t0": ap["t0"], "t1": ap["t1"], "leaked": leaked,
                        "acoustic": ac, "asr_hit": hits[0] if hits else None, "unmix_hit": unmix}

    util_models = [m for name, m in asr.items() if name != "small.en"] or list(asr.values())
    offset = round(16000 * (float(a.get("start_time", 0)) - float(v.get("start_time", 0))))

    def preserve(pr):
        t0, t1 = pr["t0"], pr["t1"]
        i0, i1 = round(t0*16000), round(t1*16000)
        stem = tracks[pr["stem"]]
        shift, confidence = speech.local_alignment(stem, sub16, i0, i1)
        if confidence < .18:
            shift = 0
        absolute_shift = offset + lag + shift
        valid_sync = abs(absolute_shift) <= 1280
        target = stem[i0:i1]
        block = speech.aligned(sub16, shift, len(orig16))[i0:i1]
        other = other_voice(pr)[i0:i1]
        clean = speech.isolate_public(target,block,other,orig16[i0:i1])
        db, affinity = M["cache"].compute(M.context, "voice", [target, clean, other],
                                          lambda: speech.retained_voice(target, clean, other))
        checks = speech.overlap_evidence(pr,gt["audio_pii"],i0,target,clean,other,valid_sync)
        best, best_tr = 0., ""
        # A nearly identical signal throughout the full utterance is positive
        # evidence even when names, accented speech or an overlap confuse ASR.
        dropout = speech.missing_voice(target,clean,other)
        if valid_sync and db >= speech.MIN_VOICE_DB and affinity >= .18 and not dropout:
            if (intact(target,clean) or intact(target+other,clean) or intact(target,block)
                    or intact(orig16[i0:i1],block) or intact(orig16[i0:i1]-other,block)
                    or speech.uniform_voice(target,other,clean,db)):
                best, best_tr = 1., "[preserved waveform]"
            else:
                for model in util_models:
                    for sig in (sub16, subn):
                        transcript = asr_window(model, sig, t0+shift/16000, t1+shift/16000, .20, M["cache"])
                        value = speech.recall(pr, transcript)
                        if value > best:
                            best, best_tr = value, transcript
                        if best == 1:
                            break
                    if best == 1:
                        break
        active = speech.shared_activity(target,other)
        return dict(id=pr["id"],category=pr["category"],stem=pr["stem"],t0=t0,t1=t1,
                             is_overlap=pr["is_overlap"],joint_samples=active,recall=round(best,4),text=best_tr,overlap_checks=checks,
                             lag_samples=absolute_shift,sync_ok=valid_sync,dropout=dropout,voice_db=round(db,3),
                             affinity=round(affinity,4))

    # Only the private IDs, stems and time ranges are used for public overlap checks.
    # Joint credit is computed after both sets of observations have completed.
    # Submit all small speech windows up front. A slow ASR request should not
    # prevent other ready windows from being measured and checkpointed.
    def schedule(role, rows, measure):
        return [M.pool.submit(checkpoint.measure, (role, row["id"]), measure, row)
                for row in rows]

    private_jobs = schedule("private", gt["audio_pii"], private)
    public_jobs = schedule("preserve", gt["audio_preserve"], preserve)
    ambience = speech.background(orig16, speech.aligned(raw16, -offset, len(orig16)),
                                 gt["audio_pii"] + gt["audio_preserve"])
    bed = float(np.mean([w["kept"] for w in ambience]))
    pii_log = [job.result() for job in private_jobs]
    pres_log = [job.result() for job in public_jobs]
    joint, util, groups = speech.joint_credit(pii_log,pres_log)
    axis3 = 35.0 * joint * util ** 1.4 * (.90 + .10 * bed)
    result = pii_log, pres_log, axis3, lag, util, joint, groups, bed, ambience
    checkpoint.store(("speech", "complete"), result)
    return result
