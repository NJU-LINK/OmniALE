"""Verify the shared ASR model and transcribe a supplied speech sample on CUDA."""
import argparse
import json
from pathlib import Path
import time

from check_tts_model import verify


MANIFEST = Path(__file__).with_name('asr-model.json')


def transcribe(models_root, audio, language, expected):
    import ctranslate2
    from faster_whisper import WhisperModel

    devices = ctranslate2.get_cuda_device_count()
    if devices != 1:
        raise RuntimeError(f'Expected one CUDA device, saw {devices}')
    compute_type = 'int8_float16'
    if compute_type not in ctranslate2.get_supported_compute_types('cuda'):
        raise RuntimeError(f'The selected GPU lacks {compute_type}')
    assets = verify(models_root, MANIFEST)
    spec = json.loads(MANIFEST.read_text(encoding='utf-8'))
    model_dir = models_root / spec['model_subdirectory']
    started = time.monotonic()
    model = WhisperModel(str(model_dir), device='cuda', compute_type=compute_type,
                         local_files_only=True)
    loaded = time.monotonic()
    speech, info = model.transcribe(str(audio), language=language, beam_size=3)
    segments = [{'start': segment.start, 'end': segment.end, 'text': segment.text.strip()}
                for segment in speech]
    transcript = ''.join(segment['text'] for segment in segments)
    if not segments or not transcript.strip():
        raise RuntimeError('ASR returned an empty transcript for the smoke sample')
    if expected and expected not in transcript:
        raise RuntimeError(f'ASR did not find the expected phrase {expected!r}')
    return {'model': assets, 'device': 'cuda', 'cuda_devices': devices,
            'compute_type': compute_type, 'ctranslate2': ctranslate2.__version__,
            'language': info.language, 'duration_seconds': info.duration,
            'model_load_seconds': round(loaded - started, 3),
            'transcribe_seconds': round(time.monotonic() - loaded, 3), 'segments': segments}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--models', type=Path, default=Path('/models'))
    parser.add_argument('--audio', type=Path, required=True)
    parser.add_argument('--language', default='zh')
    parser.add_argument('--expected', help='Phrase expected in the smoke sample')
    args = parser.parse_args()
    report = transcribe(args.models, args.audio.resolve(strict=True), args.language, args.expected)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
