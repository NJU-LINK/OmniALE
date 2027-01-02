"""Load the phase-one rubric, written in JSON-compatible YAML."""
import json
from pathlib import Path

TESTS = Path(__file__).resolve().parents[1]
TASK = TESTS.parent
GROUND_TRUTH = TESTS / 'ground_truth'
MATERIALS = TASK / 'environment/materials'
PROMPTS = TESTS / 'judge_prompts'


def load():
    return json.loads((TESTS / 'rubric.yaml').read_text(encoding='utf-8'))


RUBRIC = load()
