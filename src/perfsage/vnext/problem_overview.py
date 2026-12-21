"""Project supported mechanism identities separately from the original primary."""
from ..trace_clock import measurement_ns
import math
import logging
from ..analysis.impact import conclusion_impact_ms,measured_impact_order
from ..analysis.model_candidates import is_llm_candidate
from ..analysis.mechanisms import mechanism_label,identified_mechanism
from ..analysis.problem_statistics import impacts,totals
from ..report_cause_identity import cause_cluster_key
from .ledger_overview import project_heads

_TRUSTED={'trace_mechanism','deterministic_explanation','trace_network'}
LOG=logging.getLogger(__name__)


def normalize_supplementary(results):
    """Keep rank one verbatim; normalize presentation of known extra IDs."""
    output=[]
    for index,cause in enumerate(results):
        identity=identified_mechanism(cause.get('root_cause_id') or cause.get('mechanism'),
            cause.get('function') or cause.get('primary_function'))
        label=mechanism_label(identity)
        if index and label and not is_llm_candidate(cause):
            output.append(dict(cause,root_cause=label,original_root_cause=cause.get('root_cause'),problem_mechanism=identity))
        else:output.append(cause)
    return output


def cause_summary(finding,target,primary):
    """Carry compact measurements, not formatted text or model assertions."""
    results=target.get('analysis_results') or []
    head=next((cause for cause in results
               if (cause.get('original_root_cause_id') or cause.get('root_cause_id'))==primary.get('mechanism')
               and cause.get('root_cause')==target['root_cause']),None)
    candidates=[(dict(primary,root_cause=target['root_cause'],root_cause_id=(head or {}).get('root_cause_id',primary.get('mechanism')),
                     root_cause_scope=(head or {}).get('root_cause_scope','unresolved')),
                 head.get('rank') if head else None)]
    candidates.extend((cause,cause.get('rank')) for cause in results if cause is not head)
    output=[]
    for index,(cause,source_rank) in enumerate(candidates):
        status=cause.get('status')
        if status is None:status=cause.get('evidence_status')
        if is_llm_candidate(cause) or cause.get('source')=='associated_thread':continue
        if status not in (None,'supported'):continue
        if index and status!='supported':
            if cause.get('source') not in _TRUSTED or not cause.get('trace_markers'):continue
        elif not index and primary.get('status')!='supported':continue
        identity=cause.get('root_cause_id') or cause.get('mechanism') or ''
        canonical=identified_mechanism(identity,cause.get('function') or (cause.get('function_detail') or {}).get('name') or cause.get('primary_function'))
        if canonical in ('','unknown','window_investigation'):continue
        label=mechanism_label(canonical)
        if label:
            key=canonical
        else:
            label=cause.get('root_cause') or cause.get('summary') or ''
            if not label:continue
            key=canonical+':'+cause_cluster_key(label)
        scope=cause.get('root_cause_scope','unresolved')
        if scope!='unresolved':key=scope+':'+key
        amount=conclusion_impact_ms(cause)
        if amount is None and identity=='function_load':
            detail=cause.get('function_detail') or {}
            running=detail.get('equivalent_exclusive_running_ns',detail.get('exclusive_running_ns'))
            if isinstance(running,(int,float)) and not isinstance(running,bool) and math.isfinite(running) and running>=0:
                amount=running/1e6
        # Forecast savings and marker upper bounds are not measured impact.
        estimated=cause.get('impact_kind') in ('estimated','upper_bound') or canonical in ('frequency_ramp_delay','cpu_supply_deficit')
        value=None if amount is None or estimated else measurement_ns(amount)
        markers=(cause.get('investigation_detail') or {}).get('intervals') or cause.get('trace_markers') or []
        spans=[]
        for marker in markers:
            a,b=marker.get('start_ns'),marker.get('end_ns')
            if all(isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v) for v in (a,b)) and b>a:
                spans.append((int(a),int(b)))
        output.append(dict(key=key,label=label,mechanism=canonical,impact_ns=value,spans=spans,
            exact_attribution=bool(spans) and cause.get('impact_kind') not in ('estimated','upper_bound'),
            evidence_level='supported_mechanism',evidence=cause.get('evidence') or cause.get('reason') or '',
            source=cause.get('source','deterministic_primary'),source_rank=source_rank))
    return output


def measured_first(causes):
    """Largest measured mechanism first; unknown impact is not zero and stays last."""
    return measured_impact_order(causes,lambda cause: cause['impact_ns'])


def primary_problem(causes):
    """The frame's leading problem: its largest measured admitted mechanism."""
    ordered=measured_first(causes)
    return ordered[0] if ordered else None


def order_frame_conclusions(results,problems):
    """Keep the deterministic coarse classification first; rank refinements."""
    if not results:return [],1
    positions={cause['source_rank']:index for index,cause in enumerate(measured_first(problems))
               if cause.get('source_rank') is not None}
    tail=len(positions)
    ordered=[results[0]]+[cause for _,cause in sorted(enumerate(results[1:]),
        key=lambda pair:positions.get(pair[1].get('rank'),tail))]
    primary_rank=next((index+1 for index,cause in enumerate(ordered) if cause is results[0]),1)
    return [dict(cause,rank=index+1) for index,cause in enumerate(ordered)],primary_rank


def observation_identity(finding):
    return (finding.get('source_id'),finding.get('trace_id'),finding.get('thread_id'),
        finding.get('start_ns'),finding.get('end_ns')) if finding.get('start_ns') is not None else (finding['observation_id'],)


def displayed_problem(target):
    """Read the final visible head verbatim; do not choose or re-rank a cause."""
    from ..analysis.explanations import is_unresolved_placeholder
    cause=next(iter(target.get('analysis_results') or []),None)
    if not cause or not cause.get('root_cause'):return None
    identity=cause.get('root_cause_id') or cause.get('mechanism') or 'unknown'
    label=cause['root_cause']
    amount=conclusion_impact_ms(cause)
    estimated=(cause.get('impact_kind') in ('estimated','upper_bound') or is_llm_candidate(cause)
               or identity=='unknown' or is_unresolved_placeholder(label))
    # A window overview groups its visible conclusions, not the internal
    # mechanism/scope used to save them. Equal visible heads from short and
    # long windows belong to the same issue; their detailed identities stay
    # untouched in each window's analysis_results.
    return dict(key=cause_cluster_key(label),label=label,
        mechanism=identified_mechanism(identity,cause.get('function') or (cause.get('function_detail') or {}).get('name')),
        impact_ns=None if amount is None or estimated else measurement_ns(amount),spans=[],
        exact_attribution=bool(cause.get('trace_markers')) and not estimated,
        evidence_level='displayed_conclusion',evidence=cause.get('evidence') or '',
        source=cause.get('source','deterministic_primary'),source_rank=cause.get('rank'))


def _difference_problem(frame):
    if (frame.get('baseline_match') or {}).get('matched'):
        from .report_conclusions import admitted_differences
        causes=admitted_differences(frame)
        if frame.get('conclusion_mode')=='difference' and causes:
            return displayed_problem(dict(analysis_results=causes))
        attr=(frame.get('difference_investigation') or {}).get('attribution')
        if attr:
            label=(attr.get('primary') or {}).get('label','差异原因待确认')
            return displayed_problem(dict(analysis_results=[dict(root_cause=label,root_cause_id='unknown')]))


def _ledger_problem(head):
    if not head:
        return None
    return dict(key=cause_cluster_key(head['label']), label=head['label'],
                mechanism=head['mechanism'], impact_ns=head['impact_us']*1000,
                evidence=head['evidence'], exact_attribution=False, spans=[])


def single_frame_problem(frame):
    """A baseline inventory card also stores its own analysis under target."""
    if 'ledger_heads' in frame:
        return _ledger_problem(frame['ledger_heads']['single'])
    target=frame.get('target') or {}
    local=target.get('frame_local_observation') or {}
    if local.get('domain')=='frame_local_absolute':
        return displayed_problem(dict(analysis_results=[local]))
    cause=displayed_problem(target)
    if cause is not None:return cause
    if target.get('displayed_primary_problem'):return target['displayed_primary_problem']
    if target.get('root_cause'):
        return displayed_problem(dict(analysis_results=[dict(root_cause=target['root_cause'])]))
    return None


def displayed_frame_problem(frame):
    """Issue lists and drill-down follow the active panel, including differences."""
    project_heads((frame,))
    if 'ledger_heads' in frame:
        match=frame.get('baseline_match') or {}
        heads=frame['ledger_heads']
        paired=match.get('matched') or match.get('reference_only') or heads['difference']
        return _ledger_problem(heads['difference' if paired else 'single'])
    return _difference_problem(frame) or single_frame_problem(frame)


def _root_counts(entries,labels):
    """Project one side's weighted observations, extending the shared title order."""
    from ..analysis.decision_kernel import project_counts
    groups={cause_cluster_key(label):index for index,label in enumerate(labels)}
    observations={};rows=[]
    for identity,label,weight in entries:
        key=cause_cluster_key(label)
        if key not in groups:
            groups[key]=len(labels)
            labels.append(label)
        rows.append((groups[key],observations.setdefault(identity,len(observations)),weight,0,0))
    if not labels:return []
    values=project_counts(rows,len(labels),1)
    if values is None:
        LOG.warning('stage=report_counts single_frame_root_projection=unavailable')
        return [None]*len(labels)
    return [int(values[i*3]) for i in range(len(labels))]


def single_frame_distribution(entries,target_total):
    labels=[]
    counts=_root_counts(entries,labels)
    result=[]
    for label,count in zip(labels,counts):
        if count:
            result.append(dict(root_cause=label,affected_frames=count,
                total_frame_ratio=round(count/max(1,target_total)*100,1),
                aggregation_basis='single_frame_first_conclusion'))
    return sorted(result,key=lambda row:-row['affected_frames'])


def aggregate(frames,by_id,target_total,*,displayed_first=False,complete_counts=False,has_baseline=False):
    buckets={};observations={};measurements=[];count_rows=[]
    single_heads=[];has_difference=False;ledger_used=False;missing_single=False
    iterator=frames.iter_summaries() if hasattr(frames,'iter_summaries') else iter(frames)
    for frame in iterator:
        finding=by_id.get(frame['frame_key'])
        if not finding:
            if complete_counts:LOG.warning('stage=report_counts missing_finding=%s',frame['frame_key'])
            continue
        # Only the frame's leading problem is a batch problem. Secondary
        # mechanisms stay in the frame record and the root-cause page.
        target=frame.get('target') or {}
        if 'ledger_heads' in frame:
            ledger_used=True
            single=single_frame_problem(frame)
            if not single:missing_single=True
            single_heads.append((finding['observation_id'],single['label'] if single else '无符合展示条件的单帧根因',
                                 finding.get('count',1) if complete_counts else 1))
            cause=_ledger_problem(frame['ledger_heads']['difference']) if has_baseline else single
            if not cause:
                continue
        elif displayed_first:
            single=single_frame_problem(frame)
            difference=_difference_problem(frame)
            cause=difference or single
            if difference:has_difference=True
            if single or difference or complete_counts:
                single_heads.append((finding['observation_id'],single['label'] if single else '原因待确认',
                                     finding.get('count',1) if complete_counts else 1))
        else:
            cause=primary_problem(target.get('problem_causes') or [])
        if cause is None:
            if not complete_counts:continue
            cause=dict(key=cause_cluster_key('原因待确认') if displayed_first else 'unresolved',label='原因待确认',mechanism='unknown',impact_ns=None,
                       spans=[],exact_attribution=False,evidence='当前帧尚无已确认的主要根因')
        identity=(finding['observation_id'],) if displayed_first or complete_counts else observation_identity(finding)
        obs=observations.setdefault(identity,len(observations))
        amount=cause['impact_ns'] if cause['impact_ns'] is not None else -1
        bucket=buckets.setdefault(cause['key'],dict(code=len(buckets),label=cause['label'],
            mechanism=cause['mechanism'],summary=cause['evidence'],members={},frame_keys=set()))
        bucket['frame_keys'].add(frame['frame_key'])
        scope=finding.get('scope') or {}
        # Frame labels already project the saved case/operation aliases. Keep
        # that exact assignment instead of guessing from a Trace filename.
        bucket['members'].setdefault(identity,dict(
            app_name=frame.get('app_name') or scope.get('application') or scope.get('app_name') or '全部数据',
            test_scene_name=frame.get('test_scene_name') or scope.get('test_case') or '未提供用例',
            atom_scene_operation=frame.get('atom_scene_operation') or scope.get('operation') or '未提供操作',
            count=finding.get('count',1) if complete_counts else 1))
        if displayed_first or 'ledger_heads' in frame:
            # The displayed cause already contains the admitted native amount,
            # which can belong to a pipeline stage longer than the main frame.
            measured,exact=amount,int(cause['exact_attribution'])
        else:
            rows=[(0,0,a,b,amount,int(cause['exact_attribution'])) for a,b in cause['spans'] or [(0,0)]]
            values,_=impacts(rows,1,max(0,int(finding.get('end_ns',0))-int(finding.get('start_ns',0))))
            measured,exact,_=map(int,values[0])
        measurements.append((bucket['code'],obs,measured,exact))
        if complete_counts:
            weight=finding.get('count',1)
            count_rows.append((bucket['code'],obs,weight,weight if measured<0 else 0,0))
    if not buckets:
        if ledger_used:return [],single_frame_distribution(single_heads,target_total)
        if complete_counts and target_total:LOG.warning('stage=report_counts expected=%s actual=0 delta=%s',target_total,-target_total)
        return [],[]
    values,order=totals(measurements,len(buckets))
    counts=None
    if complete_counts:
        from ..analysis.decision_kernel import project_counts
        counts=project_counts(count_rows,len(buckets),1)
        if counts is None:
            LOG.warning('stage=report_counts native_count_projection=unavailable retaining_existing_statistics=true')
        else:
            order=sorted(range(len(buckets)),key=lambda index:-int(counts[index*3]))
    dominant_values=values if displayed_first or complete_counts else totals(measurements,len(buckets),exclusive=True)[0]
    basis='displayed_first_conclusion' if displayed_first else 'frame_primary_conclusion'
    separate_distribution=has_difference or (ledger_used and (has_baseline or missing_single))
    ordered=list(buckets.values());bucket_keys=list(buckets);core=[];distribution=[]
    for position in order:
        bucket=ordered[int(position)];duration,count,unknown,exact=map(int,values[int(position)])
        if counts is not None:
            count,unknown=map(int,counts[int(position)*3:int(position)*3+2])
            if not count:continue
        locations_by_scope={}
        for scope in bucket['members'].values():
            key=(scope['app_name'],scope['test_scene_name'],scope['atom_scene_operation'])
            location=locations_by_scope.setdefault(key,dict(zip(
                ('app_name','test_scene_name','atom_scene_operation'),key),affected_frames=0))
            location['affected_frames']+=scope['count']
        # Stable ties retain first observed order; only location rows change.
        locations=sorted(locations_by_scope.values(),key=lambda row:-row['affected_frames'])
        location=locations[0]
        core.append(dict(root_cause=bucket['label'],mechanism_key=bucket_keys[int(position)],
            perfsage_categories=[bucket['mechanism']],summary=bucket['summary'],affected_frames=count,
            measured_impact_ms=duration/1e6 if unknown<count else None,impact_exact=bool(exact),
            unknown_impact_frames=unknown,total_frame_ratio=round(count/max(1,target_total)*100,1),
            representative_frame_keys=sorted(bucket['frame_keys'])[:3],main_app_name=location['app_name'],
            main_test_scene_name=location['test_scene_name'],main_atom_scene_operation=location['atom_scene_operation'],
            main_atom_operations=locations,aggregation_basis=basis))
        dominant_count=count if complete_counts else int(dominant_values[int(position),1])
        if dominant_count and not separate_distribution:distribution.append(dict(root_cause=bucket['label'],affected_frames=dominant_count,
            total_frame_ratio=round(dominant_count/max(1,target_total)*100,1),aggregation_basis=basis if displayed_first or complete_counts else 'largest_measured_mechanism'))
    if complete_counts and not ledger_used:
        actual=sum(row['affected_frames'] for row in core)
        if actual!=target_total:LOG.warning('stage=report_counts expected=%s actual=%s delta=%s',target_total,actual,actual-target_total)
    if separate_distribution:distribution=single_frame_distribution(single_heads,target_total)
    return core,distribution


def with_baseline_counts(distribution,by_id,baseline_frames=None):
    """Count baseline janks by their own single-frame titles, including unpaired frames."""
    distribution=list(distribution)
    labels=[row['root_cause'] for row in distribution]
    if baseline_frames is None:
        baseline_frames=(row['frame_card'] for row in by_id.values()
                         if row.get('side')=='baseline' and row.get('frame_card'))
    entries=[]
    for frame in baseline_frames:
        finding=by_id.get(frame['frame_key']) or {}
        if finding.get('side')!='baseline' or finding.get('metric_kind')!='jank':continue
        if finding.get('count',1)==0:continue
        cause=single_frame_problem(frame)
        label=cause['label'] if cause else ('无符合展示条件的单帧根因' if 'ledger_heads' in frame else '原因待确认')
        entries.append((finding['observation_id'],label,finding.get('count',1)))
    counts=_root_counts(entries,labels)
    distribution.extend(dict(root_cause=label,affected_frames=0,total_frame_ratio=0,
                             aggregation_basis='single_frame_first_conclusion')
                        for label in labels[len(distribution):])
    return [dict(row,baseline_count=count) for row,count in zip(distribution,counts)]
