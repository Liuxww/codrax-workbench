"""Validate operation comparison scope before any report investigation."""
from collections import defaultdict
from copy import copy

from .local_tools import _source_matches
from .summary_sources import map_summary_queries
from .summary_trace_intervals import _bounds, _operation_bounds, _source_bounds


_SIDES = ('target', 'baseline')
# Initial triage thresholds, checked against the 100 vs 105 guest replay.
_DURATION_DIFFERENCE_NS = 2_000_000_000
_DURATION_DIFFERENCE_PERCENT = 25


def review_execution_flow(plan, align_events=None, *, source_summaries=(), catalog_status=None,
                          high_level_behavior=False, source_inputs=None):
    operation = plan.operation
    case = operation['test_scene_name']
    summaries = {source['source_id']: source for source in source_summaries}
    sources = {sid: dict(source, **summaries.get(sid, {})) for sid, source in plan.sources.items()
               if source.get('test_case_name') in (None, case)}
    catalog = defaultdict(list)
    for scope in plan.operation_scopes:
        if scope.get('test_case_name') == case and scope.get('test_case_execution_id'):
            catalog[str(scope['test_case_execution_id']), scope['side']].append(scope)
    runs = defaultdict(lambda: defaultdict(list))
    catalog_directories = {(row['side'], row['data_directory']) for row in (catalog_status or {}).get('sources', ())
                           if row['status'] == 'succeeded'}
    catalog_complete = {side: (any(row_side == side for row_side, _ in catalog_directories)
                               and any(row_side == side for _, row_side in catalog))
                        for side in _SIDES}
    scopes_by_source = {}
    for sid, source in sources.items():
        side = source.get('side')
        if side not in _SIDES:
            continue
        if not source.get('test_case_execution_id') or source.get('test_case_name') != case:
            catalog_complete[side] = False
            continue
        execution = str(source['test_case_execution_id'])
        runs[execution][side].append(sid)
        identity = dict(test_case_name=case, test_case_execution_id=execution)
        scopes_by_source[sid] = [scope for scope in catalog[execution, side]
                                 if _source_matches(scope, source, identity=identity)]
        if not scopes_by_source[sid] or (side, source.get('data_directory')) not in catalog_directories:
            catalog_complete[side] = False
    for execution, _ in catalog:
        runs[execution]

    rows = defaultdict(list)
    for row in plan.rows.values():
        rows[row['source_id']].append(row)
    startup = defaultdict(list)
    for record in (operation.get('startup_state_comparison') or {}).get('executions', ()):
        startup[record['source_id']].append(record)

    def frame_counts(ids, ranges=None):
        frames = {}
        for sid in ids:
            source = sources[sid]
            capture = (source.get('sha256') or sid, source.get('archive_member'))
            for row in rows[sid]:
                start, end = row['start_ns'], row['end_ns']
                if row.get('metric_kind') != 'jank' or (ranges is not None and
                        not any(lo <= start < end <= hi for lo, hi in ranges.get(sid, ()))):
                    continue
                key = (capture, row.get('thread_id'), start, end)
                frames.setdefault(key, row)
        return (sum(row.get('count', 1) for row in frames.values()),
                [row['observation_id'] for row in frames.values()])

    def counts_between(ranges):
        return {side: frame_counts((sid for sid in ranges if sources[sid]['side'] == side), ranges)[0]
                for side in _SIDES}

    decisions, windows, stages = [], {}, []
    used = set()
    pending = []
    name = operation['atom_scene_operation']
    app = operation.get('app_name')
    for execution, sides in runs.items():
        target, baseline = sides['target'], sides['baseline']
        ids = target + baseline
        records = {side: [scope for scope in catalog[execution, side] if
                          scope['operation_name'] == name and
                          (scope.get('application_name') or scope.get('application')) in (None, app)]
                   for side in _SIDES}
        present = {side: bool(records[side] or any(rows[sid] or startup[sid] for sid in sides[side]))
                   for side in _SIDES}
        if not any(present.values()):
            continue
        used.update(ids)
        observed = {side: frame_counts(sides[side]) for side in _SIDES}
        decision = dict(execution_id=execution, counts={side: observed[side][0] for side in _SIDES},
                        frame_refs={side: observed[side][1] for side in _SIDES}, status='unverified',
                        source_ids={side: list(sides[side]) for side in _SIDES},
                        operation_records=records, coverage_gaps={})
        decisions.append(decision)
        operation_bounds, capture_bounds, boundaries, durations, selected = {}, {}, {}, {}, {}
        repeated = False
        selected_indexes = {}
        for side in _SIDES:
            gaps = {}
            candidates = {}
            declared_windows = {(scope['start_us'], scope['end_us'], scope.get('time_domain', 'trace'))
                                for scope in records[side]}
            repeated |= len(declared_windows) > 1
            for sid in sides[side]:
                source = sources[sid]
                declared = [scope for scope in records[side] if scope in scopes_by_source[sid]]
                spans = defaultdict(set)
                for scope in declared:
                    start, end = (int(value) * 1000 if value == int(value) else round(value * 1000)
                                  for value in (scope['start_us'], scope['end_us']))
                    span = (start, end, scope.get('time_domain', 'trace'), scope.get('operation_window_basis'))
                    spans[span].add(scope.get('operation_index'))
                clock = source.get('clock_alignment') or {}
                if len(spans) > 1:
                    try:
                        first, last = _source_bounds(source)
                    except ValueError:
                        gaps[sid] = 'ambiguous_operation_window'
                        continue
                    # Preserve every candidate whose clock is unknown or whose
                    # possible extent intersects this capture.
                    for span in tuple(spans):
                        start, end, domain, _ = span
                        if domain == 'unix' and clock.get('status') == 'aligned':
                            offset = clock['offset_ns']
                            uncertainty = clock['uncertainty_ns']
                        elif domain in ('trace', 'absolute'):
                            offset = uncertainty = 0
                        else:
                            continue
                        if end - offset + uncertainty <= first or last <= start - offset - uncertainty:
                            del spans[span]
                    if len(spans) != 1:
                        gaps[sid] = 'ambiguous_operation_window' if spans else 'operation_outside_trace'
                        continue
                duration = None
                try:
                    if spans:
                        (start, end, domain, window_basis), indexes = next(iter(spans.items()))
                        duration = end - start
                        uncertainty = 0
                        if domain == 'unix':
                            if clock.get('status') != 'aligned':
                                gaps[sid] = 'operation_clock_unbound'
                                continue
                            start -= clock['offset_ns']
                            end -= clock['offset_ns']
                            uncertainty = clock['uncertainty_ns']
                        start, end = _bounds(start, end, 'saved operation')
                        selected_indexes[sid] = indexes
                    else:
                        annotated = {_operation_bounds(plan, row, source) for row in rows[sid]
                                     if (row.get('scope') or {}).get('operation_start_us') is not None}
                        annotated.discard(None)
                        if len(annotated) != 1:
                            gaps[sid] = ('ambiguous_operation_window' if annotated
                                         else 'operation_window_unavailable')
                            continue
                        start, end = next(iter(annotated))
                        uncertainty = 0
                except ValueError:
                    gaps[sid] = 'operation_window_unavailable'
                    continue
                operation_bounds[sid] = (start, end)
                try:
                    if source.get('error') or source.get('status') in ('failed', 'unavailable'):
                        raise ValueError('Trace unavailable')
                    first, last = _source_bounds(source)
                except ValueError:
                    gaps[sid] = 'trace_coverage_unavailable'
                    continue
                lo, hi = max(first, start), min(last, end - uncertainty)
                if lo >= hi:
                    gaps[sid] = 'operation_outside_trace'
                    continue
                capture_bounds[sid] = (lo, hi)
                if (source.get('trace_integrity') or {}).get('status') == 'loss_observed':
                    gaps[sid] = 'trace_loss_observed'
                elif first > start - uncertainty or last < end:
                    gaps[sid] = 'operation_trace_truncated'
                elif duration is not None:
                    durations[sid] = (duration, 'unix' if domain == 'unix' else 'trace', window_basis)
                basis = (window_basis or 'operation_list') if duration is not None else 'saved_frame_scope'
                boundary_gap = gaps.get(sid)
                if boundary_gap is None:
                    if duration is None or basis == 'capture_envelope':
                        boundary_gap = 'operation_list_boundary_unavailable'
                    elif domain not in ('trace', 'absolute', 'unix'):
                        boundary_gap = 'operation_clock_unbound'
                    elif uncertainty:
                        boundary_gap = 'operation_clock_uncertain'
                boundaries[sid] = dict(status='unverified' if boundary_gap else 'verified',
                                       start_ns=start, end_ns=end, basis=basis,
                                       time_domain=domain if duration is not None else None,
                                       observed_start_ns=lo, observed_end_ns=hi,
                                       clock_alignment=clock if duration is not None and domain=='unix' else None,
                                       reason=boundary_gap)
                capture = (source.get('sha256') or sid, source.get('archive_member'), start, end)
                previous = candidates.get(capture)
                if previous is None or (previous in gaps and sid not in gaps):
                    candidates[capture] = sid
            viable = list(candidates.values())
            complete = [sid for sid in viable if sid not in gaps]
            viable = complete or viable
            if len(declared_windows) > 1 and len(candidates) > 1:
                gaps['operation'] = 'ambiguous_operation_window'
            if len(viable) == 1 and 'ambiguous_operation_window' not in gaps.values():
                selected[side] = viable[0]
                if len(declared_windows) > 1:
                    gaps['operation'] = 'other_operation_windows_uncovered'
            if len(viable) > 1:
                gaps['operation'] = 'ambiguous_capture'
            if not sides[side] and present[side]:
                gaps['operation'] = 'trace_missing'
            if gaps:
                decision['coverage_gaps'][side] = gaps
        decision.update(operation_windows=operation_bounds, observed_windows=capture_bounds,
                        operation_boundaries=boundaries)
        if not all(present.values()):
            missing = 'baseline' if present['target'] else 'target'
            if all(catalog_complete.values()):
                # This is the coverage of the current operation. Other steps in
                # the same execution do not supply its missing operation record.
                decision.update(missing_side=missing, status='different', reason='missing_execution')
            elif not sides[missing] and not catalog[execution, missing]:
                decision.update(missing_side=missing, reason='execution_coverage_unverified')
            else:
                decision.update(missing_side=missing, reason='operation_window_unavailable')
            continue
        if len(selected) != 2:
            decision['reason'] = 'operation_trace_coverage'
            continue
        a, b = selected['target'], selected['baseline']
        if repeated:
            indexes = selected_indexes.get(a)
            if not indexes or len(indexes) != 1 or None in indexes or indexes != selected_indexes.get(b):
                decision['reason'] = 'operation_occurrence_unmatched'
                continue
        decision['paired_sources'] = selected
        if sources[a].get('sha256') and (sources[a]['sha256'], sources[a].get('archive_member')) == (
                sources[b].get('sha256'), sources[b].get('archive_member')):
            decision['reason'] = 'identical_capture'
            continue
        if a in durations and b in durations:
            target_ns, target_basis, target_window_basis = durations[a]
            baseline_ns, baseline_basis, baseline_window_basis = durations[b]
            if (target_basis, target_window_basis) == (baseline_basis, baseline_window_basis):
                delta = target_ns - baseline_ns
                suspected = (abs(delta) >= _DURATION_DIFFERENCE_NS and
                             abs(delta) * 100 >= baseline_ns * _DURATION_DIFFERENCE_PERCENT)
                decision['duration_comparison'] = dict(target_ns=target_ns, baseline_ns=baseline_ns,
                    delta_ns=delta, suspected=suspected, basis=target_basis)
            else:
                decision['duration_comparison_gap'] = 'operation_timing_basis_mismatch'
        pending.append((decision, a, b, repeated))

    # Give the existing event query the verified range from each operation's
    # own start, checking suspected differences before other shared executions.
    pending.sort(key=lambda item: not item[0].get('duration_comparison', {}).get('suspected', False))
    alignments = []
    for decision, a, b, repeated in pending:
        execution = decision['execution_id']
        initial = []
        for sid in (a, b):
            # The saved startup shortcut is keyed to the execution, not the
            # selected occurrence. Let the bounded event query handle repeats.
            valid = [item for item in startup[sid] if not repeated and item.get('state') in ('cold','hot')
                     and item.get('side') == sources[sid]['side']
                     and str((item.get('scope') or {}).get('test_case_execution_id')) == execution]
            states = {record['state'] for record in valid}
            initial.append(valid[0] if len(states) == 1 else None)
        if all(initial) and initial[0]['state'] != initial[1]['state']:
            decision['startup'] = initial
            if not high_level_behavior and not decision.get('duration_comparison', {}).get('suspected'):
                decision.update(status='different', reason='startup_state')
                continue
        if align_events is None:
            decision['reason'] = 'operation_events_unchecked'
            continue
        alignments.append((decision, a, b))

    def read_alignment(item):
        decision, a, b = item
        capture_bounds = {sid: decision['observed_windows'][sid] for sid in (a, b)}
        comparison = (align_events(a, b, capture_bounds, operation_boundaries=decision['operation_boundaries'])
                      if high_level_behavior else align_events(a, b, capture_bounds))
        return decision, a, b, capture_bounds, comparison

    for decision, a, b, capture_bounds, comparison in map_summary_queries(source_inputs, read_alignment, alignments):
        execution = decision['execution_id']
        operation_bounds = {sid: decision['operation_windows'][sid] for sid in (a, b)}
        if comparison is None:
            decision['reason'] = 'operation_trace_coverage'
            continue
        if comparison.get('schema') == 'operation-event-alignment-gap/1':
            sid = comparison['source_id']
            decision['reason'] = comparison['reason']
            decision['coverage_gaps'].setdefault(sources[sid]['side'], {})[sid] = comparison['reason']
            continue
        if comparison.get('schema') == 'native-operation-behavior-comparison/1':
            decision['behavior'] = comparison
            decision['event_scope_complete'] = capture_bounds == operation_bounds
            lost_trace = (any('trace_loss_observed' in gaps.values()
                              for gaps in decision['coverage_gaps'].values())
                          or any((capture['trace_integrity'] or {}).get('status') == 'loss_observed'
                                 for capture in comparison['captures']))
            compatible = []
            for index, segment in enumerate(comparison['segments'] if not lost_trace else ()):
                bounds = {a: segment['target'], b: segment['baseline']}
                compatible.append(dict(segment, execution_id=execution, index=index, windows=bounds,
                                       counts=counts_between({sid: [span] for sid, span in bounds.items()})))
            if compatible:
                spans = {sid: [segment['windows'][sid] for segment in compatible] for sid in (a, b)}
                windows.update(spans)
                stages.extend(compatible)
                decision.update(status='comparable', stages=compatible, complete=False,
                                comparable_counts=counts_between(spans))
            elif comparison['application_difference']:
                decision.update(status='different', reason='actual_application_difference')
            elif comparison.get('application_scope', {}).get('status') in ('unverified', 'different_identity'):
                decision['reason'] = 'operation_application_unverified'
            else:
                decision['reason'] = 'aligned_stage_unavailable'
            matched = comparison['matched_events']
            if len(matched) != 1 or lost_trace:
                continue
        else:
            decision.update(event_differences=comparison['event_differences'],
                            application_observed=comparison['application_observed'],
                            event_scope_complete=capture_bounds == operation_bounds)
            matched = comparison['matched_events']
        if matched:
            references = []
            for position, anchor in (('before', matched[0]), ('after', matched[-1])):
                at = {a: anchor['target']['timestamp_ns'], b: anchor['baseline']['timestamp_ns']}
                if position == 'before':
                    duration = min(at[sid] - capture_bounds[sid][0] for sid in at)
                    ranges = {sid: (stamp - duration, stamp) for sid, stamp in at.items()}
                else:
                    duration = min(capture_bounds[sid][1] - at[sid] for sid in at)
                    ranges = {sid: (stamp, stamp + duration) for sid, stamp in at.items()}
                if duration > 0:
                    references.append(dict(position=position, anchor=anchor, duration_ns=duration,
                                           windows=ranges, counts=counts_between({sid: [span] for sid, span in ranges.items()})))
            decision['event_relative_counts'] = references
        if 'behavior' in decision:
            continue
        anchors = comparison['anchors']
        if len(anchors) < 2:
            decision['reason'] = 'aligned_stage_unavailable'
            continue
        admitted = {sid: (anchors[0][side]['timestamp_ns'], anchors[-1][side]['timestamp_ns'])
                    for side, sid in (('target', a), ('baseline', b))}
        windows.update(admitted)
        decision.update(status='comparable', windows=admitted, aligned_events=anchors,
                        complete=admitted == operation_bounds,
                        comparable_counts=counts_between({sid: [span] for sid, span in admitted.items()}))
    unresolved = [(sid, row) for sid in rows if sid not in used for row in rows[sid]
                  if row.get('metric_kind') == 'jank']
    if unresolved:
        decisions.append(dict(execution_id=None, status='unverified', reason='execution_identity_unavailable',
                              counts={side: sum(row.get('count', 1) for _, row in unresolved if row['side'] == side)
                                      for side in ('target', 'baseline')}))
    result = dict(executions=decisions, windows=windows, catalog_coverage=catalog_complete)
    if high_level_behavior:
        result.update(basis='operation_behavior/1', stages=stages)
    return result


def limit_to_comparable_flow(plan, flow):
    """Project a report-only plan onto the confirmed Trace ranges."""
    scoped = copy(plan)
    scoped.admitted_stages = flow.get('stages')
    scoped.application_review_threads = {}
    for execution in flow.get('executions', ()):
        behavior = execution.get('behavior') or {}
        scope = behavior.get('application_scope') or {}
        if scope.get('status')!='confirmed':
            continue
        for capture in behavior['captures']:
            main = scope[capture['side']]['main_thread']
            scoped.application_review_threads[capture['source_id']] = main['thread_id']
    modern = scoped.admitted_stages is not None
    scoped.admitted_ranges = flow['windows']
    scoped.sources = {sid: plan.sources[sid] for sid in scoped.admitted_ranges}
    scoped.operation_scopes = [
        dict(source_id=sid, side=source['side'], test_case_name=source['test_case_name'],
             test_case_execution_id=source['test_case_execution_id'], time_domain='trace',
             operation_name=plan.operation['atom_scene_operation'],
             start_us=start/1000, end_us=end/1000)
        for sid,source in scoped.sources.items()
        for start,end in (scoped.admitted_ranges[sid] if modern else [scoped.admitted_ranges[sid]])]
    scoped.rows = {}
    stages_by_row = {}
    stages_by_source = defaultdict(list)
    for stage in scoped.admitted_stages or ():
        for sid, span in stage['windows'].items():
            stages_by_source[sid].append((span, (stage['execution_id'], stage['index'])))
    for identity, row in plan.rows.items():
        sid = row['source_id']
        if sid not in scoped.admitted_ranges:
            continue
        for span, stage_id in (stages_by_source[sid] if modern else [(scoped.admitted_ranges[sid], None)]):
            if span[0] <= row['start_ns'] < row['end_ns'] <= span[1]:
                scoped.rows[identity] = row
                stages_by_row[identity] = stage_id
                break
    scoped.targets = [identity for identity in plan.targets if identity in scoped.rows]
    scoped.candidates = {identity: candidate for identity, candidate in plan.candidates.items()
                         if identity in scoped.rows and candidate in scoped.rows
                         and stages_by_row[identity] == stages_by_row[candidate]
                         and scoped.sources[scoped.rows[identity]['source_id']]['test_case_execution_id']
                         == scoped.sources[scoped.rows[candidate]['source_id']]['test_case_execution_id']}
    scoped.reviews = {identity: review for identity, review in plan.reviews.items()
                      if identity in scoped.candidates}
    for identity in scoped.targets:
        if identity not in scoped.candidates:
            scoped.rows[identity] = dict(scoped.rows[identity], baseline=None, difference_results=[])
            if modern:
                scoped.reviews[identity] = dict(plan.reviews.get(identity, {}), candidate_observation_id=None,
                                                decision='reject')
    counts = {side: sum(row.get('count', 1) for row in scoped.rows.values()
                        if row['side'] == side and row.get('metric_kind') == 'jank')
              for side in ('target', 'baseline')}
    scoped.operation = dict(plan.operation, target_count=counts['target'], baseline_count=counts['baseline'],
                            frame_count_delta=counts['target']-counts['baseline'])
    return scoped
