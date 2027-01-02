"""Common 50/50 scoring from host-owned restoration measurements."""

import numpy as np

PICTURE_WEIGHTS = {
    'restoration':15, 'motion_detail':9, 'temporal':4, 'lighting':11, 'protected':3,
    'motion_boundary':4, 'local_artifact':3, 'light_direction':1,
}
CASE05_AUDIO = {
    'relative_improvement':10, 'absolute_waveform':9, 'spectral_fidelity':10, 'onset_timing':4,
    'damage_events':2, 'stereo_preservation':4, 'normal_protection':3, 'onset_strength':3,
    'natural_decay':3, 'added_pumping':2,
}
SPRING_AUDIO = {
    'relative_improvement':11, 'absolute_waveform':9, 'spectral_fidelity':9, 'onset_timing':4,
    'damage_events':2, 'stereo_preservation':3, 'normal_protection':4, 'onset_strength':3,
    'narrative_effects':2, 'added_pumping':1.5, 'metallic_artifacts':1.5,
}

PICTURE_ANCHORS = {
    '05': {
        'restoration':(12.,1.), 'motion_interior':(.008,.055), 'motion_edges':(.075,.55),
        'temporal':(.004,.030), 'lighting':(.002,.024), 'protected':(.0008,.005),
        'motion_boundary':(.085,.48), 'local_artifact':(.050,.30), 'light_direction':(.11,.44),
    },
    '15': {
        'restoration':(14.,2.), 'motion_interior':(.005,.040), 'motion_edges':(.04,.45),
        'temporal':(.002,.022), 'lighting':(.0012,.015), 'protected':(.0004,.004),
        'motion_boundary':(.05,.40), 'local_artifact':(.055,.44), 'light_direction':(.05,.28),
    },
}
AUDIO_ANCHORS = {
    '05': {
        'relative_improvement':(19.,1.), 'absolute_waveform':(38.,4.),
        'spectral_fidelity':(.60,11.), 'onset_timing':(2.,17.),
        'damage_events':(32.,4.), 'stereo_preservation':(.008,.21), 'normal_protection':(52.,30.),
        'onset_strength':(.85,5.5), 'natural_decay':(1.05,6.4), 'added_pumping':(.32,2.),
    },
    '15': {
        'relative_improvement':(25.,.5), 'absolute_waveform':(44.,3.),
        'spectral_fidelity':(.40,7.7), 'onset_timing':(1.25,11.),
        'damage_events':(38.,6.), 'stereo_preservation':(.005,.15), 'normal_protection':(57.,32.),
        'onset_strength':(.65,4.2), 'narrative_effects':(.075,.55),
        'added_pumping':(.18,1.5), 'metallic_artifacts':(.065,.62),
    },
}

def quality(value, anchors):
    full, zero = anchors
    return np.clip((np.asarray(value, dtype=float)-zero)/(full-zero),0.,1.)

def recovery_credit(value, anchors, transition, fraction):
    # Give partial credit for measurable repair; reserve the final fraction for near-clean output.
    full, zero = anchors
    return np.interp(np.asarray(value,dtype=float), [zero,transition,full], [0.,fraction,1.])

def loss_credit(value, anchors, transition, fraction):
    full, zero = anchors
    return np.interp(np.asarray(value,dtype=float), [full,transition,zero], [1.,fraction,0.])

def pooled(values):
    values=np.sort(np.atleast_1d(values))
    if len(values)==0 or not np.isfinite(values).all():
        raise ValueError('Quality inputs must be finite and nonempty')
    return float((values.mean()+values[:int(np.ceil(len(values)/4))].mean())/2)

def picture_points(case, metrics):
    detail=metrics['restoration_quality_l1']
    values={
        'restoration':metrics['block_psnr_gain_db'],
        'temporal':metrics['temporal_residual'],
        'lighting':metrics['light_maximum_frame_tile_mae'],
        'protected':metrics['protected_maximum_frame_mae'],
    }
    if case=='05':
        interior=detail['complementary_motion']['mae']
        edge=detail['complementary_motion']['relative_edge_error']
        values.update(motion_boundary=detail['hand_contour']['error'],
                      local_artifact=detail['residual_trailing']['error'],
                      light_direction=detail['light_direction']['error'])
    else:
        interior=detail['interior_motion']
        edge=detail['other_edges']
        values.update(motion_boundary=detail['motion_boundaries']['values'],
                      local_artifact=detail['shadow_boundaries']['values'],
                      light_direction=detail['light_direction']['values'])
    config=PICTURE_ANCHORS[case]
    scored={name:PICTURE_WEIGHTS[name]*pooled(quality(value,config[name])) for name,value in values.items()}
    if case == '05':
        scored['restoration'] = PICTURE_WEIGHTS['restoration'] * pooled(
            recovery_credit(values['restoration'], config['restoration'], 3., .50))
    else:
        for key in ('motion_boundary','local_artifact'):
            scored[key] = PICTURE_WEIGHTS[key] * pooled(
                loss_credit(values[key],config[key],.27,.48))
    scored['motion_detail']=PICTURE_WEIGHTS['motion_detail']*float(
        (quality(interior,config['motion_interior'])+quality(edge,config['motion_edges']))/2)
    return scored

def audio_values(case, metrics):
    detail=metrics['restoration_quality_l1']
    if case=='15':
        return detail['values']
    blocks=metrics['blocks']
    data={
        'relative_improvement':[d['improvement_db'] for d in blocks],
        'absolute_waveform':[d['output_snr_db'] for d in blocks],
        'spectral_fidelity':[d['spectral_distance_db'] for d in blocks],
        'damage_events':[d['snr_db'] for d in metrics['event_windows']],
        'stereo_preservation':metrics['stereo_errors'],
        'normal_protection':min(metrics['protected_snr_db']),
    }
    for key in ('onset_timing','onset_strength','natural_decay','added_pumping'):
        data[key]=detail[key]['error']
    return data

def audio_points(case, metrics):
    values=audio_values(case,metrics)
    weights=CASE05_AUDIO if case=='05' else SPRING_AUDIO
    anchors=AUDIO_ANCHORS[case]
    scores = {name:weights[name]*pooled(quality(values[name],anchors[name])) for name in weights}
    if case == '05':
        early = {'relative_improvement': (4.,.27), 'absolute_waveform':(10.,.23)}
        scores['spectral_fidelity'] = weights['spectral_fidelity'] * pooled(
            loss_credit(values['spectral_fidelity'],anchors['spectral_fidelity'],7.5,.42))
    else:
        early = {'relative_improvement': (3.5,.70), 'absolute_waveform':(6.,.55)}
        scores['spectral_fidelity'] = weights['spectral_fidelity'] * pooled(
            loss_credit(values['spectral_fidelity'],anchors['spectral_fidelity'],5.6,.63))
    for key, (transition, fraction) in early.items():
        scores[key] = weights[key] * pooled(recovery_credit(values[key],anchors[key],transition,fraction))
    return scores
