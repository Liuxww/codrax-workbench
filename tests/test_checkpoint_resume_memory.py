"""Resume retains its two existing fields without copying discarded payloads."""
from contextlib import nullcontext
import hashlib
import json
from pathlib import Path
import pytest
from perfsage import native_unit
from perfsage.vnext import checkpoint_codec, native_checkpoints
from test_checkpoint_budget_dedup import budget_outcome
from test_native_execution_n01 import _job


def saved(tmp_path):
    value=budget_outcome();request=_job()['request'];request['attempt']=value['attempt']
    reference=native_checkpoints._save_outcome(tmp_path,request,value,nullcontext,lambda:False)
    return reference,value


def test_resume_does_not_copy_receipt_payload_that_it_discards(tmp_path,monkeypatch):
    reference,value=saved(tmp_path);copies=[]
    original=checkpoint_codec.copy.deepcopy
    def observe(value):copies.append(True);return original(value)
    monkeypatch.setattr(checkpoint_codec.copy,'deepcopy',observe)
    result=native_checkpoints._resume_state(reference)
    assert result==dict(previous=value['continuation'],completed_analysis=value['analysis'])
    assert not copies
    # Independent loads remain independent, and the normal full-outcome reader
    # must still restore independently mutable receipt and continuation trees.
    result['previous']['budget_receipt']['queries'][0]['used']=999
    assert native_checkpoints._resume_state(reference)['previous']['budget_receipt']['queries'][0]['used']==0
    restored=native_checkpoints._load_outcome(reference)
    assert copies and restored==value
    restored['receipt']['payload']['shared']['rows'][0]['count']=99
    assert restored['analysis']['shared']['rows'][0]['count']==7
    restored['continuation']['budget_receipt']['queries'][0]['used']=999
    assert restored['receipt']['budget_receipt']['queries'][0]['used']==0


@pytest.mark.parametrize('corruption',['codec','missing','overlap','budget','identity','checksum'])
def test_resume_keeps_codec_integrity_and_identity_rejection(tmp_path,corruption):
    reference,_=saved(tmp_path);path=Path(reference['path']);raw=json.loads(path.read_bytes())
    if corruption=='codec':raw['checkpoint_codec']['schema']='foreign'
    elif corruption=='missing':raw['checkpoint_codec']['receipt_payload_from_analysis']=['absent']
    elif corruption=='overlap':raw['receipt']['payload']['shared']=[]
    elif corruption=='budget':raw['checkpoint_codec']['continuation_budget_from_receipt']=1
    elif corruption=='identity':raw['unit_identity']='foreign'
    else:raw['analysis']['shared']['rows'][0]['count']=999
    content=json.dumps(raw,ensure_ascii=False,separators=(',',':')).encode();path.write_bytes(content)
    if corruption!='checksum':reference.update(bytes=len(content),sha256=hashlib.sha256(content).hexdigest())
    with pytest.raises(native_unit.NativeUnitRejected):native_checkpoints._resume_state(reference)


def test_resume_projection_executes_identical_native_continuation(tmp_path):
    from test_checkpoint_shared_native import _long_dependency_request
    from test_native_window_oracle_parity import _continue_request
    request=_long_dependency_request(tmp_path)
    original=native_unit.execute(request)
    reference=native_checkpoints._save_outcome(tmp_path/'checkpoints',request,original,nullcontext,lambda:False)
    state=native_checkpoints._resume_state(reference)
    projected=dict(original,analysis=state['completed_analysis'],continuation=state['previous'])
    expected_request=_continue_request(request,original)
    actual_request=_continue_request(request,projected)
    assert actual_request==expected_request
    expected=native_unit.execute(expected_request)
    actual=native_unit.execute(actual_request)
    for key in ('analysis','receipt','continuation'):assert actual[key]==expected[key]
