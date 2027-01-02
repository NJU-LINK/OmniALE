"""Private Gemini judge payloads and per-channel, per-vote checkpoints."""
from pathlib import Path

from PIL import Image, ImageDraw

import gemini_api
from settings import PROMPTS, RUBRIC

from .cube import FPS, FRAME_COUNT, SAMPLE_HZ

VISUAL_A = (PROMPTS / 'visual_a.txt').read_text(encoding='utf-8')
VISUAL_B = (PROMPTS / 'visual_b.txt').read_text(encoding='utf-8')

WIDE_CONTACT_GUIDANCE = (PROMPTS / 'wide_contact.txt').read_text(encoding='utf-8')

B_VIEWS = ('front_right', 'back_left', 'top')
B_ROWS = 3
B_WIDTH, B_HEIGHT = 432, 304


def inline(path, mime):
    return gemini_api.inline_data(Path(path).read_bytes(), mime)


AUDIO_CATEGORIES = ('single_turn', 'double_turn', 'wide_turn', 'reorientation', 'table_handling')


def audio_payload(target, category):
    if category not in AUDIO_CATEGORIES:
        raise ValueError('Unknown audio event category')
    prompt = (PROMPTS / f'audio_{category}.txt').read_text(encoding='utf-8')
    parts = [{'text': prompt}, inline(target, 'audio/wav')]
    return gemini_api.generate_content_body(parts, RUBRIC['layer2']['models']['audio'])


def wide_contact_trace(turns, window_index):
    """Use the same fixed window boundaries for every detected u and u-prime."""
    start = 2 * SAMPLE_HZ * window_index
    stop = start + 2 * SAMPLE_HZ
    rows = []
    for turn in turns:
        if turn['token'] not in ('u', "u'"):
            continue
        for row in turn['contact'].get('wide_samples', ()):
            if start <= row['sample'] < stop:
                rows.append((row['sample'], turn['token'], row))
    if not rows:
        return None

    def moving_cell(side):
        if not side['regions']:
            return 'none'
        return f"{','.join(side['regions'])} ({side['nearest_mm']:+.1f} mm)"

    lines = ['Time (s) | Turn | Arc (deg) | L moving | R moving | L bottom count | R bottom count']
    for sample, token, row in sorted(rows, key=lambda item: item[0]):
        left, right = (moving_cell(row['moving'][side]) for side in ('L', 'R'))
        left_bottom, right_bottom = (len(row['fixed'][side]['regions']) for side in ('L', 'R'))
        lines.append(f"{sample / SAMPLE_HZ:.3f} | {token} | {row['angle_deg']:.2f} | "
                     f"{left} | {right} | {left_bottom} | {right_bottom}")
    return '\n'.join(lines)


def visual_payload(channel, pages, reference=None, *, contact_trace=None):
    parts = [{'text': {'a': VISUAL_A, 'b': VISUAL_B}[channel]}]
    if reference is not None:
        if channel != 'b':
            raise ValueError('The posture reference is only for channel B')
        parts.extend([
            {'text': 'Reference only. The next image shows a natural grip. Use it to see what rounded, anatomically plausible wrist and finger transitions look like. Do not judge it or require the target to copy its technique.'},
            inline(reference, 'image/jpeg'),
            {'text': 'All remaining images are the target window. Judge only these target pages.'},
        ])
    if contact_trace is not None:
        if channel != 'b':
            raise ValueError('The geometric contact trace is only for channel B')
        parts.append({'text': WIDE_CONTACT_GUIDANCE + '\n\n' + contact_trace})
    parts.extend(inline(page, 'image/jpeg') for page in pages)
    return gemini_api.generate_content_body(parts, RUBRIC['layer2']['models']['visual'])


def parse(raw, *, allow_code_fence=True):
    result = gemini_api.parse_json(raw, allow_code_fence=allow_code_fence)
    if (not isinstance(result, dict) or set(result) != {'pass', 'evidence'}
            or (result.get('pass') is not None and type(result['pass']) is not bool)
            or not isinstance(result.get('evidence'), str) or not result['evidence'].strip()):
        raise ValueError('Judge response does not match the frozen binary schema')
    return result


def collect(client, request, key, *, modality='visual'):
    layer = RUBRIC['layer2']
    config = layer['models'][modality]
    if (layer['votes_per_check'], layer['minimum_yes_votes']) != (1, 1):
        raise ValueError('Exactly one ballot is required')
    path = gemini_api.generate_content_path(config)
    prefix = f"{layer['judge_protocol']}:{config['model']}:{modality}:{key}"
    ballot = parse(client.request(request, f'{prefix}:single-v1', path=path),
                   allow_code_fence=True)
    return {'pass': ballot.get('pass'), 'votes': [ballot]}


def page(sequence, get_image, target, views):
    width, height = (304, 146) if len(views) == 1 else (B_WIDTH, B_HEIGHT)
    columns = 4 if len(views) == 1 else len(views)
    rows = (len(sequence)+columns-1)//columns if len(views) == 1 else len(sequence)
    image=Image.new('RGB',(columns*width,rows*(height+20)),(18,21,24))
    draw=ImageDraw.Draw(image)
    for i,frame in enumerate(sequence):
        for j,view in enumerate(views):
            x,y=((i%columns)*width,(i//columns)*(height+20)) if len(views)==1 else (j*width,i*(height+20))
            source=get_image(frame, view).convert('RGB')
            source.thumbnail((width,height))
            image.paste(source,(x+(width-source.width)//2,y))
            draw.text((x+4,y+height+2),f'{(frame-1)/30:.3f}s   {view}',fill=(245,245,245))
    image.save(target,quality=91,subsampling=0)
    return target


def posture_windows():
    # Twelve evenly spaced instants per window, starting at its first frame.
    # Four pages of three synchronized views keep the crops legible.
    return [list(range(start, start + 60, 5)) for start in range(1, FRAME_COUNT + 1, FPS * 2)]


def posture_pages(selection, getter, folder, prefix):
    return [page(selection[i:i+B_ROWS], getter, folder/f'{prefix}-{i:02}.jpg', B_VIEWS)
            for i in range(0, len(selection), B_ROWS)]


def windows(turns):
    groups=[]
    for idx in range(FRAME_COUNT // (FPS * 2)):
        start=idx*60+1
        frames=set(range(start,start+60,5))
        for t in turns:
            lo, hi=t['start_s'],t['stop_s']
            for instant in (lo,(lo+hi)/2,hi):
                f=int(round(instant*30))+1
                if start <= f < start+60:
                    frames.add(f)
        groups.append(sorted(frames))
    return groups
