"""Decode caller identities; native domain code owns filtering and attribution."""
import ctypes
import numpy as np
from .decision_kernel import _bound,supports
from .trace_context import _BufferOwner,_BorrowedColumn

_IP=ctypes.POINTER(ctypes.c_int64)
_VP=ctypes.c_void_p


def prepare_d_wait(blocked,normalize):
    names={};rows=[]
    for row in blocked:
        rejected=int(row.get('resolved_wait_state') not in (None,'d'))
        io=int(row.get('io_wait')==1)
        if rejected or io:
            rows.append((-1,0,0,0,0,rejected,io));continue
        caller=normalize(row.get('caller'))
        if not caller:
            rows.append((-1,0,0,0,0,0,0));continue
        name=names.setdefault(str(caller),len(names)) if caller else -1
        left,right=row.get('wait_start_ns'),row.get('wait_end_ns')
        endpoints=left is not None and right is not None
        rows.append((name,int(left) if endpoints else 0,int(right) if endpoints else 0,
                     int(row.get('duration_ns') or 0),int(endpoints),
                     int(row.get('resolved_wait_state') not in (None,'d')),int(row.get('io_wait')==1)))
    # The oracle may accept unbounded legacy durations; never truncate them.
    if any(abs(value)>2**53-1 for row in rows for value in row):return None
    lexical={name:index for index,name in enumerate(sorted(names))}
    ranks=np.asarray([lexical[name] for name in names],dtype=np.int64)
    packed=np.asarray(rows,dtype=np.int64).reshape(-1,7)
    return packed,ranks,tuple(names)


def project_d_wait(labels,columns):
    result=[dict(caller=labels[int(code)],duration_ns=int(amount),impact_duration_ns=int(amount),intervals=[])
            for code,amount in columns[0]]
    for index,left,right in columns[1]:result[int(index)]['intervals'].append(dict(start_ns=int(left),end_ns=int(right)))
    return result


def d_wait(blocked,normalize):
    if not supports('perfsage_d_wait_scope'):return None
    prepared=prepare_d_wait(blocked,normalize)
    if prepared is None:return None
    packed,ranks,labels=prepared
    from perfsage.interval_ops import native_library
    library=native_library();handle=_VP()
    function=_bound(library,'perfsage_d_wait_scope',(_IP,ctypes.c_size_t,_IP,ctypes.c_size_t,ctypes.POINTER(_VP)))
    code=function(packed.ctypes.data_as(_IP),len(packed),ranks.ctypes.data_as(_IP),len(ranks),ctypes.byref(handle))
    if code==2:return None
    if code:
        raise RuntimeError('invalid D wait facts')
    library.perfsage_trace_result_free.argtypes=(_VP,);library.perfsage_trace_result_free.restype=None
    owner=_BufferOwner(library,handle);columns=[]
    view=_bound(library,'perfsage_trace_result_view',(_VP,ctypes.c_int64,ctypes.POINTER(_IP),ctypes.POINTER(ctypes.c_size_t)))
    for index,width in enumerate((2,3)):
        pointer,count=_IP(),ctypes.c_size_t()
        if view(handle,index,ctypes.byref(pointer),ctypes.byref(count)):raise RuntimeError('invalid D wait output')
        array=(np.ctypeslib.as_array(pointer,shape=(count.value,)) if count.value else np.empty(0,dtype=np.int64)).reshape(-1,width).view(_BorrowedColumn)
        array._owner=owner;columns.append(array)
    return project_d_wait(labels,columns)
