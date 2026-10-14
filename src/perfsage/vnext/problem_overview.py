"""Project supported mechanism identities separately from the original primary."""
import math
from ..analysis.impact import conclusion_impact_ms
from ..analysis.model_candidates import is_llm_candidate
from ..analysis.mechanisms import mechanism_label,identified_mechanism
from ..analysis.problem_statistics import impacts,totals
from ..report_cause_identity import cause_cluster_key

_TRUSTED={'trace_mechanism','deterministic_explanation','trace_network'}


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
    candidates=[dict(primary,root_cause=target['root_cause'],root_cause_id=primary.get('mechanism'))]
    candidates.extend(c for c in target.get('analysis_results') or [] if
        c.get('root_cause_id')!=primary.get('mechanism') or c.get('root_cause')!=target['root_cause'])
    output=[]
    for index,cause in enumerate(candidates):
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
        amount=conclusion_impact_ms(cause)
        if amount is None and identity=='function_load':
            running=(cause.get('function_detail') or {}).get('exclusive_running_ns')
            if isinstance(running,(int,float)) and not isinstance(running,bool) and math.isfinite(running) and running>=0:
                amount=running/1e6
        # Forecast savings and marker upper bounds are not measured impact.
        estimated=cause.get('impact_kind') in ('estimated','upper_bound') or canonical in ('frequency_ramp_delay','cpu_supply_deficit')
        value=None if amount is None or estimated else int(round(amount*1e6))
        markers=(cause.get('investigation_detail') or {}).get('intervals') or cause.get('trace_markers') or []
        spans=[]
        for marker in markers:
            a,b=marker.get('start_ns'),marker.get('end_ns')
            if all(isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v) for v in (a,b)) and b>a:
                spans.append((int(a),int(b)))
        output.append(dict(key=key,label=label,mechanism=canonical,impact_ns=value,spans=spans,
            exact_attribution=bool(spans) and cause.get('impact_kind') not in ('estimated','upper_bound'),
            evidence_level='supported_mechanism',evidence=cause.get('evidence') or cause.get('reason') or '',source=cause.get('source','deterministic_primary')))
    return output


def observation_identity(finding):
    return (finding.get('source_id'),finding.get('trace_id'),finding.get('thread_id'),
        finding.get('start_ns'),finding.get('end_ns')) if finding.get('start_ns') is not None else (finding['observation_id'],)


def aggregate(frames,by_id,target_total):
    buckets={};observations={};measurements=[]
    iterator=frames.iter_summaries() if hasattr(frames,'iter_summaries') else iter(frames)
    for frame in iterator:
        finding=by_id.get(frame['frame_key'])
        if not finding:continue
        causes=(frame.get('target') or {}).get('problem_causes') or []
        if not causes:continue
        identity=observation_identity(finding);obs=observations.setdefault(identity,len(observations))
        local={};rows=[]
        for index,cause in enumerate(causes):
            key=cause['key'];code=local.setdefault(key,len(local))
            amount=cause['impact_ns'] if cause['impact_ns'] is not None else -1
            for a,b in cause['spans'] or [(0,0)]:rows.append((code,index,a,b,amount,int(cause['exact_attribution'])))
            bucket=buckets.setdefault(key,dict(code=len(buckets),label=cause['label'],mechanism=cause['mechanism'],
                summary=cause['evidence'],members={},frame_keys=set()))
            bucket['frame_keys'].add(frame['frame_key'])
            bucket['members'].setdefault(identity,finding.get('scope') or {})
        values,_=impacts(rows,len(local),max(0,int(finding.get('end_ns',0))-int(finding.get('start_ns',0))))
        keys=list(local)
        for i,key in enumerate(keys):
            amount,exact,_=map(int,values[i]);measurements.append((buckets[key]['code'],obs,amount,exact))
    if not buckets:return [],[]
    values,order=totals(measurements,len(buckets));dominant_values,_=totals(measurements,len(buckets),exclusive=True)
    ordered=list(buckets.values());bucket_keys=list(buckets);core=[];distribution=[]
    for position in order:
        bucket=ordered[int(position)];duration,count,unknown,exact=map(int,values[int(position)])
        locations=[dict(app_name=s.get('application') or s.get('app_name') or '全部数据',
            test_scene_name=s.get('test_case') or '未提供用例',atom_scene_operation=s.get('operation') or '未提供操作',
            affected_frames=1) for s in bucket['members'].values()]
        location=locations[0]
        core.append(dict(root_cause=bucket['label'],mechanism_key=bucket_keys[int(position)],
            perfsage_categories=[bucket['mechanism']],summary=bucket['summary'],affected_frames=count,
            measured_impact_ms=duration/1e6 if unknown<count else None,impact_exact=bool(exact),
            unknown_impact_frames=unknown,total_frame_ratio=round(count/max(1,target_total)*100,1),
            representative_frame_keys=sorted(bucket['frame_keys'])[:3],main_app_name=location['app_name'],
            main_test_scene_name=location['test_scene_name'],main_atom_scene_operation=location['atom_scene_operation'],
            main_atom_operations=locations,aggregation_basis='all_supported_mechanisms'))
        dominant_count=int(dominant_values[int(position),1])
        if dominant_count:distribution.append(dict(root_cause=bucket['label'],affected_frames=dominant_count,
            total_frame_ratio=round(dominant_count/max(1,target_total)*100,1),aggregation_basis='largest_measured_mechanism'))
    return core,distribution
