"""Prepared frame mechanism facts -> one native investigation -> label projection.

Public timing formats and marker vocabularies are input decoding. C++ owns
dependency gates, clipped state attribution, worker selection and de-duplication.
"""
import ctypes
from dataclasses import dataclass
import numpy as np
from .decision_kernel import _bound,supports
from .columns import borrowed_i64

_IP=ctypes.POINTER(ctypes.c_int64)
_VP=ctypes.c_void_p
NETWORK_NAMES=('network_connect','network_dns','network_processing','network_response_wait',
               'network_tls','network_transfer','network_wait')
DIAGNOSTICS=('network_critical_path_link_missing','network_synchronous_thread_mismatch',
    'network_dependency_intervals_missing','network_phase_timing_unavailable',
    'network_function_marker_incomplete','network_scheduler_evidence_incomplete','network_timing_invalid')
_FIELDS=('gc_functions','gc_states','gc_segments','gc_workers','running','requests','phases','links',
         'network_functions','network_states')
_WIDTHS=(6,4,3,2,2,6,4,3,9,3)


class MechanismFacts(dict):
    """One analysis invocation; never a durable/mutable-source cache."""
    def __init__(self,result):
        super().__init__(result);self._mechanism_batches={};self._gc_batches={}
        if type(result.get('functions')) is list:
            from .columns import InvocationFunctions
            self['functions']=InvocationFunctions(result['functions'])
        else:
            from .trace_context import FunctionRows
            if isinstance(result.get('functions'),FunctionRows):
                # Numeric columns/records are immutable and borrowed; replacing
                # a measurement descriptor must remain invocation-local.
                functions=FunctionRows(result['functions'])
                columns=getattr(result['functions'],'_native_scope',None)
                if columns is not None:functions._native_scope=columns
                self['functions']=functions

    def __reduce_ex__(self,protocol):return dict,(dict(self),)


def analyze(finding,result,policy=None,*,component):
    if not supports('perfsage_analyze_frame_mechanisms'):return None
    if isinstance(result,MechanismFacts):
        gc_key=(finding.get('thread_id'),finding.get('start_ns'),finding.get('end_ns'),
                finding.get('supply_judgment_scope'))
        if component=='gc' and gc_key in result._gc_batches:return result._gc_batches[gc_key]
        key=(finding.get('thread_id'),finding.get('start_ns'),finding.get('end_ns'),
             finding.get('supply_judgment_scope'),(policy or {}).get('network_min_duration_ms',1))
        if key not in result._mechanism_batches:
            result._mechanism_batches[key]=execute(prepare(finding,result,policy))
        value=result._mechanism_batches[key]
        if value is not None:
            result._gc_batches[gc_key]=value[0]
            return value[0 if component=='gc' else 1]
    value=execute(prepare(finding,result,policy,with_gc=component=='gc',with_network=component=='network'))
    return value[0 if component=='gc' else 1] if value is not None else None


class _Scope(ctypes.Structure):
    _fields_=[('abi_version',ctypes.c_uint64)]+[(name,ctypes.c_int64) for name in
        ('start','end','network_start','network_end','network_minimum')]+[
        item for name in _FIELDS for item in ((name,_IP),(name+'_count',ctypes.c_size_t))]


@dataclass
class Prepared:
    finding:dict
    result:dict
    scope:object
    columns:list
    gc_metadata:list
    workers:list
    requests:list
    functions:list
    network_start:int
    network_end:int


def prepare(finding,result,policy=None,*,with_gc=True,with_network=True):
    from . import gc,network
    from ..trace_markers import is_non_stack_marker,is_counter_event
    policy=policy or {};start=finding.get('start_ns',0);end=finding.get('end_ns',0)
    if not isinstance(start,int) or not isinstance(end,int) or end<=start:return None
    tid=finding.get('thread_id');values=[[] for _ in _FIELDS];metadata=[];workers=[];names={};gc_kinds={}
    def code(name):return names.setdefault(name,len(names))
    def add_functions(rows,group,owner):
        for row in rows:
            if is_non_stack_marker(row) or row.get('complete') is False or row.get('marker_complete') is False:continue
            if owner is not None and row.get('thread_id') is not None and str(row['thread_id'])!=str(owner):continue
            name=str(row.get('name') or '')
            if name not in gc_kinds:
                gc_kinds[name]=next((index for index,pattern in enumerate((gc.GC_COMPLETION_WAIT,gc.GC_COLLECTION,gc.GC_PHASE))
                                    if pattern.search(name)),None)
            kind=gc_kinds[name]
            if kind is None:continue
            a=int(row.get('start_ns') or 0);b=int(row.get('end_ns') or 0)
            if min(end,b)<=max(start,a):continue
            position=len(metadata);metadata.append((row,owner))
            values[0].append((group,kind,code(name),a,b,int((row.get('states_ns') or {}).get('running') or 0)))
            for state,index in (('sleep',0),('running',1)):
                for a,b in (row.get('state_intervals_ns') or {}).get(state) or []:
                    values[1].append((position,index,a,b))
    requests=[];functions=[]
    try:
        if with_gc:
            add_functions(result.get('functions') or [],0,tid)
            for row in (result.get('sleep_investigation') or {}).get('segments') or []:
                if not isinstance(row,dict):continue
                start_segment=row.get('start_ns');end_segment=row.get('end_ns')
                if (not isinstance(start_segment,int) or not isinstance(end_segment,int) or
                        end_segment<=start_segment):continue
                values[2].append((code(row.get('blocked_function')),start_segment,end_segment))
            blockers=result.get('causal_dependency_functions')
            if blockers is None:
                top=(result.get('sleep_investigation') or {}).get('top_blocker') or {}
                blockers=[dict(top,functions=(top.get('result') or {}).get('functions') or [])] if top else []
            for group,blocker in enumerate(blockers,1):
                workers.append(blocker);contribution=int(blocker.get('contribution_ns') or 0)
                values[3].append((group,contribution))
                if contribution>0:add_functions(blocker.get('functions') or [],group,blocker['thread_id'])
            values[4]=[(row['start_ns'],row['end_ns']) for row in
                       (result.get('resource_context') or {}).get('target_running_intervals') or []]
        ns=int(start or 0);ne=int(end or 0)
        if finding.get('supply_judgment_scope')=='sleep_blocker':
            ns=int(result.get('start_time_us',0)*1000);ne=int(result.get('end_time_us',0)*1000)
            if result.get('network_scope_ns'):ns,ne=result['network_scope_ns']
        minimum=max(1,int(network._number(policy.get('network_min_duration_ms',1))*1e6))
        if with_network and ne>ns:
            for index,request in enumerate(result.get('network_requests') or []):
                meta=dict(request=request,identity=index,phases=[],error=None);requests.append(meta)
                flags=[0,0,0,0,0,0]
                if not isinstance(request,dict):meta['error']='request must be an object'
                else:
                    meta['identity']=request.get('request_id',index)
                    try:
                        if request.get('request_id') is None:raise ValueError('network request identity missing')
                        meta['phases']=network.request_phases(request)
                        relation=request.get('relationship') or {};kind=relation.get('kind')
                        flags=[1,{'synchronous_call':1,'await_result':2}.get(kind,0),
                               int(relation.get('waiting_thread_id')==tid),int(request.get('thread_id')==tid),
                               int(request['start_ns']),int(request['end_ns'])]
                        if flags[1] and flags[2] and (flags[1]!=1 or flags[3]):
                            for interval in relation.get('intervals') or []:
                                a=int(network._number(interval['start_ns']));b=int(network._number(interval['end_ns']))
                                if b<=a:raise ValueError('network dependency interval is invalid')
                                values[7].append((index,a,b))
                        for phase in meta['phases']:
                            values[6].append((index,NETWORK_NAMES.index(phase['mechanism']),phase['start_ns'],phase['end_ns']))
                    except (ValueError,KeyError,TypeError,OverflowError,AttributeError) as exc:
                        flags=[0]*6;meta['error']=str(exc)
                values[5].append(flags)
            network_kinds={}
            for row in result.get('functions') or []:
                if is_counter_event(row):continue
                name=str(row.get('name') or '')
                if name not in network_kinds:network_kinds[name]=network.network_function_kind(name)
                kind=network_kinds[name]
                async_http=bool(row.get('async_marker') and network.re.match(r'^(?:H:)?HttpRequest_',name))
                if not kind and not async_http:continue
                position=len(functions);functions.append(row)
                nonstack=is_non_stack_marker(row);incomplete=row.get('marker_complete') is False
                matched=row.get('thread_id') is None or row['thread_id']==tid
                complete=bool(row.get('scheduler_coverage_complete',row.get('complete',False)))
                a=b=measured=0
                if kind and not nonstack and not incomplete and matched and complete:
                    a=int(row.get('start_ns') or 0);b=int(row.get('end_ns') or 0)
                    states=row.get('states_ns') or {}
                    measured=(int(states.get('running') or 0) if kind=='network_processing' else
                              sum(int(states.get(key) or 0) for key in ('sleep','io','d')))
                    for state in row.get('network_state_intervals') or []:
                        values[9].append((position,state['start_ns'],state['end_ns']))
                values[8].append((NETWORK_NAMES.index(kind) if kind else -1,async_http,nonstack,incomplete,
                                  matched,complete,a,b,measured))
        # No lossy narrowing: incompatible old/malformed facts keep the oracle.
        if any(not isinstance(v,(int,np.integer,bool)) or abs(int(v))>2**53-1
               for rows in values for row in rows for v in row):return None
        if any(not isinstance(v,int) or abs(v)>2**53-1 for v in (start,end,ns,ne,minimum)):return None
        columns=[np.ascontiguousarray(rows,dtype=np.int64).reshape(-1,width) for rows,width in zip(values,_WIDTHS)]
    except (TypeError,ValueError,KeyError,OverflowError,AttributeError):return None
    arguments=[1,start,end,ns,ne,minimum]
    for column in columns:
        column.flags.writeable=False;arguments.extend((column.ctypes.data_as(_IP),len(column)))
    return Prepared(finding,result,_Scope(*arguments),columns,metadata,workers,requests,functions,ns,ne)


def execute(packet):
    if packet is None or not supports('perfsage_analyze_frame_mechanisms'):return None
    from perfsage.interval_ops import native_library
    library=native_library();handle=_VP()
    function=_bound(library,'perfsage_analyze_frame_mechanisms',(ctypes.POINTER(_Scope),ctypes.POINTER(_VP)))
    if function(ctypes.byref(packet.scope),ctypes.byref(handle)):return None
    free=_bound(library,'perfsage_mechanism_result_free',(_VP,))
    free.restype=None
    view=_bound(library,'perfsage_mechanism_result_view',(_VP,ctypes.c_int64,ctypes.POINTER(_IP),ctypes.POINTER(ctypes.c_size_t)))
    try:
        columns=[]
        for index,width in enumerate((3,3,3,1,1,5,3,2,3)):
            pointer,count=_IP(),ctypes.c_size_t()
            if view(handle,index,ctypes.byref(pointer),ctypes.byref(count)):raise RuntimeError('invalid mechanism output')
            columns.append(borrowed_i64(pointer,count.value,width))
        return project_gc(packet,columns),project_network(packet,columns)
    finally:free(handle)


def project_gc(packet,columns):
    from .gc import _markers,ART_SOURCE
    finding=packet.finding;tid=finding.get('thread_id');start,end=packet.scope.start,packet.scope.end
    spans={0:[],1:[]};matches={};diagnostics=[];causes=[]
    for kind,a,b in columns[0]:spans[int(kind)].append((int(a),int(b)))
    for kind,group,index in columns[1]:matches.setdefault((int(kind),int(group)),[]).append(int(index))
    def rows(kind,group):return [packet.gc_metadata[index][0] for index in matches.get((kind,group),[])]
    for index in columns[4][:,0]:
        if index<0:diagnostics.append(dict(reason='gc_execution_scheduler_evidence_missing',
            explanation='GC回收打点缺少对应的Running区间，保留事实，不把整段回收时长当作执行或全局停顿'))
        else:diagnostics.append(dict(reason='gc_wait_scheduler_evidence_missing',function=packet.gc_metadata[int(index)][0]['name'],
            explanation='GC完成等待打点缺少对应的Sleep区间，不能把整段调用时长当作GC等待'))
    if spans[0]:
        duration=sum(b-a for a,b in spans[0]);waits=rows(0,0);markers=_markers(waits,tid,start,end);workers=[]
        for group,index,contribution in columns[2]:
            group=int(group);blocker=packet.workers[group-1];phases=rows(3,group);collections=rows(2,group)
            workers.append(dict(thread_id=blocker['thread_id'],collection=packet.gc_metadata[int(index)][0]['name'],
                contribution_ns=int(contribution),phases=[dict(name=row['name'],running_ns=int((row.get('states_ns') or {}).get('running') or 0),
                    duration_basis='inclusive_running_not_additive') for row in phases]))
            markers.extend(_markers(collections+phases,blocker['thread_id'],start,end))
        evidence='关键线程等待GC完成；Sleep %.2f ms；%d 次等待；等待时长不等于全局Stop-The-World停顿'%(duration/1e6,len(waits))
        for worker in workers:evidence+='；关联GC执行线程 TID %s：%s，阻塞贡献 %.2f ms'%(worker['thread_id'],worker['collection'],worker['contribution_ns']/1e6)
        causes.append(dict(root_cause='等待GC完成',root_cause_id='gc_completion_wait',source='deterministic_explanation',
            supplementary=True,thread_id=tid,impact_duration_ms=duration/1e6,evidence=evidence,source_url=ART_SOURCE,
            trace_markers=markers,investigation_detail=dict(intervals=[dict(start_ns=a,end_ns=b) for a,b in spans[0]],gc_workers=workers)))
    elif spans[1]:
        duration=sum(b-a for a,b in spans[1])
        causes.append(dict(root_cause='GC执行耗时',root_cause_id='gc_execution',source='deterministic_explanation',
            supplementary=True,thread_id=tid,impact_duration_ms=duration/1e6,
            evidence='关键线程执行GC；Running %.2f ms；并发回收时长不等于全局停顿'%(duration/1e6),source_url=ART_SOURCE,
            trace_markers=_markers(rows(1,0),tid,start,end),investigation_detail=dict(intervals=[dict(start_ns=a,end_ns=b) for a,b in spans[1]])))
    return causes,diagnostics


def project_network(packet,columns):
    from .network import LABELS,HARMONY_SOURCE,CRONET_SOURCE
    tid=packet.finding.get('thread_id');causes=[];diagnostics=[];intervals={};markers={}
    for index,a,b in columns[6]:intervals.setdefault(int(index),[]).append(dict(start_ns=int(a),end_ns=int(b)))
    for index,position in columns[7]:
        row=packet.functions[int(position)]
        markers.setdefault(int(index),[]).append(dict(thread_id=tid,name=str(row.get('name') or ''),
            start_ns=max(packet.network_start,int(row.get('start_ns') or 0)),
            end_ns=min(packet.network_end,int(row.get('end_ns') or 0))))
    for index,(kind,source,position,impact,merged) in enumerate(columns[5]):
        identity=NETWORK_NAMES[int(kind)];position=int(position);impact=int(impact)
        if not source:
            meta=packet.requests[position];request=meta['request'];request_id=meta['identity'];marker=None
            url=HARMONY_SOURCE if request.get('timing_kind')=='harmony_cumulative_ms' else CRONET_SOURCE;phases=meta['phases']
        else:
            row=packet.functions[position];marker=str(row.get('name') or '');request_id='%s:%s'%(tid,row.get('id',marker));phases=[]
            url=HARMONY_SOURCE if identity=='network_processing' else CRONET_SOURCE
        reason=('%s；调用区间内影响 %.2f ms'%(LABELS[identity],impact/1e6) if merged else
                '%s；调用或依赖区间内影响 %.2f ms；请求 %s'%(LABELS[identity],impact/1e6,request_id))
        detail=dict(request_id=str(request_id),impact_duration_ns=impact,intervals=intervals.get(index,[]),
                    phases=phases,marker=marker,source_url=url)
        if source:detail['trace_markers']=markers.get(index,[])
        causes.append(dict(mechanism=identity,status='supported',candidate_impact_ns=impact,reason=reason,network_detail=detail))
    explanations={
        'network_critical_path_link_missing':'网络请求缺少与当前线程关键路径的明确依赖关联',
        'network_synchronous_thread_mismatch':'同步网络调用与等待线程不一致',
        'network_dependency_intervals_missing':'缺少与当前分析区间相交的网络依赖区间',
        'network_phase_timing_unavailable':'已确认网络等待，但缺少可拆分阶段的计时信息',
        'network_function_marker_incomplete':'网络调用标记不完整，无法确认调用区间',
        'network_scheduler_evidence_incomplete':'网络调用区间的调度覆盖不完整，无法确认等待或执行时长',
        'network_timing_invalid':'网络计时字段缺失、无效或不属于同一时间轴'}
    for reason,source,index in columns[8]:
        reason=DIAGNOSTICS[int(reason)];index=int(index)
        identity=(packet.requests[index]['identity'] if source==0 else
                  packet.functions[index].get('cookie' if source==2 else 'id'))
        item=dict(request_id=identity,reason=reason)
        if source==0 and reason=='network_timing_invalid':item['detail']=packet.requests[index]['error']
        item['explanation']=explanations[reason];diagnostics.append(item)
    return causes,diagnostics
