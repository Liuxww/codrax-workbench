"""Single analysis entry point; input-specific behavior is explicit policy.

Scope selection and budgets remain with input adapters. The established
primary result is preserved; additional investigations append explanations.
"""
from .rules import analyze_observation as _analyze_observation, plan_evidence_query as _plan_evidence_query
from .rules import state_fact_families
from .state_mix import select_scheduler_states, select_attribution_states, core_switching_wait_states
from .scheduler_explanations import scheduler_state_explanations
from .network import interval_network_hypotheses
from .explanations import investigate, investigate_many, append_explanations
from .mechanisms import (build_frame_mechanism_context, frame_mechanism_hypotheses,
                         interval_image_work_hypotheses)


def plan_evidence_query(observation, constraints=None):
    plan = _plan_evidence_query(observation, constraints)
    if plan['profile']=='none':return plan
    selection = select_scheduler_states(observation, observation.get('result') or observation)
    profiles = selection['selected_states']+core_switching_wait_states(
        (observation.get('result') or {}).get('scheduler_transitions'), selection)
    if 'running' in selection['selected_states']:
        profiles+=select_scheduler_states(observation,observation.get('result') or observation,
                                           running_fallback=True)['selected_states']
    # Keep the established primary's differential branch available as well.
    profiles = list(dict.fromkeys([plan['profile']]+profiles))
    comparison=observation.get('comparison') or {}
    if comparison.get('status') in ('paired','cohort'):
        # Pair investigation compares every positive state delta, even when
        # the absolute state mix is dominated by another scheduler state.
        profiles.extend(state for state,delta in (comparison.get('state_delta_ns') or {}).items()
                        if delta>0 and state in ('running','runnable','sleep','d','io') and state not in profiles)
    families=list(plan['fact_families'])
    for state in profiles:
        families.extend(family for family in state_fact_families(state) if family not in families)
    return dict(plan, profile=profiles[0] if len(profiles)==1 else 'all',
                profiles=profiles, state_selection=selection,fact_families=families)


def analyze_observation(observation, facts, constraints=None, policy=None, selected_state=None):
    from .mechanism_kernel import MechanismFacts
    result=facts.get('result') or facts
    if not isinstance(result,MechanismFacts):
        prepared=MechanismFacts(result)
        facts=dict(facts,result=prepared) if facts.get('result') else prepared
    hypotheses, records, optimization = _analyze_observation(
        observation, facts, constraints, policy, selected_state)
    return _extend_state_analysis(observation,facts,constraints,policy,selected_state,
                                  (hypotheses,records,optimization))


def _extend_state_analysis(observation,facts,constraints,policy,selected_state,primary_result):
    hypotheses,records,optimization=primary_result
    if selected_state is not None:return hypotheses, records, optimization
    result = facts.get('result') or facts
    primary = hypotheses[0]
    if primary.get('mechanism') in ('excluded_by_constraint',) or (
            result.get('thread_identity') or {}).get('status')=='multiple_incarnations':
        return hypotheses, records, optimization
    selection=select_attribution_states(observation,result,primary)
    branches=[]
    switching_states=core_switching_wait_states(result.get('scheduler_transitions'), selection)
    for state in dict.fromkeys(selection['selected_states']+switching_states):
        if state==primary.get('state'):continue
        branch=_analyze_observation(observation, facts, constraints, policy, state)[0][0]
        comparison=observation.get('comparison') or {}
        if comparison.get('status') in ('paired','cohort') and (
                comparison.get('state_delta_ns') or {}).get(state,0)<=0:
            branch=dict(branch,status='insufficient',reason='选中状态未观察到正向调度时长增量')
        branches.append(dict(branch,investigation_trigger='frequent_wait_transition') if
                        state in switching_states and state not in selection['selected_states'] else branch)
    # New state investigations are explanations, not additional statistical roots.
    hypotheses[0]=dict(primary, state_analysis=dict(selection, branches=branches,switching_states=switching_states),
                       scheduler_transitions=result.get('scheduler_transitions'))
    return hypotheses, records, optimization


def analysis_policy(config, path='frame'):
    """Resolve existing behavior without silently widening a legacy policy."""
    if path=='frame':return dict(config.get('analysis_policy') or {})
    if path in ('window','startup_wait'):
        return dict(config.get('analysis_policy') or {}, **{
            key:value for key,value in (config.get('thresholds') or {}).items()
            if value is not None})
    raise ValueError('Unknown analysis policy path: '+str(path))


def observation_hypotheses(observation, constraints, policy):
    """Shared relative/absolute root computation; no IO or publication."""
    from .mechanism_kernel import MechanismFacts
    flat=not bool(observation.get('result'))
    observation=dict(observation,result=MechanismFacts(observation.get('result') or observation))
    hypotheses,records,candidate=analyze_observation(observation,observation,constraints,policy)
    if observation.get('comparison'):
        absolute_facts=MechanismFacts(observation['result'])
        if flat:absolute_facts['comparison']={}
        absolute=dict(observation,comparison={},result=absolute_facts)
        validation=analyze_observation(absolute,absolute,constraints,policy)[0]
    else:
        # Without a comparison the absolute investigation is identical. Keep
        # independent decision payloads, not a second traversal of all facts.
        from copy import deepcopy
        validation=deepcopy(hypotheses)
    return dict(hypotheses=hypotheses,records=records,candidate=candidate,validation_hypotheses=validation)


def observation_hypotheses_many(inputs,check=lambda:None):
    """Execute root and absolute scopes in one bounded native batch."""
    from .frame_kernel import analyze_many
    from .mechanism_kernel import MechanismFacts
    from .rules import _project_observation
    from copy import deepcopy
    requests=[];positions=[]
    for observation,constraints,policy in inputs:
        check()
        relative=dict(observation,result=MechanismFacts(observation.get('result') or observation))
        position=len(requests)
        requests.append((relative,relative,constraints,policy,None))
        absolute_position=None
        if observation.get('comparison'):
            absolute_position=len(requests)
            absolute=dict(observation,comparison={},result=MechanismFacts(relative['result']))
            requests.append((absolute,absolute,constraints,policy,None))
        positions.append((position,absolute_position))
    check()
    values=analyze_many(requests,_project_observation)
    check()
    results=[]
    for relative,absolute in positions:
        def finish(position):
            observation,facts,constraints,policy,selected=requests[position]
            value=values[position]
            return (analyze_observation(observation,facts,constraints,policy) if value is None else
                    _extend_state_analysis(observation,facts,constraints,policy,selected,value))
        hypotheses,records,candidate=finish(relative)
        validation=finish(absolute)[0] if absolute is not None else deepcopy(hypotheses)
        results.append(dict(hypotheses=hypotheses,records=records,candidate=candidate,
                            validation_hypotheses=validation))
    return results


def frame_mechanism_results(findings, *, eligible_ids=None, audit_out=None, marker_history=None, context=None,candidate_cache=None,
                            phase_work_references=None):
    """Analyze supplementary mechanisms once, before report projection.

    Recurrence uses the complete analyzed cohort as before; only requested
    target findings get conclusions. Baseline lookup and ranking are shared.
    """
    by_id={row['observation_id']:row for row in findings}
    candidates={} if candidate_cache is None else candidate_cache
    if context is None:context=build_frame_mechanism_context(findings,candidates)
    from .phase_work import build_phase_work_references,phase_work_explanations
    if phase_work_references is None:phase_work_references=build_phase_work_references(findings)
    output={}
    for finding,investigation in _frame_investigations(findings,eligible_ids):
        identity=finding['observation_id']
        if finding.get('side')!='target' or finding.get('metric_kind')!='jank':continue
        if eligible_ids is not None and identity not in eligible_ids:continue
        baseline=by_id.get((finding.get('comparison') or {}).get('baseline_observation_id'))
        policy=finding.get('supplementary_policy') or finding.get('frequency_policy')
        output[identity]=frame_mechanism_hypotheses(finding,baseline=baseline,
            context=context,limit=2,candidate_cache=candidates,policy=policy)
        # Existing slots retain their order. New investigations only append.
        if (finding.get('hypotheses') or [{}])[0].get('mechanism')=='excluded_by_constraint':continue
        if audit_out is not None and investigation['diagnostics']:
            audit_out[identity]=investigation['diagnostics']
        output[identity]=append_explanations(output[identity],investigation['causes'],preserve_primary=False,context=finding)
        output[identity]=append_explanations(output[identity],scheduler_state_explanations(finding),preserve_primary=False,context=finding)
        from .rare_marker_work import rare_marker_work
        output[identity]=append_explanations(output[identity],rare_marker_work(finding,marker_history or {},policy),preserve_primary=False,context=finding)
        output[identity]=append_explanations(output[identity],phase_work_explanations(finding,phase_work_references,policy),preserve_primary=False,context=finding)
        # Keep specific mechanism evidence until composition with the primary;
        # the native merger can then assign both paths the same public root ID.
        # Supplementary entries follow the primary, even when no old mechanism exists.
        output[identity]=[dict(row,rank=index+2) for index,row in enumerate(output[identity])]
    return output


def _frame_investigations(findings,eligible_ids):
    """Bound temporary facts to eight roots; restore original projection order."""
    from itertools import islice
    selected=(row for row in findings if row.get('side')=='target' and row.get('metric_kind')=='jank'
              and (eligible_ids is None or row['observation_id'] in eligible_ids))
    while True:
        batch=list(islice(selected,8))
        if not batch:return
        jobs=[(row,row.get('supplementary_policy') or row.get('frequency_policy'),False,0)
              for row in batch if (row.get('hypotheses') or [{}])[0].get('mechanism')!='excluded_by_constraint']
        values=iter(investigate_many(jobs))
        for row in batch:
            excluded=(row.get('hypotheses') or [{}])[0].get('mechanism')=='excluded_by_constraint'
            yield row,None if excluded else next(values)
