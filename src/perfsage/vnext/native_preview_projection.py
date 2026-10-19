"""Report formatting of bounded native facts; no queries or causal decisions."""
from copy import deepcopy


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
    return dict(facts,schema='native-frame-trace-window/1',schema_version='1.0',
        title='完整一帧',source_kind='vnext_frame_facts',duration_ms=(end-start)/1e6,
        tracks=tracks,relations=relations,
        missing_tracks=[kind for kind in ('slice','state') if not any(t['kind']==kind for t in tracks)])


def project_previews(value):
    """Copy only result envelopes that own a preview, leaving facts untouched."""
    if isinstance(value,list):return [project_previews(row) for row in value]
    if not isinstance(value,dict):return value
    result=dict(value)
    if 'frame_trace_window' in result:
        result['frame_trace_window']=preview_window(result['frame_trace_window'])
    for field in ('result','findings','validation_findings','windows','window_calculations',
                  'details','frame_components','finding'):
        if field in result:result[field]=project_previews(result[field])
    return result
