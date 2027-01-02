"""Native Blender and Shotcut measurements for the Sprite scorecard."""
from common import read, write
from replay import render
from scoring_rules import aggregate, layer_zero, policy, technical_gates
from settings import MATERIALS, PROMPTS
from metrics import scorecard, project, visual


def evaluate_native(submission, attempt, *, judge_client=None):
    attempt.mkdir(parents=True)
    spec = read(MATERIALS / 'subtitle_spec.json')
    rules = policy()
    media = scorecard.measure_delivery(submission, rules)
    observations = {'media': media, 'project': {}, 'visual': {'labels': {}, 'status': 'pending'}}

    def finish():
        write(attempt / 'observations.json', observations)
        return aggregate(observations)

    if layer_zero(technical_gates(media, {}))['early_zero_failed']:
        return finish()
    post, scene = attempt / 'post', attempt / 'project'
    frames = visual.needed_frames(read(PROMPTS / 'checklist.json'))
    plan = project.probe_plan(frames, rules['project_rule'])
    render('sprite-project', submission, scene,
           {'frame_count': spec['frame_count'], 'frames': frames, 'ablation': plan}, timeout=5400)
    measured_project = project.evaluate(scene, submission / 'film.mp4', rules, frames)
    if measured_project['status'] == 'extraction_error':
        raise RuntimeError(measured_project['reason'])
    observations['project'] = measured_project
    if layer_zero(technical_gates(media, measured_project))['early_zero_failed']:
        return finish()
    if (submission / 'post/film.mlt').is_file():
        render('sprite-postproduction', submission, post,
               {'frame_count': spec['frame_count'], 'verified_font': scorecard.font_delivered(submission)},
               timeout=3000)
        project.sealed_files(post, submission)
        native = read(post / 'postproduction.json')
        if 'environment_error' in native:
            raise RuntimeError(native['environment_error'])
    else:
        native = {'structural_pass': False, 'reason': 'Missing post/film.mlt'}
    media['postproduction'] = scorecard.inspect_post(submission, post, rules, native)
    media['subtitles'] = scorecard.subtitles(submission, media, rules, post, media['postproduction'])
    if not scorecard.picture_source_verified(media, measured_project):
        observations['visual'] = {'labels': {}, 'status': 'unverified_picture_source'}
    elif judge_client is not None and measured_project.get('grounding_pass') is True:
        observations['visual'] = visual.run(submission / 'film.mp4', attempt / 'visual', judge_client)
    return finish()
