"""Stage a standalone read-only candidate materials tree for a task package."""
import argparse
from hashlib import file_digest
import json
from pathlib import Path, PurePosixPath
import shutil
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'environment'))
from material_boundary import check_agent_tree


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def direct_file(root, name):
    relative = PurePosixPath(name)
    if relative.is_absolute() or '..' in relative.parts or '\\' in name or ':' in name:
        raise ValueError(f'Invalid material path {name}')
    path = root / relative
    if path.resolve(strict=True) != path or not path.is_file():
        raise ValueError(f'Expected a direct material file for {name}')
    return path


def resolve_source(task, bundled, cache, name, entry):
    """Resolve a material entry when 'source' is explicit or omitted."""
    relative = PurePosixPath(name)
    if relative.is_absolute() or '..' in relative.parts or '\\' in name or ':' in name:
        raise ValueError(f'Invalid material path {name}')
    if entry.get('source') == 'repository' or (bundled / relative).is_file():
        return direct_file(bundled, name)
    if cache is not None:
        if (cache / relative).is_file():
            return direct_file(cache, name)
        package_path = entry.get('package_path')
        if package_path:
            return direct_file(cache, package_path)
    if entry.get('source'):
        raise ValueError(f'Input missing from the task cache: {name}')
    excluded = {'.git', '.env', 'tests', 'solution', 'evaluation', 'ground_truth', 'private', 'evaluator', 'licenses', 'environment'}
    if (relative.parts and relative.parts[0].lower() not in excluded
            and name not in {'task.toml', 'materials.json', 'instruction.md'}
            and (task / relative).exists()):
        return direct_file(task, name)
    if cache is None:
        raise ValueError('Provide the authorized cache for external media.')
    raise ValueError(f'Expected a direct material file for {name}')


def stage(task, destination, cache=None, additional=None, phase=1):
    task = task.resolve(strict=True)
    destination = destination.resolve()
    if destination.exists() or destination.is_relative_to(task) or task.is_relative_to(destination):
        raise ValueError('Use a new materials directory outside the task package.')
    bundled = task / 'environment/materials'
    manifest = read(task / 'materials.json')
    records = {row['path']: row for row in manifest['files']}
    single_stage = manifest.get('delivery_phases') == 1
    if additional:
        for entry in read(additional):
            name = entry['path']
            if single_stage and task.name in {'adr_take_selection', 'action_scene_foley', 'nature_scene_foley'} and name in {'revision.md', 'input/picture_v2.mp4'}:
                continue  # Ignore obsolete revision assets in legacy cache inventories.
            # A legacy inventory may repeat a now-pinned cache entry. Never let
            # it replace a bundled file, change a digest or publish a phase early.
            pinned = records.get(name)
            if (pinned and pinned.get('source') == 'authorized-cache'
                    and pinned.get('sha256') and entry.get('sha256') == pinned['sha256']
                    and entry.get('bytes', pinned.get('bytes')) == pinned.get('bytes')
                    and entry.get('release_phase', 1) == pinned.get('release_phase', 1)):
                continue
            if not name or name in records:
                raise ValueError(f'Material path already registered: {name}')
            if not single_stage and task.name == 'singing_voice_reconstruction' and name.startswith('stage2/') and entry.get('release_phase') != 2:
                raise ValueError(f'Stage-two footage requires a stage-two release: {name}')
            if task.name == 'object_sound_event_detection' and name.startswith('input/') and not name.startswith(('input/A/', 'input/B/')):
                raise ValueError('Held-out inputs belong in the verifier.')
            if not single_stage and task.name in {'adr_take_selection', 'action_scene_foley', 'nature_scene_foley'} and name in {'revision.md', 'input/picture_v2.mp4'} and entry.get('release_phase') != 2:
                raise ValueError(f'Revision material requires a stage-two release: {name}')
            records[name] = {**entry, 'source': 'authorized-cache'}
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.materials-', dir=destination.parent) as scratch:
        ready = Path(scratch) / 'ready'
        ready.mkdir()
        for name, entry in sorted(records.items()):
            if entry.get('release_phase', 1) > (2 if single_stage else phase):
                continue
            # The first distribution of 02 omitted the four unmarked reference frames.
            if (task.name == 'object_sound_event_detection' and 'recover_from_frame' in entry
                    and cache is not None and not (cache / name).exists()):
                sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'evaluation'))
                from object_frame_extractor import recover_frame
                video = f'input/{PurePosixPath(name).parts[1]}/scene.mp4'
                recover_frame(direct_file(cache, video), ready / name, entry, records[video])
                continue
            source = resolve_source(task, bundled, cache, name, entry)
            target = ready / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            with target.open('rb') as stream:
                checksum = file_digest(stream, 'sha256').hexdigest()
            if checksum != entry['sha256'] or (entry.get('bytes') is not None and target.stat().st_size != entry['bytes']):
                raise ValueError(f'Material checksum or length mismatch: {name}')
        check_agent_tree(ready)
        ready.rename(destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('task', type=Path)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--cache', type=Path, help='Authorized candidate media with the manifest layout')
    parser.add_argument('--additional', type=Path, help='Host-approved list of remaining candidate path and sha256 records')
    parser.add_argument('--phase', choices=(1, 2), type=int, default=1)
    args = parser.parse_args()
    cache = args.cache.resolve(strict=True) if (args.cache and args.cache.exists()) else None
    stage(args.task, args.out, cache, args.additional, args.phase)


if __name__ == '__main__':
    main()
