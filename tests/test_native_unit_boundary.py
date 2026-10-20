"""Ownership and cancellation of the single-call production ABI.

These boundary tests use a fake C callable; final acceptance must additionally
exercise the built DLL and the real workbench/CLI paths.
"""
import ctypes
import json
from types import SimpleNamespace
import pytest
from perfsage import native_unit


class Function:
    def __init__(self, call):self.call=call
    def __call__(self,*args):return self.call(*args)


def library(monkeypatch,raw=b'{"status":"completed"}',code=0,late_cancel=False):
    state=dict(calls=[],freed=[])
    buffer=ctypes.create_string_buffer(raw)
    def execute(data,size,flag,output):
        state['calls'].append(json.loads(ctypes.string_at(data,size)))
        value=ctypes.cast(output,ctypes.POINTER(native_unit._Result)).contents
        value.data=ctypes.addressof(buffer);value.size=len(raw);value.owner=123
        if late_cancel:ctypes.cast(flag,ctypes.POINTER(ctypes.c_uint32)).contents.value=1
        return code
    value=SimpleNamespace(perfsage_analysis_unit_abi=Function(lambda:1),
        perfsage_execute_analysis_unit=Function(execute),perfsage_reduce_analysis_units=Function(execute),
        perfsage_analysis_unit_result_free=Function(lambda owner:state['freed'].append(owner)),
        _codrax_artifact_digest='a'*64)
    monkeypatch.setattr('perfsage.interval_ops.native_library',lambda:value)
    return value,state


def test_complete_request_is_one_call_and_releases_result(monkeypatch):
    _,state=library(monkeypatch)
    request={'unit_identity':'unit','manifest':{'sources':[{'source_id':'目标'}]}}
    assert native_unit.execute(request)=={'status':'completed'}
    assert state=={'calls':[request],'freed':[123]}


def test_native_json_buffer_is_released_before_python_tree_allocation(monkeypatch):
    _,state=library(monkeypatch,raw=b'{"rows":["retained evidence"]}')
    loads=json.loads
    def observe(value,*args,**kwargs):
        if isinstance(value,str):
            assert state['freed']==[123]
        return loads(value,*args,**kwargs)
    monkeypatch.setattr(native_unit.json,'loads',observe)
    assert native_unit.reduce({})=={'rows':['retained evidence']}
    assert state['freed']==[123]


@pytest.mark.parametrize('raw,code,error',[(b'[]',0,native_unit.NativeUnitRejected),
    (b'not JSON',0,native_unit.NativeUnitRejected),(b'\xff',0,native_unit.NativeUnitRejected),
    (b'{"error":"invalid scope"}',2,native_unit.NativeUnitRejected),(b'',4,MemoryError)])
def test_every_error_releases_native_ownership(monkeypatch,raw,code,error):
    _,state=library(monkeypatch,raw=raw,code=code)
    with pytest.raises(error):native_unit.execute({})
    assert state['freed']==[123]


def test_cancel_before_call_does_not_compute(monkeypatch):
    _,state=library(monkeypatch)
    with pytest.raises(native_unit.NativeUnitCancelled):native_unit.execute({},cancelled=lambda:True)
    assert state=={'calls':[],'freed':[]}


def test_late_success_cannot_publish_after_cancellation(monkeypatch):
    _,state=library(monkeypatch,late_cancel=True)
    with pytest.raises(native_unit.NativeUnitCancelled):native_unit.execute({})
    assert len(state['calls'])==1 and state['freed']==[123]


def test_incompatible_abi_is_rejected_without_fallback(monkeypatch):
    value,state=library(monkeypatch)
    value.perfsage_analysis_unit_abi=Function(lambda:99)
    with pytest.raises(native_unit.NativeUnitUnavailable):native_unit.execute({})
    assert not state['calls']


def test_cancellation_observer_error_preserves_original_failure(monkeypatch):
    _,state=library(monkeypatch)
    calls=[0]
    def cancelled():
        calls[0]+=1
        if calls[0]>1:raise OSError('owner storage unavailable')
        return False
    with pytest.raises(OSError,match='owner storage'):native_unit.execute({},cancelled=cancelled)
    assert state['freed']==[123]


def test_inflight_cancel_reaches_native_and_reclaims_owner(monkeypatch):
    from threading import Event
    value,state=library(monkeypatch)
    entered=Event();pause=Event();original=value.perfsage_execute_analysis_unit.call
    def waiting(data,size,flag,output):
        entered.set()
        pointer=ctypes.cast(flag,ctypes.POINTER(ctypes.c_uint32))
        while not pointer.contents.value:pause.wait(.01)
        return original(data,size,flag,output)
    value.perfsage_execute_analysis_unit.call=waiting
    with pytest.raises(native_unit.NativeUnitCancelled):
        native_unit.execute({},cancelled=entered.is_set)
    assert len(state['calls'])==1 and state['freed']==[123]
