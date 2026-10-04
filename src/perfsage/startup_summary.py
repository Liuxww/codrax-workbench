"""Population startup summaries; never synthesize an averaged Trace.

Stage medians are independent statistics. Repeated regressions are measured
on all named disjoint budget cells, not just each launch's top three causes.
"""
from collections import defaultdict
from statistics import median,mean
from .startup_flow import _title
from .startup_wait_analysis import WAIT_STATES,resolved_wait_title


def route_key(row):
    stages=row.get('flow_analysis',{}).get('stages',[])
    route=tuple(p['stage'] for p in stages if p['group'] not in ('首帧后观察','完成'))
    return (row['application_name'],row.get('platform','aosp'),row['startup_type'],
            row.get('test_case_name',''),row.get('operation_name',''),route)


def summarize_startups(rows,min_delta_ms=2.,min_ratio=.10):
    grouped=defaultdict(list)
    for row in rows:grouped[route_key(row)].append(row)
    output=[]
    for key,records in grouped.items():
        targets=[r for r in records if r['side']=='target']
        bases=[r for r in records if r['side']=='baseline']
        if not targets:continue
        stage_order=list(dict.fromkeys(p['stage'] for r in records
            for p in r.get('flow_analysis',{}).get('stages',[]) if p['group']!='首帧后观察'))
        def stages_for(row):
            values=defaultdict(float)
            for part in row.get('flow_analysis',{}).get('stages',[]):
                if part['group']!='首帧后观察':values[part['stage']]+=part['duration_ms']
            return values
        stages=[]
        for label in stage_order:
            t=[stages_for(r)[label] for r in targets if label in stages_for(r)]
            b=[stages_for(r)[label] for r in bases if label in stages_for(r)]
            stages.append(dict(stage=label,target_ms=median(t) if t else None,
                baseline_ms=median(b) if b else None,target_samples=len(t),baseline_samples=len(b),
                delta_ms=median(t)-median(b) if t and b else None))
        def budget(row):
            values=defaultdict(float)
            for span in row.get('time_budget',[]):
                if not span['function_name'] or span['state']=='Unknown':continue
                if span.get('conclusion_supported') is False:continue
                if span['state'] in WAIT_STATES and not resolved_wait_title(row,span['path'],span['state']):continue
                end=min(span['end_us'],row.get('first_frame_us') or row['evidence_end_us'])
                if end<=span['start_us']:continue
                identity=(span['phase'],span['thread_name'],span['state'],tuple(span['path'] or [span['function_name']]))
                values[identity]+=(end-span['start_us'])/1000
            return values
        observed_t=[(r,budget(r)) for r in targets if r.get('has_function_evidence')]
        observed_b=[(r,budget(r)) for r in bases if r.get('has_function_evidence')]
        problems=[]
        if observed_b:
            for identity in set(k for _,values in observed_t for k in values):
                ref=mean(values.get(identity,0.) for _,values in observed_b)
                affected=[dict(startup_id=r['startup_id'],trace_id=r['trace_id'],
                    delta_ms=values.get(identity,0.)-ref) for r,values in observed_t
                    if values.get(identity,0.)-ref>=max(min_delta_ms,ref*min_ratio)]
                if not affected:continue
                phase,thread,state,path=identity
                deltas=[a['delta_ms'] for a in affected]
                title=next((resolved_wait_title(r,list(path),state) for r,_ in observed_t
                            if resolved_wait_title(r,list(path),state)),None)
                problems.append(dict(title=title or _title(path[-1],list(path),state),phase=phase,
                    thread_name=thread,state=state,path=list(path),baseline_ms=ref,
                    target_occurrences=sum(values.get(identity,0.)>0 for _,values in observed_t),
                    baseline_occurrences=sum(values.get(identity,0.)>0 for _,values in observed_b),
                    target_samples=len(observed_t),baseline_samples=len(observed_b),
                    affected_count=len(affected),delta_ms=median(deltas),
                    minimum_ms=min(deltas),maximum_ms=max(deltas),affected=affected))
        problems.sort(key=lambda p:(-p['delta_ms'],-p['affected_count'],p['title']))
        def representative(data):
            available=[r for r in data if r.get('first_frame_us') is not None]
            if not available:return None
            mid=median(r['first_frame_us']-r['start_us'] for r in available)
            chosen=min(available,key=lambda r:abs(r['first_frame_us']-r['start_us']-mid))
            return dict(trace_id=chosen['trace_id'],startup_id=chosen['startup_id'])
        output.append(dict(application_name=key[0],platform=key[1],startup_type=key[2],
            test_case_name=key[3],operation_name=key[4],target_count=len(targets),baseline_count=len(bases),
            stages=stages,repeated_problems=[p for p in problems if p['affected_count']>=2][:10],
            individual_problems=[p for p in problems if p['affected_count']==1][:5],
            representative_target=representative(targets),representative_baseline=representative(bases)))
    return output
