"""Single analysis entry point; input-specific behavior is explicit policy.

Scope selection and budgets remain with input adapters. The established
primary result is preserved; additional investigations append explanations.
"""
from .rules import analyze_observation, plan_evidence_query
from .network import interval_network_hypotheses
from .explanations import investigate, append_explanations
from .mechanisms import (build_frame_mechanism_context, frame_mechanism_hypotheses,
                         interval_image_work_hypotheses)


def analysis_policy(config, path='frame'):
    """Resolve existing behavior without silently widening a legacy policy."""
    if path=='frame':return dict(config.get('analysis_policy') or {})
    if path in ('window','startup_wait'):
        return dict(config.get('analysis_policy') or {}, **{
            key:value for key,value in (config.get('thresholds') or {}).items()
            if value is not None})
    raise ValueError('Unknown analysis policy path: '+str(path))


def frame_mechanism_results(findings, *, eligible_ids=None, audit_out=None):
    """Analyze supplementary mechanisms once, before report projection.

    Recurrence uses the complete analyzed cohort as before; only requested
    target findings get conclusions. Baseline lookup and ranking are shared.
    """
    by_id={row['observation_id']:row for row in findings}
    candidates={}
    context=build_frame_mechanism_context(findings,candidates)
    output={}
    for finding in findings:
        identity=finding['observation_id']
        if finding.get('side')!='target' or finding.get('metric_kind')!='jank':continue
        if eligible_ids is not None and identity not in eligible_ids:continue
        baseline=by_id.get((finding.get('comparison') or {}).get('baseline_observation_id'))
        policy=finding.get('supplementary_policy') or finding.get('frequency_policy')
        output[identity]=frame_mechanism_hypotheses(finding,baseline=baseline,
            context=context,limit=2,candidate_cache=candidates,policy=policy)
        # Existing slots retain their order. New investigations only append.
        if (finding.get('hypotheses') or [{}])[0].get('mechanism')=='excluded_by_constraint':continue
        investigation=investigate(finding,policy,include_existing=False)
        if audit_out is not None and investigation['diagnostics']:
            audit_out[identity]=investigation['diagnostics']
        output[identity]=append_explanations(output[identity],investigation['causes'])
        # Supplementary entries follow the primary, even when no old mechanism exists.
        output[identity]=[dict(row,rank=index+2) for index,row in enumerate(output[identity])]
    return output
