from copy import deepcopy
from perfsage.vnext import hypothesis_validation as module
from test_hypothesis_validation_boundaries import finding, complete, negative, LOAD


def test_validation_indexes_each_row_once_and_keeps_inputs(monkeypatch):
    rows=[complete(finding('a',[dict(LOAD,function='draw'),dict(LOAD,function='layout')])),
          negative(complete(finding('b',[]))),finding('c',[])]
    before=deepcopy(rows);calls=[];original=module._supported
    def record(row):calls.append(row['observation_id']);return original(row)
    monkeypatch.setattr(module,'_supported',record)
    result=module.validate(rows,{'representative_observation_ids':['a']},3,3)
    assert len(result['matrix'])==6
    assert calls==['a','b','c']
    assert rows==before


def test_new_validation_call_sees_changed_evidence():
    rows=[finding('a',[LOAD]),complete(finding('b',[]))]
    plan={'representative_observation_ids':['a']}
    first=module.validate(rows,plan,1)
    negative(rows[1])
    second=module.validate(rows,plan,1)
    assert first['matrix'][1]['status']=='insufficient'
    assert second['matrix'][1]['status']=='refuted'
