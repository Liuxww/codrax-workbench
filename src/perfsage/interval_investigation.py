"""Bounded interval evidence using the same windows as the timeline.

Interval co-occurrence is not a proven per-frame cause or removable duration.
Successful facts are reusable; failures are retried on the next run.
"""
import logging
import json
from collections import defaultdict
from statistics import mean

from .analysis_fact_access import extract_thread_requests
from .analysis_state import fingerprint
from .call_states import LABELS
from .analysis_directions import valid
from .case_scope_scan import scope_indexes
from .diagnosis_orchestrator import _frame_key
from .operation_timeline import build_trial
from .problem_impact import estimate_impact

LOGGER = logging.getLogger('perfsage.pipeline')
STATE_FIELDS=dict(zip(LABELS, ('running_time_ms','runnable_time_ms','sleep_time_ms',
                              'uninterruptible_sleep_time_ms','io_wait_time_ms')))


def investigate_intervals(findings, reader, data, max_windows=3, max_requests=12):
    indexes = scope_indexes(data)
    candidates = []
    covered = {k for p in findings if p.get('result_type') == 'root_cause'
               or p.get('diagnosis_status') == 'explained'
               for k in p.get('impact', {}).get('affected_frame_keys', [])}
    for scope, rows in indexes['target_frames'].items():
        if not rows:
            continue
        lanes, events = {}, {}
        for side in ('target', 'baseline'):
            frames = indexes[side+'_frames'].get(scope, [])
            operations = indexes[side+'_operations'].get(scope, [])
            origin = min([r['atom_scene_operate_begin_time'] for r in operations]
                         or [r['kernel_time'] for r in frames] or [0])
            janks = data.get(side+'_jank_keys', set())
            lanes[side] = [dict(r, trace_id=r['trace_path_id'], frame_id=r['function_name'],
                frame_start_time_us=r['kernel_time'], frame_duration_ms=r['function_cost'],
                _operation_start=origin, _jank=_frame_key(r) in janks) for r in frames]
            events[side] = [dict(r, event_start_time_us=r['timestamp'],
                event_end_time_us=r.get('end_timestamp'), event_type=r.get('type', r.get('status', '')))
                for r in indexes[side+'_events'].get(scope, [])]
        model = build_trial(lanes['target'], lanes['baseline'], events['target'], events['baseline'])
        for window in model['windows']:
            if window['segment'].get('comparison_basis') == 'whole_operation':
                # A whole-operation population is not a localized counterpart.
                continue
            if window['end']-window['start'] > 2000:
                # Do not silently truncate a wide interval then claim full coverage.
                continue
            selected = {}
            for side in ('target', 'baseline'):
                start = window['segment']['start' if side == 'target' else 'baseline_start']
                selected[side] = [] if start is None else [r for r in window[side+'_rows']
                    if window['start'] <= r['_t']-start < window['end']]
            members = {_frame_key(r) for r in selected['target'] if r['_jank']}
            if not selected['target'] or members and members <= covered:
                continue
            candidates.append((scope, model, window, selected, members))
    candidates.sort(key=lambda item: (-len(item[4]), -(item[2]['p90_delta'] or 0)))
    plans, requests = [], {}
    for scope, model, window, selected, members in candidates:
        if len(plans) >= max_windows:
            break
        if not members and any(not p['members'] for p in plans):
            continue
        local, refs = {}, {'target': [], 'baseline': []}
        for side in ('target', 'baseline'):
            grouped = defaultdict(list)
            for row in selected[side]:
                if row.get('thread_id') is not None:
                    grouped[(row['trace_id'], row['thread_id'])].append(row)
            for (trace, thread), frames in grouped.items():
                start = model[side]['origin'] + (window['segment'][
                    'start' if side == 'target' else 'baseline_start']+window['start'])*1000
                end = min(start+(window['end']-window['start'])*1000,
                    model[side]['origin']+window['segment'][
                        'end' if side=='target' else 'baseline_end']*1000)
                if end <= start:
                    continue
                request = dict(side=side, trace_id=trace, thread_id=thread,
                               start_time_us=int(start), end_time_us=int(end))
                key = fingerprint(['interval_facts_v3_wait_instances', getattr(reader, 'fact_version', None), request])
                local[key] = request
                refs[side].append(key)
        if len(set(requests) | set(local)) > max_requests:
            continue
        requests.update(local)
        plans.append(dict(scope=scope, window=window, selected=selected, members=members, refs=refs))
    state = getattr(reader, 'state', None)
    memo = {}
    for key in requests:
        cached = state.get(key) if state is not None else None
        if cached is not None and cached.get('status') in ('available', 'empty'):
            memo[key] = cached
    pending = [key for key in requests if key not in memo]
    if pending:
        LOGGER.info('stage=interval_evidence progress=0/%d windows=%d', len(pending), len(plans))
        try:
            results = extract_thread_requests(reader.trace_provider, [requests[k] for k in pending])
        except Exception as exc:
            results = [dict(error=exc, payload=None) for _ in pending]
        for key, result in zip(pending, results):
            try:
                if result.get('error') is not None:
                    raise result['error']
                wait_instances=[]
                stats = defaultdict(float)
                state_samples = defaultdict(list)
                state_gaps = {}
                stack = list(result['payload']['function_trees'])
                while stack:
                    node = stack.pop()
                    children = node.get('children', [])
                    stack.extend(children)
                    start = node['start_time_us']
                    if not children and start >= requests[key]['start_time_us'] and start+node['duration_us'] <= requests[key]['end_time_us']:
                        if valid(node.get('sleep_time_ms')) and node['sleep_time_ms']>0:
                            wait_instances.append(dict(function_name=node['function_name'],start_time_us=start,
                                end_time_us=start+node['duration_us'],sleep_time_ms=node['sleep_time_ms']))
                        stats[node['function_name']] += node['duration_us']/1000
                        state_samples[node['function_name']].append({state:node[field] for state,field in STATE_FIELDS.items()
                            if valid(node.get(field)) and 0 <= node[field] <= node['duration_us']/1000})
                        gap=state_gaps.setdefault(node['function_name'],dict(call_count=0,missing_counts={},invalid_counts={}))
                        gap['call_count']+=1
                        for field in STATE_FIELDS.values():
                            reason='missing_counts' if node.get(field) is None else 'invalid_counts' if (
                                not valid(node[field]) or not 0<=node[field]<=node['duration_us']/1000) else None
                            if reason:
                                gap[reason][field]=gap[reason].get(field,0)+1

                function_states={name:{state:sum(sample[state] for sample in samples) for state in STATE_FIELDS
                    if all(state in sample for sample in samples)} for name,samples in state_samples.items()}
                memo[key] = dict(status='available' if stats else 'empty', functions=dict(stats),function_states=function_states,wait_instances=wait_instances,state_gaps=state_gaps)
                if state is not None:
                    state.put(key, memo[key])
            except Exception as exc:
                memo[key] = dict(status='failed', functions={})
                LOGGER.warning('stage=interval_evidence status=failed request=%s error=%s', requests[key], exc)
        LOGGER.info('stage=interval_evidence progress=%d/%d failed=%d', len(pending), len(pending),
                    sum(memo[k]['status'] == 'failed' for k in pending))
    pending_set=set(pending)
    # One diagnostic per request/function, including cache hits; no re-extraction
    # and no repeated warning for each finding that references the same request.
    for key,record in memo.items():
        if record.get('status')!='available':
            continue
        request=requests[key]
        for name,total in record.get('functions',{}).items():
            known=record.get('function_states',{}).get(name,{})
            gap=record.get('state_gaps',{}).get(name,{})
            missing=gap.get('missing_counts') or {}
            invalid=gap.get('invalid_counts') or {}
            unknown=[field for state,field in STATE_FIELDS.items() if state not in known]
            if not unknown and not invalid:
                continue
            diagnostic=dict(side=request['side'],trace_id=request['trace_id'],thread_id=request['thread_id'],
                start_time_us=request['start_time_us'],end_time_us=request['end_time_us'],function_name=name,
                source='cache' if key not in pending_set else 'extracted',
                unavailable_fields=unknown,missing_call_counts=missing,invalid_call_counts=invalid,
                call_count=gap.get('call_count'),counts_available=bool(gap),
                available_states_ms=known,total_ms=total,
                known_states_account_for_total=abs(sum(known.values())-total)<1e-6)
            LOGGER.warning('stage=function_state_coverage status=partial reason=%s diagnostic=%s',
                'FUNCTION_STATE_INVALID' if invalid else 'FUNCTION_STATE_MISSING',
                json.dumps(diagnostic,ensure_ascii=False,sort_keys=True))
    output = []
    for plan in plans:
        selected, window = plan['selected'], plan['window']
        totals = {}
        states = {}
        for side in ('target', 'baseline'):
            refs = plan['refs'][side]
            # Missing thread locators or failed queries are not zero measurements.
            if not refs or any(r.get('thread_id') is None for r in selected[side]) or any(memo[k]['status'] == 'failed' for k in refs):
                totals[side] = None
                states[side] = {}
                continue
            total = defaultdict(float)
            for key in refs:
                for name, duration in memo[key]['functions'].items():
                    total[name] += duration/len(selected[side])
            totals[side] = total
            states[side]={name:{state:sum(memo[k].get('function_states',{}).get(name,{}).get(state,0) for k in refs)/len(selected[side])
                for state in STATE_FIELDS if all(name not in memo[k]['functions'] or
                    state in memo[k].get('function_states',{}).get(name,{}) for k in refs)} for name in total}
        metrics = []
        state_diagnostics=[]
        if totals['target'] is not None and totals['baseline'] is not None:
            for name, target in totals['target'].items():
                baseline = totals['baseline'].get(name, 0)
                target_states=states['target'].get(name,{})
                baseline_states=states['baseline'].get(name,{} if name in totals['baseline'] else {s:0 for s in STATE_FIELDS})
                common=set(target_states)&set(baseline_states)
                total_growth=target-baseline >= max(1,baseline*.2)
                # Missing zero-valued fields do not make measured positive
                # contributions unusable. A significant total may consist of
                # several state deltas below the individual-state threshold.
                increased=[]
                for state,label in LABELS.items():
                    if state not in common:
                        continue
                    t,b=target_states[state],baseline_states[state]
                    if t-b>1e-6 and (total_growth or t-b >= max(1,b*.2)):
                        increased.append(dict(label=name+' 帧均调用区间'+label,unit='ms',
                            target_values=[t],baseline_values=[b],function_name=name,state=state,
                            state_basis='function_interval_totals'))
                # Subtract only shared, measured states. This is an arithmetic
                # remainder, never a fabricated Sleep/D/IO classification.
                remaining_target=target-sum(target_states[state] for state in common)
                remaining_baseline=baseline-sum(baseline_states[state] for state in common)
                if common and remaining_target>=-1e-6 and remaining_baseline>=-1e-6:
                    rt,rb=max(0,remaining_target),max(0,remaining_baseline)
                    if rt-rb>1e-6 and (total_growth or rt-rb>=max(1,rb*.2)):
                        label='未细分非Running时间' if 'running' in common else '未细分状态时间'
                        increased.append(dict(label=name+' 帧均调用区间'+label,unit='ms',
                            target_values=[rt],baseline_values=[rb],function_name=name,
                            remainder=True,state_basis='elapsed_minus_shared_measured_states',
                            excluded_states=sorted(common)))
                metrics.extend(increased)
                if not increased and total_growth:
                    metrics.append(dict(label=name+' 帧均调用经过时间（缺少可比较的状态数据）',unit='ms',
                        target_values=[target],baseline_values=[baseline],function_name=name,
                        state_coverage=dict(target=sorted(target_states),baseline=sorted(baseline_states)),
                        state_unavailable_reason='missing_comparable_function_states'))
                state_diagnostics.append(dict(function_name=name,target_total_ms=target,baseline_total_ms=baseline,
                    target_states_ms=target_states,baseline_states_ms=baseline_states,
                    shared_states=sorted(common),
                    missing_target=[s for s in STATE_FIELDS if s not in target_states],
                    missing_baseline=[s for s in STATE_FIELDS if s not in baseline_states],
                    target_accounted=abs(sum(target_states.values())-target)<1e-6,
                    baseline_accounted=abs(sum(baseline_states.values())-baseline)<1e-6))
        metrics.sort(key=lambda m: ('state' not in m and not m.get('remainder'), -(m['target_values'][0]-m['baseline_values'][0])))
        metrics = metrics[:3]
        # An unconfirmed jank interval alone is not promoted to a concrete cause.
        if not metrics and window['kind'] != 'strong_non_jank':
            continue
        if not metrics and not selected['baseline']:
            continue
        if not metrics:
            metrics = [dict(label='帧均耗时', unit='ms', target_values=[mean(r['_d'] for r in selected['target'])],
                            baseline_values=[mean(r['_d'] for r in selected['baseline'])])]
        scope = dict(zip(('app_name', 'test_scene_name', 'test_scene_trial_id', 'operation_ordinal'), plan['scope']))
        scope['atom_scene_operation'] = selected['target'][0].get('atom_scene_operation', '')
        first = metrics[0]
        finding = dict(problem_id=fingerprint(['interval_observation_v1', scope, window['start'], window['end']]),
            interval_state_diagnostics=state_diagnostics,
            scope=scope, title='异常区间：%s增加 %.2f ms' % (first['label'], first['target_values'][0]-first['baseline_values'][0]),
            result_type='phenomenon', root_causes=[], evidence=[], action='',
            impact=estimate_impact(plan['members'], [], 'difference'),
            interval_trace_evidence=dict(start_ms=window['segment']['start']+window['start'],
                end_ms=window['segment']['start']+window['end'], trial=scope['test_scene_trial_id'],
                causal_claim=False, impact_basis='janks_in_observed_interval',
                requests=[requests[k] for refs in plan['refs'].values() for k in refs]),
            operation_comparison=dict(basis='interval_population', paired_frames=False, causal_claim=False, metrics=metrics))
        from .function_wait_links import overlap_pairs
        wait_names={m['function_name'] for m in metrics if m.get('state')=='sleep'}
        instances=[]
        if wait_names:
            for side,refs in plan['refs'].items():
                for key in refs:
                    request=requests[key]
                    waits=[(n['start_time_us'],n['end_time_us'],n) for n in memo[key].get('wait_instances',[])
                           if n['function_name'] in wait_names]
                    frame_intervals=[(r['kernel_time'],r['kernel_time']+r['function_cost']*1000,_frame_key(r))
                        for r in selected[side] if r['trace_path_id']==request['trace_id'] and r.get('thread_id')==request['thread_id']]
                    by_instance={}
                    for node,frame_key in overlap_pairs(waits,frame_intervals):
                        ident=(node['function_name'],node['start_time_us'],node['end_time_us'])
                        by_instance.setdefault(ident,dict(node,side=side,trace_id=request['trace_id'],
                            thread_id=request['thread_id'],frame_keys=[]))['frame_keys'].append(frame_key)
                    instances.extend(by_instance.values())
        finding['function_wait_intervals']=instances
        from .call_states import call_action
        if first.get('state'):
            finding['action']=call_action(first['function_name'],[{'states_ms':{m['state']:m['target_values'][0]-m['baseline_values'][0]
                for m in metrics if m.get('state') and m.get('function_name')==first['function_name']}}])
        if not plan['members']:
            finding['non_jank_effect'] = dict(frame_count=len(selected['target']),
                frame_keys=[_frame_key(r) for r in selected['target']],
                mean_duration_ms=mean(r['_d'] for r in selected['target']))
        output.append(finding)
    return findings+output, dict(selected_windows=len(plans), request_count=len(requests),
        extracted_requests=len(pending), cached_requests=len(requests)-len(pending),
        failed_requests=sum(v['status']=='failed' for v in memo.values()), findings=len(output))
