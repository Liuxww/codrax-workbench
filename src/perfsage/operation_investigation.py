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
        if comparable and not decrease:
            item['measurements']=[m for m in item['measurements'] if m['target']>b and m['target']-b>=threshold]
        if decrease and shifted:
            running_metric='rt_running_time' if item['thread_role']=='render_thread' else 'running_time'
            baseline_running=[r[running_metric] for r in populations['baseline'] if valid(r.get(running_metric))]
            running_reference=median(baseline_running) if baseline_running else None
            item['measurements'] = [dict(frame_key=_frame_key(r),target=r[metric],baseline=None,difference=None)
                for r in populations['target'] if _frame_key(r) in data['target_jank_keys']
                and valid(r.get(metric)) and b-r[metric]>=policy.supply_drop
                and running_reference is not None and valid(r.get(running_metric))
                and r[running_metric]>running_reference
                and r[running_metric]-running_reference>=max(policy.minimum_delta_ms,running_reference*policy.relative_delta)]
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
            if any(d['fact_type']==fact and d.get('population_comparison',{}).get('baseline') is not None for d in items):
                continue  # Known states without increase are not missing facts.
            result.append(dict(hypothesis_id=fingerprint(['target_jank_probe',scope,fact]),
                kind='target_jank_probe',statement='丢帧原因待定位',
                impact_candidate_frame_keys=unknown,evidence_plan={'fact_type':fact}))
    return result


def state_resource_routes(kind, keys, data, baseline_rows):
    """Resource co-occurrence cannot bypass the measured state-increase gate."""
    routes={}
    targets={'io':[('io_cost','frame_wakeup_tree')],
             'caller':[('interrupt_sleep_time','frame_wakeup_tree')],
             'priority':[('runnable_time','frame_wakeup_tree')],
             'load':[('running_time','frame_call_tree'),('runnable_time','frame_wakeup_tree')]}
    details={_frame_key(r):r for r in data.get('target_jank',[])}
    base_details={_frame_key(r):r for r in data.get('baseline_jank',[])}
    for metric,fact in targets.get(kind,[]):
        for prefix in ('','rt_'):
            field=prefix+metric
            reference=[dict(r,**base_details.get(_frame_key(r),{})).get(field) for r in baseline_rows]
            reference=[v for v in reference if valid(v)]
            if not reference: continue
            baseline=median(reference)
            for key in keys:
                value=dict(data['target_by_key'][key],**details.get(key,{})).get(field)
                if valid(value) and value>baseline and value-baseline>=max(1,baseline*.2):
                    routes.setdefault(fact,set()).add(key)
    return {fact:sorted(members) for fact,members in routes.items()}


def resource_steps(observations, data):
    """No frame pairing: screen resource samples inside each operation/execution."""
    from .case_scope_scan import scope_key, population_key
    from .resource_investigation import ROUTES
    from .system_perspectives import compare_system_observations
    groups = defaultdict(list)
    baseline_populations=defaultdict(list)
    for row in data['baseline_by_key'].values():
        baseline_populations[population_key(row)].append(row)
    for row in observations:
        side = row.get('side')
        frame = data.get(str(side)+'_by_key', {}).get(row.get('frame_key'))
        if frame is not None:
            groups[(side,population_key(frame))].append(row)
    output,audit = [],[]
    for (side,identity), rows in groups.items():
        if side != 'target':
            continue
        base = groups.get(('baseline',identity),[])
        scope=scope_key(data['target_by_key'][rows[0]['frame_key']])
        # IO findings and resource tables share converted names and actual counts.
        io_view=next(v for v in compare_system_observations(rows+base) if v['kind']=='io')
        io_entries={v['name']:v for v in io_view['entries']}
        for kind in ROUTES:
            def collect(records):
                collected = [r for r in records if kind in r.get('available',[])]
                values = defaultdict(list)
                for r in collected:
                    per_frame=defaultdict(float)
                    for v in r.get('values',[]):
                        if v.get('kind')==kind and valid(v.get('value')):
                            if kind=='io': per_frame[v['name']]+=v['value']
                            else: values[v['name']].append((r['frame_key'],v['value']))
                    for name,value in per_frame.items():
                        values[name].append((r['frame_key'],value))
                return collected,values
            tc,tv = collect(rows); bc,bv = collect(base)
            for name,entries in tv.items():
                t=median(v for _,v in entries)
                b=median(v for _,v in bv[name]) if name in bv else None
                if kind=='io':
                    t,b=io_entries[name]['target'],io_entries[name]['baseline']
                if kind=='priority' and any(v>100 for _,v in entries+bv.get(name,[])):
                    audit.append(dict(scope=list(scope),metric=kind,object=name,status='not_applicable',reason='priority_above_100'))
                    continue
                delta=(b-t if kind=='priority' else t-b) if b is not None else None
                threshold=max(1,abs(b)*.2 if kind not in ('io','priority') else 1) if b is not None else None
                shifted=delta is not None and delta>=threshold
                # Total accesses describe the collected population. Membership
                # still requires an actual per-frame excess, not comparing one
                # frame against an entire baseline operation's accumulated count.
                reference=b/io_view['coverage']['baseline'] if kind=='io' and b is not None else b
                keys=sorted({k for k,v in entries if k in data['target_jank_keys'] and b is not None
                             and (reference-v if kind=='priority' else v-reference)>=threshold})
                audit.append(dict(scope=list(scope),metric=kind,object=name,target=t,baseline=b,
                    status='observed' if shifted else 'not_observed' if b is not None else 'unknown',
                    target_samples=len(entries),baseline_samples=len(bv.get(name,[])),
                    statistic='collected_access_count' if kind=='io' else 'observed_frame_median',
                    **({'coverage':dict(io_view['coverage'])} if kind=='io' else {}),
                    frame_keys=keys,reason='operation_resource_samples'))
                if not keys or not shifted:
                    continue
                fields=('app_name','test_scene_name','test_scene_trial_id','operation_ordinal')
                baseline_rows=baseline_populations[identity]
                state_routes=state_resource_routes(kind,keys,data,baseline_rows)
                audit[-1]['state_routes']=state_routes
                for fact,state_keys in state_routes.items():
                    output.append(dict(hypothesis_id=fingerprint(['resource_operation',scope,kind,name,fact]),
                        kind='resource_change',statement=name+'：资源观测值发生变化',scope=dict(zip(fields,scope)),
                        impact_candidate_frame_keys=state_keys,query_frame_keys=state_keys,location={},
                        evidence_plan={'fact_type':fact},resource_evidence=[audit[-1]]))
    return output,audit


def resource_findings(audit):
    """Measured resource differences are findings, not proof of jank causation."""
    from .problem_impact import estimate_impact
    fields=('app_name','test_scene_name','test_scene_trial_id','operation_ordinal')
    labels={'io':('IO访问总次数','次'),'caller':('Caller耗时','ms'),
            'load':('等效大核负载','ms'),'priority':('调度优先级','')}
    actions={'io':'核对该文件的重复访问，优先合并读取或复用已加载内容。',
             'caller':'检查该调用方新增的工作及调用频率，优先消除重复请求。',
             'load':'检查该线程新增任务，优先减少无效工作或错开与绘帧重叠的执行时段。',
             'priority':'核对该线程优先级配置及变更来源；结合调度等待确认是否影响绘帧。'}
    output=[]
    for item in audit:
        if item['status']!='observed' or not item.get('frame_keys'):
            continue
        kind=item['metric']; label,unit=labels[kind]
        delta=item['target']-item['baseline']
        scope=dict(zip(fields,item['scope']))
        output.append(dict(problem_id=fingerprint(['operation_resource_observation_v1',scope,kind,item['object']]),
            scope=scope,result_type='phenomenon',observation_kind='resource_difference',root_causes=[],evidence=[],
            title='%s %s%s %s %s' % (item['object'],label,'下降' if kind=='priority' else '增加',
                str(int(abs(delta))) if kind=='io' else '%.2f' % abs(delta),unit),
            resource_comparison=dict(item,causal_claim=False,
                statistic=item.get('statistic','observed_frame_median')),
            impact=estimate_impact(item['frame_keys'],[],'difference'),action=actions[kind],
            operation_comparison=dict(basis='whole_operation',paired_frames=False,causal_claim=False,
                metrics=[dict(label=label,unit=unit,target_values=[item['target']],baseline_values=[item['baseline']])])) )
    return output
