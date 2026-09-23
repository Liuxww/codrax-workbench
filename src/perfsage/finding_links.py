"""Link coarse observations to measured changes on the same frames, not causality."""


def presentation_priority(problem):
    """Frame evidence precedes resource-only observations, regardless of count."""
    if problem.get('drawing_behavior_evidence'):
        return -1  # Directly accounts for observed jank-count differences.
    frame_evidence = any(e.get('signature', [None])[0] in ('call', 'wait', 'statistic')
                         for e in problem.get('evidence', []) if e.get('signature'))
    resource_only = (problem.get('resource_comparison') or
                     problem.get('observation_kind') == 'resource_difference') and not frame_evidence
    return 1 if resource_only else 0


def measured_impact_duration(problem):
    """Sum measured frame contributions once; never extrapolate sample averages."""
    import math
    def numeric(v):
        return isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v)
    values={}
    for entry in problem.get('evidence',[]):
        value=None
        pair=entry.get('explanation') or entry.get('wait_change') or {}
        target,baseline=pair.get('target') or {},pair.get('baseline') or {}
        for field in ('total_ms','duration_ms'):
            if numeric(target.get(field)) and numeric(baseline.get(field)):
                value=max(0,target[field]-baseline[field]); break
        if value is None and numeric(entry.get('value_us')):
            value=entry['value_us']/1000
        if value is not None and entry.get('frame_key') is not None:
            key=entry['frame_key']
            values[key]=max(values.get(key,0),value)
    for interval in (problem.get('drawing_behavior_evidence') or {}).get('intervals',[]):
        start,end=interval.get('target_start_ms'),interval.get('target_end_ms')
        if numeric(start) and numeric(end) and interval.get('frame_key') is not None:
            values[interval['frame_key']]=max(0,end-start)
    return sum(values.values()) if values else None


def presentation_sort_key(problem):
    duration=measured_impact_duration(problem)
    return (presentation_priority(problem),
            -(problem.get('impact', {}).get('affected_frames') or 0),
            duration is None,-(duration or 0))


def aggregate_scope_findings(problems, level):
    """Merge identical measured mechanisms, never merely matching display titles."""
    from copy import deepcopy
    import json
    if level not in ('application','test-case'):
        return problems
    grouped={}; output=[]
    for p in problems:
        field=next((f for f in ('change_evidence','wait_change_evidence','target_wait_evidence','single_dataset_evidence') if p.get(f)),None)
        evidence=p.get('evidence',[])
        signatures=[e.get('signature') for e in evidence]
        keys=p.get('impact',{}).get('affected_frame_keys',[])
        if not field or not keys or not signatures or any(s!=signatures[0] for s in signatures) or not signatures[0]:
            output.append(deepcopy(p)); continue
        scope=p.get('scope',{})
        # Child attribution and actions distinguish different explanations of
        # the same slow function. Full call path distinguishes same-named symbols.
        child_patterns=sorted({tuple(sorted(c['name'] for c in
            (e.get('explanation',{}).get('child_breakdown') or {}).get('children',[])
            if c.get('delta_ms',0)>1e-6)) for e in evidence})
        signature=json.dumps([scope.get('app_name'),scope.get('test_scene_name') if level=='test-case' else None,
            field,p[field].get('kind'),signatures[0],child_patterns,p.get('action'),p.get('mechanism_identity'),
            p.get('result_type'),p.get('root_causes'),p.get('recommendations'),
            p.get('impact',{}).get('threshold_ms'),p.get('impact',{}).get('mode')],sort_keys=True,ensure_ascii=False)
        grouped.setdefault(signature,[]).append(p)
    for group in grouped.values():
        item=deepcopy(group[0])
        if len(group)==1:
            output.append(item); continue
        keys=sorted({k for p in group for k in p['impact']['affected_frame_keys']})
        solved=[]; unknown=[]
        for key in keys:
            statuses=[]
            for p in group:
                impact=p['impact']
                if key not in impact['affected_frame_keys']: continue
                statuses.append(None if impact.get('estimate_status','unavailable')=='unavailable' or key in impact.get('unestimated_frame_keys',[]) else key in impact.get('benefit_frame_keys',[]))
            if None in statuses or len(set(statuses))!=1: unknown.append(key)
            elif statuses[0]: solved.append(key)
        known=len(keys)-len(unknown)
        item['impact'].update(affected_frame_keys=keys,affected_frames=len(keys),
            benefit_frame_keys=solved,expected_benefit_frames=len(solved) if known else None,
            estimated_frame_count=known,unestimated_frame_count=len(unknown),unestimated_frame_keys=unknown,
            estimate_status='unavailable' if not known else 'partial' if unknown else 'complete')
        item['affected_jank_frames']=len(keys)
        if any('increment_relation' in p for p in group):
            item['increment_relation']={field:sorted({k for p in group for k in p.get('increment_relation',{}).get(field,[])})
                for field in ('new_frame_keys','persistent_frame_keys','unmatched_frame_keys','not_requested_frame_keys','supported_new_frame_keys')}
            item['increment_relation']['causal_claim']=False
        item['source_locations']=[deepcopy(location) for p in group for location in
            p.get('source_locations',[dict(problem_id=p.get('problem_id'),scope=p.get('scope',{}),
                frame_keys=p['impact']['affected_frame_keys'])])]
        item['scope']={k:v for k,v in item.get('scope',{}).items()
                       if all(p.get('scope',{}).get(k)==v for p in group)}
        item['evidence']=list({e['frame_key']:deepcopy(e) for p in group for e in p.get('evidence',[]) if 'frame_key' in e}.values())
        for field in ('change_evidence','wait_change_evidence','target_wait_evidence'):
            if item.get(field):
                item[field]['example_pairs']=list({e['frame_key']:deepcopy(e) for p in group for e in p[field].get('example_pairs',[]) if 'frame_key' in e}.values())[:3]
                item[field]['frame_count']=len(keys)
        if item.get('single_dataset_evidence'):
            item['single_dataset_evidence']['examples']=[dict(frame_key=e['frame_key'],profile=e.get('observed_profile'))
                for e in item['evidence'] if e.get('observed_profile')][:3]
            signature=item['evidence'][0].get('signature')
            if signature and signature[0]=='call':
                from .single_dataset_findings import call_title
                item['title']=call_title(signature,[e.get('observed_profile') for e in item['evidence']])
        if item.get('statistics_evidence'):
            from .statistics_first import statistics_title
            item['title']=statistics_title(item)
        if any(p.get('reference_comparison') for p in group):
            item['reference_comparison']=dict(basis='measured_reference_samples',extrapolated=False,
                pairs=list({e['frame_key']:deepcopy(e) for p in group
                    for e in (p.get('reference_comparison') or {}).get('pairs',[])}.values()))
        if any(p.get('operation_comparison') for p in group):
            item['operation_comparison']=dict(basis='multiple_operation_populations', paired_frames=False, causal_claim=False,
                parts=[part for p in group for part in
                       (p.get('operation_comparison') or {}).get('parts', [p['operation_comparison']] if p.get('operation_comparison') else [])])
        if item.get('change_evidence'):
            from .function_change import change_title
            signature=item['evidence'][0]['signature']
            item['title']=change_title(signature[2],item['change_evidence']['kind'],
                [e['explanation'] for e in item['evidence'] if e.get('explanation')])
        from .analysis_state import fingerprint
        for field in ('function_wait_evidence','function_wait_intervals','thread_work_evidence'):
            if any(p.get(field) for p in group):
                item[field]=list({fingerprint(row):deepcopy(row) for p in group for row in p.get(field,[])}.values())
        item.pop('related_changes',None)
        output.append(item)
    return output


def link_findings(problems):
    def members(p): return set(p.get('impact',{}).get('affected_frame_keys',[]))
    detailed=[p for p in problems if any(p.get(f) for f in
        ('change_evidence','wait_change_evidence','target_wait_evidence','single_dataset_evidence'))]
    output=[]
    for source in problems:
        item=dict(source)
        if source in detailed:
            output.append(item); continue
        keys=members(source); linked=set(); confirmed=set(); links=[]
        for detail in detailed:
            a,b=source.get('scope',{}),detail.get('scope',{})
            if any(a.get(k) is not None and b.get(k) is not None and str(a[k])!=str(b[k])
                   for k in ('app_name','test_scene_name','operation_ordinal')):
                continue
            shared=keys & members(detail)
            if not shared: continue
            linked.update(shared)
            if detail.get('result_type')=='root_cause': confirmed.update(shared)
            links.append(dict(problem_id=detail['problem_id'],frame_keys=sorted(shared),
                              relation='same_frame_measured_change',causal_claim=False))
        if links:
            item['related_changes']=dict(links=links,covered_frame_keys=sorted(linked),
                remaining_frame_keys=sorted(keys-confirmed),causal_claim=False)
        output.append(item)
    return output


def aggregate_cross_execution_clues(problems, mode='difference'):
    """Merge only the same unmatched-jank clue across repeated executions."""
    from copy import deepcopy
    from .analysis_state import fingerprint
    from .problem_impact import estimate_impact
    grouped={}; output=[]
    for problem in problems:
        scope=problem.get('scope',{})
        if (problem.get('observation_kind')!='unmatched_jank' or problem.get('evidence')
                or scope.get('test_scene_trial_id') is None):
            output.append(deepcopy(problem)); continue
        key=(scope.get('app_name'),scope.get('test_scene_name'),scope.get('operation_ordinal'),
             problem.get('title'))
        grouped.setdefault(key,[]).append(problem)
    for key,items in grouped.items():
        item=deepcopy(items[0])
        if len(items)==1:
            output.append(item); continue
        members=sorted({frame for problem in items
                        for frame in problem.get('impact',{}).get('affected_frame_keys',[])})
        item.update(problem_id=fingerprint(['unmatched_jank_aggregate_v1',key]),
            scope={name:value for name,value in item.get('scope',{}).items()
                   if name!='test_scene_trial_id'}, impact=estimate_impact(members,[],mode),
            recurrence=dict(execution_count=len(items),
                by_execution=[dict(execution_id=problem.get('scope',{}).get('test_scene_trial_id'),
                    frame_keys=problem.get('impact',{}).get('affected_frame_keys',[])) for problem in items]),
            discovery_locations=[dict(problem_id=problem.get('problem_id'),scope=problem.get('scope',{}),
                location=problem.get('location',{})) for problem in items])
        output.append(item)
    return output


def finding_eligibility(problem):
    """Shared presentation gates for selection and its diagnostics."""
    if problem.get('analysis_deferred') or problem.get('observation_kind')=='operation_population_difference':
        return dict(function_change=False, wait_change=False, single_dataset_profile=False, root_cause=False)
    from .operation_comparison import comparison_metrics
    population_change=bool(problem.get('frame_presence_evidence') or problem.get('resource_comparison')) or not problem.get('population_fallback_only') and any(m.get('delta') is not None and m['delta']>0
        for m in comparison_metrics(problem.get('operation_comparison') or {}))
    return dict(
        function_change=bool(problem.get('change_evidence')),
        wait_change=bool(problem.get('wait_change_evidence') or problem.get('target_wait_evidence')) and problem.get('diagnosis_status')!='needs_more_evidence',
        single_dataset_profile=population_change or any(e.get('profile') for e in (problem.get('single_dataset_evidence') or {}).get('examples',[])),
        root_cause=problem.get('result_type')=='root_cause')


def organize_findings(problems):
    """Presentation projection: retain facts, separate measured problems from leads.

    Shared frames mean evidence association, never an explanation of every frame
    in a coarse interval. Only identical pending scopes/members are deduplicated.
    """
    from copy import deepcopy

    main=[]; clues=[]
    for original in problems:
        if original.get('analysis_deferred') or original.get('observation_kind')=='unmatched_jank':
            continue
        p=deepcopy(original)
        concrete=any(finding_eligibility(p).values())
        (main if concrete else clues).append(p)
    pending={}
    for clue in clues:
        scope=clue.get('scope',{})
        keys=set(clue.get('impact',{}).get('affected_frame_keys',[]))
        covered=set()
        for detail in main:
            other=detail.get('scope',{})
            if any(scope.get(k) is not None and other.get(k) is not None
                   and str(scope[k])!=str(other[k]) for k in
                   ('app_name','test_scene_name','test_scene_trial_id','operation_ordinal')):
                continue
            shared=keys & set(detail.get('impact',{}).get('affected_frame_keys',[]))
            if shared:
                # Presentation deduplication only: the unresolved observation
                # stays attached to the concrete finding, never becomes causal.
                covered.update(shared)
                detail.setdefault('location_clues',[]).append(dict(
                    title=clue.get('title',''), frame_keys=sorted(shared),
                    problem_id=clue.get('problem_id'), causal_claim=False))
        remaining=keys-covered
        if keys and not remaining:
            continue
        # Empty member lists cannot be assumed to identify the same frames.
        signature=(tuple(sorted((k,str(v)) for k,v in scope.items())),
                   tuple(sorted(remaining)), None if keys else clue.get('problem_id',id(clue)))
        if signature not in pending:
            pending[signature]=dict(scope=scope,frame_keys=sorted(remaining),
                affected_frames=len(remaining) if keys else clue.get('impact',{}).get('affected_frames'),
                observations=[], has_frame_members=bool(keys))
        pending[signature]['observations'].append(clue)
    return dict(problems=sorted(main,key=presentation_sort_key),
                pending=sorted(pending.values(),key=lambda p:-(p['affected_frames'] or 0)))
