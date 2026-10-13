"""Compact, observed scheduler transition facts; no inferred switching cost."""
from collections import Counter


def switching_wait_states(summary):
    if not (summary or {}).get('frequent'):return []
    entries=Counter()
    for pair in summary.get('pairs') or []:
        state=pair['to_state']
        if state in ('runnable','sleep','d','io'):
            entries[state]+=int(pair['count'])
    return [state for state,count in sorted(entries.items(),key=lambda item:(-item[1],item[0])) if count>=10][:3]


def scheduler_transitions(rows, start, end):
    from .decision_kernel import scheduler_patterns
    native = scheduler_patterns(rows,start,end)
    if native is None:
        return _scheduler_transitions_reference(rows,start,end)
    names, values = native
    count,spans,short = map(int,values[:3])
    ratio=short/spans if spans else 0
    duration=max(0,end-start)
    pairs=[dict(from_state=a,to_state=b,count=int(values[3+i*len(names)+j]))
           for i,a in enumerate(names) for j,b in enumerate(names) if values[3+i*len(names)+j]>0]
    pairs.sort(key=lambda row:(-row['count'],row['from_state'],row['to_state']))
    return dict(switch_count=count,span_count=spans,short_span_ratio=ratio,
                frequent=count>=20 and ratio>=.5 and count*1_000_000_000>=duration*100,
                short_span_threshold_ns=1_000_000,min_switch_count=20,min_switches_per_second=100,pairs=pairs)


def _scheduler_transitions_reference(rows, start, end):
    previous=None
    pairs=Counter()
    spans=short=0
    for row in rows:
        a,b=max(start,int(row[0])),min(end,int(row[1]))
        if b<=a:continue
        state=row[2]
        if previous and previous[2]==state and previous[1]==a:
            previous=(previous[0],b,state)
            continue
        if previous:
            spans+=1;short+=previous[1]-previous[0]<=1_000_000
            # Unknown gaps and overlapping intervals are not switches.
            if previous[1]==a and previous[2]!=state:
                pairs[(previous[2],state)]+=1
        previous=(a,b,state)
    if previous:
        spans+=1;short+=previous[1]-previous[0]<=1_000_000
    count=sum(pairs.values())
    ratio=short/spans if spans else 0
    duration=max(0,end-start)
    frequent=count>=20 and ratio>=.5 and count*1_000_000_000>=duration*100
    return dict(switch_count=count,span_count=spans,short_span_ratio=ratio,
                frequent=frequent,short_span_threshold_ns=1_000_000,
                min_switch_count=20,min_switches_per_second=100,
                pairs=[dict(from_state=a,to_state=b,count=n)
                       for (a,b),n in sorted(pairs.items(),key=lambda item:(-item[1],item[0]))])
