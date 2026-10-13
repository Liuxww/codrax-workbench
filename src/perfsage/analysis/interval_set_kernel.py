"""Optional int64 union adapter; small or non-integral inputs stay reference."""
import ctypes
from numbers import Integral


def union_values(intervals):
    if not isinstance(intervals,(list,tuple)) or len(intervals)<128:return None
    from perfsage.interval_ops import native_library,LIMIT
    if any(not isinstance(v,Integral) or isinstance(v,bool) or abs(v)>LIMIT
           for span in intervals for v in span):return None
    try:library=native_library()
    except (RuntimeError,OSError):return None
    if not hasattr(library,'perfsage_interval_union'):return None
    import numpy as np
    data=np.asarray(intervals,dtype=np.int64).reshape(-1,2)
    output=np.empty_like(data);count=ctypes.c_size_t()
    pointer=ctypes.POINTER(ctypes.c_int64)
    function=library.perfsage_interval_union
    function.argtypes=[pointer,ctypes.c_size_t,pointer,ctypes.POINTER(ctypes.c_size_t)]
    function.restype=ctypes.c_int
    if function(data.ctypes.data_as(pointer),len(data),output.ctypes.data_as(pointer),ctypes.byref(count)):return None
    return output[:count.value].tolist()
