"""Bring post-validated per-frame causes back into scoped findings and ideal benefit."""
from copy import deepcopy
import logging
from .analysis_state import fingerprint
from .problem_impact import estimate_impact
from .analysis_review import build_review

LOGGER=logging.getLogger('perfsage.pipeline')


def _explanation_identity(cause):
    """Conservative identity, not a category-level guess about causal equivalence.

    Keep the full context until an explicit mechanism node can establish that
    different measurements describe the same explanation. Over-splitting is
    preferable to silently combining different responsibilities/resources.
    """
    return fingerprint([cause.get('context') or {},cause.get('evidence') or ''])


def apply_frame_feedback(analysis, frame_output, rows):
    result=deepcopy(analysis)
    groups={}
    recommendations={}
    for frame in frame_output['frames']:
        if frame['status']!='explained': continue
        key=frame['frame_key']; row=rows[key]
        for suggestion in frame.get('detail',{}).get('recommendations',[]):
            refs=suggestion.get('root_cause_refs',[])
            if len(refs)==1 and refs[0].get('frame_key')==key:
                recommendations.setdefault((key,str(refs[0].get('root_cause_id'))),[]).append(suggestion)
        for cause in frame.get('detail',{}).get('root_causes',[]):
            if not isinstance(cause,dict) or not cause.get('cause') or cause.get('source') not in {'rule_confirmed','codrax_validated'}:
                LOGGER.warning('stage=frame_feedback frame_key=%s reason=unusable_confirmed_cause expected=cause_and_validated_source',key)
                continue
            scope={k:row.get(k) for k in ('app_name','test_scene_name','operation_ordinal','atom_scene_operation','operation_type')}
            group=fingerprint([scope,cause.get('root_cause_id'),cause.get('perfsage_category'),
                               cause['cause'],_explanation_identity(cause)])
            if group not in groups: groups[group]=dict(scope=scope,cause=cause,members={})
            # Multiple ranks referring to the same problem do not duplicate one frame.
            previous=groups[group]['members'].get(key)
            if previous is not None and previous.get('impact_ms')!=cause.get('impact_ms'):
                cause=dict(cause,impact_ms=None)  # Conflicting attribution stays unknown.
            groups[group]['members'][key]=cause
    added=[]
    for group,value in groups.items():
        members=value['members']; measurements=[]
        for key,cause in members.items():
            measurements.append(dict(frame_key=key,duration_ms=rows[key].get('function_cost'),
                target_ms=cause.get('impact_ms'),baseline_ms=0,confirmed_contribution=True))
        # impact_ms is the final problem attribution, already differential where
        # applicable. Do not subtract the whole baseline frame duration again.
        impact=estimate_impact(list(members),measurements,analysis.get('mode','difference'))
        advice=[]
        for key,cause in members.items():
            for suggestion in recommendations.get((key,str(cause.get('root_cause_id'))),[]):
                advice.append(dict(frame_key=key,solution=deepcopy(suggestion)))
        added.append(dict(problem_id=group,scope=value['scope'],title=value['cause']['cause'],
            result_type='root_cause',root_causes=[value['cause']],impact=impact,
            evidence=[dict(frame_key=k,validated_cause=c) for k,c in members.items()],
            description='逐帧后校验通过；影响范围仅包含实际确认该问题的帧。',action=None,
            recommendations=advice,origin='frame_feedback'))
    LOGGER.info('stage=frame_feedback confirmed_problems=%d confirmed_frames=%d next=publish_scoped_findings',
                len(added),len({k for value in groups.values() for k in value['members']}))
    result['problems']=[p for p in result['problems'] if p.get('origin')!='frame_feedback']+added
    result['coverage']=frame_output['coverage']
    result['frame_results']=frame_output['frames']
    result['review']=build_review(result['problems'],rows.keys())
    result['problems'].sort(key=lambda p:(-p['impact']['affected_frames'],-(p['impact'].get('expected_benefit_frames') or 0)))
    return result
