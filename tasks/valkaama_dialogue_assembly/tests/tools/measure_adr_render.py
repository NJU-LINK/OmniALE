"""Measure timing on actual rendered sound using frozen annotated reference events."""
from pathlib import Path
import argparse
import json
import hashlib
import re
import shutil
import subprocess
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / 'evaluation'))
from adr_replay import apply_render_settings, replay_project, verify_renders


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def technical(media, loudness_target):
    probe = subprocess.run(['ffmpeg','-v','info','-i',str(media),'-vn','-af',
                            f'loudnorm=I={loudness_target}:TP=-1:LRA=11:print_format=json',
                            '-f','null','-'],capture_output=True,text=True,check=True)
    result = json.loads(re.findall(r'\{\s*"input_i".*?\}',probe.stderr,re.S)[-1])
    decoded = subprocess.check_output(['ffmpeg','-v','error','-i',str(media),'-vn','-f','f32le','-'])
    samples = np.frombuffer(decoded,dtype='<f4')
    return {'loudness_pass':abs(float(result['input_i'])-loudness_target)<=3,
            'true_peak_pass':float(result['input_tp'])<=-1,
            'no_clipping':bool(np.all(np.abs(samples)<.99999)),
            'loudness_lufs':result['input_i'],'true_peak_dbtp':result['input_tp']}


def merged_length(spans):
    last = float('-inf')
    total = 0.
    for start,end in sorted(spans):
        total += max(0,end-max(last,start))
        last = max(last,end)
    return total


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('case_root',type=Path)
    parser.add_argument('submission',type=Path)
    parser.add_argument('frozen_oracle',type=Path)
    parser.add_argument('output',type=Path)
    parser.add_argument('--pilot-draft', action='store_true')
    parser.add_argument('--public-materials', type=Path)
    args=parser.parse_args()
    oracle=read(args.frozen_oracle)
    if oracle.get('status') != ('draft' if args.pilot_draft else 'frozen'):
        parser.error('Expected reviewed and frozen timing cues')
    case=oracle['case']
    if case != '05' or oracle.get('film') != 'Valkaama':
        parser.error('Expected the reviewed Valkaama key')
    uses_speech_intervals = case == '05' and oracle.get('sync_reference') == 'reviewed-speech-intervals'
    root=args.case_root.resolve()
    submission=args.submission.resolve()
    infrastructure = Path(__file__).resolve().parents[1] / 'infrastructure'
    sys.path.insert(0, str(infrastructure))
    import metrics
    import native
    output=args.output.resolve()
    output.parent.mkdir(parents=True,exist_ok=True)
    audit=output.parent/(output.stem+'-native')
    audit.mkdir(exist_ok=False)
    runtime = audit / 'infrastructure'
    runtime.mkdir()
    profile = root / 'infrastructure/reaper.ini'
    if profile.is_file():
        shutil.copyfile(profile, runtime / 'reaper.ini')
    else:
        (runtime / 'reaper.ini').touch()
    native.ROOT = audit
    plan=read(submission/'reaper/executed_plan.json')
    public=args.public_materials.resolve() if args.public_materials else root/'public/input'
    manifest_path = root / 'private/candidate-source-map.json' if uses_speech_intervals else public / 'candidate_manifest.json'
    manifest=read(manifest_path)
    inputs={row['id']:row for row in manifest['candidates']}
    def hash_audio(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()
    for track in plan['tracks']:
        for item in track['items']:
            used_path=Path(item['path'])
            candidate=inputs[used_path.stem]
            trusted_path=public/candidate['path']
            if hash_audio(trusted_path)!=candidate['sha256']:
                raise ValueError(f"Changed candidate media {candidate['id']}")
            if used_path.is_absolute() and used_path.is_file() and hash_audio(used_path)!=candidate['sha256']:
                raise ValueError(f"Executed source is not registered {candidate['id']}")
            item['path']=candidate['path']
    duration=plan['duration']
    video=submission/'final.mp4'
    missing=replay_project(native, submission, audit, duration)
    apply_render_settings(plan, audit)
    native.render(plan,public,audit/'checked_plan', admitted=inputs)
    candidate_map=manifest
    candidate_by_id=inputs
    results=[]
    for cue in oracle['cues']:
        cue_id=cue['id']
        start=cue['start_s']
        length=cue['duration_s']
        actual=metrics.pcm(video,start,length)
        if not uses_speech_intervals:
            raise ValueError('Missing Valkaama speech interval references')
        spoken=[(start+lo,start+hi) for lo,hi in cue['voice_intervals_s']]
        if not spoken:
            if args.pilot_draft:
                continue
            raise ValueError(f'Cue {cue_id} is missing reference speech intervals')
        used=[]
        coverage_spans=[]
        timeline_spans=[]
        for track in plan['tracks']:
            gain=track.get('gain_db',0)
            for item in track['items']:
                if item.get('gain_db',0)+gain < -45:
                    continue
                candidate_id=Path(item['path']).stem
                candidate=candidate_by_id[candidate_id]
                if candidate_id not in cue['accepted_candidate_ids']:
                    if item.get('label')==cue_id:
                        used.append({'candidate':candidate_id,'role_track':track['role']})
                    continue
                offset=candidate['source_start_sample']/48000+item.get('source_offset',0)+candidate_map['source_picture_lag_s']+cue['source_to_timeline_offset_s']
                rate=item.get('rate',1)
                for lo,hi in spoken:
                    left,right=max(lo,offset),min(hi,offset+item['duration']*rate)
                    if right-left>.02 and item['at']<start+length and item['at']+item['duration']>start:
                        t1=item['at']+(left-offset)/rate
                        t2=item['at']+(right-offset)/rate
                        used.append({'candidate':candidate_id,'role_track':track['role']})
                        coverage_spans.append((left,right))
                        timeline_spans.append((t1,t2))
        coverage=min(1,merged_length(coverage_spans)/merged_length(spoken))
        checks={}
        for check in cue.get('continuity_checks',[]):
            lo,hi=check['window_s']
            overlap=merged_length((max(lo,x),min(hi,y)) for x,y in timeline_spans if max(lo,x)<min(hi,y))
            fraction=overlap/(hi-lo)
            checks[check['id']]=(fraction>=.8 if check['kind']=='covered' else fraction<=.1)
        roles={entry['role_track'] for entry in used}
        observed_speech = timeline_spans if case == '05' else []
        results.append({'id':cue_id,'source_verified':bool(used) and metrics.bounds(actual) is not None,
                        'role':next(iter(roles)) if len(roles)==1 else None,
                        'audible_candidate_ids':sorted({entry['candidate'] for entry in used}),
                        'source_coverage':coverage,'anchor_spans_s':{},
                        'rendered_speech_intervals_s':observed_speech, 'continuity_pass':checks})
    replay=verify_renders(submission, audit, metrics, missing, cues=oracle['cues'], measured=results)
    (audit/'replay-checks.json').write_text(json.dumps(replay,indent=2,allow_nan=False),encoding='utf-8')
    result={'case':case,'timing_measurement':'interval-v1','technical':technical(video,oracle.get('loudness_target_lufs',-20)),
            **replay,
            'cues':results}
    output.write_text(json.dumps(result,indent=2,allow_nan=False),encoding='utf-8')


if __name__=='__main__':
    main()
