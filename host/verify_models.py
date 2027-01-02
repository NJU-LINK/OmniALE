"""Verify installed model files without loading weights or making network calls."""
import argparse
import hashlib
import json
from pathlib import Path

ENV = Path(__file__).resolve().parents[1] / 'environment'


def check(root, path, entry):
    try:
        resolved = path.resolve(strict=True)
    except FileNotFoundError as exc:
        raise FileNotFoundError(
            f'Missing model file: {path}\n'
            f'If you have only unpacked omniale-models.tar / omniale-eval-models.tar, '
            f'fetch the separately licensed upstream components first:\n'
            f'  python host/fetch_restricted_models.py --accept-licenses '
            f'--eval-dir "$HOST/eval" --models-dir "$HOST/models" --vendor-dir "$HOST/vendor"'
        ) from exc
    if not resolved.is_relative_to(root) or not resolved.is_file():
        raise ValueError(f'Invalid model path: {path}')
    size = resolved.stat().st_size
    if size != entry['size']:
        raise ValueError(f'Unexpected size: {path}')
    with resolved.open('rb') as stream:
        if entry['hash_type'] == 'sha256':
            digest = hashlib.file_digest(stream, 'sha256')
        elif entry['hash_type'] == 'git_blob_sha1':
            digest = hashlib.sha1(f'blob {size}\0'.encode('ascii'), usedforsecurity=False)
            while block := stream.read(1024 * 1024):
                digest.update(block)
        else:
            raise ValueError(f'Unrecognized digest type: {path}')
    if digest.hexdigest() != entry['digest']:
        raise ValueError(f'Checksum mismatch: {path}')


def verify(root, model):
    if 'cache_subdirectory' in model:
        base = root / 'huggingface' / model['cache_subdirectory']
    elif 'model_subdirectory' in model:
        base = root / model['model_subdirectory']
    else:
        base = root / Path(model['container_path']).relative_to('/models')
    if 'files' not in model:
        check(root, base, model)
        return 1
    # The primary snapshot and additional weight snapshots share a cache root.
    primary = base / 'snapshots' / model['revision'] if base.name.startswith('models--') else base
    records = [(primary, f) for f in model['files']]
    records.extend((base, f) for f in model.get('extra_files', []))
    if 'total_bytes' in model and sum(f['size'] for _, f in records) != model['total_bytes']:
        raise ValueError(f'Inconsistent inventory: {base}')
    for directory, entry in records:
        check(root, directory / entry['path'], entry)
    return len(records)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--models', type=Path, help='Agent model directory')
    parser.add_argument('--eval-root', type=Path, help='Directory containing the extracted evaluator model bundle')
    args = parser.parse_args()
    if not args.models and not args.eval_root:
        parser.error('Specify --models, --eval-root, or both')
    for root, names in ((args.models, ('asr-model', 'tts-model', 'agent-models-extra')),
                        (args.eval_root, ('eval-models',))):
        if not root:
            continue
        for name in names:
            data = json.loads((ENV / (name + '.json')).read_bytes())
            models = [data] if 'files' in data else [m for group in data.values() if isinstance(group, list) for m in group]
            count = sum(verify(root.resolve(strict=True), model) for model in models)
            print(f'{name}: {count} verified files')


if __name__ == '__main__':
    main()
