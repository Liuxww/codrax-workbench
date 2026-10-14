"""Selected state column ownership; never retains source Trace buffers."""
import ctypes


class _ColumnsOwner:
    def __init__(self,library,pointer):
        self.library=library;self.pointer=pointer

    def __del__(self):
        if self.pointer:self.library.perfsage_selected_state_index_free(self.pointer)


def build(packed,code):
    from perfsage.interval_ops import native_library
    try:library=native_library()
    except (RuntimeError,OSError):return None
    if not all(hasattr(library,name) for name in ('perfsage_selected_state_index',
                                                'perfsage_selected_state_index_free')):return None
    ip=ctypes.POINTER(ctypes.c_int64)
    function=library.perfsage_selected_state_index
    function.argtypes=[ip,ctypes.c_size_t,ctypes.c_int64,ctypes.POINTER(ip),ctypes.POINTER(ctypes.c_size_t)]
    function.restype=ctypes.c_int
    library.perfsage_selected_state_index_free.argtypes=[ip]
    library.perfsage_selected_state_index_free.restype=None
    import numpy as np
    source=np.frombuffer(packed,dtype=np.int64)
    output=ip();count=ctypes.c_size_t()
    status=function(source.ctypes.data_as(ip),len(packed)//3,code,ctypes.byref(output),ctypes.byref(count))
    if status==4:raise MemoryError('native selected column allocation failed')
    if status:raise RuntimeError('native selected columns rejected validated input: '+str(status))
    owner=_ColumnsOwner(library,output)
    # The ndarray base retains this ctypes allocation view and its owner.
    # Returned views may safely outlive the operator that requested them.
    storage=(ctypes.c_int64*(count.value*3+1)).from_address(ctypes.addressof(output.contents))
    storage._owner=owner
    import numpy as np
    flat=np.frombuffer(storage,dtype=np.int64);flat.flags.writeable=False
    n=count.value
    return flat[:n],flat[n:n*2],flat[n*2:]
