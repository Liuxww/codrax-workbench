"""Project explicit lock ownership onto existing chart events."""
from ..analysis.lock_owners import JAVA_LOCK_KINDS


def mark_lock_owner_relations(chart, start_ns, causes):
    if not chart:
        return
    main = str(chart.get('main_thread_key') or '')
    origin = chart.get('start_ns')
    if origin is None:
        origin = start_ns - int(float((chart.get('focus') or {}).get('start_ms') or 0)*1e6)
    tracks = chart.get('tracks') or []
    for cause in causes:
        for owner in cause.get('lock_owners') or []:
            tid = str(owner['thread_id'])
            if owner.get('start_ns') is None or owner.get('end_ns') is None or tid == main:
                continue
            left = max(0, (owner['start_ns']-origin)/1e6)
            right = min(chart['duration_ms'], (owner['end_ns']-origin)/1e6)
            if right <= left:
                continue
            source = next((event for track in tracks if track.get('thread_key') == main
                           and track.get('kind') == 'slice' for event in track.get('events') or []
                           if event.get('name') == owner['marker']
                           and min(right,event['end_ms']) > max(left,event['start_ms'])), None)
            target_track = next((track for track in tracks if track.get('thread_key') == tid
                                 and track.get('events')), None)
            if source is None or target_track is None:
                continue
            moment = (max(left,source['start_ms'])+min(right,source['end_ms']))/2
            target = next((event for track in tracks if track.get('thread_key') == tid
                           and track.get('kind') == 'state' for event in track.get('events') or []
                           if event['start_ms'] <= moment < event['end_ms']), None)
            relation_id = 'lock-owner:%s:%s:%s' % (source['id'],tid,owner['start_ns'])
            relations = chart.setdefault('relations', [])
            if any(row.get('id') == relation_id for row in relations):
                continue
            relations.append(dict(id=relation_id,kind='lock_owner',source_thread=main,target_thread=tid,
                source_event_id=source['id'],target_event_id=target['id'] if target else None,
                source_ms=moment,target_ms=moment,
                label='主线程等待 %s（TID %s）持有的锁' % (owner.get('thread_name') or target_track['thread_name'],tid),
                evidence_id=owner['marker']))
            chart.setdefault('evidence_relations', []).append(relation_id)
            if target and not any(row['id']==target['id'] for row in chart.get('evidence_events') or []):
                chart.setdefault('evidence_events', []).append(dict(
                    id=target['id'],rank=cause.get('rank',1),label='锁持有线程等待期间的调度状态'))
            order=chart.setdefault('thread_order',[main])
            if tid not in order:order.append(tid)
    focus_lock_owner_tracks(chart, causes)


def focus_lock_owner_tracks(chart, causes):
    """Keep proven ownership and other displayed causes, not coincident threads."""
    from .native_preview_projection import enforce_preview_selection, native_preview_selection
    if native_preview_selection(chart) is not None:
        # The native frame selection owns the complete chart membership.
        # A lock detail must not hide fixed render tracks or other selected
        # dependency paths, or add a relation outside that saved selection.
        selected=enforce_preview_selection(chart)
        chart.clear()
        chart.update(selected)
        return
    if not any(cause.get('lock_kind') in JAVA_LOCK_KINDS for cause in causes):
        return
    owners=[relation for relation in chart.get('relations') or [] if relation.get('kind')=='lock_owner']
    keep={str(chart.get('main_thread_key'))}
    keep.update(str(relation['target_thread']) for relation in owners)
    marked={str(row['id']) for row in chart.get('evidence_events') or []}
    keep.update(str(track['thread_key']) for track in chart.get('tracks') or []
                if any(str(event.get('id')) in marked for event in track.get('events') or []))
    # A missing owner lane must not expose unrelated context lanes. Preserve
    # observed evidence paths as well, including intermediate wakeup threads.
    evidence_relations={str(identity) for identity in chart.get('evidence_relations') or []}
    paths=[relation for relation in chart.get('relations') or []
           if str(relation.get('id')) in evidence_relations]
    pending=True
    while pending:
        pending=False
        for relation in paths:
            endpoints={str(relation['source_thread']),str(relation['target_thread'])}
            if endpoints & keep and not endpoints <= keep:
                keep.update(endpoints)
                pending=True
    chart['tracks']=[track for track in chart.get('tracks') or [] if str(track.get('thread_key')) in keep]
    chart['relations']=[relation for relation in chart.get('relations') or []
                        if str(relation['source_thread']) in keep and str(relation['target_thread']) in keep]
    relation_ids={str(row.get('id')) for row in chart['relations']}
    chart['evidence_relations']=[identity for identity in chart.get('evidence_relations') or []
                                 if str(identity) in relation_ids]
    chart['thread_order']=[key for key in chart.get('thread_order') or [] if str(key) in keep]
    chart['event_count']=sum(len(track.get('events') or []) for track in chart['tracks'])
    chart['display_scope']='java_lock_owners'
