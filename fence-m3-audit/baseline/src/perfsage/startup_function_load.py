"""Project shared deterministic function loads into startup statistics.

No load ranking or scheduler accounting lives here. Whole-call query windows
are evidence scope, not the selected function's Running duration.
"""
from copy import deepcopy


def _union_scopes(intervals):
    merged=[]
    for a,b in sorted(set(tuple(i) for i in intervals)):
        if merged and a<=merged[-1][1]:merged[-1][1]=max(b,merged[-1][1])
        else:merged.append([a,b])
    return merged


def project_function_load(cost, row):
    if cost.get('function_load_projection')=='exclusive_running/1':return cost
    hypotheses=cost.get('wait_root_causes',[])
    if not hypotheses or any(h.get('mechanism')!='function_load' for h in hypotheses):
        return cost
    name=hypotheses[0]['function_detail']['name']
    if any(h['function_detail']['name']!=name for h in hypotheses):return cost
    result=dict(cost,function_name=name,function_load_projection='exclusive_running/1',
        duration_ms=sum(h['function_detail']['exclusive_running_ns'] for h in hypotheses)/1e6,
        count=sum(h['function_detail']['calls'] for h in hypotheses))
    result['impact_ms']=result['duration_ms']
    tid=row.get('thread_id') if cost['thread_name']=='主线程' else next(
        (t['thread_id'] for t in row.get('execution_tracks',[]) if t['thread_name']==cost['thread_name']),None)
    calls=[s for s in row.get('slices',[]) if s['name']==name and s['thread_id']==tid
           and any(s['end_us']>a and s['start_us']<b for a,b in cost['intervals_us'])]
    if calls:
        result['path']=list(calls[0].get('path') or [name])
        result['intervals_us']=[list(bounds) for bounds in sorted(set(
            (max(a,s['start_us']),min(b,s['end_us'])) for s in calls for a,b in cost['intervals_us']
            if s['end_us']>a and s['start_us']<b))]
    else:result['path']=[name]
    # Keep query scopes transiently: nested parent/child queries can select the
    # same leaf, but that is not a second execution of that leaf.
    result['_function_load_samples']=[dict(start_us=a,end_us=b,hypothesis=h)
        for (a,b),h in zip(cost['intervals_us'],hypotheses)]
    return result


def merge_function_load_causes(causes):
    """Merge repeated selected functions, without adding nested query evidence twice."""
    result=[];groups={}
    for cost in causes:
        if not cost.get('_function_load_samples'):
            result.append(cost);continue
        key=(cost['thread_name'],cost['function_name'])
        groups.setdefault(key,[]).append(cost)
    for costs in groups.values():
        samples=[s for c in costs for s in c['_function_load_samples']]
        kept=[]
        for sample in sorted(samples,key=lambda s:-(s['end_us']-s['start_us'])):
            if any(p['start_us']<=sample['start_us'] and sample['end_us']<=p['end_us'] for p in kept):continue
            kept.append(sample)
        cost=dict(costs[0]);cost.pop('_function_load_samples',None)
        # The query selector uses synchronous calls: duplicate selected work is
        # either nested or disjoint. Preserve each disjoint execution's facts.
        detail=deepcopy(kept[0]['hypothesis'])
        function=detail['function_detail']
        for field in ('exclusive_running_ns','inclusive_running_ns','exclusive_wall_ns','inclusive_wall_ns','calls'):
            function[field]=sum(s['hypothesis']['function_detail'].get(field,0) for s in kept)
        cost.update(duration_ms=function['exclusive_running_ns']/1e6,
                    impact_ms=function['exclusive_running_ns']/1e6,count=function['calls'],
                    wait_root_causes=[detail],
                    intervals_us=_union_scopes(i for c in costs for i in c['intervals_us']))
        result.append(cost)
    return sorted(result,key=lambda c:-c['duration_ms'])


def project_startup_function_loads(row):
    """Replay saved supported hypotheses without reparsing or mutating the input."""
    flow=row.get('flow_analysis')
    if not flow:return row
    costs=row.get('startup_causes')
    if costs is None:
        costs=list({c.get('cause_id',id(c)):c for p in flow['stages'] for c in p['causes']}.values())
    if not any(c.get('function_load_projection')!='exclusive_running/1' and
               c.get('wait_root_causes') and all(h.get('mechanism')=='function_load' for h in c['wait_root_causes'])
               for c in costs):return row
    causes=merge_function_load_causes([project_function_load(c,row) for c in costs])
    from .startup_observations import assign_startup_causes
    stages=[dict(p) for p in flow['stages']]
    causes=[dict(c) for c in causes]
    assign_startup_causes(stages,causes)
    return dict(row,startup_causes=causes,flow_analysis=dict(flow,stages=stages))
