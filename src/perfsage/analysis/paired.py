"""Joint frame investigation over query facts, never over published conclusions.

Pairing and querying belong to the caller. State deltas select the investigation
branches; the shared rules trace concrete work/dependencies inside those branches.
The baseline state's entire duration is a conservative upper bound when the
corresponding mechanism cannot be measured separately. No absent marker is proof
of absent work, and nested durations are never added to their parents.
"""
from .rules import analyze_observation, _root_cause_label, _observe_running_supply
from .results import wait_evidence_text, wait_impact_ns
from .gc import gc_explanations
from .impact import mechanism_impact_threshold
from .paired_facts import measure_pair

VERSION = 'paired-raw-investigation/2'
STATES = ('running', 'runnable', 'sleep', 'd', 'io')


def attach_pair_investigations(observations, *, constraints=None, policy=None, check_cancel=None,
                               compute_pairs=None):
    """Join trusted references and attach decisions without copying Trace facts."""
    by_id = {row['observation_id']:row for row in observations}
    pairs=[]
    for target in observations:
        if check_cancel is not None:
            check_cancel()
        comparison = target.get('comparison') or {}
        baseline = by_id.get(comparison.get('baseline_observation_id'))
        if target.get('metric_kind') == 'jank' and baseline is not None:
            if ((target.get('selection') or {}).get('selected') is False or
                    target.get('analysis_depth') == 'shallow' or baseline.get('analysis_depth') == 'shallow'):
                comparison['investigation'] = dict(version=VERSION,status='not_investigated',causes=[],
                    diagnostics=[dict(reason='pair_outside_materialized_investigation_budget')])
                continue
            pairs.append((target,baseline))
    results=(compute_pairs(pairs,constraints,policy) if compute_pairs is not None else
             (investigate_pair(target,baseline,constraints=constraints,policy=policy) for target,baseline in pairs))
    results=iter(results)
    for target,_ in pairs:
        try:result=next(results)
        except StopIteration:raise ValueError('paired investigation result count mismatch')
        if check_cancel is not None:check_cancel()
        target['comparison']['investigation']=result
    try:next(results)
    except StopIteration:return
    raise ValueError('paired investigation result count mismatch')


def _coverage(finding):
    result = finding.get('result') or {}
    duration = ((result.get('android_frame_scope') or {}).get('total_thread_duration_ns') or
                max(0, finding['end_ns'] - finding['start_ns']))
    known = sum((result.get('states_ns') or {}).get(s, 0) for s in STATES)
    return duration > 0 and known >= duration * .95 and result.get('unknown_ns', 0) <= duration * .05


def _markers(finding, hypothesis):
    functions = (finding.get('result') or {}).get('functions') or []
    name = hypothesis.get('function') or (hypothesis.get('sleep_detail') or {}).get('blocked_function')
    if not name:
        name = ((hypothesis.get('wait_detail') or {}).get('marker'))
    return [dict(thread_id=f.get('thread_id',finding['thread_id']), name=f['name'],
                 start_ns=max(finding['start_ns'], f['start_ns']),
                 end_ns=min(finding['end_ns'], f['end_ns']))
            for f in functions if f.get('name') == name
            and f['start_ns'] < finding['end_ns'] and f['end_ns'] > finding['start_ns']][:32]


def investigate_pair(target, baseline, *, constraints=None, policy=None):
    """Investigate positive raw deltas while retaining the established root rules.

No hypotheses/analysis_results on either input are read. The returned causal
rows are new explanations only; the original statistical primary stays intact.
"""
    comparison = measure_pair(target,baseline)
    # This investigation view owns fresh raw measurements. Stored conclusions
    # and stale/incomplete comparison projections cannot choose a branch.
    from .mechanism_kernel import MechanismFacts
    investigation_target=dict(target,comparison=comparison,result=MechanismFacts(target.get('result') or {}))
    delta = (target['end_ns'] - target['start_ns']) - (baseline['end_ns'] - baseline['start_ns'])
    threshold = mechanism_impact_threshold(0, max(0, delta), policy)
    output = dict(version=VERSION, status='unexplained', causes=[], diagnostics=[],
                  duration_delta_ns=delta, explained_ns=0, unexplained_ns=max(0, delta))
    ts=(target.get('result') or {}).get('states_ns') or {}
    bs=(baseline.get('result') or {}).get('states_ns') or {}
    allowed=(constraints or {}).get('allowed_thread_ids')
    excluded=allowed is not None and target.get('thread_id') not in {int(t) for t in allowed}
    ambiguous=any(((f.get('result') or {}).get('thread_identity') or {}).get('status')=='multiple_incarnations'
                  for f in (target,baseline))
    eligible=not excluded and not ambiguous and delta>=threshold
    from .paired_kernel import create
    session=create(target,baseline,threshold,[excluded,ambiguous,
        _coverage(target) if eligible else False,_coverage(baseline) if eligible else False])
    from .decision_kernel import pair_state_plan, pair_witness
    native_plan = pair_state_plan([ts.get(state,0)-bs.get(state,0) for state in STATES],threshold) if session is None else None
    if session is not None:
        branches=[STATES[int(i)] for i in session.plan[2:7]]
    else:
        branches = ([STATES[int(i)] for i in native_plan[:len(STATES)]] if native_plan is not None else
                    sorted(STATES,key=lambda state:-(ts.get(state,0)-bs.get(state,0))))
    output['state_comparison']=[dict(state=state,target_ns=ts.get(state,0),
        baseline_ns=bs.get(state,0),delta_ns=ts.get(state,0)-bs.get(state,0)) for state in branches]
    output['investigation_plan']=([STATES[int(i)] for i in native_plan[len(STATES)+1:len(STATES)+1+int(native_plan[len(STATES)])]]
        if native_plan is not None else [state for state in branches if ts.get(state,0)-bs.get(state,0)>=threshold])
    if session is not None:
        output['investigation_plan']=[STATES[int(i)] for i in session.plan[7:7+int(session.plan[1])]]
    output['investigation_order']=[]
    if (session.plan[0]==1 if session is not None else excluded):
        output['diagnostics'].append(dict(reason='thread_excluded_by_constraint'))
        return output
    if (session.plan[0]==2 if session is not None else ambiguous):
        output['diagnostics'].append(dict(reason='ambiguous_thread_identity'))
        return output
    if (session.plan[0] in (3,4) if session is not None else delta < threshold):
        output['status'] = 'no_regression' if delta <= 0 else 'no_material_regression'
        output['diagnostics'].append(dict(reason=output['status']))
        return output
    if (session.plan[0]==5 if session is not None else not _coverage(target) or not _coverage(baseline)):
        output['diagnostics'].append(dict(reason='incomplete_scheduler_coverage'))
        return output
    for state in session.states() if session is not None else output['investigation_plan']:
        increase = ts.get(state, 0) - bs.get(state, 0)
        output['investigation_order'].append(state)
        # Shared investigation starts from the pair's raw delta, not a target
        # absolute conclusion (nor a baseline conclusion).
        hypothesis = analyze_observation(investigation_target, investigation_target,
                                        constraints, policy, selected_state=state)[0][0]
        candidates = []
        mechanism = hypothesis.get('mechanism')
        if hypothesis.get('status') == 'supported':
            if mechanism == 'function_load':
                for detail in comparison.get('function_deltas') or []:
                    name=detail['function']
                    if str(name or '').startswith(('doFrame ', 'Choreographer#doFrame', 'H:ReceiveVsync', 'H:OnVsyncEvent')):
                        continue
                    if any(f.get('marker_complete') is False for f in target['result'].get('functions') or []
                           if f.get('name') == name):
                        output['diagnostics'].append(dict(state=state,reason='incomplete_work_marker',function=name))
                        continue
                    amount = max(0, detail.get('exclusive_running_delta_ns', 0))
                    if amount<threshold:continue
                    evidence = ('%s：独占 Running 目标 %.2f ms / %d 次，基线 %.2f ms / %d 次；'
                                '执行增量 %.2f ms。新增工作量与 CPU 供给的进一步区分以资源证据为准。') % (
                        name, detail.get('target_exclusive_running_ns', 0)/1e6, detail.get('target_calls', 0),
                        detail.get('baseline_exclusive_running_ns', 0)/1e6, detail.get('baseline_calls', 0), amount/1e6)
                    witness=dict(function=name)
                    candidates.append(dict(root_cause=name+'执行增加', amount=amount, evidence=evidence,
                                           trace_markers=_markers(target, witness), baseline_trace_markers=_markers(baseline, witness)))
            elif mechanism in ('sleep_dependency', 'lock_contention', 'io_blocking', 'cpu_supply', 'priority_insufficiency'):
                # Subtract ALL baseline time in this state, not just sampled
                # baseline markers. This avoids treating missing facts as zero.
                measured = (int((hypothesis.get('priority_detail') or {}).get('low_priority_duration_ns') or 0)
                            if mechanism == 'priority_insufficiency' else wait_impact_ns(hypothesis))
                baseline_bound=bs.get(state,0)
                baseline_basis='对应状态总量上界'
                if mechanism=='cpu_supply':
                    baseline_result=baseline.get('result') or {}
                    baseline_supply=_observe_running_supply(baseline,bs,
                        baseline_result.get('unknown_ns',0),
                        baseline_result.get('resource_context') or {},policy or {})
                    if baseline_supply.get('coverage_ratio',0)>=.8:
                        baseline_bound=int(baseline_supply.get('impact_duration_ns') or 0)
                        baseline_basis='供给不足反事实影响'
                    elif not bs.get('running',0):
                        baseline_bound=0
                amount = max(0, measured - baseline_bound)
                candidates.append(dict(root_cause=_root_cause_label(hypothesis)+'加重', amount=amount,
                    evidence=wait_evidence_text(hypothesis)+'；目标机制贡献 %.2f ms，基线%s %.2f ms，保守增量 %.2f ms。' % (
                        measured/1e6, baseline_basis, baseline_bound/1e6, amount/1e6),
                    trace_markers=_markers(target, hypothesis), baseline_trace_markers=_markers(baseline, hypothesis),
                    investigation_detail={key:hypothesis[key] for key in (
                        'sleep_detail','wait_detail','io_detail','priority_detail','supply_counterfactual') if hypothesis.get(key)}))
        if state == 'sleep' and 'gc_completion_wait' not in (constraints or {}).get('exclude_mechanisms', []):
            # Reuse exact GC/Sleep intersection collection, including worker
            # links when available. A long GC wall slice alone is not a cause.
            gc, diagnostics = gc_explanations(investigation_target)
            output['diagnostics'].extend(diagnostics)
            for cause in gc:
                if cause['root_cause_id'] != 'gc_completion_wait':
                    continue
                measured = int(cause['impact_duration_ms'] * 1e6)
                amount = max(0, measured - bs.get(state, 0))
                candidates.append(dict(root_cause='GC完成等待增加', amount=amount,
                    evidence=cause['evidence']+'；基线区间 Sleep %.2f ms，GC等待保守增量 %.2f ms。' % (
                        bs.get(state, 0)/1e6, amount/1e6), trace_markers=cause['trace_markers'],
                    baseline_trace_markers=[], investigation_detail=cause['investigation_detail']))
        native_witness = (session.witness([c['amount'] for c in candidates]) if session is not None else
                          pair_witness([c['amount'] for c in candidates],threshold,increase,delta-output['explained_ns']))
        if session is not None and native_witness is None:
            # Legacy unbounded/fractional evidence keeps the original oracle;
            # previous accepted amounts already exist in the projected output.
            session=None
        if native_witness is None:
            candidates = [c for c in candidates if c['amount'] >= threshold]
        if (native_witness[0]<0 if native_witness is not None else not candidates):
            output['diagnostics'].append(dict(state=state, reason='positive_delta_without_concrete_causal_witness', delta_ns=increase))
            continue
        # Competing explanations in one state may overlap (e.g. GC and its
        # wake dependency). Keep the strongest witness, not their summed time.
        if native_witness is not None:
            cause = candidates[int(native_witness[0])]
            cause.pop('amount')
            amount = int(native_witness[1])
        else:
            cause = max(candidates, key=lambda c:c['amount'])
            amount = min(cause.pop('amount'), increase, max(0, delta-output['explained_ns']))
        if (not native_witness[2] if native_witness is not None else amount < threshold):
            continue
        cause.update(root_cause_id='paired_'+state, state=state, status='supported', causal_claim=True,
                     source='paired_raw_investigation', impact_duration_ms=amount/1e6,
                     impact_basis='conservative_state_delta_attribution',
                     target_observation_id=target.get('observation_id'), baseline_observation_id=baseline.get('observation_id'))
        output['causes'].append(cause)
        output['explained_ns'] += amount
    final=session.finish() if session is not None else None
    if final is not None:
        output['causes']=[output['causes'][int(i)] for i in final[4:4+int(final[3])]]
        output['explained_ns']=int(final[1])
    else:
        output['causes'].sort(key=lambda c:-c['impact_duration_ms'])
    for rank, cause in enumerate(output['causes'], 1):
        cause['rank'] = rank
    output['unexplained_ns'] = int(final[2]) if final is not None else max(0, delta-output['explained_ns'])
    if output['causes']:
        output['status'] = 'partial' if output['unexplained_ns'] >= 1e6 else 'explained'
    return output
