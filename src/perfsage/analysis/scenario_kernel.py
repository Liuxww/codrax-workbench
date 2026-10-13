"""Explicit lifecycle input decoding; native owns ordering and attribution."""
import ctypes
from dataclasses import dataclass
import numpy as np
from .decision_kernel import _bound,supports

_IP=ctypes.POINTER(ctypes.c_int64)
_DP=ctypes.POINTER(ctypes.c_double)
_VP=ctypes.c_void_p
STATES=('running','runnable','sleep','d','io')
STAGES=(('task_dependency_wait','任务依赖等待'),('task_queue_wait','任务排队等待'),
    ('ipc_delivery','IPC请求投递等待'),('ipc_service_queue','IPC服务端排队等待'),('ipc_reply','IPC回包等待'))


def _worker_inputs(record,workers):
    contexts=[worker.get('resource_context') or {} for worker in workers]
    levels={context.get('target_scheduler_priority') for context in contexts}
    semantics={context.get('priority_semantics') for context in contexts}
    blocker=next(iter(levels)) if len(levels)==1 else None
    blocker_semantics=next(iter(semantics)) if len(semantics)==1 else None
    waiting=record.get('waiting_context') or {};name=waiting.get('priority_semantics');level=waiting.get('target_scheduler_priority')
    direction=1 if name in ('linux_sched_lower_number_is_higher','aosp_sched_lower_number_is_higher',
        'harmony_sched_lower_number_is_higher') else 2 if name=='higher_number_is_higher' else 0
    return [int(level is not None),level or 0,int(blocker is not None),blocker or 0,
        int(name is not None and name==blocker_semantics),direction],dict(waiting_priority=level,
        worker_priority=blocker,priority_semantics=name)


class _Scope(ctypes.Structure):
    _fields_=[('abi_version',ctypes.c_uint64)]+[(name,ctypes.c_int64) for name in ('start','end','minimum')]+[
        item for name in ('records','links','states') for item in ((name,_IP),(name+'_count',ctypes.c_size_t))]+[('priorities',_DP)]


@dataclass
class Prepared:
    finding:dict
    records:list
    metadata:list
    scope:object
    columns:list


def prepare(finding,result,policy):
    from .explanations import _link_intervals,_timestamp
    start=finding.get('start_ns',0);end=finding.get('end_ns',0);tid=finding.get('thread_id')
    if not isinstance(start,int) or not isinstance(end,int) or end<=start:return None
    records=(result.get('scenario_evidence') or {}).get('records') or [];metadata=[];values=[];links=[];states=[];priorities=[]
    try:
        minimum=max(1,int(float((policy or {}).get('explanation_min_duration_ms',1))*1e6))
        for index,record in enumerate(records):
            meta=dict(record=record,error=None,link_error=None,priority_detail={});metadata.append(meta)
            family={'task':0,'ipc':1}.get(record.get('family'),-1)
            row=[family,0,0,0,0,0,0,0,1];priority=[0]*6
            if family>=0:
                try:links.extend((index,a,b) for a,b in _link_intervals(record,tid))
                except (KeyError,ValueError,TypeError,AttributeError,OverflowError) as exc:meta['link_error']=str(exc)
                if meta['link_error'] is None:
                    try:
                        fields=('submitted_ns','ready_ns','start_ns','end_ns') if family==0 else (
                            'sent_ns','received_ns','start_ns','end_ns','reply_received_ns')
                        times=[_timestamp(record[field]) for field in fields]
                        row=[family,1,0,*times,*([0] if family==0 else []),int(family==0 or record.get('reply_to')==record['id'])]
                        workers=record.get('worker_results') or []
                        row[2]=(0 if not workers else 2 if any(int(worker.get('unknown_ns') or 0)>0 or
                            (worker.get('thread_identity') or {}).get('status')=='multiple_incarnations' for worker in workers) else 1)
                        if row[2]==1:
                            for state in record.get('worker_states') or []:
                                if state['state'] in STATES:states.append((index,STATES.index(state['state']),state['start_ns'],state['end_ns']))
                            priority,meta['priority_detail']=_worker_inputs(record,workers)
                    except (KeyError,ValueError,TypeError,AttributeError,OverflowError) as exc:
                        if row[1]:row[2]=-1
                        meta['error']=str(exc)
            values.append(row);priorities.append(priority)
        if any(not isinstance(v,(int,np.integer)) or abs(int(v))>2**53-1 for batch in (values,links,states) for row in batch for v in row):return None
        if any(abs(v)>2**53-1 for v in (start,end,minimum)):return None
        columns=[np.ascontiguousarray(rows,dtype=np.int64).reshape(-1,width) for rows,width in ((values,9),(links,3),(states,4))]
        columns.append(np.ascontiguousarray(priorities,dtype=np.float64).reshape(-1,6))
    except (ValueError,KeyError,TypeError,OverflowError,AttributeError):return None
    args=[1,start,end,minimum]
    for column in columns[:3]:args.extend((column.ctypes.data_as(_IP),len(column)))
    args.append(columns[-1].ctypes.data_as(_DP))
    return Prepared(finding,records,metadata,_Scope(*args),columns)


def project(packet,columns):
    from .explanations import ARK,PERFETTO
    output={};tid=packet.finding.get('thread_id');start,end=packet.scope.start,packet.scope.end
    for index,meta in enumerate(packet.metadata):
        record=meta['record']
        if record.get('family') not in ('task','ipc'):continue
        item=dict(causes=[],diagnostics=[],worker_allowed=False);output[index]=item
        if meta['link_error'] is not None:item['diagnostics'].append(dict(id=record.get('id'),family=record.get('family'),
            reason='scenario_evidence_incomplete',detail=meta['link_error']))
    spans={}
    for index,a,b in columns[1]:spans.setdefault(int(index),[]).append(dict(start_ns=int(a),end_ns=int(b)))
    for record_index,stage,a,b,amount,inversion,index in columns[0]:
        record_index=int(record_index);stage=int(stage);amount=int(amount);record=packet.records[record_index]
        identity=record['id'];family=record['family'];source=ARK if family=='task' else PERFETTO
        if stage<10:
            key,title=STAGES[stage];detail=dict(id=identity,family=family,evidence_refs=record['evidence_refs'])
            tracks=[dict(key=family+':'+str(identity),name='关联'+('任务' if family=='task' else 'IPC'),
                events=[dict(name=title,start_ns=int(a),end_ns=int(b))])]
        else:
            state=STATES[stage-10];label={'running':'执行耗时','runnable':'优先级反转' if inversion else 'CPU调度延迟','io':'IO等待','d':'阻塞等待'}[state]
            key=family+'_worker_'+state;title=('异步任务' if family=='task' else 'IPC服务线程')+label
            detail=dict(id=identity,worker_tid=record.get('worker_tid'),evidence_refs=record['evidence_refs'])
            if state=='runnable':detail.update(packet.metadata[record_index]['priority_detail'])
            tracks=[]
        output[record_index]['causes'].append(dict(root_cause=title,root_cause_id=key,source='deterministic_explanation',
            supplementary=True,evidence='%s；影响时长 %.2f ms'%(title,amount/1e6),impact_duration_ms=amount/1e6,
            thread_id=tid,start_ns=start,end_ns=end,source_url=source,trace_markers=[],
            investigation_detail=dict(detail,intervals=spans.get(int(index),[])),semantic_tracks=tracks))
    for record_index,code in columns[2]:
        record_index=int(record_index);code=int(code);record=packet.records[record_index]
        if code in (0,1,2,5,6):
            detail=packet.metadata[record_index]['error'] if code in (0,6) else {
                1:'invalid task lifecycle order',2:'invalid IPC lifecycle order',5:'IPC reply identity missing'}[code]
            diagnostic=dict(id=record.get('id'),family=record.get('family'),reason='scenario_evidence_incomplete',detail=detail)
        else:
            diagnostic=dict(id=record['id'],reason='worker_scheduler_evidence_missing' if code==3 else 'worker_scheduler_coverage_incomplete')
            if code==3:diagnostic['required_evidence']=['query_worker_states']
        output[record_index]['diagnostics'].append(diagnostic)
    for index in columns[3][:,0]:output[int(index)]['worker_allowed']=True
    return output


def execute(packet):
    if packet is None or not supports('perfsage_analyze_scenarios'):return None
    from perfsage.interval_ops import native_library
    library=native_library();handle=_VP()
    function=_bound(library,'perfsage_analyze_scenarios',(ctypes.POINTER(_Scope),ctypes.POINTER(_VP)))
    if function(ctypes.byref(packet.scope),ctypes.byref(handle)):return None
    free=_bound(library,'perfsage_scenario_free',(_VP,));free.restype=None
    try:
        pointers=(_IP*4)();sizes=(ctypes.c_size_t*4)()
        view=_bound(library,'perfsage_scenario_columns',(_VP,ctypes.POINTER(_IP),ctypes.POINTER(ctypes.c_size_t)))
        if view(handle,pointers,sizes):raise RuntimeError('invalid scenario result')
        columns=[(np.ctypeslib.as_array(pointers[i],shape=(sizes[i],)).copy() if sizes[i] else np.empty(0,dtype=np.int64)).reshape(-1,width)
                 for i,width in enumerate((7,3,2,1))]
        return project(packet,columns)
    finally:free(handle)


def analyze(finding,result,policy):
    key=(finding.get('thread_id'),finding.get('start_ns'),finding.get('end_ns'),(policy or {}).get('explanation_min_duration_ms',1))
    cache=getattr(result,'_scenario_batch',None)
    if cache is not None and cache[0]==key:return cache[1]
    return execute(prepare(finding,result,policy))
