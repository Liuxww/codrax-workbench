"""Synchronous raw-pair decisions over complete candidate contributions."""
import ctypes
import numpy as np
from .decision_kernel import _bound,supports

_IP=ctypes.POINTER(ctypes.c_int64)
STATES=('running','runnable','sleep','d','io')


def measurement_deltas(rows,ranges):
    """Decode raw measured columns; native owns difference arithmetic/ranking."""
    if not supports('perfsage_pair_measurement_deltas'):return None
    columns=np.asarray(rows)
    if columns.size and columns.dtype.kind not in ('i','u'):return None
    if columns.dtype.kind=='u' and columns.size and int(columns.max())>2**63-1:return None
    columns=columns.astype(np.int64,copy=False).reshape(-1,8)
    groups=np.asarray(ranges,dtype=np.int64).reshape(-1,2)
    deltas=np.empty((len(columns),4),dtype=np.int64);order=np.empty(len(columns),dtype=np.int64)
    from perfsage.interval_ops import native_library
    invoke=_bound(native_library(),'perfsage_pair_measurement_deltas',
        (_IP,ctypes.c_size_t,_IP,ctypes.c_size_t,_IP,_IP))
    ptr=lambda array:array.ctypes.data_as(_IP)
    code=invoke(ptr(columns),len(columns),ptr(groups),len(groups),ptr(deltas),ptr(order))
    if code==2:return None
    if code:raise RuntimeError('native paired measurement projection rejected')
    return deltas,order


def plan_many(pairs,constraints=None,policy=None):
    """Submit raw frame headers once; native owns admission and state ordering."""
    pairs=list(pairs);output=[None]*len(pairs)
    if not pairs or not supports('perfsage_plan_pairs'):return output
    if not supports('perfsage_pair_admission_abi'):return output
    from perfsage.interval_ops import native_library
    library=native_library()
    if _bound(library,'perfsage_pair_admission_abi',())()!=2:return output
    import math
    policy=policy or {};minimum=float(policy.get('mechanism_min_impact_ms',1))
    ratio=float(policy.get('mechanism_min_impact_ratio',.10))
    if not math.isfinite(minimum) or not math.isfinite(ratio):return output
    allowed=(constraints or {}).get('allowed_thread_ids')
    allowed=None if allowed is None else {int(t) for t in allowed}
    rows=[];positions=[]
    for position,(target,baseline) in enumerate(pairs):
        durations=[f['end_ns']-f['start_ns'] for f in (target,baseline)]
        endpoints=[f[field] for f in (target,baseline) for field in ('start_ns','end_ns')]
        if any(not isinstance(v,int) or abs(v)>2**53-1 for v in endpoints):continue
        results=[f.get('result') or {} for f in (target,baseline)]
        extents=[(r.get('android_frame_scope') or {}).get('total_thread_duration_ns') or -1 for r in results]
        if any(not isinstance(v,int) or not -1<=v<=2**53-1 for v in extents):continue
        if any(((r.get('android_frame_scope') or {}).get('total_thread_duration_ns',0) or 0)<0 for r in results):continue
        unknown=[r.get('unknown_ns',0) for r in results]
        flags=[int(allowed is not None and target.get('thread_id') not in allowed),
               int(any((r.get('thread_identity') or {}).get('status')=='multiple_incarnations' for r in results))]
        states=[r.get('states_ns',{}).get(state,0) for r in results for state in STATES]
        if any(not isinstance(v,int) or not 0<=v<=2**53-1 for v in durations+unknown+flags+states):continue
        if any(sum(states[i:i+5])>2**53-1 for i in (0,5)):continue
        rows.append(endpoints+extents+unknown+flags+states);positions.append(position)
    if not rows:return output
    columns=np.asarray(rows,dtype=np.int64);plans=np.empty((len(rows),21),dtype=np.int64)
    invoke=_bound(library,'perfsage_plan_pairs',(_IP,ctypes.c_size_t,ctypes.c_double,ctypes.c_double,_IP))
    code=invoke(columns.ctypes.data_as(_IP),len(rows),minimum,ratio,plans.ctypes.data_as(_IP))
    if code==2:return output
    if code:raise RuntimeError('native pair admission rejected')
    for position,plan in zip(positions,plans):output[position]=plan
    return output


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
