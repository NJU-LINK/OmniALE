"""Compare delivered picture frames against fixed-time private evidence."""
import math

from PIL import Image, ImageDraw

import gemini_api
import visual_ballot
from settings import PROMPTS, RUBRIC

from .media import picture_frames
from .paths import REFERENCE
from common import read, sha, write

PROTOCOL = PROMPTS / 'checklist.json'
PROMPT = (PROMPTS / 'visual.txt').read_text(encoding='utf-8')


def face_frames(window):
    return window.get('face_frames', window.get('dense_face_frames', []))


def expectations(window):
    return window['expect'] if 'expect' in window else window['events']


def needed_frames(protocol):
    return sorted({f for w in protocol['windows'] for f in w['frames'] + face_frames(w)})


def crop_at(track, frame):
    if frame <= track[0][0]:
        rect = track[0][1:]
    elif frame >= track[-1][0]:
        rect = track[-1][1:]
    else:
        left, right = next((a,b) for a,b in zip(track, track[1:]) if a[0] <= frame <= b[0])
        amount = (frame-left[0])/(right[0]-left[0])
        rect = [a+(b-a)*amount for a,b in zip(left[1:],right[1:])]
    x, y, w, h = rect
    return (math.floor(x*5), math.floor(y*536/108), min(1280, math.ceil((x+w)*5)),
            min(536, math.ceil((y+h)*536/108)))


def sheet(reference, candidate, frames, path, crop=None):
    width, height = (320, 240) if crop else (640, 268)
    columns = 4 if crop else 2
    label = 18
    image = Image.new('RGB', (width*columns, (height*2+label)*math.ceil(len(frames)/columns)), '#171717')
    draw = ImageDraw.Draw(image)
    for i, frame in enumerate(frames):
        x, y = (i % columns)*width, (i // columns)*(2*height+label)
        draw.text((x+2, y+1), f'{frame:03d}  REF ABOVE / CAND BELOW', fill='white')
        for row, source in enumerate((reference, candidate)):
            picture = source[frame].crop(crop(frame)) if crop else source[frame].copy()
            scale = min(width / picture.width, height / picture.height)
            picture = picture.resize((max(1, round(picture.width * scale)),
                                      max(1, round(picture.height * scale))), Image.Resampling.LANCZOS)
            image.paste(picture, (x+(width-picture.width)//2, y+label+row*height))
    image.save(path, quality=96 if crop else 94, subsampling=0)


def prepare_window(reference, candidate, window, folder):
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    wide = window['frames']
    for start in range(0, len(wide), 4):
        path = folder / f'wide_{start // 4:02d}.jpg'
        sheet(reference, candidate, wide[start:start + 4], path)
        paths.append(path)
    crops = {role: (lambda frame, track=track: crop_at(track, frame))
             for role, track in window.get('face_tracks', {}).items()}
    crops.update({role: (lambda frame, box=tuple(box): box)
                  for role, box in window.get('face_boxes', {}).items()})
    for role, crop in crops.items():
        path = folder / f'{role}.jpg'
        sheet(reference, candidate, face_frames(window), path, crop)
        paths.append(path)
    return paths


def payload(window, paths, config=None):
    if config is None:
        config = RUBRIC['layer2']['models']['visual']
    return visual_ballot.build_payload(PROMPT, expectations(window), window['boundary_anchors'], paths, config)


def parse_ballot(response, window):
    return visual_ballot.parse_ballot(response, expectations(window), window['frames'] + face_frames(window))


def run(film, folder, client, config=None):
    if config is None:
        config = RUBRIC['layer2']['models']['visual']
    path = gemini_api.generate_content_path(config)
    protocol = read(PROTOCOL)
    repeats = RUBRIC['layer2']['repeats']
    if repeats != 1 or protocol['repeats'] != repeats:
        raise ValueError('Exactly one ballot per window is required')
    frames = needed_frames(protocol)
    reference = picture_frames(REFERENCE/'target.mp4', frames)
    candidate = picture_frames(film, frames)
    record = {'candidate_source': 'delivered_film_top_picture', 'protocol_sha256': sha(PROTOCOL), 'labels': {}, 'windows': {}}
    for window in protocol['windows']:
        name = window['id']
        paths = prepare_window(reference, candidate, window, folder/name)
        request = payload(window, paths, config)
        prefix = f"{RUBRIC['task_id']}:{config['model']}:{name}"
        ballot = parse_ballot(client.request(request, f'{prefix}:single-v1', path=path), window)
        record['windows'][name] = {'ballots': [ballot], 'images': {p.name: sha(p) for p in paths}}
        for criterion in protocol['criteria']:
            record['labels'][f'{name}.{criterion}'] = visual_ballot.resolved_label(ballot.get(criterion))
        write(folder/'results.json', record)
    return record
