"""Helium requests and evidence-bound listening review for the Foley tasks."""
import base64
from hashlib import sha256
from threading import Lock
from urllib.parse import urlsplit
from concurrent.futures import ThreadPoolExecutor
import importlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener, HTTPRedirectHandler

from evidence_verifier import EvidenceUnavailable, read, write

from common.gemini_judge_client import _load_cfg, extract_json

MODEL = 'gemini-helium'
_audit_lock = Lock()


def judge_config():
    try:
        cfg = _load_cfg(fallback_api_key=os.environ.get('OMNIALE_HELIUM_API_KEY', ''), allow_stream=True)
        endpoint = urlsplit(cfg['endpoint'])
    except (OSError, RuntimeError, ValueError) as exc:
        raise EvidenceUnavailable('Configure GEMINI_API_KEY and the Gemini endpoint on the verifier host.') from exc
    if cfg['model'] != MODEL or not endpoint.path.endswith(tuple(
            f'/models/{MODEL}:{method}' for method in ('generateContent', 'streamGenerateContent'))):
        raise EvidenceUnavailable('Expected gemini-helium and its matching native endpoint.')
    return cfg


def response_text(response):
    raw = response.read().decode('utf8')
    if raw.lstrip().startswith(('{', '[')):
        packets = json.loads(raw)
        if isinstance(packets, dict):
            packets = [packets]
    else:
        packets = [json.loads(line[5:]) for line in raw.splitlines()
                   if line.startswith('data:') and line[5:].strip() != '[DONE]']
    return ''.join(part['text'] for packet in packets for row in packet.get('candidates', [])[:1]
                   for part in row.get('content', {}).get('parts', []) if part.get('text') and not part.get('thought'))


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def call(prompt, media=(), validate=lambda value: value, *, label="review", audit_dir=None):
    cfg = judge_config()
    parts = [{'text': prompt}]
    for path, kind, media_label in media:
        if media_label:
            parts.append({'text': media_label})
        parts.append({'inlineData': {'mimeType': kind, 'data': base64.b64encode(path.read_bytes()).decode('ascii')}})
        if kind == 'video/mp4':
            parts[-1]['videoMetadata'] = {'fps': 4}
    data = json.dumps({'contents': [{'role': 'user', 'parts': parts}], 'generationConfig': {'temperature': 0,
        'maxOutputTokens': 8192, 'responseMimeType': 'application/json',
        'thinkingConfig': {'thinkingLevel': 'HIGH'}}}).encode('utf8')
    headers = {'Content-Type': 'application/json', 'x-goog-api-key': cfg['api_key']}
    if os.environ.get('GEMINI_AUTH_HEADER', '').lower() == 'bearer':
        headers = {'Content-Type': 'application/json', 'Authorization': f"Bearer {cfg['api_key']}"}
    req = Request(cfg['endpoint'], data=data, headers=headers)
    def audit(attempt, status):
        if audit_dir is None:
            return
        row = dict(label=label, model=cfg['model'], thinking='HIGH', temperature=0, attempt=attempt+1,
                   status=status, prompt_sha256=sha256(prompt.encode()).hexdigest(),
                   request_sha256=sha256(data).hexdigest())
        with _audit_lock, (audit_dir / 'judge-audit.jsonl').open('a', encoding='utf8') as stream:
            stream.write(json.dumps(row, ensure_ascii=False) + '\n')

    # Optional verifier-owned cache: retrying an interrupted Foley evaluation
    # needs only the missing calls. Never load receipts from a submission.
    cache = os.environ.get('OMNIALE_FOLEY_REVIEW_CACHE')
    receipt = None
    if cache and audit_dir is not None and (label.startswith('mix ') or label.startswith('event ')):
        identity = sha256(cfg['model'].encode() + b'\0' + data).hexdigest()
        receipt = Path(cache) / (identity + '.json')
        if receipt.is_file():
            try:
                answer = validate(read(receipt))
            except (OSError, ValueError, TypeError, AttributeError, KeyError):
                pass
            else:
                audit(0, 'reused')
                return answer
    problem = 'unavailable'
    for attempt in range(3):
        try:
            with build_opener(NoRedirect()).open(req, timeout=180) as response:
                raw = extract_json(response_text(response))
                answer = validate(raw)
        except HTTPError as error:
            problem = f'HTTP {error.code}'
            if error.code in (400, 401, 403, 404, 413):
                audit(attempt, problem)
                break
        except (OSError, URLError, ValueError, TypeError, AttributeError, KeyError) as error:
            problem = type(error).__name__
        else:
            if receipt is not None:
                try:
                    receipt.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                    with tempfile.NamedTemporaryFile(dir=receipt.parent, delete=False, mode='w', encoding='utf8') as stream:
                        json.dump(raw, stream, ensure_ascii=False, allow_nan=False)
                    os.replace(stream.name, receipt)
                except OSError:
                    audit(attempt, 'cache_write_failed')
            audit(attempt, 'accepted')
            return answer
        audit(attempt, problem)
        if attempt < 2:
            time.sleep(attempt + 1)
    raise EvidenceUnavailable(f'Helium did not return a usable {label} ({problem}).')


def clip(path, out, start, stop, video):
    opts = ['-vf', 'fps=8,scale=480:-2', '-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '26',
            '-an', '-movflags', '+faststart'] if video else ['-vn', '-ar', '24000', '-ac', '2']
    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-threads', '2', '-ss', str(start), '-i', str(path),
                    '-t', str(stop-start), *opts, '-threads', '2', str(out)], check=True, timeout=120)


def original_mix(tools, oracle):
    reference = tools.resolve().parent / 'ground_truth/original.mp4'
    if not reference.is_file() or sha256(reference.read_bytes()).hexdigest() != oracle['source_sha256']:
        raise EvidenceUnavailable('Install the host ground-truth bundle for the original Foley mix')
    return reference


def review_foley(tools, oracle_path, measured_path, root, output):
    if measured_path is None or root is None:
        raise EvidenceUnavailable('A submission needs verified event renders')
    return _listen(tools, oracle_path, output, measured_path, root)


def _listen(tools, oracle_path, output, measured_path=None, root=None):
    # Calibration is a separate invocation by the organizer, never a submission flag.
    calibration = measured_path is None
    oracle = read(oracle_path)
    reference = original_mix(tools, oracle)
    if calibration:
        measured = {'render_sha256': {'v1': oracle['source_sha256']}}
    else:
        measured = read(measured_path)
    sys.path.insert(0, str(tools))
    try:
        scoring = importlib.import_module('score_foley')
    finally:
        sys.path.remove(str(tools))
    rubric = (tools / 'FOLEY-JUDGE.zh-CN.md').read_text(encoding='utf-8-sig')
    criteria = scoring.MIX_CHECKS
    result = {'render_sha256': measured['render_sha256'], 'rubric': scoring.RUBRIC,
              'prompt_sha256': sha256((tools / 'FOLEY-JUDGE.zh-CN.md').read_bytes()).hexdigest(), 'judge_model': judge_config()['model'], 'status': 'pilot', 'v1': {}}
    result['reference_sha256'] = oracle['source_sha256']
    result['scope'] = 'calibration' if calibration else 'submission'
    final = reference if calibration else root / 'v1/final.mp4'
    events = [event for event in oracle['events'] if event.get('v1_intervals_s')]
    duration = oracle['duration_s']
    with tempfile.TemporaryDirectory(prefix='omniale-foley-') as tmp:
        temp = Path(tmp)

        def judge_event(event):
            identifier = event['id']
            observed = [] if calibration else measured['v1'].get(identifier, [])
            expected = event['v1_intervals_s']
            if not calibration and not scoring.needs_listening(expected, observed, duration):
                # Only skip a locally empty verified track. IoU is never a quality threshold.
                return identifier, None
            start, stop = scoring.listening_window(expected, duration)
            video = temp / f'{identifier}.mp4'
            mix, solo = temp / f'{identifier}-mix.wav', temp / f'{identifier}.wav'
            clip(final, video, start, stop, True)
            clip(final, mix, start, stop, False)
            if not calibration:
                clip(root / 'v1/events' / solo.name, solo, start, stop, False)
            ref_audio = temp / f'{identifier}-ref.wav'
            clip(reference, ref_audio, start, stop, False)

            def validate(row):
                if not isinstance(row, dict) or row.get('status') == 'pending':
                    raise ValueError('Event needs a review of the supplied audio')
                spans = row.get('evidence_local_s', row.get('evidence_s'))
                if not isinstance(spans, list):
                    raise ValueError('Expected audio evidence spans')
                if len(spans) == 2 and all(type(value) in (int, float) for value in spans):
                    spans = [spans]
                absolute = []
                for span in spans:
                    if (not isinstance(span, list) or len(span) != 2
                            or any(type(value) not in (int, float) or not math.isfinite(value) for value in span)):
                        raise ValueError('Invalid audio evidence span')
                    first, last = span
                    if 'evidence_local_s' not in row and start <= first < last <= stop + .04:
                        first, last = first - start, last - start
                    if not -.04 <= first < last <= stop - start + .04:
                        raise ValueError('Audio evidence span outside the excerpt')
                    absolute.append([round(max(start, start + first), 6), round(min(stop, start + last), 6)])
                checks = {name: row.get(name) for name in scoring.REQUIRED}
                normalized = {**checks, 'evidence': row.get('evidence'), 'evidence_s': absolute,
                              'reference_kind': row.get('reference_kind'),
                              'reference_evidence': row.get('reference_evidence'), 'comparison': row.get('comparison')}
                level = scoring.judgment_level(normalized)
                return {**normalized, 'level': level}

            basis = ('visual localization; no separately confirmed original-mix onset boundary' if not event.get('original_mix_s')
                     else 'localized from original mix')
            tracks = 'A is the candidate mix; R is the original film mix.' if calibration else 'A is the candidate mix; B is the solo event stem; R is the original film mix.'
            prompt = (f'{rubric}\nEvaluate this single event only: {event["name"]}. Localization basis: {basis}. '
                      f'Sound design cue: {event["required_audible_component"]}. {tracks} '
                      f'Both the muted video and WAV excerpts start at local 0.000 s and end at {stop-start:.3f} s. '
                      f'Focus on local {expected[0][0]-start:.3f}–{expected[-1][1]-start:.3f} s, distinguishing adjacent actions. '
                      'Output strictly valid JSON with booleans for ' + ', '.join(scoring.REQUIRED) + ', '
                      'plus reference_kind, reference_evidence, comparison, evidence per the single-event rubric, and '
                      'evidence_local_s (a 2D array of matching local second spans actually heard in A, or an empty array).')
            media = [(video, 'video/mp4', 'Muted video'), (mix, 'audio/wav', 'A candidate mix')]
            if not calibration:
                media.append((solo, 'audio/wav', 'B rendered solo event stem'))
            media.append((ref_audio, 'audio/wav', 'R original film mix over the same segment (compare against A)'))
            return identifier, call(prompt, media, validate, label=f'event {identifier} review', audit_dir=output.parent)

        def judge_chunk(window):
            start, stop = window
            video, mix = temp / f'mix-{start}.mp4', temp / f'mix-{start}.wav'
            clip(final, video, start, stop, True)
            clip(final, mix, start, stop, False)
            ref_audio = temp / f'mix-ref-{start}.wav'
            clip(reference, ref_audio, start, stop, False)
            prompt = (f'{rubric}\nEvaluate this whole-film mix excerpt only. Local 0 s corresponds to film time {start} s. '
                      'Output strictly valid JSON containing boolean pass and timestamped A-vs-R audible evidence for each of: ' + ', '.join(criteria))
            return call(prompt, [(video, 'video/mp4', 'Muted video'), (mix, 'audio/wav', 'A candidate mix'),
                                 (ref_audio, 'audio/wav', 'R original film mix over the same segment (compare against A)')],
                        lambda result: mix_check(result, criteria), label=f'mix {start}–{stop} s review', audit_dir=output.parent)

        windows = [(start, min(duration, start + 15)) for start in range(0, math.ceil(duration), 15)]
        with ThreadPoolExecutor(max_workers=3) as pool:
            mix_jobs = [pool.submit(judge_chunk, window) for window in windows]
            for identifier, review in pool.map(judge_event, events):
                if review is not None:
                    result['v1'][identifier] = review
                write(output, result)
            observations = [job.result() for job in mix_jobs]
        result['mix_windows'] = [dict(start_s=a, end_s=b, checks=row) for (a, b), row in zip(windows, observations)]
        prompt = (f'{rubric}\nBelow are the sequential independent listening/viewing chunk records covering the full film. '
                  'Synthesize the three binary whole-film verdicts per the whole-film rubric. '
                  'Output a JSON object keyed by each English check name, each containing boolean pass and verifiable evidence.\n'
                  + json.dumps(list(zip(windows, observations)), ensure_ascii=False))
        result['mix'] = call(prompt, validate=lambda row: mix_check(row, criteria), label='mix summary', audit_dir=output.parent)
    result['status'] = 'calibration_only' if calibration else 'accepted'
    write(output, result)


def mix_check(row, criteria):
    if not isinstance(row, dict) or set(row) != set(criteria):
        raise ValueError('Incomplete mix review')
    for value in row.values():
        if not isinstance(value, dict) or not isinstance(value.get('evidence'), str) or not value['evidence'].strip():
            raise ValueError('Mix review needs evidence')
        if type(value.get('pass')) is not bool:
            raise ValueError('Mix verdict must be a boolean')
    return row
