"""Deterministic operation radar screening and bounded evidence queries."""
from pathlib import Path
from contextlib import nullcontext
from tempfile import TemporaryDirectory

from perfsage import native_unit
from perfsage.native_trace_text import TraceWindowEmpty, export_frame_window, export_window
from .execution_control import check_cancelled
from .summary_sources import uncached_summary_executor


def _export_operation_window(inputs, source, output, start, end, *, bounded, cancelled):
    try:
        if (shared_export := getattr(inputs, 'export', None)) is not None:
            return shared_export(source,output,start,end,bounded=bounded,cancelled=cancelled)
        export=export_window if bounded else export_frame_window
        return export(source,output,start,end,cancelled=cancelled)
    except TraceWindowEmpty:
        return None


def collect_operation_captures(inputs, bounds, application, cancelled, *, operation_boundaries=None,
                               landmarks_without_store=False, behavior=True, startup_frames=None,
                               startup_evidence=None, behavior_receipts=None):
    """Read one covered interval per source in its native Trace clock."""
    check = lambda: check_cancelled(cancelled)
    captures = []
    shared = behavior and getattr(inputs, 'shared_store', False)
    for identity, (start, end) in bounds.items():
        if behavior_receipts is not None and (result := behavior_receipts.get((identity,start,end))) is not None:
            check()
            if result.get('schema')=='native-operation-trace-gap/1':
                return dict(schema='operation-event-alignment-gap/1',source_id=identity,reason=result['reason'])
            side=inputs.sources[identity]['side']
            capture=dict(result,source_id=identity,side=side)
            if 'startup_frame_evidence' in capture:
                frames=capture.pop('startup_frame_evidence')
                if identity not in startup_evidence:
                    startup_evidence.setdefault(identity,
                        [dict(frame,source_id=identity,side=side) for frame in frames])
            if operation_boundaries is not None:
                capture['operation_boundaries']=operation_boundaries[identity]
            captures.append(capture)
            continue
        scratch_context = nullcontext() if shared or landmarks_without_store else TemporaryDirectory(dir=inputs.run)
        with inputs.borrow([identity], check) as sources, scratch_context as scratch:
            check()
            source = sources[identity]
            scan_startup = startup_frames and identity in startup_frames and identity not in startup_evidence
            native_landmarks = source['format'] in ('text_ftrace', 'openharmony_sys')
            if landmarks_without_store and not native_landmarks:
                return dict(schema='operation-event-alignment-gap/1', source_id=identity,
                            reason='operation_behavior_followup_pending')
            if not shared and not landmarks_without_store and native_landmarks and not scan_startup:
                clip = Path(scratch) / (source['side'] + '.ftrace')
                exported = _export_operation_window(inputs,source,clip,start,end,bounded=True,cancelled=cancelled)
                if exported is None:
                    return dict(schema='operation-event-alignment-gap/1',source_id=identity,
                                reason='operation_window_no_trace_events') if behavior else None
                if not exported['complete']:
                    return None
                source = dict(source, path=str(clip), format='text_ftrace')
            request = dict(schema='native-summary-frame-scan-request/1', source=source,
                           configuration=inputs.configuration, start_ns=start, end_ns=end, thread_id=0)
            if scan_startup:
                request['startup_frames'] = startup_frames[identity]
            if behavior:
                request['operation_behavior_only'] = True
                if shared and native_landmarks and not landmarks_without_store:
                    request['operation_scoped_facts'] = True
            else:
                request.update(catalogue_application=application, operation_landmarks_only=True)
            if shared and not landmarks_without_store:
                execute = inputs.execute
            else:
                catalogue = getattr(inputs,'execute_catalogue',None) if shared else None
                execute = catalogue or uncached_summary_executor(inputs)
            try:
                result = execute(request, cancelled=cancelled)
            except native_unit.NativeUnitRejected:
                if not landmarks_without_store:
                    raise
                return dict(schema='operation-event-alignment-gap/1', source_id=identity,
                            reason='operation_behavior_followup_pending')
            if result.get('schema') == 'native-operation-trace-gap/1':
                return dict(schema='operation-event-alignment-gap/1',source_id=identity,reason=result['reason'])
            if behavior:
                if 'startup_frame_evidence' in result:
                    startup_evidence[identity] = [dict(frame, source_id=identity, side=source['side'])
                                                  for frame in result.pop('startup_frame_evidence')]
                captures.append(dict(result, source_id=identity, side=source['side']))
                if operation_boundaries is not None:
                    captures[-1]['operation_boundaries'] = operation_boundaries[identity]
                continue
            if (result.get('trace_integrity') or {}).get('status') == 'loss_observed':
                return None
            captures.append(dict(result,source_id=identity,side=source['side']))
    return captures


def align_operation_events(inputs, target, baseline, bounds, application, check, *, behavior=False,
                           operation_boundaries=None, landmarks_without_store=False, startup_frames=None,
                           startup_evidence=None, behavior_receipts=None, operation_alignment=None):
    """Query only the operation's event landmarks on both sides."""
    cancelled = lambda: (check() or False)
    captures = collect_operation_captures(inputs, {sid:bounds[sid] for sid in (target,baseline)},
        application, cancelled, operation_boundaries=operation_boundaries,
        landmarks_without_store=landmarks_without_store, behavior=behavior,
        **(dict(behavior_receipts=behavior_receipts) if behavior_receipts is not None else {}),
        **(dict(startup_frames=startup_frames,startup_evidence=startup_evidence) if startup_frames else {}))
    if not isinstance(captures,list):
        return captures
    if behavior:
        if operation_alignment:
            pairs = []
            for lane in operation_alignment:
                if 'capture_pairs' in lane:
                    if [target, baseline] not in lane['capture_pairs']:
                        continue
                    lane = dict(lane, **{
                        side: next(part for part in lane[side]['captures'] if part['source_id'] == source)
                        for side, source in (('target', target), ('baseline', baseline))})
                if ((lane.get('target') or {}).get('source_id') == target and
                        (lane.get('baseline') or {}).get('source_id') == baseline):
                    pairs.append(lane)
            captures[0]['operation_alignment'] = pairs
        return uncached_summary_executor(inputs)(dict(schema='native-operation-evidence-comparison-request/1',
            operation_behavior=captures, operation_application=application), cancelled=cancelled)
    comparison = uncached_summary_executor(inputs)(dict(schema='native-operation-evidence-comparison-request/1',
        operation_landmarks=[capture['landmarks'] for capture in captures]), cancelled=cancelled)
    return dict(comparison, application_observed={capture['side']:capture['application_observed']
                                                 for capture in captures})


def catalogue(source, configuration, application, start_ns, end_ns, cancelled=lambda: False):
    return native_unit.execute(dict(schema='native-summary-frame-scan-request/1',
        source=source, configuration=configuration, catalogue_application=application,
        start_ns=start_ns, end_ns=end_ns, thread_id=0), cancelled=cancelled)


def investigate_capture(source, configuration, application, start_ns, end_ns, scratch,
                        *, frames=None, windows=None, work_frames=None, binder_requests=None,
                        defer_binder_downstream=False, bounded=False, cancelled=lambda: False,
                        source_inputs=None):
    """Load the relevant source once and let the kernel query all requested frames."""
    request = dict(schema='native-summary-frame-scan-request/1',
        source=source, configuration=configuration, catalogue_application=application,
        start_ns=start_ns, end_ns=end_ns, thread_id=0, exhaustive_operation=True)
    if frames is not None:
        request['operation_frame_requests'] = frames
    if windows is not None:
        request['operation_reference_windows'] = windows
    if work_frames is not None:
        request['operation_work_frames'] = work_frames
        if defer_binder_downstream:
            request['defer_binder_downstream'] = True
    if binder_requests is not None:
        del request['exhaustive_operation'], request['catalogue_application']
        request['operation_binder_downstream_requests'] = binder_requests
    if getattr(source_inputs, 'shared_store', False):
        result = source_inputs.execute(request, cancelled=cancelled)
        if result.get('schema') == 'native-operation-trace-gap/1':
            return dict(status='investigation_incomplete',reason=result['reason'])
    elif source['format'] in ('openharmony_sys_export', 'trace_streamer_db', 'perfetto_sqlite_export'):
        result = uncached_summary_executor(source_inputs)(request, cancelled=cancelled)
    else:
        with TemporaryDirectory(dir=scratch) as directory:
            clip = Path(directory) / 'operation.ftrace'
            exported = _export_operation_window(source_inputs,source,clip,start_ns,end_ns,
                                                bounded=bounded,cancelled=cancelled)
            if exported is None:
                return dict(status='investigation_incomplete',reason='operation_window_no_trace_events')
            if not exported['complete']:
                return dict(status='investigation_incomplete', reason='incomplete_export')
            request['source'] = dict(source, path=str(clip), format='text_ftrace')
            if work_frames is not None or binder_requests is not None:
                for key in ('sha256', 'size_bytes', 'file_identity', 'cache_directory', 'fact_path'):
                    request['source'].pop(key, None)
            result = uncached_summary_executor(source_inputs)(request, cancelled=cancelled)
    if binder_requests is not None:
        if result.get('schema') != 'native-operation-binder-downstream/1':
            raise native_unit.NativeUnitUnavailable('native library does not support Binder downstream queries')
        return dict(result, status='measured')
    if any('investigations' not in sequence or
           ((frames or windows is None and work_frames is None) and 'detector_rows' not in sequence)
           for sequence in result['sequences']):
        raise native_unit.NativeUnitUnavailable('native library does not support operation investigations')
    if work_frames is not None and 'frame_work' not in result:
        raise native_unit.NativeUnitUnavailable('native library does not support operation frame work windows')
    return dict(result, status='measured')


def operation_frames(catalogue_result, start_ns, end_ns):
    """Retain actual application lifetimes and frame ownership."""
    return [dict(thread_id=sequence['thread_id'],
                 incomplete_frame_markers=sequence['incomplete_frame_markers'],
                 frames=[frame for frame in sequence['frames'] if start_ns <= frame[1] < end_ns])
            for sequence in catalogue_result['sequences']]


def candidates(samples, cancelled=lambda: False, *, inputs=None):
    """Compare execution rates, so more executions do not imply a regression."""
    return uncached_summary_executor(inputs)(dict(schema='native-operation-evidence-comparison-request/1',
        radar_samples=samples), cancelled=cancelled)['candidates']


def phase_references(captures, cancelled=lambda: False, *, inputs=None):
    return uncached_summary_executor(inputs)(dict(schema='native-operation-evidence-comparison-request/1',
        phase_captures=captures), cancelled=cancelled)['references']


def window_measurement(window, receipt):
    scheduler = receipt['operation_scheduler']
    duration = window['end_ns'] - window['start_ns']
    if not 0 < scheduler['covered_ns'] <= duration:
        return None
    return dict(scheduler, **window, unmeasured_ns=duration-scheduler['covered_ns'],
                slices=receipt['operation_state_slices'],
                callbacks=receipt.get('operation_callback_observations', []),
                art=receipt.get('operation_art_observations'))


def inspect_pair(target, baseline, configuration, scratch, cancelled=lambda: False):
    """Query two same-phase intervals with the existing native evidence accounting."""
    results = []
    with TemporaryDirectory(dir=scratch) as directory:
        for label, observation in (('target', target), ('baseline', baseline)):
            source, tid, start, end = observation
            clip = Path(directory) / (label + '.ftrace')
            exported = export_frame_window(source, clip, start, end, cancelled=cancelled)
            if not exported['complete']:
                return dict(status='incomplete_export', side=label)
            receipt = native_unit.execute(dict(schema='native-summary-frame-scan-request/1',
                source=dict(source, path=str(clip), format='text_ftrace'), configuration=configuration,
                thread_id=tid, start_ns=start, end_ns=end, operation_context_only=True,
                operation_evidence=True), cancelled=cancelled)
            window = dict(start_ns=start,end_ns=end,source_id=source['source_id'],thread_id=tid)
            measured = window_measurement(window, receipt)
            if (receipt.get('trace_integrity') or {}).get('status') == 'loss_observed' or measured is None:
                return dict(status='incomplete_scheduler', side=label)
            results.append(measured)
    return compare_windows(*results, cancelled=cancelled)


def compare_windows(target, baseline, cancelled=lambda: False, *, inputs=None):
    results = (target, baseline)
    execute = uncached_summary_executor(inputs)
    comparison = execute(dict(schema='native-operation-evidence-comparison-request/1',
        records=[dict(row, side=side, id=row['source_id']) for side, row in
                 zip(('target', 'baseline'), results)]), cancelled=cancelled)
    states = [row for row in comparison['metrics'] if row['delta_ns'] > baseline['unmeasured_ns']]
    state = max(states, key=lambda row: row['delta_ns'], default=None)
    slices = []
    if state:
        slices = execute(dict(schema='native-operation-evidence-comparison-request/1',
            records=[], state_metric=state['metric'], baseline_unmeasured_ns=baseline['unmeasured_ns'],
            state_slices=[row['slices'] for row in results]), cancelled=cancelled)['state_slices']
    return dict(status='measured', target=target, baseline=baseline, state=state, increases=slices)
