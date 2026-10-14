"""Typed adapter numbers prepared once; no decisions or public fact fields."""
import ctypes
from functools import lru_cache
from numbers import Integral
from typing import Protocol
import weakref
from .analysis.decision_kernel import _bound

STATES=('running','runnable','sleep','d','io')
_CODES={name:i for i,name in enumerate(STATES)}
_CODES['exited']=-1
_IP=ctypes.POINTER(ctypes.c_int64)
_VP=ctypes.c_void_p


class PreparedStateTarget(Protocol):
    def has_state_operator(self,tid,rows): ...
    def has_prepared_state(self,tid,rows): ...
    def install_prepared_states(self,states,prepared): ...


class _Descriptor(ctypes.Structure):
    _fields_=[('status',ctypes.c_int64),('data',_IP),('count',ctypes.c_size_t),('owner',_VP)]


class _AxisOwner:
    def __init__(self,library,handle):
        free=_bound(library,'perfsage_prepared_state_free',(_VP,));free.restype=None
        self._release=weakref.finalize(self,free,handle)


class PreparedAxis:
    def __init__(self,library,descriptor):
        self.status=int(descriptor.status);self.buffer=None
        if descriptor.owner:
            handle=descriptor.owner;descriptor.owner=None;owner=None
            try:
                owner=_AxisOwner(library,handle)
                storage=(ctypes.c_int64*descriptor.count).from_address(ctypes.addressof(descriptor.data.contents)) if descriptor.count else (ctypes.c_int64*0)()
                storage._owner=owner
                self.buffer=memoryview(storage).cast('B').cast('q').toreadonly()
            except BaseException:
                if owner is None:
                    free=_bound(library,'perfsage_prepared_state_free',(_VP,));free.restype=None;free(handle)
                else:owner._release()
                raise


@lru_cache(maxsize=8)
def _available(library):
    return (all(hasattr(library,name) for name in ('perfsage_prepare_state_axes','perfsage_prepare_state_abi',
            'perfsage_prepared_state_free'))
            and _bound(library,'perfsage_prepare_state_abi',())()==1)


class StateColumnsBuilder:
    def __init__(self,library):
        self.library=library

    @classmethod
    def create(cls):
        from .interval_ops import native_library
        try:library=native_library()
        except (RuntimeError,OSError):return None
        return cls(library) if _available(library) else None

    def finish(self,states,index: PreparedStateTarget):
        import numpy as np
        items=[];arrays=[]
        for tid,rows in states.items():
            if index.has_state_operator(tid,rows) or index.has_prepared_state(tid,rows):continue
            def integers(position):
                for row in rows:
                    value=row[position]
                    yield value if type(value) is int else (int(value) if not isinstance(value,bool) and isinstance(value,Integral) else -1)
            try:
                packed=np.empty((len(rows),3),dtype=np.int64)
                packed[:,0]=np.fromiter(integers(0),dtype=np.int64,count=len(rows))
                packed[:,1]=np.fromiter(integers(1),dtype=np.int64,count=len(rows))
                packed[:,2]=np.fromiter((_CODES.get(row[2],-2) for row in rows),dtype=np.int64,count=len(rows))
            except (TypeError,ValueError,OverflowError,IndexError):continue
            items.append(tid);arrays.append(packed)
        columns=(_IP*len(arrays))(*(value.ctypes.data_as(_IP) for value in arrays))
        lengths=(ctypes.c_size_t*len(arrays))(*(len(value) for value in arrays))
        output=(_Descriptor*len(arrays))()
        function=_bound(self.library,'perfsage_prepare_state_axes',
            (ctypes.POINTER(_IP),ctypes.POINTER(ctypes.c_size_t),ctypes.c_size_t,ctypes.POINTER(_Descriptor)))
        code=function(columns,lengths,len(items),output)
        if code==4:raise MemoryError('native state preparation failed')
        if code:raise RuntimeError('native state preparation rejected descriptors: '+str(code))
        free=_bound(self.library,'perfsage_prepared_state_free',(_VP,));free.restype=None
        try:
            prepared={}
            for tid,descriptor in zip(items,output):
                value=PreparedAxis(self.library,descriptor)
                descriptor.owner=None  # ownership has moved, including error cleanup
                prepared[tid]=value
            index.install_prepared_states(states,prepared)
        finally:
            for descriptor in output:
                if descriptor.owner:free(descriptor.owner)


def prepare_existing(facts):
    from .fact_generation import AdapterFacts
    if not isinstance(facts,AdapterFacts) or getattr(facts,'state_columns_prepared',False):return
    builder=StateColumnsBuilder.create()
    if builder is None:return
    states=facts['states'];index=facts['_fact_query_index']
    builder.finish(states,index);facts.state_columns_prepared=True
