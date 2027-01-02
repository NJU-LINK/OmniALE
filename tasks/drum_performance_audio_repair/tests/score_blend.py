"""Measure edit continuity in the delivered stereo PCM."""

import numpy as np

from delivery_checks import (
    CONTEXT_FRAMES, FRAME_BYTES, HERE, SAMPLE_RATE, sample_bounds, silent_intervals, strict_json,
)

EDGE_BLOCK = SAMPLE_RATE // 25
EDGE_RADIUS = 8 * EDGE_BLOCK
INNER_BLOCK = SAMPLE_RATE // 50
EDGE_TOLERANCE_DB = 5.5
FLOOR_MARGIN_DB = 6.0
DYNAMIC_TOLERANCE_DB = 6.0


def decode_stereo(pcm):
    """Decode interleaved signed 24-bit samples without downmixing."""
    octets = np.frombuffer(pcm, dtype=np.uint8).reshape(-1, FRAME_BYTES // 2).astype(np.int32)
    signed = octets @ np.array([1, 256, 65536], dtype=np.int32)
    return ((signed ^ 0x800000) - 0x800000).reshape(-1, 2) / 0x800000


def rms(samples):
    return float(np.sqrt(np.mean(np.square(samples))))


def decibels(ratio):
    return float(20 * np.log10(max(ratio, 1e-9)))


def block_rms(audio, size):
    blocks = audio[:len(audio) // size * size].reshape(-1, size, 2)
    return np.sqrt(np.mean(np.square(blocks), axis=(1, 2)))


def level_step(audio, anchor):
    """Signed change at a fixed video time, independent of the submitted fade length."""
    levels = block_rms(audio[anchor - EDGE_RADIUS:anchor + EDGE_RADIUS], EDGE_BLOCK)
    before, after = np.median(levels.reshape(2, 8), axis=1)
    return decibels(max(after, 1e-6) / max(before, 1e-6))


def interior_levels(audio, start, end):
    # Reserve the first and last 320 ms for the two seam measurements.
    rms_values = block_rms(audio[start + EDGE_RADIUS:end - EDGE_RADIUS], INNER_BLOCK)
    return 20 * np.log10(np.maximum(rms_values, 1e-6))


def active_range(levels, floor):
    active = levels[levels >= floor]
    if len(active) < 2:
        return None
    low, high = np.percentile(active, [10, 90])
    return float(high - low)


def low_intervals(levels, threshold, offset, block, min_blocks):
    quiet = levels < threshold
    edges = np.flatnonzero(np.diff(np.r_[False, quiet, False]))
    return [[float(offset + start * block) / SAMPLE_RATE, float(offset + end * block) / SAMPLE_RATE]
            for start, end in zip(edges[::2], edges[1::2], strict=True) if end - start >= min_blocks]


def seam(audio, sample, anchor, expected_db):
    """An isolated sample jump or a sudden drop in a sustained tail."""
    radius = SAMPLE_RATE // 100  # Search within 10 ms of the edit boundary.
    side = SAMPLE_RATE // 20
    clip = audio[sample - side:sample + side]
    delta = np.abs(np.diff(clip, axis=0))
    center = delta[side - radius - 1:side + radius]
    local_scale = np.maximum(np.quantile(delta[:side - radius - 1], 0.995, axis=0),
                             np.quantile(delta[side + radius:], 0.995, axis=0))
    jump = np.max(center, axis=0)
    click = bool(np.any(jump > np.maximum(0.015, 5 * local_scale)))

    # Contrast the two halves around the loudest discontinuity. A normal new attack
    # can raise the level. A loud, sustained signal that suddenly dies can be a cut.
    cut_sample = sample - radius + int(np.argmax(np.max(center, axis=1)))
    block = SAMPLE_RATE // 100
    energy = [rms(audio[cut_sample + i * block:cut_sample + (i + 1) * block]) for i in range(-3, 3)]
    high = min(energy[:3])
    low = max(energy[3:])
    tail_cut = high >= 0.008 and high > 10 * max(low, 1e-6) and float(max(jump)) > 0.7 * high

    step = level_step(audio, anchor)
    error = abs(step - expected_db)
    return {'score': int(not click and not tail_cut and error <= EDGE_TOLERANCE_DB),
            'at_s': sample / SAMPLE_RATE, 'anchor_s': anchor / SAMPLE_RATE,
            'step_db': step, 'reference_step_db': expected_db,
            'absolute_error_db': error, 'tolerance_db': EDGE_TOLERANCE_DB,
            'isolated_jump': click, 'tail_cut': tail_cut, 'peak_step': float(max(jump)),
            'peak_step_ratio': float(max(jump / np.maximum(local_scale, 1e-6))),
            'tail_drop_db': decibels(high / max(low, 1e-6)), 'strongest_step_s': cut_sample / SAMPLE_RATE}


def quiet_gaps(pcm, audio, left, right, levels, offset, floor_db):
    frame = SAMPLE_RATE // 100
    context = np.concatenate((audio[left - CONTEXT_FRAMES:left], audio[right:right + CONTEXT_FRAMES]))
    # At least 250 ms below both normal playing levels and a conservative near-silence threshold.
    floor = max(0.0001, min(0.001, 0.01 * rms(context)))
    near_silence = low_intervals(block_rms(audio[left:right], frame), floor, left, frame, 25)
    silence = silent_intervals(pcm, left, right)
    dips = low_intervals(levels, floor_db, offset, INNER_BLOCK, 4)
    return {'score': int(not (near_silence or silence or dips)), 'quiet_intervals_s': near_silence,
            'digital_silence_s': silence, 'activity_floor': floor,
            'low_level_intervals_s': dips, 'reference_floor_dbfs': floor_db,
            'minimum_low_level_ms': 80}


def phrase_continuity(audio, boundaries, spans, gaps, measured_db, expected_db):
    """Check sustained level changes and activity in annotated continuous playing."""
    frame = SAMPLE_RATE // 20
    transitions = []
    for point in boundaries:
        if any(start < (point + 6 * frame) / SAMPLE_RATE and end > (point - 6 * frame) / SAMPLE_RATE
               for start, end in gaps):
            continue
        # Medians over six 50 ms blocks limit the influence of an isolated hit.
        blocks = [rms(audio[point + i * frame:point + (i + 1) * frame]) for i in range(-6, 6)]
        before, after = (float(np.median(part)) for part in (blocks[:6], blocks[6:]))
        change_db = abs(decibels(max(before, 1e-6) / max(after, 1e-6)))
        transitions.append({'at_s': point / SAMPLE_RATE, 'change_db': change_db,
                            'level_break': max(before, after) >= 0.004 and change_db > 20})
    rolls = []
    for span in spans:
        start, end = sample_bounds((span['test_start_sec'], span['test_end_sec']))
        start += frame * 2
        end -= frame * 2
        levels = [rms(audio[i:i + frame]) for i in range(start, end - frame + 1, frame)]
        if levels:
            # A 150 ms dropout in a continuous roll is detectable without matching individual hits.
            floor = max(0.001, 0.18 * float(np.median(levels)))
            interruptions = []
            for i in range(len(levels) - 2):
                begin = (start + i * frame) / SAMPLE_RATE
                end_s = begin + 0.15
                if max(levels[i:i + 3]) < floor and not any(a < end_s and b > begin for a, b in gaps):
                    interruptions.append([begin, end_s])
            rolls.append({'id': span['id'], 'dropout': bool(interruptions),
                          'intervals_s': interruptions, 'activity_floor': floor})
    error = abs(measured_db - expected_db) if measured_db is not None else None
    level_break = any(row['level_break'] for row in transitions)
    dropout = any(row['dropout'] for row in rolls)
    passed = error is not None and error <= DYNAMIC_TOLERANCE_DB and not (level_break or dropout)
    return {'score': int(passed), 'level_transitions': transitions, 'continuous_spans': rolls,
            'active_range_db': measured_db, 'reference_range_db': expected_db,
            'absolute_error_db': error, 'tolerance_db': DYNAMIC_TOLERANCE_DB}


def score_blending(pcm, edits, annotations):
    frozen = strict_json(HERE / 'ground_truth/continuity.json')['regions']
    audio = decode_stereo(pcm)
    results = {}
    for region, edit in edits.items():
        if edit is None:
            results[region] = {key: {'score': 0, 'reason': 'No edited samples'} for key in
                               ('B1_entry', 'B2_exit', 'B3_no_break', 'B4_phrase_flow')}
            continue
        left, right = edit
        spec = annotations[region]
        start, end = sample_bounds(spec['support_sec'])
        reference = frozen[region]
        entry = seam(audio, left, start, reference['entry_step_db'])
        exit_seam = seam(audio, right, end, reference['exit_step_db'])
        levels = interior_levels(audio, start, end)
        floor_db = reference['p10_dbfs'] - FLOOR_MARGIN_DB
        gaps = quiet_gaps(pcm, audio, left, right, levels, start + EDGE_RADIUS, floor_db)
        boundaries = [point for point, result in ((left, entry), (right, exit_seam)) if result['score']]
        gap_intervals = gaps['quiet_intervals_s'] + gaps['digital_silence_s'] + gaps['low_level_intervals_s']
        phrase = phrase_continuity(audio, boundaries, spec['continuous_spans'], gap_intervals,
                                   active_range(levels, floor_db), reference['active_range_db'])
        results[region] = {
            'B1_entry': entry,
            'B2_exit': exit_seam,
            'B3_no_break': gaps,
            'B4_phrase_flow': phrase,
        }
    return results
