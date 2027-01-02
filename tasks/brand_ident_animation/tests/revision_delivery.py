"""Validate submitted edit diagnostics and technical stream contracts."""
import ast
import hashlib
import csv
import json
import subprocess

import jsonschema
import numpy as np
from scipy import signal
from scipy.io import wavfile


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def inspect_delivery(sub, stage2, media, checks, measures, stage1=None):
    results = {c['id']: c['passed'] for c in checks}
    def record(key, passed, detail):
        results[key] = bool(passed)
        checks.append(dict(id=key, passed=bool(passed), detail=detail))
    for filename, schema in read(stage2/'revision_schema.json')['file_schemas'].items():
        if results.get('output/'+filename):
            try:
                data = read(sub/filename)
                if filename == 'edit_map.json' and isinstance(data, dict):
                    # These two fields belong exclusively to ENG-3.
                    data = {k:v for k,v in data.items() if k not in ('dependencies','resources')}
                jsonschema.validate(data,schema)
            except (jsonschema.ValidationError, ValueError, RecursionError) as exc:
                record(filename+'/schema',False,str(exc)[:500])
            else:
                record(filename+'/schema',True,'Published schema')
    if results.get('output/render.py'):
        try:
            ast.parse((sub/'render.py').read_text(encoding='utf-8-sig'))
        except (SyntaxError,ValueError,RecursionError) as exc:
            record('render_script_syntax',False,str(exc))
        else:
            record('render_script_syntax',True,'Parsed')
    available = measures['available'] = dict(
        mapping=bool(results.get('edit_map.json/schema')),
        project=bool(results.get('render_script_syntax') and results.get('project/revision.json/schema')),
        diagnostics=all(results.get('output/diagnostics/'+n+'.mp4') for n in
                        ('deer_alpha','deer_checker','antler_overflow')) and bool(results.get('output/README.md')),
        events=bool(results.get('audio_events.json/schema')))
    for name, with_sound in (('reconstruction.mp4',False),('revision.mp4',True),('diagnostics/pulse_off.mp4',False)):
        streams=media.get(name,{}).get('streams',[])
        video=[s for s in streams if s['codec_type']=='video']
        audio=[s for s in streams if s['codec_type']=='audio']
        frames=video[0].get('nb_frames') if len(video)==1 else None
        if len(video)==1 and frames in (None,'N/A'):
            try:
                frames=subprocess.check_output(['ffprobe','-v','error','-count_frames','-select_streams','v:0',
                    '-show_entries','stream=nb_read_frames','-of','csv=p=0',str((stage1 if stage1 is not None and name=='reconstruction.mp4' else sub)/name)],timeout=120,text=True).strip()
            except subprocess.CalledProcessError:
                frames=None
        picture=(len(video)==1 and video[0].get('codec_name')=='h264' and video[0].get('pix_fmt')=='yuv420p'
                 and (video[0].get('width'),video[0].get('height'),video[0].get('avg_frame_rate'))==(1920,1080,'24/1')
                 and frames=='240')
        sound=(len(audio)==1 and audio[0].get('codec_name') in ('aac','alac') and audio[0].get('sample_rate')=='48000'
               and audio[0].get('channels')==2) if with_sound else not audio
        record(name+'/delivery_format',picture and sound,streams)
        available[name.rsplit('/',1)[-1][:-4]] = picture and (with_sound or sound)
        if with_sound:
            available['audio'] = picture and sound
    rows=[]
    columns=('output_time_s','source_time_s','low_band_control','deer_visibility','antler_overflow_px')
    try:
        if results.get('output/diagnostics/control_signals.csv'):
            with (sub/'diagnostics/control_signals.csv').open(encoding='utf-8-sig',newline='') as stream:
                rows=list(csv.DictReader(stream))
        values=np.array([[float(row[key]) for key in columns] for row in rows])
        good=(len(rows)==240 and all(int(row['frame'])==index for index,row in enumerate(rows))
              and np.isfinite(values).all() and np.max(abs(values[:,0]-np.arange(240)/24))<=.001
              and all(np.all((values[:,i]>=0) & (values[:,i]<=high)) for i,high in ((1,10),(2,1),(3,1),(4,36))))
    except (KeyError,TypeError,ValueError,csv.Error):
        good=False
    record('control_csv_format',good,'240 source-clock control rows')
    if not good:
        values=np.zeros((240,5))
    values[:,0]=np.arange(240)/24
    materials=stage2.parents[1]/'environment/materials'
    source_reference=materials/'input/reference_silent_10s.mp4'
    forbidden=hashlib.sha256(source_reference.read_bytes()).hexdigest()
    copied=False
    for package in {sub, stage1} - {None}:
        for item in package.rglob('*'):
            if item.is_file() and item.stat().st_size==source_reference.stat().st_size:
                with item.open('rb') as stream:
                    copied |= hashlib.file_digest(stream,'sha256').hexdigest()==forbidden
    measures['delivery_checks'] = list(checks)
    checks[:] = [c for c in checks if c['id']=='regular_files']
    record('at_least_one_video',available['reconstruction'] or available['revision'],available)
    record('no_exact_reference_asset',not copied,'Reference may not be delivered as a project asset')
    if copied or not all(c['passed'] for c in checks):
        return
    _,raw_source=wavfile.read(stage2/'brand_B_10s.wav')
    source=raw_source.astype(np.float64)
    if raw_source.dtype.kind=='i':
        source /= 1 << (raw_source.dtype.itemsize*8-1)
    raw=b''
    if available['audio']:
        try:
            raw=subprocess.check_output(['ffmpeg','-nostdin','-v','error','-i',str(sub/'revision.mp4'),
                '-map','0:a:0','-f','f32le','-'],timeout=120)
        except subprocess.CalledProcessError:
            available['audio']=False
    if not raw:
        available['audio']=False
        raw=bytes(8)
    decoded=np.frombuffer(raw,'<f4').reshape(-1,2)
    length=min(len(source),len(decoded))
    candidate=decoded[:length]
    expected=source[:length]
    src_rms=np.sqrt(np.mean(expected**2))
    out_rms=np.sqrt(np.mean(candidate**2))
    gain=20*np.log10(max(out_rms,1e-10)/max(src_rms,1e-10))
    corr=float(np.corrcoef(expected.ravel(),candidate.ravel())[0,1]) if candidate.std()>0 and expected.std()>0 else 0.
    measures['delivery_checks'].append(dict(id='revision_track_integrity',
        passed=bool(out_rms>1e-5 and abs(gain)<=.5 and corr>=.90 and 480000<=len(decoded)<=481024),
        detail=dict(gain_db=float(gain),correlation=corr)))
    freq,t,z=signal.stft(source.mean(axis=1),fs=48000,window='hann',nperseg=2048,noverlap=1568)
    peaks=read(sub/'audio_events.json')['times_s'] if available['events'] else dict.fromkeys('ABC',-1)
    diagnostics={}
    measured=[]
    for label,lo,hi,left,right in [('A',40,250,.65,1.25),('B',40,250,2.25,2.90),('C',250,2500,3.95,4.65)]:
        band=np.sqrt(np.mean(abs(z[(freq>=lo)&(freq<=hi)])**2,axis=0))
        allowed=(t>=left)&(t<=right)
        expected=t[allowed][band[allowed].argmax()]
        diagnostics[label]=float(abs(peaks[label]-expected))
        measured.append(expected)
    low=np.sqrt(np.mean(abs(z[(freq>=40)&(freq<=250)])**2,axis=0))
    low /= max(low.max(),1e-12)
    envelope=np.zeros(len(low))
    for i,value in enumerate(low):
        previous=envelope[i-1] if i else 0.
        coefficient=np.exp(-.01/(.030 if value>previous else .180))
        envelope[i]=coefficient*previous+(1-coefficient)*value
    expected_control=np.interp(values[:,0],t,envelope)
    measures['organizer_envelope']=expected_control.tolist()
    expected_source=np.interp(values[:,0],[0,*measured,6.25,8,10],[0,1.25,3.50,5.50,6.25,8,10])
    measures['objective_control_measurements']=dict(
        organizer_peaks_s=dict(zip('ABC',map(float,measured))),
        source_time_max_error=float(np.abs(expected_source-values[:,1]).max()),
        peak_error_seconds=diagnostics, control_mean_absolute_error=float(np.abs(expected_control-values[:,2]).mean()),
        source_time_mean_absolute_error=float(np.abs(expected_source-values[:,1]).mean()))
