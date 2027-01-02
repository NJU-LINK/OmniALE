"""Deterministic perceptual measurements for Case 05 against private clean media."""

from collections import defaultdict

import cv2
import numpy as np
from scipy import ndimage, signal

FRAME_BLOCKS = [(48, 144), (144, 264), (288, 432), (432, 600)]
LIGHT_EVENTS = [(96, 240), (408, 504)]
AUDIO_BLOCKS = [(2, 8), (8, 13), (13, 19), (19, 24)]
SAMPLE_RATE = 48000
ATTACK_TIMES = [
    2 * bar + offset
    for bar in range(12)
    for offset in (0, .1, .38, .5, .7, 1., 1.03, 1.38, 1.5, 1.69)
    if 2.05 < 2 * bar + offset < 23.9
]

# Full-credit and zero-credit anchors, in the units reported by the measurements.
LIMITS = {
    'hand_contour': (.10, .55),
    'residual_trailing': (.06, .32),
    'light_direction': (.13, .50),
    'onset_strength': (1.0, 6.0),
    'natural_decay': (1.25, 7.0),
    'added_pumping': (.40, 2.2),
    'onset_timing': (3., 20.),
}


def band_points(error, name, weight):
    full, zero = LIMITS[name]
    return round(weight * float(np.clip((zero - error) / (zero - full), 0, 1)), 8)


class PictureMeasurements:
    def __init__(self):
        self.by_block = defaultdict(list)
        self.light = defaultdict(lambda: np.zeros(2))
        self.previous_target = None
        self.previous_motion = None
        self.exterior_motion_error = 0.
        self.exterior_motion_samples = 0
        self.exterior_edge_error = 0.
        self.exterior_edge_strength = 0.

    def frame(self, index, restored, target, motion, restored_edges, target_edges, light_projection=None):
        # In the central work area, select reference contour pixels that actually move.
        current = cv2.cvtColor(target, cv2.COLOR_BGR2GRAY)
        before, previous_motion = self.previous_target, self.previous_motion
        self.previous_target, self.previous_motion = current, motion
        if light_projection is not None:
            # Use signed projection against the authored change, in half-second windows.
            self.light[index // 12] += light_projection
        block = next((i for i, (start, end) in enumerate(FRAME_BLOCKS) if start <= index < end), None)
        if block is None or before is None:
            return
        roi = np.zeros_like(motion)
        roi[46:305, 64:512] = True
        contour = motion & roi & (target_edges >= .085) & (cv2.absdiff(current, before) >= 8)
        if contour.sum() >= 64:
            difference = np.abs(restored_edges[contour] - target_edges[contour])
            self.by_block['hand_contour', block].append(float(difference.sum() / target_edges[contour].sum()))

        # Only compare prior moving positions where the current reference has no strong edge.
        reference_delta = (before.astype(np.float32) - current) / 255
        vacated = roi & previous_motion & (np.abs(reference_delta) >= .05) & (target_edges <= .035)
        if vacated.sum() >= 64:
            output = cv2.cvtColor(restored, cv2.COLOR_BGR2GRAY)
            residual = (output.astype(np.float32) - current) / 255
            former = reference_delta[vacated]
            ghost = np.maximum(residual[vacated] * np.sign(former), 0)
            self.by_block['residual_trailing', block].append(float(ghost.sum() / np.abs(former).sum()))

        # Move the overlapping contour pixels out of the existing motion-quality points.
        exterior = motion & ~contour
        self.exterior_motion_error += float(cv2.absdiff(restored, target)[exterior].sum()) / 255
        self.exterior_motion_samples += int(exterior.sum()) * 3
        edges = (target_edges > .08) & ~contour
        self.exterior_edge_error += float(np.abs(restored_edges[edges] - target_edges[edges]).sum())
        self.exterior_edge_strength += float(target_edges[edges].sum())

    def report(self):
        detail = {}
        for label in ('hand_contour', 'residual_trailing'):
            groups = [self.by_block[label, i] for i in range(len(FRAME_BLOCKS))]
            if any(not group for group in groups):
                raise ValueError(f'Missing reference coverage for {label}')
            values = [float(np.quantile(group, .75)) for group in groups]
            detail[label] = dict(error=max(values), block_errors=values, frame_counts=list(map(len, groups)))
        if not self.light or any(den <= 0 for _, den in self.light.values()):
            raise ValueError('Missing authored lighting signal')
        gains = {start * 12: float(num / den) for start, (num, den) in self.light.items()}
        detail['light_direction'] = dict(error=float(np.quantile([abs(1 - v) for v in gains.values()], .9)),
                                         signed_projection_gains=gains, window_frames=12)
        if not self.exterior_motion_samples or self.exterior_edge_strength <= 0:
            raise ValueError('Missing complementary motion and edge pixels')
        detail['complementary_motion'] = dict(
            mae=self.exterior_motion_error / self.exterior_motion_samples,
            relative_edge_error=self.exterior_edge_error / self.exterior_edge_strength,
        )
        return detail


def rms_envelope(audio, milliseconds):
    width = round(milliseconds * SAMPLE_RATE / 1000)
    return np.sqrt(ndimage.uniform_filter1d(np.mean(audio ** 2, axis=1), width) + 1e-12)


def local_audio_features(clean, restored):
    strength, timing = [], []
    ref = rms_envelope(clean, 4)
    out = rms_envelope(restored, 4)
    for onset in ATTACK_TIMES:
        sample = round(onset * SAMPLE_RATE)
        before, after = sample - 576, sample + 1920
        ref_window = ref[before:after]
        out_window = out[before:after]
        flank = np.r_[sample-1440:sample-576, sample+2304:sample+2880]
        good = ref[flank] > .002
        if good.sum() >= 288:
            local_gain = np.median(out[flank][good] / ref[flank][good])
            out_window = out_window / np.clip(local_gain, .35, 2.5)
        # A local rise distinguishes the attacked note from already sounding instruments.
        ref_rise = float(np.quantile(ref_window[600:], .9) - np.median(ref_window[:400]))
        if ref_rise <= .002:
            continue
        out_rise = float(np.quantile(out_window[600:], .9) - np.median(out_window[:400]))
        loss = 20 * np.log10(max(out_rise, ref_rise / 10) / ref_rise)
        strength.append((onset, max(0., -float(loss))))
        # Timing is measured after aligning gain. This replaces amplitude scoring in the old onset item.
        slope_ref = ndimage.gaussian_filter1d(ref_window, 48, order=1)
        slope_out = ndimage.gaussian_filter1d(out_window, 48, order=1)
        if np.linalg.norm(slope_out) > 1e-7:
            lag = signal.correlation_lags(len(slope_out), len(slope_ref))
            valid = np.abs(lag) <= 960
            corr = signal.correlate(slope_out, slope_ref, method='fft')
            timing.append(abs(int(lag[valid][np.argmax(corr[valid])])) * 1000 / SAMPLE_RATE)
        # A missing attack is assessed in strength. Timing has no event to align in that case.
    if not strength:
        raise ValueError('Missing authored attacks')
    return strength, timing


def mpool(values, percentile=.85):
    return float(np.quantile(values, percentile))


def audio_measurements(clean, restored):
    if clean.shape != (1248000, 2) or restored.shape != clean.shape or not np.isfinite(restored).all():
        raise ValueError('Expected finite, aligned 26-second stereo masters')
    strength, timing = local_audio_features(clean, restored)
    details = {
        'onset_strength': dict(error=mpool([v for _, v in strength]), event_count=len(strength),
                               events=[dict(seconds=t, relative_rise_error_db=v) for t, v in strength]),
        'onset_timing': dict(error=mpool(timing) if timing else LIMITS['onset_timing'][1], event_count=len(timing)),
    }

    # Remove small transport delays before comparing decay and gain. The original PCM
    # still goes through the alignment gates, and attack timing uses the unshifted signal.
    reference_slice, output_slice = (a[2*SAMPLE_RATE:24*SAMPLE_RATE:8].mean(axis=1)
                                     for a in (clean, restored))
    max_lag = 120
    middle = len(reference_slice)-1
    corr = signal.correlate(output_slice, reference_slice, method='fft')
    offset = int(np.argmax(corr[middle-max_lag:middle+max_lag+1])) - max_lag
    aligned = np.roll(restored, -8*offset, axis=0)

    # Measure decay shape within the interval before the next authored note.
    bands = [(120, 600), (600, 2400), (2400, 8000)]
    decay = defaultdict(list)
    for low, high in bands:
        bp = signal.butter(3, (low, high), btype='bandpass', fs=SAMPLE_RATE, output='sos')
        ref, out = (rms_envelope(signal.sosfiltfilt(bp, audio, axis=0), 10) for audio in (clean, aligned))
        for onset, following in zip(ATTACK_TIMES, ATTACK_TIMES[1:]):
            if following - onset < .17:
                continue
            start, end = round((onset + .055) * SAMPLE_RATE), round((following - .025) * SAMPLE_RATE)
            early_ref = float(np.median(ref[start:start + 480]))
            late_ref = float(np.median(ref[end - 480:end]))
            if late_ref < .00035 or early_ref < late_ref * 1.3:
                continue
            early_out = max(float(np.median(out[start:start + 480])), 1e-5)
            reference_shape = ref[start:end:240] / early_ref
            output_shape = out[start:end:240] / early_out
            error_db = np.abs(20 * np.log10(np.maximum(output_shape, .005) / np.maximum(reference_shape, .005)))
            decay[onset].append(float(np.mean(error_db)))
    if len(decay) < 12:
        raise ValueError('Missing usable reference tails')
    details['natural_decay'] = dict(error=mpool([max(v) for v in decay.values()]), event_count=len(decay),
                                     events=[dict(seconds=t, error_db=max(v)) for t, v in decay.items()])

    # Estimate short-window gain by projection onto the clean waveform. Natural music
    # modulation cancels in the ratio. Filter the residual gain in the 2–8 Hz pumping band.
    width = 480
    x, y = clean.reshape(-1, width, 2), aligned.reshape(-1, width, 2)
    energy = np.sum(x * x, axis=(1, 2))
    gain = np.sum(x * y, axis=(1, 2)) / np.maximum(energy, 1e-12)
    time = (np.arange(len(gain)) + .5) / 100
    pump = []
    # Isolate modulation beyond recurring beat-locked transients and tail truncation.
    # Mask attack neighborhoods before estimating the reference-conditioned gain.
    attack_distance = np.min(np.abs(time[:, None] - ATTACK_TIMES), axis=1)
    supported = (energy >= width * 2 * .001 ** 2) & (attack_distance >= .055)
    indices = np.arange(len(time))
    gain_db = np.interp(indices, indices[supported], 20 * np.log10(np.clip(gain[supported], .04, 4)))
    beat_curves = gain_db[200:2400].reshape(11, 200)
    gain_db -= np.resize(np.median(beat_curves, axis=0), len(time))
    sos = signal.butter(2, (2, 8), btype='bandpass', fs=100, output='sos')
    for start, end in AUDIO_BLOCKS:
        selection = (time >= start) & (time < end)
        if supported[selection].sum() < 80:
            raise ValueError('Missing usable reference samples for pumping')
        modulation = signal.sosfiltfilt(sos, gain_db[selection])
        pump.append(mpool(np.abs(modulation[20:-20]), .95))
    details['added_pumping'] = dict(error=max(pump), block_errors=pump)
    return details
