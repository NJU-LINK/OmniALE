"""Continuous content score and two tiers of technical checks."""
from metrics.scorecard import aggregate as content_score
from settings import RUBRIC


def policy():
    return {**RUBRIC['layer1'], 'visual_rule': RUBRIC['layer2'], 'scoring_version': RUBRIC['scoring_version']}


def layer_zero(gates, rules=None):
    rules = RUBRIC['layer0'] if rules is None else rules
    names = rules['early_zero_gates'] + rules['compliance_gates']
    measured = {name: gates.get(name) for name in names}
    return {'passed': all(value is True for value in measured.values()),
            'early_zero_failed': any(measured[name] is False for name in rules['early_zero_gates']),
            'gates': measured}


def score_status(score, layer, *, offline=False):
    if layer['early_zero_failed']:
        return 'hard_gate_failed'
    if score is None:
        return 'scoring_incomplete'
    return 'offline_mock_scored' if offline else 'scored'


def paired_gate(*values):
    if any(value is False for value in values):
        return False
    return True if all(value is True for value in values) else None


def technical_gates(media, project):
    post = media.get('postproduction', {})
    audio = media.get('audio', {})
    return {
        'delivery_files': True,
        'media_format_valid': paired_gate(media.get('video_contract', {}).get('valid'),
                                          project.get('timebase_pass')),
        'projects_editable': project.get('editable_pass', project.get('structural_pass')),
        'real_3d_grounding': project.get('grounding_pass'),
        # Historical, hash-bound archive payloads predate the decoded PCM peak field.
        'audio_non_silent': paired_gate(media.get('audio_format_valid', True),
                                        audio.get('non_silent', True if audio.get('identity_pass') is True else None)),
        'video_replay_match': paired_gate((project.get('video_replay') or {}).get('passed'),
                                          (post.get('video_replay') or {}).get('passed')),
        'audio_replay_match': paired_gate((project.get('audio_replay') or {}).get('passed'),
                                          (post.get('audio_replay') or {}).get('passed'), post.get('independent_audio')),
        'subtitle_editability': paired_gate(post.get('subtitle_editability'), post.get('font_delivered', True),
                                             post.get('structural_pass', True),
                                             media.get('subtitles', {}).get('display', {}).get('native_srt_matches', True)),
    }


def aggregate(observations):
    media, project, visual = (observations[key] for key in ('media', 'project', 'visual'))
    layer = layer_zero(technical_gates(media, project))
    details = dict(observations)
    if layer['early_zero_failed']:
        score = RUBRIC['layer0']['missing_required_score']
        points = dict.fromkeys(policy()['weights'])
    else:
        ledger = content_score(media, project, visual, policy())
        score = ledger['total_score'] if all(layer['gates'][key] is True
                                             for key in RUBRIC['layer0']['early_zero_gates']) else None
        points = {name: row['points'] for name, row in ledger['components'].items()}
        details['accounting'] = ledger
    return {'status': score_status(score, layer), 'score': score, 'components': points,
            'layer_0': layer, 'details': details}
