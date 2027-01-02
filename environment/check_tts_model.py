"""Validate the frozen, read-only Kokoro speech assets before an official run."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath

MANIFEST = Path(__file__).with_name('tts-model.json')


def verify(models_root, manifest=MANIFEST):
    spec = json.loads(manifest.read_text(encoding='utf-8'))
    root = models_root.resolve(strict=True)
    model = root / spec['model_subdirectory']
    if model.resolve() != model or not model.is_relative_to(root):
        raise ValueError('The voice directory must be inside the approved model mount')
    for entry in spec['files']:
        relative = PurePosixPath(entry['path'])
        path = model.joinpath(*relative.parts)
        if relative.is_absolute() or '..' in relative.parts or path.resolve() != path or not path.is_file():
            raise ValueError(f'Missing or redirected speech model file: {entry["path"]}')
        size = path.stat().st_size
        if size != entry['size']:
            raise ValueError(f'Unexpected speech model file size: {entry["path"]}')
        with path.open('rb') as stream:
            if entry['hash_type'] == 'git_blob_sha1':
                digest = hashlib.sha1(f'blob {size}\0'.encode('ascii'), usedforsecurity=False)
                while block := stream.read(1024 * 1024):
                    digest.update(block)
            else:
                digest = hashlib.file_digest(stream, 'sha256')
        if digest.hexdigest() != entry['digest']:
            raise ValueError(f'Speech model hash mismatch: {entry["path"]}')
    return {'repo': spec['repo'], 'revision': spec['revision'], 'files_verified': len(spec['files']),
            'manifest_sha256': hashlib.sha256(manifest.read_bytes()).hexdigest()}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('models_root', type=Path)
    try:
        print(json.dumps(verify(parser.parse_args().models_root), indent=2))
    except (OSError, ValueError) as error:
        parser.exit(1, f'{error}\n')
