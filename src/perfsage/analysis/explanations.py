"""Bounded, evidence-driven investigations that never select the primary cause.

Rules consume synchronous slices or explicitly linked lifecycle facts. A long
async span, a nearby busy thread, and low frequency alone are not causes.
"""
from copy import deepcopy
import math
import re
from bisect import bisect_left, bisect_right
from itertools import chain

from .network import network_analysis, LABELS as NETWORK_LABELS, _union, _intersections
from ..trace_markers import is_non_stack_marker
from .frequency_effects import estimate_savings,ramp_effect
from .impact import mechanism_impact_threshold
from .gc import needs_gc_intervals, gc_explanations, GC_COMPLETION_WAIT

PERFETTO='https://perfetto.dev/docs/data-sources/cpu-scheduling'
GPU_SOURCE='https://perfetto.dev/docs/data-sources/gpu'
SQLITE='https://www.sqlite.org/lang_transaction.html'
POWER='https://www.kernel.org/doc/html/latest/trace/events-power.html'
ARK='https://github.com/openharmony/arkcompiler_ets_runtime'

# Explicit APIs: avoid broad names such as read, Execute, inflate or Process.
FUNCTION_RULES=(
    ('database_query','数据库执行耗时',r'(?:sqlite3_step|SQLiteConnection[.#]execute(?:For\w+)?|RdbStore::(?:Query|ExecuteSql))\b','running',SQLITE),
    ('database_lock','数据库连接或锁等待',r'(?:SQLiteConnectionPool[.#]waitForConnection(?:Locked)?|sqlite3_blocking_step)\b','wait',SQLITE),
    ('storage_sync','文件持久化等待',r'(?:^|[ :.#])(?:fsync|fdatasync|FileChannel[.#]force)\b','wait',SQLITE),
    ('database_commit','数据库事务提交耗时',r'(?:SQLiteSession[.#]endTransaction|sqlite3BtreeCommitPhase(?:One|Two))\b','known',SQLITE),
    ('json_parse','JSON解析耗时',r'(?:JSON[.:#]+(?:parse|Parse)|cJSON_Parse(?:WithOpts)?|nlohmann::.*\bparse)\b','running',ARK),
    ('data_serialize','数据序列化耗时',r'(?:JSON[.:#]+(?:stringify|Stringify)|cJSON_Print(?:Unformatted)?|ObjectOutputStream[.#]writeObject)\b','running',ARK),
    ('compression','数据压缩或解压耗时',r'(?:zlib::(?:inflate|deflate)|Brotli(?:DecoderDecompress|EncoderCompress)|ZSTD_(?:decompress|compress)|LZ4_(?:decompress_safe|compress_default))\b','running',PERFETTO),
    ('crypto','加解密计算耗时',r'(?:EVP_(?:Encrypt|Decrypt)(?:Update|Final_ex)|AES_(?:encrypt|decrypt)|Cipher[.#]doFinal)\b','running',PERFETTO),
    ('data_sort','数据排序耗时',r'(?:std::(?:stable_sort|sort)|Arrays[.#]sort|Collections[.#]sort)\b','running',PERFETTO),
    ('object_allocation','对象分配耗时',r'(?:art::gc::Heap::AllocObject\w*|ObjectFactory::New\w+)\b','running',ARK),
    ('runtime_pause','运行时暂停等待',r'(?:WaitForGcToComplete|WaitForGC|SuspendAll|StopTheWorld|SafepointSynchronize::begin)\b','known',ARK),
    ('memory_page_fault','缺页处理耗时',r'(?:handle_mm_fault|do_swap_page|major_page_fault)\b','known',PERFETTO),
    ('memory_direct_reclaim','直接内存回收耗时',r'(?:try_to_free_pages|do_try_to_free_pages|direct[ _]reclaim)\b','known',PERFETTO),
)
FUNCTION_RULES=tuple((key,title,re.compile(pattern),state,source)
    for key,title,pattern,state,source in FUNCTION_RULES)
TRIGGERS=(
    ('task',re.compile(r'ffrt(?:::|_)(?:wait|task_wait)|FFRT[: ](?:Wait|TaskWait)',re.I),
        'task_lifecycle_missing','任务等待缺少任务标识、就绪和执行记录','query_task_lifecycle'),
    ('ipc',re.compile(r'BinderProxy[.#]transact|IPCThreadState::transact|IPCObjectProxy::SendRequest|BinderInvoker::SendRequest'),
        'ipc_service_lifecycle_missing','IPC等待缺少服务端处理及请求回包关联','query_ipc_service_lifecycle'),
    ('presentation',re.compile(r'WaitFence|WaitForFence|AcquireBuffer|dequeueBuffer'),
        'presentation_chain_missing','Buffer/Fence等待缺少对应提交及GPU完成关联','query_submission_fence_chain'),
    ('input',re.compile(r'DispatchTouchEvent|InputConsumer|inputconsumer|publishMotionEvent'),
        'input_frame_identity_missing','输入处理缺少事件与应用帧的明确关联','query_input_frame_flow'),
)


def needs_state_intervals(name):
    from .public_mechanisms import needs_states
    name=str(name or '')
    return needs_states(name) or bool(re.search(r'\b(?:monitor|lock)\s+contention\b',name,re.I)) or needs_gc_intervals(name) or any(pattern.search(name) for _,_,pattern,_,_ in FUNCTION_RULES) or any(
        pattern.search(name) for _,pattern,_,_,_ in TRIGGERS)


def state_rows_in_window(raw,tid,start,end):
    """Index each immutable scheduler list once, rather than rescan per frame."""
    rows=raw.get('states',{}).get(str(tid),[])
    cache=raw.setdefault('_explanation_state_index',{})
    entry=cache.get(str(tid))
    if entry is None or entry[0] is not rows or len(entry[1])!=len(rows):
        entry=(rows,[row[0] for row in rows]);cache[str(tid)]=entry
    starts=entry[1]
    return rows[max(0,bisect_right(starts,start)-1):bisect_left(starts,end)]


def _timestamp(value):
    if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or value<0:
        raise ValueError('invalid Trace timestamp')
    return int(value)


def _link_intervals(record,tid):
    """Public identity and timing decoding, without window attribution."""
    relation=record.get('relationship') or {}
    expected={'task':'await_result','ipc':'await_result','lock':'lock_owner_wakeup','presentation':'frame_submission',
        'input':'input_frame','runtime':'gc_pause','resource_limit':'resource_limit'}
    family=record.get('family')
    refs=record.get('evidence_refs')
    if not isinstance(refs,(list,tuple)) or not refs or any(
        isinstance(ref,bool) or not (isinstance(ref,str) and ref.strip() or
        isinstance(ref,int) and ref>0) for ref in refs):
        raise ValueError('explicit event references required')
    if (relation.get('kind')!=expected.get(family) or relation.get('waiting_thread_id')!=tid or
        isinstance(relation.get('waiting_thread_id'),bool) or isinstance(record.get('id'),bool) or
        record.get('id') is None or relation.get('identity')!=record['id'] or
        not record.get('evidence_refs')):
        raise ValueError('explicit identity and critical-path evidence required')
    spans=[]
    if not relation.get('intervals'):raise ValueError('dependency intervals missing')
    for row in relation.get('intervals') or []:
        a,b=_timestamp(row['start_ns']),_timestamp(row['end_ns'])
        if b<=a:raise ValueError('invalid dependency interval')
        spans.append((a,b))
    return spans


def _links(record,tid,start,end):
    return _union([(max(start,a),min(end,b)) for a,b in _link_intervals(record,tid)
                   if min(end,b)>max(start,a)])


def frequency_limit_records(raw,tid,start,end):
    """A recorded ceiling reduction, not low frequency or guessed thermal cause.

    Requires the previous limit as the reference and scheduler CPU ownership.
    Unknown initial ceilings and conflicting same-time updates are not proof.
    """
    output=[];index=raw.setdefault('_explanation_limit_index',{})
    active_cpus={row[5] for row in state_rows_in_window(raw,tid,start,end)
                 if len(row)>5 and row[2]=='running' and row[5] is not None}
    for cpu in sorted(active_cpus,key=str):
        rows=(raw.get('cpu_frequency_limits') or {}).get(str(cpu))
        if rows is None:rows=(raw.get('cpu_frequency_limits') or {}).get(cpu,[])
        cached=index.get(cpu)
        if cached is None or cached[0] is not rows:
            stamps=[row[0] for row in rows]
            cached=(rows,stamps,all(a<=b for a,b in zip(stamps,stamps[1:])));index[cpu]=cached
        if not cached[2]:continue
        stamps=cached[1]
        left=max(1,bisect_right(stamps,start)-1);right=bisect_left(stamps,end)
        for position in range(left,right):
            previous,current=rows[position-1],rows[position]
            if position>1 and rows[position-2][0]==previous[0]:continue
            a=current[0];b=rows[position+1][0] if position+1<len(rows) else end
            if not (previous[0]<a<b and 0<current[2]<previous[2]):continue
            a,b=max(a,start),min(b,end)
            if b<=a:continue
            identity='cpu-limit:%s:%s:%s'%(cpu,current[0],current[3])
            output.append(dict(family='resource_limit',id=identity,kind='frequency_cap',
                evidence_kind='cpu_frequency_limits',cpus=[cpu],frequency_cap=current[2],
                reference_frequency=previous[2],start_ns=a,end_ns=b,
                evidence_refs=['trace-line:'+str(previous[3]),'trace-line:'+str(current[3])],
                relationship=dict(kind='resource_limit',waiting_thread_id=tid,identity=identity,
                    intervals=[dict(start_ns=a,end_ns=b)])))
            if len(output)>=256:return output
    return output


def collect_evidence(raw,tid,start,end,query,backend,query_callback,*,limit_records=None):
    """Fetch only explicitly linked workers, with a per-query hard budget."""
    records=[];audit=[];used=0
    from .public_lifecycle import context
    public=context(raw)
    public_rows=public.query(tid,start,end)
    audit.extend(public_rows['audit'])
    limit=max(0,min(32,int(query.get('max_explanation_queries',8))))
    matched=0
    limits=frequency_limit_records(raw,tid,start,end) if limit_records is None else limit_records
    if len(limits)>=256:audit.append(dict(reason='frequency_limit_record_budget',limit=256))
    def materialize(record,links,waiting_tid,wa,wb,sink):
        nonlocal used
        worker=record.get('worker_tid')
        if worker is None or record.get('family') not in ('task','ipc','lock'):return
        try:
            a,b=_timestamp(record['start_ns']),_timestamp(record['end_ns'])
            spans=_intersections(links,[(a,b)])
            remaining=limit-used
            if len(spans)>remaining:sink.append(dict(id=record['id'],reason='explanation_query_budget',worker_tid=worker))
            spans=spans[:remaining]
            if not spans:return
            used+=len(spans)
            record['worker_results']=query_callback(raw,[dict(thread_id=worker,start_time_us=x//1000,
                end_time_us=(y+999)//1000,analysis_depth='deep',investigation_profile='all' if record['family']=='lock' else 'runnable',
                _skip_scenario_evidence=True) for x,y in spans],backend)
            record['worker_states']=[dict(start_ns=max(x,row[0]),end_ns=min(y,row[1]),state=row[2])
                for x,y in spans for row in state_rows_in_window(raw,worker,x,y) if min(y,row[1])>max(x,row[0])]
            if any(row['state']=='runnable' for row in record['worker_states']) and used<limit:
                used+=1
                waiting=query_callback(raw,[dict(thread_id=waiting_tid,start_time_us=wa//1000,
                    end_time_us=(wb+999)//1000,analysis_depth='deep',investigation_profile='runnable',
                    _skip_scenario_evidence=True)],backend)[0]
                record['waiting_context']=waiting.get('resource_context') or {}
        except (KeyError,ValueError,TypeError,OverflowError) as exc:
            sink.append(dict(id=record.get('id'),reason='worker_query_failed',detail=str(exc)))
    external=(row for row in raw.get('scenario_records') or []
              if not isinstance(row,dict) or row.get('family')!='lock')
    for original in chain(external,public_rows['records'],limits):
        if not isinstance(original,dict):continue
        relation=original.get('relationship') or {}
        if not isinstance(relation,dict) or relation.get('waiting_thread_id')!=tid:continue
        record=deepcopy(original)
        try:
            links=_links(record,tid,start,end)
            if not links:continue
        except (KeyError,ValueError,TypeError,AttributeError) as exc:
            audit.append(dict(id=record.get('id'),family=record.get('family'),
                reason='critical_path_evidence_invalid',detail=str(exc)));continue
        matched+=1
        if matched>256:
            audit.append(dict(reason='scenario_record_budget',limit=256));break
        record['relationship']['intervals']=[dict(start_ns=a,end_ns=b) for a,b in links]
        materialize(record,links,tid,start,end,audit)
        if record.get('family')=='resource_limit':
            record['target_states']=[dict(start_ns=max(start,row[0]),end_ns=min(end,row[1]),
                state=row[2],cpu=row[5] if len(row)>5 else None)
                for row in state_rows_in_window(raw,tid,start,end)
                if min(end,row[1])>max(start,row[0])]
        records.append(record)
    # Query IO remains Python orchestration. Native source queries own scope,
    # lifetime and wait selection; this queue only materializes their bounded
    # requests, without recursive analysis or expanding the per-query budget.
    queue=[]
    for record in records:
        if record.get('family') in ('task','ipc','lock'):
            ancestry=(record['public_lifecycle_id'],) if record.get('lifecycle_contract') in ('public-lifecycle/1','public-lock/1') else ()
            for result in record.get('worker_results') or []:queue.append((result,record['worker_tid'],ancestry))
    position=0
    while position<len(queue) and position<limit:
        result,worker,ancestry=queue[position];position+=1
        a=int(result['start_time_us']*1000);b=int(result['end_time_us']*1000)
        selected=public.query(worker,a,b,ancestry)
        nested=selected['records'];nested_audit=list(selected['audit'])
        for record in nested:
            if used>=limit:
                nested_audit.append(dict(reason='explanation_query_budget',id=record['id'],worker_tid=record['worker_tid']));continue
            materialize(record,[(v['start_ns'],v['end_ns']) for v in record['relationship']['intervals']],worker,a,b,nested_audit)
            for child in record.get('worker_results') or []:
                queue.append((child,record['worker_tid'],ancestry+(record['public_lifecycle_id'],)))
        result['scenario_evidence']=dict(records=nested,audit=nested_audit,endpoint_pairs=[],
            task_lifecycles=selected['task_lifecycles'],task_block_observations=selected['task_block_observations'],
            async_observations=selected['async_observations'],async_endpoint_retention=selected['async_endpoint_retention'],queries=used,max_queries=limit)
    if position<len(queue):audit.append(dict(reason='public_lifecycle_expansion_budget',limit=limit))
    pairs=[deepcopy(pair) for pair in (raw.get('binder_pairs') or {}).get('pairs') or []
        if pair.get('sender_tid')==tid and pair['start_ns']<end and pair['end_ns']>start]
    return dict(records=records,audit=audit,queries=used,max_queries=limit,endpoint_pairs=pairs,
        task_lifecycles=public_rows['task_lifecycles'],task_block_observations=public_rows['task_block_observations'],
        async_observations=public_rows['async_observations'],async_endpoint_retention=public_rows['async_endpoint_retention'])


def investigate(finding,policy=None, *, include_existing=True, depth=0):
    from .investigation_tree import analyze
    value=analyze(finding,policy,include_existing,depth,_investigate_scope)
    value=value if value is not None else _investigate_scope(finding,policy,include_existing=include_existing,depth=depth)
    from .public_mechanisms import explain
    if depth==0:value=dict(value,causes=list(value['causes'])+explain(finding,policy))
    return value


def investigate_many(jobs):
    """Batch independent scopes; unsupported siblings retain their own oracle."""
    from .investigation_tree import analyze_many
    jobs=list(jobs)
    values=analyze_many(jobs,_investigate_scope)
    output=[value if value is not None else _investigate_scope(finding,policy,
                include_existing=include_existing,depth=depth)
            for (finding,policy,include_existing,depth),value in zip(jobs,values)]
    from .public_mechanisms import explain
    return [dict(value,causes=list(value['causes'])+explain(finding,policy)) if depth==0 else value
        for (finding,policy,_,depth),value in zip(jobs,output)]


def _project_dependency_parent(cause,parent,linked=False):
    """Preserve an already proven leaf when flattening nested native results."""
    previous=cause.get('investigation_parent')
    if linked or cause.get('investigation_path'):
        path=cause.get('investigation_path') or ([previous] if previous else [])
        cause['investigation_path']=[parent]+path
        cause.setdefault('investigation_parent',parent)
        detail=dict(cause.get('investigation_detail') or {})
        detail['dependency_path']=cause['investigation_path'];cause['investigation_detail']=detail
    else:cause['investigation_parent']=parent
    return cause


def _dependent_investigation(result,key,finding,policy,*,include_existing=True,depth=0):
    prepared=getattr(result,'_investigation_children',None)
    if prepared is not None and prepared.get(key) is not None:return prepared[key]
    return investigate(finding,policy,include_existing=include_existing,depth=depth)


def _investigate_scope(finding,policy=None, *, include_existing=True, depth=0):
    """One scenario registry for frames, continuous intervals and startups."""
    policy=policy or {};result=finding.get('result') or {};tid=finding.get('thread_id')
    from .mechanism_kernel import MechanismFacts
    if not isinstance(result,MechanismFacts):result=MechanismFacts(result)
    finding=dict(finding,result=result)
    start,end=int(finding.get('start_ns') or 0),int(finding.get('end_ns') or 0)
    minimum=max(1,int(float(policy.get('explanation_min_duration_ms',1))*1e6))
    if end<=start:return dict(causes=[],diagnostics=[],queries=0)
    if (result.get('thread_identity') or {}).get('status')=='multiple_incarnations':
        return dict(causes=[],diagnostics=[dict(reason='thread_identity_ambiguous',
            explanation='查询跨越同一线程ID的多个生命周期，不能合并为同一关键路径解释')],queries=0)
    causes=[];diagnostics=[]
    def emit(key,title,spans,source,detail=None,markers=None,tracks=None):
        spans=_union(spans);duration=sum(b-a for a,b in spans)
        if duration<minimum:return
        causes.append(dict(root_cause=title,root_cause_id=key,source='deterministic_explanation',
            supplementary=True,evidence='%s；影响时长 %.2f ms'%(title,duration/1e6),
            impact_duration_ms=duration/1e6,thread_id=tid,start_ns=start,end_ns=end,
            source_url=source,trace_markers=markers or [],
            investigation_detail=dict(detail or {},intervals=[dict(start_ns=a,end_ns=b) for a,b in spans]),
            semantic_tracks=tracks or []))
    network,network_diagnostics=network_analysis(finding,result,policy)
    for h in network:
        detail=h['network_detail']
        causes.append(dict(root_cause=NETWORK_LABELS[h['mechanism']],root_cause_id=h['mechanism'],
            source='trace_network',supplementary=True,evidence=h['reason'],
            impact_duration_ms=h['candidate_impact_ns']/1e6,network_detail=detail,
            thread_id=tid,start_ns=start,end_ns=end,trace_markers=detail.get('trace_markers') or []))
    diagnostics.extend(network_diagnostics)
    context=result.get('resource_context') or {}
    from .scheduler_constraints import scheduler_constraint_causes
    causes.extend(scheduler_constraint_causes(finding,policy))
    reference=policy.get('big_core_max_frequency') or context.get('max_observed_cpu_frequency')
    reference_kind='configured_big_core_max' if policy.get('big_core_max_frequency') else 'trace_observed_max'
    ramp=ramp_effect(context,start,end,reference)
    if ramp and ramp['saved_ns']>=minimum:
        spans=[(row['start_ns'],row['end_ns']) for row in ramp['intervals']]
        emit('frequency_ramp_delay','提频慢',spans,POWER,
            dict(ramp,reference_kind=reference_kind,optimization_benefit_ms=ramp['saved_ns']/1e6))
        if causes and causes[-1]['root_cause_id']=='frequency_ramp_delay':
            causes[-1]['impact_duration_ms']=ramp['saved_ns']/1e6
            causes[-1]['evidence']=('提频慢；影响时长（估算） %.2f ms；分析开始即提升至参考最高频 %s 可节省 %.2f ms；'
                '%s；仅折算低频 Running，不含 Sleep、Runnable、D、IO；与供给不足估算不可相加') % (
                ramp['saved_ns']/1e6,reference,ramp['saved_ns']/1e6,
                '配置的大核最高频' if reference_kind=='configured_big_core_max' else 'Trace观测最高频，未验证硬件大核最高频')
    if include_existing:
        from .mechanisms import _mechanism_candidates, _BLOCKER_LABEL
        for row in _mechanism_candidates(finding,allow_common=True,include_blocker=depth==0):
            base=row['id'].replace('blocker_','',1)
            title=('依赖线程' if row['id'].startswith('blocker_') else '')+_BLOCKER_LABEL.get(base,'中断占用关键CPU' if row['family']=='kernel_irq' else row['title'])+'耗时'
            if base in ('image_decode','image_encode'):title=row['title']
            causes.append(dict(root_cause=title,root_cause_id=row['id'],
                source='trace_mechanism',supplementary=True,source_url=row['source_url'],
                evidence='%s：%.2f ms，%d 次；%s'%(row['marker'],row['impact_ns']/1e6,row['calls'],row['details']),
                impact_duration_ms=row['impact_ns']/1e6,trace_markers=row['trace_markers']))
    gc_causes,gc_diagnostics=gc_explanations(finding)
    causes.extend(gc_causes);diagnostics.extend(gc_diagnostics)
    if depth==0:
        from .sparse_blocker import sparse_blocker_explanations
        causes.extend(sparse_blocker_explanations(finding,policy))
    for blocker in result.get('causal_dependency_functions') or []:
        contribution=int(blocker.get('contribution_ns') or 0)
        if contribution>=mechanism_impact_threshold(start,end,policy) and not blocker.get('functions'):
            diagnostics.append(dict(reason='blocking_function_evidence_missing',
                thread_id=blocker.get('thread_id'),contribution_ns=contribution,
                explanation='关联线程 TID %s 的阻塞贡献 %.2f ms，但未取得该责任区间的有效调用栈，无法确定其执行内容' % (
                    blocker.get('thread_id'),contribution/1e6)))
    functions=result.get('functions') or []
    from .supplementary_kernel import analyze as analyze_work
    native_work=analyze_work(finding,result,policy)
    if native_work is not None:
        causes.extend(native_work[0]);diagnostics.extend(native_work[1])
    for key,title,pattern,state,source in FUNCTION_RULES if native_work is None else []:
        spans=[];markers=[]
        for function in functions:
            if not pattern.search(str(function.get('name') or '')):continue
            if is_non_stack_marker(function) or function.get('marker_complete') is False:continue
            if function.get('thread_id') is not None and function['thread_id']!=tid:continue
            a=max(start,int(function['start_ns']));b=min(end,int(function['end_ns']))
            if b<=a:continue
            intervals=function.get('state_intervals_ns') or {}
            selected=('running',) if state=='running' else ('sleep','io','d') if state=='wait' else (
                'running','runnable','sleep','io','d')
            exact=[(x,y) for name in selected for x,y in intervals.get(name) or []]
            exact=_intersections([(a,b)],exact)
            if not exact:
                diagnostics.append(dict(reason='function_state_intervals_missing',function=function['name'],
                    required_evidence=['synchronous_B_E','scheduler_intervals']));continue
            spans.extend(exact);markers.append(dict(thread_id=tid,name=function['name'],start_ns=a,end_ns=b))
        emit(key,title,spans,source,dict(calls=len(markers)),markers)
        if spans and causes and causes[-1]['root_cause_id']==key:
            causes[-1]['evidence']+='；调用 %d 次'%len(markers)
    evidence=result.get('scenario_evidence') or {};records=evidence.get('records') or []
    diagnostics.extend(evidence.get('audit') or [])
    if native_work is not None:causes.extend(native_work[2])
    for pair in (evidence.get('endpoint_pairs') or []) if native_work is None else []:
        waits=[];markers=[]
        for function in functions:
            if not TRIGGERS[1][1].search(str(function.get('name') or '')) or is_non_stack_marker(function):continue
            if not function['start_ns']<=pair['start_ns']<function['end_ns']:continue
            intervals=function.get('state_intervals_ns') or {}
            waits.extend((a,b) for name in ('sleep','io','d') for a,b in intervals.get(name) or [])
            markers.append(dict(thread_id=tid,name=function['name'],start_ns=function['start_ns'],end_ns=function['end_ns']))
        emit('ipc_delivery','IPC请求投递等待',_intersections(waits,[(max(start,pair['start_ns']),min(end,pair['end_ns']))]),
            PERFETTO,dict(transaction=pair.get('transaction'),evidence_refs=pair.get('evidence_lines'),
                claim='delivery_only_not_service_owner'),markers)
    for family,pattern,reason,text,action in TRIGGERS:
        if any(not is_non_stack_marker(f) and pattern.search(str(f.get('name') or '')) for f in functions) and not any(
                r.get('family')==family for r in records):
            diagnostics.append(dict(reason=reason,explanation=text,
                required_evidence=[action],query_plan=dict(action=action,description={
                    'query_task_lifecycle':'关联任务提交、就绪、执行与完成记录',
                    'query_ipc_service_lifecycle':'关联请求、服务端处理和回包记录',
                    'query_submission_fence_chain':'关联应用帧、GPU提交与Fence完成记录',
                    'query_input_frame_flow':'关联输入事件与应用绘制、送显记录'}[action],
                    thread_id=tid,start_ns=start,end_ns=end)))
    from .scenario_kernel import analyze as analyze_scenarios
    native_scenarios=analyze_scenarios(finding,result,policy)
    for record_index,record in enumerate(records):
        if native_scenarios is not None and record_index in native_scenarios:
            native=native_scenarios[record_index];causes.extend(native['causes']);diagnostics.extend(native['diagnostics'])
            try:
                if native['worker_allowed']:
                    for worker_ordinal,worker_result in enumerate(record['worker_results']):
                        a,b=int(worker_result['start_time_us']*1000),int(worker_result['end_time_us']*1000)
                        worker=_dependent_investigation(result,(0,record_index,worker_ordinal),
                            dict(finding,thread_id=record['worker_tid'],start_ns=a,end_ns=b,result=worker_result),policy)
                        for cause in worker['causes']:
                            cause=_project_dependency_parent(deepcopy(cause),dict(family=record['family'],id=record['id'],
                                worker_tid=record['worker_tid']),record.get('lifecycle_contract') in ('public-lifecycle/1','public-lock/1'))
                            causes.append(cause)
            except (KeyError,ValueError,TypeError,AttributeError,OverflowError) as exc:
                diagnostics.append(dict(id=record.get('id'),family=record.get('family'),reason='scenario_evidence_incomplete',detail=str(exc)))
            continue
        try:
            links=_links(record,tid,start,end);family=record['family'];identity=record['id']
            if not links:continue
            stages=[];source=PERFETTO
            if family=='task':
                source=ARK
                submitted,ready,begin,finish=[_timestamp(record[key]) for key in (
                    'submitted_ns','ready_ns','start_ns','end_ns')]
                if not submitted<=ready<=begin<=finish:raise ValueError('invalid task lifecycle order')
                stages=[('task_dependency_wait','任务依赖等待',submitted,ready),
                    ('task_queue_wait','任务排队等待',ready,begin)]
            elif family=='ipc':
                sent,received,begin,finish,reply=[_timestamp(record[key]) for key in (
                    'sent_ns','received_ns','start_ns','end_ns','reply_received_ns')]
                if not sent<=received<=begin<=finish<=reply:raise ValueError('invalid IPC lifecycle order')
                if record.get('reply_to')!=identity:raise ValueError('IPC reply identity missing')
                stages=[('ipc_delivery','IPC请求投递等待',sent,received),
                    ('ipc_service_queue','IPC服务端排队等待',received,begin),
                    ('ipc_reply','IPC回包等待',finish,reply)]
            elif family in ('presentation','input'):
                association='submission_fence_identity' if family=='presentation' else 'event_frame_identity'
                if record.get('association')!=association or record.get('frame_id') is None:
                    raise ValueError('explicit frame association missing')
                if record.get('fence_id' if family=='presentation' else 'event_id') is None:
                    raise ValueError('fence or input identity missing')
                scope=finding.get('scope') or {}
                frame=next((scope[key] for key in ('do_frame_vsync_id','frame_id','frame_number') if scope.get(key) is not None),None)
                if frame is not None and str(frame)!=str(record['frame_id']):
                    raise ValueError('evidence belongs to a different frame')
                source=GPU_SOURCE if family=='presentation' else PERFETTO
                labels={'gpu':'GPU关键路径执行耗时','composition':'合成处理耗时',
                    'display':'显示端等待','render':'渲染线程处理耗时','app_draw':'应用绘制耗时',
                    'input_queue':'输入事件排队等待','input_dispatch':'输入事件分发耗时',
                    'input_handler':'输入事件处理耗时'}
                for stage in record.get('stages') or []:
                    key=stage['kind']
                    allowed={'gpu','composition','display','render','app_draw'} if family=='presentation' else {
                        'input_queue','input_dispatch','input_handler'}
                    if key not in allowed:raise ValueError('invalid linked stage kind')
                    a,b=_timestamp(stage['start_ns']),_timestamp(stage['end_ns'])
                    if b<=a:raise ValueError('invalid stage interval')
                    stages.append((family+'_'+key,labels[key],a,b))
            elif family=='runtime':
                if record.get('kind')!='stop_the_world' or tid not in (record.get('affected_tids') or []):
                    raise ValueError('concurrent GC is not a thread pause')
                stages=[('runtime_gc_pause','运行时GC暂停',_timestamp(record['start_ns']),_timestamp(record['end_ns']))]
                source=ARK
            elif family=='resource_limit':
                labels={'thermal':'温控频率上限限制','power_cap':'功耗频率上限限制','cpu_quota':'CPU配额限制等待',
                        'frequency_cap':'限频'}
                kind=record['kind'];title=labels[kind];source=POWER
                if record.get('evidence_kind')!={'thermal':'thermal_frequency_limit',
                    'power_cap':'power_frequency_limit','cpu_quota':'cgroup_cpu_throttled',
                    'frequency_cap':'cpu_frequency_limits'}[kind]:
                    raise ValueError('typed resource limit event missing')
                a,b=_timestamp(record['start_ns']),_timestamp(record['end_ns'])
                if kind!='cpu_quota' and not (0<_timestamp(record['frequency_cap'])< _timestamp(record['reference_frequency'])):
                    raise ValueError('frequency cap does not reduce reference frequency')
                states=[(row['start_ns'],row['end_ns']) for row in record.get('target_states') or []
                    if row['state']==('runnable' if kind=='cpu_quota' else 'running') and
                    (kind=='cpu_quota' or row.get('cpu') in record.get('cpus',[]))]
                emit('resource_'+kind,title,_intersections(links,_intersections([(a,b)],states)),source,
                    dict(id=identity,evidence_refs=record['evidence_refs'],metric='active_limit_overlap',
                        **(dict(frequency_cap=record['frequency_cap'],reference_frequency=record['reference_frequency'],
                            limit_origin='unknown',optimization_benefit_ms=None) if kind=='frequency_cap' else {})),
                    tracks=[dict(key='resource:'+str(identity),name='资源限制',events=[dict(name=title,start_ns=a,end_ns=b)])])
                if causes and causes[-1]['root_cause_id']=='resource_'+kind:
                    cause=causes[-1]
                    cause['evidence']='%s；关键线程覆盖时长 %.2f ms'%(title,cause['impact_duration_ms'])
                    if kind=='frequency_cap':
                        running=[dict(row,start_ns=max(row['start_ns'],span['start_ns']),end_ns=min(row['end_ns'],span['end_ns']))
                            for row in record.get('target_states') or [] if row['state']=='running' and row.get('cpu') in record.get('cpus',[])
                            for span in cause['investigation_detail']['intervals'] if row['start_ns']<span['end_ns'] and row['end_ns']>span['start_ns']]
                        estimate=estimate_savings(running,context.get('cpu_frequency_intervals') or [],
                            record['reference_frequency'],bounds=(a,b),binding_cap=record['frequency_cap'])
                        detail=cause['investigation_detail'];detail.update(estimate,
                            reference_kind='previous_uncapped_ceiling',active_limit_overlap_ms=cause['impact_duration_ms'],
                            optimization_benefit_ms=estimate['saved_ns']/1e6 if estimate['saved_ns'] is not None else None)
                        if estimate['saved_ns'] is not None:
                            cause['impact_duration_ms']=estimate['saved_ns']/1e6
                            cause['evidence']=('限频；影响时长（估算） %.2f ms；恢复频率上限 %s 可节省 %.2f ms；'
                                '仅折算同CPU达到限频上限的Running；与供给不足估算不可相加') % (
                                estimate['saved_ns']/1e6,record['reference_frequency'],estimate['saved_ns']/1e6)
                        else:
                            cause['impact_duration_ms']=0
                            cause['evidence']+='；不限频可节省时长未确认：缺少达到上限的实际频点证据，覆盖时长不等于收益'
                continue
            else:raise ValueError('unsupported scenario family')
            tracks=[]
            for key,title,a,b in stages:
                if b<a:raise ValueError('invalid lifecycle interval')
                tracks.append(dict(name=title,start_ns=a,end_ns=b))
                emit(key,title,_intersections(links,[(a,b)]),source,
                    dict(id=identity,family=family,evidence_refs=record['evidence_refs']),
                    tracks=[dict(key=family+':'+str(identity),name='关联'+{'task':'任务','ipc':'IPC','presentation':'送显','input':'输入','runtime':'运行时'}[family],events=[tracks[-1]])])
            if family in ('task','ipc'):
                if not record.get('worker_results'):
                    diagnostics.append(dict(id=identity,reason='worker_scheduler_evidence_missing',required_evidence=['query_worker_states']))
                elif any(int(r.get('unknown_ns') or 0)>0 or
                    (r.get('thread_identity') or {}).get('status')=='multiple_incarnations' for r in record['worker_results']):
                    diagnostics.append(dict(id=identity,reason='worker_scheduler_coverage_incomplete'))
                else:
                    state_spans={state:_intersections(links,[(r['start_ns'],r['end_ns'])
                        for r in record.get('worker_states') or [] if r['state']==state])
                        for state in ('running','runnable','io','d')}
                    for state,title in [('running','执行耗时'),('runnable','等待调度'),('io','IO等待'),('d','阻塞等待')]:
                        priority_detail={}
                        if state=='runnable':
                            from .priority import runnable_dependency_cause
                            waiting=record.get('waiting_context') or {}
                            contexts=[r.get('resource_context') or {} for r in record['worker_results']]
                            priorities={c.get('target_scheduler_priority') for c in contexts}
                            semantics={c.get('priority_semantics') for c in contexts}
                            blocker=next(iter(priorities)) if len(priorities)==1 else None
                            blocker_semantics=next(iter(semantics)) if len(semantics)==1 else None
                            durations={name:sum(b-a for a,b in _intersections(links,[(r['start_ns'],r['end_ns'])
                                for r in record.get('worker_states') or [] if r['state']==name]))
                                for name in ('running','runnable','sleep','io','d')}
                            cause=runnable_dependency_cause(blocker,waiting.get('target_scheduler_priority'),
                                waiting.get('priority_semantics'),blocker_semantics=blocker_semantics,
                                runnable_dominant=durations['runnable']>=max(durations.values()))
                            title='优先级反转' if cause=='priority_inversion' else 'CPU调度延迟'
                            priority_detail=dict(waiting_priority=waiting.get('target_scheduler_priority'),
                                worker_priority=blocker,priority_semantics=waiting.get('priority_semantics'))
                        label=('异步任务' if family=='task' else 'IPC服务线程')+title
                        emit(family+'_worker_'+state,label,state_spans[state],source,
                            dict(id=identity,worker_tid=record.get('worker_tid'),evidence_refs=record['evidence_refs'],**priority_detail))
                    # Apply the same function/mechanism rules to the proven
                    # worker. These are explanations of an existing dependency.
                    for worker_ordinal,r in enumerate(record['worker_results']):
                        a,b=int(r['start_time_us']*1000),int(r['end_time_us']*1000)
                        worker=_dependent_investigation(result,(0,record_index,worker_ordinal),
                            dict(finding,thread_id=record['worker_tid'],start_ns=a,end_ns=b,result=r),policy)
                        for cause in worker['causes']:
                            cause=_project_dependency_parent(deepcopy(cause),dict(family=family,id=identity,worker_tid=record['worker_tid']),
                                record.get('lifecycle_contract')=='public-lifecycle/1')
                            causes.append(cause)
        except (KeyError,ValueError,TypeError,AttributeError,OverflowError) as exc:
            diagnostics.append(dict(id=record.get('id'),family=record.get('family'),
                reason='scenario_evidence_incomplete',detail=str(exc)))
    max_depth=max(0,min(8,int(policy.get('explanation_max_depth',3))))
    if depth<max_depth:
        blockers=(result.get('sleep_investigation') or {}).get('blocker_ranking') or []
        for blocker_ordinal,blocker in enumerate(blockers[:8]):
            worker_result=blocker.get('result')
            contribution=int(blocker.get('contribution_ns') or 0)
            if not worker_result or contribution<minimum:continue
            nested=_dependent_investigation(result,(1,blocker_ordinal),dict(finding,thread_id=blocker['thread_id'],result=worker_result),
                policy,include_existing=False,depth=depth+1)
            for cause in nested['causes']:
                cause=deepcopy(cause)
                if not cause['root_cause_id'].startswith('blocker_'):cause['root_cause_id']='blocker_'+cause['root_cause_id']
                if not cause['root_cause'].startswith('依赖线程'):cause['root_cause']='依赖线程'+cause['root_cause']
                cause['impact_duration_ms']=min(cause['impact_duration_ms'],contribution/1e6)
                cause['evidence']+='；阻塞贡献 %.2f ms；TID %s'%(contribution/1e6,blocker['thread_id'])
                _project_dependency_parent(cause,dict(family='wakeup_dependency',worker_tid=blocker['thread_id']))
                causes.append(cause)
            diagnostics.extend(nested['diagnostics'])
    elif (result.get('sleep_investigation') or {}).get('blocker_ranking'):
        diagnostics.append(dict(reason='explanation_depth_budget',limit=max_depth))
    unique={}
    for cause in causes:
        key=(cause['root_cause_id'],cause.get('thread_id'),
            (cause.get('investigation_detail') or {}).get('id'),
            str(cause.get('investigation_parent') or ''))
        unique.setdefault(key,cause)
    ids={cause['root_cause_id'] for cause in unique.values()}
    superseded=set()
    if 'runtime_pause' in ids:superseded.add('gc_pause')
    if ids.intersection({'memory_page_fault','memory_direct_reclaim'}):superseded.add('memory_reclaim')
    constraints=finding.get('constraints') or {}
    allowed=constraints.get('allowed_thread_ids');excluded=set(constraints.get('exclude_mechanisms') or [])
    gc_wait=next((cause for cause in unique.values() if cause['root_cause_id']=='gc_completion_wait'),None)
    legacy_gc_wait=bool(gc_wait and 'runtime_pause' in ids and not any(
        str(marker.get('name') or '').startswith('GC:') for marker in gc_wait.get('trace_markers') or []
        if marker.get('thread_id')==tid))
    gc_workers={worker['thread_id'] for worker in (gc_wait or {}).get('investigation_detail',{}).get('gc_workers',[])}
    def duplicate_gc(cause):
        if legacy_gc_wait:
            return cause['root_cause_id']=='gc_completion_wait'
        markers=cause.get('trace_markers') or []
        if gc_wait and cause['root_cause_id'] in ('gc_pause','runtime_pause') and markers:
            return all(GC_COMPLETION_WAIT.search(marker['name']) for marker in markers)
        return (cause['root_cause_id']=='blocker_gc_execution' and
                (cause.get('investigation_parent') or {}).get('worker_tid') in gc_workers)
    selected=[cause for cause in unique.values() if cause['root_cause_id'] not in excluded|superseded and not duplicate_gc(cause)]
    threshold=mechanism_impact_threshold(start,end,policy)
    significant=[]
    for cause in selected:
        if cause['impact_duration_ms']*1e6>=threshold:
            significant.append(cause)
        else:
            diagnostics.append(dict(reason='mechanism_impact_below_threshold',
                root_cause_id=cause['root_cause_id'],impact_duration_ms=cause['impact_duration_ms'],
                required_impact_ms=threshold/1e6,
                investigation_detail=cause.get('investigation_detail') or {},
                explanation='影响时长不足以作为根因输出；保留原始事实，不提升为主要问题'))
    selected=significant
    if allowed is not None and tid not in allowed:selected=[]
    messages={'function_state_intervals_missing':'具体调用缺少对应的调度区间，不能确定其实际工作或等待时长',
        'critical_path_evidence_invalid':'跨线程记录缺少有效标识、关键路径关联或证据引用',
        'worker_query_failed':'执行线程事实查询未完成',
        'explanation_query_budget':'进一步取证已达到查询预算，保留已取得的证据',
        'scenario_record_budget':'场景记录超出本次处理预算',
        'worker_scheduler_evidence_missing':'执行线程缺少调度事实',
        'worker_scheduler_coverage_incomplete':'执行线程调度覆盖不完整',
        'explanation_depth_budget':'依赖追查已达到深度预算',
        'scenario_evidence_incomplete':'场景记录不完整或标识、时间关系不满足判定条件'}
    details={"'ready_ns'":'未记录任务就绪时间，不能把提交到执行的整个间隔判为排队',
        'IPC reply identity missing':'IPC回包缺少明确的请求标识关联',
        'evidence belongs to a different frame':'阶段证据属于其他应用帧，不能归入当前帧',
        'concurrent GC is not a thread pause':'后台并发GC没有证明暂停当前关键线程',
        'typed resource limit event missing':'缺少明确限制事件，不能仅凭低频归因于温控、功耗或配额'}
    for diagnostic in diagnostics:
        diagnostic.setdefault('explanation',details.get(diagnostic.get('detail')) or
            messages.get(diagnostic['reason'],diagnostic['reason']))
    from .lock_owners import classify_java_lock_cause
    return dict(causes=[classify_java_lock_cause(cause) for cause in
        sorted(selected,key=lambda c:(-c['impact_duration_ms'],c['root_cause_id']))],
        diagnostics=diagnostics,queries=evidence.get('queries',0))


def is_unresolved_placeholder(title):
    return title in {'原因未明确','原因未明','根因未明确','原因待确认',
                    '长帧原因待确认','帧间隔原因待确认','Fence关联帧原因待确认'}


def append_explanations(existing,causes, *, preserve_primary=True,context=None):
    """Preserve concrete primary causes; omit unknown placeholders when explained."""
    from .lock_owners import classify_java_lock_cause, split_java_lock_cause
    from .impact import prioritize_conclusions
    from .conclusion_merge import merge_conclusions,identify_conclusions
    existing=identify_conclusions(existing,context,normalize=False)
    causes=identify_conclusions(causes,context,normalize=False)
    output=[group for index,item in enumerate(existing)
                     for group in ([classify_java_lock_cause(item)] if preserve_primary and index==0
                                   else split_java_lock_cause(item))]
    for cause in [group for cause in prioritize_conclusions(causes,preserve_primary=False)
                  for group in split_java_lock_cause(cause)]:
        output.append(dict(cause,rank=len(output)+1))
    output=merge_conclusions(output,context)
    output=[classify_java_lock_cause(item) for item in output]
    output=prioritize_conclusions(output, preserve_primary=bool(existing) and preserve_primary)
    concrete=[item for item in output if item.get('root_cause') and
              not is_unresolved_placeholder(item['root_cause']) and
              item.get('status') not in ('insufficient','candidate','unavailable')]
    if concrete and any(is_unresolved_placeholder(item.get('root_cause')) for item in output):
        output=[item for item in output if not is_unresolved_placeholder(item.get('root_cause'))]
        output=[dict(item,rank=index+1) for index,item in enumerate(output)]
    return output


def merge_evidence(results):
    """Keep disjoint, proven responsibility intervals when merging a blocker."""
    grouped={};audit=[];queries=0;limit=0
    for result in results:
        evidence=result.get('scenario_evidence') or {}
        audit.extend(evidence.get('audit') or []);queries+=evidence.get('queries',0);limit+=evidence.get('max_queries',0)
        for record in evidence.get('records') or []:
            key=(record['family'],str(record['id']))
            if key not in grouped:
                copy=deepcopy(record);copy['relationship']['intervals']=[]
                for field in ('worker_results','worker_states','target_states'):copy[field]=[]
                grouped[key]=copy
            copy=grouped[key]
            copy['relationship']['intervals'].extend(deepcopy(record['relationship']['intervals']))
            for field in ('worker_results','worker_states','target_states'):copy[field].extend(deepcopy(record.get(field) or []))
            context=record.get('waiting_context')
            if context is not None:
                prior=copy.get('waiting_context')
                if prior is None:copy['waiting_context']=deepcopy(context)
                elif any(prior.get(k)!=context.get(k) for k in ('target_scheduler_priority','priority_semantics')):
                    copy['waiting_context']=dict(prior,target_scheduler_priority=None,priority_semantics=None)
    return dict(records=list(grouped.values()),audit=audit,queries=queries,max_queries=limit,
        endpoint_pairs=[deepcopy(pair) for result in results
            for pair in (result.get('scenario_evidence') or {}).get('endpoint_pairs') or []])


def mark_explanations(chart,start,end,causes):
    """Semantic events belong on independent tracks; only B/E marks touch stacks."""
    from .network import add_network_tracks
    chart=add_network_tracks(chart,start,end,causes)
    if chart is None:return None
    for cause in causes:
        for marker in cause.get('trace_markers') or []:
            a,b=max(start,marker['start_ns']),min(end,marker['end_ns'])
            if b<=a:continue
            tid=str(marker.get('thread_id') or cause.get('thread_id') or '')
            if not tid:continue
            if marker.get('marker_type')=='state':
                # Mark real scheduler blocks, never invent a function slice.
                for track in chart.get('tracks') or []:
                    if track.get('kind')!='state' or str(track.get('thread_key'))!=tid:continue
                    for event in track.get('events') or []:
                        if str(event.get('name') or '').lower()!=marker['name'].lower():continue
                        if min(start+float(event.get('end_ms') or 0)*1e6,b)<=max(start+float(event.get('start_ms') or 0)*1e6,a):continue
                        if not any(mark['id']==event['id'] for mark in chart.get('evidence_events') or []):
                            chart.setdefault('evidence_events',[]).append(dict(id=event['id'],rank=cause.get('rank'),label=cause['root_cause']))
                continue
            track=next((r for r in chart.get('tracks') or [] if r.get('kind')=='slice' and r.get('thread_key')==tid),None)
            if track is None:
                track=dict(thread_key=tid,thread_name=tid,kind='slice',events=[])
                chart.setdefault('tracks',[]).append(track)
            matches=[event for event in track['events'] if str(event.get('name') or '').replace('H:','',1)==marker['name'].replace('H:','',1)
                and min(start+float(event.get('end_ms') or 0)*1e6,b)>max(start+float(event.get('start_ms') or 0)*1e6,a)]
            if not matches:
                event=dict(id='explanation-function:%s:%s:%s:%s'%(tid,marker['name'],a,b),name=marker['name'],
                    start_ms=(a-start)/1e6,end_ms=(b-start)/1e6,depth=0,
                    clipped=a!=marker['start_ns'] or b!=marker['end_ns'])
                track['events'].append(event);matches=[event]
            for event in matches:
                if not any(mark['id']==event['id'] for mark in chart.get('evidence_events') or []):
                    chart.setdefault('evidence_events',[]).append(dict(id=event['id'],rank=cause.get('rank'),label=cause['root_cause']))
        for track in cause.get('semantic_tracks') or []:
            key='explanation:'+track['key']
            target=next((r for r in chart.get('tracks') or [] if r.get('thread_key')==key),None)
            if target is None:
                target=dict(thread_key=key,thread_name=track['name'],kind='slice',events=[])
                chart.setdefault('tracks',[]).append(target)
            for row in track['events']:
                a,b=max(start,row['start_ns']),min(end,row['end_ns'])
                if b<=a:continue
                identity='%s:%s:%s:%s'%(key,row['name'],a,b)
                if any(event['id']==identity for event in target['events']):continue
                target['events'].append(dict(id=identity,name=row['name'],start_ms=(a-start)/1e6,
                    end_ms=(b-start)/1e6,depth=0,clipped=a!=row['start_ns'] or b!=row['end_ns']))
                chart.setdefault('evidence_events',[]).append(dict(id=identity,rank=cause.get('rank'),label=cause['root_cause']))
    return chart
