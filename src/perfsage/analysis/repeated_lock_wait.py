"""Proven repeated ART/Monitor waits, measured over scheduler Sleep intervals."""
from .lock_owners import java_lock_events, classify_java_lock_cause, lock_group_key, lock_group_id, lock_group_title
from ..trace_markers import is_non_stack_marker


def repeated_lock_wait_causes(finding, minimum_ns):
    start=int(finding.get('start_ns') or 0);end=int(finding.get('end_ns') or 0)
    grouped={}
    for function in (finding.get('result') or {}).get('functions') or []:
        if (is_non_stack_marker(function) or function.get('complete') is False or
                function.get('marker_complete') is False):continue
        if (function.get('thread_id') is not None and finding.get('thread_id') is not None and
                str(function['thread_id'])!=str(finding['thread_id'])):continue
        left=max(start,int(function.get('start_ns') or 0));right=min(end,int(function.get('end_ns') or 0))
        if right<=left:continue
        marker=dict(name=function.get('name') or '',thread_id=finding.get('thread_id'),start_ns=left,end_ns=right)
        events=java_lock_events([marker])
        if not events:continue
        # Explicit Sleep facts are required. The marker wall time and Runnable
        # time are not substitutes for waiting on this lock.
        spans=[]
        for a,b in (function.get('state_intervals_ns') or {}).get('sleep') or []:
            a,b=max(left,int(a)),min(right,int(b))
            if b>a:spans.append((a,b))
        if not spans:continue
        group=grouped.setdefault(lock_group_key(events[0]),dict(markers=[],spans=[]))
        if marker in group['markers']:continue
        group['markers'].append(marker);group['spans'].extend(spans)
    causes=[]
    for key,group in grouped.items():
        kind=key[0]
        if len(group['markers'])<2:continue
        merged=[]
        for a,b in sorted(group['spans']):
            if merged and a<=merged[-1][1]:merged[-1]=(merged[-1][0],max(b,merged[-1][1]))
            else:merged.append((a,b))
        impact=sum(b-a for a,b in merged)
        if impact<minimum_ns:continue
        names=list(dict.fromkeys(event['lock_name'] for event in java_lock_events(group['markers'])))
        cause=dict(root_cause_id='scheduler_repeated_'+kind+'_'+lock_group_id(key),
            root_cause=lock_group_title(key),lock_kind=kind,lock_group=list(key),
            evidence='反复进入 Sleep；%s，锁等待事件 %s 次，实际 Sleep 区间并集 %.2f ms' % (
                '、'.join(names),len(group['markers']),impact/1e6),
            impact_duration_ms=impact/1e6,trace_markers=group['markers'][:16],
            lock_wait_event_count=len(group['markers']),markers_truncated=len(group['markers'])>16,
            wait_intervals_ns=[dict(start_ns=a,end_ns=b) for a,b in merged],
            investigation_trigger='frequent_wait_transition',scheduler_state='sleep')
        causes.append(classify_java_lock_cause(cause))
    return causes
