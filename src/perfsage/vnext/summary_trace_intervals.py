"""Plan Codrax materials from saved native ranges, without reading Trace facts."""
from collections.abc import Mapping,Sequence,Set
from dataclasses import dataclass

from .contracts import stable_id
from ..trace_clock import microsecond_ns

SCHEMA='aligned-trace-context/1'
PADDING_NS=200_000_000


@dataclass(frozen=True)
class IntervalInputs:
    """Borrow saved data only; the planner receives no runtime capabilities."""
    rows: Mapping
    sources: Mapping
    reviews: Mapping
    operation: Mapping
    operation_scopes: Sequence
    operation_catalogue: bool = False
    admitted_ranges: Mapping | None = None
    admitted_stages: Sequence | None = None
    operation_search: Mapping | None = None
    operation_reference_search: Mapping | None = None
    focused_native_pairs: Set = frozenset()
    frame_decisions: Mapping | None = None


def _bounds(start,end,label):
    if type(start) is not int or type(end) is not int or not 0<=start<end<=2**63-1:
        raise ValueError(label+' has no valid saved half-open time range')
    return start,end


def _source_bounds(source):
    if 'trace_start_ns' in source or 'trace_end_ns' in source:
        return _bounds(source.get('trace_start_ns'),source.get('trace_end_ns'),'original Trace')
    if type(source.get('first_ns')) is int and type(source.get('last_ns')) is int:
        return _bounds(microsecond_ns(source['first_ns']),microsecond_ns(source['last_ns'])+1000,'original Trace')
    coverage=source.get('fact_family_coverage')
    diagnostic=source.get('source_diagnostics') or {}
    if isinstance(diagnostic,dict):
        coverage=coverage or diagnostic.get('fact_family_coverage') or (diagnostic.get('diagnostics') or {}).get('fact_family_coverage')
    families=(coverage or {}).get('families') or {}
    ranges={(row.get('coverage_start_ns'),row.get('coverage_end_ns')) for row in families.values()
        if type(row.get('coverage_start_ns')) is int and type(row.get('coverage_end_ns')) is int}
    if len(ranges)==1:return _bounds(*next(iter(ranges)),'original Trace coverage')
    raise ValueError('original Trace bounds are unavailable; no scan or frame-only fallback is allowed')


def _operation_bounds(plan,row,source):
    scope=row.get('scope') or {}
    for key in ('test_case_execution_id','test_case_name'):
        if scope.get(key) is not None and source.get(key) is not None and scope[key]!=source[key]:
            raise ValueError('saved operation range belongs to another '+key)
    if scope.get('operation_name') and plan.operation.get('atom_scene_operation') and scope['operation_name']!=plan.operation['atom_scene_operation']:
        raise ValueError('saved operation range belongs to another operation')
    start,end=scope.get('operation_start_us'),scope.get('operation_end_us')
    if type(start) in (int,float) and type(end) in (int,float):
        return _bounds(round(start*1000),round(end*1000),'saved operation')
    windows=set()
    for scope in plan.operation_scopes:
        if scope.get('source_id') and scope['source_id']!=source['source_id']:continue
        if scope.get('side')!=source.get('side'):continue
        if scope.get('test_case_name')!=source.get('test_case_name'):continue
        if scope.get('test_case_execution_id')!=source.get('test_case_execution_id'):continue
        if scope.get('operation_name')!=plan.operation.get('atom_scene_operation'):continue
        if scope.get('time_domain') not in ('trace','absolute'):continue
        start,end=scope.get('start_us'),scope.get('end_us')
        if type(start) in (int,float) and type(end) in (int,float):windows.add((round(start*1000),round(end*1000)))
    if len(windows)==1:return _bounds(*next(iter(windows)),'saved operation')
    return None


def _fallback_window(plan,row):
    source=plan.sources[row['source_id']]
    operation=_operation_bounds(plan,row,source);first,last=_source_bounds(source)
    start,end=operation or (first,last)
    return dict(source_id=row['source_id'],thread_id=row.get('thread_id'),start_ns=start,end_ns=end,
        trace_start_ns=first,trace_end_ns=last),operation is not None


def _original_baseline(plan,target):
    """A unique saved source can supply context without inventing a frame pair."""
    if not plan.operation.get('has_baseline',True):return None
    baseline=[source for source in plan.sources.values() if source.get('side')=='baseline']
    explicit_pair=len(baseline)==1 and sum(source.get('side')=='target' for source in plan.sources.values())==1
    if target.get('test_case_execution_id'):
        baseline=[source for source in baseline if (source.get('test_case_execution_id')==target['test_case_execution_id']
            or explicit_pair and not source.get('test_case_execution_id')) and
            not (source.get('test_case_name') and target.get('test_case_name') and source['test_case_name']!=target['test_case_name'])]
    elif sum(source.get('side')=='target' for source in plan.sources.values())!=1:
        return None
    if len(baseline)!=1:return None
    source=baseline[0];start,end=_source_bounds(source)
    return dict(source_id=source['source_id'],thread_id=None,start_ns=start,end_ns=end,
        trace_start_ns=start,trace_end_ns=end)


def _window(plan,value,side,row=None):
    if not isinstance(value,dict):raise ValueError(side+' aligned Trace context is unavailable')
    source_id=value.get('source_id');source=plan.sources.get(source_id)
    if not source or source.get('side')!=side:raise ValueError(side+' context does not name a saved source on that side')
    if row is not None and source_id!=row.get('source_id'):raise ValueError(side+' context selects a Trace that does not contain its frame')
    start,end=_bounds(value.get('start_ns'),value.get('end_ns'),side+' interval')
    first,last=_bounds(value.get('trace_start_ns'),value.get('trace_end_ns'),side+' original Trace')
    admitted=getattr(plan,'admitted_ranges',None)
    export_first,export_last=first,last
    if admitted is not None:
        spans=admitted[source_id]
        stage=next(((lo,hi) for lo,hi in spans if lo<=start<end<=hi),None) if (
            getattr(plan,'admitted_stages',None) is not None) else spans
        if stage is None:raise ValueError(side+' aligned interval is outside its comparable behavior stage')
        stage_start,stage_end=stage
        start,end=_bounds(max(start,stage_start),min(end,stage_end),side+' comparable interval')
        if getattr(plan,'admitted_stages',None) is not None and (
                len(spans)>1 or getattr(plan,'operation_search',None) is not None):
            export_first,export_last=max(first,stage_start),min(last,stage_end)
    lo,hi=max(export_first,start-PADDING_NS),min(export_last,end+PADDING_NS)
    _bounds(lo,hi,side+' clipped interval')
    if row is not None:
        if end<=row['start_ns'] or start>=row['end_ns']:
            raise ValueError(side+' aligned interval does not overlap its saved frame')
        if not first<=row['start_ns']<last or not first<row['end_ns']<=last:
            raise ValueError(side+' saved frame is outside its original Trace bounds')
        if hi<=row['start_ns'] or lo>=row['end_ns']:
            raise ValueError(side+' clipped interval does not overlap its saved frame')
        if value.get('thread_id') not in (None,row.get('thread_id')):
            raise ValueError(side+' context changes the saved frame thread')
    return dict(side=side,source_id=source_id,thread_id=value.get('thread_id'),start_ns=start,end_ns=end,
        trace_start_ns=first,trace_end_ns=last,export_start_ns=lo,export_end_ns=hi,
        interval_complete=first<=start and end<=last)

def _operation_catalogue_windows(plan,windows,rows,basis):
    if not getattr(plan,'operation_catalogue',False) or basis=='original_traces':
        return None
    if basis=='same_execution_operation':
        return windows if all(window['interval_complete'] for window in windows) else None
    complete=[]
    try:
        for window,row in zip(windows,rows):
            source=plan.sources[window['source_id']]
            bounds=_operation_bounds(plan,row or {},source)
            if bounds is None:return None
            start,end=bounds
            if not (window['trace_start_ns']<=start<=window['start_ns']<window['end_ns']<=end<=window['trace_end_ns']):
                return None
            complete.append(_window(plan,dict(window,start_ns=start,end_ns=end),window['side'],row))
    except (TypeError,ValueError,OverflowError):
        return None
    return complete


def plan_interval_groups(plan:IntervalInputs,targets):
    """Plan an independent investigation for each target using saved Trace bounds."""
    requests=[];operation_segments={};errors={}
    admitted=getattr(plan,'admitted_ranges',None)
    stages=getattr(plan,'admitted_stages',None)
    stages_by_source={}
    for stage in stages or ():
        for sid,span in stage['windows'].items():
            stages_by_source.setdefault(sid,[]).append((span,stage))
    baseline_by_execution = ({source['test_case_execution_id']: sid for sid,source in plan.sources.items()
                              if source['side']=='baseline'} if admitted is not None and stages is None else {})
    for identity in dict.fromkeys(targets):
        try:
            row=plan.rows[identity];review=plan.reviews[identity]
            candidate=review.get('candidate_observation_id')
            controls=review.get('candidate_observation_ids') or ([candidate] if candidate else [])
            base=plan.rows.get(controls[0]) if controls else None
            comparison=row.get('comparison') or {}
            if not isinstance(comparison,dict):raise ValueError('saved frame comparison must be an object')
            context=comparison['codrax_context'] if 'codrax_context' in comparison else row.get('codrax_context')
            reference = (getattr(plan,'operation_reference_search',None) or {}).get(identity)
            search = reference or (getattr(plan,'operation_search',None) or {}).get(identity)
            focused_pair = identity in getattr(plan,'focused_native_pairs',())
            if plan.operation.get('single_frame_only'):
                first,last=_source_bounds(plan.sources[row['source_id']])
                context=dict(schema=SCHEMA,basis='same_execution_operation',
                    target=dict(source_id=row['source_id'],start_ns=row['start_ns'],end_ns=row['end_ns'],
                                trace_start_ns=first,trace_end_ns=last))
                controls=[]
                base=None
            elif admitted is not None and not focused_pair:
                sid=row['source_id']
                execution=plan.sources[sid]['test_case_execution_id']
                context=dict(schema=SCHEMA,basis='paired_key_events',execution_id=execution,
                             operation_key=plan.operation['operation_id'])
                segment=next((stage for (lo,hi),stage in stages_by_source.get(sid,())
                    if lo<=row['start_ns']<row['end_ns']<=hi),None)
                if stages is not None and segment is None and not search:
                    raise ValueError('saved frame is outside the comparable behavior stages')
                spans = segment['windows'] if segment is not None else search
                if search and segment is None:
                    context['basis']='operation_reference' if reference else 'same_execution_operation'
                pair = ((plan.sources[source_id]['side'], source_id) for source_id in spans) if spans else (
                    ('target', sid), ('baseline', baseline_by_execution[execution]))
                for side,source_id in pair:
                    start,end=spans[source_id] if spans else admitted[source_id]
                    if search and segment is None:
                        first,last=start,end
                    else:
                        try:
                            first,last=_source_bounds(plan.sources[source_id])
                        except ValueError:
                            first,last=start,end
                    context[side]=dict(source_id=source_id,start_ns=start,end_ns=end,
                                       trace_start_ns=first,trace_end_ns=last)
            if context is not None:
                if not isinstance(context,dict) or context.get('schema')!=SCHEMA:
                    raise ValueError('unsupported saved native Trace context schema')
                basis=context.get('basis')
                if basis not in ('paired_key_events','same_execution_operation','original_traces','operation_reference'):
                    raise ValueError('unsupported saved native Trace context basis')
                if basis=='original_traces':
                    for value in (context.get('target'),context.get('baseline')):
                        if isinstance(value,dict) and (value.get('start_ns')!=value.get('trace_start_ns') or value.get('end_ns')!=value.get('trace_end_ns')):
                            raise ValueError('original Trace fallback must use the saved full source range')
                target=_window(plan,context.get('target'),'target',row)
                baseline=context.get('baseline')
                # The aligned baseline window stands on its own. A saved frame
                # outside it can remain a lead without preventing investigation.
                baseline=_window(plan,baseline,'baseline') if baseline is not None else None
            else:
                raw_target,target_operation=_fallback_window(plan,row)
                raw_baseline,baseline_operation=_fallback_window(plan,base) if base is not None else (None,True)
                if raw_baseline is None and plan.operation.get('has_baseline',True):
                    raw_baseline=_original_baseline(plan,plan.sources[row['source_id']]);baseline_operation=raw_baseline is None
                basis='same_execution_operation' if target_operation and baseline_operation else 'original_traces'
                if basis=='original_traces':
                    for window in (raw_target,raw_baseline):
                        if window is not None:
                            window['start_ns']=window['trace_start_ns'];window['end_ns']=window['trace_end_ns']
                target=_window(plan,raw_target,'target',row)
                baseline=_window(plan,raw_baseline,'baseline',base) if raw_baseline is not None else None
            windows=[target]+([baseline] if baseline is not None else [])
            a=plan.sources[target['source_id']]
            native_execution=(context or {}).get('execution_id') or None
            if native_execution is not None and a.get('test_case_execution_id') and native_execution!=a['test_case_execution_id']:
                raise ValueError('native aligned interval belongs to another execution ID')
            if baseline is not None:
                b=plan.sources[baseline['source_id']]
                x,y=a.get('test_case_execution_id'),b.get('test_case_execution_id')
                if native_execution is not None and y and native_execution!=y:
                    raise ValueError('native baseline interval belongs to another execution ID')
                if context is None and (not x or not y) and sum(source.get('side')=='target' for source in plan.sources.values())==1 and sum(source.get('side')=='baseline' for source in plan.sources.values())==1:
                    basis='original_traces'
                    for window in windows:
                        window.update(start_ns=window['trace_start_ns'],end_ns=window['trace_end_ns'],
                            export_start_ns=window['trace_start_ns'],export_end_ns=window['trace_end_ns'],interval_complete=True)
                if x and y and x!=y:
                    raise ValueError('Trace comparison requires the same saved execution ID')
                native_identity=bool(native_execution and (context or {}).get('operation_key') and basis in ('paired_key_events','same_execution_operation'))
                if (not x or not y) and not (native_identity or basis=='original_traces' and (
                        (context or {}).get('source_pair_basis')=='explicit_source_pair' or
                        sum(source.get('side')=='target' for source in plan.sources.values())==1 and
                        sum(source.get('side')=='baseline' for source in plan.sources.values())==1)):
                    raise ValueError('unknown execution identity requires explicit original Trace inputs')
                if a.get('test_case_name') is not None and b.get('test_case_name') is not None and a['test_case_name']!=b['test_case_name']:
                    raise ValueError('Trace comparison cannot cross test cases')
            anchors=[[window['start_ns'],window['end_ns']] for window in windows] if basis=='paired_key_events' else []
            operation_windows=_operation_catalogue_windows(plan,windows,(row,base),basis) if stages is None else None
            baseline_overlap=(baseline is not None and base is not None and baseline['source_id']==base['source_id']
                and baseline['start_ns']<base['end_ns'] and base['start_ns']<baseline['end_ns'])
            confirmed_pair=(basis!='operation_reference' and baseline_overlap
                and review.get('decision')=='retain' and len(controls)==1
                and (context or {}).get('baseline_frame_confirmed') is not False
                and target['start_ns']<=row['start_ns']<row['end_ns']<=target['end_ns']
                and baseline['start_ns']<=base['start_ns']<base['end_ns']<=baseline['end_ns'])
            saved_reference=(admitted is None and baseline_overlap and len(controls)==1
                and comparison.get('reference_only') and review.get('decision')=='reference_only'
                and comparison.get('reference_scope')!='cross_execution'
                and x and x==y and a.get('test_case_name') and a['test_case_name']==b.get('test_case_name')
                and baseline['start_ns']<=base['start_ns']<base['end_ns']<=baseline['end_ns'])
            paired_operation=(basis=='same_execution_operation' and baseline is not None
                and all(w['interval_complete'] for w in windows)
                and (baseline_overlap if base is not None else context is not None)
                and (context is not None or review.get('decision')=='retain' or saved_reference))
            if saved_reference and basis=='original_traces':
                windows=[_window(plan,dict(window,start_ns=frame['start_ns'],end_ns=frame['end_ns'],
                    thread_id=frame['thread_id']),side,frame)
                    for window,frame,side in ((target,row,'target'),(baseline,base,'baseline'))]
                basis='operation_reference'
            elif baseline is None or not (basis=='paired_key_events' or paired_operation or admitted is not None and search):
                windows=[_window(plan,dict(target,start_ns=row['start_ns'],end_ns=row['end_ns'],
                    thread_id=row['thread_id']),'target',row)]
                if not reference:
                    basis='frame'
                controls=[]
            elif (focused_pair or admitted is None and paired_operation) and not confirmed_pair:
                basis='operation_reference'
            elif stages is not None and basis=='paired_key_events':
                basis='paired_frame' if focused_pair else 'comparable_stage'
            if plan.frame_decisions is not None:
                # Preserve original match evidence, but never export a reference as a proven pair.
                from .workbench_frame_handoff import _anchor
                if not confirmed_pair:
                    controls=[]
                windows=[]
                for frame,original in zip((row,base) if confirmed_pair else (row,), (target,baseline)):
                    # A jank marker window may start after doFrame begins or end before it returns.
                    # Cover this same frame's anchor without changing its saved measurement.
                    anchor=_anchor(frame) or frame
                    start=min(frame['start_ns'],anchor['start_ns'])
                    end=max(frame['end_ns'],anchor['end_ns'])
                    window=_window(plan,dict(original,start_ns=start,end_ns=end,thread_id=frame['thread_id']),
                                   original['side'],frame)
                    if not window['interval_complete'] or (window['start_ns'],window['end_ns'])!=(start,end):
                        raise ValueError('saved frame anchor is outside the admitted Trace range')
                    window.update(export_start_ns=start,export_end_ns=end)
                    windows.append(window)
                basis='paired_frame' if confirmed_pair else 'frame'
                operation_windows=None
            material_windows=[{key:value for key,value in window.items() if key!='thread_id'} for window in windows]
            key=stable_id('trace-interval-materials',dict(schema=SCHEMA,basis=basis,operation=plan.operation['operation_id'],
                execution=native_execution or a.get('test_case_execution_id'),native_operation_key=(context or {}).get('operation_key'),
                case=a.get('test_case_name'),windows=material_windows,operation_windows=operation_windows))
            group=dict(target_ids=[identity],frame_ids=list(dict.fromkeys((identity,*controls))),
                       windows=windows,basis=basis,confirmed_pair=confirmed_pair and len(windows)==2)
            if plan.frame_decisions is not None:
                choice=plan.frame_decisions['decisions'][identity]
                group['frame_decision']={k:choice[k] for k in ('action','reason','reasons','exploration','check') if k in choice}
            if stages is not None and basis=='comparable_stage':
                group['comparable_stage']=True
                group['aligned_segments']=[anchors]
            if operation_windows:
                group['operation_windows']=operation_windows
                operation_id=stable_id('operation-observation',operation_windows)
                group['operation_observation_id']=operation_id
                if anchors:operation_segments.setdefault(operation_id,anchors)
            if operation_windows and baseline is not None and not paired_operation:
                group['comparable_stage']=bool(native_identity or (
                    x and x==y and a.get('test_case_name') and a['test_case_name']==b.get('test_case_name')))
            if operation_windows and anchors:
                group['aligned_segments']=[anchors]
            requests.append((key,group))
        except (KeyError,ValueError,TypeError,OverflowError) as error:
            errors[identity]=dict(error_type=type(error).__name__,error=str(error))
    groups=[]
    for key,group in requests:
        segment=operation_segments.get(group.get('operation_observation_id'))
        if segment:group['operation_timing_segment']=segment
        group['id']=stable_id('trace-interval-request',dict(materials=key,members=group['target_ids'],frames=group['frame_ids'],
            **(dict(decision=group['frame_decision']) if 'frame_decision' in group else {})))
        groups.append(group)
    return groups,errors


def version_frame_results(frames):
    """Keep every frame's identity while providing each interval answer once."""
    fields=('comparison_id','target_frame','baseline_frames','matching_review','codrax_frame_selection',
            'status','answer_markdown','error','request_mode','prompt_version')
    result=[];seen={}
    for frame in frames:
        row={key:frame.get(key) for key in fields}
        identity=frame.get('investigation_id')
        if identity:
            row.update(investigation_id=identity,investigation_target_ids=frame.get('investigation_target_ids') or [])
            if identity in seen:
                row['answer_markdown']='';row['shared_answer_from']=seen[identity]
            else:seen[identity]=(frame.get('target_frame') or {}).get('observation_id') or frame['comparison_id']
        result.append(row)
    return result
