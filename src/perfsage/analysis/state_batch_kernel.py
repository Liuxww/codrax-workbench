"""Source-owned Running axes; native scope queries return only contributions."""
import ctypes
import weakref
import numpy as np
from .decision_kernel import _bound

_IP=ctypes.POINTER(ctypes.c_int64)
_VP=ctypes.c_void_p


def eligible(operator,backend):
    """Keep backend/type capability checks out of evidence-selection policy."""
    from perfsage.interval_ops import StateDurationOperator,native_library
    if backend=='python' or type(operator) is not StateDurationOperator:return False
    try:return hasattr(native_library(),'perfsage_running_source_create')
    except (RuntimeError,OSError):return False


class RunningSource:
    def __init__(self,library,handle,threads,buffers):
        self.library=library;self.handle=handle;self.threads=threads;self.buffers=buffers
        self.positions={tid:i for i,tid in enumerate(threads)}
        free=_bound(library,'perfsage_running_source_free',(_VP,));free.restype=None
        self._release=weakref.finalize(self,free,handle)

    def query(self,tid,plan):
        from perfsage.interval_ops import integer
        rows=[(integer(a),integer(b),local,0) for local,(a,b) in zip(plan.locals,plan.windows)]
        rows.extend((integer(a),integer(b),local,1) for local,(a,b) in
                    zip(plan.runnable_owners,plan.runnable_windows))
        queries=np.asarray(rows,dtype=np.int64).reshape(-1,4)
        pointer,count,handle=_IP(),ctypes.c_size_t(),_VP()
        function=_bound(self.library,'perfsage_running_source_query',
            (_VP,ctypes.c_int64,_IP,ctypes.c_size_t,ctypes.POINTER(_IP),
             ctypes.POINTER(ctypes.c_size_t),ctypes.POINTER(_VP)))
        code=function(self.handle,self.positions.get(tid,-1),queries.ctypes.data_as(_IP),len(queries),
                      ctypes.byref(pointer),ctypes.byref(count),ctypes.byref(handle))
        if code==3:return None  # preserve Python's unbounded aggregate integers
        if code:raise RuntimeError('native cross-thread query rejected inputs: '+str(code))
        free=_bound(self.library,'perfsage_running_rows_free',(_VP,));free.restype=None
        try:
            # Sparse numeric projection, never a thread-by-window matrix.
            return (np.ctypeslib.as_array(pointer,shape=(count.value*4,)).reshape(-1,4).copy()
                    if count.value else np.empty((0,4),dtype=np.int64))
        finally:free(handle)


def register(states,operator,backend):
    from perfsage.interval_ops import StateDurationOperator,native_library
    if backend=='python':return None
    try:library=native_library()
    except (RuntimeError,OSError):return None
    if not hasattr(library,'perfsage_running_source_create'):return None
    threads=tuple(states);operators=[operator(tid) for tid in threads]
    if not all(type(value) is StateDurationOperator for value in operators):return None
    buffers=[value.selected_buffers('running') for value in operators]
    pointer=lambda value:value.ctypes.data_as(_IP)
    columns=[(_IP*len(buffers))(*(pointer(row[i]) for row in buffers)) for i in range(3)]
    lengths=(ctypes.c_size_t*len(buffers))(*(len(row[0]) for row in buffers));handle=_VP()
    create=_bound(library,'perfsage_running_source_create',
        (ctypes.POINTER(_IP),ctypes.POINTER(_IP),ctypes.POINTER(_IP),ctypes.POINTER(ctypes.c_size_t),
         ctypes.c_size_t,ctypes.POINTER(_VP)))
    code=create(*columns,lengths,len(buffers),ctypes.byref(handle))
    if code:raise RuntimeError('native Running source rejected inputs: '+str(code))
    return RunningSource(library,handle,threads,buffers)
