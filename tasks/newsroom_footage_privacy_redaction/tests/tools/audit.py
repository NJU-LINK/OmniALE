"""Validate the same public log contract in the host preflight and the scorer."""
import json
from pathlib import Path

from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError


def reject_constant(value):
    raise ValueError(f"Invalid JSON number: {value}")


def unique_fields(items):
    obj = dict(items)
    if len(obj) != len(items):
        raise ValueError("Repeated JSON field")
    return obj


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"), parse_constant=reject_constant,
                      object_pairs_hook=unique_fields)


def validate_audit(sid, base, validator):
    try:
        audit = load(base / f"{sid}_audit.json")
        validator.validate(audit)
        duration = audit["duration"]
        if audit["scene_id"] != sid or not 56.8 <= duration <= 57.2:
            raise ValueError("Invalid audit scene_id or duration")
        latest = {}
        for event in sorted(audit["events"], key=lambda item: item["t0"]):
            start, end = event["t0"], event["t1"]
            if not 0 <= start < end <= min(57, duration):
                raise ValueError("Audit event outside recording or empty")
            mode = event["modality"]
            if mode in latest and start - latest[mode] < 1 - 1e-9:
                raise ValueError("Unmerged events in the same modality")
            latest[mode] = end
        return audit["events"], None
    except ValidationError as error:
        return None, f"Invalid audit field at {error.json_path}"
    except (OSError, ValueError, RecursionError) as error:
        return None, str(error)


def check_development(base, materials):
    schema = Draft202012Validator(load(materials / 'audit_schema.json'))
    _, error = validate_audit('dev_field', base, schema)
    if error:
        raise ValueError(error)
