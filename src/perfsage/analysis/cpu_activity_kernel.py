"""Batched interrupt overlap, using the shared scheduler interval kernel."""
from collections import defaultdict


def interrupt_overlaps(events,running,start,end):
    if len(events)*len(running)<4096:return None
    from perfsage.interval_ops import StateDurationOperator,native_library,LIMIT
    try:library=native_library()
    except (RuntimeError,OSError):return None
    if not hasattr(library,'perfsage_selected_state_totals'):return None
    valid=lambda value:type(value) is int and 0<=value<=LIMIT
    if not valid(start) or not valid(end):return None
    spans=defaultdict(list);queries=defaultdict(list)
    for row in running:
        if not (valid(row[0]) and valid(row[1]) and type(row[5]) in (int,str)):return None
        a,b=max(start,row[0]),min(end,row[1])
        if b>a:spans[row[5]].append((a,b,'running'))
    for position,event in enumerate(events):
        a,b=event.get('start_ns'),event.get('end_ns');cpu=event.get('cpu')
        if not (valid(a) and valid(b) and type(cpu) in (int,str)):return None
        a,b=max(start,a),min(end,b)
        if b>a:queries[cpu].append((position,a,b))
    result=[0]*len(events)
    for cpu,items in queries.items():
        if cpu not in spans:continue
        try:operator=StateDurationOperator(spans[cpu],('running',))
        except ValueError:return None  # Non-contract input keeps the reference's sum semantics.
        values=operator.query_state([(a,b) for _,a,b in items],'running','cpp')
        for (position,_,_),value in zip(items,values):result[position]=int(value)
    return result
