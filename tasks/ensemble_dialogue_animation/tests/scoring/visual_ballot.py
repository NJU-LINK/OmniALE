"""Request and ballot contract shared by the Sprite Dialogue verifiers."""
import json
from pathlib import Path

import gemini_api


def build_payload(prompt, criteria, boundary_anchors, paths, config):
    rubric = {'criteria': criteria, 'boundary_anchors': boundary_anchors}
    parts = [{'text': prompt + '\n' + json.dumps(rubric, ensure_ascii=False)}]
    parts.extend(gemini_api.inline_data(Path(path).read_bytes(), 'image/jpeg') for path in paths)
    return gemini_api.generate_content_body(parts, config)


def parse_ballot(response, criteria, supplied_frames):
    ballot = gemini_api.parse_json(response)
    if not isinstance(ballot, dict) or set(ballot) != {'checks'} or not isinstance(ballot['checks'], list):
        raise ValueError('Invalid visual ballot format')
    checks = {}
    supplied = set(supplied_frames)
    for row in ballot['checks']:
        if not isinstance(row, dict) or set(row) != {'id', 'label', 'frames', 'reason'}:
            raise ValueError('Invalid visual check fields')
        ident, frames, reason = row['id'], row['frames'], row['reason']
        if (not isinstance(ident, str) or ident not in criteria or ident in checks
                or row['label'] not in ('met', 'unmet', 'unjudgeable') or not isinstance(frames, list) or not frames
                or any(type(frame) is not int or frame not in supplied for frame in frames)
                or len(set(frames)) != len(frames) or not isinstance(reason, str) or not reason.strip()):
            raise ValueError('Invalid or duplicate visual check: ' + str(ident))
        checks[ident] = row
    return checks


def resolved_label(check):
    label = check['label'] if check else None
    return label if label in ('met', 'unmet') else None
