"""Offline native replay and media decoding. No references or judge credentials."""
import json,os,shutil,subprocess,sys,time
from pathlib import Path
from common import manifest,read,write
from content_error import ContentError
import validate_content
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT))
from media_audit import extract_music_events, audit, video_evidence, video_format_valid

def run(command,log,timeout=1800, *, rejected=()):
    with log.open('a',encoding='utf-8') as stream:
        result=subprocess.run(command,stdout=stream,stderr=subprocess.STDOUT,timeout=timeout,
          env={**os.environ,'QT_QPA_PLATFORM':'offscreen','OMP_NUM_THREADS':'4','PYTHONDONTWRITEBYTECODE':'1'})
    if result.returncode in rejected:
        raise ContentError(f'{command[0]} rejected {Path(command[-1]).name} (exit {result.returncode})')
    if result.returncode:raise RuntimeError('ReplayProcessExit'+str(result.returncode))


def rasterize(path, output, prefix, log):
    # Publish pages only after the entire document has decoded successfully.
    from tempfile import TemporaryDirectory
    with TemporaryDirectory(dir=output) as tmp:
        run(['pdftoppm', '-scale-to', '1500', '-png', str(path), str(Path(tmp)/prefix)],
            log, rejected=(1, 3, 99))
        pages = list(Path(tmp).glob('*.png'))
        if not pages:
            raise ContentError('PDF has no renderable pages')
        for page in pages:
            page.replace(output/page.name)

def music(submission,output,spec,log):
    candidates = [submission / name for name in ('score.mscz', 'score.mscx')
                  if (submission / name).is_file() and (submission / name).stat().st_size]
    facts = {'music_present': bool(candidates), 'native_exported': False, 'content_failures': []}
    exported = set()
    for native in candidates:
        try:
            validate_content.native_score(native)
        except ContentError as exc:
            facts['content_failures'].append(f'{native.name}: {exc}')
            continue
        # Select a single native project. Never splice exports from two scores.
        facts['native_source'] = native.name
        for ext in ('musicxml', 'mid', 'pdf', 'wav'):
            target = output / ('native.' + ext)
            try:
                run(['musescore3', '-o', str(target), str(native)], log, rejected=(1,))
                if not target.is_file() or not target.stat().st_size:
                    raise ContentError(f'No native {ext} export')
            except ContentError as exc:
                target.unlink(missing_ok=True)
                facts['content_failures'].append(f'{ext}: {exc}')
            else:
                exported.add(ext)
        if exported:
            break
    facts['native_exports'] = sorted(exported)
    facts['native_exported'] = len(exported) == 4
    if 'pdf' in exported:
        try:
            rasterize(output/'native.pdf', output, 'native-page', log)
        except ContentError as exc:
            facts['content_failures'].append(str(exc))
    if (submission/'score.pdf').is_file():
        try:
            validate_content.pdf(submission/'score.pdf')
            rasterize(submission/'score.pdf', output, 'submitted-page', log)
        except ContentError as exc:facts['content_failures'].append(str(exc))
    synth=spec['synthesis']
    valid_midi=(submission/'performance.mid').is_file()
    if valid_midi:
        try:validate_content.midi(submission/'performance.mid')
        except ContentError as exc:
            facts['content_failures'].append(str(exc));valid_midi=False
    if synth['engine']=='fluidsynth' and valid_midi:
        bank={'fluid':'/usr/share/sounds/sf2/FluidR3_GM.sf2','musescore':'/usr/share/sounds/sf3/MuseScore_General.sf3'}[synth['soundfont']]
        if not Path(bank).is_file():raise RuntimeError('BundledSoundfontMissing')
        try:
            run(['fluidsynth','-ni','-g',str(synth['gain']),'-r','44100','-R','0','-C','0',
                '-F',str(output/'synthesized.wav'),bank,str(submission/'performance.mid')],log,rejected=(1,))
            shutil.copy2(submission/'performance.mid',output/'synthesis.mid')
            facts['synthesis_engine']='fluidsynth';facts['soundfont']=bank
        except ContentError as exc:
            facts['content_failures'].append(str(exc))
    elif synth['engine'] == 'musescore' and {'mid', 'wav'} <= exported:
        shutil.copy2(output/'native.wav',output/'synthesized.wav')
        shutil.copy2(output/'native.mid',output/'synthesis.mid')
        facts['synthesis_engine']='musescore'
    extract_music_events(submission,output)
    write(output/'music.json',facts)

def execute(job):
    request=read(job/'request.json');spec=read(job/'spec.json')
    submission=job/'submission';output=job/'output';output.mkdir(exist_ok=True)
    log=job/'render.log';log.touch()
    before=manifest(submission);started=time.monotonic();kind=request['kind']
    if kind=='piano-music':music(submission,output,spec,log)
    elif kind in ('piano-geometry','piano-frames'):
        if not (submission/'scene.blend').is_file():
            write(output/'content-failure.json',{'reason':'scene.blend absent'})
        else:
            if kind == 'piano-geometry':
                video = video_evidence(submission/'tutorial.mp4')
                if not video_format_valid(video, spec['video_lead_in_seconds'] + spec['duration_seconds']):
                    raise ContentError('Missing or unsupported performance video')
                # Some truncated MP4s still have a valid index and metadata.
                # Check decodability before the expensive native render.
                decode = subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-i', str(submission/'tutorial.mp4'),
                                         '-map', '0:v:0', '-an', '-f', 'null', '-'], capture_output=True, timeout=300)
                if decode.returncode > 0 and any(msg in decode.stderr for msg in
                        (b'Invalid data', b'Error while decoding', b'corrupt', b'partial file')):
                    raise ContentError('Cannot decode submitted video')
                decode.check_returncode()
            validate_content.blend(submission/'scene.blend')
            command=['blender','-b','--factory-startup','--disable-autoexec','-t','4','--python-exit-code','2']
            if kind=='piano-geometry':
                command += ['--python',str(ROOT/'extract_performance.py'),'--','--blend',str(submission/'scene.blend'),
                    '--inputs',str(ROOT.parent.parent/'environment/materials'),'--output',str(output/'geometry.json')]
            else:command += ['--python',str(ROOT/'replay_scene.py'),'--',str(submission),str(output),str(job/'spec.json')]
            run(command,log,min(int(request['timeout']),7200))
    elif kind=='piano-media':audit(submission/'submitted',output,spec,submission/'project-replay')
    else:raise ValueError('UnknownPianoReplayStage')
    if before!=manifest(submission):raise RuntimeError('SubmissionChangedDuringReplay')
    return {'returncode':0,'elapsed_seconds':time.monotonic()-started}

