"""Immutable numeric span index; source records and identities stay caller-owned."""
import ctypes
import math

LIMIT=(1<<63)-1


def _integer(value):
    return type(value) is int and -LIMIT-1<=value<=LIMIT


def _floating(value):
    return ((type(value) is float and math.isfinite(value))
            or (type(value) is int and abs(value)<=2**53))


class SpanIndex:
    def __init__(self,library,handle,floating=False):
        self.library=library
        self.handle=handle
        self.floating=floating
        suffix='_f64' if floating else ''
        self._free=getattr(library,'perfsage_span_index_free'+suffix)
        self._query=getattr(library,'perfsage_span_index_query'+suffix)

    def __del__(self):
        if self.handle:self._free(self.handle)

    def query(self,start,end,include_end):
        valid=_floating if self.floating else _integer
        if not valid(start) or not valid(end):return None
        output=ctypes.POINTER(ctypes.c_int64)();count=ctypes.c_size_t()
        code=self._query(self.handle,start,end,int(bool(include_end)),
            ctypes.byref(output),ctypes.byref(count))
        if code:raise RuntimeError('native span query rejected input: '+str(code))
        try:
            if not count.value:return []
            import numpy as np
            return np.ctypeslib.as_array(output,shape=(count.value,)).tolist()
        finally:
            if output:self.library.perfsage_span_result_free(output)


def build(rows):
    if len(rows)<128:return None
    from .interval_ops import native_library
    try:library=native_library()
    except (RuntimeError,OSError):return None
    if not all(hasattr(library,name) for name in ('perfsage_span_index_create','perfsage_span_index_free',
            'perfsage_span_index_query','perfsage_span_result_free')):return None
    # NumPy packs the columns once. Integer conversion performs overflow
    # checks in compiled code; retain explicit type checks to prevent bool or
    # fractional records from silently becoming integer facts.
    floating=not all(type(left) is int and type(right) is int and type(position) is int
                     for left,right,position,_ in rows)
    suffix='_f64' if floating else ''
    if not all(hasattr(library,'perfsage_span_index_'+name+suffix) for name in ('create','free','query')):return None
    if floating:
        for left,right,position,_ in rows:
            if not _floating(left) or not _floating(right) or not _integer(position) or abs(position)>2**53:return None
    import numpy as np
    try:packed=np.asarray([(left,right,position) for left,right,position,_ in rows],
                          dtype=np.float64 if floating else np.int64)
    except (OverflowError,ValueError,TypeError):return None
    ip=ctypes.POINTER(ctypes.c_int64);vp=ctypes.c_void_p
    number=ctypes.c_double if floating else ctypes.c_int64
    create=getattr(library,'perfsage_span_index_create'+suffix)
    free=getattr(library,'perfsage_span_index_free'+suffix)
    query=getattr(library,'perfsage_span_index_query'+suffix)
    create.argtypes=[ctypes.POINTER(number),ctypes.c_size_t,ctypes.POINTER(vp)]
    create.restype=ctypes.c_int
    free.argtypes=[vp];free.restype=None
    query.argtypes=[vp,number,number,ctypes.c_int,
        ctypes.POINTER(ip),ctypes.POINTER(ctypes.c_size_t)]
    query.restype=ctypes.c_int
    library.perfsage_span_result_free.argtypes=[ip];library.perfsage_span_result_free.restype=None
    handle=vp()
    code=create(packed.ctypes.data_as(ctypes.POINTER(number)),len(rows),ctypes.byref(handle))
    if code:raise RuntimeError('native span index rejected input: '+str(code))
    return SpanIndex(library,handle,floating)
