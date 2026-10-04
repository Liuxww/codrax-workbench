"""Explain startup waits using the SAME deterministic branches as frame analysis."""
import json
import math
from pathlib import Path

WAIT_STATES={'Sleep':'sleep','Uninterruptible':'d','IO':'io','Runnable':'runnable'}


def explain_startup_waits(row,facts):
    from .trace_pipeline_vnext import query_snapshot
    from .vnext.investigation import analyze_observation,_root_cause_label
    raw=facts.get('_trace_snapshot')
    cfg=facts.get('_startup_wait_config')
    if cfg is None:
        path=Path(__file__).resolve().parents[2]/'config/vnext/default.json'
        cfg=json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
        facts['_startup_wait_config']=cfg
    policy=cfg.get('thresholds',{})
    limit=int(cfg.get('startup_analysis',{}).get('max_wait_queries_per_startup',32))
    cache=facts.setdefault('_startup_wait_query_cache',{})
    used=0;audit=[]
    stages=row['flow_analysis']['stages']
    candidates=sorted([(part,cost) for part in stages for cost in part['causes']
                       if cost['state'] in WAIT_STATES or
                       (cost['state']=='Running' and cost['thread_name']!='主线程')],key=lambda p:-p[1]['duration_ms'])
    for part,cost in candidates:
        resolved=[];unresolved=[]
        tid=row['thread_id'] if cost['thread_name']=='主线程' else next(
            (t['thread_id'] for t in row['execution_tracks'] if t['thread_name']==cost['thread_name']),None)
        for lo,hi in sorted(cost['intervals_us'],key=lambda ab:ab[0]):
            profile=WAIT_STATES.get(cost['state'],'running')
            key=(tid,lo,hi,profile)
            if raw is None or tid is None:
                unresolved.append(dict(start_us=lo,end_us=hi,reason='trace_facts_missing'));continue
            if key not in cache:
                if used>=limit:
                    unresolved.append(dict(start_us=lo,end_us=hi,reason='startup_wait_query_budget'));continue
                used+=1
                query=dict(thread_id=tid,start_time_us=math.floor(lo),end_time_us=math.ceil(hi),analysis_depth='deep',
                    investigation_profile=profile,include_trace_window=False,
                    sleep_wakeup_min_duration_us=policy.get('sleep_wakeup_min_duration_us',100))
                try:
                    result=query_snapshot(raw,[query],cfg.get('backend','numpy'))[0]
                    observation=dict(observation_id='startup-wait-%s-%s-%s'%(tid,lo,hi),thread_id=tid,
                        start_ns=int(lo*1000),end_ns=int(hi*1000),result=result)
                    hypotheses,_,_=analyze_observation(observation,result,policy=policy)
                    cache[key]=hypotheses[0]
                except (ValueError,KeyError,TypeError) as exc:
                    unresolved.append(dict(start_us=lo,end_us=hi,reason='wait_analysis_failed',error=str(exc)))
                    continue
            h=cache[key]
            if h['status']=='supported':
                resolved.append(dict(start_us=lo,end_us=hi,title=_root_cause_label(h),hypothesis=h))
            else:unresolved.append(dict(start_us=lo,end_us=hi,reason=h.get('reason'),mechanism=h.get('mechanism')))
        audit.append(dict(function_name=cost['function_name'],path=cost['path'],state=cost['state'],
                          supported=resolved,unresolved=unresolved))
        # Split different causes rather than labelling every wait with TOP1.
        part['causes'].remove(cost)
        groups={}
        for item in resolved:groups.setdefault(item['title'],[]).append(item)
        for title,items in groups.items():
            detail=dict(cost,title=title,conclusion_supported=True,
                duration_ms=sum(i['end_us']-i['start_us'] for i in items)/1000,
                intervals_us=[[i['start_us'],i['end_us']] for i in items],
                wait_root_causes=[i['hypothesis'] for i in items],
                impact_ms=sum(wait_impact_ns(i['hypothesis']) for i in items)/1e6)
            part['causes'].append(detail)
    for part in stages:part['causes'].sort(key=lambda c:-c['duration_ms'])
    # Raw timings stay auditable. Shallow waits are not promoted to findings.
    for span in row.get('time_budget',[]):
        if span['state'] not in WAIT_STATES and not (span['state']=='Running' and span.get('dependency')):continue
        matches=[item for item in audit if item['path']==span['path'] and item['state']==span['state']]
        supported=[r for item in matches for r in item['supported']
                   if r['start_us']<=span['start_us'] and span['end_us']<=r['end_us']]
        span['conclusion_supported']=bool(supported)
        if supported:
            span['resolved_title']=supported[0]['title']
    row['wait_analysis']=dict(queries=used,max_queries=limit,branches=audit)


def resolved_wait_title(row,path,state):
    matches=[s for s in row.get('time_budget',[]) if s['path']==path and s['state']==state
             and s.get('conclusion_supported')]
    return max(matches,key=lambda s:s['duration_ms']).get('resolved_title') if matches else None


def wait_evidence_text(h):
    """Measured details, not the generic rule-engine evidence-status message."""
    sleep=h.get('sleep_detail') or {}
    if sleep:
        nested=sleep.get('root_cause') or {}
        return '%s；%s'%(sleep.get('cause',''),wait_evidence_text(nested))
    f=h.get('function_detail') or {}
    if f:return '%s：Running %.2f ms，调用 %s 次'%(f['name'],f['exclusive_running_ns']/1e6,f['calls'])
    lock=h.get('wait_detail') or {}
    if lock:return '%s：影响时长 %.2f ms'%(lock.get('caller','锁竞争'),lock.get('impact_duration_ns',0)/1e6)
    io=h.get('io_detail') or {}
    if io:return 'IO文件：%s %s次，影响时长 %.2f ms'%(io.get('file',''),io.get('count',0),io.get('impact_duration_ns',0)/1e6)
    supply=h.get('supply_counterfactual') or {}
    if supply:return '供给 %.1f%%，影响时长 %.2f ms'%(supply.get('supply_ratio',0)*100,supply.get('impact_duration_ns',0)/1e6)
    priority=h.get('priority_detail') or {}
    if priority:return '优先级 %s，Runnable %.2f ms'%(priority.get('target_priority',priority.get('blocker_thread_priority','')),
        priority.get('runnable_ns',h.get('observed_ns',0))/1e6)
    return '影响时长 %.2f ms'%(h.get('candidate_impact_ns',0)/1e6)


def wait_impact_ns(h):
    sleep=h.get('sleep_detail') or {}
    if sleep:
        return min(int(sleep.get('contribution_ns') or sleep.get('blocking_contribution_ns') or h.get('observed_ns',0)),
                   wait_impact_ns(sleep.get('root_cause') or {}))
    if h.get('function_detail'):return int(h['function_detail']['exclusive_running_ns'])
    for key in ('wait_detail','io_detail','supply_counterfactual'):
        if h.get(key):return int(h[key].get('impact_duration_ns') or 0)
    return int(h.get('candidate_impact_ns') or 0)
