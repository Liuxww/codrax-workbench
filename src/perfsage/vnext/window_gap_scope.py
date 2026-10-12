"""Select a frame's investigation extent independently of its drawing identity."""
import re

from ..aosp_frame_identity import DO_FRAME

_HM=re.compile(r'^\s*(?:H:)?OnVsyncEvent(?:\s|$)',re.I)
_BLOCKED=re.compile(r'lock contention|binder transaction|wait for completion|futex|monitor contention',re.I)


def _predecessor(raw,current,marker):
    previous=max((span for span in (raw.get('functions') or {}).get(str(current['thread_id']),[])
        if marker.search(span.get('name') or '')
        and span['end_ns']<=current['start_ns']),key=lambda span:span['end_ns'],default=None)
    if previous is not None or not raw.get('_compact_index_path'):return previous
    # Sparse hydration may have omitted the predecessor. Read frame markers
    # from the fact index, not an enlarged full Trace snapshot.
    from ..trace_streamer import open_fact_index
    with open_fact_index(raw) as index:
        offsets={row['name_offset'] for row in index.function_catalog() if marker.search(row['name'])}
        rows=index.select_functions(offsets) if offsets else []
    row=max((row for row in rows if int(row['owner_tid'])==current['thread_id'] and
             row['end_ns']<=current['start_ns']),
             key=lambda row:row['end_ns'],default=None)
    return dict(row,name=row['function_name']) if row else None


def extend_busy_gap(raw,frames,decision,query,backend):
    """Promote a short drawing callback only when its preceding gap has work evidence.

    Empty/normal sleeping gaps never manufacture a slow drawing callback.
    The returned representative remains the real doFrame/OnVsyncEvent.
    """
    if decision['kind'] not in ('short_frames','fence_frame','long_frame'):return decision
    already_long=decision['kind']=='long_frame'
    interval=decision.get('interval') or {}
    current=interval.get('current') or decision.get('representative') or next(
        (frame for frame in frames if frame.get('relation')=='following'),None) or next(
        (frame for frame in frames if frame.get('relation')=='overlap'),None)
    if not current or not current.get('marker_complete',True):return decision
    marker=DO_FRAME if current.get('platform')=='android' else _HM
    previous=interval.get('previous')
    if previous is None:
        previous=_predecessor(raw,current,marker)
    if not previous or not previous.get('marker_complete',True):return decision
    left=int(previous['end_ns']);right=int(current['start_ns'])
    if right<=left:return decision
    if not already_long and current['end_ns']-left<=decision['threshold_ns']:return decision
    frame_only=dict(decision,analysis_interval=dict(start_ns=current['start_ns'],end_ns=current['end_ns'],
        interval_ns=current['end_ns']-current['start_ns'],basis='frame_duration')) if already_long else decision
    facts=query(raw,[dict(thread_id=current['thread_id'],start_time_us=left//1000,
        end_time_us=(right+999)//1000,frame_start_ns=left,frame_end_ns=right,
        analysis_depth='shallow',investigation_profile='none',include_scheduler_transitions=True)],backend)
    if not facts:return frame_only
    fact=facts[0];states=fact.get('states_ns') or {}
    active=sum(value for key,value in states.items() if key.lower() in
               ('running','runnable','d','io','uninterruptible','io_wait'))
    blocked=any(_BLOCKED.search(row.get('name') or row.get('function_name') or '') and
        min(right,int(row.get('end_ns',right)))-max(left,int(row.get('start_ns',left)))>=1_000_000
        for row in fact.get('functions') or [])
    if active<1_000_000 and not blocked:return frame_only
    measured=decision.get('interval') if already_long else dict(start_ns=left,end_ns=current['end_ns'],
        interval_ns=current['end_ns']-left,previous=previous,current=current)
    return dict(decision,kind='long_frame',basis=decision.get('basis') if already_long else 'frame_interval',representative=current,
        interval=measured,
        drawing_duration_ns=current['end_ns']-current['start_ns'],
        analysis_interval=dict(start_ns=left,end_ns=current['end_ns'],
            interval_ns=current['end_ns']-left,basis='previous_frame_end_to_current_frame_end'),
        gap_scope=dict(start_ns=left,end_ns=right,active_ns=active,blocking_evidence=blocked))
