"""Numeric matching kernels; event identity and matching policy stay upstream."""
import ctypes
import math


def finite_number(value):
    if not isinstance(value,(int,float)):return False
    try:return math.isfinite(value)
    except OverflowError:return False


def library_for(symbol):
    from .interval_ops import native_library
    try:library=native_library()
    except (RuntimeError,OSError):return None
    return library if hasattr(library,symbol) else None


def weighted_lcs(left,right,weights):
    if len(left)*len(right)<64:return None
    library=library_for('perfsage_weighted_lcs')
    if library is None:return None
    def token(value):return isinstance(value,str) or isinstance(value,tuple) and all(isinstance(v,str) for v in value)
    if not all(token(v) for v in list(left)+list(right)):return None
    keys={};values=[]
    def encode(rows):
        result=[]
        for name in rows:
            if name not in keys:
                value=weights[name]
                if not finite_number(value) or value<0:return None
                keys[name]=len(keys);values.append(value)
            result.append(keys[name])
        return result
    first,second=encode(left),encode(right)
    if first is None or second is None:return None
    a=(ctypes.c_int64*len(first))(*first);b=(ctypes.c_int64*len(second))(*second)
    w=(ctypes.c_double*len(values))(*values);out=ctypes.c_double()
    ip=ctypes.POINTER(ctypes.c_int64);dp=ctypes.POINTER(ctypes.c_double)
    function=library.perfsage_weighted_lcs
    function.argtypes=[ip,ctypes.c_size_t,ip,ctypes.c_size_t,dp,dp];function.restype=ctypes.c_int
    if function(a,len(first),b,len(second),w,ctypes.byref(out)):return None
    return out.value


def ordered_pairs(scores,minimum,secondary):
    n=len(scores);m=len(scores[0]) if n else 0
    if n*m<256 or any(len(row)!=m for row in scores):return None
    if secondary is not None and (len(secondary)!=n or any(len(row)!=m for row in secondary)):return None
    valid=lambda value:type(value) in (int,float) and finite_number(value)
    if not valid(minimum) or any(value is not None and not valid(value) for row in scores for value in row):return None
    if secondary is not None and any(not valid(value) for row in secondary for value in row):return None
    library=library_for('perfsage_ordered_pairs')
    if library is None:return None
    import numpy as np
    matrix=np.asarray([[float('nan') if v is None else v for v in row] for row in scores],dtype=np.float64)
    tie=np.asarray(secondary,dtype=np.float64) if secondary is not None else None
    output=np.empty((min(n,m),2),dtype=np.int64);count=ctypes.c_size_t()
    dp=ctypes.POINTER(ctypes.c_double);ip=ctypes.POINTER(ctypes.c_int64)
    function=library.perfsage_ordered_pairs
    function.argtypes=[dp,dp,ctypes.c_size_t,ctypes.c_size_t,ctypes.c_double,ip,ctypes.POINTER(ctypes.c_size_t)]
    function.restype=ctypes.c_int
    if function(matrix.ctypes.data_as(dp),tie.ctypes.data_as(dp) if tie is not None else None,
                n,m,minimum,output.ctypes.data_as(ip),ctypes.byref(count)):return None
    return [tuple(row) for row in output[:count.value].tolist()]
