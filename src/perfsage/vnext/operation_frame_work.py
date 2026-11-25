"""Compare the work windows of the frame candidates admitted by step three."""
from collections import defaultdict
from contextlib import nullcontext
import json

from perfsage import native_unit
from .contracts import stable_id
from .operation_radar import investigate_capture
from .summary_sources import map_summary_queries


def detail_window_min_ns(frame):
    """Smallest integer window satisfying min(1% of full frame, 1 ms)."""
    return min((frame['end_ns']-frame['start_ns']+99)//100,1_000_000)


def _reference_context(plan, identity, focal, stage, review):
    sid = focal['source_id']
    first, last = focal['start_ns'], focal['end_ns']
    occurrence = [item for item in plan.reference_scopes.get(sid, ())
                  if item['execution_id'] == str(review['execution_id'])
                  and item['windows'][sid][0] <= first < last <= item['windows'][sid][1]]
    operation = occurrence[0] if len(occurrence) == 1 else None
    scope = operation or stage
    saved = plan.saved_operation_references.get(identity, ())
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
                str(source_identity.get('test_case_execution_id')) != str(review['execution_id']) or
                str(frame.get('execution_id',review['execution_id'])) != str(review['execution_id'])):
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


def build_frame_work_comparison(plan, check, *, frame_reviews=None, saved_work=None, previous_work=None):
    """Return step-four rows and bounded evidence locations for resource queries.

    `saved_work` maps (source, thread, frame start, frame ID, stage start,
    stage end) to the original native frame-work receipt, within this plan's
    frozen sources. Unavailable frames and candidate windows stay visible.
    """
    if frame_reviews is None:
        receipt = json.loads((plan.directory / 'operation-frame-candidate-review.json').read_text('utf8'))
        if receipt['input_sha256'] != plan.input_sha256:
            raise ValueError('frame candidate review belongs to different operation facts')
        frame_reviews = receipt['rows']
    saved = {} if saved_work is None else dict(saved_work)
    by_source = defaultdict(dict)
    stages_by_source = defaultdict(list)
    for stage in plan.admitted_stages or ():
        for sid in stage['windows']:
            stages_by_source[sid].append(stage)
    known = {(row['source_id'], row['thread_id'], row['start_ns'], plan.frame(identity)['vsync_id']): identity
             for identity, row in plan.rows.items()}
    rows = []
    for review in frame_reviews:
        check()
        identity = review['observation_id']
        focal = plan.rows.get(identity)
        if focal is None:
            focal = plan.reference_frames[identity]
        sid = focal['source_id']
        matching_stages = [stage for stage in stages_by_source[sid]
                           if stage['execution_id'] == review['execution_id']
                           and stage['windows'][sid][0] <= focal['start_ns'] < focal['end_ns']
                           <= stage['windows'][sid][1]]
        row = dict(observation_id=identity, execution_id=review['execution_id'], side=review['side'],
                   frame_id=review['frame_id'], decision=review['decision'], candidates=[],
                   detail_min_ns=detail_window_min_ns(focal),
                   focal=dict(observation_id=identity, frame_id=review['frame_id'], side=review['side'],
                              source_id=sid, thread_id=focal['thread_id'], start_ns=focal['start_ns'],
                              end_ns=focal['end_ns'], state=1),
                   gaps=[], status='unavailable')
        admitted = review['admitted']
        stage = matching_stages[0] if len(matching_stages) == 1 else None
        if review['side']=='target' and identity in getattr(plan,'reference_frames', {}):
            if stage is not None and admitted and review.get('matching_scope') != 'same_operation_stage':
                level = 'strict_frame' if review['decision']=='retain' else 'verified_frame_group'
                opposite = next(source for source in stage['windows'] if source!=sid)
                used = {(frame.get('source_id',opposite),frame['frame_id'],frame['start_ns'],frame['end_ns'])
                        for frame in admitted}
                unused = [dict(source_id=frame['source_id'],thread_id=frame['thread_id'],frame_id=frame['frame_id'],
                               start_ns=frame['start_ns'],end_ns=frame['end_ns'],reason='native_verified_control_preferred')
                          for frame in plan.saved_operation_references.get(identity, ())
                          if (frame['source_id'],frame['frame_id'],frame['start_ns'],frame['end_ns']) not in used]
                row['reference'] = dict(level=level,reason='native_verified_control',unused_candidates=unused)
            else:
                scope, controls, reference = _reference_context(plan,identity,focal,stage,review)
                if stage is not None and not controls and review.get('point_comparisons'):
                    row['reference'] = dict(reference,level='shared_points',reason='whole_frame_identity_unverified')
                else:
                    stage, admitted = scope, controls
                    row.update(reference=reference,reference_context_only=True,decision='reference_only')
        if review.get('matching_scope') == 'same_operation_stage' and not row.get('reference_context_only'):
            row['stage_comparison_note'] = review['verification_reason']
        rows.append(row)
        if stage is None:
            row['gaps'].append('unique_admitted_stage_unavailable')
            continue
        row['stage_index'] = stage['index']
        row['stage_windows'] = stage['windows']
        if not admitted and not row.get('reference_context_only'):
            if review.get('point_comparisons'):
                row['point_comparisons'] = review['point_comparisons']
                row['status'] = 'shared_points_only'
                row['gaps'].append('whole_frame_identity_unverified')
            else:
                row['gaps'].append('no_verified_control')
            continue
        other = next((source for source in stage['windows']
                      if plan.sources[source]['side'] != review['side']), None)
        if other is None and not row.get('reference_context_only'):
            row['gaps'].append('opposite_stage_source_unavailable')
            continue
        stage_threads = getattr(plan, 'stage_application_review_threads', {})
        control_thread = stage_threads.get((stage['execution_id'], stage['index'], other))
        controls = [(other, candidate.get('thread_id') or control_thread or plan.application_review_threads.get(other),
                     candidate['start_ns'], candidate['end_ns'], candidate['frame_id'], candidate.get('state'),
                     None) for candidate in admitted]
        members = [(sid, focal['thread_id'], focal['start_ns'], focal['end_ns'], review['frame_id'], 1, identity)]
        for source, thread, start, end, frame_id, state, observed in members + controls:
            lo, hi = stage['windows'][source]
            observed = observed or known.get((source, thread, start, frame_id))
            frame = dict(source_id=source, side=plan.sources[source]['side'], thread_id=thread,
                         start_ns=start, end_ns=end, frame_id=frame_id, state=state, observation_id=observed)
            work_start = start
            if source == sid:
                row['focal'] = frame
                # The report may begin a radar frame before its doFrame marker.
                # Only a stage-reviewed marker of this observation can open the
                # native work window. Keep the original report identity and span.
                if 'focal_start_ns' in review and not row.get('reference_context_only'):
                    marker = review['focal_start_ns']
                    close = review['focal_end_ns']
                    if review['focal_thread_id'] != thread or not (start <= marker < end and lo <= marker < close <= hi):
                        frame['gap'] = 'reviewed_focal_scope_mismatch'
                        continue
                    work_start = marker
            else:
                row['candidates'].append(frame)
            if thread is None or not lo <= start < end <= hi:
                frame['gap'] = 'frame_scope_unavailable'
                continue
            key = (source, thread, work_start, frame_id, lo, hi)
            frame['work_id'] = stable_id('operation-frame-work', key)
            minimum=row['detail_min_ns']
            if key in saved and saved[key].get('detail_min_ns',0)<=minimum:
                continue
            request=by_source[source].setdefault(key,dict(id=frame['work_id'],thread_id=thread,start_ns=work_start,
                frame_id=frame_id,stage_start_ns=lo,stage_end_ns=hi,detail_min_ns=minimum))
            request['detail_min_ns']=min(request['detail_min_ns'],minimum)

    minimums={item['id']:item['detail_min_ns'] for requests in by_source.values() for item in requests.values()}
    measurements = {stable_id('operation-frame-work', key): value for key, value in saved.items()
                    if value.get('detail_min_ns',0)<=minimums.get(stable_id('operation-frame-work',key),1_000_000)}
    source_windows = {source: [min(key[-2] for key in items), max(key[-1] for key in items)]
                      for source, items in by_source.items()}
    if previous_work and previous_work.get('schema') == 'operation-frame-work-comparison/1':
        previous_windows = previous_work.get('source_windows', {})
        for row in previous_work['rows']:
            for frame in (row['focal'], *row['candidates']):
                source = frame['source_id']
                if (source in source_windows and previous_windows.get(source) == source_windows[source]
                        and (work := frame.get('work')) is not None
                        and work.get('detail_min_ns',0)<=minimums.get(frame['work_id'],1_000_000)):
                    measurements.setdefault(frame['work_id'], work)

    cancelled = lambda: (check() or False)
    source_gaps = {}
    inputs = getattr(plan, 'source_inputs', None)
    def measure(item):
        source, items = item
        check()
        borrowed = inputs.borrow([source], check) if inputs is not None else nullcontext(plan.sources)
        try:
            with borrowed as sources:
                result = investigate_capture(sources[source], plan.operation_configuration, plan.operation['app_name'],
                    *source_windows[source], plan.directory,
                    frames=[], work_frames=items, bounded=True, cancelled=cancelled,
                    source_inputs=inputs)
        except native_unit.NativeUnitCancelled:
            raise
        except (OSError, ValueError, RuntimeError) as error:
            check()
            return source, None, str(error)
        return (source, result['frame_work'], None) if result['status'] == 'measured' else (source, None, result['reason'])

    pending = ((source, missing) for source, items in by_source.items()
               if (missing := [item for item in items.values() if item['id'] not in measurements]))
    for source, measured, gap in map_summary_queries(inputs, measure, pending):
        if measured is not None:
            measurements.update((item['id'],dict(item,detail_min_ns=minimums[item['id']])) for item in measured)
        else:
            source_gaps[source] = gap

    pairs = []
    for row in rows:
        if not row['candidates'] and not row.get('reference_context_only'):
            continue
        for frame in [row['focal'], *row['candidates']]:
            work = measurements.get(frame.get('work_id'))
            if work is None:
                frame.setdefault('gap', 'frame_work_unavailable')
                if frame['source_id'] in source_gaps:
                    frame['detail'] = source_gaps[frame['source_id']]
                row['gaps'].append(frame['gap'])
                continue
            if work['state'] != frame['state'] and frame['state'] is not None:
                frame['gap'] = 'saved_detector_disagrees'
                row['gaps'].append(frame['gap'])
                continue
            frame['work'] = work
        focal = row['focal']
        if row.get('reference_context_only'):
            row['status'] = 'reference_observed' if 'work' in focal and all(
                'work' in frame for frame in row['candidates']) else 'partial' if 'work' in focal else 'unavailable'
            continue
        if 'work' in focal:
            pairs.append(dict(id=row['observation_id'], focal=focal['work'],
                              focal_thread_id=focal['thread_id'],
                              candidates=[frame.get('work', {}) for frame in row['candidates']],
                              candidate_thread_ids=[frame['thread_id'] for frame in row['candidates']]))
        row['dual_jank'] = (len(row['candidates']) == 1 and row['candidates'][0]['state'] == 1)
        if row['dual_jank']:
            row['reference_only_for_count'] = True
            row['reciprocal_pair'] = stable_id('operation-frame-work-reciprocal',
                sorted((frame['source_id'], frame['thread_id'], frame['start_ns'], frame['frame_id'])
                       for frame in (focal, row['candidates'][0])))
    comparisons = {}
    if pairs:
        admission = getattr(getattr(plan, 'source_inputs', None), 'compute_admission', None)
        with admission.acquire(1,check) if admission is not None else nullcontext():
            result = native_unit.execute(dict(schema='native-operation-evidence-comparison-request/1',
                operation_frame_work_pairs=pairs), cancelled=cancelled)
        comparisons = {item['id']: item for item in result['rows']}
    focus = {}
    for row in rows:
        comparison = comparisons.get(row['observation_id'])
        if comparison is None:
            continue
        row['comparison'] = comparison
        minimum=row['detail_min_ns']
        row['status'] = ('measured' if all(comparison[phase]['status'] == 'measured'
                                          for phase in ('before_frame', 'in_frame')) else 'partial')
        frames = [row['focal'], *row['candidates']]
        for milestone in comparison.get('milestones', ()):
            if 'duration' not in milestone:
                continue
            wall = milestone['duration']
            if milestone['status'] == 'measured':
                running = milestone['scheduler']['running_ns']
                cpu_lower = running['focal_ns'] - running['max_ns']
            else:
                cpu_lower = milestone.get('scheduler_bounds', {}).get('running_ns', {}).get('delta_lower_ns', 0)
            if wall['focal_ns'] <= wall['max_ns'] or cpu_lower <= 0:
                continue
            if any(window['end_ns']-window['start_ns']<minimum
                   for window in [milestone['focal'],*milestone['candidates']]):
                continue
            for frame, window in zip(frames, [milestone['focal'], *milestone['candidates']], strict=True):
                start, end = window['start_ns'], window['end_ns']
                key = (frame['work_id'], 'milestone', start, end, milestone['id'])
                focus[key] = dict(source_id=frame['source_id'], thread_id=frame['thread_id'],
                    observation_id=frame['observation_id'], frame_id=frame['frame_id'],
                    execution_id=row['execution_id'], stage_index=row['stage_index'], phase='in_frame',
                    start_ns=start, end_ns=end, name=milestone['id'], reason='aligned_frame_milestone',
                    evidence={name: window[name] for name in ('start_point','end_point','start_line','end_line','line_basis')})
        for frame in frames:
            for phase in ('before_frame', 'in_frame'):
                window = frame.get('work', {}).get(phase)
                if not window:
                    continue
                owner = dict(source_id=frame['source_id'], thread_id=frame['thread_id'],
                             observation_id=frame['observation_id'], frame_id=frame['frame_id'], phase=phase,
                             execution_id=row['execution_id'], stage_index=row['stage_index'])
                for edge in window.get('wakeup_observations', ()):
                    if (window['start_ns'] <= edge['start_ns'] < edge['end_ns'] <= window['end_ns']
                            and edge['end_ns']-edge['start_ns']>=minimum):
                        key = (frame['work_id'], phase, edge['start_ns'], edge['end_ns'], 'wakeup')
                        focus[key] = dict(owner, start_ns=edge['start_ns'], end_ns=edge['end_ns'],
                                          reason='closing_wakeup_origin_unconfirmed', evidence=edge)
                for link in window.get('dependency_records', ()):
                    for interval in link.get('relationship', {}).get('intervals', ()):
                        start, end = interval['start_ns'], interval['end_ns']
                        if end-start<minimum:
                            continue
                        key = (frame['work_id'], phase, start, end, 'dependency', link['id'])
                        focus[key] = dict(owner, start_ns=start, end_ns=end, reason='dependency_interval',
                                          family=link['family'], worker_tid=link.get('worker_tid'),
                                          evidence_ref=link['id'])
                if frame is row['focal']:
                    for change in comparison[phase].get('work', ()):
                        if (change.get('delta_ns') or 0) <= 0:
                            continue
                        for start, end in change.get('focal_intervals') or ():
                            if end-start<minimum:
                                continue
                            key = (frame['work_id'], phase, start, end, change['name'], change['state'])
                            focus[key] = dict(owner, start_ns=start, end_ns=end, reason='work_delta',
                                              name=change['name'], state=change['state'])
                    for state, delta in comparison[phase].get('scheduler', {}).items():
                        if (delta.get('delta_ns') or 0) <= 0:
                            continue
                        for start, end in window.get('operation_scheduler_intervals', {}).get(state, ()):
                            if end-start<minimum:
                                continue
                            key = (frame['work_id'], phase, start, end, state)
                            focus[key] = dict(owner, start_ns=start, end_ns=end,
                                              reason='scheduler_delta', state=state)
    return dict(schema='operation-frame-work-comparison/1', rows=rows, focus_windows=list(focus.values()),
                source_windows=source_windows)
