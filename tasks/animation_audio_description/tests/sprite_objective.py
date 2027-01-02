"""Host-only measurements for the three objective Q observations."""
import json
import os
from pathlib import Path
import subprocess

from rebuild_delivery import matching_picture, replay

MASTERS = ('accessible.mp4', 'base_track.wav', 'ad_track.wav', 'ducked_base_track.wav', 'mix.wav')


def observation(value, evidence):
    return dict(value=value, evidence=evidence)


def verify_rebuild(original, rebuilt):
    import numpy as np
    from scipy.io import wavfile
    from source_audio_delivery import matching, normalized_pcm, signal

    if not all((rebuilt/name).is_file() and not (rebuilt/name).is_symlink() for name in MASTERS):
        return False, 'Isolated rebuild did not produce all five regular media files'
    for name in MASTERS[1:]:
        try:
            rate, a = wavfile.read(original/name)
            rebuilt_rate, b = wavfile.read(rebuilt/name)
            same = rate == rebuilt_rate and a.shape == b.shape and np.array_equal(
                normalized_pcm(a), normalized_pcm(b))
        except (ValueError, OSError) as exc:
            return False, f'Unreadable rebuilt {name}: {exc}'
        if not same:
            return False, f'Isolated rebuild changed decoded samples or rate: {name}'
    try:
        if not matching_picture(rebuilt/MASTERS[0], original/MASTERS[0]):
            return False, 'Isolated rebuild changed the video timeline or picture'
        original_audio, rebuilt_audio = (signal(folder/MASTERS[0]) for folder in (original, rebuilt))
    except subprocess.CalledProcessError:
        return False, 'Isolated rebuild produced undecodable accessible.mp4'
    gain, error = matching(original_audio, rebuilt_audio)
    sample_delta = abs(len(original_audio)-len(rebuilt_audio))
    return ((abs(gain-1) < .03 and error <= .15 and sample_delta <= 2048),
            f'Isolated rebuild: four matching PCM tracks and matching picture; encoded audio '
            f'gain={gain:.4f} residual={error:.4f} sample_delta={sample_delta}')


def collect(submission, materials, ducking):
    result = {}
    required = ('source_gain_outside_cues', 'ducking_under_narration')
    duck_values = [ducking.get(key, {}).get('passed') for key in required]
    value = False if False in duck_values else True if all(x is True for x in duck_values) else None
    result['20-Q-mix'] = observation(value, 'Measured normalized PCM: '+json.dumps(ducking))
    try:
        # The Docker driver runs untrusted rebuild code in a separate container.
        mode = os.getenv('OMNIALE_SPRITE_REBUILD')
        if mode == 'preflight':
            passed, detail = None, 'Awaiting isolated rebuild'
        elif mode == 'verify':
            passed, detail = verify_rebuild(submission, Path('/regenerated'))
        elif mode == 'failed':
            passed, detail = False, 'Isolated rebuild command failed'
        elif mode is not None:
            raise ValueError('Unknown rebuild mode')
        else:
            passed, detail = replay(submission, materials, MASTERS,
                                lambda output: verify_rebuild(submission, output))
        result['20-Q-rebuild'] = observation(passed, detail)
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        result['20-Q-rebuild'] = observation(None, f'Isolated replay unavailable: {exc}')
    return result
