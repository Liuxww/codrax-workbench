"""Decode disjoint fact identities once, aggregate/rank numbers in the kernel."""
import ctypes
import numpy as np
from .decision_kernel import _bound,supports


def merge_numbers(results,states):
    if not supports('perfsage_merge_fact_numbers'):return None
    labels=[];slots={};rows=[];competitors={}
    def add(kind,key,a=0,b=0,c=0,operation=0):
        identity=(kind,key)
        if identity not in slots:slots[identity]=len(labels);labels.append(identity)
        rows.append([slots[identity],operation,int(a or 0),int(b or 0),int(c or 0),0,
                     1 if kind=='priority' else 2 if kind=='competitor' else 0])
    for state in states:add('state',state)
    for result in results:
        for name,value in (result.get('states_ns') or {}).items():add('state',name,value)
        add('unknown',None,result.get('unknown_ns'))
        context=result.get('resource_context') or {}
        for field in ('interrupt_totals_ns','cpu_idle_totals_ns'):
            for name,value in (context.get(field) or {}).items():add(field,name,value)
        add('maximum',None,context.get('max_observed_cpu_frequency'),operation=1)
        for row in context.get('target_runnable_priority_durations') or []:
            add('priority',row.get('scheduler_priority'),row.get('duration_ns'))
        for row in context.get('runnable_running_threads') or []:
            key=row.get('thread_id')
            if key is not None and not isinstance(key,int):return None
            competitors.setdefault(key,row)
            add('competitor',key,row.get('running_ns'),row.get('equivalent_running_ns',row.get('running_ns')),
                row.get('frequency_covered_running_ns'))
    priorities=sorted((key for kind,key in labels if kind=='priority'),key=str)
    ranks={key:i for i,key in enumerate(priorities)}
    for row in rows:
        kind,key=labels[row[0]]
        row[5]=ranks[key] if kind=='priority' else (key or 0) if kind=='competitor' else 0
    if any(not -2**63<=value<2**63 for row in rows for value in row):return None
    columns=np.asarray(rows,dtype=np.int64).reshape(-1,7)
    totals=np.empty((len(labels),3),dtype=np.int64);order=np.empty(len(labels),dtype=np.int64)
    ptr=ctypes.POINTER(ctypes.c_int64)
    from perfsage.interval_ops import native_library
    invoke=_bound(native_library(),'perfsage_merge_fact_numbers',
        (ptr,ctypes.c_size_t,ctypes.c_size_t,ptr,ptr))
    code=invoke(columns.ctypes.data_as(ptr),len(columns),len(labels),totals.ctypes.data_as(ptr),order.ctypes.data_as(ptr))
    if code==2:return None
    if code:raise RuntimeError('native disjoint fact aggregation rejected')
    output={'states_ns':{},'unknown_ns':0,'interrupt_totals_ns':{},'cpu_idle_totals_ns':{},
        'max_observed_cpu_frequency':0,'target_runnable_priority_durations':[],'runnable_running_threads':[]}
    values=totals.tolist()
    for position in order.tolist():
        kind,key=labels[position];a,b,c=values[position]
        if kind=='state':output['states_ns'][key]=a
        elif kind=='unknown':output['unknown_ns']=a
        elif kind in ('interrupt_totals_ns','cpu_idle_totals_ns'):output[kind][key]=a
        elif kind=='maximum':output['max_observed_cpu_frequency']=a
        elif kind=='priority':output['target_runnable_priority_durations'].append(dict(scheduler_priority=key,duration_ns=a))
        else:output['runnable_running_threads'].append(dict(competitors[key],running_ns=a,equivalent_running_ns=b,
            frequency_covered_running_ns=c,cpu_load=b/1e6))
    return output
