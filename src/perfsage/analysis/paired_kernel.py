"""Scoped raw-pair investigation protocol; no reading published conclusions."""
import ctypes
import weakref
import numpy as np
from .decision_kernel import _bound,supports

_IP=ctypes.POINTER(ctypes.c_int64)
_VP=ctypes.c_void_p
STATES=('running','runnable','sleep','d','io')


class PairSession:
    def __init__(self,library,handle):
        self.library,self.handle=library,handle
        self._release=weakref.finalize(self,library.perfsage_pair_session_free,handle)
        self.plan=self._read('perfsage_pair_session_plan',12)

    def _read(self,name,size):
        output=np.empty(size,dtype=np.int64)
        function=_bound(self.library,name,(_VP,_IP))
        if function(self.handle,output.ctypes.data_as(_IP)):raise RuntimeError('invalid pair session: '+name)
        return output

    def states(self):
        while True:
            state=int(self._read('perfsage_pair_session_next',1)[0])
            if state<0:return
            yield STATES[state]

    def witness(self,amounts):
        if any(not isinstance(v,int) or abs(v)>2**63-1 for v in amounts):
            return None
        values=np.asarray(amounts,dtype=np.int64);output=np.empty(3,dtype=np.int64)
        function=_bound(self.library,'perfsage_pair_session_witness',(_VP,_IP,ctypes.c_size_t,_IP))
        if function(self.handle,values.ctypes.data_as(_IP),len(values),output.ctypes.data_as(_IP)):
            raise RuntimeError('invalid pair witness sequence')
        return output

    def finish(self):return self._read('perfsage_pair_session_finish',9)


def create(target,baseline,threshold,flags):
    if not supports('perfsage_pair_session_create'):return None
    target_ns=target['end_ns']-target['start_ns'];baseline_ns=baseline['end_ns']-baseline['start_ns']
    states=[(f.get('result') or {}).get('states_ns',{}).get(state,0)
            for f in (target,baseline) for state in STATES]
    if any(not isinstance(value,int) or not 0<=value<=2**53-1 for value in states+[target_ns,baseline_ns,threshold]):return None
    from perfsage.interval_ops import native_library
    library=native_library();packed=np.asarray(states,dtype=np.int64);conditions=np.asarray(flags,dtype=np.int64);handle=_VP()
    function=_bound(library,'perfsage_pair_session_create',(_IP,ctypes.c_int64,ctypes.c_int64,ctypes.c_int64,_IP,ctypes.POINTER(_VP)))
    if function(packed.ctypes.data_as(_IP),target_ns,baseline_ns,threshold,conditions.ctypes.data_as(_IP),ctypes.byref(handle)):
        raise RuntimeError('native raw pair registration rejected')
    library.perfsage_pair_session_free.argtypes=(_VP,);library.perfsage_pair_session_free.restype=None
    return PairSession(library,handle)
