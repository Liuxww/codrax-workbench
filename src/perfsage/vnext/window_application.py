"""Select one application before frame decisions; keep other Trace facts intact."""
import re
from collections import defaultdict

from ..startup_identity import is_binder_worker,is_guest_desktop,is_shell_assistant


_SYSTEM=re.compile(r'^(?:android\.anim|system_server|surfaceflinger|render_service|rsmainthread|sceneboard|.*launcher.*)$',re.I)
_FOCUS=re.compile(r'MSG_WINDOW_FOCUS_CHANGED|(?:on)?WindowFocusChanged',re.I)
_LOST=re.compile(r'(?:hasFocus|focused|focus)\s*[=:]\s*(?:false|0)\b',re.I)


def _focus_rows(raw,tids,start,end):
    functions=raw.get('functions') or {}
    rows=[dict(span,thread_id=int(tid)) for tid in tids for span in functions.get(str(tid),[])
          if _FOCUS.search(span.get('name','')) and span['start_ns']<end and span['end_ns']>start]
    if raw.get('_compact_index_path') and not raw.get('_compact_hydrated'):
        from ..trace_streamer import open_fact_index
        from ..native_trace import CompactTraceIndex
        with open_fact_index(raw,text_index_factory=CompactTraceIndex) as index:
            offsets={row['name_offset'] for row in index.function_catalog() if _FOCUS.search(row['name'])}
            selected=index.select_functions(offsets) if offsets else []
        rows.extend(dict(thread_id=int(span['owner_tid']),name=span['function_name'],
                         start_ns=int(span['start_ns']),end_ns=int(span['end_ns']))
                    for span in selected if int(span['owner_tid']) in tids and
                    int(span['start_ns'])<end and int(span['end_ns'])>start)
    return rows


def select_application_frames(raw,frames,start,end,backend,facts_query):
    """Focus wins; otherwise rank measured Running in disjoint draw intervals."""
    grouped=defaultdict(list)
    for frame in frames:grouped[frame['thread_id']].append(frame)
    if len(grouped)<2:return frames,None
    eligible={tid:rows for tid,rows in grouped.items() if not (
        _SYSTEM.search(rows[0].get('thread_name','')) or
        is_binder_worker(rows[0].get('thread_name','')) or
        is_shell_assistant(rows[0].get('thread_name','')) or
        is_guest_desktop(rows[0].get('thread_name','')))}
    if not eligible:return [],dict(status='unresolved',reason='no_application_candidate',candidate_count=len(grouped))
    if len(eligible)==1:
        tid=next(iter(eligible))
        return eligible[tid],dict(status='selected',method='single_application_candidate',thread_id=tid,candidate_count=len(grouped))
    focus={}
    for row in _focus_rows(raw,set(eligible),start,end):
        tid=row['thread_id']
        if tid not in focus or row['start_ns']>focus[tid]['start_ns']:focus[tid]=row
    focused={tid for tid,row in focus.items() if not _LOST.search(row['name'])}
    if len(focused)==1:
        tid=next(iter(focused))
        return eligible[tid],dict(status='selected',method='window_focus',thread_id=tid,candidate_count=len(grouped))
    queries=[];owners=[];counts={}
    for tid,rows in eligible.items():
        intervals=sorted((max(start,row['start_ns']),min(end,row['end_ns'])) for row in rows
                         if row['start_ns']<end and row['end_ns']>start)
        counts[tid]=len(set(intervals))
        merged=[]
        for left,right in intervals:
            if merged and left<=merged[-1][1]:merged[-1]=(merged[-1][0],max(right,merged[-1][1]))
            else:merged.append((left,right))
        for left,right in merged:
            owners.append(tid)
            queries.append(dict(thread_id=tid,start_time_us=left//1000,
                end_time_us=max(left//1000+1,(right+999)//1000),analysis_depth='shallow',investigation_profile='none'))
    running={tid:0 for tid in eligible}
    for tid,fact in zip(owners,facts_query(raw,queries,backend) if queries else []):
        running[tid]+=int((fact.get('states_ns') or {}).get('running',0))
    if not any(running.values()):
        return [],dict(status='unresolved',reason='application_running_evidence_missing',candidate_count=len(grouped))
    ranks={tid:(int(tid in focused),running[tid],counts[tid]) for tid in eligible}
    best=max(ranks.values());winners=[tid for tid,rank in ranks.items() if rank==best]
    if len(winners)!=1:
        return [],dict(status='unresolved',reason='equal_application_candidates',candidate_count=len(grouped))
    tid=winners[0]
    return eligible[tid],dict(status='selected',method='draw_running',thread_id=tid,
                             running_ns=running[tid],candidate_count=len(grouped))
