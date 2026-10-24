"""Versioned, bounded task graph emitted by the deterministic controller."""
from .contracts import stable_id


def build(sources, observations, decisions, groups, optimizations, constraints=None, codrax=None,
          fragment_inventory=None,io_conversion=None,patterns=None,
          representative_plan=None,hypothesis_validation=None,impact_attribution=None,
          population_discovery=None,deep_investigation_plan=None,llm=None):
    nodes=[];edges=[]
    def node(kind,key,status='succeeded',**detail):
        identity=stable_id('task',[kind,key]);nodes.append(dict(id=identity,kind=kind,status=status,**detail));return identity
    imported=node('import','sources',sources=len(sources))
    binary_sources=[row for row in sources if row.get('format')=='external_binary']
    converted_sources=[row for row in binary_sources if row.get('conversion')]
    conversion=node('convert_trace','configured-binary-to-text/1',
        status=('not_applicable' if not binary_sources else 'succeeded'
                if len(converted_sources)==len(binary_sources) else 'partial'),
        requested=len(binary_sources),converted=len(converted_sources),
        failed=len(binary_sources)-len(converted_sources))
    edges.append(dict(source=imported,target=conversion,
                      condition='configured_binary_format_or_not_applicable'))
    parsed=node('parse','sources',status='partial' if any(s['status']!='observed' for s in sources) else 'succeeded')
    edges.append(dict(source=conversion,target=parsed,condition='supported_source_or_validated_conversion'))
    reconciled=node('reconcile_metrics','metrics')
    edges.append(dict(source=parsed,target=reconciled,condition='facts_available'))
    inventory=fragment_inventory or {}
    planned=node('plan_fragments','compact-fragment-plan/1',status=inventory.get('status','not_applicable'),
        candidates=inventory.get('candidate_fragments',0),materialized=inventory.get('materialized_fragments',0),
        summarized_only=inventory.get('summarized_only_fragments',0),
        budget_omitted=inventory.get('omitted_planned_fragments',0),
        omitted_anomalies=inventory.get('omitted_anomaly_fragments',0))
    edges.append(dict(source=reconciled,target=planned,condition='external_metrics_or_compact_unlabelled_inventory'))
    shallow=node('shallow_scan','states_and_functions',observations=len(observations))
    edges.append(dict(source=planned,target=shallow,condition='localized_metric_or_planned_fragment'))
    selected=node('select_anomalies','robust_and_external',observations=len(observations))
    edges.append(dict(source=shallow,target=selected,
                      condition='complete_shallow_population_available'))
    population_discovery=population_discovery or {}
    population=node('discover_population_anomalies','robust-prevalence-severity-delta/1',
        candidates=len(population_discovery.get('candidates') or []),
        target_population=population_discovery.get('target_population',0),
        investigation_frames=population_discovery.get('investigation_frames',0),
        deferred_frames=population_discovery.get('deferred_frames',0),
        coverage_ratio=population_discovery.get('coverage_ratio',0))
    edges.append(dict(source=selected,target=population,
                      condition='selected_shallow_population_available'))
    representative_plan=representative_plan or {}
    representatives=node('select_representatives','robust-medoid-contrast-counterexample/1',
        groups=len(representative_plan.get('groups') or []),
        selected_frames=representative_plan.get('representative_frames',0),
        population_frames=representative_plan.get('selected_target_frames',0))
    edges.append(dict(source=population,target=representatives,
                      condition='ranked_population_candidates_available'))
    deep_investigation_plan=deep_investigation_plan or {}
    deep_count=sum(row.get('analysis_depth')=='deep' for row in observations)
    profiles={}
    for row in observations:
        profile=(row.get('investigation_plan') or {}).get('profile')
        if profile:profiles[profile]=profiles.get(profile,0)+1
    deep=node('deep_investigation','representative_then_population_validation/1',observations=deep_count,
              representative_targets=len(deep_investigation_plan.get('representative_target_ids') or []),
              supported_representatives=len(deep_investigation_plan.get('supported_representative_ids') or []),
              validation_targets=len(deep_investigation_plan.get('validation_target_ids') or []),
              deferred_targets=len(deep_investigation_plan.get('deferred_target_ids') or []),profiles=profiles)
    edges.append(dict(source=representatives,target=deep,
                      condition='representative_seed_or_hypothesis_validation_candidate'))
    io_conversion=io_conversion or {'enabled':False,'requested':0,'mapped':0,'status':'disabled'}
    converted=node('io_conversion','optional-batch-file-contract/1',status=io_conversion.get('status','disabled'),
        enabled=io_conversion.get('enabled',False),requested=io_conversion.get('requested',0),
        mapped=io_conversion.get('mapped',0),unresolved=io_conversion.get('unresolved',0),
        ambiguous=io_conversion.get('ambiguous',0),failed=io_conversion.get('failed',0))
    edges.append(dict(source=deep,target=converted,condition='typed_block_io_identity_and_converter_enabled'))
    branch_nodes=[]
    for profile,count in sorted(profiles.items()):
        branch=node('fact_query_branch',profile,status='skipped' if profile=='none' else 'succeeded',
                    profile=profile,observations=count)
        branch_nodes.append(branch)
        edges.append(dict(source=selected,target=branch,condition='state_branch_'+profile))
    constraint_values=constraints or {}
    constraint=node('constraint_revision',stable_id('constraints',constraint_values),
                    status='succeeded',values=constraint_values)
    investigation=node('investigate','state_first',decisions=len(decisions))
    edges.append(dict(source=converted,target=investigation,condition='raw_or_enriched_depth_appropriate_facts'))
    for branch in branch_nodes:
        edges.append(dict(source=branch,target=investigation,condition='branch_facts_or_explicit_insufficiency'))
    edges.append(dict(source=constraint,target=investigation,condition='constraint_checked_before_investigation'))
    decision_nodes={}
    for record in decisions:
        item=node('decision',record['id'],action=record['action'],outcome=record['outcome'],reason=record['reason'])
        decision_nodes[record['id']]=item
        edges.append(dict(source=investigation,target=item,condition=record['action']))
    llm=llm or {'enabled':False,'eligible':0,'submitted':0,'answered':0,'unresolved':0}
    model=node('llm_single_frame','bounded-evidence-json',
        status='disabled' if not llm.get('enabled') else 'succeeded',
        eligible=llm.get('eligible',0),submitted=llm.get('submitted',0),
        answered=llm.get('answered',0),unresolved=llm.get('unresolved',0))
    edges.append(dict(source=investigation,target=model,
                      condition='selected_target_frame_with_large_unexplained_residual'))
    codrax=codrax or {'enabled':False,'eligible':0,'submitted':0,'succeeded':0,'unknown':0,'failed':0,'deferred':0}
    specialist=node('codrax_single_frame','bounded-file-json',
        status=('disabled' if not codrax.get('enabled') else 'partial' if codrax.get('failed') else 'succeeded'),
        eligible=codrax.get('eligible',0),submitted=codrax.get('submitted',0),succeeded=codrax.get('succeeded',0),
        unknown=codrax.get('unknown',0),failed=codrax.get('failed',0),deferred=codrax.get('deferred',0))
    edges.append(dict(source=model,target=specialist,
                      condition='llm_unresolved_and_frame_root_cause_with_large_residual'))
    patterns=patterns or []
    reportable_patterns=[row for row in patterns if row.get('reportable') is not False]
    pattern_membership={}
    for row in reportable_patterns:
        for identity in row.get('affected_observation_ids',[]):
            pattern_membership.setdefault(identity,set()).add(row.get('id'))
    discovered=node('cross_frame_discovery','root-cause-hypothesis-validation/3',
                    patterns=len(reportable_patterns),candidate_patterns=len(patterns),
                    affected_observations=len({identity for row in reportable_patterns
                                               for identity in row.get('affected_observation_ids',[])}),
                    overlap_observations=sum(len(value)>1 for value in pattern_membership.values()))
    edges.append(dict(source=specialist,target=discovered,
                      condition='concrete_frame_hypothesis_available_for_global_validation'))
    validation=hypothesis_validation or {}
    iterative=node('validate_hypotheses','iterative-support-refute-unassessed/1',
        rounds=len(validation.get('rounds') or []),
        explained_frames=validation.get('explained_target_frames',0),
        residual_frames=len(validation.get('unexplained_target_observation_ids') or []),
        coverage_ratio=validation.get('coverage_ratio',0))
    edges.append(dict(source=discovered,target=iterative,
                      condition='clusterable_root_cause_hypothesis_available'))
    impact_attribution=impact_attribution or {}
    attributed=node('attribute_impact','set-union-transition-ledger/1',
        problems=len(impact_attribution.get('problems') or []),
        explained_union_frames=impact_attribution.get('explained_union_frames',0),
        overlap_frames=impact_attribution.get('overlap_frames',0),
        unexplained_frames=impact_attribution.get('unexplained_frames',0),
        accounting_complete=impact_attribution.get('accounting_complete',False))
    edges.append(dict(source=iterative,target=attributed,
                      condition='support_refute_unassessed_matrix_available'))
    grouped=node('validate_groups','adaptive-deterministic-groups/5',groups=len(groups))
    edges.append(dict(source=attributed,target=grouped,
                      condition='cross_frame_impact_range_validated'))
    recommended=node('recommend','supported_and_source_verified',candidates=len(optimizations),
                     ready=sum(row.get('recommendation_status')=='ready_for_review' for row in optimizations),
                     evidence_only=sum(row.get('recommendation_status')!='ready_for_review' for row in optimizations))
    edges.append(dict(source=grouped,target=recommended,condition='supported_specific_object'))
    reconciled=node('export_reconciliation','perfsage-vnext-reconciliation/1',status='not_requested')
    edges.append(dict(source=recommended,target=reconciled,condition='analysis_artifact_committed'))
    rendered=node('render','vnext-report/1',status='ready')
    edges.append(dict(source=recommended,target=rendered,condition='analysis_artifact_committed'))
    return dict(schema='perfsage-task-graph/1',policy='deterministic_state_first',nodes=nodes,edges=edges,
                llm_calls=llm.get('submitted',0),bounded=True)
