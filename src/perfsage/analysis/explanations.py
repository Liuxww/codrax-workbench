"""Saved-result labels and presentation only; analysis decisions belong to C++."""

import re

FUNCTION_RULES=tuple((key,title,re.compile(pattern),state,source)
    for key,title,pattern,state,source in FUNCTION_RULES)



def is_unresolved_placeholder(title):
    return title in {'原因未明确','原因未明','根因未明确','原因待确认',
                    '长帧原因待确认','帧间隔原因待确认','Fence关联帧原因待确认'}



def append_explanations(existing,causes, *, preserve_primary=True,context=None):
    """Preserve concrete primary causes; omit unknown placeholders when explained."""
    from .lock_owners import classify_java_lock_cause, split_java_lock_cause
    from .impact import prioritize_conclusions
    from .conclusion_merge import merge_conclusions,identify_conclusions
    existing=identify_conclusions(existing,context,normalize=False)
    causes=identify_conclusions(causes,context,normalize=False)
    output=[group for index,item in enumerate(existing)
                     for group in ([classify_java_lock_cause(item)] if preserve_primary and index==0
                                   else split_java_lock_cause(item))]
    for cause in [group for cause in prioritize_conclusions(causes,preserve_primary=False)
                  for group in split_java_lock_cause(cause)]:
        output.append(dict(cause,rank=len(output)+1))
    output=merge_conclusions(output,context)
    output=[classify_java_lock_cause(item) for item in output]
    output=prioritize_conclusions(output, preserve_primary=bool(existing) and preserve_primary)
    concrete=[item for item in output if item.get('root_cause') and
              not is_unresolved_placeholder(item['root_cause']) and
              item.get('status') not in ('insufficient','candidate','unavailable')]
    if concrete and any(is_unresolved_placeholder(item.get('root_cause')) for item in output):
        output=[item for item in output if not is_unresolved_placeholder(item.get('root_cause'))]
        output=[dict(item,rank=index+1) for index,item in enumerate(output)]
    return output



def mark_explanations(chart,start,end,causes):
    """Semantic events belong on independent tracks; only B/E marks touch stacks."""
    from .network import add_network_tracks
    chart=add_network_tracks(chart,start,end,causes)
    if chart is None:return None
    for cause in causes:
        for marker in cause.get('trace_markers') or []:
            a,b=max(start,marker['start_ns']),min(end,marker['end_ns'])
            if b<=a:continue
            tid=str(marker.get('thread_id') or cause.get('thread_id') or '')
            if not tid:continue
            if marker.get('marker_type')=='state':
                # Mark real scheduler blocks, never invent a function slice.
                for track in chart.get('tracks') or []:
                    if track.get('kind')!='state' or str(track.get('thread_key'))!=tid:continue
                    for event in track.get('events') or []:
                        if str(event.get('name') or '').lower()!=marker['name'].lower():continue
                        if min(start+float(event.get('end_ms') or 0)*1e6,b)<=max(start+float(event.get('start_ms') or 0)*1e6,a):continue
                        if not any(mark['id']==event['id'] for mark in chart.get('evidence_events') or []):
                            chart.setdefault('evidence_events',[]).append(dict(id=event['id'],rank=cause.get('rank'),label=cause['root_cause']))
                continue
            track=next((r for r in chart.get('tracks') or [] if r.get('kind')=='slice' and r.get('thread_key')==tid),None)
            if track is None:
                track=dict(thread_key=tid,thread_name=tid,kind='slice',events=[])
                chart.setdefault('tracks',[]).append(track)
            matches=[event for event in track['events'] if str(event.get('name') or '').replace('H:','',1)==marker['name'].replace('H:','',1)
                and min(start+float(event.get('end_ms') or 0)*1e6,b)>max(start+float(event.get('start_ms') or 0)*1e6,a)]
            if not matches:
                event=dict(id='explanation-function:%s:%s:%s:%s'%(tid,marker['name'],a,b),name=marker['name'],
                    start_ms=(a-start)/1e6,end_ms=(b-start)/1e6,depth=0,
                    clipped=a!=marker['start_ns'] or b!=marker['end_ns'])
                track['events'].append(event);matches=[event]
            for event in matches:
                if not any(mark['id']==event['id'] for mark in chart.get('evidence_events') or []):
                    chart.setdefault('evidence_events',[]).append(dict(id=event['id'],rank=cause.get('rank'),label=cause['root_cause']))
        for track in cause.get('semantic_tracks') or []:
            key='explanation:'+track['key']
            target=next((r for r in chart.get('tracks') or [] if r.get('thread_key')==key),None)
            if target is None:
                target=dict(thread_key=key,thread_name=track['name'],kind='slice',events=[])
                chart.setdefault('tracks',[]).append(target)
            for row in track['events']:
                a,b=max(start,row['start_ns']),min(end,row['end_ns'])
                if b<=a:continue
                identity='%s:%s:%s:%s'%(key,row['name'],a,b)
                if any(event['id']==identity for event in target['events']):continue
                target['events'].append(dict(id=identity,name=row['name'],start_ms=(a-start)/1e6,
                    end_ms=(b-start)/1e6,depth=0,clipped=a!=row['start_ns'] or b!=row['end_ns']))
                chart.setdefault('evidence_events',[]).append(dict(id=identity,rank=cause.get('rank'),label=cause['root_cause']))
    return chart
