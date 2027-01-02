"""Score the meeting brief from bounded short-answer and source measurements."""
import sys
import os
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


# Full-string grammars for short Chinese answers. Never search for a positive
# substring in a longer answer (which can reverse or qualify the conclusion).
FORMS = {
    'V10-01': r'(?:原型|遥控器)?(?:主要)?(?:靠|使用|采用|通过|依靠)?语音(?:识别|控制|输入)(?:进行输入|输入)?',
    'V10-02': r'(?:(?:黄色|黄色的)?底座)?(?:是|用于|用来|用作|可以|能|就是|可用于)?(?:给|为)?(?:遥控器|设备)?(?:充电|充电座|充电底座|充电用)',
    'V10-03': r'(?:面向|主要面向|针对|适合|目标是)?(?:年龄)?(?:偏小|较小|较年轻|年轻|低龄)(?:的)?(?:用户|人群|消费者|受众|客户|群体)',
    'V10-04': r'(?:(?:重算|重新计算|修正|更正)后)?(?:的)?(?:成本|总成本|单价)?(?:为|是|为每个|:)?(?:11[.]60?欧元|€11[.]60?|11欧元60欧分)',
    'V10-05': r'(?:成本|总成本|重算后的成本)?(?:低于|未超出|未超过|小于|不到)(?:12[.]50?欧元的?)?预算(?:上限)?',
    'V10-06': r'(?:外壳)?(?:用|采用|使用|打算用|计划用)?(?:一种)?(?:(?:带有|有|具有)?橡胶(?:质感|手感|触感)的?)?(?:新型)?乳胶(?:材料)?',
    'V10-07': r'(?:可能|可能会|会)?(?:流失(?:部分|潜在)?(?:顾客|客户|用户)|缩小(?:潜在)?(?:客户群|用户群)|限制(?:潜在)?客户(?:范围|群体))(?:[,、]?(?:并|进而|从而)?(?:影响|降低|压低|限制|减少)(?:销量|销售量|销售额)(?:和利润|与利润)?)?',
    'V10-08': r'(?:会议|团队|大家|与会者)?(?:一致)?(?:认为|确认)?(?:该)?(?:产品)?(?:可以|能够|可|同意|决定|最终决定)(?:上市|投放市场|推向市场)',
}

def accepted(item, answer):
    if not isinstance(answer, str):
        return False
    candidate = normalized(answer).rstrip('。.')
    if item['id'] in FORMS and re.fullmatch(FORMS[item['id']], candidate):
        return True
    choices = {normalized(s).rstrip('。.') for s in item['accepted']}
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
            # A single evidence claim selects one reviewed interval on the actual camera.
            windows = item['picture_source_by_camera'].get(picture.get('cam'), [])
            source_iou = max((interval_iou([w], picture.get('matched_source_s', [])) for w in windows), default=0.) if camera_correct else 0.
            output_iou = interval_iou(picture.get('output_s', []), measured.get('caption_output_s', []))
            # Score both source-camera fidelity and edit/caption alignment continuously.
            # Wrong/unverified cameras earn no visual points; either IoU can still
            # contribute when the other is imperfect.
            visual_fraction = (source_iou + output_iou) / 2 if camera_correct else 0.
            result.append(dict(id=key, group='visual', fraction=visual_fraction,
                               camera_correct=camera_correct, source_iou=source_iou,
                               output_iou=output_iou))
    report = tally(RESOLVE_MAX, result, oracle['status'])
    if unresolved_semantics and os.environ.get('OMNIALE_VARIANT_SEMANTIC_REVIEW') == '0':
        # Optional offline portable profile: keep potential paraphrases visible
        # without requiring a network semantic review pass.
        report['unmatched_for_review'] = unresolved_semantics
        for row in result:
            for field in ('match', 'caption_match'):
                if row.get(field) == 'semantic_pending':
                    row[field] = 'unmatched_offline'
    elif unresolved_semantics:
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
