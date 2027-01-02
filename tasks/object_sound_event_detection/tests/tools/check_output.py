"""Check the public output contract. Does not judge acoustic event correctness."""
import argparse,json,math,subprocess,re
from pathlib import Path

# ffprobe format.duration is in AV_TIME_BASE units (microseconds). Quantize the
# two bounds once; never add a frame of tolerance to make a decimal tie pass.
US = 1_000_000


def clip_errors(probe, event, duration):
    streams = probe['streams']
    kinds = {s.get('codec_type') for s in streams
             if not (s.get('codec_type') == 'data' and s.get('codec_tag_string') == 'tmcd')}
    identifier = event['event_id']
    errors = []
    if not {'audio', 'video'} <= kinds:
        errors.append('review missing video/audio ' + identifier)
    if kinds - {'audio', 'video'}:
        errors.append('unexpected review stream ' + identifier)
    start, end = event['start'], event['end']
    minimum = round((end - start) * US) - 150_000
    maximum = round((min(duration, end + 1) - max(0, start - 1)) * US) + 150_000
    length = float(probe['format']['duration'])
    if not math.isfinite(length) or length <= 0 or not minimum <= round(length * US) <= maximum:
        errors.append('review context duration differs ' + identifier)
    return errors


def check(root):
    root = Path(root)
    data = json.loads((root/'events.json').read_text(encoding='utf-8-sig'))
    errors = []
    if not isinstance(data, dict) or not isinstance(data.get('query_id'), str) or not data['query_id']:
        raise ValueError('events.json: expected a non-empty query_id')
    if not isinstance(data.get('events'), list):
        raise ValueError('events.json: expected an events array')
    duration = data.get('duration_seconds')
    if type(duration) not in (float, int) or not math.isfinite(duration) or duration <= 0:
        raise ValueError('events.json: expected a positive finite duration_seconds')
    ids = set()
    for index, p in enumerate(data['events']):
        if (not isinstance(p, dict) or not isinstance(p.get('event_id'), str)
                or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}', p['event_id'])):
            raise ValueError(f'events[{index}]: invalid event_id')
        ident = p['event_id']
        if ident in ids:
            raise ValueError(f'{ident}: duplicate event_id')
        ids.add(ident)
        if p.get('class') not in ('impact', 'friction'):
            raise ValueError(f'{ident}: expected impact or friction')
        for field in ('start','end','confidence'):
            if type(p.get(field)) not in (int, float) or not math.isfinite(p[field]):
                raise ValueError(f'{ident}: invalid {field}')
        if not 0 <= p['start'] < p['end'] or round((p['end']-duration)*US) > 20_000:
            raise ValueError(f'{ident}: event interval out of bounds')
        if not 0 <= p['confidence'] <= 1:
            raise ValueError(f'{ident}: confidence out of bounds')
        media=root/'review'/(p['event_id']+'.mp4');thumb=root/'review'/(p['event_id']+'.jpg')
        if not media.is_file() or not thumb.is_file():errors.append('missing review for '+p['event_id']);continue
        probe=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(media)]))
        errors.extend(clip_errors(probe, p, duration))
    lines=[json.loads(s) for s in (root/'triggers.jsonl').read_text(encoding='utf-8-sig').splitlines() if s.strip()]
    triggers = {item['event_id']:item for item in lines}
    if len(triggers) != len(lines) or set(triggers) != ids:
        errors.append('trigger IDs differ')
    else:
        for event in data['events']:
            ident = event['event_id']
            trigger = triggers[ident]
            if trigger.get('class') != event['class']:
                errors.append('trigger class differs ' + ident)
            for key in ('start', 'end'):
                value = trigger.get(key)
                if (type(value) not in (float, int) or not math.isfinite(value)
                        or round(value*US) != round(event[key]*US)):
                    errors.append(f'trigger {key} differs {ident}')
    if not (root/'index.html').is_file():errors.append('missing review index')
    return {'contract_passed':not errors,'event_count':len(ids),'errors':errors,'content_scored':False}
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('output');a=p.parse_args();print(json.dumps(check(a.output),ensure_ascii=False,indent=2))
