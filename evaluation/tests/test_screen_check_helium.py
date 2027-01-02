"""Exercise both standalone Screen Check turns without contacting a judge."""
import json
import os
from unittest.mock import patch

import pytest

from common.vibeprevisbench.judge import screen_check as sc


@pytest.fixture
def transport(tmp_path, monkeypatch):
    monkeypatch.setattr(sc, 'MEDIA', tmp_path / '_media')
    monkeypatch.setenv('GEMINI_API_KEY', 'test')
    monkeypatch.setenv('GEMINI_ENDPOINT', 'https://example.invalid/models/gemini-helium:generateContent')
    for key in ('GEMINI_MODEL', 'GEMINI_THINKING_LEVEL', 'VPB_JUDGE_MODEL', 'OMNIALE_JUDGE_BACKEND'):
        monkeypatch.delenv(key, raising=False)
    with patch('urllib.request.build_opener') as opener:
        yield opener.return_value.open


def response(text):
    return json.dumps({'modelVersion': 'gemini-helium', 'candidates': [{
        'finishReason': 'STOP', 'content': {'parts': [{'thought': True, 'text': 'discard'}, {'text': text}]}
    }]}).encode()


def test_screen_turns_and_cache(transport, tmp_path, monkeypatch):
    recap = '{"summary":"movement"}'
    verdict = '{"V1":[{"id":"A","v":"yes"}]}'
    reader = transport.return_value.__enter__.return_value.read
    reader.side_effect = [response(recap), response(verdict), response(verdict)]
    monkeypatch.setattr(sc, 'small', lambda *_: {'text': 'proxy'})
    checklist = {'V1': [{'id': 'A', 'judge': True}]}
    monkeypatch.setattr(sc, 'build_request', lambda *_: (checklist, [], ['V1'], 'brief'))

    def run():
        return sc.judge_task('example', 'video', {}, {}, {}, None, None, [], 0)

    result = run()
    assert (result['judge'], result['thinkingLevel'], result['screen']) == ('gemini-helium', 'HIGH', 100)
    assert run() == result
    assert transport.call_count == 2
    for request in transport.call_args_list:
        body = json.loads(request.args[0].data)
        assert body['generationConfig']['thinkingConfig'] == {'thinkingLevel': 'HIGH'}
        assert body['generationConfig']['temperature'] == 0
    assert body['contents'][1] == {'role': 'model', 'parts': [{'text': recap}]}
    meta = tmp_path / 'receipts/example/verdict/meta.json'
    meta.write_text(json.dumps(dict(json.loads(meta.read_bytes()), model='other')))
    assert run() == result
    assert transport.call_count == 3


@pytest.mark.parametrize('key,value', [('VPB_JUDGE_MODEL', 'other'), ('GEMINI_MODEL', 'other'),
                                       ('GEMINI_THINKING_LEVEL', 'LOW')])
def test_wrong_policy_never_calls_judge(transport, tmp_path, key, value):
    with patch.dict(os.environ, {key: value}), pytest.raises(ValueError):
        sc.gemini([], tmp_path)
    transport.assert_not_called()
