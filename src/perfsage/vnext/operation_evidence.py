"""Compare independent operation executions using saved facts before reading Trace."""
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory
import logging

from perfsage import native_unit
from perfsage.native_trace_text import export_frame_window
from functools import partial
from .summary_sources import SummarySourceInputs, execute_summary_native


_STATE_LABELS = {
    'running_ns': '在线程上实际执行的时间',
    'runnable_ns': '就绪后等待 CPU 调度的时间',
    'sleep_ns': '线程处于可中断睡眠的时间',
    'blocked_ns': '线程处于不可中断等待的时间',
}
_STATES = dict(running='running_ns', runnable='runnable_ns', sleep='sleep_ns', d='blocked_ns')
_PLATFORMS = {'openharmony': 'harmony', 'android': 'aosp', 'harmony': 'harmony',
              'aosp': 'aosp', 'guest': 'guest'}


def _platform(source, scope):
    if 'application_environment' in scope:
        return _PLATFORMS.get(scope['application_environment'])
    return next((_PLATFORMS[value] for value in (source.get('analysis_platform'), source.get('platform'),
                scope.get('platform'), source.get('frame_platform')) if value in _PLATFORMS), None)


def _saved_scheduler(row):
    frame = row.get('frame_metrics') or row
    if frame.get('scheduler_accounting') != 'main_thread_time':
        return {}
    main = next((thread for thread in frame.get('scheduler_threads') or ()
                 if thread.get('role') == 'main' and thread.get('available') is True), None)
    if main is None or main.get('thread_id') != row.get('thread_id'):
        return {}
    values = {_STATES[item['name']]: round(item['value'] * 1_000_000)
              for item in main.get('metrics', ()) if item.get('name') in _STATES
              and item.get('unit', '').strip() == 'ms' and type(item.get('value')) in (int, float)}
    duration = row['end_ns'] - row['start_ns']
    if len(values) == len(_STATES):
        # Saved frame cards round the displayed state values.
        if all(v >= 0 for v in values.values()) and 0 < sum(values.values()) <= duration + 4_000:
            return dict(values, unmeasured_ns=max(0, duration - sum(values.values())))
    return {}


def _relative_rows(plan, operation, check):
    samples = {}
    admitted = getattr(plan, 'admitted_ranges', None)
    staged = getattr(plan, 'admitted_stages', None) is not None
    declarations = {}
    if admitted is not None:
        declarations = {(sid, source['side'], source['test_case_execution_id']):
                        set(map(tuple, admitted[sid])) if staged else {admitted[sid]}
                        for sid, source in plan.sources.items()}
    for scope in plan.operation_scopes if admitted is None else ():
        check()
        if (scope.get('test_case_name') == operation['test_scene_name']
                and scope.get('operation_name') == operation['atom_scene_operation']
                and scope.get('time_domain') in ('trace', 'absolute')):
            key = (scope.get('source_id'), scope.get('side'), scope.get('test_case_execution_id'))
            start, end = scope.get('start_us'), scope.get('end_us')
            if type(start) is int and type(end) is int and 0 <= start < end:
                declarations.setdefault(key, set()).add((start * 1000, end * 1000))

    for row in plan.rows.values():
        check()
        side, source_id = row.get('side'), row.get('source_id')
        source = plan.sources.get(source_id, {})
        metric = row.get('metric_kind')
        if metric not in ('jank', 'jank_reference') or side not in ('target', 'baseline'):
            continue
        if side != source.get('side') or (metric == 'jank_reference' and side != 'baseline'):
            continue
        scope = row.get('scope') or {}
        execution = source.get('test_case_execution_id')
        platform = _platform(source, scope)
        start, end = row.get('start_ns'), row.get('end_ns')
        tid = row.get('thread_id')
        if not platform or not execution or type(start) is not int or type(end) is not int or end <= start:
            continue
        key = (platform, side, str(execution))
        record = samples.setdefault(key, dict(side=side, execution_id=str(execution),
            frames={}, scopes=set(), source_ids=set()))
        record['source_ids'].add(source_id)
        op_start, op_end = scope.get('operation_start_us'), scope.get('operation_end_us')
        if admitted is None and type(op_start) is int and type(op_end) is int and 0 <= op_start < op_end:
            record['scopes'].add((op_start * 1000, op_end * 1000))
        for declaration in ((source_id, side, execution), (None, side, execution)):
            record['scopes'].update(declarations.get(declaration, ()))
        identity = (source_id, tid, start, end)
        record['frames'].setdefault(identity, row)

    for (source_id, side, execution), spans in declarations.items():
        check()
        source = plan.sources.get(source_id, {})
        if (side not in ('target', 'baseline') or side != source.get('side') or not execution
                or execution != source.get('test_case_execution_id') or (not staged and len(spans) != 1)):
            continue
        platform = _platform(source, {})
        if not platform:
            continue
        key = (platform, side, str(execution))
        record = samples.setdefault(key, dict(frames={}, scopes=set(), source_ids=set()))
        record['source_ids'].add(source_id)
        record['scopes'].update(spans)

    cohorts = {}
    captures = set()
    for (platform, side, execution), record in sorted(samples.items()):
        if len(record['source_ids']) != 1:
            continue
        source_id = next(iter(record['source_ids']))
        source = plan.sources[source_id]
        capture = (platform, side, source.get('sha256') or source_id)
        if capture in captures:
            continue
        captures.add(capture)
        frame = max(record['frames'].values(), key=lambda row: row['end_ns'] - row['start_ns'], default=None)
        item = dict(id=source_id, source_id=source_id, side=side, execution_id=execution,
            trace_name=Path(plan.sources[source_id].get('path') or source_id).name,
            observed_frames=len(record['frames']))
        if frame:
            item.update(observation_id=frame['observation_id'], trace_name=frame.get('trace_name') or item['trace_name'],
                        thread_id=frame.get('thread_id'), start_ns=frame['start_ns'], end_ns=frame['end_ns'],
                        frame_ns=frame['end_ns'] - frame['start_ns'], **_saved_scheduler(frame))
        if staged:
            item['operation_ns'] = sum(end-start for start,end in record['scopes'])
        elif len(record['scopes']) == 1:
            start, end = next(iter(record['scopes']))
            if not frame or start <= frame['start_ns'] < end:
                item.update(operation_ns=end - start, operation_start_ns=start, operation_end_ns=end)
        cohorts.setdefault(platform, []).append(item)
    return cohorts


def compare(context, plan, operation, check, *, allow_trace=True):
    if operation.get('has_baseline') is False:
        return None
    cohorts = _relative_rows(plan, operation, check)
    result = dict(schema='operation-evidence/1', cohorts=[], trace_queries=0)
    configuration = context.manifest['config']
    source_inputs = None
    admission = getattr(context,'compute_admission',None)
    execute = partial(execute_summary_native,admission=admission)
    aligned = getattr(plan, 'admitted_ranges', None) is not None

    def native_metrics(records):
        return execute(dict(schema='native-operation-evidence-comparison-request/1',
            records=records), cancelled=lambda: (check() or False))['metrics']

    def state_increase(refs):
        if not all(all(key in ref for key in _STATES.values()) for ref in refs):
            return None
        changes = native_metrics(refs)
        unknown = refs[1]['unmeasured_ns']
        return max((row for row in changes if row['metric'] in _STATES.values() and row['delta_ns'] > unknown),
                   key=lambda row: row['delta_ns'], default=None)

    for platform, records in cohorts.items():
        check()
        sides = {side: sum(row['side'] == side for row in records) for side in ('target', 'baseline')}
        if not all(sides.values()):
            continue
        metrics = native_metrics(records)
        by_metric = {row['metric']: row for row in metrics}
        by_id = {row['id']: row for row in records}
        cohort = dict(platform=platform, execution_counts=sides, metrics=metrics, conclusions=[],
                      status='no_increase', evidence=[], sample_basis='longest_saved_jank_frame_per_execution')
        result['cohorts'].append(cohort)
        frame = by_metric.get('frame_ns')
        operation_delta = by_metric.get('operation_ns')
        if operation_delta and operation_delta['delta_ns'] > 0:
            cohort['conclusions'].append(dict(metric='operation_ns',
                basis='aligned_operation_events' if aligned else 'saved_operation_bounds',
                delta_ns=operation_delta['delta_ns'], status='observed',
                target_ns=operation_delta['target']['ns'], baseline_ns=operation_delta['baseline']['ns']))
            cohort['operation_evidence'] = [by_id[operation_delta[side]['representative']]
                                            for side in ('target', 'baseline')]
        if not frame:
            cohort['status'] = 'insufficient_evidence'
            continue
        if frame['delta_ns'] <= 0 and frame['target']['max_ns'] <= frame['baseline']['max_ns']:
            if cohort['conclusions']:
                cohort['status'] = 'observed'
            continue
        tail_only = frame['delta_ns'] <= 0
        refs = [by_id[frame[side]['largest' if tail_only else 'representative']]
                for side in ('target', 'baseline')]
        if getattr(plan, 'admitted_stages', None) is not None and not any(
                all(ref['source_id'] in stage['windows'] and
                    stage['windows'][ref['source_id']][0] <= ref['start_ns'] <
                    ref['end_ns'] <= stage['windows'][ref['source_id']][1] for ref in refs)
                for stage in plan.admitted_stages):
            cohort['status'] = 'observed' if cohort['conclusions'] else 'insufficient_evidence'
            continue
        cohort['status'] = 'observed'
        cohort['evidence'] = [dict(row) for row in refs]
        cohort['conclusions'].append(dict(metric='frame_ns', basis='saved_frame_bounds',
            delta_ns=refs[0]['frame_ns'] - refs[1]['frame_ns'] if tail_only else frame['delta_ns'],
            target_ns=refs[0]['frame_ns'] if tail_only else frame['target']['ns'],
            baseline_ns=refs[1]['frame_ns'] if tail_only else frame['baseline']['ns'],
            status='tail_observation' if tail_only else 'observed'))
        top = state_increase(cohort['evidence'])
        measured = top is not None
        missing = [ref for ref in cohort['evidence'] if not all(key in ref for key in _STATES.values())
                   or ref['unmeasured_ns'] > 0]
        # Two measured frame windows can explain the state accounting of the
        # examples. They do not prove an operation-wide root or a frame pair.
        if allow_trace and not measured and missing and all(type(ref['thread_id']) is int and ref['thread_id'] > 0
                                            and ref['frame_ns'] <= 30_000_000_000 for ref in missing):
            if source_inputs is None:
                source_inputs = SummarySourceInputs(context.run, context.manifest,
                    getattr(context, 'source_lifecycle', None), compute_admission=getattr(context, 'compute_admission', None))
            try:
                with source_inputs.borrow([row['source_id'] for row in missing], check) as sources, \
                        TemporaryDirectory(dir=context.run) as scratch:
                    for evidence in missing:
                        source = sources[evidence['source_id']]
                        if source['format'] not in ('text_ftrace', 'openharmony_sys'):
                            evidence['query_status'] = 'unsupported_format'
                            continue
                        path = Path(scratch) / (evidence['side'] + '.ftrace')
                        start, end = evidence['start_ns'], evidence['end_ns']
                        result['trace_queries'] += 1
                        options=dict(compute_admission=admission) if admission is not None else {}
                        export = export_frame_window(source, path, start, end,
                                                     cancelled=lambda: (check() or False),**options)
                        if not export['complete']:
                            evidence['query_status'] = 'incomplete_export'
                            continue
                        receipt = execute(dict(schema='native-summary-frame-scan-request/1',
                            source=dict(source, path=str(path), format='text_ftrace'),
                            configuration=configuration, thread_id=evidence['thread_id'],
                            start_ns=start, end_ns=end,
                            operation_context_only=True, operation_evidence=True),
                            cancelled=lambda: (check() or False))
                        observed = receipt['operation_scheduler']
                        evidence['query_status'] = 'incomplete_scheduler'
                        evidence['covered_ns'] = observed['covered_ns']
                        if 0 < observed['covered_ns'] <= evidence['frame_ns'] and (
                                receipt.get('trace_integrity') or {}).get('status') != 'loss_observed':
                            evidence['unmeasured_ns'] = evidence['frame_ns'] - observed['covered_ns']
                            evidence['query_status'] = 'partial' if evidence['unmeasured_ns'] else 'measured'
                            evidence.update({key: observed[key] for key in _STATES.values()})
                            evidence['state_slices'] = receipt['operation_state_slices']
            except native_unit.NativeUnitCancelled:
                raise
            except (ValueError, OSError, RuntimeError) as error:
                check()
                cohort['query_error'] = str(error)
                logging.getLogger(__name__).warning('stage=operation_evidence_query operation=%s error=%s',
                    operation['operation_id'], error)
        target, baseline = cohort['evidence']
        if top is None:
            top = state_increase([target, baseline])
        if top:
            cohort['conclusions'].append(dict(metric=top['metric'], delta_ns=top['delta_ns'],
                min_delta_ns=top['delta_ns'] - baseline['unmeasured_ns'],
                max_delta_ns=top['delta_ns'] + target['unmeasured_ns'],
                target_ns=top['target']['ns'], baseline_ns=top['baseline']['ns'],
                basis='saved_scheduler' if measured else 'queried_scheduler', status='example_mechanism'))
            # Compare the same slice name and account for missing baseline
            # state time in the same way as the enclosing frame.
            if 'state_slices' in target and 'state_slices' in baseline:
                cohort['conclusions'][-1]['slices'] = execute(
                    dict(schema='native-operation-evidence-comparison-request/1',
                         records=[], state_metric=top['metric'], baseline_unmeasured_ns=baseline['unmeasured_ns'],
                         state_slices=[target['state_slices'], baseline['state_slices']]),
                    cancelled=lambda: (check() or False)).get('state_slices', [])
            continue
        cohort['status'] = 'insufficient_evidence'
    return result if result['cohorts'] else None


def render(result, operation=None):
    def ms(value):
        return f'{value / 1_000_000:.2f} ms'

    html = ['<section><h2>操作性能对比</h2>']
    operation = operation or {}
    target_jank = operation.get('target_count')
    baseline_jank = operation.get('baseline_count')
    if (operation.get('count_comparison_available') is True
            and type(target_jank) is int and type(baseline_jank) is int):
        delta = target_jank - baseline_jank
        change = f'比基线多 {delta} 帧' if delta > 0 else (
            f'比基线少 {-delta} 帧' if delta < 0 else '与基线相同')
        html.append(f'<p><strong>丢帧{change}。</strong>'
                    f'目标 {target_jank} 帧，基线 {baseline_jank} 帧。</p>')
    for cohort in result['cohorts']:
        counts = cohort['execution_counts']
        if len(result['cohorts']) > 1:
            platform = {'aosp': '安卓', 'harmony': '鸿蒙', 'guest': '卓易通'}.get(cohort['platform'], cohort['platform'])
            html.append(f'<h3>{escape(platform)}</h3>')
        observations = []
        mechanism = None
        for conclusion in cohort['conclusions']:
            if conclusion['status'] == 'example_mechanism':
                mechanism = conclusion
            else:
                observations.append(conclusion)

        statements = []
        if mechanism:
            primary = next(iter(mechanism.get('slices') or ()), None)
            subject = _STATE_LABELS[mechanism['metric']]
            delta = mechanism['delta_ns']
            minimum = mechanism.get('min_delta_ns', delta)
            bounded = minimum != mechanism.get('max_delta_ns', delta)
            if primary:
                name = escape(primary['name'])
                subject = (f'绘帧同步等待（<code>{name}</code>）'
                           if mechanism['metric'] == 'sleep_ns' and primary['name'] == 'postAndWait'
                           else f'<code>{name}</code> 中{subject}')
                delta, minimum = primary['delta_ns'], primary['min_delta_ns']
                bounded = bounded or minimum != delta
            impact = sum(row['side'] == 'target' for row in cohort['evidence'])
            impact_text = f'已核实 {impact} 个丢帧样本出现该差异' if impact else '影响帧数待核实'
            qualifier = '至少' if bounded else ''
            statements.append(f'{subject}比基线更长，{impact_text}，额外耗时{qualifier} {ms(minimum)}。')
        for observation in observations:
            if observation['metric'] == 'operation_ns':
                subject = ('可比区间耗时中位数' if observation.get('basis') == 'aligned_operation_events'
                           else '操作耗时中位数')
            elif not mechanism:
                subject = ('最慢异常帧耗时' if observation['status'] == 'tail_observation'
                           else '已观测慢帧耗时')
            else:
                continue
            statements.append(f'{subject}比基线增加 {ms(observation["delta_ns"])}，影响帧数待核实。')
        if statements:
            html.append('<ol>' + ''.join(f'<li><strong>{line}</strong></li>' for line in statements) + '</ol>')
        elif cohort['status'] == 'no_increase':
            html.append('<p>已对比的耗时指标未见增加。</p>')
        elif cohort['status'] == 'insufficient_evidence':
            html.append('<p>目前的记录还无法确定时间花在哪个环节。</p>')

        html.append('<details><summary>查看样本和 Trace 证据</summary>')
        html.append(f'<p>共比较目标版 {counts["target"]} 次、基线版 {counts["baseline"]} 次执行。</p>')
        for observation in observations:
            metric = next(row for row in cohort['metrics'] if row['metric'] == observation['metric'])
            subject = ('可比区间耗时' if observation.get('basis') == 'aligned_operation_events'
                       else '操作耗时' if observation['metric'] == 'operation_ns' else '异常帧耗时')
            html.append(f'<p>筛查指标为{subject}，'
                f'目标 {ms(observation["target_ns"])}，基线 {ms(observation["baseline_ns"])}，'
                f'增加 {ms(observation["delta_ns"])}。</p>')
            if observation['metric'] == 'frame_ns':
                basis = '比较两侧最大的单帧耗时' if observation['status'] == 'tail_observation' else (
                    '每次执行只取一帧，选该执行最慢的已记录异常帧，再比较两侧中位数')
                html.append(f'<p>{basis}。纳入目标版 {metric["target"]["count"]} 次、'
                    f'基线版 {metric["baseline"]["count"]} 次有异常帧记录的执行。</p>')
        if mechanism:
            html.append(f'<p>{_STATE_LABELS[mechanism["metric"]]}，目标 {ms(mechanism["target_ns"])}，'
                f'基线 {ms(mechanism["baseline_ns"])}。代表帧用于定位差异，'
                '结论限于这两个窗口。还需核对上游触发原因，以及该差异是否造成额外丢帧。</p>')
            if mechanism.get('min_delta_ns', mechanism['delta_ns']) != mechanism.get('max_delta_ns', mechanism['delta_ns']):
                html.append('<p>「至少」已按基线未观测时间全部落在该状态的情况计算。</p>')
            for detail in mechanism.get('slices', ()):
                name = escape(detail['name'])
                state = mechanism['metric']
                html.append(f'<p><code>{name}</code> 内，目标 {ms(detail["target"][state])}，'
                    f'基线 {ms(detail["baseline"][state])}，至少增加 {ms(detail["min_delta_ns"])}。</p>')
        for row in cohort.get('operation_evidence', ()):
            side = '目标' if row['side'] == 'target' else '基线'
            label = escape(f'执行 {row["execution_id"]} · {row["trace_name"]}')
            html.append(f'<p>{side} {label} · 操作 [{row["operation_start_ns"]}, {row["operation_end_ns"]}) ns</p>')
        for row in cohort['evidence']:
            side = '目标' if row['side'] == 'target' else '基线'
            label = escape(f'执行 {row["execution_id"]} · {row["trace_name"]}')
            html.append(f'<p>{side} {label} · TID {row["thread_id"]} · [{row["start_ns"]}, {row["end_ns"]}) ns</p>')
        html.append('</details>')
    html.append('</section>')
    return ''.join(html)
