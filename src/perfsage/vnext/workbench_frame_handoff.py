"""Build one Workbench frame request and bind the final Codrax selection to its sources."""
from bisect import bisect_left
from collections import Counter, defaultdict
from pathlib import Path
import json

from .jank_detection import DEFAULT_JANK_FRAME_PERIOD_MS

SCHEMA = 'workbench-frame/1'
JANK_MARKER_WINDOW = 'jank_marker_lookback_to_render_end'
JANK_MAIN_WINDOW = 'jank_marker_lookback_to_do_frame_end'
RETIRED_JANK_WINDOWS = ('severity_fixed_periods_ending_at_do_frame_end', 'jank_counter_or_actual_start_to_frame_end')
STATES = ('running', 'runnable', 'sleep', 'd', 'io')


def _range(start, end):
    return dict(start_ns=start, end_ns=end)


def _contains(outer, inner):
    return (type(inner.get('start_ns')) is int and type(inner.get('end_ns')) is int
            and outer['start_ns'] <= inner['start_ns'] < inner['end_ns'] <= outer['end_ns'])


def _frame_window_matches(rule, window, anchor):
    if rule == JANK_MAIN_WINDOW:
        return window['end_ns'] == anchor['end_ns']
    # The marker lookback and the same-frame RenderThread end are independent of doFrame's bounds.
    return (rule not in (*RETIRED_JANK_WINDOWS, 'unavailable')
            and (rule == JANK_MARKER_WINDOW or _contains(window, anchor)))


def _business_captures(execution):
    fragments = execution.get('fragment_comparisons') or ()
    if execution.get('application_mismatch'):
        return []
    captures = []
    for part in fragments or (execution,):
        behavior = part.get('behavior') or {}
        scope = behavior.get('application_scope') or {}
        sources = behavior.get('captures') or ()
        if (scope.get('status') != 'confirmed' or behavior.get('application_difference')
                or part.get('application_mismatch') or {s.get('side') for s in sources} != {'target', 'baseline'}
                or any((s.get('trace_integrity') or {}).get('status') == 'loss_observed' for s in sources)):
            return []
        captures.extend((source, scope.get(source['side']) or {}) for source in sources)
    if not fragments:
        return captures if execution.get('event_scope_complete') and not execution.get('fragment_coverage') else []
    # A source can have several native query spans. Their union must cover the
    # entire admitted operation fragment before its count can establish uniqueness.
    coverage = execution.get('fragment_coverage') or {}
    required = execution.get('observed_windows') or {}
    if not coverage or not required or not all(side.get('complete') for side in coverage.values()):
        return []
    spans = defaultdict(list)
    for source, _ in captures:
        if source.get('start_ns') is None or source.get('end_ns') is None:
            return []
        spans[source['source_id']].append((source['start_ns'], source['end_ns']))
    for sid, (first, last) in required.items():
        cursor = first
        for start, end in sorted(spans[sid]):
            if start > cursor:
                break
            cursor = max(cursor, end)
        if cursor < last:
            return []
    return captures


def index_business_steps(flow):
    """Count each named event across one side of an operation before binding frames."""
    index = defaultdict(list)
    for execution in flow.get('executions', ()):
        captures = _business_captures(execution)
        actions = {}
        for cap, app in captures:
            sid, role = cap['source_id'], cap['side']
            tid = (app.get('main_thread') or {}).get('thread_id')
            if not tid:
                continue
            for event in cap.get('events', ()):
                if (event.get('category') not in ('page', 'lifecycle', 'window') or not event.get('name')
                        or event.get('application') != app.get('application') or event.get('layer') != app.get('layer')):
                    continue
                key = json.dumps([execution['execution_id'], execution.get('occurrence'), event['layer'],
                    event['application'], event['category'], event['phase'], event['kind'], event['name']],
                    ensure_ascii=False, separators=(',', ':'))
                stamp = event['timestamp_ns']
                evidence = event.get('evidence') or ()
                # The same physical event can occur in two overlapping capture queries.
                location = tuple((p.get('thread_id'), p.get('line')) for p in evidence)
                witness = next((p for p in evidence if p.get('thread_id') == tid
                                and p.get('timestamp_ns') == stamp and type(p.get('end_ns')) is int
                                and p.get('line', 0) > 0), None)
                actions[role, key, sid, stamp, location] = (tid, witness)
        counts = Counter((role, key) for role, key, _, _, _ in actions)
        for (role, key, sid, stamp, _), (tid, witness) in actions.items():
            if witness:
                index[sid, tid].append((stamp, witness['end_ns'], key, counts[role, key], witness['line']))
    return {identity: sorted(set(points)) for identity, points in index.items()}


def _frame_domain(row, source):
    scope = (row or {}).get('scope') or {}
    platform = scope.get('platform')
    if platform in ('aosp', 'android'):
        environment = scope.get('application_environment')
        domains = (source.get('frame_platform'), source.get('platform'))
        # Older captures used the Android callback family for identified guest sources.
        if environment == 'guest' or (not environment and 'guest' in domains
                                      and all(domain in (None, '', 'auto', 'guest') for domain in domains)):
            return 'guest'
    return platform


def _anchor(row):
    scope = row.get('scope') or {}
    vsync = (row.get('frame_metrics') or {}).get('vsync_id', row.get('vsync_id'))
    start, end = scope.get('do_frame_start_ns'), scope.get('do_frame_end_ns')
    if scope.get('platform') in ('openharmony', 'harmony'):
        start, end = scope.get('receive_vsync_start_ns'), scope.get('receive_vsync_end_ns')
        if vsync is None:
            vsync = scope.get('vsync_id')
    if (start is None and end is None and scope.get('detector') == 'frame_duration'
            and row.get('metric_kind') == 'jank' and row.get('observation_id')):
        # Native frame_duration stores frame.start and frame.end as the measurement itself.
        start, end = row.get('start_ns'), row.get('end_ns')
    if all(type(x) is int for x in (vsync, row.get('thread_id'), start, end)) and 0 <= start < end:
        return dict(frame_id=vsync, tid=row['thread_id'], **_range(start, end))


def saved_frame_references(row, original, sources):
    """Keep the independent selection alongside the immutable ranked catalogue."""
    references = list(row.get('preanalysis_candidates') or ())
    if not original or (row.get('comparison') or {}).get('reference_scope') == 'cross_execution':
        return references
    sid = original['source_id']
    anchor = _anchor(original)
    status = original.get('frame_status')
    if anchor and not status:
        status = (row.get('baseline') or {}).get('frame_status')
    state = {'normal': 0, 'jank': 1}.get(status, original.get('native_decision_state'))
    if state not in (0, 1):
        return references
    if anchor:
        if any(ref['source_id'] == sid and ref['thread_id'] == anchor['tid']
               and ref['frame_id'] == anchor['frame_id'] and ref['start_ns'] == anchor['start_ns']
               and ref['end_ns'] == anchor['end_ns'] for ref in references):
            return references
        references.append(dict(source_id=sid, side='baseline', thread_id=anchor['tid'],
            frame_id=anchor['frame_id'], start_ns=anchor['start_ns'], end_ns=anchor['end_ns'],
            execution_id=sources[sid].get('test_case_execution_id'), state=state, original_selection=True))
    else:
        # Legacy measurement windows remain locating hints, never exact draw boundaries.
        references.append(dict(original, frame_id=(original.get('frame_metrics') or {}).get(
            'vsync_id', original.get('vsync_id')), state=state))
    return references


def index_saved_frames(rows):
    index = {}
    for row in rows:
        if row.get('side') == 'baseline' and (anchor := _anchor(row)):
            key = (row['source_id'], anchor['frame_id'], anchor['tid'], anchor['start_ns'], anchor['end_ns'])
            index.setdefault(key, []).append(row)
    return index


def saved_baseline_candidates(references, index):
    for ref in references:
        if _anchor(ref) and ref.get('observation_id'):
            yield ref
            continue
        key = tuple(ref.get(name) for name in ('source_id', 'frame_id', 'thread_id', 'start_ns', 'end_ns'))
        rows = index.get(key, ())
        if len(rows) == 1:
            yield rows[0]
        elif not rows and ref.get('source_id') and all(type(part) is int for part in key[1:]):
            yield ref


def _saved_facts(side, row, window):
    if (row['start_ns'], row['end_ns']) != (window['start_ns'], window['end_ns']):
        return
    values = row.get('frame_metrics') or row
    ref = row['observation_id']
    states = values.get('main_states_ns') or {}
    metrics = side['metrics']
    if (values.get('main_unknown_ns') == 0 and set(states) == set(STATES)
            and all(type(ns) is int and ns >= 0 for ns in states.values())
            and sum(states.values()) == window['end_ns'] - window['start_ns']):
        for state, ns in states.items():
            metrics['main.' + state] = dict(value_ns=ns, caliber='workbench_main_scheduler',
                coverage='complete', producer='workbench_frame', evidence_ref=f'{ref}#main_states_ns/{state}')
    _frame_analysis(side, values.get('frame_analysis') or {}, ref)
    facts = side['facts']
    if values.get('presentation_validation'):
        presentation = values['presentation_validation']
        facts['presentation'] = dict(status=presentation.get('status'), evidence_ref=ref + '#presentation_validation')
    conclusions = row.get('conclusions') or values.get('analysis_results') or ()
    section = 'conclusions' if row.get('conclusions') else 'analysis_results'
    audited_functions = bool(facts.get('function_candidates'))
    for index, cause in enumerate(conclusions):
        if cause.get('root_cause') or cause.get('root_cause_id'):
            conclusion = {key: cause[key] for key in (
                'root_cause', 'root_cause_id', 'rank', 'status', 'impact_duration_ns', 'impact_admission', 'impact_threshold_ns',
                'root_cause_scope', 'thread_id', 'thread_role', 'scheduler_state', 'primary_function',
                'function_detail', 'io_detail', 'wait_detail', 'supply_counterfactual', 'evidence',
                'saved_sleep_dependency', 'saved_sleep_root', 'io_objects', 'measurement_scope', 'measurement_basis',
                'causal_claim', 'evidence_details', 'investigation_detail') if key in cause}
            conclusion['evidence_ref'] = cause.get('root_cause_ref') or f'{ref}#{section}/{index}'
            facts.setdefault('conclusions', []).append(conclusion)
            if (not audited_functions and cause.get('root_cause_id') == 'function_load'
                    and cause.get('status') == 'supported' and cause.get('root_cause_scope') == 'frame_thread'
                    and cause.get('thread_id') == side['frame']['tid']):
                # A root group reference is shared across frames. Bind the
                # measurement to the saved observation that supplied it.
                _function_candidate(facts, cause, f'{ref}#{section}/{index}/function_detail')
        if waits := cause.get('buffer_wait_observations'):
            for wait in waits:
                facts.setdefault('buffer_wait_observations', []).append(
                    {key: value for key, value in wait.items() if key != 'linked_producer_waits'})
                for linked in wait.get('linked_producer_waits', ()):
                    if all(_contains(side['coverage'], span) and _contains(side['search'], span)
                           for span in linked['producer_wait_ranges']):
                        side.setdefault('candidates', []).append(linked)
        if presentation := cause.get('presentation_observation'):
            facts.setdefault('presentation_observations', []).append(dict(presentation,
                evidence_ref=cause.get('root_cause_ref') or f'{ref}#conclusions/{index}'))
    if tags := values.get('special_frame_tags'):
        facts['special_frame_tags'] = dict(evidence_ref=ref + '#special_frame_tags', tags=tags)
    facts['saved_observation_ref'] = ref


def _function_candidate(facts, cause, evidence_ref):
    # A participant's measurement names a function for Codrax to remeasure.
    # It does not establish a frame total, critical path or proven mechanism.
    fn = cause.get('function_detail') or {}
    running = fn.get('exclusive_running_ns')
    if type(running) is int and (name := fn.get('function_key') or fn.get('name')):
        facts.setdefault('function_candidates', []).append(dict(function=name, thread_id=cause.get('thread_id'),
            exclusive_running_ns=running, call_wall_ns=fn.get('inclusive_wall_ns'), call_count=fn.get('calls'),
            evidence_ref=evidence_ref))


def _frame_analysis(side, analysis, ref):
    metrics, facts = side['metrics'], side['facts']
    supply = analysis.get('supply') or {}
    if supply.get('status') == 'estimated':
        for name in ('compute_saved_ns', 'frequency_total_saved_ns', 'limit_saved_ns', 'ramp_saved_ns',
                     'unexplained_saved_ns', 'sustained_low_saved_ns', 'sustained_low_running_ns', 'cluster_saved_ns'):
            if type(supply.get(name)) is int:
                metrics['cpu_supply.' + name] = dict(value_ns=supply[name], caliber='workbench_frame_supply',
                    coverage='complete', evidence_ref=ref + '#frame_analysis/supply/' + name)
    for key in ('work_states_ns', 'unknown_ns', 'impact_threshold_ns', 'supply'):
        if key in analysis:
            facts[key] = analysis[key]
    candidates = []
    for index, cause in enumerate(analysis.get('candidate_audit') or ()):
        mechanism = cause.get('mechanism') or cause.get('root_cause_id')
        impact = cause.get('impact_duration_ns')
        evidence_ref = f'{ref}#frame_analysis/candidate_audit/{index}'
        if mechanism and type(impact) is int:
            candidate = dict(mechanism=mechanism, impact_ns=impact, evidence_ref=evidence_ref,
                impact_kind=cause.get('impact_kind') or (
                    'estimated' if cause.get('impact_basis') == 'cumulative_cpu_work' else 'measured'),
                mechanism_proven=cause.get('impact_admission') == 'frame_work_threshold' and cause.get('mechanism_proven', True),
                evidence_level=cause.get('impact_admission') or 'candidate')
            for field in ('contribution_id', 'critical_path', 'resource_id', 'start_evidence_ref', 'end_evidence_ref'):
                if field in cause:
                    candidate[field] = cause[field]
            if ranges := cause.get('producer_wait_ranges'):
                if not all(_contains(side['search'], span) and _contains(side['coverage'], span) for span in ranges):
                    continue
                candidate['producer_wait_ranges'] = ranges
            candidates.append(candidate)
        _function_candidate(facts, cause, evidence_ref)
    if candidates:
        side['candidates'] = candidates


def _attach_business_step(side, anchor, steps):
    points = steps.get((side['source_id'], anchor['tid']), ())
    begin = bisect_left(points, (anchor['start_ns'],))
    end = bisect_left(points, (anchor['end_ns'],), begin)
    inside = [point for point in points[begin:end] if point[0] <= point[1] <= anchor['end_ns']]
    if len(inside) == 1:
        _, _, key, matches, line = inside[0]
        side['business_step'] = dict(key=key, matches=matches, evidence_ref=f"{side['source_id']}#line={line}")


def _attach_frame(side, row, steps):
    anchor = _anchor(row)
    if not anchor or not _contains(side['search'], anchor) or not _contains(side['coverage'], anchor):
        return
    side['frame'] = anchor
    _attach_business_step(side, anchor, steps)
    scope = row['scope']
    window = _range(scope.get('analysis_start_ns'), scope.get('analysis_end_ns'))
    if (rule := scope.get('analysis_window_basis')) and _contains(side['search'], window) and _frame_window_matches(rule, window, anchor):
        side['window'] = dict(window, rule=rule, coverage='complete' if _contains(side['coverage'], window) else 'partial')
        _saved_facts(side, row, window)
    else:
        side['window_missing'] = ('legacy_jank_window_requires_remeasurement' if rule in RETIRED_JANK_WINDOWS
                                  else scope.get('frame_window_reason') or 'original_analysis_window_unavailable')
    saved = _range(row.get('start_ns'), row.get('end_ns'))
    causes = row.get('conclusions') or row.get('analysis_results')
    if (causes and 'conclusions' not in side['facts'] and
            _contains(side['coverage'], saved) and _contains(side['search'], saved)):
        side['facts']['local_causes_by_window'] = dict(window=saved, frame=anchor,
            conclusions=causes, evidence_ref=row['observation_id'])



def prepare_handoff(investigation_id, clips, source_rows, rows, *, period_ms=DEFAULT_JANK_FRAME_PERIOD_MS, alternatives=(), business_steps=None):
    """Use the original measurement scope and the task's existing clip permissions."""
    if _anchor(rows[0]) is None:
        return None
    req = dict(schema=SCHEMA, investigation_id=investigation_id, jank_frame_period_ms=period_ms,
               required_metrics=['main.' + name for name in STATES])
    steps = business_steps or {}
    for clip in clips:
        role, sid = clip['side'], clip['source_id']
        receipt = clip['export_receipt']
        source = source_rows[sid]
        version = source.get('sha256')
        side_rows = rows[:1] if role == 'target' else rows[1:]
        row = next((row for row in side_rows if row['source_id'] == sid), None)
        frame_domain = _frame_domain(row, source)
        platform = frame_domain or next((source[field] for field in ('frame_platform', 'platform')
                                         if source.get(field) in ('aosp', 'android', 'guest', 'harmony', 'openharmony')), None)
        if not platform and role == 'baseline':
            # A mixed source without a saved baseline clue searches the target's callback family.
            platform = _frame_domain(rows[0], source_rows[rows[0]['source_id']])
        if (not version or not platform or not receipt.get('complete')
                or type(receipt.get('start_ns')) is not int or type(receipt.get('end_ns')) is not int):
            return None
        coverage = _range(max(clip['export_start_ns'], receipt['start_ns']), min(clip['export_end_ns'], receipt['end_ns']))
        search = _range(clip['start_ns'], clip['end_ns'])
        side = dict(source_id=sid, source_version=version, path=clip['path'], platform=platform,
                    search=search, coverage=coverage, facts={}, metrics={})
        req[role] = side
        if role == 'baseline':
            selected_anchor = _anchor(row) if row else None
            catalogue_clue = None
            seen = set()
            for candidate in (*rows[1:], *alternatives):
                if candidate.get('source_id') != sid:
                    continue
                candidate_domain = _frame_domain(candidate, source) or platform
                if candidate_domain != platform:
                    continue
                alternative = dict(side, facts={}, metrics={})
                if candidate.get('observation_id'):
                    _attach_frame(alternative, candidate, steps)
                else:
                    # A saved catalogue reference can carry its own business witness
                    # even when no measured baseline observation was retained.
                    anchor = dict(frame_id=candidate['frame_id'], tid=candidate['thread_id'],
                                  start_ns=candidate['start_ns'], end_ns=candidate['end_ns'])
                    if _contains(search, anchor) and _contains(coverage, anchor):
                        alternative['frame'] = anchor
                        _attach_business_step(alternative, anchor, steps)
                anchor = alternative.get('frame')
                if (anchor and row and selected_anchor is None and anchor['tid'] == row['thread_id']
                        and anchor['frame_id'] == (row.get('frame_metrics') or {}).get('vsync_id', row.get('vsync_id'))
                        and row['start_ns'] <= anchor['start_ns'] < anchor['end_ns'] <= row['end_ns']):
                    catalogue_clue = alternative
                    continue
                if (not anchor or anchor == selected_anchor
                        or not (alternative.get('business_step') or alternative['metrics'] or alternative.get('candidates')
                                or len(alternative['facts']) > 1)):
                    continue
                key = (anchor['frame_id'], anchor['tid'], anchor['start_ns'], anchor['end_ns'])
                if key not in seen:
                    seen.add(key)
                    req.setdefault('baseline_alternatives', []).append(alternative)
            if catalogue_clue:
                side.update(catalogue_clue)
        if row:
            _attach_frame(side, row, steps)
        if role == 'target' and 'frame' not in side:
            return None
    function_keys = {item['function'] for role in ('target', 'baseline') if role in req
                     for item in req[role]['facts'].get('function_candidates', ())}
    req['required_metrics'].extend('function.' + key for key in sorted(function_keys))
    return req


def attach_supply_context(request, sources, configuration, execute, cancelled):
    """Measure the original source, including policy changes preceding the exported slice."""
    sides = [request['target']]
    if 'baseline' in request:
        sides.extend([request['baseline'], *request.get('baseline_alternatives', ())])
    for side in sides:
        query = dict(schema='native-summary-frame-scan-request/1', source=sources[side['source_id']],
            configuration=configuration, thread_id=0, **side['search'],
            workbench_clip_start_ns=side['coverage']['start_ns'])
        if frame := side.get('frame'):
            query.update(workbench_frame=frame, workbench_evidence_ref=
                f"{side['source_id']}#frame/{frame['tid']}/{frame['frame_id']}/{frame['start_ns']}")
        measured = execute(query, cancelled=cancelled)
        if caps := measured.get('clip_frequency_caps'):
            side['facts']['clip_frequency_caps'] = caps
        window = measured.get('original')
        if window and _contains(side['coverage'], window):
            if 'window' not in side:
                side['window'] = dict(window, coverage='complete')
                side.pop('window_missing', None)
            # The Agent can retain another comparison window. These observations
            # always identify the original window and their own participants.
            facts = dict(window=window, observations=measured.get('supply_observations', []))
            analysis = measured.get('frame_analysis') or {}
            if supply := analysis.get('supply'):
                facts['supply'] = supply
            for participant in analysis.get('participants', ()):
                frequency = participant.get('frequency_supply') or {}
                if frequency.get('schema') == 'cpu-frequency-supply/1':
                    detail = {key: frequency[key] for key in ('domains', 'total_running_ns',
                        'covered_running_ns', 'active_limit_overlap_ns', 'active_limit_intervals',
                        'limit_saved_ns', 'limit_intervals', 'ramp_saved_ns', 'ramp_intervals',
                        'unexplained_saved_ns', 'sustained_low_saved_ns', 'sustained_low_running_ns')
                        if key in frequency}
                    facts.setdefault('participants', []).append(dict(thread_id=participant['thread_id'],
                        thread_role=participant.get('thread_role'), frequency=detail))
            side['facts']['original_frame_supply'] = facts


def _check_selection(request, receipt):
    if (not isinstance(receipt, dict) or receipt.get('schema') != SCHEMA
            or receipt.get('investigation_id') != request['investigation_id']
            or not receipt.get('receipt_id') or not receipt.get('reason')
            or receipt.get('selection_grade') not in ('matched', 'reference_only', 'unverified')
            or ('baseline' in receipt) != ('baseline' in request)):
        raise ValueError('Codrax frame receipt does not belong to this investigation')
    for role in ('target', 'baseline'):
        if role not in request:
            continue
        side, selected = request[role], receipt[role]
        if any(side[key] != selected.get(key) for key in ('source_id', 'source_version', 'search')):
            raise ValueError('Codrax frame receipt changed source or authorized search')
        anchor = selected.get('frame')
        if anchor and (not _contains(side['search'], anchor) or not _contains(side['coverage'], anchor)):
            raise ValueError('Codrax selected a frame outside its authorized coverage')
        if role == 'target' and anchor != side['frame']:
            raise ValueError('Codrax frame receipt changed the target anchor')
        if role == 'baseline' and not request.get('selection') and receipt.get('baseline_clue') != side.get('frame'):
            raise ValueError('Codrax frame receipt changed the original baseline clue')
    if receipt['selection_grade'] == 'matched':
        baseline = receipt.get('baseline') or {}
        selected_source = next((s for s in (request.get('baseline'), *request.get('baseline_alternatives', ()))
                                if s and s.get('frame') == baseline.get('frame')), {})
        left = request['target'].get('business_step') or {}
        right = selected_source.get('business_step') or {}
        refs = [left.get('evidence_ref'), right.get('evidence_ref')]
        if (not receipt['target'].get('verified') or not baseline.get('verified') or not all(refs)
                or left.get('matches') != 1 or right.get('matches') != 1
                or not left.get('key') or left['key'] != right.get('key')
                or refs != receipt.get('business_step_evidence')):
            raise ValueError('Codrax matched receipt lacks unique business steps on both selected frames')


def bind_final_output(output, handoff, observation_id, *, allow_partial=False):
    artifact = output.get('investigation_json_path')
    payload = json.loads(Path(artifact).read_text('utf-8-sig')) if artifact else {}
    final = payload.get('workbench_frame')
    if not isinstance(final, dict):
        raise ValueError('Codrax final artifact is missing the Workbench frame result')
    selection = final.get('selection')
    gaps = {}
    try:
        _check_selection(handoff, selection)
        if handoff.get('selection') and handoff['selection'] != selection:
            raise ValueError('Codrax final artifact changed the saved selection')
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        if not allow_partial or 'baseline' not in handoff or not isinstance(selection, dict):
            raise
        # A pair can fail independently of the target receipt. Verify that
        # same receipt against the target-only subset of the actual request.
        target_request = {key: value for key, value in handoff.items() if key != 'baseline'}
        target_receipt = {key: value for key, value in selection.items() if key != 'baseline'}
        target_receipt['selection_grade'] = 'unverified'
        _check_selection(target_request, target_receipt)
        if handoff.get('selection') and handoff['selection']['target'] != target_receipt['target']:
            raise ValueError('Codrax final artifact changed the saved target selection') from error
        selection = target_receipt
        gaps['comparison'] = str(error)
    windows = {}
    for role in ('target', 'paired_target', 'baseline'):
        if 'comparison' in gaps and role != 'target':
            continue
        actual = final.get(role)
        expected = handoff.get('target' if role == 'paired_target' else role)
        if actual is None and (expected is None or role == 'paired_target'):
            continue
        if (not isinstance(actual, dict) or expected is None
                or any(actual.get(key) != expected.get(key) for key in ('source_id', 'source_version', 'platform', 'search', 'coverage'))
                or actual.get('frame') != selection['target' if role == 'paired_target' else role].get('frame')):
            reason = 'Codrax final artifact changed frame identity or authorized range'
            if allow_partial and role != 'target':
                gaps['comparison'] = reason
                continue
            raise ValueError(reason)
        window = actual.get('window')
        if window and (not actual.get('frame') or not _contains(expected['search'], window)
                or not _frame_window_matches(window.get('rule'), window, actual['frame'])
                or (window.get('coverage') == 'complete' and not _contains(expected['coverage'], window))):
            reason = 'Codrax final artifact contains an unauthorized measurement range'
            if allow_partial and role != 'target':
                gaps['comparison'] = reason
                continue
            raise ValueError(reason)
        if (window and role != 'paired_target' and expected.get('frame')
                and expected.get('window_missing') in ('legacy_jank_window_requires_remeasurement',
                    'jank_marker_or_unique_same_frame_render_end_unavailable')
                and all(actual['frame'].get(key) == expected['frame'][key] for key in ('frame_id','tid','start_ns','end_ns'))
                and window.get('rule') not in (JANK_MARKER_WINDOW, JANK_MAIN_WINDOW)):
            reason = 'Codrax final artifact substituted a reference window for the original counter window'
            if allow_partial and role != 'target':
                gaps['comparison'] = reason
                continue
            raise ValueError(reason)
        if role == 'target' and (expected.get('window') or {}).get('coverage') == 'complete' and window != expected['window']:
            raise ValueError('Codrax final artifact changed original target measurement range')
        windows[role] = window
    projected = output['investigation_json']
    workbench = {key: value for key, value in final.items() if key in (
        'selection', 'comparison_status', 'comparison_reason', 'impact_threshold_ns',
        'deltas', 'missing', 'candidates', 'primary')}
    if 'comparison' in gaps:
        windows = {'target': windows['target']}
        selection = {key: value for key, value in selection.items() if key != 'baseline'}
        selection['selection_grade'] = 'unverified'
        workbench.update(selection=selection, deltas={}, comparison_status='incomparable',
                         comparison_reason='frame_binding_failed')
    workbench['windows'] = windows
    if final.get('replay') is not None:
        from .frame_issue_receipt import validate_receipt
        try:
            replay = validate_receipt(final['replay'], handoff)
            if replay['status']!='insufficient' and not selection['target'].get('verified'):
                raise ValueError('Codrax replay measurement requires a verified target callback')
            workbench['replay'] = replay
        except (KeyError, TypeError, ValueError) as error:
            if not allow_partial:
                raise
            gaps['replay'] = str(error)
    workbench['metrics'] = {}
    conflicting_metrics = set()
    for role in windows:
        expected = handoff['target' if role == 'paired_target' else role]
        saved = (expected.get('metrics') or {}) if windows[role] == expected.get('window') else {}
        received = final[role].get('metrics') or {}
        metrics = dict(saved) if allow_partial else {}
        if allow_partial and not isinstance(received, dict):
            gaps[f'{role}.metrics'] = 'invalid_metrics'
            conflicting_metrics.update((final.get('deltas') or {}).keys() if isinstance(final.get('deltas'), dict) else ())
            received = {}
        for name, metric in received.items():
            original = saved.get(name) or {}
            if allow_partial and (not isinstance(metric, dict) or (
                    metric.get('value_ns') is not None
                    and (type(metric['value_ns']) is not int or metric['value_ns'] < 0))):
                gaps[f'{role}.{name}'] = 'invalid_metric'
                conflicting_metrics.add(name)
                if original:
                    metrics[name] = original
                continue
            if (allow_partial and original.get('coverage') == metric.get('coverage') == 'complete'
                    and original.get('caliber') == metric.get('caliber')
                    and original.get('value_ns') != metric.get('value_ns')):
                gaps[f'{role}.{name}'] = dict(reason='measurement_disagrees',
                                             workbench_ns=original.get('value_ns'), agent_ns=metric.get('value_ns'))
                conflicting_metrics.add(name)
                metric = original
            metrics[name] = (dict(metric, producer=metric.get('producer') or 'workbench_frame')
                             if metric.get('value_ns') is not None else metric)
        workbench['metrics'][role] = metrics
    if allow_partial and workbench.get('deltas') and not isinstance(workbench['deltas'], dict):
        gaps['deltas'] = 'invalid_deltas'
        workbench['deltas'] = {}
    if allow_partial and workbench.get('deltas'):
        deltas = {}
        for name, delta in workbench['deltas'].items():
            if name in conflicting_metrics:
                continue
            fields = ('target_ns', 'baseline_ns', 'delta_ns')
            if (not isinstance(delta, dict) or not all(type(delta.get(key)) is int for key in fields)
                    or delta['target_ns'] < 0 or delta['baseline_ns'] < 0
                    or delta['delta_ns'] != delta['target_ns'] - delta['baseline_ns']
                    or delta.get('baseline_status') not in ('measured', 'measured_zero', 'assumed_zero')
                    or delta.get('baseline_status') in ('measured_zero', 'assumed_zero') and delta['baseline_ns'] != 0):
                gaps[f'delta.{name}'] = 'invalid_delta'
                continue
            deltas[name] = delta
        workbench['deltas'] = deltas
    workbench['facts'] = {role: final[role].get('facts') or {} for role in windows}
    from .contract_evaluation import measured_paired_deltas
    from .paired_frame_evidence import bind_paired_evidence
    measured = measured_paired_deltas(workbench)
    bind_paired_evidence(final, workbench, handoff, measured, gaps, allow_partial=allow_partial)
    projected['workbench_frame'] = workbench
    if gaps:
        projected['frame_evidence_gaps'] = gaps
    projected['selection_grade'] = selection['selection_grade']
    projected['contract_evaluation'] = dict(
        schema='workbench-frame-evaluation/1', assistance='workbench_handoff',
        investigation_id=handoff['investigation_id'], observation_id=observation_id,
        receipt_id=selection['receipt_id'], measured_paired_deltas=measured)
    verified = {}
    for role in ('target', 'baseline'):
        identity = selection.get(role)
        if identity and identity.get('verified'):
            anchor = identity['frame']
            verified[role] = dict(source_id=identity['source_id'], vsync_id=anchor['frame_id'],
                thread_id=anchor['tid'], start_ns=anchor['start_ns'], end_ns=anchor['end_ns'])
    if len(verified) == 2:
        output['frame_selections'] = {observation_id: dict(verified, status=selection['selection_grade'],
            reason=selection['reason'], receipt_id=selection['receipt_id'], baseline_clue=selection.get('baseline_clue'))}
