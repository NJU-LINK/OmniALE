"""Independent signal and replay evidence; no waveform match to original as a target."""
from pathlib import Path
from settings import RUBRIC
import json
import math
import subprocess
import numpy as np
from PIL import Image
from scipy.signal import correlate

RULE = RUBRIC["layer1"]["media_matching"]

def probe(path):
    result=subprocess.run(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(path)],capture_output=True)
    if result.returncode: raise ValueError('InvalidMediaFile')
    return json.loads(result.stdout)

def video_evidence(path):
    if not path.is_file():
        return {'valid': False, 'content_failure': 'missing video'}
    try:
        value = probe(path)
        pictures = [stream for stream in value['streams'] if stream['codec_type'] == 'video']
        sounds = [stream for stream in value['streams'] if stream['codec_type'] == 'audio']
        video = pictures[0] if len(pictures) == 1 else {}
        audio = sounds[0] if len(sounds) == 1 else {}
        numerator, denominator = map(float, video.get('avg_frame_rate', '0/1').split('/'))
        fps = numerator / denominator if denominator > 0 else 0.
        duration = float(video.get('duration', value['format'].get('duration', 0)))
        if not math.isfinite(duration) or not math.isfinite(fps):
            raise ValueError('Nonfinite video metadata')
    except (ValueError, KeyError, TypeError, OverflowError):
        return {'valid': False, 'content_failure': 'invalid video metadata'}
    rules = RUBRIC['layer1']['video_contract']
    return {'valid': bool(video), 'duration': duration, 'audio_present': bool(audio),
            'streams_usable': bool(video and audio),
            'format_supported': video.get('codec_name') == rules['video_codec'] and audio.get('codec_name') == rules['audio_codec'],
            'dimensions_supported': video.get('width', 0) >= rules['minimum_width'] and video.get('height', 0) >= rules['minimum_height'],
            'fps_supported': fps >= rules['minimum_fps']}

def decode_audio(path,start,duration,rate=RULE["sample_rate"]):
    cmd = ['ffmpeg', '-v', 'error']
    if path.suffix.lower() == '.mp4':
        streams = probe(path)['streams']
        video = next(stream for stream in streams if stream['codec_type'] == 'video')
        video_start = float(video.get('start_time', '0'))
        cmd += ['-copyts', '-itsoffset', str(-video_start), '-i', str(path),
                '-af', f'aresample={rate}:async=1:first_pts=0,atrim=start={start}:duration={duration}']
    else:
        cmd += ['-i', str(path), '-ss', str(start), '-t', str(duration)]
    result = subprocess.run([*cmd, '-map', '0:a:0', '-vn', '-ac', '1', '-ar', str(rate),
                             '-f', 'f32le', '-'], capture_output=True, check=True)
    data = np.frombuffer(result.stdout,dtype='<f4').astype(float)
    if not np.all(np.isfinite(data)):
        raise ValueError('Nonfinite audio samples')
    return data

def audio_evidence(path, start, duration):
    data = decode_audio(path, start, duration)
    peak = float(np.max(np.abs(data))) if len(data) else 0.
    return {'decoded_samples': len(data), 'peak': peak, 'non_silent': peak > RULE['minimum_audio_peak']}

def audio_comparison(reference, delivered, duration, reference_start=0., delivered_start=0., rate=RULE["sample_rate"]):
    a=decode_audio(reference,reference_start,duration,rate)
    b=decode_audio(delivered,delivered_start,duration,rate)
    count=round(duration*rate)
    a=np.pad(a,(0,max(0,count-len(a))))[:count]
    b=np.pad(b,(0,max(0,count-len(b))))[:count]
    width=round(RULE["window_seconds"]*rate); margin=round(RULE["search_margin_seconds"]*rate)
    rows=[]
    for start in range(0,count,width):
        x=a[start:start+width]; lo=max(0,start-margin); hi=min(count,start+len(x)+margin)
        y=b[lo:hi]
        if not len(x): continue
        energy=float(x@x); rms=float(np.sqrt(energy/len(x)))
        if rms<RULE["silent_reference_rms"]:
            rows.append({'time':start/rate,'silent':True,'content_match':bool(np.sqrt(np.mean(b[start:start+len(x)]**2))<RULE["silent_delivery_rms"]),'sync_match':True})
            continue
        values=correlate(y,x,mode='valid',method='fft')
        # Rolling energy without a quadratic convolution.
        cumulative=np.r_[0.,np.cumsum(y*y)]
        local_energy=cumulative[len(x):]-cumulative[:-len(x)]
        normalized=values/np.sqrt(np.maximum(energy*local_energy,1e-20))
        index=int(np.argmax(normalized)); lag=(lo+index-start)/rate
        correlation=float(normalized[index])
        rows.append({'time':start/rate,'silent':False,'correlation':correlation,'lag_seconds':lag,
                     'content_match':correlation>=RULE["minimum_audio_ncc"],'sync_match':correlation>=RULE["minimum_audio_ncc"] and abs(lag)<=RULE["maximum_audio_lag_seconds"]})
    active=[r for r in rows if not r['silent']]
    return {'content_fraction':sum(r['content_match'] for r in rows)/len(rows) if rows else 0.,
            'sync_fraction':sum(r['sync_match'] for r in active)/len(active) if active else 0.,
            'active_windows':len(active),'windows':rows,'reference_rms':float(np.sqrt(np.mean(a*a))),
            'delivered_rms':float(np.sqrt(np.mean(b*b)))}

def image_error(a,b):
    with Image.open(a) as im: x=np.array(im.convert('RGB').resize((640,360)),dtype=float)/255
    with Image.open(b) as im: y=np.array(im.convert('RGB').resize((640,360)),dtype=float)/255
    difference=x-y
    return {'mae':float(np.mean(np.abs(difference))),'rmse':float(np.sqrt(np.mean(difference*difference)))}

def frame_at(video,time,out):
    result = subprocess.run(['ffmpeg','-y','-v','error','-i',str(video),'-ss',str(max(0.,time)),'-frames:v','1',str(out)],capture_output=True)
    if result.returncode and b'Invalid data found when processing input' in result.stderr:
        return False
    result.check_returncode()
    return Path(out).is_file()

def visible_surfaces(item):
    counts = item['object_pixel_counts']
    minimum_changed_pixels = RUBRIC['layer1']['key_contact']['minimum_changed_pixels']
    hands = counts.get('1', 0) > 0 and item.get('final_hand_pixel_changes', 0) >= minimum_changed_pixels
    keys = (sorted(int(key) - 2 for key, pixels in counts.items() if pixels >= RUBRIC['layer1']['key_contact']['minimum_key_pixels'] and 23 <= int(key) <= 110)
            if item.get('final_key_pixel_changes', 0) >= minimum_changed_pixels else [])
    pixels = item.get('pixels', 0)
    hand_fraction = counts.get('1', 0) / pixels if pixels else 0.
    key_fraction = sum(n for k, n in counts.items() if 23 <= int(k) <= 110) / pixels if pixels else 0.
    return hands, keys, hand_fraction, key_fraction

def video_replay(video,replay_folder,delivery,out):
    replay=json.loads((replay_folder/'replay.json').read_text())
    out.mkdir(parents=True,exist_ok=True)
    rows=[]
    for item in replay['frames']:
        relative=item['relative_time']-delivery['scene_lead_in_seconds']
        if not 0<=relative<=delivery['duration_seconds']: continue
        time=relative+delivery['video_lead_in_seconds'];target=out/f"delivered-{item['frame']:06}.png"
        if frame_at(video,time,target):
            error=image_error(replay_folder/item['image'],target)
            match=error['mae']<=RULE['maximum_image_mae'] and error['rmse']<=RULE['maximum_image_rmse']
            hands, keys, hand_area, key_area = visible_surfaces(item)
            rows.append({'time':relative,'replay_match':match,**error,
                         'hands_visible':hands,'visible_keys':keys,'hand_pixel_fraction':hand_area,
                         'key_pixel_fraction':key_area,'evidence':'independent_render',
                         'frame':item['frame'],'image':str(target)})
        else: rows.append({'time':relative,'replay_match':False,'frame':item['frame']})
    audit = replay.get('audit', {})
    direct = audit.get('direct', [])
    rows.extend(direct)
    rows.sort(key=lambda r: r['time'])
    if audit and (len(rows) != audit['grid_frames'] or len({r['frame'] for r in rows}) != len(rows)):
        raise ValueError('Incomplete or duplicate replay evidence')
    supported = sum(r.get('replay_match', r.get('presentation_supported',False)) for r in rows)
    return {'fraction': supported/len(rows) if rows else 0., 'frames':rows,
            'independent_frames':len(rows)-len(direct),'direct_video_frames':len(direct),
            'intervals':audit.get('intervals',[]),
            'scope':'Presentation support on the performance grid. Direct-video rows identify their bounding native views.'}

def score_pdf_matches(folder):
    original=sorted(folder.glob('native-page-*.png'));submitted=sorted(folder.glob('submitted-page-*.png'))
    if not original or len(original)!=len(submitted): return False
    return all(image_error(a,b)['mae']<=RULE['maximum_pdf_mae'] for a,b in zip(original,submitted))
