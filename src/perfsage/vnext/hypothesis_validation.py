"""Iterative, auditable validation of concrete frame hypotheses."""
from collections import defaultdict
from dataclasses import dataclass

from .contracts import stable_id
from .cross_frame import hypothesis_signature,hypothesis_title,hypothesis_impact_ns
from .causal_scope import application_association_complete


VERSION='hypothesis-validation/1'
_STATE_MECHANISMS={
    'running':{'function_load','cpu_supply','interrupt_pressure'},
    'runnable':{'priority_insufficiency'},
    'sleep':{'sleep_dependency'},
    'd':{'lock_contention'},
    'io':{'io_blocking'},
}


def _dominant_state(row):
    states=(row.get('result') or {}).get('states_ns') or {}
    values={name:max(0,int(states.get(name) or 0)) for name in _STATE_MECHANISMS}
    return max(values,key=values.get) if any(values.values()) else None


def _supported(row):
    if not application_association_complete(row):return []
    output=[];seen=set()
    hypotheses=list(row.get('validation_hypotheses') or [])+list(row.get('hypotheses') or [])
    for hypothesis in hypotheses:
        signature=hypothesis_signature(hypothesis)
        if signature and signature not in seen:
            output.append((signature,hypothesis));seen.add(signature)
    return output


def evidence_coverage_gap(row):
    """Missing coverage is unknown, never an implicit successful check."""
    if row.get('analysis_depth')!='deep':return 'deep_analysis_not_completed'
    result=row.get('result') or {};continuation=result.get('continuation') or {}
    if result.get('unknown_ns')!=0:return 'scheduler_coverage_incomplete'
    coverage=continuation.get('completed_coverage') or {}
    for name in ('time_range_complete','thread_scope_complete','event_families_complete'):
        if coverage.get(name) is not True:return name+'_unproven'
    if continuation.get('quality_gaps'):return 'trace_quality_gap'
    if (continuation.get('partial_reasons') or continuation.get('continuation_token') or
            coverage.get('wakeup_frontier_count') or
            continuation.get('stop_reason')=='budget_exhausted'):
        return 'partial_investigation'
    return None


@dataclass(frozen=True)
class ValidationEvidence:
    """One validation invocation owns these small indexes of unchanged facts."""
    associated: bool
    gap: object
    states: dict
    checks: dict
    deep: bool
    attempted_mechanisms: set
    supported: dict

    @classmethod
    def for_row(cls,row):
        checks=defaultdict(list)
        for check in row.get('hypothesis_checks') or []:
            checks[check.get('signature_key')].append(check)
        hypotheses=list(row.get('hypotheses') or [])+list(row.get('validation_hypotheses') or [])
        return cls(application_association_complete(row),evidence_coverage_gap(row),
                   (row.get('result') or {}).get('states_ns') or {},checks,
                   row.get('analysis_depth')=='deep',{item.get('mechanism') for item in hypotheses},
                   dict(_supported(row)))


def _assessment(row,hypothesis,signature,evidence=None):
    """Negative checks need an exact signature and an exhaustive check.

    Ranked root rules emit positives and candidates, not exhaustive negatives;
    their silence cannot refute a different cause, even within one mechanism.
    """
    evidence=evidence or ValidationEvidence.for_row(row)
    if not evidence.associated:return 'insufficient','application_frame_association_unproven'
    gap=evidence.gap
    states=evidence.states
    relevant=[state for state,mechanisms in _STATE_MECHANISMS.items()
              if hypothesis.get('mechanism') in mechanisms]
    if (not gap and relevant and
            all(state in states and states[state]==0 for state in relevant)):
        return 'not_applicable','required_state_absent'
    checks=evidence.checks.get(repr(signature),[])
    if (not gap and any(check.get('complete') is True and check.get('status')=='refuted'
                        for check in checks)):
        return 'refuted','complete_signature_check'
    attempted=checks or evidence.deep or hypothesis.get('mechanism') in evidence.attempted_mechanisms
    if attempted:return 'insufficient',gap or 'no_complete_signature_check'
    return 'unassessed','mechanism_not_checked'


def validate(findings,representative_plan,max_rounds=3,max_residual_representatives_per_branch=3):
    """Discover from representatives, validate globally, then revisit residuals.

    The current fact population may already contain deep facts.  This module is
    intentionally pure: it records which future engine queries can be skipped
    without coupling selection semantics to Trace extraction.
    """
    if isinstance(max_rounds,bool) or not isinstance(max_rounds,int) or max_rounds<1:
        raise ValueError('max_rounds must be a positive integer')
    if (isinstance(max_residual_representatives_per_branch,bool) or
            not isinstance(max_residual_representatives_per_branch,int) or
            max_residual_representatives_per_branch<1):
        raise ValueError('max_residual_representatives_per_branch must be a positive integer')
    by_id={row['observation_id']:row for row in findings}
    evidence={id(row):ValidationEvidence.for_row(row) for row in findings}
    assessments={}
    targets=[row for row in findings if row.get('side')=='target' and row.get('metric_kind')=='jank'
             and (row.get('selection') or {}).get('selected')]
    target_ids={row['observation_id'] for row in targets}
    ordered_reps=[identity for identity in representative_plan.get('representative_observation_ids',[])
                  if identity in target_ids]
    known={};rounds=[];explained=set();attempted=set()
    for round_index in range(1,max_rounds+1):
        if round_index==1:
            seeds=[identity for identity in ordered_reps if identity not in attempted]
        else:
            residual=sorted(target_ids-explained)
            preferred=[identity for identity in ordered_reps if identity in residual and identity not in attempted]
            # A failed residual seed must not hide a different unexplained
            # branch. Retain preferred representatives, then add one stable
            # untried seed from every still-uncovered state branch.
            seeds=list(preferred);counts=defaultdict(int)
            for identity in seeds:counts[_dominant_state(by_id[identity]) or 'unknown']+=1
            ranked=sorted((identity for identity in residual if identity not in attempted and identity not in seeds),
                          key=lambda identity:(-(int(by_id[identity].get('end_ns') or 0)-
                                                 int(by_id[identity].get('start_ns') or 0)),identity))
            for identity in ranked:
                if identity in attempted or identity in seeds:continue
                branch=_dominant_state(by_id[identity]) or 'unknown'
                if counts[branch]>=max_residual_representatives_per_branch:continue
                seeds.append(identity);counts[branch]+=1
        if not seeds:break
        attempted.update(seeds);new=[]
        for identity in seeds:
            for signature,hypothesis in evidence[id(by_id[identity])].supported.items():
                key=repr(signature)
                if key in known:continue
                known[key]=dict(id=stable_id('hypothesis',[VERSION,signature]),signature=signature,
                    title=hypothesis_title(hypothesis),mechanism=hypothesis.get('mechanism'),
                    origin_observation_ids=[identity],hypothesis=hypothesis)
                new.append(key)
        matrix=[];newly_explained=set()
        for key,catalog in known.items():
            signature=catalog['signature'];hypothesis=catalog['hypothesis']
            for row in findings:
                row_evidence=evidence[id(row)];supported=row_evidence.supported
                if signature in supported:
                    status='supported';impact=hypothesis_impact_ns(supported[signature])
                    if row['observation_id'] in target_ids:newly_explained.add(row['observation_id'])
                else:
                    assessment_key=(id(row),signature)
                    if assessment_key not in assessments:
                        assessments[assessment_key]=_assessment(row,hypothesis,signature,row_evidence)
                    status,reason=assessments[assessment_key]
                    impact=0 if status in ('refuted','not_applicable') else None
                matrix.append(dict(hypothesis_id=catalog['id'],observation_id=row['observation_id'],
                                   side=row.get('side'),status=status,impact_duration_ns=impact,
                                   reason='matching_positive_evidence' if status=='supported' else reason))
        before=len(explained);explained.update(newly_explained)
        rounds.append(dict(round=round_index,seed_observation_ids=seeds,
            new_hypothesis_ids=[known[key]['id'] for key in new],hypotheses_total=len(known),
            newly_explained_frames=len(explained)-before,explained_frames=len(explained),
            residual_frames=len(target_ids-explained),stop_reason=None,matrix=matrix))
        remaining_unattempted=(target_ids-explained)-attempted
        if not new and len(explained)==before and not remaining_unattempted:
            rounds[-1]['stop_reason']='no_new_hypothesis_or_coverage';break
        if not target_ids-explained:
            rounds[-1]['stop_reason']='all_target_jank_explained';break
    final_matrix=rounds[-1]['matrix'] if rounds else []
    support=defaultdict(lambda:defaultdict(set));unassessed=defaultdict(lambda:defaultdict(set))
    for row in final_matrix:
        if row['status']=='supported':support[row['hypothesis_id']][row.get('side')].add(row['observation_id'])
        elif row['status'] in ('unassessed','insufficient'):unassessed[row['hypothesis_id']][row.get('side')].add(row['observation_id'])
    catalog=[]
    for item in known.values():
        hid=item['id'];catalog.append(dict(id=hid,title=item['title'],mechanism=item['mechanism'],
            signature_key=repr(item['signature']),
            origin_observation_ids=item['origin_observation_ids'],
            target_supported_observation_ids=sorted(support[hid]['target']),
            baseline_supported_observation_ids=sorted(support[hid]['baseline']),
            target_unassessed_observation_ids=sorted(unassessed[hid]['target']&target_ids),
            baseline_unassessed_observation_ids=sorted(unassessed[hid]['baseline']),
            unassessed_observation_ids=sorted(unassessed[hid]['target']|unassessed[hid]['baseline']),
            validation_complete=not bool(unassessed[hid]['target']&target_ids),
            baseline_validation_complete=not bool(unassessed[hid]['baseline'])))
    catalog.sort(key=lambda row:(-len(row['target_supported_observation_ids']),row['title']))
    return dict(schema=VERSION,rounds=rounds,hypotheses=catalog,
        target_jank_frames=len(target_ids),explained_target_frames=len(explained),
        unexplained_target_observation_ids=sorted(target_ids-explained),
        representative_observation_ids=ordered_reps,
        coverage_ratio=round(len(explained)/max(1,len(target_ids)),4),matrix=final_matrix)
