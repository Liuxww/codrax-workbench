"""Metric source adapters and auditable jank ledgers."""
from collections import defaultdict
from statistics import median
from ..trace_clock import microsecond_ns
from .contracts import stable_id


METRICS_VERSION='metrics-ledgers/4'

def present_fence_metrics(presents, source_id, side, refresh_hz=None, tolerance=.20):
    """Create exact/estimated missing-present records from actual signals.

    `presents` must already be actual presentation fence signals. This function
    never guesses fence type, active ranges, display/layer ownership or rate.
    """
    grouped=defaultdict(list)
    valid=[];unknown_range=0
    for row in presents:
        if row.get('fence_kind')!='present' or row.get('signal_ns') is None:continue
        valid.append(row)
        sequence=row.get('sequence_id')
        # Direct callers and legacy validated bundles predate sequence_id; the
        # supplied list was already the asserted observation range. Native
        # extraction always emits active_range_known, so an unknown Trace
        # range remains unknown and is never paired implicitly.
        if sequence is None and 'active_range_known' not in row:
            sequence='provided-sequence'
        if sequence is None:
            unknown_range+=1;continue
        rate_identity=row.get('refresh_hz') or refresh_hz
        grouped[(row.get('display_id','default'),row.get('layer_id'),sequence,
                 bool(row.get('virtual_display',False)),rate_identity)].append(row)
    records=[]
    duplicates=0;resolved_pairs=0;exact_pairs=0;estimated_pairs=0
    missing_period_pairs=0;unmapped_pairs=0;invalid_slot_pairs=0
    for (display,layer,sequence,virtual,group_rate),items in grouped.items():
        items.sort(key=lambda r:r['signal_ns'])
        unique=[];seen=set()
        for row in items:
            identity=(row['signal_ns'],row.get('slot_index'))
            if identity in seen:
                duplicates+=1;continue
            seen.add(identity);unique.append(row)
        items=unique
        for left,right in zip(items,items[1:]):
            start=microsecond_ns(left['signal_ns'])
            end=microsecond_ns(right['signal_ns'])
            gap=end-start
            left_slot,right_slot=left.get('slot_index'),right.get('slot_index')
            period=None;error=None
            if isinstance(left_slot,int) and not isinstance(left_slot,bool) and isinstance(right_slot,int) and not isinstance(right_slot,bool):
                slots=right_slot-left_slot
                if slots<=0:
                    invalid_slot_pairs+=1;continue
                exact=True;exact_pairs+=1
            else:
                rate=right.get('refresh_hz') or left.get('refresh_hz') or group_rate
                if not rate or rate<=0:
                    missing_period_pairs+=1;continue
                period=int(1000000/rate)*1000;slots=round(gap/period)
                error=abs(gap-slots*period)/period
                if slots<1 or error>tolerance:
                    unmapped_pairs+=1;continue
                exact=False;estimated_pairs+=1
            resolved_pairs+=1;count=max(0,slots-1)
            if not count:continue
            record=dict(source_id=source_id,snapshot_id='derived',side=side,metric_kind='jank',
                metric_definition_id='present_fence_gap',definition_revision='2',
                record_id=stable_id('fence',[source_id,left.get('event_id'),right.get('event_id')]),count=count,
                is_anomalous=True,scope={'display':display,'layer':layer,'sequence':sequence,
                                          'display_type':'virtual' if virtual else 'physical',
                                          'refresh_hz':group_rate},
                locations=[dict(trace_id=source_id,unit='ns',clock_domain='trace-local',start=start,end=end)],
                estimate=not exact,gap_ns=gap,period_ns=period,slot_delta=slots,
                calculation='expected_slot_delta' if exact else 'stable_period_estimate',
                evidence_refs=[left.get('evidence_ref'),right.get('evidence_ref')])
            record['metric_id']=stable_id('metric',record['record_id']);records.append(record)
    if resolved_pairs:
        status='observed';reason=None
    elif not valid:
        status='unsupported';reason='present_signal_missing'
    elif unknown_range==len(valid):
        status='unsupported';reason='active_sequence_missing'
    elif missing_period_pairs:
        status='unsupported';reason='refresh_period_missing'
    else:
        status='unsupported';reason='insufficient_or_unmappable_present_signals'
    quality=dict(status=status,refresh_hz=refresh_hz,tolerance=tolerance,signal_count=len(valid),
        active_range_unknown_signals=unknown_range,duplicate_signals=duplicates,resolved_intervals=resolved_pairs,
        exact_intervals=exact_pairs,estimated_intervals=estimated_pairs,missing_period_intervals=missing_period_pairs,
        unmapped_intervals=unmapped_pairs,invalid_slot_intervals=invalid_slot_pairs,
        abnormal_intervals=len(records),missed_present_opportunities=sum(r['count'] for r in records))
    if reason:quality['reason']=reason
    return records,quality


def _definition(record):
    if record['metric_kind']=='startup':
        unit=(record.get('measurement') or {}).get('unit')
    else:
        unit=record.get('count_unit') or ('missed_present_opportunities'
            if record.get('metric_definition_id')=='present_fence_gap' else 'source_count')
    return (record['metric_kind'],record['metric_definition_id'],record['definition_revision'],unit)


def _sample_index(records,side):
    output={};duplicates=set()
    for row in records:
        if row.get('side')!=side or not row.get('sample_id'):continue
        identity=row['sample_id']
        if identity in output:duplicates.add(identity)
        else:output[identity]=row
    return output,duplicates


def _complete_exposure(context):
    exposure=context.get('exposure',{})
    target,baseline=exposure.get('target',{}),exposure.get('baseline',{})
    if target.get('coverage_status')!='complete' or baseline.get('coverage_status')!='complete':
        return None
    for field in ('execution_count','observation_duration_ns','opportunity_count'):
        if target.get(field) is not None and baseline.get(field) is not None and target[field]>0 and baseline[field]>0:
            return field
    return None


def _quality_status(record):
    """Return a stable scalar status without stringifying quality payloads."""
    explicit=record.get('quality_status')
    if explicit is not None:return str(explicit)
    quality=record.get('quality')
    if isinstance(quality,dict):
        status=quality.get('status')
        return str(status) if status is not None else 'unknown'
    if quality is not None:return str(quality)
    return 'unknown'


def comparison_contract(records, context=None):
    context=context or {}
    kinds=sorted({row['metric_kind'] for row in records})
    if len(kinds)>1:
        configured=context.get('by_metric_kind',{})
        children={}
        for kind in kinds:
            child_records=[row for row in records if row['metric_kind']==kind]
            child_context=configured.get(kind)
            if child_context is None:
                # A shared context is safe only for pair declarations whose
                # sample identities exist in this metric kind. Other pair
                # declarations belong to a sibling metric and must not turn
                # this child into a false missing-record conflict.
                child_context=dict(context);child_context.pop('by_metric_kind',None)
                target_samples={row.get('sample_id') for row in child_records if row.get('side')=='target'}
                baseline_samples={row.get('sample_id') for row in child_records if row.get('side')=='baseline'}
                declared=list(child_context.get('matched_pairs') or [])
                child_context['matched_pairs']=[pair for pair in declared
                    if pair.get('target_sample_id') in target_samples and
                       pair.get('baseline_sample_id') in baseline_samples]
                if declared and child_context.get('method')=='paired' and not child_context['matched_pairs']:
                    child_context['method']='raw_counts_only'
            children[kind]=comparison_contract(child_records,child_context)
        return dict(id=stable_id('comparison',[(kind,children[kind]['id']) for kind in kinds]),
                    method='multiple_metric_kinds',reasons=[],
                    target_records=sum(x['target_records'] for x in children.values()),
                    baseline_records=sum(x['baseline_records'] for x in children.values()),
                    definitions=[],by_metric_kind=children,context=context)
    by_side=defaultdict(list)
    for row in records:by_side[row['side']].append(row)
    definitions={_definition(r) for r in records}
    reasons=[]
    if len(definitions)>1:reasons.append('metric_definition_or_unit_mismatch')
    target,baseline=by_side['target'],by_side['baseline']
    target_index,target_duplicates=_sample_index(records,'target')
    baseline_index,baseline_duplicates=_sample_index(records,'baseline')
    explicit_pairs=context.get('matched_pairs',[])
    pair_rows=[]
    for pair in explicit_pairs:
        target_id=pair['target_sample_id'];baseline_id=pair['baseline_sample_id']
        if target_id not in target_index or baseline_id not in baseline_index:
            reasons.append('declared_pair_missing_record')
            continue
        pair_rows.append(dict(pair,target_metric_id=target_index[target_id]['metric_id'],
                              baseline_metric_id=baseline_index[baseline_id]['metric_id']))
    requested=context.get('method')
    if not baseline:
        method='not_comparable';reasons.append('baseline_missing')
    elif reasons:
        method='not_comparable'
    elif context.get('conditions',{}).get('comparable') is False:
        method='not_comparable';reasons.append('declared_conditions_not_comparable')
    elif requested=='not_comparable':
        method='not_comparable';reasons.append('declared_not_comparable')
    elif requested=='paired':
        if not explicit_pairs:
            method='not_comparable';reasons.append('declared_pairing_empty')
        elif len(pair_rows)!=len(explicit_pairs) or target_duplicates or baseline_duplicates:
            method='not_comparable'
            if target_duplicates or baseline_duplicates:reasons.append('sample_identity_ambiguous')
        else:method='paired'
    elif requested=='stratified_normalized':
        exposure_basis=_complete_exposure(context)
        if exposure_basis is None or context.get('conditions',{}).get('comparable') is not True:
            method='not_comparable';reasons.append('normalization_eligibility_missing')
        else:method='stratified_normalized'
    elif requested=='raw_counts_only':method='raw_counts_only'
    else:
        common=sorted(set(target_index)&set(baseline_index))
        if (common and len(common)==len(target_index)==len(baseline_index) and
                not target_duplicates and not baseline_duplicates):
            method='paired'
            pair_rows=[dict(target_sample_id=sample,baseline_sample_id=sample,
                            target_metric_id=target_index[sample]['metric_id'],
                            baseline_metric_id=baseline_index[sample]['metric_id']) for sample in common]
        else:
            method='raw_counts_only';reasons.append('trusted_pairing_unavailable')
    exposure_basis=_complete_exposure(context)
    scoped=any('comparison_scope' in row for row in records) or 'strata' in context
    scope_audit=None
    if scoped:
        from .comparison_scope import pair_eligibility,stratified_rates
        rejected=[];qualified=[]
        for pair in pair_rows:
            status=pair_eligibility(target_index[pair['target_sample_id']],baseline_index[pair['baseline_sample_id']])
            if status=='eligible':qualified.append(pair)
            else:rejected.append(dict(pair,reason=status))
        scope_audit=dict(rejected_pairs=rejected)
        pair_rows=qualified
        if method=='paired' and rejected:
            method='not_comparable';reasons.append('pair_scope_not_comparable')
        if requested=='stratified_normalized':
            scope_audit['standardized']=stratified_rates(context.get('strata') or [],context.get('stratum_weights'))
            if scope_audit['standardized']['status']!='complete':
                method='not_comparable';reasons.append('stratum_eligibility_incomplete')
            elif kinds!=['jank']:
                method='not_comparable';reasons.append('stratified_rate_metric_not_supported')
            else:
                strata=scope_audit['standardized']['strata']
                for side,items in (('target',target),('baseline',baseline)):
                    count=sum(row[side+'_count'] for row in strata)
                    exposure_sum=sum(row[side+'_exposure'] for row in strata)
                    exposure_total=(context.get('exposure',{}).get(side) or {}).get(exposure_basis)
                    if count!=sum(row['count'] for row in items) or exposure_sum!=exposure_total:
                        method='not_comparable';reasons.append('stratum_aggregate_not_reconciled')
    requested_universe=context.get('requested_universe',{'target':[],'baseline':[]})
    excluded=context.get('excluded',{'target':[],'baseline':[]})
    source_snapshots={side:sorted({(str(row.get('source_id') or ''),str(row.get('snapshot_id') or ''))
                                  for row in by_side[side]}) for side in ('target','baseline')}
    source_snapshots={side:[dict(source_id=source,snapshot_id=snapshot) for source,snapshot in rows]
                      for side,rows in source_snapshots.items()}
    quality={side:sorted({_quality_status(row) for row in by_side[side]})
             for side in ('target','baseline')}
    limitations=[]
    if not requested_universe.get('target') and not requested_universe.get('baseline'):
        limitations.append('requested_execution_universe_unknown')
    if exposure_basis is None:limitations.append('complete_comparable_exposure_unknown')
    if context.get('conditions',{}).get('comparable') is None:
        limitations.append('environment_comparability_unknown')
    identity_payload=[sorted(definitions),method,requested_universe,pair_rows,excluded,source_snapshots,quality,
                      context.get('exposure',{}),context.get('conditions',{}),
                      context.get('matching_rule_version')]
    if scoped:identity_payload.append(scope_audit)
    result=dict(schema='perfsage-comparison-contract/1',id=stable_id('comparison',identity_payload),
                method=method,reasons=list(dict.fromkeys(reasons)),target_records=len(target),
                baseline_records=len(baseline),definitions=[list(x) for x in sorted(definitions)],
                requested_universe=requested_universe,matched_pairs=pair_rows,excluded=excluded,
                source_snapshots=source_snapshots,quality=quality,
                exposure=context.get('exposure',{'target':{},'baseline':{}}),
                exposure_basis=exposure_basis,conditions=context.get('conditions',{}),
                matching_rule_version=context.get('matching_rule_version'),limitations=limitations)
    if scoped:result['scope_audit']=scope_audit
    return result


def single_dataset_contract(records):
    """Compatibility envelope for a target-only run; performs no pairing."""
    target=[row for row in records if row.get('side')=='target']
    definitions=sorted({_definition(row) for row in target})
    source_snapshots=sorted({(str(row.get('source_id') or ''),str(row.get('snapshot_id') or ''))
                             for row in target})
    quality=sorted({_quality_status(row) for row in target})
    identity=[definitions,[(source,snapshot) for source,snapshot in source_snapshots],quality]
    return dict(schema='perfsage-comparison-contract/1',id=stable_id('single-dataset',identity),
                method='single_dataset',reasons=[],target_records=len(target),baseline_records=0,
                definitions=[list(item) for item in definitions],requested_universe={'target':[],'baseline':[]},
                matched_pairs=[],excluded={'target':[],'baseline':[]},
                source_snapshots={'target':[dict(source_id=source,snapshot_id=snapshot)
                                            for source,snapshot in source_snapshots],
                                  'baseline':[]},
                quality={'target':quality,'baseline':[]},exposure={'target':{},'baseline':{}},
                exposure_basis=None,conditions={},matching_rule_version=None,limitations=[])


def ledgers(records, contract):
    by_side=defaultdict(list)
    for row in records:by_side[row['side']].append(row)
    kinds=sorted({row['metric_kind'] for row in records})
    by_kind={}
    for kind in kinds:
        target_rows=[r for r in by_side['target'] if r['metric_kind']==kind]
        baseline_rows=[r for r in by_side['baseline'] if r['metric_kind']==kind]
        if kind=='startup':
            target_values=[r['measurement']['value'] for r in target_rows]
            baseline_values=[r['measurement']['value'] for r in baseline_rows]
            units={r['measurement']['unit'] for r in target_rows+baseline_rows}
            unit=next(iter(units)) if len(units)==1 else 'mixed'
            target_value=median(target_values) if target_values else None
            baseline_value=median(baseline_values) if baseline_values else None
            by_kind[kind]=dict(target=target_value,baseline=baseline_value,
                delta=(target_value-baseline_value) if target_value is not None and baseline_value is not None and unit!='mixed' else None,
                unit=unit,statistic='median',target_samples=len(target_values),baseline_samples=len(baseline_values),
                target_distribution=_distribution(target_values),baseline_distribution=_distribution(baseline_values))
        else:
            target_value=sum(r['count'] for r in target_rows);baseline_value=sum(r['count'] for r in baseline_rows)
            by_kind[kind]=dict(target=target_value,baseline=baseline_value,
                delta=target_value-baseline_value if baseline_rows else None,
                unit='missed_present_opportunities' if any(r['metric_definition_id']=='present_fence_gap' for r in target_rows+baseline_rows) else 'source_count',
                statistic='sum',target_samples=len(target_rows),baseline_samples=len(baseline_rows),
                target_distribution=_distribution([r['count'] for r in target_rows]),
                baseline_distribution=_distribution([r['count'] for r in baseline_rows]))
    overall=dict(by_kind[kinds[0]]) if len(kinds)==1 else dict(status='multiple_metric_kinds',kinds=kinds)
    # Preserve the established compact overall jank ledger shape. Execution
    # distribution belongs to the per-kind audit view and report metadata.
    if len(kinds)==1 and kinds[0]!='startup':
        for name in ('statistic','target_samples','baseline_samples','target_distribution','baseline_distribution'):
            overall.pop(name,None)
    exposure=contract.get('exposure',{}) if contract.get('method')!='multiple_metric_kinds' else {}
    basis=contract.get('exposure_basis') if contract.get('method')!='multiple_metric_kinds' else None
    normalized=None
    if basis and len(kinds)==1:
        target_denominator=exposure.get('target',{}).get(basis)
        baseline_denominator=exposure.get('baseline',{}).get(basis)
        if target_denominator and baseline_denominator:
            target_raw=by_kind[kinds[0]]['target'];baseline_raw=by_kind[kinds[0]]['baseline']
            normalized=dict(basis=basis,target=target_raw/target_denominator,
                            baseline=baseline_raw/baseline_denominator,
                            delta=target_raw/target_denominator-baseline_raw/baseline_denominator,
                            eligible=contract.get('method')=='stratified_normalized')
    standardized=(contract.get('scope_audit') or {}).get('standardized')
    if standardized is not None:
        normalized=dict(basis=basis,target=standardized['target_rate'],baseline=standardized['baseline_rate'],
            delta=standardized['rate_difference'],eligible=contract.get('method')=='stratified_normalized',
            weight_basis=standardized['weight_basis'],strata=standardized['strata'],
            inference_scope=standardized['inference_scope'])
    normalized_by_kind={}
    transition_by_kind={}
    if contract.get('method')=='multiple_metric_kinds':
        for kind in kinds:
            child_contract=(contract.get('by_metric_kind') or {}).get(kind,{})
            child_books=ledgers([row for row in records if row['metric_kind']==kind],child_contract)
            if child_books.get('normalized') is not None:
                normalized_by_kind[kind]=child_books['normalized']
            transition_by_kind[kind]=child_books['transitions']
    transition=dict(status='unavailable',W=[],I=[],P=[],N=[],unmatched=[])
    if contract['method']=='paired' and len(kinds)==1:
        transition=dict(status='observed',W=[],I=[],P=[],N=[],unmatched=[])
        by_metric={row['metric_id']:row for row in records};paired_metrics=set()
        for pair in contract.get('matched_pairs',[]):
            target_row=by_metric.get(pair.get('target_metric_id'));baseline_row=by_metric.get(pair.get('baseline_metric_id'))
            if target_row is None or baseline_row is None:
                transition['unmatched'].append(dict(target_sample_id=pair.get('target_sample_id'),
                                                    baseline_sample_id=pair.get('baseline_sample_id')));continue
            paired_metrics.update((target_row['metric_id'],baseline_row['metric_id']))
            if target_row['metric_kind']=='startup':
                t,b=target_row['measurement']['value'],baseline_row['measurement']['value']
            else:t,b=target_row['count'],baseline_row['count']
            bucket='W' if t>b else 'I' if t<b else 'P' if t else 'N'
            transition[bucket].append(dict(identity=dict(target_sample_id=pair.get('target_sample_id'),
                                                         baseline_sample_id=pair.get('baseline_sample_id')),
                                           target_metric_id=target_row['metric_id'],
                                           baseline_metric_id=baseline_row['metric_id'],
                                           target=t,baseline=b,positive=max(t-b,0),negative=max(b-t,0)))
        for row in records:
            if row['metric_id'] not in paired_metrics:
                transition['unmatched'].append(dict(side=row['side'],sample_id=row.get('sample_id'),metric_id=row['metric_id']))
        transition['positive_change']=sum(x['positive'] for x in transition['W'])
        transition['negative_change']=sum(x['negative'] for x in transition['I'])
    return dict(overall=overall,by_metric_kind=by_kind,normalized=normalized,
                normalized_by_metric_kind=normalized_by_kind,
                transitions=transition,transitions_by_metric_kind=transition_by_kind,
                mechanisms=[])


def _distribution(values):
    """Small deterministic distribution summary for execution-level display."""
    values=sorted(float(value) for value in values)
    if not values:return dict(samples=0,median=None,q1=None,q3=None,minimum=None,maximum=None)
    def percentile(fraction):
        if len(values)==1:return values[0]
        position=(len(values)-1)*fraction;lower=int(position);upper=min(lower+1,len(values)-1)
        weight=position-lower
        return values[lower]*(1-weight)+values[upper]*weight
    return dict(samples=len(values),median=median(values),q1=percentile(.25),q3=percentile(.75),
                minimum=values[0],maximum=values[-1])


def mechanism_ledger(findings, transition):
    """Project investigated evidence onto the trusted transition partition.

    This ledger deliberately records evidence *hits*, not causal ownership. A
    sample may carry several mechanisms and is counted once in coverage by its
    metric identity.
    """
    from ..analysis.model_candidates import is_llm_candidate
    from .causal_scope import application_association_complete
    category_by_metric={};worsened=set()
    if transition.get('status')=='observed':
        for category in ('W','I','P','N'):
            for row in transition.get(category,[]):
                target_id=row.get('target_metric_id');baseline_id=row.get('baseline_metric_id')
                if target_id:category_by_metric[('target',target_id)]=category
                if baseline_id:category_by_metric[('baseline',baseline_id)]=category
                if category=='W' and target_id:worsened.add(target_id)
        for row in transition.get('unmatched',[]):
            metric_id=row.get('metric_id');side=row.get('side')
            if metric_id and side:category_by_metric[(side,metric_id)]='unmatched'
    entries=[];supported_worsened=set()
    for finding in findings:
        metric_id=finding.get('metric_id');side=finding.get('side')
        category=category_by_metric.get((side,metric_id),'unmatched')
        for hypothesis in finding.get('hypotheses') or []:
            if is_llm_candidate(hypothesis):continue
            status=hypothesis.get('status','insufficient')
            if status=='supported' and not application_association_complete(finding):status='insufficient'
            entries.append(dict(observation_id=finding.get('observation_id'),metric_id=metric_id,
                sample_id=finding.get('sample_id'),side=side,transition_category=category,
                mechanism=hypothesis.get('mechanism','unknown'),status=status,
                interval=dict(source_id=finding.get('source_id'),trace_id=finding.get('trace_id'),
                              thread_id=finding.get('thread_id'),start_ns=finding.get('start_ns'),
                              end_ns=finding.get('end_ns')),
                evidence_refs=list(finding.get('evidence_refs') or [])))
            if side=='target' and category=='W' and status=='supported' and metric_id:
                supported_worsened.add(metric_id)
    coverage=dict(status='not_applicable',evidence_level='supported',numerator=0,
                  denominator=len(worsened),ratio=None)
    if transition.get('status')=='observed':
        coverage['status']='observed' if worsened else 'not_applicable'
        coverage['numerator']=len(supported_worsened & worsened)
        if worsened:coverage['ratio']=coverage['numerator']/len(worsened)
    return entries,coverage
