"""Display saved, native-admitted operation events; never classify Trace calls."""
from math import isfinite

from ..operation_timeline import LABELS


def for_execution(events, frames, origins, *, app, case, ordinal, operation, execution, side):
    selected=[];seen=set();omitted=0
    bounds={row['source_id']:row['scope'] for row in frames}
    for event in events:
        sid=event.get('source_id');scope=event.get('scope') or {}
        if sid not in origins or event.get('side')!=side:continue
        if (str(scope.get('test_case_execution_id'))!=execution or scope.get('test_case_name')!=case
                or str(scope.get('operation_index'))!=str(ordinal) or scope.get('operation_name')!=operation):continue
        owner=event.get('thread_name') or scope.get('application') or scope.get('application_name')
        if owner!=app:continue
        if type(event.get('omitted')) is int and event['omitted']>0:
            omitted+=event['omitted'];continue
        stamp=event.get('event_start_time_us');kind=event.get('event_type')
        if kind not in LABELS or type(stamp) not in (int,float) or not isfinite(stamp):continue
        bound=bounds[sid]
        if not bound['operation_start_us']<=stamp<bound['operation_end_us']:continue
        identity=(sid,kind,stamp,event.get('semantic_identity',''))
        if identity in seen:continue
        seen.add(identity)
        selected.append(dict(event,event_start_time_us=stamp-origins[sid],thread_name=app))
    return sorted(selected,key=lambda event:event['event_start_time_us']),omitted
