"""Bounded wake traversal over registered facts; labels remain projections."""
import ctypes
import weakref
from threading import Lock
import numpy as np
from .decision_kernel import _bound,supports
from .trace_context import _BufferOwner,_BorrowedColumn

_IP=ctypes.POINTER(ctypes.c_int64)
_VP=ctypes.c_void_p
STATES=('running','runnable','sleep','d','io')


class WaitGraph:
    def __init__(self,library,handle,events,names):
        self.library,self.handle,self.events,self.names=library,handle,events,names
        self._release=weakref.finalize(self,library.perfsage_wait_graph_free,handle)
        self._sleep_source=None
        self._sleep_lock=Lock()

    def query(self,tid,a,b,depth,nodes,prior,latest):
        frontier=([(tid,a,b,0)] if not prior else
            [(int(row['thread_id']),int(row['start_ns']),int(row['end_ns']),int(row['depth']))
             for row in prior.get('frontier',[])])
        seen=[] if not prior else [(int(row['thread_id']),int(row['start_ns']),int(row['end_ns']))
                                  for row in prior.get('nodes',[])]
        if depth<0 or nodes<0 or any(x<0 or y<x or y>2**53-1 or d<0 for _,x,y,d in frontier):return None
        queue=np.asarray(frontier,dtype=np.int64).reshape(-1,4)
        previous=np.asarray(seen,dtype=np.int64).reshape(-1,3)
        handle=_VP()
        query=_bound(self.library,'perfsage_wait_graph_query',(_VP,_IP,ctypes.c_size_t,
            _IP,ctypes.c_size_t,ctypes.c_size_t,ctypes.c_int64,ctypes.c_int64,ctypes.c_int64,ctypes.POINTER(_VP)))
        code=query(self.handle,queue.ctypes.data_as(_IP),len(queue),previous.ctypes.data_as(_IP),
            len(previous),len((prior or {}).get('nodes',[])),depth,nodes,int(latest),ctypes.byref(handle))
        if code:raise RuntimeError('native wait traversal failed: '+str(code))
        owner=_BufferOwner(self.library,handle)
        view=_bound(self.library,'perfsage_trace_result_view',(_VP,ctypes.c_int64,ctypes.POINTER(_IP),ctypes.POINTER(ctypes.c_size_t)))
        columns=[]
        for index,width in enumerate((9,6,4,1)):
            pointer,count=_IP(),ctypes.c_size_t()
            if view(handle,index,ctypes.byref(pointer),ctypes.byref(count)):raise RuntimeError('invalid wait graph output')
            array=(np.ctypeslib.as_array(pointer,shape=(count.value,)) if count.value else np.empty(0,dtype=np.int64)).reshape(-1,width).view(_BorrowedColumn)
            array._owner=owner;array.flags.writeable=False;columns.append(array)
        return self.project(columns,prior)

    def project(self,columns,prior=None):
        output_nodes=[dict(row) for row in (prior or {}).get('nodes',[])]
        edges=[dict(row) for row in (prior or {}).get('edges',[])]
        for row in columns[0]:
            thread,left,right,level=map(int,row[:4])
            output_nodes.append(dict(thread_id=thread,thread_name=self.names.get(str(thread),''),
                start_ns=left,end_ns=right,depth=level,states_ns=dict(zip(STATES,map(int,row[4:])))))
        for position,wakee,waker,left,right,level in columns[1]:
            event=self.events[int(position)]
            edges.append(dict(wakee_tid=int(wakee),waker_tid=event['waker_tid'],start_ns=int(left),end_ns=int(right),
                depth=int(level),wait_state=event.get('exited_state'),relation='observed_wakeup_source',
                causal_claim=False,source_lines=[event.get('wait_start_line'),event.get('source_line')]))
        frontier=[dict(thread_id=int(t),start_ns=int(x),end_ns=int(y),depth=int(d)) for t,x,y,d in columns[2]]
        truncated=bool(columns[3][0,0])
        return dict(nodes=output_nodes,edges=edges,truncated=truncated,frontier=frontier,
            status='budget_exhausted' if truncated else 'observed_sources' if edges else 'no_observed_wakeup_source',causal_claim=False)


def build(raw,index):
    if not supports('perfsage_wait_graph_from_source'):return None
    from perfsage.interval_ops import native_library,StateDurationOperator
    library=native_library()
    if _bound(library,'perfsage_wait_graph_source_abi',())()!=2:return None
    states=raw.get('states',{})
    source=index.state_source(states,lambda tid:index.state_operator(tid,states[tid],STATES,StateDurationOperator))
    if source is None:return None
    if not source.narrow:raise RuntimeError('native wait registration failed')
    events=[];rows=[]
    for tid,wakes in raw.get('wakes',{}).items():
        for event in wakes:
            low,high,waker=event.get('wait_start_ns'),event.get('timestamp_ns'),event.get('waker_tid')
            if low is None or high is None or waker is None:continue
            if not isinstance(low,int) or not isinstance(high,int) or not 0<=low<=high<=2**53-1:return None
            rows.append((int(tid),low,high,int(waker),int(event.get('source_line') or 0),len(events)))
            events.append(event)
    packed=np.asarray(rows,dtype=np.int64).reshape(-1,6)
    handle=_VP()
    create=_bound(library,'perfsage_wait_graph_from_source',(_VP,_IP,ctypes.c_size_t,ctypes.POINTER(_VP)))
    library.perfsage_wait_graph_free.argtypes=(_VP,);library.perfsage_wait_graph_free.restype=None
    if create(source.handle,packed.ctypes.data_as(_IP),len(packed),ctypes.byref(handle)):
        raise RuntimeError('native wait registration failed')
    return WaitGraph(library,handle,events,raw.get('thread_names',{}))


def rank(graph,root,names):
    if not supports('perfsage_wait_rank'):return None
    from perfsage.interval_ops import native_library
    rows=[(int(e['waker_tid']),int(e['wakee_tid']),int(e['start_ns']),int(e['end_ns']),
           int(e.get('depth',1)),int(str(e.get('wait_state','')).lower()=='sleep'))
          for e in graph.get('edges',[])]
    if any(not 0<=r[2]<=r[3]<=2**53-1 for r in rows):return None
    packed=np.asarray(rows,dtype=np.int64).reshape(-1,6);handle=_VP();library=native_library()
    library.perfsage_trace_result_free.argtypes=(_VP,);library.perfsage_trace_result_free.restype=None
    function=_bound(library,'perfsage_wait_rank',(_IP,ctypes.c_size_t,ctypes.c_int64,ctypes.POINTER(_VP)))
    if function(packed.ctypes.data_as(_IP),len(packed),int(root),ctypes.byref(handle)):
        raise RuntimeError('invalid native wake responsibility')
    owner=_BufferOwner(library,handle);view=_bound(library,'perfsage_trace_result_view',
        (_VP,ctypes.c_int64,ctypes.POINTER(_IP),ctypes.POINTER(ctypes.c_size_t)))
    columns=[]
    for index,width in enumerate((8,3)):
        pointer,count=_IP(),ctypes.c_size_t()
        if view(handle,index,ctypes.byref(pointer),ctypes.byref(count)):raise RuntimeError('invalid wake rank result')
        array=(np.ctypeslib.as_array(pointer,shape=(count.value,)) if count.value else np.empty(0,dtype=np.int64)).reshape(-1,width).view(_BorrowedColumn)
        array._owner=owner;columns.append(array)
    return project_rank(columns,names)


def project_rank(columns,names):
    result=[]
    for thread,depth,direct,responsibility,delegated,contribution,a,b in columns[0]:
        result.append(dict(thread_id=int(thread),thread_name=names.get(str(int(thread)),''),
            depth=int(depth),direct=bool(direct),responsibility_ns=int(responsibility),delegated_ns=int(delegated),
            contribution_ns=int(contribution),analysis_start_ns=int(a),analysis_end_ns=int(b),intervals=[]))
    for index,a,b in columns[1]:result[int(index)]['intervals'].append(dict(start_ns=int(a),end_ns=int(b)))
    return result
