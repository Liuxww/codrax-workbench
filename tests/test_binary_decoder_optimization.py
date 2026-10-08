import struct

import pytest

from perfsage.sys_trace import Field, SysTraceError, _compile_field_value, _field_value, _integer
from perfsage.stage_cache_vnext import StageCache
from perfsage.analysis_state import fingerprint
from perfsage.query_runtime import SourceQueryRuntime


@pytest.mark.parametrize('size', [1,2,4,8])
@pytest.mark.parametrize('signed', [False,True])
def test_integer_decoders_preserve_full_range_and_pointer_rendering(size,signed):
    limit=1<<(size*8-(1 if signed else 0))
    for value in (-(limit) if signed else 0,0,limit-1):
        data=b'prefix'+value.to_bytes(size,'little',signed=signed)+b'suffix'
        field=Field('int','value',6,size,signed)
        assert _integer(data,field)==int.from_bytes(data[6:6+size],'little',signed=signed)
        assert _compile_field_value(field)(data)==str(value)
        pointer=Field('void *','caller',6,size,signed)
        assert _compile_field_value(pointer)(data)=='0x%x'%value


@pytest.mark.parametrize('field',[
    Field('char[8]','name',0,8,False),Field('__data_loc char[]','buf',0,4,False),
    Field('int','broken',-1,4,True),Field('int','unsupported',0,3,False),
    Field('int','beyond',20,4,False),Field('char[30]','beyond',0,30,False)])
def test_compiled_decoder_keeps_string_and_malformed_record_contract(field):
    data=struct.pack('<I',8|(4<<16))+b'junk'+b'a\xff\0b'
    try:
        expected=_field_value(data,field)
    except SysTraceError as error:
        with pytest.raises(SysTraceError) as actual:
            _compile_field_value(field)(data)
        assert str(actual.value)==str(error)
    else:
        assert _compile_field_value(field)(data)==expected


@pytest.mark.parametrize('inline', [0,10000])
def test_canonical_payload_checksum_and_old_cache_identity(tmp_path,inline,monkeypatch):
    import perfsage.stage_cache_vnext as module
    value={'unicode':'\u4e2d\u6587','nested':[(1,2),{'float':0.125,'null':None}]}
    expected=fingerprint(value)
    calls=[]
    original=module.encode
    def encode(payload):
        calls.append(payload)
        return original(payload)
    monkeypatch.setattr(module,'encode',encode)
    cache=StageCache(tmp_path/'cache.sqlite',inline_bytes=inline)
    saved=cache._prepare_store('a'*64,value)
    # Streaming replaces the full-string encoder; semantic bytes and the old
    # cache checksum remain the contract, not a call to that implementation.
    assert not calls and saved['checksum']==expected
    cache.state.put('a'*64,saved)
    assert cache._lookup_key('a'*64)[0]=={'unicode':'\u4e2d\u6587','nested':[[1,2],{'float':0.125,'null':None}]}


def test_owned_noncompact_generation_reuses_and_evicts_numeric_indexes():
    ids=[]
    def query(raw,queries,backend):
        ids.append(raw['_fact_query_index'])
        return []
    first={'_query_index_owned':True}
    second={'_query_index_owned':True}
    with SourceQueryRuntime(1,query) as runtime:
        runtime.query(first,[],'numpy')
        runtime.query(first,[],'numpy')
        assert ids[0] is ids[1]
        runtime.query(second,[],'numpy')
        assert '_fact_query_index' not in first
        runtime.query(first,[],'numpy')
        assert ids[-1] is not ids[0]
    assert '_fact_query_index' not in first
