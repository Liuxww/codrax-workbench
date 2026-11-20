"""Trace evidence and count reconciliation owned by the operation summary stage."""
from collections import Counter, defaultdict
from html import escape
import re

from perfsage import native_unit
from perfsage.analysis.lock_owners import java_lock_events, lock_group_key, lock_group_title
from .operation_conclusion_policy import Candidate, select_conclusions
from .operation_evidence import _platform
from .operation_radar import compare_windows, investigate_capture, phase_references, window_measurement
from .summary_sources import SummarySourceInputs


SCHEMA = 'operation-evidence-ledger/1'
_SIDES = ('target', 'baseline')
_AGENT_CONCLUSIONS = '<!-- operation-agent-conclusions -->'
_LOCK_PHASES = ('after_on_vsync', 'in_frame')
_SUMMARY_LOCK_WAIT_NS = 1_000_000
_CHECK_LABELS = {
    'per_connection_vsync_delivery': '系统 VSync 投递',
    'render_submission_and_presentation': '渲染提交与呈现',
    'upstream_wait_cause': '上游等待来源',
}
_RENDER_STATES = dict(running_ns='占用 CPU', runnable_ns='等 CPU', sleep_ns='处于休眠',
                      blocked_ns='处于不可中断等待')


def verified_saved_causes(row):
    """Accept a self-contained native attribution for the exact saved window."""
    comparison = row.get('comparison') or {}
    if comparison.get('matched') is not True or comparison.get('reference_only'):
        return []
    duration = row['end_ns'] - row['start_ns']
    boundary = dict(source_id=row['source_id'], thread_id=row['thread_id'],
                    start_ns=row['start_ns'], end_ns=row['end_ns'], unknown_ns=0)
    return [cause for cause in row.get('conclusions', ())
            if cause.get('causal_claim') is True and cause.get('impact_admission') == 'admitted'
            and cause.get('root_cause_id') and cause.get('evidence')
            and type(cause.get('impact_duration_ns')) is int and cause['impact_duration_ns'] == duration
            and all((cause.get('measurement_scope') or {}).get(k) == v for k,v in boundary.items())]


def verified_saved_differences(row, sources):
    match = row.get('comparison') or {}
    baseline = row.get('baseline') or {}
    source_id = baseline.get('source_id')
    if (row.get('side') != 'target' or match.get('matched') is not True or match.get('reference_only')
            or sources.get(source_id, {}).get('side') != 'baseline'
            or not baseline.get('observation_id')):
        return []
    results = []
    for cause in row.get('difference_results', ()):
        target, prior, delta = (cause.get(key) for key in ('target_contribution_ns',
            'baseline_contribution_ns', 'contribution_delta_ns'))
        if (cause.get('causal_claim') is True and cause.get('impact_admission') == 'admitted'
                and cause.get('root_cause') and cause.get('evidence')
                and all(type(value) is int for value in (target, prior, delta))
                and prior >= 0 and delta > 0 and target-prior == delta):
            results.append(dict(cause, baseline_source_id=source_id,
                                baseline_observation_id=baseline['observation_id']))
    return results


def _supplemental_lock_waits(observation):
    if observation.get('frame_platform') != 1:
        return []
    waits = []
    owners = (observation.get('investigation_checks') or {}).get('upstream_wait_cause', {}).get('lock_owners', ())
    for phase in _LOCK_PHASES:
        slices = (observation.get(phase) or {}).get('operation_state_slices', ())
        measured = {(point['name'], point['start_ns'], point['end_ns']): point
                    for point in slices if point['sleep_ns']}
        for event in java_lock_events(list(measured.values())):
            marker = event['marker'], event['start_ns'], event['end_ns']
            group = lock_group_key(event)
            confirmed_names = {owner['thread_name'] for owner in owners
                if owner.get('thread_name') and owner.get('owner_source') in ('contention_payload', 'ns_span_derivation')
                and owner.get('marker') == marker[0]
                and any(span['start_ns'] < marker[2] and span['end_ns'] > marker[1]
                        for span in owner.get('intervals', ()))}
            waits.append(dict(phase=phase, title=lock_group_title(group), call=marker[0], start_ns=marker[1],
                              end_ns=marker[2], exclusive_sleep_ns=measured[marker]['sleep_ns'],
                              owner_tid=event.get('owner_tid'),
                              owner_name=event.get('owner_reported_name') or (
                                  next(iter(confirmed_names)) if len(confirmed_names)==1 else None),
                              owner_location=event.get('wait_location'), waiting_location=event.get('blocking_from')))
    return waits


def trace_record(observation):
    """Preserve positive observations and state the limits of the current query."""
    result = dict(observation)
    result['checks'] = {
        'frame_predecessor': 'observed' if observation.get('has_predecessor') else 'missing',
        'application_vsync_callback': 'observed' if (
            'on_vsync_ns' in observation or ((observation.get('investigation_checks') or {})
            .get('per_connection_vsync_delivery') or {}).get('application_receive_ns') is not None) else 'missing',
        'per_window_thread_state': 'observed' if all(
            (observation.get(key) or {}).get('operation_scheduler', {}).get('covered_ns', 0) > 0
            for key in ('before_frame', 'in_frame')) else 'partial',
    }
    for key in _CHECK_LABELS:
        result['checks'][key] = observation.get('investigation_checks', {}).get(key, {}).get('status', 'not_queried')
    all_waits = _supplemental_lock_waits(observation)
    result['supplemental_lock_waits'] = all_waits
    waits = [wait for wait in all_waits if wait['phase']=='after_on_vsync']
    result['verified_lock_waits'] = waits
    if 'on_vsync_to_frame_ns' in observation:
        result['unattributed_post_callback_ns'] = (
            observation['on_vsync_to_frame_ns']-sum(wait['exclusive_sleep_ns'] for wait in waits))
    result['status'] = 'partially_explained' if all_waits else 'investigation_incomplete'
    return result


def _waker_profile(edge):
    scheduler = edge['waker_scheduler']
    state = max(_RENDER_STATES, key=scheduler.__getitem__)
    points = sorted((point for point in edge['waker_state_slices'] if point[state]),
                    key=lambda point: (-point[state], point['name']))
    return state, scheduler[state], tuple((point['name'], point[state]) for point in points[:2])


def reconciliation(frames, reported=None):
    counts = {side: Counter() for side in _SIDES}
    for frame in frames:
        counts[frame['side']][frame['status']] += frame['count']
    groups = sorted(set(counts['target']) | set(counts['baseline']))
    entries = [dict(status=group, target=counts['target'][group],
                    baseline=counts['baseline'][group],
                    delta=counts['target'][group]-counts['baseline'][group]) for group in groups]
    sides = {side: sum(counts[side].values()) for side in _SIDES}
    return dict(counts=sides, delta=sides['target']-sides['baseline'], entries=entries,
                reported=reported, balances=reported is None or reported == sides)


def test_executions(samples):
    """Compare only execution IDs observed on both sides, keeping each pair together."""
    by_side = {side: {r['execution_id']: r['jank'] for r in samples if r['side'] == side}
               for side in _SIDES}
    shared = sorted(by_side['target'].keys() & by_side['baseline'].keys())
    if not shared:
        return dict(status='no_shared_executions')
    if len(shared) < 2:
        return dict(status='insufficient_comparable_executions')
    try:
        from scipy.stats import permutation_test
    except ImportError:
        return dict(status='scipy_unavailable', method='paired_permutation')
    target, baseline = ([by_side[side][execution] for execution in shared] for side in _SIDES)
    resamples = 9999
    exact = (1 << len(shared)) <= resamples
    result = permutation_test((target, baseline), lambda a, b: sum(a)/len(a)-sum(b)/len(b),
        permutation_type='samples', alternative='two-sided', n_resamples=resamples, vectorized=False,
        random_state=0)
    return dict(status='measured', method='paired_permutation', exact=exact,
                resamples=int(result.null_distribution.size), effect_frames_per_execution=float(result.statistic),
                p_value=float(result.pvalue), execution_counts={side: len(shared) for side in _SIDES})


def adjust_tests(packets):
    measured = sorted((p['test'] for p in packets if p['test']['status']=='measured'),
                      key=lambda test: test['p_value'])
    correction = 0.0
    for remaining, test in zip(range(len(measured), 0, -1), measured):
        correction = max(correction, min(1.0, test['p_value']*remaining))
        test.update(holm_p_value=correction, family_size=len(measured))


def _operation_bounds(plan, operation):
    declared = defaultdict(set)
    for scope in plan.operation_scopes:
        if (scope.get('test_case_name') != operation['test_scene_name']
                or scope.get('operation_name') != operation['atom_scene_operation']
                or scope.get('time_domain') not in ('trace', 'absolute')):
            continue
        start, end = scope.get('start_us'), scope.get('end_us')
        if (type(start) in (int, float) and type(end) in (int, float) and
                0 <= start < end and start == int(start) and end == int(end)):
            key = (scope.get('source_id'), scope.get('side'),
                   str(scope.get('test_case_execution_id')), scope.get('data_directory'))
            declared[key].add((int(start)*1000, int(end)*1000))
    bounds = {}
    for sid, source in plan.sources.items():
        side, execution = source.get('side'), source.get('test_case_execution_id')
        if side not in _SIDES or not execution or source.get('test_case_name') != operation['test_scene_name']:
            continue
        roots = (sid, None)
        directories = (source.get('data_directory'), None)
        spans = set().union(*(declared.get((scope_id, side, str(execution), directory), ())
                              for scope_id in roots for directory in directories))
        if len(spans) == 1:
            bounds[sid] = next(iter(spans))
    return bounds


def _measure_phase_references(context, operation, inputs, selected, check):
    windows_by_source = defaultdict(list)
    for index, reference in enumerate(selected):
        for side in _SIDES:
            window = reference[side]
            windows_by_source[window['source_id']].append(dict(window,id=f'{index}-{side}'))
    measured = {}
    reads = 0
    for source_id, windows in windows_by_source.items():
        check()
        try:
            with inputs.borrow([source_id], check) as prepared:
                reads += 1
                receipt = investigate_capture(prepared[source_id],context.manifest['config'],operation['app_name'],
                    min(w['start_ns'] for w in windows),max(w['end_ns'] for w in windows),context.run,
                    frames=[],windows=windows,cancelled=lambda: (check() or False))
        except native_unit.NativeUnitCancelled:
            raise
        except (ValueError,OSError,RuntimeError):
            check()
            continue
        if receipt['status']!='measured' or (receipt.get('trace_integrity') or {}).get('status')=='loss_observed':
            continue
        returned = {row['id']:row for row in receipt['reference_windows']}
        for window in windows:
            observation = returned.get(window['id'])
            if observation is not None:
                measured[window['id']] = window_measurement(window,observation)
    for index, reference in enumerate(selected):
        target, baseline = (measured.get(f'{index}-{side}') for side in _SIDES)
        reference['evidence'] = (compare_windows(target,baseline,cancelled=lambda: (check() or False))
                                 if target is not None and baseline is not None else dict(status='incomplete_scheduler'))
    return reads


def build(context, plan, operation, check):
    if operation.get('has_baseline') is False:
        return None
    known = _operation_bounds(plan, operation)
    frame_rows = []
    pending = defaultdict(list)
    normal_pairs = {}
    detectors = defaultdict(list)
    seen = set()
    platforms = {}
    for row in plan.rows.values():
        check()
        side, source_id = row.get('side'), row.get('source_id')
        if (row.get('metric_kind') != 'jank' or side not in _SIDES or
                side != plan.sources.get(source_id, {}).get('side')):
            continue
        count = row.get('count', 1)
        key = (side, source_id, row['observation_id'])
        if key in seen or not count:
            continue
        seen.add(key)
        frame_id = (row.get('frame_metrics') or {}).get('vsync_id')
        item = dict(observation_id=row['observation_id'], source_id=source_id, side=side,
                    frame_id=frame_id, count=count, thread_id=row.get('thread_id'),
                    execution_id=plan.sources[source_id].get('test_case_execution_id'),
                    start_ns=row['start_ns'], end_ns=row['end_ns'],
                    saved_causes=row.get('conclusions', []), status='investigation_incomplete')
        frame_rows.append(item)
        platforms[source_id] = _platform(plan.sources[source_id], row.get('scope') or {})
        paired = verified_saved_differences(row, plan.sources)
        if paired:
            item['paired_causes'] = paired
        if side == 'target' and (baseline := _strict_normal_baseline(row, plan.sources)):
            normal_pairs[item['observation_id']] = baseline
        accepted = verified_saved_causes(row)
        if accepted:
            item.update(status='reused_verified', verified_causes=accepted)
        elif source_id not in known or type(frame_id) is not int or type(item['thread_id']) is not int:
            item['reason'] = 'operation_scope_or_frame_identity_unavailable'
        else:
            pending[source_id].append(item)

    # Only independent, fully identified captures with one saved operation
    # window can provide a same-offset reference.
    executions = Counter((plan.sources[sid]['side'],plan.sources[sid].get('test_case_execution_id')) for sid in known)
    hashes = Counter(plan.sources[sid].get('sha256') for sid in known)
    roster = {sid for sid in known if plan.sources[sid].get('sha256') and hashes[plan.sources[sid]['sha256']]==1
              and executions[plan.sources[sid]['side'],plan.sources[sid]['test_case_execution_id']]==1}
    fresh = {(item['source_id'],item['thread_id'],item['frame_id'],item['start_ns']):item['observation_id']
             for items in pending.values() for item in items if item['side']=='target' and not item.get('paired_causes')}
    if not fresh or {plan.sources[sid]['side'] for sid in roster}!=set(_SIDES):
        roster.clear()
    detector_sources = {item['source_id'] for item in frame_rows if item['observation_id'] in normal_pairs}
    detector_sources.update(baseline['source_id'] for baseline in normal_pairs.values())
    requested = {sid:pending.get(sid,[]) for sid in known if sid in pending or sid in roster or sid in detector_sources}
    phase_captures = []
    reads = 0
    if requested:
        inputs = SummarySourceInputs(context.run, context.manifest, getattr(context, 'source_lifecycle', None))
        for source_id, items in requested.items():
            check()
            try:
                with inputs.borrow([source_id], check) as prepared:
                    reads += 1
                    source = dict(plan.sources[source_id], **prepared[source_id])
                    receipt = investigate_capture(source, context.manifest['config'],
                        operation['app_name'], *known[source_id], context.run,
                        frames=[dict(thread_id=x['thread_id'], frame_id=x['frame_id']) for x in items],
                        cancelled=lambda: (check() or False))
            except native_unit.NativeUnitCancelled:
                raise
            except (ValueError, OSError, RuntimeError) as error:
                check()
                receipt = dict(status='investigation_incomplete', reason=str(error))
            found = defaultdict(list)
            integrity = receipt.get('trace_integrity') or {}
            for sequence in receipt.get('sequences', ()):
                if integrity.get('status') != 'loss_observed' and receipt.get('scan_complete') is True:
                    for fact in sequence.get('detector_rows', ()):
                        detectors[source_id, sequence['thread_id'], fact['frame_id'], fact['frame_end_ns']].append(fact)
                for frame in sequence.get('investigations', ()):
                    found[sequence['thread_id'], frame['frame_id'], frame['frame_end_ns']].append(frame)
            if (source_id in roster and receipt['status']=='measured' and receipt.get('scan_complete') is True
                    and integrity.get('status')!='loss_observed'):
                by_platform = defaultdict(list)
                for sequence in receipt['sequences']:
                    platforms_in_thread = defaultdict(list)
                    for frame in sequence['frames']:
                        platforms_in_thread[frame[6]].append(frame)
                    for platform, frames in platforms_in_thread.items():
                        by_platform[platform].append((sequence['thread_id'],frames))
                start,end = known[source_id]
                source = plan.sources[source_id]
                for platform, sequences in by_platform.items():
                    if len(sequences)!=1:continue
                    thread, frames = sequences[0]
                    phase_captures.append(dict(source_id=source_id,side=source['side'],
                        execution_id=str(source['test_case_execution_id']),thread_id=thread,frame_platform=platform,
                        start_ns=start,end_ns=end,frames=frames))
            for item in items:
                matches = found[item['thread_id'], item['frame_id'], item['end_ns']]
                if receipt['status'] == 'measured' and len(matches) == 1 and integrity.get('status') != 'loss_observed':
                    item['trace'] = trace_record(matches[0])
                    item['status'] = item['trace']['status']
                else:
                    item['reason'] = receipt.get('reason') or ('trace_loss_observed' if
                        integrity.get('status') == 'loss_observed' else 'exact_frame_not_uniquely_observed')

    selected = []
    if {capture['side'] for capture in phase_captures}==set(_SIDES):
        for reference in phase_references(phase_captures,cancelled=lambda: (check() or False)):
            target = reference['target']
            identity = fresh.get((target['source_id'],target['thread_id'],reference['frame_id'],reference['frame_start_ns']))
            if identity is not None:
                selected.append(dict(reference,observation_id=identity,
                    target_execution=plan.sources[target['source_id']]['test_case_execution_id'],
                    baseline_execution=plan.sources[reference['baseline']['source_id']]['test_case_execution_id']))
        reads += _measure_phase_references(context,operation,inputs,selected,check)
    by_observation = {row['observation_id']: row for row in frame_rows}
    phase_observations = []
    for reference in selected:
        evidence = reference['evidence']
        if evidence['status'] != 'measured':
            continue
        identity = reference['observation_id']
        trace = by_observation[identity].get('trace') or {}
        target, baseline = (evidence[side] for side in _SIDES)
        measured_points = {point['name'] for point in target['slices'] if point['running_ns']>0}
        phase_observations.append(dict(observation_id=identity,
            target_class_ns=(target.get('art') or {}).get('class_descriptor_exclusive_running_ns'),
            baseline_class_ns=(baseline.get('art') or {}).get('class_descriptor_exclusive_running_ns'),
            baseline_unmeasured_ns=baseline['unmeasured_ns'],
            pre_frame_classes=[dict(name=point['name'], running_ns=point['running_ns'])
                               for point in (trace.get('before_frame') or {}).get('operation_state_slices', ())
                               if point.get('art_class_descriptor') and point['name'] in measured_points],
            callback_to_frame_ns=trace.get('on_vsync_to_frame_ns'),
            drawing_gap_ns=reference['drawing_gap_ns'], baseline_gap_ns=reference['baseline_gap_ns'],
            has_state_increase=int(bool(evidence.get('state'))),
            has_named_increase=int(bool(evidence.get('increases')))))
    phase_investigation = native_unit.execute(dict(schema='native-operation-evidence-comparison-request/1',
        phase_observations=phase_observations), cancelled=lambda: (check() or False)) if phase_observations else {}
    pair_facts = []
    for item in frame_rows:
        observed = detectors[item['source_id'], item['thread_id'], item['frame_id'], item['end_ns']]
        if len(observed) == 1 and not observed[0].get('status'):
            item['detector'] = observed[0]
        baseline = normal_pairs.get(item['observation_id'])
        if baseline is None or 'detector' not in item:
            continue
        prior = detectors[baseline['source_id'], baseline.get('thread_id'), baseline.get('vsync_id'), baseline.get('end_ns')]
        if len(prior) == 1 and not prior[0].get('status'):
            pair_facts.append(dict(observation_id=item['observation_id'], target=item['detector'],
                baseline=prior[0], baseline_source_id=baseline['source_id'],
                baseline_observation_id=baseline.get('observation_id')))
    crossings = native_unit.execute(dict(schema='native-operation-evidence-comparison-request/1',
        threshold_pairs=pair_facts), cancelled=lambda: (check() or False))['crossings'] if pair_facts else []
    reported = dict(target=operation.get('target_count'), baseline=operation.get('baseline_count'))
    balance = reconciliation(frame_rows, reported)
    test = dict(status='comparable_execution_census_unavailable')
    samples = []
    if operation.get('count_comparison_available') and balance['balances'] and known and all(
            item['source_id'] in known for item in frame_rows):
        sample_platforms = {platforms.get(sid) or _platform(plan.sources[sid], {}) for sid in known}
        captures = {plan.sources[sid].get('sha256') for sid in known}
        executions = {(plan.sources[sid]['side'], plan.sources[sid].get('test_case_execution_id'))
                      for sid in known}
        if len(sample_platforms) == 1 and None not in sample_platforms and None not in captures and all(
                execution for _, execution in executions) and (
                len(captures) == len(executions) == len(known)):
            common_ns = min(end-start for start,end in known.values())
            per_source = Counter()
            for item in frame_rows:
                start, _ = known[item['source_id']]
                if start <= item['start_ns'] < start+common_ns:
                    per_source[item['source_id']] += item['count']
            samples = [dict(side=plan.sources[sid]['side'], source_id=sid, jank=per_source[sid],
                            execution_id=plan.sources[sid]['test_case_execution_id'],
                            common_window_ns=common_ns) for sid in known]
            test = test_executions(samples)
    return dict(schema=SCHEMA, frames=frame_rows, reconciliation=balance,
                trace_reads=reads, samples=samples, test=test, phase_references=selected,
                phase_investigation=phase_investigation, threshold_crossings=crossings,
                strict_normal_pair_count=len(normal_pairs))


def _strict_normal_baseline(row, sources):
    comparison, baseline = row.get('comparison') or {}, row.get('baseline') or {}
    if (comparison.get('matched') is True and not comparison.get('reference_only')
            and baseline.get('frame_status') == 'normal'):
        execution = sources[row['source_id']].get('test_case_execution_id')
        source = sources.get(baseline.get('source_id'), {})
        if execution and source.get('side') == 'baseline' and source.get('test_case_execution_id') == execution:
            return baseline


def saved_summary_frames(plan):
    frames = []
    for row in plan.rows.values():
        if row.get('side') != 'target' or row.get('metric_kind') != 'jank':
            continue
        paired = verified_saved_differences(row, plan.sources)
        transition = None
        if baseline := _strict_normal_baseline(row, plan.sources):
            target_ms = (row.get('frame_metrics') or {}).get('frame_duration_ms')
            baseline_ms = baseline.get('frame_duration_ms')
            if target_ms is not None and baseline_ms is not None:
                transition = target_ms - baseline_ms
        if paired or transition is not None:
            frames.append(dict(side='target', observation_id=row['observation_id'],
                               paired_causes=paired, normal_to_jank_ms=transition))
    return frames


def _range_ms(values):
    values = sorted(values)
    first, last = values[0]/1e6, values[-1]/1e6
    return f'{first:.2f} ms' if first == last else f'{first:.2f}–{last:.2f} ms'


def render_sections(packet=None, *, preanalysis_statistics=(), operation=None, coverage=None, saved_frames=()):
    out = ['<section><h2>操作总结</h2><!-- operation-summary-totals:start -->']
    operation, coverage = operation or {}, coverage or {}
    shared_executions = coverage.get('common_executions')
    no_shared = shared_executions == 0
    target, baseline = operation.get('target_count'), operation.get('baseline_count')
    if operation.get('count_comparison_available') and type(target) is int and type(baseline) is int:
        count_delta = target - baseline
        change = f'比基线多 {count_delta} 帧' if count_delta > 0 else (
            f'比基线少 {-count_delta} 帧' if count_delta < 0 else '与基线相同')
        out.append(f'<p>丢帧{change}（{target} 比 {baseline}）。</p>')
    out.append('<!-- operation-summary-totals:end -->')
    conclusions = defaultdict(dict)
    paired_baselines = defaultdict(dict)
    lock_groups = defaultdict(lambda: defaultdict(Counter))
    before_draw = defaultdict(Counter)
    render_waits = defaultdict(lambda: defaultdict(dict))
    waits_by_frame = {}
    lock_frames = {}
    saved_art_by_name = defaultdict(set)
    frame_rows = {row['observation_id']:row for row in (packet or {}).get('frames', ())}
    for row in frame_rows.values():
        trace = row.get('trace') or {}
        waits = trace.get('supplemental_lock_waits')
        if waits is None or (waits and 'owner_location' not in waits[0] and 'frame_platform' in trace):
            waits = _supplemental_lock_waits(trace)
        waits_by_frame[row['observation_id']] = waits
        if waits:
            lock_frames[row['observation_id']] = row
        if row['side']=='target':
            for cause in row.get('saved_causes', ()):
                if cause.get('root_cause_id')=='art_runtime_lock':
                    saved_art_by_name[cause['root_cause']].add(row['observation_id'])
            upstream = trace.get('investigation_checks', {}).get('upstream_wait_cause', {})
            edge = max(upstream.get('edges', ()),
                       key=lambda candidate: candidate['end_ns']-candidate['start_ns'], default=None)
            if edge and edge.get('waiting_marker'):
                wait = edge['end_ns']-edge['start_ns']
                state, observed, points = _waker_profile(edge)
                if observed*2 > wait:
                    finding = render_waits[edge['waiting_marker']['name']][state,tuple(point for point, _ in points)]
                    frame = row['observation_id']
                    finding[frame] = max(finding.get(frame, (0, 0, ())), (wait, observed, points))
        for wait in waits:
            title = wait['title'].partition('（')[0]
            lock_groups[title][row['side']][row['observation_id']] += wait['exclusive_sleep_ns']
            if row['side']=='target' and wait['phase']=='after_on_vsync':
                before_draw[title][row['observation_id']] += wait['exclusive_sleep_ns']
    transitions = {}
    crossings = () if no_shared else (packet or {}).get('threshold_crossings', ())
    for row in (*saved_frames, *(packet['frames'] if packet else ())):
        if row['side'] != 'target':
            continue
        frame = row['observation_id']
        if not no_shared and row.get('normal_to_jank_ms') is not None:
            transitions[frame] = row['normal_to_jank_ms']
        for cause in row.get('paired_causes', ()):
            label = cause['root_cause']
            function = cause.get('function')
            if isinstance(function, str) and function and function not in label:
                label = f'{label}（{function}）'
            key = (cause.get('root_cause_id'), label, '比基线多')
            values = conclusions[key]
            values[frame] = max(values.get(frame, 0), cause['contribution_delta_ns'])
            baseline_id = cause.get('baseline_observation_id')
            baseline_ns = cause.get('baseline_contribution_ns')
            if baseline_id and type(baseline_ns) is int:
                identity = cause.get('baseline_source_id'), baseline_id
                baseline_values = paired_baselines[key]
                baseline_values[identity] = baseline_values.get(identity,False) or baseline_ns>0
    findings = []
    top_findings = []
    incomplete_comparison = False
    for group in preanalysis_statistics:
        stats = group['statistics']
        baseline = stats.get('baseline_comparison') or {}
        target_count, baseline_count = stats.get('target_frames'), baseline.get('target_frames')
        if type(target_count) is not int or target_count <= 0:
            continue
        label = escape(group.get('display_title') or group['title'])
        delta = baseline.get('frame_delta')
        if type(delta) is int and delta > 0:
            description = (f'目标 {target_count} 帧，基线 {baseline_count} 帧' if 'io_files' in group
                           else f'比基线多 {delta} 帧')
        elif baseline_count is None:
            incomplete_comparison = True
            description = f'目标涉及 {target_count} 帧，基线覆盖待核对'
        elif baseline.get('root_facts_complete') is not True and target_count > baseline_count:
            incomplete_comparison = True
            if not baseline_count:
                description = f'目标记录 {target_count} 帧，基线暂无同类记录'
            elif 'io_files' in group:
                description = f'目标 {target_count} 帧，基线 {baseline_count} 帧'
            else:
                description = f'比基线多 {target_count-baseline_count} 帧'
        else:
            continue
        target_ns, baseline_ns = stats.get('target_ns'), baseline.get('target_ns')
        if target_ns is not None:
            description += f'，目标侧记录影响时长 {target_ns/1e6:.2f} ms'
            if baseline_ns is not None:
                description += f'，基线 {baseline_ns/1e6:.2f} ms'
        if 'io_files' in group:
            files = []
            for side, name in (('target','目标'),('baseline','基线')):
                file = group['io_files'][side]
                if file is None:
                    files.append(f'{name}主要文件及 I/O 次数未记录')
                    continue
                count = file.get('count')
                count_text = f'关联 I/O {count} 次' if count is not None else 'I/O 次数未记录'
                file_ns = file.get('impact_duration_ns', file.get('impact_ns'))
                impact = (f'，{"估算" if file.get("estimated") else ""}文件影响时长 {file_ns/1e6:.2f} ms'
                          if file_ns is not None else '')
                files.append(f'{name}主要文件 <code>{escape(file["file"])}</code>（代表帧{count_text}{impact}）')
            description += ('。' + '；'.join(files) if any(group['io_files'].values())
                            else '，Trace 未记录主要文件及 I/O 次数')
        baseline_sort = (None if baseline_count==0 and baseline.get('root_facts_complete') is False
                         else baseline_count)
        impact_delta = target_ns-baseline_ns if target_ns is not None and baseline_ns is not None else None
        art_frames = frozenset().union(*(saved_art_by_name.get(name, ())
                                         for name in group['title'].split('；')))
        findings.append(Candidate('root-increase', target_count, baseline_sort, impact_delta,
            f'<li data-conclusion-kind="root-increase"><strong>{label}</strong>，{description}。</li>',
            role='saved_art_lock' if len(art_frames)==target_count else '', frames=art_frames))
    has_root_increases = bool(findings)
    compare_versions = bool(operation) and operation.get('has_baseline',True)
    target_only, baseline_only = coverage.get('target_only_frames',0), coverage.get('baseline_only_frames',0)
    execution_frames = target_only + baseline_only
    different_coverage = execution_frames or any(
        row['category'] in ('target_only', 'baseline_only') for row in coverage.get('executions', ()))
    target_locks = [(title, sides) for title, sides in lock_groups.items()
                    if max(sides.get('target', {}).values(),default=0)>=_SUMMARY_LOCK_WAIT_NS]
    references = (packet or {}).get('phase_references',())
    phase_investigation = (packet or {}).get('phase_investigation', {})
    class_groups = defaultdict(list)
    for sample in phase_investigation.get('class_work_increase', ()):
        class_groups[sample['dominant_class']].append(sample)
    unresolved_phase = phase_investigation.get('unresolved_before_callback', ())
    reference_findings = defaultdict(dict)
    baseline_gaps = {}
    for reference in references:
        baseline_gaps[reference['observation_id']] = reference['baseline_gap_ns']
        evidence = reference['evidence']
        for change in evidence.get('increases',()):
            metric = evidence['state']['metric']
            reference_findings[change['name'],metric][reference['observation_id']] = change
    execution_test = (packet or {}).get('test') or {}
    has_case_comparison = {sample['side'] for sample in (packet or {}).get('samples', ())} == set(_SIDES)
    measured_shared = (not no_shared and execution_test.get('status')=='measured'
                       and execution_test.get('method')=='paired_permutation')
    test_note = ''
    if measured_shared:
        paired_runs = execution_test['execution_counts']['target']
        test_note = (f'{paired_runs} 对共有执行的等长窗口内，'
                     f'目标每次执行平均丢帧差 {execution_test["effect_frames_per_execution"]:+.2f} 帧')
        adjusted = execution_test.get('holm_p_value')
        if adjusted is not None:
            test_note += f'（Holm 校正 p={adjusted:.3g}）'
        test_note += '。'
    if (compare_versions or conclusions or findings or target_locks or transitions
            or different_coverage or reference_findings or render_waits or class_groups or unresolved_phase
            or crossings or measured_shared or (no_shared and has_case_comparison)):
        for marker, cases in class_groups.items():
            lower = [sample['lower_increase_ns']/1e6 for sample in cases]
            increase = f'{lower[0]:.2f}' if min(lower)==max(lower) else f'{min(lower):.2f}–{max(lower):.2f}'
            findings.append(Candidate('scenario-difference', len(cases), None,
                sum(sample['lower_increase_ns'] for sample in cases),
                '<li data-conclusion-kind="scenario-difference"><strong>绘帧前 ART 类相关 CPU 时间增加</strong>。'
                f'{len(cases)} 帧在绘帧前都记录到 <code>{escape(marker)}</code>。'
                f'同阶段对照中，窗口内全部类相关切片的独占 CPU 每帧至少多 {increase} ms。</li>',
                role='class_work', frames=frozenset(sample['observation_id'] for sample in cases),
                class_bounds={sample['observation_id']:(
                    sample['lower_increase_ns'], sample['target_ns']-sample['baseline_ns'],
                    baseline_gaps.get(sample['observation_id'], 0)) for sample in cases},
                table=(f'绘帧前 ART 类相关 CPU 增加（{marker}）',
                       f'{len(cases)} 帧\n{_range_ms(sample["target_ns"] for sample in cases)}',
                       _range_ms(sample['baseline_ns'] for sample in cases),
                       f'每帧至少多 {increase} ms')))
        if unresolved_phase:
            gaps = [sample['drawing_gap_ns']/1e6 for sample in unresolved_phase]
            callback_max = max(sample['callback_to_frame_ns'] for sample in unresolved_phase)/1e6
            findings.append(Candidate('unresolved', len(gaps), None, None,
                '<li data-conclusion-kind="unresolved"><strong>VSync 回调前的延迟待定位</strong>。'
                f'{len(gaps)} 个目标丢帧样本的绘帧间隔为 {min(gaps):.2f}–{max(gaps):.2f} ms，'
                f'收到 VSync 后均在 {callback_max:.2f} ms 内开始绘帧。Trace 信息不足以核实回调前的原因。</li>',
                role='callback_gap', frames=frozenset(sample['observation_id'] for sample in unresolved_phase),
                impact_by_frame={sample['observation_id']:sample['drawing_gap_ns']-sample['baseline_gap_ns']
                                 for sample in unresolved_phase},
                table=('VSync 回调前延迟待定位',
                       f'{len(gaps)} 帧\n绘帧间隔 {_range_ms(sample["drawing_gap_ns"] for sample in unresolved_phase)}',
                       _range_ms(sample['baseline_gap_ns'] for sample in unresolved_phase), '原因待核实')))
        for marker, groups in render_waits.items():
            frames = {frame for visits in groups.values() for frame in visits}
            examples = []
            for (state, _), visits in groups.items():
                wait, observed, points = max(visits.values())
                names = '、'.join(f'<code>{escape(point)}</code> {duration/1e6:.2f} ms' for point, duration in points)
                prefix = '代表样本等待'
                if len(groups) > 1:
                    prefix = '1 帧等待' if len(visits)==1 else f'{len(visits)} 帧中最长等待'
                examples.append((wait,
                    f'{prefix} {wait/1e6:.2f} ms，'
                    f'期间 RenderThread {_RENDER_STATES[state]} {observed/1e6:.2f} ms'
                    f'{f"（其中 {names}）" if names else ""}。'))
            samples = ''.join(description for _, description in sorted(examples, reverse=True))
            cpu_frames = reference_findings.get((marker, 'running_ns'), {})
            overlap = ''
            if cpu_frames:
                shared = len(frames.intersection(cpu_frames))
                overlap = (f'与主线程 CPU 时间增加的样本重合 {shared} 帧。' if shared else
                           '与主线程 CPU 时间增加的样本是两组不同的帧。')
            findings.append(Candidate('scenario-difference', len(frames), None, None,
                f'<li data-conclusion-kind="scenario-difference">'
                f'<strong>主线程等待 RenderThread（<code>{escape(marker)}</code>）</strong>，'
                f'涉及 {len(frames)} 个目标丢帧样本，均由 RenderThread 唤醒主线程。'
                f'{samples}{overlap}基线对应帧待核实。</li>',
                role='render_wait', frames=frozenset(frames),
                impact_by_frame={frame:max(visits[frame][0] for visits in groups.values() if frame in visits)
                                 for frame in frames},
                table=(f'等待 RenderThread（{marker}）',
                       f'{len(frames)} 帧\n最长等待 {max(wait for wait, _ in examples)/1e6:.2f} ms',
                       '待核实', '—')))
        for key, per_frame in conclusions.items():
            _, label, measure = key
            lo, hi = min(per_frame.values()), max(per_frame.values())
            duration = f'{hi/1000000:.2f} ms' if lo==hi else f'{lo/1000000:.2f}–{hi/1000000:.2f} ms'
            baseline_frames = paired_baselines.get(key)
            findings.append(Candidate('scenario-difference',len(per_frame),sum(baseline_frames.values()) if baseline_frames else None,
                             sum(per_frame.values()),f'<li data-conclusion-kind="scenario-difference">'
                             f'<strong>{escape(label)}</strong>，{measure} {duration}，'
                             f'涉及 {len(per_frame)} 个目标版丢帧样本。</li>', frames=frozenset(per_frame),
                             table=(label, f'{len(per_frame)} 帧',
                                    f'{sum(baseline_frames.values())} 帧' if baseline_frames else '待核实',
                                    f'{measure} {duration}')))
        state_labels = dict(running_ns='独占 CPU 时间',runnable_ns='就绪待调度时间',
                            sleep_ns='独占睡眠时间',blocked_ns='独占不可中断等待')
        for (name,metric), cases in reference_findings.items():
            strongest = max(cases.values(),key=lambda change:change['min_delta_ns'])
            target_ms, baseline_ms = (strongest[side][metric]/1e6 for side in _SIDES)
            delta_ms = strongest['min_delta_ns']/1e6
            shortest = min(c['min_delta_ns'] for c in cases.values())/1e6
            spread = f'每个样本的增量下界为 {shortest:.2f}–{delta_ms:.2f} ms。' if shortest<delta_ms else ''
            callback_lengths = [(trace['frame_end_ns']-trace['frame_start_ns'])/1e6 for identity in cases
                                if (trace := frame_rows.get(identity, {}).get('trace')) and
                                'frame_start_ns' in trace and 'frame_end_ns' in trace]
            callback = (f'目标绘帧回调耗时 {min(callback_lengths):.2f}–{max(callback_lengths):.2f} ms。'
                        if len(callback_lengths)==len(cases) and len(cases)>1 else '')
            windows = {frame:(change['target']['start_ns'],change['target']['end_ns'],change['min_delta_ns'])
                       for frame, change in cases.items() if 'start_ns' in change['target'] and 'end_ns' in change['target']}
            findings.append(Candidate('scenario-difference', len(cases), None,sum(c['min_delta_ns'] for c in cases.values()),
                f'<li data-conclusion-kind="scenario-difference">'
                f'<strong>主线程{state_labels[metric]}增加（<code>{escape(name)}</code>）</strong>。'
                f'同阶段对照涉及 {len(cases)} 个目标丢帧样本。{callback}{spread}'
                f'代表样本目标 {target_ms:.2f} ms，基线 {baseline_ms:.2f} ms，至少多 {delta_ms:.2f} ms。</li>',
                role='slice', frames=frozenset(cases), metric=metric, windows=windows, label=name,
                impact_by_frame={frame:change['min_delta_ns'] for frame, change in cases.items()},
                table=(f'主线程{state_labels[metric]}增加（{name}）',
                       f'{len(cases)} 帧\n代表样本 {target_ms:.2f} ms',
                       f'代表样本 {baseline_ms:.2f} ms',
                       '每帧至少多 '+_range_ms(c['min_delta_ns'] for c in cases.values()))))
        for title, sides in target_locks:
            stats = []
            measured = {side:[ns for ns in frames.values() if ns>=_SUMMARY_LOCK_WAIT_NS]
                        for side, frames in sides.items()}
            for side, label in (('target','目标'),('baseline','基线')):
                samples = measured.get(side)
                if samples is None:continue
                if not samples:
                    stats.append(f'{label}样本均低于 1 ms')
                    continue
                lo, hi = min(samples)/1e6, max(samples)/1e6
                duration = f'{hi:.2f} ms' if lo==hi else f'{lo:.2f}–{hi:.2f} ms/帧'
                stats.append(f'{label} {len(samples)} 帧，独占等待 {duration}')
            strongest = sides['target'].most_common(2)
            before = before_draw[title].most_common(1)
            if before and before[0][1]>=_SUMMARY_LOCK_WAIT_NS:
                frame = before[0][0]
                if frame not in {identity for identity, _ in strongest}:
                    strongest[1:] = [(frame, sides['target'][frame])]
            examples = [(lock_frames[frame], ns, before_draw[title][frame])
                        for frame, ns in strongest if ns>=_SUMMARY_LOCK_WAIT_NS]
            labels = []
            for row, ns, before_ns in examples:
                elapsed = row['trace'].get('on_vsync_to_frame_ns')
                before_scope = before_ns>=_SUMMARY_LOCK_WAIT_NS and elapsed is not None
                owners = Counter()
                locations = defaultdict(Counter)
                for wait in waits_by_frame[row['observation_id']]:
                    if wait['title'].partition('（')[0]!=title or (before_scope and wait['phase']!='after_on_vsync'):
                        continue
                    key = wait.get('owner_name'), wait.get('owner_tid')
                    owners[key] += wait['exclusive_sleep_ns']
                    position = wait.get('owner_location')
                    if position:
                        locations[key]['持锁位置', position] += wait['exclusive_sleep_ns']
                    elif wait.get('waiting_location'):
                        locations[key]['等待位置', wait['waiting_location']] += wait['exclusive_sleep_ns']
                key, owner_ns = owners.most_common(1)[0]
                owner_name = key[0]
                owner = f'持锁线程 {escape(owner_name)}' if owner_name else ''
                position = locations[key].most_common(1)
                location = ''
                if position:
                    (role, site), _ = position[0]
                    source = re.search(r'\(([^()]+:[1-9]\d*)\)$', site)
                    location = f'（{role} <code>{escape(source[1] if source else site)}</code>）'
                if owner:
                    wait_text = f'等待{owner} {owner_ns/1e6:.2f} ms{location}'
                elif location:
                    wait_text = f'等锁 {owner_ns/1e6:.2f} ms{location}'
                else:
                    wait_text = f'{owner_ns/1e6:.2f} ms 的锁等待，持锁方名称和源码位置待确认'
                if before_scope:
                    labels.append(f'收到回调后 {elapsed/1e6:.2f} ms 才开始绘帧，其中{wait_text}')
                elif ns!=owner_ns:
                    labels.append(f'累计等锁 {ns/1e6:.2f} ms，其中{wait_text}')
                else:
                    labels.append(wait_text)
            baseline_samples = measured.get('baseline')
            findings.append(Candidate('root-increase', len(measured['target']),
                             len(baseline_samples) if baseline_samples is not None else None,
                             sum(measured['target'])-sum(baseline_samples) if baseline_samples is not None else None,
                             f'<li data-conclusion-kind="root-increase"><strong>{escape(title)}</strong>。目标 {"，另一个样本 ".join(labels)}。'
                             f'{"，".join(stats)}。</li>', role='lock',
                             frames=frozenset(frame for frame, ns in sides['target'].items()
                                              if ns>=_SUMMARY_LOCK_WAIT_NS),
                             metric='art_runtime_lock' if title.startswith('ART ') else 'monitor_wait',
                             example=f'{escape(title)}代表样本{labels[0]}。',
                             table=(title, f'{len(measured["target"])} 帧\n{_range_ms(measured["target"])}',
                                    f'{len(baseline_samples)} 帧\n{_range_ms(baseline_samples)}'
                                    if baseline_samples else '无达标样本' if baseline_samples==[] else '待核实',
                                    '—')))
        grouped_crossings = defaultdict(list)
        for cross in crossings:
            fact = cross['target']
            grouped_crossings[fact['detector'], fact['unit'], fact['threshold'],
                              cross['adjacent_count_crossing']].append(cross)
        for (detector, unit, threshold, adjacent), pairs in grouped_crossings.items():
            def magnitude(value):
                return f'{value/1e6:g}' if unit == 'ns' else f'{value:g}'
            target_values = [cross['target']['value'] for cross in pairs]
            baseline_values = [cross['baseline']['value'] for cross in pairs]
            values = ['–'.join(magnitude(value) for value in sorted({min(items), max(items)}))
                      for items in (baseline_values, target_values)]
            label = '临界帧跨线' if adjacent else '判定阈值跨线'
            metric = ('雷达上报值' if unit == 'count' else
                      '雷达报告跳过时长' if detector == 'harmony_radar' else '帧时长')
            suffix = '' if unit == 'count' else ' ms'
            findings.append(Candidate('threshold-crossing', len(pairs), 0, None,
                f'<li data-conclusion-kind="threshold-crossing"><strong>{label}</strong>，'
                f'{len(pairs)} 帧。{metric}由基线 {values[0]}{suffix} 升到目标 {values[1]}{suffix}。</li>',
                table=(label, f'{len(pairs)} 帧\n{values[1]}{suffix}', f'{values[0]}{suffix}', '由正常转为丢帧')))
        if transitions and not crossings and packet is None:
            lo, hi = min(transitions.values()), max(transitions.values())
            delta_text = f'{lo:+.2f}' if lo == hi else f'{lo:+.2f} 至 {hi:+.2f}'
            findings.append(Candidate('threshold-crossing', len(transitions),0,None,
                             f'<li data-conclusion-kind="threshold-crossing">{len(transitions)} 个严格匹配样本由基线正常帧变为目标丢帧，'
                             f'帧时长变化 {delta_text} ms。距判定阈值尚未核实。</li>'))
        if different_coverage or (no_shared and has_case_comparison):
            shared_delta = coverage.get('comparable_frame_count_delta')
            common = (f'共有执行丢帧差 {shared_delta:+d} 帧。' if shared_executions and shared_delta is not None
                      else '没有同执行对照。' if no_shared else '同执行差值不可用。')
            coverage_note = (f'仅目标执行涉及 {target_only} 帧丢帧，仅基线执行涉及 {baseline_only} 帧。'
                             if 'target_only_frames' in coverage else '')
            missing_baseline = list(dict.fromkeys(
                row['execution_label'] for row in coverage.get('executions', ())
                if row['category']=='target_only' and row['execution_label']!='未提供'))
            if missing_baseline:
                ids = '、'.join(f'<code>{escape(identity)}</code>' for identity in missing_baseline)
                impact = f'，涉及目标 {target_only} 帧丢帧' if 'target_only_frames' in coverage else ''
                coverage_note = f'基线缺少可对比的 {len(missing_baseline)} 次用例执行（{ids}）{impact}。'
                if baseline_only:
                    coverage_note += f'仅基线执行涉及 {baseline_only} 帧丢帧。'
            findings.append(Candidate('execution-variation', target_only, baseline_only, None,
                '<li data-conclusion-kind="execution-variation"><strong>测试条件存在差异</strong>。'
                f'{coverage_note}{common}</li>'))
        if test_note:
            findings.append(Candidate('execution-variation', 0, None, None,
                '<li data-conclusion-kind="execution-variation"><strong>共有执行的丢帧差异检验</strong>。'
                f'{test_note}</li>'))
        if compare_versions:
            if not has_root_increases:
                missing_root_facts = any((group['statistics'].get('baseline_comparison') or {}).get(
                    'root_facts_complete') is False for group in preanalysis_statistics)
                root_note = ('基线根因记录不完整，发生次数变化待核对。' if missing_root_facts
                             else '当前记录暂无可核对的同类根因增量。')
                findings.append(Candidate('root-increase', 0, None, None,
                    '<li data-conclusion-kind="root-increase"><strong>同类根因增量</strong>。'
                    +root_note+'</li>', role='status'))
            if shared_executions:
                findings.append(Candidate('scenario-difference', 0, None, None,
                    '<li data-conclusion-kind="scenario-difference"><strong>对应场景的差异根因</strong>。'
                    '暂无能单独列出的场景差异。</li>', role='status'))
            strict = 0 if no_shared else (packet or {}).get('strict_normal_pair_count', 0)
            if strict and not crossings:
                findings.append(Candidate('threshold-crossing', 0, None, None,
                    '<li data-conclusion-kind="threshold-crossing"><strong>临界帧跨线</strong>。'
                    f'{strict} 对正常帧与丢帧已有严格匹配，双侧同口径的判定值未能核实。</li>', role='status'))
            investigated = [row for row in (packet or {}).get('frames', ())
                            if row['side']=='target' and row.get('trace')]
            stages = {key:Counter() for key in _CHECK_LABELS}
            for row in investigated:
                for key, counter in stages.items():
                    counter[row['trace'].get('checks', {}).get(key, 'not_queried')] += row['count']
            missing = [_CHECK_LABELS[key]
                       for key, counts in stages.items() if counts['missing'] or counts['partial']]
            remaining = [_CHECK_LABELS[key] for key, counts in stages.items() if counts['not_queried']]
            if missing:
                observed = sum(row['count'] for row in investigated
                               if row['trace'].get('checks', {}).get('application_vsync_callback')=='observed'
                               and any(edge.get('waker_name') for edge in row['trace'].get('investigation_checks', {})
                                       .get('upstream_wait_cause', {}).get('edges', ())))
                unknown_note = (f'{observed} 帧查到了应用侧 VSync 回调和结束等待的唤醒线程。' if observed else '')
                unknown_note += 'Trace 信息不足，仍无法核实'+'、'.join(missing).replace('上游等待来源', '等待起因')+'。'
                if remaining:
                    unknown_note += '另有样本尚未核查'+'、'.join(remaining)+'。'
            elif remaining:
                unknown_note = '尚未核查'+'、'.join(remaining)+'。'
            elif packet is None:
                unknown_note = '暂无补查回执，尚未核实的原因待确认。'
            elif any(row['status']!='reused_verified' for row in packet['frames']):
                unknown_note = '部分丢帧缺少可用的 Trace 回执或双侧归因证据。'
            else:
                unknown_note = '当前回执未列出需要继续核查的样本。'
            findings.append(Candidate('unresolved', 0, None, None,
                '<li data-conclusion-kind="unresolved"><strong>原因待确认</strong>。'+unknown_note+'</li>',
                role='status'))
        top_findings, _ = select_conclusions(findings)
        out.append('<ol>')
        out.extend(item.html for item in top_findings if item.role != 'status')
        out.append(_AGENT_CONCLUSIONS)
        out.extend(item.html for item in top_findings if item.role == 'status')
        out.append('</ol>')
        if incomplete_comparison:
            out.append('<p>基线根因记录不完整，记录数差只用于核对样本。</p>')
    else:
        out.append('<p>现有证据还无法确认这组丢帧的具体原因。</p>')
    out.append('</section>')
    summary = ''.join(out)
    table_rows = []
    for item in top_findings:
        if item.table is None:
            continue
        title, *measures = item.table
        cells = ''.join(f'<td class="root-cause-impact">{"<br>".join(escape(value).splitlines())}</td>'
                        for value in measures)
        table_rows.append(f'<tr><th scope="row" class="root-cause-title">{escape(title)}</th>{cells}'
                          '<td><details class="root-cause-frames"><summary>查看证据</summary>'
                          f'<ul>{item.html}</ul></details></td></tr>')
    out = []
    if table_rows:
        columns = ''.join(f'<col style="width:{width}%">' for width in (29,17,15,16,23))
        headers = ''.join(f'<th scope="col">{label}</th>' for label in
                          ('差异根因','目标影响','基线参照','差异','证据'))
        out.append('<details class="root-statistics-section"><summary><h3 style="display:inline">差异统计</h3></summary>'
                   '<div class="root-cause-table-wrap">'
                   f'<table class="root-cause-table"><colgroup>{columns}</colgroup>'
                   f'<thead><tr>{headers}</tr></thead><tbody>{"".join(table_rows)}</tbody></table></div></details>')
    return summary, ''.join(out)


def render(packet):
    return ''.join(render_sections(packet))


def revise_summary(summary, frames):
    """Reuse the agent's stated conclusions without deriving new impact from prose."""
    conclusions = {}
    for frame in frames:
        answer = (frame.get('answer_markdown') or '').strip()
        if frame.get('status') not in ('succeeded', 'partial') or not answer:
            continue
        section = re.search(r'^#{2,6}[ \t]+(?:主要)?结论[ \t]*[：:]?[ \t]*\n(.*?)(?=^#{2,6}[ \t]|\Z)',
                            answer, flags=re.M | re.S)
        if section:
            lines = re.split(r'^\s*(?:[-*+] |\d+[.)] )', section[1], flags=re.M)
        else:
            # Older saved answers put their main finding before the evidence.
            paragraphs = re.split(r'\n\s*\n', answer)
            lines = [next((paragraph for paragraph in paragraphs if not paragraph.startswith('#')), '')]
        for line in lines:
            text = ' '.join(line.replace('**', '').replace('`', '').replace('预分析', '已有记录').split())
            if text:
                conclusions[text] = None
    if not conclusions:
        return summary
    items = ''.join(f'<li>{escape(text)}</li>' for text in conclusions)
    if _AGENT_CONCLUSIONS in summary:
        return summary.replace(_AGENT_CONCLUSIONS, items, 1)
    return summary.removesuffix('</section>') + '<ol>' + items + '</ol></section>'
