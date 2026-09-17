"""Finite investigation routing; analytical steps do not choose their successors."""


def assess_evidence(context):
    evidence=context['evidence']
    complete=evidence['complete_by_frame']
    found=sorted(k for k,values in evidence['values_by_frame'].items() if values)
    unknown=sorted(k for k,ok in complete.items() if not ok)
    negative=sorted(k for k,ok in complete.items() if ok and k not in found)
    status='feature_observed' if found else 'facts_incomplete' if unknown else 'feature_not_observed'
    return dict(context=dict(context, assessment=dict(status=status, observed_frame_keys=found,
        negative_frame_keys=negative, unknown_frame_keys=unknown)))


class InvestigationStrategy:
    """No available evidence is not a reason to arbitrarily switch tree types."""
    def __call__(self, node, context):
        if node=='inspect': return {'next':'assess'}
        if node=='assess' and context['assessment']['status']=='feature_observed':
            return {'next':'aggregate'}
        return {}
