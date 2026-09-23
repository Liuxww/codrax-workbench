"""Population references for operation findings, independent of frame matching.

Operation/interval correspondence selects a population, never an individual
counterfactual frame. Only raw-tree samples need additional Trace extraction.
"""
from collections import defaultdict
from statistics import median
import logging

from .analysis_directions import valid
from .analysis_intervals import locate_frames
from .analysis_state import fingerprint
from .case_scope_scan import scope_key, scope_indexes
from .diagnosis_orchestrator import _frame_key
from .function_change import profile
from .wait_change import dependency_profile
from .problem_impact import estimate_impact

LOGGER = logging.getLogger('perfsage.pipeline')


def select_reference(target, baseline, target_events=(), baseline_events=(), location=None, origins=None):
    """Same-operation fallback survives missing, changed or unoccupied anchors."""
    location = location or {}
    result = dict(basis='whole_operation', fallback_reason=None,
                  target=target, baseline=baseline)
    if not baseline:
        return dict(result, basis='baseline_unavailable', fallback_reason='no_operation_frames')
    if not location:
        return result
    family = next((f for f in ('interaction', 'lifecycle') if location.get(f)), None)
    if not family:
        return result
    anchor = location[family]
    target_locations, _ = locate_frames(target, target_events)
    baseline_locations, _ = locate_frames(baseline, baseline_events)
    def selected(rows, positions):
        return [r for r in rows if all(positions.get(_frame_key(r), {}).get(family, {}).get(k) == anchor.get(k)
                                       for k in ('kind', 'ordinal'))]
    t = selected(target, target_locations)
    b = selected(baseline, baseline_locations)
    # This is interval correspondence, not proof of an identical event stream.
    if t and b:
        return dict(result, basis='event_interval', target=t, baseline=b)
    # Independent Trace clocks: compare offsets, never absolute timestamps.
    start = anchor.get('start_time_us')
    end = anchor.get('end_time_us')
    if target and valid(start):
        origins = origins or {}
        origin = origins.get('target', min(r['kernel_time'] for r in target))
        baseline_origin = origins.get('baseline', min(r['kernel_time'] for r in baseline))
        low = max(0, start-origin)
        high = end-origin if valid(end) else max(r['kernel_time']+r['function_cost']*1000 for r in target)-origin
        t = [r for r in target if low <= r['kernel_time']-origin < high]
        b = [r for r in baseline if low <= r['kernel_time']-baseline_origin < high]
        if t and b:
            return dict(result, basis='operation_relative_interval', target=t, baseline=b,
                        fallback_reason='event_interval_unavailable', offset_us=[low, high])
    return dict(result, fallback_reason='interval_unoccupied')


def _samples(rows, limit=3):
    ordered = sorted(rows, key=lambda r: (r['kernel_time'], _frame_key(r)))
    if len(ordered) <= limit:
        return ordered
    return [ordered[round(i*(len(ordered)-1)/(limit-1))] for i in range(limit)]


def _metric(label, unit, targets, baselines):
    t = [v for v in targets if valid(v)]
    b = [v for v in baselines if valid(v)]
    a, z = median(t) if t else None, median(b) if b else None
    return dict(label=label, unit=unit, target=a, baseline=z,
                delta=a-z if a is not None and z is not None else None,
                target_samples=len(t), baseline_samples=len(b), pair_count=0,
                statistic='population_median', causal_claim=False)


def comparison_metrics(comparison):
    """Recompute upper-scope displays from measurements, not first-child medians."""
    metrics = defaultdict(lambda: [[], []])
    for part in comparison.get('parts', [comparison]):
        for metric in part.get('metrics', []):
            key = (metric['label'], metric['unit'])
            for index, side in enumerate(('target', 'baseline')):
                metrics[key][index].extend(metric.get(side+'_values', []))
    return [_metric(label, unit, values[0], values[1]) for (label, unit), values in metrics.items()]


def comparison_title(problem):
    """Keep deeper explanations; recompute sample titles after scope aggregation."""
    if problem.get('wait_cause_evidence') or problem.get('result_type')=='root_cause':
        return None
    evidence=problem.get('evidence') or []
    signature=evidence[0].get('signature') if evidence else None
    if not signature:
        return None
    known=[m for m in comparison_metrics(problem.get('operation_comparison') or {}) if m.get('delta') is not None and m['delta']>0]
    if not known:
        return None
    if signature[0]=='call':
        from .call_states import LABELS
        states=[m for m in known if m['label'] in LABELS.values()]
        name=signature[2][-1]
        if states:
            return name+' 调用区间'+ '，'.join('%s样本中位数增加 %.2f ms' % (m['label'],m['delta']) for m in states)
        elapsed=next((m for m in known if m['label'] in ('函数耗时','调用经过时间')),None)
        if elapsed:
            return '%s 调用经过时间样本中位数增加 %.2f ms（执行/等待构成未明确）' % (name,elapsed['delta'])
    metric=next((m for m in known if m['label']=='函数调用次数'),known[0])
    name=signature[2][-1] if signature[0]=='call' else signature[2]
    return '%s %s样本中位数增加 %.2f %s' % (name,metric['label'],metric['delta'],metric['unit'])


def compare_operations(problems, reader, data, scopes):
    """Attach real baseline evidence; don't require matched frames or invent causes."""
    groups = scope_indexes(data, ('frames', 'events', 'operations'))
    plans = []
    references = {}
    for original in problems:
        evidence = original.get('evidence') or []
        signature = evidence[0].get('signature') if evidence else None
        statistical = bool(original.get('statistics_evidence'))
        if not signature or (signature[0] not in ('call', 'wait') and not statistical):
            continue
        kind = 'frame_call_tree' if signature[0] == 'call' or (statistical and original['statistics_evidence']['kind']=='function_running') else 'frame_wakeup_tree'
        # Database statistics must be compared with database statistics, not a
        # path-specific tree profile with a same-named inclusive flat aggregate.
        # Verification may merge executions and remove the trial from scope.
        # Recover each comparison boundary from its actual frame membership.
        members = defaultdict(list)
        for entry in evidence:
            row = data['target_by_key'].get(entry['frame_key'])
            if row:
                members[scope_key(row)].append(entry)
        for key, entries in members.items():
            reference_key = (key, fingerprint(original.get('location')))
            if reference_key not in references:
                origins = {}
                for side in ('target', 'baseline'):
                    starts = [r['atom_scene_operate_begin_time'] for r in groups[side+'_operations'].get(key, [])
                              if valid(r.get('atom_scene_operate_begin_time'))]
                    if starts:
                        origins[side] = min(starts)
                references[reference_key] = select_reference(*(groups[side+'_frames'].get(key, []) for side in ('target', 'baseline')),
                                       *(groups[side+'_events'].get(key, []) for side in ('target', 'baseline')),
                                       location=original.get('location'), origins=origins)
            ref = references[reference_key]
            if not ref['target'] or not ref['baseline']:
                LOGGER.warning('stage=operation_comparison scope=%s status=baseline_unavailable target_frames=%d baseline_frames=%d',
                               key, len(ref['target']), len(ref['baseline']))
                continue
            scope = dict(zip(('app_name','test_scene_name','test_scene_trial_id','operation_ordinal'),key))
            problem = dict(original, scope=scope, evidence=entries)
            plans.append((problem, ref, signature, kind, statistical, original))
    requests = set()
    for problem, ref, signature, kind, statistical, original in plans:
        if statistical:
            stats = reader.function_statistics if kind == 'frame_call_tree' else reader.blocking_statistics
            if stats is not None:
                rows = _samples(ref['baseline'])
                stats.read_many('baseline', [(dict(trace_path_id=str(r['trace_path_id']), function_name=str(r['function_name'])), r)
                    for r in rows if ('baseline', _frame_key(r)) not in stats.results])
        else:
            requests.update(('baseline', _frame_key(r), kind) for r in _samples(ref['baseline']))
    if requests:
        reader._query_many(sorted(requests), data)
    for problem, ref, signature, kind, statistical, original in plans:
        values = {'target': [], 'baseline': []}
        if statistical:
            info = problem['statistics_evidence']
            stats = reader.function_statistics if kind == 'frame_call_tree' else reader.blocking_statistics
            field = 'io_time' if info['kind'] == 'blocker_io' else 'running_time'
            name_field = 'function_name' if kind == 'frame_call_tree' else 'thread_name'
            name = problem['evidence'][0]['statistic']['name']
            values['target'] = [e['statistic']['value_ms'] for e in problem['evidence']]
            for row in _samples(ref['baseline']):
                record = stats.results.get(('baseline', _frame_key(row)), {}) if stats else {}
                matches = [r for r in record.get(stats.payload_field, []) if r.get(name_field) == name] if stats else []
                # Missing rows are unknown, not zero; flat results need not be exhaustive.
                if len(matches) == 1 and valid(matches[0].get(field)):
                    values['baseline'].append(matches[0][field])
            label = 'IO等待' if field == 'io_time' else 'CPU执行'
            measurements = [(label, 'ms', values['target'], values['baseline'])]
        else:
            profiles = {'target': [], 'baseline': []}
            for side in profiles:
                keys = [e['frame_key'] for e in problem['evidence']] if side == 'target' else [_frame_key(r) for r in _samples(ref[side])]
                for key in keys:
                    record = reader._cache.get((side, key, kind))
                    observed = profile(record, signature, reader._cache.get((side,key,'frame_wakeup_tree'))) if signature[0] == 'call' else dependency_profile(record, signature)
                    if observed:
                        profiles[side].append(observed)
            fields = [('调用经过时间', 'ms', 'total_ms'), ('函数调用次数', '次', 'count')] if signature[0] == 'call' else [('阻塞耗时', 'ms', 'duration_ms'), ('阻塞次数', '次', 'count')]
            measurements = [(label, unit, [p.get(field) for p in profiles['target']], [p.get(field) for p in profiles['baseline']]) for label, unit, field in fields]
            if signature[0]=='call':
                from .call_states import LABELS
                state_metrics=[(label,'ms',[p.get('states_ms',{}).get(state) for p in profiles['target']],
                    [p.get('states_ms',{}).get(state) for p in profiles['baseline']]) for state,label in LABELS.items()
                    if any(state in p.get('states_ms',{}) for p in profiles['target']+profiles['baseline'])]
                measurements=state_metrics+measurements
        metrics = [dict(_metric(label, unit, t, b), target_values=t, baseline_values=b) for label, unit, t, b in measurements]
        problem['operation_comparison'] = dict(basis=ref['basis'], fallback_reason=ref['fallback_reason'],
            scope=problem['scope'], target_frame_count=len(ref['target']), baseline_frame_count=len(ref['baseline']),
            operation_name=ref['target'][0].get('atom_scene_operation'),
            baseline_sample_keys=[_frame_key(r) for r in _samples(ref['baseline'])],
            metrics=metrics, causal_claim=False, paired_frames=False)
        comparable = [m for m in metrics if m['delta'] is not None]
        LOGGER.info('stage=operation_comparison scope=%s basis=%s target_frames=%d baseline_frames=%d comparable_metrics=%d fallback=%s',
                    problem['scope'], ref['basis'], len(ref['target']), len(ref['baseline']), len(comparable), ref['fallback_reason'])
        original.setdefault('operation_comparison', dict(basis='operation_populations', parts=[],
            causal_claim=False, paired_frames=False))['parts'].append(problem['operation_comparison'])
    for problem in problems:
        comparison = problem.get('operation_comparison')
        if not comparison:
            continue
        parts = comparison['parts']
        if len(parts) == 1:
            problem['operation_comparison'] = parts[0]
        title=comparison_title(problem)
        if title:
            problem['title']=title
        if problem.get('evidence') and problem['evidence'][0].get('signature',[None])[0]=='call':
            from .call_states import LABELS, call_action
            deltas={state:m['delta'] for state,label in LABELS.items()
                    for m in comparison_metrics(comparison) if m['label']==label and m.get('delta') is not None and m['delta']>0}
            if deltas:
                problem['action']=call_action(problem['evidence'][0]['signature'][2][-1],[{'states_ms':deltas}])
    # Always retain the measured whole-operation difference, even if neither
    # samples nor finer event windows can explain it. It is not a root cause.
    output = list(problems)
    from .finding_links import finding_eligibility
    concrete_members={e['frame_key'] for p in problems if any(finding_eligibility(p).values()) for e in p.get('evidence', [])}
    for scope in scopes:
        t, b = scope['target'], scope['baseline']
        if not b['frame_count'] or t['jank_count'] <= b['jank_count']:
            continue
        key = scope_key(scope['scope'])
        members = [_frame_key(r) for r in groups['target_frames'][key] if _frame_key(r) in data['target_jank_keys']]
        delta = t['jank_count']-b['jank_count']
        # Keep this fallback as a clue when concrete findings already cover the
        # operation; its exact counts remain attached, not another focus card.
        output.append(dict(problem_id=fingerprint(['operation_population_difference_v1', key]), scope=scope['scope'],
            result_type='phenomenon', observation_kind='operation_population_difference',
            population_fallback_only=bool(set(members) <= concrete_members),
            title='该操作丢帧增加 %d 帧' % delta, root_causes=[], evidence=[], action=None,
            impact=estimate_impact(members, [], 'difference'),
            operation_comparison=dict(basis='whole_operation', paired_frames=False, causal_claim=False,
                scope=scope['scope'], metrics=[dict(label='操作丢帧', unit='帧', target=t['jank_count'], baseline=b['jank_count'],
                    delta=delta, statistic='population_count', target_values=[t['jank_count']], baseline_values=[b['jank_count']])])) )
    comparable = sum(any(m.get('delta') is not None for m in comparison_metrics(p.get('operation_comparison') or {}))
                     for p in problems)
    LOGGER.info('stage=operation_comparison event=completed operations=%d baseline_available=%d '
                'reference_ranges=%d comparable_findings=%d baseline_tree_requests=%d',
                len(scopes), sum(bool(s['baseline']['frame_count']) for s in scopes),
                len(references), comparable, len(requests))
    return output
