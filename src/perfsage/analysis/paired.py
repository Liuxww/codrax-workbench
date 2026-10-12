"""Joint frame investigation over query facts, never over published conclusions.

Pairing and querying belong to the caller. State deltas select the investigation
branches; the shared rules trace concrete work/dependencies inside those branches.
The baseline state's entire duration is a conservative upper bound when the
corresponding mechanism cannot be measured separately. No absent marker is proof
of absent work, and nested durations are never added to their parents.
"""
from .rules import analyze_observation, _root_cause_label
from .results import wait_evidence_text, wait_impact_ns
from .gc import gc_explanations
from .impact import mechanism_impact_threshold

VERSION = 'paired-raw-investigation/1'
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
    duration = max(0, finding['end_ns'] - finding['start_ns'])
    known = sum((result.get('states_ns') or {}).get(s, 0) for s in STATES)
    return duration > 0 and known >= duration * .95 and result.get('unknown_ns', 0) <= duration * .05


def _markers(finding, hypothesis):
    functions = (finding.get('result') or {}).get('functions') or []
    name = hypothesis.get('function') or (hypothesis.get('sleep_detail') or {}).get('blocked_function')
    if not name:
        name = ((hypothesis.get('wait_detail') or {}).get('marker'))
    return [dict(thread_id=finding['thread_id'], name=f['name'],
                 start_ns=max(finding['start_ns'], f['start_ns']),
                 end_ns=min(finding['end_ns'], f['end_ns']))
            for f in functions if f.get('name') == name
            and f['start_ns'] < finding['end_ns'] and f['end_ns'] > finding['start_ns']][:32]


def investigate_pair(target, baseline, *, constraints=None, policy=None):
    """Investigate positive raw deltas while retaining the established root rules.

No hypotheses/analysis_results on either input are read. The returned causal
rows are new explanations only; the original statistical primary stays intact.
"""
    comparison = target.get('comparison') or {}
    delta = (target['end_ns'] - target['start_ns']) - (baseline['end_ns'] - baseline['start_ns'])
    threshold = mechanism_impact_threshold(0, max(0, delta), policy)
    output = dict(version=VERSION, status='unexplained', causes=[], diagnostics=[],
                  duration_delta_ns=delta, explained_ns=0, unexplained_ns=max(0, delta))
    allowed = (constraints or {}).get('allowed_thread_ids')
    if allowed is not None and target.get('thread_id') not in {int(t) for t in allowed}:
        output['diagnostics'].append(dict(reason='thread_excluded_by_constraint'))
        return output
    if any(((f.get('result') or {}).get('thread_identity') or {}).get('status') == 'multiple_incarnations'
           for f in (target, baseline)):
        output['diagnostics'].append(dict(reason='ambiguous_thread_identity'))
        return output
    if delta < threshold:
        output['status'] = 'no_regression' if delta <= 0 else 'no_material_regression'
        output['diagnostics'].append(dict(reason=output['status']))
        return output
    if not _coverage(target) or not _coverage(baseline):
        output['diagnostics'].append(dict(reason='incomplete_scheduler_coverage'))
        return output
    ts = target['result']['states_ns']; bs = baseline['result']['states_ns']
    for state in STATES:
        increase = ts.get(state, 0) - bs.get(state, 0)
        if increase < threshold:
            continue
        # Shared investigation starts from the pair's raw delta, not a target
        # absolute conclusion (nor a baseline conclusion).
        hypothesis = analyze_observation(target, target, constraints, policy, selected_state=state)[0][0]
        candidates = []
        mechanism = hypothesis.get('mechanism')
        if hypothesis.get('status') == 'supported':
            if mechanism == 'function_load':
                name = hypothesis.get('function')
                if str(name or '').startswith(('doFrame ', 'Choreographer#doFrame', 'H:ReceiveVsync', 'H:OnVsyncEvent')):
                    output['diagnostics'].append(dict(state=state,reason='frame_root_is_not_concrete_work'))
                    continue
                if any(f.get('marker_complete') is False for f in target['result'].get('functions') or []
                       if f.get('name') == name):
                    output['diagnostics'].append(dict(state=state,reason='incomplete_work_marker'))
                    continue
                detail = next((f for f in comparison.get('function_deltas') or []
                               if f['function'] == name), {})
                amount = max(0, detail.get('exclusive_running_delta_ns', 0))
                evidence = ('%s：独占 Running 目标 %.2f ms / %d 次，基线 %.2f ms / %d 次；'
                            '执行增量 %.2f ms。新增工作量与 CPU 供给的进一步区分以资源证据为准。') % (
                    name, detail.get('target_exclusive_running_ns', 0)/1e6, detail.get('target_calls', 0),
                    detail.get('baseline_exclusive_running_ns', 0)/1e6, detail.get('baseline_calls', 0), amount/1e6)
                candidates.append(dict(root_cause=name+'执行增加', amount=amount, evidence=evidence,
                                       trace_markers=_markers(target, hypothesis), baseline_trace_markers=_markers(baseline, hypothesis)))
            elif mechanism in ('sleep_dependency', 'lock_contention', 'io_blocking', 'cpu_supply', 'priority_insufficiency'):
                # Subtract ALL baseline time in this state, not just sampled
                # baseline markers. This avoids treating missing facts as zero.
                measured = (int((hypothesis.get('priority_detail') or {}).get('low_priority_duration_ns') or 0)
                            if mechanism == 'priority_insufficiency' else wait_impact_ns(hypothesis))
                amount = max(0, measured - bs.get(state, 0))
                candidates.append(dict(root_cause=_root_cause_label(hypothesis)+'加重', amount=amount,
                    evidence=wait_evidence_text(hypothesis)+'；目标机制贡献 %.2f ms，基线对应状态总量上界 %.2f ms，保守增量 %.2f ms。' % (
                        measured/1e6, bs.get(state, 0)/1e6, amount/1e6),
                    trace_markers=_markers(target, hypothesis), baseline_trace_markers=_markers(baseline, hypothesis),
                    investigation_detail={key:hypothesis[key] for key in (
                        'sleep_detail','wait_detail','io_detail','priority_detail','supply_counterfactual') if hypothesis.get(key)}))
        if state == 'sleep' and 'gc_completion_wait' not in (constraints or {}).get('exclude_mechanisms', []):
            # Reuse exact GC/Sleep intersection collection, including worker
            # links when available. A long GC wall slice alone is not a cause.
            gc, diagnostics = gc_explanations(target)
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
        candidates = [c for c in candidates if c['amount'] >= threshold]
        if not candidates:
            output['diagnostics'].append(dict(state=state, reason='positive_delta_without_concrete_causal_witness', delta_ns=increase))
            continue
        # Competing explanations in one state may overlap (e.g. GC and its
        # wake dependency). Keep the strongest witness, not their summed time.
        cause = max(candidates, key=lambda c:c['amount'])
        amount = min(cause.pop('amount'), increase, max(0, delta-output['explained_ns']))
        if amount < threshold:
            continue
        cause.update(root_cause_id='paired_'+state, state=state, status='supported', causal_claim=True,
                     source='paired_raw_investigation', impact_duration_ms=amount/1e6,
                     impact_basis='conservative_state_delta_attribution',
                     target_observation_id=target.get('observation_id'), baseline_observation_id=baseline.get('observation_id'))
        output['causes'].append(cause)
        output['explained_ns'] += amount
    output['causes'].sort(key=lambda c:-c['impact_duration_ms'])
    for rank, cause in enumerate(output['causes'], 1):
        cause['rank'] = rank
    output['unexplained_ns'] = max(0, delta-output['explained_ns'])
    if output['causes']:
        output['status'] = 'partial' if output['unexplained_ns'] >= 1e6 else 'explained'
    return output
