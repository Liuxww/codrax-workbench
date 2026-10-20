from copy import deepcopy
import json
import pytest
from perfsage.vnext.checkpoint_evidence import encode,decode


def fixture():
    record={'name':'function'*40,'start_ns':10**18,'end_ns':10**18+100,
        'states_ns':{'running':100},'id':[1,2]}
    return {'receipt':{'findings':[{'result':{'functions':[deepcopy(record),{'name':'small'}]}}
        for _ in range(3)]},'fingerprint':'same'}


def test_pool_roundtrip_preserves_json_and_independent_mutability():
    original=fixture();before=deepcopy(original);encoded=encode(original)
    assert original==before
    assert len(encoded['receipt_codec']['pool'])==1
    assert len(json.dumps(encoded))<len(json.dumps(original))
    restored=decode(json.loads(json.dumps(encoded)))
    assert restored==original['receipt']
    restored['findings'][0]['result']['functions'][0]['states_ns']['running']=0
    assert restored['findings'][1]['result']['functions'][0]['states_ns']['running']==100
    assert decode(encoded)==original['receipt']
    assert decode(encoded)==decode(encoded)


def test_old_and_unique_checkpoints_remain_compatible():
    original=fixture();original['receipt']['findings']=original['receipt']['findings'][:1]
    assert encode(original) is original
    assert decode(original)==original['receipt']


def test_corrupt_reference_and_unknown_version_are_rejected():
    encoded=encode(fixture())
    encoded['receipt']['findings'][0]['result']['functions'][0]=[1,-1]
    with pytest.raises(ValueError,match='invalid'):decode(encoded)
    encoded['receipt_codec']['version']='future'
    with pytest.raises(ValueError,match='unsupported'):decode(encoded)
