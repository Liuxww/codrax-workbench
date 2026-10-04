"""Excel-driven, Trace-local investigation of fence gaps and startup windows.

These externally supplied windows are *not* jank frames.  They deliberately
remain separate from the frame detector's affected-frame counts and matching.
"""
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from html import escape
from pathlib import Path
import json
import logging
import re
from bisect import bisect_left, bisect_right

from perfsage.trace_pipeline_vnext import query_snapshot
from perfsage.native_trace import CompactTraceIndex
from perfsage.sys_trace import event_time_bounds_ns
from .engine import _configuration, _parse_source
from .experience_impact import classify_experience
from .importer import scan
from .investigation import analyze_observation
from .jank_detection import HM_RECEIVE_VSYNC, PRESENT_WAIT
from .legacy_report_adapter import _hypothesis_title, _marked_frame_trace_window
from .frame_mechanisms import interval_image_work_hypotheses
from .trace_converter import validate_config as validate_conversion
from .window_inputs import acquire_traces, read_windows


LOG = logging.getLogger('perfsage.vnext.windows')
# The resync diagnostic ("Choreographer#doFrame - resynced ...") is not a
# second frame. Require a numeric VSYNC immediately after the doFrame marker.
_DOFRAME = re.compile(r'^\s*(?:Choreographer[#.]doFrame|doFrame)\s+(\d+)\b', re.I)
_HM_FRAME = re.compile(r'^\s*(?:H:)?OnVsyncEvent(?:\s|$)', re.I)
_HM_FRAME_TIME = re.compile(r'\bnow:(\d+)\b', re.I)
_PRESENT = re.compile(r'Waiting for PresentFence', re.I)
_SWAP = re.compile(r'(?:^|[#.: ])(?:egl)?swapBuffers(?:WithDamageKHR)?(?:$|[ (])', re.I)
_POST_AND_WAIT = re.compile(r'postAndWait', re.I)
_RENDER_DRAW = re.compile(r'(?:^|[#.: ])(?:syncAndDrawFrame|drawFrames?)(?:$|[ (])',re.I)
_RENDER_FRAME_ID = re.compile(
    r'(?:^|[#.: ])(?:syncAndDrawFrame|drawFrames?)\s+(\d+)\b',re.I)
_FRAME_BOOKKEEPING = re.compile(
    r'^Choreographer#(?:setMetaDataFps|scheduleVsyncLocked)(?:\s|$)', re.I)
_FRAME_DRAW_WORK = re.compile(
    r'(?:^|[#.: ])(?:traversal|performTraversals|draw|measure|layout|recordView|syncAndDrawFrame)(?:$|[ #(])',
    re.I)


def _overlap(left, right, start, end):
    return max(0, min(right, end) - max(left, start))


def _candidate_frames(raw, start_ns, end_ns, limit=256, frame_platform='all'):
    rows = []
    processes=raw.get('thread_process_ids') or {}
    collect_received=(frame_platform in ('all','harmony') and
                      '_window_received_vsync' not in raw)
    received=raw.get('_window_received_vsync') or {}
    for tid, spans in (raw.get('functions') or {}).items():
        name = (raw.get('thread_names') or {}).get(str(tid), '')
        if name == 'android.anim':
            continue
        for span in spans:
            if collect_received:
                receive=HM_RECEIVE_VSYNC.match(span.get('name') or '')
                pid=processes.get(str(tid))
                if receive and pid is not None:
                    received[(int(pid),receive.group(1))]=receive.group(2)
            # HM's application UI callback wraps the frame work. FlushTask is
            # nested work and UIVsyncTask is a timing summary, not another frame.
            is_aosp=bool(_DOFRAME.search(span.get('name') or ''))
            is_harmony=bool(_HM_FRAME.search(span.get('name') or ''))
            if not ((is_aosp and frame_platform in ('all','aosp')) or
                    (is_harmony and frame_platform in ('all','harmony'))):
                continue
            left, right = int(span['start_ns']), int(span['end_ns'])
            overlap = _overlap(left, right, start_ns, end_ns)
            if overlap:
                harmony_time=_HM_FRAME_TIME.search(span['name']) if is_harmony else None
                rows.append(dict(thread_id=int(tid), thread_name=name, name=span['name'],
                                 start_ns=left, end_ns=right, overlap_ns=overlap,
                                 process_id=span.get('process_id') or processes.get(str(tid)),
                                 platform='android' if is_aosp else 'openharmony',
                                 do_frame_vsync_id=int(_DOFRAME.search(span['name']).group(1))
                                     if is_aosp else None,
                                 frame_id=('now:'+harmony_time.group(1)) if harmony_time else None,
                                 marker_complete=span.get('marker_complete', True)))
    if collect_received:
        raw['_window_received_vsync']=received
    for row in rows:
        if row['platform']!='openharmony' or not row.get('frame_id'):
            continue
        pid=processes.get(str(row['thread_id']))
        if pid is not None:
            resolved=received.get((int(pid),row['frame_id'][4:]))
            if resolved is not None:
                row['frame_id']=resolved
    rows.sort(key=lambda row: (row['start_ns'], row['thread_id']))
    return rows[:limit], len(rows) > limit


def _relevant_frames(raw, start_ns, end_ns, *, lookback_ns, limit=256,frame_platform='all'):
    """Keep preceding completed frames as candidates, without calling them jank."""
    frames, truncated = _candidate_frames(raw, max(0, start_ns-lookback_ns), end_ns,
                                          limit=1_000_000,frame_platform=frame_platform)
    prior = [dict(row, relation='prior', overlap_ns=0)
             for row in frames if row['end_ns']<=start_ns]
    overlapping = [dict(row, relation='overlap',
                        overlap_ns=_overlap(row['start_ns'],row['end_ns'],start_ns,end_ns))
                   for row in frames if row['end_ns']>start_ns]
    # In-window frames remain first priority. Keep the full bounded preceding
    # window so its longest frame cannot disappear behind the latest 12.
    selected = overlapping[:limit]
    remaining = max(0, limit-len(selected))
    selected = prior[-remaining:]+selected
    return selected, truncated or len(overlapping)>limit or len(prior)>remaining


def _fence_markers(raw, start_ns, end_ns):
    catalog=raw.get('_window_fence_catalog')
    if catalog is None:
        catalog=[]
        if raw.get('_compact_index_path') and not raw.get('_compact_hydrated'):
            with CompactTraceIndex(raw['_compact_index_path']) as index:
                offsets={row['name_offset'] for row in index.function_catalog()
                         if _PRESENT.search(row['name'])}
                selected=index.select_functions(offsets) if offsets else []
            catalog=[dict(thread_id=int(span['owner_tid']),name=span['function_name'],
                          start_ns=int(span['start_ns']),end_ns=int(span['end_ns']))
                     for span in selected]
        else:
            catalog=[dict(thread_id=int(tid),name=span['name'],
                          start_ns=int(span['start_ns']),end_ns=int(span['end_ns']))
                     for tid,spans in (raw.get('functions') or {}).items() for span in spans
                     if _PRESENT.search(span.get('name') or '') and span.get('marker_complete',True)]
        catalog.sort(key=lambda row:(row['start_ns'],row['thread_id']))
        raw['_window_fence_catalog']=catalog
    return [row for row in catalog if _overlap(row['start_ns'],row['end_ns'],start_ns,end_ns)][:256]


def _interval_trace_chart(raw, frames, swaps, fence_markers, start_ns, end_ns,
                          lookback_ns, backend, *, threshold_ns=None):
    """Reuse frame Trace tracks for a short-frame cohort, without claiming causality."""
    prior=sorted((frame for frame in frames if frame.get('relation')=='prior'),
                 key=lambda row:row['start_ns'])
    # Preserve two preceding complete frames even for a very narrow window.
    beginning=max(0,int(raw.get('first_ns') or 0),start_ns-lookback_ns)
    # Prefer the main thread that actually drew in the observed interval.
    ranked=Counter(frame['thread_id'] for frame in frames if frame.get('relation')=='overlap')
    if not ranked:
        ranked=Counter(frame['thread_id'] for frame in frames)
    main_tid=ranked.most_common(1)[0][0] if ranked else None
    render_ids=(swaps or {}).get('thread_ids') or []
    render_tid=(next((row['thread_id'] for row in (swaps or {}).get('markers') or []
                      if row['thread_id'] in render_ids),None)
                or next(iter(render_ids),None))
    fence_rank=Counter(row['thread_id'] for row in fence_markers)
    fence_tid=fence_rank.most_common(1)[0][0] if fence_rank else None
    tids=list(dict.fromkeys(tid for tid in (main_tid,render_tid,fence_tid) if tid is not None))
    if not tids:return None
    queries=[dict(thread_id=int(tid),start_time_us=beginning//1000,
                  end_time_us=max(beginning//1000+1,(end_ns+999)//1000),
                  analysis_depth='shallow',investigation_profile='none',
                  include_frame_trace=True,frame_start_ns=beginning,frame_end_ns=end_ns)
             for tid in tids]
    facts=query_snapshot(raw,queries,backend)
    tracks=[];truncated=False
    for tid,fact in zip(tids,facts):
        chart=fact.get('frame_trace_window') or {}
        tracks.extend(track for track in chart.get('tracks') or []
                      if track.get('thread_key')==str(tid))
        truncated|=bool(chart.get('truncated'))
    if not tracks:return None
    boundary=(start_ns-beginning)/1e6
    duration=(end_ns-beginning)/1e6
    evidence_events=[]
    threshold_ns=threshold_ns if threshold_ns is not None else 2*int(round(1e9/60))
    # Compare completed presents in their own thread/display stream. Keep
    # the previous fence even when it is outside the visible chart.
    _fence_markers(raw,max(0,start_ns-lookback_ns),end_ns)
    fence_groups=defaultdict(list)
    for marker in raw.get('_window_fence_catalog') or []:
        if marker['thread_id']!=fence_tid:continue
        match=PRESENT_WAIT.match(marker['name'])
        fence_groups[match.group(1) if match else None].append(
            dict(marker,fence_id=int(match.group(2)) if match else None))
    long_fences={}
    for markers in fence_groups.values():
        ordered=sorted(markers,key=lambda item:item['end_ns'])
        for previous,current in zip(ordered,ordered[1:]):
            if current['fence_id'] is not None and current['fence_id']!=previous['fence_id']+1:continue
            gap_ns=current['end_ns']-previous['end_ns']
            if gap_ns<=threshold_ns or not _overlap(current['start_ns'],current['end_ns'],beginning,end_ns):continue
            key=(current['name'],max(beginning,current['start_ns'])-beginning,
                 min(end_ns,current['end_ns'])-beginning)
            long_fences[key]=gap_ns
    highlights=((main_tid,_DOFRAME,'应用绘帧'),
                (render_tid,_SWAP,'Buffer 提交'),
                (fence_tid,_PRESENT,'PresentFence 等待'))
    for tid,pattern,label in highlights:
        if tid is None:continue
        found=0
        for track in tracks:
            if track['thread_key']!=str(tid) or track['kind']!='slice':continue
            for event in track['events']:
                if not pattern.search(event['name']):continue
                if event['end_ms']<=boundary and label!='PresentFence 等待':continue
                event_label=label
                if label=='PresentFence 等待':
                    key=(event['name'],round(event['start_ms']*1e6),round(event['end_ms']*1e6))
                    gap_ns=long_fences.get(key)
                    if gap_ns is None:continue
                    event_label='PresentFence 间隔超过2帧（%.2f ms）' % (gap_ns/1e6)
                evidence_events.append(dict(id=event['id'],label=event_label,rank=1))
                found+=1
                if found>=4 and label!='PresentFence 等待':break
            if found>=4 and label!='PresentFence 等待':break
    return dict(source_kind='fence_window_cohort',title='区间及前序关键线程时序',
        duration_ms=duration,main_thread_key=str(main_tid or tids[0]),tracks=tracks,
        focus=dict(start_ms=boundary,end_ms=duration),
        evidence_events=evidence_events,evidence_cause='区间关键事件',
        interval_regions=[dict(label='前序区间',start_ms=0,end_ms=boundary),
                          dict(label='观测区间',start_ms=boundary,end_ms=duration)],
        truncated=truncated)


def _renderthread_swaps(raw, start_ns, end_ns, application_thread_ids=(),
                        application_frames=()):
    """Find submissions inside same-process RenderThread frames with matching IDs.

    eglSwapBuffers means a buffer was submitted, not that a display fence
    actually presented it. The frame-emitting thread and RenderThread must
    have the same observed process identity; names alone do not prove ownership.
    """
    names=raw.get('thread_names') or {}
    render_ids={str(tid) for tid,name in names.items() if 'renderthread' in name.lower()}
    if not render_ids:
        return dict(status='no_render_thread',markers=[],thread_ids=[],
                    attribution='no_same_process_render_thread',
                    attribution_reason='no_render_thread_marker_in_trace')
    process_ids=raw.get('thread_process_ids') or {}
    owners={str(tid) for tid in application_thread_ids}
    frame_rows=list(application_frames)
    resolved=[(str(frame['thread_id']),frame.get('process_id') or
               process_ids.get(str(frame['thread_id']))) for frame in frame_rows]
    resolved.extend((tid,process_ids.get(tid)) for tid in owners
                    if not any(frame_tid==tid for frame_tid,_ in resolved))
    processes={int(pid) for _,pid in resolved if pid}
    if not owners or len(processes)!=1 or any(not pid for _,pid in resolved):
        reason=('no_application_frame' if not owners else
                'main_thread_pid_missing' if any(not pid for _,pid in resolved)
                else 'multiple_application_processes')
        return dict(status='application_identity_unresolved',markers=[],thread_ids=[],
                    attribution='application_identity_unresolved',marker_available=False,
                    attribution_reason=reason,
                    missing_owner_tids=sorted({int(tid) for tid,pid in resolved if not pid}))
    application_pid=next(iter(processes))
    catalog=raw.get('_renderthread_swap_catalog')
    if catalog is None:
        all_rows=[];render_frames=[];marker_available=False
        if raw.get('_compact_index_path') and not raw.get('_compact_hydrated'):
            with CompactTraceIndex(raw['_compact_index_path']) as index:
                functions=index.function_catalog()
                offsets={row['name_offset'] for row in functions
                         if _SWAP.search(row['name']) or _RENDER_FRAME_ID.search(row['name'])}
                marker_available=any(_SWAP.search(row['name']) for row in functions)
                selected=index.select_functions(offsets) if offsets else []
            for span in selected:
                if 'renderthread' in names.get(str(span['owner_tid']),'').lower():
                    item=dict(thread_id=int(span['owner_tid']),name=span['function_name'],
                        start_ns=int(span['start_ns']),end_ns=int(span['end_ns']),
                        process_id=process_ids.get(str(span['owner_tid'])))
                    match=_RENDER_FRAME_ID.search(item['name'])
                    if match:render_frames.append(dict(item,frame_id=match.group(1)))
                    elif _SWAP.search(item['name']):all_rows.append(item)
        else:
            marker_available=any(_SWAP.search(span.get('name') or '') for spans in
                (raw.get('functions') or {}).values() for span in spans)
            for tid,name in names.items():
                if 'renderthread' not in name.lower():continue
                for span in (raw.get('functions') or {}).get(tid,[]):
                    match=_RENDER_FRAME_ID.search(span.get('name') or '')
                    if (match or _SWAP.search(span.get('name') or '')) and span.get('marker_complete',True):
                        item=dict(thread_id=int(tid),name=span['name'],
                            start_ns=int(span['start_ns']),end_ns=int(span['end_ns']),
                            process_id=span.get('process_id') or process_ids.get(str(tid)))
                        if match:render_frames.append(dict(item,frame_id=match.group(1)))
                        else:all_rows.append(item)
        all_rows.sort(key=lambda row:(row['start_ns'],row['thread_id']))
        catalog=dict(markers=all_rows,render_frames=render_frames,marker_available=marker_available)
        raw['_renderthread_swap_catalog']=catalog
    render_ids={tid for tid in render_ids if process_ids.get(tid) and
                int(process_ids[tid])==application_pid}
    owned_rows=[row for row in catalog['markers'] if row.get('process_id') and
                int(row['process_id'])==application_pid]
    owned_frames=[row for row in catalog['render_frames'] if row.get('process_id') and
                  int(row['process_id'])==application_pid]
    render_ids.update(str(row['thread_id']) for row in owned_rows)
    render_ids.update(str(row['thread_id']) for row in owned_frames)
    if not render_ids:
        return dict(status='no_matching_render_thread',markers=[],thread_ids=[],
                    application_pid=application_pid,attribution='no_same_process_render_thread',
                    marker_available=False,
                    attribution_reason='no_render_thread_in_application_process')
    rows=[row for row in owned_rows if row['start_ns']<end_ns and row['end_ns']>start_ns]
    association='same_process_window'
    frame_submissions=[]
    window_rows=rows
    if frame_rows and any(frame.get('do_frame_vsync_id') is not None or
                          frame.get('frame_id') is not None for frame in frame_rows):
        association='frame_vsync_id'
        rows=[];seen=set()
        for frame in frame_rows:
            identity=frame.get('do_frame_vsync_id')
            if identity is None:identity=frame.get('frame_id')
            linked=[row for row in owned_frames if identity is not None and
                    row['frame_id']==str(identity) and row['start_ns']>=frame['start_ns']
                    and row['start_ns']<end_ns]
            # Multiple render stages with the same ID are retained; submission
            # markers must be contained in a matched stage on that same TID.
            submitted=[marker for marker in owned_rows if any(
                marker['thread_id']==render['thread_id'] and
                render['start_ns']<=marker['start_ns'] and marker['end_ns']<=render['end_ns']
                for render in linked)]
            for marker in submitted:
                key=(marker['thread_id'],marker['start_ns'],marker['end_ns'],marker['name'])
                if key not in seen:
                    seen.add(key);rows.append(dict(marker,frame_id=str(identity)))
            frame_submissions.append(dict(frame_id=str(identity) if identity is not None else None,
                thread_id=frame['thread_id'],start_ns=frame['start_ns'],end_ns=frame['end_ns'],
                status=('frame_id_missing' if identity is None else
                        'submitted' if submitted else 'no_buffer_submission_observed' if linked
                        else 'render_frame_not_observed'),
                render_frames=linked,submission_count=len(submitted)))
    return dict(status='observed' if rows else 'not_observed',markers=rows,
                window_markers=window_rows,association=association,frame_submissions=frame_submissions,
                frame_id_link_available=bool(owned_frames),
                thread_ids=sorted(int(tid) for tid in render_ids),
                marker_available=bool(owned_rows),application_pid=application_pid,
                application_thread_ids=sorted(int(tid) for tid in owners),attribution='same_process')


def _window_frame_decision(frames,start_ns,end_ns,refresh_hz):
    """Prefer a closed frame-start gap; retain a complete long-frame fallback."""
    period_ns=int(round(1e9/float(refresh_hz or 60)))
    # Discovery may look back 200 ms or more for evidence, but that entire
    # history is not one causal candidate set.  Match the visible chart's
    # bounded context: at most the three immediately preceding frames per
    # thread, plus frames touching the supplied interval.  Otherwise an old
    # unrelated gap can mask the short-frame cohort in the actual window.
    prior_by_thread=defaultdict(list)
    relevant=[]
    for frame in frames:
        if frame.get('relation')=='prior':prior_by_thread[frame['thread_id']].append(frame)
        else:relevant.append(frame)
    for rows in prior_by_thread.values():
        relevant.extend(sorted(rows,key=lambda row:row['start_ns'])[-3:])
    by_thread=defaultdict(list)
    for frame in relevant:by_thread[frame['thread_id']].append(frame)
    threshold_ns=2*period_ns
    intervals=[]
    for thread_frames in by_thread.values():
        ordered=sorted(thread_frames,key=lambda row:(row['start_ns'],row['end_ns']))
        for previous,current in zip(ordered,ordered[1:]):
            gap=current['start_ns']-previous['start_ns']
            if gap>threshold_ns:
                intervals.append(dict(previous=previous,current=current,
                    start_ns=previous['start_ns'],end_ns=current['start_ns'],
                    interval_ns=gap,observation_overlap_ns=_overlap(
                        previous['start_ns'],current['start_ns'],start_ns,end_ns)))
    selected=(max(intervals,key=lambda row:(row['observation_overlap_ns'],
        row['interval_ns'],row['end_ns'])) if intervals else None)
    # A window may contain only one frame, or several overlapping doFrames
    # whose starts stay close even though one frame itself runs for 70 ms.
    # Such a complete frame still has the established per-frame investigation.
    long_spans=[frame for frame in relevant if frame.get('marker_complete',True) and
                frame['end_ns']-frame['start_ns']>threshold_ns]
    span=(max(long_spans,key=lambda row:(row.get('relation')=='overlap',
        row.get('overlap_ns',0),row['end_ns']-row['start_ns'],row['end_ns']))
        if long_spans else None)
    if span:
        duration=span['end_ns']-span['start_ns']
        preceding=[frame for frame in frames if frame['thread_id']==span['thread_id'] and
                   frame.get('marker_complete',True) and frame['end_ns']<=span['start_ns']]
        previous=max(preceding,key=lambda frame:(frame['start_ns'],frame['end_ns'])) if preceding else None
        analysis_start=previous['end_ns'] if previous else span['start_ns']
        return dict(kind='long_frame',basis='frame_duration',representative=span,
                    analysis_interval=dict(start_ns=analysis_start,end_ns=span['end_ns'],
                        interval_ns=span['end_ns']-analysis_start,
                        basis='previous_frame_end_to_current_frame_end' if previous else 'frame_duration'),
                    interval=dict(start_ns=span['start_ns'],end_ns=span['end_ns'],
                                  interval_ns=duration,observation_overlap_ns=span.get('overlap_ns',0)),
                    threshold_ns=threshold_ns,refresh_period_ns=period_ns)
    if selected:
        # Missing frame starts describe a sequence gap, not a slow doFrame.
        # Keep the interval as evidence without investigating a short frame
        # (or the idle time before it) as a single-frame cause.
        return dict(kind='short_frames',representative=None,
                    basis='frame_interval',interval=selected,
                    threshold_ns=threshold_ns,refresh_period_ns=period_ns)
    return dict(kind='short_frames' if frames else 'no_frame',representative=None,
                threshold_ns=threshold_ns,refresh_period_ns=period_ns)


def _window_frame_ids(frames, decision):
    """Report Trace-backed frame identities, never the Excel row number."""
    overlapping=[row for row in frames if row.get('relation')=='overlap']
    representative=(decision or {}).get('representative')
    selected=([representative] if representative and
              representative.get('relation')=='prior' else [])+overlapping
    if not selected and frames:
        selected=[frames[-1]]
    identities=[]
    for frame in selected:
        value=frame.get('do_frame_vsync_id')
        if value is None:
            value=frame.get('frame_id')
        if value is not None and str(value) not in identities:
            identities.append(str(value))
    return identities


def _fence_frame_decision(raw, frames, start_ns, end_ns, lookback_ns, decision):
    """Investigate the nearest preceding frame even when all frames are short.

    Completed waits supply present timestamps. Keep display/thread streams
    separate and, where IDs exist, require consecutive fences. This remains
    a temporal association, rather than a buffer identity match.
    """
    if decision['kind']=='long_frame':return decision
    groups=defaultdict(list)
    gaps=[]
    # Presentation follows drawing. The next fence can lie just beyond a
    # narrow user window even though its long gap intersects that window.
    fence_end_ns=end_ns+2*decision['refresh_period_ns']
    for marker in _fence_markers(raw,max(0,start_ns-lookback_ns),fence_end_ns):
        match=PRESENT_WAIT.match(marker['name'])
        groups[(marker['thread_id'],match.group(1) if match else None)].append(
            dict(marker,fence_id=int(match.group(2)) if match else None))
    for markers in groups.values():
        ordered=sorted(markers,key=lambda item:item['end_ns'])
        fence_starts=sorted(set(marker['start_ns'] for marker in ordered))
        for previous,current in zip(ordered,ordered[1:]):
            if (current['fence_id'] is not None and
                    current['fence_id']!=previous['fence_id']+1):continue
            gaps.append(dict(start_ns=previous['end_ns'],end_ns=current['end_ns'],
                anchor_ns=current['start_ns'],source='present_fence_completions',
                thread_id=current['thread_id'],fence_starts=fence_starts))
        for marker in ordered:
            gaps.append(dict(start_ns=marker['start_ns'],end_ns=marker['end_ns'],
                anchor_ns=marker['start_ns'],source='present_fence_wait',
                thread_id=marker['thread_id'],fence_starts=fence_starts))
    signals=defaultdict(list)
    for signal in raw.get('present_signals') or []:
        signals[(signal.get('thread_id'),signal.get('display_id'))].append(int(signal['signal_ns']))
    for stamps in signals.values():
        for left,right in zip(sorted(set(stamps)),sorted(set(stamps))[1:]):
            gaps.append(dict(start_ns=left,end_ns=right,anchor_ns=right,
                             source='present_fence_signals',fence_starts=sorted(set(stamps))))
    gaps=[dict(gap,duration_ns=gap['end_ns']-gap['start_ns']) for gap in gaps
          if gap['end_ns']-gap['start_ns']>decision['threshold_ns'] and
          _overlap(gap['start_ns'],gap['end_ns'],start_ns,end_ns)]
    for gap in sorted(gaps,key=lambda item:(
            _overlap(item['start_ns'],item['end_ns'],start_ns,end_ns),
            item['duration_ns'],item['end_ns']),reverse=True):
        preceding=[frame for frame in frames if frame.get('marker_complete',True) and
                   frame['end_ns']<=gap['anchor_ns'] and
                   gap['fence_starts'][bisect_left(gap['fence_starts'],frame['end_ns'])]==gap['anchor_ns']]
        if not preceding:continue
        selected=max(preceding,key=lambda frame:(frame['end_ns'],frame['start_ns']))
        # Equal-time frames from distinct application threads are ambiguous.
        if len({frame['thread_id'] for frame in preceding
                if frame['end_ns']==selected['end_ns']})>1:continue
        prior=sorted((frame for frame in preceding if frame['thread_id']==selected['thread_id']
                      and frame['end_ns']<=start_ns),key=lambda frame:frame['start_ns'])[-2:]
        candidates=[selected]+[frame for frame in prior if frame is not selected]
        gap={key:value for key,value in gap.items() if key!='fence_starts'}
        return dict(decision,kind='fence_frame',basis='present_fence_gap',
            representative=selected,present_fence_gap=gap,
            association='next_present_fence_after_application_frame',
            association_status='temporal_default',candidate_frames=candidates,
            interval=dict(start_ns=selected['start_ns'],end_ns=selected['end_ns'],
                          interval_ns=selected['end_ns']-selected['start_ns']))
    return decision


def _largest_submission_gap(swaps,start_ns,end_ns):
    """The longest interval without an observed same-process buffer submission.

    A swap marker is a submission, not a present fence.  This interval is a
    place to investigate, never by itself a claimed display root cause.
    """
    if swaps.get('attribution')!='same_process' or not swaps.get('thread_ids'):
        return None
    points=[start_ns]+sorted(max(start_ns,min(end_ns,int(row['end_ns']))) for row in
        swaps.get('markers') or [] if start_ns<int(row['end_ns'])<end_ns)+[end_ns]
    left,right=max(zip(points,points[1:]),key=lambda pair:pair[1]-pair[0])
    return dict(start_ns=left,end_ns=right,duration_ns=right-left)


def _preceding_unsubmitted_frames(frames,swaps,start_ns,end_ns):
    """Identify complete earlier frames before the first linked submission.

    Prefer application-to-RenderThread frame IDs. This is not a Buffer-ID or
    hardware PresentFence pairing. Unnumbered legacy candidates retain their
    explicitly labelled temporal association.
    """
    if (not swaps or swaps.get('attribution')!='same_process' or
            not swaps.get('thread_ids') or not swaps.get('markers')):
        return None
    observed=sorted((frame for frame in frames if start_ns<=frame['start_ns']<end_ns),
                    key=lambda row:(row['start_ns'],row['thread_id']))
    if len(observed)<2 or len({row['thread_id'] for row in observed})!=1:
        return None
    starts=[frame['start_ns'] for frame in observed]
    submitted=set()
    if swaps.get('association')=='frame_vsync_id':
        submitted_ids={item['frame_id'] for item in swaps.get('frame_submissions') or []
                       if item['status']=='submitted'}
        submitted={index for index,frame in enumerate(observed)
                   if str(frame.get('do_frame_vsync_id') if frame.get('do_frame_vsync_id') is not None
                          else frame.get('frame_id')) in submitted_ids}
    else:
        for marker in swaps['markers']:
            stamp=int(marker['end_ns'])
            index=bisect_right(starts,stamp)-1
            if index>=0 and stamp<end_ns:
                submitted.add(index)
    if not submitted:return None
    first=min(submitted)
    if first<1:return None
    earlier=observed[:first]
    if any(not frame.get('marker_complete',True) or
           frame['end_ns']>observed[index+1]['start_ns']
           for index,frame in enumerate(earlier)):
        return None
    def identity(frame):
        value=frame.get('do_frame_vsync_id')
        return str(value if value is not None else frame.get('frame_id') or frame['start_ns'])
    return dict(status='preceding_frames_not_submitted',count=len(earlier),
        frame_ids=[identity(frame) for frame in earlier],
        first_submitted_frame_id=identity(observed[first]),
        association=('same_process_renderthread_frame_vsync_id' if
                     swaps.get('association')=='frame_vsync_id' else
                     'same_process_renderthread_temporal_order'))


def _preceding_undrawn_frames(raw,frames,swaps,start_ns,end_ns):
    """Require empty doFrames followed by a same-process RenderThread draw."""
    if not swaps or swaps.get('attribution')!='same_process' or not swaps.get('thread_ids'):
        return None
    observed=sorted((frame for frame in frames if start_ns<=frame['start_ns']<end_ns),
                    key=lambda row:(row['start_ns'],row['thread_id']))
    if len(observed)<2 or len({frame['thread_id'] for frame in observed})!=1:
        return None
    starts=[frame['start_ns'] for frame in observed]
    drawn=set()
    if swaps.get('association')=='frame_vsync_id':
        drawn_ids={item['frame_id'] for item in swaps.get('frame_submissions') or []
                   if item['render_frames']}
        drawn={index for index,frame in enumerate(observed)
               if str(frame.get('do_frame_vsync_id') if frame.get('do_frame_vsync_id') is not None
                      else frame.get('frame_id')) in drawn_ids}
    else:
        for tid in swaps['thread_ids']:
            for span in (raw.get('functions') or {}).get(str(tid),[]):
                if not _RENDER_DRAW.search(span.get('name') or ''):continue
                stamp=int(span['start_ns'])
                index=bisect_right(starts,stamp)-1
                if index>=0 and stamp<end_ns:drawn.add(index)
    if not drawn:return None
    first=min(drawn)
    if first<1:return None
    prior=observed[:first]
    main_spans=(raw.get('functions') or {}).get(str(observed[0]['thread_id']),[])
    for frame in prior:
        if not frame.get('marker_complete',True):return None
        if any(int(span['start_ns'])>=frame['start_ns'] and
               int(span['end_ns'])<=frame['end_ns'] and
               (int(span['start_ns']),int(span['end_ns']))!=(frame['start_ns'],frame['end_ns']) and
               (_FRAME_DRAW_WORK.search(span.get('name') or '') or
                (not _FRAME_BOOKKEEPING.search(span.get('name') or '') and
                 int(span['end_ns'])-int(span['start_ns'])>=1_000_000))
               for span in main_spans):
            return None
    return dict(status='preceding_frames_not_drawn',count=first,
                frame_ids=[str(frame.get('do_frame_vsync_id') or frame.get('frame_id') or
                               frame['start_ns']) for frame in prior],
                first_drawn_frame_id=str(observed[first].get('do_frame_vsync_id') or
                                         observed[first].get('frame_id') or
                                         observed[first]['start_ns']))


def _investigate_submission_gap(raw,swaps,frames,start_ns,end_ns,backend,policy):
    gap=_largest_submission_gap(swaps,start_ns,end_ns)
    if not gap or gap['duration_ns']<=0:return None
    overlapping=[row for row in frames if row.get('relation')=='overlap']
    if not overlapping:return dict(gap=gap,details=[])
    main_tid=overlapping[0]['thread_id']
    thread_ids=[main_tid]+[tid for tid in swaps.get('thread_ids') or [] if tid!=main_tid][:1]
    queries=[dict(thread_id=tid,start_time_us=gap['start_ns']//1000,
        end_time_us=max(gap['start_ns']//1000+1,(gap['end_ns']+999)//1000),
        analysis_depth='deep',max_wakeup_depth=8,max_wakeup_nodes=256,
        include_frame_trace=True,frame_start_ns=gap['start_ns'],
        frame_end_ns=gap['end_ns']) for tid in thread_ids]
    facts=query_snapshot(raw,queries,backend)
    details=[]
    observations=[]
    for tid,fact in zip(thread_ids,facts):
        observations.append(dict(thread_id=tid,
            thread_name=(raw.get('thread_names') or {}).get(str(tid),''),
            states_ms={key:round(value/1e6,3) for key,value in
                (fact.get('states_ns') or {}).items()},
            functions=[str(item.get('name') or item.get('function_name') or '')[:160]
                       for item in (fact.get('functions') or [])[:8]]))
        observation=dict(thread_id=tid,start_ns=gap['start_ns'],end_ns=gap['end_ns'],
            result=fact,scope=dict(platform=overlapping[0].get('platform')),
            observation_id='submission-gap:%s:%s' % (gap['start_ns'],tid))
        hypotheses,_,_=analyze_observation(observation,fact,policy=policy)
        supported=next((row for row in hypotheses if row.get('status')=='supported'),None)
        if supported:
            impact_ns=int(supported.get('candidate_impact_ns') or 0)
            if supported.get('mechanism')=='function_load':
                impact_ns=max(impact_ns,int((supported.get('function_detail') or {}).get(
                    'exclusive_running_ns') or 0))
            if supported.get('mechanism')=='cpu_supply':
                impact_ns=max(impact_ns,int((supported.get('supply_counterfactual') or {}).get(
                    'impact_duration_ns') or 0))
            details.append(dict(thread_id=tid,thread_name=(raw.get('thread_names') or {}).get(str(tid),''),
                conclusion=_hypothesis_title(supported),hypothesis=supported,
                impact_ms=round(min(gap['duration_ns'],impact_ns)/1e6,3),
                evidence_status='supported',result=fact,
                platform=overlapping[0].get('platform')))
    return dict(gap=gap,details=details,observations=observations)


def _fallback_threads(raw, start_ns, end_ns, limit=4):
    """Find observed work without claiming that display name equals a process."""
    ranked = []
    for tid, intervals in (raw.get('states') or {}).items():
        thread_name = (raw.get('thread_names') or {}).get(str(tid), '')
        if thread_name == 'android.anim':
            continue
        activity = sum(_overlap(int(row[0]), int(row[1]), start_ns, end_ns)
                       for row in intervals if row[2] in ('running', 'runnable', 'd', 'io'))
        if activity:
            ranked.append((activity, int(tid), thread_name))
    ranked.sort(key=lambda row: (-row[0], row[1]))
    return [dict(thread_id=tid, thread_name=name, start_ns=start_ns, end_ns=end_ns,
                 overlap_ns=active, name='区间内活跃线程', marker_complete=False)
            for active, tid, name in ranked[:limit]]


def _analyze_one_trace(path, rows, kind, config, backend, frame_platform='all'):
    sources = scan([path], workers=1, max_bytes=int(config['budgets']['max_trace_bytes']),
                   trace_conversion=validate_conversion(config.get('trace_conversion')))
    source = sources[0].to_dict()
    if source['status'] != 'observed':
        raise ValueError('Trace is not readable: %s (%s)' % (path, source['format']))
    limits = dict(
        max_bytes=int(config['budgets']['max_trace_bytes']),
        max_events=int(config['budgets']['max_events_per_trace']),
        compact_direct_max_bytes=int(config['budgets'].get('compact_direct_max_bytes', 8388608)),
        trace_conversion=config['trace_conversion'],
        function_candidate_policy=config.get('function_candidate_policy'),
        present_fence_adapter=(config.get('present_fence') or {}).get('adapter') or {})
    cache_root = Path(config['_workspace']) / 'trace-parse-cache'
    cache_root.mkdir(parents=True, exist_ok=True)
    cache_path = cache_root / (source['sha256'] + '.sqlite')
    _, raw, parse_status = _parse_source((source, cache_path, limits))
    if raw is None:
        raise ValueError('Trace parse failed: %s' % parse_status.get('error', 'unknown error'))
    results = []
    policy = config.get('analysis_policy') or {}
    policy = dict(policy, **{key: value for key, value in (config.get('thresholds') or {}).items()
                             if value is not None})
    trace_first=raw.get('first_ns');trace_last=raw.get('last_ns')
    physical_checked=False
    for window in rows:
        start_ns, end_ns = (int(round(window['start_ms'] * 1_000_000)),
                            int(round(window['end_ms'] * 1_000_000)))
        # The trace bound is an event timestamp, not an interval end.  A
        # window containing the final event is still inside the trace.
        outside=(trace_first is not None and trace_last is not None and
                 (end_ns <= trace_first or start_ns > trace_last))
        if outside and source['format']=='openharmony_sys' and not physical_checked:
            physical_checked=True
            physical_first,physical_last=event_time_bounds_ns(path)
            if physical_first is not None:
                trace_first=min(trace_first,physical_first)
                trace_last=max(trace_last,physical_last)
                outside=end_ns<=trace_first or start_ns>trace_last
        if outside:
            bounds_ms=(trace_first/1_000_000,trace_last/1_000_000)
            LOG.warning('stage=interval_trace status=outside_trace row=%d '
                        'input_ms=%s..%s trace_ms=%s..%s format=%s',
                        window['row'],window['start_ms'],window['end_ms'],
                        *bounds_ms,source['format'])
            results.append(dict(window=window, status='outside_trace', conclusion='时间区间不在 Trace 内',
                                trace_bounds_ms=bounds_ms,
                                frame_count=0, details=[], findings=[], fence_markers=[]))
            continue
        lookback_ns=(3*int(round(1e9/float((config.get('jank_detection') or {}).get('refresh_hz',60))))
                     if kind=='fence-gap' else min(1_000_000_000,max(200_000_000,2*(end_ns-start_ns))))
        frames, truncated = (_relevant_frames(raw,start_ns,end_ns,lookback_ns=lookback_ns,
                             frame_platform=frame_platform) if kind=='fence-gap' else
                             _candidate_frames(raw,start_ns,end_ns,frame_platform=frame_platform))
        fence_markers = _fence_markers(raw, start_ns, end_ns)
        present_signals=[signal for signal in raw.get('present_signals') or []
                         if start_ns<=int(signal['signal_ns'])<end_ns]
        frame_decision=(_window_frame_decision(frames,start_ns,end_ns,
            (config.get('jank_detection') or {}).get('refresh_hz',60)) if kind=='fence-gap' else None)
        if kind=='fence-gap':
            frame_decision=_fence_frame_decision(raw,frames,start_ns,end_ns,lookback_ns,frame_decision)
            if frame_decision['kind']=='long_frame':
                analysis_interval=frame_decision['analysis_interval']
                analysis_interval['start_ns']=max(analysis_interval['start_ns'],start_ns-lookback_ns)
                analysis_interval['interval_ns']=analysis_interval['end_ns']-analysis_interval['start_ns']
        frame_ids=_window_frame_ids(frames,frame_decision) if kind=='fence-gap' else []
        ownership_frames=([frame_decision['representative']] if frame_decision and
                          frame_decision['kind']=='long_frame' else
                          [frame for frame in frames if frame.get('relation')=='overlap'] or
                          (frame_decision or {}).get('candidate_frames') or frames[-1:])
        if frame_decision and frame_decision['kind']=='fence_frame':
            ownership_frames=[frame for frame in frames if frame.get('relation')=='overlap'
                              or frame in frame_decision.get('candidate_frames',[])]
        swaps=(_renderthread_swaps(raw,min([start_ns]+[frame['start_ns'] for frame in frames]),end_ns,
            application_thread_ids=[frame['thread_id'] for frame in ownership_frames],
            application_frames=ownership_frames)
            if kind=='fence-gap' else None)
        submission_sequence=(_preceding_unsubmitted_frames(frames,swaps,start_ns,end_ns)
            if kind=='fence-gap' and frame_decision['kind'] in ('short_frames','fence_frame') else None)
        candidates=([frame_decision['representative']] if frame_decision and
                    frame_decision['representative'] and frame_decision['kind']=='long_frame' else
                    (frames if kind=='startup' and frames else
                     _fallback_threads(raw,start_ns,end_ns) if kind=='startup' else []))
        # Short frames linked to a long fence gap still need sequence analysis.
        analysis_interval=((frame_decision.get('analysis_interval') or frame_decision.get('interval'))
                           if frame_decision else None)
        if kind=='fence-gap' and frame_decision['kind']=='long_frame' and \
                swaps.get('attribution')=='same_process' and swaps.get('thread_ids'):
            interval=analysis_interval
            render_tid=next((marker['thread_id'] for marker in swaps['markers']
                if marker['thread_id'] in swaps['thread_ids'] and
                _overlap(marker['start_ns'],marker['end_ns'],
                         interval['start_ns'],interval['end_ns'])),swaps['thread_ids'][0])
            candidates.append(dict(thread_id=render_tid,
                thread_name=(raw.get('thread_names') or {}).get(str(render_tid),'RenderThread'),
                name='RenderThread',platform=candidates[0].get('platform'),
                start_ns=interval['start_ns'],
                end_ns=interval['end_ns'],role='render_thread'))
        bounds=[(analysis_interval['start_ns'],analysis_interval['end_ns'])
                if kind=='fence-gap' and (frame_decision['kind']=='long_frame' or
                    frame.get('role')=='render_thread') else
                (frame['start_ns'],frame['end_ns']) if kind=='fence-gap' else
                (max(frame['start_ns'],start_ns),min(frame['end_ns'],end_ns))
                for frame in candidates]
        queries = [dict(thread_id=frame['thread_id'],
                        start_time_us=left // 1000,
                        end_time_us=max(left // 1000 + 1,(right + 999) // 1000),
                        analysis_depth='deep', max_wakeup_depth=8, max_wakeup_nodes=256,
                        include_frame_trace=index<8 and kind=='fence-gap',
                        frame_start_ns=left,frame_end_ns=right,
                        frame_vsync_id=frame.get('do_frame_vsync_id'))
                   for index,(frame,(left,right)) in enumerate(zip(candidates,bounds))]
        facts = query_snapshot(raw, queries, backend) if queries else []
        details = []
        for frame,(left,right),fact in zip(candidates,bounds,facts):
            observation = dict(thread_id=frame['thread_id'],
                               start_ns=left,end_ns=right,result=fact,
                               scope=dict(platform=frame.get('platform'),
                                          do_frame_vsync_id=frame.get('do_frame_vsync_id')),
                               observation_id='%s:%s:%s' % (window['row'], frame['thread_id'], frame['start_ns']))
            window_policy=policy
            if kind=='fence-gap' and frame_decision['kind'] in ('long_frame','fence_frame'):
                window_policy=dict(policy,supply_threshold_ms=
                    2*frame_decision['refresh_period_ns']/1_000_000)
            hypotheses, _, _ = analyze_observation(observation, fact, policy=window_policy)
            hypothesis = hypotheses[0] if hypotheses else {}
            title = _hypothesis_title(hypothesis) if hypothesis.get('status') == 'supported' else '原因待确认'
            chart=_marked_frame_trace_window(observation,hypothesis)
            impact_ns = int(hypothesis.get('candidate_impact_ns') or 0)
            if hypothesis.get('mechanism') == 'function_load':
                impact_ns = max(impact_ns, int((hypothesis.get('function_detail') or {}).get(
                    'exclusive_running_ns') or 0))
            if hypothesis.get('mechanism') == 'cpu_supply':
                impact_ns = max(impact_ns, int((hypothesis.get('supply_counterfactual') or {}).get(
                    'impact_duration_ns') or 0))
            details.append(dict(frame=frame, conclusion=title,
                                evidence_status=hypothesis.get('status', 'insufficient'),
                                mechanism=hypothesis.get('mechanism'),
                                hypothesis=hypothesis, result=fact,
                                impact_ms=round(impact_ns / 1e6, 3),
                                states_ms={key: round(value / 1e6, 3)
                                           for key, value in (fact.get('states_ns') or {}).items()},
                                function=hypothesis.get('function'),
                                reason=hypothesis.get('reason'),trace_evidence=(
                                    dict(title='支撑本帧结论的 Trace 证据',target=chart)
                                    if chart else None)))
        unresolved_diagnostics=[dict(thread_id=item['frame']['thread_id'],
            thread_name=item['frame'].get('thread_name'),
            start_ns=item['frame']['start_ns'],end_ns=item['frame']['end_ns'],
            mechanism=item.get('mechanism'),status=item.get('evidence_status'),
            reason=item.get('reason') or '分析未返回具体原因',
            sleep_detail=item['hypothesis'].get('sleep_detail'))
            for item in details if item['evidence_status']!='supported']
        if kind=='fence-gap' and frame_decision['kind']=='fence_frame':
            supported_main=[item for item in details if item['evidence_status']=='supported'
                            and item['frame'].get('role')!='render_thread']
            if supported_main:
                primary=max(supported_main,key=lambda item:item['impact_ms'])
                details.remove(primary);details.insert(0,primary)
                selected=primary['frame']
                frame_decision['representative']=selected
                frame_decision['interval']=dict(start_ns=selected['start_ns'],end_ns=selected['end_ns'],
                    interval_ns=selected['end_ns']-selected['start_ns'])
                frame_ids=_window_frame_ids(frames,frame_decision)
        thread_interaction=None
        if kind=='fence-gap' and frame_decision['kind'] in ('long_frame','fence_frame') and \
                any(item['frame'].get('role')=='render_thread' and
                    item['frame']['start_ns']==analysis_interval['start_ns'] and
                    item['frame']['end_ns']==analysis_interval['end_ns']
                    for item in details):
            main_detail=details[0]
            main_calls=main_detail['result'].get('functions') or []
            post_wait=any(_POST_AND_WAIT.search(str(call.get('name') or ''))
                          for call in main_calls)
            details.sort(key=lambda item:(item['evidence_status']=='supported',
                bool(post_wait and item['frame'].get('role')=='render_thread'),
                item['impact_ms']),reverse=True)
            primary=details[0]
            chart=(primary.get('trace_evidence') or {}).get('target')
            main_chart=(main_detail.get('trace_evidence') or {}).get('target')
            if chart and main_chart and primary is not main_detail:
                chart['tracks']=[track for track in main_chart.get('tracks') or []
                    if track.get('thread_key')==str(main_detail['frame']['thread_id'])]+[
                    track for track in chart.get('tracks') or []
                    if track.get('thread_key')!=str(main_detail['frame']['thread_id'])]
                chart['main_thread_key']=str(main_detail['frame']['thread_id'])
            elif chart:
                render_detail=next((item for item in details
                    if item['frame'].get('role')=='render_thread'),None)
                render_chart=(render_detail.get('trace_evidence') or {}).get('target') if render_detail else None
                if render_chart:
                    existing={(track.get('thread_key'),track.get('kind'))
                              for track in chart.get('tracks') or []}
                    chart['tracks'].extend(track for track in render_chart.get('tracks') or []
                        if track.get('thread_key')==str(render_detail['frame']['thread_id'])
                        and (track.get('thread_key'),track.get('kind')) not in existing)
            if chart and post_wait:
                for track in chart.get('tracks') or []:
                    if track.get('kind')!='slice':continue
                    for event in track.get('events') or []:
                        if (_POST_AND_WAIT.search(event['name']) and
                                track['thread_key']==str(main_detail['frame']['thread_id'])):
                            chart.setdefault('evidence_events',[]).append(dict(
                                id=event['id'],label='主线程 postAndWait',rank=1))
                        elif (_SWAP.search(event['name']) and
                              track['thread_key']!=str(main_detail['frame']['thread_id'])):
                            chart.setdefault('evidence_events',[]).append(dict(
                                id=event['id'],label='RenderThread Buffer 提交',rank=1))
            thread_interaction=dict(status=('post_and_wait_observed' if post_wait else
                                            'same_process_threads_observed'),
                main_thread_id=main_detail['frame']['thread_id'],
                render_thread_id=next(item['frame']['thread_id'] for item in details
                    if item['frame'].get('role')=='render_thread'))
            primary['post_and_wait_observed']=post_wait
        grouped = defaultdict(lambda: dict(affected_frames=0, impact_ms=0.0))
        for detail in (details[:1] if kind=='fence-gap' and
                       frame_decision['kind'] in ('long_frame','fence_frame') else details):
            if detail['conclusion'] == '原因待确认' or (kind=='fence-gap' and not frames):
                continue
            item = grouped[detail['conclusion']]
            item['affected_frames'] += 1
            item['impact_ms'] += detail['impact_ms']
        findings = [dict(conclusion=title, affected_frames=value['affected_frames'],
                         impact_ms=round(value['impact_ms'], 3))
                    for title, value in grouped.items()]
        findings.sort(key=lambda item: (-item['affected_frames'], -item['impact_ms'], item['conclusion']))
        gap_analysis=None
        in_window_count=sum(frame.get('relation')=='overlap' for frame in frames)
        preceding_count=sum(frame.get('relation')=='prior' for frame in frames)
        interval_trace_evidence=None
        interval_work=[]
        if kind=='fence-gap' and frame_decision['kind'] in ('short_frames','fence_frame'):
            context_fences=_fence_markers(raw,max(0,start_ns-lookback_ns),end_ns)
            interval_chart=_interval_trace_chart(raw,frames,swaps,context_fences,
                start_ns,end_ns,lookback_ns,backend,threshold_ns=frame_decision['threshold_ns'])
            if interval_chart:
                interval_trace_evidence=dict(title='区间及前序 Trace 证据',
                    description='同一时间轴对照应用主线程、同进程 RenderThread 与 PresentFence 线程；浅黄为观测区间。',
                    target=interval_chart)
            # Query the continuous interval, including work between doFrames.
            # This is explicit codec work, not single-frame scheduler inference.
            work_start=max(0,start_ns-lookback_ns)
            work_threads=list(dict.fromkeys(frame['thread_id'] for frame in ownership_frames))
            work_threads.extend(tid for tid in swaps.get('thread_ids',[]) if tid not in work_threads)
            work_facts=query_snapshot(raw,[dict(thread_id=tid,start_time_us=work_start//1000,
                end_time_us=(end_ns+999)//1000,analysis_depth='shallow',investigation_profile='none')
                for tid in work_threads],backend) if work_threads else []
            for tid,fact in zip(work_threads,work_facts):
                interval_work.extend(interval_image_work_hypotheses(dict(thread_id=tid,
                    start_ns=work_start,end_ns=end_ns,result=fact)))
            interval_work.sort(key=lambda item:-item['impact_duration_ms'])
        if kind=='fence-gap' and frame_decision['kind']=='fence_frame':
            # Touch anchors can be outside the shorter chart context, or be
            # omitted by sparse discovery on a large Trace. Load the bounded
            # history of the selected application thread before classifying.
            selected=frame_decision['representative']
            query_snapshot(raw,[dict(thread_id=selected['thread_id'],
                start_time_us=max(0,selected['start_ns']-200_000_000)//1000,
                end_time_us=(selected['end_ns']+999)//1000,
                analysis_depth='shallow',investigation_profile='none')],backend)
        # Compact discovery retains only selected marker names. The interval
        # chart query has now hydrated this exact window, including nested
        # doFrame and RenderThread DrawFrame slices. Reuse it for classification.
        evidence_raw=(raw.get('_query_hydration') or {}).get('facts') or raw
        draw_sequence=(_preceding_undrawn_frames(evidence_raw,frames,swaps,start_ns,end_ns)
            if kind=='fence-gap' and frame_decision['kind'] in ('short_frames','fence_frame') else None)
        experience_raw=evidence_raw
        if evidence_raw is not raw and kind=='fence-gap':
            # Discovery retains touch/lifecycle anchors outside the chart's
            # shorter visual context. Keep those anchors for experience labels.
            relevant_tids={str(frame['thread_id']) for frame in frames}
            merged={}
            for tid in relevant_tids:
                candidates_for_tid=(evidence_raw.get('functions') or {}).get(tid,[])+\
                                   (raw.get('functions') or {}).get(tid,[])
                seen=set();merged[tid]=[]
                for span in candidates_for_tid:
                    key=(span.get('name'),span.get('start_ns'),span.get('end_ns'))
                    if key in seen:continue
                    seen.add(key);merged[tid].append(span)
            experience_raw=dict(evidence_raw,functions=merged)
        experience_frames=([frame_decision['representative']] if frame_decision and
            frame_decision['kind']=='fence_frame' else
            [frame for frame in frames if frame.get('relation')=='overlap'])
        experience_start=(experience_frames[0]['start_ns'] if frame_decision and
            frame_decision['kind']=='fence_frame' else start_ns)
        experience_end=(experience_frames[0]['end_ns'] if frame_decision and
            frame_decision['kind']=='fence_frame' else end_ns)
        experience = (classify_experience(experience_raw,experience_start,experience_end,
                      frames=experience_frames,
                      operation_name=window.get('operation_name'))
                      if kind=='fence-gap' else None)
        observations=[]
        if kind == 'fence-gap':
            if fence_markers:
                wait_ns=sum(_overlap(marker['start_ns'],marker['end_ns'],start_ns,end_ns)
                            for marker in fence_markers)
                observations.append(dict(title='PresentFence等待',status='observed',
                    evidence='%d 个等待片段，区间内累计 %.2f ms' % (
                        len(fence_markers),wait_ns/1_000_000)))
            if in_window_count==0:
                observations.append(dict(title='应用未绘帧（待核实）',status='candidate',
                    evidence='区间内无 doFrame；前序候选 %d 帧，尚无应用线程身份对应关系' % preceding_count))
            if frame_decision['kind']=='long_frame':
                selected=frame_decision['representative']
                duration=frame_decision['interval']['interval_ns']/1e6
                interval_basis=frame_decision.get('basis')=='frame_interval'
                conclusion=(details[0]['conclusion'] if details and
                            details[0]['evidence_status']=='supported' else
                            '帧间隔原因待确认' if interval_basis else '长帧原因待确认')
                observations.append(dict(title='绘帧间隔' if interval_basis else '绘帧耗时',
                    status='observed',
                    evidence='%.2f ms；阈值 %.2f ms；%s' % (duration,
                        frame_decision['threshold_ns']/1e6,
                        '区间内' if selected.get('relation')=='overlap' else '紧邻区间前')))
                if frame_decision['kind']=='fence_frame':
                    gap=frame_decision['present_fence_gap']
                    observations.append(dict(title='PresentFence长间隔关联帧',status='candidate',
                        evidence='Fence 间隔 %.2f ms；候选应用帧 %s，耗时 %.2f ms；默认关联应用帧后的下一个PresentFence' % (
                            gap['duration_ns']/1e6,selected.get('do_frame_vsync_id') or
                            selected.get('frame_id') or selected['start_ns'],duration)))
                    if not findings:
                        conclusion=(experience['conclusion'] if experience.get('code')=='click_first_frame'
                                    else 'Fence关联帧原因待确认')
            elif frame_decision['kind'] in ('short_frames','fence_frame'):
                if frame_decision.get('present_fence_gap'):
                    observations.append(dict(title='PresentFence长间隔关联帧',status='candidate',
                        evidence='Fence 间隔 %.2f ms；短帧按帧序列核对绘制和送显' % (
                            frame_decision['present_fence_gap']['duration_ns']/1e6)))
                if frame_decision.get('basis')=='frame_interval':
                    observations.append(dict(title='绘帧间隔',status='observed',
                        evidence='%.2f ms；阈值 %.2f ms；应用帧自身均未超过两帧耗时，按帧序列核对绘制和送显' % (
                            frame_decision['interval']['interval_ns']/1e6,
                            frame_decision['threshold_ns']/1e6)))
                count=len(swaps['markers'])
                unique_render=swaps.get('attribution')=='same_process'
                if draw_sequence:
                    conclusion='应用未绘制'
                    observations.append(dict(title='前序绘帧',status='observed',
                            evidence='%s 的 doFrame 无绘制节点，且无对应 RenderThread drawFrame；%s 首次观察到绘制' % (
                            '、'.join(draw_sequence['frame_ids']),
                            draw_sequence['first_drawn_frame_id'])))
                elif submission_sequence:
                    conclusion='前序帧未送显'
                    observations.append(dict(title='前序帧送显',status='observed',
                        evidence='%s 未见对应 swapBuffers；%s 后首次观察到同进程 RenderThread swapBuffers' % (
                            '、'.join(submission_sequence['frame_ids']),
                            submission_sequence['first_submitted_frame_id'])))
                elif count:
                    # Buffer submission is evidence, not a fence-gap cause.
                    conclusion='原因未明确'
                elif swaps.get('association')=='frame_vsync_id' and \
                        not swaps.get('frame_id_link_available') and swaps.get('window_markers'):
                    conclusion='候选帧提交状态待确认（RenderThread缺少帧号）'
                elif unique_render:
                    conclusion='应用未送显'
                else:
                    conclusion='多帧已绘制，提交状态待确认'
                observations.append(dict(title='RenderThread swapBuffers',
                    status='observed' if count else 'candidate',
                    evidence='%d 次；%s' % (count,
                        '同进程 RenderThread' if unique_render else
                        '多线程归属不明' if swaps['thread_ids'] else '未识别 RenderThread')))
                if swaps.get('association')=='frame_vsync_id':
                    observations.append(dict(title='按帧号核对Buffer提交',status='observed',
                        evidence='；'.join('%s：%d 次（%s）' % (
                            item['frame_id'],item['submission_count'],item['status'])
                            for item in swaps.get('frame_submissions') or [])))
            else:
                conclusion='区间内未见应用绘帧，前序绘帧和应用归属待核实'
            if raw.get('present_signals') and not present_signals:
                observations.append(dict(title='区间无 PresentFence 信号',status='candidate',
                    evidence='仅能说明此 Trace 区间无信号，不能代替应用 buffer 关联'))
        else:
            conclusion = (('候选耗时来源：' + findings[0]['conclusion'] + '；应用线程归属未确认') if findings else
                          '区间内尚未确认导致启动耗时的具体线程或函数')
        if kind=='fence-gap' and experience.get('code')=='click_first_frame' and not findings and \
                conclusion in ('原因未明确','原因待确认','长帧原因待确认',
                               '帧间隔原因待确认','Fence关联帧原因待确认'):
            conclusion=experience['conclusion']
        if interval_work:
            conclusion=interval_work[0]['root_cause']
            findings=[dict(conclusion=conclusion,affected_frames=0,
                           impact_ms=interval_work[0]['impact_duration_ms'])]
        results.append(dict(window=window, status='analyzed', conclusion=conclusion,
                            frame_count=in_window_count if kind=='fence-gap' else len(frames),
                            preceding_frame_count=preceding_count,
                            lookback_ms=lookback_ns/1_000_000 if kind=='fence-gap' else 0,
                            frames_truncated=truncated,
                            candidate_thread_count=len({item['thread_id'] for item in candidates}),
                            application_attribution=('same_process' if swaps and
                                swaps.get('attribution')=='same_process' else 'unverified'),
                            details=details, findings=findings,unresolved_diagnostics=unresolved_diagnostics,
                            frame_decision=frame_decision,renderthread_submission=swaps,
                            submission_sequence=submission_sequence,
                            draw_sequence=draw_sequence,
                            multi_frame_analysis=(dict(conclusion=conclusion,
                                evidence_kind=('frame_vsync_buffer_submission' if
                                    swaps.get('association')=='frame_vsync_id' else
                                    'same_process_buffer_submission'))
                                if kind=='fence-gap' and frame_decision['kind']=='short_frames'
                                and swaps.get('attribution')=='same_process'
                                and swaps.get('markers') and not draw_sequence
                                and not submission_sequence else None),
                            thread_interaction=thread_interaction,
                            frame_ids=frame_ids,
                            submission_gap_analysis=gap_analysis,
                            interval_trace_evidence=interval_trace_evidence,
                            interval_work=interval_work,
                            observations=observations,present_signal_count=len(present_signals),
                            experience_impact=experience,
                            present_signal_capability=bool(raw.get('present_signals')),
                            fence_markers=fence_markers))
    return results


def _html(result):
    stylesheet = (Path(__file__).resolve().parents[3] / 'static' / 'report.css').read_text(encoding='utf-8')
    def h(value):
        return escape(str(value), quote=True)
    def interval_label(window):
        return '%s～%s ms' % (window['start_ms'],window['end_ms'])
    labels={row['window']['row']:interval_label(row['window']) for row in result['windows']}
    cards = []
    chart_payload={}
    for row in result['windows']:
        item = row['window']
        bounds=row.get('trace_bounds_ms')
        bounds_note=('<p class="window-boundary">Trace 范围：%s～%s ms</p>' % tuple(bounds)
                     if row['status']=='outside_trace' and bounds else '')
        details = ''.join('<tr><td>%s</td><td>%s</td><td>%s</td><td>%.2f ms</td><td>%s</td><td>%s</td><td>%s</td></tr>' % (
            h(detail['frame']['thread_name'] or detail['frame']['thread_id']),
            h(detail['frame']['name']),
            '前序候选' if detail['frame'].get('relation')=='prior' else '区间内',
            (detail['frame']['end_ns']-detail['frame']['start_ns']) / 1e6,
            h(detail['conclusion']),
            ('%.2f ms' % detail['impact_ms'] if detail['evidence_status'] == 'supported' else '—'),
            h(detail.get('reason') or '—'))
            for detail in row['details'])
        findings = ''.join('<tr><td>%s</td><td>%d 帧</td><td>%.2f ms</td></tr>' % (
            h(finding['conclusion']), finding['affected_frames'], finding['impact_ms'])
            for finding in row['findings'])
        fence_rows = ''.join('<tr><td>%s</td><td>%.2f ms</td><td>%.2f ms</td></tr>' % (
            h(marker['name']), marker['start_ns'] / 1e6, marker['end_ns'] / 1e6)
            for marker in row['fence_markers'])
        observations=''.join('<li><strong>%s</strong> · %s</li>' % (
            h(observation['title']),h(observation['evidence']))
            for observation in row.get('observations',[]))
        experience=row.get('experience_impact')
        experience_note=('<p class="window-experience"><strong>体验影响：</strong>%s'
                         '<span class="window-boundary"> · %s</span></p>' % (
                             h(experience['conclusion']),h(experience['evidence']))
                         if experience and experience['status']=='likely_low' else '')
        chart_blocks=[]
        for index,detail in enumerate(row['details']):
            if not detail.get('trace_evidence'):continue
            chart_id='window-chart-%d-%d' % (item['row'],index)
            chart_payload[chart_id]=detail['trace_evidence']
            chart_blocks.append('<div class="window-chart" id="%s"></div>' % chart_id)
        scope_text=' · '.join(h(value) for value in
            (item.get('test_case_name'),item.get('operation_name')) if value)
        source_url=item.get('trace_url') or ''
        source_link=('<a href="%s" target="_blank" rel="noopener noreferrer">打开 Trace</a>' %
                     h(source_url) if source_url.startswith(('https://','http://')) else '')
        cards.append('<section class="panel window-panel" id="window-%d"><div class="panel-header"><div>'
                     '<div class="panel-kicker">区间</div><h2>%s · %s</h2><p>%s%s%s</p></div></div>'
                     '<p><strong>%s</strong></p><p>区间内绘帧 %d · 前序候选帧 %d · 送显信号 %d · PresentFence 等待片段 %d。'
                     '应用线程归属：%s%s</p>%s%s%s%s%s%s%s</section>' % (
                         item['row'], h(item['application_name']), h(interval_label(item)),
                         h(Path(item['local_trace']).name),
                         (' · '+scope_text if scope_text else ''),
                         (' · '+source_link if source_link else ''),
                         h(row['conclusion']), row['frame_count'],
                         row.get('preceding_frame_count',0),row.get('present_signal_count',0),
                         len(row['fence_markers']), '未验证',
                         '；部分候选帧未进入分析预算' if row.get('frames_truncated') else '',
                         experience_note,bounds_note,
                         ('<ul class="window-observations">%s</ul>' % observations if observations else ''),
                         ('<div class="table-wrap"><table class="data-table"><thead><tr><th>结论</th>'
                          '<th>候选绘帧</th><th>线程内候选耗时</th></tr></thead><tbody>%s</tbody></table></div>' % findings
                          if findings else ''),
                         ('<details><summary>查看区间证据</summary><div class="table-wrap"><table class="data-table">'
                          '<thead><tr><th>线程</th><th>函数</th><th>位置</th><th>整帧时长</th><th>分析结论</th>'
                          '<th>候选影响时长</th><th>证据说明</th></tr></thead><tbody>%s</tbody></table></div></details>' % details
                          if details else ''),
                         ('<details><summary>查看 PresentFence 片段</summary><div class="table-wrap">'
                          '<table class="data-table"><thead><tr><th>打点</th><th>开始 (ms)</th>'
                          '<th>结束 (ms)</th></tr></thead><tbody>%s</tbody></table></div></details>' % fence_rows
                          if fence_rows else ''),''.join(chart_blocks)))
    analyzed=sum(row['status']=='analyzed' for row in result['windows'])
    identified=sum(bool(row.get('findings')) for row in result['windows'])
    roots=defaultdict(lambda:dict(windows=set(),frames=0,impact_ms=0.0))
    applications=defaultdict(lambda:dict(windows=[],identified=0,frames=0,prior=0,
                                         roots=Counter(),observations=Counter()))
    structural=defaultdict(lambda:dict(windows=set(),evidence=''))
    for row in result['windows']:
        item=row['window'];app=applications[item['application_name']]
        app['windows'].append(item['row']);app['frames']+=row.get('frame_count',0)
        app['prior']+=row.get('preceding_frame_count',0)
        app['identified']+=bool(row.get('findings'))
        for finding in row.get('findings',[]):
            root=roots[finding['conclusion']];root['windows'].add(item['row'])
            root['frames']+=finding['affected_frames'];root['impact_ms']+=finding['impact_ms']
            app['roots'][finding['conclusion']]+=finding['affected_frames']
        for observation in row.get('observations',[]):
            entry=structural[observation['title']]
            entry['windows'].add(item['row']);entry['evidence']=observation['evidence']
            app['observations'][observation['title']]+=1
    ranked_roots=sorted(roots.items(),key=lambda pair:(-len(pair[1]['windows']),
                                                       -pair[1]['frames'],pair[0]))
    root_rows=''.join('<tr><td>%s</td><td>%d</td><td>%d</td><td>%.2f ms</td>'
                      '<td><a href="#window-%d">查看区间</a></td></tr>' % (
                          h(title),len(info['windows']),info['frames'],info['impact_ms'],
                          min(info['windows'])) for title,info in ranked_roots)
    structural_rows=''.join('<tr><td>%s</td><td>%d</td><td>%s</td>'
                            '<td><a href="#window-%d">查看区间</a></td></tr>' % (
                                h(title),len(info['windows']),h(info['evidence']),
                                min(info['windows'])) for title,info in
                            sorted(structural.items(),key=lambda pair:-len(pair[1]['windows'])))
    app_cards=''.join('<section class="panel window-panel"><div class="panel-header"><div>'
                      '<h2>%s</h2><p>%d 个观测区间 · %d 个区间有具体帧内发现 · '
                      '区间内绘帧 %d · 前序候选帧 %d</p></div></div>'
                      '<p>具体帧内发现：%s</p><p>区间现象：%s</p><p>%s</p></section>' % (
                          h(name),len(info['windows']),info['identified'],info['frames'],info['prior'],
                          '、'.join('%s（%d 帧）' % (h(title),count)
                                   for title,count in info['roots'].most_common(5)) or '—',
                          '、'.join('%s（%d 个区间）' % (h(title),count)
                                   for title,count in info['observations'].most_common(5)) or '—',
                          ' '.join('<a href="#window-%d">%s</a>' % (number,h(labels[number]))
                                   for number in info['windows']))
                      for name,info in sorted(applications.items(),key=lambda pair:-len(pair[1]['windows'])))
    overview_rows=''.join('<tr><td>%s</td><td>%d 个区间</td><td>%d 个候选帧</td>'
                          '<td><a href="#root-cause">查看根因</a></td></tr>' % (
                              h(title),len(info['windows']),info['frames'])
                          for title,info in ranked_roots[:8])
    def table(headers,body):
        return ('<div class="table-wrap"><table class="data-table"><thead><tr>%s</tr></thead>'
                '<tbody>%s</tbody></table></div>' % (
                    ''.join('<th>%s</th>' % h(header) for header in headers),body))
    chart_js=(Path(__file__).resolve().parents[3] / 'static' /
              'frame_trace_evidence.js').read_text(encoding='utf-8')
    chart_json=(json.dumps(chart_payload,ensure_ascii=False)
                .replace('&','\\u0026').replace('<','\\u003c').replace('>','\\u003e'))
    fence_mode=result['kind']=='fence-gap'
    detail_label='帧分析' if fence_mode else '启动区间详情'
    overview_subtitle=('基于外部观测区间追溯前序绘帧与 Trace 证据' if fence_mode else
                       '基于外部启动区间分析 Trace 中的关键线程与耗时来源')
    detail_subtitle=('区间内绘帧及前序候选帧，完整帧范围取证' if fence_mode else
                     '启动区间内的候选绘帧与活跃线程证据')
    return ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" '
            'content="width=device-width,initial-scale=1"><title>codrax分析报告</title><style>%s'
            '.window-layout{display:grid;grid-template-columns:220px minmax(0,1fr);gap:20px;align-items:start}'
            '.window-index{position:sticky;top:16px;max-height:calc(100vh - 32px);overflow:auto;padding:14px}'
            '.window-index summary{cursor:pointer;font-weight:600;color:var(--text-strong)}'
            '.window-index a{display:block;padding:8px 6px;color:var(--primary);text-decoration:none;'
            'border-radius:6px;font-size:13px}.window-index a:hover{background:var(--primary-soft)}'
            '.window-panel{margin-bottom:20px;scroll-margin-top:20px}.window-panel>p{line-height:1.65}'
            '.window-boundary{color:var(--text-muted);font-size:13px}.window-main{min-width:0}'
            '.window-main .metric-grid{margin-bottom:20px}.data-table{min-width:650px}details{margin-top:14px}'
            '.window-observations{margin:12px 0;padding-left:22px}.window-observations li{margin:5px 0}'
            '@media(max-width:820px){.window-layout{grid-template-columns:1fr}.window-index{position:static;max-height:none}}'
            '</style></head><body><div class="app-shell"><header class="top-nav"><div class="brand">'
            '<span class="brand-mark"></span><div><div class="brand-title">codrax分析报告</div>'
            '<div class="brand-subtitle">%s</div></div></div>'
            '<nav class="tabs" aria-label="报告页面">'
            '<button class="tab active" data-page-target="overview">总览</button>'
            '<button class="tab" data-page-target="root-cause">根因分析</button>'
            '<button class="tab" data-page-target="application">应用分析</button>'
            '<button class="tab" data-page-target="frame">%s</button></nav>'
            '</header><main class="page-container">'
            '<section id="page-overview" class="report-page active"><div class="page-heading">'
            '<h1>总览</h1><p>%s</p></div>'
            '<section class="metric-grid"><article class="metric-card"><div class="metric-label">输入区间</div>'
            '<div class="metric-value">%d</div></article><article class="metric-card">'
            '<div class="metric-label">已分析区间</div><div class="metric-value">%d</div></article>'
            '<article class="metric-card"><div class="metric-label">有具体发现的区间</div>'
            '<div class="metric-value">%d</div></article><article class="metric-card">'
            '<div class="metric-label">Trace 数</div><div class="metric-value">%d</div></article></section>'
            '<section class="panel"><div class="panel-header"><h2>主要帧内发现</h2></div>%s</section>'
            '<section class="panel"><div class="panel-header"><h2>待核实的区间方向</h2></div>%s</section></section>'
            '<section id="page-root-cause" class="report-page"><div class="page-heading">'
            '<h1>根因分析</h1><p>帧内已获得的具体证据；与观测到的送显间隔之间仍需核实关联</p></div>'
            '<section class="panel"><h2>具体帧内发现</h2>%s</section>'
            '<section class="panel"><h2>待核实的区间方向</h2>%s</section></section>'
            '<section id="page-application" class="report-page"><div class="page-heading">'
            '<h1>应用分析</h1></div>%s</section>'
            '<section id="page-frame" class="report-page"><div class="window-layout">'
            '<aside class="panel window-index"><details open><summary>目录</summary>%s</details></aside>'
            '<div class="window-main"><div class="page-heading"><h1>%s</h1>'
            '<p>%s</p></div>%s</div></div></section>'
            '</main></div><script>%s\nconst WINDOW_FRAME_CHARTS=%s;'
            'for(const [id,evidence] of Object.entries(WINDOW_FRAME_CHARTS)){const node='
            'document.getElementById(id);if(node)node.innerHTML='
            'PerfSageFrameTraceEvidence.render({trace_evidence:evidence});}'
            'const tabs=document.querySelectorAll("[data-page-target]");'
            'const pages=document.querySelectorAll(".report-page");'
            'function showPage(name){pages.forEach(p=>p.classList.toggle("active",p.id==="page-"+name));'
            'tabs.forEach(t=>t.classList.toggle("active",t.dataset.pageTarget===name));}'
            'tabs.forEach(t=>t.addEventListener("click",()=>{location.hash=t.dataset.pageTarget;}));'
            'function syncPage(){let hash=location.hash.slice(1);'
            'showPage(hash.startsWith("window-")?"frame":'
            '(hash==="root-cause"||hash==="application"||hash==="frame"?hash:"overview"));'
            'if(hash.startsWith("window-"))document.getElementById(hash)?.scrollIntoView();}'
            'window.addEventListener("hashchange",syncPage);syncPage();</script></body></html>') % (
                stylesheet, 'PresentFence 间隔' if fence_mode else '应用启动',
                h(detail_label),h(overview_subtitle),
                len(result['windows']), analyzed, identified,result['trace_count'],
                table(['发现','覆盖区间','候选帧','详情'],overview_rows) if overview_rows else '<p>当前未获得具体帧内根因。</p>',
                table(['现象','覆盖区间','证据边界','详情'],structural_rows) if structural_rows else '<p>当前无区间级线索。</p>',
                table(['发现','覆盖区间','候选帧','候选影响时长','详情'],root_rows) if root_rows else '<p>当前未获得具体帧内根因。</p>',
                table(['现象','覆盖区间','证据边界','详情'],structural_rows) if structural_rows else '<p>当前无区间级现象。</p>',
                app_cards,
                ''.join('<a href="#window-%d">%s · %s</a>' % (
                    row['window']['row'], h(row['window']['application_name']),
                    h(interval_label(row['window'])))
                    for row in result['windows']),h(detail_label),h(detail_subtitle),
                ''.join(cards),chart_js,chart_json)


def run_window_workbook(workbook_path, workspace, *, kind, download_workers=4,
                        trace_workers=2, backend='numpy', config_path=None, app_name=None,
                        frame_platform='all'):
    if kind not in ('fence-gap', 'startup'):
        raise ValueError('kind must be fence-gap or startup')
    if frame_platform not in ('all','aosp','harmony'):
        raise ValueError('frame_platform must be all, aosp or harmony')
    if not 1 <= int(trace_workers) <= 32:
        raise ValueError('Trace workers must be between 1 and 32')
    if kind == 'startup':
        from .startup_windows import run_startup_workbook
        return run_startup_workbook(workbook_path, workspace,
            download_workers=download_workers, trace_workers=trace_workers,
            config_path=config_path, app_name=app_name)
    workspace = Path(workspace).resolve()
    workspace.mkdir(parents=True, exist_ok=True)
    config = _configuration(config_path)
    config['_workspace'] = str(workspace)
    conversion = validate_conversion(config.get('trace_conversion'))
    config['trace_conversion'] = conversion
    rows = acquire_traces(read_windows(workbook_path, default_application=app_name),
                          workspace / 'trace-downloads',
                          workers=download_workers,
                          max_bytes=int(config['budgets']['max_trace_bytes']))
    by_trace = defaultdict(list)
    for row in rows:
        by_trace[row['local_trace']].append(row)
    results = []
    with ThreadPoolExecutor(max_workers=min(max(1, int(trace_workers)), len(by_trace))) as pool:
        futures = {pool.submit(_analyze_one_trace, path, windows, kind, config, backend,
                               frame_platform): path
                   for path, windows in by_trace.items()}
        for future in as_completed(futures):
            path = futures[future]
            try:
                batch = future.result()
            except Exception:
                LOG.exception('stage=interval_trace status=failed trace=%s', Path(path).name)
                raise
            results.extend(batch)
            LOG.warning('stage=interval_trace status=completed trace=%s windows=%d',
                        Path(path).name, len(batch))
    results.sort(key=lambda row: row['window']['row'])
    from .window_fallback import apply_fallbacks
    apply_fallbacks(results,config,workspace,kind=kind)
    if kind=='fence-gap':
        for row in results:
            decision=row.get('frame_decision') or {}
            details=row.get('details') or []
            submission=row.get('renderthread_submission') or {}
            if row.get('status')!='analyzed':
                reason=row.get('status') or 'trace_unavailable'
            elif row.get('findings') or (row.get('fallback') or {}).get('evidence_status')=='supported':
                reason='supported_cause'
            elif row.get('draw_sequence') or row.get('submission_sequence'):
                reason='frame_sequence_observed'
            elif (row.get('experience_impact') or {}).get('code')=='click_first_frame':
                reason='fence_frame_context_observed'
            elif decision.get('kind')=='long_frame':
                if not details:reason='long_frame_query_empty'
                elif not any(sum((item.get('result') or {}).get('states_ns',{}).values())>0
                             for item in details):reason='scheduler_evidence_missing'
                elif any(item.get('evidence_status')=='supported' and
                         item.get('conclusion')=='原因待确认' for item in details):
                    reason='supported_mechanism_title_unmapped'
                else:reason='frame_cause_not_supported'
            elif decision.get('kind') in ('short_frames','fence_frame'):
                if submission.get('attribution')!='same_process':
                    reason='application_renderthread_unmatched'
                elif (submission.get('association')=='frame_vsync_id' and
                      not submission.get('frame_id_link_available') and submission.get('window_markers')):
                    reason='render_frame_id_unavailable'
                elif submission.get('markers'):
                    reason='buffer_submitted_fence_cause_unlinked'
                else:reason='no_buffer_submission_observed'
            else:reason='application_frame_not_found'
            row['diagnostic_reason']=reason
            if reason=='application_renderthread_unmatched':
                row['diagnostic_detail']=submission.get('attribution_reason') or submission.get('status')
            elif reason=='buffer_submitted_fence_cause_unlinked':
                row['diagnostic_detail']='已观察到候选帧对应的Buffer提交，但尚未确定PresentFence间隔的原因；提交次数仅作为证据'
            elif reason in ('frame_cause_not_supported','scheduler_evidence_missing','long_frame_query_empty'):
                row['diagnostic_detail']='；'.join(item['reason'] for item in
                    row.get('unresolved_diagnostics') or []) or '未返回逐帧分析证据'
            if reason not in ('supported_cause','frame_sequence_observed'):
                LOG.warning('stage=window_attribution row=%s decision=%s reason=%s detail=%s '
                            'missing_owner_tids=%s candidates=%s',
                    row['window']['row'],decision.get('kind'),reason,
                    row.get('diagnostic_detail') or '-',submission.get('missing_owner_tids') or [],
                    row.get('candidate_thread_count',0))
    report = dict(kind=kind, trace_count=len(by_trace), windows=results)
    (workspace / 'result.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    if kind=='fence-gap':
        from .window_report import render_fence_window_report
        html=render_fence_window_report(report)
    else:
        html=_html(report)
    (workspace / 'report.html').write_text(html, encoding='utf-8')
    return workspace / 'report.html'
