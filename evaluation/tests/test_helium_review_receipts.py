"""The endpoint, reported model and imported single-round receipts must agree."""
import importlib.util
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]


def load_module(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_review_endpoints_and_responses(tmp_path, monkeypatch):
    review = load_module(ROOT / 'evaluation/common/helium_review.py')
    drum_dir = ROOT / 'tasks/drum_performance_audio_repair/tests'
    monkeypatch.syspath_prepend(str(drum_dir))
    for name in ('review_io', 'delivery_checks', 'prepare_audio_review'):
        monkeypatch.delitem(sys.modules, name, raising=False)
    drum = load_module(drum_dir / 'judge_helium.py')
    base = 'https://example.invalid/v1beta'
    endpoint = base + '/models/gemini-helium:generateContent'
    assert review.endpoint(base) == review.endpoint(endpoint) == endpoint
    with pytest.raises(ValueError, match='Helium endpoint'):
        review.endpoint(base + '/models/other:generateContent')
    raw = {'candidates': [{'finishReason': 'STOP', 'content': {'parts': [{'text': '{}'}]}}]}
    path = tmp_path / 'response.json'
    for version in [None, 'other', review.MODEL]:
        if version:
            raw['modelVersion'] = version
        path.write_text(json.dumps(raw), encoding='utf8')
        if version == review.MODEL:
            assert review.verdict(path.read_bytes()) == ({}, version)
            assert drum.read_answer(path) == (version, {})
        else:
            with pytest.raises(ValueError, match='modelVersion'):
                review.verdict(path.read_bytes())
            with pytest.raises(ValueError, match='modelVersion'):
                drum.read_answer(path)


@pytest.mark.parametrize('task', ['cart_assembly_manual', 'multiview_animation_and_foley',
                                  'drum_performance_audio_repair'])
def test_imported_review_requires_actual_model(task, monkeypatch):
    folder = ROOT / 'tasks' / task / 'tests'
    monkeypatch.syspath_prepend(str(folder))
    for name in ('gate_errors', 'delivery_checks'):
        monkeypatch.delitem(sys.modules, name, raising=False)
    module = load_module(folder / 'review_io.py')
    units = (module.JUDGE_UNITS if hasattr(module, 'JUDGE_UNITS')
             else module.load(folder / 'rubric.yaml')['judge_protocol']['units'])
    run = dict(protocol_version='helium-single-round-v1', rounds=1, thinking_level='HIGH',
               aggregation='single_round', units=[dict(id=key, round=1, reported_model_version='gemini-helium',
               request_config={'thinkingConfig': {'thinkingLevel': 'HIGH'}, 'candidateCount': 1,
                               'responseMimeType': 'application/json'}, request_sha256='0'*64,
               response_sha256='1'*64) for key in units])
    assert module.validate_judge_run(run) == run
    for version in (None, 'other'):
        run['units'][0]['reported_model_version'] = version
        with pytest.raises(module.ReviewError, match='reported_model_version'):
            module.validate_judge_run(run)
