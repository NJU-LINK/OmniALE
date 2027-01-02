"""Native Gemini generateContent wire format for the injected Judge transport.

Each task ships its own copy so its verifier can run with only that task mounted.
"""
import base64
import json
import re


def sampling_parameters(config):
    """Validate the Judge configuration without overriding model defaults."""
    if config.get('provider') != 'gemini_api' or config.get('model') != 'gemini-helium':
        raise ValueError('Judge requires gemini-helium via Gemini API')
    for options in (config, config.get('generationConfig'), config.get('generation_config')):
        if options is None:
            continue
        if not isinstance(options, dict) or options.get('temperature') is not None:
            raise ValueError('Judge temperature must use the model default')
        levels = [options.get(key) for key in ('thinking_level', 'thinkingLevel', 'reasoning_effort')]
        for key in ('thinking_config', 'thinkingConfig'):
            thinking = options.get(key)
            if thinking is None:
                continue
            if not isinstance(thinking, dict) or set(thinking) - {'thinking_level', 'thinkingLevel'}:
                raise ValueError('Judge thinking must use the model default')
            levels.extend(thinking.values())
        if any(level is not None and (not isinstance(level, str) or level.lower() != 'high')
               for level in levels) or any(options.get(key) is not None for key in ('thinking_budget', 'thinkingBudget')):
            raise ValueError('Judge thinking must use the default high level')
    return {}


def generate_content_path(config):
    sampling_parameters(config)
    return f"/v1beta/models/{config['model']}:generateContent"


def generate_content_body(parts, config):
    return {
        'contents': [{'role': 'user', 'parts': parts}],
        'generationConfig': {**sampling_parameters(config), 'candidateCount': 1,
                             'thinkingConfig': {'thinkingLevel': 'HIGH'},
                             'responseMimeType': 'application/json'},
    }


def inline_data(data, mime_type):
    return {'inlineData': {'mimeType': mime_type, 'data': base64.b64encode(data).decode('ascii')}}


def _strict_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('Duplicate judge JSON key')
    return result


def parse_json(response, *, allow_code_fence=False):
    """Read one finished candidate. Provider errors and partial answers aren't ballots."""
    if not isinstance(response, dict) or 'error' in response:
        raise ValueError('Invalid Gemini judge response')
    feedback = response.get('promptFeedback', {})
    if not isinstance(feedback, dict) or feedback.get('blockReason') not in (None, 'BLOCK_REASON_UNSPECIFIED'):
        raise ValueError('Gemini blocked the judge prompt')
    candidates = response.get('candidates')
    if not isinstance(candidates, list) or not candidates or not isinstance(candidates[0], dict):
        raise ValueError('Missing Gemini judge candidate')
    candidate = candidates[0]
    if candidate.get('finishReason') != 'STOP':
        raise ValueError(f"Gemini judge candidate did not finish normally: {candidate.get('finishReason')!r}")
    content = candidate.get('content')
    parts = content.get('parts') if isinstance(content, dict) else None
    if not isinstance(parts, list) or any(not isinstance(part, dict) for part in parts):
        raise ValueError('Invalid Gemini judge parts')
    chunks = [part['text'] for part in parts if part.get('thought') is not True and 'text' in part]
    if any(not isinstance(chunk, str) for chunk in chunks):
        raise ValueError('Invalid Gemini judge text')
    text = ''.join(chunks).strip()
    if not text:
        raise ValueError('Missing Gemini judge text')
    if allow_code_fence:
        fenced = re.fullmatch(r'```(?:json)?\s*(.*?)\s*```', text, flags=re.DOTALL | re.IGNORECASE)
        if fenced:
            text = fenced.group(1)
    return json.loads(text, object_pairs_hook=_strict_object)


class GeminiJudgeClient:
    """Opt-in HTTPS transport for the shipped generateContent protocol."""

    def __init__(self, api_key):
        if not api_key:
            raise ValueError('GEMINI_API_KEY is required for live judging')
        self.api_key = api_key

    def request(self, body, request_id, *, path):
        from urllib.error import HTTPError
        from urllib.request import Request, urlopen

        message = Request('https://generativelanguage.googleapis.com' + path,
                          data=json.dumps(body).encode('utf-8'),
                          headers={'Content-Type': 'application/json', 'x-goog-api-key': self.api_key})
        try:
            with urlopen(message, timeout=300) as response:
                return json.load(response)
        except HTTPError as exc:
            raise RuntimeError(f'Gemini judge HTTP {exc.code} for {request_id}') from None
