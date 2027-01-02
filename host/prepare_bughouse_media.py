#!/usr/bin/env python3
"""Prepare local solver inputs from the two original videos listed in THIRD_PARTY_LICENSES.md."""

import argparse
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory


AUDIO_SPEC = {
    'start_end_timestamps': (185, 325),
    'sample_rate': 44100,
    'channels': 2,
}
VIDEO_SPEC = {
    'start_end_timestamps': (0, 485),
    'width': 1920,
    'height': 1080,
    'fps': 30,
    'mask_frames_inclusive': (179, 421),
    'mask_rectangles_xywh': (
        (652, 901, 532, 34),
        (374, 940, 1072, 34),
        (298, 979, 1224, 34),
        (244, 1018, 1350, 34),
    ),
}


def run_ffmpeg(ffmpeg, source, bounds, options, destination):
    trim = [] if bounds is None else ['-ss', str(bounds[0]), '-t', str(bounds[1] - bounds[0])]
    subprocess.run([
        ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin',
        '-i', str(source), *trim,
        '-map_metadata', '-1', '-map_chapters', '-1',
        *options, '-movflags', '+faststart', str(destination),
    ], check=True)


def video_options(spec):
    first_frame, last_frame = spec['mask_frames_inclusive']
    filters = []
    for x, y, width, height in spec['mask_rectangles_xywh']:
        filters.append(
            f"drawbox=x={x}:y={y}:w={width}:h={height}:color=black:t=fill:"
            f"enable='between(n,{first_frame},{last_frame})'"
        )
    return [
        '-map', '0:v:0', '-vf', ','.join(filters), '-c:v', 'libx264',
        '-preset', 'fast', '-crf', '20', '-pix_fmt', 'yuv420p', '-fps_mode', 'passthrough',
    ]


def probe(ffprobe, path):
    data = json.loads(subprocess.check_output([
        ffprobe, '-v', 'error', '-show_streams', '-show_format', '-of', 'json', str(path),
    ]))
    streams = data['streams']
    if len(streams) != 1 or float(streams[0]['start_time']) != 0:
        raise ValueError(f'{path.name} must have one stream starting at zero')
    return streams[0], float(data['format']['duration'])


def verify_audio(ffprobe, path, spec):
    stream, duration = probe(ffprobe, path)
    start, end = spec['start_end_timestamps']
    sample_rate = spec['sample_rate']
    if (
        (stream['codec_type'], stream['codec_name']) != ('audio', 'aac')
        or int(stream['sample_rate']) != sample_rate
        or stream['channels'] != spec['channels']
        or abs(duration - (end - start)) > 1024 / sample_rate
    ):
        raise ValueError(f'{path.name} does not match the expected audio format or duration ({duration:.3f} s)')
    return duration


def verify_video(ffprobe, path, spec):
    stream, duration = probe(ffprobe, path)
    start, end = spec['start_end_timestamps']
    fps = spec['fps']
    if (
        (stream['codec_type'], stream['codec_name']) != ('video', 'h264')
        or (stream['width'], stream['height']) != (spec['width'], spec['height'])
        or stream['avg_frame_rate'] != f'{fps}/1'
        or int(stream['nb_frames']) != (end - start) * fps
        or duration != end - start
    ):
        raise ValueError(f'{path.name} does not match the expected video format or duration ({duration:.3f} s)')
    return duration


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    audio_source = parser.add_mutually_exclusive_group(required=True)
    audio_source.add_argument('--broadcast', type=Path, help='Complete WR Chess broadcast with source AAC')
    audio_source.add_argument('--rules-excerpt', type=Path, help='The 185–325 s source excerpt already cut to zero, with source AAC')
    parser.add_argument('--close-up', required=True, type=Path, help='Local copy of the ChessBase India close-up')
    parser.add_argument('--output-dir', required=True, type=Path, help='New directory for the two prepared files')
    parser.add_argument('--ffmpeg', default='ffmpeg')
    parser.add_argument('--ffprobe', default='ffprobe')
    args = parser.parse_args()
    output = args.output_dir.resolve()
    if output.exists():
        parser.error(f'output directory already exists: {output}')
    for source in (args.broadcast or args.rules_excerpt, args.close_up):
        if not source.is_file():
            parser.error(f'local source file not found: {source}')

    audio_name, video_name = 'rules-audio.m4a', 'close-silent.mp4'
    audio, video = AUDIO_SPEC, VIDEO_SPEC
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as temp:
        staging = Path(temp) / 'media'
        staging.mkdir()
        audio_path, video_path = staging / audio_name, staging / video_name
        audio_bounds = audio['start_end_timestamps'] if args.broadcast else None
        run_ffmpeg(args.ffmpeg, args.broadcast or args.rules_excerpt, audio_bounds,
                   ['-map', '0:a:0', '-vn', '-sn', '-dn', '-c:a', 'copy'], audio_path)
        audio_seconds = verify_audio(args.ffprobe, audio_path, audio)
        run_ffmpeg(args.ffmpeg, args.close_up, None, video_options(video), video_path)
        video_seconds = verify_video(args.ffprobe, video_path, video)
        staging.rename(output)
    print(f'{audio_name}: {audio_seconds:.3f} s; {video_name}: {video_seconds:.3f} s')


if __name__ == '__main__':
    main()
