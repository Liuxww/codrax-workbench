"""One immutable five-state source shared by the native query components."""
import ctypes
import weakref
import numpy as np
from .decision_kernel import _bound

STATES=('running','runnable','sleep','d','io')
_IP=ctypes.POINTER(ctypes.c_int64)
_VP=ctypes.c_void_p


class StateSource:
    def __init__(self,library,handle,threads,operators,narrow_axes):
        self.library,self.handle,self.threads=library,handle,threads
        self.positions={tid:i for i,tid in enumerate(threads)}
        self.operators=tuple(operators);self.narrow_axes=tuple(narrow_axes);self.narrow=all(self.narrow_axes)
        self._operator_positions={id(value):i for i,value in enumerate(operators)}
        free=_bound(library,'perfsage_state_source_free',(_VP,));free.restype=None
        self._release=weakref.finalize(self,free,handle)

    def position(self,operator):
        return self._operator_positions.get(id(operator))


def register(states,operator,*,previous=None):
    from perfsage.interval_ops import native_library,StateDurationOperator
    try:library=native_library()
    except (RuntimeError,OSError):return None
    if not hasattr(library,'perfsage_state_source_update'):return None
    if _bound(library,'perfsage_state_source_abi',())()!=2:return None
    threads=tuple(states);operators=[operator(tid) for tid in threads]
    if any(type(value) is not StateDurationOperator or value.states!=STATES for value in operators):return None
    positions=[];columns=[];narrow=[]
    for tid,value in zip(threads,operators):
        position=previous.positions.get(tid,-1) if previous is not None else -1
        if position>=0 and previous.operators[position] is value:
            positions.append(position);columns.append(None);narrow.append(previous.narrow_axes[position])
        else:
            positions.append(-1);column=np.frombuffer(value._packed,dtype=np.int64).reshape(-1,3)
            columns.append(column);narrow.append(not len(column) or int(column[-1,1])<=2**53-1)
    owners=(_IP*len(columns))(*(value.ctypes.data_as(_IP) if value is not None else _IP() for value in columns))
    lengths=(ctypes.c_size_t*len(columns))(*(len(value) if value is not None else 0 for value in columns))
    try:tids=np.asarray([int(tid) for tid in threads],dtype=np.int64)
    except (ValueError,TypeError,OverflowError):return None
    handle=_VP()
    reuse=np.asarray(positions,dtype=np.int64)
    create=_bound(library,'perfsage_state_source_update',(_VP,_IP,ctypes.POINTER(_IP),
        ctypes.POINTER(ctypes.c_size_t),_IP,ctypes.c_size_t,ctypes.POINTER(_VP)))
    code=create(previous.handle if previous is not None else None,tids.ctypes.data_as(_IP),owners,lengths,
        reuse.ctypes.data_as(_IP),len(columns),ctypes.byref(handle))
    if code:raise RuntimeError('native state source rejected inputs: '+str(code))
    return StateSource(library,handle,threads,operators,narrow)
