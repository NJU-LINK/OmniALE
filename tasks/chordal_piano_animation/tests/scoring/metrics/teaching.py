"""Score visibility, retaining credit for locally demonstrated actions."""
import math


def teaching_score(decisions, windows=None, duration=None):
    def passed(key):
        return decisions.get(key, {}).get('pass') is True

    items = {key: {'earned': float(passed(key)), 'maximum': 1}
             for key in ('key_location', 'hands_distinguishable', 'continuous_demonstration')}
    # Both observations must hold in the SAME interval. A clear contact in one
    # interval cannot compensate for an unobservable action in another.
    evidence=[]
    if windows is None:
        demonstrated = float(passed('touch_visible') and passed('action_sequence'))
    else:
        if duration is None or not math.isfinite(duration) or duration <= 0:
            raise ValueError('Teaching evidence requires a positive full duration')
        previous=0.;credited=0.
        for window in windows:
            start=window['start'];length=window['duration'];end=start+length
            if (not all(math.isfinite(x) for x in (start,length)) or length<=0
                    or start<previous-1e-7 or end>duration+1e-7):
                raise ValueError('Invalid or overlapping teaching evidence windows')
            local=window['decisions']
            ok=all(local.get(key,{}).get('pass') is True for key in ('touch_visible','action_sequence'))
            if ok:credited+=length
            evidence.append({'start':start,'duration':length,'pass':ok})
            previous=end
        demonstrated=min(1.,credited/duration)
    items['demonstrated_actions'] = {
        'earned': 4.0*demonstrated, 'maximum': 4,
        'demonstrated_duration_fraction':demonstrated,
        'required_visual_evidence': ['touch_visible', 'action_sequence'],
        'windows':evidence,
        'reason': 'Both contact and the performed action sequence must be observable locally; missing intervals earn no credit.'}
    points = sum(item['earned'] for item in items.values())
    return {'points': points, 'maximum': 7, 'fraction': points / 7, 'items': items,
            'scope': 'Delivered-video observability; geometric correctness is scored in piano_performance_animation.'}
