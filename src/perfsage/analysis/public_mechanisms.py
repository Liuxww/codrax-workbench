"""Borrow measured marker columns; C++ owns applicability and attribution."""
import ctypes
import json
import hashlib
from functools import lru_cache
from importlib import resources
import numpy as np
from .decision_kernel import _bound

_IP=ctypes.POINTER(ctypes.c_int64)

@lru_cache(maxsize=4096)
def needs_states(name):
    from ..interval_ops import native_library
    library=native_library()
    call=_bound(library,'perfsage_public_mechanisms_needs_states',(ctypes.c_char_p,))
    return bool(call(str(name or '').encode()))

class _Function(ctypes.Structure):
    _fields_=[(name,ctypes.c_int64) for name in ('start','end','tid','complete')]+[
        ('name',ctypes.c_char_p),('states',_IP),('state_count',ctypes.c_size_t)]


def transaction_members(names):
    """Project a native, atomic uint64 tuple parse; no Python identity rules."""
    from ..interval_ops import native_library
    names=[str(name).encode() for name in names]
    packed=(ctypes.c_char_p*len(names))(*names)
    output=np.empty(2*len(names)+2*sum(name.count(b'[') for name in names),dtype=np.uint64)
    written=ctypes.c_size_t();pointer=ctypes.POINTER(ctypes.c_uint64)
    call=_bound(native_library(),'perfsage_transaction_identities',
        (ctypes.POINTER(ctypes.c_char_p),ctypes.c_size_t,pointer,ctypes.c_size_t,ctypes.POINTER(ctypes.c_size_t)))
    status=call(packed,len(names),output.ctypes.data_as(pointer),len(output),ctypes.byref(written))
    if status:raise ValueError('Invalid transaction tuple input: '+str(status))
    position=0;results=[]
    for _ in names:
        valid,count=map(int,output[position:position+2]);position+=2
        members=[dict(sender_pid=int(output[position+2*i]),transaction_index=str(int(output[position+2*i+1]))) for i in range(count)]
        position+=2*count;results.append(dict(status='valid' if valid else 'malformed',members=members))
    return results


@lru_cache(maxsize=1)
def baseline():
    with resources.open_text('perfsage.knowledge','public_mechanism_baseline.json',encoding='utf8') as stream:return json.load(stream)


@lru_cache(maxsize=16)
def _verified_baseline(library):
    call=library.perfsage_public_mechanisms_baseline;call.argtypes=[];call.restype=ctypes.c_char_p
    value=baseline();raw=json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()
    if hashlib.sha256(raw).hexdigest().encode()!=call():raise RuntimeError('Public mechanism baseline differs from compiled kernel')
    return value


def measure(finding,policy=None):
    """Query native work witnesses, including non-causal stage measurements."""
    from ..interval_ops import native_library
    from .impact import mechanism_impact_threshold
    from ..trace_markers import is_non_stack_marker
    result=finding.get('result') or {};functions=result.get('functions') or []
    if not functions:return []
    library=native_library()
    if not hasattr(library,'perfsage_public_mechanisms_abi') or _bound(library,'perfsage_public_mechanisms_abi',())()!=2:
        raise RuntimeError('Public mechanism kernel unavailable; rebuild the C++ library')
    spec=_verified_baseline(library)
    role=_bound(library,'perfsage_public_mechanism_role',(ctypes.c_char_p,))
    a,b=finding['start_ns'],finding['end_ns'];tid=finding.get('thread_id')
    scope=result.get('android_frame_scope') or {};arrays=[];names=[];rows=[]
    for function in functions:
        intervals=function.get('state_intervals_ns') or {}
        states=np.asarray([(code,x,y) for code,key in enumerate(('running','runnable','sleep','d','io'))
            for x,y in intervals.get(key) or []],dtype=np.int64).reshape(-1,3)
        arrays.append(states);names.append(str(function.get('name') or '').encode())
        rows.append(_Function(function['start_ns'],function['end_ns'],int(function.get('thread_id',tid) if function.get('thread_id',tid) is not None else -1),
            int(function.get('marker_complete',True) and function.get('complete',True) and not is_non_stack_marker(function)),
            names[-1],states.ctypes.data_as(_IP),len(states)))
    packed=(_Function*len(rows))(*rows);out=np.empty(32+len(rows)*7,dtype=np.int64);written=ctypes.c_size_t()
    call=_bound(library,'perfsage_public_mechanisms',(ctypes.POINTER(_Function),ctypes.c_size_t,
        *([ctypes.c_int64]*7),_IP,ctypes.c_size_t,ctypes.POINTER(ctypes.c_size_t)))
    status=call(packed,len(rows),a,b,mechanism_impact_threshold(a,b,policy or {}),
        scope.get('frame_vsync_id') if scope.get('frame_vsync_id') is not None else -1,
        scope.get('main_thread_id') if scope.get('main_thread_id') is not None else -1,
        scope.get('render_thread_id') if scope.get('render_thread_id') is not None else -1,
        tid if tid is not None else -1,
        out.ctypes.data_as(_IP),len(out),ctypes.byref(written))
    if status:raise ValueError('Invalid public mechanism facts: '+str(status))
    position=1;causes=[]
    for _ in range(int(out[0])):
        code,impact,count=map(int,out[position:position+3]);position+=3
        markers=[dict(functions[int(index)]) for index in out[position:position+count]];position+=count
        rule=spec['mechanisms'][code];source=spec['sources'][rule['source']]
        evidence_kind='stage_measurement' if role(rule['id'].encode())==1 else 'mechanism_witness'
        guide=rule.get('guidance') or spec.get('guidance',{}).get(rule['id']) or {}
        location=dict(repository=source['repository'],commit=source['commit'],blob=source['blob'],
            path=source['path'],symbol=rule['symbol'],line=guide.get('line'),end_line=guide.get('end_line'),
            url=source['url']+('#L%s'%guide['line'] if guide.get('line') else ''),
            applicability='upstream_reference_not_vendor_build_mapping')
        code_guidance=dict(status='investigation_direction',implementation_locations=[location],
            direction=guide.get('direction',''),verification=guide.get('verification',''),
            code_change_approved=False,device_source_location_verified=False)
        causes.append(dict(root_cause=rule['title'],root_cause_id=rule['id'],source='deterministic_public_mechanism',supplementary=True,
            evidence_kind=evidence_kind,causal_status='not_established',
            evidence='%s；实测状态贡献 %.2f ms；%s'%(rule['title'],impact/1e6,rule['boundary']),impact_duration_ms=impact/1e6,
            thread_id=tid,start_ns=a,end_ns=b,trace_markers=[{k:row.get(k) for k in ('name','thread_id','start_ns','end_ns')} for row in markers],
            source_url=source['url'],code_provenance=dict(baseline=spec['version'],commit=source['commit'],path=source['path'],symbol=rule['symbol'],
                applicability='upstream_reference_not_vendor_build_mapping'),code_guidance=code_guidance))
        if rule['id']=='oh_rs_command_execution':
            causes[-1]['transaction_batches']=transaction_members(row.get('name','') for row in markers)
        if rule['id']=='oh_ffrt_executor_cpu':
            causes[-1]['investigation_detail']=dict(task_lifecycles=
                (result.get('scenario_evidence') or {}).get('task_lifecycles') or [],
                task_block_observations=(result.get('scenario_evidence') or {}).get('task_block_observations') or [],
                async_observations=(result.get('scenario_evidence') or {}).get('async_observations') or [])
            if any(task.get('lock_resumption_context') for task in causes[-1]['investigation_detail']['task_lifecycles']):
                causes[-1]['evidence']+='；另有关联锁调用后的任务执行观测间隔，详见恢复证据；不等于锁持有、纯阻塞或排队时长'
                causes[-1]['investigation_detail']['lock_context_boundary']='supplementary_context_not_root_or_scope_impact'
    return causes


def explain(finding,policy=None):
    """Only native-admitted concrete work can enter the conclusion merger."""
    return [row for row in measure(finding,policy) if row['evidence_kind']!='stage_measurement']
