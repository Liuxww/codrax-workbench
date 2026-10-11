"""Pair-level measured differences; no new causal conclusions or aggregation."""


def paired_difference(target, baseline):
    result={}
    for role,field in (('main','_behavior_profile'),('render','_render_behavior_profile')):
        a,b=target.get(field),baseline.get(field)
        if a is None or b is None:
            result[role]=dict(status='unavailable')
            continue
        def value(profile,name):
            item=profile.get(name,{})
            return item if isinstance(item,dict) else dict(count=item,duration_ms=None)
        rows=[]
        for name in sorted(set(a)|set(b)):
            left,right=value(a,name),value(b,name)
            duration_a,duration_b=left.get('duration_ms'),right.get('duration_ms')
            rows.append(dict(name=name,presence='shared' if name in a and name in b else 'target_added' if name in a else 'baseline_only',
                target_count=left.get('count',0),baseline_count=right.get('count',0),
                target_duration_ms=duration_a,baseline_duration_ms=duration_b,
                delta_ms=duration_a-duration_b if duration_a is not None and duration_b is not None else None))
        # Inclusive durations are evidence, never summed as independent delay.
        rows.sort(key=lambda r:(-(r['target_duration_ms'] or 0),r['name']))
        result[role]=dict(status='observed',markers=rows[:32],total_marker_count=len(rows),
            duration_semantics='inclusive_union_per_marker_not_additive',causal_claim=False)
    return result
