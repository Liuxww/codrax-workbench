from contextlib import nullcontext
from copy import deepcopy
import json

import pytest
from perfsage import native_unit
from perfsage.vnext.checkpoint_codec import encode,decode,SCHEMA
from perfsage.vnext.native_checkpoints import _save_outcome,_load_outcome,_resume_state
from test_native_execution_n01 import _job,_outcome


def outcome():
    value=_outcome(_job()['request'])
    block={'rows':[{'evidence':'证据'*300,'count':7,'nested':[True,None,1.5]}]*10}
    value['analysis']['shared']=block
    value['receipt']['payload']={'shared':deepcopy(block),'other':'keep'}
    return value


def test_storage_aliases_are_lossless_independent_and_smaller(tmp_path):
    value=outcome();before=deepcopy(value)
    request=_job()['request'];request['attempt']=value['attempt']
    ref=_save_outcome(tmp_path,request,value,nullcontext,lambda:False)
    raw=json.loads((tmp_path/'unit.json').read_bytes())
    assert raw['checkpoint_codec']==dict(schema=SCHEMA,receipt_payload_from_analysis=['shared'])
    assert 'shared' not in raw['receipt']['payload']
    assert ref['bytes']<len(json.dumps(value,ensure_ascii=False).encode())*.65
    restored=_load_outcome(ref)
    assert restored==value==before
    assert _resume_state(ref)==dict(previous=value['continuation'],completed_analysis=value['analysis'])
    restored['receipt']['payload']['shared']['rows'][0]['count']=99
    assert restored['analysis']['shared']['rows'][0]['count']==7


@pytest.mark.parametrize('left,right',[(True,1),(1,1.0),(0.0,-0.0),('1',1)])
def test_numerical_type_or_signed_zero_difference_is_never_deduplicated(left,right):
    value=outcome()
    value['analysis']['shared']['rows']=[left]*1000
    value['receipt']['payload']['shared']['rows']=[right]*1000
    assert encode(value,lambda:False)==value


def test_equal_dictionaries_with_different_order_and_nested_arrays_round_trip():
    value=outcome();value['receipt']['payload']['shared']=dict(reversed(list(value['analysis']['shared'].items())))
    assert decode(encode(value,lambda:False))==value


@pytest.mark.parametrize('mutate',[
    lambda v:v['checkpoint_codec'].update(schema='future'),
    lambda v:v['checkpoint_codec'].update(extra=True),
    lambda v:v['checkpoint_codec'].update(receipt_payload_from_analysis=['shared','shared']),
    lambda v:v['checkpoint_codec'].update(receipt_payload_from_analysis=['missing']),
    lambda v:v['checkpoint_codec'].update(receipt_payload_from_analysis=[1]),
    lambda v:v['receipt']['payload'].update(shared=[]),
    lambda v:v['analysis'].update(shared=42),
])
def test_invalid_storage_metadata_is_rejected(mutate):
    compact=encode(outcome(),lambda:False);mutate(compact)
    with pytest.raises(native_unit.NativeUnitRejected,match='shared-field'):decode(compact)


def test_cancelled_comparison_does_not_mutate_outcome():
    value=outcome();before=deepcopy(value)
    with pytest.raises(native_unit.NativeUnitCancelled):encode(value,lambda:True)
    assert value==before
