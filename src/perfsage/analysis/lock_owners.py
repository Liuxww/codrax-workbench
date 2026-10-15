"""Explicit ART owner TIDs and activity observed during the lock wait."""
import re
import hashlib


JAVA_LOCK_KINDS = {'java_monitor', 'art_runtime_lock', 'mixed_java_locks'}


def lock_group_key(event):
    return (event['lock_kind'],event['lock_name'] if event['lock_kind']=='art_runtime_lock' else
            event.get('wait_location') or event.get('blocking_from') or 'Monitor')


def lock_group_id(key):
    return hashlib.sha256(repr(key).encode('utf8')).hexdigest()[:12]


def lock_group_title(key):
    return 'ART %s锁竞争' % re.sub(r'\s+lock$','',key[1],flags=re.I) if key[0]=='art_runtime_lock' else 'Java Monitor锁竞争'


def split_java_lock_cause(cause):
    cause=classify_java_lock_cause(cause)
    if cause.get('root_cause_id') not in ('android_monitor_wait','lock_contention'):return [cause]
    if cause.get('root_cause_id')=='lock_contention' and cause.get('lock_kind') not in JAVA_LOCK_KINDS:return [cause]
    groups={}
    for event in java_lock_events(cause.get('trace_markers') or []):
        key=lock_group_key(event)
        source=next(marker for marker in cause['trace_markers'] if marker.get('name')==event['marker'] and
                    marker.get('start_ns')==event['start_ns'] and marker.get('end_ns')==event['end_ns'])
        groups.setdefault(key,[]).append(dict(source))
    if not groups:return [cause]
    if len(groups)==1 and cause.get('root_cause_id')=='lock_contention':return [cause]
    return [classify_java_lock_cause(dict(cause,root_cause_id='java_lock_'+lock_group_id(key),root_cause=lock_group_title(key),
                 lock_kind=key[0],lock_group=list(key),trace_markers=markers,
                 impact_duration_ms=cause.get('impact_duration_ms') if len(groups)==1 else None,
                 evidence='锁等待：%s；观测到 %s 个等待片段，位置及持锁线程见关键证据' % (key[1],len(markers))))
            for key,markers in groups.items()]


def java_lock_events(markers):
    """Classify observed waits; method/owner names do not identify a lock object."""
    events = []
    for marker in markers:
        name = marker.get('name') or ''
        internal = re.search(r'\bLock contention on (.+?)\s*\(owner tid:', name, re.I)
        monitor = re.search(r'\bmonitor contention\b', name, re.I)
        if not internal and not monitor:
            continue
        event = dict(marker= name, start_ns=marker.get('start_ns'),
                     end_ns=marker.get('end_ns'), thread_id=marker.get('thread_id'),
                     lock_kind='art_runtime_lock' if internal else 'java_monitor',
                     lock_name=internal.group(1) if internal else 'Java 对象 Monitor',
                     lock_object_id=None)
        owner = re.search(r'\bowner tid:\s*(\d+)\b', name, re.I)
        if owner:
            tid=int(owner.group(1))
            if 0<tid<=2_147_483_647:event['owner_tid']=tid
            else:event['owner_tid_raw']=owner.group(1)
        runtime_owner = re.search(r'\bwith owner (.*?) \((\d+)\)', name, re.I)
        if runtime_owner:
            event.update(owner_runtime_name=runtime_owner.group(1),
                         owner_runtime_id=int(runtime_owner.group(2)))
        location = re.search(r'\bat (.*?)\s+waiters=', name)
        caller = re.search(r'\bblocking from (.*)$', name)
        if location:event['wait_location'] = location.group(1)
        if caller:event['blocking_from'] = caller.group(1)
        if event not in events:events.append(event)
    return events


def classify_java_lock_cause(cause):
    """Add detail without changing root identity, rank or impact accounting."""
    if (cause.get('root_cause_id') not in JAVA_LOCK_KINDS|{'lock_contention', 'android_monitor_wait'} and
            not str(cause.get('root_cause_id') or '').startswith(('scheduler_repeated_','java_lock_'))):
        return cause
    if (cause.get('root_cause_id') == 'lock_contention' and cause.get('lock_kind') and
            cause.get('lock_kind') not in JAVA_LOCK_KINDS):
        return cause
    events = java_lock_events(cause.get('trace_markers') or [])
    if not events:return cause
    kinds = {event['lock_kind'] for event in events}
    classified=dict(cause, lock_events=events,
                    lock_kind=next(iter(kinds)) if len(kinds)==1 else 'mixed_java_locks')
    groups=list(dict.fromkeys(lock_group_key(event) for event in events))
    if len(groups)==1:classified['lock_group']=list(groups[0])
    else:classified.pop('lock_group',None)
    return classified


def merge_java_lock_causes(first,extra,*,preserve_impact=False):
    """Combine a proven group without replacing its root identity or rank."""
    merged=dict(first)
    detail=extra.get('evidence') or ''
    if detail and detail not in (first.get('evidence') or ''):
        merged['evidence']=(first.get('evidence') or '')+'；补充锁事件：'+detail
    markers=list(first.get('trace_markers') or [])
    for marker in extra.get('trace_markers') or []:
        if marker not in markers:markers.append(marker)
    merged['trace_markers']=markers
    if extra.get('lock_wait_event_count') is not None:
        for field in ('lock_wait_event_count','wait_intervals_ns','markers_truncated'):
            if field in extra:merged[field]=extra[field]
        if not preserve_impact and 'impact_duration_ms' in extra:
            merged['impact_duration_ms']=extra['impact_duration_ms']
    return classify_java_lock_cause(merged)


def java_lock_owners(finding, markers):
    segments = ((finding.get('result') or {}).get('sleep_investigation') or {}).get('segments') or []
    owners = []
    for marker in markers:
        match = re.search(r'\bowner tid:\s*(\d+)\b', marker.get('name') or '', re.I)
        if not match:
            continue
        tid = int(match[1])
        if not 0<tid<=2_147_483_647:continue
        record = dict(thread_id=tid, marker=marker['name'],
                      start_ns=marker.get('start_ns'), end_ns=marker.get('end_ns'),
                      activity_status='not_observed', states_ns={})
        for segment in segments:
            if segment.get('blocked_function') != marker['name']:
                continue
            if (marker.get('end_ns') is not None and marker.get('start_ns') is not None and
                    min(marker['end_ns'], segment['end_ns']) <= max(marker['start_ns'], segment['start_ns'])):
                continue
            node = next((node for node in (segment.get('wakeup_source_graph') or {}).get('nodes') or []
                         if node.get('thread_id') == tid), None)
            if node:
                record.update(activity_status='observed', states_ns=dict(node.get('states_ns') or {}))
                break
        if record not in owners:
            owners.append(record)
    return owners
