"""Mutually-exclusive jank detectors for vNext Trace analysis.

One run has exactly one authoritative jank definition.  Detectors never merge
their counts: choosing a mode replaces every other jank source while leaving
unrelated metric kinds (for example startup) untouched.
"""
import math
import re
from bisect import bisect_right
from collections import defaultdict
from statistics import median

from .contracts import stable_id, validate_metric
from ..trace_markers import is_non_stack_marker
from ..aosp_frame_identity import application_frame_thread, DO_FRAME as AOSP_FRAME


JANK_MODES=('jank_event_sync','trace_marker','frame_duration','frame_interval','present_fence','external')
JANK_DETECTION_VERSION='jank-detection/11-radar-event-authority'
EXCLUDED_JANK_THREAD_NAMES=frozenset({'android.anim'})
DO_FRAME=re.compile(r'^Choreographer#doFrame\s+(\d+)\s*$')
HM_APP_FRAME=re.compile(r'^(?:H:)?OnVsyncEvent\s+now:(\d+)\b',re.I)
HM_RECEIVE_VSYNC=re.compile(r'^(?:H:)?ReceiveVsync\b.*?\bnow:(\d+)\b.*?\bvsyncId:(\d+)\b',re.I)
HM_TRANSACTION=re.compile(r'^(?:H:)?MarshRSTransactionData\b.*?\btransactionFlag:\[(\d+),(\d+)\].*?\btimestamp:(\d+)\b',re.I)
HM_RS_COMMAND=re.compile(r'^(?:H:)?RSMainThread::ProcessCommand(?:Uni)?\b',re.I)
HM_RS_COMPOSITION=re.compile(r'^(?:H:)?RSMainThread::DoComposition\b',re.I)
HM_TRANSACTION_FLAG=re.compile(r'\[(\d+),(\d+)\]')
PRESENT_WAIT=re.compile(r'^H:Waiting for PresentFence_(\d+)\s+(\d+)(?:\|.*)?$')
FRAME_TIMELINE=re.compile(r'^frameTimelineInfo\(frameNumber=(\d+),\s*vsyncId=(\d+)',re.I)
FIELD=re.compile(r'([A-Za-z_][A-Za-z0-9_]*)=([^,\s]+)')
JANK_EVENT=re.compile(r'^jank_event_sync:\s*(.*)$',re.I)
HM_JANK_EVENT=re.compile(r'^(?:H:)?JANK_FRAME_UNFILTERED:\s*(.*)$')
HM_JANK_FIELD=re.compile(r'(skipppedFrameTime|filterType|windowName|vsyncTime|timestamp|pageName)\s*=\s*([^,]+)')


def _harmony_radar(raw,source,diagnostics):
    """Reported Harmony jank, associated only through observed ReceiveVsync ancestry."""
    output=[];seen={};pages=defaultdict(int)
    diagnostics.update(harmony_matched_markers=0,harmony_invalid_fields=0,
        harmony_below_threshold=0,harmony_unassociated_markers=0,harmony_qualifying_frames=0)
    for tid,rows in (raw.get('functions') or {}).items():
        by_id={row['id']:row for row in rows if row.get('id') is not None}
        for row in rows:
            match=HM_JANK_EVENT.match(str(row.get('name') or ''))
            if not match:continue
            diagnostics['harmony_matched_markers']+=1
            fields=dict(HM_JANK_FIELD.findall(match.group(1)))
            duration=re.fullmatch(r'\s*(\d+(?:\.\d+)?)\s*\(ms\)\s*',fields.get('skipppedFrameTime',''))
            filter_type=fields.get('filterType','').strip()
            if duration is None or not re.fullmatch(r'\d+',filter_type):
                diagnostics['harmony_invalid_fields']+=1;continue
            skipped=float(duration.group(1))
            if int(filter_type)!=0 or skipped<=100:
                diagnostics['harmony_below_threshold']+=1;continue
            parent=row;visited=set();frame=None
            while parent.get('parent_id') is not None:
                identity=parent['parent_id']
                if identity in visited:break
                visited.add(identity);parent=by_id.get(identity)
                if parent is None:break
                received=HM_RECEIVE_VSYNC.match(str(parent.get('name') or ''))
                if received and parent.get('marker_complete',True) and parent['start_ns']<=row['start_ns']<parent['end_ns']:
                    frame=parent;break
            if frame is None:
                diagnostics['harmony_unassociated_markers']+=1;continue
            received=HM_RECEIVE_VSYNC.match(frame['name'])
            page=fields.get('pageName','').strip() or None
            identity=(int(tid),frame.get('id'),frame['start_ns'],frame['end_ns'])
            event=dict(name=row['name'],start_ns=int(row['start_ns']),end_ns=int(row['end_ns']),
                skipped_frame_time_ms=skipped,page_name=page,window_name=fields.get('windowName','').strip())
            for key in ('vsyncTime','timestamp'):
                value=re.fullmatch(r'\s*(\d+)\s*\(ns\)\s*',fields.get(key,''))
                if value:event[key+'_ns']=int(value.group(1))
            if identity in seen:
                seen[identity]['scope']['radar_events'].append(event)
                continue
            scope=dict(detector='jank_event_sync',platform='openharmony',vsync_id=int(received.group(2)),
                app_vsync_timestamp_ns=int(received.group(1)),page_name=page,
                window_name=event['window_name'],skipped_frame_time_ms=skipped,filter_type=0,
                frame_association='receive_vsync_ancestor',analysis_window_basis='receive_vsync_interval',
                radar_events=[event])
            record=_record(source,stable_id('harmony-radar',[source['source_id'],identity]),
                'jank_event_sync',_location(source['source_id'],tid,frame['start_ns'],frame['end_ns'],
                'application_frame_production'),scope,'one_reported_receive_vsync_frame; severity_is_not_frame_count',
                authority='trace_marker',duration_ns=int(frame['end_ns'])-int(frame['start_ns']))
            record['definition_revision']='harmony-radar/filter-zero-skipped-gt100/1'
            seen[identity]=record;output.append(record)
            pages[page or '页面未提供']+=1
    diagnostics['harmony_qualifying_frames']=len(output)
    diagnostics['harmony_page_counts']=dict(pages)
    return output


def excluded_jank_thread(name):
    return isinstance(name,str) and name.strip().casefold() in EXCLUDED_JANK_THREAD_NAMES


def validate_config(value):
    value=dict(value or {})
    mode=str(value.get('mode') or 'external').strip()
    if mode not in JANK_MODES:
        raise ValueError('jank_detection.mode must be one of '+', '.join(JANK_MODES))
    value['mode']=mode
    if mode=='jank_event_sync':
        threshold=value.get('jank_frames_gt',6)
        if isinstance(threshold,bool) or not isinstance(threshold,int) or threshold<0:
            raise ValueError('jank_detection.jank_frames_gt must be a nonnegative integer')
        period=value.get('jank_frame_period_ms',16)
        if (isinstance(period,bool) or not isinstance(period,(int,float)) or
                not math.isfinite(period) or period<=0):
            raise ValueError('jank_detection.jank_frame_period_ms must be a positive finite number')
        value.update(jank_frames_gt=threshold,jank_frame_period_ms=period)
    if mode=='trace_marker':
        marker=dict(value.get('marker') or {})
        name=marker.get('name')
        if not isinstance(name,str) or not name.strip():
            raise ValueError('jank_detection.marker.name: required for trace_marker')
        marker['name']=name.strip()
        marker.setdefault('match','exact');marker.setdefault('rule','occurrence')
        if marker['match'] not in ('exact','prefix'):
            raise ValueError('jank_detection.marker.match: expected exact or prefix')
        if marker['rule'] not in ('occurrence','positive_field','duration'):
            raise ValueError('jank_detection.marker.rule: expected occurrence, positive_field or duration')
        if marker['rule']=='positive_field':
            field=marker.get('field')
            if not isinstance(field,str) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*',field):
                raise ValueError('jank_detection.marker.field: required field name')
        if marker['rule']=='duration':
            threshold=marker.get('threshold_ms')
            if (isinstance(threshold,bool) or not isinstance(threshold,(int,float)) or
                    not math.isfinite(threshold) or threshold<=0):
                raise ValueError('jank_detection.marker.threshold_ms: required positive finite number')
        value['marker']=marker
    refresh=value.get('refresh_hz',60.0)
    if isinstance(refresh,bool) or not isinstance(refresh,(int,float)) or not 0<float(refresh)<=1000:
        raise ValueError('jank_detection.refresh_hz must be a positive number')
    value['refresh_hz']=float(refresh)
    for name in ('frame_duration_ms','frame_interval_ms','fence_gap_ms'):
        threshold=value.get(name)
        if threshold is not None:
            if isinstance(threshold,bool) or not isinstance(threshold,(int,float)) or float(threshold)<=0:
                raise ValueError('jank_detection.%s must be a positive number or null' % name)
            value[name]=float(threshold)
    fence_rate=value.get('fence_refresh_hz')
    if fence_rate is not None:
        if isinstance(fence_rate,bool) or not isinstance(fence_rate,(int,float)) or not 0<float(fence_rate)<=1000:
            raise ValueError('jank_detection.fence_refresh_hz must be a positive number or null')
        value['fence_refresh_hz']=float(fence_rate)
    tolerance=value.get('fence_period_tolerance',.20)
    if isinstance(tolerance,bool) or not isinstance(tolerance,(int,float)) or not 0<=float(tolerance)<=.5:
        raise ValueError('jank_detection.fence_period_tolerance must be between 0 and 0.5')
    value['fence_period_tolerance']=float(tolerance)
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


def _harmony_frames(raw):
    """Identify application callbacks and retain only identity-proven RS links.

    A VSync callback is an application-frame attempt even when it sends no
    drawing transaction.  A matching transaction flag proves RS consumed that
    submission; it does not prove that its pixels reached the display.
    """
    processes=raw.get('thread_process_ids') or {}
    receives={};transactions=defaultdict(list);rs_commands=defaultdict(list)
    rs_compositions=defaultdict(list);frames=[]
    for tid,rows in (raw.get('functions') or {}).items():
        process=processes.get(str(tid))
        for row in rows:
            name=str(row.get('name') or '')
            if HM_RS_COMMAND.match(name):
                for match in HM_TRANSACTION_FLAG.finditer(name):
                    rs_commands[(int(match.group(1)),int(match.group(2)))].append((int(tid),row))
            if HM_RS_COMPOSITION.match(name) and row.get('marker_complete',True):
                rs_compositions[int(tid)].append(row)
            if process is None:continue
            received=HM_RECEIVE_VSYNC.match(name)
            if received:
                receives.setdefault((int(process),int(received.group(1))),int(received.group(2)))
            transaction=HM_TRANSACTION.match(name)
            if transaction and int(transaction.group(1))==int(process):
                timestamp=int(transaction.group(3))
                if timestamp:
                    key=(int(process),timestamp)
                    transactions[key].append(((int(transaction.group(1)),int(transaction.group(2))),row))
            frame=HM_APP_FRAME.match(name)
            if (frame and row.get('marker_complete',True) and
                    int(row['end_ns'])>int(row['start_ns'])):
                frames.append(dict(tid=int(tid),row=row,process_id=int(process),
                                   vsync_timestamp_ns=int(frame.group(1))))
    for frame in frames:
        key=(frame['process_id'],frame['vsync_timestamp_ns'])
        frame['vsync_id']=receives.get(key)
        candidates=[item for item in transactions.get(key,())
                    if int(frame['row']['start_ns'])<=int(item[1]['start_ns'])<=int(frame['row']['end_ns'])]
        if candidates:
            flag,transaction=min(candidates,key=lambda item:int(item[1]['start_ns']))
            frame['transaction_flag']=flag
            frame['transaction_start_ns']=int(transaction['start_ns'])
            commands=[item for item in rs_commands.get(flag,())
                      if int(item[1]['start_ns'])>=int(transaction['start_ns'])]
            if commands:
                rs_tid,command=min(commands,key=lambda item:int(item[1]['start_ns']))
                command_start=int(command['start_ns'])
                frame['rs_command_start_ns']=command_start
                compositions=[row for row in rs_compositions.get(rs_tid,())
                              if int(row['start_ns'])<=command_start<int(row['end_ns'])]
                if compositions:
                    composition=min(compositions,key=lambda row:int(row['end_ns'])-int(row['start_ns']))
                    frame['rs_frame_start_ns']=int(composition['start_ns'])
                    frame['rs_frame_end_ns']=int(composition['end_ns'])
    return frames


def marker_matches(name, marker):
    name=str(name or '')
    return name==marker['name'] if marker['match']=='exact' else name.startswith(marker['name'])


def _event_frame(row,by_id,frames):
    """Prefer observed ancestry; otherwise require one containing same-thread frame."""
    current=row;seen=set()
    while current.get('parent_id') is not None:
        parent_id=current['parent_id']
        if parent_id in seen:break
        seen.add(parent_id);current=by_id.get(parent_id)
        if current is None:break
        if (AOSP_FRAME.match(current.get('name','')) and not is_non_stack_marker(current) and current.get('marker_complete',True)
                and current['start_ns']<=row['start_ns']<current['end_ns']):
            return current,'do_frame_ancestor'
    candidates=[frame for frame in frames if frame['start_ns']<=row['start_ns']<frame['end_ns']]
    return (candidates[0],'unique_same_thread_containing_do_frame') if len(candidates)==1 else (None,None)


def _event_sync(raw,source,config,diagnostics=None):
    """Reported severity selects a frame; all downstream evidence queries stay shared."""
    details={} if diagnostics is None else diagnostics
    details.update(matched_markers=0,invalid_fields=0,below_threshold=0,
                   unassociated_markers=0,qualifying_markers=0)
    output=[];seen=set();period=config['jank_frame_period_ms'];threshold=config['jank_frames_gt']
    revision=stable_id('event-sync-rule',dict(jank_frames_gt=threshold,jank_frame_period_ms=period,
                                           detector_version=JANK_DETECTION_VERSION))
    for tid,rows in raw.get('functions',{}).items():
        names=raw.get('thread_names') or {}
        if excluded_jank_thread(names.get(str(tid),names.get(int(tid)))):continue
        by_id={item.get('id'):item for item in rows if item.get('id') is not None}
        frames=[item for item in rows if AOSP_FRAME.match(item.get('name','')) and not is_non_stack_marker(item) and
                item.get('marker_complete',True) and item['end_ns']>item['start_ns']]
        for row in rows:
            match=JANK_EVENT.match(row.get('name',''))
            if not match or is_non_stack_marker(row):continue
            details['matched_markers']+=1
            fields=dict(FIELD.findall(match.group(1)))
            raw_count=fields.get('jank_frames','')
            if not re.fullmatch(r'\d+',raw_count):
                details['invalid_fields']+=1;continue
            count=int(raw_count)
            if count<=threshold:
                details['below_threshold']+=1;continue
            frame,association=_event_frame(row,by_id,frames)
            if frame is None:
                details['unassociated_markers']+=1;continue
            vsync_id=int(AOSP_FRAME.match(frame['name']).group(1))
            end=int(frame['end_ns']);window_ns=max(1,int(round(count*period*1_000_000)))
            start=end-window_ns
            identity=(int(tid),frame.get('id'),frame['start_ns'],end,vsync_id)
            if identity in seen:continue
            seen.add(identity)
            scope=dict(detector='jank_event_sync',platform='aosp',appid=fields.get('appid'),
                do_frame_vsync_id=vsync_id,declared_jank_frames=count,jank_frames_gt=threshold,
                jank_frame_period_ms=period,frame_association=association,
                analysis_window_basis='severity_fixed_periods_ending_at_do_frame_end',
                severity_window_ns=window_ns,do_frame_start_ns=int(frame['start_ns']),do_frame_end_ns=end,
                marker_start_ns=int(row['start_ns']),marker_end_ns=int(row['end_ns']))
            record=_record(source,stable_id('jank-event-sync',[source['source_id'],identity,count,revision]),
                'jank_event_sync',_location(source['source_id'],tid,start,end,'application_frame_production'),
                scope,'one_detected_frame; declared_jank_frames_is_severity',authority='trace_marker',duration_ns=window_ns)
            record['definition_revision']=revision
            output.append(record);details['qualifying_markers']+=1
    return output


def _trace_marker(raw,source,config,diagnostics=None):
    """Interpret only the marker and rule explicitly declared by the user.

    Field values are severity, not a count of distinct affected frames.
    The marker's Trace interval is used; payload timestamps are not guessed.
    """
    details={} if diagnostics is None else diagnostics
    details.update(matched_markers=0,invalid_fields=0,incomplete_markers=0,
                   qualifying_markers=0)
    marker=config['marker'];output=[];seen=set()
    rule_id=stable_id('marker-rule',marker)
    for tid,rows in raw.get('functions',{}).items():
        if excluded_jank_thread((raw.get('thread_names') or {}).get(str(tid))):continue
        for row in rows:
            if not marker_matches(row.get('name'),marker):continue
            details['matched_markers']+=1
            start=int(row['start_ns']);end=int(row['end_ns'])
            if not row.get('marker_complete',True) or end<=start:
                details['incomplete_markers']+=1
                continue
            severity=None
            if marker['rule']=='positive_field':
                fields=dict(FIELD.findall(row['name']))
                try:severity=float(fields[marker['field']])
                except (KeyError,ValueError,TypeError):
                    details['invalid_fields']+=1
                    continue
                if not math.isfinite(severity):
                    details['invalid_fields']+=1
                    continue
                if severity<=0:continue
            elif marker['rule']=='duration':
                if end-start<=marker['threshold_ms']*1_000_000:continue
            identity=(int(tid),row.get('id'),start,end,row['name'])
            if identity in seen:continue
            seen.add(identity)
            record=_record(source,stable_id('trace-marker',[source['source_id'],identity,rule_id]),
                'trace_marker',_location(source['source_id'],tid,start,end,'user_trace_marker'),
                dict(detector='trace_marker',marker_name=row['name'],marker_rule=dict(marker),
                     severity=severity,analysis_window_basis='marker_interval'),
                'one_qualifying_marker_record; field_value_is_severity',
                authority='user_marker_rule',duration_ns=end-start)
            record['definition_revision']=rule_id
            output.append(record)
            details['qualifying_markers']+=1
    return output


def frame_markers(raw):
    """Observed application frame attempts for display, including normal frames."""
    for tid,rows in (raw.get('functions') or {}).items():
        if not application_frame_thread(raw,tid):continue
        for row in rows:
            if DO_FRAME.match(row.get('name','')) and not is_non_stack_marker(row) and row.get('marker_complete',True):
                yield int(tid),row
    for frame in _harmony_frames(raw):
        yield int(frame['tid']),frame['row']


def _duration(raw,source,config):
    refresh=config['refresh_hz'];period_ns=1_000_000_000/refresh
    threshold_ms=config.get('frame_duration_ms') or 33.3
    threshold_ns=threshold_ms*1_000_000 if config.get('frame_duration_ms') else 33_300_000
    output=[]
    for tid,rows in raw.get('functions',{}).items():
        if not application_frame_thread(raw,tid):continue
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
                dict(detector='frame_duration',platform='aosp',do_frame_vsync_id=vsync_id,threshold_ms=threshold_ms,
                     refresh_hz=refresh,missed_refresh_opportunities=missed,
                     equivalent_refresh_periods=duration/period_ns),
                'one_detected_frame; duration_is_severity',duration_ns=duration,threshold_ns=int(threshold_ns),
                period_ns=period_ns,authority='configured_threshold'))
    for frame in _harmony_frames(raw):
        row=frame['row'];duration=int(row['end_ns'])-int(row['start_ns'])
        if duration<=threshold_ns:continue
        missed=max(1,int(math.ceil(duration/period_ns))-1)
        flag=frame.get('transaction_flag')
        scope=dict(detector='frame_duration',platform='openharmony',
                   app_vsync_timestamp_ns=frame['vsync_timestamp_ns'],
                   vsync_id=frame.get('vsync_id'),threshold_ms=threshold_ms,
                   refresh_hz=refresh,missed_refresh_opportunities=missed,
                   equivalent_refresh_periods=duration/period_ns,
                   rs_association=('transaction_flag_exact' if frame.get('rs_command_start_ns') is not None
                                   else 'transaction_submitted_rs_unconfirmed' if flag else
                                   'no_matching_drawing_transaction'))
        if flag:
            scope['transaction_flag']=list(flag)
            scope['transaction_start_ns']=frame['transaction_start_ns']
        if frame.get('rs_command_start_ns') is not None:
            scope['rs_command_start_ns']=frame['rs_command_start_ns']
        if frame.get('rs_frame_start_ns') is not None:
            scope['rs_frame_start_ns']=frame['rs_frame_start_ns']
            scope['rs_frame_end_ns']=frame['rs_frame_end_ns']
        record_id=stable_id('harmony-frame-duration',[source['source_id'],frame['tid'],
            row['start_ns'],row['end_ns'],frame['vsync_timestamp_ns'],threshold_ms,refresh])
        output.append(_record(source,record_id,'frame_duration',
            _location(source['source_id'],frame['tid'],row['start_ns'],row['end_ns'],
                      'application_frame_production'),scope,
            'one_detected_application_frame; duration_is_severity',duration_ns=duration,
            threshold_ns=int(threshold_ns),period_ns=period_ns,authority='configured_threshold'))
    return output


def _interval(raw,source,config):
    refresh=config['refresh_hz'];period_ns=1_000_000_000/refresh
    threshold_ms=config.get('frame_interval_ms') or 1000/refresh
    threshold_ns=threshold_ms*1_000_000;frames_by_thread=defaultdict(list)
    for tid,rows in raw.get('functions',{}).items():
        if not application_frame_thread(raw,tid):continue
        for row in rows:
            match=FRAME_TIMELINE.match(row.get('name',''))
            if match:
                frames_by_thread[str(tid)].append(dict(tid=int(tid),start_ns=int(row['start_ns']),
                    end_ns=int(row['end_ns']),frame_number=int(match.group(1)),vsync_id=int(match.group(2))))
    for frame in _harmony_frames(raw):
        frames_by_thread[str(frame['tid'])].append(dict(tid=frame['tid'],
            start_ns=int(frame['row']['start_ns']),end_ns=int(frame['row']['end_ns']),
            frame_number=None,vsync_id=frame.get('vsync_id'),platform='openharmony',
            app_vsync_timestamp_ns=frame['vsync_timestamp_ns']))
    output=[]
    pairs=[]
    for frames in frames_by_thread.values():
        frames.sort(key=lambda row:(row['start_ns'],row['frame_number'] or -1))
        pairs.extend(zip(frames,frames[1:]))
    for left,right in pairs:
        gap=right['start_ns']-left['start_ns']
        if gap<=threshold_ns:continue
        missed=max(1,int(math.ceil(gap/period_ns))-1)
        record_id=stable_id('frame-interval',[source['source_id'],left['frame_number'],right['frame_number'],
                                              left['start_ns'],right['start_ns'],threshold_ms,refresh])
        platform=right.get('platform')
        output.append(_record(source,record_id,'frame_interval',
            _location(source['source_id'],right['tid'],left['start_ns'],right['start_ns'],'submitted_frame_interval'),
            dict(detector='frame_interval',previous_frame_number=left['frame_number'],
                 frame_number=right['frame_number'],threshold_ms=threshold_ms,refresh_hz=refresh,
                 missed_refresh_opportunities=missed,equivalent_refresh_periods=gap/period_ns,
                 platform=platform,vsync_id=right.get('vsync_id'),
                 app_vsync_timestamp_ns=right.get('app_vsync_timestamp_ns')),
            'one_detected_frame; interval_is_severity',interval_ns=gap,threshold_ns=int(threshold_ns),
            period_ns=period_ns,authority='configured_threshold'))
    return output


def _present_fence(raw,source,config,diagnostics=None):
    """Find >2 missed display slots from completed present-fence waits.

    A wait end is a return timestamp; only explicit signal events prove completion.
    A unique doFrame ending inside the gap is a temporal candidate only; the
    scope records that limitation rather than pretending to have a buffer link.
    """
    diagnostics={} if diagnostics is None else diagnostics
    diagnostics.update(signal_count=0,continuous_pairs=0,qualifying_gaps=0,
                       associated_frames=0,unattributed_gaps=0,ambiguous_gaps=0)
    signals=defaultdict(list)
    frames=[]
    for tid,rows in raw.get('functions',{}).items():
        for row in rows:
            name=row.get('name','')
            match=PRESENT_WAIT.match(name)
            if match and row.get('marker_complete',True):
                start=int(row['start_ns']);end=int(row['end_ns'])
                if end>start:
                    signals[match.group(1)].append((int(match.group(2)),end,dict(row,
                        thread_id=int(tid),timestamp_semantics='wait_return_upper_bound')))
                    diagnostics['signal_count']+=1
            match=DO_FRAME.match(name)
            if (match and application_frame_thread(raw,tid)
                    and int(row['end_ns'])>int(row['start_ns'])):
                frames.append((int(row['end_ns']),int(row['start_ns']),int(tid),int(match.group(1)),row))
    frames.sort()
    frame_ends=[frame[0] for frame in frames]
    explicit=defaultdict(list)
    for signal in raw.get('present_signals') or []:
        if signal.get('virtual_display') is True or signal.get('fence_kind','present')!='present':continue
        sequence=signal.get('sequence_id')
        if sequence is None:continue
        explicit[str(signal.get('display_id'))].append((int(sequence),int(signal['signal_ns']),dict(signal,
            timestamp_semantics='explicit_fence_signal')))
    # Never mix estimated wait returns with driver-provided signal timestamps.
    for display,items in explicit.items():signals[display]=items
    output=[]
    explicit_rate=config.get('fence_refresh_hz')
    tolerance=float(config.get('fence_period_tolerance',.20))
    for display,items in signals.items():
        items.sort(key=lambda item:item[1])
        # A missing fence ID can be a lost Trace event; it cannot establish a
        # continuous observed present interval.
        gaps=[right[1]-left[1] for left,right in zip(items,items[1:])
              if right[0]==left[0]+1 and right[1]>left[1]]
        diagnostics['continuous_pairs']+=len(gaps)
        if explicit_rate:
            period_ns=1_000_000_000/float(explicit_rate)
            period_source='configured_refresh_hz'
        elif len(gaps)>=4:
            shortest=sorted(gaps)[:max(2,len(gaps)//3)]
            period_ns=float(median(shortest))
            period_source='observed_short_present_intervals'
        elif any(item[2].get('refresh_hz') for item in items):
            period_ns=1_000_000_000/next(item[2]['refresh_hz'] for item in items if item[2].get('refresh_hz'))
            period_source='explicit_signal_refresh_hz'
        else:
            continue
        if period_ns<=0:continue
        for left,right in zip(items,items[1:]):
            if right[0]!=left[0]+1:continue
            gap=right[1]-left[1]
            if gap<=0:continue
            if (left[2].get('refresh_hz') and right[2].get('refresh_hz') and
                    left[2]['refresh_hz']!=right[2]['refresh_hz']):
                diagnostics.setdefault('refresh_switch_pairs',0);diagnostics['refresh_switch_pairs']+=1;continue
            if any(item[2].get('active_range_known') is False for item in (left,right)):
                diagnostics.setdefault('activity_coverage_unproven_pairs',0)
                diagnostics['activity_coverage_unproven_pairs']+=1;continue
            if any(item[2].get('intentional_frame_limit') or item[2].get('idle') for item in (left,right)):
                diagnostics.setdefault('non_anomalous_policy_pairs',0);diagnostics['non_anomalous_policy_pairs']+=1;continue
            local_period=1_000_000_000/right[2]['refresh_hz'] if right[2].get('refresh_hz') else period_ns
            slots=round(gap/local_period)
            if slots<4 or abs(gap/local_period-slots)>tolerance:continue
            diagnostics['qualifying_gaps']+=1
            # One gap is one affected application frame, even if it spans
            # several missed display opportunities.
            candidate_start=bisect_right(frame_ends,left[1])
            candidate_end=bisect_right(frame_ends,right[1])
            if candidate_end==candidate_start:
                diagnostics['unattributed_gaps']+=1
                association='unattributed'
            elif candidate_end-candidate_start!=1:
                diagnostics['ambiguous_gaps']+=1
                association='ambiguous'
            else:association='unique_do_frame_ending_in_present_gap'
            if association=='unique_do_frame_ending_in_present_gap':
                frame_end,frame_start,tid,vsync_id,_=frames[candidate_start]
            else:
                frame_start,frame_end=left[1],right[1]
                tid=right[2].get('thread_id') or left[2].get('thread_id');vsync_id=None
            record_id=stable_id('present-fence-jank',[source['source_id'],display,
                left[0],right[0],tid,vsync_id])
            scope=dict(detector='present_fence',do_frame_vsync_id=vsync_id,
                display_id=display,previous_fence_id=left[0],next_fence_id=right[0],
                previous_fence_signal_ns=left[1],next_fence_signal_ns=right[1],
                present_gap_ns=gap,estimated_period_ns=round(local_period),
                period_source=period_source,missed_refresh_opportunities=slots-1,
                frame_association=association,
                timestamp_semantics=right[2].get('timestamp_semantics'),
                presentation_status=('observed' if right[2].get('timestamp_semantics')=='explicit_fence_signal' else 'candidate'),
                frame_association_quality='temporal_candidate_not_buffer_confirmed')
            location=(_location(source['source_id'],tid,frame_start,frame_end,'do_frame')
                      if association=='unique_do_frame_ending_in_present_gap' else
                      dict(trace_id=source['source_id'],unit='ns',clock_domain='trace-local',start=frame_start,
                           end=frame_end,phase='presentation_gap'))
            output.append(_record(source,record_id,'present_fence',location,scope,
                'one_temporally_associated_application_frame_per_qualifying_present_gap',
                authority=right[2].get('timestamp_semantics'),
                period_ns=round(local_period),gap_ns=gap))
            if association!='unique_do_frame_ending_in_present_gap':
                output[-1].update(count_unit='presentation_intervals',
                    calculation='one_observed_presentation_interval; application_frame_unconfirmed')
                output[-1]['scope']['fence_thread_id']=tid
            if association=='unique_do_frame_ending_in_present_gap':diagnostics['associated_frames']+=1
    return output


def detect(raw,source,config,diagnostics=None):
    """Return jank records from exactly one selected detector."""
    config=validate_config(config);mode=config['mode']
    if mode=='external':return []
    if mode=='jank_event_sync':
        details={} if diagnostics is None else diagnostics
        return _event_sync(raw,source,config,details)+_harmony_radar(raw,source,details)
    if mode=='trace_marker':return _trace_marker(raw,source,config,diagnostics)
    if mode=='frame_duration':return _duration(raw,source,config)
    if mode=='frame_interval':return _interval(raw,source,config)
    if mode=='present_fence':return _present_fence(raw,source,config,diagnostics)
    raise AssertionError('unreachable jank mode: '+mode)
