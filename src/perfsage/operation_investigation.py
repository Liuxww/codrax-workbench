"""Operation-first screening. Population differences are not paired-frame deltas."""
from collections import defaultdict
from statistics import median

from .analysis_directions import DirectionPolicy, scan_directions, valid
from .analysis_state import fingerprint
from .diagnosis_orchestrator import _frame_key


def representatives(keys, rows, limit=3):
    """Deterministic severity strata, not only the longest frame."""
    ordered = sorted(set(keys), key=lambda k: (rows[k].get('function_cost', 0), k))
    if len(ordered) <= limit:
        return ordered
    return [ordered[round(i * (len(ordered)-1) / (limit-1))] for i in range(limit)]


def summary(rows, janks):
    costs = sorted(r['function_cost'] for r in rows if valid(r.get('function_cost')))
    times = sorted(r['kernel_time'] for r in rows)
    intervals = sorted((b-a)/1000 for a, b in zip(times, times[1:]))
    def p95(values):
        return values[min(len(values)-1, int(.95*(len(values)-1)))] if values else None
    return dict(jank_rate=len(janks)/len(rows) if rows else None,
        median_duration_ms=median(costs) if costs else None, p95_duration_ms=p95(costs),
        p95_interval_ms=p95(intervals),
        observed_span_ms=(max(r['kernel_time']+r['function_cost']*1000 for r in rows)-times[0])/1000 if rows else None)


def directions(data, mode, policy=None):
    """Use target states to route investigation; compare same-trial populations separately."""
    policy = policy or DirectionPolicy()
    result = scan_directions(data, 'optimization', policy)
    populations = {}
    for side in ('target', 'baseline'):
        detail = {_frame_key(r): r for r in data[side+'_jank']}
        populations[side] = [dict(r, **{k:v for k,v in detail.get(_frame_key(r), {}).items() if v is not None})
                             for r in data[side+'_frames']]
    for item in result:
        metric = item['metric']
        # Render supply is currently unavailable in the provider.
        if metric == 'rt_mean_supply':
            item['measurements'] = []
            continue
        values = {s:[r[metric] for r in rows if valid(r.get(metric))] for s,rows in populations.items()}
        medians = {s:median(v) if v else None for s,v in values.items()}
        t,b = medians['target'],medians['baseline']
        comparable = mode == 'difference' and t is not None and b is not None
        decrease = item['direction'] == 'running_supply'
        threshold = policy.supply_drop if decrease else max(policy.minimum_delta_ms,(b or 0)*policy.relative_delta)
        shifted = comparable and ((b-t if decrease else t-b) >= threshold)
        item['population_comparison'] = dict(target=t,baseline=b if mode=='difference' else None,
            difference=t-b if comparable else None, shifted=shifted,
            target_samples=len(values['target']),baseline_samples=len(values['baseline']),
            target_frames=len(populations['target']),baseline_frames=len(populations['baseline']),
            basis='same_operation_execution_available_measurements',causal_claim=False)
        item['measurements'] = [m for m in item['measurements'] if m['frame_key'] in data['target_jank_keys']]
        if decrease and shifted:
            item['measurements'] = [dict(frame_key=_frame_key(r),target=r[metric],baseline=None,difference=None)
                for r in populations['target'] if _frame_key(r) in data['target_jank_keys']
                and valid(r.get(metric)) and b-r[metric]>=policy.supply_drop
                and valid(r.get('running_time')) and r['running_time']>0]
        item['basis'] = 'target_state_investigation'
    return result


def seeds(data, scope, items):
    result = []
    covered = set()
    for d in items:
        keys = [m['frame_key'] for m in d['measurements']]
        if not keys:
            continue
        covered.update(keys)
        result.append(dict(hypothesis_id=fingerprint(['operation_direction',scope,d['metric']]),
            kind='measured_direction', statement=('主线程' if d['thread_role']=='main' else '渲染线程')+d['label']+
                ('下降' if d['direction']=='running_supply' else '较高'),
            impact_candidate_frame_keys=keys,evidence_plan={'fact_type':d['fact_type']},direction_evidence=d))
    # Missing scheduler fields must not silently prevent all investigation.
    # These are actual target janks, not failures to find a baseline frame.
    unknown = sorted(data['target_jank_keys']-covered)
    if unknown:
        for fact in ('frame_call_tree','frame_wakeup_tree'):
            result.append(dict(hypothesis_id=fingerprint(['target_jank_probe',scope,fact]),
                kind='target_jank_probe',statement='丢帧原因待定位',
                impact_candidate_frame_keys=unknown,evidence_plan={'fact_type':fact}))
    return result


def resource_steps(observations, data):
    """No frame pairing: screen resource samples inside each operation/execution."""
    from .case_scope_scan import scope_key
    from .resource_investigation import ROUTES
    groups = defaultdict(list)
    for row in observations:
        side = row.get('side')
        frame = data.get(str(side)+'_by_key', {}).get(row.get('frame_key'))
        if frame is not None:
            groups[(side,scope_key(frame))].append(row)
    output,audit = [],[]
    for (side,scope), rows in groups.items():
        if side != 'target':
            continue
        base = groups.get(('baseline',scope),[])
        for kind in ROUTES:
            def collect(records):
                collected = [r for r in records if kind in r.get('available',[])]
                values = defaultdict(list)
                for r in collected:
                    for v in r.get('values',[]):
                        if v.get('kind')==kind and valid(v.get('value')):
                            values[v['name']].append((r['frame_key'],v['value']))
                return collected,values
            tc,tv = collect(rows); bc,bv = collect(base)
            for name,entries in tv.items():
                t=median(v for _,v in entries)
                b=median(v for _,v in bv[name]) if name in bv else None
                if kind=='priority' and any(v>100 for _,v in entries+bv.get(name,[])):
                    audit.append(dict(scope=list(scope),metric=kind,object=name,status='not_applicable',reason='priority_above_100'))
                    continue
                delta=(b-t if kind=='priority' else t-b) if b is not None else None
                shifted=delta is not None and delta>=max(1,abs(b)*.2 if kind not in ('io','priority') else 1)
                audit.append(dict(scope=list(scope),metric=kind,object=name,target=t,baseline=b,
                    status='observed' if shifted else 'not_observed' if b is not None else 'unknown',
                    target_samples=len(tc),baseline_samples=len(bc),reason='operation_resource_samples'))
                keys=sorted({k for k,v in entries if k in data['target_jank_keys'] and v>0})
                if not keys or not shifted:
                    continue
                fields=('app_name','test_scene_name','test_scene_trial_id','operation_ordinal')
                for fact in ROUTES[kind]:
                    output.append(dict(hypothesis_id=fingerprint(['resource_operation',scope,kind,name,fact]),
                        kind='resource_change',statement=name+'：资源观测值发生变化',scope=dict(zip(fields,scope)),
                        impact_candidate_frame_keys=keys,query_frame_keys=keys,location={},
                        evidence_plan={'fact_type':fact},resource_evidence=[audit[-1]]))
    return output,audit
