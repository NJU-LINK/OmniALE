"""Check the release and optionally all installed task dependencies. No model calls."""
import argparse
import hashlib
import json
from pathlib import Path
import tomllib

ROOT = Path(__file__).resolve().parents[1]


def check(path, digest):
    if not path.resolve().is_relative_to(ROOT) or path.is_symlink() or not path.is_file():
        raise ValueError(f'Missing or invalid file: {path}')
    with path.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != digest:
            raise ValueError(f'Checksum mismatch: {path}')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--installed', action='store_true', help='Require the evaluator installation as well.')
    options = p.parse_args()
    index = json.loads((ROOT / 'tasks.json').read_bytes())
    tasks = {item['id'] for item in index}
    if len(index) != 88 or len(tasks) != 88:
        raise ValueError('Expected 88 unique tasks')
    for line in (ROOT / 'RELEASE.sha256').read_text(encoding='utf8').splitlines():
        digest, file = line.split('  ', 1)
        check(ROOT / file, digest)
    assets = json.loads((ROOT / 'assets.json').read_bytes())
    external = {r['path']: r['sha256'] for r in assets['inputs']['members']}
    reg_path = ROOT / 'docs/external_sources_registry.json'
    link_only_external = {}
    if reg_path.is_file():
        reg = json.loads(reg_path.read_bytes())
        for t_entry in reg.get('tasks', []):
            for f_entry in t_entry.get('files', []):
                link_only_external[f"materials/{f_entry['public_id']}/{f_entry['file_path']}"] = f_entry['sha256']
    refs = {}
    covered = set()
    for key in ('ground_truth', 'evaluator'):
        for r in assets[key]['members']:
            name = r['path']
            kind, task, relative = name.split('/', 2)
            if kind not in {'tasks', 'evaluation', 'host-only'} or task not in tasks or name in refs:
                raise ValueError(f'Unexpected scoring reference: {name}')
            refs[name] = r['sha256']
            if key == 'ground_truth' or relative.startswith('ground_truth/'):
                covered.add(task)
            if kind == 'host-only':
                if task == 'heavy_mech_animation_and_foley':
                    name = f'tasks/{task}/tests/{relative}'
                elif task == 'selective_av_privacy_redaction':
                    name = f'evaluation/{task}/{relative}'
                else:
                    continue
            if options.installed or (ROOT / name).exists():
                check(ROOT / name, r['sha256'])
    # Distinguish complete bundled GT (82), partial bundled GT (3), external-only GT (2), and assertion-graded (1).
    assertion_tasks = set()
    web = 'screencast_guided_web_editing'
    tools = ROOT / 'evaluation' / web / 'tools'
    if all((tools / file).is_file() for file in ('evaluate.py', 'evaluate_omni2web_det.py', 'evaluate_omni2web_v5.py')):
        assertion_tasks.add(web)
    partial_gt_tasks = {
        t for t in (
            'show_jumping_previs_sync',
            'chroma_key_and_dialogue_separation',
            'badminton_rally_analysis',
        )
        if t in tasks
    }
    external_gt_tasks = {
        t for t in (
            'community_sign_language_dubbing',
            'school_and_service_sign_dubbing',
        )
        if t in tasks
    }
    complete_gt_tasks = covered - partial_gt_tasks
    accounted = complete_gt_tasks | partial_gt_tasks | assertion_tasks | external_gt_tasks
    if accounted != tasks:
        raise ValueError(f'Missing ground truth accounting: {sorted(tasks - accounted)}')
    mech = 'heavy_mech_animation_and_foley'
    freeze = json.loads((ROOT / 'tasks' / mech / 'tests/GT_FREEZE.json').read_bytes())
    for row in freeze['files']:
        if refs.get(f"host-only/{mech}/ground_truth/{row['path']}") != row['sha256']:
            raise ValueError(f"Unverified animation reference: {row['path']}")
    quintet = 'quintet_score_reconstruction'
    freeze = json.loads((ROOT / 'tasks' / quintet / 'tests/GT_FREEZE.json').read_bytes())
    if refs.get(f'evaluation/{quintet}/events.json') != freeze['events_sha256']:
        raise ValueError('Unverified quintet events')
    inputs = 0
    external_link_only_inputs = 0
    for item in index:
        task = item['id']
        root = ROOT / 'tasks' / task
        conf = tomllib.loads((root / 'task.toml').read_text(encoding='utf-8'))
        files = json.loads((root / 'materials.json').read_bytes())
        if conf['task_id'] != task or files['task_id'] != task:
            raise ValueError(f'Task identity mismatch: {task}')
        link_only_pkg_paths = set()
        for row in files['files']:
            inputs += 1
            if row['source'] == 'repository':
                check(root / 'environment/materials' / row['path'], row['sha256'])
            else:
                name = 'materials/' + task + '/' + row['path']
                if external.get(name) != row['sha256'] and link_only_external.get(name) != row['sha256']:
                    raise ValueError(f'Input not pinned in the asset index or external registry: {name}')
                pkg_rel = row.get('package_path', 'environment/materials/' + row['path'])
                if name not in external:
                    external_link_only_inputs += 1
                    link_only_pkg_paths.add(pkg_rel)
                dest = root / pkg_rel
                if (options.installed and name in external) or dest.exists():
                    check(dest, row['sha256'])
        receipt = root / 'PACKAGE_RECEIPT.json'
        if receipt.is_file():
            for r in json.loads(receipt.read_bytes())['files']:
                rel_p = r['path']
                name = f"tasks/{task}/{rel_p}"
                if name in refs and refs[name] != r['sha256']:
                    raise ValueError(f'Archive and package disagree: {name}')
                # Uniformly skip non-bundled link-only inputs & excluded GT references unless present on disk.
                if rel_p in link_only_pkg_paths and not (root / rel_p).exists():
                    continue
                if options.installed or (r.get('storage') != 'host_archive' and name not in refs):
                    if not (root / rel_p).exists() and (
                        rel_p.startswith('tests/ground_truth/')
                        or rel_p.startswith('tests/heldout/')
                        or name not in refs and r.get('storage') == 'host_archive'
                    ):
                        continue
                    check(root / rel_p, r['sha256'])
    bundled_or_repo = inputs - external_link_only_inputs
    print(
        f'OK: {len(index)} tasks, {inputs} input bindings ({bundled_or_repo} bundled/repo, {external_link_only_inputs} external link-only), '
        f'{len(complete_gt_tasks)} complete-GT + {len(partial_gt_tasks)} partial-GT + {len(external_gt_tasks)} external-GT + {len(assertion_tasks)} assertion-graded tasks '
        f'({len(refs)} host references); installed files required: {options.installed}'
    )


if __name__ == '__main__':
    main()
