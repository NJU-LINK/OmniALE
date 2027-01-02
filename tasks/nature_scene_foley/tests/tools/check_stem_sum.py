"""Check that the five 48 kHz PCM Foley stems reconstruct the submitted mix."""
import argparse
import json
from pathlib import Path
import wave

import numpy as np

NAMES = ('AMB', 'FOLEY_HUMAN', 'FOLEY_PROPS', 'CREATURE', 'SFX')


def pcm24(path):
    with wave.open(str(path), 'rb') as audio:
        if (audio.getframerate(), audio.getnchannels(), audio.getsampwidth()) != (48000, 2, 3):
            raise ValueError(f'Expected 48 kHz stereo 24-bit PCM: {path.name}')
        raw = np.frombuffer(audio.readframes(audio.getnframes()), dtype=np.uint8).reshape(-1,3).astype(np.int32)
        values = raw[:,0] | (raw[:,1] << 8) | (raw[:,2] << 16)
        return (values ^ 0x800000) - 0x800000


def check(version):
    mix = pcm24(version / 'mix.wav')
    total = np.zeros_like(mix)
    for name in NAMES:
        stem = pcm24(version / 'stems' / f'{name}.wav')
        if len(stem) != len(mix):
            return {'pass':False,'reason':f'{name} has the wrong sample count'}
        total += stem
    peak = int(np.max(np.abs(mix - total), initial=0))
    # Allow independent 24-bit quantization of the five stems and the exported mix.
    return {'pass':bool(len(mix) and peak <= 8),'peak_difference_lsb':peak}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('submission',type=Path)
    args = parser.parse_args()
    rows = {}
    for version in ('v1',):
        try:
            rows[version] = check(args.submission / version)
        except (OSError, ValueError, wave.Error, EOFError) as exc:
            rows[version] = {'pass':False,'reason':str(exc)}
    print(json.dumps({'stem_sum_passed':all(row['pass'] for row in rows.values()),'versions':rows}))


if __name__ == '__main__':
    main()
