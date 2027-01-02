"""Deterministic delivery checks and explicit media-content/infrastructure errors."""
from fractions import Fraction
from pathlib import Path
import json
import subprocess


class MediaContentError(ValueError):
    """The delivered media is absent, corrupt, or has no required stream."""


class MediaToolError(RuntimeError):
    """A tool failed without sufficient evidence to blame the submission."""


def file_dependency(path, root, *, packed=False, generated=False, relative=False):
    if packed or generated:
        return {'available': True, 'portable': True, 'packed': packed,
                'generated': generated, 'reason': 'embedded_or_generated'}
    resolved, root = Path(path).resolve(), Path(root).resolve()
    available = resolved.is_file()
    portable = bool(relative and resolved.is_relative_to(root))
    return {'available': available, 'portable': portable, 'packed': False,
            'generated': False, 'reason': ('ok' if available and portable else
                'missing' if not available else 'external_or_absolute_path')}


def active_picture_strips(scene):
    """Collect enabled picture sources inside the scene and enclosing meta strips."""
    editor = scene.sequence_editor
    if not editor or not scene.render.use_sequencer:
        return []
    pictures = []

    def visit(container, start, stop):
        channels = container.channels
        for strip in container.strips:
            # Blender keeps channel 0 in the collection even though strips start at 1.
            if strip.mute or channels[strip.channel].mute:
                continue
            first = max(start, strip.frame_final_start)
            end = min(stop, strip.frame_final_end)
            if end <= first:
                continue
            if strip.type == 'META':
                visit(strip, first, end)
            elif strip.type in ('MOVIE', 'IMAGE'):
                pictures.append(dict(name=strip.name, type=strip.type, start=first, end=end))

    visit(editor, scene.frame_start, scene.frame_end + 1)
    return pictures


def delivery_files(root):
    root = Path(root).resolve()
    result = {}
    for name in ('scene.blend', 'film.mp4', 'notes.md'):
        path = root / name
        result[name] = {'exists': path.is_file(),
                        'inside_submission': path.resolve().is_relative_to(root),
                        'nonempty': path.is_file() and path.stat().st_size > 0}
    return {'files': result, 'passed': all(all(result[name].values()) for name in ('scene.blend', 'film.mp4')),
            'complete': all(all(row.values()) for row in result.values())}


def run_media(command):
    """Only explicit decoder/demuxer evidence becomes a content failure."""
    try:
        process = subprocess.run(command, capture_output=True, text=True)
    except OSError as exc:
        raise MediaToolError(f'{command[0]} unavailable: {exc}') from exc
    if process.returncode:
        error = process.stderr[-4000:]
        content_markers = ('invalid data found when processing input', 'moov atom not found',
                           'error while decoding stream', 'invalid nal unit', 'corrupt decoded frame')
        error_type = MediaContentError if any(x in error.lower() for x in content_markers) else MediaToolError
        raise error_type(f'{command[0]} exit={process.returncode}: {error}')
    return process.stdout


def probe_media(path):
    try:
        return json.loads(run_media(['ffprobe', '-v', 'error', '-count_frames',
            '-show_streams', '-show_format', '-of', 'json', str(path)]))
    except json.JSONDecodeError as exc:
        raise MediaToolError('ffprobe returned invalid JSON') from exc


def movie_contract(probe, duration_tolerance, *, timestamps=None):
    videos = [s for s in probe.get('streams', []) if s.get('codec_type') == 'video']
    audio = [s for s in probe.get('streams', []) if s.get('codec_type') == 'audio']
    video = videos[0] if len(videos) == 1 else {}
    sound = audio[0] if len(audio) == 1 else {}
    try:
        rate_ok = Fraction(video.get('avg_frame_rate', '0/1')) == 24
    except (ValueError, TypeError, ZeroDivisionError):
        rate_ok = False
    try:
        duration_ok = abs(float(video.get('duration', probe.get('format', {}).get('duration', 0))) - 7.5) < duration_tolerance
    except (ValueError, TypeError):
        duration_ok = False
    if timestamps is not None:
        frames_ok = len(timestamps) == 180
        timeline_ok = frames_ok and all(abs(t - timestamps[0] - i / 24) <= .001 for i, t in enumerate(timestamps))
    else:
        frames_ok = str(video.get('nb_read_frames')) == '180'
        timeline_ok = rate_ok and duration_ok
    checks = {'video_present': bool(video), 'audio_present': bool(sound),
              'codec': video.get('codec_name') == 'h264', 'pixel_format': video.get('pix_fmt') == 'yuv420p',
              'size': (video.get('width'), video.get('height')) == (640, 360),
              'fps': rate_ok, 'duration': duration_ok, 'decoded_frames': frames_ok, 'timeline': timeline_ok,
              'audio_codec': sound.get('codec_name') == 'aac', 'stereo': sound.get('channels') == 2}
    return {'passed': all(checks[k] for k in ('video_present', 'size', 'decoded_frames', 'timeline')),
            'profile_passed': all(checks.values()), 'checks': checks, 'probe': probe}


def picture_timestamps(film):
    data = json.loads(run_media(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_frames',
                                 '-show_entries', 'frame=best_effort_timestamp_time', '-of', 'json', str(film)]))
    try:
        return [float(frame['best_effort_timestamp_time']) for frame in data.get('frames', [])]
    except (KeyError, TypeError, ValueError) as exc:
        raise MediaContentError('Missing video timestamps') from exc


def audio_stream_offset(probe):
    """MP4 stream starts on the presentation timeline, after edit-list handling."""
    video = next(stream for stream in probe['streams'] if stream['codec_type'] == 'video')
    audio = next(stream for stream in probe['streams'] if stream['codec_type'] == 'audio')
    def start(stream):
        try:
            return int(stream['start_pts']) * Fraction(stream['time_base'])
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            try:
                return Fraction(stream.get('start_time'))
            except (TypeError, ValueError, ZeroDivisionError):
                return Fraction(0)
    return float(start(audio) - start(video))
