"""Prepare bounded dependency facts; native controls a nonrecursive investigation."""
import ctypes
from dataclasses import dataclass
import numpy as np
from . import mechanism_kernel,supplementary_kernel,scenario_kernel
from .decision_kernel import _bound,supports
from .columns import borrowed_i64

_IP=ctypes.POINTER(ctypes.c_int64)
_VP=ctypes.c_void_p


class _Node(ctypes.Structure):
    _fields_=[('mechanisms',ctypes.POINTER(mechanism_kernel._Scope)),
        ('work',ctypes.POINTER(supplementary_kernel._Scope)),('scenarios',ctypes.POINTER(scenario_kernel._Scope))]+[
        (name,ctypes.c_int64) for name in ('start','end','depth','maximum','minimum','guard')]


class _Output(ctypes.Structure):
    _fields_=[('active',ctypes.c_int64)]+[item for name,width in (('mechanisms',9),('work',4),('scenarios',4))
        for item in ((name,_IP*width),(name+'_sizes',ctypes.c_size_t*width))]


class _Request(ctypes.Structure):
    _fields_=[('nodes',ctypes.POINTER(_Node)),('node_count',ctypes.c_size_t),
        ('edges',_IP),('edge_count',ctypes.c_size_t),('outputs',ctypes.POINTER(_Output)),
        ('order',_IP),('order_count',ctypes.POINTER(ctypes.c_size_t))]


@dataclass
class Prepared:
    nodes:list
    edges:object
    inputs:object
    outputs:object


def prepare(finding,policy,include_existing,depth):
    policy=policy or {};maximum=max(0,min(8,int(policy.get('explanation_max_depth',3))))
    minimum=max(1,int(float(policy.get('explanation_min_duration_ms',1))*1e6))
    rows=[];edges=[];identities={};packets_by_scope={}
    def add(current,include,level):
        source=current.get('result') or {};key=(id(source),current.get('thread_id'),current.get('start_ns'),current.get('end_ns'),include,level)
        if key in identities:return identities[key]
        index=len(rows);identities[key]=index
        rows.append(dict(finding=current,source=source,result=mechanism_kernel.MechanismFacts(source),
                         include=include,depth=level,children={}))
        return index
    add(finding,include_existing,depth);position=0
    try:
        while position<len(rows):
            if len(rows)>4096:return None # Unsupported legacy graphs use the unchanged oracle.
            row=rows[position];current=row['finding'];result=row['result'];start=current.get('start_ns',0);end=current.get('end_ns',0)
            guard=1 if end<=start else 2 if (result.get('thread_identity') or {}).get('status')=='multiple_incarnations' else 0
            row.update(guard=guard,start=start,end=end)
            # Traversal depth and include_existing affect investigation, not
            # the immutable numeric facts for this source/window. Keep node
            # projection state separate while borrowing one prepared packet.
            scope=(id(row['source']),current.get('thread_id'),start,end,
                   current.get('supply_judgment_scope')=='sleep_blocker')
            packets=packets_by_scope.get(scope)
            if packets is None:
                packets=(None,None,None) if guard else (mechanism_kernel.prepare(current,result,policy),
                    supplementary_kernel.prepare(current,result,policy),scenario_kernel.prepare(current,result,policy))
                packets_by_scope[scope]=packets
            if not guard and any(packet is None for packet in packets):return None
            row['packets']=packets
            if not guard:
                for record_index,record in enumerate((result.get('scenario_evidence') or {}).get('records') or []):
                    if record.get('family') not in ('task','ipc','lock'):continue
                    for ordinal,worker in enumerate(record.get('worker_results') or []):
                        a,b=int(worker['start_time_us']*1000),int(worker['end_time_us']*1000)
                        child=add(dict(current,thread_id=record['worker_tid'],start_ns=a,end_ns=b,result=worker),True,0)
                        edges.append((position,child,0,record_index,ordinal,0));row['children'][(0,record_index,ordinal)]=child
                # Encode one level beyond the maximum; C++ owns the decision
                # to stop. Do not materialize an unbounded unreachable graph.
                if row['depth']<=maximum:
                    for ordinal,blocker in enumerate(((result.get('sleep_investigation') or {}).get('blocker_ranking') or [])[:8]):
                        worker=blocker.get('result')
                        if not worker:continue # Missing facts are an input shape, not a verdict.
                        child=add(dict(current,thread_id=blocker['thread_id'],result=worker),False,row['depth']+1)
                        edges.append((position,child,1,-1,ordinal,int(blocker.get('contribution_ns') or 0)))
                        row['children'][(1,ordinal)]=child
            position+=1
        numbers=[value for row in rows for value in (row['start'],row['end'],row['depth'],maximum,minimum)]+[
            value for edge in edges for value in edge]
        if any(not isinstance(value,int) or abs(value)>2**53-1 for value in numbers):return None
        packed=np.ascontiguousarray(edges,dtype=np.int64).reshape(-1,6)
        inputs=(_Node*len(rows))();outputs=(_Output*len(rows))()
        for index,row in enumerate(rows):
            pointers=[ctypes.pointer(packet.scope) if packet is not None else None for packet in row['packets']]
            inputs[index]=_Node(*pointers,row['start'],row['end'],row['depth'],maximum,minimum,row['guard'])
        return Prepared(rows,packed,inputs,outputs)
    except (ValueError,KeyError,TypeError,OverflowError,AttributeError):return None


def _columns(pointers,sizes,widths):
    return [borrowed_i64(pointers[i],sizes[i],width) for i,width in enumerate(widths)]


def analyze_many(jobs,projector):
    """One native boundary for independent, caller-bounded dependency graphs."""
    jobs=list(jobs);values=[None]*len(jobs)
    if not jobs or not supports('perfsage_analyze_investigations'):return values
    from perfsage.interval_ops import native_library
    library=native_library()
    abi=_bound(library,'perfsage_investigation_batch_abi',())
    if abi() != 1:return values
    prepared=[]
    for position,(finding,policy,include_existing,depth) in enumerate(jobs):
        packet=prepare(finding,policy,include_existing,depth)
        if packet is not None:
            prepared.append((position,packet,np.empty(len(packet.nodes),dtype=np.int64),ctypes.c_size_t()))
    if not prepared:return values
    requests=(_Request*len(prepared))()
    for index,(_,packet,order,count) in enumerate(prepared):
        requests[index]=_Request(packet.inputs,len(packet.nodes),packet.edges.ctypes.data_as(_IP),
            len(packet.edges),packet.outputs,order.ctypes.data_as(_IP),ctypes.pointer(count))
    statuses=(ctypes.c_int*len(prepared))();handle=_VP()
    function=_bound(library,'perfsage_analyze_investigations',
        (ctypes.POINTER(_Request),ctypes.c_size_t,ctypes.POINTER(ctypes.c_int),ctypes.POINTER(_VP)))
    free=_bound(library,'perfsage_investigations_free',(_VP,));free.restype=None
    try:
        if function(requests,len(prepared),statuses,ctypes.byref(handle)):return values
        for index,(position,packet,order,count) in enumerate(prepared):
            if statuses[index]:continue
            values[position]=_project(packet,order[:count.value],jobs[position][1],projector)
        return values
    finally:
        if handle:free(handle)


def _project(packet,order,policy,projector):
    policy=policy or {}
    for index in order:
        index=int(index);row=packet.nodes[index];result=row['result'];out=packet.outputs[index]
        current=row['finding'];tid=current.get('thread_id');start,end=row['start'],row['end']
        mechanisms,work,scenarios=row['packets']
        if mechanisms is not None:
            cols=_columns(out.mechanisms,out.mechanisms_sizes,(3,3,3,1,1,5,3,2,3))
            result._mechanism_batches[(tid,start,end,current.get('supply_judgment_scope'),policy.get('network_min_duration_ms',1))]=(
                mechanism_kernel.project_gc(mechanisms,cols),mechanism_kernel.project_network(mechanisms,cols))
        if work is not None:result._supplementary_batch=((tid,start,end,policy.get('explanation_min_duration_ms',1)),
            supplementary_kernel.project(work,_columns(out.work,out.work_sizes,(3,3,2,2))))
        if scenarios is not None:result._scenario_batch=((tid,start,end,policy.get('explanation_min_duration_ms',1)),
            scenario_kernel.project(scenarios,_columns(out.scenarios,out.scenarios_sizes,(7,3,2,1))))
        result._investigation_children={key:packet.nodes[child].get('projection') for key,child in row['children'].items()}
        row['projection']=projector(dict(current,result=result),policy,include_existing=row['include'],depth=row['depth'])
    return packet.nodes[0]['projection']


def analyze(finding,policy,include_existing,depth,projector):
    return analyze_many([(finding,policy,include_existing,depth)],projector)[0]
