"""Real old and negotiated C ABI streams encode identical business bytes."""
import ctypes
import json
from contextlib import contextmanager,nullcontext

import pytest

from perfsage import native_unit


def legacy_stream(request,*,reducing=False):
    library=native_unit.available_library();chunks=[]
    writer_type=ctypes.CFUNCTYPE(ctypes.c_int,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_size_t)
    def write(context,data,size):
        assert 0<size<=65536
        chunks.append(ctypes.string_at(data,size))
        return 0
    writer=writer_type(write);flag=ctypes.c_uint32();result=native_unit._Result()
    call=getattr(library,'perfsage_reduce_analysis_units_stream' if reducing else
                 'perfsage_execute_analysis_unit_stream')
    call.argtypes=(ctypes.c_char_p,ctypes.c_size_t,ctypes.POINTER(ctypes.c_uint32),
                   ctypes.POINTER(native_unit._Result),writer_type,ctypes.c_void_p)+(
                   (ctypes.c_void_p,ctypes.c_void_p) if reducing else ())
    call.restype=ctypes.c_int
    raw=json.dumps(request,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode()
    release=library.perfsage_analysis_unit_result_free
    release.argtypes=(ctypes.c_void_p,);release.restype=None
    try:
        args=(raw,len(raw),ctypes.byref(flag),ctypes.byref(result),writer,None)
        code=call(*args,None,None) if reducing else call(*args)
        size=native_unit._validate_result(result)
        header=json.loads(ctypes.string_at(result.data,size))
        assert code==0,header
        assert header['streamed_bytes']==sum(map(len,chunks))
        return b''.join(chunks)
    finally:
        if result.owner:release(result.owner)


def test_checkpoint_old_and_stream64_bytes_are_equal(tmp_path):
    from test_native_result_stream import execution_request
    request=execution_request(tmp_path)
    old=legacy_stream(dict(request,transport_codec='native-checkpoint-shared-fields/1',result_storage='checkpoint'))
    chunks=[];header=native_unit.execute_checkpoint(request,chunks.append)
    assert b''.join(chunks)==old
    assert header['streamed_bytes']==len(old)


def test_reduce_old_and_stream64_bytes_are_equal(tmp_path):
    from test_native_version_memory import request
    value=request(tmp_path/'input',2,4)
    value['reduction_workspace']=str(tmp_path)
    old=legacy_stream(value,reducing=True)
    chunks=[]
    header=native_unit._invoke(value,'perfsage_reduce_analysis_units',lambda:False,stream=chunks.append)
    assert b''.join(chunks)==old
    assert header['streamed_bytes']==len(old)


def test_real_stream_short_checkpoint_write_keeps_old_files(tmp_path,monkeypatch):
    from test_native_result_stream import execution_request
    from perfsage.vnext import native_checkpoints
    request=execution_request(tmp_path);saved=tmp_path/'saved';saved.mkdir()
    path=saved/(request['unit_identity']+'.json');path.write_bytes(b'previous checkpoint')
    reference=path.with_suffix('.reference.json');reference.write_bytes(b'previous reference')
    original=native_checkpoints.staged_binary
    @contextmanager
    def partial(destination):
        with original(destination) as (stream,commit):
            class ShortWriter:
                def write(self,chunk):return stream.write(chunk[:-1])
            yield ShortWriter(),commit
    monkeypatch.setattr(native_checkpoints,'staged_binary',partial)
    with pytest.raises(OSError,match='short write'):
        native_checkpoints._save_native_checkpoint(saved,request,nullcontext,lambda:False)
    assert path.read_bytes()==b'previous checkpoint'
    assert reference.read_bytes()==b'previous reference'
    assert not list(saved.glob('*.tmp'))
