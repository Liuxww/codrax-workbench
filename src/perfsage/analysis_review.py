"""Review finding coverage and overlap without merging different explanations."""

from .finding_links import presentation_sort_key

def build_review(problems, target_jank_keys):
    catalog=set(target_jank_keys)
    accounted=set(); explained=set(); benefit=set(); actionable=set()
    def maturity(problem):
        # Concrete measured evidence is a problem candidate.  Interval and light
        # direction observations are investigation clues and must not bury it merely
        # because their candidate range is broad.
        if problem.get('evidence'):
            return 0
        if problem.get('history_evidence'):
            return 1
        if problem.get('direction_evidence'):
            return 2
        if problem.get('interval_evidence'):
            return 3
        return 4

    ranked=sorted(problems,key=lambda p:(presentation_sort_key(p)[0],maturity(p),*presentation_sort_key(p)[1:],
        -(p['impact'].get('expected_benefit_frames') or 0),p['problem_id']))
    for problem in ranked:
        impact=problem['impact']
        members=set(impact['affected_frame_keys']) & catalog
        if problem.get('evidence') or problem.get('direction_evidence') or problem.get('history_evidence') or problem.get('interval_evidence'):
            accounted.update(members)
        if problem.get('result_type')=='root_cause': explained.update(members)
        if problem.get('action'): actionable.update(members)
        actionable.update(entry['frame_key'] for entry in problem.get('recommendations',[])
                          if entry.get('frame_key') in members and entry.get('solution',{}).get('actions'))
        benefit.update(set(impact.get('benefit_frame_keys',[])) & members)
    relationships=[]
    call_groups={}
    for problem in ranked:
        for item in problem.get('evidence',[]):
            sig=item.get('signature',[])
            if sig and sig[0]=='call':
                call_groups.setdefault((item['frame_key'],sig[1]),[]).append((tuple(sig[2]),problem['problem_id']))
    nested={}
    for (frame,role),values in call_groups.items():
        for path,child in values:
            parents=[(other,parent) for other,parent in values if parent!=child and len(other)<len(path) and path[:len(other)]==other]
            if not parents: continue
            longest=max(len(other) for other,parent in parents)
            for other,parent in parents:
                if len(other)==longest: nested.setdefault((parent,child),set()).add(frame)
    for (parent,child),frames in sorted(nested.items()):
        relationships.append(dict(relation='nested_observation',parent_problem_id=parent,
            child_problem_id=child,frame_keys=sorted(frames),causal_claim=False))
    return dict(total_jank_frames=len(catalog),observed_frames=len(accounted),
        unexplained_frame_keys=sorted(catalog-explained),uncovered_frame_keys=sorted(catalog-accounted),
        frames_with_actions=len(actionable),confirmed_root_cause_frames=len(explained),
        individually_estimated_benefit_frames=len(benefit) if any(p['impact'].get('estimated_frame_count',0)>0 for p in problems) else None,
        combined_benefit_estimated=False, ranked_problem_ids=[p['problem_id'] for p in ranked],
        relationships=relationships)
