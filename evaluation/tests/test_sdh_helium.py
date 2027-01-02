"""Both SDH entry points must use the same verifiable Helium receipts."""
import hashlib
import importlib.util
import json
from pathlib import Path
from unittest.mock import patch

import pytest


@pytest.fixture(params=['evaluation/bilingual_sdh_film_subtitling/tools/evaluate_sdh_v4.py',
                        'tasks/narrative_sdh_sound_captioning/tests/sdh_v4.py'])
def judge_type(request, monkeypatch):
    monkeypatch.setenv('GEMINI_API_KEY', 'test')
    monkeypatch.setenv('GEMINI_ENDPOINT', 'https://example.invalid/gemini')
    monkeypatch.setenv('GEMINI_MODEL', 'gemini-helium')
    monkeypatch.setenv('GEMINI_THINKING_LEVEL', 'HIGH')
    monkeypatch.setenv('OMNIALE_JUDGE_BACKEND', 'gemini')
    source = Path(__file__).resolve().parents[2] / request.param
    spec = importlib.util.spec_from_file_location('sdh_test_module', source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.Judge


def test_verified_replay_only(judge_type, tmp_path, monkeypatch):
    parts = [{'text': 'caption'}]
    body = {'contents': [{'role': 'user', 'parts': parts}], 'generationConfig': {
        'thinkingConfig': {'thinkingLevel': 'HIGH'}, 'temperature': 0.0,
        'maxOutputTokens': 4096, 'responseMimeType': 'application/json'}}
    digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
    folder = tmp_path / 'semantic'
    folder.mkdir()
    (folder / f'{digest[:16]}.answer.json').write_text('{"answer":"no"}')
    online = judge_type(tmp_path, None, False)
    replay = judge_type(tmp_path, None, True)
    raw = {'modelVersion': 'gemini-helium', 'candidates': [{'finishReason': 'STOP',
           'content': {'parts': [{'text': '{"answer":"yes"}'}]}}]}
    with patch('urllib.request.build_opener') as opener:
        assert replay.ask(parts, 'semantic') is None
        opener.assert_not_called()
        post = opener.return_value.open
        post.return_value.__enter__.return_value.read.return_value = json.dumps(raw).encode()
        assert online.ask(parts, 'semantic') == {'answer': 'yes'}
        assert json.loads(post.call_args.args[0].data) == body
        monkeypatch.delenv('GEMINI_API_KEY')
        monkeypatch.setenv('GEMINI_API_CONFIG', str(tmp_path / 'absent'))
        assert replay.ask(parts, 'semantic') == {'answer': 'yes'}
        assert replay.ask([{'text': 'other'}], 'semantic') is None
        (folder / digest / 'raw_response.json').write_text('{}')
        assert replay.ask(parts, 'semantic') is None
        assert replay.calls['missing'] == 3 and replay.calls['cache_hits'] == 1
        post.assert_called_once()
