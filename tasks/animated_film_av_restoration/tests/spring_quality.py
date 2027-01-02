"""Case 15 objective quality metrics for the Spring picture and stereo mix."""

from collections import defaultdict
from itertools import pairwise

import cv2
import numpy as np
from scipy import ndimage, signal

PICTURE_POINTS = {
    'restoration': 18, 'motion_detail': 18, 'temporal': 6, 'lighting': 12, 'protected': 6,
    'motion_boundaries': 4, 'shadow_boundaries': 4, 'light_direction': 2,
}
AUDIO_POINTS = {
    'relative_improvement': 6, 'absolute_waveform': 6, 'spectral_fidelity': 6,
    'onset_timing': 2, 'damage_events': 1, 'stereo_preservation': 1, 'normal_protection': 2,
    'narrative_effects': 2, 'onset_strength': 2, 'added_pumping': 1, 'metallic_artifacts': 1,
}
# Anchors are (full-credit, zero-credit). The slope does not alter the published L0 gates.
PICTURE_ANCHORS = {
    'restoration': (11., 2.), 'interior_motion': (.006, .045), 'other_edges': (.045, .50),
    'temporal': (.0025, .024), 'lighting': (.0015, .016), 'protected': (.0005, .0045),
    'motion_boundaries': (.055, .42), 'shadow_boundaries': (.06, .48),
    'light_direction': (.055, .30),
}
AUDIO_ANCHORS = {
    'relative_improvement': (23., 2.), 'absolute_waveform': (42., 7.),
    'spectral_fidelity': (.45, 8.), 'onset_timing': (1.5, 12.), 'damage_events': (36., 6.),
    'stereo_preservation': (.006, .16), 'normal_protection': (55., 32.),
    'narrative_effects': (.08, .58), 'onset_strength': (.7, 4.5),
    'added_pumping': (.20, 1.6), 'metallic_artifacts': (.07, .65),
}
VISUAL_BLOCKS = ((48,144), (144,264), (288,432), (432,600))
SOUND_BLOCKS = ((2,8),(8,13),(13,19),(19,24))
SAMPLE_RATE = 48000


def scaled(value, anchors):
    full, zero = anchors
    return np.clip((np.asarray(value) - zero) / (full - zero), 0., 1.)


def pool(values):
    """Average quality with an equal contribution from the worst quarter."""
    values = np.sort(np.atleast_1d(values))
    if not len(values) or not np.isfinite(values).all():
        raise ValueError('Invalid or missing quality measurements')
    return float(.5 * values.mean() + .5 * values[:int(np.ceil(len(values)/4))].mean())


class PictureMeasurements:
    def __init__(self, cuts):
        self.cuts = set(cuts)
        self.errors = defaultdict(list)
        self.light = defaultdict(lambda: np.zeros(2))
        self.prev = None
        self.interior_error = self.interior_count = 0.
        self.other_error = self.other_energy = 0.

    def frame(self, index, restored, target, motion, restored_edges, target_edges, light_projection=None):
        previous = self.prev
        gray = cv2.cvtColor(target, cv2.COLOR_BGR2GRAY)
        self.prev = gray
        if light_projection is not None:
            self.light[index // 12] += light_projection
        block = next((i for i, (a,b) in enumerate(VISUAL_BLOCKS) if a <= index < b), None)
        if block is None:
            return
        # Evaluate motion between true cuts. Shadow edges are a disjoint set of reference pixels.
        moving = np.zeros_like(motion)
        if previous is not None and index not in self.cuts:
            moving = motion & (target_edges >= .07) & (cv2.absdiff(gray, previous) >= 6)
        shadow = (~moving) & (gray <= 72) & (target_edges > .028) & (target_edges <= .12)
        for name, mask in (('motion_boundaries',moving), ('shadow_boundaries',shadow)):
            if mask.sum() >= 64:
                error = np.abs(restored_edges[mask] - target_edges[mask]).sum() / target_edges[mask].sum()
                self.errors[name,block].append(float(error))
        remaining = ~(moving | shadow)
        interior = motion & remaining
        self.interior_error += float(cv2.absdiff(restored, target)[interior].sum()) / 255
        self.interior_count += int(interior.sum()) * 3
        edges = (target_edges > .08) & remaining
        self.other_error += float(np.abs(restored_edges[edges] - target_edges[edges]).sum())
        self.other_energy += float(target_edges[edges].sum())

    def report(self):
        report = {}
        for name in ('motion_boundaries','shadow_boundaries'):
            groups = [self.errors[name,i] for i in range(len(VISUAL_BLOCKS))]
            if any(not frames for frames in groups):
                raise ValueError(f'Missing reference coverage for {name}')
            report[name] = {'values':[float(np.quantile(v,.75)) for v in groups],
                            'frame_counts':list(map(len,groups))}
        if not self.light or any(den <= 0 for _,den in self.light.values()):
            raise ValueError('Missing authored light projections')
        gains = [float(num/den) for _,(num,den) in sorted(self.light.items())]
        report['light_direction'] = {'values':[float(np.quantile(np.abs(1-np.array(gains)),.9))],
                                     'signed_gains':gains}
        if not self.interior_count or not self.other_energy:
            raise ValueError('Missing complementary motion detail')
        report['interior_motion'] = self.interior_error / self.interior_count
        report['other_edges'] = self.other_error / self.other_energy
        return report


def picture_scores(metrics):
    quality = metrics['restoration_quality_l1']
    values = {
        'restoration':metrics['block_psnr_gain_db'], 'temporal':metrics['temporal_residual'],
        'lighting':metrics['light_maximum_frame_tile_mae'], 'protected':metrics['protected_maximum_frame_mae'],
    }
    values.update({key:quality[key]['values'] for key in ('motion_boundaries','shadow_boundaries','light_direction')})
    scores = {k:PICTURE_POINTS[k]*pool(scaled(value,PICTURE_ANCHORS[k])) for k,value in values.items()}
    scores['motion_detail'] = PICTURE_POINTS['motion_detail'] * float(np.mean([
        scaled(quality[key],PICTURE_ANCHORS[key]) for key in ('interior_motion','other_edges')
    ]))
    return scores


def filter_audio(audio, bounds, rate=SAMPLE_RATE):
    sos = signal.butter(3,bounds,btype='bandpass',fs=rate,output='sos')
    return signal.sosfiltfilt(sos,audio,axis=0)


def onset_measures(ref, out, onsets):
    # Follow the actual reference envelope around each approximate score annotation.
    def envelope(audio):
        return np.sqrt(ndimage.uniform_filter1d(np.mean(audio**2, axis=1),480)+1e-12)
    power_ref,power_out = map(envelope,(ref,out))
    timing,strength = [],[]
    for t in onsets:
        mid = round(t*SAMPLE_RATE)
        window = slice(mid-2400,mid+4800)
        x,y = power_ref[window],power_out[window]
        slope_x,slope_y = (ndimage.gaussian_filter1d(v,120,order=1)[::8] for v in (x,y))
        correlation = signal.correlate(slope_y,slope_x,method='fft')
        lags = signal.correlation_lags(len(slope_y),len(slope_x))
        mask = np.abs(lags) <= 120
        delay = int(lags[mask][np.argmax(correlation[mask])])
        timing.append(abs(delay)/6)
        # Compare the strongest reference rises after correcting the local timing for this check.
        x = np.maximum(slope_x,0)
        y = np.maximum(np.roll(slope_y,-delay),0)
        core = slice(124,-124)
        weights = x[core]**2
        ref_peak = float(np.dot(weights,x[core]))
        if ref_peak > 1e-15:
            relative = float(np.dot(weights,y[core])/ref_peak)
            strength.append(max(0.,-20*np.log10(np.clip(relative,.06,1.))))
    if len(strength) < 12:
        raise ValueError('Insufficient scored musical attacks')
    return timing,strength


def narrative_measures(clean, output, onsets):
    """Measure retention of the original high-frequency transient windows in the full mix."""
    high_ref,high_out = (filter_audio(v,(1800,8800)) for v in (clean,output))
    width = 480
    x,y = (v.reshape(-1,width,2) for v in (high_ref,high_out))
    energy = np.sqrt(np.mean(x**2,axis=(1,2)))
    novelty = energy - ndimage.median_filter(energy,size=17)
    time = (np.arange(len(energy))+.5)/100
    candidates,_ = signal.find_peaks(novelty,distance=22)
    reference_windows = []
    for start,end in SOUND_BLOCKS:
        options = [i for i in candidates if start+.12<time[i]<end-.12
                   and np.min(np.abs(time[i]-onsets))>.12 and novelty[i]>.00008]
        strongest = sorted(options,key=lambda i:novelty[i],reverse=True)[:3]
        if len(strongest) < 2:
            raise ValueError('Insufficient original-mix transient coverage')
        for i in strongest:
            section = slice(i-5,i+7)
            xa,ya = x[section],y[section]
            errors = float(np.linalg.norm(ya-xa)/max(np.linalg.norm(xa),1e-9))
            reference_windows.append({'seconds':float(time[i]),'relative_error':errors})
    return reference_windows


def artifact_measures(clean, output):
    width = 480
    x,y = (a.reshape(-1,width,2) for a in (clean,output))
    energy = np.sum(x*x,axis=(1,2))
    gain = np.sum(x*y,axis=(1,2))/np.maximum(energy,1e-12)
    time = (np.arange(len(energy))+.5)/100
    usable = energy >= 2*width*.0005**2
    indices = np.arange(len(time))
    gain_db = np.interp(indices,indices[usable],20*np.log10(np.clip(gain[usable],.05,4)))
    # Measure fluctuating gain in each damage interval separately, excluding filter boundaries.
    pump = []
    for start,end in SOUND_BLOCKS:
        section = (time>=start)&(time<end)
        modulation = filter_audio(gain_db[section],(2,8),rate=100)
        pump.append(float(np.quantile(np.abs(modulation[20:-20]),.95)))

    # Added isolated narrowband energy relative to the local reference floor.
    freq,times,zx = signal.stft(clean,SAMPLE_RATE,nperseg=2048,noverlap=1568,axis=0)
    _,_,zy = signal.stft(output,SAMPLE_RATE,nperseg=2048,noverlap=1568,axis=0)
    ref = np.sqrt(np.mean(np.abs(zx)**2,axis=1))
    out = np.sqrt(np.mean(np.abs(zy)**2,axis=1))
    b = (freq>=1200)&(freq<=11000)
    ref,out = ref[b],out[b]
    floor = ndimage.median_filter(ref,size=(9,1))
    excess = np.maximum(out - np.maximum(ref,floor) - .000015,0)
    isolated = np.maximum(excess-2.5*ndimage.median_filter(excess,size=(9,1)),0)
    ratio = np.linalg.norm(isolated,axis=0)/np.maximum(np.linalg.norm(ref,axis=0),.00009)
    metal = [float(np.quantile(ratio[(times>=a)&(times<b)],.95)) for a,b in SOUND_BLOCKS]
    return pump,metal


def sound_scores(legacy_metrics, clean, output, onsets):
    if output.shape != (1248000,2) or clean.shape != output.shape or not np.isfinite(output).all():
        raise ValueError('Expected aligned 26-second stereo audio masters')
    ref,out = (filter_audio(v,(160,5200)) for v in (clean,output))
    timing,strength = onset_measures(ref,out,onsets)
    narrative = narrative_measures(clean,output,np.asarray(onsets))
    pump,metal = artifact_measures(clean,output)
    blocks = legacy_metrics['blocks']
    values = {
        'relative_improvement':[r['improvement_db'] for r in blocks],
        'absolute_waveform':[r['output_snr_db'] for r in blocks],
        'spectral_fidelity':[r['spectral_distance_db'] for r in blocks],
        'onset_timing':timing,'onset_strength':strength,
        'damage_events':[r['snr_db'] for r in legacy_metrics['event_windows']],
        'stereo_preservation':legacy_metrics['stereo_errors'],
        'normal_protection':[min(legacy_metrics['protected_snr_db'])],
        'narrative_effects':[row['relative_error'] for row in narrative],
        'added_pumping':pump,'metallic_artifacts':metal,
    }
    scores = {k:AUDIO_POINTS[k]*pool(scaled(value,AUDIO_ANCHORS[k])) for k,value in values.items()}
    return scores, {'values':values,'narrative_windows':narrative}
