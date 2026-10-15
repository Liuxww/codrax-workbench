"""Deterministic evidence-state investigation and recommendation policy."""
from collections import defaultdict
from dataclasses import replace
import re
from ..vnext.contracts import stable_id
from ..vnext.anomaly import normalize_name
from .labels import mechanism_label
from .function_load import aggregate_exclusive_load
from .call_attribution import is_attributable_call
from ..trace_markers import is_non_stack_marker
from .decision_models import (StateEvidence,StateDecision,BlockerEvidence,BlockerClassification,IOAllocation)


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


def _root_cause_label(hypothesis):
    mechanism=hypothesis.get('mechanism')
    if mechanism=='sleep_dependency':
        return str((hypothesis.get('sleep_detail') or {}).get('cause') or '原因待确认')
    return mechanism_label(hypothesis,normalize_thread=normalize_thread_name)



def _observe_running_supply(observation, states, unknown, resource_context, policy):
    """Supply measurement belongs to the native Running module."""
    from .core import analyze_running_scope
    result=dict(states_ns=states,unknown_ns=unknown,resource_context=resource_context,functions=[])
    measured=analyze_running_scope(observation,result,{},0,policy)
    if measured is None:
        return dict(status='load_required',coverage_ratio=0,supply_ratio=None,impact_duration_ns=0,
            native_measurement_status='unsupported_scope')
    return measured.supply


def _classify_blocker_priority(main_context, blocker_context, nested_states,
                               nested, native=None,priority_choice=None) -> BlockerClassification:
    """Explain an established dependency using relative priority and Runnable dominance."""
    # Compare the established dependency's priorities directly;
    # an absolute low-priority threshold is irrelevant here.
    semantics = main_context.get('priority_semantics')
    main_priority = main_context.get('target_scheduler_priority')
    priority_rows = blocker_context.get('target_runnable_priority_durations') or []
    if native is None or priority_choice is None:
        raise ValueError('dependency classification requires a native verdict')
    dominant_priority=priority_rows[int(priority_choice)] if priority_choice>=0 else None
    blocker_priority = ((dominant_priority or {}).get('scheduler_priority')
                        if dominant_priority else blocker_context.get('target_scheduler_priority'))
    priority_ns = int((dominant_priority or {}).get('duration_ns') or 0)
    runnable_ns = int(nested_states.get('runnable') or 0)
    if not dominant_priority and blocker_priority is not None:
        priority_ns = runnable_ns
    runnable_dominant=bool(native[2])
    same_semantics = (semantics is not None and semantics ==
                      blocker_context.get('priority_semantics'))
    lower_priority=bool(native[1])
    if native[0]==1:
        nested = dict(mechanism='priority_inversion', status='supported',
                      reason='阻塞线程优先级 %s 低于等待线程优先级 %s，阻塞贡献区间内以 Runnable 为主（%.2f ms）' % (
                          blocker_priority, main_priority, runnable_ns/1e6),
                      candidate_impact_ns=runnable_ns,
                      priority_detail=dict(semantics=semantics, waiting_thread_priority=main_priority,
                                           blocker_thread_priority=blocker_priority, runnable_ns=runnable_ns,
                                           priority_duration_ns=priority_ns, durations=priority_rows))
    nested_reason = (nested or {}).get('reason') or '阻塞线程分析未返回具体证据结论'
    if native[0]==2:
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
        excluded_sleep_ns=int(((top.get('result') or {}).get('states_ns') or {}).get('sleep') or 0),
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
    detail=dict(
        blocked_function=blocked_function or '主线程函数',
        blocker_thread_id=top.get('thread_id'),
        blocker_thread_name=normalize_thread_name(top.get('thread_name')) or '线程%s' % top.get('thread_id'),
        contribution_ns=int(top.get('contribution_ns') or 0),
        sleep_segment_count=len(top.get('segment_contributions') or []),
        intervals=top.get('intervals') or [], root_cause=cause, analysis_diagnostic=diagnostic)
    if blocked_function and representative.get('blocked_function_id') is not None:
        detail['blocked_function_id']=representative['blocked_function_id']
    return detail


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
        if request.get('file_identity_source')=='trace_streamer_path' and request.get('file_path'):
            file_name=request['file_path']
            identity_kind='official_path'
        elif conversion.get('status') != 'mapped' or not file_name:
            raw = request.get('raw_identity') or {}
            dev = request.get('dev') or raw.get('dev')
            ino = request.get('ino') if request.get('ino') is not None else raw.get('ino')
            ino_text = request.get('ino_text') or raw.get('ino_text')
            if ino_text is not None and ino is None:
                ino = ino_text
            if dev and ino is not None:
                if ino_text is None:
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
            # One request is one retained filemap or official file IO event.
            file_item['count'] += 1
            file_item['has_page_weight'] |= page_count is not None
        for interval in intervals:
            interval_members[interval].append(item)
    return IOAllocation(by_file, interval_members)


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
    """Shared native investigation; unencodable facts retain an explicit gap."""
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
    running_mechanism = None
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
    elif not getattr(result,'_frame_computed',False):
        hypotheses.append(dict(mechanism='unknown',status='insufficient',
            reason='该事实范围无法提交完整内核调查',native_investigation_status='unsupported_scope'))
        decision.append(('inspect_native_scope','stop','不再使用旧 Python 求解器'))
    else:
        from .frame_kernel import STATES
        row=result._frame_plans[0 if selected_state is None else STATES.index(selected_state)+1]
        dominant,duration,delta_basis,no_positive_pair=STATES[int(row[0])],int(row[1]),bool(row[2]),bool(row[3])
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
            from .verdict_projection import project_state
            outcome = project_state(dominant, evidence, StateDecision(mechanism, status, reason))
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
            running_mechanism = outcome.running_mechanism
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
        if running_mechanism is not None: hypotheses[-1]['running_mechanism']=running_mechanism
        if result.get('thread_business_context'):
            hypotheses[-1]['thread_business_context']=result['thread_business_context']
    _append_network_causes(observation, result, policy, comparison, positive_deltas,
                           excluded, decision, hypotheses)
    optimization = _build_optimization(observation, hypotheses, selected_function)
    records = _build_decision_records(observation, constraints, decision, hypotheses)
    return hypotheses, records, optimization
