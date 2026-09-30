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


JANK_MODES=('jank_event_sync','frame_duration','frame_interval','present_fence','external')
JANK_DETECTION_VERSION='jank-detection/3-harmony-app-frames'
EXCLUDED_JANK_THREAD_NAMES=frozenset({'android.anim'})
DO_FRAME=re.compile(r'^Choreographer#doFrame\s+(\d+)\s*$')
HM_APP_FRAME=re.compile(r'^(?:H:)?OnVsyncEvent\s+now:(\d+)\b',re.I)
HM_RECEIVE_VSYNC=re.compile(r'^(?:H:)?ReceiveVsync\b.*?\bnow:(\d+)\b.*?\bvsyncId:(\d+)\b',re.I)
HM_TRANSACTION=re.compile(r'^(?:H:)?MarshRSTransactionData\b.*?\btransactionFlag:\[(\d+),(\d+)\].*?\btimestamp:(\d+)\b',re.I)
HM_RS_COMMAND=re.compile(r'^(?:H:)?RSMainThread::ProcessCommand(?:Uni)?\b',re.I)
HM_RS_COMPOSITION=re.compile(r'^(?:H:)?RSMainThread::DoComposition\b',re.I)
HM_TRANSACTION_FLAG=re.compile(r'\[(\d+),(\d+)\]')
PRESENT_WAIT=re.compile(r'^H:Waiting for PresentFence_(\d+)\s+(\d+)(?:\|.*)?$')
JANK_EVENT=re.compile(r'^jank_event_sync:\s*(.*)$',re.I)
FRAME_TIMELINE=re.compile(r'^frameTimelineInfo\(frameNumber=(\d+),\s*vsyncId=(\d+)',re.I)
FIELD=re.compile(r'([A-Za-z_][A-Za-z0-9_]*)=([^,\s]+)')


def excluded_jank_thread(name):
    return isinstance(name,str) and name.strip().casefold() in EXCLUDED_JANK_THREAD_NAMES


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
        if excluded_jank_thread((raw.get('thread_names') or {}).get(str(tid))):continue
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

    The wait end is an observation of fence completion, not a buffer identity.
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
                    signals[match.group(1)].append((int(match.group(2)),end,row))
                    diagnostics['signal_count']+=1
            match=DO_FRAME.match(name)
            if (match and not excluded_jank_thread((raw.get('thread_names') or {}).get(str(tid)))
                    and int(row['end_ns'])>int(row['start_ns'])):
                frames.append((int(row['end_ns']),int(row['start_ns']),int(tid),int(match.group(1)),row))
    frames.sort()
    frame_ends=[frame[0] for frame in frames]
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
        else:
            continue
        if period_ns<=0:continue
        for left,right in zip(items,items[1:]):
            if right[0]!=left[0]+1:continue
            gap=right[1]-left[1]
            if gap<=0:continue
            slots=round(gap/period_ns)
            if slots<4 or abs(gap/period_ns-slots)>tolerance:continue
            diagnostics['qualifying_gaps']+=1
            # One gap is one affected application frame, even if it spans
            # several missed display opportunities.
            candidate_start=bisect_right(frame_ends,left[1])
            candidate_end=bisect_right(frame_ends,right[1])
            if candidate_end==candidate_start:
                diagnostics['unattributed_gaps']+=1
                continue
            if candidate_end-candidate_start!=1:
                diagnostics['ambiguous_gaps']+=1
                continue
            frame_end,frame_start,tid,vsync_id,_=frames[candidate_start]
            record_id=stable_id('present-fence-jank',[source['source_id'],display,
                left[0],right[0],tid,vsync_id])
            scope=dict(detector='present_fence',do_frame_vsync_id=vsync_id,
                display_id=display,previous_fence_id=left[0],next_fence_id=right[0],
                previous_fence_signal_ns=left[1],next_fence_signal_ns=right[1],
                present_gap_ns=gap,estimated_period_ns=round(period_ns),
                period_source=period_source,missed_refresh_opportunities=slots-1,
                frame_association='unique_do_frame_ending_in_present_gap',
                frame_association_quality='temporal_candidate_not_buffer_confirmed')
            output.append(_record(source,record_id,'present_fence',
                _location(source['source_id'],tid,frame_start,frame_end,'do_frame'),scope,
                'one_temporally_associated_application_frame_per_qualifying_present_gap',
                authority='completed_present_fence_wait',
                period_ns=round(period_ns),gap_ns=gap))
            diagnostics['associated_frames']+=1
    return output


def detect(raw,source,config,diagnostics=None):
    """Return jank records from exactly one selected detector."""
    config=validate_config(config);mode=config['mode']
    if mode=='external':return []
    if mode=='jank_event_sync':return _event_sync(raw,source,config)
    if mode=='frame_duration':return _duration(raw,source,config)
    if mode=='frame_interval':return _interval(raw,source,config)
    if mode=='present_fence':return _present_fence(raw,source,config,diagnostics)
    raise AssertionError('unreachable jank mode: '+mode)
