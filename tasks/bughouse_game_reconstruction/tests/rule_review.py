"""Prepare the private judge input, validate clause verdicts and score rules.md."""
from __future__ import annotations
import argparse
import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

POLICY=Path(__file__).resolve().with_name('scoring-policy.md')
CHECKLIST=Path(__file__).resolve().parent / 'judge_prompts/judge-checklist.md'
RESPONSE_SCHEMA = CHECKLIST.with_name('rule-verdicts.schema.json')
SUBMISSION_HEADING = '## Submission under review\n\n'
BASELINE=Path(__file__).resolve().parents[1] / 'environment/materials/base-rules.md'
JUDGE_SCHEMA='wr-rule-judge'
JUDGE_MODEL = 'gemini-helium'
JUDGE_CONFIG = {'model': JUDGE_MODEL, 'thinking_level': 'HIGH', 'temperature': 0, 'votes': 1}


class RuleReviewError(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def rubric(policy=POLICY):
    rows={}
    for line in Path(policy).read_text().splitlines():
        fields=[x.strip() for x in line.strip().strip('|').split('|')]
        if len(fields)==3 and re.fullmatch(r'R[1-9][0-9]*',fields[0]):
            rows[fields[0]]={'meaning':fields[1],'weight':float(fields[2])}
    if not rows or set(rows)!={f'R{i}' for i in range(1,len(rows)+1)}:
        raise ValueError('The scoring policy must list consecutive complete rule changes R1, R2, and so on')
    if len({row['weight'] for row in rows.values()})!=1:
        raise ValueError('The rule changes must have equal weights')
    if sum(row['weight'] for row in rows.values())!=15:
        raise ValueError('The rule changes must be worth 15 points in total')
    return rows

def penalties(policy=POLICY):
    # P1 counts independent baseline repeats; P2 counts every other clause
    # outside the rubric targets, including true or uncertain statements. Its retained JSON
    # key extra_errors refers to the error of including a non-target clause.
    rows={}
    for line in Path(policy).read_text().splitlines():
        fields=[x.strip() for x in line.strip().strip('|').split('|')]
        if len(fields)==3 and re.fullmatch(r'P[12]',fields[0]):
            rows[fields[0]]=int(fields[2])
    if set(rows)!={'P1','P2'} or any(value<=0 for value in rows.values()):
        raise ValueError('The scoring policy must list the per-claim deductions P1 and P2')
    return {'basic_repeats':rows['P1'],'extra_errors':rows['P2']}

def judge_prompt(rules_path, *, baseline=BASELINE):
    raw = Path(rules_path).read_bytes()
    policy = POLICY.read_text(encoding='utf-8')
    rule_policy = policy.split('### rules.md: 15 points\n', 1)[1].split('### Unified reconstruction', 1)[0].strip()
    submission = json.dumps({'rules_sha256': hashlib.sha256(raw).hexdigest(),
                             'rules_md': raw.decode('utf-8-sig')}, ensure_ascii=False)
    checklist = CHECKLIST.read_text(encoding='utf-8').strip()
    baseline_text = baseline.read_text(encoding='utf-8').strip()
    return (f'{checklist}\n\n## Scoring policy\n\n{rule_policy}\n\n'
            f'## Public baseline rules\n\n{baseline_text}\n\n{SUBMISSION_HEADING}{submission}')


def _judge_decisions(clauses, targets, text):
    if not isinstance(clauses, list):
        raise ValueError('The judge must return a clauses array')
    items = {}
    extras = []
    for clause in clauses:
        if not isinstance(clause, dict):
            raise ValueError('Each judge verdict must be an object')
        target = clause.get('target')
        if 'target' not in clause:
            raise ValueError('The judge must supply a target ID or null')
        if 'correct' not in clause or 'verdict' in clause:
            raise ValueError('The judge must use the correct field for the verdict')
        correct = clause['correct']
        if target is None and correct is None:
            verdict = 'extra'
        elif isinstance(target, str) and target in targets and type(correct) is bool:
            verdict = 'correct' if correct else 'incorrect'
        else:
            raise ValueError('Use a Boolean correct value for a target clause and null when there is no target')
        quotes, reason = clause.get('quotes'), clause.get('reason')
        if not isinstance(quotes, list) or not quotes or any(
            not isinstance(quote, str) or not quote.strip() or quote not in text for quote in quotes
        ):
            raise ValueError('Each judge verdict must quote verbatim from the submitted rules.md')
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError('Each judge verdict must give a reason')
        item = {'correct': verdict == 'correct', 'quote': quotes[0], 'reason': reason,
                'verdict': verdict}
        if verdict == 'extra':
            extras.append(item)
        else:
            if target in items:
                raise ValueError(f'{target}: The judge must combine the evidence into one verdict per target')
            items[target] = item
    for target in targets:
        items.setdefault(target, {'correct': False, 'quote': '', 'verdict': 'missing',
                                  'reason': 'The submission did not report this target rule.'})
    return items, extras


def check_review_source(record):
    """Only a single verdict or an approved itemized adjudication can be replayed."""
    if any(field in record for field in ('votes', 'judge_votes', 'temporary', 'backend', 'model')):
        raise ValueError('Supply the single-round judge verdict or an approved clause record for this task')
    if 'rule_judge' in record and record['rule_judge'] != JUDGE_CONFIG:
        raise ValueError('The verdict does not match the judge configuration for this task')


def assess(rules_path, review, policy=POLICY):
    raw = Path(rules_path).read_bytes()
    text = raw.decode('utf-8-sig')
    digest = hashlib.sha256(raw).hexdigest()
    if (not isinstance(review, dict)
            or review.get('schema') not in ('wr-rule-decisions/0.1', JUDGE_SCHEMA)
            or review.get('rules_sha256') != digest):
        raise ValueError('The rule review schema or the SHA-256 of the actual submission does not match')
    check_review_source(review)
    points = rubric(policy)
    judge_result = review if review['schema'] == JUDGE_SCHEMA else None
    if judge_result is not None:
        if 'items' in review:
            raise ValueError('A single-round verdict accepts clauses only')
        items, extras = _judge_decisions(review.get('clauses'), points, text)
        review = {'status': 'approved', 'items': items, 'basic_repeats': [], 'extra_errors': extras}
    elif 'clauses' in review or 'judge_clauses' in review:
        raise ValueError('An approved clause record accepts items only')
    if review.get('status')!='approved':
        raise ValueError('The rule review has not been approved')
    decisions=review.get('items',{})
    if not isinstance(decisions, dict) or set(decisions)!=set(points):
        raise ValueError('The rule review must cover every target rule change')
    score=0;detail=[]
    for key,point in points.items():
        item=decisions[key]
        if not isinstance(item, dict) or type(item.get('correct')) is not bool or not item.get('reason'):
            raise ValueError(f'{key}: missing semantic verdict or reason')
        quote=item.get('quote','')
        if not isinstance(quote, str) or (quote and quote not in text):
            raise ValueError(f'{key}: the quote is not verbatim from the submitted rules.md')
        if item['correct'] and not quote:
            raise ValueError(f'{key}: a correct verdict requires a verbatim quotation from the submission')
        award=point['weight'] if item['correct'] else 0
        score+=award
        detail.append({'id':key,**point,**item,'awarded':award})
    deductions=penalties(policy)
    for category in deductions:
        entries=review.get(category)
        if not isinstance(entries,list):raise ValueError(f'{category}must be an array of clause verdicts')
        for entry in entries:
            if (not isinstance(entry, dict) or not isinstance(entry.get('quote'), str)
                    or not entry['quote'] or entry['quote'] not in text or not entry.get('reason')):
                raise ValueError('Each deduction must quote verbatim from the submission and explain the independent rule claim')
            if entry.get('covered_by_item'):
                raise ValueError('An error covered by a target clause cannot also incur an extra deduction')
            if category=='basic_repeats' and not entry.get('baseline_basis'):
                raise ValueError('A baseline repetition must cite the corresponding public baseline rule')
    weight=next(iter(points.values()))['weight']
    correct=sum(item['correct'] for item in decisions.values())
    counts={category:len(review[category]) for category in deductions}
    deduction=sum(deductions[key]*count for key,count in counts.items())
    result = {'schema':'wr-rule-evaluation/0.1','status':'approved',
            'rubric':str(Path(policy).relative_to(Path(__file__).resolve().parents[1])),
            'rules_sha256':digest,
            'rules':{'score':max(0,score-deduction),
                     'reference_rules':len(points),'correct_rules':correct,
                     'rule_weight':weight,**counts},
            'items':detail,'basic_repeat_decisions':review['basic_repeats'],
            'extra_error_decisions':review['extra_errors']}
    if judge_result is not None:
        result['judge_clauses'] = judge_result['clauses']
        if 'rule_judge' in judge_result:
            result['rule_judge'] = judge_result['rule_judge']
    return result

def validate_evaluation(rules_path,evaluation,policy=POLICY):
    """Bind an imported evaluation to the actual rules using the clause evidence."""
    if not isinstance(evaluation,dict) or evaluation.get('schema')!='wr-rule-evaluation/0.1':
        raise ValueError('evaluation.schema must be wr-rule-evaluation/0.1')
    if evaluation.get('status')!='approved':
        return evaluation
    check_review_source(evaluation)
    if 'judge_clauses' in evaluation:
        review = {'schema': JUDGE_SCHEMA, 'clauses': evaluation['judge_clauses']}
        review['rules_sha256'] = evaluation.get('rules_sha256')
        checked = assess(rules_path, review, policy)
        if any(evaluation.get(key) != checked[key]
               for key in ('items', 'basic_repeat_decisions', 'extra_error_decisions', 'rules')):
            raise ValueError('evaluation does not match the judge verdicts and deductions')
        return evaluation
    items=evaluation.get('items')
    if not isinstance(items,list) or any(
        not isinstance(item,dict) or not isinstance(item.get('id'),str) for item in items
    ):
        raise ValueError('evaluation.items must be an array of approved clauses with IDs')
    decisions={item['id']:item for item in items}
    if len(decisions)!=len(items):
        raise ValueError('Clause IDs in evaluation.items must be unique')
    checked=assess(rules_path,{
        'schema':'wr-rule-decisions/0.1','status':'approved',
        'rules_sha256':evaluation.get('rules_sha256'),'items':decisions,
        'basic_repeats':evaluation.get('basic_repeat_decisions'),
        'extra_errors':evaluation.get('extra_error_decisions'),
    },policy)
    scores=evaluation.get('rules')
    if not isinstance(scores,dict) or any(
        scores.get(key)!=checked['rules'][key]
        for key in ('score','correct_rules','basic_repeats','extra_errors')
    ):
        raise ValueError('evaluation.rules does not match the approved clauses and deductions')
    return evaluation


def gemini_response_schema():
    schema = json.loads(RESPONSE_SCHEMA.read_text(encoding='utf-8'))
    # Gemini accepts a JSON Schema subset. assess() checks the cross-field
    # constraint and exact quotes against the submission after generation.
    schema.pop('$schema')
    properties = schema['properties']
    schema_id = properties['schema']
    schema_id.update(type='string', enum=[schema_id.pop('const')])
    properties['rules_sha256'].pop('pattern')
    clause = properties['clauses']['items']
    for keyword in ('if', 'then', 'else'):
        clause.pop(keyword)
    fields = clause['properties']
    targets = fields['target']['enum']
    fields['target'] = {'anyOf': [{'type': 'string', 'enum': [target for target in targets if target is not None]},
                                 {'type': 'null'}]}
    fields['quotes']['items'].pop('pattern')
    fields['reason'].pop('pattern')
    return schema


def request_judge(rules_path, base_url, api_key, *, baseline=BASELINE, endpoint=None):
    model_path = f'/models/{JUDGE_MODEL}:generateContent'
    url = endpoint or f'{base_url.rstrip("/")}{model_path}'
    if not urlsplit(url).path.endswith(model_path):
        raise RuleReviewError('judge_configuration', f'The Gemini endpoint path must end with {model_path}')
    try:
        prompt = judge_prompt(rules_path, baseline=baseline)
        schema = gemini_response_schema()
        body = {
            'contents': [{'role': 'user', 'parts': [{'text': prompt}]}],
            'generationConfig': {
                'responseMimeType': 'application/json',
                'responseJsonSchema': schema,
                'temperature': JUDGE_CONFIG['temperature'],
                'thinkingConfig': {'thinkingLevel': JUDGE_CONFIG['thinking_level']},
            },
        }
        request = Request(
            url,
            data=json.dumps(body, ensure_ascii=False).encode('utf-8'),
            headers={'Content-Type': 'application/json', 'x-goog-api-key': api_key},
        )
    except (OSError, ValueError, KeyError) as exc:
        raise RuleReviewError('judge_configuration', 'Could not read the judge input, schema, or API configuration') from exc

    try:
        with urlopen(request, timeout=120) as response:
            payload = json.load(response)
    except HTTPError as exc:
        raise RuleReviewError('judge_api_error', f'The judge API returned HTTP {exc.code}') from exc
    except (OSError, HTTPException) as exc:
        raise RuleReviewError('judge_api_error', f'The judge API request failed ({type(exc).__name__})') from exc
    except ValueError as exc:
        raise RuleReviewError('judge_invalid_response', 'The judge API response is not valid JSON') from exc

    try:
        candidate = payload['candidates'][0]
        finish = candidate.get('finishReason')
    except (AttributeError, IndexError, KeyError, TypeError) as exc:
        raise RuleReviewError('judge_invalid_response', 'The judge API returned no candidate verdict') from exc
    if finish != 'STOP':
        raise RuleReviewError('judge_incomplete_response', 'The judge candidate did not finish with STOP')
    try:
        parts = candidate['content']['parts']
        verdict = json.loads(''.join(part['text'] for part in parts if 'text' in part and not part.get('thought')))
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        raise RuleReviewError('judge_invalid_response', 'The judge did not return a parseable JSON verdict') from exc
    if not isinstance(verdict, dict) or verdict.get('schema') != JUDGE_SCHEMA:
        raise RuleReviewError('judge_invalid_response', f'The judge verdict must use {JUDGE_SCHEMA}')
    check_review_source(verdict)
    return {**verdict, 'rule_judge': JUDGE_CONFIG}


def request_rule_review(rules_path, *, baseline=BASELINE):
    base_url = os.environ.get('OMNIALE_GEMINI_BASE_URL') or 'https://generativelanguage.googleapis.com/v1beta'
    api_key = os.environ.get('OMNIALE_GEMINI_API_KEY') or os.environ.get('GEMINI_API_KEY')
    if not api_key:
        raise RuleReviewError('judge_configuration', 'The judge requires GEMINI_API_KEY or OMNIALE_GEMINI_API_KEY')
    return request_judge(rules_path, base_url, api_key, baseline=baseline,
                         endpoint=os.environ.get('GEMINI_ENDPOINT', '').strip() or None)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('rules', help='Submitted rules.md')
    p.add_argument('decisions', nargs='?', help='Private judge verdicts JSON or archived manual decisions')
    p.add_argument('--materials-dir', type=Path, default=BASELINE.parent,
                   help='Verified issued materials directory containing base-rules.md')
    mode = p.add_mutually_exclusive_group()
    mode.add_argument('--prompt', action='store_true', help='Print the private LLM judge input')
    mode.add_argument('--judge', action='store_true', help='Request and validate one Gemini Helium HIGH verdict')
    args = p.parse_args()
    if (args.prompt or args.judge) and args.decisions:
        p.error('--prompt and --judge do not take a decisions file')
    baseline = args.materials_dir / 'base-rules.md'
    if args.prompt:
        print(judge_prompt(args.rules, baseline=baseline))
        return
    if args.judge:
        try:
            verdict = request_rule_review(args.rules, baseline=baseline)
            assess(args.rules, verdict)
        except ValueError as exc:
            p.error(str(exc))
        print(json.dumps(verdict, ensure_ascii=False, indent=2))
        return
    if not args.decisions:
        p.error('provide a decisions file or use --prompt or --judge')
    result=assess(args.rules,json.loads(Path(args.decisions).read_text(encoding='utf-8-sig')))
    print(json.dumps(result,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
