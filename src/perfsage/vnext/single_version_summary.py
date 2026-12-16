"""Single-version report composition from saved decisions and bounded native observations."""
from .run_pipeline import summary_directory
from collections import defaultdict
from html import escape
import json
import logging
from pathlib import Path

from perfsage import native_unit
from perfsage.report_recovery import atomic_json
from ..analysis.result_formatting import io_object_label, saved_io_objects
from .contracts import stable_id
from .operation_count_projection import operation_key
from .operation_radar import investigate_capture
from .summary_sources import SummarySourceInputs
from .summary_statistics import SavedStatistics, _project, ms, root_group_ref, saved_impact_ns

LOG = logging.getLogger(__name__)
SCHEMA = 'single-version-summary/1'
OPERATION_FIELDS = ('app_name', 'test_scene_name', 'atom_scene_operation')
_TITLES = {
    'art_runtime_lock': 'ART 运行时锁等待',
    'java_monitor': 'Java Monitor 锁等待',
    'cpu_supply': 'CPU 供给不足（估算）',
}
_CALIBERS = {
    ('function_load', 'running'): '函数独占 Running',
    ('function_load', 'sleep'): '等待区间内关联线程函数 Running',
    ('art_runtime_lock', 'sleep'): '锁阻塞区间并集',
    ('java_monitor', 'sleep'): '锁阻塞区间并集',
    ('io_blocking', 'io'): '线程 I/O 阻塞',
    ('cpu_scheduling_delay', 'runnable'): '线程 Runnable 等待',
    ('sleep_dependency', 'sleep'): '等待区间内关联线程调度时长',
}


def eligible(manifest, result):
    from .version_summary import _version_scope
    return (result.get('kind', 'trace') == 'trace' and bool(result.get('frame_card_schema'))
            and (result.get('report_layout') or {}).get('has_baseline') is False
            and (result.get('overview', {}).get('operation_comparison') or {}).get('status') == 'available'
            and _version_scope(manifest))


def selected_operation_keys(overview, config):
    from .operation_agent_summary import select

    if receipt:=overview.get('main_agent'):
        from .finding_evidence import operation_key
        selected=set(receipt['selected'])
        return {tuple(row[field] for field in OPERATION_FIELDS) for row in overview['operation_comparison']['rows']
                if operation_key(row) in selected}
    intensity = config.get('analysis_intensity', 'medium')
    rows = select(overview, has_baseline=False, intensity=intensity, statistics_only=intensity != 'medium')
    return {tuple(row[field] for field in OPERATION_FIELDS) for row in rows}


def _admitted(cause):
    return (cause.get('root_cause_id') not in (None, '', 'unknown', 'content_submission_observed')
            and cause.get('status') not in ('insufficient', 'candidate', 'observed', 'rejected')
            and cause.get('causal_qualifier') not in ('correlated', 'hypothesis', 'unknown')
            and (cause.get('status') == 'supported' or cause.get('impact_admission') == 'admitted'))


_WORK_STAGES = {'measure': '界面测量', 'layout': '界面布局', 'traversal': '视图树遍历',
                'Record View#draw()': '绘制'}


def _cause_facts(row, frame):
    causes = frame.get('analysis_results') or ()
    work_stages = defaultdict(list)
    if any(cause.get('root_cause_id') == 'io_blocking' for cause in causes):
        for cause in causes:
            for point in cause.get('primary_function_markers') or ():
                if point['name'] in _WORK_STAGES and point.get('thread_id') == row.get('thread_id'):
                    work_stages[point['name']].append((point['start_ns'], point['end_ns']))
    for cause in causes:
        if not _admitted(cause):
            continue
        kind = cause['root_cause_id']
        state = cause.get('scheduler_state')
        hypothesis = cause.get('state_hypothesis') or {}
        function = (cause.get('function') or cause.get('primary_function')
                    or (cause.get('function_detail') or {}).get('name') or hypothesis.get('function')
                    or (hypothesis.get('function_detail') or {}).get('name'))
        sleep = cause.get('sleep_detail') or {}
        markers = cause.get('primary_function_markers') or cause.get('trace_markers') or ()
        marker = next(iter(markers), {})
        lock_spans = [(point['start_ns'], point['end_ns']) for point in cause.get('trace_markers') or ()
                      if type(point.get('start_ns')) is int and type(point.get('end_ns')) is int]
        tid = cause.get('root_cause_thread_id') or cause.get('thread_id') or row.get('thread_id')
        scope = row.get('scope') or {}
        operation_start = scope.get('operation_start_us')
        events = (frame.get('summary_context') or {}).get('events', ())
        stages = [event for event in events
                  if event['kind'] == 'lifecycle' and event.get('thread_id') == row.get('thread_id')
                  and type(event.get('start_ns')) is int and type(event.get('end_ns')) is int
                  and type(operation_start) is int and operation_start * 1000 <= event['start_ns']
                  and event['start_ns'] < row['end_ns']]
        previous_stage = max((event for event in stages if event['end_ns'] <= row['start_ns']),
                             key=lambda item: item['end_ns'], default={})
        stage = min((event for event in stages if event['end_ns'] > row['start_ns']),
                    key=lambda item: item['end_ns'] - item['start_ns'], default={})
        detail = cause.get('function_detail') or hypothesis.get('function_detail') or {}
        caliber = (cause.get('impact_caliber') or _CALIBERS.get((kind, state))
                   or ('CPU 供给损失估算' if kind == 'cpu_supply' else '同类问题影响时长'))
        if kind == 'function_load' and state == 'running' and detail.get('equivalent_exclusive_running_ns') is not None:
            caliber = '等效大核排他 Running'
        estimated = (kind == 'cpu_supply' or cause.get('impact_kind') in ('estimated', 'upper_bound')
                     or cause.get('impact_admission') == 'frequency_source_model')
        title = _TITLES.get(kind, cause['root_cause'])
        blocker = sleep.get('blocker_thread_name')
        dependency = sleep.get('root_cause') or {}
        relation = dependency.get('mechanism')
        if kind == 'sleep_dependency':
            title = (blocker or '关联线程') + (' 调度等待与优先级反转迹象' if relation == 'priority_inversion'
                                            else ' 与帧线程等待关联')
        if kind.startswith('sparse_blocker_running_'):
            title = (blocker or '关联线程') + ' 在等待区间内执行'
        if kind == 'cpu_supply' and state == 'sleep':
            title = '关联线程 CPU 供给不足（估算）'
        if kind == 'function_load' and function:
            title = function + (' 关联线程执行负载' if state == 'sleep' else ' 执行负载')
        group = stable_id('single-version-finding', (root_group_ref(dict(cause, function=function)), state,
            blocker if kind == 'sleep_dependency' else None,
            relation if kind == 'sleep_dependency' else None,
            estimated))
        impact = saved_impact_ns(cause) if row.get('count', 1) == 1 else None
        yield group, dict(title=title, kind=kind, caliber=caliber, impact_ns=impact,
            estimated=estimated, frame_id=frame.get('vsync_id'), trace=row['trace_name'],
            source_id=row['source_id'], thread_id=row.get('thread_id'), start_ns=row.get('start_ns'),
            end_ns=row.get('end_ns'), scope=scope, cause_tid=tid, state=state,
            stage=stage.get('name'), previous_stage=previous_stage.get('name'),
            work_stages=dict(work_stages) if kind == 'io_blocking' else {},
            point_intervals=[(point['start_ns'], point['end_ns']) for point in markers
                             if point.get('thread_id') == row.get('thread_id')
                             and type(point.get('start_ns')) is int and type(point.get('end_ns')) is int],
            function=function, function_calls=detail.get('calls'),
            **{k:detail[k] for k in ('exclusive_running_ns','uncovered_exclusive_running_ns') if k in detail},
            io_objects=[obj['file'] for obj in saved_io_objects(cause)] if kind == 'io_blocking' else [],
            point=marker.get('name') or function, point_start_ns=marker.get('start_ns'),
            point_end_ns=marker.get('end_ns'), frame_point=frame.get('function_name'),
            lock_spans=lock_spans if kind in ('art_runtime_lock', 'java_monitor') else [],
            evidence=(cause.get('evidence') or '').strip('； '),
            blocker=blocker, blocker_runnable=bool((dependency.get('priority_relation') or {}).get('runnable_dominant')),
            blocker_tid=sleep.get('blocker_thread_id'),
            blocked_point=(sleep.get('blocked_subject') or {}).get('name')
                if (sleep.get('blocked_subject') or {}).get('kind') not in (None, 'thread') else None)


def _project_findings(groups, frames):
    ranked = []
    for group, members in groups.items():
        # Multiple rows or overlapping claims about the same physical frame
        # contribute one count and at most the largest same-caliber duration.
        representative = max(members.values(), key=lambda item: (
            item['impact_ns'] is not None, item['impact_ns'] or 0, bool(item['point'])))
        caliber = representative['caliber']
        rows = [(0, index, frames[index]['count'], item['impact_ns'] if item['impact_ns'] is not None
                 and item['caliber'] == caliber else 0, frames[index]['count'] if item['impact_ns'] is not None
                 and item['caliber'] == caliber else 0) for index, item in members.items()]
        count, duration, measured = map(int, _project(rows, 1)[:3])
        ranked.append(dict(id=group, title=representative['title'], frames=count,
            impact_ns=duration if measured else None, measured_frames=measured,
            caliber=caliber, estimated=representative['estimated'], sample=representative))
    # Durations can order findings only within a shared measurement basis.
    return sorted(ranked, key=lambda item: (-item['frames'], item['estimated'], item['caliber'],
        -(item['impact_ns'] or 0), item['title']))


class SingleVersionFacts:
    """Accumulate the original single-version facts while operation inputs stream."""
    def __init__(self, result, check):
        self.source_names = {source['source_id']: str(source.get('capture_name') or source.get('path') or '').replace(
            '\\', '/').rsplit('/', 1)[-1] for source in result.get('sources', ())}
        self.index = SavedStatistics(check)
        self.operations = defaultdict(set)
        self.saved_frames = defaultdict(dict)
        self.groups = defaultdict(lambda: defaultdict(dict))
        self.global_groups = defaultdict(dict)
        self.supply_profiles = {}

    def add(self, row):
        if row.get('side') != 'target' or row.get('metric_kind') != 'jank':
            return
        self.index.add(row)
        identity = self.index.observations.get(row.get('observation_id'))
        if identity is None:
            return
        operation = operation_key(row)
        if identity not in self.operations[operation]:
            from .supply_breakdown import collect_frame
            collect_frame(self.supply_profiles,row,operation=operation)
        self.operations[operation].add(identity)
        frame = (row.get('frame_card') or {}).get('target') or {}
        saved = self.saved_frames[operation].setdefault(identity, dict(
            **{key: row.get(key) for key in ('source_id', 'thread_id', 'start_ns', 'end_ns', 'observation_id')},
            scope=row.get('scope') or {}, frame_id=frame.get('vsync_id')))
        named = dict(row, trace_name=self.source_names.get(row['source_id']) or frame.get('trace_name') or row.get('trace_id'))
        for group, fact in _cause_facts(named, frame):
            if fact['kind'] == 'io_blocking' and fact['cause_tid'] == saved['thread_id'] and fact['impact_ns'] is not None:
                saved['io_root_ns'] = max(saved.get('io_root_ns', 0), fact['impact_ns'])
            for members in (self.groups[operation][group], self.global_groups[group]):
                previous = members.get(identity)
                if previous is None or (fact['impact_ns'] is not None, fact['impact_ns'] or 0) > (
                        previous['impact_ns'] is not None, previous['impact_ns'] or 0):
                    members[identity] = fact


def _count(frames, members):
    return int(_project([(0, index, frames[index]['count'], 0, 0) for index in members], 1)[0])


def _trace_samples(context, packets, saved_frames, check, *, selected_only=False):
    from .operation_resources import _measure_windows
    from .single_version_resources import investigate_resources, operation_windows, record_window

    inputs = SummarySourceInputs(context.run, context.manifest, getattr(context, 'source_lifecycle', None),
                                 compute_admission=getattr(context, 'compute_admission', None))
    grouped = defaultdict(dict)
    resource_windows = (defaultdict(lambda: defaultdict(list)) if selected_only
                        else operation_windows(context.manifest, packets, saved_frames))
    whole_windows = {row['window']['id']: row for packet in packets.values()
                     for row in packet.get('operation_resources', ())}
    resource_samples = defaultdict(list)
    frame_queries = {}
    attribute = context.manifest['config'].get('workbench_agent_policy') in ('version-goal/10','version-goal/11','version-goal/12','version-goal/13','version-goal/14')
    # The leading findings receive representative Trace investigation. All
    # groups retain a saved point and frame even if their Trace is unavailable.
    for operation, packet in packets.items():
        findings = packet['findings']
        dependencies = [issue for issue in findings
                        if issue['sample']['kind'] in ('art_runtime_lock', 'java_monitor', 'sleep_dependency')]
        first = [issue for issue in findings if not issue['estimated']][:2]
        estimates = [issue for issue in findings if issue['sample']['kind'] == 'cpu_supply'][:1]
        chosen = {issue['id']: issue for issue in (findings if selected_only else
                                                  [*first, *dependencies[:2], *estimates])}
        for issue in chosen.values():
            sample = issue['sample']
            scope = sample['scope']
            lo, hi = scope.get('operation_start_us'), scope.get('operation_end_us')
            tid, token, start, end = (sample[key] for key in ('thread_id', 'frame_id', 'start_ns', 'end_ns'))
            if not all(type(value) is int for value in (lo, hi, tid, token, start, end)):
                continue
            if tid <= 0 or not lo * 1000 <= start < end <= hi * 1000:
                continue
            io = sample['kind'] == 'io_blocking' and sample['cause_tid'] == tid
            scope_key = (operation, token) if attribute else operation[0]
            identity = stable_id('single-version-resource', (scope_key, sample['source_id'], tid, start, end))
            windows = resource_windows[operation[0]][sample['source_id']]
            if identity not in resource_samples:
                platform = (scope.get('platform') or '').lower()
                if platform in ('android', 'guest'):
                    platform = 'aosp'
                query = dict(observation_id=identity, thread_id=tid, start_ns=start, end_ns=end,
                             frame_id=token, frame_platform=platform, runnable_detail=1, file_storage=1)
                if attribute:
                    query['bottleneck_workloads'] = []
                    frame_queries[identity] = query
                windows.append(dict(id=identity, start_ns=start, end_ns=end, evidence_only=1, frames=[query]))
            if attribute and sample['kind'] == 'function_load' and not sample['estimated'] and sample['state'] == 'running':
                # Compare actual exclusive work with the native thread Running budget.
                raw = sample.get('exclusive_running_ns')
                if raw is None and sample['caliber'] == '函数独占 Running':
                    raw = sample['impact_ns']
                if raw is not None:
                    frame_queries[identity]['bottleneck_workloads'].append(dict(impact_ns=raw, **{k: sample[k] for k in
                        ('cause_tid', 'function', 'frame_id', 'start_ns', 'end_ns')}))
            resource_samples[identity].append(sample)
            sample['resource_observations'] = dict(id=identity, status='unavailable')
            if io or issue['estimated']:
                continue
            # Keep preceding callback context and room for the closing wakeup.
            bounds = max(lo * 1000, start - 200_000_000), min(hi * 1000, end + 20_000_000)
            key = sample['source_id'], operation[0], bounds
            grouped[key].setdefault((tid, token, start, end), []).append(sample)
    for (sid, app, (lo, hi)), frames in grouped.items():
        check()
        work = {(tid, token, start, end): stable_id('single-version-frame-work', (sid, tid, token, start, end))
                for (tid, token, start, end), samples in frames.items()
                if any(sample['kind'] == 'function_load' for sample in samples)}
        try:
            with inputs.borrow([sid], check) as sources:
                receipt = investigate_capture(sources[sid], inputs.configuration, app, lo, hi, context.run,
                    frames=[dict(thread_id=tid, frame_id=token) for tid, token in
                            dict.fromkeys((key[0], key[1]) for key in frames)],
                    work_frames=[dict(id=identity, thread_id=tid, frame_id=token, start_ns=start,
                                      stage_start_ns=lo, stage_end_ns=hi)
                                 for (tid, token, start, _), identity in work.items()] or None, bounded=True,
                    cancelled=lambda: (check() or False))
        except native_unit.NativeUnitCancelled:
            raise
        except (OSError, RuntimeError, ValueError) as exc:
            check()
            LOG.warning('stage=single_version_sample source=%s reason=%s', sid, exc)
            continue
        if receipt['status'] != 'measured' or (receipt.get('trace_integrity') or {}).get('status') == 'loss_observed':
            continue
        milestones = {row['id']: row['milestones']['layout_to_draw'] for row in receipt.get('frame_work', ())
                      if (row.get('milestones') or {}).get('layout_to_draw', {}).get('status') == 'observed'}
        for sequence in receipt['sequences']:
            for item in sequence['investigations']:
                key = (sequence['thread_id'], item['frame_id'], item['frame_start_ns'], item['frame_end_ns'])
                if item['frame_crosses_window_end']:
                    continue
                for sample in frames.get(key, ()):
                    sample['trace_observations'] = _sample_observations(item, sample)
                    if phase := milestones.get(work.get(key)):
                        sample['trace_observations']['layout_to_draw'] = {
                            field: phase[field] for field in ('start_point', 'end_point', 'start_ns', 'end_ns',
                                                              'operation_scheduler')}
    for app, windows in resource_windows.items():
        measured, coverage = _measure_windows(inputs, app, windows, check)
        for sid, queries in windows.items():
            for query in queries:
                if target := whole_windows.get(query['id']):
                    record_window(target, measured.get(sid, {}), coverage[sid])
        for sid, receipts in measured.items():
            if (coverage[sid].get('trace_integrity') or {}).get('status') == 'loss_observed':
                continue
            for identity, receipt in receipts.items():
                if identity in whole_windows:
                    continue
                frame, = receipt['frames']
                runnable = max(frame['runnable_detail']['episodes'], key=lambda row: row['wait_ns'], default=None)
                observations = dict(id=identity, status='observed', layer=coverage[sid].get('layer'),
                    covered_ns=frame['scheduler']['covered_ns'],
                    running_ns=frame['scheduler']['running_ns'], runnable_episode=runnable,
                    totals=frame['totals'], presentation=any(layer.get('presentation_claim') for layer in
                        (frame.get('presentation') or {}).get('layers', ())) or any(
                        path.get('presentation_claim') for path in frame.get('content_paths', ())))
                caller = max(frame.get('io_wait_callers', ()), key=lambda row: row['duration_ns'], default=None)
                files = [(io_object_label(row), row['wait_ns']) for row in frame['file_storage']['files']
                         if row['linked_pages'] and row['wait_ns'] > 0]
                if caller:
                    observations['io_caller'] = caller
                    observations['io_wait_ns'] = frame['scheduler']['io_wait_ns']
                for sample in resource_samples[identity]:
                    if attribute:
                        observations['bottleneck'] = frame['bottleneck']
                    sample['resource_observations'] = observations
                    if sample['kind'] == 'io_blocking' and sample['cause_tid'] == frame['thread_id']:
                        sample.setdefault('trace_observations', {}).update(io_caller=caller,
                            linked_files=[(label, ns) for label, ns in files if label])
    if not selected_only:
        investigate_resources(inputs, packets, saved_frames, check)


def _resource_text(sample, resource):
    from .operation_resources import DIMENSIONS, FRAME_RELATIONS

    if resource['status'] != 'observed':
        return '该代表帧缺少可用的资源取证结果。'
    measurements = {}
    for family in DIMENSIONS:
        for row in resource['totals'].get(family, ()):
            relation = row['relation']
            if relation == 'thread_io_wait' and sample['kind'] == 'io_blocking' and sample['impact_ns'] is not None:
                continue  # The representative evidence already states this frame's I/O wait.
            current = measurements.get(relation)
            if current is None or row['duration_ns'] > current['duration_ns']:
                measurements[relation] = row
    facts = []
    if resource['covered_ns']:
        facts.append('帧线程 Running ' + ms(resource['running_ns']))
    if episode := resource['runnable_episode']:
        if episode.get('all_busy_ns'):
            facts.append('最长单段 Runnable 中，可运行核均忙 ' + ms(episode['all_busy_ns']))
    facts.extend(FRAME_RELATIONS[relation] + (' ' + row['object'] if row['object'] else '')
                 + ' ' + ms(row['duration_ns']) for relation, row in measurements.items())
    if resource['presentation']:
        facts.append('已绑定该应用帧与呈现证据')
    text = ['，'.join(facts) + '。'] if facts else ['未获得能绑定到该代表帧的资源点位。']
    if resource['covered_ns'] < sample['end_ns'] - sample['start_ns']:
        text.append('帧线程调度仅覆盖 ' + ms(resource['covered_ns']) + '。')
    if resource['layer'] == 'host_or_guest_unresolved':
        text.append('宿主与客体的资源归属未核实。')
    if measurements.keys() & {'running_at_cap', 'running_at_frequency', 'same_cpu_running_overlap',
                              'issuer_wait_overlap', 'file_operation_wait_overlap', 'thread_binder_endpoint'}:
        text.append('这些频点、时间重叠或端点记录只适用于该帧，丢帧归因待核实。')
    return ''.join(text)


def _sample_observations(item, sample):
    frame = item['in_frame']
    facts = {}
    if frame.get('operation_scheduler'):
        facts['scheduler'] = frame['operation_scheduler']
    if item.get('on_vsync_to_frame_ns') is not None:
        facts['on_vsync_to_frame_ns'] = item['on_vsync_to_frame_ns']
    if sample['blocker_tid'] or sample['lock_spans']:
        wait = item['investigation_checks']['upstream_wait_cause']
        edges = [edge for edge in wait.get('edges', ()) if edge['phase'] == 'in_frame'
                 and (edge['waker_tid'] == sample['blocker_tid'] if sample['blocker_tid'] else
                      any(lo <= edge['start_ns'] < edge['end_ns'] <= hi for lo, hi in sample['lock_spans']))]
        edge = max(edges, key=lambda row: row['end_ns'] - row['start_ns'], default=None)
        if edge:
            facts['wake'] = {key: edge[key] for key in (
                'waker_tid', 'waker_name', 'start_ns', 'end_ns', 'wakeup_source_line')}
            if edge.get('waiting_marker'):
                facts['wake']['waiting_marker'] = edge['waiting_marker']['name']
                work = max(edge.get('waker_state_slices', ()), key=lambda row: row['running_ns'], default=None)
                if work and work['running_ns']:
                    facts['wake']['overlapping_work'] = dict(point=work['name'], running_ns=work['running_ns'])
    return facts


def _sample_text(sample):
    lead = '代表帧 Vsync ID ' + str(sample['frame_id'] if sample['frame_id'] is not None else '未提供')
    if sample['trace']:
        lead += ' · ' + sample['trace']
    text = [lead + '。']
    if sample['frame_point']:
        text.append('帧内主要点位 ' + sample['frame_point'] + '。')
    if sample['point'] and sample['point'] != sample['frame_point']:
        text.append('点位 ' + sample['point'] + '。')
    if sample['blocker']:
        waiter = sample['blocked_point'] or '帧线程'
        text.append(f'{waiter}的等待区间关联到 {sample["blocker"]} 的线程活动，具体同步依赖待确认。')
        if sample['blocker_runnable']:
            text.append('关联线程在这段时间内以 Runnable 为主，正在等待 CPU。')
    kind = sample['kind']
    if kind == 'function_load' and sample['function'] and sample['impact_ns'] is not None:
        calls = f'，调用 {sample["function_calls"]} 次' if sample['function_calls'] is not None else ''
        text.append(f'{sample["function"]} 在该帧的 {sample["caliber"]} 为 {ms(sample["impact_ns"])}{calls}。')
        if uncovered := sample.get('uncovered_exclusive_running_ns'):
            text.append(f'其中 {ms(uncovered)} 缺频点未折算。')
    elif kind == 'io_blocking' and sample['impact_ns'] is not None:
        text.append(f'该帧的线程 I/O 阻塞为 {ms(sample["impact_ns"])}。')
        if sample['io_objects']:
            text.append('可定位的文件包括 ' + '、'.join(sample['io_objects']) + '。')
    elif sample['evidence']:
        text.append(sample['evidence'].rstrip('。') + '。')
    observed = sample.get('trace_observations', {})
    if phase := observed.get('layout_to_draw'):
        width = phase['end_ns'] - phase['start_ns']
        running = phase['operation_scheduler']['running_ns']
        text.append(f'该帧从 {phase["start_point"]} 结束到 {phase["end_point"]} 开始历时 {ms(width)}，'
                    f'帧线程在这段时间内 Running {ms(running)}。')
    if caller := observed.get('io_caller'):
        point = caller['caller'] + caller['module']
        text.append(f'其中 {ms(caller["duration_ns"])} 的等待可定位到内核阻塞点位 {point}。')
    for label, ns in observed.get('linked_files', ()):
        text.append(f'该帧有 {ms(ns)} 等待关联到 {label} 的读请求。')
    if wake := observed.get('wake'):
        label = sample['blocker'] or wake['waker_name'] or ('TID ' + str(wake['waker_tid']))
        span = ms(wake['end_ns'] - wake['start_ns'])
        text.append(f'{label} 出现在一段 {span} 等待的结束唤醒点。')
        if work := wake.get('overlapping_work'):
            text.append(f'这段时间内它在 {work["point"]} 执行了 {ms(work["running_ns"])}。')
        text.append('唤醒及同窗工作仅用于定位，单凭这些点位无法确认上游依赖。')
    if sample['estimated']:
        text.append('供给估算反映样本中的可见频点和核簇条件，实际帧耗时收益仍待验证。')
    if sample['kind'] in ('art_runtime_lock', 'java_monitor'):
        text.append('锁点位和阻塞时长可定位。若关联线程仅由唤醒推得，Trace 信息不足以确认实际持锁线程的工作。')
    elif sample['kind'] == 'io_blocking' and not (sample['io_objects'] or observed.get('linked_files')):
        text.append('Trace 信息不足以确认具体文件或设备请求。')
    elif not (sample['point'] or sample['blocker']) and sample['kind'] != 'cpu_supply':
        text.append('Trace 信息不足以定位具体调用或上游依赖。')
    return ''.join(text)


def _direct_frame_work(sample):
    return (sample['kind'] == 'function_load' and sample['state'] == 'running'
            and sample['cause_tid'] == sample['thread_id'])


def _stage_evidence(sample):
    scope = sample['scope']
    begin, end = sample['start_ns'], sample['end_ns']
    lower, upper = scope.get('operation_start_us'), scope.get('operation_end_us')
    timing = ''
    if all(type(value) is int for value in (begin, end, lower, upper)) and lower * 1000 <= begin < end <= upper * 1000:
        timing = f'操作开始后 {ms(begin - lower * 1000)} 至 {ms(end - lower * 1000)}'

    observed = sample.get('trace_observations', {})
    intervals = sample['point_intervals']
    io = observed.get('io_caller')
    if sample['kind'] == 'io_blocking' and io:
        intervals = [(row['start_ns'], row['end_ns']) for row in io.get('evidence', ())]
    phase = observed.get('layout_to_draw')
    marker = sample['function'] if _direct_frame_work(sample) else None
    if phase and intervals and all(phase['start_ns'] <= lo < hi <= phase['end_ns'] for lo, hi in intervals):
        label = f'布局完成（{phase["start_point"]}）到开始绘制（{phase["end_point"]}）'
        if io:
            label += '，仅覆盖已定位到阻塞点位的等待'
    elif marker in _WORK_STAGES:
        label = f'{_WORK_STAGES[marker]}（{marker}）'
    elif marker and marker.startswith(('animation#action:', 'draw-VRI[')):
        name = '动画回调' if marker.startswith('animation#action:') else '窗口绘制'
        label = f'{name}（{marker}）'
    else:
        label = None
        if io and intervals:
            located = []
            for point, windows in sample.get('work_stages', {}).items():
                rows = [(0, index, 1, 0, 0) for index, (start, end) in enumerate(intervals)
                        if any(lo <= start < end <= hi for lo, hi in windows)]
                located.append((int(_project(rows, 1)[0]), point))
            count, point = max(located, default=(0, ''))
            if count:
                label = f'已定位的 I/O 等待中，{count}/{len(intervals)} 段发生在{_WORK_STAGES[point]}（{point}）'
                if count < len(intervals):
                    label += '，其余等待阶段待定位'
    context = []
    if timing:
        context.append('代表帧位于' + timing)
    if sample['previous_stage']:
        context.append('该帧在同次操作的 ' + sample['previous_stage'] + ' 点位结束后')
    elif sample['stage']:
        context.append('同一帧与 ' + sample['stage'] + ' 生命周期点位重叠')
    return dict(bound_stage=label, context=context)


def _operation_stage(sample):
    stage = _stage_evidence(sample)
    return '。'.join([stage['bound_stage'] or '应用帧内，具体阶段待定位', *stage['context']]) + '。'


def _observed_io(packet):
    """Find directly bound I/O waits across the queried frames, regardless of their saved root."""
    by_frame = {}
    queried = set()
    for item in packet['findings']:
        sample = item['sample']
        resource = sample.get('resource_observations') or {}
        if resource.get('status') == 'observed':
            queried.add(resource['id'])
        caller = resource.get('io_caller')
        if caller is None:
            continue
        existing = by_frame.get(resource['id'])
        if existing is None or sample['kind'] == 'io_blocking':
            by_frame[resource['id']] = sample
    if not by_frame:
        return None
    sample = max(by_frame.values(), key=lambda row: row['resource_observations']['io_caller']['duration_ns'])
    resource = sample['resource_observations']
    caller = resource['io_caller']
    stage = _stage_evidence(dict(sample, kind='io_blocking', point_intervals=[],
                                 trace_observations=dict(sample.get('trace_observations', {}), io_caller=caller)))
    return dict(frame_id=sample['frame_id'], frame_ref=resource['id'], point=caller['caller'] + caller['module'],
                duration_ns=caller['duration_ns'], io_wait_ns=resource['io_wait_ns'],
                bound_stage=stage['bound_stage'], count=len(by_frame), queried_count=len(queried),
                matching_count=sum(row['resource_observations']['io_caller']['caller'] == caller['caller']
                    and row['resource_observations']['io_caller']['module'] == caller['module']
                    for row in by_frame.values()),
                operation=packet['operation'][-1])


def _render_observed_io(observation, *, version, ref=None):
    if observation is None:
        return ''
    point = observation['point']
    duration = ms(observation['duration_ns'])
    scope = observation['operation'] + '的' if version else ''
    text = (f'{scope}代表帧 Vsync {observation["frame_id"]}，帧线程共有 '
            f'{ms(observation["io_wait_ns"])} I/O 等待，其中 {duration} 可定位到 {point}。')
    if not version:
        text = (f'在 {observation["queried_count"]} 个已查代表帧中，有 {observation["matching_count"]} 个'
                f'记录到 {point} 的 I/O 等待。' + text)
    elif repeats := observation.get('other_operations'):
        text = f'{point} 在以下操作的代表帧均有 I/O 等待记录：' + '、'.join([
            observation['operation'], *repeats]) + '。' + text
    if stage := observation['bound_stage']:
        text += stage + '。'
    scope = '该阻塞点对应的具体文件和设备请求仍待核实。'
    if version:
        text += scope
    anchor = f' id="summary-{ref}" tabindex="-1"' if ref else ''
    finding = f'<p{anchor} class="single-version-trace-finding"><strong>已定位的内核阻塞</strong> · ' + escape(text) + '</p>'
    return finding if version else finding + '<details><summary>I/O 证据范围</summary><p>' + escape(scope) + '</p></details>'


def _priority_options(packet):
    version = 'operation_count' in packet
    options = {}
    for item in packet['findings']:
        if item['estimated']:
            reasons = ['estimate']
        else:
            sample = item['sample']
            reasons = ['measured_work' if _direct_frame_work(sample) else
                       'measured_wait' if sample['kind'] in ('io_blocking', 'art_runtime_lock', 'java_monitor')
                       else 'observed']
            if version:
                operations = item['operations']
                if len(operations) > 1:
                    reasons.insert(0, 'recurring')
                if operations and operations[0][1] * 2 > item['frames']:
                    reasons.insert(0, 'concentrated')
        options[item['id']] = reasons
    return options


def _default_focus(packet, options):
    findings = packet['findings']
    if 'operation_count' in packet:
        shared = [item['id'] for item in findings if 'recurring' in options[item['id']]][:2]
        local = [item['id'] for item in findings if item['id'] not in shared
                 and 'concentrated' in options[item['id']]][:2]
        if shared:
            return [{'id': identity, 'reason': 'recurring'} for identity in shared] + [
                    {'id': identity, 'reason': 'concentrated'} for identity in local]
    priority = [item['id'] for item in findings if
                {'measured_work', 'measured_wait'}.intersection(options[item['id']])]
    if not priority:
        priority = [item['id'] for item in findings if options[item['id']] != ['estimate']]
    if not priority:
        priority = [item['id'] for item in findings]
    return [{'id': identity, 'reason': options[identity][0]} for identity in priority[:2]]


def _render(packet, *, version=False, focus=None, themes=None, version_issues=''):
    from .single_version_themes import EVIDENCE_NAVIGATION, deterministic_themes, evidence_catalog, render_themes

    evidence = {}
    if themes or focus != []:
        evidence = evidence_catalog(packet)
        if not themes and not version_issues:
            if focus is None:
                focus = _default_focus(packet, _priority_options(packet))
            references = {item['id']: f'A{index}' for index, item in enumerate(packet['findings'], 1)}
            themes = deterministic_themes(evidence, [references[item['id']] for item in focus], version=version)
    count = f'共 {packet["total_frames"]} 帧丢帧'
    coverage = '以下结论覆盖已保存帧，采集或统计范围未完整对账。' if not packet['complete'] else ''
    out = [] if version else [f'<section><h2>操作总结</h2><p><strong>{count}。</strong></p>']
    unexplained = packet['unexplained_frames']
    gap = f'<p>另有 {unexplained} 帧的原因仍缺少足够 Trace 信息。</p>' if unexplained else ''
    resource_links = {}
    if themes or version_issues:
        resource_links = {row['resource_id']: ref for ref, row in evidence.items()
                          if row['kind'] == 'same_frame_observation'}
        out.append(version_issues or render_themes(packet, themes, evidence))
        version_marker = ' data-version-evidence' if version else ''
        detail_class = 'version-scope single-version-evidence' if version else 'single-version-evidence'
        detail_label = '查看证据明细' if version else '查看问题与发生阶段明细'
        out.append(f'<details class="{detail_class}"{version_marker}><summary>{detail_label}</summary>')
        io = packet.get('io_observations', ()) if version else [_observed_io(packet)]
        for index, row in enumerate(io, 1):
            out.append(_render_observed_io(row, version=version, ref=f'T{index}'))
    elif not version:
        out.append(_render_observed_io(_observed_io(packet), version=False))
    if not themes and not version and packet.get('operation_resource_leads'):
        from .single_version_resources import render_resource_leads
        out.append('<p>' + render_resource_leads(packet['operation_resource_leads']) + '</p>')
    if packet['findings']:
        out.append('<ol class="summary-problems">')
    shown_resources = set()
    for index, item in enumerate(packet['findings'], 1):
        label = f'涉及 {item["frames"]} 帧'
        if item['impact_ns'] is None:
            label += '，时长未量化'
        else:
            label += '，' + item['caliber'] + '累计 ' + ms(item['impact_ns'])
            if item['measured_frames'] != item['frames']:
                label += f'（{item["measured_frames"]} 帧有时长）'
        anchor = f' id="summary-A{index}" tabindex="-1"' if themes or version_issues else ''
        out.append(f'<li{anchor}><strong>' + escape(item['title']) + '</strong><p>' + escape(label) + '。</p>')
        if version:
            distribution = '、'.join(f'{name} {frames} 帧' for name, frames in item['operations'])
            out.append('<p>主要见于 ' + escape(distribution) + '。</p>')
        sample = item['sample']
        sample_text = ''
        if not version:
            sample_text += '<p><strong>发生阶段（代表帧）</strong> · ' + escape(_operation_stage(sample)) + '</p>'
        sample_text += '<p>' + escape(_sample_text(sample)) + '</p>'
        resource = sample.get('resource_observations')
        ref = resource_links.get(resource['id']) if resource else None
        if resource and resource['id'] not in shown_resources and (not version or ref):
            shown_resources.add(resource['id'])
            anchor = f' id="summary-{ref}" tabindex="-1"' if ref else ''
            text = _resource_text(sample, resource)
            sample_text += f'<p{anchor}><strong>同帧资源证据</strong> · {escape(text)}</p>'
        if not version and not themes and not resource:
            sample_text = '<details><summary>代表帧证据</summary>' + sample_text + '</details>'
        out.append(sample_text)
        out.append('</li>')
    if packet['findings']:
        out.append('</ol><p>各问题按物理帧去重。同一帧可同时出现在多项问题中，各项帧数和时长不可相加推算净影响。</p>')
    if themes or version_issues:
        out.append('</details>')
        out.append(EVIDENCE_NAVIGATION)
    if version:
        out.append(gap)
    elif gap or coverage:
        note = f'<p>{coverage}</p>' if coverage else ''
        out.append('<details><summary>Trace 证据覆盖</summary>' + note + gap + '</details>')
    if not packet['total_frames']:
        out.append('<p>此范围内没有已记录的丢帧。</p>')
    if version:
        from .version_summary import render_version_result
        return render_version_result(''.join(out), lead=f'{count}，分布在 {packet["operation_count"]} 项操作。',
                                     note=coverage)
    return ''.join(out) + '</section>'


def add_summary(context, result, check, *, facts=None):
    overview = result['overview']
    comparison = overview['operation_comparison']
    config=context.manifest['config']
    receipt=None
    if config.get('workbench_agent_policy') and config.get('analysis_intensity')!='low':
        from . import analysis_focus
        from .operation_agent_summary import select
        from .summary_llm import model_settings
        try:
            settings=model_settings(context)
        except ValueError:
            settings=None
        operations=select(overview,has_baseline=False,statistics_only=True)
        defaults=operations if config.get('analysis_intensity')=='high' else select(overview,has_baseline=False)
        receipt,_=analysis_focus.plan(context,settings,operations,defaults,check,overview.get('main_agent'),
            single=True,problem_groups=overview.get('version_problem_groups'))
        overview=dict(overview,main_agent=receipt)
    selected = selected_operation_keys(overview, config)
    if facts is None:
        facts=SingleVersionFacts(result,check)
        records=result['findings']
        read=getattr(records,'summary_records',None)
        for row in read() if read else records:
            check()
            facts.add(row)
    frames={frame['index']: frame for frame in facts.index.frames.values()}
    operations, groups, global_groups, saved_frames = facts.operations, facts.groups, facts.global_groups, facts.saved_frames
    packets = {}
    for row in comparison['rows']:
        check()
        key = tuple(row[name] for name in OPERATION_FIELDS)
        total = _count(frames, operations[key])
        covered = {index for group in groups[key].values() for index in group}
        packets[key] = dict(operation=list(key), total_frames=total,
            complete=comparison.get('count_comparison_available') and total == row['target_count'],
            findings=_project_findings(groups[key], frames),
            unexplained_frames=_count(frames, operations[key] - covered))
    selected_packets = {key: packet for key, packet in packets.items() if key in selected}
    if selected_packets and context.manifest['config'].get('analysis_intensity') != 'low':
        _trace_samples(context, selected_packets, saved_frames, check)
    themes = []
    leaders = {packet['findings'][0]['id'] for packet in packets.values() if packet['findings']}
    for item in _project_findings(global_groups, frames):
        affected = [(key[2], finding) for key, packet in packets.items()
                    for finding in packet['findings'] if finding['id'] == item['id']]
        if len(affected) < 2 and item['id'] not in leaders:
            continue
        affected.sort(key=lambda entry: (-entry[1]['frames'], entry[0]))
        item['operations'] = [(name, finding['frames']) for name, finding in affected]
        item['sample'] = max((finding['sample'] for _, finding in affected), key=lambda sample: (
            bool(sample.get('trace_observations')), sample['impact_ns'] or 0))
        themes.append(item)
    covered = {index for group in global_groups.values() for index in group}
    version = dict(total_frames=_count(frames, frames), operation_count=len(packets),
        complete=all(packet['complete'] for packet in packets.values())
            and _count(frames, frames) == (overview.get('version_comparison') or {}).get('target_frame_count'),
        findings=themes, unexplained_frames=_count(frames, frames.keys() - covered))
    observed_io = [observed for packet in packets.values() if (observed := _observed_io(packet))]
    strongest = max(observed_io, key=lambda observed: observed['duration_ns'], default=None)
    if strongest:
        strongest = dict(strongest, other_operations=[row['operation'] for row in observed_io
            if row is not strongest and row['point'] == strongest['point']])
    version['strongest_observed_io'] = strongest
    version['io_observations'] = observed_io
    directory = summary_directory(context) / 'version-summary'
    directory.mkdir(parents=True, exist_ok=True)
    atomic_json(directory / 'single-version-evidence.json',
        dict(schema=SCHEMA, version=version, operations=list(selected_packets.values())), ensure_ascii=False, allow_nan=False)
    rows = []
    for row in comparison['rows']:
        key = tuple(row[name] for name in OPERATION_FIELDS)
        if key in selected:
            row = dict(row, operation_evidence=dict(schema=SCHEMA, summary_html=_render(packets[key]),
                generation_mode='deterministic', editor_receipt=dict(status='deterministic')))
            if receipt:
                if receipt.get('policy') in ('version-goal/12','version-goal/13','version-goal/14') and key in facts.supply_profiles:
                    row['operation_evidence']['supply_breakdown']=facts.supply_profiles[key]
                row['operation_evidence']['focus_questions']=analysis_focus.questions_for(receipt,analysis_focus.operation_id(row))
                if receipt.get('policy') in ('version-goal/9','version-goal/10','version-goal/11','version-goal/12','version-goal/13','version-goal/14'):
                    from .resource_review import operation_review, with_frame_evidence
                    row['operation_evidence']['resource_review'] = operation_review(
                        packets[key].get('operation_resources', ()), single=True,
                        leads=packets[key].get('operation_resource_leads', ()))
                    if receipt['policy'] in ('version-goal/10','version-goal/11','version-goal/12','version-goal/13','version-goal/14'):
                        evidence = row['operation_evidence']
                        evidence['resource_review'] = with_frame_evidence(evidence['resource_review'], packets[key])
        rows.append(row)
    return dict(result, overview=dict(overview, operation_comparison=dict(comparison, rows=rows),
        agent_version_summary=dict(status='succeeded', schema=SCHEMA, html=_render(version, version=True),
            generation_mode='deterministic', editor_receipt=dict(status='deterministic'))))


def _supplement_unmeasured_samples(context, result, settings, check):
    from copy import deepcopy
    from .operation_summary_followup import choose_requests

    path = summary_directory(context)/'version-summary'/'single-version-evidence.json'
    if not path.is_file():
        return result
    document = json.loads(path.read_bytes())
    packets = {tuple(packet['operation']):packet for packet in document['operations']}
    unresolved = []
    for operation,packet in packets.items():
        gaps = [issue for issue in packet['findings'] if not issue['sample'].get('trace_observations')
                and (issue['sample'].get('resource_observations') or {}).get('status')!='observed']
        if gaps:
            issue = max(gaps,key=lambda item:(item['frames'],item['sample']['impact_ns'] or 0))
            unresolved.append((operation,issue))
    indexed = {f'q{i}':entry for i,entry in enumerate(unresolved,1)}
    if not indexed:
        return result
    payload = [dict(ref=ref,kind=issue['sample']['kind'],frames=issue['frames'],
                    impact_ns=issue['sample']['impact_ns']) for ref,(_,issue) in indexed.items()]
    prompt = ('选择需要从同一操作内的代表丢帧补查 Trace 的问题。只输出 JSON {"requests":["q1"]}。'
              '优先选择影响大且有望查明具体耗时机制的问题，允许返回空列表。')
    try:
        requested = choose_requests(settings,prompt,payload,check)
    except native_unit.NativeUnitCancelled:
        raise
    except (OSError, RuntimeError, ValueError, TypeError):
        check()
        return result
    if not requested:
        return result
    selected = defaultdict(lambda: dict(findings=[]))
    previous = {}
    for ref in requested:
        operation,issue = indexed[ref]
        copied = deepcopy(issue)
        selected[operation]['findings'].append(copied)
        previous[operation,copied['id']] = issue

    _trace_samples(context,selected,{},check,selected_only=True)
    verified = set()
    for operation,packet in selected.items():
        for item in packet['findings']:
            sample = item['sample']
            if sample.get('trace_observations') or (sample.get('resource_observations') or {}).get('status')=='observed':
                previous[operation,item['id']]['sample'] = sample
                verified.add(operation)
    if not verified:
        return result

    def identity(sample):
        return tuple(sample.get(key) for key in ('source_id','thread_id','frame_id','start_ns','end_ns'))

    version = document['version']
    by_sample = {(item['id'],identity(item['sample'])):item['sample']
                 for operation in verified for item in packets[operation]['findings']}
    for item in version['findings']:
        if sample := by_sample.get((item['id'],identity(item['sample']))):
            item['sample'] = sample

    overview=result['overview']
    comparison=overview['operation_comparison']
    rows=[]
    for row in comparison['rows']:
        operation=tuple(row[key] for key in ('app_name','test_scene_name','atom_scene_operation'))
        if operation in verified:
            row=dict(row,operation_evidence=dict(row['operation_evidence'],summary_html=_render(packets[operation]),
                     followup_receipt=dict(status='verified')))
            if (overview.get('main_agent') or {}).get('policy') in ('version-goal/10','version-goal/11','version-goal/12','version-goal/13','version-goal/14'):
                from .resource_review import with_frame_evidence
                evidence = row['operation_evidence']
                evidence['resource_review'] = with_frame_evidence(evidence['resource_review'], packets[operation])
        rows.append(row)
    with context.publication_guard():
        check()
        atomic_json(path,document,ensure_ascii=False,allow_nan=False)
    return dict(result,overview=dict(overview,operation_comparison=dict(comparison,rows=rows),
        agent_version_summary=dict(overview['agent_version_summary'],html=_render(version,version=True))))


def _operation_settings(context, overview):
    from .summary_llm import model_settings

    try:
        settings = model_settings(context)
    except ValueError:
        return None
    # Preserve the original editor for jobs created before the workbench agent.
    if not overview.get('main_agent') and 'operation_harness' not in settings:
        return dict(settings, operation_harness=None)
    return settings


def edit_summaries(context, result, check, *, on_progress=None):
    from .operation_agent_summary import select
    from .operation_summary import compose_operation_summary, unavailable_operation_summary
    from .summary_editor import edit

    if context.manifest['config'].get('analysis_intensity') == 'low':
        return result
    settings = _operation_settings(context, result['overview'])
    if settings:
        try:
            result = _supplement_unmeasured_samples(context,result,settings,check)
        except native_unit.NativeUnitCancelled:
            raise
        except (OSError, RuntimeError, ValueError) as error:
            check()
            LOG.warning('stage=single_version_followup status=retained reason=%s',type(error).__name__)
    overview = result['overview']
    comparison = overview['operation_comparison']
    options = {}
    if settings and context.manifest['config'].get('workbench_agent_policy') in ('version-goal/13','version-goal/14'):
        options['source_inputs']=SummarySourceInputs(context.run,context.manifest,getattr(context,'source_lifecycle',None),
            compute_admission=getattr(context,'compute_admission',None))
    top_five = set()
    if overview.get('main_agent') and not context.manifest['config'].get('analysis_parent'):
        top_five = {tuple(op[field] for field in OPERATION_FIELDS)
                    for op in select(overview,has_baseline=False)[:5]}
    rows = []
    for row in comparison['rows']:
        row = compose_operation_summary(row, settings, check, has_baseline=False,
                                        execution_coverage=overview.get('operation_execution_coverage'), **options)
        if (top_five and tuple(row[field] for field in OPERATION_FIELDS) in top_five
                and not (row.get('operation_evidence') or {}).get('operation_summary')):
            row = unavailable_operation_summary(row,dict(phase='first',status='unavailable',
                reason_code='summary_not_selected'),has_baseline=False)
        rows.append(row)
    version = overview['agent_version_summary']
    if settings and not overview.get('main_agent'):
        guide = (Path(__file__).with_name('guides') / 'single-version-summary.md').read_text('utf8')
        html, editor = edit(settings, version['html'], check, guide=guide)
        version = dict(version, generation_mode='langchain' if editor['status']=='langchain_verified' else 'deterministic',
                       editor_receipt=editor, html=html)
    result = dict(result, overview=dict(overview, operation_comparison=dict(comparison, rows=rows),
        agent_version_summary=version))
    if receipt:=overview.get('main_agent'):
        from . import analysis_focus
        can_investigate=bool((context.manifest['config'].get('codrax') or {}).get('executables'))
        if can_investigate:
            if directory:=overview.get('version_problem_groups'):
                from .version_summary import publish_problem_groups
                publish_problem_groups(version,directory,rows,result['frame_problem_index'],single=True)
            receipt=analysis_focus.refine(receipt,rows,settings,check)
            for row in rows:
                key=analysis_focus.operation_id(row)
                if key in receipt.get('followups',{}):
                    row['operation_evidence']['focus_questions']=analysis_focus.questions_for(receipt,key)
            analysis_focus.review(result['overview'],receipt,final=False)
        else:
            result=finalize_version(context,result,check)
    if on_progress is not None:
        on_progress(result, finished=0)
    return result


def finalize_version(context, result, check):
    """Review the final operation revisions once, after any frame investigations."""
    from . import analysis_focus
    from .operation_summary import synthesize_version
    from .summary_llm import model_settings
    from .version_summary import reviewed_version

    overview=result['overview']
    receipt=overview.get('main_agent')
    if not receipt or context.manifest['config'].get('analysis_intensity')=='low':
        return result
    check()
    rows=overview['operation_comparison']['rows']
    try:
        settings=model_settings(context)
    except ValueError:
        settings=None
    packet=json.loads((summary_directory(context)/'version-summary'/'single-version-evidence.json').read_bytes())['version']
    version=dict(schema=SCHEMA,status='succeeded',operation_count=packet['operation_count'])
    directory=overview.get('version_problem_groups')
    composition=synthesize_version(rows,settings,check,single=True,problem_groups=directory,
                                   problem_index=result.get('frame_problem_index'))
    check()
    if composition.get('delivery'):
        version['version_input_coverage']=composition['delivery']
    if composition['html']:
        version=reviewed_version(version,composition)
        version['html']=_render(packet,version=True,version_issues=version['html'])
    else:
        version.update(html=_render(packet,version=True),generation_mode='deterministic',
                       synthesis_reason=composition['reason'],editor_receipt=dict(status='deterministic_fallback'))
        if composition.get('error'):
            version['synthesis_error']=composition['error']
    if directory:
        from .version_summary import publish_problem_groups
        publish_problem_groups(version,directory,rows,result['frame_problem_index'],single=True)
    updated=dict(overview,agent_version_summary=version)
    analysis_focus.review(updated,receipt,final=True)
    return dict(result,overview=updated)


def refresh_investigation_summaries(context, result, check):
    from .operation_summary import compose_operation_summary
    from .summary_investigation_json import rank_investigations, refresh_investigation_html

    overview = result['overview']
    comparison = overview['operation_comparison']
    investigations = {}
    for group in overview['trace_frame_analysis']['groups']:
        check()
        key = tuple(group[field] for field in OPERATION_FIELDS)
        investigations[key] = group['agent_analysis']
    settings = _operation_settings(context, overview)
    rows = []
    operation_notes=[]
    inputs = (SummarySourceInputs(context.run, context.manifest, getattr(context, 'source_lifecycle', None),
                                  compute_admission=getattr(context, 'compute_admission', None))
              if settings and context.manifest.get('sources') else None)
    for row in comparison['rows']:
        key = tuple(row[field] for field in OPERATION_FIELDS)
        if key in investigations:
            analysis=investigations[key]
            row = compose_operation_summary(row, settings, check, has_baseline=False, investigation=analysis,
                                            execution_coverage=overview.get('operation_execution_coverage'),
                                            source_inputs=inputs)
            if not overview.get('main_agent') and (planning:=analysis.get('operation_planning')):
                frames=analysis['frame_comparisons']
                gaps=planning.get('preanalysis_groups_without_diagnosis',())
                checked=sum(f.get("method")=="native_group_check" for f in frames)
                note=(' / '.join(key)+f'：候选 {len(frames)} 帧，已完成单帧诊断 '
                      f'{sum(f["status"]=="succeeded" for f in frames)-checked} 帧，'
                      + (f'同路径逐帧核验 {checked} 帧，' if checked else '') +
                      f'工作台批查回执 {len(planning.get("checks",{}))} 个。')
                if gaps:note+=f'仍有 {len(gaps)} 类预分析线索没有深查代表。'
                revision=(row.get('operation_evidence') or {}).get('operation_summary') or {}
                if revision.get('phase')=='revised' and not revision.get('validation_warning'):
                    note+=revision['overview']['text']
                operation_notes.append(note)
        rows.append(row)
    if overview.get('main_agent'):
        return finalize_version(context,dict(result,overview=dict(overview,
            operation_comparison=dict(comparison,rows=rows))),check)
    batches = [(f'{" / ".join(key)}：', items) for key,analysis in investigations.items()
               if (items := rank_investigations(analysis['frame_comparisons'], compare=False))]
    version = refresh_investigation_html(overview['agent_version_summary'], 'html', batches,
                                        settings, check, compare=False, section='version',operation_notes=operation_notes)
    updated=dict(overview, operation_comparison=dict(comparison, rows=rows),agent_version_summary=version)
    return dict(result,overview=updated)
