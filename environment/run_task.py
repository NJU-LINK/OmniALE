"""Build the Docker command for a staged task and optionally run it on the GPU host."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time
import tomllib
import uuid

from check_tts_model import verify as verify_narration_model
from harnesses import (
    DEFAULT_TASK_PROMPT,
    HARNESS_CHOICES,
    build_harness_command,
    load_pi_recipes,
    resolve_harness,
    resolve_pi_recipe,
)
from material_boundary import check_agent_file, check_agent_tree

WALL_TIME_LIMIT = 18000
MODEL_CATALOG = Path(__file__).resolve().with_name('MODEL_CATALOG.md')
IMAGES = {'unified': 'omniale:v1.0', 'base': 'omniale:v1.0', 'blender': 'omniale:v1.0'}
NARRATION_TASKS = {'trapped_commentary_editing', 'scarlet_street_paired_shot_editing'}


def load_task_config(task, instruction=None):
    """Load task.toml next to instruction.md or under tasks/<task>/task.toml."""
    candidates = []
    if instruction is not None:
        candidates.append(Path(instruction).resolve(strict=True).parent / 'task.toml')
    repo_task_toml = Path(__file__).resolve().parents[1] / 'tasks' / task / 'task.toml'
    if repo_task_toml not in candidates:
        candidates.append(repo_task_toml)
    for candidate in candidates:
        if not candidate.is_file():
            continue
        with candidate.open('rb') as stream:
            cfg = tomllib.load(stream)
        if 'task_id' in cfg and cfg['task_id'] != task:
            continue
        return cfg, candidate
    return {}, None


def checked_path(path, kind):
    path = Path(path).resolve(strict=True)
    if ',' in str(path) or '\n' in str(path) or not (path.is_dir() if kind == 'directory' else path.is_file()):
        raise ValueError(f'Invalid {kind}: {path}')
    return path


def mount(path, destination, read_only=True):
    # Apply the boundary to optional harness, browser and home mounts as well.
    repo = MODEL_CATALOG.parents[1]
    blocked = {'tests', 'ground_truth', 'evaluation', 'host-only', 'trajectories', '.git', 'solution'}
    if (repo.is_relative_to(path) or blocked.intersection(part.lower() for part in path.parts)
            or path.is_relative_to(repo / 'host') or path.is_relative_to(repo / 'docs')
            or (path.is_dir() and (path.name.lower() == 'tasks' or (path / 'tasks').is_dir()
                                   or any((path / name).exists() for name in blocked)
                                   or any(path.glob('omniale-*.tar*'))))):
        raise ValueError(f'Host-only path cannot be mounted for the agent: {path}')
    return ['--mount', f'type=bind,src={path},dst={destination}' + (',readonly' if read_only else '')]


def check_published_materials(task, base):
    manifest = MODEL_CATALOG.parents[1] / 'tasks' / task / 'materials.json'
    if not manifest.is_file():
        raise ValueError(f'Unknown published task: {task}')
    entries = json.loads(manifest.read_bytes())['files']
    expected = {entry['path']: entry['sha256'] for entry in entries}
    present = {p.relative_to(base).as_posix() for p in base.rglob('*') if p.is_file()}
    required = {r['path'] for r in entries if r.get('release_phase', 1) == 1}
    if not required <= present <= expected.keys():
        raise ValueError(f'Materials differ from the manifest for {task}')
    for name in present:
        with (base / name).open('rb') as f:
            if hashlib.file_digest(f, 'sha256').hexdigest() != expected[name]:
                raise ValueError(f'Wrong material: {name}')


def redacted_argv(argv):
    result = list(argv)
    for i, value in enumerate(argv[:-1]):
        if value in ('--env', '-e'):
            result[i + 1] = argv[i + 1].split('=', 1)[0] + '=<redacted>'
    return result


def parse_env_pairs(pairs):
    parsed = {}
    for item in pairs or []:
        if '=' not in item or not item.split('=', 1)[0]:
            raise ValueError(f'Invalid --env entry (expected KEY=VALUE)')
        key, value = item.split('=', 1)
        parsed[key] = value
    return parsed


def task_tool_entrypoint(task_id, command):
    """Select the FFmpeg build needed for MammAlps iPCM audio."""
    if task_id not in {'camera_trap_event_audit', 'waterhole_camera_trap_audit'}:
        return command
    return [
        'sh', '-ec', 'export PATH="/opt/omniale/ffmpeg-7.1.1/bin:$PATH"; exec "$@"',
        '--', *command,
    ]


def container_command(
    task,
    instruction,
    materials,
    models,
    work,
    output,
    environment,
    profile,
    command,
    gpu_device=None,
    chrome_dir=None,
    desktop=False,
    image_id=None,
    docker_network=None,
    harness_bin=None,
    harness_dir=None,
    agent_home=None,
    env_vars=None,
    env_files=None,
    cpus=None,
    memory=None,
    harness_binary_name='agent',
    pi_recipe_dir=None,
    pi_examples_dir=None,
    pi_tools_dir=None,
    pi_models_json=None,
):
    if not re.fullmatch(r'[a-z0-9_-]+', task):
        raise ValueError('Expected a valid task ID from tasks.json')
    if harness_bin is not None and harness_dir is not None:
        raise ValueError('Use either --harness-bin or --harness-dir, not both')
    dir_specs = [
        ('materials', materials, '/workspace/materials', True),
        ('models', models, '/models', True),
        ('work', work, '/workspace/work', False),
        ('output', output, '/workspace/output', False),
    ]
    if agent_home is not None:
        dir_specs.append(('agent_home', agent_home, '/home/omniale', False))

    resolved_dirs = []
    for label, raw_path, _, _ in dir_specs:
        d = checked_path(raw_path, 'directory')
        for other_label, other in resolved_dirs:
            if d.is_relative_to(other) or other.is_relative_to(d):
                raise ValueError(
                    f'Directories must not overlap ({label}={d}, {other_label}={other})'
                )
        resolved_dirs.append((label, d))

    for (label, base), (_, _, destination, read_only) in zip(resolved_dirs, dir_specs):
        if label == 'models':
            continue
        if label == 'materials':
            check_agent_tree(base)
            check_agent_file(checked_path(instruction, 'file'), 'instruction.md')
            for item in base.rglob('*'):
                if item.is_symlink() or item.name.lower() in ('.git', '.env', 'tests', 'ground_truth', 'private', 'evaluator', 'evaluation', 'host-only', 'trajectories'):
                    raise ValueError(f'Unreviewed path in agent materials: {item.relative_to(base)}')
            check_published_materials(task, base)
        elif label in ('work', 'output') and any(base.iterdir()):
            raise ValueError(f'Start a fresh run with an empty {label} directory: {base}')

    if gpu_device is not None and not re.fullmatch(r'[0-9]+|GPU-[0-9a-fA-F-]+', gpu_device):
        raise ValueError('Expected one NVIDIA GPU index or UUID')
    gpu_selector = f'device={gpu_device}' if gpu_device is not None else 'all'
    name = f'omniale-{task[:42]}-{uuid.uuid4().hex[:8]}'
    args = ['docker', 'run', '--init', '--rm', '--name', name, '--gpus', gpu_selector, '--shm-size', '1g',
            '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges', '--workdir', '/workspace/work']
    if cpus is not None:
        args.extend([f'--cpus={cpus}'])
    if memory is not None:
        args.extend([f'--memory={memory}'])
    if docker_network is not None:
        args.extend(['--network', docker_network])

    for (_, base), (_, _, destination, read_only) in zip(resolved_dirs, dir_specs):
        args.extend(mount(base, destination, read_only))
    args.extend(mount(checked_path(instruction, 'file'), '/workspace/instruction.md'))
    args.extend(mount(checked_path(environment, 'file'), '/workspace/ENVIRONMENT.md'))
    args.extend(mount(checked_path(MODEL_CATALOG, 'file'), '/workspace/MODEL_CATALOG.md'))

    if agent_home is not None:
        args.extend(['-e', 'HOME=/home/omniale'])

    if chrome_dir is not None:
        chrome_dir = checked_path(chrome_dir, 'directory')
        chrome = checked_path(chrome_dir / 'chrome', 'file')
        if chrome.parent != chrome_dir:
            raise ValueError('The Chrome executable must be inside its mounted directory')
        args.extend(mount(chrome_dir, '/opt/omniale/media-browser'))
        args.extend(['-e', 'OMNIALE_CHROME_PATH=/opt/omniale/media-browser/chrome'])

    if harness_bin is not None:
        hbin = checked_path(harness_bin, 'file')
        args.extend(mount(hbin, f'/opt/omniale/harness/{harness_binary_name}', read_only=True))
    elif harness_dir is not None:
        hdir = checked_path(harness_dir, 'directory')
        args.extend(mount(hdir, '/opt/omniale/harness', read_only=True))

    if pi_recipe_dir is not None:
        rdir = checked_path(pi_recipe_dir, 'directory')
        args.extend(mount(rdir, '/opt/omniale/pi-recipe', read_only=True))
    if pi_examples_dir is not None:
        edir = checked_path(pi_examples_dir, 'directory')
        args.extend(mount(edir, '/opt/omniale/examples', read_only=True))
    if pi_tools_dir is not None:
        tdir = checked_path(pi_tools_dir, 'directory')
        args.extend(mount(tdir, '/opt/omniale/tools', read_only=True))
    if pi_models_json is not None:
        mfile = checked_path(pi_models_json, 'file')
        args.extend(mount(mfile, '/home/omniale/.pi/agent/models.json', read_only=True))

    for ef in env_files or []:
        args.extend(['--env-file', str(checked_path(ef, 'file'))])
    for key, val in (env_vars or {}).items():
        args.extend(['-e', f'{key}={val}'])

    use_desktop = bool(desktop or profile == 'blender')
    if use_desktop:
        args.extend(['--tmpfs', '/tmp/.X11-unix:rw,nosuid,nodev,noexec,mode=1777'])
    args.append(image_id or IMAGES[profile])
    if use_desktop:
        args.append('/opt/omniale/bin/desktop.sh')

    command = task_tool_entrypoint(task, command)
    if harness_dir is not None:
        args.extend([
            'bash', '-ec',
            'export PATH="/opt/omniale/harness/bin:/opt/omniale/harness/node_modules/.bin:/opt/omniale/harness:$PATH"; exec "$@"',
            '--',
            *command,
        ])
    else:
        args.extend(command)
    return name, args


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--task', required=True)
    for path in ('instruction', 'materials', 'models', 'work', 'output', 'environment'):
        parser.add_argument('--' + path, required=True, type=Path)
    parser.add_argument('--profile', choices=tuple(IMAGES), default='unified')
    parser.add_argument('--image', help='Locally pulled registry image pinned by repository@sha256:digest')
    parser.add_argument('--gpu-device', help='Select one NVIDIA index or UUID on a host with multiple GPUs')
    parser.add_argument('--docker-network', help='Use an existing Docker bridge network by name')
    parser.add_argument('--chrome-dir', type=Path, help='Mount a verified Linux Chrome for Testing directory')
    parser.add_argument('--desktop', action='store_true', help='Start the shared desktop before launching the agent')
    parser.add_argument('--cpus', help='Optional Docker --cpus limit (e.g. 3)')
    parser.add_argument('--memory', help='Optional Docker --memory limit (e.g. 10g)')
    parser.add_argument('--harness', choices=HARNESS_CHOICES, help='Select a built-in CLI harness instead of passing a raw command')
    parser.add_argument('--model', help='Model ID forwarded to --harness')
    parser.add_argument('--effort', help='Reasoning effort forwarded to --harness (for harnesses with an effort CLI flag)')
    parser.add_argument('--prompt', help='Task prompt override when using --harness')
    parser.add_argument('--prompt-file', type=Path, help='Read the task prompt from a file when using --harness')
    parser.add_argument('--harness-bin', type=Path, help='Mount a host CLI binary read-only to /opt/omniale/harness/<bin>')
    parser.add_argument('--harness-dir', type=Path, help='Mount a host CLI install dir read-only to /opt/omniale/harness')
    pi_recipe_names = tuple(load_pi_recipes().keys())
    parser.add_argument('--pi-recipe', choices=pi_recipe_names or None, help='Pi extension recipe from environment/pi/recipes.json (requires --harness pi)')
    parser.add_argument('--pi-provider', help='Pi model provider forwarded as --provider (requires --harness pi)')
    parser.add_argument('--pi-models-json', type=Path, help='Mount a host Pi models.json read-only to /home/omniale/.pi/agent/models.json (requires --harness pi)')
    parser.add_argument('--agent-home', type=Path, help='Mount a writable host directory to /home/omniale')
    parser.add_argument('--env', action='append', default=[], help='Pass KEY=VALUE to the container (repeatable)')
    parser.add_argument('--env-file', action='append', default=[], type=Path, help='Pass --env-file PATH to Docker (repeatable)')
    parser.add_argument('--run-log', required=True, type=Path)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('command', nargs=argparse.REMAINDER)
    args = parser.parse_args()

    trailing = args.command[1:] if args.command[:1] == ['--'] else args.command
    if args.prompt is not None and args.prompt_file is not None:
        parser.error('Use either --prompt or --prompt-file, not both')
    if args.harness_bin is not None and args.harness_dir is not None:
        parser.error('Use either --harness-bin or --harness-dir, not both')

    try:
        env_vars = parse_env_pairs(args.env)
    except ValueError as exc:
        parser.error(str(exc))

    harness_spec = None
    pi_recipe_info = None
    if args.harness is not None:
        harness_spec = resolve_harness(args.harness)
        if harness_spec['canonical'] != 'pi' and any(
            v is not None for v in (args.pi_recipe, args.pi_provider, args.pi_models_json)
        ):
            parser.error('--pi-recipe, --pi-provider, and --pi-models-json require --harness pi')
        pi_extension = None
        if harness_spec['canonical'] == 'pi' and args.pi_recipe is not None:
            try:
                pi_recipe_info = resolve_pi_recipe(args.pi_recipe)
            except ValueError as exc:
                parser.error(str(exc))
            if pi_recipe_info['extension_file'] is not None:
                pi_extension = f"/opt/omniale/pi-recipe/{pi_recipe_info['extension_file']}"
        prompt_text = (
            args.prompt_file.read_text(encoding='utf-8')
            if args.prompt_file is not None
            else (args.prompt if args.prompt is not None else DEFAULT_TASK_PROMPT)
        )
        for k, v in harness_spec['default_env'].items():
            if k == 'CODEX_HOME' and args.agent_home is None:
                continue
            env_vars.setdefault(k, v)
        cli_bin = (
            f"/opt/omniale/harness/{harness_spec['binary']}"
            if args.harness_bin is not None
            else harness_spec['binary']
        )
        command = build_harness_command(
            args.harness,
            cli_bin=cli_bin,
            prompt=prompt_text,
            model=args.model,
            effort=args.effort,
            extra_args=trailing,
            provider=args.pi_provider,
            pi_extension=pi_extension,
        )
    else:
        if any(
            v is not None
            for v in (args.model, args.effort, args.prompt, args.prompt_file,
                      args.pi_recipe, args.pi_provider, args.pi_models_json)
        ):
            parser.error('--model, --effort, --prompt, --prompt-file, and --pi-* require --harness')
        command = trailing
        if not command:
            parser.error('Provide either --harness <name> or an explicit container command after --')

    if args.image and not re.fullmatch(r'[a-z0-9][a-z0-9./:_-]*@sha256:[0-9a-f]{64}', args.image):
        parser.error('--image must be a named registry image pinned by SHA-256')
    task_cfg, _ = load_task_config(args.task, args.instruction)
    requires_gui = task_cfg.get('requires_gui', False)
    if type(requires_gui) is not bool:
        parser.error('task.toml requires_gui must be true or false')
    use_desktop = bool(args.desktop or args.profile == 'blender' or requires_gui)
    task_image = task_cfg.get('docker_image')
    if task_image is not None:
        if type(task_image) is not str or not task_image.strip():
            parser.error('task.toml docker_image must be a non-empty string')
        task_image = task_image.strip()
    wall_time_limit = task_cfg.get('wall_time_limit_sec', WALL_TIME_LIMIT)
    if type(wall_time_limit) is not int or wall_time_limit <= 0:
        parser.error('task.toml wall_time_limit_sec must be a positive integer')
    image_ref = args.image or task_image or IMAGES[args.profile]
    bin_name = harness_spec['binary'] if harness_spec else 'agent'

    effective_environment = (
        pi_recipe_info['environment_doc']
        if (pi_recipe_info and pi_recipe_info.get('environment_doc') is not None)
        else args.environment
    )

    def make_command(gpu_device, image_id=None):
        return container_command(
            args.task, args.instruction, args.materials, args.models, args.work,
            args.output, effective_environment, args.profile, command, gpu_device,
            args.chrome_dir, use_desktop, image_id, args.docker_network,
            harness_bin=args.harness_bin, harness_dir=args.harness_dir,
            agent_home=args.agent_home, env_vars=env_vars, env_files=args.env_file,
            cpus=args.cpus, memory=args.memory, harness_binary_name=bin_name,
            pi_recipe_dir=pi_recipe_info['extension_dir'] if pi_recipe_info else None,
            pi_examples_dir=pi_recipe_info.get('examples_dir') if pi_recipe_info else None,
            pi_tools_dir=pi_recipe_info.get('tools_dir') if pi_recipe_info else None,
            pi_models_json=args.pi_models_json,
        )

    name, docker_command = make_command(args.gpu_device, image_ref)
    report = {'task_id': args.task, 'container': name, 'image': image_ref,
              'wall_time_limit_sec': wall_time_limit, 'requires_gui': requires_gui,
              'desktop': use_desktop, 'docker_network': args.docker_network or 'bridge'}
    if harness_spec is not None:
        report['harness'] = harness_spec['canonical']
    if pi_recipe_info is not None:
        report['pi_recipe'] = pi_recipe_info['name']
        if pi_recipe_info['extension_sha256'] is not None:
            report['pi_extension_sha256'] = pi_recipe_info['extension_sha256']
        if pi_recipe_info.get('environment_doc') is not None:
            report['pi_environment_doc'] = str(pi_recipe_info['environment_doc'])
        if pi_recipe_info.get('examples_dir') is not None:
            report['pi_examples_mounted'] = True
        if pi_recipe_info.get('tools_dir') is not None:
            report['pi_tools_mounted'] = True
    if args.pi_provider is not None:
        report['pi_provider'] = args.pi_provider
    if args.model is not None:
        report['model'] = args.model
    if args.effort is not None:
        report['effort'] = args.effort
    if args.cpus is not None:
        report['cpus'] = args.cpus
    if args.memory is not None:
        report['memory'] = args.memory
    if env_vars:
        report['env_keys'] = sorted(env_vars.keys())
    if args.env_file:
        report['env_files'] = [str(p) for p in args.env_file]

    if not args.execute:
        print(json.dumps({**report, 'docker_argv': redacted_argv(docker_command), 'status': 'dry_run'}, indent=2))
        return 0
    if os.name != 'posix':
        parser.error('Execute the container on the Linux server')
    if args.docker_network is not None:
        driver = subprocess.check_output(
            ['docker', 'network', 'inspect', '--format={{.Driver}}', '--', args.docker_network],
            text=True, timeout=15
        ).strip()
        if driver != 'bridge':
            parser.error('--docker-network must select a bridge network')
    if args.task in NARRATION_TASKS:
        try:
            report['narration_model'] = verify_narration_model(args.models)
        except (ValueError, OSError) as exc:
            parser.error(str(exc))
    gpu_query = ['nvidia-smi', '--query-gpu=uuid,name,memory.total,driver_version',
                 '--format=csv,noheader,nounits']
    if args.gpu_device is not None:
        gpu_query.extend(['-i', args.gpu_device])
    inventory = subprocess.check_output(gpu_query, text=True, timeout=15).splitlines()
    if len(inventory) != 1:
        parser.error('Select one assigned GPU with --gpu-device on this host')
    gpu_identity, gpu_name, vram, driver = (field.strip() for field in inventory[0].split(','))
    report.update(gpu_uuid=gpu_identity, gpu_name=gpu_name, gpu_vram_mib=int(vram),
                  gpu_driver=driver, available_host_cpu_count=len(os.sched_getaffinity(0)))
    image = json.loads(subprocess.check_output(
        ['docker', 'image', 'inspect', image_ref], text=True, timeout=15
    ))[0]
    report.update(image_id=image['Id'], registry_digests=image.get('RepoDigests') or [])
    writable_mounts = [
        (args.work.resolve(), '/workspace/work'),
        (args.output.resolve(), '/workspace/output'),
    ]
    if args.agent_home is not None:
        writable_mounts.append((args.agent_home.resolve(), '/home/omniale'))
    probe_cmd = ['docker', 'run', '--rm', '--network', 'none', '--cap-drop', 'ALL',
                 '--security-opt', 'no-new-privileges']
    for host_dir, dst in writable_mounts:
        probe_cmd.extend(mount(host_dir, dst, read_only=False))
    probe_targets = ' '.join(dst for _, dst in writable_mounts)
    probe_cmd.extend([
        report['image_id'], 'sh', '-ec',
        f'for d in {probe_targets}; do f="$d/.omniale_write_probe_$$"; : > "$f" && rm -f "$f"; done',
    ])
    probe = subprocess.run(probe_cmd, capture_output=True, text=True, timeout=30)
    if probe.returncode != 0:
        dirs = ' '.join(f'"{d}"' for d, _ in writable_mounts)
        parser.error(
            'Writable mount is not writable by the container user omniale (UID 10001). '
            f'Grant write access before running (e.g. `chmod 0777 {dirs}` or `setfacl -m u:10001:rwx {dirs}`). '
            f'Probe stderr: {probe.stderr.strip()}'
        )
    name, docker_command = make_command(gpu_identity, report['image_id'])
    report['container'] = name
    start = time.monotonic()
    with args.run_log.open('x', encoding='utf-8') as stream:
        try:
            run = subprocess.run(docker_command, timeout=wall_time_limit)
            report.update(exit_code=run.returncode, status='finished' if run.returncode == 0 else 'container_failed')
        except subprocess.TimeoutExpired:
            report.update(exit_code=124, status='wall_time_limit')
        except KeyboardInterrupt:
            report.update(exit_code=130, status='interrupted')
        finally:
            report['elapsed_seconds'] = round(time.monotonic() - start, 3)
            try:
                subprocess.run(['docker', 'rm', '-f', name], timeout=15, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            finally:
                stream.write(json.dumps(report, indent=2) + '\n')
    return report['exit_code']


if __name__ == '__main__':
    raise SystemExit(main())
