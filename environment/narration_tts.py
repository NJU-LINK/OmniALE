"""Synthesize a narration script locally with the assigned Mandarin Kokoro voice."""
import argparse
from pathlib import Path
import re
import tempfile

MODEL_ROOT = Path('/models/tts/kokoro-int8-multi-lang-v1_1')
PHRASE_LIMIT = 160


def phrases(text):
    for sentence in re.split(r'(?<=[。！？；!?;])|\n+', text):
        sentence = sentence.strip()
        while len(sentence) > PHRASE_LIMIT:
            cut = max(sentence.rfind(mark, 0, PHRASE_LIMIT) + 1 for mark in ('，', '、', ',', ' '))
            if cut < PHRASE_LIMIT // 2:
                cut = PHRASE_LIMIT
            yield sentence[:cut].strip()
            sentence = sentence[cut:].lstrip()
        if sentence:
            yield sentence


def synthesize(text, destination, speed):
    import numpy as np
    import sherpa_onnx as sherpa
    import soundfile as sf

    root = MODEL_ROOT
    config = sherpa.OfflineTtsConfig(
        model=sherpa.OfflineTtsModelConfig(
            kokoro=sherpa.OfflineTtsKokoroModelConfig(
                model=str(root / 'model.int8.onnx'), voices=str(root / 'voices.bin'),
                tokens=str(root / 'tokens.txt'), data_dir=str(root / 'espeak-ng-data'),
                lexicon=','.join(str(root / file) for file in (
                    'lexicon-us-en.txt', 'lexicon-zh.txt')),
            ),
            provider='cpu', num_threads=2,
        ),
        max_num_sentences=1,
    )
    if not config.validate():
        raise ValueError(f'Invalid Kokoro configuration. Verify the assigned voice files in {root}.')
    generator = sherpa.OfflineTts(config)
    generation = sherpa.GenerationConfig()
    generation.sid = 3  # zf_001 in the v1.1 speaker table
    generation.speed = speed
    segments = tuple(phrases(text))
    written = 0
    with tempfile.NamedTemporaryFile(dir=destination.parent, suffix='.wav', delete=False) as temporary:
        temporary_path = Path(temporary.name)
    try:
        with sf.SoundFile(temporary_path, 'w', samplerate=generator.sample_rate, channels=1, subtype='PCM_16') as wav:
            for index, phrase in enumerate(segments):
                audio = generator.generate(phrase, generation)
                samples = np.asarray(audio.samples, dtype=np.float32)
                if (audio.sample_rate != generator.sample_rate or not samples.size
                        or not np.isfinite(samples).all() or float(np.max(np.abs(samples))) < 0.005):
                    raise ValueError(f'No valid narration audio for phrase {index + 1}')
                wav.write(samples)
                written += samples.size
        temporary_path.replace(destination)
    finally:
        temporary_path.unlink(missing_ok=True)
    return written / generator.sample_rate


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--text-file', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--speed', type=float, default=1.0)
    args = parser.parse_args()
    text = args.text_file.read_text(encoding='utf-8-sig').strip()
    if not (0.7 <= args.speed <= 1.4) or not (1 <= len(text) <= 25_000):
        parser.error('Provide 1 to 25000 UTF-8 characters and a speed between 0.7 and 1.4.')
    if args.out.suffix.lower() != '.wav' or args.out.resolve() == args.text_file.resolve():
        parser.error('Provide a distinct WAV output path.')
    try:
        seconds = synthesize(text, args.out, args.speed)
    except (OSError, ImportError, ValueError) as error:
        parser.exit(1, f'{error}\n')
    print(f'{args.out}: {seconds:.3f} seconds')


if __name__ == '__main__':
    main()
