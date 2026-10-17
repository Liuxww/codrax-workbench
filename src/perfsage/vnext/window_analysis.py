"""Excel-driven, Trace-local investigation of fence gaps and startup windows.

These externally supplied windows are *not* jank frames.  They deliberately
remain separate from the frame detector's affected-frame counts and matching.
"""
from collections import Counter, defaultdict
from pathlib import Path
import logging
import re
from bisect import bisect_right

from perfsage.trace_pipeline_vnext import query_snapshot
from perfsage.fact_query import FactsQuery
from .window_projection import project_interval_chart
from .window_pipeline import IntervalChartPlan, overlap_ns as _overlap
from perfsage.native_trace import CompactTraceIndex
from .configuration import load_configuration
from .jank_detection import HM_RECEIVE_VSYNC, PRESENT_WAIT, excluded_jank_thread
from ..aosp_frame_identity import application_frame_thread
from .window_inputs import read_windows
from .window_frame_identity import frame_processes


LOG = logging.getLogger('perfsage.vnext.windows')
# The resync diagnostic ("Choreographer#doFrame - resynced ...") is not a
# second frame. Require a numeric VSYNC immediately after the doFrame marker.
from ..aosp_frame_identity import DO_FRAME as _DOFRAME, DRAW_FRAME as _RENDER_FRAME_ID
_HM_FRAME = re.compile(r'^\s*(?:H:)?OnVsyncEvent(?:\s|$)', re.I)
_HM_FRAME_TIME = re.compile(r'\bnow:(\d+)\b', re.I)
_PRESENT = re.compile(r'Waiting for PresentFence', re.I)
_SWAP = re.compile(r'(?:^|[#.: ])(?:egl)?swapBuffers(?:WithDamageKHR)?(?:$|[ (])', re.I)
_POST_AND_WAIT = re.compile(r'postAndWait', re.I)
_RENDER_DRAW = re.compile(r'(?:^|[#.: ])(?:syncAndDrawFrame|drawFrames?)(?:$|[ (])',re.I)
_FRAME_BOOKKEEPING = re.compile(
    r'^Choreographer#(?:setMetaDataFps|scheduleVsyncLocked)(?:\s|$)', re.I)
_FRAME_DRAW_WORK = re.compile(
    r'(?:^|[#.: ])(?:traversal|performTraversals|draw|measure|layout|recordView|syncAndDrawFrame)(?:$|[ #(])',
    re.I)
# Upper bound of the reverse frame search, not the analysis scope itself. The
# scope is whatever the kernel measures inside this band.
_FENCE_SCOPE_SEARCH_NS = 1_000_000_000


def _refresh_threshold_ns(refresh_hz):
    """Two refresh periods: the one long-frame and fence-gap threshold."""
    return 2 * int(round(1e9 / float(refresh_hz or 60)))


def _candidate_frames(raw, start_ns, end_ns, limit=256, frame_platform='all'):
    rows = []
    processes=raw.get('thread_process_ids') or {}
    functions=raw.get('functions') or {}
    if raw.get('_compact_index_path') and not raw.get('_compact_hydrated'):
        functions=raw.get('_window_application_frame_catalog')
        if functions is None:
            from ..trace_streamer import open_fact_index
            with open_fact_index(raw,text_index_factory=CompactTraceIndex) as index:
                offsets={row['name_offset'] for row in index.function_catalog() if
                    _DOFRAME.search(row['name']) or _HM_FRAME.search(row['name']) or HM_RECEIVE_VSYNC.match(row['name'])}
                spans=index.select_functions(offsets) if offsets else []
            functions=defaultdict(list)
            for span in spans:
                functions[str(span['owner_tid'])].append(dict(span,name=span['function_name']))
            raw['_window_application_frame_catalog']=functions
    collect_received=(frame_platform in ('all','harmony') and
                      '_window_received_vsync' not in raw)
    received=raw.get('_window_received_vsync') or {}
    for tid, spans in functions.items():
        name = (raw.get('thread_names') or {}).get(str(tid), '')
        if excluded_jank_thread(name):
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
            if is_aosp and not application_frame_thread(raw,tid):continue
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
    # A dense interval must not lose its long frame behind the first 256
    # short frames. Retain the longest complete overlapping frame while
    # keeping the existing discovery budget and chronological order.
    selected = overlapping[:limit]
    longest=max((row for row in overlapping if row.get('marker_complete',True)),
                key=lambda row:row['end_ns']-row['start_ns'],default=None)
    if limit and longest is not None and longest not in selected:
        selected[-1]=longest
        selected.sort(key=lambda row:(row['start_ns'],row['thread_id']))
    remaining = max(0, limit-len(selected))
    selected = prior[-remaining:]+selected
    return selected, truncated or len(overlapping)>limit or len(prior)>remaining


def _fence_markers(raw, start_ns, end_ns):
    catalog=raw.get('_window_fence_catalog')
    if catalog is None:
        catalog=[]
        if raw.get('_compact_index_path') and not raw.get('_compact_hydrated'):
            from ..trace_streamer import open_fact_index
            with open_fact_index(raw,text_index_factory=CompactTraceIndex) as index:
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


def _plan_interval_chart(trace_first_ns, frames, swaps, fence_markers, start_ns, end_ns, lookback_ns):
    """Select existing main/render/present tracks and preserve the bounded shallow query."""
    # Preserve two preceding complete frames even for a very narrow window.
    beginning = max(0, int(trace_first_ns or 0), start_ns-lookback_ns)
    if frames:beginning=min(beginning,min(frame['start_ns'] for frame in frames))
    # Prefer the main thread that actually drew in the observed interval.
    ranked = Counter(frame['thread_id'] for frame in frames if frame.get('relation') == 'overlap')
    if not ranked:
        ranked = Counter(frame['thread_id'] for frame in frames)
    main_tid = ranked.most_common(1)[0][0] if ranked else None
    render_ids = (swaps or {}).get('thread_ids') or []
    render_tid = (next((row['thread_id'] for row in (swaps or {}).get('markers') or []
                        if row['thread_id'] in render_ids), None)
                  or next(iter(render_ids), None))
    fence_rank = Counter(row['thread_id'] for row in fence_markers)
    fence_tid = fence_rank.most_common(1)[0][0] if fence_rank else None
    tids = list(dict.fromkeys(tid for tid in (main_tid, render_tid, fence_tid) if tid is not None))
    if not tids:
        return None
    queries = [dict(thread_id=int(tid), start_time_us=beginning//1000,
                    end_time_us=max(beginning//1000+1, (end_ns+999)//1000),
                    analysis_depth='shallow', investigation_profile='none',
                    include_frame_trace=True, frame_start_ns=beginning, frame_end_ns=end_ns)
               for tid in tids]
    return IntervalChartPlan(beginning, start_ns, end_ns, main_tid, render_tid, fence_tid, tids, queries)


def _collect_interval_tracks(raw, plan: IntervalChartPlan, backend, facts_query: FactsQuery):
    """Query once and retain only the selected thread tracks, by reference."""
    tids = plan.tids
    facts = facts_query(raw, plan.queries, backend)
    tracks = []
    truncated = False
    for tid, fact in zip(tids, facts):
        chart = fact.get('frame_trace_window') or {}
        tracks.extend(track for track in chart.get('tracks') or []
                      if track.get('thread_key') == str(tid))
        truncated |= bool(chart.get('truncated'))
    return tracks, truncated


def _collect_interval_fence_gaps(raw, plan: IntervalChartPlan, lookback_ns, threshold_ns):
    """Use completed presents from the same stream, retaining catalog hydration order."""
    beginning, fence_tid = plan.beginning, plan.fence_tid
    start_ns, end_ns = plan.start_ns, plan.end_ns
    threshold_ns = threshold_ns if threshold_ns is not None else 2*int(round(1e9/60))
    # Compare completed presents in their own thread/display stream. Keep
    # the previous fence even when it is outside the visible chart.
    _fence_markers(raw, max(0, start_ns-lookback_ns), end_ns)
    fence_groups = defaultdict(list)
    for marker in raw.get('_window_fence_catalog') or []:
        if marker['thread_id'] != fence_tid:
            continue
        match = PRESENT_WAIT.match(marker['name'])
        fence_groups[match.group(1) if match else None].append(
            dict(marker, fence_id=int(match.group(2)) if match else None))
    long_fences = {}
    for markers in fence_groups.values():
        ordered = sorted(markers, key=lambda item: item['end_ns'])
        for previous, current in zip(ordered, ordered[1:]):
            if current['fence_id'] is not None and current['fence_id'] != previous['fence_id']+1:
                continue
            gap_ns = current['end_ns']-previous['end_ns']
            if gap_ns <= threshold_ns or not _overlap(current['start_ns'], current['end_ns'], beginning, end_ns):
                continue
            key = (current['name'], max(beginning, current['start_ns'])-beginning,
                   min(end_ns, current['end_ns'])-beginning)
            long_fences[key] = gap_ns
    return long_fences


def _interval_trace_chart(raw, frames, swaps, fence_markers, start_ns, end_ns,
                          lookback_ns, backend, *, threshold_ns=None, facts_query=None, composition_scopes=(),hit_frames=None,hit_fence=None):
    """Compose bounded fact collection and pure interval chart projection."""
    plan = _plan_interval_chart(raw.get('first_ns'), frames, swaps, fence_markers, start_ns, end_ns, lookback_ns)
    if plan is None:
        return None
    if composition_scopes:
        from dataclasses import replace
        beginning=min([plan.beginning]+[r['start_ns'] for r in composition_scopes])
        right=max([end_ns]+[r['end_ns'] for r in composition_scopes])
        tids=list(dict.fromkeys([tid for tid in (plan.main_tid,plan.render_tid) if tid is not None]+
            [r['thread_id'] for r in composition_scopes]+plan.tids))
        queries=[dict(plan.queries[0],thread_id=tid,start_time_us=beginning//1000,
            end_time_us=(right+999)//1000,frame_start_ns=beginning,frame_end_ns=right,
            _single_thread_scope=True) for tid in tids]
        plan=replace(plan,beginning=beginning,end_ns=right,tids=tids,queries=queries)
    query = query_snapshot if facts_query is None else facts_query
    tracks, truncated = _collect_interval_tracks(raw, plan, backend, query)
    if not tracks:
        return None
    gaps = _collect_interval_fence_gaps(raw, plan, lookback_ns, threshold_ns)
    highlights = ((plan.main_tid, re.compile(_DOFRAME.pattern+'|'+_HM_FRAME.pattern,re.I), '应用绘帧'),
                  (plan.fence_tid, _PRESENT, 'PresentFence 等待'))
    chart=project_interval_chart(plan, tracks, truncated, gaps, highlights)
    selected={(r['thread_id'],r['start_ns'],r['end_ns']) for r in (frames if hit_frames is None else hit_frames)}
    selected_events=set()
    for track in tracks:
        if track.get('kind')!='slice':continue
        for event in track.get('events') or []:
            a=plan.beginning+round(event['start_ms']*1e6);b=plan.beginning+round(event['end_ms']*1e6)
            if any(str(tid)==str(track['thread_key']) and a==left and b==right for tid,left,right in selected):
                selected_events.add(event['id'])
            if (hit_fence and _PRESENT.search(event['name']) and str(track['thread_key'])==str(hit_fence['thread_id']) and
                    event['name']==hit_fence['name'] and b==hit_fence['end_ns']):
                chart['selection_events'].append(dict(id=event['id'],label='命中PresentFence'))
    chart['selection_events']=[item for item in chart['selection_events'] if
        item['label'].startswith(('PresentFence','命中PresentFence')) or item['id'] in selected_events]
    chart['thread_order']=list(map(str,plan.tids))
    if composition_scopes:
        chart['focus']['end_ms']=(end_ns-plan.beginning)/1e6
        chart['interval_regions'][-1]['end_ms']=chart['focus']['end_ms']
    return chart
def _renderthread_swaps(raw, start_ns, end_ns, application_thread_ids=(),
                        application_frames=()):
    """Find submissions inside same-process RenderThread frames with matching IDs.

    eglSwapBuffers means a buffer was submitted, not that a display fence
    actually presented it. The frame-emitting thread and RenderThread must
    have the same observed process identity; names alone do not prove ownership.
    """
    names=raw.get('thread_names') or {}
    render_ids={str(tid) for tid,name in names.items() if 'renderthread' in name.lower()}
    process_ids=raw.get('thread_process_ids') or {}
    owners={str(tid) for tid in application_thread_ids}
    frame_rows=list(application_frames)
    if frame_rows and all(frame.get('platform')=='openharmony' for frame in frame_rows):
        # OH application callbacks feed RS unified rendering, not an app-owned
        # AOSP RenderThread. Equal numeric IDs do not bridge those protocols.
        return dict(status='render_path_not_applicable',markers=[],thread_ids=[],
                    attribution='rs_unified_rendering',marker_available=False,
                    attribution_reason='openharmony_frame_not_aosp_drawframe')
    from ..aosp_frame_identity import frame_id
    frame_rows=[dict(frame,do_frame_vsync_id=identity) if identity is not None else frame
                for frame in frame_rows
                for identity in [frame_id(frame.get('name') or frame.get('function_name'))]]
    resolved=[(str(frame['thread_id']),frame.get('process_id') or
               process_ids.get(str(frame['thread_id']))) for frame in frame_rows]
    resolved.extend((tid,process_ids.get(tid)) for tid in owners
                    if not any(frame_tid==tid for frame_tid,_ in resolved))
    processes={int(pid) for _,pid in resolved if pid}
    aliases=raw.get('_thread_process_aliases') or {}
    processes.update(pid for frame in frame_rows for pid in frame_processes(raw,frame))
    if not owners or not processes or (len(owners)>1 and len(processes)!=1) or any(
            not pid and not aliases.get(tid) for tid,pid in resolved):
        reason=('no_application_frame' if not owners else
                'main_thread_pid_missing' if any(not pid for _,pid in resolved)
                else 'multiple_application_processes')
        return dict(status='application_identity_unresolved',markers=[],thread_ids=[],
                    attribution='application_identity_unresolved',marker_available=False,
                    attribution_reason=reason,
                    missing_owner_tids=sorted({int(tid) for tid,pid in resolved if not pid}))
    application_pid=next(iter(processes)) if len(processes)==1 else None
    catalog=raw.get('_renderthread_swap_catalog')
    if catalog is None:
        all_rows=[];render_frames=[];marker_available=False
        if raw.get('_compact_index_path') and not raw.get('_compact_hydrated'):
            from ..trace_streamer import open_fact_index
            with open_fact_index(raw,text_index_factory=CompactTraceIndex) as index:
                functions=index.function_catalog()
                offsets={row['name_offset'] for row in functions
                         if _SWAP.search(row['name']) or _RENDER_FRAME_ID.search(row['name'])}
                marker_available=any(_SWAP.search(row['name']) for row in functions)
                selected=index.select_functions(offsets) if offsets else []
            for span in selected:
                if _RENDER_FRAME_ID.search(span['function_name']) or _SWAP.search(span['function_name']):
                    item=dict(thread_id=int(span['owner_tid']),name=span['function_name'],
                        start_ns=int(span['start_ns']),end_ns=int(span['end_ns']),
                        process_id=span.get('process_id') or process_ids.get(str(span['owner_tid'])))
                    match=_RENDER_FRAME_ID.search(item['name'])
                    if match:render_frames.append(dict(item,frame_id=match.group(1)))
                    elif _SWAP.search(item['name']):all_rows.append(item)
        else:
            marker_available=any(_SWAP.search(span.get('name') or '') for spans in
                (raw.get('functions') or {}).values() for span in spans)
            for tid,spans in (raw.get('functions') or {}).items():
                for span in spans:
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
                int(process_ids[tid]) in processes}
    owned_rows=[row for row in catalog['markers'] if row.get('process_id') and
                int(row['process_id']) in processes]
    owned_frames=[row for row in catalog['render_frames'] if row.get('process_id') and
                  int(row['process_id']) in processes and str(row['thread_id']) not in owners]
    # An unnumbered window may still observe an owned submission, but it
    # cannot be advertised as a doFrame/DrawFrame pair.
    render_ids.update(str(row['thread_id']) for row in owned_rows
                      if 'renderthread' in names.get(str(row['thread_id']),'').lower()
                      and str(row['thread_id']) not in owners)
    render_ids.update(str(row['thread_id']) for row in owned_frames)
    owned_rows=[row for row in owned_rows if str(row['thread_id']) in render_ids]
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
                    row['frame_id']==str(identity) and int(row['process_id']) in frame_processes(raw,frame)
                    and row['start_ns']>=frame['start_ns']
                    and row['start_ns']<end_ns]
            ambiguous=len({row['process_id'] for row in linked})>1
            if ambiguous:linked=[]
            # Multiple render stages with the same ID are retained; submission
            # markers must be contained in a matched stage on that same TID.
            submitted=[marker for marker in owned_rows if any(
                marker['thread_id']==render['thread_id'] and
                marker.get('process_id')==render.get('process_id') and
                render['start_ns']<=marker['start_ns'] and marker['end_ns']<=render['end_ns']
                for render in linked)]
            for marker in submitted:
                key=(marker['thread_id'],marker['start_ns'],marker['end_ns'],marker['name'])
                if key not in seen:
                    seen.add(key);rows.append(dict(marker,frame_id=str(identity)))
            frame_submissions.append(dict(frame_id=str(identity) if identity is not None else None,
                thread_id=frame['thread_id'],start_ns=frame['start_ns'],end_ns=frame['end_ns'],
                status=('frame_id_missing' if identity is None else
                        'render_identity_ambiguous' if ambiguous else
                        'submitted' if submitted else 'no_buffer_submission_observed' if linked
                        else 'render_frame_not_observed'),
                render_frames=linked,submission_count=len(submitted)))
    return dict(status='observed' if rows else 'not_observed',markers=rows,
                window_markers=window_rows,association=association,frame_submissions=frame_submissions,
                frame_id_link_available=bool(owned_frames),
                thread_ids=sorted(int(tid) for tid in render_ids),
                marker_available=bool(owned_rows),application_pid=application_pid,
                application_pids=sorted(processes),
                process_resolution='frame_process_and_recorded_tid_aliases' if any(
                    str(frame['thread_id']) in aliases for frame in frame_rows) else 'frame_process',
                application_thread_ids=sorted(int(tid) for tid in owners),attribution='same_process')


def _window_frame_decision(frames,start_ns,end_ns,refresh_hz):
    from ..analysis.fence_chain import application_window_indices
    period=int(round(1e9/float(refresh_hz or 60)));threshold=_refresh_threshold_ns(refresh_hz)
    span,p,c,prior=application_window_indices(frames,start_ns,end_ns,threshold)
    decision=dict(kind='short_frames' if frames else 'no_frame',representative=None,
        threshold_ns=threshold,refresh_period_ns=period)
    if span>=0:
        frame=frames[span];left=frames[prior]['end_ns'] if prior>=0 else frame['start_ns']
        decision.update(kind='long_frame',basis='frame_duration',representative=frame,
            analysis_interval=dict(start_ns=left,end_ns=frame['end_ns'],interval_ns=frame['end_ns']-left,
                basis='previous_frame_end_to_current_frame_end' if prior>=0 else 'frame_duration'),
            interval=dict(start_ns=frame['start_ns'],end_ns=frame['end_ns'],
                interval_ns=frame['end_ns']-frame['start_ns'],observation_overlap_ns=frame.get('overlap_ns',0)))
    elif p>=0:
        a=frames[p]['start_ns'];b=frames[c]['start_ns']
        decision.update(basis='frame_interval',interval=dict(previous=frames[p],current=frames[c],
            start_ns=a,end_ns=b,interval_ns=b-a,observation_overlap_ns=_overlap(a,b,start_ns,end_ns)))
    return decision




def _fence_frame_decision(raw,frames,start_ns,end_ns,lookback_ns,decision):
    """Historic app-side association; C++ owns gap and candidate admission."""
    if decision['kind']=='long_frame':return decision
    from ..analysis.fence_chain import legacy_fence_indices
    endpoints=[];displays={};refresh={}
    for marker in _fence_markers(raw,max(0,start_ns-lookback_ns),end_ns+2*decision['refresh_period_ns']):
        match=PRESENT_WAIT.match(marker['name']);display=match.group(1) if match else None
        code=displays.setdefault((0,display),len(displays))
        endpoints.append((marker['thread_id'],code,int(match.group(2)) if match else -1,
            marker['start_ns'],marker['end_ns'],0,1,0))
    for signal in raw.get('present_signals') or []:
        if signal.get('virtual_display') or signal.get('fence_kind','present')!='present' or signal.get('sequence_id') is None:continue
        code=displays.setdefault((1,signal.get('display_id')),len(displays))
        hz=refresh.setdefault(signal.get('refresh_hz'),len(refresh))
        valid=not(signal.get('active_range_known') is False or signal.get('idle') or signal.get('intentional_frame_limit'))
        stamp=int(signal['signal_ns'])
        endpoints.append((signal.get('thread_id') if signal.get('thread_id') is not None else -1,
            code,int(signal['sequence_id']),stamp,stamp,1,int(valid),hz))
    selected,a,b,anchor,kind,tid,p1,p2=legacy_fence_indices(frames,endpoints,start_ns,end_ns,decision['threshold_ns'])
    if a<0:return decision
    source,semantics=('present_fence_wait_returns','wait_return_upper_bound') if kind==0 else (
        ('present_fence_wait','wait_slice') if kind==1 else ('present_fence_signals','signal_time'))
    gap=dict(start_ns=a,end_ns=b,anchor_ns=anchor,duration_ns=b-a,source=source,
        timestamp_semantics=semantics,presentation_status='observed' if kind==2 else 'candidate')
    if tid>=0:gap['thread_id']=tid
    if selected<0:return dict(decision,present_fence_gap=gap,association_status='unattributed',presentation_status=gap['presentation_status'])
    frame=frames[selected]
    return dict(decision,kind='fence_frame',basis='present_fence_gap',representative=frame,present_fence_gap=gap,
        association='next_present_fence_after_application_frame',association_status='temporal_default',
        candidate_frames=[frame]+[frames[i] for i in (p1,p2) if i>=0],
        interval=dict(start_ns=frame['start_ns'],end_ns=frame['end_ns'],interval_ns=frame['end_ns']-frame['start_ns']))


def _window_frame_ids(frames, decision):
    """Report Trace-backed frame identities, never the Excel row number."""
    overlapping=[row for row in frames if row.get('relation')=='overlap']
    representative=(decision or {}).get('representative')
    selected=([representative] if representative and
              representative.get('relation')=='prior' else [])+overlapping
    if (decision or {}).get('gap_scope') and representative:selected=[representative]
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
    from ..analysis.fence_chain import window_submission_status
    encoded=swaps if swaps.get('frame_submissions') else dict(swaps,frame_submissions=[
        dict(frame,status='submitted' if index in submitted else 'no_buffer_submission_observed')
        for index,frame in enumerate(observed)])
    if window_submission_status(observed,encoded)!='preceding_not_submitted':return None
    first=min(submitted)
    earlier=[frame for index,frame in enumerate(observed[:-1]) if index not in submitted]
    if not earlier:return None
    if any(not frame.get('marker_complete',True) or
           frame['end_ns']>observed[index+1]['start_ns']
           for index,frame in enumerate(observed[:-1])):
        return None
    def identity(frame):
        value=frame.get('do_frame_vsync_id')
        return str(value if value is not None else frame.get('frame_id') or frame['start_ns'])
    return dict(status='preceding_frames_not_submitted',count=len(earlier),
        frame_ids=[identity(frame) for frame in earlier],
        first_submitted_frame_id=identity(observed[first]),
        last_submitted_frame_id=identity(observed[-1]),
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












def _fence_application_scope(raw,start_ns,end_ns,threshold_ns,frame_platform):
    """Ask the kernel which application frames an over-threshold fence gap points back to.

    Discovery inside the search band is broad on purpose; the band only bounds
    how far the reverse lookup may reach, it never becomes the analysis scope.
    """
    from ..analysis.fence_chain import fence_application_range
    appframes,_=_candidate_frames(raw,max(0,start_ns-_FENCE_SCOPE_SEARCH_NS),end_ns,
        limit=1_000_000,frame_platform=frame_platform)
    return fence_application_range(raw,appframes,start_ns,end_ns,threshold_ns)


def _frame_scope_record(scope):
    """Compact JSON-stable audit of where the analysis scope came from."""
    def identity(row):
        return None if not row else dict(thread_id=int(row['thread_id']),name=str(row.get('name') or ''),
            start_ns=int(row['start_ns']),end_ns=int(row['end_ns']))
    return dict(status=int(scope['status']),range_start_ns=int(scope['range_start_ns']),
        range_end_ns=int(scope['range_end_ns']),gap_start_ns=int(scope['gap_start_ns']),
        gap_end_ns=int(scope['gap_end_ns']),frame_a=identity(scope.get('frame_a')),
        frame_b=identity(scope.get('frame_b')),anchor_a=identity(scope.get('anchor_a')),
        anchor_b=identity(scope.get('anchor_b')),composition_a=identity(scope.get('composition_a')),
        composition_b=identity(scope.get('composition_b')),lookback_fence=identity(scope.get('lookback_fence')))






















def run_window_workbook(workbook_path, workspace, *, kind, download_workers=4,
                        trace_workers=2, backend='numpy', config_path=None, app_name=None,
                        frame_platform='all', trace_root=None):
    rows=read_windows(workbook_path,default_application=app_name,trace_root=trace_root)
    return run_window_rows(rows,workspace,kind=kind,download_workers=download_workers,
        trace_workers=trace_workers,backend=backend,config_path=config_path,frame_platform=frame_platform)


def run_window_rows(input_rows, workspace, *, kind, download_workers=4,trace_workers=2,
                    backend='numpy',config_path=None,frame_platform='all',analysis_config=None,
                    completed_batches=None,on_batch=None,cancelled=lambda:False,allow_partial=False,publication_guard=None,on_result=None):
    """Compatibility entry delegates a complete window unit to C++."""
    from contextlib import nullcontext
    from .configuration import load_configuration
    from .native_execution import run_rows
    from perfsage.output_branding import report_path
    if kind not in ('fence-gap','startup'):raise ValueError('kind must be fence-gap or startup')
    if frame_platform not in ('all','aosp','harmony','guest'):
        raise ValueError('frame_platform must be all, aosp, harmony or guest')
    config=dict(analysis_config) if analysis_config is not None else load_configuration(config_path)
    config['frame_platform']=frame_platform
    config['_scheduler_platform']=frame_platform
    run_rows(input_rows,workspace,kind=kind,configuration=config,workers=trace_workers,
        cancelled=cancelled,publication_guard=publication_guard or nullcontext,
        completed_batches=completed_batches,on_batch=on_batch,on_result=on_result,
        download_workers=download_workers,allow_partial=allow_partial)
    return report_path(workspace)


from .window_legacy_html import _html, _html_content


def _analyze_one_trace(path, rows, kind, config, backend, frame_platform='all', *,
                       cancelled=lambda:False, **legacy_capabilities):
    """Compatibility input adapter to the same complete native window unit.

    It cannot accept injected Python parsers, query ports or root analyzers.
    Saved result/report readers do not need any of those solver capabilities.
    """
    if legacy_capabilities:
        raise ValueError('Python window solver capabilities are retired; use the native unit boundary')
    from tempfile import TemporaryDirectory
    from .native_execution import run_rows
    root=Path(config.get('_workspace') or Path.cwd()/'outputs'/'native-window-adapter').resolve()
    root.mkdir(parents=True,exist_ok=True)
    prepared=[dict(row,trace=str(Path(path).resolve())) for row in rows]
    options=dict(config,frame_platform=frame_platform)
    with TemporaryDirectory(prefix='window-',dir=str(root)) as directory:
        result=run_rows(prepared,directory,kind=kind,configuration=options,workers=1,cancelled=cancelled)
        return result['windows']


def _fence_gap_threshold_ns(request, frame_decision):
    """Task-level fence gap threshold, compared against two consecutive fence end times.

    Only this comparison changes: the frame-window decision and the fence frame
    selection keep using the refresh-derived period.
    """
    value=getattr(request,'fence_gap_ms',None)
    return frame_decision['threshold_ns'] if value is None else int(round(float(value)*1_000_000))
