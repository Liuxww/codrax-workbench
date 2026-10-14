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
from .paired_facts import measure_pairs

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
             investigate_pairs(pairs,constraints=constraints,policy=policy,check=check_cancel or (lambda:None)))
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


def _markers(finding, hypothesis, *, functions=None):
    if functions is None:functions = (finding.get('result') or {}).get('functions') or []
    name = hypothesis.get('function') or (hypothesis.get('sleep_detail') or {}).get('blocked_function')
    if not name:
        name = ((hypothesis.get('wait_detail') or {}).get('marker'))
    return [dict(thread_id=f.get('thread_id',finding['thread_id']), name=f['name'],
                 start_ns=max(finding['start_ns'], f['start_ns']),
                 end_ns=min(finding['end_ns'], f['end_ns']))
            for f in functions if f.get('name') == name
            and f['start_ns'] < finding['end_ns'] and f['end_ns'] > finding['start_ns']][:32]


def _function_evidence(functions):
    """Preserve raw name identity and source order; no causal selection."""
    by_name={};incomplete=set()
    for row in functions:
        name=row.get('name');by_name.setdefault(name,[]).append(row)
        if row.get('marker_complete') is False:incomplete.add(name)
    return by_name,incomplete


def investigate_pair(target, baseline, *, constraints=None, policy=None):
    """Single-pair entry delegates the same bounded raw-pair investigation."""
    return investigate_pairs([(target, baseline)], constraints=constraints, policy=policy)[0]


def investigate_pairs(pairs, *, constraints=None, policy=None, check=lambda:None):
    from itertools import islice
    iterator=iter(pairs);outputs=[]
    while True:
        check()
        batch=list(islice(iterator,8))
        if not batch:return outputs
        outputs.extend(_investigate_pair_batch(batch,constraints=constraints,policy=policy,check=check))


def _investigate_pair_batch(pairs, *, constraints=None, policy=None, check=lambda:None):
    """Prepare independent raw pairs, submit roots once, preserve decision order."""
    from .frame_kernel import analyze_many
    packets=_prepare_pairs(pairs,constraints=constraints,policy=policy,check=check,prepare_roots=True)
    requests=[]
    for packet in packets:
        if isinstance(packet,dict):continue
        view=packet[2];plan=packet[5]['investigation_plan']
        if plan and not view.get('_pair_kernel_ready'):
            requests.append((view,view,constraints or {},policy or {},plan[0]))
    check()
    # All state plans and numeric mechanisms are computed by the frame kernel.
    # Their invocation-local views are reused when projecting each delta branch;
    # unsupported encodings use the existing complete rule path below.
    if requests:analyze_many(requests,_project_pair_observation)
    check()
    from .paired_kernel import decide_many
    candidate_groups=[];decision_requests=[];positions=[];decisions={}
    for position,packet in enumerate(packets):
        check()
        groups=None if isinstance(packet,dict) else _collect_pair_candidates(packet,constraints=constraints,policy=policy)
        candidate_groups.append(groups)
        if groups is not None:
            native=packet[2].get('_pair_native_decision')
            if native is not None and packet[2].get('_pair_projection_matches'):
                decisions[position]=native
            else:
                positions.append(position);decision_requests.append(_decision_request(packet,groups))
    check()
    if decision_requests:decisions.update(zip(positions,decide_many(decision_requests)))
    check()
    outputs=[]
    for position,packet in enumerate(packets):
        check()
        outputs.append(packet if isinstance(packet,dict) else
                       _project_pair_candidates(packet,candidate_groups[position],decisions[position]))
    return outputs


def _project_pair_observation(observation,facts,constraints,policy,selected_state):
    """Retain the root projection already made by the shared native batch.

    Dependency nodes still require their complete projection. Only the private
    pair view owns this result; public observations and persisted facts do not.
    """
    from .rules import _project_observation
    value=_project_observation(observation,facts,constraints,policy,selected_state)
    if observation.get('_pair_candidate_threshold') is not None:
        from .frame_kernel import _scope_key
        observation['_pair_root_hypothesis']=(selected_state,_scope_key(observation,constraints,policy),value[0][0])
    return value


def _prepare_pairs(pairs, *, constraints=None, policy=None, check=lambda:None,prepare_roots=False):
    from .mechanism_kernel import MechanismFacts
    pairs=list(pairs);raw_pairs=list(pairs)
    check()
    from .paired_facts import pair_metadata
    from .paired_kernel import plan_many
    admissions=plan_many(pairs,constraints,policy)
    planned=[_plan_pair(t,b,raw_target,dict(pair_metadata(raw_target,raw_baseline,admission=admission),
        function_deltas=[],resource_delta={}),constraints=constraints,policy=policy,admission=admission)
        for (t,b),(raw_target,raw_baseline),admission in zip(pairs,raw_pairs,admissions)]
    eligible=[position for position,packet in enumerate(planned) if not isinstance(packet,dict)]
    check()
    if not eligible:return planned
    for position in eligible:
        check()
        target,baseline=pairs[position]
        raw_target=dict(target,result=MechanismFacts(target.get('result') or {}))
        raw_baseline=dict(baseline,result=MechanismFacts(baseline.get('result') or {}))
        raw_pairs[position]=(raw_target,raw_baseline)
        planned[position][2]['result']=raw_target['result']
    if prepare_roots:
        from . import paired_frame_kernel
        if paired_frame_kernel.available():
            computed=paired_frame_kernel.execute(raw_pairs,planned,check=check,
                constraints=constraints,policy=policy,projector=_project_pair_observation)
            if computed is not None:
                for packet in computed:
                    if not isinstance(packet,dict):packet[2]['_pair_kernel_ready']=True
                return computed
    comparisons=measure_pairs([raw_pairs[position] for position in eligible],
        metadata=[planned[position][3] for position in eligible])
    check()
    for position,comparison in zip(eligible,comparisons):
        planned[position][3].clear();planned[position][3].update(comparison)
    return planned


def _plan_pair(target,baseline,raw_target,comparison, *, constraints=None, policy=None,admission=None):
    # This investigation view owns fresh raw measurements. Stored conclusions
    # and stale/incomplete comparison projections cannot choose a branch.
    investigation_target=dict(raw_target,comparison=comparison)
    delta = int(admission[13]) if admission is not None else comparison['duration_delta_ns']
    threshold = int(admission[12]) if admission is not None else mechanism_impact_threshold(0, max(0, delta), policy)
    investigation_target['_pair_candidate_threshold']=threshold
    if admission is not None:investigation_target['_pair_durations']=tuple(map(int,admission[19:21]))
    output = dict(version=VERSION, status='unexplained', causes=[], diagnostics=[],
                  duration_delta_ns=delta, explained_ns=0, unexplained_ns=max(0, delta))
    ts=(target.get('result') or {}).get('states_ns') or {}
    bs=(baseline.get('result') or {}).get('states_ns') or {}
    allowed=(constraints or {}).get('allowed_thread_ids')
    excluded=allowed is not None and target.get('thread_id') not in {int(t) for t in allowed}
    ambiguous=any(((f.get('result') or {}).get('thread_identity') or {}).get('status')=='multiple_incarnations'
                  for f in (target,baseline))
    from .decision_kernel import pair_state_plan
    native_plan = (list(admission[2:7])+[int(admission[1])]+list(admission[7:12]) if admission is not None else
                   pair_state_plan([ts.get(state,0)-bs.get(state,0) for state in STATES],threshold))
    branches = ([STATES[int(i)] for i in native_plan[:len(STATES)]] if native_plan is not None else
                sorted(STATES,key=lambda state:-(ts.get(state,0)-bs.get(state,0))))
    output['state_comparison']=[dict(state=state,target_ns=ts.get(state,0),
        baseline_ns=bs.get(state,0),delta_ns=comparison['state_delta_ns'].get(state,0)) for state in branches]
    output['investigation_plan']=([STATES[int(i)] for i in native_plan[len(STATES)+1:len(STATES)+1+int(native_plan[len(STATES)])]]
        if native_plan is not None else [state for state in branches if ts.get(state,0)-bs.get(state,0)>=threshold])
    output['investigation_order']=[]
    if admission is not None:
        status=int(admission[0])
        if status:
            reason={1:'thread_excluded_by_constraint',2:'ambiguous_thread_identity',
                    3:'no_regression',4:'no_material_regression',5:'incomplete_scheduler_coverage'}[status]
            if status in (3,4):output['status']=reason
            output['diagnostics'].append(dict(reason=reason))
            return output
        return (target,baseline,investigation_target,comparison,threshold,output,ts,bs,delta,excluded,ambiguous)
    if excluded:
        output['diagnostics'].append(dict(reason='thread_excluded_by_constraint'))
        return output
    if ambiguous:
        output['diagnostics'].append(dict(reason='ambiguous_thread_identity'))
        return output
    if delta < threshold:
        output['status'] = 'no_regression' if delta <= 0 else 'no_material_regression'
        output['diagnostics'].append(dict(reason=output['status']))
        return output
    if not _coverage(target) or not _coverage(baseline):
        output['diagnostics'].append(dict(reason='incomplete_scheduler_coverage'))
        return output
    return (target,baseline,investigation_target,comparison,threshold,output,ts,bs,delta,excluded,ambiguous)


def _collect_pair_candidates(packet, *, constraints=None, policy=None,_native_projection=True):
    target,baseline,investigation_target,comparison,threshold,output,ts,bs,delta,excluded,ambiguous=packet
    candidate_groups=[]
    native=investigation_target.get('_pair_native_decision') if _native_projection else None
    investigation_target['_pair_projection_matches']=native is not None
    order_start=len(output['investigation_order']);diagnostics_start=len(output['diagnostics'])
    mechanism_codes={'function_load':0,'cpu_supply':1,'lock_contention':2,'sleep_dependency':3,
        'io_blocking':4,'priority_insufficiency':5,'cpu_scheduling_delay':7,'interrupt_pressure':8,
        'priority_inversion':9}
    for state in output['investigation_plan']:
        diagnostic_start=len(output['diagnostics'])
        increase = comparison['state_delta_ns'].get(state,0)
        output['investigation_order'].append(state)
        # Shared investigation starts from the pair's raw delta, not a target
        # absolute conclusion (nor a baseline conclusion).
        projected=investigation_target.get('_pair_root_hypothesis')
        from .frame_kernel import _scope_key
        hypothesis=(projected[2] if projected is not None and projected[:2]==(
                        state,_scope_key(investigation_target,constraints or {},policy or {})) else
                    analyze_observation(investigation_target, investigation_target,
                                        constraints, policy, selected_state=state)[0][0])
        candidates = []
        mechanism = hypothesis.get('mechanism')
        primary=mechanism_codes.get(mechanism,-3) if hypothesis.get('status')=='supported' else -1
        rows=(native['rows_by_state'].get(state) if native is not None and
              native['primary_mechanisms'][STATES.index(state)]==primary else None)
        if rows is None:investigation_target['_pair_projection_matches']=False
        if hypothesis.get('status') == 'supported':
            if mechanism == 'function_load':
                target_functions,incomplete=_function_evidence(target['result'].get('functions') or [])
                baseline_functions,_=_function_evidence(baseline['result'].get('functions') or [])
                encoded=getattr(investigation_target['result'],'_frame_function_candidates',None)
                for position,detail in enumerate(comparison.get('function_deltas') or []):
                    name=detail['function']
                    status,amount=(encoded[position] if encoded is not None else _reference_function_candidate(name,detail,incomplete,threshold))
                    if status==0:continue
                    if status==1:
                        output['diagnostics'].append(dict(state=state,reason='incomplete_work_marker',function=name))
                        continue
                    if rows is not None and len(candidates)<len(rows):amount=int(rows[len(candidates),2])
                    evidence = ('%s：独占 Running 目标 %.2f ms / %d 次，基线 %.2f ms / %d 次；'
                                '执行增量 %.2f ms。新增工作量与 CPU 供给的进一步区分以资源证据为准。') % (
                        name, detail.get('target_exclusive_running_ns', 0)/1e6, detail.get('target_calls', 0),
                        detail.get('baseline_exclusive_running_ns', 0)/1e6, detail.get('baseline_calls', 0), amount/1e6)
                    witness=dict(function=name)
                    candidates.append(dict(root_cause=name+'执行增加', amount=amount, evidence=evidence,
                                           trace_markers=_markers(target,witness,functions=target_functions.get(name,[])),
                                           baseline_trace_markers=_markers(baseline,witness,functions=baseline_functions.get(name,[]))))
            elif mechanism in ('sleep_dependency', 'lock_contention', 'io_blocking', 'cpu_supply', 'priority_insufficiency'):
                # Subtract ALL baseline time in this state, not just sampled
                # baseline markers. This avoids treating missing facts as zero.
                if rows is not None and len(rows):measured=int(rows[0,2])
                else:
                    measured=(int((hypothesis.get('priority_detail') or {}).get('low_priority_duration_ns') or 0)
                        if mechanism=='priority_insufficiency' else wait_impact_ns(hypothesis))
                baseline_bound=bs.get(state,0)
                baseline_basis='对应状态总量上界'
                if mechanism=='cpu_supply':
                    baseline_result=baseline.get('result') or {}
                    baseline_supply=investigation_target.get('_pair_baseline_supply')
                    if baseline_supply is None:baseline_supply=_observe_running_supply(baseline,bs,
                        baseline_result.get('unknown_ns',0),
                        baseline_result.get('resource_context') or {},policy or {})
                    if baseline_supply.get('coverage_ratio',0)>=.8:
                        baseline_bound=int(baseline_supply.get('impact_duration_ns') or 0)
                        baseline_basis='供给不足反事实影响'
                    elif not bs.get('running',0):
                        baseline_bound=0
                if rows is not None and len(rows):
                    measured,baseline_bound=map(int,rows[0,2:4])
                candidates.append(dict(root_cause=_root_cause_label(hypothesis)+'加重', measurement=(measured,baseline_bound),
                    _evidence_prefix=wait_evidence_text(hypothesis)+'；目标机制贡献 %.2f ms，基线%s %.2f ms，保守增量 ' % (
                        measured/1e6, baseline_basis, baseline_bound/1e6),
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
                measured = (int(rows[len(candidates),2]) if rows is not None and len(candidates)<len(rows) else
                            int(cause['impact_duration_ms'] * 1e6))
                candidates.append(dict(root_cause='GC完成等待增加', measurement=(measured,bs.get(state,0)),
                    _evidence_prefix=cause['evidence']+'；基线区间 Sleep %.2f ms，GC等待保守增量 ' % (
                        bs.get(state, 0)/1e6), trace_markers=cause['trace_markers'],
                    baseline_trace_markers=[], investigation_detail=cause['investigation_detail']))
        diagnostics=output['diagnostics'][diagnostic_start:]
        del output['diagnostics'][diagnostic_start:]
        if rows is not None and len(candidates)!=len(rows):investigation_target['_pair_projection_matches']=False
        candidate_groups.append((state,increase,candidates,diagnostics))
    if native is not None and not investigation_target['_pair_projection_matches']:
        # Never let partially corresponding numeric slots change the existing
        # unsupported projection. Restore bookkeeping before the complete path.
        del output['investigation_order'][order_start:]
        del output['diagnostics'][diagnostics_start:]
        return _collect_pair_candidates(packet,constraints=constraints,policy=policy,_native_projection=False)
    return candidate_groups


def _reference_function_candidate(name,detail,incomplete,threshold):
    """Exact unsupported-domain oracle; native scopes use their returned plan."""
    if str(name or '').startswith(('doFrame ','Choreographer#doFrame','H:ReceiveVsync','H:OnVsyncEvent')):return 0,0
    if name in incomplete:return 1,0
    amount=max(0,detail.get('exclusive_running_delta_ns',0))
    return (2 if amount>=threshold else 0),amount


def _decision_request(packet,candidate_groups):
    target,baseline,_,_,threshold,_,_,_,_,excluded,ambiguous=packet
    return (target,baseline,threshold,[excluded,ambiguous,True,True],
            {state:[c.get('measurement',c.get('amount')) for c in candidates] for state,_,candidates,_ in candidate_groups})


def _project_pair_candidates(packet,candidate_groups,decision):
    target,baseline,_,_,threshold,output,_,_,delta,_,_=packet
    from .decision_kernel import pair_witness
    # Complete independent candidates are sent once; the native reducer owns
    # priority, accepted contribution caps and stable final ordering.
    for state,increase,candidates,diagnostics in candidate_groups:
        for i,candidate in enumerate(candidates):
            if 'measurement' in candidate:
                measured,bound=candidate.pop('measurement')
                amount=(decision['candidate_amounts'][state][i] if decision is not None else max(0,measured-bound))
                candidate['amount']=amount
                candidate['evidence']=candidate.pop('_evidence_prefix')+'%.2f ms。'%(amount/1e6)
        output['diagnostics'].extend(diagnostics)
        native_witness=(decision['witnesses'][STATES.index(state)] if decision is not None else
                        pair_witness([c['amount'] for c in candidates],threshold,increase,delta-output['explained_ns']))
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
    final=decision['final'] if decision is not None else None
    if final is not None:
        output['causes']=[output['causes'][int(i)] for i in final[4:4+int(final[3])]]
        output['explained_ns']=int(final[1])
    else:
        output['causes'].sort(key=lambda c:-c['impact_duration_ms'])
    for rank, cause in enumerate(output['causes'], 1):
        cause['rank'] = rank
    output['unexplained_ns'] = int(final[2]) if final is not None else max(0, delta-output['explained_ns'])
    if final is not None:
        output['status']={0:'unexplained',6:'partial',7:'explained'}.get(int(final[0]),output['status'])
    elif output['causes']:
        output['status'] = 'partial' if output['unexplained_ns'] >= 1e6 else 'explained'
    return output
