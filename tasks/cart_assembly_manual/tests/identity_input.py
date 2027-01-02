"""Time-blind identity payload construction."""
import json
from pathlib import Path
import re

def hide_time(text):
    text = re.sub(r'\d{1,3}:[xX?]{1,2}', '[TIME_MASKED]', str(text))
    text = re.sub(r'\d{1,3}:[0-5]\d(?:\.\d+)?', '[TIME_MASKED]', str(text))
    text = re.sub(r'(?<![\w])\d+(?:\.\d+)?\s*(?:秒|分钟|分|s\b|seconds?\b)', '[TIME_MASKED]', text)
    text = re.sub(r'约?\d{3,}(?:\.\d+)?', '[VALUE_MASKED]', text)
    return text

def input_for(question, rows, question_text):
    events = [{'id': e['id'], 'title': e['title'], 'description': hide_time(e['description']),
               'modality': e['modality'], 'mappingHints': [hide_time(t) for t in e['mappingHints']]}
              for e in question['events']]
    blinded = []
    for row in rows:
        cells = row['cells']
        assert len(cells) in (4, 5)
        blinded.append({'rowId': row['rowId'], 'conclusionId': row['conclusionId'],
                        'conclusion': hide_time(cells[-3]['rawText']),
                        'observation': hide_time(cells[-1]['rawText']),
                        **({'phase': hide_time(cells[1]['rawText'])} if len(cells) == 5 else {})})
    return {'question': question['question'], 'questionText': question_text,
            'requiredEvents': events, 'submittedRows': blinded,
            'rules': json.loads((Path(__file__).parent / 'judge_prompts/EVENT_IDENTITY.json').read_bytes())['rules']}
