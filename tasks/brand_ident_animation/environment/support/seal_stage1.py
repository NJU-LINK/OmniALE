"""Generate and verify an organizer-owned receipt for the stage-one handoff."""
import argparse
import hashlib
import json
from pathlib import Path


def snapshot(directory):
    if not directory.is_dir() or directory.is_symlink():
        raise ValueError('Expected a regular stage-one directory')
    files={}
    for path in sorted(directory.rglob('*')):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise ValueError('Stage-one delivery has an unsupported entry')
        if path.is_file():
            with path.open('rb') as stream:
                files[path.relative_to(directory).as_posix()]=hashlib.file_digest(stream,'sha256').hexdigest()
    minimum={'reconstruction.mp4','render.py','edit_map.json','README.md',
             'diagnostics/deer_alpha.mp4','diagnostics/deer_checker.mp4'}
    if not minimum<=files.keys() or not any(key.startswith('project/') for key in files):
        raise ValueError('Stage-one delivery is incomplete')
    return dict(task_id='brand_ident_animation',stage=1,files=files)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory',type=Path)
    parser.add_argument('receipt',type=Path)
    args=parser.parse_args()
    if args.receipt.resolve().is_relative_to(args.directory.resolve()):
        parser.error('Keep the receipt outside the submission')
    with args.receipt.open('x',encoding='utf-8') as stream:
        json.dump(snapshot(args.directory),stream,indent=2)
        stream.write('\n')
