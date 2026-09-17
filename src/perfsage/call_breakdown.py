"""Exclusive direct-child accounting; uncovered time is not self CPU time."""
from collections import defaultdict


def breakdown(nodes):
    children=defaultdict(lambda: {'count':0,'duration_ms':0.0})
    residual=0.0
    for node in nodes:
        start=node['start_time_us']; end=start+node['duration_us']
        intervals=sorted((c['start_time_us'],c['start_time_us']+c['duration_us']) for c in node['children'])
        if any(a<start or b>end for a,b in intervals) or any(b[0]<a[1] for a,b in zip(intervals,intervals[1:])):
            return None
        residual+=(end-start-sum(b-a for a,b in intervals))/1000
        for child in node['children']:
            row=children[child['canonical_name']['template']]
            row['count']+=1
            row['duration_ms']+=child['duration_us']/1000
    return dict(children=dict(children),uncovered_ms=residual)


def compare_breakdowns(target,baseline):
    if target is None or baseline is None: return None
    entries=[]
    for name in sorted(set(target['children'])|set(baseline['children'])):
        t=target['children'].get(name,{'count':0,'duration_ms':0.0})
        b=baseline['children'].get(name,{'count':0,'duration_ms':0.0})
        entries.append(dict(name=name,target=t,baseline=b,delta_ms=t['duration_ms']-b['duration_ms'],
                            newly_observed=b['count']==0 and t['count']>0))
    entries.sort(key=lambda r:-r['delta_ms'])
    return dict(children=entries,uncovered_delta_ms=target['uncovered_ms']-baseline['uncovered_ms'],
                causal_claim=False)
