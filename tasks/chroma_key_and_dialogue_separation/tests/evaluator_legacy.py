"""Case 11 v2 host evaluator for fixed-identity stems and terminal reconstruction."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import wave
import sys
import tempfile

import cv2
import numpy as np

from eval import edge_iou_score, score_roi_input_foreground
from binary_review import aggregate, read_checklist, validate_review_profile

TESTS = Path(__file__).resolve().parent
MATERIALS = TESTS.parent / 'environment/materials'
GOLD = TESTS / 'ground_truth'
sys.path.insert(0, str(MATERIALS))
from rebuild import read_png, read_routes, rebuild_review, rebuild_shot, to_linear
ROLES = 'ABC'
RATE = 48000
SAMPLES = RATE * 24


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def rms(signal):
    return np.mean(np.square(signal))


def snr(expected, measured):
    return 10 * float(np.log10(max(rms(expected), 1e-12) / max(rms(expected-measured), 1e-12)))


def scaled(value, low, high):
    return float(np.clip((value-low)/(high-low), 0, 1))


def pcm(path):
    with wave.open(str(path), 'rb') as f:
        assert (f.getnchannels(), f.getsampwidth(), f.getframerate(), f.getnframes()) == (1, 2, RATE, SAMPLES), str(path)
        raw = f.readframes(SAMPLES)
    assert len(raw) == SAMPLES * 2, str(path)
    return np.frombuffer(raw, '<i2').astype(np.float64)/32768


def grade_audio(stems, reference):
    mask = {}
    for role, values in reference.items():
        power = np.sqrt(np.mean(values.reshape(-1, 960)**2, axis=1))
        mask[role] = np.repeat(power >= max(.0025, .035*max(power)), 960)
    detail = {}
    quiet = ~np.logical_or.reduce(list(mask.values()))
    for role in ROLES:
        if role not in stems:
            detail[role] = dict(points=0.0, invalid=True)
            continue
        actual, expected = stems[role], reference[role]
        own = mask[role]
        others = np.logical_or.reduce([mask[r] for r in ROLES if r != role])
        joint = own & others
        other_only = ~own & others
        full_value = snr(expected[own], actual[own])
        overlap_value = snr(expected[joint], actual[joint])
        # Relative to the same reference channel, so residual quiet breaths are not scored as interference.
        leakage = 10 * float(np.log10(max(rms(expected[own]), 1e-12) /
                                      max(rms((actual-expected)[other_only]), 1e-12)))
        quiet_rejection = 10 * float(np.log10(max(rms(expected[own]),1e-12) /
                                               max(rms((actual-expected)[quiet]),1e-12)))
        detail[role] = dict(snr_db=full_value, overlap_snr_db=overlap_value, leakage_db=leakage,
                            shared_quiet_rejection_db=quiet_rejection,
                            points=(25/32)*(4*scaled(full_value,-1,16)+4*scaled(overlap_value,-3,14)
                                   +(8/3)*(.8*scaled(leakage,4,28)+.2*scaled(quiet_rejection,4,28))))
    return dict(points=sum(r['points'] for r in detail.values()), by_role=detail)


def media(path):
    cmd = ['ffprobe','-v','error','-count_frames','-show_streams','-of','json',str(path)]
    return json.loads(subprocess.check_output(cmd, timeout=35))['streams']


def render_video(path, frame_count, sound):
    streams = media(path)
    video, = [s for s in streams if s['codec_type']=='video']
    audio = [s for s in streams if s['codec_type']=='audio']
    assert (video['codec_name'],video['width'],video['height'],video['r_frame_rate'],
            video['avg_frame_rate'],int(video['nb_read_frames'])) == ('h264',512,288,'25/1','25/1',frame_count)
    assert len(audio) == int(sound)
    assert all(s['codec_type'] in ('audio','video') for s in streams)
    if sound:
        track = audio[0]
        assert (track['codec_name'],track['sample_rate'],track['channels']) == ('aac','48000',1)
        assert abs(float(track.get('start_time',0))-float(video.get('start_time',0))) <= .04


def decode(path, audio=False):
    cmd = ['ffmpeg','-v','error','-threads','1','-i',str(path)]
    if audio:
        return np.frombuffer(subprocess.check_output(cmd+['-map','0:a:0','-f','f32le','-ac','1','-ar','48000','-'],timeout=35),'<f4')
    raw = subprocess.check_output(cmd+['-map','0:v:0','-f','rawvideo','-pix_fmt','gray','-threads','1','-'],timeout=35)
    return np.frombuffer(raw,np.uint8).reshape(-1,288,512)


def routing(path, stems):
    recipe = read(GOLD/'audio_recipe.json')
    sound = decode(path, audio=True)
    assert SAMPLES <= len(sound) <= SAMPLES+2048
    image = decode(path)
    guide = decode(MATERIALS/'input/route_guide.mp4')
    results = []
    for cue in recipe['cues']:
        a,b,role = cue['first_frame'],cue['end_frame'],cue['role']
        # Compare every frame's card and leave two frames at an AAC edit boundary for codec smearing.
        card_mae = float(np.max(np.mean(np.abs(image[a:b].astype(np.int16)-guide[a:b]),axis=(1,2))))
        start,end = (a+2)*1920,(b-2)*1920
        expected = stems[role][start:end]
        routed_snr = snr(expected, sound[start:end])
        results.append(dict(role=role,first_frame=a,end_frame=b,card_max_mae=card_mae,
                            route_snr_db=routed_snr,aligned=card_mae<=4 and routed_snr>=16))
    return results


def decode_color(path):
    raw = subprocess.check_output(['ffmpeg','-v','error','-threads','1','-i',str(path),
                                   '-map','0:v:0','-f','rawvideo','-pix_fmt','bgr24','-threads','1','-'],timeout=35)
    return np.frombuffer(raw,np.uint8).reshape(-1,288,512,3)



def grade_visual(output, answers):
    rows = read(GOLD/'visual_samples.json')
    details = []
    for row in rows:
        key = row['criterion_prefix']
        criteria = [answers.get(key+'-'+suffix,{}).get('value') for suffix in ('edit','no-copy','target')]
        clip, number = row['clip'], row['frame']
        if clip not in output:
            continue
        frame = output[clip][number]
        ref = cv2.imread(str(GOLD/f'encoded_reference/clip_{clip}_{number:04d}.png'))
        original = cv2.imread(str(MATERIALS/f'input/clip_{clip}/{number:04d}.png'))
        if ref is None or original is None:
            raise ValueError(f'Missing verified visual input for {key}')
        x,y,w,h = row['roi']
        roi = np.s_[y:y+h, x:x+w]
        retention = score_roi_input_foreground(frame[roi],original[roi],ref[roi])
        full = edge_iou_score(frame,ref)
        target = edge_iou_score(frame[roi],ref[roi])
        soft_pass = None if any(value is None for value in criteria) else (criteria[2] and sum(criteria) >= 2)
        points = None if soft_pass is None else (7 * (.3*full+.7*target) if soft_pass and retention >= .3 else 0)
        details.append(dict(clip=clip,frame=number,time_sec=row['time_sec'],condition=row['reason'],
                            retention=retention,full_iou=full,roi_iou=target,soft_pass=soft_pass,
                            criteria=criteria,points=points))
    complete = all(row['points'] is not None for row in details)
    return dict(maximum=70, points=sum(row['points'] for row in details) if complete else None, frames=details)


def valid_files(root, directory):
    for path in directory.rglob('*'):
        if path.is_symlink() or not path.resolve().is_relative_to(root) or not (path.is_dir() or path.is_file()):
            raise ValueError(f'Invalid submission entry {path.relative_to(root)}')


def temporal_matte(root, clip):
    """Compare changes, cancelling the actual motion and occlusions in the frozen matte."""
    errors = []
    previous = None
    for n in range(100):
        truth = read_png(GOLD/f'truth/clip_{clip}/{n:04d}.png', 4, allow_16_bit=True)
        layer = read_png(root/f'foreground_{clip}/{n:04d}.png', 4, allow_16_bit=True)
        expected = truth[..., 3].astype(np.float32) / np.iinfo(truth.dtype).max
        actual = layer[..., 3].astype(np.float32) / np.iinfo(layer.dtype).max
        residual = actual - expected
        mass = float(expected.sum())
        if previous is not None:
            change = np.abs(residual - previous).sum()
            errors.append(min(1.0, float(change)/max(1.0, mass, last_mass)))
        previous, last_mass = residual, mass
    return dict(transitions=len(errors), worst_transition_end=1+int(np.argmax(errors)),
                worst_error=max(errors), factor=1.0-sum(errors)/len(errors))


def check_shot(root, clip):
    name = f'output_{clip}.mp4'
    render_video(root/name, 100, False)
    if not editable_alpha(root, clip):
        raise ValueError('Missing or invalid RGBA sequence or alpha coverage')
    actual = decode_color(root/name)
    if len(actual) != 100:
        raise ValueError('Decoded shot length mismatch')
    return actual


def compare_shot(root, clip, background, target, actual):
    generated = target / f'output_{clip}.mp4'
    rebuild_shot(root/f'foreground_{clip}', background, generated)
    regenerated = decode_color(generated)
    if len(regenerated) != 100:
        raise RuntimeError('Organizer renderer produced an incomplete shot')
    errors = np.array([np.mean(cv2.absdiff(a, b)) for a, b in zip(actual, regenerated)])
    return dict(clip=clip, mean_mae=float(errors.mean()), worst_frame_mae=float(errors.max()),
                worst_frame=int(errors.argmax()), consistent=bool(errors.max() <= 3),
                matte=temporal_matte(root, clip))


def verify_routes(root, stems):
    expected = read(GOLD/'audio_recipe.json')['cues']
    cues = read_routes(root/'route.json')
    def expand(rows):
        return [cue['role'] for cue in rows for _ in range(cue['first_frame'], cue['end_frame'])]
    render_video(root/'dialogue_review.mp4', 600, True)
    check = routing(root/'dialogue_review.mp4', stems)
    return check, expand(cues) == expand(expected)


def unique_fields(pairs):
    row = dict(pairs)
    if len(row) != len(pairs):
        raise ValueError('Duplicate review fields')
    return row


def review_bindings(root):
    def digest(path):
        with path.open('rb') as stream:
            return hashlib.file_digest(stream,'sha256').hexdigest()
    return {'submission_files': {p.relative_to(root).as_posix():digest(p)
                                 for p in sorted(root.rglob('*')) if p.is_file()},
            'checklist_sha256': digest(TESTS/'judge_prompts/checklist.json')}


def editable_alpha(root, clip=None):
    if clip is None:
        return all(editable_alpha(root, number) for number in (1, 2))
    expected = {f'{frame:04d}.png' for frame in range(100)}
    if {p.name for p in (root/f'foreground_{clip}').iterdir()} != expected:
        return False
    for frame in range(100):
        path = root/f'foreground_{clip}'/f'{frame:04d}.png'
        image = cv2.imread(str(path),cv2.IMREAD_UNCHANGED)
        if image is None or image.shape != (288, 512, 4):
            return False
        alpha = image[:, :, 3]
        if alpha.dtype not in (np.uint8, np.uint16):
            return False
        full = np.iinfo(alpha.dtype).max
        if np.count_nonzero(alpha <= .05 * full) < alpha.size * .002:
            return False
    return True


def delivery_adjusted_points(visual_frames, alpha_by_clip, rebuild_clips, routed, listening):
    consistent = {row['clip']: row['consistent'] for row in rebuild_clips}
    stability = {r['clip']: r.get('matte', {}).get('factor', 1.0) for r in rebuild_clips}
    visual = sum(row['points'] * stability[row['clip']] for row in visual_frames
                 if alpha_by_clip.get(row['clip']) and consistent.get(row['clip']))
    return visual, listening if routed else 0.0


def evaluate(submission, review, *, preflight=False):
    rules = read(TESTS/'rubric.yaml')
    checks, metrics, unresolved = {}, {}, []
    result = dict(task_id='chroma_key_and_dialogue_separation',revision='v2-linux',hard_checks=checks,objective_metrics=metrics,
                  weights={'visual':70,'audio_objective':25,'listening':5},
                  judge_results=None,diagnostic_score=None,score=None,passed=None,
                  formal_eligible=False,unresolved=unresolved)
    root = submission.resolve()
    checks['safe_submission_paths'] = root.is_dir() and not submission.is_symlink()
    if checks['safe_submission_paths']:
        try:
            valid_files(root, root)
        except ValueError as exc:
            checks['safe_submission_paths'] = False
            unresolved.append(str(exc))
    if not checks['safe_submission_paths']:
        return dict(result, status='hard_gate_failed', passed=False)
    missing = [name for name in rules['required_outputs']
               if not (root/name).is_file() or (root/name).stat().st_size == 0]
    missing.extend(name for name in rules['required_directories'] if not (root/name).is_dir())
    metrics.update(complete_delivery=not missing, missing=missing, component_errors={})
    checks['any_media'] = any(name not in missing for name in
                              ('output_1.mp4', 'output_2.mp4', 'voice_A.wav', 'voice_B.wav', 'voice_C.wav'))
    if not checks['any_media']:
        return dict(result, status='hard_gate_failed', passed=False)

    answers = {}
    checklist = read_checklist(TESTS/'judge_prompts/checklist.json')
    if review and preflight:
        raise ValueError('Preflight cannot consume a review')
    if review:
        try:
            if review.resolve().is_relative_to(root):
                raise ValueError('Host review must be outside the submitted files')
            receipt = json.loads(review.read_text(encoding='utf-8-sig'), object_pairs_hook=unique_fields)
            if (receipt.get('draft', False) is not False or receipt.get('error')
                    or receipt.get('evaluation_errors') or receipt.get('finishReason', 'STOP') != 'STOP'
                    or receipt.get('modelVersion', checklist['judge_model']) != checklist['judge_model']):
                raise ValueError('Incomplete or failed review')
            if receipt.get('bindings') != review_bindings(root):
                raise ValueError('Review binding mismatch')
            validate_review_profile(checklist, receipt)
            result['validation_only'] = receipt.get('status') != 'machine_benchmark'
            answers = receipt['binary_observations']
            aggregate(checklist, answers)
        except (AttributeError, KeyError, TypeError, ValueError, OSError) as exc:
            return dict(result, status='infrastructure_error', score=None, passed=None,
                        unresolved=[], evaluation_errors=['Invalid automatic review receipt: '+str(exc)[:300]])
    elif not preflight:
        return dict(result, status='infrastructure_error', score=None, passed=None,
                    evaluation_errors=['Missing bound review; run the host judge or supply --evidence-review'])
    observations = aggregate(checklist, answers)
    if not preflight:
        result['judge_results'] = observations

    # Only failures of candidate inputs are local. Organizer reads, independent
    # encodes and timeouts propagate to the infrastructure-error wrapper.
    bad_input = (AssertionError, EOFError, IndexError, KeyError, TypeError, ValueError,
                 FileNotFoundError, IsADirectoryError, NotADirectoryError, wave.Error,
                 subprocess.CalledProcessError, cv2.error)
    errors = metrics['component_errors']
    stems = {}
    for role in ROLES:
        try:
            stem = pcm(root/f'voice_{role}.wav')
            if rms(stem) <= 1e-8:
                raise ValueError('Silent voice track')
            stems[role] = stem
        except bad_input as exc:
            errors['voice_'+role] = str(exc) or 'Invalid voice track'
    reference = {role: pcm(GOLD/f'voice_{role}.wav') for role in ROLES}
    audio = grade_audio(stems, reference)
    pending = []
    for role, item in audio['by_role'].items():
        key = f'11-audio-{role}-identity'
        if role not in stems:
            item.update(points=0.0, invalid=True)
        elif key not in answers:
            pending.append(key)
        elif not answers[key]['value']:
            item.update(points=0.0, identity_mismatch=True)
    audio['points'] = sum(item['points'] for item in audio['by_role'].values())
    metrics['audio'] = audio

    rebuild = dict(clips=[], route_matches=False, review=[])
    metrics.update(rebuild=rebuild, rebuild_solo=False, review_matches_routed_stems=False)
    alpha = metrics['editable_foreground_alpha_by_clip'] = {}
    visual_frames = []
    background = to_linear(read_png(MATERIALS/'input/green.png', 3).astype(np.float32)/255)
    with tempfile.TemporaryDirectory(prefix='rerender-') as temp:
        target = Path(temp)
        for clip in (1, 2):
            alpha[clip] = False
            try:
                actual = check_shot(root, clip)
            except bad_input as exc:
                errors[f'clip_{clip}'] = str(exc) or 'Invalid shot or layer format'
                rebuild['clips'].append(dict(clip=clip, consistent=False))
                continue
            alpha[clip] = True
            detail = compare_shot(root, clip, background, target, actual)
            rebuild['clips'].append(detail)
            if detail['consistent']:
                visual_frames.extend(grade_visual({clip:actual}, answers)['frames'])
            else:
                errors[f'clip_{clip}'] = 'Shot differs from reconstructed layers'
            del actual
        if len(stems) == len(ROLES):
            try:
                metrics['routing'], rebuild['route_matches'] = verify_routes(root, stems)
            except bad_input as exc:
                errors['routing'] = str(exc) or 'Invalid cue sheet or review media'
            else:
                metrics['review_matches_routed_stems'] = all(row['aligned'] for row in metrics['routing'])
                rebuilt = target/'dialogue_review.mp4'
                rebuild_review(MATERIALS/'input/route_guide.mp4', root, rebuilt)
                rebuild['review'] = routing(rebuilt, stems)
                metrics['rebuild_solo'] = rebuild['route_matches'] and all(row['aligned'] for row in rebuild['review'])
    routed = metrics['review_matches_routed_stems'] and metrics['rebuild_solo']
    listening = observations['groups']['listening']
    if routed and listening['pending']:
        pending.append('listening')
    if any(row['points'] is None for row in visual_frames):
        pending.append('visual')
    metrics['visual'] = dict(maximum=70, frames=visual_frames, points=None)
    if not stems and not visual_frames:
        checks['usable_media'] = False
        return dict(result, status='hard_gate_failed', passed=False)
    if preflight:
        return dict(result, status='objective_only', score=None, passed=None)
    if pending:
        return dict(result, status='infrastructure_error', score=None, passed=None,
                    unresolved=[], evaluation_errors=['Automatic frozen-reference comparison incomplete: '+','.join(pending)])
    visual, heard = delivery_adjusted_points(visual_frames, alpha, rebuild['clips'], routed, listening['awarded'])
    metrics['visual']['points'] = visual
    metrics['delivery_adjusted_points'] = dict(visual=visual, listening=heard)
    score = round(visual + audio['points'] + heard, 4)
    return dict(result, diagnostic_score=score, score=score, status='completed')


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('submission',type=Path)
    parser.add_argument('--output',type=Path,default=Path('eval_result.json'))
    parser.add_argument('--evidence-review',type=Path)
    parser.add_argument("--preflight-only", action="store_true")
    args = parser.parse_args()
    result = evaluate(args.submission,args.evidence_review,preflight=args.preflight_only)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
