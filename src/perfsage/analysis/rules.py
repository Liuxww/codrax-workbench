"""Deterministic evidence-state investigation and recommendation policy."""
from collections import defaultdict
from dataclasses import replace
from typing import Optional, Sequence, Tuple
import re
from ..vnext.contracts import stable_id
from ..vnext.anomaly import normalize_name
from .priority import lower_priority as _priority_lower, runnable_dependency_cause
from .labels import mechanism_label
from .function_load import aggregate_exclusive_load
from .call_attribution import is_attributable_call
from .frequency_effects import frequency_scale, FrequencyIntervalIndex
from ..trace_markers import is_non_stack_marker
from .decision_models import (StateAnalyzer, StateEvidence, StateDecision, ObservationAnalyzer,
                              BlockerEvidence, BlockerClassification, IOAllocation, FunctionLoadCandidates)


INVESTIGATION_VERSION='deterministic-investigation/42-running-load-evidence'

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
        if is_non_stack_marker(function):continue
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


def state_fact_families(state):
    return list({
        'running':('functions','cpu_frequency','cpu_frequency_limits','interrupts'),
        'runnable':('scheduler_priority','competing_threads','cpu_frequency','cpu_frequency_limits','cpu_idle'),
        'sleep':('wakeup_sources','binder_endpoints'),
        'd':('blocked_reason',),
        'io':('block_io',),
    }[state])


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
    families=state_fact_families(state)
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
    from .frequency_kernel import running_supply
    measured=running_supply(running,frequencies,full_frequency)
    index=(FrequencyIntervalIndex(frequencies) if measured is None and isinstance(frequencies,(list,tuple)) and
           isinstance(running,(list,tuple)) and len(frequencies)>=32 and len(running)>=4 else None)
    if measured is not None:optimized_running,covered=measured
    for run in (running if measured is None else ()):
        for frequency in (index.overlapping(run.get('cpu'),run['start_ns'],run['end_ns']) if index else frequencies):
            if frequency.get('cpu')!=run.get('cpu'):continue
            overlap=max(0,min(run['end_ns'],frequency['end_ns'])-
                        max(run['start_ns'],frequency['start_ns']))
            current=frequency.get('frequency')
            if not overlap or not full_frequency or current is None:continue
            covered+=overlap
            optimized_running+=overlap*frequency_scale(current,full_frequency)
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
    if isinstance(intervals,(list,tuple)) and len(intervals)>=128:
        from .interval_set_kernel import union_values
        normalized=[(int(a),int(b)) for a,b in intervals if int(b)>int(a)]
        merged=union_values(normalized)
        if merged is not None:return sum(b-a for a,b in merged),merged
    merged=[]
    for left,right in sorted((int(a),int(b)) for a,b in intervals if int(b)>int(a)):
        if not merged or left>merged[-1][1]:merged.append([left,right])
        else:merged[-1][1]=max(merged[-1][1],right)
    return sum(right-left for left,right in merged),merged


def _exclusive_function_load(functions,running_intervals=None):
    """Compatibility facade for shared, pure exclusive function accounting."""
    return exclusive_function_load(functions,running_intervals)


def exclusive_function_load(functions,running_intervals=None):
    """Shared measured function accounting, independent of cause selection."""
    return aggregate_exclusive_load(functions,running_intervals,_merged_duration,
                                    is_work=is_attributable_call,use_encoded=True)


def _leaf_function_load(functions):
    """Compatibility alias; ranking now uses exclusive Running for all nodes."""
    return _exclusive_function_load(functions)


def _root_cause_label(hypothesis):
    mechanism=hypothesis.get('mechanism')
    if mechanism=='sleep_dependency':
        return str((hypothesis.get('sleep_detail') or {}).get('cause') or '原因待确认')
    return mechanism_label(hypothesis,normalize_thread=normalize_thread_name)



def _observe_running_supply(observation, states, unknown, resource_context, policy):
    """Apply the established observation and attributed-blocker supply criteria."""
    observed_duration = max(0, int(observation.get('end_ns', 0)) -
                            int(observation.get('start_ns', 0)))
    if not observed_duration:
        observed_duration = sum(states.values())+int(unknown or 0)
    supply = _running_supply(resource_context, observed_duration, states.get('running', 0),
                             policy.get('supply_threshold_ms'))
    if observation.get('supply_judgment_scope') == 'sleep_blocker':
        ratio_threshold = float(policy.get('sleep_supply_ratio_threshold', 0.60))
        supply['status'] = ('insufficient' if supply['coverage_ratio'] >= 0.80 and
                            supply['supply_ratio'] is not None and supply['supply_ratio'] < ratio_threshold and
                            supply['impact_duration_ns'] > 0 else 'load_required')
        supply.update(judgment_basis='sleep_blocker_supply_ratio', ratio_threshold=ratio_threshold)
    return supply


def _rank_running_functions(functions, running_intervals, comparison, duration=None, policy=None) -> FunctionLoadCandidates:
    """Rank complete exclusive loads using the existing comparison and tie ordering."""
    if duration is not None:
        from .core import analyze_function_scope
        complete_result = analyze_function_scope(functions, running_intervals, comparison, duration, policy)
        if complete_result is not None:
            return complete_result
    leaves = _exclusive_function_load(
        functions, running_intervals)
    delta_by_name = {row.get('function'): row for row in comparison.get('function_deltas', [])}
    for leaf in leaves:
        delta = delta_by_name.get(leaf['name']) or {}
        leaf['running_delta_ns'] = int(delta.get('exclusive_running_delta_ns',
                                                 delta.get('running_delta_ns', 0)) or 0)
        leaf['call_delta'] = delta.get('call_delta', 0) or 0
    if duration is not None:
        from .decision_kernel import select_function
        policy = policy or {}
        minimum = max(int(float(policy.get('function_load_min_duration_ms', 1.0))*1_000_000),
                      int(duration*float(policy.get('function_load_min_running_ratio', 0.10))))
        selection = select_function(leaves, comparison.get('status') in ('paired', 'cohort'), minimum)
        if selection is not None:
            candidates = [leaves[int(selection[0])]] if selection[0] >= 0 else []
            return FunctionLoadCandidates(leaves, candidates, selection)
    if comparison.get('status') in ('paired', 'cohort'):
        candidates = [row for row in leaves if row['running_delta_ns']
                      > 0 or row['call_delta'] > 0]
        candidates.sort(
            key=lambda row: (-row['running_delta_ns'], -row['running_ns'], row['name']))
    else:
        candidates = leaves
    return FunctionLoadCandidates(leaves, candidates)


def _select_running_function(loads: FunctionLoadCandidates, comparison, duration, policy,
                             initial: StateDecision, observed_running=None, clue_result=None) -> StateDecision:
    """Apply minimum contribution and project the selected function without re-ranking."""
    leaves, candidates = loads.leaves, loads.candidates
    mechanism, status, reason = initial.mechanism, initial.status, initial.reason
    selected_function = initial.selected_function
    other_function_details = initial.other_function_details
    candidate_impact_ns = initial.candidate_impact_ns
    running_clue = None
    from .decision_kernel import select_function
    native_selection = loads.native_selection
    if native_selection is None:
        minimum = max(int(float(policy.get('function_load_min_duration_ms', 1.0))*1_000_000),
                      int(duration*float(policy.get('function_load_min_running_ratio', 0.10))))
        native_selection = select_function(leaves, comparison.get('status') in ('paired', 'cohort'), minimum)
    if native_selection is not None:
        candidates = [leaves[int(native_selection[0])]] if native_selection[0] >= 0 else []
    if not candidates:
        mechanism = 'unknown'
        status = 'insufficient'
        reason = '未满足供给不足判定条件，但没有完整叶子函数证据可以解释 Running 耗时'
    else:
        top = candidates[0]
        explanatory_ns = (top['running_delta_ns'] if comparison.get('status') in ('paired', 'cohort')
                          else top['running_ns'])
        share = explanatory_ns/duration if duration else 0.0
        if (not native_selection[1] if native_selection is not None else
                top['running_ns'] <= 0 or explanatory_ns <= 0 or explanatory_ns < minimum):
            mechanism = 'unknown'
            status = 'insufficient'
            candidate_impact_ns = max(0, int(explanatory_ns))
            reason = ('未满足供给不足判定条件；%s 的 Running %.2f ms（%d 次）仅解释主要 Running 的 %.0f%%，'
                      '不足以认定为根因') % (top['name'], explanatory_ns/1000000, top['calls'], share*100)
            from .running_clues import observe,describe
            # Coverage refers to absolute target Running, not the pair's delta.
            clue_minimum=max(int(float(policy.get('function_load_min_duration_ms',1.0))*1_000_000),
                             int(duration*float(policy.get('function_load_min_running_ratio',0.10))))
            if clue_result is not None:
                from .running_clues import project
                running_clue=project(top,duration if observed_running is None else observed_running,clue_result)
            else:
                running_clue=observe(leaves,top,duration if observed_running is None else observed_running,
                                     max(0,explanatory_ns),clue_minimum)
            if running_clue is not None: reason='未满足供给不足判定条件；'+describe(running_clue)
        else:
            mechanism = 'function_load'
            status = 'supported'
            selected_function = top
            if native_selection is not None:
                other_function_details = [dict(name=leaves[int(i)]['name'],
                    calls=leaves[int(i)]['calls'], exclusive_running_ns=leaves[int(i)]['running_ns'])
                    for i in native_selection[3:3+int(native_selection[2])]]
            else:
                other_function_details = [dict(name=row['name'], calls=row['calls'],
                    exclusive_running_ns=row['running_ns'])
                    for row in sorted(leaves, key=lambda item:(-item['running_ns'], -item['calls'], item['name']))
                    if row['name'] != top['name'] and row['running_ns'] > 0][:5]
            if comparison.get('status') in ('paired', 'cohort'):
                reason = ('未满足供给不足判定条件；%s 的 Running 相对基线增加 %.2f ms（目标 %d 次，调用差 %+.0f），'
                          '解释主要 Running 增量的 %.0f%%') % (
                    top['name'], explanatory_ns/1000000, top['calls'], top['call_delta'], share*100)
            else:
                reason = ('未满足供给不足判定条件；%s 在 %d 次调用中 Running %.2f ms，'
                          '解释主要 Running 的 %.0f%%') % (
                    top['name'], top['calls'], explanatory_ns/1000000, share*100)
    return StateDecision(mechanism, status, reason, selected_function=selected_function,
                         other_function_details=other_function_details, supply=initial.supply,
                         candidate_impact_ns=candidate_impact_ns,running_clue=running_clue)


def _analyze_running(evidence: StateEvidence, initial: StateDecision) -> StateDecision:
    """Keep supply, interrupt and exclusive function-load precedence."""
    observation = evidence.observation
    result = evidence.result
    states = evidence.states
    comparison = evidence.comparison
    resource_delta = evidence.resource_delta
    duration = evidence.duration
    unknown = evidence.unknown
    policy = evidence.policy
    mechanism, status, reason = initial.mechanism, initial.status, initial.reason
    selected_function = initial.selected_function
    other_function_details = initial.other_function_details
    supply = initial.supply
    candidate_impact_ns = initial.candidate_impact_ns
    functions = result.get('functions', [])
    resource_context = result.get('resource_context', {})
    from .core import analyze_running_scope
    complete_result = (result._frame_running if getattr(result,'_frame_computed',False) else
                       analyze_running_scope(observation, result, comparison, duration, policy))
    supply = (complete_result.supply if complete_result is not None else
              _observe_running_supply(observation, states, unknown, resource_context, policy))
    interrupts = resource_context.get('interrupt_totals_ns', {})
    interrupt_ns = sum(interrupts.values()) if complete_result is None else 0
    interrupt_delta = (max([0]+list(resource_delta.get('interrupt_delta_ns', {}).values()))
                       if complete_result is None else 0)
    from .decision_kernel import running_branch
    branch = (complete_result.branch if complete_result is not None else
        running_branch(supply['status'] == 'insufficient',
        comparison.get('status') in ('paired', 'cohort'), duration, interrupt_ns, interrupt_delta))
    if branch == 1 or (branch is None and supply['status'] == 'insufficient'):
        mechanism = 'cpu_supply'
        status = 'supported'
        reason = ('供给 %.1f%%，按观测最高频率估算可优化 %.2f ms') % (
            (supply.get('supply_ratio') or 0)*100,
            supply.get('impact_duration_ns', 0)/1000000)
    elif branch == 2 or (branch is None and interrupt_ns > max(duration//2, 1_000_000) and interrupts and (
            comparison.get('status') not in ('paired', 'cohort') or interrupt_delta > 0)):
        name = complete_result.interrupt if complete_result is not None else max(interrupts, key=interrupts.get)
        value = interrupts[name]
        mechanism = 'interrupt_pressure'
        status = 'supported'
        reason = ('未满足供给不足判定条件；关键区间内 %s 中断在目标线程同 CPU 的 Running 片段内占用 %.2f ms；'
                  '入口/出口已按事件族、CPU 与向量完成配对') % (name, value/1000000)
    else:
        loads = (complete_result.loads if complete_result is not None else
            _rank_running_functions(functions, resource_context.get(
            'target_running_intervals'), comparison, duration, policy))
        return _select_running_function(loads, comparison, duration, policy, replace(initial, supply=supply),
                                        observed_running=states.get('running') or 0,
                                        clue_result=getattr(result,'_frame_running_clue',None))
    return StateDecision(mechanism, status, reason,
                         selected_function=selected_function,
                         other_function_details=other_function_details,
                         supply=supply,
                         candidate_impact_ns=candidate_impact_ns)
def _analyze_sleep_blocker(observation, top, constraints, policy,
                           analyzer: ObservationAnalyzer, gate=None, projection=None,function_counts=None) -> BlockerEvidence:
    """Recurse on attributed evidence, including upstream waits of the blocker."""
    nested_result = top['result']
    nested_result = dict(nested_result)
    nested_states = dict(nested_result.get('states_ns') or {})
    nested_states.setdefault('sleep',0)
    nested_result['states_ns'] = nested_states
    path=tuple(observation.get('_sleep_dependency_path',()))+(observation.get('thread_id'),)
    if (gate in (1,2) if gate is not None else top.get('thread_id') in path or len(path)>int(policy.get('max_wakeup_depth',8))):
        reason='等待链出现线程循环' if (gate==1 if gate is not None else top.get('thread_id') in path) else '等待链调查深度预算耗尽'
        return BlockerEvidence(nested_result,nested_states,
            dict(mechanism='synchronous_wait',status='insufficient',reason=reason),function_counts)
    nested_observation = dict(observation_id=stable_id('sleep-blocker', [
        observation.get('observation_id'), top.get('thread_id')]),
        thread_id=top.get('thread_id'), start_ns=0, end_ns=int(top.get('contribution_ns') or 0),
        supply_judgment_scope='sleep_blocker',
        _sleep_dependency_path=path,
        comparison={'status': 'single_dataset'}, result=nested_result)
    nested_constraints = {key: value for key, value in constraints.items()
                          if key != 'allowed_thread_ids'}
    nested_hypotheses, _, _ = (projection if projection is not None else
        analyzer(nested_observation, nested_observation,nested_constraints,policy))
    nested = next((row for row in nested_hypotheses if row.get('status') == 'supported'),
                  nested_hypotheses[0] if nested_hypotheses else None)
    return BlockerEvidence(nested_result, nested_states, nested,function_counts)


def _classify_blocker_priority(main_context, blocker_context, nested_states,
                               nested, native=None,priority_choice=None) -> BlockerClassification:
    """Explain an established dependency using relative priority and Runnable dominance."""
    # Compare the established dependency's priorities directly;
    # an absolute low-priority threshold is irrelevant here.
    semantics = main_context.get('priority_semantics')
    main_priority = main_context.get('target_scheduler_priority')
    priority_rows = blocker_context.get('target_runnable_priority_durations') or []
    if priority_choice is not None:
        dominant_priority=priority_rows[int(priority_choice)] if priority_choice>=0 else None
    else:
        known_rows = [row for row in priority_rows if row.get('scheduler_priority') is not None]
        dominant_priority = max(known_rows, key=lambda row: row.get(
            'duration_ns', 0)) if known_rows else None
    blocker_priority = ((dominant_priority or {}).get('scheduler_priority')
                        if dominant_priority else blocker_context.get('target_scheduler_priority'))
    priority_ns = int((dominant_priority or {}).get('duration_ns') or 0)
    runnable_ns = int(nested_states.get('runnable') or 0)
    if not dominant_priority and blocker_priority is not None:
        priority_ns = runnable_ns
    from .sleep_kernel import priority
    if native is None:
        native=priority(nested_states,priority_ns,main_priority,blocker_priority,semantics,
                        blocker_context.get('priority_semantics'),nested)
    runnable_dominant = (bool(native[2]) if native is not None else runnable_ns > max([0]+[int(value or 0)
                                                for state, value in nested_states.items() if state != 'runnable']))
    same_semantics = (semantics is not None and semantics ==
                      blocker_context.get('priority_semantics'))
    lower_priority = (bool(native[1]) if native is not None else same_semantics and _priority_lower(
        blocker_priority, main_priority, semantics))
    dependency_cause = (None if native is not None else runnable_dependency_cause(blocker_priority, main_priority, semantics,
                                                 runnable_dominant=runnable_dominant, priority_duration=priority_ns,
                                                 blocker_semantics=blocker_context.get('priority_semantics')))
    if (native[0]==1 if native is not None else same_semantics and dependency_cause == 'priority_inversion'):
        nested = dict(mechanism='priority_inversion', status='supported',
                      reason='阻塞线程优先级 %s 低于等待线程优先级 %s，阻塞贡献区间内以 Runnable 为主（%.2f ms）' % (
                          blocker_priority, main_priority, runnable_ns/1e6),
                      candidate_impact_ns=runnable_ns,
                      priority_detail=dict(semantics=semantics, waiting_thread_priority=main_priority,
                                           blocker_thread_priority=blocker_priority, runnable_ns=runnable_ns,
                                           priority_duration_ns=priority_ns, durations=priority_rows))
    nested_reason = (nested or {}).get('reason') or '阻塞线程分析未返回具体证据结论'
    if (native[0]==2 if native is not None else runnable_dominant and (nested or {}).get('mechanism') != 'priority_inversion'):
        if main_priority is None:
            priority_reason = '等待线程优先级未提取，无法比较优先级反转'
        elif blocker_priority is None:
            priority_reason = '阻塞线程优先级未提取，无法比较优先级反转'
        elif not same_semantics or semantics not in ('linux_sched_lower_number_is_higher', 'higher_number_is_higher',
                                                     'aosp_sched_lower_number_is_higher','harmony_sched_lower_number_is_higher'):
            priority_reason = '优先级数值方向缺失或不一致，无法比较优先级反转'
        else:
            priority_reason = '阻塞线程优先级 %s 不低于等待线程优先级 %s，未满足优先级反转条件' % (
                blocker_priority, main_priority)
        nested_reason = '阻塞线程 Runnable %.2f ms；%s' % (runnable_ns/1e6, priority_reason)
        nested = dict(mechanism='cpu_scheduling_delay', status='supported', reason=nested_reason,
                      candidate_impact_ns=runnable_ns,
                      priority_detail=dict(waiting_thread_priority=main_priority,
                                           blocker_thread_priority=blocker_priority, semantics=semantics))
    if nested_reason == 'scheduler_evidence_missing':
        nested_reason = '缺少可分析的调度事实'
    comparison = dict(waiting_thread_priority=main_priority,
                      blocker_thread_priority=blocker_priority, semantics=semantics,
                      same_semantics=same_semantics, lower_priority=lower_priority, runnable_dominant=runnable_dominant)
    return BlockerClassification(nested, nested_reason, comparison)
def _build_sleep_detail(top, blocker: BlockerEvidence,
                        classification: BlockerClassification, policy):
    """Project complete evidence diagnostics without deciding a different root."""
    result, states = blocker.result, blocker.states
    cause = classification.cause
    representative = top.get('representative_segment') or {}
    counts=blocker.function_counts
    if counts is None:
        functions=[row for row in (result.get('functions') or []) if not is_non_stack_marker(row)]
        counts=(len(functions),sum(bool(row.get('complete') and row.get('scheduler_coverage_complete',row.get('complete')))
                                   for row in functions))
    blocked_function = representative.get('blocked_function')
    if is_non_stack_marker({'name':blocked_function}):
        blocked_function = None
    diagnostic = dict(
        status=(cause or {}).get('status') or 'insufficient',
        scope='attributed_blocking_intervals',
        mechanism=(cause or {}).get('mechanism'), reason=classification.reason,
        states_ns=states,
        excluded_sleep_ns=0,
        unknown_ns=int(result.get('unknown_ns') or 0), function_count=counts[0],complete_function_count=counts[1],
        priority_comparison=classification.priority_comparison,
        function_load_min_duration_ms=float(policy.get('function_load_min_duration_ms', 1.0)),
        function_load_min_running_ratio=float(policy.get('function_load_min_running_ratio', 0.10)))
    if (cause or {}).get('running_clue'): diagnostic['running_clue']=cause['running_clue']
    if result.get('thread_business_context'):
        from .thread_business import describe
        diagnostic['thread_business_context']=result['thread_business_context']
        diagnostic['business_description']=describe(result['thread_business_context'])
    if states.get('sleep'):
        diagnostic['investigated_sleep_ns']=int(states['sleep'])
    return dict(
        blocked_function=blocked_function or '主线程函数',
        blocked_function_id=representative.get('blocked_function_id') if blocked_function else None,
        blocker_thread_id=top.get('thread_id'),
        blocker_thread_name=normalize_thread_name(top.get('thread_name')) or '线程%s' % top.get('thread_id'),
        contribution_ns=int(top.get('contribution_ns') or 0),
        sleep_segment_count=len(top.get('segment_contributions') or []),
        intervals=top.get('intervals') or [], root_cause=cause, analysis_diagnostic=diagnostic)


def _analyze_sleep(evidence: StateEvidence, initial: StateDecision) -> StateDecision:
    """Resolve Java lock evidence before attributed blocker analysis."""
    observation = evidence.observation
    result = evidence.result
    constraints = evidence.constraints
    policy = evidence.policy
    mechanism, status, reason = initial.mechanism, initial.status, initial.reason
    wait_detail = initial.wait_detail
    sleep_detail = initial.sleep_detail
    candidate_impact_ns = initial.candidate_impact_ns
    analysis = result.get('sleep_investigation') or {}
    java_lock = (result._frame_java if getattr(result,'_frame_computed',False) else
                 _sleep_java_lock(result.get('functions'), analysis.get('segments')))
    top = analysis.get('top_blocker') or {}
    from .sleep_kernel import plan
    native=(result._frame_wait if getattr(result,'_frame_computed',False) else
            plan(observation,top,java_lock,analysis.get('segments'),result.get('android_frame_scope'),
                 policy.get('max_wakeup_depth',8)))
    if (native is None and result.get('android_frame_scope') and java_lock and
            java_lock['impact_duration_ns'] < int(top.get('contribution_ns') or 0)):
        # A tiny main-thread monitor must not hide a larger renderer wait.
        java_lock = None
    nested_result = top.get('result')
    from .decision_kernel import wait_branch
    branch = int(native[0]) if native is not None else wait_branch(java_lock, nested_result, analysis.get('segments'))
    if branch == 1 or (branch is None and java_lock):
        wait_detail = java_lock
        mechanism = 'lock_contention'
        status = 'supported'
        reason = '%s锁竞争，影响时长 %.2f ms' % (
            java_lock['caller'], java_lock['impact_duration_ns']/1e6)
    elif branch == 2 or (branch is None and nested_result):
        waiting_observation = (dict(observation,thread_id=top['waiting_thread_id'])
                               if top.get('waiting_thread_id') is not None else observation)
        blocker = _analyze_sleep_blocker(waiting_observation, top, constraints, policy, analyze_observation,
                                       gate=int(native[1]) if native is not None else None,
                                       projection=getattr(result,'_frame_nested',None),
                                       function_counts=getattr(result,'_frame_nested_counts',None))
        waiting_context = result.get('resource_context') or {}
        for component in result.get('frame_thread_facts') or []:
            if component.get('thread_id') == top.get('waiting_thread_id'):
                waiting_context = component.get('resource_context') or {}
                break
        classification = _classify_blocker_priority(waiting_context,
                                                    blocker.result.get('resource_context') or {}, blocker.states, blocker.cause,
                                                    native=getattr(result,'_frame_blocker_priority',None),
                                                    priority_choice=(getattr(result,'_frame_priority_choices',None) or [None,None])[1])
        sleep_detail = _build_sleep_detail(top, blocker, classification, policy)
        if top.get('waiting_thread_id') is not None:
            sleep_detail['waiting_thread_id'] = top['waiting_thread_id']
        nested, nested_reason = classification.cause, classification.reason
        nested_states = blocker.states
        blocked_function = sleep_detail['blocked_function']
        blocker_name = sleep_detail['blocker_thread_name']
        if nested and nested.get('status') == 'supported':
            mechanism = 'sleep_dependency'
            status = 'supported'
            cause = '%s被%s阻塞，%s' % (blocked_function, blocker_name, _root_cause_label(nested))
            reason = ('%s；累计阻塞贡献 %.2f ms，覆盖 %d 段 Sleep') % (
                cause, int(top.get('contribution_ns') or 0)/1000000,
                len(top.get('segment_contributions') or []))
            sleep_detail['cause'] = cause
        else:
            mechanism = 'synchronous_wait'
            status = 'insufficient'
            candidate_impact_ns = max(0, int(top.get('contribution_ns') or 0))
            diagnostic = sleep_detail['analysis_diagnostic']
            state_order=('running','runnable','sleep','d','io') if nested_states.get('sleep') else ('running','runnable','d','io')
            state_summary = '、'.join('%s %.2f ms' % (STATE_LABELS.get(state, state),
                                                     int(nested_states.get(state) or 0)/1e6) for state in state_order)
            sleep_status=('已纳入上游调查' if nested_states.get('sleep') else '已排除')
            reason = ('%s被%s阻塞，阻塞线程根因待确认：%s；阻塞贡献区间内 %s；'
                      '完整函数 %d/%d，未知时长 %.2f ms，自身 Sleep %.2f ms %s') % (
                blocked_function, blocker_name, nested_reason, state_summary,
                diagnostic['complete_function_count'], diagnostic['function_count'],
                diagnostic['unknown_ns']/1e6, int(nested_states.get('sleep') or 0)/1e6,sleep_status)
    elif branch == 3 or (branch is None and analysis.get('segments')):
        status = 'insufficient'
        reason = '已检查所有不小于100微秒的Sleep，但唤醒关系不足以定位阻塞线程'
    else:
        status = 'insufficient'
        reason = {'dependency_cycle':'等待链出现线程循环',
                  'depth_budget_exhausted':'等待链调查深度预算耗尽',
                  'node_budget_exhausted':'等待链调查节点预算耗尽'}.get(analysis.get('status'),
                  '没有可分析的 Sleep 上游唤醒证据' if observation.get('supply_judgment_scope')=='sleep_blocker' else
                  '没有不小于100微秒且可分析的Sleep')
    return StateDecision(mechanism, status, reason,
                         wait_detail=wait_detail,
                         sleep_detail=sleep_detail,
                         candidate_impact_ns=candidate_impact_ns)
def _analyze_runnable(evidence: StateEvidence, initial: StateDecision) -> StateDecision:
    """Classify observed scheduling wait using the existing priority and supply facts."""
    observation = evidence.observation
    result = evidence.result
    states = evidence.states
    resource_delta = evidence.resource_delta
    policy = evidence.policy
    mechanism, status, reason = initial.mechanism, initial.status, initial.reason
    candidate_impact_ns = initial.candidate_impact_ns
    priority_detail = initial.priority_detail
    context = result.get('resource_context', {})
    competitors = sorted((row for row in context.get('runnable_running_threads', [])
                          if int(row.get('running_ns') or 0) > 0 and row.get('thread_id') != observation.get('thread_id')),
                         key=lambda row: (-int(row.get('running_ns') or 0), str(row.get('thread_id'))))
    priority_rows = context.get('target_runnable_priority_durations', [])
    frequency_delta = resource_delta.get('median_cpu_frequency_delta')
    limit_delta = resource_delta.get('median_cpu_max_limit_delta')
    competing_delta = [(name, value) for name, value in resource_delta.get('competing_running_delta_ns', {}).items()
                       if value > 0]
    choices=getattr(result,'_frame_priority_choices',None)
    dominant_priority = (priority_rows[int(choices[0])] if choices[0]>=0 else None) if choices is not None else (
        max(priority_rows,key=lambda row:row.get('duration_ns',0)) if priority_rows else None)
    target_priority = (dominant_priority or {}).get('scheduler_priority')
    low_priority_ns = int(choices[2]) if choices is not None else int((dominant_priority or {}).get('duration_ns') or 0)
    runnable_ns = int(states.get('runnable', 0) or 0)
    low_minimum = int(choices[3]) if choices is not None else max(
        int(float(policy.get('low_priority_min_duration_ms', 1.0))*1_000_000),
        int(runnable_ns*float(policy.get('low_priority_min_runnable_ratio', 0.5))))
    long_low_priority = low_priority_ns >= low_minimum
    # Raw Linux scheduler priority uses a lower numeric value for a
    # higher priority. The user-provided threshold defines what this
    # analysis considers low; absence of a threshold forbids a firm
    # priority-insufficiency conclusion. Competitor priority is not a
    # gate because a scheduler/affinity bug may violate expectations.
    from .priority import low_priority_threshold
    priority_threshold = low_priority_threshold(policy,context.get('priority_semantics'))
    target_is_low_priority = (priority_threshold is not None and target_priority is not None and
                              target_priority > priority_threshold)
    priority_detail = dict(
        semantics=context.get('priority_semantics'),
        durations=[dict(row) for row in priority_rows],
        low_priority_threshold=priority_threshold,
        low_priority_duration_ns=low_priority_ns,
        competitors=[dict(row) for row in competitors[:5]])
    from .decision_kernel import runnable_branch
    branch = (result._frame_runnable if getattr(result,'_frame_computed',False) else
              runnable_branch(low_priority_ns, low_minimum, target_priority, priority_threshold,
                              limit_delta, frequency_delta))
    if branch == 1 or (branch is None and long_low_priority and target_is_low_priority):
        mechanism = 'priority_insufficiency'
        status = 'supported'
        reason = ('目标线程在低调度优先级 %s 下处于 Runnable %.2f ms') % (
            target_priority, low_priority_ns/1000000)
    elif branch == 2 or (branch is None and limit_delta is not None and limit_delta < 0):
        reason = 'Runnable 等待增加；目标区间 CPU 最高频率约束中位值相对基线降低 %s（Trace 频率单位）' % abs(limit_delta)
    elif branch == 3 or (branch is None and frequency_delta is not None and frequency_delta < 0):
        reason = 'Runnable 等待增加；目标区间 CPU 中位频率相对基线降低 %s（Trace 频率单位）' % abs(frequency_delta)
    else:
        reason = 'Runnable 等待 %.2f ms；%s' % (runnable_ns/1e6,
                                             '当前调度优先级未提取' if target_priority is None else
                                             '当前调度优先级 %s，未满足优先级不足判定条件' % target_priority)
    if mechanism != 'priority_insufficiency':
        mechanism = 'cpu_scheduling_delay'
        status = 'supported'
        candidate_impact_ns = runnable_ns
    return StateDecision(mechanism, status, reason,
                         candidate_impact_ns=candidate_impact_ns,
                         priority_detail=priority_detail)


def _analyze_d(evidence: StateEvidence, initial: StateDecision) -> StateDecision:
    """Attribute non-IO kernel wait to normalized callers without double-counting overlap."""
    result = evidence.result
    mechanism, status, reason = initial.mechanism, initial.status, initial.reason
    wait_detail = initial.wait_detail
    waits = result.get('kernel_wait_context', {})
    blocked = waits.get('blocked_reasons', [])
    from .kernel_wait_scope import d_wait
    native_ranked=(result._frame_d if getattr(result,'_frame_computed',False) else d_wait(blocked,normalize_caller_symbol))
    caller_intervals = defaultdict(list)
    caller_fallback_ns = defaultdict(int)
    for row in blocked if native_ranked is None else []:
        if row.get('resolved_wait_state') not in (None, 'd') or row.get('io_wait') == 1:
            continue
        caller = normalize_caller_symbol(row.get('caller'))
        if not caller:
            continue
        left = row.get('wait_start_ns')
        right = row.get('wait_end_ns')
        if left is not None and right is not None and int(right) > int(left):
            caller_intervals[str(caller)].append((int(left), int(right)))
        else:
            caller_fallback_ns[str(caller)] += int(row.get('duration_ns') or 0)
    ranked = []
    for caller in set(caller_intervals) | set(caller_fallback_ns):
        caller_ns, merged = _merged_duration(caller_intervals.get(caller, []))
        caller_ns += caller_fallback_ns.get(caller, 0)
        ranked.append(dict(caller=caller, duration_ns=caller_ns, impact_duration_ns=caller_ns,
                           intervals=[dict(start_ns=left, end_ns=right) for left, right in merged]))
    ranked.sort(key=lambda row: (-row['duration_ns'], row['caller']))
    if native_ranked is not None:ranked=native_ranked
    if ranked and ranked[0]['duration_ns'] > 0:
        wait_detail = ranked[0]
        status = 'supported'
        mechanism = 'lock_contention'
        reason = ('%s锁竞争，caller时长 %.2f ms，影响时长 %.2f ms' % (
            wait_detail['caller'], wait_detail['duration_ns']/1000000,
            wait_detail['impact_duration_ns']/1000000))
    else:
        status = 'candidate'
        reason = 'D状态增加，但没有可关联到D区间的caller证据'
    return StateDecision(mechanism, status, reason,
                         wait_detail=wait_detail)


def _prepare_io_allocation(io_requests) -> IOAllocation:
    """Normalize file identities, event weights and valid interval memberships."""
    by_file = {}
    interval_members = defaultdict(list)
    for request_index, request in enumerate(io_requests):
        intervals = set()
        for row in request.get('io_state_intervals', []):
            left = int(row['start_ns'])
            right = int(row['end_ns'])
            if right > left:
                intervals.add((left, right))
        if not intervals:
            continue
        conversion = request.get('conversion') or {}
        mapped = conversion.get('mapped') or {}
        file_name = (mapped.get('display_name') or mapped.get('path') or mapped.get('normalized_key') or
                     mapped.get('file_identity'))
        identity_kind = 'converted_path'
        if conversion.get('status') != 'mapped' or not file_name:
            raw = request.get('raw_identity') or {}
            dev = request.get('dev') or raw.get('dev')
            ino = request.get('ino') if request.get('ino') is not None else raw.get('ino')
            if dev and ino is not None:
                try:
                    ino_text = hex(int(ino))
                except (TypeError, ValueError):
                    ino_text = str(ino)
                file_name = 'dev %s ino %s' % (dev, ino_text)
                identity_kind = 'raw_dev_ino'
            else:
                file_name = None
                identity_kind = None
        page_count = request.get('page_count')
        weight = (int(page_count) if isinstance(page_count, int) and not isinstance(page_count, bool) and
                  page_count > 0 else 1)
        item = dict(index=request_index, file=(str(file_name) if file_name else None),
                    weight=weight)
        if file_name:
            file_item = by_file.setdefault(str(file_name), dict(
                count=0, impact_duration_ns=0, intervals=[],
                file_identity_kind=identity_kind, has_page_weight=False))
            # One request is one matched mm_filemap_add_to_page_cache event.
            file_item['count'] += 1
            file_item['has_page_weight'] |= page_count is not None
        for interval in intervals:
            interval_members[interval].append(item)
    return IOAllocation(by_file, interval_members)


def _allocate_io_impact(by_file, interval_members):
    """Allocate each interval once, including events whose file identity is missing."""
    # A filemap point event has no duration.  The containing scheduler
    # IO interval is the observable blocking budget; allocate that
    # budget once across its events.  This prevents each file from
    # claiming the full interval and double-counting impact.
    from .decision_kernel import allocate_io, supports
    packed, source = [], []
    enabled = supports('perfsage_allocate_io_ordered')
    if enabled:
        for group, ((left, right), members) in enumerate(interval_members.items()):
            for row in members:
                packed.append((group, row['index'], row['weight'], right-left))
                source.append((left, right, row))
    shares = allocate_io(packed) if enabled else None
    if shares is not None:
        # Preserve interval/member append ordering as well as exact totals.
        for native_position in shares[len(source):]:
            position = int(native_position)
            left, right, row = source[position]
            if row['file']:
                file_item = by_file[row['file']]
                file_item['impact_duration_ns'] += int(shares[position])
                file_item['intervals'].append((left, right))
        return
    for (left, right), members in interval_members.items():
        ordered = sorted(members, key=lambda row: row['index'])
        total_weight = sum(row['weight'] for row in ordered)
        remaining = right-left
        remaining_weight = total_weight
        for position, row in enumerate(ordered):
            if position == len(ordered)-1:
                share = remaining
            else:
                share = (remaining*row['weight'])//remaining_weight
            remaining -= share
            remaining_weight -= row['weight']
            if row['file']:
                file_item = by_file[row['file']]
                file_item['impact_duration_ns'] += share
                file_item['intervals'].append((left, right))


def _rank_io_files(by_file):
    """Project per-file estimates in the existing event-count-first order."""
    ranked = []
    for file_name, item in by_file.items():
        _, merged = _merged_duration(item['intervals'])
        impact_ns = int(item['impact_duration_ns'])
        identity_kind = item['file_identity_kind']
        ranked.append(dict(file=file_name, file_identity_kind=identity_kind,
                           count=item['count'], impact_duration_ns=impact_ns,
                           average_event_impact_ns=(
                               impact_ns/item['count'] if item['count'] else 0),
                           estimated=True,
                           estimation_method=('io_interval_weighted_by_folio_pages'
                                              if item['has_page_weight']
                                              else 'io_interval_equal_share_by_filemap_event'),
                           intervals=[dict(start_ns=left, end_ns=right) for left, right in merged]))
    ranked.sort(key=lambda row: (-row['count'], -row['impact_duration_ns'], row['file']))
    return ranked


def _analyze_io(evidence: StateEvidence, initial: StateDecision) -> StateDecision:
    """Allocate each scheduler IO budget once across its filemap events."""
    observation = evidence.observation
    result = evidence.result
    mechanism, status, reason = initial.mechanism, initial.status, initial.reason
    io_detail = initial.io_detail
    waits = result.get('kernel_wait_context', {})
    if getattr(result,'_frame_computed',False):ranked=result._frame_io
    else:
        allocation = _prepare_io_allocation(waits.get('io_requests', []))
        _allocate_io_impact(allocation.by_file, allocation.interval_members)
        ranked = _rank_io_files(allocation.by_file)
    if ranked:
        io_detail = dict(ranked[0])
        io_detail['other_files'] = [dict(row) for row in ranked[1:6]]
        io_detail.update(thread_id=observation.get('thread_id'),
                         thread_name=result.get('thread_name'))
        status = 'supported'
        mechanism = 'io_blocking'
        reason = ('IO文件：%s %d次，影响时长 %.2f ms' % (
            io_detail['file'], io_detail['count'], io_detail['impact_duration_ns']/1000000))
    else:
        status = 'candidate'
        reason = 'IO状态增加，但没有完成文件映射的IO请求证据'
    return StateDecision(mechanism, status, reason,
                         io_detail=io_detail)
# Fixed composition of state strategies, with no configuration or runtime registry.
_STATE_ANALYZERS: Tuple[Tuple[str, StateAnalyzer], ...] = (
    ('running', _analyze_running), ('sleep', _analyze_sleep),
    ('runnable', _analyze_runnable), ('d', _analyze_d), ('io', _analyze_io),
)


def _analyze_state(state, evidence: StateEvidence, initial: StateDecision,
                   strategies: Optional[Sequence[Tuple[str, StateAnalyzer]]] = None) -> StateDecision:
    """Select one strategy; evidence and primary precedence remain with the caller."""
    strategies = _STATE_ANALYZERS if strategies is None else strategies
    # Priority and wait-caller semantics belong to individual threads, while
    # state selection and function-load accounting belong to the entire frame.
    # Reuse the established strategies, then prefer the largest explained cost.
    components = evidence.result.get('frame_thread_facts') or []
    if components and state in ('runnable','d','io') and getattr(evidence.result,'_frame_computed',False):
        component=(getattr(evidence.result,'_frame_components',{}) or {}).get(state)
        if component is not None:
            duration=int((component.get('states_ns') or {}).get(state) or 0)
            tid=next((row.get('thread_id') for row in component.get('functions') or []),component.get('thread_id'))
            local=replace(evidence,result=component,states=component.get('states_ns') or {},
                observation=dict(evidence.observation,thread_id=tid),duration=min(duration,evidence.duration),
                unknown=int(component.get('unknown_ns') or 0))
            return _analyze_state(state,local,initial,strategies)
    if components and state in ('runnable', 'd', 'io'):
        outcomes = []
        for component in components:
            duration = int((component.get('states_ns') or {}).get(state) or 0)
            if duration <= 0: continue
            tid = next((row.get('thread_id') for row in component.get('functions') or []),
                       component.get('thread_id'))
            local = replace(evidence, result=component, states=component.get('states_ns') or {},
                observation=dict(evidence.observation, thread_id=tid),
                duration=min(duration,evidence.duration), unknown=int(component.get('unknown_ns') or 0))
            outcome = _analyze_state(state, local, initial, strategies)
            outcomes.append((outcome.candidate_impact_ns, duration, outcome))
        if outcomes:
            return max(outcomes, key=lambda row: (row[0],row[1]))[2]
    for selected, analyzer in strategies:
        if selected == state:
            return analyzer(evidence, initial)
    raise KeyError(state)


def _append_network_causes(observation, result, policy, comparison, positive_deltas,
                           excluded, decision, hypotheses):
    """Append qualified network evidence after the established first root."""
    from .network import network_analysis
    network_causes, network_diagnostics = network_analysis(observation, result, policy)
    guarded = any(action in ('apply_thread_constraint', 'inspect_thread_identity', 'inspect_scheduler')
                  and outcome == 'stop' for action, outcome, _ in decision)
    comparable = not (comparison.get('status') in ('paired', 'cohort') and not positive_deltas)
    eligible = [item for item in network_causes if item['mechanism'] not in excluded]
    if comparison.get('status') in ('paired', 'cohort'):
        eligible = [item for item in eligible if (positive_deltas.get('running', 0) > 0
                                                  if item['mechanism'] == 'network_processing' else
                                                  any(positive_deltas.get(state, 0) > 0 for state in ('sleep', 'io', 'd')))]
    if eligible and not guarded and comparable:
        hypotheses.extend(dict(item, supplementary=True) for item in eligible)
    if network_diagnostics:
        hypotheses[0]['network_diagnostics'] = network_diagnostics


def _build_optimization(observation, hypotheses, selected_function):
    """Recommend only for the supported primary function-load conclusion."""
    h = hypotheses[0]
    optimization = None
    if h['status'] == 'supported' and h['mechanism'] == 'function_load':
        top = selected_function
        optimization = dict(id=stable_id('optimization', [observation['observation_id'], top['name']]),
                            observation_id=observation['observation_id'],
                            object=dict(function=top['name'],
                                        thread_id=observation.get('thread_id')),
                            evidence_level='supported', change='检查并消除该函数在关键区间内的不必要工作或重复调用',
                            conditions=['保持返回值、顺序和数据一致性'], risks=['可能转移耗时或改变功能行为'],
                            expected_direction='减少关键区间 Running 时长', expected_benefit_ms=None,
                            verification=['相同指标口径和场景重新采集', '确认函数 Running 下降',
                                          '确认业务异常计数下降', '执行功能回归并保留回滚方案'],
                            source_status='source_unverified')
    return optimization


def _build_decision_records(observation, constraints, decision, hypotheses):
    """Project the same primary root and query plan into deterministic audit records."""
    h = hypotheses[0]
    records = []
    for i, (action, outcome, decision_reason) in enumerate(decision):
        stop_reason = (decision_reason if outcome == 'stop' else
                       'evidence_requirement_reached' if h['status'] == 'supported' else
                       'current_branch_exhausted_with_candidate_or_insufficient_evidence')
        records.append(dict(id=stable_id('decision', [observation['observation_id'], i]),
                            goal='explain_selected_performance_observation', action=action, outcome=outcome,
                            reason=decision_reason, constraints=constraints, inputs=observation.get(
                                'evidence_refs', []),
                            selected_query_plan=dict(observation.get('investigation_plan') or {}),
                            candidate_hypotheses=[
                                dict(mechanism=h['mechanism'], state=h.get('state'), status=h['status'])],
                            expected_query_scope=dict(start_ns=observation.get('start_ns'), end_ns=observation.get('end_ns'),
                                                      thread_id=observation.get('thread_id')),
                            expected_cost='bounded_single_observation_' +
                            str((observation.get('investigation_plan') or {}).get('profile', 'all')),
                            support_criterion='typed evidence required by selected state branch',
                            refute_criterion='paired or cohort delta does not support selected branch',
                            alternative_action='retain observation as insufficient instead of inventing a root cause',
                            actual_result=dict(
                                status=h['status'], mechanism=h['mechanism'], reason=h['reason']),
                            stop_reason=stop_reason))
    return records


def analyze_observation(observation, facts, constraints=None, policy=None, selected_state=None):
    """Shared entry: native complete scope, legacy oracle for unsupported facts."""
    from .frame_kernel import analyze
    value=analyze(observation,facts,constraints or {},policy or {},selected_state,_project_observation)
    return value if value is not None else _project_observation(observation,facts,constraints,policy,selected_state)


def _project_observation(observation, facts, constraints=None, policy=None, selected_state=None):
    constraints = constraints or {}
    policy = policy or {}
    result = facts.get('result') or facts
    states = result.get('states_ns') or {}
    if selected_state is not None and (selected_state not in
            ('running', 'runnable', 'sleep', 'd', 'io') or states.get(selected_state, 0) <= 0):
        raise ValueError('selected state must have positive scheduler evidence')
    unknown = result.get('unknown_ns', 0)
    known = result._frame_known_state_total if getattr(result,'_frame_computed',False) else sum(states.values())
    comparison = observation.get('comparison', {})
    state_deltas = comparison.get('state_delta_ns', {}) if comparison.get(
        'status') in ('paired', 'cohort') else {}
    resource_delta = comparison.get('resource_delta', {})
    positive_deltas = {name: value for name, value in state_deltas.items() if value > 0}
    decision = []
    hypotheses = []
    selected_function = None
    other_function_details = []
    supply = None
    wait_detail = None
    io_detail = None
    sleep_detail = None
    running_clue = None
    priority_detail = None
    candidate_impact_ns = 0
    allowed_threads = constraints.get('allowed_thread_ids')
    excluded = set(constraints.get('exclude_mechanisms') or [])
    if allowed_threads is not None and observation.get('thread_id') not in set(int(x) for x in allowed_threads):
        hypotheses.append(dict(mechanism='excluded_by_constraint', status='insufficient',
                               reason='当前线程不在本次约束允许的线程集合中'))
        decision.append(('apply_thread_constraint', 'stop', '用户约束排除了当前线程'))
    elif result.get('thread_identity', {}).get('status') == 'multiple_incarnations':
        hypotheses.append(dict(mechanism='unknown', status='insufficient',
                               reason='查询区间跨越同一 TID 的多个生命周期，不能合并为同一线程结论'))
        decision.append(('inspect_thread_identity', 'stop', '线程身份在查询区间内发生复用'))
    elif not states or known == 0:
        hypotheses.append(dict(mechanism='unknown', status='insufficient',
                               reason='scheduler_evidence_missing'))
        decision.append(('inspect_scheduler', 'stop', '缺少调度事实且当前无补证能力'))
    else:
        from .decision_kernel import choose_state
        if getattr(result,'_frame_computed',False):
            from .frame_kernel import STATES
            row=result._frame_plans[0 if selected_state is None else STATES.index(selected_state)+1]
            selection=(STATES[int(row[0])],int(row[1]),bool(row[2]),bool(row[3]))
        else:
            selection = choose_state(states, state_deltas, comparison.get('status') in ('paired', 'cohort'), selected_state)
        if selection is not None:
            dominant, duration, delta_basis, no_positive_pair = selection
        else:
            no_positive_pair = comparison.get('status') in ('paired', 'cohort') and not positive_deltas
            if no_positive_pair:
                dominant = max(states, key=states.get)
                duration = 0
                delta_basis = True
            elif positive_deltas:
                dominant = max(positive_deltas, key=positive_deltas.get)
                duration = positive_deltas[dominant]
                delta_basis = True
            else:
                dominant = max(states, key=states.get)
                duration = states[dominant]
                delta_basis = False
            if selected_state is not None:
                dominant = selected_state
                duration = max(0, state_deltas.get(dominant, 0)) if delta_basis else states[dominant]
        mechanism = {'running': 'function_load', 'runnable': 'cpu_supply', 'sleep': 'synchronous_wait',
                     'd': 'lock_contention', 'io': 'io_blocking'}[dominant]
        status = 'candidate'
        reason = (STATE_LABELS[dominant]+'相对基线增加 %.2f ms' % (duration/1000000)
                  if delta_basis else STATE_LABELS[dominant]+'占已知时长最高')
        if no_positive_pair:
            mechanism = 'unknown'
            status = 'insufficient'
            reason = '配对 Trace 中未观察到正向调度状态增量，现有事实不能解释业务劣化'
        else:
            evidence = StateEvidence(observation, result, states, comparison, resource_delta,
                                     duration, unknown, constraints, policy)
            outcome = _analyze_state(dominant, evidence, StateDecision(mechanism, status, reason))
            mechanism, status, reason = outcome.mechanism, outcome.status, outcome.reason
            selected_function = outcome.selected_function
            other_function_details = outcome.other_function_details
            supply = outcome.supply
            wait_detail = outcome.wait_detail
            io_detail = outcome.io_detail
            sleep_detail = outcome.sleep_detail
            candidate_impact_ns = outcome.candidate_impact_ns
            priority_detail = outcome.priority_detail
            running_clue = outcome.running_clue
        from .thread_business import describe as describe_business
        business_contexts=[result.get('thread_business_context'),
            ((sleep_detail or {}).get('analysis_diagnostic') or {}).get('thread_business_context')]
        for context in business_contexts:
            if context:
                description=describe_business(context)
                if description not in reason:reason+='；'+description
        if mechanism in excluded:
            status = 'insufficient'
            reason = '用户约束排除了机制 '+mechanism
            decision.append(('apply_mechanism_constraint', 'stop', reason))
        else:
            decision.append(('select_state_branch', 'inspect_'+mechanism, reason))
        hypotheses.append(dict(mechanism=mechanism, status=status, reason=reason, state=dominant,
                               cause=(sleep_detail or {}).get('cause'),
                               observed_ns=duration, unknown_ns=unknown,
                               candidate_impact_ns=candidate_impact_ns,
                               function=selected_function['name'] if selected_function else None,
                               function_detail=(dict(name=selected_function['name'], calls=selected_function['calls'],
                                                     exclusive_running_ns=selected_function['running_ns'],
                                                     inclusive_running_ns=selected_function['inclusive_running_ns'],
                                                     exclusive_wall_ns=selected_function['wall_ns'],
                                                     inclusive_wall_ns=selected_function['inclusive_wall_ns'])
                                                if selected_function else None),
                               other_function_details=other_function_details,
                               priority_detail=(priority_detail if dominant ==
                                                'runnable' else None),
                               wait_detail=wait_detail,
                               io_detail=io_detail,
                               sleep_detail=sleep_detail,
                               supply_counterfactual=supply if dominant == 'running' else None))
        if running_clue is not None: hypotheses[-1]['running_clue']=running_clue
        if result.get('thread_business_context'):
            hypotheses[-1]['thread_business_context']=result['thread_business_context']
    _append_network_causes(observation, result, policy, comparison, positive_deltas,
                           excluded, decision, hypotheses)
    optimization = _build_optimization(observation, hypotheses, selected_function)
    records = _build_decision_records(observation, constraints, decision, hypotheses)
    return hypotheses, records, optimization
