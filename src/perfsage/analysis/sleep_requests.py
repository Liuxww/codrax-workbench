"""Native request controller; Python only delivers bounded queried facts."""
import ctypes
import numpy as np
from .decision_kernel import _bound,supports

_IP=ctypes.POINTER(ctypes.c_int64)
_VP=ctypes.c_void_p


class _Next(ctypes.Structure):
    _fields_=[('thread_id',ctypes.c_int64),('sleep_ns',ctypes.c_int64),('has_result',ctypes.c_int64),
              ('intervals',_IP),('interval_count',ctypes.c_size_t)]


_FETCH=ctypes.CFUNCTYPE(ctypes.c_int,_VP,ctypes.c_int64,ctypes.c_int64,ctypes.c_int64,ctypes.c_int64,
                      _IP,ctypes.c_size_t,_IP,ctypes.c_size_t,ctypes.POINTER(_Next))


def _columns(library,handle,widths):
    view=_bound(library,'perfsage_trace_result_view',(_VP,ctypes.c_int64,ctypes.POINTER(_IP),ctypes.POINTER(ctypes.c_size_t)))
    free=_bound(library,'perfsage_trace_result_free',(_VP,))
    try:
        columns=[]
        for index,width in enumerate(widths):
            pointer,count=_IP(),ctypes.c_size_t()
            if view(handle,index,ctypes.byref(pointer),ctypes.byref(count)):raise RuntimeError('invalid Sleep request result')
            columns.append((np.ctypeslib.as_array(pointer,shape=(count.value,)).copy() if count.value else
                            np.empty(0,dtype=np.int64)).reshape(-1,width))
        return columns
    finally:free(handle)


def aggregate(segments):
    if not supports('perfsage_sleep_aggregate'):return None
    from perfsage.interval_ops import native_library
    ranks=[];spans=[];metadata=[]
    for segment_index,segment in enumerate(segments):
        for blocker in segment['blocker_ranking']:
            index=len(ranks);metadata.append((segment,blocker))
            ranks.append((segment_index,blocker['thread_id'],blocker.get('depth',1),int(blocker.get('direct',False)),
                int(blocker.get('responsibility_ns') or 0),int(blocker.get('delegated_ns') or 0),int(blocker['contribution_ns'])))
            spans.extend((index,row['start_ns'],row['end_ns']) for row in blocker.get('intervals') or [])
    bounds=[(row['start_ns'],row['end_ns']) for row in segments]
    if any(row['duration_ns']!=b-a for row,(a,b) in zip(segments,bounds)):return None
    if any(not isinstance(v,int) or abs(v)>2**53-1 for rows in (bounds,ranks,spans) for row in rows for v in row):return None
    columns=[np.asarray(rows,dtype=np.int64).reshape(-1,width) for rows,width in ((bounds,2),(ranks,7),(spans,3))]
    library=native_library();handle=_VP()
    function=_bound(library,'perfsage_sleep_aggregate',(_IP,ctypes.c_size_t,_IP,ctypes.c_size_t,_IP,ctypes.c_size_t,ctypes.POINTER(_VP)))
    args=[]
    for column in columns:args.extend((column.ctypes.data_as(_IP),len(column)))
    code=function(*args,ctypes.byref(handle))
    if code==2:return None
    if code:raise RuntimeError('invalid Sleep aggregation: '+str(code))
    grouped,intervals,members,order=_columns(library,handle,(7,3,2,1));output=[]
    for tid,depth,direct,responsibility,delegated,contribution,representative in grouped:
        segment,blocker=metadata[int(representative)]
        output.append(dict(thread_id=int(tid),thread_name=blocker.get('thread_name',''),depth=int(depth),direct=bool(direct),
            intervals=[],segment_contributions=[],responsibility_ns=int(responsibility),delegated_ns=int(delegated),
            contribution_ns=int(contribution),representative_segment=dict(
                start_ns=segment['start_ns'],end_ns=segment['end_ns'],contribution_ns=blocker['contribution_ns'],
                blocked_function=segment.get('blocked_function'),blocked_function_id=segment.get('blocked_function_id'))))
    for index,a,b in intervals:output[int(index)]['intervals'].append(dict(start_ns=int(a),end_ns=int(b)))
    for group,index in members:
        segment,blocker=metadata[int(index)]
        output[int(group)]['segment_contributions'].append(dict(start_ns=segment['start_ns'],end_ns=segment['end_ns'],
            contribution_ns=blocker['contribution_ns'],blocked_function=segment.get('blocked_function'),
            blocked_function_id=segment.get('blocked_function_id')))
    return output,[segments[int(i)] for i in order[:,0]]


def drive(raw,tid,start,end,functions,backend,operators,query,fetch):
    if backend not in ('numpy','cpp') or not supports('perfsage_sleep_requests'):return None
    if query.get('_native_sleep_delivery'):return None
    from perfsage.interval_ops import native_library
    depth=max(0,int(query.get('max_wakeup_depth',8)))
    budget=query.get('_sleep_investigation_budget')
    remaining=int(budget['remaining']) if budget is not None else max(0,int(query.get('max_wakeup_nodes',256)))
    path=tuple(query.get('_sleep_investigation_path',()))
    scopes=query.get('_sleep_scope_intervals') or [(start,end)]
    numbers=[tid,start,end,depth,remaining]+list(path)+[v for row in scopes for v in row]
    if any(not isinstance(v,int) or abs(v)>2**53-1 for v in numbers):return None
    records={};owners=[];errors=[]
    def delivery(user,index,thread,a,b,scope,n,path_pointer,p,output):
        try:
            selected=[tuple(map(int,row)) for row in np.ctypeslib.as_array(scope,shape=(n*2,)).reshape(-1,2)]
            ancestry=tuple(map(int,np.ctypeslib.as_array(path_pointer,shape=(p,)))) if p else ()
            selected_functions=functions if index==0 else ((records[index-1].get('top_blocker') or {}).get('result') or {}).get('functions',[])
            current=dict(query,_native_sleep_delivery=True,_sleep_scope_intervals=selected,
                         _sleep_investigation_path=ancestry)
            records[index]=fetch(raw,thread,a,b,selected_functions,backend,operators,current)
            top=records[index].get('top_blocker') or {};result=top.get('result') or {}
            output.contents.thread_id=int(top.get('thread_id') or 0)
            output.contents.sleep_ns=int((result.get('states_ns') or {}).get('sleep') or 0)
            output.contents.has_result=int(bool(result))
            values=np.asarray([(row['start_ns'],row['end_ns']) for row in top.get('intervals') or []],dtype=np.int64).reshape(-1,2)
            owners.append(values);output.contents.intervals=values.ctypes.data_as(_IP);output.contents.interval_count=len(values)
            return 0
        except BaseException as exc:
            errors.append(exc);return 1
    callback=_FETCH(delivery);library=native_library();handle=_VP()
    bounds=np.asarray(scopes,dtype=np.int64).reshape(-1,2);ancestry=np.asarray(path,dtype=np.int64)
    function=_bound(library,'perfsage_sleep_requests',(ctypes.c_int64,ctypes.c_int64,ctypes.c_int64,_IP,ctypes.c_size_t,
        _IP,ctypes.c_size_t,ctypes.c_int64,ctypes.c_int64,_FETCH,_VP,ctypes.POINTER(_VP)))
    code=function(tid,start,end,bounds.ctypes.data_as(_IP),len(bounds),ancestry.ctypes.data_as(_IP),len(ancestry),
                  depth,remaining,callback,None,ctypes.byref(handle))
    if errors:raise errors[0]
    if code==2:return None
    if code:raise RuntimeError('Sleep facts delivery failed: '+str(code))
    nodes,_,left=_columns(library,handle,(6,3,1))
    if budget is not None:budget['remaining']=int(left[0,0])
    minimum=int(float(query.get('sleep_wakeup_min_duration_us',100))*1000)
    for index,thread,a,b,status,child in reversed(nodes.tolist()):
        if status:
            records[index]=dict(minimum_duration_us=minimum/1000,segments=[],blocker_ranking=[],top_blocker=None,
                status={1:'dependency_cycle',2:'depth_budget_exhausted',3:'node_budget_exhausted'}[status],skipped_short_sleep_count=0)
        elif child>=0:records[index]['top_blocker']['result']['sleep_investigation']=records[child]
    return records[0]
