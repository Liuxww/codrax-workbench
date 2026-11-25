"""Reuse the native explicit-window dependency analysis during operation summaries."""
from collections import defaultdict
from contextlib import nullcontext
from html import escape
import logging

from perfsage import native_unit
from .contracts import stable_id
from .native_execution import _request
from .summary_sources import map_summary_queries


LOG = logging.getLogger(__name__)
LONG_SLEEP_NS = 10_000_000


def investigate(plan, waits, check):
    """Return evidence for exact Sleep intervals, batched once per source."""
    by_source = defaultdict(dict)
    for source, thread, wake in waits:
        start, end = wake['start_ns'], wake['end_ns']
        if (end-start < wake.get('detail_min_ns',LONG_SLEEP_NS) or
                (not wake.get('worker_scope') and (wake['state']!=3 or wake['waker_tid']<=0))):
            continue
        by_source[source][thread, start, end] = wake
    measured = {}
    def read_source(item):
        source_id, windows = item
        check()
        borrow = (plan.source_inputs.borrow([source_id], check) if plan.source_inputs is not None
                  else nullcontext(plan.sources))
        try:
            with borrow as prepared:
                source = prepared[source_id]
                configuration = plan.operation_configuration
                config = dict(configuration, jank_detection=dict(configuration['jank_detection'], mode='external'))
                scopes = {stable_id('operation-sleep-window', (source_id, *key)):
                          dict(source_id=source_id, thread_id=key[0],
                               analysis_interval=dict(start_ns=key[1], end_ns=key[2]))
                          for key in windows}
                for observation, scope in scopes.items():
                    scope['observation_id'] = observation
                run_id = stable_id('operation-sleep-investigation', (source_id, list(scopes)))
                manifest = dict(run_id=run_id, config=config, sources=[source], metrics=[],
                                local_scopes=list(scopes.values()), comparison_context={})
                request = _request(manifest, run_id, run_id, native_unit.implementation_identity())
                request['input_assets'] = [source]
                execute = getattr(plan.source_inputs,'execute',native_unit.execute)
                result = execute(request, cancelled=lambda: (check() or False))
        except native_unit.NativeUnitCancelled:
            raise
        except (OSError, RuntimeError, ValueError):
            check()
            LOG.exception('stage=operation_sleep_investigation source_id=%s', source_id)
            return {(source_id, *key): dict(status='source_investigation_failed') for key in windows}
        receipts = {(source_id, *key): dict(status='dependency_unresolved') for key in windows}
        for row in result['analysis']['findings']:
            if row.get('analysis_purpose') != 'explicit_window' or row.get('observation_id') not in scopes:
                continue
            key = row['thread_id'], row['start_ns'], row['end_ns']
            if key in windows:
                receipts[(source_id, *key)] = _project(row['result'], windows[key])
        return receipts

    for receipts in map_summary_queries(plan.source_inputs, read_source, by_source.items()):
        measured.update(receipts)
    return measured


def _project(result, wake):
    start, end = wake['start_ns'], wake['end_ns']
    investigation = result.get('sleep_investigation') or {}
    out = dict(status='dependency_unresolved')
    ranking = [node for node in investigation.get('blocker_ranking', ()) if node.get('direct')]
    if wake.get('worker_scope'):
        blocker = max(ranking,key=lambda row:row['contribution_ns'],default=None)
    else:
        blocker = next((node for node in ranking if node['thread_id']==wake['waker_tid'] and any(
                        span['start_ns'] == start and span['end_ns'] == end and
                        span['contribution_ns'] == end-start
                        for span in node['segment_contributions'])), None)
    if blocker is None:
        return out
    tid = blocker['thread_id']
    wait_ns = blocker['contribution_ns'] if wake.get('worker_scope') else end-start
    out.update(status='blocker_verified',name=blocker['thread_name'],start_ns=start,end_ns=end,
               wait_ns=wait_ns,intervals=blocker['intervals'] if wake.get('worker_scope') else [])
    for cause in (result.get('primary_conclusion') or {}, *result.get('validation_hypotheses', ())):
        detail = cause.get('sleep_detail') or {}
        root = detail.get('root_cause') or {}
        if (detail.get('blocker_thread_id') != tid or detail.get('observed_dependency_contribution_ns') != wait_ns
                or root.get('status') != 'supported'):
            continue
        local = root.get('local_root_cause') or root
        out.update(status='root_verified', mechanism=local.get('mechanism'), point=root.get('function'),
                   function_ns=(root.get('function_detail') or {}).get('exclusive_running_ns'),
                   runnable_ns=((local.get('priority_detail') or {}).get('runnable_observations') or {}).get('measured_runnable_ns'))
        break
    return out


def root_text(evidence):
    if evidence.get('point') and evidence.get('function_ns'):
        return (f'等待期间，对方在 <code>{escape(evidence["point"])}</code> 上运行 '
                f'{evidence["function_ns"]/1e6:.3f} ms。')
    if evidence.get('runnable_ns'):
        return f'等待期间，对方等 CPU {evidence["runnable_ns"]/1e6:.3f} ms。'
    if evidence.get('mechanism') == 'cpu_supply':
        return '等待期间，对方的 CPU 供给受限。'
    return '已核实该段的阻塞线程，Trace 未确认对方为何延迟。'
