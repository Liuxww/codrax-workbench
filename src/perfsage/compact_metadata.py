"""Borrow mmap record blocks; native reduces identities without full sorting."""
import ctypes
from functools import lru_cache
import numpy as np
from .analysis.decision_kernel import _bound

_VP=ctypes.c_void_p
_IP=ctypes.POINTER(ctypes.c_int64)


@lru_cache(maxsize=8)
def _available(library):
    return (all(hasattr(library,name) for name in ('perfsage_compact_metadata',
        'perfsage_trace_result_view','perfsage_trace_result_free')) and
        hasattr(library,'perfsage_compact_metadata_abi') and
        _bound(library,'perfsage_compact_metadata_abi',())()==1)


def reduce_chunk(rows,stamp_key,line_key,with_kinds=False):
    from .interval_ops import native_library
    try:library=native_library()
    except (RuntimeError,OSError):return None
    if not _available(library):return None
    fields=rows.dtype.fields;stride=rows.dtype.itemsize
    for name,kind,size in (('tid','i',8),(stamp_key,'i',8),(line_key,'u',4)):
        dtype=fields[name][0]
        if dtype.kind!=kind or dtype.itemsize!=size or not dtype.isnative:return None
    if with_kinds:
        dtype=fields['kind'][0]
        if dtype.kind!='u' or dtype.itemsize!=8 or not dtype.isnative:return None
    if not rows.flags.c_contiguous:return None
    offsets=[fields[name][1] for name in ('tid',stamp_key,line_key)]
    offsets.append(fields['kind'][1] if with_kinds else stride)
    handle=_VP()
    function=_bound(library,'perfsage_compact_metadata',(_VP,ctypes.c_size_t,
        ctypes.c_size_t,ctypes.c_size_t,ctypes.c_size_t,ctypes.c_size_t,ctypes.c_size_t,ctypes.POINTER(_VP)))
    free=_bound(library,'perfsage_trace_result_free',(_VP,));free.restype=None
    view=_bound(library,'perfsage_trace_result_view',(_VP,ctypes.c_int64,ctypes.POINTER(_IP),ctypes.POINTER(ctypes.c_size_t)))
    try:
        if function(rows.ctypes.data_as(_VP),len(rows),stride,*offsets,ctypes.byref(handle)):return None
        output=[]
        for index,width in enumerate((3,2)):
            pointer,count=_IP(),ctypes.c_size_t()
            if view(handle,index,ctypes.byref(pointer),ctypes.byref(count)):
                raise RuntimeError('invalid compact source metadata')
            column=(np.ctypeslib.as_array(pointer,shape=(count.value,)).reshape(-1,width)
                    if count.value else np.empty((0,width),dtype=np.int64))
            output.append([row for start in range(0,len(column),256)
                           for row in column[start:start+256].tolist()])
        return output
    finally:
        if handle:free(handle)
