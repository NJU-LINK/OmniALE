import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('verify_models', ROOT / 'host/verify_models.py')
inventory = importlib.util.module_from_spec(spec)
spec.loader.exec_module(inventory)


def entry(path, data):
    return dict(path=path, size=len(data), hash_type='sha256', digest=hashlib.sha256(data).hexdigest())


def test_model_and_evaluator_indexes_agree():
    agent = json.loads((inventory.ENV / 'agent-models-extra.json').read_bytes())
    grader = json.loads((inventory.ENV / 'eval-models.json').read_bytes())
    bundle = json.loads((ROOT / 'assets.json').read_bytes())['eval']
    assert grader['hf_cache_archive']['sha256'] == bundle['sha256']
    assert grader['hf_cache_archive']['bytes'] == bundle['bytes']
    snapshots = {}
    for model in agent['huggingface_models'] + grader['models']:
        key = model['repo'], model['revision']
        files = model['files'] + model.get('extra_files', [])
        assert model['total_bytes'] == sum(f['size'] for f in files)
        assert snapshots.setdefault(key, files) == files


def test_secondary_snapshot_is_checked(tmp_path):
    root = tmp_path.resolve()
    primary = root / 'models--test/snapshots/main/config.json'
    weights = root / 'models--test/snapshots/extra/weights'
    for file in (primary, weights):
        file.parent.mkdir(parents=True)
        file.write_bytes(b'abc')
    model = dict(container_path='/models/models--test', revision='main', total_bytes=6,
                 files=[entry('config.json', b'abc')], extra_files=[entry('snapshots/extra/weights', b'abc')])
    assert inventory.verify(root, model) == 2
    weights.write_bytes(b'xyz')
    with pytest.raises(ValueError, match='Checksum mismatch'):
        inventory.verify(root, model)


def test_invalid_file_metadata_and_boundary(tmp_path):
    root = tmp_path.resolve()
    path = root / 'file'
    path.write_bytes(b'abc')
    item = entry(path.name, b'abc')
    for change in (dict(size=4), dict(hash_type='unknown')):
        with pytest.raises(ValueError):
            inventory.check(root, path, {**item, **change})
    with pytest.raises(ValueError, match='Invalid model path'):
        inventory.check(root, ROOT / 'LICENSE', item)
