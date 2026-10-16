"""One native wait-chain plan; bounded fact delivery and label projection."""
import ctypes
import weakref
from array import array
import numpy as np
from .decision_kernel import _bound,supports
from .wait_graph_kernel import STATES,project_rank

_IP=ctypes.POINTER(ctypes.c_int64)
_VP=ctypes.c_void_p


class _Execution(ctypes.Structure):
    _fields_=[('source_session',_VP),
        ('tid',ctypes.c_int64),('start',ctypes.c_int64),('end',ctypes.c_int64),
        ('scopes',_IP),('scope_count',ctypes.c_size_t),('ancestry',_IP),('ancestry_count',ctypes.c_size_t)]+[
        (name,ctypes.c_int64) for name in ('depth','budget','minimum','graph_depth','graph_nodes')]


class InvestigationSession:
    """Generation-owned registration; execution never repacks the source map."""
    def __init__(self,graph,source,query,running,mapping):
        self.graph=graph;self.query=query;self.running=running
        self.contexts=query.contexts;handle=_VP()
        opened=_bound(graph.library,'perfsage_investigation_source_open',
            (_VP,_VP,_VP,_IP,ctypes.c_size_t,ctypes.POINTER(_VP)))
        if opened(source,query.handle,running.handle,mapping.ctypes.data_as(_IP),len(mapping),ctypes.byref(handle)):
            raise RuntimeError('investigation source registration failed')
        self.handle=handle
        release=_bound(graph.library,'perfsage_investigation_source_free',(_VP,))
        self._release=weakref.finalize(self,release,handle)


def _open_source_session(raw,index,operators,graph,source):
    from perfsage.interval_ops import StateDurationOperator
    from .trace_context import SourceQuerySession
    keys=[str(key) for key,rows in raw.get('functions',{}).items() if rows]
    def operator(key):
        if key not in operators:
            operators[key]=index.state_operator(key,raw.get('states',{}).get(key,[]),STATES,StateDurationOperator)
        return operators[key]
    contexts=[index.native_thread(key,raw.get('functions',{}).get(key,[]),operator(key)) for key in keys]
    if any(context is None for context in contexts):return None
    running=index.running_source(raw['states'],operator,'numpy')
    if running is None:return None
    slots={key:position for position,key in enumerate(keys)}
    mapping=np.asarray([(int(key),slots.get(str(key),-1),running.positions.get(key,-1))
        for key in raw['states']],dtype=np.int64).reshape(-1,3)
    return InvestigationSession(graph,source,SourceQuerySession(contexts,library=graph.library),running,mapping)


def _aggregate_columns(library,handle,widths):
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
    ranks=[];spans=[]
    for segment_index,segment in enumerate(segments):
        for blocker in segment['blocker_ranking']:
            index=len(ranks)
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
    return project_aggregate(segments,_aggregate_columns(library,handle,(7,3,2,1)))


def project_aggregate(segments,columns):
    metadata=[(segment,blocker) for segment in segments for blocker in segment['blocker_ranking']]
    grouped,intervals,members,order=columns;output=[]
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


def fact_requests(tid,intervals,profile,depth,nodes,minimum_us):
    """Build the one common exact-nanosecond query contract for upstream facts."""
    return [dict(thread_id=int(tid),start_time_us=int(a)//1000,
        end_time_us=max(int(a)//1000+1,(int(b)+999)//1000),analysis_depth='deep',
        investigation_profile=profile,max_wakeup_depth=depth,max_wakeup_nodes=nodes,
        _skip_sleep_investigation=True,_attributed_interval_ns=(int(a),int(b)),
        sleep_wakeup_min_duration_us=minimum_us) for a,b in intervals]


def _registered(graph,raw):
    with graph._sleep_lock:return _register_once(graph,raw)


def _register_once(graph,raw):
    if graph._sleep_source is not None:return graph._sleep_source
    episodes=array('q')
    for tid,states in (raw.get('states') or {}).items():
        thread=int(tid)
        if abs(thread)>2**53-1:return None
        for position,row in enumerate(states):
            if row[2]!='sleep':continue
            if any(not isinstance(v,int) or abs(v)>2**53-1 for v in row[:2]):return None
            episodes.extend((thread,position,row[0],row[1]))
    rows=np.frombuffer(episodes,dtype=np.int64).reshape(-1,4)
    wakes=np.empty((len(graph.events),2),dtype=np.int64)
    wakes[:,0]=np.arange(len(graph.events),dtype=np.int64)
    wakes[:,1]=np.fromiter((int(str(event.get('exited_state','')).lower()=='sleep')
        for event in graph.events),dtype=np.int64,count=len(graph.events));handle=_VP()
    create=_bound(graph.library,'perfsage_sleep_source_create',(_VP,_IP,ctypes.c_size_t,
        _IP,ctypes.c_size_t,ctypes.POINTER(_VP)))
    code=create(graph.handle,rows.ctypes.data_as(_IP),len(rows),wakes.ctypes.data_as(_IP),len(wakes),ctypes.byref(handle))
    if code==2:return None
    if code:raise RuntimeError('Sleep source registration failed: '+str(code))
    free=_bound(graph.library,'perfsage_sleep_source_free',(_VP,))
    graph._sleep_release=weakref.finalize(graph,free,handle)
    graph._sleep_source=handle
    return handle


def _read(graph,handle,node,segment,kind,widths):
    view=_bound(graph.library,'perfsage_sleep_source_view',(_VP,ctypes.c_int64,ctypes.c_int64,
        ctypes.c_int64,ctypes.c_int64,ctypes.POINTER(_IP),ctypes.POINTER(ctypes.c_size_t)))
    columns=[]
    for column,width in enumerate(widths):
        pointer,count=_IP(),ctypes.c_size_t()
        if view(handle,node,segment,kind,column,ctypes.byref(pointer),ctypes.byref(count)):
            raise RuntimeError('invalid Sleep source plan view')
        columns.append((np.ctypeslib.as_array(pointer,shape=(count.value,)).copy() if count.value else
                        np.empty(0,dtype=np.int64)).reshape(-1,width))
    return columns


def drive(raw,tid,start,end,functions,backend,operators,query,fetch,query_facts):
    if backend not in ('python','numpy','cpp') or query.get('_native_sleep_delivery') or not supports('perfsage_sleep_source_plan'):
        return None
    from perfsage.fact_query_index import FactQueryIndex
    index=raw.get('_fact_query_index')
    if index is None:
        raw=dict(raw,_fact_query_index=FactQueryIndex());index=raw['_fact_query_index']
    graph=index.wait_graph(raw)
    if graph is None or _bound(graph.library,'perfsage_sleep_source_abi',())()!=2:return None
    depth=max(0,int(query.get('max_wakeup_depth',8)))
    budget=query.get('_sleep_investigation_budget')
    remaining=int(budget['remaining']) if budget is not None else max(0,int(query.get('max_wakeup_nodes',256)))
    minimum=int(float(query.get('sleep_wakeup_min_duration_us',100))*1000)
    path=tuple(query.get('_sleep_investigation_path',()))
    scopes=query.get('_sleep_scope_intervals') or [(start,end)]
    values=[tid,start,end,depth,remaining,minimum]+list(path)+[v for row in scopes for v in row]
    if any(not isinstance(v,int) or abs(v)>2**53-1 for v in values):return None
    source=_registered(graph,raw)
    if source is None:return None
    bounds=np.asarray(scopes,dtype=np.int64).reshape(-1,2);ancestry=np.asarray(path,dtype=np.int64)
    if not hasattr(graph.library,'perfsage_sleep_execution_abi') or _bound(
            graph.library,'perfsage_sleep_execution_abi',())()!=2:
        raise RuntimeError('source investigation ABI mismatch; rebuild the native kernel')
    if not hasattr(graph.library,'perfsage_investigation_source_abi') or _bound(
            graph.library,'perfsage_investigation_source_abi',())()!=1:
        raise RuntimeError('investigation source ABI mismatch; rebuild the native kernel')
    registered=index.investigation_session(raw.get('states'),raw.get('functions'),
        raw.get('wakes'),graph,lambda:_open_source_session(raw,index,operators,graph,source))
    if registered is None:return None
    session=registered;running=registered.running
    inputs=_Execution(registered.handle,
        tid,start,end,bounds.ctypes.data_as(_IP),len(bounds),ancestry.ctypes.data_as(_IP),len(ancestry),
        depth,remaining,minimum,int(query.get('max_wakeup_depth',8)),int(query.get('max_wakeup_nodes',256)))
    plan=_bound(graph.library,'perfsage_sleep_source_execute',
        (ctypes.POINTER(_Execution),ctypes.POINTER(_VP)))
    handle=_VP()
    code=plan(ctypes.byref(inputs),ctypes.byref(handle))
    if code==2:return None
    if code:raise RuntimeError('Sleep source planning failed: '+str(code))
    free=_bound(graph.library,'perfsage_sleep_source_plan_free',(_VP,));prepared={}
    numeric={}
    try:
        nodes,left,requested,ranges=_read(graph,handle,-1,-1,0,(6,1,5,2))
        groups,routing=_read(graph,handle,-1,-1,0,(6,1,5,2,2,2))[4:]
        from .trace_context import QueryBatch
        from types import SimpleNamespace
        take=_bound(graph.library,'perfsage_sleep_source_take_fact',(_VP,ctypes.c_size_t,ctypes.POINTER(_VP)))
        for group,(thread,position) in enumerate(groups):
            facts=_VP()
            if take(handle,group,ctypes.byref(facts)):raise RuntimeError('source fact transfer failed')
            context=session.contexts[int(position)] if position>=0 else SimpleNamespace(names=(),ranks=np.empty(0,dtype=np.int64))
            numeric[str(int(thread))]=(QueryBatch(graph.library,facts,context),running)
        for node,thread,a,b,status,child in nodes:
            if status:continue
            skipped,states,episodes,dominant=_read(graph,handle,node,-1,1,(1,5,3,1))
            prepared[int(node)]=dict(graph=graph,thread=int(thread),episodes=episodes,
                aggregate=_read(graph,handle,node,-1,0,(7,3,2,1)),skipped=int(skipped[0,0]),
                states=dict(zip(STATES,map(int,states[0]))) if len(states) else dict.fromkeys(STATES,0),
                dominant_state=STATES[int(dominant[0,0])] if dominant[0,0]>=0 else None,
                segments=[(_read(graph,handle,node,i,0,(9,6,4,1)),_read(graph,handle,node,i,1,(8,3)))
                          for i in range(len(episodes))])
    finally:free(handle)
    # Numeric selection is complete. All selected upstream intervals are queried
    # together, preserving their original node/interval order; no large Trace copy.
    requests=[]
    for node,thread,a,b,profile in requested:
        requests.extend(fact_requests(thread,[(a,b)],'all' if profile==5 else STATES[int(profile)],
            depth,query.get('max_wakeup_nodes',256),query.get('sleep_wakeup_min_duration_us',100)))
    # Fact delivery inside a scenario investigation must not re-enter scenario
    # expansion with a fresh budget through a legacy wake-chain subquery.
    if query.get('_skip_scenario_evidence'):
        for request in requests:request['_skip_scenario_evidence']=True
    facts=query_facts(raw,requests,backend,_native_source_batches=numeric) if requests else []
    if len(facts)!=len(requests):raise RuntimeError('Sleep fact batch returned wrong result count')
    records={};ancestry_path=path;child_functions=functions
    for node,thread,a,b,status,child in nodes.tolist():
        if status:
            records[node]=dict(minimum_duration_us=minimum/1000,segments=[],blocker_ranking=[],top_blocker=None,
                status={1:'dependency_cycle',2:'depth_budget_exhausted',3:'node_budget_exhausted'}[status],skipped_short_sleep_count=0)
            continue
        selected_functions=functions if node==0 else child_functions
        first,count=map(int,ranges[node]);last=first+count
        current=dict(query,_native_sleep_delivery=True,_sleep_source_plan=prepared[node],
                     _sleep_source_facts=facts[first:last],_sleep_investigation_path=ancestry_path)
        records[node]=fetch(raw,thread,a,b,selected_functions,backend,operators,current)
        child_functions=current.get('_sleep_source_child_functions',
            ((records[node].get('top_blocker') or {}).get('result') or {}).get('functions',[]))
        ancestry_path=ancestry_path+(thread,)
    for node,thread,a,b,status,child in reversed(nodes.tolist()):
        if child>=0:records[node]['top_blocker']['result']['sleep_investigation']=records[child]
    if budget is not None:budget['remaining']=int(left[0,0])
    return records[0]


def project_segments(raw,functions,entry,reference_leaf):
    from .sleep_kernel import blocked_leaves_many
    from .frame_scope import blocked_call
    segments=[]
    leaves=blocked_leaves_many(functions,[(int(a),int(b)) for _,a,b in entry['episodes']])
    for (position,a,b),(graph,rank),leaf_codes in zip(entry['episodes'],entry['segments'],leaves):
        a,b=int(a),int(b);observed=entry['graph'].project(graph)
        ranking=project_rank(rank,raw.get('thread_names',{}))
        leaf=(functions[int(leaf_codes[0])] if leaf_codes[0]>=0 else None) if leaf_codes is not None else reference_leaf(functions,a,b)
        blocked=((functions[int(leaf_codes[1])] if leaf_codes[1]>=0 else None) if leaf_codes is not None else blocked_call(functions,leaf))
        thread=entry['thread']
        state=raw['states'][str(thread)][int(position)]
        segments.append(dict(start_ns=a,end_ns=b,duration_ns=b-a,source_lines=[state[3],state[4]],
            blocked_function=(blocked or {}).get('name'),blocked_function_id=(blocked or {}).get('id'),
            blocked_evidence_function=(leaf or {}).get('name'),blocked_evidence_function_id=(leaf or {}).get('id'),
            wakeup_source_graph=observed,blocker_ranking=ranking,top_blocker=ranking[0] if ranking else None))
    return segments,entry['skipped']
