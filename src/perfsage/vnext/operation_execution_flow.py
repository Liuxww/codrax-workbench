"""Validate operation comparison scope before any report investigation."""
from collections import defaultdict
from copy import copy
from functools import cache

from .local_tools import _directory, _source_matches
from .summary_sources import map_summary_queries
from .summary_trace_intervals import PADDING_NS, SCHEMA, _bounds, _operation_bounds, _source_bounds, _window


_SIDES = ('target', 'baseline')
# Initial triage thresholds, checked against the 100 vs 105 guest replay.
_DURATION_DIFFERENCE_NS = 2_000_000_000
_DURATION_DIFFERENCE_PERCENT = 25


def _same_capture(target, baseline):
    return (bool(target.get('sha256')) and target['sha256'] == baseline.get('sha256')
            and target.get('archive_member') == baseline.get('archive_member'))


def _pair_has_trace_loss(execution, target, baseline):
    gaps = execution.get('coverage_gaps', {})
    return (execution.get('reason') == 'trace_loss_observed'
            or gaps.get('target', {}).get(target) == 'trace_loss_observed'
            or gaps.get('baseline', {}).get(baseline) == 'trace_loss_observed'
            or any((capture.get('trace_integrity') or {}).get('status') == 'loss_observed'
                   for capture in (execution.get('behavior') or {}).get('captures', ())))


def _ordered_operation_windows(records):
    windows = defaultdict(list)
    for scope in records:
        if scope.get('operation_window_basis') == 'stepinfo_unbound':
            return []
        windows[scope.get('time_domain', 'trace'), scope['start_us'], scope['end_us']].append(scope)
    keys = sorted(windows)
    if len({domain for domain, _, _ in keys}) > 1 or any(
            end > start for (_, _, end), (_, start, _) in zip(keys, keys[1:])):
        return []
    return [windows[key] for key in keys]


def _fragment_queries(decision, selected):
    """Choose bounded per-file searches; relative offset only limits the query."""
    coverage = decision['fragment_coverage']
    by_side = {}
    for side in _SIDES:
        if side in coverage:
            by_side[side] = coverage[side]['sources']
        elif side in selected:
            sid = selected[side]
            start = decision['operation_windows'][sid][0]
            lo, hi = decision['observed_windows'][sid]
            by_side[side] = {sid: (lo-start, hi-start)}
        else:
            return
    cuts = sorted({point for spans in by_side.values() for span in spans.values() for point in span})
    for start, end in zip(cuts, cuts[1:]):
        owners = [[sid for sid, (lo, hi) in by_side[side].items() if lo <= start < end <= hi] for side in _SIDES]
        if not all(len(side) == 1 for side in owners):
            continue
        a, b = (side[0] for side in owners)
        operation = {sid: decision['operation_windows'][sid] for sid in (a, b)}
        observed, boundaries = {}, {}
        for sid, (begin, _) in operation.items():
            lo, hi = decision['observed_windows'][sid]
            lo, hi = max(lo, begin+start), min(hi, begin+end)
            if lo >= hi:
                break
            observed[sid] = (lo, hi)
            boundary = decision['operation_boundaries'][sid]
            boundaries[sid] = dict(boundary, observed_start_ns=lo, observed_end_ns=hi)
            if observed[sid] != operation[sid]:
                boundaries[sid].update(status='unverified', reason='operation_trace_truncated')
        if len(observed) == 2:
            yield dict(execution_id=decision['execution_id'], status='unverified', operation_windows=operation,
                       observed_windows=observed, operation_boundaries=boundaries, coverage_gaps={},
                       paired_sources={'target': a, 'baseline': b},
                       **({'occurrence': decision['occurrence']} if 'occurrence' in decision else {})), a, b


def apply_application_review(executions, review):
    for mismatch in review['executions']:
        item = executions[mismatch['execution_index']]
        note = dict(mismatch, application=review['application'], cue=review['cue'])
        if (index := mismatch['gap_index']) is None:
            if first := item.get('application_mismatch'):
                item.setdefault('application_mismatches',[first]).append(note)
            item.update(status='unverified', reason='application_mismatch', complete=False,
                        application_mismatch=first or note)
            for key in ('stages', 'windows', 'comparable_counts', 'reference_windows',
                        'event_relative_counts', 'aligned_events', 'fragment_reference_ranges'):
                item.pop(key, None)
            continue
        gap = item['behavior']['event_differences'][index]
        windows = {}
        for side, source in item.get('paired_sources', {}).items():
            first, last = item['observed_windows'][source]
            start = gap.get('previous', {}).get(side, {}).get('timestamp_ns', first)
            end = gap.get('next', {}).get(side, {}).get('timestamp_ns', last)
            if start < end:
                windows[source] = (start, end)
        gap['application_mismatch'] = dict(note, windows=windows)
        # A full-operation reference could cross this gap. Common stages remain available.
        item.pop('reference_windows', None)
        if 'event_relative_counts' in item:
            item['event_relative_counts'] = [region for region in item['event_relative_counts']
                if not any(source in region['windows'] and lo < region['windows'][source][1]
                           and region['windows'][source][0] < hi for source, (lo, hi) in windows.items())]


class ExecutionCatalog:
    """Source order, aliases and directory coverage for one statistics pass."""
    def __init__(self, sources, source_summaries, catalog_status):
        self.sources = sources
        self.summaries = {s['source_id']: s for s in source_summaries}
        self.directories = {(row['side'], row['data_directory']) for row in (catalog_status or {}).get('sources', ())
                            if row['status'] == 'succeeded'}
        self.by_case = defaultdict(list)
        for sid, source in sources.items():
            self.by_case[source.get('test_case_name')].append(sid)

    def bind(self, case, scopes):
        ids = self.by_case.get(case, ())
        if None in self.by_case:
            # Keep unassigned sources in their original positions for coverage.
            ids = (sid for sid, s in self.sources.items() if s.get('test_case_name') in (None, case))
        sources = {sid: dict(self.sources[sid], **self.summaries.get(sid, {})) for sid in ids}
        return _execution_catalog(case, sources, scopes, self.directories)


def _execution_catalog(case, sources, case_scopes, catalog_directories):
    """Bind frozen sources once per case, independently of operation and frame selection."""
    catalog = defaultdict(list)
    for scope in case_scopes:
        if scope.get('test_case_name') == case and scope.get('test_case_execution_id'):
            catalog[str(scope['test_case_execution_id']), scope['side']].append(scope)
    runs = defaultdict(lambda: {side: [] for side in _SIDES})
    resolve = cache(_directory)
    marker_sources={scope['source_id'] for scope in case_scopes
                    if scope.get('catalog_origin')=='trace_scenarios/1' and scope.get('test_case_name')==case}
    catalog_complete = {side: ((any(row_side == side for row_side, _ in catalog_directories)
                                or any(sid in marker_sources and s.get('side')==side for sid,s in sources.items()))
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
                                 if _source_matches(scope, source, identity=identity, resolve=resolve)]
        if not scopes_by_source[sid] or (sid not in marker_sources and (side, source.get('data_directory')) not in catalog_directories):
            catalog_complete[side] = False
    for execution, _ in catalog:
        runs[execution]
    return sources, dict(catalog), dict(runs), scopes_by_source, catalog_complete, marker_sources


def review_execution_flow(plan, align_events=None, *, source_summaries=(), catalog_status=None, case_catalog=None,
                          high_level_behavior=False, source_inputs=None, collect_captures=None,
                          review_applications=None, plan_capture=None, business_steps=None):
    operation = plan.operation
    case = operation['test_scene_name']
    if case_catalog is None:
        case_catalog = ExecutionCatalog(plan.sources, source_summaries, catalog_status).bind(case, plan.operation_scopes)
    sources, catalog, runs, scopes_by_source, catalog_complete, marker_sources = case_catalog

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
    case_execution_ids = {side: {execution for execution, listed_side in catalog if listed_side == side}
                          for side in _SIDES}
    not_reached = {side: set() for side in _SIDES}
    def operation_instances():
        if business_steps is not None:
            # A native business pair fixes the two captures and the step. A
            # repeated action can occur in a different order on either side.
            for execution, steps in business_steps.items():
                for order, step in enumerate(steps, 1):
                    sides = dict(target=[step['source_id']], baseline=[step['peer_source_id']])
                    records = {side: [scope for scope in scopes_by_source.get(sid, ())
                                      if str(scope['test_case_execution_id']) == execution
                                      and str(scope.get('operation_index')) == str(step['operation_index'])
                                      and scope['operation_name'].rstrip() == name]
                               for side, (sid,) in sides.items()}
                    yield execution, sides, records, order if len(steps) > 1 else None
            return
        for execution, sides in runs.items():
            records = {side: [scope for scope in catalog.get((execution, side), ()) if
                              scope['operation_name'] == name]
                       for side in _SIDES}
            target, baseline = (_ordered_operation_windows(records[side]) for side in _SIDES)
            if len(target) == len(baseline) and len(target) > 1:
                for order, (a, b) in enumerate(zip(target, baseline), 1):
                    yield execution, sides, dict(target=a, baseline=b), order
            else:
                yield execution, sides, records, None

    for execution, sides, records, occurrence in operation_instances():
        present = {side: bool(records[side] or any(rows[sid] or startup[sid] for sid in sides[side]))
                   for side in _SIDES}
        for side in _SIDES:
            if not present[side] and execution in case_execution_ids[side]:
                not_reached[side].add(execution)
        if not any(present.values()):
            continue
        used.update(sides['target'] + sides['baseline'])
        decision = dict(execution_id=execution, status='unverified',
                        source_ids={side: list(sides[side]) for side in _SIDES}, operation_records=records,
                        coverage_gaps={})
        if occurrence is not None:
            decision['occurrence'] = occurrence
        decisions.append(decision)
        operation_bounds, capture_bounds, boundaries, durations, selected = {}, {}, {}, {}, {}
        trace_windows = {}
        duration_by_side, reference_timing = {}, {}
        repeated = False
        selected_indexes = {}
        for side in _SIDES:
            gaps = {}
            candidates = {}
            coverage_fragments = {}
            declared_windows = {(scope['start_us'], scope['end_us'], scope.get('time_domain', 'trace'))
                                for scope in records[side] if scope.get('operation_window_basis') != 'stepinfo_unbound'}
            repeated |= len(declared_windows) > 1
            for sid in sides[side]:
                source = sources[sid]
                declared = [scope for scope in records[side] if scope in scopes_by_source[sid]]
                if occurrence is not None and not declared:
                    continue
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
                        if end - offset <= first or last <= start - offset - uncertainty:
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
                    trace_windows[sid] = (first, last)
                    gaps[sid] = ('operation_outside_trace' if end <= first or last <= start - uncertainty
                                 else 'operation_clock_uncertain')
                    continue
                capture_bounds[sid] = (lo, hi)
                if (source.get('trace_integrity') or {}).get('status') == 'loss_observed':
                    gaps[sid] = 'trace_loss_observed'
                elif first > start - uncertainty or last < end:
                    gaps[sid] = 'operation_trace_truncated'
                    trace_windows[sid] = (first, last)
                elif duration is not None:
                    durations[sid] = (duration, 'unix' if domain == 'unix' else 'trace', window_basis)
                basis = (window_basis or 'operation_list') if duration is not None else 'saved_frame_scope'
                if (duration is not None and not uncertainty and basis != 'capture_envelope'
                        and domain in ('trace', 'absolute', 'unix') and gaps.get(sid) != 'trace_loss_observed'):
                    reference_timing[sid] = (duration, 'unix' if domain == 'unix' else 'trace', basis)
                platforms = (source.get('frame_platform'), source.get('analysis_platform'), source.get('platform'))
                platform = next((value for value in platforms if value in ('guest', 'host')), None)
                platform = platform or next((value for value in platforms if value not in (None, '', 'all')), None)
                if (duration is not None and basis != 'capture_envelope' and platform
                        and gaps.get(sid) != 'trace_loss_observed' and clock.get('status') == 'aligned'):
                    # The offset is its lower bound. In the common wall clock,
                    # all allowed offsets cover only the intersection below.
                    lo_relative, hi_relative = max(0, first-start+uncertainty), min(duration, last-start)
                    if lo_relative < hi_relative:
                        coverage_fragments[sid] = (duration, domain, window_basis, platform,
                            None if domain == 'unix' else (clock['offset_ns'], clock['uncertainty_ns']),
                            lo_relative, hi_relative)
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
                if viable[0] in durations:
                    duration_by_side[side] = durations[viable[0]]
                if len(declared_windows) > 1:
                    gaps['operation'] = 'other_operation_windows_uncovered'
            if len(viable) > 1:
                gaps['operation'] = 'ambiguous_capture'
                fragments = {sid: coverage_fragments[sid] for sid in viable if sid in coverage_fragments}
                if not complete and len(declared_windows) == 1 and fragments:
                    keys = {fragment[:5] for fragment in fragments.values()}
                    if len(keys) == 1:
                        duration, domain, basis, _, clock_identity = next(iter(keys))
                        if domain == 'unix' or (domain in ('trace', 'absolute') and clock_identity[1] == 0):
                            intervals = sorted(fragment[5:] for fragment in fragments.values())
                            merged = []
                            for lo, hi in intervals:
                                if merged and lo <= merged[-1][1]:
                                    merged[-1] = (merged[-1][0], max(merged[-1][1], hi))
                                else:
                                    merged.append((lo, hi))
                            full = merged == [(0, duration)]
                            recording_gaps = [(left[1], right[0]) for left, right in zip(merged, merged[1:])]
                            edges_covered = merged[0][0] == 0 and merged[-1][1] == duration
                            decision.setdefault('fragment_coverage', {})[side] = dict(
                                complete=full, duration_ns=duration, ranges_ns=merged, recording_gaps_ns=recording_gaps,
                                recorded_duration_ns=sum(hi-lo for lo, hi in merged),
                                sources={sid: fragment[5:] for sid, fragment in fragments.items()})
                            for sid in fragments:
                                gaps.pop(sid, None)
                            if edges_covered:
                                duration_by_side[side] = (duration, 'unix' if domain == 'unix' else 'trace', basis)
                            if full:
                                gaps['operation'] = 'operation_fragments_combined'
                            elif edges_covered:
                                gaps['operation'] = 'operation_fragment_recording_gap'
                            else:
                                gaps['operation'] = 'operation_fragment_coverage_incomplete'
            if (not sides[side] and present[side]) or (occurrence is not None and not candidates and not gaps):
                gaps['operation'] = 'trace_missing'
            if gaps:
                decision['coverage_gaps'][side] = gaps
        decision.update(operation_windows=operation_bounds, observed_windows=capture_bounds,
                        operation_boundaries=boundaries)
        if trace_windows:
            decision['trace_windows'] = trace_windows
        ranges = None if occurrence is None else {sid: [span] for sid, span in operation_bounds.items()}
        observed = {side: frame_counts(sides[side], ranges) for side in _SIDES}
        decision.update(counts={side: observed[side][0] for side in _SIDES},
                        frame_refs={side: observed[side][1] for side in _SIDES})
        if not all(present.values()):
            missing = 'baseline' if present['target'] else 'target'
            if all(catalog_complete.values()):
                # This is the coverage of the current operation. Other steps in
                # the same execution do not supply its missing operation record.
                decision.update(missing_side=missing, status='different', reason='missing_execution')
            elif not sides[missing] and not catalog.get((execution, missing)):
                decision.update(missing_side=missing, reason='execution_coverage_unverified')
            else:
                decision.update(missing_side=missing, reason='operation_window_unavailable')
            continue
        if len(selected) == 2:
            a, b = selected['target'], selected['baseline']
            indexes = selected_indexes.get(a)
            if repeated and (not indexes or len(indexes) != 1 or None in indexes or indexes != selected_indexes.get(b)):
                decision['reason'] = 'operation_occurrence_unmatched'
                continue
            decision['paired_sources'] = selected
            if _same_capture(sources[a], sources[b]):
                decision['reason'] = 'identical_capture'
                continue
        if len(duration_by_side) == 2 and (len(selected) == 2 or not repeated):
            target_ns, target_basis, target_window_basis = duration_by_side['target']
            baseline_ns, baseline_basis, baseline_window_basis = duration_by_side['baseline']
            if (target_basis, target_window_basis) == (baseline_basis, baseline_window_basis):
                delta = target_ns - baseline_ns
                suspected = (abs(delta) >= _DURATION_DIFFERENCE_NS and
                             abs(delta) * 100 >= baseline_ns * _DURATION_DIFFERENCE_PERCENT)
                decision['duration_comparison'] = dict(target_ns=target_ns, baseline_ns=baseline_ns,
                    delta_ns=delta, suspected=suspected, basis=target_basis)
                if any(not coverage['complete'] for coverage in decision.get('fragment_coverage', {}).values()):
                    decision['duration_comparison']['trace_coverage_complete'] = False
            else:
                decision['duration_comparison_gap'] = 'operation_timing_basis_mismatch'
        if len(selected) != 2:
            if decision.get('fragment_coverage') and not repeated:
                decision['reason'] = 'fragment_stage_unverified'
                if decision.get('duration_comparison'):
                    decision['status'] = 'timing_comparable'
                if high_level_behavior:
                    fragments = list(_fragment_queries(decision, selected))
                    if decision.get('duration_comparison') and not decision['duration_comparison']['suspected']:
                        for part, a, b in fragments:
                            if not _same_capture(sources[a], sources[b]):
                                part['reference_windows'] = part['observed_windows']
                    if any(side['recording_gaps_ns'] for side in decision['fragment_coverage'].values()):
                        # A recording gap splits source availability, not the execution.
                        decision['fragment_reference_ranges'] = [
                            part for part, _, _ in fragments if part.get('reference_windows')]
                        if collect_captures is not None or plan_capture is not None:
                            ids = dict.fromkeys(selected.values())
                            for side in decision['fragment_coverage'].values():
                                ids.update(dict.fromkeys(side['sources']))
                            bounds = {sid:capture_bounds[sid] for sid in ids}
                            if plan_capture is not None:
                                plan_capture(bounds)
                                continue
                            captures = collect_captures(bounds,operation_boundaries={sid:boundaries[sid] for sid in ids})
                            decision['operation_captures'] = [capture for capture in captures if 'reason' not in capture]
                            missed = {capture['source_id']:capture['reason'] for capture in captures if 'reason' in capture}
                            if missed:
                                decision['capture_gaps'] = missed
                                if 'operation_behavior_followup_pending' in missed.values():
                                    decision['reason'] = 'operation_behavior_followup_pending'
                        continue
                    if align_events is None and plan_capture is None:
                        continue
                    decision['fragment_comparisons'] = [part for part, _, _ in fragments]
                    pending.extend((part, a, b, True) for part, a, b in fragments
                                   if not _same_capture(sources[a], sources[b]))
            else:
                decision['reason'] = 'operation_trace_coverage'
            continue
        if high_level_behavior and a in reference_timing and b in reference_timing:
            target, *target_basis = reference_timing[a]
            baseline, *baseline_basis = reference_timing[b]
            delta = abs(target-baseline)
            if target_basis == baseline_basis and (delta < _DURATION_DIFFERENCE_NS or
                                                   delta*100 < baseline*_DURATION_DIFFERENCE_PERCENT):
                decision['reference_windows'] = {sid: capture_bounds[sid] for sid in (a,b)}
        pending.append((decision, a, b, repeated or occurrence is not None))

    # Give the existing event query the verified range from each operation's
    # own start, checking suspected differences before other shared executions.
    pending.sort(key=lambda item: (
        -(item[0].get('counts') or {}).get('target',0) if high_level_behavior else 0,
        not item[0].get('duration_comparison', {}).get('suspected', False)))
    alignments = []
    for decision, a, b, repeated in pending:
        execution = decision['execution_id']
        initial = []
        for sid in (a, b):
            # The saved startup shortcut is keyed to the execution, not the
            # selected occurrence. Let the bounded event query handle repeats.
            valid = [item for item in startup[sid] if not repeated and item.get('state') in ('cold','warm','prelaunch','hot')
                     and item.get('side') == sources[sid]['side']
                     and str((item.get('scope') or {}).get('test_case_execution_id')) == execution]
            states = {record['state'] for record in valid}
            initial.append(valid[0] if len(states) == 1 else None)
        if all(initial) and initial[0]['state'] != initial[1]['state']:
            decision['startup'] = initial
        if plan_capture is not None:
            plan_capture({sid:decision['observed_windows'][sid] for sid in (a,b)})
            continue
        if align_events is None:
            decision['reason'] = 'operation_events_unchecked'
            continue
        alignments.append((decision, a, b))

    if plan_capture is not None:
        return

    def read_alignment(item):
        decision, a, b = item
        capture_bounds = {sid: decision['observed_windows'][sid] for sid in (a, b)}
        comparison = (align_events(a, b, capture_bounds, operation_boundaries=decision['operation_boundaries'])
                      if high_level_behavior else align_events(a, b, capture_bounds))
        return decision, a, b, capture_bounds, comparison

    aligned = []
    for decision, a, b, capture_bounds, comparison in map_summary_queries(source_inputs, read_alignment, alignments):
        aligned.append(decision)
        execution = decision['execution_id']
        operation_bounds = {sid: decision['operation_windows'][sid] for sid in (a, b)}
        if comparison is None:
            decision['reason'] = 'operation_events_unchecked'
            continue
        if comparison.get('schema') == 'operation-event-alignment-gap/1':
            sid = comparison['source_id']
            decision['reason'] = comparison['reason']
            decision['coverage_gaps'].setdefault(sources[sid]['side'], {})[sid] = comparison['reason']
            if comparison['reason'] == 'trace_loss_observed':
                decision.pop('reference_windows', None)
            continue
        if comparison.get('schema') == 'native-operation-behavior-comparison/1':
            decision['behavior'] = comparison
            decision['event_scope_complete'] = capture_bounds == operation_bounds
            lost_trace = _pair_has_trace_loss(decision, a, b)
            if lost_trace:
                decision.pop('reference_windows', None)
            compatible = []
            for index, segment in enumerate(comparison['segments'] if not lost_trace else ()):
                bounds = {a: segment['target'], b: segment['baseline']}
                compatible.append(dict(segment, execution_id=execution, index=index, windows=bounds,
                                       counts=counts_between({sid: [span] for sid, span in bounds.items()})))
            if compatible:
                decision.update(status='comparable', stages=compatible, complete=False)
                decision['comparable_counts'] = counts_between(frame_membership_ranges([decision]))
            else:
                decision['reason'] = 'aligned_stage_unavailable'
            matched = comparison['matched_events']
            if comparison.get('alignment_basis')=='drawing' or len(matched) != 1 or lost_trace:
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
        decision.update(status='comparable', windows=admitted, aligned_events=anchors,
                        complete=admitted == operation_bounds,
                        comparable_counts=counts_between({sid: [span] for sid, span in admitted.items()}))
    unresolved = [(sid, row) for sid in rows if sid not in used for row in rows[sid]
                  if row.get('metric_kind') == 'jank']
    if unresolved:
        decisions.append(dict(execution_id=None, status='unverified', reason='execution_identity_unavailable',
                              counts={side: sum(row.get('count', 1) for _, row in unresolved if row['side'] == side)
                                      for side in ('target', 'baseline')}))
    if review_applications is not None:
        review_applications(decisions)
    from .operation_validity import bind_reviews
    bind_reviews(plan,decisions)
    multiple = any('occurrence' in item or 'fragment_comparisons' in item for item in decisions)
    stage_indexes = defaultdict(int)
    for item in decisions if multiple else aligned:
        execution = item['execution_id']
        if fragments := item.get('fragment_comparisons'):
            compatible = [stage for fragment in fragments for stage in fragment.get('stages', ())]
            if compatible:
                item.update(status='comparable', stages=compatible, complete=False,
                            comparable_counts=counts_between(frame_membership_ranges(fragments)))
                item.pop('reason', None)
        if (multiple or high_level_behavior) and 'windows' in item:
            start, end = item['aligned_events'][0], item['aligned_events'][-1]
            item['stages'] = [dict(execution_id=execution, windows=item['windows'], counts=item['comparable_counts'],
                                   start=start, end=end, target_ns=end['target']['timestamp_ns']-start['target']['timestamp_ns'],
                                   baseline_ns=end['baseline']['timestamp_ns']-start['baseline']['timestamp_ns'])]
        for stage in item.get('stages', ()):
            stage['index'] = stage_indexes[execution]
            stage_indexes[execution] += 1
            stages.append(stage)
            for sid, span in stage['windows'].items():
                windows.setdefault(sid, []).append(span)
        if not (high_level_behavior or multiple):
            windows.update(item.get('windows', {}))
    result = dict(executions=decisions, windows=windows, catalog_coverage=dict(catalog_complete))
    if not windows and catalog_status and catalog_status.get('operation_files') and not marker_sources:
        result['scope_catalog_status'] = catalog_status['status']
    if all(catalog_complete.values()):
        result['case_operation_coverage'] = {
            side: dict(execution_ids=sorted(case_execution_ids[side]),
                       not_reached_ids=sorted(not_reached[side])) for side in _SIDES}
    if high_level_behavior or multiple:
        result.update(basis='operation_behavior/1' if high_level_behavior else 'operation_events/1', stages=stages)
    return result


def frame_membership_ranges(executions):
    """Join touching intervals on each capture clock only for frame membership."""
    ranges = defaultdict(list)
    for execution in executions:
        for part in execution.get('fragment_comparisons') or (execution,):
            # A new occurrence or fragment starts a fresh interval, even on the same Trace.
            joined = defaultdict(list)
            for stage in part.get('stages', ()):
                for sid, (lo, hi) in stage['windows'].items():
                    spans = joined[sid]
                    if spans and spans[-1][1] == lo:
                        spans[-1] = (spans[-1][0], hi)
                    else:
                        spans.append((lo, hi))
            for sid, spans in joined.items():
                ranges[sid].extend(spans)
    return ranges


def resolve_operation_reference(plan, identity, focal, stage, execution_id, *, allow_baseline_search=False):
    """Bind saved operation references and fallback windows without promoting a match."""
    sid = focal['source_id']
    first, last = focal['start_ns'], focal['end_ns']
    occurrence = [item for item in getattr(plan,'reference_scopes',{}).get(sid, ())
                  if item['execution_id'] == str(execution_id)
                  and item['windows'][sid][0] <= first < last <= item['windows'][sid][1]]
    operation = occurrence[0] if len(occurrence) == 1 else None
    scope = operation or stage
    saved = getattr(plan,'saved_operation_references',{}).get(identity, ())
    controls, unused, seen = [], [], set()
    for frame in saved:
        source = frame['source_id']
        start, end = frame['start_ns'], frame['end_ns']
        token = (source,frame['thread_id'],start,end,frame['frame_id'])
        if token in seen:
            continue
        seen.add(token)
        source_identity = plan.sources.get(source, {})
        if (source_identity.get('side') != 'baseline' or
                str(source_identity.get('test_case_execution_id')) != str(execution_id) or
                str(frame.get('execution_id',execution_id)) != str(execution_id)):
            reason = 'different_execution_or_side'
        elif (scope is None or source not in scope['windows'] or
              not scope['windows'][source][0] <= start < end <= scope['windows'][source][1]):
            reason = 'outside_covered_operation_occurrence'
        elif (type(frame['frame_id']) is not int or frame['frame_id'] < 0 or
              type(frame['thread_id']) is not int or frame['thread_id'] <= 0 or frame['state'] not in (0,1)):
            reason = 'saved_frame_identity_unavailable'
        else:
            controls.append(frame)
            continue
        unused.append(dict(source_id=source,thread_id=frame['thread_id'],frame_id=frame['frame_id'],
                           start_ns=start,end_ns=end,reason=reason))
    if controls:
        level = 'saved_operation_frames'
    elif stage is not None:
        scope, level = stage, 'common_stage'
    elif operation is not None:
        bounds = operation['operation_windows']
        relative_start = max(lo-bounds[source][0] for source,(lo,_) in operation['windows'].items())
        relative_end = min(hi-bounds[source][0] for source,(_,hi) in operation['windows'].items())
        if relative_start <= first-bounds[sid][0] < last-bounds[sid][0] <= relative_end:
            scope = dict(operation, windows={source:(lo+relative_start,lo+relative_end)
                                             for source,(lo,_) in bounds.items()})
            level = 'operation_window'
        elif allow_baseline_search:
            lo, hi = operation['windows'][sid]
            search = dict(operation['windows'])
            search[sid] = (max(lo, first-PADDING_NS), min(hi, last+PADDING_NS))
            scope = dict(operation, windows=search)
            level = 'operation_window'
        else:
            scope = dict(operation,windows={sid:operation['windows'][sid]})
            level = 'target_only'
    else:
        level = 'unavailable'
    reason = ('saved_reference_used' if controls else
              'baseline_recording_unavailable_at_frame' if level=='target_only' else
              'no_usable_saved_reference' if unused else 'no_saved_operation_reference' if scope is not None else
              'ambiguous_operation_reference_window' if occurrence else 'operation_reference_coverage_unavailable')
    return scope, controls, dict(level=level,reason=reason,unused_candidates=unused,
                                 occurrence=operation.get('occurrence') if operation else None)


def has_reference_windows(flow):
    return any(item.get('reference_windows') for decision in flow.get('executions', ())
               for item in (decision, *decision.get('fragment_comparisons', ()), *decision.get('fragment_reference_ranges', ())))


def operation_trace_comparable(execution):
    """Identify a covered operation pair from the saved execution facts."""
    if (execution.get('execution_id') is None or execution.get('missing_side')
            or execution.get('reason') in ('operation_occurrence_unmatched','identical_capture')):
        return False
    observed = execution.get('observed_windows', {})
    if paired := execution.get('paired_sources'):
        return all(paired.get(side) in observed for side in _SIDES)
    sources = execution.get('source_ids', {})
    gaps = execution.get('coverage_gaps', {})
    return all(any(sid in observed for sid in sources.get(side, ()))
               and gaps.get(side, {}).get('operation') not in (
                   'ambiguous_operation_window', 'other_operation_windows_uncovered')
               for side in _SIDES)


def _focused_native_windows(plan, frame, baseline, execution):
    """Admit saved dual-source investigation windows in this execution."""
    if execution.get('reason') in (
            'missing_execution', 'application_mismatch', 'identical_capture',
            'operation_occurrence_unmatched', 'trace_loss_observed'):
        return None
    match = frame.get('comparison') or {}
    if not isinstance(match, dict):
        return None
    context = match.get('codrax_context', frame.get('codrax_context'))
    if (not isinstance(context, dict) or context.get('schema') != SCHEMA or context.get('basis') not in (
            'paired_key_events', 'same_execution_operation') or not isinstance(context.get('baseline'), dict)):
        return None
    target_source = plan.sources[frame['source_id']]
    baseline_source = plan.sources.get(context['baseline'].get('source_id'))
    if baseline_source is None:
        return None
    identity = target_source.get('test_case_execution_id')
    if (not identity or identity != baseline_source.get('test_case_execution_id')
            or str(identity) != str(execution['execution_id'])
            or context.get('execution_id') not in (None, '', identity)
            or target_source.get('test_case_name') != baseline_source.get('test_case_name')):
        return None
    if (paired := execution.get('paired_sources')) and (
            paired.get('target'), paired.get('baseline')) != (frame['source_id'], baseline_source['source_id']):
        return None
    observed = execution.get('observed_windows', {})
    gaps = execution.get('coverage_gaps', {})
    windows = {}
    for side, row, source in zip(_SIDES, (frame, baseline), (target_source, baseline_source)):
        if (source.get('error') or source.get('status') in ('failed', 'unavailable')
                or (source.get('trace_integrity') or {}).get('status') == 'loss_observed'):
            return None
        try:
            window = _window(plan, context.get(side), side, row)
        except ValueError:
            return None
        sid, start, end = window['source_id'], window['start_ns'], window['end_ns']
        span = observed.get(sid)
        if (not window['interval_complete'] or (side == 'target' and not start <= frame['start_ns'] < frame['end_ns'] <= end)
                or (span and not span[0] <= start < end <= span[1])
                or gaps.get(side, {}).get(sid) == 'trace_loss_observed'):
            return None
        windows[sid] = (start, end)
    return windows


def limit_to_comparable_flow(plan, flow, *, allow_operation_search=False, allow_reference_work=False):
    """Project a report-only plan onto the confirmed Trace ranges."""
    scoped = copy(plan)
    scoped.admitted_stages = flow.get('stages')
    scoped.stage_application_review_threads = {}
    review_threads = defaultdict(set)
    startup_threads = defaultdict(set)
    for record in (plan.operation.get('startup_state_comparison') or {}).get('executions', ()):
        execution_id = (record.get('scope') or {}).get('test_case_execution_id')
        if execution_id is not None and (thread := record.get('main_thread_id')):
            startup_threads[record['side'], str(execution_id), record['source_id']].add(thread)
    executions = (item for row in flow.get('executions', ()) for item in (row, *row.get('fragment_comparisons', ())))
    for execution in executions:
        behavior = execution.get('behavior') or {}
        scope = behavior.get('application_scope') or {}
        if scope.get('status') == 'confirmed':
            threads = {capture['source_id']: scope[capture['side']]['main_thread']['thread_id']
                       for capture in behavior['captures']}
        else:
            threads = {}
            for side, sid in execution.get('paired_sources', {}).items():
                saved = startup_threads.get((side, str(execution['execution_id']), sid), ())
                if len(saved) == 1:
                    threads[sid], = saved
        for sid, thread in threads.items():
            review_threads[sid].add(thread)
            for stage in execution.get('stages', ()):
                if sid in stage['windows']:
                    scoped.stage_application_review_threads[stage['execution_id'], stage['index'], sid] = thread
    scoped.application_review_threads = {sid: next(iter(threads)) for sid, threads in review_threads.items()
                                         if len(threads) == 1}
    modern = scoped.admitted_stages is not None
    scoped.admitted_ranges = flow['windows']
    membership = frame_membership_ranges(flow['executions']) if modern else {}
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
        intervals = membership.get(sid, scoped.admitted_ranges[sid]) if modern else [scoped.admitted_ranges[sid]]
        start, end = row['start_ns'], row['end_ns']
        if any(lo <= start < end <= hi for lo, hi in intervals):
            scoped.rows[identity] = row
            if modern:
                stages_by_row[identity] = {key for (lo, hi), key in stages_by_source[sid] if lo < end and start < hi}
    scoped.targets = [identity for identity in plan.targets if identity in scoped.rows]
    scoped.candidates = {identity: candidate for identity, candidate in plan.candidates.items()
                         if identity in scoped.rows and candidate in scoped.rows
                         and (not modern or stages_by_row[identity] & stages_by_row[candidate])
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
    scoped.report_population = getattr(plan, 'report_population', None) or plan
    scoped.report_execution_flow = flow
    from .workbench_frame_handoff import index_business_steps
    scoped.workbench_business_steps = index_business_steps(flow)
    if allow_reference_work and modern:
        scoped.reference_frames = {identity: plan.rows[identity] for identity in plan.targets
                                   if plan.rows[identity].get('metric_kind') == 'jank'}
        scopes = defaultdict(list)
        indexes = defaultdict(int)
        for decision in flow['executions']:
            for item in (decision, *decision.get('fragment_comparisons', ()), *decision.get('fragment_reference_ranges', ())):
                if not (windows := item.get('reference_windows')):
                    continue
                execution = item['execution_id']
                target, = (sid for sid in windows if plan.sources[sid]['side']=='target')
                # Negative indexes identify reference windows only. Strict stage indexes stay frozen.
                indexes[execution] -= 1
                scopes[target].append(dict(execution_id=execution, index=indexes[execution], windows=windows,
                    occurrence=item.get('occurrence'), operation_windows=item['operation_windows']))
                for sid in windows:
                    scoped.sources[sid] = plan.sources[sid]
        for frame in scoped.reference_frames.values():
            sid = frame['source_id']
            if sid in plan.sources:
                scoped.sources[sid] = plan.sources[sid]
        scoped.reference_scopes = dict(scopes)
    if allow_operation_search and modern:
        scoped.operation_search = {}
        scoped.focused_native_pairs = set()
        scoped.operation_reference_search = {}
        scoped.admitted_ranges = {sid:list(spans) for sid,spans in scoped.admitted_ranges.items()}
        for execution in flow['executions']:
            operation_comparable = operation_trace_comparable(execution)
            mismatch = (execution.get('reason') == 'application_mismatch' or
                        (execution.get('execution_review') or {}).get('scope')=='excluded')
            if mismatch and not operation_comparable:
                continue
            observed = execution.get('observed_windows', {})
            paired = execution.get('paired_sources', {})
            fragments = defaultdict(list)
            for part in (*execution.get('fragment_comparisons', ()), *execution.get('fragment_reference_ranges', ())):
                bounds = part.get('reference_windows') or part.get('observed_windows')
                if not bounds:
                    continue
                sides = {plan.sources[source]['side']: source for source in bounds}
                target, baseline = sides['target'], sides['baseline']
                if (not _same_capture(plan.sources[target], plan.sources[baseline])
                        and not _pair_has_trace_loss(part, target, baseline)
                        and not _pair_has_trace_loss(execution, target, baseline)):
                    fragments[target].append((bounds[target], baseline, bounds[baseline]))
            mismatches = defaultdict(list)
            for part in (execution, *execution.get('fragment_comparisons', ())):
                if part.get('reason') == 'application_mismatch':
                    for sid, bounds in part.get('observed_windows', {}).items():
                        mismatches[sid].append(bounds)
                for gap in (part.get('behavior') or {}).get('event_differences', ()):
                    for sid, bounds in (gap.get('application_mismatch') or {}).get('windows', {}).items():
                        mismatches[sid].append(bounds)
            for identity in (execution.get('frame_refs') or {}).get('target', ()):
                if (identity in scoped.candidates or identity in scoped.operation_search
                        or identity in scoped.operation_reference_search or identity not in plan.rows):
                    continue
                frame = plan.rows[identity]
                sid = frame['source_id']
                span = observed.get(sid)
                if not span or not span[0]<=frame['start_ns']<frame['end_ns']<=span[1]:
                    continue
                candidate = plan.candidates.get(identity)
                native = None if mismatch else _focused_native_windows(plan, frame, plan.rows.get(candidate), execution)
                if native and not any(lo < end and start < hi for source, (lo, hi) in native.items()
                                      for start, end in mismatches[source]):
                    scoped.operation_search[identity] = native
                    scoped.focused_native_pairs.add(identity)
                    if candidate:
                        scoped.candidates[identity] = candidate
                    continue
                if identity in scoped.rows:
                    continue
                lo = max(span[0],frame['start_ns']-PADDING_NS)
                hi = min(span[1],frame['end_ns']+PADDING_NS)
                windows = {sid:(lo,hi)}
                searches = scoped.operation_search
                baseline = paired.get('baseline')
                if (not mismatch and execution.get('reason') != 'identical_capture'
                        and paired.get('target')==sid and baseline in observed):
                    operation_windows = execution['operation_windows']
                    offset = operation_windows[baseline][0]-operation_windows[sid][0]
                    first,last = observed[baseline]
                    if (first <= frame['start_ns']+offset < frame['end_ns']+offset <= last
                            or _pair_has_trace_loss(execution, sid, baseline)):
                        base_lo, base_hi = max(first,lo+offset), min(last,hi+offset)
                        if base_lo < base_hi:
                            windows[baseline] = (base_lo, base_hi)
                    else:
                        # Operation progress can differ even when both captures are complete.
                        windows[baseline] = (first, last)
                        searches = scoped.operation_reference_search
                elif not paired and not mismatch:
                    covered = [(bounds, base, base_bounds) for bounds, base, base_bounds in fragments[sid]
                               if bounds[0] <= frame['start_ns'] < frame['end_ns'] <= bounds[1]]
                    if len(covered) == 1:
                        bounds, baseline, base_bounds = covered[0]
                        windows = {sid:(max(lo,bounds[0]),min(hi,bounds[1])), baseline:base_bounds}
                        searches = scoped.operation_reference_search
                    elif (operation_comparable and sid in execution['source_ids']['target']
                          and not any(execution.get(key) for key in (
                              'fragment_coverage','fragment_comparisons','fragment_reference_ranges'))):
                        baselines = [source for source in execution['source_ids']['baseline'] if source in observed]
                        if len(baselines) == 1:
                            baseline, = baselines
                            if (not _same_capture(plan.sources[sid],plan.sources[baseline])
                                    and not _pair_has_trace_loss(execution,sid,baseline)):
                                windows[baseline] = observed[baseline]
                                searches = scoped.operation_reference_search
                if any(lo < end and start < hi for source, (lo, hi) in windows.items()
                       for start, end in mismatches[source]):
                    if not operation_comparable:
                        continue
                    windows = {sid: (lo, hi)}
                    searches = scoped.operation_search
                searches[identity] = windows
        for identity, frame in getattr(scoped,'reference_frames',{}).items():
            if identity in scoped.rows or identity in scoped.focused_native_pairs or identity in flow.get('restricted_pairs',{}):
                continue
            execution = scoped.sources[frame['source_id']]['test_case_execution_id']
            scope, controls, _ = resolve_operation_reference(scoped, identity, frame, None, execution, allow_baseline_search=True)
            existing = scoped.operation_search.get(identity) or scoped.operation_reference_search.get(identity) or {}
            covered = any((span := existing.get(control['source_id'])) and
                          span[0] <= control['start_ns'] < control['end_ns'] <= span[1] for control in controls)
            if scope is not None and (not existing or controls and not covered):
                scoped.operation_search.pop(identity, None)
                scoped.operation_reference_search[identity] = scope['windows']
        for identity, windows in (scoped.operation_search | scoped.operation_reference_search).items():
            if identity in scoped.focused_native_pairs:
                scoped.rows[identity] = plan.rows[identity]
                if candidate := scoped.candidates.get(identity):
                    scoped.rows[candidate] = plan.rows[candidate]
            else:
                scoped.rows[identity] = dict(plan.rows[identity],baseline=None,difference_results=[])
                candidate = plan.candidates.get(identity)
                if candidate and (plan.rows[identity].get('comparison') or {}).get('reference_only'):
                    base = plan.rows[candidate]
                    span = windows.get(base['source_id'])
                    if (span and span[0] <= base['start_ns'] < base['end_ns'] <= span[1]
                            and plan.sources[base['source_id']].get('test_case_execution_id')
                            == plan.sources[plan.rows[identity]['source_id']].get('test_case_execution_id')):
                        scoped.candidates[identity] = candidate
                        scoped.rows[candidate] = base
            for source, bounds in windows.items():
                scoped.sources[source] = plan.sources[source]
                ranges = scoped.admitted_ranges.setdefault(source,[])
                if bounds not in ranges:
                    ranges.append(bounds)
        scoped.targets = [identity for identity in plan.targets if identity in scoped.rows]
    return scoped
