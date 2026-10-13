"""Finding aggregation and compatibility exports for shared rules."""
from collections import Counter,defaultdict
from .contracts import stable_id
from .anomaly import normalize_name
from ..analysis.model_candidates import is_llm_candidate
from ..analysis.rules import (
    INVESTIGATION_VERSION,
    STATE_LABELS,
    _CALLER_OFFSET_RE,
    _JAVA_LOCK_RE,
    _JAVA_LOCATION_RE,
    _THREAD_INSTANCE_RULES,
    normalize_caller_symbol,
    normalize_thread_name,
    _sleep_java_lock,
    plan_evidence_query,
    _running_supply,
    _merged_duration,
    _exclusive_function_load,
    _leaf_function_load,
    _root_cause_label
)
from ..analysis.pipeline import analyze_observation, plan_evidence_query


def _group_features(finding,hypothesis=None):
    hypothesis=hypothesis or finding['hypotheses'][0];result=finding.get('result') or {};scope=finding.get('scope') or {}
    function=normalize_name(finding.get('causal_function') or finding.get('normalized_function') or
                            finding.get('top_function') or '')
    cause=normalize_name(hypothesis.get('cause') or hypothesis.get('reason') or '') if hypothesis.get('source')=='codrax' else ''
    functions=sorted(result.get('functions') or [],key=lambda row:(row.get('start_ns',0),row.get('end_ns',0)))
    call_structure=tuple(normalize_name(row.get('name') or '') for row in functions[:4] if row.get('name'))
    io_requests=[row for row in ((result.get('kernel_wait_context') or {}).get('io_requests') or [])
                 if row.get('io_state_intervals')]
    def io_identity(row):
        mapped=(row.get('conversion') or {}).get('mapped') or {}
        return str(mapped.get('normalized_key') or mapped.get('file_identity') or mapped.get('path') or
                   (str(row.get('dev') or '')+':'+str(row.get('rwbs') or '')))
    io_pattern='|'.join(sorted({io_identity(row) for row in io_requests}))
    states=result.get('states_ns') or {}
    return {
        'conclusion':normalize_name(_root_cause_label(hypothesis)),
        'specialist_cause':cause,
        'normalized_top_function':function,
        'platform':normalize_name(scope.get('platform') or finding.get('platform') or ''),
        'process_role':normalize_name(scope.get('process_role') or scope.get('thread_role') or ''),
        'phase':normalize_name(scope.get('phase') or scope.get('startup_phase') or ''),
        'call_structure':call_structure,
        'io_pattern':io_pattern,
        'dominant_state':max(states,key=states.get) if states else hypothesis.get('state') or '',
    }


def _select_group_features(members):
    """Choose useful available dimensions without random search or imputation."""
    feature_rows=[_group_features(finding,hypothesis) for finding,hypothesis in members]
    priority=('conclusion','specialist_cause','normalized_top_function','platform','process_role','phase',
              'call_structure','io_pattern','dominant_state')
    audit=[];selected=[];count=len(feature_rows)
    for name in priority:
        values=[row[name] for row in feature_rows if row[name] not in ('',(),None)]
        unique=set(values);coverage=len(values)/count if count else 0
        frequencies=Counter(values)
        repeated=sum(frequency for frequency in frequencies.values() if frequency>1)/count if count else 0
        # A single specialist cause must remain separate from deterministic
        # unknowns. Other dimensions are useful only when they discriminate.
        choose=(name=='conclusion' and bool(values)) or (
            name in ('specialist_cause','normalized_top_function') and bool(values)) or (coverage>=0.5 and len(unique)>1)
        score=round(coverage*(1+(len(unique)-1)/max(1,count))+0.25*repeated,6)
        audit.append(dict(feature=name,coverage=round(coverage,6),cardinality=len(unique),
                          repeated_coverage=round(repeated,6),score=score,selected=choose,
                          normalization='canonical_name' if name not in ('call_structure','dominant_state') else 'exact'))
        if choose:selected.append(name)
    # Bound fragmentation while preferring semantically stronger dimensions.
    return selected[:3],audit,feature_rows


def group_findings(findings):
    by_mechanism=defaultdict(list)
    for finding in findings:
        for hypothesis in finding.get('hypotheses') or []:
            if is_llm_candidate(hypothesis):continue
            by_mechanism[hypothesis['mechanism']].append((finding,hypothesis))
    groups=defaultdict(list);audits={};population_sizes={}
    for mechanism,members in sorted(by_mechanism.items()):
        selected,audit,features=_select_group_features(members)
        audits[mechanism]=(selected,audit);population_sizes[mechanism]=len(members)
        for (finding,hypothesis),values in zip(members,features):
            signature=(mechanism,)+tuple((name,values[name] if values[name] not in ('',(),None) else '__missing__')
                                         for name in selected)
            groups[signature].append((finding,hypothesis))
    output=[]
    for signature,members in sorted(groups.items(),key=lambda x:(-len(x[1]),x[0])):
        mechanism=signature[0];selected,audit=audits[mechanism]
        feature_values=dict(signature[1:])
        affected={finding['observation_id'] for finding,hypothesis in members}
        sources={finding.get('source_id') for finding,hypothesis in members}
        metric_counts={finding.get('metric_id'):finding.get('count',0) for finding,hypothesis in members
                       if finding.get('metric_id')}
        scopes={str(sorted(finding.get('scope',{}).items())) for finding,hypothesis in members}
        statuses={hypothesis['status'] for finding,hypothesis in members}
        status=('supported' if 'supported' in statuses else 'candidate' if 'candidate' in statuses else 'insufficient')
        missing=[name for name in selected if feature_values.get(name)=='__missing__']
        function_value=(None if feature_values.get('normalized_top_function') in (None,'__missing__')
                        else feature_values['normalized_top_function'])
        specialist_cause=(members[0][1].get('cause')
                          if feature_values.get('specialist_cause') not in (None,'__missing__') else None)
        display_cause=(specialist_cause or _root_cause_label(members[0][1]) or
                       ((function_value or '线程')+'高负载' if mechanism=='function_load' else
                        '供给不足' if mechanism=='cpu_supply' else
                        '优先级不足' if mechanism=='priority_insufficiency' else
                        ((members[0][1].get('wait_detail') or {}).get('caller') or '线程')+'锁竞争'
                        if mechanism=='lock_contention' else
                        ((members[0][1].get('io_detail') or {}).get('file') or '文件')+' IO阻塞'
                        if mechanism=='io_blocking' else
                        ((members[0][1].get('sleep_detail') or {}).get('cause'))
                        if mechanism=='sleep_dependency' else None))
        output.append(dict(id=stable_id('group',signature),mechanism=mechanism,
            function=function_value,cause=display_cause,
            status=status,evidence_statuses=sorted(statuses),members=sorted(affected),independent_observations=len(affected),
            independent_sources=len(sources),scope_count=len(scopes),affected_metric_count=sum(metric_counts.values()),
            validation_status='repeated' if len(sources)>=2 else 'single_source',
            hypothesis_refs=sorted({stable_id('hypothesis',[finding['observation_id'],hypothesis.get('mechanism'),
                                                             hypothesis.get('cause'),hypothesis.get('function')])
                                    for finding,hypothesis in members}),
            selected_features=['mechanism']+selected,feature_values=feature_values,feature_selection=audit,
            distance_rule='exact_match_on_selected_features',distance_threshold=0,random_seed=None,
            exclusions=[dict(reason='missing_selected_feature',feature=name) for name in missing],
            outlier=len(members)==1 and population_sizes[mechanism]>1,revision='adaptive-deterministic-groups/5'))
    output.sort(key=lambda row:(-row['affected_metric_count'],-row['independent_observations'],row['mechanism'],row.get('function') or ''))
    return output


def attach_counterexamples(groups,findings):
    """Attach non-anomalous target observations without changing group identity.

    A normal occurrence of the same normalized function is a counterexample to
    a function-specific regression hypothesis. For mechanism-only groups we
    require the same deterministic mechanism. Baseline references are evidence
    for comparisons, not independent counterexamples.
    """
    for group in groups:
        member_ids=set(group.get('members',[]));counter=[]
        for finding in findings:
            if finding.get('side')!='target' or finding.get('observation_id') in member_ids:continue
            if finding.get('selection',{}).get('selected'):continue
            expected_features=group.get('feature_values') or {}
            function_specific=expected_features.get('normalized_top_function') not in (None,'__missing__')
            same=False
            for hypothesis in finding.get('hypotheses') or [{}]:
                values=_group_features(finding,hypothesis)
                # A normal occurrence of the same concrete function is a valid
                # counterexample even though its anomaly mechanism is unknown.
                if function_specific:
                    matches=(values.get('normalized_top_function')==
                             expected_features['normalized_top_function'])
                else:
                    matches=hypothesis.get('mechanism')==group.get('mechanism')
                    for name,expected in expected_features.items():
                        if name=='conclusion':continue
                        actual=values.get(name)
                        actual=actual if actual not in ('',(),None) else '__missing__'
                        if actual!=expected:matches=False;break
                if matches:same=True;break
            if same:counter.append(finding['observation_id'])
        previous_status=group.get('status')
        if counter and previous_status=='supported':
            group['pre_validation_status']=previous_status
            group['status']='candidate'
        group['validation']=dict(supporting_observations=len(member_ids),counterexample_observations=len(counter),
                                  counterexample_ids=sorted(counter),
                                  conclusion=('downgraded_by_counterexamples' if counter and previous_status=='supported'
                                              else 'candidate_with_counterexamples' if counter
                                              else group.get('validation_status')))
    return groups


def invalidate_optimizations_from_group_validation(groups,optimizations):
    """Fail closed when a recommendation's supporting group has a normal counterexample."""
    invalidated={identity for group in groups
                 if (group.get('validation') or {}).get('counterexample_observations',0)>0
                 for identity in group.get('members',[])}
    for candidate in optimizations:
        if candidate.get('observation_id') not in invalidated:continue
        candidate['recommendation_status']='evidence_only'
        candidate['validation_status']='invalidated_by_counterexample'
        candidate['invalidation_reason']='同一特征在可比的正常目标样本中也出现，尚不能作为可执行优化结论'
    return optimizations
