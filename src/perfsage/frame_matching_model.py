"""Bounded population fitting using augmentation and unlabelled background pairs.

These proxies estimate feature discrimination, not cross-version accuracy.
"""
from bisect import bisect_left
from math import sqrt
from statistics import mean

from .frame_similarity import COEFFICIENTS, similarity


def quantile(values,p):
    values=sorted(values)
    if not values:return None
    location=(len(values)-1)*p;left=int(location);right=min(left+1,len(values)-1)
    return values[left]+(values[right]-values[left])*(location-left)


def aggregate(components,coefficients):
    denominator=sum(coefficients.get(k,0) for k in components)
    return sum(coefficients.get(k,0)*v for k,v in components.items())/denominator if denominator else 0.


def fit_population(target,baseline,weights,sigma):
    positive=[];background=[]
    for rows in (target,baseline):
        stride=max(1,len(rows)//64)
        times=[r['frame'].get('_operation_offset_us',0) for r in rows]
        for index in range(0,len(rows),stride):
            if index//stride>=64:break
            a=rows[index]
            # Deterministic masking, never assigns an observed cross-version pair.
            masked=dict(a,vectors={k:{n:v for j,(n,v) in enumerate(sorted(vector.items())) if j%7!=0} for k,vector in a['vectors'].items()},
                        sequence=[n for j,n in enumerate(a['sequence']) if j%7!=0],
                        event_sequence=[n for j,n in enumerate(a.get('event_sequence',())) if j%7!=0])
            result=similarity(a,masked,weights,sigma)
            if result:positive.append(result[2])
            for delta in (-2*sigma,-sigma,sigma,2*sigma):
                other=bisect_left(times,times[index]+delta)
                if other>=len(rows) or other==index:continue
                result=similarity(a,rows[other],weights,sigma)
                if result:background.append(result[2])
    coefficients=dict(COEFFICIENTS);summary={}
    # Masking preserves timestamps; it cannot train time as an identity feature.
    # Time remains a separate ordering tie-breaker and bounded search context.
    coefficients['time']=0.
    # Event-path consistency is a separate order constraint, not another vote
    # for local frame identity. Its self-similarity does not calibrate truth.
    coefficients['event_sequence']=0.
    # A scene interval alone does not prove frame/business correspondence.
    coefficients['animation_context']=0.
    for feature,prior in COEFFICIENTS.items():
        if feature in ('time','event_sequence','animation_context'):continue
        p=[r[feature] for r in positive if feature in r]
        b=[r[feature] for r in background if feature in r]
        if len(p)<16 or len(b)<32:continue
        pm,bm=mean(p),mean(b)
        variance=(mean((v-pm)**2 for v in p)+mean((v-bm)**2 for v in b))/2
        effect=max(0.,(pm-bm)/sqrt(variance+1e-6))
        # Bounded shrinkage to prior: constant/ubiquitous dimensions lose weight.
        reliability=effect/(1+effect)
        coefficients[feature]=prior*(.1+.9*reliability)
        summary[feature]=dict(augmentation_count=len(p),background_count=len(b),augmentation_mean=pm,background_mean=bm,effect_size=effect,
                              background_p50=quantile(b,.5),background_p95=quantile(b,.95))
    b_scores=[aggregate(r,coefficients) for r in background]
    p_scores=[aggregate(r,coefficients) for r in positive]
    separable=bool(p_scores and b_scores and quantile(p_scores,.1)>quantile(b_scores,.95))
    # Repeated genuine work is part of the unlabelled background. If proxies
    # overlap, its high quantile is NOT a valid negative-class rejection bound.
    threshold=max(.45,quantile(b_scores,.95)) if len(background)>=64 and separable else .45
    # If proxies cannot be separated, report ambiguity, never fabricate accuracy.
    diagnostics=dict(training_basis='within_trace_masking_and_unlabelled_background',supervised_pair_count=0,
        augmentation_count=len(positive),background_count=len(background),features=summary,
        background_score_p95=quantile(b_scores,.95),augmentation_score_p10=quantile(p_scores,.1),
        separable=separable,threshold_basis='separated_proxy_background_p95' if len(background)>=64 and separable else 'uncalibrated_prior',
        warning=None if separable else '代理样本不可分离，背景不能视为错误配对；阈值尚未校准')
    diagnostics['time_policy']='candidate_range_and_lexicographic_tie_break_only'
    return dict(coefficients=coefficients,minimum_similarity=threshold,diagnostics=diagnostics)
