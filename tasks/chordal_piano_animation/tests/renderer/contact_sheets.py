"""Compose the two independent visual evidence streams."""
from io import BytesIO
from itertools import groupby
import json
import subprocess

from PIL import Image, ImageDraw

from evidence_windows import sample_times, windows
from settings import RUBRIC

VIEWS = ('side_oblique', 'player_34', 'top_close')


def video_frame(video, time):
    return subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-ss', str(time), '-i', str(video),
        '-frames:v', '1', '-vf', 'scale=640:360', '-threads', '1', '-f', 'image2pipe', '-vcodec', 'png', '-'],
        capture_output=True, check=True).stdout


def teaching_sheets(video, out, lead, duration):
    rules = RUBRIC['layer2']
    seconds, samples = rules['channel_a_window_seconds'], rules['channel_a_samples_per_window']
    rows = []
    for index, start, length in windows(duration, seconds):
        target = out / f'teaching-a-{index:02d}.jpg'
        sheet = Image.new('RGB', (1280, 1560), 'white')
        draw = ImageDraw.Draw(sheet)
        for j, time in enumerate(sample_times(start, length, seconds, samples)):
            data = video_frame(video, lead+time)
            if not data:
                draw.text((j%2*640+8, j//2*390+366), f't={time:.3f}s | frame unavailable', fill='black')
                continue
            with Image.open(BytesIO(data)) as frame:
                sheet.paste(frame, (j%2*640, j//2*390))
            draw.text((j%2*640+8, j//2*390+366), f't={time:.3f}s', fill='black')
        sheet.save(target, quality=92)
        rows.append(target.name)
    return rows


def inspection_sheets(folder, out):
    manifest = folder/'manifest.json'
    if not manifest.is_file():
        return []
    samples = json.loads(manifest.read_text())
    names = []
    for index, group in groupby(samples, key=lambda row: row['window_index']):
        rows = list(group)
        for page in range(2):
            sheet = Image.new('RGB', (1440, 1160), 'white')
            draw = ImageDraw.Draw(sheet)
            page_rows = rows[4*page:4*page+4]
            for j, row in enumerate(page_rows):
                for i, view in enumerate(VIEWS):
                    image = row['views'].get(view)
                    x, y = 480*i, 290*j
                    if image:
                        with Image.open(folder/image) as frame:
                            sheet.paste(frame, (x, y))
                    time = row['time_seconds']
                    label = f't={time:.3f}s | {view}' + ('' if image else ' | frame unavailable')
                    draw.text((x+8, y+273), label, fill='black')
            if not page_rows:
                draw.text((12, 12), 'No additional samples in the final partial window.', fill='black')
            name = f'inspect-b-{index:02d}-p{page}.jpg'
            sheet.save(out/name, quality=92)
            names.append(name)
    (out/'inspection-manifest.json').write_text(json.dumps(samples, indent=2))
    return names
