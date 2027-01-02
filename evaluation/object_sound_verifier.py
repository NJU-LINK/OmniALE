"""Replay the sealed detector against one isolated query at a time."""
import importlib.util
from hashlib import sha256
from object_frame_extractor import recover_frame
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import tempfile

from evidence_verifier import EvidenceUnavailable, read, write


def query_source(materials, hidden, identifier):
    scene, query = identifier.split('-')
    roots = [hidden, materials] if scene.startswith('H') else [materials]
    for root in roots:
        if root is None:
            continue
        for prefix in (root / 'input', root):
            source = prefix / scene
            if (source / 'targets' / query / 'target.json').is_file():
                return source, source / 'targets' / query / 'target.json'
    raise EvidenceUnavailable(f'Missing private query media for {identifier}. Stage input/{scene} in --materials or OMNIALE_OBJECT_HOLDOUT_DIR.')


def check_result(check, root, query_id, duration):
    if any(path.is_symlink() for path in root.rglob('*')):
        raise ValueError('Linked outputs are invalid')
    result = check(root)
    data = read(root / 'events.json')
    if not result['contract_passed']:
        raise ValueError('; '.join(result.get('errors', [])[:3]) or 'Invalid query contract')
    if data['query_id'] != query_id:
        raise ValueError('Query ID differs from the current input')
    # Compare inclusive decimal boundaries at the same precision as ffprobe.
    if abs(round((data['duration_seconds'] - duration) * 1_000_000)) > 50_000:
        raise ValueError('Query duration differs by more than 50 ms')
    return data


def preflight_sources(references, materials, hidden=None, *, inventory=None, recovered=None):
    """Validate all queries before the first detector; never mutate the mounted dataset."""
    sources, missing, verified = {}, [], set()
    records = inventory or {}
    for row in references:
        identifier = row.get('query_id')
        if (not isinstance(identifier, str) or not re.fullmatch(r'(?:A|B|H[12])-Q[12]', identifier)
                or identifier in sources):
            raise EvidenceUnavailable('Invalid or duplicate packaged query ID')
        scene, query = identifier.split('-')
        try:
            source, target = query_source(materials, hidden, identifier)
            metadata = read(target)
            if not isinstance(metadata, dict) or metadata.get('query_id', identifier) != identifier:
                raise ValueError('wrong target metadata')
            assets = {'video': source / 'scene.mp4', 'audio': source / 'audio.wav', 'target': target}
            for field in ('marked_image', 'reference_image'):
                name = metadata.get(field)
                if not isinstance(name, str) or not name.strip() or Path(name).name != name:
                    raise ValueError(f'invalid {field}')
                assets[field] = target.parent / name
            if assets['marked_image'] == assets['reference_image']:
                raise ValueError('identical marked and plain paths')
            for field, path in assets.items():
                if path in verified:
                    continue
                if not path.resolve().is_relative_to(source.resolve()) or path.is_symlink():
                    raise ValueError(f'invalid path: {field}')
                key = f'input/{scene}/' + path.relative_to(source).as_posix()
                entry = records.get(key)
                if records and not scene.startswith('H') and not entry:
                    raise ValueError(f'unregistered file: {key}')
                if (field == 'reference_image' and not path.exists() and recovered is not None
                        and entry and 'recover_from_frame' in entry):
                    if metadata.get('reference_time_seconds') != entry['recover_from_frame']['seconds']:
                        raise ValueError('incorrect reference timestamp')
                    assets[field] = recovered / key
                    recover_frame(assets['video'], assets[field], entry, records[f'input/{scene}/scene.mp4'])
                    continue
                if not path.is_file() or not path.stat().st_size:
                    raise ValueError(f'missing or empty {key}')
                if entry and sha256(path.read_bytes()).hexdigest() != entry['sha256']:
                    if field == 'reference_image' and 'recover_from_frame' in entry and recovered is not None:
                        # Only a different PNG encoding of the exact registered frame is valid.
                        canonical = recovered / key
                        recover_frame(assets['video'], canonical, entry, records[f'input/{scene}/scene.mp4'])
                        if path.read_bytes() != canonical.read_bytes():
                            raise ValueError(f'checksum mismatch: {key}')
                    else:
                        raise ValueError(f'checksum mismatch: {key}')
                verified.add(path)
            sources[identifier] = source, target, assets
        except (OSError, ValueError, TypeError, KeyError) as exc:
            missing.append(f'{identifier}: {exc}')
    if missing:
        raise EvidenceUnavailable('Object-task inputs incomplete; no score was produced. ' + '; '.join(missing))
    return sources


DEFAULT_MODELS = Path('/srv/omniale-host/models')
AST_MODEL = 'MIT/ast-finetuned-audioset-10-10-0.4593'


def model_requirements(inventory):
    """Recognize assigned resources, not arbitrary host paths from a submission."""
    if isinstance(inventory, dict):
        if inventory.get('used') is False or inventory.get('enabled') is False:
            return
        for name, value in inventory.items():
            if name not in ('unused', 'available_but_unused', 'unused_models'):
                yield from model_requirements(value)
    elif isinstance(inventory, list):
        for value in inventory:
            yield from model_requirements(value)
    elif isinstance(inventory, str):
        if AST_MODEL in inventory or AST_MODEL.replace('/', '--') in inventory:
            yield 'ast'
        elif '/models/' in inventory or inventory == '/models':
            yield 'bundle'


def object_models(submission, variant):
    """Only mount the evaluator's assigned bundle. Original DSP-only runs may omit it."""
    configured = os.environ.get('OMNIALE_OBJECT_MODELS')
    root = Path(configured) if configured is not None else DEFAULT_MODELS
    needs = set() if variant else set(model_requirements(read(submission / 'models.json')))
    if not variant and configured is None and not root.exists() and not needs:
        return None
    hub = root / 'huggingface/hub'
    if not root.is_absolute() or not hub.is_dir() or not hub.resolve().is_relative_to(root.resolve()):
        raise EvidenceUnavailable('Restore the assigned /models bundle and set OMNIALE_OBJECT_MODELS to its models directory.')
    if 'ast' in needs:
        snapshots = hub / ('models--' + AST_MODEL.replace('/', '--')) / 'snapshots'
        required = ('config.json', 'preprocessor_config.json', 'model.safetensors')

        def present(path):
            return path.resolve().is_relative_to(root.resolve()) and path.is_file() and path.stat().st_size > 0

        if not any(all(present(folder / f) for f in required) for folder in snapshots.glob('*')):
            raise EvidenceUnavailable(f'Assigned snapshot incomplete: {AST_MODEL}. Restore the model bundle before replay.')
    return root.resolve()


def prepare_object(task, submission, materials, out):
    references = read(task / 'tests/ground_truth/events-reference.json')['queries']
    configured = os.environ.get('OMNIALE_OBJECT_HOLDOUT_DIR')
    hidden = Path(configured).resolve() if configured else None
    # Preflight all public and holdout files together. A missing image must not leave
    # a partially evaluated run or be mistaken for a model failure.
    expected = {f'{scene}-Q{q}' for scene in ('A', 'B', 'H1', 'H2') for q in (1, 2)}
    if len(references) != 8 or {r.get('query_id') for r in references} != expected:
        raise EvidenceUnavailable('Expected all eight registered object queries.')
    inventory = {row['path']: row for row in read(task / 'materials.json')['files']}
    recovery = out / 'recovered-frames'
    sources = preflight_sources(references, materials, hidden, inventory=inventory, recovered=recovery)
    preflight = {'queries': sorted(sources), 'recovered': [
        path.relative_to(recovery).as_posix() for path in sorted(recovery.rglob('*.png'))]}
    docker = shutil.which('docker')
    if not docker or not shutil.which('ffprobe'):
        raise EvidenceUnavailable('The object verifier needs Docker and ffprobe.')
    image = os.environ.get('OMNIALE_OBJECT_IMAGE', 'omniale:v1.0')
    variant = task.name == 'kitchen_utensil_sound_detection'
    preflight.update(image=image, command='python3 detect.py', models_mounted=False)
    try:
        model_root = object_models(submission, variant)
    except EvidenceUnavailable as exc:
        write(out / 'object-preflight.json', dict(preflight, status='pending', reason=str(exc)))
        write(out / 'engineering-gate.json', {'pass': None, 'status': 'pending', 'reason': str(exc), 'queries': []})
        raise
    preflight.update(models_mounted=model_root is not None, status='ready')
    write(out / 'object-preflight.json', preflight)
    spec = importlib.util.spec_from_file_location('object_output_contract', task / 'tests/tools/check_output.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    dev = {}
    for path in (submission / 'results').rglob('events.json'):
        try:
            qid = read(path)['query_id']
        except (OSError, ValueError, TypeError, KeyError):
            continue
        if isinstance(qid, str):
            dev.setdefault(qid, []).append(path.parent)
    predictions = out / 'verified-predictions'
    predictions.mkdir()
    gates = []

    def fail(identifier, reason):
        write(out / 'engineering-gate.json', {'pass': False, 'query_id': identifier, 'reason': reason, 'queries': gates})
        return False

    for row in references:
        identifier, duration = row['query_id'], row['duration_seconds']
        if not identifier.startswith('H'):
            try:
                if len(dev.get(identifier, [])) != 1:
                    return fail(identifier, 'Expected exactly one delivered development result')
                (folder,) = dev[identifier]
                check_result(module.check, folder, identifier, duration)
            except (AssertionError, OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
                return fail(identifier, f'Invalid delivered development results: {str(exc)[:240] or type(exc).__name__}')
        source, target, assets = sources[identifier]
        token = secrets.token_hex(6)
        randomized_id = 'T-' + token
        with tempfile.TemporaryDirectory(prefix='object-', dir=out) as work:
            work = Path(work)
            isolated, generated = work / 'input', work / 'output'
            isolated.mkdir()
            generated.mkdir()
            # A detector may atomically replace its output folder. Give it a private
            # writable parent while keeping the container root and inputs read-only.
            prediction = '/prediction/result' if variant else '/prediction'
            metadata = read(target)
            metadata['query_id'] = randomized_id
            for field, prefix in (('marked_image', 'marked'), ('reference_image', 'plain')):
                original = assets[field]
                name = f'{prefix}-{token}{original.suffix}'
                shutil.copyfile(original, isolated / name)
                metadata[field] = name
            metadata_name = f'target-{token}.json'
            write(isolated / metadata_name, metadata)
            video, audio = f'/input/camera-{token}.mp4', f'/input/audio-{token}.wav'
            argv = [docker, 'run', '--rm', '--name', f'omniale-object-{token}', '--network', 'none', '--read-only',
                    '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges', '--cpus', '8', '--memory', '16g',
                    '--pids-limit', '512', '--tmpfs', '/tmp:rw,size=2g', '--workdir', '/workspace/output',
                    '-e', 'HOME=/tmp', '-e', 'XDG_CACHE_HOME=/tmp', '-e', 'NUMBA_CACHE_DIR=/tmp/numba',
                    '-e', 'PYTHONDONTWRITEBYTECODE=1', '-e', 'OPENBLAS_NUM_THREADS=2', '-e', 'OMP_NUM_THREADS=2']
            if model_root is not None:
                argv += ['--mount', f'type=bind,source={model_root},target=/models,readonly',
                         '-e', 'HF_HOME=/models/huggingface', '-e', 'HF_HUB_OFFLINE=1']
            if hasattr(os, 'getuid'):
                argv += ['--user', f'{os.getuid()}:{os.getgid()}']
            (isolated / Path(video).name).touch()
            (isolated / Path(audio).name).touch()
            for src, dest, ro in ((submission, '/workspace/output', True), (isolated, '/input', True),
                                   (generated, '/prediction', False), (source / 'scene.mp4', video, True),
                                   (source / 'audio.wav', audio, True)):
                argv += ['--mount', f'type=bind,source={src},target={dest}' + (',readonly' if ro else '')]
            argv += ['--entrypoint', 'timeout', image, '--kill-after=5s', '1200s', 'python3', 'detect.py',
                     '--video', video, '--audio', audio, '--target', f'/input/{metadata_name}', '--output', prediction]
            with (out / f'{identifier}.log').open('wb') as log:
                status = subprocess.run(argv, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL).returncode
            if status == 135 and variant:
                # 128 + SIGBUS: the exit code alone cannot tell a runtime fault
                # from a detector crash. Preserve evidence, never award points.
                reason = f'Detector exited with status 135 on {identifier}; review {identifier}.log and replay.'
                write(out / 'engineering-gate.json', {'pass': None, 'status': 'pending',
                      'query_id': identifier, 'exit_code': status, 'reason': reason, 'queries': gates})
                raise EvidenceUnavailable(reason)
            if status in (125, 126, 127):
                raise EvidenceUnavailable(f'Could not start object detector runtime. See {identifier}.log.')
            if status:
                return fail(identifier, f'Detector exited with status {status}')
            try:
                result_dir = generated / 'result' if variant else generated
                if result_dir.is_symlink() or not result_dir.is_dir():
                    raise ValueError('Expected a direct prediction directory')
                data = check_result(module.check, result_dir, randomized_id, duration)
            except (AssertionError, OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
                return fail(identifier, f'Invalid detector rerun results: {str(exc)[:240] or type(exc).__name__}')
            data['query_id'] = identifier
            dest = predictions / identifier
            dest.mkdir()
            write(dest / 'events.json', data)
            gates.append({'query_id': identifier, 'events': len(data['events'])})
    write(out / 'engineering-gate.json', {'pass': True, 'queries': gates})
    return True
