"""Stream counter boundaries require no multi-gigabyte allocation."""
import pytest
import ctypes
import json
from types import SimpleNamespace

from perfsage import native_unit


def test_stream_counter_crosses_legacy_ceiling_without_changing_copy_limit():
    legacy=native_unit._MAX_RESULT_BYTES
    assert native_unit._stream_total(legacy-3,8)==legacy+5
    assert native_unit._MAX_RESULT_BYTES==legacy


def test_stream_counter_accepts_exact_signed_64_bit_boundary():
    limit=native_unit._MAX_STREAM_BYTES
    assert native_unit._stream_total(limit-8,8)==limit
    with pytest.raises(native_unit.NativeUnitRejected,match='64-bit'):
        native_unit._stream_total(limit-8,9)


@pytest.mark.parametrize('size',[0,-1,65537])
def test_stream_counter_rejects_invalid_chunk_before_copy(size):
    with pytest.raises(native_unit.NativeUnitRejected,match='chunk'):
        native_unit._stream_total(0,size)


def test_stream_counter_rejects_invalid_prior_count():
    with pytest.raises(native_unit.NativeUnitRejected,match='64-bit'):
        native_unit._stream_total(-1,1)


def test_python_callback_crosses_two_gib_with_bounded_copies(monkeypatch):
    from test_native_unit_boundary import Function
    chunk=ctypes.create_string_buffer(b'x'*65536)
    count=native_unit._MAX_RESULT_BYTES//65536+1
    total=count*65536
    header=json.dumps({'schema':'native-stream-result/1','streamed_bytes':total}).encode()
    buffer=ctypes.create_string_buffer(header);observed=[];freed=[]
    def call(data,size,flag,output,writer,context,observer,observer_context):
        for _ in range(count):assert writer(context,ctypes.addressof(chunk),65536)==0
        result=ctypes.cast(output,ctypes.POINTER(native_unit._Result)).contents
        result.data=ctypes.addressof(buffer);result.size=len(header);result.owner=123
        return 0
    library=SimpleNamespace(perfsage_analysis_unit_abi=Function(lambda:1),
        perfsage_execute_analysis_unit=Function(lambda *args:pytest.fail('buffered fallback')),
        perfsage_reduce_analysis_units=Function(lambda *args:pytest.fail('buffered fallback')),
        perfsage_analysis_unit_result_free=Function(freed.append),
        perfsage_analysis_unit_stream_abi=Function(lambda:1),
        perfsage_analysis_unit_stream64_abi=Function(lambda:1),
        perfsage_reduce_analysis_units_stream64=Function(call))
    monkeypatch.setattr(native_unit,'available_library',lambda:library)
    def consume(block):
        assert len(block)==65536
        observed.append(len(block))
    result=native_unit._invoke({},'perfsage_reduce_analysis_units',lambda:False,stream=consume)
    assert result['streamed_bytes']==sum(observed)==total>native_unit._MAX_RESULT_BYTES
    assert freed==[123]


@pytest.mark.parametrize('capability',[None,2])
def test_missing_or_incompatible_stream64_never_uses_buffered_fallback(monkeypatch,capability):
    from test_native_unit_boundary import Function,library
    value,state=library(monkeypatch)
    value.perfsage_analysis_unit_stream_abi=Function(lambda:1)
    if capability is not None:value.perfsage_analysis_unit_stream64_abi=Function(lambda:capability)
    with pytest.raises(native_unit.NativeUnitUnavailable):
        native_unit._invoke({},'perfsage_reduce_analysis_units',lambda:False,stream=lambda chunk:None)
    assert state['calls']==[] and state['freed']==[]


def one_chunk_library(monkeypatch,chunk,receipt_bytes):
    from test_native_unit_boundary import Function
    block=ctypes.create_string_buffer(chunk)
    raw=json.dumps({'schema':'native-stream-result/1','streamed_bytes':receipt_bytes}).encode()
    header=ctypes.create_string_buffer(raw);state={'freed':[],'callback':None}
    def call(data,size,flag,output,writer,context,observer,observer_context):
        result=ctypes.cast(output,ctypes.POINTER(native_unit._Result)).contents
        result.data=ctypes.addressof(header);result.size=len(raw);result.owner=123
        state['callback']=writer(context,ctypes.addressof(block),len(chunk))
        return 0
    value=SimpleNamespace(perfsage_reduce_analysis_units=Function(call),
        perfsage_reduce_analysis_units_stream64=Function(call),
        perfsage_analysis_unit_stream_abi=Function(lambda:1),
        perfsage_analysis_unit_stream64_abi=Function(lambda:1),
        perfsage_analysis_unit_result_free=Function(state['freed'].append))
    monkeypatch.setattr(native_unit,'available_library',lambda:value)
    return state


def test_short_write_is_rejected_before_counting_or_accepting_receipt(monkeypatch):
    state=one_chunk_library(monkeypatch,b'abc',3)
    with pytest.raises(native_unit.NativeUnitRejected,match='short write'):
        native_unit._invoke({},'perfsage_reduce_analysis_units',lambda:False,stream=lambda block:1)
    assert state=={'freed':[123],'callback':1}


@pytest.mark.parametrize('receipt_bytes,chunk',[(3.0,b'abc'),(True,b'a')])
def test_stream_receipt_requires_integer_byte_count(monkeypatch,receipt_bytes,chunk):
    state=one_chunk_library(monkeypatch,chunk,receipt_bytes)
    with pytest.raises(native_unit.NativeUnitRejected,match='length'):
        native_unit._invoke({},'perfsage_reduce_analysis_units',lambda:False,stream=lambda block:None)
    assert state['freed']==[123]


def test_invalid_writer_return_does_not_expose_payload_in_error(monkeypatch):
    payload=b'private synthetic evidence'
    state=one_chunk_library(monkeypatch,payload,len(payload))
    with pytest.raises(native_unit.NativeUnitRejected) as caught:
        native_unit._invoke({},'perfsage_reduce_analysis_units',lambda:False,stream=lambda block:block)
    assert payload.decode() not in str(caught.value)
    assert 'bytes' in str(caught.value)
    assert state['freed']==[123]
