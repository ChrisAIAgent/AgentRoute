import json

import pytest

from scripts.shadow_ab import freeze, prepare, reveal, validate_case, verify
from scripts import shadow_ab


def test_freeze_is_local_and_rejects_tampering(tmp_path, monkeypatch):
    case = {'project_id':1,'start_after_id':7,'before_through_id':11,'outcome_through_id':15,
            'before_shot_ids':['a'*32]}
    def fetch(_origin,_token,path,params):
        if path.endswith('/plan-edits'):
            assert params['through_id']==11
            return json.dumps({'items':[{'project_id':1,'id':11,'state':'undone','orphaned_at':'later'}],
                               'has_more':False}).encode()
        if params.get('raw'):
            return b'a png payload'
        return b'{"plan_edit_id":11,"content_type":"image/png"}'
    monkeypatch.setattr(shadow_ab,'fetch',fetch)
    run=tmp_path/'trial'
    prepare('http://127.0.0.1:18224','fixture',run,case)
    evidence=json.loads((run/'evidence.json').read_bytes())
    assert evidence['events']==[{'project_id':1,'id':11}]
    assert evidence['shots'][0]['event_id']==11
    prediction=tmp_path/'input.txt'
    prediction.write_text('Discuss the conflicting depot window')
    key=b'x'*32
    freeze(run,prediction,key)
    assert verify(run,key)==case
    with pytest.raises(FileExistsError):
        freeze(run,prediction,key)
    with (run/'evidence.json').open('ab') as stream:
        stream.write(b' ')
    with pytest.raises(ValueError):
        verify(run,key)


@pytest.mark.parametrize('case',[{'project_id':0,'start_after_id':0,'before_through_id':1,'outcome_through_id':2},
                                  {'project_id':1,'start_after_id':0,'before_through_id':2,'outcome_through_id':2}])
def test_case_rejects_invalid_boundaries(case):
    with pytest.raises(ValueError):
        validate_case(case)


def test_paired_evidence_and_reveal_require_each_local_freeze(tmp_path, monkeypatch):
    origin = 'http://127.0.0.1:18224'
    case = {'project_id':1, 'start_after_id':5, 'before_through_id':9, 'outcome_through_id':12}
    calls = []

    def fetch(_origin, token, _path, params):
        calls.append((token, params['after_id'], params['through_id']))
        return json.dumps({'items':[{'project_id':1, 'id':params['through_id']}], 'has_more':False}).encode()

    monkeypatch.setattr(shadow_ab, 'fetch', fetch)
    a, b = tmp_path/'a', tmp_path/'b'
    prepare(origin, 'a', a, case)
    prepare(origin, 'b', b, case)
    assert (a/'evidence.json').read_bytes() == (b/'evidence.json').read_bytes()
    with pytest.raises(FileNotFoundError):
        reveal(origin, 'a', a, b'a'*32)
    prediction = tmp_path/'prediction.txt'
    prediction.write_text('Keep both stops on the same vehicle')
    freeze(a, prediction, b'a'*32)
    with pytest.raises(ValueError):
        reveal(origin, 'a', a, b'b'*32)
    assert calls == [('a',5,9), ('b',5,9)]
    freeze(b, prediction, b'b'*32)
    reveal(origin, 'a', a, b'a'*32)
    reveal(origin, 'b', b, b'b'*32)
    assert calls[-2:] == [('a',9,12), ('b',9,12)]
    assert (a/'outcome.json').read_bytes() == (b/'outcome.json').read_bytes()
