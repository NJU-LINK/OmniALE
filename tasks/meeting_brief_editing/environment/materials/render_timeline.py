#!/usr/bin/env python3
"""Render a meeting edit from admitted source files, a JSON timeline and an SRT."""
import argparse
from dataclasses import dataclass
import json
import math
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

import numpy as np

FPS = 25
RATE = 48000
SAMPLES_PER_FRAME = RATE // FPS
VIDEO_SIZE = '880:720'
CAMERAS = {f'media/resolve/ES2002d.{camera}.mp4' for camera in
           ('Closeup1', 'Closeup2', 'Closeup3', 'Closeup4', 'Corner')}
MICROPHONES = {f'media/audio/ES2002d.{microphone}.wav' for microphone in
               ('Headset-0', 'Headset-1', 'Headset-2', 'Headset-3', 'Mix-Headset')}
TIME = r'([0-9]{2}):([0-5][0-9]):([0-5][0-9]),([0-9]{3})'
CUE_TIMING = re.compile(TIME + r' --> ' + TIME)


@dataclass(frozen=True)
class Clip:
    source: Path
    source_start: int
    start: int
    end: int
    gain_db: float = 0
    fade_in: int = 0
    fade_out: int = 0

    @property
    def length(self):
        return self.end - self.start


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_text(path, max_bytes):
    require(path.stat().st_size <= max_bytes, f'{path.name} exceeds {max_bytes} bytes')
    return path.read_text(encoding='utf-8-sig')


def frame_number(seconds):
    require(type(seconds) in (int, float) and 0 <= seconds <= 3600,
            'Timeline times must be finite seconds within one hour')
    frames = round(seconds * FPS)
    require(abs(seconds * FPS - frames) < 1e-6, 'Timeline times must be on the 25 fps grid')
    return frames


def frame_range(value, limit):
    require(isinstance(value, list) and len(value) == 2, 'Expected a [start, end] range')
    start, end = map(frame_number, value)
    require(start < end <= limit, 'Clip range is empty or exceeds its media or timeline')
    return start, end


def read_timeline(path, material_root):
    plan = json.loads(read_text(path, 262144))
    require(isinstance(plan, dict) and plan.get('version') == '2.0', 'Expected timeline version 2.0')
    timeline = plan.get('timeline')
    require(isinstance(timeline, dict) and timeline.get('fps') == FPS, 'Expected timeline.fps = 25')
    duration = frame_number(timeline.get('duration'))
    require(300 * FPS <= duration <= 420 * FPS, 'Expected a 300–420 second timeline')
    rows = plan.get('clips')
    require(isinstance(rows, list) and 1 <= len(rows) <= 300, 'Expected 1–300 clips')

    manifest = json.loads((material_root / 'MEDIA_MANIFEST.json').read_text(encoding='utf-8'))
    sources = {row['path']: int(row['duration'] * FPS + 1e-6) for row in manifest['files']}
    ids = set()
    video, audio = [], []
    for row in rows:
        require(isinstance(row, dict), 'Expected a clip object')
        identifier = row.get('clip_id')
        require(isinstance(identifier, str) and identifier and identifier not in ids, 'Use unique clip IDs')
        ids.add(identifier)
        kind, source = row.get('kind'), row.get('source')
        require(kind in ('video', 'audio') and isinstance(source, str), 'Each clip needs a media kind and path')
        require(source in (CAMERAS if kind == 'video' else MICROPHONES) and source in sources,
                f'{identifier}: use a supplied camera or microphone path for this clip kind')
        start, end = frame_range(row.get('output_range'), duration)
        first, last = frame_range(row.get('source_range'), sources[source])
        require(end - start == last - first, f'{identifier}: source and output lengths must match')
        gain = row.get('gain_db', 0)
        fade_in = frame_number(row.get('fade_in', 0))
        fade_out = frame_number(row.get('fade_out', 0))
        require(type(gain) in (int, float) and -40 <= gain <= 20, f'{identifier}: invalid gain_db')
        require(fade_in + fade_out <= end - start, f'{identifier}: fades exceed clip length')
        require(kind == 'audio' or not (gain or fade_in or fade_out), f'{identifier}: audio controls on video')
        destination = video if kind == 'video' else audio
        destination.append(Clip(material_root / source, first, start, end, gain, fade_in, fade_out))

    video.sort(key=lambda clip: clip.start)
    next_start = 0
    for clip in video:
        require(clip.start == next_start, 'Picture clips must cover the timeline with no gaps or overlaps')
        next_start = clip.end
    require(next_start == duration and audio, 'Provide full picture coverage and at least one audio clip')
    require(sum(clip.length for clip in audio) <= 5 * duration, 'Audio clips exceed the combined duration of all five source tracks')
    return duration, video, audio


def subtitle_rows(text):
    rows = []
    for block in re.split(r'\n[ \t]*\n', text.strip()):
        lines = block.split('\n')
        require(len(lines) >= 3 and lines[0].strip().isascii() and lines[0].strip().isdigit(),
                'Use numbered SRT cues')
        timing = CUE_TIMING.fullmatch(lines[1].strip())
        require(timing is not None, 'Use SRT timestamps in HH:MM:SS,mmm format')
        h1, m1, s1, ms1, h2, m2, s2, ms2 = map(int, timing.groups())
        start = ((h1 * 60 + m1) * 60 + s1) * 1000 + ms1
        end = ((h2 * 60 + m2) * 60 + s2) * 1000 + ms2
        content = '\n'.join(line.strip() for line in lines[2:])
        require(0 < len(content) <= 500 and '\x00' not in content, 'Expected a nonempty SRT cue of up to 500 characters')
        rows.append((start, end, content))
    return rows


def run_ffmpeg(*args, loglevel='error'):
    return subprocess.run(['ffmpeg', '-nostdin', '-loglevel', loglevel, '-y', *map(str, args)],
                          check=True, capture_output=True, timeout=600)


def ffmpeg(*args):
    return run_ffmpeg(*args).stdout


def seconds(frames):
    return f'{frames / FPS:.2f}'


def render_picture(clips, workspace):
    names = []
    for index, clip in enumerate(clips):
        name = f'picture-{index:03d}.mp4'
        ffmpeg('-ss', seconds(clip.source_start), '-i', clip.source, '-map', '0:v:0',
               '-frames:v', clip.length, '-vf', f'scale={VIDEO_SIZE},setsar=1,pad=1280:720:200:0',
               '-an', '-c:v', 'libx264', '-threads', '4', '-preset', 'fast', '-crf', '18',
               '-pix_fmt', 'yuv420p', '-r', FPS, '-video_track_timescale', '25000', workspace / name)
        names.append(name)
    listing = workspace / 'picture.ffconcat'
    listing.write_text(''.join(f"file '{name}'\n" for name in names), encoding='ascii')
    picture = workspace / 'picture.mp4'
    ffmpeg('-f', 'concat', '-safe', 1, '-i', listing, '-map', '0:v:0', '-c', 'copy', picture)
    return picture


def render_audio(clips, duration, workspace):
    mix = np.zeros(duration * SAMPLES_PER_FRAME, dtype='<f4')
    for clip in clips:
        decoded = ffmpeg('-ss', seconds(clip.source_start), '-i', clip.source, '-map', '0:a:0',
                         '-t', seconds(clip.length), '-ar', RATE, '-ac', 1, '-f', 'f32le', '-')
        samples = np.frombuffer(decoded, dtype='<f4').copy()
        require(len(samples) == clip.length * SAMPLES_PER_FRAME, f'Source audio ended early: {clip.source.name}')
        samples *= 10 ** (clip.gain_db / 20)
        if clip.fade_in:
            length = clip.fade_in * SAMPLES_PER_FRAME
            samples[:length] *= np.linspace(0, 1, length, dtype=np.float32)
        if clip.fade_out:
            length = clip.fade_out * SAMPLES_PER_FRAME
            samples[-length:] *= np.linspace(1, 0, length, dtype=np.float32)
        mix[clip.start * SAMPLES_PER_FRAME:clip.end * SAMPLES_PER_FRAME] += samples
    raw = workspace / 'mix.f32le'
    mix.tofile(raw)
    wav = workspace / 'mix.wav'
    # Two passes account for the measured loudness and peak of the entire mix.
    inputs = ('-f', 'f32le', '-ar', RATE, '-ac', 1, '-i', raw)
    target = 'loudnorm=I=-18:TP=-1.5:LRA=11'
    measured = run_ffmpeg(*inputs, '-af', target + ':print_format=json',
                          '-f', 'null', '-', loglevel='info').stderr.decode('utf-8', errors='replace')
    stats = json.loads(re.findall(r'\{\s*"input_i".*?\}', measured, re.S)[-1])
    require(all(math.isfinite(float(stats[name])) for name in ('input_i', 'input_tp', 'input_lra', 'input_thresh', 'target_offset')),
            'The timeline must have measurable original audio')
    target += (f":measured_I={stats['input_i']}:measured_TP={stats['input_tp']}"
               f":measured_LRA={stats['input_lra']}:measured_thresh={stats['input_thresh']}"
               f":offset={stats['target_offset']}")
    ffmpeg(*inputs, '-af', target, '-ar', RATE, '-c:a', 'pcm_s24le', wav)
    return wav


def render(material_root, edit_map, subtitles, out):
    material_root = material_root.resolve(strict=True)
    duration, video, audio = read_timeline(edit_map, material_root)
    text = read_text(subtitles, 262144)
    last_end = 0
    for start, end, _ in subtitle_rows(text):
        require(last_end <= start < end <= duration * 1000 // FPS,
                'SRT cues must be ordered, non-overlapping and inside the timeline')
        last_end = end
    out = out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='.render-', dir=out) as temp:
        workspace = Path(temp)
        picture = render_picture(video, workspace)
        mix = render_audio(audio, duration, workspace)
        srt = workspace / 'subtitles.srt'
        srt.write_text(text, encoding='utf-8')
        final = workspace / 'final.mp4'
        ffmpeg('-i', picture, '-i', mix, '-f', 'srt', '-i', srt, '-map', '0:v:0', '-map', '1:a:0',
               '-map', '2:s:0', '-c:v', 'copy', '-c:a', 'aac', '-b:a', '160k', '-c:s', 'mov_text',
               '-metadata:s:s:0', 'language=zho', '-movflags', '+faststart', final)
        final.replace(out / 'final.mp4')
        mix.replace(out / 'mix.wav')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--materials', type=Path, required=True)
    parser.add_argument('--edit-map', type=Path, required=True)
    parser.add_argument('--subtitles', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    try:
        render(args.materials, args.edit_map, args.subtitles, args.out)
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        detail = (error.stderr or b'').decode('utf-8', errors='replace').strip() if isinstance(error, subprocess.CalledProcessError) else str(error)
        parser.exit(1, f'Render failed: {detail or error}\n')


if __name__ == '__main__':
    main()
