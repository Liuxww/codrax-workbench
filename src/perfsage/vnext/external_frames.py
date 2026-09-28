"""Resolve provider/external frame numbers against PerfSage-owned Trace facts."""
import re


DO_FRAME=re.compile(r'^Choreographer#doFrame\s+(\d+)\s*$')
FRAME_TIMELINE=re.compile(r'^frameTimelineInfo\(frameNumber=(\d+),\s*vsyncId=(\d+)',re.I)


def _requested(record,location):
    scope=record.get('scope') or {}
    kind=str(location.get('frame_id_kind') or scope.get('frame_id_kind') or '').strip().lower()
    choices=(('vsync_id',('vsync_id','do_frame_vsync_id','frame_vsync_id')),
             ('frame_number',('frame_number',)),('external_frame_id',('frame_id','external_frame_id')))
    if kind:
        keys=dict(choices).get(kind,(kind,))
        for key in keys:
            value=location.get(key,scope.get(key))
            if value not in (None,''):return kind,str(value)
    for candidate,keys in choices:
        for key in keys:
            value=location.get(key,scope.get(key))
            if value not in (None,''):return candidate,str(value)
    return None,None


def _index(raw):
    output={'vsync_id':{},'frame_number':{},'external_frame_id':{}}
    for tid,rows in (raw.get('functions') or {}).items():
        for row in rows:
            do_frame=DO_FRAME.match(row.get('name',''))
            if do_frame:
                item=(int(tid),int(row['start_ns']),int(row['end_ns']),'do_frame')
                output['vsync_id'].setdefault(do_frame.group(1),[]).append(item)
                output['external_frame_id'].setdefault(do_frame.group(1),[]).append(item)
            timeline=FRAME_TIMELINE.match(row.get('name',''))
            if timeline:
                item=(int(tid),int(row['start_ns']),int(row['end_ns']),'frame_timeline')
                output['frame_number'].setdefault(timeline.group(1),[]).append(item)
                output['vsync_id'].setdefault(timeline.group(2),[]).append(item)
                output['external_frame_id'].setdefault(timeline.group(1),[]).append(item)
    return output


def resolve(records,parsed):
    """Best-effort resolution; unresolved labels stay visible and never abort a run."""
    audits=[]
    for source,raw,_ in parsed:
        if raw is None:continue
        source_path=__import__('pathlib').Path(source['path'])
        names={str(source['source_id']),str(source_path),str(source_path.resolve()),
               source_path.name,source_path.stem}
        frames=_index(raw)
        for record in records:
            if record.get('side')!=source.get('side'):continue
            for location in record.get('locations',[]):
                if str(location.get('trace_id')) not in names:continue
                if location.get('start') is not None and location.get('end') is not None:continue
                kind,value=_requested(record,location);matches=frames.get(kind,{}).get(value,[]) if kind else []
                scope=record.get('scope') or {}
                hint_us=location.get('provider_frame_start_time_us',scope.get('provider_frame_start_time_us'))
                hint_ns=int(round(float(hint_us)*1000)) if hint_us is not None else None
                hint_tid=location.get('provider_thread_id',scope.get('provider_thread_id'))
                if matches and hint_ns is not None:
                    matches=sorted(matches,key=lambda row:(abs(row[1]-hint_ns),
                        row[0]!=int(hint_tid) if hint_tid is not None else False,row[1],row[0]))
                elif matches:
                    matches=sorted(matches,key=lambda row:(row[1],row[0]))
                # Missing/-1 frame numbers and platform-specific external IDs
                # cannot always be joined by identity.  Provider and Trace
                # frame timestamps use different conventions, so use the
                # agreed bounded fallback: nearest application frame within
                # one second, preferring the declared thread.
                fallback=False
                if not matches and hint_ns is not None:
                    candidates=[];seen=set()
                    for values in frames.values():
                        for entries in values.values():
                            for item in entries:
                                identity=item[:3]
                                if identity not in seen:seen.add(identity);candidates.append(item)
                    if hint_tid is not None:
                        same_thread=[row for row in candidates if row[0]==int(hint_tid)]
                        if same_thread:candidates=same_thread
                    candidates.sort(key=lambda row:(abs(row[1]-hint_ns),row[1],row[0]))
                    if candidates and abs(candidates[0][1]-hint_ns)<=1_000_000_000:
                        matches=[candidates[0]];fallback=True
                if not matches:
                    audits.append(dict(metric_id=record.get('metric_id'),trace_id=location.get('trace_id'),
                        frame_id_kind=kind,frame_id=value,status='unresolved'))
                    continue
                tid,start,end,phase=matches[0]
                location.update(start=start,end=end,unit='ns',thread_id=tid,phase=phase,
                                resolved_by=('provider_time_nearest_within_1s' if fallback
                                             else 'perfsage_trace_frame_index'))
                audits.append(dict(metric_id=record.get('metric_id'),trace_id=location.get('trace_id'),
                    frame_id_kind=kind,frame_id=value,status='resolved',match_count=len(matches)))
    return audits
