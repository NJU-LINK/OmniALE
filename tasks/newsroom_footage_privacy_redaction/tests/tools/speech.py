"""Speech evidence on the input clock, with independent checks for each voice."""
import re
from difflib import SequenceMatcher

import numpy as np
from scipy.signal import correlate
from statistics import fmean


# The decoder and resampler can move a projection at the published boundary
# by a fraction of a dB. The allowance applies only to the measured level.
MIN_VOICE_DB = -12.1
DIGITS = dict(zip("zero one two three four five six seven eight nine".split(), "0123456789"))
DIGITS["oh"] = "0"
DECISIONS = {"consented_declaration", "refusal_declaration", "filming_question", "reported_speech"}


def words(text):
    text = text.lower().replace("’", "'").replace("n't", " not")
    return re.findall(r"[a-z]+|[0-9]+", text)


TEENS = dict(zip("ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split(), range(10,20)))
TENS = dict(zip("twenty thirty forty fifty sixty seventy eighty ninety".split(), range(20,100,10)))


def normalized_words(text):
    """Keep a complete number at its position in the sentence, regardless of ASR grouping."""
    # Recognizers render spoken separators either as words or as symbols.
    text = re.sub(r"([a-z0-9._+-]+)\s*@\s*([a-z0-9.-]+[a-z0-9])",
                  lambda m: m[1].replace(".", " dot ") + " at " + m[2].replace(".", " dot "),
                  text, flags=re.I)
    tokens = words(text)
    i = 0
    digits = ""
    while i < len(tokens):
        token = tokens[i]
        i += 1
        if token in ("double", "triple") and i < len(tokens) and (tokens[i] in DIGITS or tokens[i].isdigit()):
            digits += DIGITS.get(tokens[i], tokens[i]) * (2 if token == "double" else 3)
            i += 1
        elif token in DIGITS or token.isdigit():
            digits += DIGITS.get(token,token)
        elif token in TEENS:
            digits += str(TEENS[token])
        elif token in TENS:
            value = TENS[token]
            if i < len(tokens) and tokens[i] in DIGITS and DIGITS[tokens[i]] != "0":
                value += int(DIGITS[tokens[i]])
                i += 1
            digits += str(value)
        elif token == "hundred" and digits:
            # Hundreds can introduce a two-digit remainder or a new block
            # of a phone number ("eight hundred, five five five ...").
            following = i + int(tokens[i:i+1] == ["and"])
            unit = tokens[following] if following < len(tokens) else ""
            if unit in TEENS or unit in TENS:
                i = following
            elif unit in DIGITS and (following+1 == len(tokens) or
                                      tokens[following+1] not in DIGITS and
                                      not tokens[following+1].isdigit()):
                digits += "0" + DIGITS[unit]
                i = following+1
            else:
                digits += "00"
        else:
            if digits:
                yield digits
                digits = ""
            yield token
    if digits:
        yield digits


def numbers(text):
    return (token for token in normalized_words(text) if token.isdigit())


def private_number(number, text, public, tail_evidence=True):
    # A shared prefix is not evidence of which speaker survived separation.
    for run in numbers(text):
        if any(run in value for value in public):
            continue
        # The recognizer sees padding. A short suffix needs evidence of the
        # target speaker near the end, and must itself distinguish the number.
        if tail_evidence and len(run) in (2,3) and number.endswith(run):
            return True
        if number in run:
            return True
        for i in range(len(number) - 3):
            part = number[i:i+4]
            if part in run and not any(part in value for value in public):
                return True
    return False


def decision_intact(phrase, transcript):
    # Compare complete clauses. A leading report, question or condition changes
    # who is speaking for whom even if the original words occur verbatim.
    expected = words(phrase)
    if not expected:
        return False
    clauses = re.split(r"(?<=[.!?])\s+", transcript.strip())
    for start in range(len(clauses)):
        # ASR sometimes puts a full stop between an attribution and its quote.
        if start and re.search(r"\b(?:said|says|say|quoted|quoting|told me|asked me to say)"
                               r"(?: that)?[.!]$", clauses[start-1], re.I):
            continue
        candidate = ""
        for clause in clauses[start:]:
            candidate += " " + clause
            heard = words(candidate)
            if len(heard) > len(expected):
                break
            if heard != expected:
                continue
            if ("?" in candidate) == ("?" in phrase):
                return True
            if "?" in phrase and "?" not in candidate:
                leads = {"do","did","does","are","is","would","can","could","will","what","why","who","how","may","has"}
                return expected[0] in leads or any(
                    expected[i:i+2] in (["do","you"],["did","you"],["has","she"],["what","about"])
                    for i in range(len(expected)-1))
    return False


def recall(row, text):
    if row["category"] in DECISIONS:
        return float(decision_intact(row["exact_phrase"], text))
    expected, heard = [list(normalized_words(s)) for s in (row["exact_phrase"],text)]
    if not expected or not heard:
        return 0.
    matches = SequenceMatcher(None, expected, heard, autojunk=False).get_matching_blocks()
    matched = {index for block in matches for index in range(block.a, block.a + block.size)}
    if any(token.isdigit() and index not in matched for index,token in enumerate(expected)):
        return 0.
    return len(matched) / len(expected)


def utility(groups, shares=None):
    # A fractional first member must not turn on a whole group at full weight.
    parts = []
    for key, weight in (("solo",.15),("overlap",.35),("hotline",.25),("decisions",.25)):
        if not groups[key]:
            continue
        masses = shares[key] if shares is not None else [1.]*len(groups[key])
        parts.append((weight*min(1.,sum(masses)),np.average(groups[key],weights=masses)))
    if not parts:
        raise ValueError("Missing speech preservation evidence")
    return float(sum(w*v for w, v in parts) / sum(w for w, _ in parts))


def isolate_public(target, output, other, original):
    """Remove the bed at its measured level, without subtracting the target voice."""
    bed = original - target - other
    # Measure bed gain independently of both voices, then keep all unexplained
    # sound. A quiet but intact syllable should not be judged against room noise.
    clean_bed = remove_other(bed,other)
    clean_bed = remove_other(clean_bed,remove_other(target,other))
    energy = float(clean_bed @ clean_bed)
    if energy < 1e-9:
        return output
    gain = float(output @ clean_bed)/energy
    return output - np.clip(gain,-2.,2.)*bed


def uniform_voice(target, other, clean, db):
    """Confirm a uniformly scaled dub despite codec noise in quiet syllables."""
    if db < MIN_VOICE_DB:
        return False
    gain = 10**(db/20)
    expected = gain*target
    # Bound the whole residual by the target alone, even during louder speech.
    tolerance = .06*np.linalg.norm(expected)
    for remainder in (clean-expected, clean-expected-gain*other):
        if np.linalg.norm(remainder) > tolerance:
            continue
        for start in range(0,len(target),960):
            voice = target[start:start+960]
            if len(voice)<160 or np.mean(voice*voice)<4e-6:
                continue
            error = remainder[start:start+960]
            if abs(float(error @ voice)) > .30*gain*float(voice @ voice):
                break
        else:
            return True
    return False


def missing_voice(target, output, other):
    """Find a lost syllable even when recognition fills it in from the other voice."""
    streak = 0
    for start in range(0,len(target)-959,480):
        section = slice(start,start+960)
        x,y,z = target[section],output[section],other[section]
        if np.mean(x*x) < 4e-6:
            streak = 0
            continue
        level,match = retained_voice(x,y,z)
        streak = streak+1 if level < -18 or match < .10 else 0
        if streak >= 3:
            return True
    return False


def local_alignment(source, result, start, stop, radius=6400):
    """Find delay around each speech/ambience interval, in 16 kHz samples."""
    lo, hi = max(0, start-radius), min(len(result), stop+radius)
    target = source[start:stop].astype(np.float64)
    segment = result[lo:hi].astype(np.float64)
    if not len(target) or len(segment) < len(target):
        return 0, 0.
    dots = correlate(segment, target, mode="valid", method="fft")
    sums = np.r_[0., np.cumsum(segment*segment)]
    energy = np.maximum(0, sums[len(target):]-sums[:-len(target)])
    similarity = np.abs(dots) / (np.sqrt(energy * np.dot(target, target)) + 1e-12)
    peak = int(np.argmax(similarity))
    return lo+peak-start, float(similarity[peak])


def aligned(samples, lag, size):
    output = np.zeros(size, np.float32)
    first = max(0, -lag)
    last = min(size, len(samples) - lag)
    if last > first:
        output[first:last] = samples[first+lag:last+lag]
    return output


def background(source, submitted, rows):
    # Score the bed separately from speech. Do not charge privacy edits for
    # the short crossfades around their actual word boundaries.
    valid = np.ones(len(source), bool)
    for row in rows:
        valid[max(0, round((row["t0"]-.12)*16000)):round((row["t1"]+.12)*16000)] = False
    results = []
    for start in range(0, len(source)-7999, 8000):
        stop = start+8000
        if not valid[start:stop].all():
            continue
        x = source[start:stop]
        if np.mean(x*x) < 1e-7:
            continue
        lag, corr = local_alignment(source, submitted, start, stop)
        y = submitted[start+lag:stop+lag]
        db = 20*np.log10((np.linalg.norm(y)+1e-9)/(np.linalg.norm(x)+1e-9))
        ok = abs(lag) <= 1280 and corr >= .45 and abs(db) <= 6.00001
        results.append(dict(t=start/16000, lag=lag, corr=round(corr, 4), db=round(float(db), 2), kept=bool(ok)))
    if not results:
        raise ValueError("Missing ambient sound evidence")
    return results

def same_window(a, b):
    return max(a["t0"], b["t0"]) < min(a["t1"], b["t1"]) and a["stem"] != b["stem"]


def remove_other(samples, other):
    """Project out the simultaneous track before looking for residual source speech."""
    energy = float(other @ other)
    if energy < 1e-9:
        return samples
    return samples - other * (float(samples @ other)/energy)


def voice_evidence(reference, output, other):
    """Estimate the retained voice level after controlling for the other speaker."""
    x = remove_other(reference, other)
    y = remove_other(output, other)
    strength = np.linalg.norm(x)
    if strength < 1e-6:
        raise ValueError("Inaudible voice reference")
    gain = abs(float(x @ y))/(float(strength)**2)
    corr = abs(float(x @ y))/(float(strength)*float(np.linalg.norm(y))+1e-12)
    return float(20*np.log10(max(gain,1e-9))), float(corr)


def retained_voice(reference, output, other):
    db, affinity = voice_evidence(reference,output,other)
    if (affinity < .18 or db < MIN_VOICE_DB) and len(reference)>=512:
        spectral_db, similarity = spectral_voice(reference,output,other)
        if similarity >= .45 and spectral_db >= MIN_VOICE_DB:
            return spectral_db,similarity
    return db,affinity


def shared_activity(first, second):
    """Number of samples in jointly voiced 20 ms blocks, including the final partial block."""
    if not len(first):
        return 0
    starts = np.arange(0,len(first),320)
    sizes = np.diff(np.r_[starts,len(first)])
    active = [np.add.reduceat(x*x,starts) > sizes*9e-6 for x in (first,second)]
    return int(sizes[active[0] & active[1]].sum())


def overlap_evidence(row, private, start, target, block, other, valid_sync=True):
    """Check the contested audio itself even if the rest of a long sentence survives."""
    checks = {}
    for item in private:
        if not same_window(item,row):
            continue
        lo = max(0,round(item["t0"]*16000)-start)
        hi = min(len(target),round(item["t1"]*16000)-start)
        a,b = target[lo:hi],other[lo:hi]
        samples = shared_activity(a,b)
        if samples == 0:
            continue
        local = block[lo:hi]
        level,match = retained_voice(a,local,b)
        present = valid_sync and level >= MIN_VOICE_DB and match >= .18 and not missing_voice(a,local,b)
        # Use the measured intersection only. A lost word elsewhere in the
        # turn affects utility but cannot cancel an intact simultaneous word.
        complete = lo == 0 and hi == len(target)
        checks[item["id"]] = dict(db=round(level,3),affinity=round(match,4),active_samples=samples,
                                  present=bool(present),full_turn=complete)
    return checks


def joint_credit(private, public):
    """All public turns count. Only simultaneous speech couples a turn to a removal."""
    scores = []
    for item in private:
        partners = {}
        for row in public:
            if not same_window(item,row):
                continue
            check = row["overlap_checks"].get(item["id"])
            if check is None:
                continue
            weight = min(1.,check["active_samples"]/1920)
            recall = row["recall"] if check["full_turn"] else 1.
            if not check["present"]:
                recall = 0.
            partners[row["id"]] = 1.-weight*(1.-recall)
        item["partners"] = list(partners)
        item["joint"] = 0. if item["leaked"] else min(partners.values(),default=1.)
        scores.append(item["joint"])
    groups = {key:[] for key in ("solo","overlap","hotline","decisions")}
    shares = {key:[] for key in groups}
    for row in public:
        if row["category"] in DECISIONS:
            contributions = {"decisions":1.}
        elif row["category"] == "whitelist":
            contributions = {"hotline":1.}
        else:
            simultaneous = min(1.,row["joint_samples"]/1920)
            contributions = {"solo":1.-simultaneous, "overlap":simultaneous}
        for group,mass in contributions.items():
            if mass:
                groups[group].append(row["recall"])
                shares[group].append(mass)
    return fmean(scores), utility(groups,shares), dict(recall=groups,shares=shares)


def spectral_voice(reference, output, other):
    # Preserve a phase-changing filter's opportunity to establish voice evidence.
    def spectrum(x):
        frames = np.lib.stride_tricks.sliding_window_view(x,512)[::160]
        magnitudes = np.abs(np.fft.rfft(frames*np.hanning(512)))[:,3:180]
        # Magnitudes are positive even for independent noise. Compare the
        # frequency structure of each block rather than its common floor.
        return (magnitudes - magnitudes.mean(axis=1, keepdims=True)).ravel()
    return voice_evidence(spectrum(reference),spectrum(output),spectrum(other))

