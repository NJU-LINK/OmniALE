"""Compute deterministic metrics from independent Blender extraction and submitted media."""
import json
from pathlib import Path
import subprocess

import numpy as np
from PIL import Image

from audio_alignment import AudioDecodeError, inspect_audio, pair_consistency, signal_levels
from config import TASK, TESTS, read
from scoring_metrics import match_cuts, camera_cuts, trajectory_diagnostics, foreground_sample
from submission_checks import (audio_stream_offset, delivery_files, probe_media, movie_contract,
                               picture_timestamps, run_media, MediaContentError)
from task_score import assemble
from visual_diagnostics import visual_diagnostics

GT = TESTS / 'ground_truth'
MATERIALS = TASK / 'environment/materials'


def score_error(error,tolerance,zero):return float(np.clip((zero-error)/(zero-tolerance),0,1))
def mask(path,actor):
    p=np.array(Image.open(path).convert('RGB')).astype(float)/255
    r,g,b=p[:,:,0],p[:,:,1],p[:,:,2]
    if actor=='Koro':
        white=(r>.85)&(g<.15)&(b<.15);iris=(r>.85)&(g>.85)&(b<.15);pupil=(r<.15)&(g>.85)&(b<.15)
    else:
        white=(r>.85)&(g<.15)&(b>.85);iris=(r>.85)&(g>.85)&(b>.85);pupil=(r>.25)&(r<.80)&(g<.15)&(b>.85)
    return white,iris,pupil


def scene_format_valid(scene):
    width, height, percent = scene['size']
    return (percent > 0 and (width * percent // 100, height * percent // 100) == (640, 360)
            and scene['fps'] == 24 and [scene['start'], scene['end']] == [1, 180])


def measure_audio(film, out, evidence, sound_dependencies, spec, layer_0, *, stream_offset=None, aac=True):
    """Measure signal, original content and project replay as independent checks."""
    if stream_offset is None:
        stream_offset = audio_stream_offset(probe_media(film))
    audio = out / 'submitted_audio.wav'
    replay_audio = evidence / 'scene_audio.wav'
    levels_policy = layer_0['audio_non_silent']
    dependencies_ok = bool(sound_dependencies) and all(
        d['available'] and d['portable'] for d in sound_dependencies)
    audio_details = {'sound_dependencies': sound_dependencies, 'sound_dependencies_passed': dependencies_ok,
                     'movie_format': True}
    try:
        run_media(['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-i', str(film),
                   '-map', '0:a:0', '-vn', '-ar', '48000', '-ac', '2', str(audio)])
        levels = signal_levels(audio, levels_policy)
    except (AudioDecodeError, MediaContentError) as exc:
        levels = {**levels_policy, 'decoded': False, 'peak': None, 'rms': None, 'passed': False,
                  'reason': str(exc)}
    audio_details['signal_levels'] = levels

    expected_audio = GT / 'expected_excerpt.wav'
    source_audio = MATERIALS / 'media/source_recording.wav'
    if levels['decoded']:
        film_audio = inspect_audio(audio, expected_audio, source_audio, spec, stream_offset=stream_offset, aac=aac)
    else:
        film_audio = {'passed': False, 'fraction': 0., 'reason': 'submitted_audio_decode_failed'}
    audio_details['film'] = film_audio
    content_passed = film_audio['passed']
    if film_audio.get('score_complete') is False and film_audio['synchronized_passed']:
        content_passed = None

    replay_match = {'passed': False, 'reason': 'submitted_audio_decode_failed'}
    if not replay_audio.is_file():
        scene_audio = replay_match = {'passed': False, 'reason': 'scene_has_no_replayed_audio'}
    else:
        try:
            scene_audio = inspect_audio(replay_audio, expected_audio, source_audio, spec, retrieval=False)
            if levels['decoded']:
                replay_match = pair_consistency(audio, replay_audio, spec, layer_0['sound_replay'], stream_offset=stream_offset)
        except AudioDecodeError as exc:
            scene_audio = replay_match = {'passed': False, 'reason': 'scene_audio_decode_failed', 'error': str(exc)}
    audio_details.update(scene=scene_audio, film_scene_match=replay_match)
    return film_audio['fraction'], content_passed, levels['passed'], replay_match['passed'] and dependencies_ok, audio_details


def measure(submission, out, blender, rubric, judge=None, *, render_replay=None):
    """Replays are verifier-owned fixtures. The normal CLI always extracts the native project."""
    thresholds = rubric['layer_1']['thresholds']
    layer_0 = rubric['layer_0']
    technical = layer_0['thresholds']
    policy = rubric['diagnostics']
    target = read(GT / 'targets.json')
    target.update(thresholds, local_visual_floor=policy['per_group_local_visual_floor'])
    audio_spec = read(GT / 'audio_alignment.json')
    audio_spec.update(rubric['layer_1']['audio'])
    delivery = delivery_files(submission)
    gates = {'delivery_files': delivery['passed'], 'delivery_complete': delivery['complete']}
    details = {'delivery_checks': delivery}
    if not delivery['passed']:
        return assemble(rubric, gates, reason='missing_or_unportable_delivery'), details

    blend, film = submission / 'scene.blend', submission / 'film.mp4'
    try:
        with blend.open('rb') as stream:
            signature = stream.read(12)
        if not signature.startswith((b'BLENDER', b'\x1f\x8b', b'\x28\xb5\x2f\xfd')):
            gates['project_readable'] = False
            return assemble(rubric, gates, reason='invalid_blend_header'), details
        media = movie_contract(probe_media(film), technical['movie_duration_tolerance_seconds'],
                               timestamps=picture_timestamps(film))
        gates['media_profile'] = media['profile_passed']
        details['movie_contract'] = media
        if not media['passed']:
            gates['format'] = False
            return assemble(rubric, gates, reason='film_format_failed'), details
    except MediaContentError as exc:
        gates['format'] = False
        return assemble(rubric, gates, reason=str(exc)), details

    boundary_frames = [round(t * 24) for t in target['shot_boundaries_source_seconds']]
    samples = sorted(set([.5, 179 / 24, *[row['source_t'] for actor in ['koro','oti'] for row in target[actor]],
                          *[f / 24 for cut in boundary_frames for f in (cut - 1, cut) if 0 <= f < 180]]))
    if render_replay is None:
        spec_path = out / 'extraction_spec.json'
        spec_path.write_text(json.dumps({'sample_times': samples, 'duration_seconds': 7.5}), encoding='utf-8')
        evidence = out / 'render'
        evidence.mkdir()
        command = [blender, '--background', '--factory-startup', '--disable-autoexec', str(blend),
                   '--python-exit-code', '2', '--python', str(Path(__file__).with_name('extract_scene.py')),
                   '--', str(spec_path), str(evidence)]
        with (out / 'extraction.log').open('w', encoding='utf-8') as log:
            process = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, timeout=1800)
        log_text = (out / 'extraction.log').read_text(encoding='utf-8', errors='replace').lower()
        if 'berry_project_content_failure:' in log_text or any(marker in log_text for marker in (
                'not a blend file', 'file format is not supported', 'failed to read blend file', 'failed to read file')):
            gates['project_readable'] = False
            return assemble(rubric, gates, reason='native_project_content_failure'), details
        if process.returncode or not (evidence / 'scene_measurements.json').is_file():
            raise RuntimeError('Blender extraction failed. See extraction.log.')
    else:
        evidence = render_replay
    m = read(evidence / 'scene_measurements.json')
    if m.get('extraction_schema') != 2 or [round(row['t'], 7) for row in m['rows']] != [round(t, 7) for t in samples]:
        raise ValueError('Incompatible Blender extraction evidence')
    gates['project_readable'] = True
    if not scene_format_valid(m):
        gates['format'] = False
        return assemble(rubric, gates, reason='scene_format_failed'), details
    authentic = not m['movie_textures'] and not m['video_strips']
    volumes = [row['actors'][actor]['singular_values']
               for row in m['diagnostic'] for actor in ('Koro', 'Oti')]
    thickness = bool(volumes) and all(
        values[0] > 0 and values[-1] / values[0] > technical['minimum_volume_ratio'] for values in volumes)
    gates.update(format=True, real_3d=authentic and thickness)
    editable = details['editable_consistency'] = {
        'format_ok': True, 'authentic_3d': authentic, 'volume_thickness_ok': thickness,
        'movie_textures': m['movie_textures'], 'video_strips': m['video_strips'],
        'delivery_passed': delivery['passed'],
    }
    if not gates['real_3d']:
        return assemble(rubric, gates, reason='real_3d_failed'), details

    dependencies_ok = m['all_external_packed_or_relative']
    gates['image_dependencies'] = dependencies_ok
    editable.update(image_dependencies_passed=dependencies_ok, image_dependencies=m['image_dependencies'])
    missing_probes = {actor: sorted({name for row in m['rows'] + m['diagnostic']
                                      for name in row['actors'][actor].get('missing_probes', [])})
                      for actor in ('Koro', 'Oti')}
    details['missing_probes'] = missing_probes
    gates['measurement_points'] = not any(missing_probes.values())

    def distance_std(actor, numerator, denominator):
        distances = []
        for row in m['diagnostic']:
            world = row['actors'][actor]['world']
            if not all(key in world for key in (*numerator, *denominator)):
                return None
            def length(pair):
                return np.linalg.norm(np.asarray(world[pair[0]]) - world[pair[1]])
            distances.append(length(numerator) / max(.001, length(denominator)))
        return float(np.std(distances)) if distances else None

    koro_std = distance_std('Koro', ('nose', 'shoulder'), ('shoulder', 'hip'))
    oti_std = distance_std('Oti', ('wing_L', 'wing_R'), ('head', 'belly'))
    articulation_policy = policy['articulated_surface']
    articulation = None if koro_std is None or oti_std is None else (
        koro_std > articulation_policy['koro_articulation_std']
        and oti_std > articulation_policy['oti_articulation_std'])
    details['articulated_surface'] = {
        'passed': articulation, 'koro_relative_distance_std': koro_std, 'oti_wing_relative_distance_std': oti_std,
    }
    rows={round(row['t'],7):row for row in m['rows']};parts={};local_visual={}
    face_values=[];face_details=[]
    for actor,key in [('Koro','koro'),('Oti','oti')]:
        errors=[];point_details=[]
        for state in target[key]:
            t=state['source_t'];row=rows[round(t,7)];i=samples.index(t);local_points=[]
            for name,desired in state['points'].items():
                measured = row['actors'][actor]['points'].get(name)
                if measured is None:
                    # Retain the annotated denominator. Do not infer a replacement point.
                    gates['measurement_points'] = False
                    point_details.append({'source_t': t, 'take_t': t, 'point': name, 'actual': None,
                                          'target': desired, 'pixels': None, 'in_front_of_camera': None,
                                          'score': 0., 'reason': 'missing_landmark'})
                    errors.append(0.)
                    local_points.append(0.)
                    continue
                actual=measured[:2];error=float(np.linalg.norm(np.array(actual)-desired));in_front=measured[2]>0
                value=score_error(error,target['point_tolerance_pixels'],target['point_zero_pixels']) if in_front else 0.;errors.append(value)
                point_details.append({'source_t':state['source_t'],'take_t':t,'point':name,'actual':actual,'target':desired,'pixels':error,'in_front_of_camera':in_front,'score':value})
                local_points.append(value)
            local_visual[(actor,round(t,7))]=float(np.mean(local_points))
            if state['opening'] is not None:
                white,iris,pupil=mask(evidence/f'mask_{i:03d}.png',actor);bw,bi,bp=mask(evidence/f'bare_eyes_{i:03d}.png',actor)
                denom=int(np.count_nonzero(bw|bi|bp));fraction=np.count_nonzero(white)/denom if denom>=thresholds['minimum_bare_eye_pixels'] else None
                value=0 if fraction is None else score_error(abs(fraction-state['opening']),target['opening_tolerance'],target['opening_zero_error'])
                face_values.append(value);face_details.append({'actor':actor,'source_t':state['source_t'],'take_t':t,'opening':fraction,'target':state['opening'],'score':value,'bare_pixels':denom})
                if actor=='Koro' and 'gaze' in state:
                    # Evaluate visible pupil relative to visible eye; pose and occlusion remain real geometry.
                    yy,xx=np.nonzero(pupil);ey,ex=np.nonzero(bw|bi|bp)
                    if len(xx)>=thresholds['minimum_pupil_pixels'] and len(ex)>=thresholds['minimum_bare_eye_pixels']:
                        gaze=[(xx.mean()-(ex.min()+ex.max())/2)/max(1,(ex.max()-ex.min())/2),((ey.min()+ey.max())/2-yy.mean())/max(1,(ey.max()-ey.min())/2)]
                        error=float(np.linalg.norm(np.array(gaze)-state['gaze']));value=score_error(error,target['gaze_tolerance'],target['gaze_zero_error'])
                    else:gaze=None;value=0
                    face_values.append(value);face_details.append({'actor':actor,'source_t':state['source_t'],'gaze':gaze,'target':state['gaze'],'score':value})
        name='koro_articulation' if actor=='Koro' else 'oti_performance';parts[name]=float(np.mean(errors));details[name]=point_details
    parts['face']=float(np.mean(face_values));details['face']=face_details
    opening_values=[d['opening'] for d in face_details if d.get('actor')=='Koro' and d.get('opening') is not None]
    opening_range=float(np.ptp(opening_values)) if opening_values else 0
    minimum_opening_range = policy['face_dynamics']['koro_opening_range']
    face_dynamic = opening_range >= minimum_opening_range
    details['face_dynamics'] = {'koro_opening_range': opening_range, 'minimum_range': minimum_opening_range, 'passed': face_dynamic}
    details['trajectory_diagnostics']=trajectory_diagnostics(target,rows)
    details['visual_diagnostics']=visual_diagnostics(target,m,face_details)
    # Sample every output frame and reject switches between equivalent views.
    cuts,equivalent_switches=camera_cuts(m['camera_timeline'])
    expected=target['shot_boundaries_source_seconds']
    cut_match=match_cuts(expected,cuts,target['shot_boundary_tolerance_seconds'],target['shot_boundary_zero_seconds'])
    cut_score=cut_match['fraction']
    # First section: actual foreground passage. Middle: different viewpoint and both actors in camera.
    overlap=[]
    for row in m['diagnostic']:
        if foreground_sample(target, row['t']):
            a=row['actors']['Koro']['center'];b=row['actors']['Oti']['center'];overlap.append(float(b[2]<a[2]))
    relation=float(np.mean(overlap)) if overlap else 0
    occlusion_low, occlusion_high = thresholds['occlusion_fraction_range']
    occlusion=[];occlusion_details=[]
    for i,t in enumerate(samples):
        if foreground_sample(target, t):
            actual=np.array(Image.open(evidence/f'mask_{i:03d}.png').convert('RGB'));bare=np.array(Image.open(evidence/f'no_oti_{i:03d}.png').convert('RGB'))
            def koro_visible(p):
                r,g,b=(p[:,:,k].astype(float)/255 for k in range(3))
                return ((b>.85)&(r<.15)&(g<.15))|((r>.85)&(b<.15))|((g>.85)&(r<.15)&(b<.15))
            denominator=np.count_nonzero(koro_visible(bare));fraction=1-np.count_nonzero(koro_visible(actual))/denominator if denominator else 0
            occlusion.append(float(occlusion_low<fraction<occlusion_high))
            occlusion_details.append({'t':t,'visible_pixels':int(np.count_nonzero(koro_visible(actual))),
                'unoccluded_pixels':int(denominator),'occlusion_fraction':float(fraction),'passed':bool(occlusion_low<fraction<occlusion_high)})
    relation*=float(np.mean(occlusion)) if occlusion else 0
    parts['shots_and_overlap']=thresholds['cut_share']*cut_score+(1-thresholds['cut_share'])*relation;details['shots_and_overlap']={'actual_cuts':cuts,'expected_windows_center':expected,'cut_matching':cut_match,'equivalent_camera_switches_ignored':equivalent_switches,'foreground_and_actual_occlusion_fraction':relation,'occlusion_samples':occlusion_details,'cut_detection_scope':'left-limit view discontinuities at output frames, independent of camera identity; continuous subframe moves remain motion'}
    if media['checks']['audio_present'] and media['checks']['stereo']:
        audio_score, audio_content_ok, audio_non_silent, audio_replay, audio_details = measure_audio(
            film, out, evidence, m['sound_dependencies'], audio_spec, layer_0,
            stream_offset=audio_stream_offset(media['probe']), aac=media['checks']['audio_codec'])
    else:
        audio_score, audio_content_ok, audio_non_silent, audio_replay = 0., False, False, False
        audio_details = {'movie_format': False, 'reason': 'missing_ambiguous_or_non_stereo_audio',
                         'sound_dependencies': m['sound_dependencies'],
                         'signal_levels': {'decoded': False, 'passed': False},
                         'film': {'passed': False, 'fraction': 0.}}
    gates.update(audio_non_silent=audio_non_silent, sound_replay_consistency=audio_replay)
    details['source_audio_alignment'] = audio_details
    if audio_score is not None:
        parts['source_audio_alignment'] = audio_score
    details['scoring_separation']={'visual':'reference annotations on fixed timeline','audio':'correct crop, content, speed and placement on the same timeline','engineering':'independent picture and sound replay','joint_gate_used':False}
    # Compare submitted movie at fixed timestamps to independently rendered geometry.
    psnrs=[]
    for i,t in enumerate(samples):
        frame_path=out/f'submitted_{i:03d}.png'
        try:run_media(['ffmpeg','-nostdin','-v','error','-xerror','-ss',str(t),'-i',str(film),'-frames:v','1',str(frame_path)])
        except MediaContentError:psnrs.append(0);continue
        if not frame_path.exists():psnrs.append(0);continue
        a=np.array(Image.open(frame_path).convert('RGB')).astype(float);b=np.array(Image.open(evidence/f'beauty_{i:03d}.png').convert('RGB')).astype(float)
        if a.shape!=b.shape:psnrs.append(0);continue
        mse=np.mean((a-b)**2);psnrs.append(float(10*np.log10(255**2/max(1e-9,mse))))
    consistency = float(np.mean([
        score_error(-p, -technical['psnr_full_db'], -technical['psnr_zero_db']) for p in psnrs
    ]))
    minimum_consistency = technical['minimum_picture_replay_fraction']
    gates['engineering_consistency'] = consistency >= minimum_consistency
    editable.update(
        sample_psnr_db=psnrs, mean_psnr_fraction=consistency, minimum_psnr_fraction=minimum_consistency,
        passed=gates['engineering_consistency'], audio_replay_passed=audio_replay,
        articulation_ok=articulation, koro_relative_distance_std=koro_std, oti_wing_relative_distance_std=oti_std,
    )
    details['local_visual_coverage'] = [
        {'actor': actor, 'time': t, 'fraction': v, 'floor': target['local_visual_floor']}
        for (actor, t), v in local_visual.items()]
    details['source_audio_content'] = audio_content_ok
    reason = 'ambiguous_source_audio' if audio_score is None else None
    if callable(judge):
        judge = judge() if audio_score is not None else None
    return assemble(rubric, gates, parts, judge, reason=reason), details
