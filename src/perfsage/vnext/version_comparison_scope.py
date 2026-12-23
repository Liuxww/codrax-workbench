"""Version report accounting over saved execution, coverage and jank facts."""
from collections import Counter, defaultdict
import json

from .operation_behavior_report import has_stage_application_difference
from .operation_execution_flow import operation_trace_comparable


LABELS = {
    'execution': '无相同执行 ID',
    'step': '脚本步骤不同',
    'trace': '缺少对应 Trace',
}
SIDES = ('target', 'baseline')
PLATFORMS = {'android':'安卓','aosp':'安卓','harmony':'鸿蒙','openharmony':'鸿蒙',
             'guest':'卓易通客体','host':'卓易通宿主'}


def _missing_steps(target, baseline):
    """Use common unique anchors to prove which repeated steps have no counterpart."""
    target_names = Counter(name for _,name in target)
    baseline_names = Counter(name for _,name in baseline)
    baseline_positions = {name:i for i,(_,name) in enumerate(baseline) if baseline_names[name]==1}
    anchors = [(i,baseline_positions[name]) for i,(_,name) in enumerate(target)
               if target_names[name]==1 and name in baseline_positions]
    if any(a[1]>=b[1] for a,b in zip(anchors,anchors[1:])):
        anchors = []
    boundaries = [(-1,-1), *anchors, (len(target),len(baseline))]
    missing = {side:set() for side in SIDES}
    for (a,b),(c,d) in zip(boundaries,boundaries[1:]):
        groups = (target[a+1:c], baseline[b+1:d])
        names = [{name for _,name in group} for group in groups]
        for i, side in enumerate(SIDES):
            missing[side].update(index for index,name in groups[i] if name not in names[1-i])
    return missing


def account(path, manifest, operations, overview, check, *, input_digest=None):
    scopes = manifest.get('local_scopes') or ()
    sequences = defaultdict(list)
    for scope in scopes:
        check()
        side = scope['side']
        sequences[scope['test_case_name'], side, scope['test_case_execution_id']].append(scope)

    script = {}
    for key, rows in sequences.items():
        check()
        # Keep the per-directory ambiguity sets for one execution at a time.
        directories = defaultdict(dict)
        for scope in rows:
            directories[scope.get('data_directory')].setdefault(scope.get('operation_index'), set()).add(scope['operation_name'])
        script[key] = None  # Present but ambiguous differs from a missing execution.
        if any(index is None or len(names) != 1 for items in directories.values() for index, names in items.items()):
            continue
        variants = {tuple((int(index),next(iter(names))) for index,names in sorted(items.items(), key=lambda item:int(item[0])))
                    for items in directories.values()}
        if len(variants) == 1:
            script[key] = next(iter(variants))
    del sequences
    step_differences = {}

    states = defaultdict(list)
    sources = {source['source_id']:source for source in manifest.get('sources', ())}
    observations = []
    execution_reviews = []
    ranges = defaultdict(set)
    for identity, row in operations.items():
        check()
        flow = (row.get('operation_evidence') or {}).get('execution_flow') or {}
        catalog = flow.get('catalog_coverage') or {}
        case = row['test_scene_name']
        for execution in flow.get('executions', ()):
            exec_id = execution.get('execution_id')
            if exec_id is None:
                continue
            if review := execution.get('execution_review'):
                execution_reviews.append(dict(operation_id=identity,execution_id=exec_id,**review))
            saved = [script.get((case, side, exec_id)) for side in SIDES]
            missing = set()
            missing_steps = {}
            if all(catalog.get(side) for side in SIDES):
                if not all(saved):
                    for index, side in enumerate(SIDES):
                        if saved[index] and (case, SIDES[1-index], exec_id) not in script:
                            missing.add(side)
                elif saved[0] != saved[1]:
                    if (case,exec_id) not in step_differences:
                        step_differences[case,exec_id] = (
                            _missing_steps(*saved), tuple({name for _,name in sequence} for sequence in saved))
                    missing_steps,names = step_differences[case,exec_id]
                    missing.update(side for index, side in enumerate(SIDES)
                                   if row['atom_scene_operation'] in names[index] - names[1-index])
            category = ('execution' if not all(saved) else 'step') if missing else None
            windows = defaultdict(list)
            gaps = execution.get('coverage_gaps') or {}
            observed = execution.get('observed_windows') or {}
            source_ids = execution.get('source_ids') or {}
            observed_sides = {sources[sid].get('side') for sid in observed if sid in sources}
            observed_sides.update(side for side, ids in source_ids.items()
                                  if any(sid in observed for sid in ids))
            trace_missing = not execution.get('paired_sources') and any(
                side not in observed_sides and reasons and set(reasons.values()) <= {'trace_missing','operation_outside_trace'}
                and ('operation' in reasons or not set(source_ids.get(side, ())).difference(reasons))
                for side, reasons in gaps.items())
            behavior = execution.get('behavior') or {}
            mismatch = execution.get('reason') == 'application_mismatch'
            stage_app_difference = has_stage_application_difference(behavior)
            whole_app_difference = bool(behavior.get('application_difference')) and not mismatch and not stage_app_difference
            differences = [gap for gap in behavior.get('event_differences', ()) if not gap.get('application_mismatch') and
                           (not stage_app_difference or gap['position'] != 'whole' or not gap.get('actual_applications'))] if not mismatch else []
            # Version counts follow the recorded operation, independently of
            # lifecycle, event order and the narrower windows used for timing.
            wrong_app = defaultdict(list)
            for gap in behavior.get('event_differences', ()):
                for source, span in (gap.get('application_mismatch') or {}).get('windows', {}).items():
                    wrong_app[source].append(span)
            if not mismatch and (execution.get('execution_review') or {}).get('scope')!='excluded':
                if observed and operation_trace_comparable(execution):
                    for source, span in observed.items():
                        windows[source].append(span)
                elif 'observed_windows' not in execution and execution.get('status')=='comparable':
                    # Older saved reports may contain only the measured windows.
                    for stage in execution.get('stages') or [execution]:
                        for source, span in stage.get('windows', {}).items():
                            windows[source].append(span)
            for source, spans in windows.items():
                ranges[identity,source].update(map(tuple,spans))
            confirmed = [dict(position=gap['position'], target=count['target'], baseline=count['baseline'],
                              event=count['event'])
                         for gap in differences if gap['status']!='ambiguous_alignment'
                         for count in gap.get('counts', ())
                         if count['target_coverage_complete'] and count['baseline_coverage_complete']
                         and count['target'] != count['baseline']]
            diverged = not mismatch and bool(whole_app_difference or behavior.get('order_difference') or
                                             any(gap.get('actual_applications') for gap in differences) or confirmed)
            if behavior:
                observations.append(dict(operation_id=identity, execution_id=exec_id,
                    **({'occurrence': execution['occurrence']} if 'occurrence' in execution else {}),
                    application_difference=whole_app_difference,
                    status=execution['status'], reason=execution.get('reason'),
                    comparable_stages=len(execution.get('stages', ())), differences=confirmed,
                    behavior_difference=diverged))
            states[identity, str(exec_id)].append((category, missing, missing_steps, execution, windows,
                                                  trace_missing, wrong_app))

    grouped = defaultdict(lambda: dict(target=0, baseline=0))
    comparable_operations = defaultdict(lambda: dict(target=0, baseline=0))
    platform_coverage = defaultdict(lambda: defaultdict(lambda: dict(target=0, baseline=0)))
    seen = set()
    with path.open('rb') as stream:
        header = stream.readline()
        if input_digest is not None:
            input_digest.update(header)
        for line in stream:
            check()
            if input_digest is not None:
                input_digest.update(line)
            frame = json.loads(line.decode('utf-8'))
            if frame.get('metric_kind') != 'jank' or frame.get('side') not in SIDES:
                continue
            side, source, identity = frame['side'], frame['source_id'], frame.get('operation_id')
            source_info = sources.get(source) or {}
            physical = (side, source_info.get('sha256') or source, source_info.get('archive_member'),
                        frame.get('thread_id'), frame['start_ns'], frame['end_ns'])
            if physical in seen:
                continue
            seen.add(physical)
            scope = frame.get('scope') or {}
            execution_id = str(scope.get('test_case_execution_id') or source_info.get('test_case_execution_id') or '')
            reason = 'unverified'
            start, end = frame['start_ns'], frame['end_ns']
            execution_states = states.get((identity, execution_id), ())
            candidates = []
            for state in execution_states:
                occurrence = state[3]
                if 'occurrence' not in occurrence:
                    candidates.append(state)
                    continue
                bounds = occurrence['operation_windows'].get(source)
                if bounds and bounds[0] <= start < end <= bounds[1]:
                    candidates.append(state)
                elif not bounds and scope.get('operation_index') is not None and any(
                        record.get('operation_index') == scope['operation_index'] and
                        record.get('source_id') in (None, source) for record in occurrence['operation_records'][side]):
                    candidates.append(state)
            if len(candidates) == 1:
                state = candidates[0]
                category, missing, missing_steps, execution, windows, trace_missing, wrong_app = state
                if side in missing:
                    reason = category
                elif scope.get('operation_index') in missing_steps.get(side, ()):
                    reason = 'step'
                elif any(lo < end and start < hi for lo,hi in wrong_app.get(source, ())):
                    reason = 'unverified'
                elif any(lo <= start < end <= hi for lo, hi in windows.get(source, ())):
                    reason = 'comparable'
                elif trace_missing:
                    reason = 'trace'
                elif 'operation_trace_truncated' in (execution.get('coverage_gaps') or {}).get(side, {}).values():
                    observed = (execution.get('observed_windows') or {}).get(source)
                    if observed and (end <= observed[0] or start >= observed[1]):
                        reason = 'trace'
            declared = (source_info.get('frame_platform'),source_info.get('analysis_platform'),
                        source_info.get('platform'))
            layer = next((key for key in declared if key in ('guest','host')),None)
            platform_key = scope.get('application_environment') or layer or scope.get('platform') or next((key for key in declared if key in PLATFORMS),None)
            platform = PLATFORMS.get(platform_key,'平台待核实')
            window = tuple(execution.get('operation_windows', {}).get(source) or ()) if len(candidates) == 1 else ()
            detail = (identity, execution_id, scope.get('operation_index'), platform, source, window
                      ) if reason in LABELS else (None, '', None, None, None, ())
            count = frame.get('count', 1)
            grouped[(reason, *detail)][side] += count
            if reason == 'comparable':
                comparable_operations[identity][side] += count
            platform_coverage[platform][reason][side] += count

    totals = {reason: dict(target=0, baseline=0) for reason in (*LABELS, 'comparable', 'behavior', 'unverified')}
    details = []
    for (reason, identity, execution, step, platform, source, window), counts in grouped.items():
        for side in SIDES:
            totals[reason][side] += counts[side]
        if reason in LABELS:
            row = operations.get(identity) or {}
            details.append(dict(reason=reason, operation_id=identity, execution_id=execution, step=step,
                application=row.get('app_name'), case=row.get('test_scene_name'),
                operation=row.get('atom_scene_operation'), platform=platform, source=source, window_ns=window,
                **counts, delta=counts['target']-counts['baseline']))
    for counts in totals.values():
        counts['delta'] = counts['target'] - counts['baseline']
    raw = overview.get('frame_count_delta')
    matched = (overview.get('count_comparison_available', True) and type(raw) is int and
               raw == overview.get('target_frame_count', 0)-overview.get('baseline_frame_count', 0) and
               all(sum(counts[side] for counts in totals.values()) == overview.get(side+'_frame_count')
                   for side in SIDES))
    contributions = []
    by_case = {}
    if matched:
        for identity, counts in comparable_operations.items():
            contributions.append(dict(operation_id=identity, **counts, delta=counts['target']-counts['baseline']))
            row=operations[identity]
            key=(row.get('app_name'),row.get('test_scene_name') or row.get('atom_scene_operation'))
            case=by_case.setdefault(key,dict(app=key[0],case=key[1],target=0,baseline=0,delta=0,operations=[]))
            case['operations'].append(identity)
            for side in SIDES:
                case[side]+=counts[side]
            case['delta']=case['target']-case['baseline']
        contributions.sort(key=lambda item:-item['delta'])
    cases=sorted(by_case.values(),key=lambda item:-item['delta'])
    net=totals['comparable']['delta']
    if net>0 and all(item['delta']>=0 for item in cases):
        for item in cases:
            item['share_percent']=round(100*item['delta']/net,1)
    return dict(status='verified' if matched else 'unverified', original=raw,
        comparable_operations=contributions,comparable_cases=cases,
        removed={key: dict(label=label, **totals[key]) for key, label in LABELS.items()} if matched else {},
        remaining=raw-sum(totals[key]['delta'] for key in LABELS) if matched else None,
        comparable=totals['comparable'] if matched and any(state[4] for entries in states.values()
                                                          for state in entries) else None,
        behavior=totals['behavior'] if matched else None, unverified=totals['unverified'] if matched else None,
        details=details if matched else [], platform_coverage={platform:dict(counts)
            for platform,counts in platform_coverage.items()} if matched else {},
               **({'execution_reviews':execution_reviews} if execution_reviews else {}),
               operation_behavior=observations), ranges
