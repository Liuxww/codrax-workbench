"""Raw Sleep investigation protocol; unsupported facts retain the oracle."""
import ctypes
import math
import numpy as np
from .decision_kernel import _bound,supports

_IP=ctypes.POINTER(ctypes.c_int64)
STATES=('running','runnable','sleep','d','io')


def plan(observation,top,java,segments,joint,maximum):
    if not supports('perfsage_sleep_investigation_plan'):return None
    tid=top.get('waiting_thread_id',observation.get('thread_id'))
    path=tuple(observation.get('_sleep_dependency_path',()))+(tid,)
    facts=[int(bool(java)),int(bool(top.get('result'))),int(bool(segments)),
           (java or {}).get('impact_duration_ns',0),int(top.get('contribution_ns') or 0),int(bool(joint)),top.get('thread_id',-1)]
    if any(not isinstance(value,int) or abs(value)>2**63-1 for value in list(path)+facts+[maximum]):return None
    from perfsage.interval_ops import native_library
    inputs=np.asarray(facts,dtype=np.int64);ancestry=np.asarray(path,dtype=np.int64);output=np.empty(2,dtype=np.int64)
    function=_bound(native_library(),'perfsage_sleep_investigation_plan',(_IP,_IP,ctypes.c_size_t,ctypes.c_int64,_IP))
    if function(inputs.ctypes.data_as(_IP),ancestry.ctypes.data_as(_IP),len(path),maximum,output.ctypes.data_as(_IP)):
        raise RuntimeError('invalid Sleep investigation plan')
    return output


def priority(states,duration,waiting,blocker,semantics,blocker_semantics,nested):
    if not supports('perfsage_blocker_priority') or set(states)-set(STATES):return None
    amounts=[int(states.get(state) or 0) for state in STATES]
    values=[0 if v is None else v for v in (waiting,blocker)]
    if any(not isinstance(v,(int,float)) or not math.isfinite(v) for v in values):return None
    if any(not isinstance(v,int) or abs(v)>2**63-1 for v in amounts+[duration]):return None
    direction=(1 if semantics in ('linux_sched_lower_number_is_higher','aosp_sched_lower_number_is_higher',
                                  'harmony_sched_lower_number_is_higher') else 2 if semantics=='higher_number_is_higher' else 0)
    flags=[waiting is not None,blocker is not None,semantics is not None and semantics==blocker_semantics,
           direction,(nested or {}).get('mechanism')=='priority_inversion']
    from perfsage.interval_ops import native_library
    packed=np.asarray(amounts,dtype=np.int64);conditions=np.asarray(flags,dtype=np.int64);output=np.empty(4,dtype=np.int64)
    function=_bound(native_library(),'perfsage_blocker_priority',(_IP,ctypes.c_int64,ctypes.c_double,ctypes.c_double,_IP,_IP))
    if function(packed.ctypes.data_as(_IP),duration,*values,conditions.ctypes.data_as(_IP),output.ctypes.data_as(_IP)):
        raise RuntimeError('invalid blocker priority facts')
    return output


def blocked_leaf(functions,a,b):
    return blocked_leaves_many(functions,[(a,b)])[0]


def blocked_leaves_many(functions,windows):
    windows=list(windows);results=[None]*len(windows)
    columns=getattr(functions,'_native_scope',None)
    if not supports('perfsage_blocked_leaves_many'):return results
    positions=[i for i,(a,b) in enumerate(windows) if isinstance(a,int) and isinstance(b,int) and 0<=a<=b<=2**53-1]
    if not positions:return results
    if columns is None:
        # Merged upstream facts retain disjoint identities but have no source
        # column owner. Decode once for the whole plan, never per episode.
        if not isinstance(functions,(list,tuple)) or any(not isinstance(row,dict) for row in functions):return results
        from .function_load import canonical_node_key
        try:
            identities=[canonical_node_key(row.get('id')) for row in functions]
            tids={row.get('thread_id') for row in functions}
            if (any(identity is None for identity in identities) or len(set(identities))!=len(identities) or
                len(tids)>1 or any(tid is not None and not isinstance(tid,int) for tid in tids) or
                any(not isinstance(row.get('name'),str) or row['name']!=row['name'].strip() or
                    not isinstance(row.get('start_ns'),(int,np.integer)) or
                    not isinstance(row.get('end_ns'),(int,np.integer)) or
                    not 0<=row['start_ns']<=row['end_ns']<=2**53-1 for row in functions)):return results
        except (TypeError,ValueError):return results
        from .core import prepare_function_scope
        from .columns import ScopeColumns
        packet=prepare_function_scope(functions,[],{},0,{})
        if packet is None:return results
        columns=ScopeColumns(packet.owner,packet.calls,packet.scheduler,packet.names,packet.ranks,packet.source_ids)
    owner,rows,_,names,ranks,_=columns
    if len(rows)!=len(functions):return results
    named=np.asarray([bool(str(row.get('name') or '').strip()) for row in functions],dtype=np.int64)
    from .call_attribution import is_binder_transaction
    binder=np.asarray([is_binder_transaction(name) for name in names],dtype=np.int64)
    if binder.any() and not supports('perfsage_function_wrapper_abi'):return results
    bounds=np.asarray([windows[i] for i in positions],dtype=np.int64).reshape(-1,2)
    output=np.empty((len(bounds),2),dtype=np.int64)
    from perfsage.interval_ops import native_library
    function=_bound(native_library(),'perfsage_blocked_leaves_many',(_IP,ctypes.c_size_t,_IP,ctypes.c_size_t,_IP,_IP,
        _IP,ctypes.c_size_t,_IP))
    if function(rows.ctypes.data_as(_IP),len(rows),ranks.ctypes.data_as(_IP),len(names),named.ctypes.data_as(_IP),
        binder.ctypes.data_as(_IP),bounds.ctypes.data_as(_IP),len(bounds),output.ctypes.data_as(_IP)):
        raise RuntimeError('invalid temporal blocked-leaf scope')
    for position,value in zip(positions,output):results[position]=value
    return results
