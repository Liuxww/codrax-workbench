"""Numeric ancestor paths; names and source identities remain Python-owned."""
import ctypes
from array import array


class FunctionPaths:
    def __init__(self,library,offsets,nodes):
        self.library=library;self.offsets=offsets;self.nodes=nodes

    def __del__(self):
        if self.nodes:self.library.perfsage_function_paths_free(self.nodes)

    def names(self,position,rows):
        return [str(rows[self.nodes[i]].get('name') or '')
                for i in range(self.offsets[position],self.offsets[position+1])]


def build(rows):
    if not isinstance(rows,(list,tuple)) or len(rows)<128:return None
    from perfsage.interval_ops import native_library
    try:library=native_library()
    except (RuntimeError,OSError):return None
    if not all(hasattr(library,name) for name in ('perfsage_function_paths','perfsage_function_paths_free')):return None
    # Last record for an ID is the reference dictionary's parent lookup. Cycle
    # detection uses identity, not list position, including repeated/None IDs.
    by_id={row.get('id'):i for i,row in enumerate(rows)}
    codes={name:i for i,name in enumerate(by_id)}
    parents=array('q',(by_id.get(row.get('parent_id'),-1) for row in rows))
    identities=array('q',(codes[row.get('id')] for row in rows))
    offsets=array('q',[0])*(len(rows)+1)
    ptr=ctypes.POINTER(ctypes.c_int64)
    function=library.perfsage_function_paths
    function.argtypes=[ptr,ptr,ctypes.c_size_t,ptr,ctypes.POINTER(ptr),ctypes.POINTER(ctypes.c_size_t)]
    function.restype=ctypes.c_int
    library.perfsage_function_paths_free.argtypes=[ptr];library.perfsage_function_paths_free.restype=None
    a=(ctypes.c_int64*len(parents)).from_buffer(parents)
    b=(ctypes.c_int64*len(identities)).from_buffer(identities)
    c=(ctypes.c_int64*len(offsets)).from_buffer(offsets)
    nodes=ptr();count=ctypes.c_size_t()
    code=function(a,b,len(rows),c,ctypes.byref(nodes),ctypes.byref(count))
    if code==4:raise MemoryError('native function ancestry allocation failed')
    if code:raise RuntimeError('native function ancestry rejected input: '+str(code))
    return FunctionPaths(library,offsets,nodes)
