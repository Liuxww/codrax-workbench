"""Deterministic evidence-state investigation and recommendation policy."""
from collections import defaultdict
import re
from .contracts import stable_id
from .anomaly import normalize_name


INVESTIGATION_VERSION='deterministic-investigation/29-runnable-priority-only'

STATE_LABELS={'running':'执行负载','runnable':'CPU调度等待','sleep':'同步等待',
              'd':'不可中断等待','io':'IO等待'}

_CALLER_OFFSET_RE=re.compile(r'\+(?:0x)?[0-9a-fA-F]+(?:/(?:0x)?[0-9a-fA-F]+)*$')
_JAVA_LOCK_RE=re.compile(r'\b(?:monitor|lock)\s+contention\b',re.I)
_JAVA_LOCATION_RE=re.compile(r'([\w.$/-]+\.java):(\d+)')
_THREAD_INSTANCE_RULES=(
    (re.compile(r'^binder:[^_:\s]+_[0-9a-f]+$',re.I),'binder'),
    (re.compile(r'^hwbinder:[^_:\s]+_[0-9a-f]+$',re.I),'HwBinder'),
    (re.compile(r'^OS_IPC_\d+_\d+$',re.I),'OS_IPC'),
    (re.compile(r'^OS_FFRT_\d+_\d+$',re.I),'OS_FFRT'),
    (re.compile(r'^(CompThread|PresentFence)_[0-9]+$'),None),
    (re.compile(r'^(DDGRTask)__[0-9]+$'),None),
    (re.compile(r'^(dh-irq-bind|udk-irq|tppmgr-idle|keva)-[0-9]+$'),None),
    (re.compile(r'^(#tp-(?:default|io|scheduled))-[0-9]+$'),None),
    (re.compile(r'^(#pty-(?:wqp|twqp))-[0-9]+-t$'),None),
    (re.compile(r'^(ledThreadPool)-[0-9]+$'),None),
    (re.compile(r'^(#pool)-[0-9]+-thread$'),None),
)


def normalize_caller_symbol(value):
    """Drop address offsets while retaining the stable caller symbol."""
    return _CALLER_OFFSET_RE.sub('',str(value or '').strip())


def normalize_thread_name(value):
    """Remove volatile worker-instance ids while preserving semantic numbers."""
    name=str(value or '').strip()
    for pattern,replacement in _THREAD_INSTANCE_RULES:
        match=pattern.fullmatch(name)
        if match:return replacement or match.group(1)
    return name


def _sleep_java_lock(functions,segments):
    """Attribute observed Sleep overlap to an explicit ART lock slice only."""
    ranked=[]
    for function in functions or []:
        name=str(function.get('name') or '')
        if not _JAVA_LOCK_RE.search(name):continue
        left=int(function.get('start_ns') or 0);right=int(function.get('end_ns') or 0)
        if right<=left:continue
        overlaps=[]
        for segment in segments or []:
            start=max(left,int(segment.get('start_ns') or 0))
            end=min(right,int(segment.get('end_ns') or 0))
            if end>start:overlaps.append((start,end))
        duration,merged=_merged_duration(overlaps)
        if duration<=0:continue
        locations=list(_JAVA_LOCATION_RE.finditer(name))
        location=locations[-1] if locations else None
        # The last location is the blocked method's source site in ART's
        # "... at ... blocking from ..." marker. Never infer a lock owner.
        caller=('%s:%s' % (location.group(1),location.group(2)) if location else 'Java')
        ranked.append(dict(caller=caller,marker=name,lock_kind='java_monitor',
            source_file=location.group(1) if location else None,
            source_line=int(location.group(2)) if location else None,
            duration_ns=duration,impact_duration_ns=duration,
            intervals=[dict(start_ns=a,end_ns=b) for a,b in merged]))
    return max(ranked,key=lambda item:(item['duration_ns'],item['caller'])) if ranked else None


def plan_evidence_query(observation,constraints=None):
    """Choose the next deterministic fact family from shallow evidence.

    This is deliberately a closed choice, not a free-form planner.  It makes
    the state-first investigation order executable: expensive unrelated fact
    families are not queried merely because an observation was selected.
    """
    constraints=constraints or {}
    if (constraints.get('allowed_thread_ids') is not None and
            observation.get('thread_id') not in set(int(x) for x in constraints['allowed_thread_ids'])):
        return dict(profile='none',trigger_state=None,basis='constraint',
                    reason='thread_excluded_by_constraint',fact_families=[])
    result=observation.get('result') or {};states=result.get('states_ns') or {}
    comparison=observation.get('comparison',{})
    deltas=comparison.get('state_delta_ns',{}) if comparison.get('status') in ('paired','cohort') else {}
    positive={name:value for name,value in deltas.items() if value>0 and name in STATE_LABELS}
    if comparison.get('status') in ('paired','cohort'):
        if not positive:
            return dict(profile='none',trigger_state=None,basis='comparison',
                        reason='no_positive_scheduler_state_delta',fact_families=[])
        state=max(positive,key=positive.get);basis='positive_state_delta'
    elif states and sum(states.values())>0:
        state=max(states,key=states.get);basis='dominant_observed_state'
    else:
        return dict(profile='none',trigger_state=None,basis='missing',
                    reason='scheduler_evidence_missing',fact_families=[])
    families={
        'running':['functions','cpu_frequency','cpu_frequency_limits','interrupts'],
        'runnable':['scheduler_priority','competing_threads','cpu_frequency','cpu_frequency_limits','cpu_idle'],
        'sleep':['wakeup_sources','binder_endpoints'],
        'd':['blocked_reason'],
        'io':['block_io'],
    }[state]
    return dict(profile=state,trigger_state=state,basis=basis,
                reason='inspect_'+{'running':'cpu_supply_then_leaf_load','runnable':'cpu_supply',
                    'sleep':'synchronous_wait','d':'lock_contention','io':'io_blocking'}[state],
                fact_families=families)


def _running_supply(resource_context,observed_duration_ns,running_ns,threshold_ms=None):
    """Counterfactual: move Running slices to the fastest CPU at full frequency."""
    running=resource_context.get('target_running_intervals') or []
    frequencies=resource_context.get('cpu_frequency_intervals') or []
    full_frequency=resource_context.get('max_observed_cpu_frequency')
    total=sum(max(0,row['end_ns']-row['start_ns']) for row in running)
    optimized_running=0.0;covered=0
    for run in running:
        for frequency in frequencies:
            if frequency.get('cpu')!=run.get('cpu'):continue
            overlap=max(0,min(run['end_ns'],frequency['end_ns'])-
                        max(run['start_ns'],frequency['start_ns']))
            current=frequency.get('frequency')
            if not overlap or not full_frequency or current is None:continue
            covered+=overlap
            optimized_running+=overlap*min(max(float(current)/float(full_frequency),0.0),1.0)
    coverage=covered/total if total else 0.0
    # Uncovered Running is deliberately left unchanged. This makes the
    # counterfactual conservative and prevents missing frequency events from
    # fabricating a supply problem.
    optimized_running+=max(0,int(running_ns)-covered)
    observed_duration_ns=max(0,int(observed_duration_ns))
    running_ns=max(0,int(running_ns))
    estimated=max(0,observed_duration_ns-running_ns)+optimized_running
    supply_ratio=(optimized_running/running_ns if running_ns else None)
    impact_duration_ns=max(0,observed_duration_ns-int(round(estimated)))
    threshold_ns=(float(threshold_ms)*1_000_000 if threshold_ms is not None else None)
    status=('insufficient' if threshold_ns is not None and coverage>=0.80 and
            full_frequency and impact_duration_ns>0 and observed_duration_ns>=threshold_ns and
            estimated<threshold_ns else 'load_required')
    return dict(status=status,total_running_ns=total,covered_running_ns=covered,
                coverage_ratio=coverage,max_observed_cpu_frequency=full_frequency,
                supply_ratio=supply_ratio,impact_duration_ns=impact_duration_ns,
                estimated_full_supply_duration_ns=int(round(estimated)),
                threshold_ns=int(round(threshold_ns)) if threshold_ns is not None else None)


def _merged_duration(intervals):
    merged=[]
    for left,right in sorted((int(a),int(b)) for a,b in intervals if int(b)>int(a)):
        if not merged or left>merged[-1][1]:merged.append([left,right])
        else:merged[-1][1]=max(merged[-1][1],right)
    return sum(right-left for left,right in merged),merged


def _exclusive_function_load(functions,running_intervals=None):
    """Aggregate exclusive/self Running; children are removed from every parent."""
    def node_key(value):
        # Marker identities are tuples in the in-memory parser but become
        # arrays after the durable JSON cache round trip.  Both forms name the
        # same node and must remain usable as dictionary keys on resumed runs.
        if isinstance(value,list):return tuple(node_key(item) for item in value)
        if isinstance(value,dict):return tuple(sorted((key,node_key(item)) for key,item in value.items()))
        return value
    children={}
    for row in functions:
        children.setdefault(node_key(row.get('parent_id')),[]).append(row)
    running_bounds=[(row['start_ns'],row['end_ns']) for row in (running_intervals or [])]
    grouped={}
    for row in functions:
        if not row.get('complete') or not row.get('scheduler_coverage_complete',row.get('complete')):
            continue
        start=int(row.get('start_ns',0));end=int(row.get('end_ns',0))
        direct=children.get(node_key(row.get('id')),[])
        child_bounds=[(max(start,int(child.get('start_ns',start))),
                       min(end,int(child.get('end_ns',end)))) for child in direct]
        child_wall,merged_children=_merged_duration(child_bounds)
        if running_bounds:
            covered=[]
            for child_start,child_end in merged_children:
                for run_start,run_end in running_bounds:
                    left=max(child_start,run_start);right=min(child_end,run_end)
                    if right>left:covered.append((left,right))
            child_running,_=_merged_duration(covered)
        else:
            child_running=min(int((row.get('states_ns') or {}).get('running',0) or 0),
                              sum(int((child.get('states_ns') or {}).get('running',0) or 0)
                                  for child in direct))
        inclusive_running=int((row.get('states_ns') or {}).get('running',0) or 0)
        exclusive_running=max(0,inclusive_running-child_running)
        wall=max(0,end-start);exclusive_wall=max(0,wall-child_wall)
        name=row.get('name') or '未知叶子函数'
        item=grouped.setdefault(name,dict(name=name,calls=0,running_ns=0,wall_ns=0,
                                           inclusive_running_ns=0,inclusive_wall_ns=0,
                                           leaf_calls=0,complete=True,source_ids=[],_call_ids=set()))
        call_identity=row.get('call_identity',row.get('id'))
        if call_identity is None:call_identity=('anonymous',name,start,end)
        call_identity=node_key(call_identity)
        if call_identity not in item['_call_ids']:
            item['_call_ids'].add(call_identity);item['calls']+=1
        item['running_ns']+=exclusive_running;item['wall_ns']+=exclusive_wall
        item['inclusive_running_ns']+=inclusive_running;item['inclusive_wall_ns']+=wall
        if not direct:item['leaf_calls']+=1
        if row.get('id') is not None:item['source_ids'].append(row['id'])
    for item in grouped.values():item.pop('_call_ids',None)
    return sorted(grouped.values(),key=lambda row:(-row['running_ns'],-row['wall_ns'],row['name']))


def _leaf_function_load(functions):
    """Compatibility alias; ranking now uses exclusive Running for all nodes."""
    return _exclusive_function_load(functions)


def _root_cause_label(hypothesis):
    mechanism=hypothesis.get('mechanism')
    if mechanism=='sleep_dependency':
        return str((hypothesis.get('sleep_detail') or {}).get('cause') or '原因待确认')
    if mechanism=='cpu_supply':return '供给不足'
    if mechanism=='function_load':
        detail=hypothesis.get('function_detail') or {}
        return str(hypothesis.get('function') or detail.get('name') or '线程')+'高负载'
    if mechanism=='priority_insufficiency':return '优先级不足'
    if mechanism=='priority_inversion':return '优先级反转'
    if mechanism=='cpu_scheduling_delay':return 'CPU调度延迟'
    if mechanism=='lock_contention':
        return str((hypothesis.get('wait_detail') or {}).get('caller') or '线程')+'锁竞争'
    if mechanism=='io_blocking':
        detail=hypothesis.get('io_detail') or {}
        thread=normalize_thread_name(detail.get('thread_name')) or ('线程%s' % detail.get('thread_id')
                   if detail.get('thread_id') is not None else '线程')
        return thread+('' if thread.startswith('线程') or thread.endswith('线程') else '线程')+'IO阻塞'
    return '原因待确认'


def analyze_observation(observation, facts, constraints=None, policy=None):
    constraints=constraints or {}
    policy=policy or {}
    result=facts.get('result') or facts
    states=result.get('states_ns') or {}
    unknown=result.get('unknown_ns',0)
    known=sum(states.values())
    comparison=observation.get('comparison',{})
    state_deltas=comparison.get('state_delta_ns',{}) if comparison.get('status') in ('paired','cohort') else {}
    resource_delta=comparison.get('resource_delta',{})
    positive_deltas={name:value for name,value in state_deltas.items() if value>0}
    decision=[];hypotheses=[];selected_function=None;other_function_details=[];supply=None
    wait_detail=None;io_detail=None;sleep_detail=None;candidate_impact_ns=0
    allowed_threads=constraints.get('allowed_thread_ids')
    excluded=set(constraints.get('exclude_mechanisms') or [])
    if allowed_threads is not None and observation.get('thread_id') not in set(int(x) for x in allowed_threads):
        hypotheses.append(dict(mechanism='excluded_by_constraint',status='insufficient',
                               reason='当前线程不在本次约束允许的线程集合中'))
        decision.append(('apply_thread_constraint','stop','用户约束排除了当前线程'))
    elif result.get('thread_identity',{}).get('status')=='multiple_incarnations':
        hypotheses.append(dict(mechanism='unknown',status='insufficient',reason='查询区间跨越同一 TID 的多个生命周期，不能合并为同一线程结论'))
        decision.append(('inspect_thread_identity','stop','线程身份在查询区间内发生复用'))
    elif not states or known==0:
        hypotheses.append(dict(mechanism='unknown',status='insufficient',reason='scheduler_evidence_missing'))
        decision.append(('inspect_scheduler','stop','缺少调度事实且当前无补证能力'))
    else:
        no_positive_pair=comparison.get('status') in ('paired','cohort') and not positive_deltas
        if no_positive_pair:
            dominant=max(states,key=states.get);duration=0;delta_basis=True
        elif positive_deltas:
            dominant=max(positive_deltas,key=positive_deltas.get);duration=positive_deltas[dominant]
            delta_basis=True
        else:
            dominant=max(states,key=states.get);duration=states[dominant];delta_basis=False
        mechanism={'running':'function_load','runnable':'cpu_supply','sleep':'synchronous_wait',
                   'd':'lock_contention','io':'io_blocking'}[dominant]
        status='candidate';reason=(STATE_LABELS[dominant]+'相对基线增加 %.2f ms' % (duration/1000000)
                                  if delta_basis else STATE_LABELS[dominant]+'占已知时长最高')
        if no_positive_pair:
            mechanism='unknown';status='insufficient';reason='配对 Trace 中未观察到正向调度状态增量，现有事实不能解释业务劣化'
        elif dominant=='running':
            functions=result.get('functions',[])
            resource_context=result.get('resource_context',{})
            observed_duration=max(0,int(observation.get('end_ns',0))-int(observation.get('start_ns',0)))
            if not observed_duration:
                observed_duration=sum(states.values())+int(unknown or 0)
            supply=_running_supply(resource_context,observed_duration,states.get('running',0),
                                    policy.get('supply_threshold_ms'))
            if observation.get('supply_judgment_scope')=='sleep_blocker':
                ratio_threshold=float(policy.get('sleep_supply_ratio_threshold',0.60))
                supply['status']=('insufficient' if supply['coverage_ratio']>=0.80 and
                    supply['supply_ratio'] is not None and supply['supply_ratio']<ratio_threshold and
                    supply['impact_duration_ns']>0 else 'load_required')
                supply.update(judgment_basis='sleep_blocker_supply_ratio',ratio_threshold=ratio_threshold)
            interrupts=resource_context.get('interrupt_totals_ns',{})
            interrupt_ns=sum(interrupts.values())
            interrupt_delta=max([0]+list(resource_delta.get('interrupt_delta_ns',{}).values()))
            if supply['status']=='insufficient':
                mechanism='cpu_supply';status='supported'
                reason=('供给 %.1f%%，按观测最高频率估算可优化 %.2f ms') % (
                            (supply.get('supply_ratio') or 0)*100,
                            supply.get('impact_duration_ns',0)/1000000)
            elif interrupt_ns>max(duration//2,1_000_000) and interrupts and (
                    comparison.get('status') not in ('paired','cohort') or interrupt_delta>0):
                name,value=max(interrupts.items(),key=lambda item:item[1])
                mechanism='interrupt_pressure';status='supported'
                reason=('未满足供给不足判定条件；关键区间内 %s 中断在目标线程同 CPU 的 Running 片段内占用 %.2f ms；'
                        '入口/出口已按事件族、CPU 与向量完成配对') % (name,value/1000000)
            else:
                leaves=_exclusive_function_load(functions,resource_context.get('target_running_intervals'))
                delta_by_name={row.get('function'):row for row in comparison.get('function_deltas',[])}
                for leaf in leaves:
                    delta=delta_by_name.get(leaf['name']) or {}
                    leaf['running_delta_ns']=int(delta.get('exclusive_running_delta_ns',
                                                         delta.get('running_delta_ns',0)) or 0)
                    leaf['call_delta']=delta.get('call_delta',0) or 0
                if comparison.get('status') in ('paired','cohort'):
                    candidates=[row for row in leaves if row['running_delta_ns']>0 or row['call_delta']>0]
                    candidates.sort(key=lambda row:(-row['running_delta_ns'],-row['running_ns'],row['name']))
                else:candidates=leaves
                if not candidates:
                    mechanism='unknown';status='insufficient'
                    reason='未满足供给不足判定条件，但没有完整叶子函数证据可以解释 Running 耗时'
                else:
                    top=candidates[0]
                    explanatory_ns=(top['running_delta_ns'] if comparison.get('status') in ('paired','cohort')
                                    else top['running_ns'])
                    minimum=max(int(float(policy.get('function_load_min_duration_ms',1.0))*1_000_000),
                                int(duration*float(policy.get('function_load_min_running_ratio',0.10))))
                    share=explanatory_ns/duration if duration else 0.0
                    if explanatory_ns<minimum:
                        mechanism='unknown';status='insufficient'
                        candidate_impact_ns=max(0,int(explanatory_ns))
                        reason=('未满足供给不足判定条件；%s 的 Running %.2f ms（%d 次）仅解释主要 Running 的 %.0f%%，'
                                '不足以认定为根因') % (top['name'],explanatory_ns/1000000,top['calls'],share*100)
                    else:
                        mechanism='function_load';status='supported'
                        selected_function=top
                        other_function_details=[dict(
                            name=row['name'],calls=row['calls'],
                            exclusive_running_ns=row['running_ns'])
                            for row in sorted(leaves,key=lambda item:(-item['running_ns'],-item['calls'],item['name']))
                            if row['name']!=top['name'] and row['running_ns']>0][:5]
                        if comparison.get('status') in ('paired','cohort'):
                            reason=('未满足供给不足判定条件；%s 的 Running 相对基线增加 %.2f ms（目标 %d 次，调用差 %+.0f），'
                                    '解释主要 Running 增量的 %.0f%%') % (
                                        top['name'],explanatory_ns/1000000,top['calls'],top['call_delta'],share*100)
                        else:
                            reason=('未满足供给不足判定条件；%s 在 %d 次调用中 Running %.2f ms，'
                                    '解释主要 Running 的 %.0f%%') % (
                                        top['name'],top['calls'],explanatory_ns/1000000,share*100)
        elif dominant=='sleep':
            analysis=result.get('sleep_investigation') or {}
            java_lock=_sleep_java_lock(result.get('functions'),analysis.get('segments'))
            top=analysis.get('top_blocker') or {}
            nested_result=top.get('result')
            if java_lock:
                wait_detail=java_lock;mechanism='lock_contention';status='supported'
                reason='%s锁竞争，影响时长 %.2f ms' % (
                    java_lock['caller'],java_lock['impact_duration_ns']/1e6)
            elif nested_result:
                # The dependency tree has already attributed Sleep to this
                # blocker.  Its own Sleep time must not recursively win the
                # state selector again; analyse the accumulated executable /
                # runnable / D / IO portions through the established rules.
                nested_result=dict(nested_result)
                nested_states=dict(nested_result.get('states_ns') or {});nested_states['sleep']=0
                nested_result['states_ns']=nested_states
                nested_observation=dict(observation_id=stable_id('sleep-blocker',[
                    observation.get('observation_id'),top.get('thread_id')]),
                    thread_id=top.get('thread_id'),start_ns=0,end_ns=int(top.get('contribution_ns') or 0),
                    supply_judgment_scope='sleep_blocker',
                    comparison={'status':'single_dataset'},result=nested_result)
                nested_constraints={key:value for key,value in constraints.items()
                                    if key!='allowed_thread_ids'}
                nested_hypotheses,_,_=analyze_observation(nested_observation,nested_observation,
                                                          nested_constraints,policy)
                nested=next((row for row in nested_hypotheses if row.get('status')=='supported'),
                            nested_hypotheses[0] if nested_hypotheses else None)
                # Compare the established dependency's priorities directly;
                # an absolute low-priority threshold is irrelevant here.
                main_context=result.get('resource_context') or {}
                blocker_context=nested_result.get('resource_context') or {}
                semantics=main_context.get('priority_semantics')
                main_priority=main_context.get('target_scheduler_priority')
                priority_rows=blocker_context.get('target_runnable_priority_durations') or []
                known_rows=[row for row in priority_rows if row.get('scheduler_priority') is not None]
                dominant_priority=max(known_rows,key=lambda row:row.get('duration_ns',0)) if known_rows else None
                blocker_priority=((dominant_priority or {}).get('scheduler_priority')
                                  if dominant_priority else blocker_context.get('target_scheduler_priority'))
                priority_ns=int((dominant_priority or {}).get('duration_ns') or 0)
                runnable_ns=int(nested_states.get('runnable') or 0)
                if not dominant_priority and blocker_priority is not None:priority_ns=runnable_ns
                runnable_dominant=(runnable_ns>max([0]+[int(value or 0)
                    for state,value in nested_states.items() if state!='runnable']))
                same_semantics=(semantics is not None and semantics==blocker_context.get('priority_semantics'))
                lower_priority=(same_semantics and main_priority is not None and blocker_priority is not None and (
                    (semantics=='linux_sched_lower_number_is_higher' and blocker_priority>main_priority) or
                    (semantics=='higher_number_is_higher' and blocker_priority<main_priority)))
                if runnable_dominant and lower_priority and priority_ns>0:
                    nested=dict(mechanism='priority_inversion',status='supported',
                        reason='阻塞线程优先级 %s 低于等待线程优先级 %s，阻塞贡献区间内以 Runnable 为主（%.2f ms）' % (
                            blocker_priority,main_priority,runnable_ns/1e6),
                        candidate_impact_ns=runnable_ns,
                        priority_detail=dict(semantics=semantics,waiting_thread_priority=main_priority,
                            blocker_thread_priority=blocker_priority,runnable_ns=runnable_ns,
                            priority_duration_ns=priority_ns,durations=priority_rows))
                representative=top.get('representative_segment') or {}
                blocked_function=representative.get('blocked_function') or '主线程函数'
                blocker_name=normalize_thread_name(top.get('thread_name')) or '线程%s' % top.get('thread_id')
                blocker_functions=nested_result.get('functions') or []
                nested_reason=(nested or {}).get('reason') or '阻塞线程分析未返回具体证据结论'
                if runnable_dominant and (nested or {}).get('mechanism')!='priority_inversion':
                    if main_priority is None:priority_reason='等待线程优先级未提取，无法比较优先级反转'
                    elif blocker_priority is None:priority_reason='阻塞线程优先级未提取，无法比较优先级反转'
                    elif not same_semantics or semantics not in ('linux_sched_lower_number_is_higher','higher_number_is_higher'):
                        priority_reason='优先级数值方向缺失或不一致，无法比较优先级反转'
                    else:priority_reason='阻塞线程优先级 %s 不低于等待线程优先级 %s，未满足优先级反转条件' % (blocker_priority,main_priority)
                    nested_reason='阻塞线程 Runnable %.2f ms；%s' % (runnable_ns/1e6,priority_reason)
                    nested=dict(mechanism='cpu_scheduling_delay',status='supported',reason=nested_reason,
                        candidate_impact_ns=runnable_ns,
                        priority_detail=dict(waiting_thread_priority=main_priority,
                            blocker_thread_priority=blocker_priority,semantics=semantics))
                if nested_reason=='scheduler_evidence_missing':
                    nested_reason='扣除阻塞线程自身 Sleep 后，缺少 Running、Runnable、D 或 IO 调度事实'
                sleep_detail=dict(blocked_function=blocked_function,
                    blocker_thread_id=top.get('thread_id'),blocker_thread_name=blocker_name,
                    contribution_ns=int(top.get('contribution_ns') or 0),
                    sleep_segment_count=len(top.get('segment_contributions') or []),
                    intervals=top.get('intervals') or [],root_cause=nested,
                    analysis_diagnostic=dict(status=(nested or {}).get('status') or 'insufficient',
                        scope='attributed_blocking_intervals',
                        mechanism=(nested or {}).get('mechanism'),reason=nested_reason,
                        states_ns=nested_states,
                        excluded_sleep_ns=int((top['result'].get('states_ns') or {}).get('sleep') or 0),
                        unknown_ns=int(nested_result.get('unknown_ns') or 0),
                        function_count=len(blocker_functions),
                        complete_function_count=sum(bool(function.get('complete') and
                            function.get('scheduler_coverage_complete',function.get('complete')))
                            for function in blocker_functions),
                        priority_comparison=dict(waiting_thread_priority=main_priority,
                            blocker_thread_priority=blocker_priority,semantics=semantics,
                            same_semantics=same_semantics,lower_priority=lower_priority,
                            runnable_dominant=runnable_dominant),
                        function_load_min_duration_ms=float(policy.get('function_load_min_duration_ms',1.0)),
                        function_load_min_running_ratio=float(policy.get('function_load_min_running_ratio',0.10))))
                if nested and nested.get('status')=='supported':
                    mechanism='sleep_dependency';status='supported'
                    cause='%s被%s阻塞，%s' % (blocked_function,blocker_name,_root_cause_label(nested))
                    reason=('%s；累计阻塞贡献 %.2f ms，覆盖 %d 段 Sleep') % (
                        cause,int(top.get('contribution_ns') or 0)/1000000,
                        len(top.get('segment_contributions') or []))
                    sleep_detail['cause']=cause
                else:
                    mechanism='synchronous_wait';status='insufficient'
                    candidate_impact_ns=max(0,int(top.get('contribution_ns') or 0))
                    diagnostic=sleep_detail['analysis_diagnostic']
                    state_summary='、'.join('%s %.2f ms' % (STATE_LABELS.get(state,state),
                        int(nested_states.get(state) or 0)/1e6) for state in ('running','runnable','d','io'))
                    reason=('%s被%s阻塞，阻塞线程根因待确认：%s；阻塞贡献区间内 %s；'
                            '完整函数 %d/%d，未知时长 %.2f ms，自身 Sleep %.2f ms 已排除') % (
                        blocked_function,blocker_name,nested_reason,state_summary,
                        diagnostic['complete_function_count'],diagnostic['function_count'],
                        diagnostic['unknown_ns']/1e6,diagnostic['excluded_sleep_ns']/1e6)
            elif analysis.get('segments'):
                status='insufficient';reason='已检查所有不小于100微秒的Sleep，但唤醒关系不足以定位阻塞线程'
            else:
                status='insufficient';reason='没有不小于100微秒且可分析的Sleep'
        elif dominant=='runnable':
            context=result.get('resource_context',{})
            competitors=sorted((row for row in context.get('runnable_running_threads',[])
                if int(row.get('running_ns') or 0)>0 and row.get('thread_id')!=observation.get('thread_id')),
                key=lambda row:(-int(row.get('running_ns') or 0),str(row.get('thread_id'))))
            priority_rows=context.get('target_runnable_priority_durations',[])
            frequency_delta=resource_delta.get('median_cpu_frequency_delta')
            limit_delta=resource_delta.get('median_cpu_max_limit_delta')
            competing_delta=[(name,value) for name,value in resource_delta.get('competing_running_delta_ns',{}).items()
                             if value>0]
            dominant_priority=(max(priority_rows,key=lambda row:row.get('duration_ns',0))
                               if priority_rows else None)
            target_priority=(dominant_priority or {}).get('scheduler_priority')
            low_priority_ns=int((dominant_priority or {}).get('duration_ns') or 0)
            runnable_ns=int(states.get('runnable',0) or 0)
            long_low_priority=(low_priority_ns>=max(
                int(float(policy.get('low_priority_min_duration_ms',1.0))*1_000_000),
                int(runnable_ns*float(policy.get('low_priority_min_runnable_ratio',0.5)))))
            # Raw Linux scheduler priority uses a lower numeric value for a
            # higher priority. The user-provided threshold defines what this
            # analysis considers low; absence of a threshold forbids a firm
            # priority-insufficiency conclusion. Competitor priority is not a
            # gate because a scheduler/affinity bug may violate expectations.
            priority_threshold=policy.get('low_priority_threshold')
            target_is_low_priority=(priority_threshold is not None and target_priority is not None and
                                    target_priority>priority_threshold)
            priority_detail=dict(
                semantics=context.get('priority_semantics'),
                durations=[dict(row) for row in priority_rows],
                low_priority_threshold=priority_threshold,
                low_priority_duration_ns=low_priority_ns,
                competitors=[dict(row) for row in competitors[:5]])
            if long_low_priority and target_is_low_priority:
                mechanism='priority_insufficiency';status='supported'
                reason=('目标线程在低调度优先级 %s 下处于 Runnable %.2f ms') % (
                    target_priority,low_priority_ns/1000000)
            elif limit_delta is not None and limit_delta<0:
                reason='Runnable 等待增加；目标区间 CPU 最高频率约束中位值相对基线降低 %s（Trace 频率单位）' % abs(limit_delta)
            elif frequency_delta is not None and frequency_delta<0:
                reason='Runnable 等待增加；目标区间 CPU 中位频率相对基线降低 %s（Trace 频率单位）' % abs(frequency_delta)
            else:
                reason='Runnable 等待 %.2f ms；%s' % (runnable_ns/1e6,
                    '当前调度优先级未提取' if target_priority is None else
                    '当前调度优先级 %s，未满足优先级不足判定条件' % target_priority)
            if mechanism!='priority_insufficiency':
                mechanism='cpu_scheduling_delay';status='supported'
                candidate_impact_ns=runnable_ns
        elif dominant=='d':
            waits=result.get('kernel_wait_context',{})
            blocked=waits.get('blocked_reasons',[])
            caller_intervals=defaultdict(list);caller_fallback_ns=defaultdict(int)
            for row in blocked:
                if row.get('resolved_wait_state') not in (None,'d') or row.get('io_wait')==1:continue
                caller=normalize_caller_symbol(row.get('caller'))
                if not caller:continue
                left=row.get('wait_start_ns');right=row.get('wait_end_ns')
                if left is not None and right is not None and int(right)>int(left):
                    caller_intervals[str(caller)].append((int(left),int(right)))
                else:
                    caller_fallback_ns[str(caller)]+=int(row.get('duration_ns') or 0)
            ranked=[]
            for caller in set(caller_intervals)|set(caller_fallback_ns):
                caller_ns,merged=_merged_duration(caller_intervals.get(caller,[]))
                caller_ns+=caller_fallback_ns.get(caller,0)
                ranked.append(dict(caller=caller,duration_ns=caller_ns,impact_duration_ns=caller_ns,
                    intervals=[dict(start_ns=left,end_ns=right) for left,right in merged]))
            ranked.sort(key=lambda row:(-row['duration_ns'],row['caller']))
            if ranked and ranked[0]['duration_ns']>0:
                wait_detail=ranked[0];status='supported';mechanism='lock_contention'
                reason=('%s锁竞争，caller时长 %.2f ms，影响时长 %.2f ms' % (
                    wait_detail['caller'],wait_detail['duration_ns']/1000000,
                    wait_detail['impact_duration_ns']/1000000))
            else:
                status='candidate';reason='D状态增加，但没有可关联到D区间的caller证据'
        elif dominant=='io':
            waits=result.get('kernel_wait_context',{})
            by_file={};interval_members=defaultdict(list)
            requests=[]
            for request_index,request in enumerate(waits.get('io_requests',[])):
                intervals=set()
                for row in request.get('io_state_intervals',[]):
                    left=int(row['start_ns']);right=int(row['end_ns'])
                    if right>left:intervals.add((left,right))
                if not intervals:continue
                conversion=request.get('conversion') or {};mapped=conversion.get('mapped') or {}
                file_name=(mapped.get('display_name') or mapped.get('path') or mapped.get('normalized_key') or
                           mapped.get('file_identity'))
                identity_kind='converted_path'
                if conversion.get('status')!='mapped' or not file_name:
                    raw=request.get('raw_identity') or {}
                    dev=request.get('dev') or raw.get('dev')
                    ino=request.get('ino') if request.get('ino') is not None else raw.get('ino')
                    if dev and ino is not None:
                        try:ino_text=hex(int(ino))
                        except (TypeError,ValueError):ino_text=str(ino)
                        file_name='dev %s ino %s' % (dev,ino_text)
                        identity_kind='raw_dev_ino'
                    else:
                        file_name=None;identity_kind=None
                page_count=request.get('page_count')
                weight=(int(page_count) if isinstance(page_count,int) and not isinstance(page_count,bool) and
                        page_count>0 else 1)
                item=dict(index=request_index,file=(str(file_name) if file_name else None),
                          identity_kind=identity_kind,
                          weight=weight,has_page_weight=page_count is not None,intervals=intervals)
                requests.append(item)
                if file_name:
                    file_item=by_file.setdefault(str(file_name),dict(count=0,impact_duration_ns=0,
                        intervals=[],weighted_events=0))
                    # One request is one matched mm_filemap_add_to_page_cache event.
                    file_item['count']+=1
                    file_item['weighted_events']+=weight
                for interval in intervals:interval_members[interval].append(item)
            # A filemap point event has no duration.  The containing scheduler
            # IO interval is the observable blocking budget; allocate that
            # budget once across its events.  This prevents each file from
            # claiming the full interval and double-counting impact.
            for (left,right),members in interval_members.items():
                ordered=sorted(members,key=lambda row:row['index'])
                total_weight=sum(row['weight'] for row in ordered)
                remaining=right-left;remaining_weight=total_weight
                for position,row in enumerate(ordered):
                    if position==len(ordered)-1:
                        share=remaining
                    else:
                        share=(remaining*row['weight'])//remaining_weight
                    remaining-=share;remaining_weight-=row['weight']
                    if row['file']:
                        file_item=by_file[row['file']]
                        file_item['impact_duration_ns']+=share
                        file_item['intervals'].append((left,right))
            ranked=[]
            for file_name,item in by_file.items():
                _,merged=_merged_duration(item['intervals'])
                impact_ns=int(item['impact_duration_ns'])
                identity_kind=next((row.get('identity_kind') for row in requests
                                    if row.get('file')==file_name),None)
                ranked.append(dict(file=file_name,file_identity_kind=identity_kind,
                    count=item['count'],impact_duration_ns=impact_ns,
                    average_event_impact_ns=(impact_ns/item['count'] if item['count'] else 0),
                    estimated=True,
                    estimation_method=('io_interval_weighted_by_folio_pages'
                        if any(row['has_page_weight'] for row in requests if row['file']==file_name)
                        else 'io_interval_equal_share_by_filemap_event'),
                    intervals=[dict(start_ns=left,end_ns=right) for left,right in merged]))
            ranked.sort(key=lambda row:(-row['count'],-row['impact_duration_ns'],row['file']))
            if ranked:
                io_detail=dict(ranked[0])
                io_detail['other_files']=[dict(row) for row in ranked[1:6]]
                io_detail.update(thread_id=observation.get('thread_id'),
                                 thread_name=result.get('thread_name'))
                status='supported';mechanism='io_blocking'
                reason=('IO文件：%s %d次，影响时长 %.2f ms' % (
                    io_detail['file'],io_detail['count'],io_detail['impact_duration_ns']/1000000))
            else:
                status='candidate';reason='IO状态增加，但没有完成文件映射的IO请求证据'
        if mechanism in excluded:
            status='insufficient';reason='用户约束排除了机制 '+mechanism
            decision.append(('apply_mechanism_constraint','stop',reason))
        else:
            decision.append(('select_state_branch','inspect_'+mechanism,reason))
        hypotheses.append(dict(mechanism=mechanism,status=status,reason=reason,state=dominant,
                               cause=(sleep_detail or {}).get('cause'),
                               observed_ns=duration,unknown_ns=unknown,
                               candidate_impact_ns=candidate_impact_ns,
                               function=selected_function['name'] if selected_function else None,
                               function_detail=(dict(name=selected_function['name'],calls=selected_function['calls'],
                                   exclusive_running_ns=selected_function['running_ns'],
                                   inclusive_running_ns=selected_function['inclusive_running_ns'],
                                   exclusive_wall_ns=selected_function['wall_ns'],
                                   inclusive_wall_ns=selected_function['inclusive_wall_ns'])
                                   if selected_function else None),
                               other_function_details=other_function_details,
                               priority_detail=(priority_detail if dominant=='runnable' else None),
                               wait_detail=wait_detail,
                               io_detail=io_detail,
                               sleep_detail=sleep_detail,
                               supply_counterfactual=supply if dominant=='running' else None))
    h=hypotheses[0]
    optimization=None
    if h['status']=='supported' and h['mechanism']=='function_load':
        top=selected_function
        optimization=dict(id=stable_id('optimization',[observation['observation_id'],top['name']]),
            observation_id=observation['observation_id'],
            object=dict(function=top['name'],thread_id=observation.get('thread_id')),
            evidence_level='supported',change='检查并消除该函数在关键区间内的不必要工作或重复调用',
            conditions=['保持返回值、顺序和数据一致性'],risks=['可能转移耗时或改变功能行为'],
            expected_direction='减少关键区间 Running 时长',expected_benefit_ms=None,
            verification=['相同指标口径和场景重新采集','确认函数 Running 下降','确认业务异常计数下降','执行功能回归并保留回滚方案'],
            source_status='source_unverified')
    records=[]
    for i,(action,outcome,decision_reason) in enumerate(decision):
        stop_reason=(decision_reason if outcome=='stop' else
                     'evidence_requirement_reached' if h['status']=='supported' else
                     'current_branch_exhausted_with_candidate_or_insufficient_evidence')
        records.append(dict(id=stable_id('decision',[observation['observation_id'],i]),
            goal='explain_selected_performance_observation',action=action,outcome=outcome,
            reason=decision_reason,constraints=constraints,inputs=observation.get('evidence_refs',[]),
            selected_query_plan=dict(observation.get('investigation_plan') or {}),
            candidate_hypotheses=[dict(mechanism=h['mechanism'],state=h.get('state'),status=h['status'])],
            expected_query_scope=dict(start_ns=observation.get('start_ns'),end_ns=observation.get('end_ns'),
                                      thread_id=observation.get('thread_id')),
            expected_cost='bounded_single_observation_'+str((observation.get('investigation_plan') or {}).get('profile','all')),
            support_criterion='typed evidence required by selected state branch',
            refute_criterion='paired or cohort delta does not support selected branch',
            alternative_action='retain observation as insufficient instead of inventing a root cause',
            actual_result=dict(status=h['status'],mechanism=h['mechanism'],reason=h['reason']),
            stop_reason=stop_reason))
    return hypotheses,records,optimization


def _group_features(finding,hypothesis=None):
    hypothesis=hypothesis or finding['hypotheses'][0];result=finding.get('result') or {};scope=finding.get('scope') or {}
    function=normalize_name(finding.get('causal_function') or finding.get('normalized_function') or
                            finding.get('top_function') or '')
    cause=normalize_name(hypothesis.get('cause') or hypothesis.get('reason') or '') if hypothesis.get('source')=='codrax' else ''
    functions=sorted(result.get('functions') or [],key=lambda row:(row.get('start_ns',0),row.get('end_ns',0)))
    call_structure=tuple(normalize_name(row.get('name') or '') for row in functions[:4] if row.get('name'))
    io_requests=[row for row in ((result.get('kernel_wait_context') or {}).get('io_requests') or [])
                 if row.get('io_state_intervals')]
    def io_identity(row):
        mapped=(row.get('conversion') or {}).get('mapped') or {}
        return str(mapped.get('normalized_key') or mapped.get('file_identity') or mapped.get('path') or
                   (str(row.get('dev') or '')+':'+str(row.get('rwbs') or '')))
    io_pattern='|'.join(sorted({io_identity(row) for row in io_requests}))
    states=result.get('states_ns') or {}
    return {
        'conclusion':normalize_name(_root_cause_label(hypothesis)),
        'specialist_cause':cause,
        'normalized_top_function':function,
        'platform':normalize_name(scope.get('platform') or finding.get('platform') or ''),
        'process_role':normalize_name(scope.get('process_role') or scope.get('thread_role') or ''),
        'phase':normalize_name(scope.get('phase') or scope.get('startup_phase') or ''),
        'call_structure':call_structure,
        'io_pattern':io_pattern,
        'dominant_state':max(states,key=states.get) if states else hypothesis.get('state') or '',
    }


def _select_group_features(members):
    """Choose useful available dimensions without random search or imputation."""
    feature_rows=[_group_features(finding,hypothesis) for finding,hypothesis in members]
    priority=('conclusion','specialist_cause','normalized_top_function','platform','process_role','phase',
              'call_structure','io_pattern','dominant_state')
    audit=[];selected=[];count=len(feature_rows)
    for name in priority:
        values=[row[name] for row in feature_rows if row[name] not in ('',(),None)]
        unique=set(values);coverage=len(values)/count if count else 0
        repeated=sum(1 for value in values if values.count(value)>1)/count if count else 0
        # A single specialist cause must remain separate from deterministic
        # unknowns. Other dimensions are useful only when they discriminate.
        choose=(name=='conclusion' and bool(values)) or (
            name in ('specialist_cause','normalized_top_function') and bool(values)) or (coverage>=0.5 and len(unique)>1)
        score=round(coverage*(1+(len(unique)-1)/max(1,count))+0.25*repeated,6)
        audit.append(dict(feature=name,coverage=round(coverage,6),cardinality=len(unique),
                          repeated_coverage=round(repeated,6),score=score,selected=choose,
                          normalization='canonical_name' if name not in ('call_structure','dominant_state') else 'exact'))
        if choose:selected.append(name)
    # Bound fragmentation while preferring semantically stronger dimensions.
    return selected[:3],audit,feature_rows


def group_findings(findings):
    by_mechanism=defaultdict(list)
    for finding in findings:
        for hypothesis in finding.get('hypotheses') or []:
            by_mechanism[hypothesis['mechanism']].append((finding,hypothesis))
    groups=defaultdict(list);audits={};population_sizes={}
    for mechanism,members in sorted(by_mechanism.items()):
        selected,audit,features=_select_group_features(members)
        audits[mechanism]=(selected,audit);population_sizes[mechanism]=len(members)
        for (finding,hypothesis),values in zip(members,features):
            signature=(mechanism,)+tuple((name,values[name] if values[name] not in ('',(),None) else '__missing__')
                                         for name in selected)
            groups[signature].append((finding,hypothesis))
    output=[]
    for signature,members in sorted(groups.items(),key=lambda x:(-len(x[1]),x[0])):
        mechanism=signature[0];selected,audit=audits[mechanism]
        feature_values=dict(signature[1:])
        affected={finding['observation_id'] for finding,hypothesis in members}
        sources={finding.get('source_id') for finding,hypothesis in members}
        metric_counts={finding.get('metric_id'):finding.get('count',0) for finding,hypothesis in members
                       if finding.get('metric_id')}
        scopes={str(sorted(finding.get('scope',{}).items())) for finding,hypothesis in members}
        statuses={hypothesis['status'] for finding,hypothesis in members}
        status=('supported' if 'supported' in statuses else 'candidate' if 'candidate' in statuses else 'insufficient')
        missing=[name for name in selected if feature_values.get(name)=='__missing__']
        function_value=(None if feature_values.get('normalized_top_function') in (None,'__missing__')
                        else feature_values['normalized_top_function'])
        specialist_cause=(members[0][1].get('cause')
                          if feature_values.get('specialist_cause') not in (None,'__missing__') else None)
        display_cause=(specialist_cause or _root_cause_label(members[0][1]) or
                       ((function_value or '线程')+'高负载' if mechanism=='function_load' else
                        '供给不足' if mechanism=='cpu_supply' else
                        '优先级不足' if mechanism=='priority_insufficiency' else
                        ((members[0][1].get('wait_detail') or {}).get('caller') or '线程')+'锁竞争'
                        if mechanism=='lock_contention' else
                        ((members[0][1].get('io_detail') or {}).get('file') or '文件')+' IO阻塞'
                        if mechanism=='io_blocking' else
                        ((members[0][1].get('sleep_detail') or {}).get('cause'))
                        if mechanism=='sleep_dependency' else None))
        output.append(dict(id=stable_id('group',signature),mechanism=mechanism,
            function=function_value,cause=display_cause,
            status=status,evidence_statuses=sorted(statuses),members=sorted(affected),independent_observations=len(affected),
            independent_sources=len(sources),scope_count=len(scopes),affected_metric_count=sum(metric_counts.values()),
            validation_status='repeated' if len(sources)>=2 else 'single_source',
            hypothesis_refs=sorted({stable_id('hypothesis',[finding['observation_id'],hypothesis.get('mechanism'),
                                                             hypothesis.get('cause'),hypothesis.get('function')])
                                    for finding,hypothesis in members}),
            selected_features=['mechanism']+selected,feature_values=feature_values,feature_selection=audit,
            distance_rule='exact_match_on_selected_features',distance_threshold=0,random_seed=None,
            exclusions=[dict(reason='missing_selected_feature',feature=name) for name in missing],
            outlier=len(members)==1 and population_sizes[mechanism]>1,revision='adaptive-deterministic-groups/5'))
    output.sort(key=lambda row:(-row['affected_metric_count'],-row['independent_observations'],row['mechanism'],row.get('function') or ''))
    return output


def attach_counterexamples(groups,findings):
    """Attach non-anomalous target observations without changing group identity.

    A normal occurrence of the same normalized function is a counterexample to
    a function-specific regression hypothesis. For mechanism-only groups we
    require the same deterministic mechanism. Baseline references are evidence
    for comparisons, not independent counterexamples.
    """
    for group in groups:
        member_ids=set(group.get('members',[]));counter=[]
        for finding in findings:
            if finding.get('side')!='target' or finding.get('observation_id') in member_ids:continue
            if finding.get('selection',{}).get('selected'):continue
            expected_features=group.get('feature_values') or {}
            function_specific=expected_features.get('normalized_top_function') not in (None,'__missing__')
            same=False
            for hypothesis in finding.get('hypotheses') or [{}]:
                values=_group_features(finding,hypothesis)
                # A normal occurrence of the same concrete function is a valid
                # counterexample even though its anomaly mechanism is unknown.
                if function_specific:
                    matches=(values.get('normalized_top_function')==
                             expected_features['normalized_top_function'])
                else:
                    matches=hypothesis.get('mechanism')==group.get('mechanism')
                    for name,expected in expected_features.items():
                        if name=='conclusion':continue
                        actual=values.get(name)
                        actual=actual if actual not in ('',(),None) else '__missing__'
                        if actual!=expected:matches=False;break
                if matches:same=True;break
            if same:counter.append(finding['observation_id'])
        previous_status=group.get('status')
        if counter and previous_status=='supported':
            group['pre_validation_status']=previous_status
            group['status']='candidate'
        group['validation']=dict(supporting_observations=len(member_ids),counterexample_observations=len(counter),
                                  counterexample_ids=sorted(counter),
                                  conclusion=('downgraded_by_counterexamples' if counter and previous_status=='supported'
                                              else 'candidate_with_counterexamples' if counter
                                              else group.get('validation_status')))
    return groups


def invalidate_optimizations_from_group_validation(groups,optimizations):
    """Fail closed when a recommendation's supporting group has a normal counterexample."""
    invalidated={identity for group in groups
                 if (group.get('validation') or {}).get('counterexample_observations',0)>0
                 for identity in group.get('members',[])}
    for candidate in optimizations:
        if candidate.get('observation_id') not in invalidated:continue
        candidate['recommendation_status']='evidence_only'
        candidate['validation_status']='invalidated_by_counterexample'
        candidate['invalidation_reason']='同一特征在可比的正常目标样本中也出现，尚不能作为可执行优化结论'
    return optimizations
