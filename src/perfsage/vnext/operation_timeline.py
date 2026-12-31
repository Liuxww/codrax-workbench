"""Read-only projections of measured operation facts. No replay clock in this API."""
from perfsage import native_unit


def read_timeline(source, configuration, *, origin_ns, operation_end_ns, marker_pids,
                  application='', operation='', execution_id='', side='single',
                  observation_ns=None, drawing_tid=0, drawing=None,
                  include_context=False, preceding_work=False, cancelled=lambda: False):
    """Read one source and clock. PID keys are host/guest, harmony or android.

    drawing is one physical lane from drawing_lanes. The caller specifies the
    measured callback thread independently of any guest marker PID.
    """
    start, end = observation_ns or (origin_ns, operation_end_ns)
    query = dict(origin_ns=origin_ns, operation_end_ns=operation_end_ns, side=side,
                 marker_pids=marker_pids, application=application, operation=operation,
                 execution_id=execution_id, drawing_tid=drawing_tid, drawing=drawing,
                 context='all' if include_context else 'selected')
    if preceding_work:
        query['preceding_work']=1
    receipt = native_unit.execute(dict(
        schema='native-summary-frame-scan-request/1', source=source, configuration=configuration,
        start_ns=start, end_ns=end, thread_id=0, operation_behavior_only=True,
        operation_scoped_facts=True, operation_timeline=query), cancelled=cancelled)
    # Older libraries accept the scan request but return the summary's event list.
    if receipt.get('schema') != 'operation-timeline/1':
        raise native_unit.NativeUnitRejected('operation-timeline/1 unavailable in native scan response')
    return receipt


def drawing_lanes(spans):
    """Project a single original physical pair, preserving interval boundaries."""
    head = spans[0]
    sides = ('target', 'baseline')
    if head.get('captures'):
        raise ValueError('joined capture clocks require separate physical drawing lanes')
    lanes = {}
    for index, side in enumerate(sides):
        keys = [side + suffix for suffix in ('_source', '_tid', '_origin_ns')]
        if any(any(row.get(k) != head[k] for k in keys) or row.get(side + '_points')
               for row in spans[1:]):
            raise ValueError('expected one physical drawing lane per side')
        other = sides[1-index]
        peer = dict(source_id=head[other+'_source'], thread_id=head[other+'_tid'],
                    origin_ns=head[other+'_origin_ns'])
        lanes[side] = dict(side=side, source_id=head[keys[0]], thread_id=head[keys[1]], peer=peer,
                           missing=[[gap['start_us'], gap['end_us']] for row in spans
                                    for gap in row.get('missing', ()) if gap['side'] == side],
                           origin_ns=head[keys[2]], duration_us=head['operation_duration_us'][index],
                           stages=[stage for row in spans for stage in row[side]],
                           points=head[side + '_points'])
    return lanes


def compare_timelines(target, baseline, *, cancelled=lambda: False):
    """Send just measured landmarks to the ordered comparison kernel."""
    fields = ('schema', 'source_id', 'platform', 'side', 'application', 'operation',
              'execution_id', 'duration_ns', 'trace_integrity', 'anchors', 'drawing_clock', 'drawing_stages')
    projection = {side: {**{key: row[key] for key in fields}, 'resolved_application': row.get('resolved_application')}
                  for side, row in (('target', target), ('baseline', baseline))}
    return native_unit.execute(dict(schema='native-operation-evidence-comparison-request/1',
                                    operation_timelines=projection), cancelled=cancelled)
