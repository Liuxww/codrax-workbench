import ctypes
import random
import numpy as np
import pytest
from perfsage.compact_metadata import reduce_chunk
from perfsage.interval_ops import native_library
from perfsage.analysis.decision_kernel import supports,_bound


@pytest.fixture(autouse=True)
def requires_kernel():
    if not supports('perfsage_compact_metadata'):pytest.skip('compact metadata kernel unavailable')


def records(count):
    dtype=np.dtype(dict(names=('stamp','tid','line','kind'),formats=('<i8','<i8','<u4','<u8'),
        offsets=(1,9,18,23),itemsize=35))
    rows=np.zeros(count,dtype=dtype);rng=random.Random(138)
    for index in range(count):
        rows[index]=(rng.randrange(-5,10),rng.randrange(-4,8),rng.randrange(0,2**32),rng.randrange(0,6))
    rows.flags.writeable=False
    return rows


def reference(rows):
    observed={};kinds={}
    for index,row in enumerate(rows):
        tid=int(row['tid']);value=(int(row['stamp']),int(row['line']))
        if tid:observed[tid]=min(observed.get(tid,value),value)
        kinds.setdefault(int(row['kind']),index)
    return [[[tid,*value] for tid,value in sorted(observed.items())],
            [[kind,index] for kind,index in sorted(kinds.items())]]


@pytest.mark.parametrize('count',[0,1,10,1000,65536])
def test_strided_unaligned_records_keep_ties_order_and_source_unchanged(count):
    rows=records(count);before=rows.tobytes()
    assert reduce_chunk(rows,'stamp','line',True)==reference(rows)
    assert reduce_chunk(rows,'stamp','line')==[reference(rows)[0],[]]
    assert rows.tobytes()==before


def test_unsupported_layout_preserves_reference_domain():
    assert reduce_chunk(records(10)[::2],'stamp','line',True) is None
    rows=np.zeros(4,dtype=[('stamp','>i8'),('tid','>i8'),('line','>u4'),('kind','>u8')])
    assert reduce_chunk(rows,'stamp','line',True) is None


def test_invalid_late_kind_does_not_publish_partial_result():
    rows=records(10).copy();rows['kind'][-1]=2**64-1
    assert reduce_chunk(rows,'stamp','line',True) is None
    library=native_library();vp=ctypes.c_void_p;size=ctypes.c_size_t
    function=_bound(library,'perfsage_compact_metadata',(vp,size,size,size,size,size,size,ctypes.POINTER(vp)))
    output=vp(123)
    assert function(rows.ctypes.data_as(vp),len(rows),35,9,1,18,23,ctypes.byref(output))==2
    assert output.value is None
    output=vp(123)
    assert function(rows.ctypes.data_as(vp),len(rows),35,30,1,18,23,ctypes.byref(output))==2
    assert output.value is None


def test_projection_failure_releases_owner(monkeypatch):
    from perfsage import compact_metadata as module
    bind=module._bound;released=[]
    def tracked(lib,name,args):
        function=bind(lib,name,args)
        if name=='perfsage_trace_result_view':return lambda *args:2
        if name=='perfsage_trace_result_free':
            def free(handle):released.append(bool(handle));function(handle)
            return free
        return function
    monkeypatch.setattr(module,'_bound',tracked)
    with pytest.raises(RuntimeError,match='invalid compact source metadata'):
        reduce_chunk(records(10),'stamp','line',True)
    assert released==[True]
