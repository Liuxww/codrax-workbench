"""Mutually-exclusive jank detectors for vNext Trace analysis.

One run has exactly one authoritative jank definition.  Detectors never merge
their counts: choosing a mode replaces every other jank source while leaving
unrelated metric kinds (for example startup) untouched.
"""
import math
import re

from .contracts import stable_id, validate_metric


JANK_MODES=('jank_event_sync','frame_duration','frame_interval','external')
DO_FRAME=re.compile(r'^Choreographer#doFrame\s+(\d+)\s*$')
JANK_EVENT=re.compile(r'^jank_event_sync:\s*(.*)$',re.I)
FRAME_TIMELINE=re.compile(r'^frameTimelineInfo\(frameNumber=(\d+),\s*vsyncId=(\d+)',re.I)
FIELD=re.compile(r'([A-Za-z_][A-Za-z0-9_]*)=([^,\s]+)')


def validate_config(value):
    value=dict(value or {})
    mode=str(value.get('mode') or 'jank_event_sync').strip()
    if mode not in JANK_MODES:
        raise ValueError('jank_detection.mode must be one of '+', '.join(JANK_MODES))
    value['mode']=mode
    refresh=value.get('refresh_hz',60.0)
    if isinstance(refresh,bool) or not isinstance(refresh,(int,float)) or not 0<float(refresh)<=1000:
        raise ValueError('jank_detection.refresh_hz must be a positive number')
    value['refresh_hz']=float(refresh)
    for name in ('frame_duration_ms','frame_interval_ms'):
        threshold=value.get(name)
        if threshold is not None:
            if isinstance(threshold,bool) or not isinstance(threshold,(int,float)) or float(threshold)<=0:
                raise ValueError('jank_detection.%s must be a positive number or null' % name)
            value[name]=float(threshold)
    return value


def _location(source_id,tid,start,end,phase):
    return dict(trace_id=source_id,unit='ns',clock_domain='trace-local',start=int(start),end=int(end),
                thread_id=int(tid),phase=phase)


def _record(source,record_id,definition,location,scope,calculation,**extra):
    row=dict(source_id=source['source_id'],snapshot_id='trace-derived',side=source['side'],
             record_id=record_id,metric_kind='jank',metric_definition_id=definition,
             definition_revision='1',count=1,count_unit='affected_frames',
             is_anomalous=True,locations=[location],scope=scope,calculation=calculation,
             quality_status='observed',**extra)
    return validate_metric(row)


def _ancestors(rows,row):
    by_id={item['id']:item for item in rows};current=row
    while current.get('parent_id') is not None:
        current=by_id.get(current['parent_id'])
        if current is None:break
        yield current


def _event_sync(raw,source,config):
    refresh=config['refresh_hz'];period_ns=1_000_000_000/refresh
    output=[];seen=set()
    for tid,rows in raw.get('functions',{}).items():
        for row in rows:
            match=JANK_EVENT.match(row.get('name',''))
            if not match:continue
            fields=dict(FIELD.findall(match.group(1)))
            try:count=int(fields.get('jank_frames','0'))
            except ValueError:continue
            if count<=0:continue
            start=int(fields.get('start_ts',row['start_ns']));end=int(fields.get('end_ts',row['end_ns']))
            if end<=start:start,end=int(row['start_ns']),int(row['end_ns'])
            do_frame_row=next((parent for parent in _ancestors(rows,row)
                               if DO_FRAME.match(parent.get('name',''))),None)
            do_frame=DO_FRAME.match(do_frame_row.get('name','')) if do_frame_row else None
            vsync_id=int(do_frame.group(1)) if do_frame else None
            # jank_event_sync start/end describes the detector's aggregation
            # window, not necessarily the affected application's doFrame.
            # Root-cause evidence therefore uses a severity-sized context
            # ending at the enclosing doFrame. This keeps one affected frame
            # while expanding evidence in direct proportion to its severity.
            anchor_end=int(do_frame_row['end_ns']) if do_frame_row else end
            severity_window_ns=max(1,int(round(count*period_ns)))
            analysis_start=anchor_end-severity_window_ns
            analysis_end=anchor_end
            identity=(fields.get('appid'),start,end,count,vsync_id)
            if identity in seen:continue
            seen.add(identity)
            record_id=stable_id('jank-event-sync',[source['source_id'],identity])
            output.append(_record(source,record_id,'jank_event_sync',
                _location(source['source_id'],tid,analysis_start,analysis_end,'application_frame_production'),
                dict(detector='jank_event_sync',appid=fields.get('appid'),do_frame_vsync_id=vsync_id,
                     declared_jank_frames=count,refresh_hz=refresh,
                     analysis_window_basis='severity_refresh_periods_ending_at_do_frame_end',
                     severity_window_ns=severity_window_ns,
                     detector_window_start_ns=start,detector_window_end_ns=end,
                     do_frame_start_ns=(int(do_frame_row['start_ns']) if do_frame_row else None),
                     do_frame_end_ns=(int(do_frame_row['end_ns']) if do_frame_row else None)),
                'one_detected_frame; declared_jank_frames_is_severity',authority='trace_marker'))
    return output


def _duration(raw,source,config):
    refresh=config['refresh_hz'];period_ns=1_000_000_000/refresh
    threshold_ms=config.get('frame_duration_ms') or 1000/refresh
    threshold_ns=threshold_ms*1_000_000;output=[]
    for tid,rows in raw.get('functions',{}).items():
        for row in rows:
            match=DO_FRAME.match(row.get('name',''))
            if not match:continue
            duration=max(0,int(row['end_ns'])-int(row['start_ns']))
            if duration<=threshold_ns:continue
            missed=max(1,int(math.ceil(duration/period_ns))-1)
            vsync_id=int(match.group(1));record_id=stable_id('frame-duration',[
                source['source_id'],tid,row['start_ns'],row['end_ns'],vsync_id,threshold_ms,refresh])
            output.append(_record(source,record_id,'frame_duration',
                _location(source['source_id'],tid,row['start_ns'],row['end_ns'],'do_frame'),
                dict(detector='frame_duration',do_frame_vsync_id=vsync_id,threshold_ms=threshold_ms,
                     refresh_hz=refresh,missed_refresh_opportunities=missed,
                     equivalent_refresh_periods=duration/period_ns),
                'one_detected_frame; duration_is_severity',duration_ns=duration,threshold_ns=int(threshold_ns),
                period_ns=period_ns,authority='configured_threshold'))
    return output


def _interval(raw,source,config):
    refresh=config['refresh_hz'];period_ns=1_000_000_000/refresh
    threshold_ms=config.get('frame_interval_ms') or 1000/refresh
    threshold_ns=threshold_ms*1_000_000;frames=[]
    for tid,rows in raw.get('functions',{}).items():
        for row in rows:
            match=FRAME_TIMELINE.match(row.get('name',''))
            if match:
                frames.append(dict(tid=int(tid),start_ns=int(row['start_ns']),end_ns=int(row['end_ns']),
                                   frame_number=int(match.group(1)),vsync_id=int(match.group(2))))
    frames.sort(key=lambda row:(row['start_ns'],row['tid'],row['frame_number']))
    output=[]
    for left,right in zip(frames,frames[1:]):
        gap=right['start_ns']-left['start_ns']
        if gap<=threshold_ns:continue
        missed=max(1,int(math.ceil(gap/period_ns))-1)
        record_id=stable_id('frame-interval',[source['source_id'],left['frame_number'],right['frame_number'],
                                              left['start_ns'],right['start_ns'],threshold_ms,refresh])
        output.append(_record(source,record_id,'frame_interval',
            _location(source['source_id'],right['tid'],left['start_ns'],right['start_ns'],'submitted_frame_interval'),
            dict(detector='frame_interval',previous_frame_number=left['frame_number'],
                 frame_number=right['frame_number'],threshold_ms=threshold_ms,refresh_hz=refresh,
                 missed_refresh_opportunities=missed,equivalent_refresh_periods=gap/period_ns),
            'one_detected_frame; interval_is_severity',interval_ns=gap,threshold_ns=int(threshold_ns),
            period_ns=period_ns,authority='configured_threshold'))
    return output


def detect(raw,source,config):
    """Return jank records from exactly one selected detector."""
    config=validate_config(config);mode=config['mode']
    if mode=='external':return []
    if mode=='jank_event_sync':return _event_sync(raw,source,config)
    if mode=='frame_duration':return _duration(raw,source,config)
    if mode=='frame_interval':return _interval(raw,source,config)
    raise AssertionError('unreachable jank mode: '+mode)
