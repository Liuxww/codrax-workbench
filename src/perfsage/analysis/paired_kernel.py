"""Synchronous raw-pair decisions over complete candidate contributions."""
import ctypes
import numpy as np
from .decision_kernel import _bound,supports

_IP=ctypes.POINTER(ctypes.c_int64)
STATES=('running','runnable','sleep','d','io')


class _Request(ctypes.Structure):
    _fields_=[('states',_IP),('target',ctypes.c_int64),('baseline',ctypes.c_int64),
        ('threshold',ctypes.c_int64),('flags',_IP),('candidates',_IP),
        ('candidate_count',ctypes.c_size_t),('plan',_IP),('witnesses',_IP),('final',_IP)]


def decide_many(inputs):
    """One call for independent pairs; unsupported siblings retain their oracle."""
    inputs=list(inputs);packets=[];positions=[];results=[None]*len(inputs)
    if not supports('perfsage_decide_pairs'):return results
    from perfsage.interval_ops import native_library
    library=native_library()
    if _bound(library,'perfsage_pair_decision_abi',())()!=1:return results
    for position,(target,baseline,threshold,flags,candidates) in enumerate(inputs):
        durations=[target['end_ns']-target['start_ns'],baseline['end_ns']-baseline['start_ns'],threshold]
        states=[(f.get('result') or {}).get('states_ns',{}).get(state,0)
                for f in (target,baseline) for state in STATES]
        if any(not isinstance(v,int) or not 0<=v<=2**53-1 for v in states+durations):continue
        rows=[(STATES.index(state),i,amount) for state,amounts in candidates.items()
              for i,amount in enumerate(amounts)]
        if any(not isinstance(row[2],int) or not 0<=row[2]<=2**63-1 for row in rows):continue
        if len(flags)!=4:raise ValueError('pair decision requires four eligibility flags')
        packet=(np.asarray(states,dtype=np.int64),durations,np.asarray(flags,dtype=np.int64),
                np.asarray(rows,dtype=np.int64).reshape(-1,3),np.empty(12,dtype=np.int64),
                np.empty((5,3),dtype=np.int64),np.empty(9,dtype=np.int64))
        packets.append(packet);positions.append(position)
    if not packets:return results
    ptr=lambda value:value.ctypes.data_as(_IP)
    requests=(_Request*len(packets))(*[_Request(ptr(states),*durations,ptr(flags),
        ptr(rows),len(rows),ptr(plan),ptr(witnesses),ptr(final))
        for states,durations,flags,rows,plan,witnesses,final in packets])
    function=_bound(library,'perfsage_decide_pairs',(ctypes.POINTER(_Request),ctypes.c_size_t))
    if function(requests,len(requests)):raise RuntimeError('native pair decision rejected')
    for position,packet in zip(positions,packets):
        results[position]=dict(plan=packet[4],witnesses=packet[5],final=packet[6])
    return results


def decide(target,baseline,threshold,flags,candidates):
    return decide_many([(target,baseline,threshold,flags,candidates)])[0]
