"""Present native investigation verdicts; never recurse or select a new root."""
from .decision_models import StateDecision,BlockerEvidence
from .frame_kernel import STATES


def project_state(state,evidence,initial):
    result=evidence.result
    if not getattr(result,'_frame_computed',False):
        return StateDecision('unknown','insufficient','该事实范围无法提交完整内核调查',
            candidate_impact_ns=0)
    component=(getattr(result,'_frame_components',{}) or {}).get(state)
    local=component if component is not None else result
    verdict=result._frame_verdicts[STATES.index(state)]
    code,impact,supported,known=map(int,verdict)
    if state=='running':return _running(evidence,initial,code,supported)
    if state=='sleep':return _sleep(evidence,initial,code,supported)
    if state=='runnable':
        context=local.get('resource_context') or {};choices=local._frame_priority_choices
        rows=context.get('target_runnable_priority_durations') or []
        selected=rows[int(choices[0])] if choices[0]>=0 else {}
        priority=selected.get('scheduler_priority')
        from .priority import low_priority_threshold
        detail=dict(semantics=context.get('priority_semantics'),durations=rows,
            low_priority_threshold=low_priority_threshold(evidence.policy,context.get('priority_semantics')),
            low_priority_duration_ns=int(choices[2]),competitors=(context.get('runnable_running_threads') or [])[:5])
        branch=int(local._frame_runnable)
        delta=evidence.resource_delta
        if branch==1:
            reason='目标线程在低调度优先级 %s 下处于 Runnable %.2f ms'%(priority,int(choices[2])/1e6)
        elif branch==2:
            reason='Runnable 等待增加；目标区间 CPU 最高频率约束中位值相对基线降低 %s（Trace 频率单位）'%abs(delta.get('median_cpu_max_limit_delta') or 0)
        elif branch==3:
            reason='Runnable 等待增加；目标区间 CPU 中位频率相对基线降低 %s（Trace 频率单位）'%abs(delta.get('median_cpu_frequency_delta') or 0)
        else:
            reason='Runnable 等待 %.2f ms；%s'%(int((local.get('states_ns') or {}).get('runnable') or 0)/1e6,
                '当前调度优先级未提取' if priority is None else '当前调度优先级 %s，未满足优先级不足判定条件'%priority)
        return StateDecision('priority_insufficiency' if code==5 else 'cpu_scheduling_delay',
            'supported' if supported else 'insufficient',reason,priority_detail=detail,
            candidate_impact_ns=0 if code==5 else impact)
    if state=='d':
        rows=local._frame_d
        if supported and rows:
            detail=rows[0]
            return StateDecision('lock_contention','supported','%s锁竞争，caller时长 %.2f ms，影响时长 %.2f ms'%(
                detail['caller'],detail['duration_ns']/1e6,detail['impact_duration_ns']/1e6),wait_detail=detail)
        return StateDecision('lock_contention','candidate','D状态增加，但没有可关联到D区间的caller证据')
    rows=local._frame_io
    if supported and rows:
        detail=dict(rows[0],other_files=rows[1:6],thread_id=evidence.observation.get('thread_id'),
            thread_name=local.get('thread_name'))
        return StateDecision('io_blocking','supported','IO文件：%s %d次，影响时长 %.2f ms'%(
            detail['file'],detail['count'],detail['impact_duration_ns']/1e6),io_detail=detail)
    if supported:
        return StateDecision('io_blocking','supported','IO等待 %.2f ms；当前导出未提供可关联的文件 dev/ino'%(
            impact/1e6),candidate_impact_ns=impact)
    return StateDecision('io_blocking','candidate','缺少有效的线程 IO 调度事实')


def _running(evidence,initial,code,supported):
    result=evidence.result;native=result._frame_running
    if native is None:return StateDecision('unknown','insufficient','缺少完整 Running 调查事实')
    supply=native.supply
    if code==1:
        return StateDecision('cpu_supply','supported' if supported else 'insufficient',
            '供给 %.1f%%，按观测最高频率估算可优化 %.2f ms'%(
                (supply.get('supply_ratio') or 0)*100,supply.get('impact_duration_ns',0)/1e6),supply=supply)
    if code==8:
        name=native.interrupt;value=((result.get('resource_context') or {}).get('interrupt_totals_ns') or {}).get(name,0)
        return StateDecision('interrupt_pressure','supported' if supported else 'insufficient',
            '未满足供给不足判定条件；关键区间内 %s 中断在目标线程同 CPU 的 Running 片段内占用 %.2f ms；入口/出口已按事件族、CPU 与向量完成配对'%(name,value/1e6),supply=supply)
    loads=native.loads;selection=loads.native_selection if loads is not None else None
    if selection is None or selection[0]<0:
        return StateDecision('unknown','insufficient','未满足供给不足判定条件，但没有完整叶子函数证据可以解释 Running 耗时',supply=supply)
    top=loads.leaves[int(selection[0])]
    explanatory=top['running_delta_ns'] if evidence.comparison.get('status') in ('paired','cohort') else top['running_ns']
    share=explanatory/evidence.duration if evidence.duration else 0
    if supported:
        others=[dict(name=loads.leaves[int(i)]['name'],calls=loads.leaves[int(i)]['calls'],
            exclusive_running_ns=loads.leaves[int(i)]['running_ns']) for i in selection[3:3+int(selection[2])]]
        reason=('未满足供给不足判定条件；%s 的 Running 相对基线增加 %.2f ms（目标 %d 次，调用差 %+d），解释主要 Running 增量的 %.0f%%'%(
            top['name'],explanatory/1e6,top['calls'],top['call_delta'],share*100)
            if evidence.comparison.get('status') in ('paired','cohort') else
            '未满足供给不足判定条件；%s 的 %d 次调用占 Running %.2f ms，解释主要 Running 的 %.0f%%'%(
                top['name'],top['calls'],explanatory/1e6,share*100))
        return StateDecision('function_load','supported',reason,selected_function=top,
            other_function_details=others,supply=supply)
    from .running_clues import project,describe,mechanism
    clue=project(top,int((result.get('states_ns') or {}).get('running') or 0),result._frame_running_clue)
    lead=mechanism(loads.leaves,int((result.get('states_ns') or {}).get('running') or 0),
        max(1,int(float(evidence.policy.get('explanation_min_duration_ms',1))*1e6)),
        paired=evidence.comparison.get('status') in ('paired','cohort'))
    reason=('未满足供给不足判定条件；'+describe(clue) if clue else
        '未满足供给不足判定条件；%s 的 Running %.2f ms（%d 次）仅解释主要 Running 的 %.0f%%，不足以认定为根因'%(
            top['name'],explanatory/1e6,top['calls'],share*100))
    return StateDecision('unknown','insufficient',reason,supply=supply,
        candidate_impact_ns=max(0,int(explanatory)),running_clue=clue,running_mechanism=lead)


def _sleep(evidence,initial,code,supported):
    result=evidence.result;analysis=result.get('sleep_investigation') or {};top=analysis.get('top_blocker') or {}
    branch,gate=map(int,result._frame_wait)
    if branch==1:
        detail=result._frame_java
        return StateDecision('lock_contention','supported' if supported else 'insufficient',
            '%s锁竞争，影响时长 %.2f ms'%(detail['caller'],detail['impact_duration_ns']/1e6),wait_detail=detail)
    if branch==2 and top.get('result'):
        from .rules import _classify_blocker_priority,_build_sleep_detail,_root_cause_label
        nested=result._frame_nested
        causes=nested[0] if nested is not None else []
        cause=next((row for row in causes if row.get('status')=='supported'),causes[0] if causes else
            dict(mechanism='synchronous_wait',status='insufficient',reason='等待链调查没有充分证据'))
        if gate:
            cause=dict(mechanism='synchronous_wait',status='insufficient',reason=
                '等待链出现线程循环' if gate==1 else '等待链调查深度预算耗尽')
        child=dict(top['result']);states=dict(child.get('states_ns') or {})
        states['sleep']=0
        child['states_ns']=states
        waiting=result.get('resource_context') or {}
        for component in result.get('frame_thread_facts') or []:
            if component.get('thread_id')==top.get('waiting_thread_id'):
                waiting=component.get('resource_context') or {};break
        classification=_classify_blocker_priority(waiting,child.get('resource_context') or {},states,cause,
            native=result._frame_blocker_priority,priority_choice=result._frame_priority_choices[1])
        blocker=BlockerEvidence(child,states,classification.cause,result._frame_nested_counts)
        detail=_build_sleep_detail(top,blocker,classification,evidence.policy)
        if top.get('waiting_thread_id') is not None:detail['waiting_thread_id']=top['waiting_thread_id']
        if supported:
            label='%s被%s阻塞，%s'%(detail['blocked_function'],detail['blocker_thread_name'],_root_cause_label(classification.cause))
            detail['cause']=label
            return StateDecision('sleep_dependency','supported','%s；累计阻塞贡献 %.2f ms，覆盖 %d 段 Sleep'%(
                label,detail['contribution_ns']/1e6,len(top.get('segment_contributions') or [])),sleep_detail=detail)
        diagnostic=detail['analysis_diagnostic']
        from .rules import STATE_LABELS
        state_summary='、'.join('%s %.2f ms'%(STATE_LABELS.get(state,state),int(states.get(state) or 0)/1e6)
            for state in ('running','runnable','d','io'))
        reason=('%s被%s阻塞，阻塞线程根因待确认：%s；阻塞贡献区间内 %s；完整函数 %d/%d，未知时长 %.2f ms，自身 Sleep %.2f ms 已排除'%(
            detail['blocked_function'],detail['blocker_thread_name'],classification.reason,state_summary,
            diagnostic['complete_function_count'],diagnostic['function_count'],diagnostic['unknown_ns']/1e6,
            diagnostic['excluded_sleep_ns']/1e6))
        return StateDecision('synchronous_wait','insufficient',reason,sleep_detail=detail,
            candidate_impact_ns=int(top.get('contribution_ns') or 0))
    reason=('已检查所有不小于100微秒的Sleep，但唤醒关系不足以定位阻塞线程' if branch==3 else
        {'dependency_cycle':'等待链出现线程循环','depth_budget_exhausted':'等待链调查深度预算耗尽',
         'node_budget_exhausted':'等待链调查节点预算耗尽'}.get(analysis.get('status'),'没有不小于100微秒且可分析的Sleep'))
    return StateDecision('synchronous_wait','insufficient',reason)
