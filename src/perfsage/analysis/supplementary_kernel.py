"""Public marker decoding -> native attribution -> evidence label projection."""
import ctypes
from dataclasses import dataclass
import numpy as np
from .decision_kernel import _bound,supports
from .columns import borrowed_i64

_IP=ctypes.POINTER(ctypes.c_int64)
_VP=ctypes.c_void_p
STATES=('running','runnable','sleep','d','io')


class _Scope(ctypes.Structure):
    _fields_=[('abi_version',ctypes.c_uint64)]+[(name,ctypes.c_int64) for name in ('start','end','minimum')]+[
        item for name in ('functions','states','rules','endpoints') for item in
        ((name,_IP),(name+'_count',ctypes.c_size_t))]


@dataclass
class Prepared:
    finding:dict
    functions:list
    endpoints:list
    scope:object
    columns:list


def prepare(finding,result,policy):
    from .explanations import FUNCTION_RULES,TRIGGERS
    from ..trace_markers import is_non_stack_marker
    start=finding.get('start_ns',0);end=finding.get('end_ns',0);tid=finding.get('thread_id')
    if not isinstance(start,int) or not isinstance(end,int) or end<=start:return None
    if not supports('perfsage_supplementary_work_abi'):return None
    from perfsage.interval_ops import native_library
    if _bound(native_library(),'perfsage_supplementary_work_abi',())()!=2:return None
    rows=[];intervals=[];functions=result.get('functions') or []
    pairs=(result.get('scenario_evidence') or {}).get('endpoint_pairs') or []
    try:
        minimum=max(1,int(float((policy or {}).get('explanation_min_duration_ms',1))*1e6))
        selectors=[1 if state=='running' else 28 if state=='wait' else 31 for _,_,_,state,_ in FUNCTION_RULES]
        classifications={}
        for index,function in enumerate(functions):
            name=str(function.get('name') or '')
            classification=classifications.get(name)
            if classification is None:
                classification=(sum(1<<i for i,(_,_,pattern,_,_) in enumerate(FUNCTION_RULES) if pattern.search(name)),
                                bool(TRIGGERS[1][1].search(name)))
                classifications[name]=classification
            mask,ipc_name=classification
            if not mask and not ipc_name:continue
            work=not is_non_stack_marker(function)
            eligible=work and function.get('marker_complete') is not False and (
                function.get('thread_id') is None or function['thread_id']==tid)
            ipc=work and ipc_name
            if not (mask and eligible or ipc):continue
            # Only participating records require endpoints, as before.
            a=int(function['start_ns']);b=int(function['end_ns'])
            position=len(rows)
            rows.append((index,a,b,mask,int(eligible),int(ipc)))
            for state,spans in (function.get('state_intervals_ns') or {}).items():
                if state in STATES:
                    intervals.extend((position,STATES.index(state),a,b) for a,b in spans)
        endpoints=[(pair['start_ns'],pair['end_ns']) for pair in pairs]
        values=(rows,intervals,[(v,) for v in selectors],endpoints)
        if any(not isinstance(v,(int,np.integer)) or abs(int(v))>2**53-1 for batch in values for row in batch for v in row):return None
        if any(abs(v)>2**53-1 for v in (start,end,minimum)):return None
        columns=[np.ascontiguousarray(batch,dtype=np.int64).reshape(-1,width)
                 for batch,width in zip((rows,intervals,selectors,endpoints),(6,4,1,2))]
    except (ValueError,KeyError,TypeError,OverflowError):return None
    args=[2,start,end,minimum]
    for column in columns:
        column.flags.writeable=False;args.extend((column.ctypes.data_as(_IP),len(column)))
    return Prepared(finding,functions,pairs,_Scope(*args),columns)


def project(packet,columns):
    from .explanations import FUNCTION_RULES,PERFETTO
    tid=packet.finding.get('thread_id');start,end=packet.scope.start,packet.scope.end
    spans={};markers={};diagnostics=[];functions=[];ipc=[]
    for code,a,b in columns[1]:spans.setdefault(int(code),[]).append(dict(start_ns=int(a),end_ns=int(b)))
    for code,index in columns[2]:
        code=int(code);row=packet.functions[int(index)]
        a=int(row['start_ns']);b=int(row['end_ns'])
        if code<len(FUNCTION_RULES):a,b=max(start,a),min(end,b)
        markers.setdefault(code,[]).append(dict(thread_id=tid,name=row['name'],start_ns=a,end_ns=b))
    for rule,index in columns[3]:
        diagnostics.append(dict(reason='function_state_intervals_missing',function=packet.functions[int(index)]['name'],
            required_evidence=['synchronous_B_E','scheduler_intervals']))
    for code,impact,calls in columns[0]:
        code=int(code);impact=int(impact);calls=int(calls)
        if code<len(FUNCTION_RULES):
            key,title,_,_,source=FUNCTION_RULES[code];detail=dict(calls=calls);destination=functions
        else:
            pair=packet.endpoints[code-len(FUNCTION_RULES)];key='ipc_delivery';title='IPC请求投递等待';source=PERFETTO
            detail=dict(transaction=pair.get('transaction'),evidence_refs=pair.get('evidence_lines'),claim='delivery_only_not_service_owner');destination=ipc
        destination.append(dict(root_cause=title,root_cause_id=key,source='deterministic_explanation',supplementary=True,
            evidence='%s；影响时长 %.2f ms'%(title,impact/1e6)+('；调用 %d 次'%calls if code<len(FUNCTION_RULES) else ''),
            impact_duration_ms=impact/1e6,thread_id=tid,start_ns=start,end_ns=end,source_url=source,
            trace_markers=markers.get(code,[]),investigation_detail=dict(detail,intervals=spans.get(code,[])),semantic_tracks=[]))
    return functions,diagnostics,ipc


def execute(packet):
    if packet is None or not supports('perfsage_analyze_supplementary_work'):return None
    from perfsage.interval_ops import native_library
    library=native_library();handle=_VP()
    function=_bound(library,'perfsage_analyze_supplementary_work',(ctypes.POINTER(_Scope),ctypes.POINTER(_VP)))
    if function(ctypes.byref(packet.scope),ctypes.byref(handle)):return None
    free=_bound(library,'perfsage_supplementary_free',(_VP,));free.restype=None
    try:
        pointers=(_IP*4)();sizes=(ctypes.c_size_t*4)()
        view=_bound(library,'perfsage_supplementary_columns',(_VP,ctypes.POINTER(_IP),ctypes.POINTER(ctypes.c_size_t)))
        if view(handle,pointers,sizes):raise RuntimeError('invalid supplementary work output')
        columns=[borrowed_i64(pointers[i],sizes[i],width) for i,width in enumerate((3,3,2,2))]
        return project(packet,columns)
    finally:free(handle)


def analyze(finding,result,policy):
    key=(finding.get('thread_id'),finding.get('start_ns'),finding.get('end_ns'),
         (policy or {}).get('explanation_min_duration_ms',1))
    cache=getattr(result,'_supplementary_batch',None)
    if cache is not None and cache[0]==key:return cache[1]
    return execute(prepare(finding,result,policy))
