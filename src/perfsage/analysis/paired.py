"""Joint frame investigation over query facts, never over published conclusions.

Pairing and querying belong to the caller. State deltas select the investigation
branches; the shared rules trace concrete work/dependencies inside those branches.
The baseline state's entire duration is a conservative upper bound when the
corresponding mechanism cannot be measured separately. No absent marker is proof
of absent work, and nested durations are never added to their parents.
"""
from .rules import analyze_observation, _root_cause_label
from .results import wait_evidence_text
from .gc import gc_explanations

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
    """Submit the complete paired module, then present its final verdict."""
    packets=_prepare_pairs(pairs,constraints=constraints,policy=policy,check=check,prepare_roots=True)
    outputs=[]
    for packet in packets:
        check()
        if isinstance(packet,dict):
            outputs.append(packet);continue
        view=packet[2];native=view.get('_pair_native_decision')
        if native is None:
            packet[5]['diagnostics'].append(dict(reason='native_pair_scope_unsupported'))
            outputs.append(packet[5]);continue
        groups=_collect_pair_candidates(packet,constraints=constraints,policy=policy)
        if not view.get('_pair_projection_matches'):
            packet[5]['diagnostics'].append(dict(reason='native_pair_evidence_projection_incomplete'))
            outputs.append(packet[5]);continue
        outputs.append(_project_pair_candidates(packet,groups,native))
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
    return planned


def _plan_pair(target,baseline,raw_target,comparison, *, constraints=None, policy=None,admission=None):
    """Restore the admission and investigation order returned by the kernel."""
    view=dict(raw_target,comparison=comparison)
    delta=comparison['duration_delta_ns']
    output=dict(version=VERSION,status='unexplained',causes=[],diagnostics=[],
        duration_delta_ns=delta,explained_ns=0,unexplained_ns=max(0,delta))
    if admission is None:
        output['diagnostics'].append(dict(reason='native_pair_header_unsupported'))
        return output
    threshold=int(admission[12])
    view['_pair_candidate_threshold']=threshold
    view['_pair_durations']=tuple(map(int,admission[19:21]))
    branches=[STATES[int(i)] for i in admission[2:7]]
    target_states=(target.get('result') or {}).get('states_ns') or {}
    baseline_states=(baseline.get('result') or {}).get('states_ns') or {}
    output['state_comparison']=[dict(state=state,target_ns=target_states.get(state,0),
        baseline_ns=baseline_states.get(state,0),delta_ns=comparison['state_delta_ns'].get(state,0))
        for state in branches]
    output['investigation_plan']=[STATES[int(i)] for i in admission[7:7+int(admission[1])]]
    output['investigation_order']=[]
    status=int(admission[0])
    if status:
        reason={1:'thread_excluded_by_constraint',2:'ambiguous_thread_identity',
            3:'no_regression',4:'no_material_regression',5:'incomplete_scheduler_coverage'}[status]
        if status in (3,4):output['status']=reason
        output['diagnostics'].append(dict(reason=reason))
        return output
    return target,baseline,view,comparison,threshold,output,target_states,baseline_states,delta,False,False


def _collect_pair_candidates(packet, *, constraints=None, policy=None):
    """Restore candidate labels in exactly the order returned by C++."""
    target,baseline,view,comparison,threshold,output,ts,bs,delta,excluded,ambiguous=packet
    native=view['_pair_native_decision'];groups=[]
    view['_pair_projection_matches']=True
    for state in output['investigation_plan']:
        output['investigation_order'].append(state)
        hypothesis=analyze_observation(view,view,constraints,policy,selected_state=state)[0][0]
        rows=native['rows_by_state'].get(state,[])
        primary=native['primary_mechanisms'][STATES.index(state)]
        candidates=[];diagnostics=[]
        if primary==0:
            target_functions,_=_function_evidence(target['result'].get('functions') or [])
            baseline_functions,_=_function_evidence(baseline['result'].get('functions') or [])
            encoded=getattr(view['result'],'_frame_function_candidates',None)
            if encoded is None:
                view['_pair_projection_matches']=False
            else:
                for detail,(status,_) in zip(comparison.get('function_deltas') or [],encoded):
                    name=detail['function']
                    if status==1:
                        diagnostics.append(dict(state=state,reason='incomplete_work_marker',function=name))
                    if status!=2:continue
                    witness=dict(function=name)
                    candidates.append(dict(root_cause=name+'执行增加',
                        state_hypothesis=dict(mechanism='function_load',function=name),
                        _evidence_prefix=('%s：独占 Running 目标 %.2f ms / %d 次，基线 %.2f ms / %d 次；执行增量 '%(
                            name,detail.get('target_exclusive_running_ns',0)/1e6,detail.get('target_calls',0),
                            detail.get('baseline_exclusive_running_ns',0)/1e6,detail.get('baseline_calls',0))),
                        _evidence_suffix=' ms。新增工作量与 CPU 供给的进一步区分以资源证据为准。',
                        trace_markers=_markers(target,witness,functions=target_functions.get(name,[])),
                        baseline_trace_markers=_markers(baseline,witness,functions=baseline_functions.get(name,[]))))
        elif primary in (1,2,3,4,5) and len(rows):
            measured,bound=map(int,rows[0,2:4])
            supply=view.get('_pair_baseline_supply') or {}
            basis='供给不足反事实影响' if primary==1 and supply.get('coverage_ratio',0)>=.8 else '对应状态总量上界'
            candidates.append(dict(root_cause=_root_cause_label(hypothesis)+'加重',
                state_hypothesis=hypothesis,
                _evidence_prefix=wait_evidence_text(hypothesis)+'；目标机制贡献 %.2f ms，基线%s %.2f ms，保守增量 '%(
                    measured/1e6,basis,bound/1e6),
                trace_markers=_markers(target,hypothesis),baseline_trace_markers=_markers(baseline,hypothesis),
                investigation_detail={key:hypothesis[key] for key in (
                    'sleep_detail','wait_detail','io_detail','priority_detail','supply_counterfactual') if hypothesis.get(key)}))
        if state=='sleep' and 'gc_completion_wait' not in (constraints or {}).get('exclude_mechanisms',[]):
            causes,notes=gc_explanations(view);diagnostics.extend(notes)
            for cause in causes:
                if cause['root_cause_id']!='gc_completion_wait':continue
                if len(candidates)>=len(rows):break
                bound=int(rows[len(candidates),3])
                candidates.append(dict(root_cause='GC完成等待增加',
                    state_hypothesis=dict(mechanism=cause['root_cause_id']),
                    _evidence_prefix=cause['evidence']+'；基线区间 Sleep %.2f ms，GC等待保守增量 '%(bound/1e6),
                    trace_markers=cause['trace_markers'],baseline_trace_markers=[],
                    investigation_detail=cause['investigation_detail']))
        if len(candidates)!=len(rows):view['_pair_projection_matches']=False
        groups.append((state,comparison['state_delta_ns'].get(state,0),candidates,diagnostics))
    return groups


def _project_pair_candidates(packet,candidate_groups,decision):
    """Publish final native measurements; never re-rank or re-allocate."""
    target,baseline,_,_,_,output,_,_,_,_,_=packet
    causes=[]
    for state,_,candidates,diagnostics in candidate_groups:
        amounts=decision['candidate_amounts'][state]
        for position,candidate in enumerate(candidates):
            amount=int(amounts[position])
            candidate['evidence']=candidate.pop('_evidence_prefix')+'%.2f'%(
                amount/1e6)+candidate.pop('_evidence_suffix',' ms。')
        output['diagnostics'].extend(diagnostics)
        witness=decision['witnesses'][STATES.index(state)]
        position,amount,accepted=map(int,witness)
        if position<0:
            output['diagnostics'].append(dict(state=state,reason='positive_delta_without_concrete_causal_witness'))
            continue
        if not accepted:continue
        cause=candidates[position]
        cause.update(root_cause_id='paired_'+state,state=state,status='supported',causal_claim=True,
            source='paired_raw_investigation',impact_duration_ms=amount/1e6,
            impact_basis='conservative_state_delta_attribution',
            target_observation_id=target.get('observation_id'),baseline_observation_id=baseline.get('observation_id'))
        causes.append(cause)
    final=decision['final']
    output['causes']=[causes[int(i)] for i in final[4:4+int(final[3])]]
    output['explained_ns']=int(final[1]);output['unexplained_ns']=int(final[2])
    output['status']={0:'unexplained',6:'partial',7:'explained'}.get(int(final[0]),output['status'])
    for rank,cause in enumerate(output['causes'],1):cause['rank']=rank
    from .conclusion_merge import merge_conclusions
    output['causes']=[dict(cause,rank=index+1) for index,cause in enumerate(merge_conclusions(output['causes'],target))]
    return output

