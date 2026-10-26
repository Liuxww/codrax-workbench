"""Lossless budget aliases, including real native reduction and continuation."""
from contextlib import nullcontext
from copy import deepcopy
import hashlib
import json
from pathlib import Path

import pytest

from perfsage import native_unit
from perfsage.vnext.checkpoint_codec import encode, decode, BUDGET_SCHEMA
from perfsage.vnext.native_checkpoints import _save_outcome, _load_outcome, durable_outcome
from test_checkpoint_shared_fields import outcome


def budget_outcome():
    value=outcome()
    budget={'queries':[{'id':str(i),'evidence':'证据'*100,'used':i} for i in range(20)],
            'unknown_extension':{'keep':[True,None,1.5,-0.0]}}
    value['receipt']['budget_receipt']=budget
    value['continuation']['budget_receipt']=deepcopy(budget)
    return value


def test_budget_roundtrip_preserves_independent_objects_and_input():
    value=budget_outcome();before=deepcopy(value)
    compact=encode(value,lambda:False)
    assert value==before
    assert compact['checkpoint_codec']['schema']==BUDGET_SCHEMA
    assert 'budget_receipt' not in compact['continuation']
    assert len(json.dumps(compact))<len(json.dumps(value))*.8
    restored=decode(compact)
    assert restored==value
    restored['continuation']['budget_receipt']['queries'][0]['used']=99
    assert restored['receipt']['budget_receipt']['queries'][0]['used']==0


@pytest.mark.parametrize('mode',['different','type','signed_zero','small','missing'])
def test_unequal_or_small_budgets_are_kept(mode):
    value=budget_outcome()
    if mode=='different':value['continuation']['budget_receipt']['queries'][-1]['used']=99
    if mode=='type':value['continuation']['budget_receipt']['queries'][-1]['used']=19.0
    if mode=='signed_zero':value['continuation']['budget_receipt']['unknown_extension']['keep'][-1]=0.0
    if mode=='small':
        value['continuation']['budget_receipt']={}
        value['receipt']['budget_receipt']={}
    if mode=='missing':del value['continuation']['budget_receipt']
    compact=encode(value,lambda:False)
    assert compact['checkpoint_codec']['schema']!='native-checkpoint-shared-fields/2'
    assert decode(compact)==value


def test_budget_only_alias_and_array_budget():
    value=budget_outcome();value['receipt']['payload']={}
    value['receipt']['budget_receipt']=value['receipt']['budget_receipt']['queries']
    value['continuation']['budget_receipt']=deepcopy(value['receipt']['budget_receipt'])
    compact=encode(value,lambda:False)
    assert compact['checkpoint_codec']['receipt_payload_from_analysis']==[]
    assert decode(compact)==value


def invalid_flag(v):v['checkpoint_codec']['continuation_budget_from_receipt']=1
def missing_source(v):del v['receipt']['budget_receipt']
def scalar_source(v):v['receipt']['budget_receipt']='invalid'
def duplicate_target(v):v['continuation']['budget_receipt']={}
def missing_continuation(v):del v['continuation']
def unknown_field(v):v['checkpoint_codec']['extra']=True
def false_flag(v):v['checkpoint_codec']['continuation_budget_from_receipt']=False
def missing_flag(v):del v['checkpoint_codec']['continuation_budget_from_receipt']


@pytest.mark.parametrize('mutate',[invalid_flag,false_flag,missing_flag,missing_source,scalar_source,
                                  duplicate_target,missing_continuation,unknown_field])
def test_invalid_alias_is_rejected_by_both_readers(tmp_path,mutate):
    from test_native_version_memory import request
    data=request(tmp_path/'inputs',2,1)
    ref=data['receipts'][0]
    value=json.loads(Path(ref['path']).read_bytes())
    budget=budget_outcome()['receipt']['budget_receipt']
    value['receipt']['budget_receipt']=budget
    value['continuation']={'budget_receipt':deepcopy(budget)}
    compact=encode(value,lambda:False);mutate(compact)
    with pytest.raises(native_unit.NativeUnitRejected,match='shared-field'):decode(compact)
    raw=json.dumps(compact,ensure_ascii=False,separators=(',',':')).encode()
    Path(ref['path']).write_bytes(raw)
    ref.update(bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest())
    with pytest.raises(native_unit.NativeUnitRejected,match='shared-field'):native_unit.reduce(data)


def test_mixed_old_and_new_checkpoints_duplicate_validation_and_resume(tmp_path):
    from test_native_version_memory import request
    data=request(tmp_path/'inputs',3,10,comparison=True)
    data['reduction_workspace']=str(tmp_path)
    documents=[]
    for ref in data['receipts']:
        value=json.loads(Path(ref['path']).read_bytes())
        value['receipt']['budget_receipt']=budget_outcome()['receipt']['budget_receipt']
        value['continuation']={'budget_receipt':deepcopy(value['receipt']['budget_receipt'])}
        raw=json.dumps(value,ensure_ascii=False,separators=(',',':')).encode()
        Path(ref['path']).write_bytes(raw)
        ref.update(bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest())
        documents.append(value)
    expected=native_unit.reduce(data)
    for ref,value in zip(data['receipts'][:2],documents):
        compact=encode(value,lambda:False)
        raw=json.dumps(compact,ensure_ascii=False,separators=(',',':')).encode()
        Path(ref['path']).write_bytes(raw)
        ref.update(bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest())
        # This fixture has minimal reference metadata; directly test codec here.
        assert decode(json.loads(raw))==value
    # Distinct bytes but identical complete receipt/analysis must still compare
    # equal through ReductionInputStore.load, not a hash-only shortcut.
    duplicate=deepcopy(data['receipts'][0]);duplicate['path']=str(tmp_path/'duplicate.json')
    raw=json.dumps(documents[0],ensure_ascii=True,indent=2).encode()
    Path(duplicate['path']).write_bytes(raw)
    duplicate.update(bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest())
    data['receipts'].insert(1,duplicate)
    assert native_unit.reduce(data)==expected
    documents[0]['receipt']['budget_receipt']['queries'][0]['used']=99
    raw=json.dumps(documents[0]).encode();Path(duplicate['path']).write_bytes(raw)
    duplicate.update(bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest())
    with pytest.raises(native_unit.NativeUnitRejected,match='conflicting duplicate'):native_unit.reduce(data)


def test_native_continuation_after_budget_alias(tmp_path):
    from test_checkpoint_shared_native import _long_dependency_request
    from test_native_window_oracle_parity import _continue_request
    request=_long_dependency_request(tmp_path)
    original=native_unit.execute(request)
    assert original['receipt']['budget_receipt']==original['continuation']['budget_receipt']
    reference=_save_outcome(tmp_path/'checkpoints',request,original,nullcontext,lambda:False)
    compact=json.loads(Path(reference['path']).read_bytes())
    assert compact['checkpoint_codec']['schema']==BUDGET_SCHEMA
    restored=_load_outcome(reference)
    assert restored==durable_outcome(original)
    expected=native_unit.execute(_continue_request(request,original))
    actual=native_unit.execute(_continue_request(request,restored))
    from test_checkpoint_subtrees import without_computation_stopwatch
    for key in ('analysis','receipt','continuation'):
        assert without_computation_stopwatch(actual[key])==without_computation_stopwatch(expected[key])


def test_cancelled_budget_comparison_leaves_original_unchanged():
    value=budget_outcome();before=deepcopy(value)
    with pytest.raises(native_unit.NativeUnitCancelled):encode(value,lambda:True)
    assert value==before


def test_cancellation_during_large_budget_comparison_leaves_input_unchanged():
    value=budget_outcome();value['receipt']['payload']={}
    value['receipt']['budget_receipt']=[{'index':i} for i in range(5000)]
    value['continuation']['budget_receipt']=deepcopy(value['receipt']['budget_receipt'])
    before=deepcopy(value);polls=[]
    def cancelled():
        polls.append(True)
        return len(polls)>=2
    with pytest.raises(native_unit.NativeUnitCancelled):encode(value,cancelled)
    assert len(polls)==2 and value==before


def test_v2_commit_failure_preserves_previous_checkpoint_and_resume(tmp_path):
    from contextlib import contextmanager
    from perfsage.vnext.native_checkpoints import _saved, _resume_state
    from test_native_execution_n01 import _job
    value=budget_outcome();request=_job()['request']
    request['attempt']=value['attempt']
    ref=_save_outcome(tmp_path,request,value,nullcontext,lambda:False)
    assert _saved(tmp_path,request,resume=True)==ref
    before=Path(ref['path']).read_bytes()
    @contextmanager
    def reject():
        raise RuntimeError('lease expired')
        yield
    with pytest.raises(RuntimeError,match='lease expired'):
        _save_outcome(tmp_path,request,value,reject,lambda:False)
    assert Path(ref['path']).read_bytes()==before
    assert _resume_state(ref)=={'previous':value['continuation'],'completed_analysis':value['analysis']}
    assert sorted(p.name for p in tmp_path.iterdir())==['unit.json','unit.reference.json']
