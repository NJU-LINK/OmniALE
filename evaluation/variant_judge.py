"""One host-generated Helium request, with credential-free receipt verification."""
import hashlib
import json
from pathlib import Path

from common import gemini_judge_client as client

MODEL = 'gemini-helium'


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError('Duplicate JSON field in automatic judgment')
    return obj


def canonical(value):
    return json.dumps(value, sort_keys=True, allow_nan=False)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def judge(prompt, media, directory, *, replay=False):
    """Only a matching raw service response may contribute to the official result."""
    parts = []
    for label, path in media:
        part, _ = client._media_part(path)
        parts.extend([{'text': label}, part])
    parts.append({'text': prompt})
    contents = [{'role': 'user', 'parts': parts}]
    payload = {'contents': contents, 'generationConfig': {
        'temperature': 0.0, 'maxOutputTokens': 32768,
        'thinkingConfig': {'thinkingLevel': 'HIGH'}, 'responseMimeType': 'application/json'}}
    body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
    if len(body) > 19 * 1024 * 1024:
        raise ValueError('Evidence exceeds the inline request limit')
    request_hash = digest(body)
    log = Path(directory) / request_hash
    if not replay and not (log / 'meta.json').exists():
        client._post_gemini(contents, log, expect_json=True, thinking_level='HIGH',
                            response_mime_type='application/json', max_retries=1, force=True)
    meta = json.loads((log / 'meta.json').read_bytes(), object_pairs_hook=unique)
    raw_bytes = (log / 'raw_response.json').read_bytes()
    answer_bytes = (log / 'answer.json').read_bytes()
    expected = dict(state='completed', backend='gemini', model=MODEL, thinkingLevel='HIGH',
                    finishReason='STOP', expect_json=True, attempt=1, request_sha256=request_hash,
                    raw_sha256=digest(raw_bytes), answer_sha256=digest(answer_bytes))
    if not isinstance(meta, dict) or any(canonical(meta.get(k)) != canonical(v) for k,v in expected.items()):
        raise ValueError('Incomplete or mismatched single-pass Gemini evidence')
    raw = json.loads(raw_bytes, object_pairs_hook=unique)
    candidates = raw.get('candidates')
    if (raw.get('modelVersion') != MODEL or not isinstance(candidates, list) or len(candidates) != 1
            or candidates[0].get('finishReason') != 'STOP'):
        raise ValueError('Expected one completed Helium response')
    text = '\n'.join(p['text'] for p in candidates[0]['content']['parts']
                     if p.get('text') and not p.get('thought')).strip()
    if text.startswith('```') and text.endswith('```'):
        text = text[3:-3].strip()
        if text[:4].lower() == 'json':
            text = text[4:].strip()
    parsed = json.loads(text, object_pairs_hook=unique)
    if (not isinstance(parsed, dict) or
            canonical(parsed) != canonical(json.loads(answer_bytes, object_pairs_hook=unique))):
        raise ValueError('Unbound or invalid Gemini answer')
    return parsed, dict(expected, modelVersion=MODEL, actual_votes=1, votes=1, temperature=0,
                        log=str(log))
