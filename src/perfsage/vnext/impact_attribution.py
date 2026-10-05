"""Set-based impact, overlap and target/baseline transition accounting."""
from collections import defaultdict
from statistics import median


VERSION='impact-attribution/2'


def build(findings,validation):
    by_id={row['observation_id']:row for row in findings}
    matrix=validation.get('matrix') or []
    hypotheses={row['id']:row for row in validation.get('hypotheses') or []}
    target_ids={row['observation_id'] for row in findings if row.get('side')=='target'
                and row.get('metric_kind')=='jank' and (row.get('selection') or {}).get('selected')}
    statuses={(row['hypothesis_id'],row['observation_id']):row.get('status') for row in matrix}
    support=defaultdict(lambda:defaultdict(set));impacts=defaultdict(dict)
    for row in matrix:
        if row.get('status')!='supported':continue
        identity=row['observation_id'];hid=row['hypothesis_id'];side=row.get('side') or by_id.get(identity,{}).get('side')
        if hid not in hypotheses or (side=='target' and identity not in target_ids):continue
        support[hid][side].add(identity);impacts[identity][hid]=int(row.get('impact_duration_ns') or 0)
    target_to_baselines={}
    for identity,finding in by_id.items():
        if identity not in target_ids:continue
        comparison=finding.get('comparison') or {};ids=[]
        if comparison.get('baseline_observation_id'):ids.append(comparison['baseline_observation_id'])
        ids.extend(comparison.get('baseline_observation_ids') or [])
        target_to_baselines[identity]=set(ids)
    target_membership=defaultdict(set)
    for hid,sides in support.items():
        for identity in sides['target']:target_membership[identity].add(hid)
    primary={}
    for identity,hids in target_membership.items():
        primary[identity]=max(hids,key=lambda hid:(impacts[identity].get(hid,0),hid))
    rows=[]
    for hid,item in hypotheses.items():
        target=set(support[hid]['target']);baseline=set(support[hid]['baseline'])
        persistent=set();new=set();unmatched=set();unknown=set()
        for identity in target:
            references=target_to_baselines.get(identity,set())
            if not references:unmatched.add(identity)
            elif references&baseline:persistent.add(identity)
            elif all(statuses.get((hid,ref)) in ('refuted','not_applicable') for ref in references):new.add(identity)
            else:unknown.add(identity)
        baseline_to_targets=defaultdict(set)
        for identity,references in target_to_baselines.items():
            for reference in references:baseline_to_targets[reference].add(identity)
        improved={reference for reference in baseline if baseline_to_targets[reference] and
                  all(statuses.get((hid,identity)) in ('refuted','not_applicable')
                      for identity in baseline_to_targets[reference])}
        unknown_improvement={reference for reference in baseline if baseline_to_targets[reference] and
                             reference not in improved and not baseline_to_targets[reference]&target}
        exclusive={identity for identity in target if len(target_membership[identity])==1}
        overlap=target-exclusive
        rows.append(dict(hypothesis_id=hid,signature_key=item.get('signature_key'),title=item.get('title'),
            mechanism=item.get('mechanism'),target_affected_frames=len(target),baseline_affected_frames=len(baseline),
            median_impact_ns=int(median([impacts[identity].get(hid,0) for identity in target])) if target else 0,
            new_frames=len(new),persistent_frames=len(persistent),improved_frames=len(improved),
            unknown_transition_frames=len(unknown),unknown_improvement_frames=len(unknown_improvement),
            unmatched_frames=len(unmatched),exclusive_frames=len(exclusive),overlap_frames=len(overlap),
            primary_frames=sum(primary.get(identity)==hid for identity in target),
            target_observation_ids=sorted(target),baseline_observation_ids=sorted(baseline),
            new_observation_ids=sorted(new),persistent_observation_ids=sorted(persistent),
            improved_observation_ids=sorted(improved),unknown_transition_observation_ids=sorted(unknown),
            unknown_improvement_observation_ids=sorted(unknown_improvement),
            unmatched_observation_ids=sorted(unmatched)))
    rows.sort(key=lambda row:(-row['new_frames'],-row['target_affected_frames'],-row['primary_frames'],row['title'] or ''))
    target_union=set(target_membership);explained=set(validation.get('unexplained_target_observation_ids') or [])
    target_total=len(target_ids)
    return dict(schema=VERSION,problems=rows,target_jank_frames=target_total,
        explained_union_frames=len(target_union),unexplained_frames=len(explained),
        overlap_frames=sum(len(hids)>1 for hids in target_membership.values()),
        accounting_complete=(target_union|explained==target_ids and not target_union&explained),
        primary_assignment={identity:hid for identity,hid in sorted(primary.items())})


def build_pattern_attribution(patterns,findings):
    """Attribute reportable population patterns by exact target-jank sets."""
    target_ids={str(row['observation_id']) for row in findings
                if row.get('side')=='target' and row.get('metric_kind')=='jank'
                and (row.get('selection') or {}).get('selected')}
    reportable=[row for row in patterns if row.get('reportable') is not False]
    members={row['id']:{str(value) for value in row.get('affected_observation_ids') or []}&target_ids
             for row in reportable}
    membership=defaultdict(set)
    for pattern_id,identities in members.items():
        for identity in identities:membership[identity].add(pattern_id)
    primary={}
    by_id={row['id']:row for row in reportable}
    for identity,pattern_ids in membership.items():
        def rank(pattern_id):
            row=by_id[pattern_id];validation=row.get('counterexample_validation') or {}
            return (float(validation.get('relative_risk') or 0),
                    -len(members.get(pattern_id,set())),pattern_id)
        primary[identity]=max(pattern_ids,key=rank)
    rows=[]
    for pattern in reportable:
        pattern_id=pattern['id'];affected=members[pattern_id]
        exclusive={identity for identity in affected if len(membership[identity])==1}
        overlap=affected-exclusive
        row=dict(pattern_id=pattern_id,title=pattern.get('title'),kind=pattern.get('kind'),
            affected_jank_frames=len(affected),exclusive_frames=len(exclusive),overlap_frames=len(overlap),
            primary_frames=sum(primary.get(identity)==pattern_id for identity in affected),
            affected_observation_ids=sorted(affected),exclusive_observation_ids=sorted(exclusive),
            overlap_observation_ids=sorted(overlap))
        rows.append(row);pattern['impact_attribution']=row
    rows.sort(key=lambda row:(-row['affected_jank_frames'],-row['exclusive_frames'],
                              -row['primary_frames'],row.get('title') or ''))
    union=set(membership);uncovered=target_ids-union
    return dict(schema='cross-frame-pattern-impact/1',patterns=rows,
        target_jank_frames=len(target_ids),covered_union_frames=len(union),
        uncovered_frames=len(uncovered),overlap_frames=sum(len(value)>1 for value in membership.values()),
        coverage_ratio=round(len(union)/max(1,len(target_ids)),4),
        uncovered_observation_ids=sorted(uncovered),
        primary_assignment={identity:pattern_id for identity,pattern_id in sorted(primary.items())})
