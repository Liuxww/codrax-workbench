"""Deterministic operation radar screening and bounded evidence queries."""
from pathlib import Path
from tempfile import TemporaryDirectory

from perfsage import native_unit
from perfsage.native_trace_text import export_frame_window


def catalogue(source, configuration, application, start_ns, end_ns, cancelled=lambda: False):
    return native_unit.execute(dict(schema='native-summary-frame-scan-request/1',
        source=source, configuration=configuration, catalogue_application=application,
        start_ns=start_ns, end_ns=end_ns, thread_id=0), cancelled=cancelled)


def investigate_capture(source, configuration, application, start_ns, end_ns, scratch,
                        *, frames=None, windows=None, cancelled=lambda: False):
    """Load the relevant source once and let the kernel query all requested frames."""
    request = dict(schema='native-summary-frame-scan-request/1',
        source=source, configuration=configuration, catalogue_application=application,
        start_ns=start_ns, end_ns=end_ns, thread_id=0, exhaustive_operation=True)
    if frames is not None:
        request['operation_frame_requests'] = frames
    if windows is not None:
        request['operation_reference_windows'] = windows
    if source['format'] in ('openharmony_sys_export', 'trace_streamer_db', 'perfetto_sqlite_export'):
        result = native_unit.execute(request, cancelled=cancelled)
    else:
        with TemporaryDirectory(dir=scratch) as directory:
            clip = Path(directory) / 'operation.ftrace'
            exported = export_frame_window(source, clip, start_ns, end_ns, cancelled=cancelled)
            if not exported['complete']:
                return dict(status='investigation_incomplete', reason='incomplete_export')
            request['source'] = dict(source, path=str(clip), format='text_ftrace')
            result = native_unit.execute(request, cancelled=cancelled)
    if any('investigations' not in sequence or
           ((frames or windows is None) and 'detector_rows' not in sequence)
           for sequence in result['sequences']):
        raise native_unit.NativeUnitUnavailable('native library does not support operation investigations')
    return dict(result, status='measured')


def operation_frames(catalogue_result, start_ns, end_ns):
    """Retain actual application lifetimes and frame ownership."""
    return [dict(thread_id=sequence['thread_id'],
                 incomplete_frame_markers=sequence['incomplete_frame_markers'],
                 frames=[frame for frame in sequence['frames'] if start_ns <= frame[1] < end_ns])
            for sequence in catalogue_result['sequences']]


def candidates(samples, cancelled=lambda: False):
    """Compare execution rates, so more executions do not imply a regression."""
    return native_unit.execute(dict(schema='native-operation-evidence-comparison-request/1',
        radar_samples=samples), cancelled=cancelled)['candidates']


def phase_references(captures, cancelled=lambda: False):
    return native_unit.execute(dict(schema='native-operation-evidence-comparison-request/1',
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


def compare_windows(target, baseline, cancelled=lambda: False):
    results = (target, baseline)
    comparison = native_unit.execute(dict(schema='native-operation-evidence-comparison-request/1',
        records=[dict(row, side=side, id=row['source_id']) for side, row in
                 zip(('target', 'baseline'), results)]), cancelled=cancelled)
    states = [row for row in comparison['metrics'] if row['delta_ns'] > baseline['unmeasured_ns']]
    state = max(states, key=lambda row: row['delta_ns'], default=None)
    slices = []
    if state:
        slices = native_unit.execute(dict(schema='native-operation-evidence-comparison-request/1',
            records=[], state_metric=state['metric'], baseline_unmeasured_ns=baseline['unmeasured_ns'],
            state_slices=[row['slices'] for row in results]), cancelled=cancelled)['state_slices']
    return dict(status='measured', target=target, baseline=baseline, state=state, increases=slices)
