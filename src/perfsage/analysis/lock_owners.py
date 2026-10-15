"""Explicit ART owner TIDs and activity observed during the lock wait."""
import re
import hashlib
import ctypes


def _decoded_markers(markers):
    """One batch across the native boundary; strings remain application-owned."""
    if not markers:return []
    from perfsage.interval_ops import native_library
    from .decision_kernel import _bound
    library=native_library()
    if library is None or not hasattr(library,'perfsage_lock_markers'):
        raise RuntimeError('Lock marker decoding requires rebuilding the C++ kernel')
    encoded=[str(marker.get('name') or '').encode('utf8') for marker in markers]
    if any(b'\0' in name for name in encoded):raise ValueError('NUL in lock marker')
    count=len(encoded)
    names=(ctypes.c_char_p*count)(*encoded)
    sizes=(ctypes.c_size_t*count)(*map(len,encoded))
    rows=(ctypes.c_int64*(count*14))()
    function=_bound(library,'perfsage_lock_markers',(ctypes.POINTER(ctypes.c_char_p),
        ctypes.POINTER(ctypes.c_size_t),ctypes.c_size_t,ctypes.POINTER(ctypes.c_int64)))
    if function(names,sizes,count,rows):raise ValueError('Invalid native lock-marker input')
    output=[]
    for index,name in enumerate(encoded):
        row=rows[index*14:(index+1)*14]
        spans=[name[row[slot]:row[slot]+row[slot+1]].decode('utf8') if row[slot+1] else None
               for slot in range(2,14,2)]
        output.append((row[0],row[1],spans))
    return output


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
    seen = set()
    for marker,(kind,tid,spans) in zip(markers,_decoded_markers(markers)):
        name = marker.get('name') or ''
        if not kind:
            continue
        lock_name,owner_raw,owner_name,reported_id,location,caller=spans
        event = dict(marker= name, start_ns=marker.get('start_ns'),
                     end_ns=marker.get('end_ns'), thread_id=marker.get('thread_id'),
                     lock_kind='art_runtime_lock' if kind==1 else 'java_monitor',
                     lock_name=lock_name if kind==1 else 'Java 对象 Monitor',
                     lock_object_id=None)
        if owner_raw:
            if tid:event['owner_tid']=tid
            else:event['owner_tid_raw']=owner_raw
        if reported_id:
            event.update(owner_reported_name=owner_name,owner_reported_id=reported_id,
                         owner_id_semantics='producer_version_unverified')
        if location:event['wait_location'] = location
        if caller:event['blocking_from'] = caller
        identity=tuple(event.items())
        if identity not in seen:
            seen.add(identity)
            events.append(event)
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


def java_lock_owners(finding, markers):
    segments = ((finding.get('result') or {}).get('sleep_investigation') or {}).get('segments') or []
    owners = []
    for marker,(_,tid,_) in zip(markers,_decoded_markers(markers)):
        if not tid:continue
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
