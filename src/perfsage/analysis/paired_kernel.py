"""Synchronous raw-pair decisions over complete candidate contributions."""
import ctypes
import numpy as np
from .decision_kernel import _bound,supports

_IP=ctypes.POINTER(ctypes.c_int64)
STATES=('running','runnable','sleep','d','io')


class _Request(ctypes.Structure):
    _fields_=[('states',_IP),('target',ctypes.c_int64),('baseline',ctypes.c_int64),
        ('threshold',ctypes.c_int64),('flags',_IP),('candidates',_IP),
        ('candidate_count',ctypes.c_size_t),('plan',_IP),('witnesses',_IP),('final',_IP),('candidate_amounts',_IP)]


def decide_many(inputs):
    """One call for independent pairs; unsupported siblings retain their oracle."""
    inputs=list(inputs);packets=[];positions=[];results=[None]*len(inputs)
    if not supports('perfsage_decide_pairs'):return results
    from perfsage.interval_ops import native_library
    library=native_library()
    if _bound(library,'perfsage_pair_decision_abi',())()!=2:return results
    for position,(target,baseline,threshold,flags,candidates) in enumerate(inputs):
        durations=[target['end_ns']-target['start_ns'],baseline['end_ns']-baseline['start_ns'],threshold]
        states=[(f.get('result') or {}).get('states_ns',{}).get(state,0)
                for f in (target,baseline) for state in STATES]
        if any(not isinstance(v,int) or not 0<=v<=2**53-1 for v in states+durations):continue
        rows=[];valid=True
        for state,amounts in candidates.items():
            code=STATES.index(state)
            for i,value in enumerate(amounts):
                if isinstance(value,int):
                    if value<0:valid=False;break
                    measured,bound=value,0
                elif isinstance(value,(list,tuple)) and len(value)==2:measured,bound=value
                else:valid=False;break
                if (any(not isinstance(v,int) or not -2**63<=v<=2**63-1 for v in (measured,bound)) or
                        measured>bound and bound<0 and measured>2**63-1+bound):valid=False;break
                rows.append((code,i,measured,bound))
            if not valid:break
        if not valid:continue
        if len(flags)!=4:raise ValueError('pair decision requires four eligibility flags')
        packet=(np.asarray(states,dtype=np.int64),durations,np.asarray(flags,dtype=np.int64),
                np.asarray(rows,dtype=np.int64).reshape(-1,4),np.empty(12,dtype=np.int64),
                np.empty((5,3),dtype=np.int64),np.empty(9,dtype=np.int64),np.empty(len(rows),dtype=np.int64))
        packets.append(packet);positions.append(position)
    if not packets:return results
    ptr=lambda value:value.ctypes.data_as(_IP)
    requests=(_Request*len(packets))(*[_Request(ptr(states),*durations,ptr(flags),
        ptr(rows),len(rows),ptr(plan),ptr(witnesses),ptr(final),ptr(amounts))
        for states,durations,flags,rows,plan,witnesses,final,amounts in packets])
    function=_bound(library,'perfsage_decide_pairs',(ctypes.POINTER(_Request),ctypes.c_size_t))
    if function(requests,len(requests)):raise RuntimeError('native pair decision rejected')
    for position,packet in zip(positions,packets):
        amounts={state:[] for state in inputs[position][4]}
        for row,value in zip(packet[3],packet[7]):amounts[STATES[int(row[0])]].append(int(value))
        results[position]=dict(plan=packet[4],witnesses=packet[5],final=packet[6],candidate_amounts=amounts)
    return results
