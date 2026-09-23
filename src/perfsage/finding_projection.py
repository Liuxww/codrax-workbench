"""One bottom-up projection for operation focus and every parent summary."""
from copy import deepcopy
from collections import defaultdict
from .finding_links import organize_findings, aggregate_scope_findings, presentation_sort_key
from .function_change import change_title
from .operation_normalization import canonical_operation_name, _unresolved_name
from .analysis_state import fingerprint


def display_problem(problem):
    """Apply current titles to saved artifacts without rerunning the analysis."""
    result=dict(problem)
    if problem.get('statistics_evidence'):
        from .statistics_first import statistics_title
        result['title']=statistics_title(problem)
    if problem.get('single_dataset_evidence'):
        entries=problem.get('evidence',[])
        signature=entries[0].get('signature') if entries else None
        if signature and signature[0]=='call':
            from .single_dataset_findings import call_title
            result['title']=call_title(signature,[e.get('observed_profile') for e in entries])
    cause=problem.get('wait_cause_evidence') or {}
    if cause.get('code')=='cpu_competition' and cause.get('competitors'):
        competitors=cause['competitors']
        names='、'.join(str(item['thread']) for item in competitors[:3])
        more='等' if len(competitors)>3 else ''
        dependency=(cause.get('threads') or ['依赖线程'])[0]
        state='等待CPU较长' if problem.get('evidence_basis')=='target_feature' else '等待CPU增加'
        result['title']=f'{dependency}{state}，疑似与{names}{more}竞争CPU'
    change=problem.get('change_evidence')
    if change:
        signature=next((e.get('signature') for e in problem.get('evidence',[])
                        if e.get('signature') and e['signature'][0]=='call'),None)
        if signature and len(signature)>2:
            pairs=[e['explanation'] for e in problem.get('evidence',[]) if e.get('explanation')]
            samples_only=not pairs
            pairs=pairs or change.get('example_pairs',[])
            result['title']=change_title(signature[2],change.get('kind',problem.get('change_kind','')),pairs)
            if samples_only and pairs and len(pairs)<(problem.get('impact',{}).get('affected_frames') or 0):
                result['title']+='（已核查样本）'
    if problem.get('operation_comparison'):
        from .operation_comparison import comparison_title
        title=comparison_title(problem)
        if title:
            result['title']=title
    return result


def _focus_problems(problems):
    """Prefer an explained mechanism over the shallower symptom it explains.

    This projection only changes the paginated executive focus.  The complete
    problem table still contains every measured finding.  A deeper finding may
    hide a symptom here only when their scopes are compatible and their measured
    frame members substantially overlap; a convincing title alone is never
    sufficient.
    """
    def members(p):
        return set(p.get('impact',{}).get('affected_frame_keys',[]))
    def compatible(a,b):
        left,right=a.get('scope',{}),b.get('scope',{})
        return not any(left.get(k) is not None and right.get(k) is not None
                       and str(left[k])!=str(right[k]) for k in
                       ('app_name','test_scene_name','test_scene_trial_id','operation_ordinal'))
    def depth(p):
        if p.get('result_type')=='root_cause': return 5
        cause=p.get('wait_cause_evidence') or {}
        if cause.get('causal_claim') is True: return 4
        change=p.get('change_evidence') or {}
        if change or p.get('single_dataset_evidence'):
            paths=[e.get('signature') for e in p.get('evidence',[])]
            path_depth=max([len(sig[2]) for sig in paths
                            if sig and sig[0]=='call' and len(sig)>2]+[0])
            return 2+min(path_depth,9)*.05
        if p.get('wait_change_evidence') or p.get('target_wait_evidence'): return 1
        return 0
    def explicitly_linked(shallow,deeper):
        if deeper.get('parent_feature_id')==shallow.get('problem_id'): return True
        links=(shallow.get('related_changes') or {}).get('links',[])
        if any(link.get('problem_id')==deeper.get('problem_id') for link in links): return True
        shallow_paths=[e.get('signature') for e in shallow.get('evidence',[])]
        deep_paths=[e.get('signature') for e in deeper.get('evidence',[])]
        return any(a and b and a[0]=='call' and b[0]=='call' and a[1]==b[1]
                   and len(a[2])<len(b[2]) and list(b[2][:len(a[2])])==list(a[2])
                   for a in shallow_paths for b in deep_paths)
    def deeper_explains(shallow,deeper):
        if shallow.get('drawing_behavior_evidence'): return False
        if depth(deeper)<=depth(shallow) or not compatible(shallow,deeper): return False
        shallow_members,deep_members=members(shallow),members(deeper)
        if not shallow_members or not deep_members: return False
        overlap=len(shallow_members & deep_members)/len(shallow_members)
        # Direct task-graph descendants need majority coverage.  Independently
        # found causes use a stricter threshold so correlated facts do not get
        # silently promoted to explanations.
        threshold=.6 if explicitly_linked(shallow,deeper) else .8
        return overlap>=threshold and (explicitly_linked(shallow,deeper) or depth(deeper)>=4)
    visible=[p for p in problems if not any(deeper_explains(p,other) for other in problems if other is not p)]
    # The same mechanism can recur in several executions.  In the executive
    # focus it is one finding with a unioned impact, not repeated prose.  The
    # full table below still preserves each measured occurrence.
    merged={}
    for p in visible:
        scope=p.get('scope',{})
        key=(p.get('title',''),scope.get('app_name'),scope.get('test_scene_name'),scope.get('operation_ordinal'),
             fingerprint([e.get('signature') for e in p.get('evidence',[])]),
             fingerprint([p.get('mechanism_identity'),p.get('action')]))
        if p.get('drawing_behavior_evidence'):
            key+=(scope.get('test_scene_trial_id'),)
        if p.get('interval_trace_evidence'):
            interval=p['interval_trace_evidence']
            key+=('interval',interval.get('trial',scope.get('test_scene_trial_id')),
                  interval.get('start_ms'),interval.get('end_ms'))
        if key not in merged:
            from copy import deepcopy
            merged[key]=deepcopy(p); continue
        current=merged[key]
        keys=members(current)|members(p)
        current.setdefault('impact',{})['affected_frame_keys']=sorted(keys)
        current['impact']['affected_frames']=len(keys) if keys else (
            (current['impact'].get('affected_frames') or 0)+(p.get('impact',{}).get('affected_frames') or 0))
        current['evidence']=current.get('evidence',[])+p.get('evidence',[])
        current['source_locations']=current.get('source_locations',[])+p.get('source_locations',[])
        for field in ('function_wait_evidence','function_wait_intervals','thread_work_evidence'):
            if p.get(field):
                current[field]=list({fingerprint(row):row for row in current.get(field,[])+p[field]}.values())
    return sorted(merged.values(),key=lambda p:(*presentation_sort_key(p),-depth(p),p.get('title','')))



def finding_hierarchy(problems):
    """Select once at operation level; parents only aggregate selected children.

    Pagination is presentation-only. All operation findings feed the parent,
    including findings beyond the first page. Raw audit findings stay intact.
    """
    buckets=defaultdict(list)
    for original in problems:
        p=display_problem(deepcopy(original))
        scope=p.get('scope',{})
        name=canonical_operation_name(scope.get('atom_scene_operation') or '')
        if name and _unresolved_name(name):
            continue
        identity=name or scope.get('operation_ordinal')
        key=(scope.get('app_name'),scope.get('test_scene_name'),identity)
        p.setdefault('source_locations',[dict(problem_id=p.get('problem_id'),
            scope=deepcopy(scope),frame_keys=list(p.get('impact',{}).get('affected_frame_keys',[])))])
        buckets[key].append(p)
    operations=[]
    for entries in buckets.values():
        operations.extend(_focus_problems(organize_findings(entries)['problems']))
    def parent(children,level):
        return sorted([display_problem(p) for p in aggregate_scope_findings(children,level)],
                      key=presentation_sort_key)
    cases=parent(operations,'test-case')
    apps=parent(cases,'application')
    return {'operation':sorted(operations,key=presentation_sort_key),
            'test-case':cases,'application':apps,'overview':deepcopy(apps)}
