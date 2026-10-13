"""Last input-order point lookup; timestamps do not override priority semantics."""
import ctypes
from array import array
from .fact_span_kernel import _integer


class LastPointIndex:
    def __init__(self,library,handle):
        self.library=library;self.handle=handle

    def __del__(self):
        if self.handle:self.library.perfsage_last_point_free(self.handle)

    def position(self,bound):
        if not _integer(bound):return None
        return int(self.library.perfsage_last_point_query(self.handle,bound))


def build(rows,timestamp):
    if len(rows)<128:return None
    from .interval_ops import native_library
    try:library=native_library()
    except (RuntimeError,OSError):return None
    if not all(hasattr(library,'perfsage_last_point_'+name) for name in ('create','free','query')):return None
    stamps=array('q')
    for row in rows:
        stamp=timestamp(row)
        if not _integer(stamp):return None
        stamps.append(stamp)
    ip=ctypes.POINTER(ctypes.c_int64);vp=ctypes.c_void_p
    library.perfsage_last_point_create.argtypes=[ip,ctypes.c_size_t,ctypes.POINTER(vp)]
    library.perfsage_last_point_create.restype=ctypes.c_int
    library.perfsage_last_point_free.argtypes=[vp];library.perfsage_last_point_free.restype=None
    library.perfsage_last_point_query.argtypes=[vp,ctypes.c_int64]
    library.perfsage_last_point_query.restype=ctypes.c_int64
    buffer=(ctypes.c_int64*len(stamps)).from_buffer(stamps);handle=vp()
    code=library.perfsage_last_point_create(buffer,len(rows),ctypes.byref(handle))
    if code:raise RuntimeError('native last-point index rejected input: '+str(code))
    return LastPointIndex(library,handle)
