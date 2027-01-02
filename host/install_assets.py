"""Install hash-pinned task inputs and optional host-only evaluator files."""
import argparse
import json
from pathlib import Path
import shutil
import tempfile
import sys
from archive_utils import extract_archive, matches, safe_destination

ROOT = Path(__file__).resolve().parents[1]
PARTIAL_GT_TASKS = {
    'show_jumping_previs_sync',
    'chroma_key_and_dialogue_separation',
    'badminton_rally_analysis',
}
EXTERNAL_GT_TASKS = {
    'community_sign_language_dubbing',
    'school_and_service_sign_dubbing',
}


def install(source, target, entry):
    if matches(target, entry):
        return
    if target.exists() or target.is_symlink():
        raise ValueError(f'Refusing to overwrite a different local file: {target}')
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        staged = Path(tmp) / 'file'
        shutil.copyfile(source, staged)
        if not matches(staged, entry):
            raise ValueError(f'Unexpected asset bytes: {source}')
        staged.rename(target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archives', type=Path, required=True)
    parser.add_argument('--cache', type=Path, required=True)
    parser.add_argument('--task', action='append', help='Repeat for a subset. Default: all tasks.')
    parser.add_argument('--allow-incomplete', action='store_true', help='Exit 0 even when explicitly requested --task items lack excluded external inputs or GT.')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--evaluator', action='store_true', help='Also install host-only assets and local evaluator inputs.')
    mode.add_argument('--references-only', action='store_true', help='Install scoring references without agent inputs.')
    args = parser.parse_args()
    cache = args.cache.resolve()
    if cache.is_relative_to(ROOT):
        parser.error('Use a cache outside the repository.')
    catalog = json.loads((ROOT / 'assets.json').read_bytes())
    valid = {row['id'] for row in json.loads((ROOT / 'tasks.json').read_bytes())}
    selected = set(args.task or valid)
    if not selected <= valid:
        parser.error(f'Unknown task IDs: {sorted(selected - valid)}')
    cache.mkdir(parents=True, exist_ok=True)
    keys = [] if args.references_only else ['inputs']
    if args.evaluator or args.references_only:
        keys.extend(('ground_truth', 'evaluator'))
    for key in keys:
        bundle = catalog[key]
        expected = {row['path']: row for row in bundle['members'] if row['path'].split('/')[1] in selected}
        if not expected:
            continue
        archive = args.archives / bundle['file']
        extract_archive(archive, bundle, cache, expected)
        for path, meta in expected.items():
            source = safe_destination(cache, path)
            if not matches(source, meta):
                raise ValueError(f'Missing or damaged member: {path}')
            if path.startswith(('tasks/', 'evaluation/')):
                install(source, safe_destination(ROOT, path), meta)
            elif path.startswith('host-only/heavy_mech_animation_and_foley/'):
                install(source, safe_destination(ROOT / 'tasks/heavy_mech_animation_and_foley/tests', path.split('/', 2)[2]), meta)
            elif path.startswith('host-only/selective_av_privacy_redaction/'):
                install(source, safe_destination(ROOT / 'evaluation/selective_av_privacy_redaction', path.split('/', 2)[2]), meta)
        print(f'{key}: {len(expected)} verified files')
    incomplete_input_tasks = []
    skipped_external = 0
    if not args.references_only:
        bundled_inputs = {row['path'] for row in catalog['inputs']['members']}
        for task in sorted(selected):
            folder = ROOT / 'tasks' / task
            task_missing = 0
            for row in json.loads((folder / 'materials.json').read_bytes())['files']:
                if row['source'] == 'repository':
                    continue
                rel_key = 'materials/' + task + '/' + row['path']
                origin = safe_destination(cache, rel_key)
                if rel_key not in bundled_inputs and not origin.is_file():
                    skipped_external += 1
                    task_missing += 1
                    continue
                if args.evaluator:
                    target = safe_destination(folder, row.get('package_path', 'environment/materials/' + row['path']))
                    if 'bytes' not in row:
                        row['bytes'] = origin.stat().st_size
                    install(origin, target, row)
            if task_missing:
                incomplete_input_tasks.append((task, task_missing))

    partial_gt_sel = sorted(selected & PARTIAL_GT_TASKS) if (args.evaluator or args.references_only) else []
    external_gt_sel = sorted(selected & EXTERNAL_GT_TASKS) if (args.evaluator or args.references_only) else []
    incomplete_union = {t for t, _ in incomplete_input_tasks} | set(partial_gt_sel) | set(external_gt_sel)

    if incomplete_input_tasks:
        print(
            f'Note: {skipped_external} link-only external input file(s) across {len(incomplete_input_tasks)} task(s) '
            f'are excluded from the HF archive; see docs/EXTERNAL_MEDIA_GUIDE.md.'
        )
    if partial_gt_sel or external_gt_sel:
        print(
            f'Note: host references are partial for {len(partial_gt_sel)} task(s) and external-only for '
            f'{len(external_gt_sel)} task(s); see docs/EXTERNAL_MEDIA_GUIDE.md.'
        )

    ready_count = len(selected) - len(incomplete_union)
    if incomplete_union:
        print(
            f'Ready (complete bundled assets): {ready_count} tasks; '
            f'incomplete (external upstream assets required): {len(incomplete_union)} tasks'
        )
        if args.task and not args.allow_incomplete:
            sys.exit(2)
    else:
        print(f'Ready: {len(selected)} tasks')


if __name__ == '__main__':
    main()
