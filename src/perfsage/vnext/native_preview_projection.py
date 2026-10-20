"""Report formatting of bounded native facts; no queries or causal decisions."""
from copy import deepcopy


def mark_raw_preview(chart,finding,hypothesis,causes):
    """Highlight saved native call identities; the raw timeline stays intact.

    source_call_ids are Store indices, including SQLite. Native raw function
    rows use their declared refkind (SQLite row IDs or thread-local indices).
    Never match names/times to choose an individual call or copy scoped events.
    """
    view=deepcopy(chart)
    source=str(finding.get('source_id') or '')
    if not source:return view
    by_index={};by_call={}
    for track in view.get('tracks') or []:
        if track.get('kind')!='slice':continue
        for event in track.get('events') or []:
            namespace=event.get('refkind') or track.get('refkind')
            sid=str(event.get('source_id') or track.get('source_id') or '')
            tid=event.get('thread_id',track.get('thread_id'))
            if sid!=source or tid is None or namespace not in ('thread_function_index','sqlite_row_id'):continue
            if event.get('source_call_index') is not None:
                by_index.setdefault((sid,str(tid),str(event['source_call_index'])),[]).append(event)
            call=event.get('source_row_id') if namespace=='sqlite_row_id' else event.get('source_call_index')
            if call is not None:by_call.setdefault((sid,str(tid),namespace,str(call)),[]).append(event)
    groups=(finding.get('result') or {}).get('functions') or []
    raw=(finding.get('native_frame_work_facts') or {}).get('functions') or []
    for cause in causes:
        name=cause.get('primary_function') or (hypothesis.get('function') if cause.get('rank',1)==1 else None)
        if not name:continue
        # A name selects the native aggregate named by the verdict; only its
        # recorded IDs locate calls in this source and thread.
        matches=[]
        for group in groups:
            if group.get('name')!=name:continue
            tid=group.get('thread_id',finding.get('thread_id'))
            for index in group.get('source_call_ids') or []:
                saved=by_index.get((source,str(tid),str(index)),[])
                if len(saved)==1:matches.extend(saved)
        for call in raw:
            if call.get('name')!=name or call.get('id') is None:continue
            tid=call.get('thread_id',finding.get('thread_id'))
            for namespace in ('thread_function_index','sqlite_row_id'):
                saved=by_call.get((source,str(tid),namespace,str(call['id'])),[])
                if len(saved)==1:matches.extend(saved)
        for event in matches:
            marker=dict(id=event['id'],source_id=source,thread_id=event.get('thread_id'),
                refkind=event.get('refkind'),rank=cause.get('rank',1),label=cause['root_cause'])
            if marker not in view.setdefault('evidence_events',[]):view['evidence_events'].append(marker)
    return view


def merge_preview_marks(target, source):
    """Carry recorded evidence into a combined window using its own origin."""
    if not source:return
    marks=source.get('evidence_events') or []
    ids={str(mark['id']) for mark in marks}
    offset=(source['start_ns']-target['start_ns'])/1e6
    tracks={(str(t['thread_key']),t['kind']):t for t in target.get('tracks') or []}
    located=set()
    for original in source.get('tracks') or []:
        events=[event for event in original.get('events') or [] if str(event['id']) in ids]
        if not events:continue
        key=(str(original['thread_key']),original['kind'])
        if key not in tracks:
            tracks[key]=dict(original,events=[])
            target.setdefault('tracks',[]).append(tracks[key])
        track=tracks[key]
        for original_event in events:
            event=deepcopy(original_event)
            event['start_ms']+=offset;event['end_ms']+=offset
            matches=[saved for saved in track['events'] if saved['id']==event['id'] and
                     abs(saved['start_ms']-event['start_ms'])<1e-6 and
                     abs(saved['end_ms']-event['end_ms'])<1e-6]
            if not matches:track['events'].append(event)
            located.add(str(event['id']))
    for original in marks:
        if str(original['id']) not in located:continue
        mark=deepcopy(original)
        for span in mark.get('ranges') or []:
            span['start_ms']+=offset;span['end_ms']+=offset
        if mark not in target.setdefault('evidence_events',[]):target['evidence_events'].append(mark)
    relations={str(edge.get('id')) for edge in target.get('relations') or []}
    for identity in source.get('evidence_relations') or []:
        if str(identity) in relations and identity not in target.setdefault('evidence_relations',[]):
            target['evidence_relations'].append(identity)
    target['event_count']=sum(len(t.get('events') or []) for t in target.get('tracks') or [])


def preview_window(facts):
    if not isinstance(facts,dict) or facts.get('schema')!='native-frame-preview-facts/1':
        return facts
    start=facts['start_ns'];end=facts['end_ns']
    tracks=[]
    for row in facts['tracks']:
        track=dict(row);events=[]
        for item in row['events']:
            event={key:value for key,value in item.items()
                   if key not in ('start_ns','end_ns','duration_ns')}
            event.update(start_ms=(item['start_ns']-start)/1e6,
                         end_ms=(item['end_ns']-start)/1e6,
                         duration_ms=None if item['duration_ns'] is None else item['duration_ns']/1e6)
            if row['kind']=='state':event['name']=event['name'].capitalize()
            events.append(event)
        track['events']=events;tracks.append(track)
    relations=[]
    for row in facts.get('relations') or []:
        relation={key:value for key,value in row.items() if key not in ('source_ns','target_ns')}
        relation.update(label='sched_wakeup：观测到的唤醒',
                        source_ms=(row['source_ns']-start)/1e6,target_ms=(row['target_ns']-start)/1e6)
        relations.append(relation)
    raw=facts.get('context_kind')=='requested_window_raw_facts'
    return dict(facts,schema='native-frame-trace-window/1',schema_version='1.0',
        title='所选原始 Trace 区间' if raw else '完整一帧',
        source_kind='fence_window_cohort' if raw else 'vnext_frame_facts',duration_ms=(end-start)/1e6,
        tracks=tracks,relations=relations,
        missing_tracks=[kind for kind in ('slice','state') if not any(t['kind']==kind for t in tracks)])


def project_previews(value):
    """Copy only result envelopes that own a preview, leaving facts untouched."""
    if isinstance(value,list):return [project_previews(row) for row in value]
    if not isinstance(value,dict):return value
    result=dict(value)
    if 'frame_trace_window' in result:
        result['frame_trace_window']=preview_window(result['frame_trace_window'])
    if 'raw_trace_window' in result:
        result['raw_trace_window']=preview_window(result['raw_trace_window'])
    for field in ('result','findings','validation_findings','windows','window_calculations',
                  'details','frame_components','finding'):
        if field in result:result[field]=project_previews(result[field])
    return result
