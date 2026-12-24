"""Collect stage resource background and bounded frame or dependency evidence."""
from collections import defaultdict
from html import escape
import logging

from perfsage import native_unit
from ..analysis.result_formatting import io_object_label
from .contracts import stable_id
from .operation_behavior_report import frame_scope_label, stage_interval_label, trace_endpoint_label
from .platform_scope import source_platform
from .summary_sources import map_summary_queries, uncached_summary_executor

LOG = logging.getLogger(__name__)
DIMENSIONS = {
    'system_cpu': '整机 CPU 与后台',
    'application_cpu': '应用 CPU 与调度',
    'frequency_thermal': '频点、温度与限频',
    'storage_io': '存储 I/O',
    'memory': '内存压力与回收',
    'interrupts': '中断与软中断',
    'ipc': '系统服务与 IPC',
    'display': 'GPU、合成与显示',
}
METRICS = {
    'busy_ns': '忙碌时间',
    'idle_ns': '空闲时间',
    'observed_ns': '调度已覆盖时间',
    'thread_running_ns': '任务运行时间',
    'running_ns': '应用运行时间',
    'running_cpu_ns': '应用分核运行时间',
    'runnable_ns': '应用等待 CPU',
    'app_io_wait_ns': '应用 I/O 等待',
    'frequency_residence_ns': '频点驻留时间',
    'cap_residence_ns': '频率上限驻留时间',
    'shell_temperature_residence_ns': '壳温测点驻留时间',
    'device_service_ns': '已关联设备请求的区间累计',
    'device_completions': '已关联设备请求的完成次数',
    'explicit_application_span_ns': '应用线程的回收或规整点位时间',
    'cpu_handler_ns': '同核同类中断处理的并集时长',
    'handler_starts': '观测到的中断处理起点数',
    'delivery_ns': 'Binder 送达时长累计',
    'delivered_transactions': '已配对 Binder 送达端点数',
    'present_signals': '已观测送显信号数',
}
FRAME_RELATIONS = {
    'eligible_cpus_busy': '长 Runnable 期间可运行核全忙',
    'direct_run_overlap': '同核直接接替者的首次 Running 重叠',
    'running_ns': '关键线程 Running',
    'runnable_ns': '关键线程 Runnable',
    'runnable_without_competitor': '关键线程等待 CPU',
    'function_running': '关键线程函数标记内 Running（含子调用）',
    'running_at_frequency': '关键线程按实际 CPU 频点运行',
    'running_at_cap': '关键线程运行时的频率上限',
    'shell_temperature_residence': '同温度测点的已观测驻留',
    'thread_io_wait': '关键线程 I/O 等待',
    'issuer_wait_overlap': '同线程设备请求与等待重叠',
    'file_operation_wait_overlap': '同线程文件操作与等待重叠',
    'thread_reclaim_or_compaction': '关键线程直接回收或规整',
    'thread_gc_completion_wait': '关键线程 GC 完成等待点位',
    'same_cpu_running_overlap': '中断与同核关键线程 Running 重叠',
    'thread_binder_endpoint': '关键线程涉及 Binder 送达',
    'surface_ready_to_present': '应用帧就绪到核实呈现',
    'buffer_flush_to_present': '已绑定 Buffer 提交到呈现',
    'client_wait_ns': '闭合 IPC 链的客户端实际等待',
}
FRAME_GAPS = {
    'system_cpu': '需核实等待时的有效可运行核、同核抢占或实际竞争任务。',
    'application_cpu': '需用已确认对应帧核实函数负载或调度差额是否跨过丢帧阈值。',
    'frequency_thermal': '需核实同核限频变化、共同温度覆盖和限频实际延长的帧内时间。',
    'storage_io': '需连接线程阻塞、具体设备请求、文件身份和解除阻塞端点。',
    'memory': '需在关键线程找到成对的直接回收或规整点位，或核实实际阻塞依赖。',
    'interrupts': '需取得成对 IRQ、softirq、IPI 点位，核实同核执行及是否延长帧。',
    'ipc': '需用同一事务连接请求、服务处理、回复和客户端阻塞。',
    'display': '需连接应用帧、Buffer 或 GPU 作业、合成提交与物理呈现身份。',
}
# Relations measured on the saved frame's actual critical thread. They can
# establish local occupancy/wait, never a net change in the version frame count.
LOCAL_EFFECT = {'function_running', 'thread_io_wait', 'thread_reclaim_or_compaction'}
FOCUS_METRICS = {
    'system_cpu': ('busy_ns',), 'application_cpu': ('running_ns', 'runnable_ns'),
    'frequency_thermal': ('frequency_residence_ns', 'cap_residence_ns'),
    'storage_io': ('app_io_wait_ns', 'device_completions'),
    'memory': ('explicit_application_span_ns',), 'interrupts': ('cpu_handler_ns',),
    'ipc': ('delivered_transactions', 'delivery_ns'), 'display': ('present_signals',),
}
_WINDOW_LIMIT_NS = 30_000_000_000
# Restrict absolute times to observations which can be compared without joining
# an unresolved producer, a policy decision or an IPC reply.
_LOCAL_RESOURCE_LABELS = {
    ('storage_io', 'thread_io_wait'): '帧线程 I/O 等待变长',
    ('memory', 'thread_reclaim_or_compaction'): '帧线程回收或规整变长',
    ('memory', 'thread_gc_completion_wait'): '帧线程 GC 完成等待点位变长',
    ('interrupts', 'same_cpu_running_overlap'): '同核中断与帧线程 Running 重叠增加',
}
_MISSING_FAMILY = {
    'system_cpu': 'no_thread_runnable_or_competitor_witness',
    'application_cpu': 'no_named_work_on_running_thread',
    'frequency_thermal': 'no_running_cpu_frequency_or_cap_witness',
    'storage_io': 'no_thread_io_wait_or_bound_request',
    'memory': 'no_thread_reclaim_compaction_or_gc_wait_witness',
    'interrupts': 'no_bound_same_cpu_running_overlap',
    'ipc': 'no_transaction_endpoint_for_thread',
    'display': 'unbound_frame_to_submission_or_presentation',
}


def _measure_windows(inputs, application, by_source, check):
    measured, coverage = {}, {}
    def measure(item):
        sid, windows = item
        check()
        accepted = [window for window in windows if window['end_ns']-window['start_ns'] <= _WINDOW_LIMIT_NS]
        source_coverage = dict(outside_budget=[window['id'] for window in windows
                                              if window['end_ns']-window['start_ns'] > _WINDOW_LIMIT_NS])
        if not accepted:
            source_coverage['reason'] = 'stage_window_exceeds_native_query_budget'
            return sid, None, source_coverage
        try:
            with inputs.borrow([sid], check) as sources:
                source = sources[sid]
                selected = source_platform(inputs.configuration, source)
                if selected == 'guest':
                    source = dict(source, platform=selected)
                elif selected != 'all' and not (source.get('platform') or source.get('analysis_platform')):
                    source = dict(source, analysis_platform=selected)
                request = dict(schema='native-summary-frame-scan-request/1', source=source,
                    configuration=inputs.configuration, catalogue_application=application, thread_id=0,
                    start_ns=min(window['start_ns'] for window in accepted),
                    end_ns=max(window['end_ns'] for window in accepted),
                    reuse_source_only=1,
                    operation_resource_windows=[dict(window, frames=[frame for frame in window['frames']
                                                                      if 'thread_id' in frame]) for window in accepted])
                execute = getattr(inputs,'execute',native_unit.execute)
                result = execute(request, cancelled=lambda: (check() or False))
                if result.get('schema') != 'native-operation-resource-windows/1':
                    raise ValueError('native operation resource receipt is unavailable')
        except native_unit.NativeUnitCancelled:
            raise
        except (OSError, RuntimeError, ValueError) as exc:
            check()
            LOG.warning('stage=operation_resource_query source=%s error=%s', sid, exc)
            source_coverage.update(reason='resource_query_failed', error=str(exc))
            return sid, None, source_coverage
        source_coverage.update({key: value for key, value in result.items() if key != 'windows'})
        return sid, {window['id']: window for window in result['windows']}, source_coverage

    for sid, windows, source_coverage in map_summary_queries(inputs, measure, by_source.items()):
        coverage[sid] = source_coverage
        if windows is not None:
            measured[sid] = windows
    return measured, coverage


def collect(inputs, plan, flow, check, *, include_frame_evidence=True, stage_scan=None, application=None):
    """Batch half-open windows per source, with one bounded native load per source."""
    stages = flow.get('stages') or ()
    if not stages:
        return None
    sources = inputs.sources if plan is None else plan.sources
    if plan is not None:
        application = plan.operation['app_name']
    frames_by_source = defaultdict(list)
    for identity, row in (plan.rows.items() if include_frame_evidence else ()):
        if row.get('metric_kind') != 'jank':
            continue
        frame = dict(observation_id=identity, start_ns=row['start_ns'], end_ns=row['end_ns'],
                     file_storage=1, runnable_detail=1, resource_assessment=1)
        if type(row.get('thread_id')) is int and row['thread_id'] > 0:
            frame['thread_id'] = row['thread_id']
            frame['frame_platform'] = (row.get('scope') or {}).get('platform')
            frame_id = (row.get('frame_metrics') or {}).get('vsync_id')
            if type(frame_id) is int:
                frame['frame_id'] = frame_id
            workload = next((cause['function'] for cause in row.get('conclusions', ())
                if cause.get('root_cause_id') == 'function_load' and cause.get('status') == 'supported'
                and cause.get('scheduler_state') == 'running' and cause.get('root_cause_thread_id') == row['thread_id']
                and cause.get('function')), None)
            if workload:
                frame['workload'] = workload
        frames_by_source[row['source_id']].append(frame)
    by_source = defaultdict(list)
    for stage_id, stage in enumerate(stages):
        for sid, (start, end) in stage['windows'].items():
            frames = [frame for frame in frames_by_source[sid]
                      if start <= frame['start_ns'] < frame['end_ns'] <= end]
            by_source[sid].append(dict(id=stage_id, start_ns=start, end_ns=end, frames=frames))
    measured, coverage = {}, {}
    pending = {}
    for sid, windows in by_source.items():
        saved = (stage_scan or {}).get(sid, {})
        keys = [(stages[window['id']]['execution_id'], stages[window['id']]['index']) for window in windows]
        if include_frame_evidence or any(key not in saved for key in keys):
            pending[sid] = windows
            continue
        source_coverage = saved[keys[0]][1]
        coverage[sid] = dict(source_coverage, outside_budget=[window['id'] for window in windows
            if window['end_ns']-window['start_ns']>_WINDOW_LIMIT_NS])
        measured[sid] = {window['id']: dict(receipt, id=window['id'])
            for window, key in zip(windows, keys) if (receipt := saved[key][0]) is not None}
    if pending:
        pending_measured, pending_coverage = _measure_windows(inputs, application, pending, check)
        measured.update(pending_measured)
        coverage.update(pending_coverage)
    coverage = {sid: coverage[sid] for sid in by_source}
    # A guest application thread can be identified even when the host resource
    # layer cannot. Bind the native execution evidence to its own sources only.
    guest_threads = {}
    for execution in flow.get('executions', ()):
        behavior = execution.get('behavior') or {}
        scope = behavior.get('application_scope') or {}
        if (execution.get('status') != 'comparable' or scope.get('status') != 'confirmed'
                or behavior.get('application_difference')):
            continue
        threads = {}
        for capture in behavior['captures']:
            if capture.get('platform') != 'guest':
                continue
            side = capture['side']
            owner = scope[side]
            sid = capture['source_id']
            source = coverage.get(sid, {})
            if (owner['layer'] == 'guest' and owner['status'] == 'confirmed'
                    and owner['application'] in (application, source.get('application_comm', application))
                    and owner['main_thread']['thread_id'] == source.get('application_pid')):
                threads[side, sid] = owner['main_thread']['thread_id']
        if threads:
            for stage in execution['stages']:
                if stage.get('layer') != 'guest':
                    continue
                # A clipped operation can still contain a fully observed segment.
                # Bind that segment only, never authorize the rest of the operation.
                bounds = stage.get('windows', {})
                if not execution.get('event_scope_complete'):
                    observed = execution.get('observed_windows', {})
                    if (len(threads) != 2 or any(stage.get('application') not in
                            (application, coverage[sid].get('application_comm', application)) for _, sid in threads)
                            or any(sid not in observed or sid not in bounds
                                   or not observed[sid][0] <= bounds[sid][0] < bounds[sid][1] <= observed[sid][1]
                                   for _, sid in threads)):
                        continue
                guest_threads[str(execution['execution_id']), stage['index']] = threads, bounds
    pairs = []
    for stage_id, stage in enumerate(stages):
        by_side = {sources[sid]['side']: sid for sid in stage['windows']}
        a, b = (by_side[side] for side in ('target', 'baseline'))
        intact = all((coverage[sid].get('trace_integrity') or {}).get('status') != 'loss_observed'
                     for sid in (a, b))
        compatible = (intact and coverage[a].get('layer') == coverage[b].get('layer') == 'native'
                      and coverage[a].get('platform') in ('aosp', 'harmony')
                      and coverage[a].get('platform') == coverage[b].get('platform'))
        owners, bounds = guest_threads.get((str(stage['execution_id']), stage['index']), ({}, {}))
        guest_main = intact and all(coverage[sid].get('platform') == 'guest' and (side, sid) in owners
                                    and (not bounds or tuple(bounds.get(sid,())) == tuple(stage['windows'][sid]))
                                    for side, sid in by_side.items())
        pairs.append(dict(execution_id=stage['execution_id'], index=stage['index'],
            windows=stage['windows'], compatible_layer=int(compatible), guest_main_pair=int(guest_main),
            target=measured.get(a, {}).get(stage_id), baseline=measured.get(b, {}).get(stage_id)))
    result = uncached_summary_executor(inputs)(dict(schema='native-operation-evidence-comparison-request/1',
                                     operation_resource_pairs=pairs), cancelled=lambda: (check() or False))
    if result.get('schema') != 'native-operation-resource-comparison/1':
        raise ValueError('native operation resource comparison receipt is unavailable')
    admitted_frames = {sid: {window['id']: window['frames'] for window in windows}
                       for sid, windows in by_source.items()}
    for stage_id, stage in enumerate(result['stages']):
        stage['frame_refs'] = {sid: [frame['observation_id'] for frame in admitted_frames[sid][stage_id]]
                               for sid in stage['windows']}
        stage['coverage'] = {sources[sid]['side']: dict(source_id=sid,
            reason=('stage_window_exceeds_native_query_budget' if stage_id in coverage[sid]['outside_budget']
                    else coverage[sid].get('reason')),
            trace_integrity=coverage[sid].get('trace_integrity'),
            layer=coverage[sid].get('layer')) for sid in stage['windows']}
        if pairs[stage_id]['guest_main_pair']:
            owners, _ = guest_threads[str(stage['execution_id']), stage['index']]
            for side, item in stage['coverage'].items():
                item.update(main_thread_layer='guest', main_thread_id=owners[side, item['source_id']])
        stage['attribution'] = 'frame_evidence_available' if any((stage.get('frames') or {}).values()) else 'stage_background_only'
        observed = stage.get('frames') or {}
        prior = {frame['observation_id']: frame for frame in observed.get('baseline') or ()}
        stage['frame_pairs'] = []
        for frame in observed.get('target') or ():
            row = plan.rows[frame['observation_id']]
            match = row.get('comparison') or {}
            context = match.get('codrax_context') or {}
            baseline = row.get('baseline') or {}
            other = prior.get(baseline.get('observation_id'))
            if (other and (match.get('matched') or match.get('reference_only'))
                    and context.get('baseline_frame_confirmed') is True
                    and context.get('execution_id') == stage['execution_id']
                    and baseline.get('source_id') == stage['coverage']['baseline']['source_id']
                    and all(other[key] == baseline.get(key) for key in ('thread_id', 'start_ns', 'end_ns'))):
                stage['frame_pairs'].append([frame['observation_id'], other['observation_id']])
    return dict(result, sources=coverage)


def observe_target_frame(inputs, application, row, check):
    sid, identity = row['source_id'], row['observation_id']
    start, end, tid = row['start_ns'], row['end_ns'], row['thread_id']
    measured, coverage = _measure_windows(inputs, application, {sid: [dict(
        id=identity,start_ns=start,end_ns=end,evidence_only=1,frames=[dict(
            observation_id=identity,start_ns=start,end_ns=end,thread_id=tid,scheduler_only=1)])]}, check)
    if (coverage[sid].get('trace_integrity') or {}).get('status')=='loss_observed':
        return None
    frames=measured.get(sid,{}).get(identity,{}).get('frames',())
    return next((frame for frame in frames if frame['scheduler']['covered_ns']>0),None)


def shared_cpu_intervals(row):
    """Use the exact closed markers admitted by the shared-point review."""
    focal = row['focal']
    for control in row.get('point_comparisons', ()):
        for point in control['points']:
            yield control, point, (
                (focal, point['focal']), (control, point['control']))


def measure_targeted(inputs, plan, flow, work, check, *, background=None, on_demand=False, background_stages=()):
    """Query the fourth-step handoff without assigning phase totals to frames.

    Accepts operation-frame-work-comparison/1 (rows and focus_windows).
    Each pair preserves its focal side and verified candidate group. Resource
    samples are keyed by query_id so a control or interval can serve multiple
    comparisons. Optional background receipts supply already saved frame facts.
    """
    if work['schema'] != 'operation-frame-work-comparison/1':
        raise ValueError('invalid operation frame-work handoff')
    stages = {(stage['execution_id'], stage['index']): stage['windows'] for stage in flow.get('stages') or ()}
    focus = defaultdict(list)
    for interval in work['focus_windows']:
        focus[interval['source_id'], interval.get('caller_thread_id',interval['thread_id']),
              interval['frame_id']].append(interval)
    prior = {}
    for stage in (background or {}).get('stages', ()):
        for side, frames in (stage.get('frames') or {}).items():
            sid = stage['coverage'][side]['source_id']
            source_receipt = background['sources'][sid]
            for frame in frames or ():
                if frame.get('scheduler') is not None:
                    prior[(sid, frame['observation_id'], frame['thread_id'], frame['start_ns'], frame['end_ns'],
                           frame.get('frame_id'))] = (frame, source_receipt)
    grouped, samples, reused, pairs = defaultdict(dict), {}, {}, []
    reference_requests = defaultdict(dict)
    native_queries, aliases = {}, {}
    shared_cpu = {}

    def schedule(frame, region, stage_windows, *, dependency, file_detail=True, runnable_detail=True):
        sid = frame['source_id']
        start, end = region['start_ns'], region['end_ns']
        tid = region.get('thread_id')
        ref = dict(start_ns=start, end_ns=end, thread_id=tid)
        if sid not in stage_windows:
            return dict(ref, reason='stage_source_unavailable')
        lo, hi = stage_windows[sid]
        if not lo <= start < end <= hi:
            return dict(ref, reason='interval_outside_comparable_stage')
        if type(tid) is not int or tid <= 0:
            return dict(ref, reason='thread_identity_unavailable')
        shared_point = region.get('reason')=='shared_cpu_point'
        verified_worker = region.get('reason')=='verified_dependency_worker'
        if dependency and not shared_point and (tid != frame['thread_id'] or start < frame['start_ns'] or end > frame['end_ns']):
            scoped_work = (tid==frame['thread_id'] and region['phase']=='before_frame'
                           and region['reason'] in ('work_delta','counterpart_work','scheduler_delta'))
            if not (scoped_work or region.get('evidence_ref') or region.get('evidence')):
                return dict(ref, reason='dependency_link_unverified')
        workload = region.get('workload')
        token = frame.get('frame_id') if not dependency else None
        aligned = region.get('reason')=='aligned_frame_milestone'
        details=not dependency or aligned or verified_worker
        worker=verified_worker or tid!=frame['thread_id']
        flags=(int(details and (file_detail or worker)),int(details and (runnable_detail or worker)),int(details))
        identity = (sid, tid, start, end, token, frame.get('frame_platform'), workload, dependency)
        if aligned or verified_worker:
            identity += (region['reason'],)
        if shared_point:
            identity += ('shared_cpu_point',)
        if on_demand:
            identity += flags
        query_id = stable_id('operation-resource-window', identity)
        if query_id in samples:
            return dict(ref, query_id=query_id)
        samples[query_id] = dict(ref, source_id=sid,
                                  query_kind='shared_cpu' if shared_point else 'dependency' if dependency else 'frame')
        recorded = prior.get((sid, frame['observation_id'], tid, start, end, token)) if not dependency else None
        if recorded is not None and workload and recorded[0].get('workload') != workload:
            recorded = None
        if recorded is not None:
            reused[query_id] = recorded
        else:
            # Keep separate evidence IDs for separate comparisons. Share the
            # native measurement only when all of its inputs are identical.
            native_key=(sid,tid,start,end,token,workload,frame.get('frame_platform'),
                        samples[query_id]['query_kind'],flags,shared_point)
            original=native_queries.setdefault(native_key,query_id)
            if original!=query_id:
                aliases[query_id]=original
                return dict(ref,query_id=query_id)
            window = grouped[sid].setdefault((start, end), dict(id=query_id, start_ns=start, end_ns=end,
                                                                evidence_only=1, frames=[]))
            window['frames'].append(dict(ref, observation_id=query_id, frame_id=token, workload=workload,
                 frame_platform=frame.get('frame_platform'), query_kind=samples[query_id]['query_kind'],
                 file_storage=flags[0], runnable_detail=flags[1], resource_assessment=flags[2],
                 scheduler_only=int(shared_point)))
        return dict(ref, query_id=query_id)

    for pair in work['rows']:
        check()
        minimum=pair.get('detail_min_ns',0)
        key = pair['execution_id'], pair.get('stage_index')
        reference_only = pair.get('reference_context_only', False)
        stage_windows = pair.get('stage_windows', {}) if reference_only else stages.get(key, {})
        if pair['side']=='target' and pair.get('point_comparisons'):
            shared_cpu[pair['observation_id']] = [
                dict(frame_id=control['frame_id'], point=point['point'], windows=[
                    dict(schedule(frame, dict(mark, reason='shared_cpu_point', thread_id=frame['thread_id']),
                                  stage_windows, dependency=True), source_id=frame['source_id'],
                         start_line=mark['start_line'], end_line=mark['end_line'])
                    for frame, mark in moments])
                for control, point, moments in shared_cpu_intervals(pair)
                if all(mark['end_ns']-mark['start_ns']>=minimum for _,mark in moments)]
            if not pair['candidates'] and not any(
                    interval.get('pair_observation_id')==pair['observation_id']
                    for interval in focus[pair['focal']['source_id'],pair['focal']['thread_id'],pair['frame_id']]):
                continue
        entry = dict(execution_id=key[0], stage_index=key[1], stage_windows=stage_windows, side=pair['side'],
                     observation_id=pair['observation_id'], focal=None, candidates=[], gaps=list(pair.get('gaps', ())))
        if reference_only:
            entry['reference_context_only'] = True
            if not pair['candidates']:
                entry['reference_window_ids'] = {}
                for sid,(start,end) in stage_windows.items():
                    identity = stable_id('operation-resource-context',(sid,start,end))
                    reference_requests[sid].setdefault(identity,dict(id=identity,start_ns=start,end_ns=end,frames=[]))
                    entry['reference_window_ids'][sid] = identity
                pairs.append(entry)
                continue
        file_detail=runnable_detail=True
        if on_demand:
            # Use the same request on both sides. Missing scheduler coverage
            # cannot establish a zero; preserve detail if a window is unknown.
            frames=[pair['focal'], *pair['candidates']] if 'focal' in pair else []
            windows=[window for frame in frames for phase in ('before_frame','in_frame')
                     if (window:=(frame.get('work') or {}).get(phase))]
            complete=bool(frames) and all((frame.get('work') or {}).get('in_frame') for frame in frames)
            complete=complete and all(w.get('operation_scheduler')
                and w['operation_scheduler'].get('covered_ns')==w['end_ns']-w['start_ns'] for w in windows)
            file_detail=not complete or any(w['operation_scheduler'].get('io_wait_ns',0)>0 for w in windows)
            runnable_detail=not complete or any(w['operation_scheduler'].get('runnable_ns',0)>0 for w in windows)
        detail=dict(file_detail=file_detail,runnable_detail=runnable_detail)
        for role, frames in (('focal', [pair['focal']] if 'focal' in pair else []),
                             ('candidates', pair['candidates'])):
            sides = []
            for frame in frames:
                sid = frame['source_id']
                side = pair['side'] if role=='focal' else ('baseline' if pair['side']=='target' else 'target')
                result = {k: frame[k] for k in ('source_id','observation_id','start_ns','end_ns','frame_id','state')}
                result['side'] = side
                if (sid not in stage_windows or plan.sources[sid]['side'] != side or
                        not stage_windows[sid][0] <= frame['start_ns'] < frame['end_ns'] <= stage_windows[sid][1]):
                    sides.append(dict(result, reason='frame_outside_paired_stage'))
                    continue
                platform = plan.sources[sid].get('platform') or plan.sources[sid].get('analysis_platform')
                frame = dict(frame, frame_platform='aosp' if platform in ('android','aosp','guest') else platform)
                result['frame'] = schedule(frame, frame, stage_windows, dependency=False, **detail)
                if reference_only:
                    result['intervals'] = []
                    sides.append(result)
                    continue
                measured = (frame.get('work') or {}).get('in_frame') or {}
                if ((pair.get('comparison') or {}).get('in_frame', {}).get('status')=='measured'
                        and (measured.get('start_ns'), measured.get('end_ns')) ==
                            (frame['start_ns'], frame['end_ns'])):
                    result['frame_basis'] = 'verified_in_frame'
                intervals = []
                selected = list(focus[sid, frame['thread_id'], frame['frame_id']])
                if role=='candidates':
                    for phase in ('before_frame', 'in_frame'):
                        measured = frame.get('work', {}).get(phase) or {}
                        differences = pair.get('comparison', {}).get(phase, {})
                        active = {(change['name'], change['state']) for change in differences.get('work', ())
                                  if (change.get('delta_ns') or 0)>0
                                  and (not on_demand or change['state']!='running_ns')}
                        for marker in measured.get('operation_state_slices', ()):
                            for state, ranges in marker.get('intervals', {}).items():
                                if (marker['name'], state) not in active:
                                    continue
                                selected.extend(dict(source_id=sid, frame_id=frame['frame_id'],
                                    thread_id=frame['thread_id'], phase=phase, reason='counterpart_work',
                                    name=marker['name'], state=state, start_ns=lo, end_ns=hi)
                                    for lo, hi in ranges if hi-lo>=minimum)
                for interval in selected:
                    if interval['end_ns']-interval['start_ns']<minimum:
                        continue
                    if on_demand and (interval['reason']=='closing_wakeup_origin_unconfirmed' or (
                            interval['reason'] in ('work_delta','counterpart_work','scheduler_delta')
                            and interval.get('state')=='running_ns')):
                        # Step four already measured CPU work and investigated
                        # the wakeup. These slices have no new resource question.
                        continue
                    if interval.get('pair_observation_id',pair['observation_id'])!=pair['observation_id']:
                        continue
                    if (interval.get('observation_id') and frame.get('observation_id')
                            and interval['observation_id'] != frame['observation_id']):
                        continue
                    refs = {k: interval[k] for k in (
                        'source_id','frame_id','phase','reason','name','state','evidence_ref','evidence',
                        'family','worker_tid') if k in interval}
                    region = dict(interval, workload=interval.get('name'))
                    intervals.append(dict(schedule(frame, region, stage_windows, dependency=True, **detail),
                                         relation=interval['reason'], evidence_refs=refs))
                    if (worker := interval.get('worker_tid')) and worker != frame['thread_id'] and interval.get('evidence_ref'):
                        worker_region = dict(region, thread_id=worker)
                        intervals.append(dict(schedule(frame, worker_region, stage_windows, dependency=True, **detail),
                                              relation='dependency_worker_overlap', evidence_refs=refs))
                result['intervals'] = intervals
                sides.append(result)
            entry[role] = (sides[0] if sides else None) if role=='focal' else sides
        if not entry['candidates']:
            entry['gaps'].append('verified_control_frame_unavailable')
        pairs.append(entry)

    requests = {sid: list(by_range.values()) for sid, by_range in grouped.items()}
    for sid, windows in reference_requests.items():
        requests.setdefault(sid,[]).extend(windows.values())
    background_ids = defaultdict(dict)
    for stage in background_stages:
        key = stage['execution_id'], stage['index']
        identity = stable_id('operation-background-window', key)
        for sid, (start, end) in stage['windows'].items():
            # Only fold background into a source already needed by the targeted read.
            if sid in requests and end-start <= _WINDOW_LIMIT_NS:
                requests[sid].append(dict(id=identity,start_ns=start,end_ns=end,frames=[]))
                background_ids[sid][identity] = key
    measured, sources = _measure_windows(inputs, plan.operation['app_name'], requests, check)
    stage_scan = {}
    for sid, ids in background_ids.items():
        source = sources[sid]
        if source.get('reason') == 'resource_query_failed':
            # Preserve independent failure handling if a combined batch fails.
            windows, coverage = _measure_windows(inputs, plan.operation['app_name'],
                {sid: [window for window in requests[sid] if window['id'] not in ids]}, check)
            sources[sid] = coverage[sid]
            if sid in windows:
                measured[sid] = windows[sid]
            continue
        windows = measured.get(sid, {})
        stage_scan[sid] = {key: (windows.pop(identity,None), source) for identity, key in ids.items()}
    LOG.info('stage=operation_targeted_query_batch samples=%d native_measurements=%d shared_measurements=%d saved_samples=%d',
             len(samples),len(native_queries),len(aliases),len(reused))
    indexed = {frame['observation_id']: (frame, sources[sid])
               for sid, windows in measured.items() for window in windows.values() for frame in window['frames']}
    for query_id, original in aliases.items():
        if original in indexed:
            evidence, source = indexed[original]
            indexed[query_id]=(dict(evidence,observation_id=query_id),source)
    indexed.update(reused)
    for query_id, sample in samples.items():
        sid = sample['source_id']
        evidence, source = indexed.get(query_id, (None, sources.get(sid, {})))
        loss = (source.get('trace_integrity') or {}).get('status')=='loss_observed'
        sample.update(layer=source.get('layer'), platform=source.get('platform'),
                      coverage=source.get('capture_coverage'), trace_integrity=source.get('trace_integrity'))
        if evidence is None:
            sample.update(status='unavailable', reason=source.get('reason') or (
                'interval_exceeds_native_query_budget' if sample['end_ns']-sample['start_ns']>_WINDOW_LIMIT_NS
                else 'native_interval_receipt_missing'))
            continue
        covered = evidence['scheduler']['covered_ns']
        width = sample['end_ns']-sample['start_ns']
        scheduler = 'trace_loss' if loss else 'complete' if covered==width else 'partial' if covered else 'unavailable'
        if sample['query_kind']=='shared_cpu':
            sample.update(status='observed' if covered else 'unavailable',scheduler_coverage=scheduler,
                          evidence=evidence,origin='targeted_query')
            continue
        presented = (any(path.get('presentation_claim') for path in evidence.get('content_paths', ())) or
                     any(row.get('presentation_claim') for row in (evidence.get('presentation') or {}).get('layers', ())))
        gaps = {family: reason for family, reason in _MISSING_FAMILY.items()
                if not evidence['families'].get(family) and not (
                    family=='display' and (evidence.get('content_paths') or presented))}
        if sample['query_kind']=='dependency':
            gaps['display'] = 'frame_identity_required_for_presentation'
        elif evidence.get('content_paths') and not presented:
            gaps['display'] = 'frame_submission_observed_presentation_unbound'
        if evidence['families'].get('ipc'):
            gaps['ipc_chain'] = 'client_wait_server_and_reply_chain_unconfirmed'
        if evidence['families'].get('system_cpu'):
            gaps['cpu_competition'] = 'eligible_cpu_and_competing_task_unverified'
        elif scheduler=='complete' and evidence['scheduler'].get('runnable_ns')==0:
            gaps['system_cpu'] = 'covered_thread_has_no_runnable_wait'
        if evidence['families'].get('storage_io') and not any(row['relation'] in (
                'issuer_wait_overlap','file_operation_wait_overlap') for row in evidence['families']['storage_io']):
            gaps['storage_chain'] = 'thread_wait_and_device_or_file_request_unbound'
        if source.get('layer')=='host_or_guest_unresolved':
            gaps['capture_layer'] = 'host_guest_resource_attribution_unverified'
        if scheduler!='complete':
            gaps['scheduler'] = ('trace_loss_observed' if loss else
                                 'thread_state_coverage_partial' if covered else 'thread_state_unobserved')
        sample.update(status='observed' if covered or any(evidence['families'].values()) or
                      evidence.get('content_paths') or presented else 'unavailable', scheduler_coverage=scheduler,
                      gaps=gaps, evidence=evidence, origin='saved' if query_id in reused else 'targeted_query')
    reference_windows = {}
    for sid, windows in reference_requests.items():
        source = sources.get(sid, {})
        for identity, request in windows.items():
            receipt = measured.get(sid, {}).get(identity)
            loss = (source.get('trace_integrity') or {}).get('status') == 'loss_observed'
            reason = None
            if loss:
                reason = 'trace_loss_observed'
            elif receipt is None:
                reason = source.get('reason') or ('stage_window_exceeds_native_query_budget'
                    if identity in source.get('outside_budget', ()) else 'native_interval_receipt_missing')
            families = receipt['families'] if receipt is not None and not loss else {}
            if reason is None and not any(family['status']=='observed' for family in families.values()):
                reason = 'reference_window_evidence_unavailable'
            reference_windows[identity] = dict(source_id=sid,start_ns=request['start_ns'],end_ns=request['end_ns'],
                status='unavailable' if reason else 'observed', reason=reason,
                capture_layer=source.get('layer'), platform=source.get('platform'),
                families=families)
    return dict(pairs=pairs, samples=samples, shared_cpu=shared_cpu, stage_scan=stage_scan,
                **({'reference_windows':reference_windows} if reference_windows else {}))


def compare_targeted(inputs, plan, work, measured, check):
    pairs, samples, shared_cpu = (measured[key] for key in ('pairs','samples','shared_cpu'))
    execute = uncached_summary_executor(inputs)
    causal_pairs = [pair for pair in pairs if not pair.get('reference_context_only')]
    file_io = _compare_file_io(plan, causal_pairs, samples, check, execute=execute)
    runnable = _compare_runnable(causal_pairs, samples, check, execute=execute)
    local = _compare_local_resources(causal_pairs, samples, check, execute=execute)
    return dict(schema='operation-targeted-resources/1', pairs=pairs, samples=samples, shared_cpu=shared_cpu,
                file_io=file_io, runnable=runnable, local_comparisons=local,
                resource_assessments=_compare_resource_dimensions(causal_pairs, samples, work, check, execute=execute),
                **({'reference_windows':measured['reference_windows']} if measured.get('reference_windows') else {}),
                causal_claim=False)


def collect_targeted(inputs, plan, flow, work, check, *, background=None, on_demand=False):
    measured = measure_targeted(inputs, plan, flow, work, check, background=background,
                                on_demand=on_demand)
    return compare_targeted(inputs, plan, work, measured, check)


def targeted_resource_artifact(packet):
    """Project source metadata once per distinct receipt; leave the live packet intact."""
    sources, known, samples = [], {}, {}
    by_source=defaultdict(list)
    for query_id, sample in packet['samples'].items():
        coverage, integrity = sample['coverage'], sample['trace_integrity']
        source_id=sample['source_id']
        key = (source_id, id(coverage), id(integrity))
        if key not in known:
            metadata=dict(source_id=source_id,coverage=coverage,trace_integrity=integrity)
            matches=by_source[source_id]
            position=next((index for index in matches if sources[index]==metadata),None)
            if position is None:
                position=len(sources)
                sources.append(metadata)
                matches.append(position)
            known[key]=position
        samples[query_id] = {field: value for field, value in sample.items()
                             if field not in ('coverage', 'trace_integrity')}
        samples[query_id]['source_metadata'] = known[key]
    return dict(packet, schema='operation-targeted-resources/2', sources=sources, samples=samples)


def aligned_trace_points(pair, query_ids):
    """Read the original boundaries of the queried aligned windows."""
    frames = [pair['focal'], *pair['candidates']]
    points = set()
    for frame, query in zip(frames, query_ids, strict=True):
        evidence = next((row['evidence_refs']['evidence'] for row in frame['intervals']
                         if row['relation']=='aligned_frame_milestone' and row.get('query_id')==query), None)
        if evidence is None:
            return None
        points.add((evidence['start_point'], evidence['end_point']))
    return next(iter(points)) if len(points)==1 else None


def _matching_milestone_queries(frames):
    milestones = []
    for frame in frames:
        names = defaultdict(set)
        for interval in frame.get('intervals', ()):
            if interval.get('query_id') and interval['relation'] in (
                    'aligned_frame_milestone','verified_dependency_worker'):
                name = interval['evidence_refs']['name']
                if interval['relation']=='verified_dependency_worker':
                    name = 'dependency-worker:'+name
                names[name].add(interval['query_id'])
        milestones.append(names)
    for name in sorted(set.intersection(*(set(frame) for frame in milestones))):
        if all(len(frame[name])==1 for frame in milestones):
            yield name, [next(iter(frame[name])) for frame in milestones]


def _resource_comparison_scopes(frames):
    aligned = any(interval['relation']=='aligned_frame_milestone'
                  for frame in frames for interval in frame.get('intervals', ()))
    verified_frame = not aligned and all(frame.get('frame_basis')=='verified_in_frame' for frame in frames)
    yield 'frame', [(frame.get('frame') or {}).get('query_id') for frame in frames], verified_frame
    for name, queries in _matching_milestone_queries(frames):
        yield name, queries, True


def _compare_local_resources(pairs, samples, check, *, execute=None):
    requests, bindings = [], {}
    for pair in pairs:
        if pair['side']!='target' or not pair['focal'] or not pair['candidates']:
            continue
        frames = [pair['focal'], *pair['candidates']]
        # A saved detector span can start before the application callback.
        # Require matched native in-frame boundaries before comparing totals.
        for scope, queries, comparable in _resource_comparison_scopes(frames):
            if not comparable:
                continue
            receipts = [samples.get(query, {}) for query in queries]
            if not all(row.get('status')=='observed' and row.get('scheduler_coverage')=='complete'
                       for row in receipts):
                continue
            layers = {(row.get('platform'),row.get('layer')) for row in receipts}
            if len(layers)!=1:
                continue
            platform, layer = next(iter(layers))
            if not platform or not layer:
                continue
            observations = []
            for receipt in receipts:
                evidence = receipt['evidence']
                metrics = {(family,row['relation'],row['object']):dict(row,family=family)
                    for family,totals in evidence['totals'].items() for row in totals
                    if (family,row['relation']) in _LOCAL_RESOURCE_LABELS and
                    (layer!='host_or_guest_unresolved' or family=='storage_io')}
                for row in evidence.get('resource_scope_metrics', ()):
                    if row['relation']=='thread_io_wait' and row['family']=='storage_io':
                        metrics['storage_io','thread_io_wait',row['object']] = row
                observations.append(list(metrics.values()))
            if not all(observations):
                continue
            identity = len(requests)
            requests.append(dict(id=identity,focal=observations[0],candidates=observations[1:]))
            bindings[identity] = dict(observation_id=pair['observation_id'], scope=scope, query_ids=queries,
                execution_id=pair['execution_id'], stage_index=pair['stage_index'],
                controls=[frame['observation_id'] for frame in pair['candidates']],
                platform=platform, layer=layer)
    if not requests:
        return []
    receipt = (execute or native_unit.execute)(dict(schema='native-operation-evidence-comparison-request/1',
        operation_local_resource_pairs=requests), cancelled=lambda: (check() or False))
    if receipt.get('schema')!='native-operation-local-resource-comparison/1':
        raise ValueError('native operation local resource comparison receipt is unavailable')
    return [dict(bindings[row['id']], differences=row['differences']) for row in receipt['pairs']]


def _compare_resource_dimensions(pairs, samples, work, check, *, execute=None):
    """Keep matched observations and dimension-specific gaps on the same receipt."""
    requests, rows = [], []
    dependencies = {row['observation_id']: (row.get('comparison') or {}).get('dependency_chain') or {}
                    for row in work['rows'] if row['side']=='target'}
    for pair in pairs:
        if pair['side']!='target' or not pair['focal'] or not pair['candidates']:
            continue
        row_start = len(rows)
        frames = [pair['focal'], *pair['candidates']]
        scopes = [(scope, queries, None) for scope,queries,comparable in _resource_comparison_scopes(frames)
                  if comparable]
        if not any(scope=='frame' for scope,_,_ in scopes):
            scopes.append(('presentation',[(frame.get('frame') or {}).get('query_id') for frame in frames], 'display'))
        if all(scope=='presentation' for scope,_,_ in scopes):
            scopes.insert(0, ('unavailable', [], None))
        for scope,queries,family_only in scopes:
            families = (family_only,) if family_only else DIMENSIONS
            row = dict(observation_id=pair['observation_id'], execution_id=pair['execution_id'],
                       stage_index=pair['stage_index'], scope=scope, query_ids=queries,
                       target_frame=frames[0]['frame_id'], candidate_frames=[f['frame_id'] for f in frames[1:]],
                       dimensions={family:dict(status='insufficient',reason=_MISSING_FAMILY[family],metrics=[])
                                   for family in families})
            rows.append(row)
            dimensions = row['dimensions']
            receipts = [samples.get(query, {}) for query in queries]
            layers = {(r.get('platform'), r.get('layer')) for r in receipts}
            if (not receipts or len(layers)!=1 or not all(next(iter(layers))) or
                    not all(r.get('status')=='observed' and r.get('scheduler_coverage')!='trace_loss' for r in receipts)):
                reason = 'no_verified_comparison_window' if not queries else 'scope_layer_or_integrity_unverified'
                for item in dimensions.values():
                    item['reason'] = reason
                continue
            _,layer = next(iter(layers))
            thread_only = layer=='host_or_guest_unresolved'
            if thread_only:
                for family in dimensions.keys()-{'application_cpu','storage_io','ipc'}:
                    dimensions[family]['reason'] = 'host_guest_resource_attribution_unverified'
            allowed = families if not thread_only else dimensions.keys()&{'application_cpu','storage_io'}
            observations = [[item for item in source['evidence'].get('resource_scope_metrics', ())
                             if item['family'] in allowed and (item['family']=='display'
                                 or source['scheduler_coverage']=='complete')]
                            for source in receipts]
            if 'system_cpu' in allowed and all(source['scheduler_coverage']=='complete'
                    and ((source['evidence'].get('runnable_detail') or {}).get('long_ns')==0
                         or (source['evidence'].get('scheduler') or {}).get('runnable_ns')==0)
                    for source in receipts):
                dimensions['system_cpu'].update(status='not_applicable',reason='no_long_runnable')
            for family in allowed:
                if family!='display' and any(source.get('scheduler_coverage')!='complete' for source in receipts):
                    dimensions[family]['reason'] = 'thread_state_coverage_partial'
            if all(observations):
                requests.append(dict(id=len(rows)-1,assessment=1,focal=observations[0],candidates=observations[1:]))
        chain = dependencies.get(pair['observation_id'], {})
        ipc = []
        for entry in chain.get('comparisons', ()):
            if entry['family']!='ipc' or entry['status']!='measured':
                continue
            wait = entry['metrics']['client_wait_ns']
            ipc.append(dict(family='ipc',relation='client_wait_ns',object=entry['identity'],
                            focal_ns=wait['focal_ns'],control_min_ns=wait['min_ns'],control_max_ns=wait['max_ns'],
                            delta_ns=wait['delta_ns']))
        if ipc:
            for row in rows[row_start:]:
                if 'ipc' in row['dimensions']:
                    row['dimensions']['ipc'].update(status='linked_other_scope',reason='see_dependency_chain')
            rows.append(dict(observation_id=pair['observation_id'],execution_id=pair['execution_id'],
                stage_index=pair['stage_index'],scope='dependency_chain',query_ids=[],
                target_frame=frames[0]['frame_id'],candidate_frames=[f['frame_id'] for f in frames[1:]],
                dimensions={'ipc':dict(status='linked_wait',metrics=ipc)}))
    if requests:
        receipt = (execute or native_unit.execute)(dict(schema='native-operation-evidence-comparison-request/1',
            operation_local_resource_pairs=requests), cancelled=lambda: (check() or False))
        if receipt.get('schema')!='native-operation-local-resource-comparison/1':
            raise ValueError('native operation resource assessment is unavailable')
        for comparison in receipt['assessments']:
            dimensions = rows[comparison['id']]['dimensions']
            for item in comparison['metrics']:
                family = item['family']
                result = dimensions[family]
                result['status'] = 'reference' if family in ('frequency_thermal','display') else 'measured'
                result.pop('reason', None)
                result['metrics'].append(item)
    return [row for row in rows if row['scope']!='presentation' or
            row['dimensions']['display']['status']!='insufficient']


def render_resource_assessments(packet):
    rows = []
    target_pairs = {pair['observation_id']: pair for pair in packet.get('pairs', ()) if pair.get('side')=='target'}
    for assessment in packet.get('resource_assessments', ()):
        scope = assessment['scope']
        pair = target_pairs.get(assessment.get('observation_id'))
        points = aligned_trace_points(pair, assessment['query_ids']) if pair and scope=='layout_to_draw' else None
        interval = frame_scope_label(scope, points)
        for family,dimension in assessment['dimensions'].items():
            lines = [f'{FRAME_RELATIONS[item["relation"]]} {item["object"]}，目标 {item["focal_ns"]/1e6:.3f} ms，'
                     f'基线对照 {item["control_min_ns"]/1e6:.3f}–{item["control_max_ns"]/1e6:.3f} ms'
                     for item in dimension['metrics']]
            note = ('参考' if dimension['status']=='reference' else '已核对实际等待' if dimension['status']=='linked_wait'
                    else '已量化对应区间' if lines else {
                        'no_verified_comparison_window':'缺少双侧同口径取证区间。',
                        'scope_layer_or_integrity_unverified':'采集层、完整性或双侧观测未核实。',
                        'host_guest_resource_attribution_unverified':'宿主与客体资源归属待核实。',
                        'thread_state_coverage_partial':'双侧线程状态覆盖不足。',
                        'no_long_runnable':'双侧未观测到达到取证门槛的长 Runnable。',
                        'see_dependency_chain':'已核对的客户端等待见同一帧的依赖链记录。',
                    }.get(dimension.get('reason'),FRAME_GAPS[family]))
            frames = f'{assessment["target_frame"]} / '+', '.join(map(str,assessment['candidate_frames']))
            rows.append(f'<tr><td>{escape(frames)}</td><td>{interval}</td>'
                        + ''.join(f'<td>{escape(value)}</td>' for value in (DIMENSIONS[family],note,'；'.join(lines) or '—'))
                        + '</tr>')
    if not rows:
        return ''
    headers = ('目标帧 / 基线候选','比较区间','资源','证据级别及缺口','两侧观测')
    return ('<details><summary>逐帧资源对照与证据缺口</summary><table><thead><tr>'
            +''.join(f'<th scope="col">{name}</th>' for name in headers)
            +'</tr></thead><tbody>'+''.join(rows)+'</tbody></table></details>')


def targeted_findings(packet, admitted):
    """Project bounded step-five observations into the evidence ledger."""
    named_file_frames = {(r['side'],r['observation_id']) for r in packet.get('file_io', ()) if r.get('comparable')
                         if any(item['kind'] in ('more_data','equal_data_longer_wait') and item['excess_wait_ns']>0
                                for item in r['comparisons'])}
    selected = {}
    for row in packet.get('local_comparisons', ()):
        target = row['observation_id']
        for change in row['differences']:
            family, relation, name = (change[k] for k in ('family','relation','object'))
            if family=='storage_io' and ('target',target) in named_file_frames:
                continue
            key = (target, family, relation, name)
            # Keep a more precise matched milestone instead of a duplicate
            # whole-frame resource observation.
            if key in selected and (row['scope']=='frame' or selected[key][0]['scope']!='frame'):
                continue
            selected[key] = (row, change)
    pairs = {pair['observation_id']: pair for pair in packet.get('pairs', ()) if pair.get('side')=='target'}
    for (target, family, relation, name), (row, change) in selected.items():
        controls = row['controls']
        baseline = controls[0] if len(controls)==1 and (target,controls[0]) in admitted else None
        title = _LOCAL_RESOURCE_LABELS[family,relation]
        if row['scope'].startswith('dependency-worker:'):
            title = title.replace('帧线程','依赖线程')
        if family!='storage_io' and name:
            title += f'（{name}）'
        pair = pairs.get(target)
        points = aligned_trace_points(pair, row['query_ids']) if pair and row['scope']=='layout_to_draw' else None
        io_callers = []
        if relation=='thread_io_wait' and baseline is not None and len(row['query_ids'])==2:
            by_side = [{(item['caller'],item['module']):item for item in
                        (packet.get('samples', {}).get(query, {}).get('evidence') or {}).get('io_wait_callers', ())}
                       for query in row['query_ids']]
            a, b = by_side
            io_callers = [dict(target=a[key],baseline=b[key]) for key in a.keys() & b.keys()
                          if a[key]['duration_ns']>b[key]['duration_ns']]
            io_callers.sort(key=lambda pair: (-(pair['target']['duration_ns']-pair['baseline']['duration_ns']),
                                              pair['target']['caller'],pair['target']['module']))
            if len(io_callers)==1:
                focal, prior = (io_callers[0][side] for side in ('target','baseline'))
                if (focal['caller']=='fusion_page_load' and
                    (focal['duration_ns'],prior['duration_ns'])==(change['focal_ns'],change['control_max_ns'])):
                    title = '页加载相关等待变多'
                    name = focal['caller']+focal['module']
        yield dict(kind='performance', direction='target', step=5,
            mechanism=f'resource:{family}:{relation}:{name}:{row["scope"]}', title=title,
            target_frame=target, baseline_frame=baseline, baseline_count_known=baseline is not None,
            baseline_affected=change['control_max_ns']>0, delta_ns=change['delta_ns'],
            execution_id=row['execution_id'], stage_index=row['stage_index'],
            comparison=dict(change, conservative=len(controls)>1, mean_ns=change['control_mean_ns'],
                            scope=row['scope'], observation_only=True, trace_points=points, io_callers=io_callers),
            control_frames=controls, targeted_resource_refs=row['query_ids'])


def _compare_runnable(pairs, samples, check, *, execute=None):
    requests, bindings = [], {}
    for pair in pairs:
        if not pair['focal'] or not pair['candidates']:
            continue
        frames = [pair['focal'], *pair['candidates']]
        for scope, queries, comparable in _resource_comparison_scopes(frames):
            rows = [samples.get(query, {}) for query in queries]
            for row in rows:
                episodes = (row.get('evidence', {}).get('runnable_detail') or {}).get('episodes', ())
                if episodes:
                    gaps = row['gaps']
                    if any(not episode['cpu_mask'] for episode in episodes):
                        gaps['cpu_competition'] = 'eligible_cpu_mask_not_verified_for_all_long_waits'
                    else:
                        gaps.pop('cpu_competition', None)
            if not all(row.get('scheduler_coverage')=='complete' and 'runnable_detail' in row['evidence']
                       for row in rows):
                continue
            if len({(row['platform'], row['layer']) for row in rows})!=1:
                continue
            waits = [row['evidence']['scheduler'].get('runnable_ns', 0) for row in rows]
            details = [row['evidence']['runnable_detail'] for row in rows]
            short = [dict(count=detail['short_count'], ns=detail['short_ns']) for detail in details]
            token = str(len(requests))
            bindings[token] = dict(observation_id=pair['observation_id'], scope=scope, query_ids=queries,
                                   comparable=comparable)
            requests.append(dict(observation_id=token, side=pair['side'],
                                 focal_wait_ns=waits[0], control_waits_ns=waits[1:],
                                 focal_short=short[0], control_short=short[1:]))
    if not requests:
        return []
    receipt = (execute or native_unit.execute)(dict(schema='native-operation-evidence-comparison-request/1',
        operation_runnable_pairs=requests), cancelled=lambda: (check() or False))
    if receipt.get('schema') != 'native-operation-runnable-comparison/1':
        raise ValueError('native operation Runnable comparison receipt is unavailable')
    return [dict(row, **bindings[row['observation_id']]) for row in receipt['pairs']]


def render_runnable(packet):
    if 'runnable' not in packet:
        return ''
    compared = {(row['side'], row['observation_id'], row.get('scope','frame')): row
                for row in packet['runnable']}
    rows = []
    for pair in packet['pairs']:
        if not pair['focal'] or not pair['candidates']:
            continue
        views = []
        for index, frame in enumerate([pair['focal'], *pair['candidates']]):
            views.append((index, frame, 'frame', (frame.get('frame') or {}).get('query_id'), None))
            for region in frame.get('intervals', ()):
                if region['relation']=='aligned_frame_milestone' and region.get('query_id'):
                    ref = region['evidence_refs']
                    marks = ref.get('evidence') or {}
                    views.append((index, frame, ref['name'], region['query_id'],
                                  (marks.get('start_point'), marks.get('end_point'))))
        for index, frame, scope, query, points in views:
            comparison = compared.get((pair['side'],pair['observation_id'],scope))
            if comparison and comparison.get('query_ids') and query!=comparison['query_ids'][index]:
                comparison = None
            sample = packet['samples'].get(query, {})
            evidence = sample.get('evidence') or {}
            detail = evidence.get('runnable_detail')
            label = escape(f'{"目标" if frame["side"]=="target" else "基线"}帧 {frame["frame_id"]}')
            if scope!='frame':
                label += ' · '+frame_scope_label(scope, points)
            if pair['side']=='baseline':
                label += '（反向参考）'
            if detail is None:
                if (sample.get('scheduler_coverage')=='complete'
                        and (evidence.get('scheduler') or {}).get('runnable_ns')==0):
                    continue
                rows.append((label, '调度证据不足', '—', '—'))
                continue
            waits = evidence['scheduler'].get('runnable_ns', 0)
            total = (f'共 {waits/1e6:.3f} ms，短等待 {detail["short_count"]} 段、{detail["short_ns"]/1e6:.3f} ms')
            if sample['scheduler_coverage']!='complete':
                total += '（覆盖不完整）'
            if not index and comparison and not comparison.get('comparable', True):
                total += '。保存判定区间的等价计时边界未核实，仅列实测等待。'
            elif not index and comparison:
                mean = comparison['control_mean_wait_ns']/1e6
                maximum = comparison['control_max_wait_ns']/1e6
                excess = comparison['excess_wait_ns']/1e6
                total += f'。对侧候选均值 {mean:.3f} ms，最大 {maximum:.3f} ms，超出最大值 {excess:.3f} ms'
                if short := comparison.get('short'):
                    dc, dt = short['delta_count'], short['delta_ns']
                    count = f'多 {dc} 次' if dc>0 else f'少 {-dc} 次' if dc<0 else '次数相同'
                    duration = f'累计多 {dt/1e6:.3f} ms' if dt>0 else f'累计少 {-dt/1e6:.3f} ms' if dt<0 else '累计时长相同'
                    reference = '对侧' if short['control_sample_count']==1 else '对侧候选各项最大值'
                    total += f'。短等待比{reference}{count}、{duration}'
            elif not index:
                total += '。双侧调度覆盖不足，差额待核实'
            if not detail['episodes']:
                rows.append((label, total, '无达到门槛的等待段', '—'))
            for episode in detail['episodes']:
                context = f'等待 {episode["wait_ns"]/1e6:.3f} ms（点位 {episode["start_line"]}–{episode["end_line"]}）'
                direct = episode.get('direct')
                if direct:
                    name = direct.get('next_comm') or f'线程 {direct["next_tid"]}'
                    context += f'。在 CPU{direct["cpu"]} 被 {name} 直接抢占'
                    if direct.get('first_run_ns') is not None:
                        context += f'，首次连续运行 {direct["first_run_ns"]/1e6:.3f} ms'
                    elif direct.get('first_run_overlap_ns') is not None:
                        context += f'，已观察至少运行 {direct["first_run_overlap_ns"]/1e6:.3f} ms'
                    else:
                        context += '，本次运行时长待核实'
                else:
                    context += '。直接抢占者未核实'
                if episode.get('cpu_mask') and 'all_busy_ns' in episode:
                    occupancy = (f'可运行核全忙 {episode["all_busy_ns"]/1e6:.3f} ms，'
                                 f'有核空闲 {episode["any_idle_ns"]/1e6:.3f} ms，'
                                 f'覆盖未知 {episode["uncovered_ns"]/1e6:.3f} ms。')
                else:
                    occupancy = '可运行核证据不足，以下为已观测核的占用参考。'
                for_cpu = [f'{item["thread_name"] or item["thread_id"]}（CPU{item["cpu"]}，'
                           f'{item["duration_ns"]/1e6:.3f} ms）' for item in episode['occupants'][:5]]
                rows.append((label,total,context,occupancy+'、'.join(for_cpu)))
    if not rows:
        return ''
    contents = ''.join(f'<tr><td>{label}</td>'+''.join('<td>'+escape(cell)+'</td>' for cell in cells)+'</tr>'
                       for label, *cells in rows)
    return ('<h4>帧内 Runnable 与抢占</h4><p>连续等待达到 2 ms 才展开取证。'
            '各核占用可重叠。等待差额按帧统计，新增丢帧归因需判定证据。</p>'
            '<div class="root-cause-table-wrap"><table class="root-cause-table"><thead><tr>'
            '<th>帧</th><th>等待汇总</th><th>长等待与直接抢占</th><th>等待期间的占核</th>'
            '</tr></thead><tbody>'+contents+'</tbody></table></div>')


def _compare_file_io(plan, pairs, samples, check, *, execute=None):
    from .inode_paths import InodePaths

    observed = {
        query: evidence['file_storage'] for query, sample in samples.items()
        if (evidence := sample.get('evidence')) and 'file_storage' in evidence
    }
    if not observed:
        return []
    paths = InodePaths(plan.sources.values(), lambda: (check() or False))
    paths.collect(dict(source_id=samples[query]['source_id'],
                       raw_identity=dict(dev=file['dev'], ino=file['ino_text']))
                  for query, evidence in observed.items() for file in evidence['files'])
    if paths.wanted:
        paths.load()

    for query, evidence in observed.items():
        sample = samples[query]
        sid = sample['source_id']
        for file in evidence['files']:
            path = paths.lookup(sid, file['dev'], file['ino_text'])
            if path and path.startswith('/'):
                file['path'] = path
        gaps = sample['gaps']
        if not evidence['page_capture']:
            gaps['file_io'] = 'filemap_not_observed'
        elif not evidence['block_capture']:
            gaps['file_io'] = 'block_request_not_observed'
        elif not any(file['linked_pages'] for file in evidence['files']):
            gaps['file_io'] = 'file_request_wait_chain_unverified'
        elif not any(file.get('path') for file in evidence['files']):
            gaps['file_io'] = 'cross_version_file_identity_unverified'

    eligible, bindings = [], {}
    for pair in pairs:
        frames = [pair['focal'], *pair['candidates']]
        if len(frames)<2 or not frames[0]:
            continue
        for scope, queries, comparable in _resource_comparison_scopes(frames):
            if not all(query in observed and samples[query]['scheduler_coverage']=='complete' for query in queries):
                continue
            platforms = {(samples[query]['platform'], samples[query]['layer']) for query in queries}
            if len(platforms)!=1:
                continue
            evidence = [observed[query] for query in queries]
            if all(any(file.get('path') and file['linked_pages'] for file in frame['files']) for frame in evidence):
                token = str(len(eligible))
                bindings[token] = dict(observation_id=pair['observation_id'], scope=scope,
                                       query_ids=queries, comparable=comparable)
                eligible.append(dict(observation_id=token, side=pair['side'],
                                     focal=evidence[0], candidates=evidence[1:]))
    if not eligible:
        return []
    receipt = (execute or native_unit.execute)(dict(schema='native-operation-evidence-comparison-request/1',
        operation_file_io_pairs=eligible), cancelled=lambda: (check() or False))
    if receipt.get('schema') != 'native-operation-file-io-comparison/1':
        raise ValueError('native operation file I/O comparison receipt is unavailable')
    return [dict(row, **bindings[row['observation_id']]) for row in receipt['pairs']]


def render_file_io(packet):
    if 'file_io' not in packet:
        return ''
    samples = packet['samples']
    measured = defaultdict(list)
    for comparison in packet['file_io']:
        measured[comparison['side'],comparison['observation_id']].append(comparison)
    labels = {
        'filemap_not_observed': '缺少页缓存新增点位',
        'block_request_not_observed': '缺少块请求点位',
        'file_request_wait_chain_unverified': '文件、块请求与线程等待未连通',
        'cross_version_file_identity_unverified': '缺少可核验的双侧文件身份',
    }
    rows = []
    gaps = defaultdict(set)
    for pair in packet['pairs']:
        focal = pair['focal']
        if not focal or not pair['candidates']:
            continue
        comparisons = measured[pair['side'],pair['observation_id']]
        compared_paths = {row['path'] for comparison in comparisons for row in comparison['comparisons']}
        frame_label = escape(f'目标帧 {focal["frame_id"]}' if pair['side']=='target' else f'基线帧 {focal["frame_id"]}（参考）')
        for comparison in comparisons:
            scope = comparison.get('scope','frame')
            points = aligned_trace_points(pair, comparison['query_ids']) if scope=='layout_to_draw' else None
            label_scope = frame_label if scope=='frame' else f'{frame_label} · {frame_scope_label(scope, points)}'
            for row in comparison['comparisons']:
                if comparison.get('comparable', True):
                    label = {'more_data': '块读取量增加', 'equal_data_longer_wait': '同量等待更久',
                             'mixed_or_no_increase': '已对照体量与等待'}[row['kind']]
                    label = f'{label}，额外等待 {row["excess_wait_ns"]/1e6:.3f} ms'
                    for field, segment in (('completion_to_wake_ns','完成到唤醒'),
                                           ('wake_to_resume_ns','唤醒到运行')):
                        values = [item.get(field) for item in (row['focal'],*row['controls'])]
                        if all(value is not None for value in values):
                            label += (f'。{segment}目标 {values[0]/1e6:.3f} ms，基线 '
                                      +'、'.join(f'{value/1e6:.3f} ms' for value in values[1:]))
                else:
                    label = '保存判定区间的等价计时边界未核实，仅列实测值'
                metrics = [f'{item["cache_4k_bytes"]/1024:g} KiB / {item["request_bytes"]/1024:g} KiB / '
                           f'{item["block_ns"]/1e6:.3f} ms / {item["wait_ns"]/1e6:.3f} ms'
                           for item in (row['focal'], *row['controls'])]
                rows.append([label_scope, row['path'], metrics[0], '；'.join(metrics[1:]), label])
        for frame in [focal, *pair['candidates']]:
            query = (frame.get('frame') or {}).get('query_id')
            sample = samples.get(query, {})
            reason = sample.get('gaps', {}).get('file_io')
            if not compared_paths:
                gaps[labels.get(reason, '双侧文件等待或帧覆盖不足')].add((pair['side'], pair['observation_id']))
            storage = (sample.get('evidence') or {}).get('file_storage') or {}
            for file in storage.get('files', ()):
                if file.get('path') in compared_paths:
                    continue
                label = escape(('目标' if frame['side']=='target' else '基线')+f'帧 {frame["frame_id"]}')
                block = (f'{file["request_bytes"]/1024:g} KiB / {file["block_ns"]/1e6:.3f} ms / '
                         f'{file["wait_ns"]/1e6:.3f} ms') if file['linked_pages'] else '块请求与等待待核实'
                metrics = f'{file["cache_4k_bytes"]/1024:g} KiB / '+block
                identity = io_object_label(file)
                status = '单侧观测' if file.get('path') else '单侧观测，文件路径待核实'
                rows.append([label, identity or '文件身份未记录',
                             metrics if frame['side']=='target' else '',
                             metrics if frame['side']=='baseline' else '', status])
    if not rows and not gaps:
        return ''
    table = ''.join(f'<tr><td>{label}</td>'+''.join('<td>'+escape(cell)+'</td>' for cell in cells)+'</tr>'
                    for label, *cells in rows)
    foot = '。'.join(f'{label}，涉及 {len(identities)} 个对照组' for label, identities in gaps.items())
    return ('<h4>帧内文件 I/O</h4><p>依次列出页缓存新增量（按 4 KiB 折算）、关联块读取量、'
            '块请求下发至完成的并集时长及线程等待。丢帧判定的贡献需另行核实。</p>'
            +(('<div class="root-cause-table-wrap"><table class="root-cause-table"><thead><tr>'
               '<th>帧</th><th>文件</th><th>焦点帧或目标观测</th><th>候选帧或基线观测</th><th>差异</th>'
               '</tr></thead><tbody>'+table+'</tbody></table></div>') if rows else '')
            +(f'<p>{escape(foot)}。</p>' if foot else ''))


def render_frame_evidence(stage, scope):
    rows = []
    frames = {frame['observation_id']: frame for side in (stage.get('frames') or {}).values()
              for frame in side or ()}
    for name, family in stage['families'].items():
        cells, counts = [], []
        shared = [item for item in family['shared_metrics'] if item['delta']]
        if shared:
            item = next((item for metric in FOCUS_METRICS[name] for item in shared if item['metric'] == metric),
                        shared[0])
            unit = 'ms' if item['unit'] == 'ns' else '次'
            value = f'{item["delta"]/1e6:+.3f}' if unit == 'ms' else f'{item["delta"]:+d}'
            object_label = f'（{escape(item["object"])}）' if item['object'] else ''
            comparison = f'{METRICS[item["metric"]]}{object_label}累计值 {value} {unit}。'
        elif family['shared_metrics']:
            comparison = '已对照指标的累计值一致。'
        elif all((family[side] or {}).get('metrics') for side in ('target', 'baseline')):
            comparison = '双侧有观测，同口径差异待确认。'
        else:
            comparison = '双侧同口径资源证据不足。'
        observations = [{(row['metric'], row['object']): row for row in (family[side] or {}).get('metrics', ())}
                        for side in ('target', 'baseline')]
        for metric in FOCUS_METRICS[name]:
            keys = sorted(key for key in observations[0].keys() & observations[1].keys() if key[0] == metric)
            if not keys:
                continue
            key = keys[0]
            facts = []
            for observation in observations:
                row = observation[key]
                value = (f'{row["value"]/1e6:.3f} ms（{row["per_second"]/1e6:.1f} ms/s）' if row['unit'] == 'ns'
                         else f'{row["value"]} 次（{row["per_second"]:.1f} 次/s）')
                if row['first_source_line'] >= 0:
                    value += f'，Trace 行 {row["first_source_line"]}–{row["last_source_line"]}'
                facts.append(value)
            label = f'（{escape(key[1])}）' if key[1] else ''
            comparison += f'<br>{METRICS[metric]}{label}，目标 {facts[0]}，基线 {facts[1]}。'
        if name == 'application_cpu':
            for target_id, baseline_id in stage.get('frame_pairs', ()):
                workloads = [{item['object']: item['duration_ns'] for item in frames[identity]['totals'][name]
                              if item['relation'] == 'function_running'} for identity in (target_id, baseline_id)]
                for workload in sorted(workloads[0].keys() & workloads[1].keys()):
                    target, baseline = (values[workload] for values in workloads)
                    comparison += (f'<br>已确认对应帧的 {escape(workload)} 标记内 Running（含子调用）为 '
                                   f'{target/1e6:.3f} 比 {baseline/1e6:.3f} ms（目标 / 基线）。')
        for side in ('target', 'baseline'):
            lines = []
            affected = set()
            coverage = stage.get('coverage', {}).get(side, {})
            loss = (coverage.get('trace_integrity') or {}).get('status') == 'loss_observed'
            for frame in (stage.get('frames') or {}).get(side) or ():
                evidence = frame['families'][name]
                measurements = frame['totals'][name]
                if measurements or (name == 'display' and (frame.get('presentation') or frame.get('content_paths'))):
                    lines.append(f'<strong>{escape(frame["observation_id"])}</strong>（TID {frame["thread_id"]}）')
                for item in measurements:
                    relation, obj = item['relation'], item['object']
                    matching = [row for row in evidence if row['relation'] == relation and row['object'] == obj]
                    refs = sorted({row[key] for row in matching for key in ('first_source_line', 'last_source_line')
                                   if row[key] >= 0})
                    proof = (f'，Trace 行 {refs[0]}–{refs[-1]}，完整区间见证据账本' if refs else '，原始点位行号未保留')
                    obj_label = f'（{escape(obj)}）' if obj else ''
                    lines.append(f'{FRAME_RELATIONS[relation]}{obj_label} {item["duration_ns"]/1e6:.3f} ms{proof}')
                    if relation in LOCAL_EFFECT and not loss and refs:
                        affected.add(frame['observation_id'])
                if name == 'display' and (path := frame.get('presentation')):
                    for layer in path['layers']:
                        if layer.get('presentation_claim') is True:
                            lines.append(f'已核实应用帧到显示帧，surface token {layer["surface_token"]}，'
                                         f'display token {layer["display_token"]}，呈现时刻 {layer["present_ns"]} ns')
                        elif layer.get('reason'):
                            lines.append(f'呈现链断点 {escape(layer["reason"])}')
                if name == 'display':
                    for path in frame.get('content_paths', ()):
                        steps = [f'{escape(path[step]["name"])}（Trace 行 {path[step]["source_line"]}）'
                                 for step in ('producer', 'flush', 'acquire', 'composition', 'commit', 'present_fence')
                                 if path.get(step)]
                        if steps:
                            status = '已绑定应用帧及呈现证据' if path.get('presentation_claim') else '已绑定应用帧及提交证据'
                            lines.append(status + '，' + ' → '.join(steps))
            cells.append('<br>'.join(lines) or '未获得可定位到本阶段丢帧的证据')
            counts.append(len(affected))
        rows.append('<tr>'+''.join(f'<td>{cell}</td>' for cell in (
            DIMENSIONS[name], comparison, *cells,
            f'已核实帧内占用或等待 {counts[0]} / {counts[1]} 帧。新增丢帧贡献待核实。{FRAME_GAPS[name]}'))+'</tr>')
    sources = '，'.join(f'{label} {escape(coverage["source_id"])}'
                        for side, label in (('target', '目标'), ('baseline', '基线'))
                        if (coverage := stage.get('coverage', {}).get(side)))
    return (f'<h4>执行 {escape(stage["execution_id"])}，{scope}的逐项证据</h4>'
            f'<p>Trace 来源 {sources or "未保留"}。已核实对应帧 {len(stage.get("frame_pairs", ()))} 对。</p>'
            '<div class="root-cause-table-wrap"><table class="root-cause-table"><thead><tr>'
            '<th>资源</th><th>阶段差异</th><th>目标帧证据</th><th>基线帧证据</th><th>帧影响与断点</th>'
            '</tr></thead><tbody>'+''.join(rows)+'</tbody></table></div>')


def _stage_labels(execution_flow):
    return {(stage['execution_id'], stage['index']): label
            for stage in (execution_flow or {}).get('stages', ())
            if (label := stage_interval_label(stage))}


def _short_wait_explanation(records, ledger):
    measured = [(row, row['comparison']['short_evidence']) for row in records
                if row['comparison'].get('short_evidence')]
    if not measured:
        return ''
    if len({row['target_frame'] for row,_ in measured})!=len(measured):
        return ''
    categories = (('wakeup','唤醒后等上核'), ('switch_out_ready','切出后仍就绪'),
                  ('unverified','起止事件未核实'))
    parts = []
    for key, label in categories:
        target, baseline = (sum(item[side][key]['count'] for _, item in measured)
                            for side in ('target','baseline'))
        delta = sum(item['target'][key]['duration_ns']-item['baseline'][key]['duration_ns']
                    for _, item in measured)
        if target or baseline:
            parts.append(f'{label}为目标 {target} 次、基线 {baseline} 次，时长差 {delta/1e6:+.3f} ms')
    if not parts:
        return ''
    text = f'其中 {len(measured)} 对一对一帧可逐段核对。'+'。'.join(parts)+'。'
    examples = [(row,item['target']['representative_waker']) for row,item in measured
                if item['target'].get('representative_waker', {}).get('thread_name')]
    if examples:
        row, example = max(examples,key=lambda entry:(entry[1]['count'],entry[1]['duration_ns']))
        frames = {frame['identity']: frame for frame in ledger['frames']}
        frame_id = frames.get(row['target_frame'], {}).get('frame_id')
        subject = f'目标帧 {frame_id}' if frame_id is not None else '代表样本'
        process = '应用内线程' if example['same_process'] else '线程'
        interval = ''
        if point := example['point']:
            point = point.split(' (owner tid:',1)[0]
            meaning = 'ART 字符串驻留表锁竞争' if point=='Lock contention on InternTable lock' else '锁竞争'
            interval = f'在{trace_endpoint_label(meaning,point)}区间，'
        text += (f'{subject} {interval}{process} <code>{escape(example["thread_name"])}</code> 唤醒等待线程 '
                 f'{example["count"]} 次，唤醒后等上核累计 {example["duration_ns"]/1e6:.3f} ms。')
        if interval:
            text += '持锁方待核实。'
    transitions = {target for target,_ in ledger['transitions']['target_only_jank']}
    changed = [row for row,_ in measured if row['target_frame'] in transitions]
    if changed and len(changed)<len(measured):
        ns = sum(row['delta_ns'] for row in changed)
        text += f'其中 {len(changed)} 对为基线正常、目标丢帧，短等待累计多 {ns/1e6:.3f} ms。'
    return text


def _io_wait_explanation(records, ledger):
    observed = [(record,pair) for record in records for pair in (record['comparison'].get('io_callers') or ())]
    if not observed:
        return ''
    record, pair = max(observed,key=lambda entry:entry[1]['target']['duration_ns']-entry[1]['baseline']['duration_ns'])
    target, baseline = (pair[side] for side in ('target','baseline'))
    frames = {frame['identity']: frame['frame_id'] for frame in ledger['frames']}
    a, b = (frames.get(record[side+'_frame']) for side in ('target','baseline'))
    subject = f'目标帧 {a} 对基线帧 {b}，' if a is not None and b is not None else ''
    caller = trace_endpoint_label('内核页加载' if target['caller']=='fusion_page_load' else '内核阻塞点位',
                                  target['caller'])
    text = (f'{subject}{caller}等待为目标 {target["count"]} 次、{target["duration_ns"]/1e6:.3f} ms，'
            f'基线 {baseline["count"]} 次、{baseline["duration_ns"]/1e6:.3f} ms。')
    longest = target['longest_ns']-baseline['longest_ns']
    if target['count']>1 and baseline['count']==1:
        remainder = target['duration_ns']-target['longest_ns']
        text += f'目标其余 {target["count"]-1} 次累计 {remainder/1e6:.3f} ms。'
    text += f'两侧各自最长一次的时长差 {longest/1e6:+.3f} ms。'
    if (record['target_frame'],record['baseline_frame']) in {
            tuple(pair) for pair in ledger['transitions']['target_only_jank']}:
        text += '这对帧从基线正常变为目标丢帧。'
    if any(row['raw_iowait_zero_count'] for row in (target,baseline)):
        text += 'Trace 有原始 iowait=0 的等待记录。'
    return text+'具体文件和块请求待核实。'


def render_background_summary(packet, ledger=None, *, execution_flow=None, summary_findings=None):
    """Project saved stage measurements after the frame findings."""
    from .operation_conclusion_policy import Candidate, worth_highlight

    application = defaultdict(list)
    shared = defaultdict(list)
    observed = set()
    comparable = set()
    cpu_0_3 = []
    shell_temperatures = {side: [] for side in ('target', 'baseline')}
    sides = ('target', 'baseline')
    app_metrics = (
        ('application_cpu','running_ns','主线程 CPU 运行时长'),
        ('application_cpu','runnable_ns','主线程等待 CPU 的时长'),
        ('storage_io','app_io_wait_ns','主线程 I/O 等待时长'),
    )
    scope_labels = _stage_labels(execution_flow)
    for stage in (packet or {}).get('stages', ()):
        scope = stage['execution_id'], stage['index']
        coverage = [stage.get('coverage', {}).get(side, {}) for side in sides]
        if all(not item.get('reason') and
               (item.get('trace_integrity') or {}).get('status') != 'loss_observed' and
               (packet.get('sources', {}).get(item.get('source_id'), {}).get('application_pid') or 0)>0
               for item in coverage):
            for family, metric, _ in app_metrics:
                facts = stage['families'].get(family, {})
                values = [next((row['value'] for row in (facts.get(side) or {}).get('metrics', ())
                                if row['metric']==metric and row['object']=='main'), None) for side in sides]
                if None not in values:
                    application[metric].append((scope, values))
            cpu = stage['families'].get('application_cpu', {})
            per_cpu = [{row['object']: row['value'] for row in (cpu.get(side) or {}).get('metrics', ())
                        if row['metric']=='running_cpu_ns'} for side in sides]
            cores = ('0', '1', '2', '3')
            if all(all(core in counts for core in cores) for counts in per_cpu):
                cpu_0_3.append((scope, [sum(counts[core] for core in cores) for counts in per_cpu]))
        for family, facts in stage['families'].items():
            if any((facts.get(side) or {}).get('metrics') for side in sides):
                observed.add(family)
            if facts['shared_metrics']:
                comparable.add(family)
            focus = set(FOCUS_METRICS[family])
            if family == 'frequency_thermal':
                focus.add('shell_temperature_residence_ns')
                for side in sides:
                    shell_temperatures[side].extend(int(row['object'].rsplit(' / ', 1)[1].removesuffix(' m°C')) / 1000
                        for row in (facts.get(side) or {}).get('metrics', ())
                        if row['metric']=='shell_temperature_residence_ns' and row['value']>0)
            shared[family].extend((row, stage) for row in facts['shared_metrics']
                                  if row['metric'] in focus and row['delta'] and
                                  (family,row['metric'],row['object']) != ('storage_io','app_io_wait_ns','main') and
                                  family != 'application_cpu')

    lines = []
    stage_cpu = None
    running, runnable = (application[key] for key in ('running_ns','runnable_ns'))
    if summary_findings is not None and running and [s for s,_ in running]==[s for s,_ in runnable]:
        cpu, ready = (sum(t-b for _,(t,b) in rows) for rows in (running,runnable))
        scopes = list(dict.fromkeys(scope_labels.get(scope) for scope,_ in running))
        if cpu>0 and all(scopes) and worth_highlight(len(running),cpu):
            text = ('<li><strong>同一阶段内主线程执行时间增加。</strong>'
                    f'{ "、".join(scopes)}，主线程累计多运行 {cpu/1e9:.3f} s，'
                    f'等 CPU 累计{"多" if ready>=0 else "少"} {abs(ready)/1e6:.3f} ms。'
                    '这些是阶段累计值，结合操作时长和帧级证据判断影响。</li>')
            stage_cpu = Candidate('stage-resource-context',0,None,cpu,text)
    by_scope = defaultdict(list)
    for _, metric, label in app_metrics:
        rows = application[metric]
        if not rows:
            continue
        target, baseline = map(sum, zip(*(values for _, values in rows)))
        if not worth_highlight(len(rows),abs(target-baseline)):
            continue
        direction = '多' if target > baseline else '少'
        divisor, unit = (1e9, 's') if min(target, baseline) >= 1e9 else (1e6, 'ms')
        scopes = tuple(scope for scope, _ in rows)
        by_scope[scopes].append(f'{label}累计为目标 {target/divisor:.3f} {unit}、'
                                f'基线 {baseline/divisor:.3f} {unit}，{direction} {abs(target-baseline)/divisor:.3f} {unit}。')
    if cpu_0_3:
        target, baseline = map(sum, zip(*(values for _, values in cpu_0_3)))
        if worth_highlight(len(cpu_0_3),abs(target-baseline)):
            direction = '多' if target > baseline else '少'
            scopes = tuple(scope for scope, _ in cpu_0_3)
            by_scope[scopes].append(f'应用在 CPU0–3 上累计运行 {target/1e9:.3f} s，'
                                    f'基线 {baseline/1e9:.3f} s，{direction} {abs(target-baseline)/1e9:.3f} s。')
    for scopes, metrics in by_scope.items():
        by_bounds = defaultdict(list)
        for scope in scopes:
            by_bounds[scope_labels.get(scope)].append(scope[0])
        covered = []
        for bounds, executions in by_bounds.items():
            if bounds is None:
                covered.append(f'{len(executions)} 个起止事件未记录的区间')
                continue
            count = f'{len(executions)} 对执行' if len(set(executions)) == len(executions) else f'{len(executions)} 个区间'
            covered.append(f'{bounds}（{count}）')
        lines.append(f'<li>统计范围为{"、".join(covered)}。{"".join(metrics)}</li>')
    seen = set()
    frame_lines = []
    frame_points = {(group['id'], row['target_frame']): (focal['start_point'], focal['end_point'])
                    for group in (ledger or {}).get('frame_milestones', ()) for row in group['rows']
                    if (focal := row.get('focal')) and focal.get('start_point') and focal.get('end_point')}
    for finding in (ledger or {}).get('findings', ()):
        if (finding['direction']!='target' or finding['verified_delta'] is not None or not finding['delta_ns'] or
                not finding['mechanism'].startswith(('scheduler:', 'resource:', 'file-io:'))):
            continue
        records = finding['records']
        frames = len(finding['target_frames'])
        if not worth_highlight(frames,finding['delta_ns']):
            continue
        family = tuple(finding['mechanism'].split(':')[:2])
        if family in seen:
            continue
        seen.add(family)
        comparisons = [row['comparison'] for row in records]
        short = family == ('scheduler', 'short-runnable')
        count = (sum(row['short']['delta_count'] for row in comparisons)
                 if short and len(records)==frames else 0)
        detail = f'短等待多 {count} 次，' if count > 0 else ''
        bound = '至少' if any(row.get('conservative') for row in comparisons) else ''
        reference = ''
        title = finding['title']
        if len(comparisons) == 1 and not bound:
            row, = comparisons
            reference = f'（目标 {row["focal_ns"]/1e6:.3f} ms，基线 {row["mean_ns"]/1e6:.3f} ms）'
        title = escape(title)
        if all(row.get('scope')=='layout_to_draw' for row in comparisons):
            label = '布局完成到开始绘制期间'
            points = {tuple(row['trace_points']) if row.get('trace_points') else
                      frame_points.get(('layout_to_draw', record['target_frame']))
                      for row, record in zip(comparisons, records)}
            if len(points)==1 and None not in points:
                (start, end), = points
                scope = frame_scope_label('layout_to_draw', (start, end)) + '期间'
                title = title.replace(label, scope, 1) if label in title else f'{scope}，{title}'
            elif label not in title:
                title = f'{label}，{title}'
        explanation = (_short_wait_explanation(records, ledger) if short else
                       _io_wait_explanation(records, ledger) if family==('resource','storage_io') else '')
        text = (f'<li>{title}。涉及 {frames} 个目标丢帧样本，{detail}'
                f'比各自基线对照累计{bound}多 {finding["delta_ns"]/1e6:.3f} ms{reference}。{explanation}</li>')
        frame_lines.append(text)
        if summary_findings is not None:
            summary_findings.append(Candidate('frame-resource',frames,None,finding['delta_ns'],text,
                                              frames=frozenset(finding['target_frames']),
                                              difference_category='I/O 阻塞' if family==('resource','storage_io') else ''))
    if stage_cpu:
        summary_findings.append(stage_cpu)
    for family, candidates in shared.items():
        if not candidates:
            continue
        # Compare magnitudes only within a metric with the same unit.
        metric_order = (*FOCUS_METRICS[family], 'shell_temperature_residence_ns')
        metric = next(metric for metric in metric_order if any(row['metric']==metric for row,_ in candidates))
        row, stage = max((item for item in candidates if item[0]['metric']==metric),
                         key=lambda item: abs(item[0]['delta']))
        subject = row['object']
        if metric == 'shell_temperature_residence_ns':
            sensor, value = subject.rsplit(' / ', 1)
            subject = f'{sensor} / {int(value.removesuffix(" m°C"))/1000:g} °C'
        title = METRICS[metric] + (f'（{subject}）' if subject else '')
        def format_value(value):
            return f'{value/1e6:.3f} ms' if row['unit'] == 'ns' else f'{value} 次'
        direction = '多' if row['delta'] > 0 else '少'
        scope = scope_labels.get((stage['execution_id'], stage['index'])) or '起止事件未记录'
        lines.append(f'<li>{escape(DIMENSIONS[family])}。执行 {escape(stage["execution_id"])}，{scope}，'
                     f'{escape(title)}{direction} {format_value(abs(row["delta"]))}'
                     f'（目标 {format_value(row["target"])}，基线 {format_value(row["baseline"])}）。</li>')
    if all(shell_temperatures.values()) and 'frequency_thermal' not in comparable:
        target, baseline = (shell_temperatures[side] for side in sides)
        lines.append(f'<li>壳温测点记录为目标 {min(target):.2f}–{max(target):.2f} °C、'
                     f'基线 {min(baseline):.2f}–{max(baseline):.2f} °C。采集层和限频影响待核实。</li>')
    if not frame_lines and not lines:
        return ''
    missing = '、'.join(DIMENSIONS[family] for family in DIMENSIONS
                       if family in ('memory','interrupts','display') and family not in observed)
    qualifier = (f'{missing}缺少可用的阶段点位。' if packet and missing else '')
    unresolved = '、'.join(DIMENSIONS[family] for family in ('system_cpu','frequency_thermal')
                          if family in observed and family not in comparable)
    if unresolved:
        qualifier += f'{unresolved}已有采集记录，双侧采集层与指标定义待核实。'
    return ('<div class="operation-resource-summary"><h3>系统资源与运行背景</h3><ul>'
            + ''.join(frame_lines + lines) + f'</ul><p>{qualifier}这些差异对丢帧的贡献待核实。</p></div>')


def render(packet, *, execution_flow=None):
    rows = []
    conclusions = []
    frame_evidence = []
    scopes = _stage_labels(execution_flow)
    for stage in packet['stages']:
        stage_lengths = []
        counts = []
        coverage = stage.get('coverage', {})
        frame_refs = stage.get('frame_refs', {})
        for side in ('target', 'baseline'):
            sid = coverage.get(side, {}).get('source_id')
            if sid is not None:
                begin,end=stage['windows'][sid]
                stage_lengths.append(f'{(end-begin)/1e6:.3f} ms')
                if sid in frame_refs:
                    counts.append(len(frame_refs[sid]))
        notes = []
        main_metrics = {row['metric']: row for row in stage['families']['application_cpu']['shared_metrics']
                        if row['object'] == 'main'}
        for metric, label in (('running_ns', '主线程 CPU 运行时间'), ('runnable_ns', '主线程等待 CPU 的时间')):
            if metric in main_metrics:
                target, baseline = main_metrics[metric]['target'], main_metrics[metric]['baseline']
                notes.append(f'{label}为 {target/1e6:.3f} 比 {baseline/1e6:.3f} ms（目标 / 基线）')
        shared = [item for family in stage['families'].values() for item in family['shared_metrics']]
        if shared and any(item.get('main_thread_layer') == 'guest' for item in coverage.values()):
            verdict = '仅对照已核实的客体主线程运行和等待时间，宿主资源归属待核实。'
        elif any(item.get('layer') == 'host_or_guest_unresolved' for item in coverage.values()):
            verdict = '采集所见已列出，宿客归属待核实，资源差异暂无法确认。'
        elif any(item['delta'] for item in shared):
            verdict = '已观测到同口径阶段资源指标的累计值差异。'
        elif shared:
            verdict = '可对照的资源指标累计值一致。'
        else:
            verdict = '可对照的资源证据不足，资源差异暂无法确认。'
        if notes:
            verdict += '，'.join(notes) + '。'
        if len(counts) == 2 and any(counts):
            verdict += f'阶段内已记录的丢帧样本为 {counts[0]} 比 {counts[1]} 帧。'
        scope = scopes.get((stage['execution_id'], stage['index'])) or '区间起止事件待核实'
        conclusions.append(f'<li>执行 {escape(stage["execution_id"])}，{scope}。'
                           f'{verdict}资源差异影响的帧数待核实。</li>')
        stage_label = scope
        if stage.get('frames'):
            frame_evidence.append(render_frame_evidence(stage, scope))
        if stage_lengths:
            stage_label += '<br>'+' / '.join(stage_lengths)
        for name, family in stage['families'].items():
            labels = []
            for side in ('target', 'baseline'):
                metrics = (family[side] or {}).get('metrics', ())
                lines = []
                if (family[side] or {}).get('main_scheduler_coverage') == 'incomplete':
                    lines.append('可核实主线程运行时间，缺少唤醒点，就绪等待不作阶段对比。'
                                 if family[side].get('main_running_coverage')=='complete'
                                 else '主线程调度记录不完整，运行和就绪等待时间不作阶段对比。')
                for metric in metrics:
                    title = escape(METRICS[metric['metric']])
                    obj = metric['object']
                    if obj and metric['metric'] == 'shell_temperature_residence_ns':
                        sensor, value = obj.rsplit(' / ', 1)
                        obj = f'{sensor} / {int(value.removesuffix(" m°C"))/1000:g} °C'
                    if obj:
                        title += f'（{escape(obj)}）'
                    value = (f'{metric["value"]/1e6:.3f} ms'
                             if metric['unit'] == 'ns' else f'{metric["value"]} 次')
                    normalized = (f'{metric["per_second"]/1e6:.3f} ms/s'
                                  if metric['unit'] == 'ns' else f'{metric["per_second"]:.3f} 次/s')
                    refs = (f'，行 {metric["first_source_line"]}–{metric["last_source_line"]}'
                            if metric['first_source_line'] >= 0 else '')
                    lines.append(f'{title} {value}（{normalized}{refs}）')
                gap = (stage.get('coverage', {}).get(side) or {}).get('reason')
                absent = {'stage_window_exceeds_native_query_budget':'超过单段查询预算',
                          'resource_trace_has_no_usable_events':'Trace 中未采到可用的资源证据',
                          'resource_query_failed':'Trace 资源查询失败'}.get(gap,'证据不足')
                labels.append('<br>'.join(lines) if lines else absent)
            comparable = [item for item in family['shared_metrics'] if item['delta']]
            differences = '<br>'.join(
                f'{escape(METRICS[item["metric"]])}'
                f'{("（"+escape(item["object"])+"）") if item["object"] else ""} '
                + (f'{item["delta"]/1e6:+.3f} ms' if item['unit']=='ns' else f'{item["delta"]:+d} 次')
                for item in comparable)
            rows.append('<tr>'+''.join(f'<td>{cell}</td>' for cell in
                (escape(stage['execution_id']), stage_label, DIMENSIONS[name], *labels,
                 differences or '—'))+'</tr>')
    if not rows:
        return ''
    return ('<section><h3>系统资源与运行背景结论</h3><ul>'+''.join(conclusions)+'</ul>'+''.join(frame_evidence)+'</section>'
            '<details class="root-statistics-section"><summary>系统资源与运行背景明细</summary>'
            '<p>各侧按阶段实际时长统计。卓易通按采集所见展示，宿客归属和关联留待核实。'
            '送显信号仅用于核对运行背景。</p>'
            '<div class="root-cause-table-wrap"><table class="root-cause-table"><thead><tr>'
            '<th>执行 ID</th><th>阶段时长（目标 / 基线）</th><th>资源</th><th>目标</th><th>基线</th><th>累计差值</th>'
            '</tr></thead><tbody>'+''.join(rows)+'</tbody></table></div></details>')
