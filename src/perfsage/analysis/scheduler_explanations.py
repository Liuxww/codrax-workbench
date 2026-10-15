"""Supplementary state and switching explanations; primary accounting stays separate."""
def scheduler_state_explanations(finding):
    from .results import _hypothesis_title, wait_evidence_text, wait_impact_ns
    constraints=finding.get('constraints') or {}
    allowed=constraints.get('allowed_thread_ids')
    if allowed is not None and finding.get('thread_id') not in {int(tid) for tid in allowed}:return []
    primary=(finding.get('hypotheses') or [{}])[0]
    analysis=primary.get('state_analysis') or {}
    from .state_mix import (select_scheduler_states, core_switching_wait_states,
                            MIN_SUPPLEMENTARY_STATE_SHARE)
    from .repeated_lock_wait import repeated_lock_wait_causes
    result=finding.get('result') or {}
    switching=primary.get('scheduler_transitions') or result.get('scheduler_transitions') or {}
    minimum=int(float((finding.get('supplementary_policy') or {}).get('explanation_min_duration_ms',1))*1e6)
    observed=dict(finding,start_ns=finding.get('start_ns',int(float(result.get('start_time_us') or 0)*1000)),
                  end_ns=finding.get('end_ns',int(float(result.get('end_time_us') or 0)*1000)))
    selection=analysis or (select_scheduler_states(observed,result) if result.get('states_ns') else {})
    triggered=core_switching_wait_states(switching,selection)
    comparison=finding.get('comparison') or {}
    relative=comparison.get('status') in ('paired','cohort')
    deltas=comparison.get('state_delta_ns') or {}
    causes=repeated_lock_wait_causes(observed,minimum) if 'sleep' in triggered and (
        not relative or deltas.get('sleep',0)>0) else []
    excluded=constraints.get('exclude_mechanisms') or []
    if 'lock_contention' in excluded:causes=[]
    has_repeated_locks=bool(causes)
    branches=list(analysis.get('branches') or [])
    if triggered and not analysis:
        from .rules import analyze_observation
        observed.setdefault('observation_id','switch-wait:%s:%s' % (finding.get('thread_id'),observed['start_ns']))
        for state in triggered:
            if (result.get('states_ns') or {}).get(state,0)>0:
                branches.append(analyze_observation(observed,result,constraints,selected_state=state)[0][0])
    # Native decisions retain sub-threshold Running as non-causal evidence.
    # Project it independently of supported state roots (in particular IO).
    from .running_clues import describe
    selected=set(selection.get('selected_states') or [])|set(selection.get('switching_states') or [])
    for branch in [primary]+branches:
        clue=branch.get('running_clue')
        if not clue or ('selected_states' in selection and 'running' not in selected):continue
        if 'running_marker_clue' in excluded:continue
        causes.append(dict(root_cause_id='running_marker_clue',root_cause='Running 特殊点位解释',
            thread_id=finding.get('thread_id'),evidence=describe(clue),
            status='candidate',evidence_status='candidate',causal_claim=False,impact_duration_ms=None,
            running_clue=clue))
        break
    for branch in branches:
        if branch.get('status')!='supported':continue
        title=_hypothesis_title(branch)
        if title=='原因待确认' or title==_hypothesis_title(primary):continue
        state=branch['state']
        share=(selection.get('shares') or {}).get(state)
        if share is not None and share<MIN_SUPPLEMENTARY_STATE_SHARE:continue
        if branch.get('investigation_trigger')=='frequent_wait_transition' and state not in triggered:continue
        if relative and deltas.get(state,0)<=0:continue
        impact=wait_impact_ns(branch)
        if state in triggered and impact<minimum:continue
        if state=='sleep' and branch['mechanism']=='lock_contention' and has_repeated_locks:continue
        if branch['mechanism'] in excluded:continue
        transitions=[pair for pair in switching.get('pairs') or [] if pair['to_state']==state]
        transition_detail=('；反复进入 %s：%s' % (state,'、'.join('%s→%s %s 次' % (
            pair['from_state'],state,pair['count']) for pair in transitions))) if state in triggered else ''
        shares=analysis.get('shares') or {}
        duration=max(1,observed['end_ns']-observed['start_ns'])
        detail=branch['reason'] if state=='runnable' else wait_evidence_text(branch)
        if branch['reason'] not in detail:detail+='；'+branch['reason']
        causes.append(dict(root_cause_id='scheduler_state_'+state, root_cause=title,
            thread_id=finding.get('thread_id'),
            evidence='%s 占比 %.1f%%；%s' % (state,shares.get(state,(result.get('states_ns') or {}).get(state,0)/duration)*100,
                                           detail)+transition_detail,
            impact_duration_ms=impact/1e6, scheduler_state=state,
            state_hypothesis=branch,
            **({'io_detail':branch['io_detail']} if branch.get('io_detail') else {})))
    return causes
