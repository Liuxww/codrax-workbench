"""Explain startup waits using the SAME deterministic branches as frame analysis."""
import math
from .analysis.results import _hypothesis_title, wait_evidence_text, wait_impact_ns
from .startup_function_load import project_function_load,merge_function_load_causes

WAIT_STATES={'Sleep':'sleep','Uninterruptible':'d','IO':'io','Runnable':'runnable'}
STATE_LABELS=dict(running='Running',runnable='Runnable',sleep='Sleep',d='Uninterruptible',io='IO')


def _query_profiles(row, candidates, raw, cache, limit, backend, query_snapshot):
    """Batch state selection before requesting expensive evidence families.

    Selection uses the same complete observation boundary and shared rule as
    root decisions. Mixed states retain the full evidence contract.
    """
    from .analysis.state_mix import select_scheduler_states
    pending={}
    for _,cost in candidates:
        tid=row['thread_id'] if cost['thread_name']=='主线程' else next(
            (t['thread_id'] for t in row['execution_tracks'] if t['thread_name']==cost['thread_name']),None)
        if tid is None or raw is None:continue
        for lo,hi in sorted(cost['intervals_us'],key=lambda ab:ab[0]):
            key=(tid,lo,hi,'state-mix-60-80-top3/2')
            if key in cache or key in pending:continue
            if len(pending)>=limit:break
            pending[key]=dict(thread_id=tid,start_time_us=math.floor(lo),end_time_us=math.ceil(hi),
                analysis_depth='shallow',include_scheduler_transitions=False,
                include_trace_window=False,_skip_scenario_evidence=True)
    if not pending:return {}
    try:
        results=query_snapshot(raw,list(pending.values()),backend)
        profiles={}
        for key,result in zip(pending,results):
            _,lo,hi,_=key
            selected=select_scheduler_states(dict(start_ns=int(lo*1000),end_ns=int(hi*1000)),result)['selected_states']
            profiles[key]=selected[0] if len(selected)==1 else 'all'
        return profiles
    except (ValueError,KeyError,TypeError):
        # Invalid intervals retain the existing per-observation error handling.
        return {}


def explain_startup_waits(row,facts):
    from .trace_pipeline_vnext import query_snapshot
    from .analysis.pipeline import analysis_policy
    from .analysis.state_mix import analyze_state_mix
    raw=facts.get('_trace_snapshot')
    cfg=facts.get('_startup_wait_config')
    if cfg is None:
        from .vnext.configuration import load_configuration
        cfg=load_configuration()
        facts['_startup_wait_config']=cfg
    policy=analysis_policy(cfg,'startup_wait')
    limit=int(cfg.get('startup_analysis',{}).get('max_wait_queries_per_startup',32))
    cache=facts.setdefault('_startup_wait_query_cache',{})
    used=0;audit=[]
    original_stages=row['flow_analysis']['stages']
    from .startup_observations import startup_call_observations,assign_startup_causes,deduplicate_startup_causes
    calls=startup_call_observations(row) if raw is not None else None
    stages=[dict(causes=calls)] if calls is not None else original_stages
    candidates=sorted([(part,cost) for part in stages for cost in part['causes']
                       if cost['state'] in WAIT_STATES or
                       (cost['state']=='Running' and (raw is not None or cost['thread_name']!='主线程'))],key=lambda p:-p[1]['duration_ms'])
    from .startup_pruning import branch_threshold_ms
    threshold=branch_threshold_ms(row,cfg)
    totals={}
    def branch_key(cost):return cost['thread_name'],tuple(cost['path']),cost['state']
    for _,cost in candidates:
        key=branch_key(cost);totals[key]=totals.get(key,0)+cost['duration_ms']
    pruned=[(part,cost) for part,cost in candidates if totals[branch_key(cost)]<threshold]
    for part,cost in pruned:part['causes'].remove(cost)
    candidates=[(part,cost) for part,cost in candidates if totals[branch_key(cost)]>=threshold]
    profiles=_query_profiles(row,candidates,raw,cache,limit,cfg.get('backend','numpy'),query_snapshot)
    for part,cost in candidates:
        resolved=[];unresolved=[];selections=[]
        tid=row['thread_id'] if cost['thread_name']=='主线程' else next(
            (t['thread_id'] for t in row['execution_tracks'] if t['thread_name']==cost['thread_name']),None)
        for lo,hi in sorted(cost['intervals_us'],key=lambda ab:ab[0]):
            key=(tid,lo,hi,'state-mix-60-80-top3/2')
            profile=profiles.get(key,'all')
            if raw is None or tid is None:
                unresolved.append(dict(start_us=lo,end_us=hi,reason='trace_facts_missing'));continue
            if key not in cache:
                if used>=limit:
                    unresolved.append(dict(start_us=lo,end_us=hi,reason='startup_wait_query_budget'));continue
                used+=1
                query=dict(thread_id=tid,start_time_us=math.floor(lo),end_time_us=math.ceil(hi),analysis_depth='deep',include_scheduler_transitions=True,
                    investigation_profile=profile,include_trace_window=False,
                    sleep_wakeup_min_duration_us=policy.get('sleep_wakeup_min_duration_us',100))
                try:
                    result=query_snapshot(raw,[query],cfg.get('backend','numpy'))[0]
                    observation=dict(observation_id='startup-wait-%s-%s-%s'%(tid,lo,hi),thread_id=tid,
                        start_ns=int(lo*1000),end_ns=int(hi*1000),result=result)
                    cache[key]=analyze_state_mix(observation,result,policy=policy)
                except (ValueError,KeyError,TypeError) as exc:
                    unresolved.append(dict(start_us=lo,end_us=hi,reason='wait_analysis_failed',error=str(exc)))
                    continue
            hypotheses,selection=cache[key]
            selections.append(dict(selection,start_us=lo,end_us=hi))
            for h in hypotheses:
                if h['status']=='supported':
                    resolved.append(dict(start_us=lo,end_us=hi,title=_hypothesis_title(h),hypothesis=h))
                else:unresolved.append(dict(start_us=lo,end_us=hi,state=h.get('state'),reason=h.get('reason'),mechanism=h.get('mechanism')))
        audit.append(dict(function_name=cost['function_name'],path=cost['path'],state=cost['state'],
                          supported=resolved,unresolved=unresolved,state_selections=selections))
        # Split different causes rather than labelling every wait with TOP1.
        part['causes'].remove(cost)
        groups={}
        for item in resolved:groups.setdefault((item['hypothesis']['state'],item['title']),[]).append(item)
        for (state,title),items in groups.items():
            detail=dict(cost,title=title,conclusion_supported=True,
                state=STATE_LABELS[state],
                duration_ms=sum(i['hypothesis']['observed_ns'] for i in items)/1e6,
                intervals_us=[[i['start_us'],i['end_us']] for i in items],
                wait_root_causes=[i['hypothesis'] for i in items],
                impact_ms=sum(wait_impact_ns(i['hypothesis']) for i in items)/1e6)
            part['causes'].append(project_function_load(detail,row))
    for part in stages:
        part['causes']=merge_function_load_causes(part['causes'])
    if calls is not None:
        row['startup_causes']=deduplicate_startup_causes(stages[0]['causes'])
        assign_startup_causes(original_stages,row['startup_causes'])
    # Raw timings stay auditable. Shallow waits are not promoted to findings.
    for span in row.get('time_budget',[]):
        if span['state'] not in WAIT_STATES and not (span['state']=='Running' and (raw is not None or span.get('dependency'))):continue
        matches=[item for item in audit if item['path']==span['path']]
        supported=[r for item in matches for r in item['supported']
                   if r['start_us']<=span['start_us'] and span['end_us']<=r['end_us']
                   and STATE_LABELS.get(r['hypothesis'].get('state'))==span['state']]
        span['conclusion_supported']=bool(supported)
        if supported:
            span['resolved_title']=supported[0]['title']
    row['wait_analysis']=dict(queries=used,max_queries=limit,branches=audit,
        pruning=dict(threshold_ms=threshold,skipped_branches=len(pruned),
                     skipped_contribution_ms=sum(cost['duration_ms'] for _,cost in pruned)))


def resolved_wait_title(row,path,state):
    matches=[s for s in row.get('time_budget',[]) if s['path']==path and s['state']==state
             and s.get('conclusion_supported')]
    return max(matches,key=lambda s:s['duration_ms']).get('resolved_title') if matches else None
