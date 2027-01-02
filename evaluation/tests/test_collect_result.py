import json
from pathlib import Path
import subprocess
import sys

import pytest

from host.collect_result import collect


def put(path, data):
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(json.dumps(data), encoding='utf-8-sig')


def test_split_receipts_and_real_zero(tmp_path):
    src = tmp_path / 'eval'
    files = {'eval_result.json': {'status': 'hard_gate_failed', 'score': 0, 'task_id': 'task'},
             'raw.json': {'score': 88}, 'details.json': [{'id': 1, 'verdict': 'partial'}],
             'receipts/judge_a.json': {'checklist': ['yes', 'no']}, 'other/judge_a.json': [1]}
    for name, data in files.items():
        put(src / name, data)
    before = {k: (src / k).read_bytes() for k in files}
    out = tmp_path / 'archive'
    result = json.loads(collect(src, out).read_bytes())
    assert result['reports'] == files and result['primary'] == 'eval_result.json'
    assert result['score'] == 0 and result['status'] == 'hard_gate_failed'
    assert before == {k: (src / k).read_bytes() for k in files}
    with pytest.raises(FileExistsError):
        collect(src, out)
    with pytest.raises(ValueError):
        collect(src, src / 'copy')


@pytest.mark.parametrize('name,field', [('result.json', 'score'), ('RESULT_v3_gemini4.json', 'final_score'),
                                       ('evaluation.json', 'total_score'), ('score-hungarian-gemini4.json', 'score'),
                                       ('score.json', 'score_100')])
def test_inline(tmp_path, name, field):
    src = tmp_path / 'eval'
    report = {field: 73.125, 'events': [{'score': 1}]}
    put(src / name, report)
    result = json.loads(collect(src, tmp_path / 'collected').read_bytes())
    assert result['score'] == 73.125 and result['reports'][name] == report


@pytest.mark.parametrize('extra', [{'status':'pending_judge'}, {'status':'infrastructure_error'},
                                  {'score_complete':False}, {'validation_only':True}, {'score':None}])
def test_no_fallback_to_sidecar(tmp_path, extra):
    src = tmp_path / 'eval'
    put(src / 'result.json', {'score':0, **extra})
    put(src / 'raw.json', {'score':100})
    assert json.loads(collect(src, tmp_path / 'out').read_bytes())['score'] is None


def test_ambiguous(tmp_path):
    src, out = tmp_path / 'eval', tmp_path / 'out'
    put(src / 'result.json', {'score': 1, 'score_100': 100})
    put(src / 'score.json', {'score': 0})
    for args in ({}, {'primary':'result.json'}, {'primary':'../score.json'}):
        with pytest.raises(ValueError):
            collect(src, out, **args)
    assert not out.exists()
    result = json.loads(collect(src, out, primary='result.json', score_field='score_100').read_bytes())
    assert result['score'] == 100 and len(result['reports']) == 2


@pytest.mark.parametrize('bad', ['{"score": true}', '{"score": NaN}', '{"score": 0, "score": 1}', '{'])
def test_reject_bad_input(tmp_path, bad):
    src = tmp_path / 'eval'
    src.mkdir()
    (src / 'result.json').write_text(bad, encoding='utf-8')
    with pytest.raises(ValueError):
        collect(src, tmp_path / 'out')
    assert not (tmp_path / 'out').exists()


def test_real_scorer(tmp_path):
    root = Path(__file__).resolve().parents[2]
    src = tmp_path / 'eval'
    src.mkdir()
    events = [dict(event_id=f'E{group}_{i:02}', start_sec=None, pitches=[])
              for group, count in enumerate((14, 13, 14, 13, 9), 1) for i in range(1, count + 1)]
    (tmp_path / 'submission').mkdir()
    (tmp_path / 'submission/reconstructed_notes.json').write_text(json.dumps({'events':events}), encoding='utf-8')
    subprocess.run([sys.executable, str(root/'tasks/guitar_masked_note_recovery/tests/evaluator.py'),
                    '--submission', str(tmp_path/'submission'), '--output', str(src/'score.json')], check=True)
    result = json.loads(collect(src, tmp_path/'out').read_bytes())
    assert (result['status'],result['score']) == ('score_complete',0)


def test_real_split_scorer(tmp_path):
    root = Path(__file__).resolve().parents[2]
    (tmp_path / 'submission').mkdir()
    src = tmp_path / 'eval'
    process = subprocess.run([sys.executable, str(root/'tasks/character_rigging_and_animation/tests/evaluator.py'),
                              str(tmp_path/'submission'), '--out', str(src)])
    assert process.returncode == 1
    result = json.loads(collect(src, tmp_path/'out').read_bytes())
    assert (result['status'], result['score']) == ('hard_gate_failed', 0)
    assert set(result['reports']) == {'eval_result.json', 'details.json'}
