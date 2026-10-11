"""Explain affinity-constrained waits, not policy presence or estimated savings."""
from .impact import mechanism_impact_threshold


def _union(rows):
    out=[]
    for a,b in sorted(rows):
        if b<=a:continue
        if out and a<=out[-1][1]:out[-1]=(out[-1][0],max(b,out[-1][1]))
        else:out.append((a,b))
    return out


def _intersect(left,right):
    return _union((max(a,c),min(b,d)) for a,b in left for c,d in right if min(b,d)>max(a,c))


def scheduler_constraint_causes(finding,policy=None):
    result=finding.get('result') or {};context=result.get('resource_context') or {}
    if not context.get('next_info_epochs') or finding.get('thread_id') is None:return []
    start,end=finding['start_ns'],finding['end_ns'];tid=int(finding['thread_id'])
    if 'cpu_affinity_wait' in (finding.get('constraints') or {}).get('exclude_mechanisms',[]):return []
    waits=_union((r['start_ns'],r['end_ns']) for r in context.get('constraint_runnable_intervals',[]))
    running=context.get('constraint_cpu_running',[]);idle=context.get('constraint_cpu_idle',[])
    measured_cpus={r['cpu'] for r in running+idle};spans=[];evidence=[]
    for epoch in context.get('next_info_epochs',[]):
        allowed=set(epoch['allowed_cpus']);excluded=measured_cpus-allowed
        if not allowed or not excluded:continue
        overlap=_intersect(waits,[(epoch['start_ns'],epoch['end_ns'])])
        # Every permitted CPU must have positive, non-target Running evidence.
        for cpu in sorted(allowed):
            busy=_union((r['start_ns'],r['end_ns']) for r in running if r['cpu']==cpu and r['thread_id']!=tid)
            overlap=_intersect(overlap,busy)
            if not overlap:break
        free=_union((r['start_ns'],r['end_ns']) for r in idle if r['cpu'] in excluded)
        linked=_intersect(overlap,free)
        if not linked:continue
        spans.extend(linked)
        evidence.append(dict(epoch,excluded_idle_cpus=sorted({r['cpu'] for r in idle
            if r['cpu'] in excluded and _intersect(linked,[(r['start_ns'],r['end_ns'])])})))
    spans=_union(spans);impact=sum(b-a for a,b in spans)
    if impact<mechanism_impact_threshold(start,end,policy):return []
    comparison=finding.get('comparison') or {}
    if comparison.get('status') in ('paired','cohort') and (comparison.get('state_delta_ns') or {}).get('runnable',0)<=0:return []
    allowed=sorted({cpu for epoch in evidence for cpu in epoch['allowed_cpus']})
    excluded=sorted({cpu for epoch in evidence for cpu in epoch['excluded_idle_cpus']})
    occupants={}
    for row in running:
        if row['cpu'] not in allowed or row['thread_id']==tid:continue
        duration=sum(b-a for a,b in _intersect(spans,[(row['start_ns'],row['end_ns'])]))
        if duration:occupants[row['thread_id']]=occupants.get(row['thread_id'],0)+duration
    ranked=[dict(thread_id=owner,running_overlap_ms=value/1e6) for owner,value in
            sorted(occupants.items(),key=lambda item:(-item[1],item[0]))[:8]]
    return [dict(root_cause_id='cpu_affinity_wait',root_cause='CPU亲和限制下的调度等待',
        source='deterministic_explanation',supplementary=True,thread_id=tid,start_ns=start,end_ns=end,
        impact_duration_ms=impact/1e6,
        evidence='允许CPU %s 均被其他线程占用（主要占用TID %s），同时掩码外CPU %s 处于空闲；关联Runnable等待 %.2f ms。此为观测等待，不是可节省时间估算'% (
            ','.join(map(str,allowed)),','.join(str(row['thread_id']) for row in ranked),','.join(map(str,excluded)),impact/1e6),
        investigation_detail=dict(epochs=evidence[:16],epochs_truncated=len(evidence)>16,
            competing_threads=ranked,
            intervals=[dict(start_ns=a,end_ns=b) for a,b in spans],causal_limit='未证明放开亲和后可消除全部等待'),
        trace_markers=[dict(thread_id=tid,name='Runnable',marker_type='state',start_ns=a,end_ns=b) for a,b in spans[:16]])]
