"""Narrow native selection for new supplementary explanations; explicit old-library oracle."""
from math import log1p
from .decision_kernel import _call


def _values(rows):
    import numpy as np
    if any(len(row)!=5 or any(not isinstance(value,int) or isinstance(value,bool) or
            not 0<=value<=2**53-1 for value in row) for row in rows):
        raise ValueError('invalid supplementary decision rows')
    return np.asarray(rows,dtype=np.int64).reshape(-1)


def select_phase_work(rows,frames,minimum):
    native=_call('perfsage_select_phase_work',_values(rows),
                 (len(rows),),(frames,minimum),1)
    return int(native[0]) if native is not None else _reference_phase_work(rows,frames,minimum)


def _reference_phase_work(rows,frames,minimum):
    if frames<3:return -1
    candidates=[]
    for position,(running,calls,reference_running,reference_calls,rank) in enumerate(rows):
        if running<minimum or calls<=0:continue
        time=reference_running/frames;count=reference_calls/frames
        score=running*(max(0,running-time)/max(running,time,1)+max(0,calls-count)/max(calls,count,1))/2
        if score>0:candidates.append((score,running,rank,position))
    return max(candidates)[3] if candidates else -1


def select_sparse_blocker(rows,contribution,running,known,unknown,interrupt,minimum,supply,supported,identity):
    native=_call('perfsage_select_sparse_blocker_work',_values(rows),(len(rows),),
        (contribution,running,known,unknown,interrupt,minimum,int(supply),int(supported),int(identity)),2)
    return (bool(native[0]),int(native[1])) if native is not None else _reference_sparse_blocker(
        rows,contribution,running,known,unknown,interrupt,minimum,supply,supported,identity)


def _reference_sparse_blocker(rows,contribution,running,known,unknown,interrupt,minimum,supply,supported,identity):
    covered=min(running,sum(row[1] for row in rows))
    if (contribution<=0 or known*100<contribution*95 or known*100>contribution*105 or unknown*100>contribution*5 or
            running*10<contribution*6 or running<minimum or covered*10>=running or supply or supported or
            not identity or interrupt>max(running//2,1_000_000)):return False,-1
    choices=[(recognized,amount*(1+log1p(calls)),rank,i)
             for i,(recognized,amount,calls,rank,special) in enumerate(rows) if amount>0 and special]
    return True,max(choices)[3] if choices else -1
