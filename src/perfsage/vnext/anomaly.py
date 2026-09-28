"""Small, deterministic robust anomaly selector for unlabeled Trace batches."""
from collections import defaultdict
from statistics import median
import re


ANOMALY_VERSION='robust-anomaly/3'

_VOLATILE_NUMBER=re.compile(r'(?<![A-Za-z])\d+(?![A-Za-z])|(?<=[_#])\d+')


def normalize_name(value):
    return _VOLATILE_NUMBER.sub('{n}',str(value or '')).strip().lower()


def _top_function(observation):
    rows=observation.get('result',{}).get('functions',[])
    if not rows:return ''
    return max(rows,key=lambda row:row['end_ns']-row['start_ns'])['name']


def _threshold(values):
    center=median(values)
    deviations=[abs(x-center) for x in values]
    mad=median(deviations) if deviations else 0
    # MAD is robust to a long tail. The relative floor prevents zero-MAD
    # cohorts from marking tiny timestamp noise as an issue.
    return center+max(3*1.4826*mad,abs(center)*.10,1_000)


def plan_unlabelled_fragments(candidates,max_observations=2000):
    """Build a compact, auditable investigation plan before fact expansion.

    Every candidate contributes to cohort statistics, but only robust outliers
    and bounded normal/reference representatives become full observations.
    Nothing is silently dropped: the returned inventory records population,
    materialized and omitted counts, including omitted anomaly candidates.
    """
    if isinstance(max_observations,bool) or not isinstance(max_observations,int) or max_observations<1:
        raise ValueError('max_unlabelled_observations must be a positive integer')
    rows=[]
    for item in candidates:
        row=dict(item)
        row['normalized_function']=normalize_name(row.get('name'))
        row['duration_ns']=max(0,int(row.get('duration_ns',0)))
        row['key']=str(row['key'])
        rows.append(row)
    cohorts=defaultdict(lambda:defaultdict(list))
    for row in rows:cohorts[row['normalized_function']][row['side']].append(row)
    wanted={};cohort_summaries=[];anomaly_keys=set()
    def remember(row,priority,reason,selection):
        key=(row['source_id'],row['key']);current=wanted.get(key)
        signal=row.get('aggregate_signal') or {}
        pressure=float(signal.get('pressure_time_ms') or 0)
        selection=dict(selection)
        if signal:selection['aggregate_signal']=signal
        value=(priority,row['duration_ns'],pressure,reason,selection,row)
        if current is None or (priority,-row['duration_ns'],-pressure)<(current[0],-current[1],-current[2]):
            wanted[key]=value
    for name,sides in sorted(cohorts.items()):
        target=sorted(sides.get('target',[]),key=lambda row:(row['duration_ns'],row['source_id'],row['key']))
        baseline=sorted(sides.get('baseline',[]),key=lambda row:(row['duration_ns'],row['source_id'],row['key']))
        reference=baseline if baseline else target if len(target)>=5 else []
        mode='baseline_robust' if baseline else 'single_side_robust' if reference else 'insufficient_reference'
        threshold=_threshold([row['duration_ns'] for row in reference]) if reference else None
        anomalous=[row for row in target if threshold is not None and row['duration_ns']>threshold]
        for row in anomalous:
            anomaly_keys.add((row['source_id'],row['key']))
            remember(row,0,'robust_anomaly',dict(selected=True,kind=mode,threshold_ns=threshold,
                delta_over_threshold_ns=row['duration_ns']-threshold,reference_count=len(reference),
                normalized_function=name,reason='duration_above_robust_threshold'))
        # Retain normal target and baseline representatives so candidate
        # mechanisms can be checked against actual counterexamples/reference.
        for side_rows,reason in ((target,'normal_target_representative'),(baseline,'baseline_representative')):
            if not side_rows:continue
            center=median([row['duration_ns'] for row in side_rows])
            representative=min(side_rows,key=lambda row:(abs(row['duration_ns']-center),row['source_id'],row['key']))
            remember(representative,1,reason,dict(selected=False,kind=mode,threshold_ns=threshold,
                delta_over_threshold_ns=(representative['duration_ns']-threshold if threshold is not None else None),
                reference_count=len(reference),normalized_function=name,reason=reason))
        cohort_summaries.append(dict(normalized_function=name,target_count=len(target),baseline_count=len(baseline),
            reference_count=len(reference),selection_kind=mode,threshold_ns=threshold,
            target_anomaly_count=len(anomalous),target_duration_median_ns=(median([r['duration_ns'] for r in target]) if target else None),
            baseline_duration_median_ns=(median([r['duration_ns'] for r in baseline]) if baseline else None)))
    # A source without a selected cohort row remains visible through one
    # longest representative when budget permits.
    by_source=defaultdict(list)
    for row in rows:by_source[row['source_id']].append(row)
    for source_id,source_rows in sorted(by_source.items()):
        if any(key[0]==source_id for key in wanted):continue
        row=max(source_rows,key=lambda item:(item['duration_ns'],item['key']))
        remember(row,2,'source_representative',dict(selected=False,kind='insufficient_reference',threshold_ns=None,
            delta_over_threshold_ns=None,reference_count=0,normalized_function=row['normalized_function'],
            reason='source_representative'))
    ranked=sorted(wanted.values(),key=lambda item:(item[0],-item[1],-item[2],item[5]['source_id'],item[5]['key']))
    chosen=ranked[:max_observations]
    plan=defaultdict(dict)
    for _,_,_,reason,selection,row in chosen:
        plan[row['source_id']][row['key']]=dict(selection,materialization_reason=reason,
            population_duration_ns=row['duration_ns'])
    chosen_keys={(item[5]['source_id'],item[5]['key']) for item in chosen}
    selected_chosen=len(chosen_keys&anomaly_keys)
    source_total=len(by_source);source_chosen=len({source for source,key in chosen_keys})
    inventory=dict(status=('budget_exhausted' if len(ranked)>len(chosen) else 'complete'),
        candidate_fragments=len(rows),candidate_sources=source_total,cohorts=cohort_summaries,
        planned_fragments=len(ranked),materialized_fragments=len(chosen),
        summarized_only_fragments=len(rows)-len(chosen),
        normal_fragments_not_planned=max(0,len(rows)-len(ranked)),
        omitted_planned_fragments=len(ranked)-len(chosen),
        selected_anomaly_fragments=len(anomaly_keys),materialized_anomaly_fragments=selected_chosen,
        omitted_anomaly_fragments=len(anomaly_keys)-selected_chosen,materialized_sources=source_chosen,
        omitted_sources=source_total-source_chosen,budget=max_observations)
    return dict(by_source=dict(plan),inventory=inventory)


def select(observations):
    """Annotate observations; external labels remain authoritative.

    Unlabelled target observations are selected only against a baseline cohort
    or a sufficiently large same-side cohort. This never creates jank counts.
    """
    groups=defaultdict(lambda:defaultdict(list))
    for row in observations:
        row['normalized_function']=normalize_name(_top_function(row))
        row['duration_ns']=max(0,row['end_ns']-row['start_ns'])
        if row.get('metric_id'):
            selected=False;reason='reference_side'
            if row.get('side')=='target':
                if row.get('is_anomalous') is not None:
                    selected=bool(row.get('is_anomalous'));reason='explicit_anomaly_label'
                elif row.get('metric_kind')=='jank':
                    selected=float(row.get('count') or 0)>0;reason='positive_jank_count'
                elif row.get('metric_kind')=='startup':
                    delta=row.get('comparison',{}).get('metric_delta')
                    selected=(delta is None or delta>0);reason=('startup_slower_than_reference' if delta is not None else 'single_side_startup')
            row['selection']=dict(selected=selected,kind='external_metric',score=None,reason=reason,
                                  metric_delta=row.get('comparison',{}).get('metric_delta'))
            continue
        if row.get('selection_hint') is not None:
            row['selection']=dict(row['selection_hint'])
            row['normalized_function']=row['selection'].get('normalized_function') or row['normalized_function']
            continue
        groups[row['normalized_function']][row['side']].append(row)
    for name,sides in groups.items():
        reference=[x['duration_ns'] for x in sides.get('baseline',[])]
        mode='baseline_robust' if reference else 'single_side_robust'
        if not reference and len(sides.get('target',[]))>=5:
            reference=[x['duration_ns'] for x in sides['target']]
        threshold=_threshold(reference) if reference else None
        for side,rows in sides.items():
            for row in rows:
                selected=side=='target' and threshold is not None and row['duration_ns']>threshold
                row['selection']=dict(selected=selected,kind=mode if threshold is not None else 'insufficient_reference',
                    threshold_ns=threshold,delta_over_threshold_ns=(row['duration_ns']-threshold) if threshold is not None else None,
                    reference_count=len(reference),normalized_function=name)
    return observations
