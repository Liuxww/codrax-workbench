"""Quantitative eligibility, distinct from retrieval and historical identity.

Strata contain independent-execution aggregates, never individual frame rows.
The common reference population uses declared weights or baseline exposure.
"""
import math
from .contracts import stable_id

VERSION='comparison-scope/1'
FIELDS=('product','platform','hardware','refresh_policy','scenario','collection_signature')


def scope_identity(scope):
    if not isinstance(scope,dict):return None
    values=[scope.get(key) for key in FIELDS]
    if any(not isinstance(value,str) or not value.strip() for value in values):return None
    return tuple(values)


def pair_eligibility(target,baseline):
    left=scope_identity(target.get('comparison_scope'))
    right=scope_identity(baseline.get('comparison_scope'))
    if left is None or right is None:return 'scope_incomplete'
    return 'eligible' if left==right else 'scope_mismatch'


def _number(value,positive=False):
    return (not isinstance(value,bool) and isinstance(value,(int,float)) and
            math.isfinite(value) and (value>0 if positive else value>=0))


def stratified_rates(rows,weights=None):
    """No causal claim or population extrapolation from descriptive rates.

    Counts may exceed opportunity counts (event frequency). A missing stratum
    is excluded explicitly, not silently imputed to zero. Duplicate aggregates
    are ambiguous even when their payloads happen to match.
    """
    groups={};unknown=[]
    for index,row in enumerate(rows):
        if not isinstance(row,dict):raise ValueError('stratum must be an object')
        identity=scope_identity(row.get('scope'));side=row.get('side')
        if side not in ('target','baseline'):raise ValueError('invalid stratum side')
        if identity is None:
            unknown.append(dict(row=index,reason='scope_incomplete'));continue
        if not _number(row.get('count')) or not _number(row.get('opportunities'),True):
            unknown.append(dict(row=index,reason='count_or_exposure_invalid'));continue
        key=stable_id('stratum',identity)
        grouped=groups.setdefault(key,dict(scope=dict(zip(FIELDS,identity)),rows={}))
        grouped['rows'].setdefault(side,[]).append(row)
    eligible=[];excluded=[]
    for key,group in sorted(groups.items()):
        sides=group['rows'];reason=None
        if any(len(sides.get(side,[]))!=1 for side in ('target','baseline')):
            reason='missing_or_duplicate_stratum'
        elif any(sides[side][0].get('coverage_status')!='complete' for side in sides):
            reason='coverage_incomplete'
        if reason:
            excluded.append(dict(stratum_id=key,scope=group['scope'],reason=reason));continue
        t,b=sides['target'][0],sides['baseline'][0]
        weight=weights.get(key) if weights is not None else b['opportunities']
        if not _number(weight,True):
            excluded.append(dict(stratum_id=key,scope=group['scope'],reason='reference_weight_missing'));continue
        eligible.append(dict(stratum_id=key,scope=group['scope'],weight=float(weight),
            target_count=t['count'],baseline_count=b['count'],target_exposure=t['opportunities'],
            baseline_exposure=b['opportunities'],target_rate=t['count']/t['opportunities'],
            baseline_rate=b['count']/b['opportunities']))
    total=sum(row['weight'] for row in eligible)
    for row in eligible:row['weight']/=total
    target=sum(row['weight']*row['target_rate'] for row in eligible) if total else None
    baseline=sum(row['weight']*row['baseline_rate'] for row in eligible) if total else None
    return dict(version=VERSION,status='complete' if eligible and not excluded and not unknown else
        'partial' if eligible else 'insufficient',strata=eligible,excluded=excluded,unknown=unknown,
        target_rate=target,baseline_rate=baseline,rate_difference=target-baseline if total else None,
        weight_basis='declared_reference' if weights is not None else 'baseline_exposure',
        inference_scope='checked_strata_only',causal_status='not_established')
