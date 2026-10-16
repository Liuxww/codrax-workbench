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
from perfsage.fact_query import FactsQuery
from .window_projection import (project_frame_detail, project_ranked_thread_evidence,
                                project_window_result, project_interval_chart)
from .window_pipeline import (TraceBounds, WindowTrace, WindowRequest, TraceLoader,
                              FrameAnalyzer, WindowSelection, AnalyzedCandidates,
                              RankedCandidates, IntervalEvidence, WindowExperience,
                              FrameChartProjector, TraceBoundsReader, IntervalChartPlan, overlap_ns as _overlap)
from typing import List, Dict, Any, Optional
from perfsage.native_trace import CompactTraceIndex
from perfsage.sys_trace import event_time_bounds_ns
from .configuration import load_configuration
from .engine import _parse_source
from .experience_impact import classify_experience
from .importer import scan
from ..analysis.pipeline import (analyze_observation, analysis_policy,
                                interval_image_work_hypotheses, interval_network_hypotheses)
from ..analysis.results import _hypothesis_title
from .jank_detection import HM_RECEIVE_VSYNC, PRESENT_WAIT, excluded_jank_thread
from ..aosp_frame_identity import application_frame_thread
from .application_scope import recover_frame_thread_names
from .legacy_report_adapter import _marked_frame_trace_window
from .trace_converter import validate_config as validate_conversion
from .window_inputs import acquire_traces, read_windows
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


def _window_frame_decision_oracle(frames,start_ns,end_ns,refresh_hz):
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
        if excluded_jank_thread(thread_name):
            continue
        activity = sum(_overlap(int(row[0]), int(row[1]), start_ns, end_ns)
                       for row in intervals if row[2] in ('running', 'runnable', 'd', 'io'))
        if activity:
            ranked.append((activity, int(tid), thread_name))
    ranked.sort(key=lambda row: (-row[0], row[1]))
    return [dict(thread_id=tid, thread_name=name, start_ns=start_ns, end_ns=end_ns,
                 overlap_ns=active, name='区间内活跃线程', marker_complete=False)
            for active, tid, name in ranked[:limit]]


def _load_window_trace(path, config) -> WindowTrace:
    staged=config.get('_staged_source')
    sources = [] if staged else scan([path], workers=1, max_bytes=int(config['budgets']['max_trace_bytes']),
                   trace_conversion=validate_conversion(config.get('trace_conversion')),
                   immutable_sources={key:row['file_identity'] for key,row in (config.get('source_contexts') or {}).items() if row.get('file_identity')})
    source = staged if staged else sources[0].to_dict()
    if source['status'] not in ('observed','discovered'):
        raise ValueError('Trace is not readable: %s (%s)' % (path, source['format']))
    limits = dict(
        max_bytes=int(config['budgets']['max_trace_bytes']),
        max_events=int(config['budgets']['max_events_per_trace']),
        compact_direct_max_bytes=int(config['budgets'].get('compact_direct_max_bytes', 8388608)),
        trace_conversion=config['trace_conversion'],
        trace_streamer=config.get('trace_streamer'),
        function_candidate_policy=config.get('function_candidate_policy'),
        present_fence_adapter=(config.get('present_fence') or {}).get('adapter') or {})
    cache_root = Path(config['_workspace']) / 'trace-parse-cache'
    cache_root.mkdir(parents=True, exist_ok=True)
    cache_path = cache_root / (source['sha256'] + '.sqlite')
    _, raw, parse_status = _parse_source((source, cache_path, limits))
    if raw is None:
        raise ValueError('Trace parse failed: %s' % parse_status.get('error', 'unknown error'))
    recover_frame_thread_names(raw,source.get('path',path))
    raw_policy = analysis_policy(config, 'window')
    return WindowTrace(path, source, raw, raw_policy,
                       TraceBounds(raw.get('first_ns'), raw.get('last_ns'),
                                   physical_checked=raw.get('_fact_index_kind')=='trace_streamer'))


def _outside_window_result(trace: WindowTrace, request: WindowRequest,
                           bounds_reader: TraceBoundsReader):
    source, path, window = trace.source, trace.path, request.window
    start_ns, end_ns = request.start_ns, request.end_ns
    trace_first, trace_last = trace.bounds.trace_first, trace.bounds.trace_last
    physical_checked = trace.bounds.physical_checked
    # The trace bound is an event timestamp, not an interval end.  A
    # window containing the final event is still inside the trace.
    outside = (trace_first is not None and trace_last is not None and
               (end_ns <= trace_first or start_ns > trace_last))
    if outside and source['format'] == 'openharmony_sys' and not physical_checked:
        physical_checked = True
        physical_first, physical_last = bounds_reader(path)
        if physical_first is not None:
            trace_first = min(trace_first, physical_first)
            trace_last = max(trace_last, physical_last)
            outside = end_ns <= trace_first or start_ns > trace_last
    trace.bounds.trace_first = trace_first
    trace.bounds.trace_last = trace_last
    trace.bounds.physical_checked = physical_checked
    if outside:
        bounds_ms = (trace_first/1_000_000, trace_last/1_000_000)
        LOG.warning('stage=interval_trace status=outside_trace row=%d '
                    'input_ms=%s..%s trace_ms=%s..%s format=%s',
                    window['row'], window['start_ms'], window['end_ms'],
                    *bounds_ms, source['format'])
        return dict(window=window, status='outside_trace', conclusion='时间区间不在 Trace 内',
                    trace_bounds_ms=bounds_ms,
                    frame_count=0, details=[], findings=[], fence_markers=[])
    return None


def _discover_window_frames(request,raw,lookback_ns):
    return (_relevant_frames(raw,request.start_ns,request.end_ns,lookback_ns=lookback_ns,
                            frame_platform=request.frame_platform) if request.kind=='fence-gap' else
            _candidate_frames(raw,request.start_ns,request.end_ns,frame_platform=request.frame_platform))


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


def _select_window_scope(request: WindowRequest, trace: WindowTrace, *, facts_query=None) -> WindowSelection:
    raw=trace.raw;start_ns=request.start_ns;end_ns=request.end_ns
    lookback_ns=3*int(round(1e9/float(request.refresh_hz)))
    if request.kind=='fence-gap':
        platform='aosp' if request.frame_platform=='guest' else request.frame_platform
        harmony=raw.get('_analysis_platform',request.frame_platform) in ('guest','harmony','openharmony')
        # Locate the observed adjacent presentation first. Actual Harmony VSync
        # opportunities below decide admission; the configured Android period
        # must not hide a gap on a faster or variable-rate Harmony display.
        scope=_fence_application_scope(raw,start_ns,end_ns,1 if harmony else _refresh_threshold_ns(request.refresh_hz),platform)
        # A fence-derived range replaces the fixed lookback; without one the
        # established lookback stands, and the origin stays explicit.
        located=scope['status']==0
        left,right=(int(scope['range_start_ns']),int(scope['range_end_ns'])) if located else (start_ns,end_ns)
        frames,truncated=_relevant_frames(raw,left,right,lookback_ns=lookback_ns,frame_platform=platform)
        if located:
            frames=[frame for frame in frames if left<=frame['start_ns'] and frame['end_ns']<=right
                    and frame['thread_id']==scope['frame_b']['thread_id']]
        decision=_window_frame_decision(frames,left,right,request.refresh_hz)
        decision.update(frame_scope_source='fence_reverse_range' if located else 'fixed_lookback_fallback',
            frame_scope=_frame_scope_record(scope))
        if located:decision['application_discovery_interval']=dict(start_ns=left,end_ns=right)
        decision=_fence_frame_decision(raw,frames,start_ns,end_ns,lookback_ns,decision)
        from ..analysis.fence_chain import composition_scopes,delivery_cycles
        all_compositions=composition_scopes(raw,frames,raw.get('_analysis_platform',request.frame_platform)) if frames else []
        delivery_submissions=_renderthread_swaps(raw,min([start_ns]+[r['start_ns'] for r in frames]),
            max([end_ns]+[r['end_ns'] for r in frames]),application_thread_ids=[r['thread_id'] for r in frames],application_frames=frames) if harmony else {}
        delivery=delivery_cycles(raw,frames,all_compositions,scope,delivery_submissions,int(round(1e9/float(request.refresh_hz)))) if harmony else None
        if delivery is not None:decision['delivery_cycles']=delivery
        if harmony and located:
            decision['present_fence_gap']=dict(start_ns=scope['gap_start_ns'],end_ns=scope['gap_end_ns'],
                duration_ns=scope['gap_end_ns']-scope['gap_start_ns'],source='harmony_present_anchors',
                timestamp_semantics='wait_return_upper_bound_or_composition_proxy')
        decision['chart_composition_scopes']=[item for linked in all_compositions for item in linked]
        from ..analysis.fence_chain import catalogue
        for marker in catalogue(raw):
            if (marker['thread_name'].startswith('CompThread') and re.search(r'\bcommitlayers\s+rate\s*:',marker['name'],re.I)
                    and marker['start_ns']<end_ns and marker['end_ns']>max(0,start_ns-lookback_ns)):
                decision['chart_composition_scopes'].append(marker)
        decision['chart_composition_scopes']=list({(r['thread_id'],r['start_ns'],r['end_ns']):r
            for r in decision['chart_composition_scopes']}.values())
        if frames and harmony:
            chosen=delivery['selected_frame']
            if chosen>=0:
                frame=frames[chosen]
                extent=dict(start_ns=frame['start_ns'],end_ns=frame['end_ns'],interval_ns=frame['end_ns']-frame['start_ns'])
                decision.update(kind='long_frame',representative=frame,interval=extent,analysis_interval=extent,
                                basis='delivery_cycles',candidate_frames=[frame],drawing_duration_ns=frame['end_ns']-frame['start_ns'])
                decision.pop('gap_scope',None)
            else:
                decision.update(kind='short_frames',representative=None,candidate_frames=frames,basis='harmony_vsync_sequence')
                decision.pop('gap_scope',None)
        if facts_query is not None:
            from .window_gap_scope import extend_busy_gap
            decision=extend_busy_gap(raw,frames,decision,facts_query,request.backend,
                lower_bound_ns=left if located else None)
        interval=decision.get('analysis_interval') or decision.get('interval')
        ownership=decision.get('candidate_frames') or ([decision['representative']] if decision['kind']=='long_frame' else []) or [r for r in frames if r.get('relation')=='overlap'] or frames[-1:]
        end=max(end_ns,decision['representative']['end_ns']) if decision.get('gap_scope') else end_ns
        swaps=_renderthread_swaps(raw,min([start_ns]+[r['start_ns'] for r in frames]),end,
            application_thread_ids=[r['thread_id'] for r in ownership],application_frames=ownership)
        from ..analysis.fence_chain import window_submission_status
        decision['submission_classification']=window_submission_status(ownership,swaps,long_frame=decision['kind']=='long_frame')
        sequence=_preceding_unsubmitted_frames(frames,swaps,left,right) if decision['kind'] in ('short_frames','fence_frame') else None
        candidates=[decision['representative']] if decision['kind']=='long_frame' else ownership if decision['kind'] in ('short_frames','fence_frame') else []
        bounds=[(interval['start_ns'],interval['end_ns']) if decision['kind']=='long_frame' else (r['start_ns'],r['end_ns']) for r in candidates]
        queries=[dict(thread_id=r['thread_id'],start_time_us=a//1000,end_time_us=max(a//1000+1,(b+999)//1000),
            frame_start_ns=a,frame_end_ns=b,frame_vsync_id=r.get('do_frame_vsync_id'),
            analysis_depth='deep' if decision['kind']=='long_frame' else 'shallow',
            include_scheduler_transitions=True,include_frame_trace=True,max_wakeup_depth=8,max_wakeup_nodes=256,
            **({} if decision['kind']=='long_frame' else dict(investigation_profile='none'))) for r,(a,b) in zip(candidates,bounds)]
        associated_by_frame={(r['thread_id'],r['start_ns'],r['end_ns']):linked for r,linked in zip(frames,all_compositions)}
        associated=[associated_by_frame.get((r['thread_id'],r['start_ns'],r['end_ns']),[]) for r in candidates]
        submissions={(row['thread_id'],row['start_ns'],row['end_ns']):row for row in swaps.get('frame_submissions') or []}
        for query,frame,scopes in zip(queries,candidates,associated):
            submission=submissions.get((frame['thread_id'],frame['start_ns'],frame['end_ns'])) or {}
            if scopes and submission.get('render_frames'):query['_frame_composition_scopes']=scopes
            elif not submission.get('render_frames'):query['_single_thread_scope']=True
        decision.update(frame_search_status='found' if frames else 'not_found',frame_search_source='application_frames',
            frame_location_source='legacy_fence' if decision.get('present_fence_gap') else 'application_markers')
        return WindowSelection(interval,bounds,candidates,_fence_markers(raw,start_ns,end_ns),decision,
            _window_frame_ids(frames,decision),frames,lookback_ns,ownership,
            [s for s in raw.get('present_signals') or [] if start_ns<=int(s['signal_ns'])<end_ns],queries,sequence,swaps,truncated)
    frames,truncated=_candidate_frames(raw,start_ns,end_ns,frame_platform=request.frame_platform)
    candidates=frames or (_fallback_threads(raw,start_ns,end_ns) if request.frame_platform!='aosp' else [])
    bounds=[(max(frame['start_ns'],start_ns),min(frame['end_ns'],end_ns)) for frame in candidates]
    queries=[dict(thread_id=frame['thread_id'],start_time_us=a//1000,
        end_time_us=max(a//1000+1,(b+999)//1000),analysis_depth='deep',
        max_wakeup_depth=8,max_wakeup_nodes=256,include_scheduler_transitions=True,
        include_frame_trace=False,frame_start_ns=a,frame_end_ns=b)
        for frame,(a,b) in zip(candidates,bounds)]
    return WindowSelection(None,bounds,candidates,_fence_markers(raw,start_ns,end_ns),None,[],frames,
        lookback_ns,[],[],queries,None,None,truncated)


def _analyze_window_candidates(request: WindowRequest, selection: WindowSelection, facts_query: FactsQuery, frame_analyzer: FrameAnalyzer, trace: WindowTrace,
                               chart_projector: FrameChartProjector) -> AnalyzedCandidates:
    backend = request.backend
    bounds = selection.bounds
    candidates = selection.candidates
    frame_decision = selection.frame_decision
    kind = request.kind
    policy = trace.policy
    queries = selection.queries
    raw = trace.raw
    window = request.window
    facts = facts_query(raw, queries, backend) if queries else []
    details = []
    inputs=[]
    for frame, (left, right), fact in zip(candidates, bounds, facts):
        left,right=fact.get('frame_analysis_interval_ns') or (left,right)
        observation = dict(thread_id=frame['thread_id'],
                           start_ns=left, end_ns=right, result=fact,
                           scope=dict(platform=frame.get('platform'),
                                      do_frame_vsync_id=frame.get('do_frame_vsync_id')),
                           observation_id='%s:%s:%s' % (window['row'], frame['thread_id'], frame['start_ns']))
        window_policy = policy
        if kind == 'fence-gap' and frame_decision['kind'] in ('long_frame', 'fence_frame'):
            window_policy = dict(policy, supply_threshold_ms=2 *
                                 frame_decision['refresh_period_ns']/1_000_000)
        inputs.append((frame,fact,observation,window_policy))
    batch=None
    if frame_decision and 'reverse_chains' in frame_decision and frame_analyzer is analyze_observation:
        from ..analysis.pipeline import observation_hypotheses_many
        batch=observation_hypotheses_many([(observation,request.constraints,policy)
            for frame,fact,observation,policy in inputs])
    for index,(frame,fact,observation,window_policy) in enumerate(inputs):
        hypotheses=([] if kind=='fence-gap' and frame_decision['kind'] in ('short_frames','fence_frame') else
                    batch[index]['hypotheses'] if batch is not None else frame_analyzer(observation,fact,policy=window_policy)[0])
        hypothesis = hypotheses[0] if hypotheses else {}
        details.append(project_frame_detail(frame, fact, hypothesis, observation, chart_projector))
    related=[]
    if frame_decision and 'associated_chains' in frame_decision:
        from .window_fence_chain import analyze_related
        related=analyze_related(request,trace,selection,facts_query,frame_analyzer,chart_projector)
    unresolved_diagnostics = [dict(thread_id=item['frame']['thread_id'],
                                   thread_name=item['frame'].get('thread_name'),
                                   start_ns=item['frame']['start_ns'], end_ns=item['frame']['end_ns'],
                                   mechanism=item.get('mechanism'), status=item.get('evidence_status'),
                                   reason=item.get('reason') or '分析未返回具体原因',
                                   sleep_detail=item['hypothesis'].get('sleep_detail'))
                              for item in details if item['evidence_status'] != 'supported']
    return AnalyzedCandidates(
        details=details,
        unresolved_diagnostics=unresolved_diagnostics,
        related_details=related,
    )


def _rank_window_candidates(selection: WindowSelection, analyzed: AnalyzedCandidates, request: WindowRequest) -> RankedCandidates:
    analysis_interval = selection.analysis_interval
    details = analyzed.details
    frame_decision = selection.frame_decision
    frame_ids = selection.frame_ids
    frames = selection.frames
    kind = request.kind
    if frame_decision and 'reverse_chains' in frame_decision:
        from .window_fence_chain import rank
        from ..analysis.fence_chain import explanation_coverage
        ranked=rank(details,frame_decision)
        frame_decision['explanation_coverage']=explanation_coverage(ranked,frame_decision['gap_duration_ns'])
        return RankedCandidates(ranked,frame_ids,None)
    if kind == 'fence-gap' and frame_decision['kind'] == 'fence_frame':
        supported_main = [item for item in details if item['evidence_status'] == 'supported'
                          and item['frame'].get('role') not in ('render_thread', 'presentation_service')]
        if supported_main:
            primary = max(supported_main, key=lambda item: item['impact_ms'])
            details.remove(primary)
            details.insert(0, primary)
            selected = primary['frame']
            frame_decision['representative'] = selected
            frame_decision['interval'] = dict(start_ns=selected['start_ns'], end_ns=selected['end_ns'],
                                              interval_ns=selected['end_ns']-selected['start_ns'])
            frame_ids = _window_frame_ids(frames, frame_decision)
    thread_interaction = None
    if kind == 'fence-gap' and frame_decision['kind'] in ('long_frame', 'fence_frame') and \
            any(item['frame'].get('role') == 'render_thread' and
                item['frame']['start_ns'] == analysis_interval['start_ns'] and
                item['frame']['end_ns'] == analysis_interval['end_ns']
                for item in details):
        main_detail = details[0]
        main_calls = main_detail['result'].get('functions') or []
        post_wait = any(_POST_AND_WAIT.search(str(call.get('name') or ''))
                        for call in main_calls)
        details.sort(key=lambda item: (item['evidence_status'] == 'supported',
                                       bool(post_wait and item['frame'].get(
                                           'role') == 'render_thread'),
                                       item['impact_ms']), reverse=True)
        primary = details[0]
        thread_interaction = dict(status=('post_and_wait_observed' if post_wait else
                                          'same_process_threads_observed'),
                                  main_thread_id=main_detail['frame']['thread_id'],
                                  render_thread_id=next(item['frame']['thread_id'] for item in details
                                                        if item['frame'].get('role') == 'render_thread'))
        primary['post_and_wait_observed'] = post_wait
    return RankedCandidates(
        details=details,
        frame_ids=frame_ids,
        thread_interaction=thread_interaction,
    )


def _group_window_findings(ranked: RankedCandidates, selection: WindowSelection, request: WindowRequest):
    if selection.frame_decision and 'reverse_chains' in selection.frame_decision:
        from .window_fence_chain import findings
        return findings(ranked.details)
    details = [detail for detail in ranked.details
               if detail['frame'].get('role') != 'presentation_service']
    frame_decision = selection.frame_decision
    frames = selection.frames
    kind = request.kind
    grouped = defaultdict(lambda: dict(affected_frames=0, impact_ms=0.0))
    for detail in (details[:1] if kind == 'fence-gap' and
                   frame_decision['kind'] in ('long_frame', 'fence_frame') else details):
        if detail['conclusion'] == '原因待确认' or (kind == 'fence-gap' and not frames):
            continue
        item = grouped[detail['conclusion']]
        item['affected_frames'] += 1
        item['impact_ms'] += detail['impact_ms']
    findings = [dict(conclusion=title, affected_frames=value['affected_frames'],
                     impact_ms=round(value['impact_ms'], 3))
                for title, value in grouped.items()]
    findings.sort(key=lambda item: (-item['affected_frames'], -
                                    item['impact_ms'], item['conclusion']))
    return findings


def _fence_gap_threshold_ns(request, frame_decision):
    """Task-level fence gap threshold, compared against two consecutive fence end times.

    Only this comparison changes: the frame-window decision and the fence frame
    selection keep using the refresh-derived period.
    """
    value=getattr(request,'fence_gap_ms',None)
    return frame_decision['threshold_ns'] if value is None else int(round(float(value)*1_000_000))


def _collect_window_interval(request: WindowRequest, facts_query: FactsQuery, selection: WindowSelection, trace: WindowTrace) -> IntervalEvidence:
    if selection.frame_decision and 'reverse_chains' in selection.frame_decision:
        decision=selection.frame_decision
        chains=decision['reverse_chains']
        extra={row['thread_id']:row for chain in chains for row in chain['hops']+[chain['fence']]}
        if not chains:
            extra={row['thread_id']:row for item in decision['composition_inventory'] for row in item['observed_hops']}
            if extra:
                values=facts_query(trace.raw,[dict(thread_id=tid,start_time_us=request.start_ns//1000,
                    end_time_us=(request.end_ns+999)//1000,frame_start_ns=request.start_ns,frame_end_ns=request.end_ns,
                    analysis_depth='shallow',investigation_profile='none',include_frame_trace=True,_single_thread_scope=True)
                    for tid in extra],request.backend)
                decision['chart_evidence']=[dict(frame=dict(row,start_ns=request.start_ns,end_ns=request.end_ns,chain_index=-1),
                    result=fact,trace_evidence=None,chart_only=True) for row,fact in zip(extra.values(),values)]
        if extra and chains:
            left=min([request.start_ns]+[chain['start_ns'] for chain in chains]+
                [max(0,chain['fence_gap']['start_ns']-selection.lookback_ns) for chain in chains if chain['fence_gap']['start_ns']>=0])
            right=max([request.end_ns]+[chain['end_ns'] for chain in chains])
            values=facts_query(trace.raw,[dict(thread_id=tid,start_time_us=left//1000,end_time_us=(right+999)//1000,
                frame_start_ns=left,frame_end_ns=right,analysis_depth='shallow',investigation_profile='none',
                include_frame_trace=True,_single_thread_scope=True) for tid in extra],request.backend)
            decision['chart_evidence']=[dict(frame=dict(row,start_ns=left,end_ns=right,
                chain_index=next(chain['application']['chain_index'] for chain in chains if row in chain['hops']+[chain['fence']])),
                result=fact,trace_evidence=None,chart_only=True) for row,fact in zip(extra.values(),values)]
        if decision['selection_mode']!='multi_frame':
            return IntervalEvidence([],[],None,len(decision['composition_inventory']),None,[],0)
    backend = request.backend
    end_ns = ((selection.frame_decision or {}).get('application_discovery_interval') or {}).get('end_ns',request.end_ns)
    frame_decision = selection.frame_decision
    frames = selection.frames
    kind = request.kind
    lookback_ns = 0 if (selection.frame_decision or {}).get('frame_scope_source')=='fence_reverse_range' else selection.lookback_ns
    ownership_frames = selection.ownership_frames
    policy = trace.policy
    raw = trace.raw
    start_ns = ((selection.frame_decision or {}).get('application_discovery_interval') or {}).get('start_ns',request.start_ns)
    swaps = selection.swaps
    gap_analysis = None
    in_window_count = sum(frame.get('relation') == 'overlap' for frame in frames)
    preceding_count = sum(frame.get('relation') == 'prior' for frame in frames)
    interval_trace_evidence = None
    interval_work = []
    explanations = []
    explanation_diagnostics = []
    if kind == 'fence-gap':
        composition_by_owner=defaultdict(dict)
        for query in selection.queries:
            for scope in query.get('_frame_composition_scopes') or []:
                composition_by_owner[query['thread_id']][(scope['thread_id'],scope['start_ns'],scope['end_ns'])]=scope
        compositions=frame_decision.get('chart_composition_scopes') or [scope for scopes in composition_by_owner.values() for scope in scopes.values()]
        if frame_decision.get('frame_scope_source')=='fence_reverse_range':
            compositions=[dict(scope,start_ns=max(start_ns,scope['start_ns'])) for scope in compositions if scope['end_ns']>start_ns]
        context_fences = _fence_markers(raw, max(0, start_ns-lookback_ns), end_ns)
        interval_chart = _interval_trace_chart(raw, frames, swaps, context_fences,
                                               start_ns, end_ns, lookback_ns, backend,
                                               threshold_ns=_fence_gap_threshold_ns(request,frame_decision),
                                               facts_query=facts_query,composition_scopes=compositions,
                                               hit_frames=([frame_decision['representative']] if frame_decision['kind']=='long_frame' else ownership_frames),
                                               hit_fence=(frame_decision.get('frame_scope') or {}).get('anchor_b'))
        if interval_chart:
            interval_trace_evidence = dict(title='区间及前序 Trace 证据',
                                           description='同一时间轴对照应用主线程、同进程 RenderThread 与 PresentFence 线程；浅黄为观测区间。',
                                           target=interval_chart)
    if kind == 'fence-gap' and frame_decision['kind'] in ('short_frames', 'fence_frame'):
        # Query the continuous interval, including work between doFrames.
        # This is explicit codec work, not single-frame scheduler inference.
        work_start = max(0, start_ns-lookback_ns)
        work_threads = list(dict.fromkeys(frame['thread_id'] for frame in ownership_frames))
        work_threads.extend(tid for tid in swaps.get('thread_ids', []) if tid not in work_threads)
        work_queries=[dict(thread_id=tid, start_time_us=work_start//1000,
                                            end_time_us=(end_ns+999)//1000, analysis_depth='shallow', investigation_profile='none',include_scheduler_transitions=True)
                                       for tid in work_threads]
        work_queries.extend(dict(thread_id=scope['thread_id'],start_time_us=scope['start_ns']//1000,
            end_time_us=(scope['end_ns']+999)//1000,_attributed_interval_ns=(scope['start_ns'],scope['end_ns']),
            _single_thread_scope=True,analysis_depth='shallow',investigation_profile='none',
            include_scheduler_transitions=True) for scope in compositions)
        work_facts = facts_query(raw,work_queries,backend) if work_queries else []
        for query, fact in zip(work_queries, work_facts):
            tid=query['thread_id'];left,right=query.get('_attributed_interval_ns') or (work_start,end_ns)
            interval_work.extend(interval_image_work_hypotheses(dict(thread_id=tid,
                                                                     start_ns=left, end_ns=right, result=fact),policy))
            from ..analysis.pipeline import investigate, scheduler_state_explanations
            investigation = investigate(dict(thread_id=tid, start_ns=left, end_ns=right,
                                             constraints=request.constraints,
                                             scope=dict(platform=next((frame.get('platform') for frame in ownership_frames
                                                                       if frame['thread_id'] == tid), None)), result=fact), policy)
            explanations.extend(investigation['causes'])
            explanations.extend(scheduler_state_explanations(dict(thread_id=tid,result=fact,constraints=request.constraints,
                hypotheses=[dict(scheduler_transitions=fact.get('scheduler_transitions'))])))
            explanation_diagnostics.extend(investigation['diagnostics'])
        interval_work.sort(key=lambda item: -item['impact_duration_ms'])
    if kind == 'fence-gap' and frame_decision['kind'] == 'fence_frame':
        # Touch anchors can be outside the shorter chart context, or be
        # omitted by sparse discovery on a large Trace. Load the bounded
        # history of the selected application thread before classifying.
        selected = frame_decision['representative']
        facts_query(raw, [dict(thread_id=selected['thread_id'],
                               start_time_us=max(0, selected['start_ns']-200_000_000)//1000,
                               end_time_us=(selected['end_ns']+999)//1000,
                               analysis_depth='shallow', investigation_profile='none')], backend)
    return IntervalEvidence(
        explanation_diagnostics=explanation_diagnostics,
        explanations=explanations,
        gap_analysis=gap_analysis,
        in_window_count=in_window_count,
        interval_trace_evidence=interval_trace_evidence,
        interval_work=interval_work,
        preceding_count=preceding_count,
    )


def _classify_window_experience(request: WindowRequest, selection: WindowSelection, trace: WindowTrace) -> WindowExperience:
    if selection.frame_decision and 'reverse_chains' in selection.frame_decision and selection.frame_decision['selection_mode']!='multi_frame':
        return WindowExperience(None,dict(code='composition_reverse_chain',conclusion='合成帧反向关联取证'))
    end_ns = ((selection.frame_decision or {}).get('application_discovery_interval') or {}).get('end_ns',request.end_ns)
    frame_decision = selection.frame_decision
    frames = selection.frames
    kind = request.kind
    raw = trace.raw
    start_ns = ((selection.frame_decision or {}).get('application_discovery_interval') or {}).get('start_ns',request.start_ns)
    swaps = selection.swaps
    window = request.window
    # Compact discovery retains only selected marker names. The interval
    # chart query has now hydrated this exact window, including nested
    # doFrame and RenderThread DrawFrame slices. Reuse it for classification.
    evidence_raw = (raw.get('_query_hydration') or {}).get('facts') or raw
    draw_sequence = (_preceding_undrawn_frames(evidence_raw, frames, swaps, start_ns, end_ns)
                     if kind == 'fence-gap' and frame_decision['kind'] in ('short_frames', 'fence_frame') else None)
    experience_raw = evidence_raw
    if evidence_raw is not raw and kind == 'fence-gap':
        # Discovery retains touch/lifecycle anchors outside the chart's
        # shorter visual context. Keep those anchors for experience labels.
        relevant_tids = {str(frame['thread_id']) for frame in frames}
        merged = {}
        for tid in relevant_tids:
            candidates_for_tid = (evidence_raw.get('functions') or {}).get(tid, []) +\
                (raw.get('functions') or {}).get(tid, [])
            seen = set()
            merged[tid] = []
            for span in candidates_for_tid:
                key = (span.get('name'), span.get('start_ns'), span.get('end_ns'))
                if key in seen:
                    continue
                seen.add(key)
                merged[tid].append(span)
        experience_raw = dict(evidence_raw, functions=merged)
    experience_frames = ([frame_decision['representative']] if frame_decision and
                         frame_decision['kind'] == 'fence_frame' else
                         [frame for frame in frames if frame.get('relation') == 'overlap'])
    experience_start = (experience_frames[0]['start_ns'] if frame_decision and
                        frame_decision['kind'] == 'fence_frame' else start_ns)
    experience_end = (experience_frames[0]['end_ns'] if frame_decision and
                      frame_decision['kind'] == 'fence_frame' else end_ns)
    experience = (classify_experience(experience_raw, experience_start, experience_end,
                                      frames=experience_frames,
                                      operation_name=window.get('operation_name'))
                  if kind == 'fence-gap' else None)
    return WindowExperience(
        draw_sequence=draw_sequence,
        experience=experience,
    )


def _analyze_one_trace(path, rows, kind, config, backend, frame_platform='all', *,
                       trace_loader: Optional[TraceLoader] = None,
                       facts_query: Optional[FactsQuery] = None,
                       frame_analyzer: Optional[FrameAnalyzer] = None,
                       chart_projector: Optional[FrameChartProjector] = None,
                       bounds_reader: Optional[TraceBoundsReader] = None):
    """Compose scope, shared facts, candidate ranking and the existing result contract."""
    trace_loader = _load_window_trace if trace_loader is None else trace_loader
    facts_query = query_snapshot if facts_query is None else facts_query
    frame_analyzer = analyze_observation if frame_analyzer is None else frame_analyzer
    chart_projector = _marked_frame_trace_window if chart_projector is None else chart_projector
    bounds_reader = event_time_bounds_ns if bounds_reader is None else bounds_reader
    trace = trace_loader(path, config)
    trace.raw['_analysis_platform']=config.get('_scheduler_platform',frame_platform)
    results = []
    for window in rows:
        request = WindowRequest(window, kind, backend, frame_platform,
                                int(round(window['start_ms'] * 1_000_000)),
                                int(round(window['end_ms'] * 1_000_000)),
                                (config.get('jank_detection') or {}).get('refresh_hz', 60),
                                config.get('constraints') or {},
                                (config.get('jank_detection') or {}).get('fence_gap_ms'))
        outside = _outside_window_result(trace, request, bounds_reader)
        if outside is not None:
            results.append(outside)
            continue
        selection = _select_window_scope(request, trace,facts_query=facts_query)
        analyzed = _analyze_window_candidates(
            request, selection, facts_query, frame_analyzer, trace, chart_projector)
        ranked = _rank_window_candidates(selection, analyzed, request)
        project_ranked_thread_evidence(ranked, _POST_AND_WAIT, _SWAP)
        findings = _group_window_findings(ranked, selection, request)
        interval = _collect_window_interval(request, facts_query, selection, trace)
        experience_info = _classify_window_experience(request, selection, trace)
        result=project_window_result(
            selection=selection, ranked=ranked, experience_info=experience_info,
            request=request, interval=interval, findings=findings,
            present_signal_capability=bool(trace.raw.get('present_signals')), analyzed=analyzed)
        if (kind=='fence-gap' and selection.frame_decision['kind']=='long_frame' and
                selection.frame_decision.get('frame_scope_source')!='fence_reverse_range'):
            selected=selection.frame_decision['representative']
            marker=_DOFRAME if selected.get('platform')=='android' else _HM_FRAME
            # Locate only the nearest predecessor on this Trace's same thread;
            # no enlarged candidate population or cross-Trace frame pairing.
            preceding=max((span for span in (trace.raw.get('functions') or {}).get(str(selected['thread_id']),[])
                if marker.search(span.get('name') or '') and span['end_ns']<=selected['start_ns']),
                key=lambda span:span['start_ns'],default=None)
            if preceding:
                from .window_pre_frame import investigate_pre_frame
                pre_frame=investigate_pre_frame(trace.raw,preceding,selected,selection.analysis_interval['start_ns'],
                    facts_query=facts_query,frame_analyzer=frame_analyzer,chart_projector=chart_projector,
                    policy=trace.policy,backend=backend)
                if pre_frame:
                    result['pre_frame_analysis']=pre_frame
                    result['explanations'].extend(pre_frame['explanations'])
                    result['observations'].append(dict(title='帧前工作取证',status=pre_frame['status'],evidence=pre_frame['reason']))
                    if pre_frame.get('trace_evidence') and not result.get('interval_trace_evidence'):
                        result['interval_trace_evidence']=pre_frame['trace_evidence']
        results.append(result)
    return results


def _html(result):
    from perfsage.output_branding import watermark_html
    return watermark_html(_html_content(result))


def _html_content(result):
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
        observations += ''.join('<li><strong>呈现服务补充证据</strong> · %s：%s；%s</li>' % (
            h(detail['frame'].get('thread_name') or detail['frame']['thread_id']),
            h(detail['conclusion']), h(detail.get('reason') or '应用关联待验证'))
            for detail in row.get('presentation_service_details', []))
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


def _run_window_rows_oracle(input_rows, workspace, *, kind, download_workers=4,trace_workers=2,
                    backend='numpy',config_path=None,frame_platform='all',analysis_config=None,
                    completed_batches=None,on_batch=None,cancelled=lambda:False,allow_partial=False,publication_guard=None,on_result=None):
    """Structured windows delegate to the same facts, roots and report path."""
    from .window_inputs import validate_window_rows
    rows=validate_window_rows(input_rows)
    if kind not in ('fence-gap', 'startup'):
        raise ValueError('kind must be fence-gap or startup')
    if frame_platform not in ('all','aosp','harmony','guest'):
        raise ValueError('frame_platform must be all, aosp, harmony or guest')
    if not 1 <= int(trace_workers) <= 64:
        raise ValueError('Trace workers must be between 1 and 64')
    if kind == 'startup':
        from .startup_windows import _run_startup_rows_oracle as run_startup_rows
        startup_config=dict(analysis_config) if analysis_config is not None else load_configuration(config_path)
        startup_config['frame_platform']=frame_platform
        return run_startup_rows(rows, workspace,
            download_workers=download_workers, trace_workers=trace_workers,
            config_path=config_path,analysis_config=startup_config,
            cancelled=cancelled,publication_guard=publication_guard)
    scheduler_platform=frame_platform
    if frame_platform=='guest':frame_platform='aosp'
    workspace = Path(workspace).resolve()
    workspace.mkdir(parents=True, exist_ok=True)
    config = dict(analysis_config) if analysis_config is not None else load_configuration(config_path)
    config['_scheduler_platform']=scheduler_platform
    config['_workspace'] = str(workspace)
    conversion = validate_conversion(config.get('trace_conversion'))
    config['trace_conversion'] = conversion
    rows = acquire_traces(rows,
                          workspace / 'trace-downloads',
                          workers=download_workers,
                          max_bytes=int(config['budgets']['max_trace_bytes']))
    by_trace = defaultdict(list)
    for row in rows:
        by_trace[row['local_trace']].append(row)
    results = [];completed_batches=completed_batches or {}
    from .window_fallback import apply_fallbacks
    pending={}
    for path,windows in by_trace.items():
        saved=list(completed_batches.get(path) or [])
        results.extend(saved)
        done={r['window']['row'] for r in saved}
        pending[path]=[w for w in windows if w['row'] not in done]
    with ThreadPoolExecutor(max_workers=min(max(1, int(trace_workers)), len(by_trace))) as pool:
        def execute(path,windows):
            if cancelled():return [dict(window=w,status='cancelled') for w in windows]
            from .case_working_set import staged_trace
            with staged_trace(workspace,path,config,cancelled) as staged:
                return _analyze_one_trace(path,windows,kind,dict(config,_staged_source=staged),backend,frame_platform)
        futures = {pool.submit(execute,path,windows): path
                   for path, windows in pending.items() if windows}
        for future in as_completed(futures):
            path = futures[future]
            try:
                batch = future.result()
            except Exception as exc:
                from ..trace_validity import InvalidTraceError
                if isinstance(exc,InvalidTraceError):
                    batch=[dict(window=w,status='skipped_invalid',skipped_invalid=True,
                                conclusion='无效 Trace，已跳过') for w in pending[path]]
                else:
                    LOG.exception('stage=interval_trace status=failed trace=%s', Path(path).name)
                    if not allow_partial:raise
                    batch=[dict(window=w,status='failed',error_type=type(exc).__name__) for w in pending[path]]
            if not cancelled():apply_fallbacks(batch,config,workspace,kind=kind)
            results.extend(batch)
            if on_batch:on_batch(path,batch)
            LOG.warning('stage=interval_trace status=%s trace=%s windows=%d',
                        'failed' if batch and all(row.get('status')=='failed' for row in batch) else 'completed',
                        Path(path).name, len(batch))
    results.sort(key=lambda row: row['window']['row'])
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
    from ..trace_validity import annotate_report,save_notice
    trace_by_row={window['row']:path for path,windows in by_trace.items() for window in windows}
    invalid=len({trace_by_row[row['window']['row']] for row in results if row.get('skipped_invalid')})
    report['invalid_traces']=invalid
    if allow_partial or on_batch:
        failed=sum(row.get('status') in ('failed','outside_trace') for row in results)
        report['status']=('cancelled' if cancelled() else 'failed' if results and failed==len(results)
                          else 'partial' if failed else 'completed')
    from contextlib import nullcontext
    from ..report_recovery import atomic_text,atomic_json
    with (publication_guard or nullcontext)():
        LOG.info('stage=report_serialization trace_count=%s windows=%s',len(by_trace),len(results))
        atomic_json(workspace/'result.json',report,ensure_ascii=False,indent=2)
        LOG.info('stage=report_render trace_count=%s windows=%s',len(by_trace),len(results))
        if kind=='fence-gap':
            from .window_report import render_fence_window_report
            html=render_fence_window_report(report)
        else:
            html=_html(report)
        from ..output_branding import write_report
        save_notice(workspace,invalid)
        report_path=write_report(workspace/'report.html',annotate_report(html,invalid),atomic_text)
    if on_result is not None:on_result(dict(status=report.get('status','completed'),invalid_traces=invalid))
    from ..result_retention import clean_completed_run
    clean_completed_run(workspace,report.get('status','completed'))
    return report_path
