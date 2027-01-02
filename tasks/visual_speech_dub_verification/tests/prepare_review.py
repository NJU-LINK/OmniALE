"""Prepare an unsigned answer-review template; never invent review verdicts."""
import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def prepare(submission, output):
    submission = submission.resolve()
    output = output.resolve()
    if output.is_relative_to(submission):
        raise ValueError("Review templates belong outside the submitted files")
    checklist_path = ROOT/'tests/judge_prompts/checklist.json'
    checklist = json.loads(checklist_path.read_text())
    key_path = ROOT/'tests/ground_truth/comparison_key.json'
    key = json.loads(key_path.read_text())
    template = dict(status='schema_example_only', reviewer='',
                    answers_sha256=digest(submission/'answers.json'),
                    report_sha256=digest(submission/'report.md'),
                    media_sha256=digest(ROOT/'environment/materials/input/dubbed_review.mp4'),
                    reference_sha256=digest(key_path),checklist_sha256=digest(checklist_path),
                    binary_observations={item['id']:dict(value=None,evidence='') for item in checklist['items']},
                    semantic_matches={row['id']:[] for row in key['segments']},
                    instructions='Schema inspection only. Use tests/evaluator.py for the single machine review. Never fill or submit this template as evidence.')
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(template,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')


if __name__ == '__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('submission',type=Path)
    cli.add_argument('--output',required=True,type=Path)
    args=cli.parse_args()
    prepare(args.submission,args.output)
