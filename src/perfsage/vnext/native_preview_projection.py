"""Report formatting of bounded native facts; no queries or causal decisions."""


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
