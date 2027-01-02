"""Portable evaluator for new Phoenix submissions; no previous-model scores are inputs."""
from pathlib import Path
import argparse
import datetime
import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parent
REVISION='phoenix-geometry40-visual40-audio20-r3'

def read(path):return json.loads(Path(path).read_text(encoding='utf-8-sig'))
def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()
def write(path,obj):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
def now():return datetime.datetime.now(datetime.timezone.utc).isoformat()
def require(condition,message):
    if not condition:raise ValueError(message)
def files_hashes(folder):
    return {p.relative_to(folder).as_posix():sha(p) for p in sorted(folder.rglob('*')) if p.is_file()}
def verify_kit():
    manifest=read(ROOT/'MANIFEST.json')
    for name,row in manifest['files'].items():
        path=(ROOT/name).resolve()
        require(path.is_relative_to(ROOT),f'Unsafe manifest path: {name}')
        require(path.is_file() and sha(path)==row['sha256'] and path.stat().st_size==row['bytes'],f'Package changed or incomplete: {name}')
    return sha(ROOT/'MANIFEST.json')
def run_logged(command,output,label):
    with (output/f'{label}.log').open('w',encoding='utf-8') as log:
        result=subprocess.run([str(x) for x in command],stdout=log,stderr=log)
    require(result.returncode==0,f'{label} failed (exit {result.returncode}); see {output/label}.log')
def load_runtime(path):
    if path:sys.path.insert(0,str(path.resolve()))
    import numpy, scipy, skimage, PIL
    return {'Python':sys.version,'numpy':numpy.__version__,'scipy':scipy.__version__,'scikit-image':skimage.__version__,'Pillow':PIL.__version__}
def objective_score(output,protocol,manifest,mode,versions):
    geometry=read(output/'geometry_metrics.json');images=read(output/'image_metrics.json')
    frames=protocol['frames']
    require(set(geometry['frames'])==set(map(str,frames)),'Geometry frames do not match frozen protocol')
    require(set(images['frames'])==set(map(str,frames)),'Image frames do not match frozen protocol')
    rows=[]
    for f in frames:
        g=geometry['frames'][str(f)]
        dr=g['mean_visible_reference_to_submission'];dc=g['mean_visible_submission_to_reference']
        require(g['reference_visible_samples'] > 0, f'No visible reference geometry at frame {f}')
        if g['submission_visible_samples'] == 0:
            require(dc is None and (dr is None or (math.isfinite(dr) and dr >= 0)),
                    f'Inconsistent empty submission measurements at frame {f}')
            d, gs = None, 0.0
        else:
            require(g['submission_visible_samples'] > 0 and dr is not None and dc is not None
                    and min(dr,dc)>=0 and math.isfinite(dr+dc), f'Invalid geometry at frame {f}')
            d=.5*(dr+dc)
            gs=math.exp(-14*d/protocol['reference_diagonal'])
        im=images['frames'][str(f)]
        iou=sum(im[v]['IoU'] for v in ['I1','I2','I3','T1'])/4
        ss=im['T1']['appearance']['SSIM']
        require(math.isfinite(ss) and 0<=iou<=1,'Invalid image metric')
        rows.append({'frame':f,'time_s':f/30,'symmetric_surface_Chamfer':d,
                     'normalized_Chamfer':None if d is None else d/protocol['reference_diagonal'],
                     'geometry_status':'no_visible_submission' if d is None else 'measured',
                     'geometry_mapping':gs,'foreground_RGB_SSIM_T1':ss,'mean_IoU_four_views':iou,'IoU':{v:im[v]['IoU'] for v in ['I1','I2','I3','T1']}})
    mg=sum(r['geometry_mapping'] for r in rows)/10
    ms=sum(r['foreground_RGB_SSIM_T1'] for r in rows)/10
    mi=sum(r['mean_IoU_four_views'] for r in rows)/10
    gs=40*mg;ss=28*max(0,min(1,ms));io=12*mi
    scores={'geometry':gs,'visual':ss+io,'SSIM_contribution':ss,'IoU_contribution':io,'non_audio_subtotal':gs+ss+io,'audio':None,'full_total_100':None}
    report={'status':'objective_complete_audio_not_reviewed','scoring_revision':REVISION,'evaluated_at':now(),'mode':mode,'scores':scores,'maxima':{'geometry':40,'visual':40,'audio':20,'non_audio_subtotal':80,'full_total_100':100},'deterministic_points':80,'perceptual_review_points':20,'bbox_scored':False,'raw_means':{'geometry_mapping':mg,'foreground_RGB_SSIM_T1':ms,'IoU_four_views':mi},'frames':rows,'protocol_sha256':sha(ROOT/'config/PROTOCOL.json'),'package_manifest_sha256':sha(ROOT/'MANIFEST.json'),'submission_files_sha256':manifest,'runtime':versions,'audio_review':None,'delivery_audit':'engineering.json','scope':'Original alpha-valid visible surfaces, original actual-video foreground RGB SSIM, four-view alpha IoU. No bbox points; no raw-vertex or full-frame grayscale substitution.'}
    report['scope'] = 'Alpha-valid visible surfaces, reference-foreground actual-video RGB SSIM and four-view alpha IoU.'
    report['blender_replay_sha256'] = sha(output / 'scene-export-consistency.json')
    write(output/'objective-score.json',report)
    write(output/'score.json',report)
    write_report(output,report)
    return report
def write_report(output,report):
    s=report['scores']
    total='未进行有效声音评审，不生成百分制总分' if s['full_total_100'] is None else f"{s['full_total_100']:.6f} / 100"
    (output/'report.md').write_text(f"# 凤凰测评结果\n\n几何 {s['geometry']:.6f}/40；视觉 {s['visual']:.6f}/40（SSIM {s['SSIM_contribution']:.6f}/28、IoU {s['IoU_contribution']:.6f}/12）。\n\n客观小计 **{s['non_audio_subtotal']:.6f}/80**。\n\n{total}\n\n模式：{report['mode']}。协议：{REVISION}。\n\n音效是感知判断，固定提示词不保证不同评委同分。工程与来源单独验收，见 engineering.json 和 judge_prompts/ENGINEERING_REVIEW.md。\n",encoding='utf-8')
def run_objective(a):
    package_hash=verify_kit()
    submission=a.submission.resolve();output=a.output.resolve()
    require(submission.is_dir(),'Submission directory missing')
    require(not output.exists(),'Output must be a NEW directory')
    require(not output.is_relative_to(submission),'Output must not be inside the submission')
    for n in ['scene.blend','T1.mp4']:require((submission/n).is_file(),f'Missing required file: {n}')
    versions=load_runtime(a.metrics_runtime)
    protocol=read(ROOT/'config/PROTOCOL.json')
    output.mkdir(parents=True)
    try:
        before=files_hashes(submission)
        write(output/'submission-manifest.json',before)
        shutil.copyfile(ROOT/'config/PROTOCOL.json',output/'PROTOCOL.json')
        version = subprocess.check_output(
            [str(a.blender), '--version'], text=True, encoding='utf-8', errors='replace',
        ).splitlines()[0]
        accepted_versions = protocol['evaluation_blender_versions']
        product_and_version = version.split()[:2]
        canonical = any(product_and_version == ['Blender', number] for number in accepted_versions)
        require(canonical or a.allow_version_mismatch,
                f"Supported Blender versions are {', '.join(accepted_versions)}. "
                'Use --allow-version-mismatch for a noncanonical audit.')
        versions.update(Blender=version, canonical_Blender=canonical)
        ffmpeg=a.ffmpeg_dir/('ffmpeg.exe' if os.name=='nt' else 'ffmpeg')
        ffprobe=a.ffmpeg_dir/('ffprobe.exe' if os.name=='nt' else 'ffprobe')
        versions['FFmpeg']=subprocess.check_output([str(ffmpeg),'-version'],text=True,encoding='utf-8',errors='replace').splitlines()[0]
        versions['FFprobe']=subprocess.check_output([str(ffprobe),'-version'],text=True,encoding='utf-8',errors='replace').splitlines()[0]
        write(output/'runtime.json',versions)
        base=[a.blender,'--background','--factory-startup','--threads',str(a.threads),'--python-exit-code','1','--python']
        common=['--cameras',ROOT/'config/cameras.json','--protocol',ROOT/'config/PROTOCOL.json']
        with tempfile.TemporaryDirectory(prefix='phoenix-relocated-', dir=output) as directory:
            relocated = Path(directory)
            for name, expected_hash in before.items():
                source = submission / name
                require(source.resolve().is_relative_to(submission), f'Unsafe delivery path: {name}')
                target = relocated / name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
                require(sha(target) == expected_hash, f'Delivery changed during relocation: {name}')
            scene = relocated / 'scene.blend'
            run_logged(base+[ROOT/'scripts/audit_submission.py','--','--scene',scene,'--output',output/'engineering.json',*common],output,'audit')
            run_logged(
                base+[ROOT/'scripts/capture_geometry.py','--','--scene',scene,'--output',output/'candidate',*common,
                      '--render-replay','--render-masks']+(['--gpu'] if a.gpu else []),
                output,'capture'
            )
        mode='fresh_full_pipeline'
        run_logged(base+[ROOT/'scripts/measure_geometry.py','--','--reference',ROOT/'ground_truth/surfaces','--submission',output/'candidate',*common,'--output',output/'geometry_metrics.json'],output,'geometry')
        image_cmd=[sys.executable,ROOT/'scripts/measure_images.py','--reference-root',ROOT/'ground_truth','--evaluation',output,'--submission',submission,'--ffmpeg-dir',a.ffmpeg_dir]
        if a.metrics_runtime:image_cmd+=['--metrics-runtime',a.metrics_runtime]
        run_logged(image_cmd,output,'images')
        require(before==files_hashes(submission),'Submission changed during evaluation; output is invalid')
        report=objective_score(output,protocol,before,mode,versions)
        write(output/'run-status.json',{'status':'objective_complete','package_manifest_sha256':package_hash,'submission_unchanged':True,'finished_at':now()})
        print(json.dumps(report['scores'],ensure_ascii=False))
    except Exception as e:
        write(output/'run-status.json',{'status':'failed_no_valid_score','error':str(e),'finished_at':now()})
        raise
def prepare_audio(a):
    verify_kit()
    submission=a.submission.resolve();out=a.output.resolve()
    require(not out.exists(),'Audio review directory must be new')
    require(a.layout is not None,'Provide the actual mix/stems/sources layout required by the ORIGINAL judge prompt')
    layout=read(a.layout)
    require(not out.is_relative_to(submission), 'Audio review directory must be outside the submission')
    require(isinstance(layout.get('mix'),str) and layout['mix'],'Lossless mix required')
    require(isinstance(layout.get('stems'),list) and len(layout['stems'])>0,'All actual lossless stems required')
    require(isinstance(layout.get('sources'),list),'Declare all external source recordings, or [] if none were used')
    out.mkdir(parents=True)
    entries=[]
    def copy_media(name,role,destination,lossless_alias=False):
        source=(submission/name).resolve()
        require(source.is_relative_to(submission) and source.is_file(),f'Invalid {role} file {name}')
        dest = out / destination
        dest.parent.mkdir(parents=True, exist_ok=True)
        if lossless_alias:
            with source.open('rb') as stream:
                header = stream.read(12)
            if header[:4] == b'fLaC':
                ffmpeg = getattr(a, 'ffmpeg', None) or shutil.which('ffmpeg')
                require(ffmpeg, 'Provide --ffmpeg to decode FLAC aliases')
                subprocess.run(
                    [str(ffmpeg), '-nostdin', '-v', 'error', '-i', str(source),
                     '-map', '0:a:0', '-c:a', 'pcm_s32le', str(dest)],
                    check=True
                )
            else:
                require(
                    header[:4] in {b'RIFF', b'RF64', b'BW64', b'RIFX'} and header[8:] == b'WAVE',
                    f'{role} must be a real WAV or FLAC: {name}'
                )
                shutil.copyfile(source, dest)
        else:
            shutil.copyfile(source, dest)
        entries.append({'file':dest.relative_to(out).as_posix(),'role':role,'sha256':sha(dest),'bytes':dest.stat().st_size})
    # Stage aliases matching the ORIGINAL prompt; never edit its paths or wording.
    copy_media('T1.mp4','submitted_full_AV','T1.mp4')
    copy_media(layout['mix'],'mix','Phoenix_Full.wav',lossless_alias=True)
    for i,name in enumerate(layout['stems'],1):
        copy_media(name,'stem',f'Prints/stem-{i:02d}.wav',lossless_alias=True)
    for i,name in enumerate(layout['sources'],1):copy_media(name,'source',f'Foley/Media/source-{i:02d}'+Path(name).suffix.lower())
    (out/'Foley/Media').mkdir(parents=True,exist_ok=True)
    shutil.copyfile(ROOT/'judge_prompts/AUDIO_JUDGE.md',out/'AUDIO_JUDGE.md')
    template=read(ROOT/'schemas/audio-review.template.json')
    template['media_access']['media_sha256']={e['file']:e['sha256'] for e in entries}
    write(out/'audio-review.template.json',template)
    write(out/'media-manifest.json',{'blind_model_identity':True,'files':entries,'original_judge_prompt_sha256':sha(ROOT/'judge_prompts/AUDIO_JUDGE.md'),'prompt_edited':False,'external_source_recordings_declared':len(layout['sources']),'note':'Media aliases implement the ORIGINAL prompt paths. No changed judgment criteria, extra rubric, model identity, objective score or historical score supplied.'})
    print(str(out))

def validate_audio(review,video_hash):
    access=review.get('media_access',{})
    require(access.get('media_sha256',{}).get('T1.mp4')==video_hash,'Audio review belongs to a different video')
    require(access.get('original_mp4_directly_viewed') is True and access.get('final_mix_wav_heard') is True,'Original prompt requires direct full AV viewing and lossless mix listening')
    require(isinstance(review.get('reviewer_identity'),str) and review['reviewer_identity'].strip(),'Missing reviewer identity')
    require(isinstance(review.get('requested_model'),str) and review['requested_model'].strip(),'Missing requested_model')
    items=review.get('items',[])
    require(len(items)==10 and {i.get('id') for i in items}=={f'A{i}' for i in range(1,11)},'Exactly ORIGINAL A1-A10 required')
    values=[]
    for item in items:
        score=item.get('score')
        require(type(score) is int and score in [0,1],item['id']+': original judge must report integer 0 or 1')
        require(isinstance(item.get('reason'),str) and item['reason'].strip(),item['id']+': listening/viewing evidence explanation required')
        intervals=item.get('evidence_intervals_s')
        if intervals is None:intervals=[item.get('time_range_s',[])]
        require(isinstance(intervals, list) and intervals, item['id']+': timestamp evidence required by original prompt')
        for interval in intervals:
            # Normalize only for validation so the original judge receipt stays intact.
            if isinstance(interval, dict) and interval.keys() == {'start', 'end'}:
                interval = [interval['start'], interval['end']]
            require(
                isinstance(interval, list) and len(interval) == 2
                and all(type(t) in (int, float) for t in interval)
                and 0 <= interval[0] < interval[1] <= 6,
                item['id']+': invalid 0-6s evidence interval',
            )
        values.append(score)
    require(type(review.get('total')) is int and review['total']==sum(values),'Original /10 total does not match A1-A10')
    require(type(review.get('human_review_confirmed')) is bool,'Human-review status must be explicit')
    require(type(review.get('calibration_check',{}).get('controls_run')) is bool,'Calibration status must be explicit')
    require(review.get('status')=='scored','Review status is not scored')
    return sum(values)

def finalize(a):
    verify_kit()
    output=a.output.resolve();objective=read(output/'objective-score.json')
    require(objective['protocol_sha256']==sha(ROOT/'config/PROTOCOL.json'),'Objective protocol mismatch')
    review=read(a.audio_review)
    original_total=validate_audio(review,objective['submission_files_sha256']['T1.mp4'])
    total=2*original_total
    report={**objective,'status':'objective_and_audio_review_complete','audio_review':{'reviewer_identity':review['reviewer_identity'],'report_sha256':sha(a.audio_review),'human_review_confirmed':review['human_review_confirmed'],'calibration_check':review['calibration_check'],'original_prompt_sha256':sha(ROOT/'judge_prompts/AUDIO_JUDGE.md'),'original_total_10':original_total,'weight_multiplier':2},'scores':{**objective['scores'],'audio':total,'full_total_100':objective['scores']['non_audio_subtotal']+total}}
    shutil.copyfile(a.audio_review,output/'audio-review-original.json')
    weighted={'review_type':'mechanical_weight_conversion_only','original_report':'audio-review-original.json','original_report_sha256':sha(a.audio_review),'original_total':original_total,'original_maximum':10,'total':total,'maximum':20,'multiplier':2,'original_judge_prompt_sha256':sha(ROOT/'judge_prompts/AUDIO_JUDGE.md'),'items':[{**i,'original_score':i['score'],'score':i['score']*2} for i in review['items']]}
    write(output/'audio-score.json',weighted)
    write(output/'score.json',report);write_report(output,report)
    print(json.dumps(report['scores']))
def main():
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='command',required=True)
    run=sub.add_parser('run',help='Recompute objective 80 points on a NEW submission')
    run.add_argument('--submission',required=True,type=Path);run.add_argument('--output',required=True,type=Path)
    run.add_argument('--blender',required=True,type=Path);run.add_argument('--ffmpeg-dir',required=True,type=Path)
    run.add_argument('--metrics-runtime',type=Path);run.add_argument('--threads',type=int,default=8);run.add_argument('--gpu',action='store_true')
    run.add_argument('--allow-version-mismatch',action='store_true')
    audio=sub.add_parser('prepare-audio',help='Create a blinded review pack for any new product')
    audio.add_argument('--submission',required=True,type=Path);audio.add_argument('--output',required=True,type=Path);audio.add_argument('--layout',type=Path)
    audio.add_argument('--ffmpeg', type=Path, help='FFmpeg executable for FLAC-to-WAV aliases (defaults to PATH)')
    final=sub.add_parser('finalize',help='Validate new audio review and combine with computed objective score')
    final.add_argument('--output',required=True,type=Path);final.add_argument('--audio-review',required=True,type=Path)
    sub.add_parser('verify',help='Verify every frozen script/config/reference hash')
    a=p.parse_args()
    if a.command=='run':run_objective(a)
    elif a.command=='prepare-audio':prepare_audio(a)
    elif a.command=='finalize':finalize(a)
    else:print(json.dumps({'package_integrity':'passed','manifest_sha256':verify_kit()}))
if __name__=='__main__':main()
