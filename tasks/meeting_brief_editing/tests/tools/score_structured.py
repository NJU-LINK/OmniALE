"""Score the meeting brief from bounded short-answer and source measurements."""
import sys
import argparse
import json
from pathlib import Path
import re
import unicodedata

from interval_iou import interval_iou

TASK = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(TASK.parents[1] / 'evaluation'))
from semantic_verifier import candidate

RESOLVE_MAX = {'facts':45, 'speaker_audio':23, 'visual':17}
RESOLVE_DELIVERY_CHECKS = ('native_replay', 'duration', 'loudness_and_peak', 'captions_locatable')


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def normalized(text):
    # Strip layout and whitespace only. Minus signs, decimal points, and slash values are meaningful.
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC',text).casefold())


def entries(rows):
    result={row['id']:row for row in rows}
    if len(result) != len(rows):
        raise ValueError('Duplicate answer IDs')
    return result


def accepted(item, answer):
    if not isinstance(answer, str):
        return False
    candidate = normalized(answer)
    choices = {normalized(s) for s in item['accepted']}
    if candidate in choices:
        return True
    # Accept a bilingual parenthetical only when both sides are independently
    # listed as valid answers; never discard arbitrary parenthetical qualifiers.
    bilingual = re.fullmatch(r'(.+?)[（(]([^()（）]+)[）)]', candidate)
    if bilingual:
        return bilingual[1] in choices and bilingual[2] in choices
    return False


def tally(groups, results, status):
    points={}
    for group,maximum in groups.items():
        values=[r['fraction'] for r in results if r['group']==group]
        if not values:
            points[group]=None
        else:
            points[group]=maximum*sum(values)/len(values)
    return dict(code_max=sum(groups.values()), component_points=points,
                code_points=(sum(points.values()) if all(x is not None for x in points.values()) and status=='frozen' else None),
                status=status, details=results)


def score_resolve(oracle, rows, evidence, semantic_reviews=None):
    if evidence.get('method') != 'source-verified-render-v1' or evidence.get('case') != '10':
        raise ValueError('Expected measured AMI source/render evidence')
    result=[]
    semantic_reviews = semantic_reviews or {}
    unresolved_semantics = []
    answers=entries(rows)
    observed=entries(evidence['checks'])
    for item in oracle['checks']:
        key=item['id']
        ans=answers.get(key,{})
        measured=observed.get(key,{})
        audio = measured.get('audio',{})
        picture = measured.get('picture',{})
        ref_audio = item.get('audio_source_s',[])
        ref_picture = item.get('picture_source_s',[])
        def match(text, suffix=''):
            if accepted(item, text):
                return 'matched'
            request = candidate(TASK.name, item, text, suffix=suffix)
            if request is None:
                return 'answer_mismatch'
            verdict = semantic_reviews.get(request['id'])
            if verdict is None:
                unresolved_semantics.append(request)
                return 'semantic_pending'
            return 'semantic_' + verdict

        same_speaker = audio.get('verified_speaker') == item.get('speaker') and bool(ref_audio)
        audio_iou = interval_iou(ref_audio, audio.get('matched_source_s', [])) if same_speaker else 0.
        # Preserve partial credit for a correctly attributed source excerpt even when
        # its timing is slightly outside the former all-or-nothing 0.50 threshold.
        if ref_audio:
            result.append(dict(id=key, group='speaker_audio', fraction=audio_iou,
                               speaker_correct=same_speaker, source_iou=audio_iou))
        if item['group']=='facts':
            answer = ans.get('answer')
            how = match(answer)
            answer_ok = how in ('matched', 'semantic_equivalent')
            caption_visible = measured.get('caption_visible') is True
            caption_how = 'same_as_answer' if caption_visible else 'missing_or_conflicting'
            # The same numbered subtitle may use a different, independently correct paraphrase.
            if not caption_visible and measured.get('caption_text') and how not in ('answer_mismatch','semantic_different','semantic_uncertain'):
                caption_how = match(measured['caption_text'], ':caption')
                caption_visible = caption_how in ('matched', 'semantic_equivalent')
            fact_fraction = .8 * int(answer_ok) + .2 * int(answer_ok and caption_visible)
            result.append(dict(id=key, group='facts', fraction=fact_fraction, match=how,
                               answer_correct=answer_ok, caption_visible=caption_visible, caption_match=caption_how))
        if ref_picture:
            camera_correct = picture.get('cam') in item['cameras'] and picture.get('source_verified') is True
            source_iou = interval_iou(ref_picture, picture.get('matched_source_s', [])) if camera_correct else 0.
            output_iou = interval_iou(picture.get('output_s', []), measured.get('caption_output_s', []))
            # Score both source-camera fidelity and edit/caption alignment continuously.
            # Wrong/unverified cameras earn no visual points; either IoU can still
            # contribute when the other is imperfect.
            visual_fraction = (source_iou + output_iou) / 2 if camera_correct else 0.
            result.append(dict(id=key, group='visual', fraction=visual_fraction,
                               camera_correct=camera_correct, source_iou=source_iou,
                               output_iou=output_iou))
    report = tally(RESOLVE_MAX, result, oracle['status'])
    if unresolved_semantics:
        report['diagnostic_code_points'] = report['code_points']
        report['code_points'] = None
        report['semantic_candidates'] = unresolved_semantics
        report['pending'] = ['Semantic review required for ' + ', '.join(x['id'] for x in unresolved_semantics)]
    technical = evidence.get('technical', {})
    replay = 'timeline_replay' if 'timeline_replay' in technical else 'native_replay'
    checks = {name: technical.get(name) for name in (replay, *RESOLVE_DELIVERY_CHECKS[1:])}
    if any(value is not None and type(value) is not bool for value in checks.values()):
        raise ValueError('Technical checks must be booleans or pending')
    gate = False if False in checks.values() else None if None in checks.values() else True
    report.update(technical_checks=checks, engineering_gate=gate)
    if gate is not True:
        report['code_points'] = None
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('oracle',type=Path)
    parser.add_argument('answers',type=Path)
    parser.add_argument('artifact',type=Path,help='Organizer-side meeting evidence JSON')
    parser.add_argument('--semantic-decisions',type=json.loads,default={})
    args=parser.parse_args()
    key=read(args.oracle)
    evidence=read(args.artifact)
    scored=score_resolve(key, read(args.answers), evidence.get('evidence', evidence), args.semantic_decisions)
    print(json.dumps(scored,ensure_ascii=False,indent=2,allow_nan=False))
