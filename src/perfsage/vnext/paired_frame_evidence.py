"""Bind Go's paired witnesses to existing state measurements, never to extra costs."""

_MECHANISMS = {
    'running': ('cpu_supply', 'function_load'),
    'runnable': ('cpu_scheduling_delay',),
    'sleep': ('lock_contention', 'sleep_dependency', 'synchronous_wait'),
    'd': ('lock_contention',),
    'io': ('io_blocking',),
}


def pair_target(windows):
    paired = windows.get('paired_target') or {}
    baseline = windows.get('baseline') or {}
    return ('paired_target' if paired.get('coverage') == baseline.get('coverage') == 'complete'
            and paired.get('rule') == baseline.get('rule') else 'target')


def _bind_witness(row, priority, frame, request, measured):
    state = 'runnable' if priority else row['scheduler_state']
    mechanism = row['mechanism']
    if not (mechanism == 'priority_insufficiency' if priority else mechanism in _MECHANISMS.get(state, ())):
        raise ValueError('unsupported paired mechanism or scheduler state')
    metric = 'main.' + state
    delta = measured.get(metric)
    if (not delta or delta['caliber'] != 'workbench_main_scheduler'
            or any(type(delta[k]) is not int for k in ('target_ns', 'baseline_ns', 'delta_ns'))
            or (delta['baseline_status'] == 'measured_zero') != (delta['baseline_ns'] == 0)
            or delta['delta_ns'] != delta['target_ns'] - delta['baseline_ns'] or delta['delta_ns'] <= 0):
        raise ValueError('paired evidence requires a matched, measured positive state delta')
    windows = frame['windows']
    target = pair_target(windows)
    if not windows['baseline']['rule'] or windows[target]['rule'] != windows['baseline']['rule']:
        raise ValueError('paired window rules disagree')
    result = dict(mechanism=mechanism, impact_duration_ns=row['impact_duration_ns'])
    if type(result['impact_duration_ns']) is not int:
        raise ValueError('invalid paired impact')
    if not priority:
        status = row['baseline_status']
        estimate = mechanism == 'cpu_supply'
        if (status not in (('not_applicable',) if estimate else ('measured', 'no_matching_witness'))
                or row['impact_kind'] != ('counterfactual_estimate' if estimate else 'measured_delta')):
            raise ValueError('invalid paired baseline or impact kind')
        result.update(scheduler_state=state, baseline_status=status, impact_kind=row['impact_kind'],
                      state_delta_ns=row['state_delta_ns'], contribution_delta_ns=row['contribution_delta_ns'])
    for role, key in (('target', target), ('baseline', 'baseline')):
        side, source = row[role], request[role]
        window = windows[key]
        bounds = {k: window[k] for k in ('start_ns', 'end_ns')}
        if (side['source_path' if priority else 'source'] != source['path']
                or window['coverage'] != 'complete' or side['window'] != bounds):
            raise ValueError('paired witness source or window mismatch')
        value = delta[role + '_ns']
        measurement = frame['metrics'][key][metric]
        if (measurement['coverage'] != 'complete' or measurement['caliber'] != delta['caliber']
                or measurement['value_ns'] != value or not 0 <= value <= window['end_ns'] - window['start_ns']):
            raise ValueError('paired witness disagrees with state measurement')
        tid = side['tid']
        lines_key = 'evidence_lines' if priority else 'lines'
        lines = side.get(lines_key, [])
        missing = not priority and role == 'baseline' and status != 'measured'
        peer = mechanism in ('cpu_scheduling_delay', 'sleep_dependency', 'synchronous_wait')
        main_tid = frame['selection'][role]['frame']['tid']
        if (type(tid) is not int or (tid != 0 if missing else tid <= 0)
                or not missing and not peer and tid != main_tid
                or mechanism == 'cpu_scheduling_delay' and tid == main_tid
                or not isinstance(lines, list) or any(type(line) is not int or line <= 0 for line in lines)
                or missing and lines):
            raise ValueError('invalid paired thread or evidence lines')
        bound = dict(source_id=source['source_id'], source_version=source['source_version'],
                     platform=source['platform'], tid=tid, window=bounds, **{lines_key: lines})
        if priority:
            encoding = ('linux_sched_lower_number_is_higher' if source['platform'] in ('aosp', 'android')
                        else 'higher_number_is_higher')
            if (side['semantics'] != encoding or not lines or side['runnable_ns'] != value
                    or any(type(side[k]) is not int for k in
                           ('selected_priority', 'runnable_ns', 'selected_priority_runnable_ns'))
                    or not 0 < side['selected_priority_runnable_ns'] <= value):
                raise ValueError('invalid paired priority evidence')
            bound.update(semantics=encoding, selected_priority=side['selected_priority'],
                         selected_priority_runnable_ns=side['selected_priority_runnable_ns'], runnable_ns=value)
        else:
            amount = side['amount_ns']
            if (not isinstance(side['identity'], str) or not side['identity'].strip()
                    or type(amount) is not int or (amount != 0 if missing else not 0 < amount <= bounds['end_ns'] - bounds['start_ns'])):
                raise ValueError('invalid paired witness identity or amount')
            bound.update(identity=side['identity'], amount_ns=amount)
        result[role] = bound
    left, right = result['target'], result['baseline']
    domains = {'aosp': 'android', 'openharmony': 'harmony'}
    platforms={domains.get(s['platform'],s['platform']) for s in (left,right)}
    if len(platforms)>1 and not (priority and platforms=={'guest','android'}):
        raise ValueError('paired witnesses belong to different platform layers')
    if priority:
        from .. import native_unit
        comparison=native_unit.execute(dict(schema='native-priority-comparison/1',target=left,baseline=right))
        # The handoff records an observed change in either direction. Only
        # the native difference analysis can admit a degradation as a cause.
        if (min(comparison['target_rank'],comparison['baseline_rank'])<0 or
                comparison['target_rank']==comparison['baseline_rank'] or
                result['impact_duration_ns'] != delta['delta_ns']):
            raise ValueError('paired priority disagrees with Runnable delta')
        result['target_lower']=comparison['target_lower']
        left['priority_rank']=comparison['target_rank']
        right['priority_rank']=comparison['baseline_rank']
    elif (left['identity'] != right['identity'] or type(row['state_delta_ns']) is not int
            or row['state_delta_ns'] != delta['delta_ns'] or type(row['contribution_delta_ns']) is not int
            or row['contribution_delta_ns'] != left['amount_ns'] - right['amount_ns']
            or not 0 < result['impact_duration_ns'] == min(row['state_delta_ns'], row['contribution_delta_ns'])):
        raise ValueError('paired contribution disagrees with measured state or witness')
    return state, result


def priority_change_text(witness):
    target,baseline=witness['target'],witness['baseline']
    if 'target_lower' in witness and target['semantics']!=baseline['semantics']:
        direction='低' if witness['target_lower'] else '高'
        return (f"基线优先级原值 {baseline['selected_priority']}，目标原值 {target['selected_priority']}。"
                f"按安卓调度口径从 {baseline['priority_rank']} 变为 {target['priority_rank']}，目标优先级较{direction}。")
    return (f"等待期间占时最长的优先级从 {baseline['selected_priority']} 变为 "
            f"{target['selected_priority']}。")


def bind_paired_evidence(final, frame, request, measured, gaps, *, allow_partial):
    rows = []
    if 'paired_priority' in final:
        rows.append(('paired_priority', final['paired_priority']))
    differences = final.get('paired_differences', [])
    if not isinstance(differences, list):
        if not allow_partial:
            raise ValueError('invalid paired_differences')
        gaps['paired_differences'] = 'invalid_list'
        differences = []
    rows.extend((f'paired_differences.{i}', row) for i, row in enumerate(differences))
    if not rows:
        return
    seen = set()
    for field, row in rows:
        priority = field == 'paired_priority'
        try:
            state, bound = _bind_witness(row, priority, frame, request, measured)
            if state in seen:
                raise ValueError('duplicate paired state')
        except (KeyError, TypeError, ValueError) as error:
            if not allow_partial:
                raise ValueError(f'invalid {field}: {error}') from error
            gaps[field] = str(error)
            continue
        seen.add(state)
        if priority:
            frame[field] = bound
        else:
            frame.setdefault('paired_differences', []).append(bound)
