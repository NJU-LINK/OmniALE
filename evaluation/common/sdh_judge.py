"""Request and replay verified Helium judgments for the two SDH tasks."""
import hashlib
import json
import os
from pathlib import Path

import gemini_judge_client as client


def _base_endpoint():
    base = (os.environ.get('OMNIALE_GEMINI_BASE_URL', '').strip()
            or os.environ.get('GEMINI_API_BASE', '').strip()).rstrip('/')
    if not base:
        return ''
    if not base.endswith('/v1beta'):
        base += '/v1beta'
    return f'{base}/models/{client.DEFAULT_MODEL}:generateContent'


class SDHJudge:
    def __init__(self, cache_dir, media_dir, offline, workers=8):
        self.cache_dir, self.media_dir = Path(cache_dir), media_dir
        self.offline, self.workers = offline, workers
        self.calls = {'semantic': 0, 'presence': 0, 'cache_hits': 0, 'missing': 0}

    def ask(self, parts, sub):
        contents = [{'role': 'user', 'parts': parts}]
        # Keep the existing full-length receipt directories. A filename alone is not a vote.
        body = {'contents': contents, 'generationConfig': {
            'thinkingConfig': {'thinkingLevel': 'HIGH'}, 'temperature': 0.0,
            'maxOutputTokens': 4096, 'responseMimeType': 'application/json'}}
        digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
        receipt = self.cache_dir / sub / digest
        params = dict(thinking_level='HIGH', max_output_tokens=4096, response_mime_type='application/json')
        if self.offline:
            vote = client._post_gemini(contents, receipt, cache_only=True, **params)
            self.calls['missing' if vote is None else 'cache_hits'] += 1
            return vote
        self.calls[sub] += 1
        return client._post_gemini(
            contents, receipt, timeout_s=600, max_retries=6, **params,
            fallback_api_key=os.environ.get('OMNIALE_GEMINI_API_KEY', ''),
            fallback_endpoint=_base_endpoint())
