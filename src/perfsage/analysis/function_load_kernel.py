"""Borrowed-array adapter for exclusive numeric accounting, not root decisions."""
import ctypes


def _prepare(rows, children, running_bounds, canonical_key, collect=None):
    from perfsage.interval_ops import LIMIT
    import numpy as np
    bounds=[];running=[];offsets=[0];child_bounds=[];child_running=[]
    for row in rows:
        start=int(row.get('start_ns',0));end=int(row.get('end_ns',0))
        if collect is not None:collect(row,start,end)
        bounds.extend((start,end));running.append(int((row.get('states_ns') or {}).get('running',0) or 0))
        values=[]
        for child in children.get(canonical_key(row.get('id')),[]):
            child_bounds.extend((int(child.get('start_ns',start)),int(child.get('end_ns',end))))
            values.append(int((child.get('states_ns') or {}).get('running',0) or 0))
        if sum(abs(v) for v in values)>LIMIT:return None
        child_running.extend(values);offsets.append(len(child_running))
    scheduler=[int(value) for span in running_bounds for value in span]
    vectors=(bounds,running,offsets,child_bounds,child_running,scheduler)
    if any(value<0 or value>LIMIT for vector in vectors for value in vector):return None
    arrays=[np.asarray(vector,dtype=np.int64) for vector in vectors]
    return arrays


def exclusive_values(rows, children, running_bounds, canonical_key):
    from perfsage.interval_ops import native_library
    try:library=native_library()
    except (RuntimeError,OSError):return None
    if library is None or not hasattr(library,'perfsage_exclusive_load'):
        return None
    import numpy as np
    arrays=_prepare(rows,children,running_bounds,canonical_key)
    if arrays is None:return None
    output=np.empty((len(rows),2),dtype=np.int64)
    pointer=ctypes.POINTER(ctypes.c_int64)
    function=library.perfsage_exclusive_load
    function.argtypes=[pointer,pointer,ctypes.c_size_t,pointer,pointer,pointer,pointer,ctypes.c_size_t,pointer]
    function.restype=ctypes.c_int
    ptr=lambda array:array.ctypes.data_as(pointer)
    status=function(ptr(arrays[0]),ptr(arrays[1]),len(rows),ptr(arrays[2]),ptr(arrays[3]),
                    ptr(arrays[4]),ptr(arrays[5]),len(running_bounds),ptr(output))
    if status:return None
    return output


def fused_aggregate_values(rows, children, running_bounds, canonical_key):
    from .decision_kernel import supports, _bound
    if not supports('perfsage_exclusive_projection'):return None
    from perfsage.interval_ops import native_library
    import numpy as np
    names,identities,source_ids,encoded={}, {}, [], []
    def collect(row,start,end):
        name=row.get('name') or '未知叶子函数'
        if name not in names:
            names[name]=len(names);source_ids.append([])
        group=names[name]
        identity=row.get('call_identity',row.get('id'))
        if identity is None:identity=('anonymous',name,start,end)
        identity=canonical_key(identity)
        code=identities.setdefault(identity,len(identities))
        encoded.extend((group,code))
        if row.get('id') is not None:source_ids[group].append(row['id'])
    arrays=_prepare(rows,children,running_bounds,canonical_key,collect)
    if arrays is None:return None
    identity_array=np.asarray(encoded,dtype=np.int64)
    output=np.empty(len(names)*6,dtype=np.int64)
    pointer=ctypes.POINTER(ctypes.c_int64)
    function=_bound(native_library(),'perfsage_exclusive_projection',tuple(
        [pointer,pointer,ctypes.c_size_t,pointer,pointer,pointer,pointer,ctypes.c_size_t,pointer,ctypes.c_size_t,pointer]))
    ptr=lambda array:array.ctypes.data_as(pointer)
    status=function(ptr(arrays[0]),ptr(arrays[1]),len(rows),ptr(arrays[2]),ptr(arrays[3]),
        ptr(arrays[4]),ptr(arrays[5]),len(running_bounds),ptr(identity_array),len(names),ptr(output))
    return None if status else (names,source_ids,output)
