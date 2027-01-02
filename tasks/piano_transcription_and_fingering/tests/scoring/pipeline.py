"""Piano transcription, hand contact and native engineering measurement."""
import shutil

from common import read, write
from metrics.animation_events import animation_events
from metrics.animation_quality import geometric_quality, hand_and_presentation_quality, presentation_area_score
from metrics.consistency import duration_diagnostics, normalized_equal, score_to_performance
from metrics.delivery import read_delivery, timing_usable
from metrics import judge_calls
from metrics.geometry import biomechanics, measure
from metrics.symbolic import notation_score, performance_score, score_events, transcription_score
from replay import render
from scoring_rules import aggregate, layer_zero, technical_compliance, video_format_valid
from settings import GROUND_TRUTH, PROMPTS, RUBRIC


def evaluate_native(submission, attempt, *, judge_client=None):
    attempt.mkdir(parents=True)
    report = {}
    m = dict(blender_editable=0., synthesis_f1=0., q_perf=None)
    duration = float(read(GROUND_TRUTH/'provenance.json')['audio']['duration'])
    spec, delivery_problem = read_delivery(submission/'delivery.json', duration)
    truth = read(GROUND_TRUTH/'performance.json')
    reference = truth['notes']
    report['stages'] = {}
    report['stages']['music'] = render('piano-music', submission, attempt/'music', spec, timeout=5400)
    music = read(attempt/'music/music.json')
    events = read(attempt/'music/events.json')
    p = events.get('performance', {}).get('notes', [])
    # Never infer scene alignment from fallback metadata. Untimed A evidence
    # remains independently measurable even when no B evidence can be earned.
    timing_bound = timing_usable(delivery_problem)
    can_replay = timing_bound and bool(p) and all(
        (submission/name).is_file() for name in ('tutorial.mp4', 'scene.blend', 'soundtrack.wav'))
    for name in ('geometry', 'frames'):
        if can_replay:
            report['stages'][name] = render('piano-'+name, submission, attempt/name, spec, timeout=5400)
            can_replay = not (attempt/name/'content-failure.json').is_file()
        else:
            (attempt/name).mkdir()
            report['stages'][name] = {'skipped': 'missing replay prerequisites'}
        write(attempt / 'progress.json', report)
    # Derived project/media artifacts are provided to another offline stage.
    # Only the sealed delivery and renderer outputs enter this copy.
    media_input=attempt/'media-input';shutil.copytree(submission,media_input/'submitted')
    for name in ('music','frames'):shutil.copytree(attempt/name,media_input/'project-replay'/name)
    report['stages']['media']=render('piano-media',media_input,attempt/'media',spec,timeout=1800)
    media=read(attempt/'media/media.json')
    native=events.get('native_notation',[])
    notation=events.get('notation',[])
    # Score the independently reopened native score. Exported XML is cross-checked.
    ref_score=score_events(GROUND_TRUTH/'score.musicxml')
    report['transcription'] = transcription_score(truth, events.get('performance', {}), duration)
    report['notation']=notation_score(ref_score,native)
    m['performance_f1']=report['transcription']['composite_f1'];m['notation_f1']=report['notation']['f1']
    consistent=normalized_equal(native,notation) and score_to_performance(native,p) and media['pdf_consistent']
    report['duration_correspondence']=duration_diagnostics(events.get('native_performance',{}).get('notes',[]),p)
    m['score_consistent']=float(consistent)
    presentation=media.get('video_replay',{}).get('frames',[])
    geometry_file=attempt/'geometry/geometry.json'
    if geometry_file.is_file():
        extraction=read(geometry_file)
        result=measure(extraction,p,spec['scene_lead_in_seconds'],duration,presentation)
        report['geometry']=result
        # Reopened geometry plus genuinely visible, reproduced scene content.
        source_shown = any(f.get('evidence') == 'independent_render' and f.get('hands_visible') for f in presentation)
        m['blender_editable']=float(source_shown)
    synthesized=events.get('synthesis',{})
    sound = media.get('synthesis_audio', {})
    mapped = False
    if synthesized:
        event_score=performance_score(p,synthesized['notes'])
        piano_programs=all(v['program'] in RUBRIC['layer1']['standard_piano_programs'] for v in synthesized['programs'])
        mapped=bool(synthesized['notes']) and not synthesized.get('nonstandard_tuning') and not events.get('performance', {}).get('nonstandard_tuning') and piano_programs and all(n['channel'] != RUBRIC['layer1']['percussion_channel'] for n in synthesized['notes'])
        # Both sources declare the same performance timeline. Unlike the
        # acoustic reference, their explicit MIDI releases are comparable.
        interval_f1=event_score.get('diagnostic_offset_f1',0.)
        m['synthesis_f1']=interval_f1*sound.get('sync_fraction',0)*float(mapped)
        report['synthesis']={'event_score':event_score,'scored_interval_f1':interval_f1,
            'standard_piano_mapping':mapped,'scope':'Declared performance versus independently replayed synthesis; pitch, onset AND release. This gate compares the two explicit MIDI timelines.'}
    video = media['video']
    expected_end = spec['video_lead_in_seconds'] + max(duration, spec['duration_seconds'])
    video_valid = video_format_valid(video, expected_end)
    m['music_editable'] = float(bool(native and music.get('native_exported')))
    cycles = {row['observed_index']: row for row in report.get('geometry', {}).get('event_checks', [])}
    report['animation_events'] = animation_events(reference, report.get('geometry', {}).get('events', []),
        presentation if video_valid else [], timing_bound=timing_bound, geometry_available=geometry_file.is_file(),
        performed_cycles=cycles, fps=report.get('geometry', {}).get('fps', RUBRIC['layer1']['key_contact']['sample_fps']))
    event_rows = report['animation_events']['events']
    if geometry_file.is_file():
        origin = spec['scene_lead_in_seconds']
        result['biomechanics'] = biomechanics(extraction, result['events'], event_rows, origin, duration)
        report['geometric_quality'] = geometric_quality(extraction, result, origin, duration)
    report['presentation_area'] = presentation_area_score(presentation, event_rows)
    m['joint_event_f1'] = report['animation_events']['f1']
    rules = RUBRIC['layer1']
    recording_reused = any(
        copied.get('active_windows', 0) > rules['minimum_active_reuse_windows']
        and copied.get('content_fraction', 0) >= rules['recording_reuse_fraction']
        for copied in (media.get('recording_reuse', {}), media.get('soundtrack_reuse', {})))
    gates, m['audio_compliance'] = technical_compliance(
        m, video_valid=video_valid and video.get('format_supported', False), delivery_problem=delivery_problem, recording_reused=recording_reused,
        non_silent=bool(media.get('audio_evidence', {}).get('non_silent')), standard_piano_mapping=mapped,
        synthesis_sync=sound.get('sync_fraction', 0.), mux_sync=media.get('mux_audio', {}).get('sync_fraction', 0.),
        video_replay=media.get('video_replay', {}).get('fraction', 0.),
        scene_audio_replay=media.get('scene_audio_replay', {}).get('passed', False),
        soundtrack_format=media.get('soundtrack_format_valid', False))
    animation_available = bool(m['audio_compliance'] and m['joint_event_f1'] and m['blender_editable'])
    judge_pending = judge_client is None and (animation_available or any((attempt/'music').glob('submitted-page-*.png')))
    judgments = None
    if not judge_pending and not layer_zero(gates)['early_zero_failed']:
        available_duration = video['duration'] - spec['video_lead_in_seconds'] if animation_available else 0.
        judgments = judge_calls.evaluate({'visual': judge_client}, PROMPTS, attempt/'music', attempt/'media',
                                         duration, available_duration,
                                         extraction=extraction if animation_available else None,
                                         origin=spec['scene_lead_in_seconds'])
        for key in RUBRIC['layer2']['points_owned_by_checklist']:
            m[key] = float(judgments[key]['pass'])
        report['quality'] = hand_and_presentation_quality(report.get('geometric_quality'),
            judgments['_windows_b'], report['presentation_area'], judgments['_windows_a'], duration)
        m.update(report['quality'])
    details = {'metrics': m, 'media': {key: value for key, value in media.items() if key != 'video_replay'},
               'video_replay_fraction': media.get('video_replay', {}).get('fraction', 0.),
               'delivery_problem': delivery_problem, 'judge_pending': judge_pending, 'judgments': judgments,
               'content_failures': music.get('content_failures', []) + events.get('content_failures', []) +
                   [read(attempt/name/'content-failure.json') for name in ('geometry', 'frames')
                    if (attempt/name/'content-failure.json').is_file()]}
    write(attempt / 'observations.json', {**report, **details})
    return aggregate({'metrics': m, 'gates': gates, 'judge_pending': judge_pending, 'details': details})
