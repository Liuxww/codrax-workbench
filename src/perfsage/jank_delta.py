"""Target-jank matching coverage; totals remain independent of matching."""
from collections import Counter
from .cross_frame_diagnosis import _frame_key


def reconcile_jank_delta(data, problems):
    target=set(data['target_jank_keys']); baseline={_frame_key(r) for r in data.get('baseline_jank', [])}
    matches=data.get('matches',{})
    uses=Counter(m['baseline_frame_key'] for m in matches.values())
    pairs={t:m['baseline_frame_key'] for t,m in matches.items()
           if uses[m['baseline_frame_key']]==1 and m.get('quality','high')=='high'
           and t in data['target_by_key'] and m['baseline_frame_key'] in data['baseline_by_key']}
    rows=[]; used_t=set()
    for t,b in sorted(pairs.items()):
        if t not in target: continue
        kind='persistent' if b in baseline else 'new'
        rows.append(dict(target_frame_key=t,baseline_frame_key=b,kind=kind))
        used_t.add(t)
    requested=set(data.get('matching_requested_keys',target))
    rows.extend(dict(target_frame_key=k,baseline_frame_key=None,
        kind='unmatched_target' if k in requested else 'not_requested') for k in sorted(target-used_t))
    new={r['target_frame_key'] for r in rows if r['kind']=='new'}
    persistent={r['target_frame_key'] for r in rows if r['kind']=='persistent'}
    unmatched=(target-used_t)&requested
    supported=set()
    for p in problems:
        impact=p.get('impact',{})
        members=set(impact.get('affected_frame_keys',[]))
        # Threshold recovery is supporting evidence only, never a causal proof.
        support=(members & new & set(impact.get('benefit_frame_keys',[]))) if p.get('evidence_basis')!='target_feature' else set()
        supported.update(support)
        p['increment_relation']=dict(new_frame_keys=sorted(members & new),
            persistent_frame_keys=sorted(members & persistent),unmatched_frame_keys=sorted(members & unmatched),
            not_requested_frame_keys=sorted(members & (target-requested)),
            supported_new_frame_keys=sorted(support),causal_claim=False)
    counts=Counter(r['kind'] for r in rows)
    return dict(target_janks=len(target),baseline_janks=len(baseline),net_delta=len(target)-len(baseline),
        counts=dict(counts),rows=rows,supported_new_frame_keys=sorted(supported),
        unsupported_new_frame_keys=sorted(new-supported),
        matching_direction='target_to_baseline',
        target_coverage_complete={r['target_frame_key'] for r in rows}==target)
