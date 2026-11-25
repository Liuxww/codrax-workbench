"""Project saved high-level application evidence into the operation summary."""
from collections import Counter, defaultdict
from html import escape
import re


_SIDES = (('target', '目标'), ('baseline', '基线'))
_POSITION = dict(opening='开头', between='中段', closing='收尾', whole='操作窗口')
EVENT_KIND_LABELS = dict(start='启动回调', resume='回到前台', pause='进入后台', stop='停止回调', bind='应用绑定',
             focus_gain='窗口获得焦点', focus_loss='窗口失去焦点', focus_change='窗口焦点变化回调',
             visibility_change='窗口可见性变化回调', touch='触摸', touch_cancelled='触摸取消',
             click='点击识别', pan='滑动识别', process_start='创建进程', process_exit='进程退出',
             operation_start='操作开始', operation_end='操作结束')
_PHASE = dict(dispatch='派发', receive='应用接收', recognition='识别结果', request='发起',
              callback='回调', process='进程')


def trace_endpoint_label(meaning, point=None):
    """Pair a reader-facing event name with its observed Trace marker."""
    if not point:
        return escape(meaning)
    marker = f'<code>{escape(point)}</code>'
    return f'{escape(meaning)}（{marker}）' if meaning and meaning != point else marker


def event_label(event):
    kind = event.get('kind')
    meaning = EVENT_KIND_LABELS.get(kind) or event.get('name') or ''
    if kind in ('operation_start', 'operation_end'):
        if any((fact.get('boundary') or {}).get('basis')=='operation_list' for fact in event.get('evidence', ())):
            meaning += '（操作列表边界）'
        elif any((fact.get('boundary') or {}).get('basis') in
                 ('capture_envelope', 'validation_trace_extent_assumed_operation') for fact in event.get('evidence', ())):
            meaning += '（Trace 采集边界）'
        return escape(meaning)
    return trace_endpoint_label(meaning, event.get('trace_point'))


def stage_interval_label(stage):
    endpoints = []
    for key in ('start', 'end'):
        pair = stage.get(key) or {}
        target, baseline = (event_label(pair.get(side) or {}) for side, _ in _SIDES)
        if not target or not baseline:
            return None
        endpoints.append(target if target == baseline else f'目标 {target}、基线 {baseline}')
    return f'从{endpoints[0]}到{endpoints[1]}'


def jank_stage_totals(flow, totals):
    """Roll up common stages only when they account for both raw totals."""
    if not flow or totals is None:
        return {}
    executions = flow['executions']
    groups = defaultdict(list)
    for execution in executions:
        if execution['status']!='comparable' or not execution.get('event_scope_complete'):
            return {}
        seen = set()
        for stage in execution['stages']:
            label = stage_interval_label(stage)
            if not label or label in seen or 'counts' not in stage:
                return {}
            groups[label].append(stage)
            seen.add(label)
    if len(groups)<2 or any(len(stages)!=len(executions) for stages in groups.values()):
        return {}
    sides = ('target','baseline')
    counts = {label:{side:sum(stage['counts'][side] for stage in stages) for side in sides}
              for label,stages in groups.items()}
    if any(sum(count[side] for count in counts.values())!=totals[side] for side in sides):
        return {}
    return {label:dict(counts=counts[label],executions=len(executions),
                       duration_range=(min(x['delta_ns'] for x in stages),max(x['delta_ns'] for x in stages)))
            for label,stages in groups.items()}


def concentrated_jank_stage(stages):
    changed = [label for label,stage in stages.items() if stage['counts']['target']!=stage['counts']['baseline']]
    if len(changed)!=1:
        return None
    label, = changed
    stage = stages[label]
    if stage['counts']['target']<=stage['counts']['baseline']:
        return None
    return dict(stage,label=label)


def frame_scope_label(scope, points=None):
    if scope.startswith('dependency-worker:'):
        _, phase, role = scope.split(':',2)
        phase_label = '绘制前' if phase=='before_frame' else '帧内'
        if role.startswith('render:'):
            return f'{phase_label} <code>{escape(role.removeprefix("render:"))}</code> 等待期间的 RenderThread'
        return f'{phase_label}依赖执行区间（<code>{escape(role)}</code>）'
    if scope == 'layout_to_draw':
        start, end = points or (None, None)
        return f'{trace_endpoint_label("布局完成", start)}到{trace_endpoint_label("开始绘制", end)}'
    label = {'frame':'帧内区间','before_frame':'绘制前区间','in_frame':'帧内区间',
             'presentation':'帧呈现相关区间','dependency_chain':'依赖链等待区间','unavailable':'取证区间待核实'}
    return escape(label.get(scope, scope))


def _object(event):
    return ' / '.join(str(value) for value in (event.get('application'), EVENT_KIND_LABELS.get(event['kind'], event['kind']),
        event.get('name'), _PHASE.get(event.get('phase'))) if value)


def actual_applications(capture):
    return sorted({item['application'] for item in capture['applications']
                   if item['layer'] != 'host' and item['role'] in ('foreground_candidate', 'dispatch_recipient')})


def application_mismatch_evidence(operation):
    flow = (operation.get('operation_evidence') or {}).get('execution_flow') or {}
    for execution in flow.get('executions', ()):
        behavior = execution.get('behavior')
        if behavior and (behavior['application_difference'] or any(
                gap.get('actual_applications') for gap in behavior['event_differences'])):
            yield execution


async def review_application_name(operation, executions, settings, check):
    from .summary_agent import infer_operation_application

    case, name = operation['test_scene_name'], operation['atom_scene_operation']
    evidence = dict(test_case_name=case, operation_name=name, executions=[])
    for item in executions:
        captures = []
        for capture in item['behavior']['captures']:
            applications = []
            for app in capture['applications']:
                candidate = {key: app[key] for key in ('application', 'layer', 'role')}
                if main := app.get('main_thread'):
                    candidate['main_thread'] = {key: main[key] for key in ('thread_id', 'name', 'basis') if key in main}
                applications.append(candidate)
            events = []
            for event in capture['events']:
                point = {key: event[key] for key in ('application', 'layer', 'category', 'phase', 'kind')}
                if event['category'] != 'page' and event['name']:
                    point['object'] = event['name']
                point['offset_ns'] = event['timestamp_ns']-capture['start_ns']
                events.append(point)
            coverage = [{key: row[key] for key in ('layer', 'category', 'status')} for row in capture['coverage']]
            captures.append(dict(side=capture['side'], applications=applications, events=events, coverage=coverage))
        evidence['executions'].append(dict(captures=captures))
    answer = await infer_operation_application(settings, evidence, check)
    if not isinstance(answer, dict):
        return None
    expected, cue = answer.get('application'), answer.get('cue')
    if not isinstance(expected, str) or not expected or not isinstance(cue, str) or not cue.strip():
        return None
    cue_word = cue.strip().casefold()
    if ((cue not in case and cue not in name) or re.fullmatch(r'(?:test|case)?[ _-]*\d+', cue_word)
            or cue_word in {'test', 'case', '启动', '打开', '应用', '启动应用', '打开应用'}):
        return None

    reviews = []
    for item in executions:
        behavior = item['behavior']
        if behavior['application_difference']:
            actual = {capture['side']: actual_applications(capture) for capture in behavior['captures']}
            regions = [('whole', {side: apps[0] for side, apps in actual.items() if len(apps)==1})]
        else:
            regions = [(gap['position'], gap['actual_applications'])
                       for gap in behavior['event_differences'] if gap.get('actual_applications')]
        for position, actual in regions:
            for side, peer in (('target', 'baseline'), ('baseline', 'target')):
                if actual.get(peer)==expected and side in actual and actual[side]!=expected:
                    reviews.append(dict(execution_id=item['execution_id'], position=position,
                                        side=side, actual=actual[side]))
    return dict(application=expected, cue=cue, executions=reviews) if reviews else None


def render_application_review(review):
    inferred, cue = escape(review['application']), escape(review['cue'])
    lines = []
    for execution in review['executions']:
        side = dict(_SIDES)[execution['side']]
        position = _POSITION[execution['position']]
        lines.append(f'<li>执行 <code>{escape(execution["execution_id"])}</code>，'
                     f'从名称推断的待测应用为 {inferred}（线索「{cue}」）。'
                     f'{position}，{side}实际运行 {escape(execution["actual"])}，'
                     f'<strong>{side}疑似跑错应用</strong>。</li>')
    return '<ul>' + ''.join(lines) + '</ul>'


def render_behavior(executions):
    notes = []
    differences = defaultdict(Counter)
    for item in executions:
        behavior = item.get('behavior')
        if behavior is None:
            continue
        execution = escape(item['execution_id'])
        if occurrence := item.get('occurrence'):
            execution += f' · 第 {occurrence} 次同名操作'
        apps = {capture['side']: '、'.join(map(escape, actual_applications(capture))) or '待核实'
                for capture in behavior['captures']}
        if behavior['application_difference']:
            notes.append(f'<li><strong>两侧实际运行的应用不同</strong>。执行 <code>{execution}</code>，'
                         f'目标 {apps["target"]}，基线 {apps["baseline"]}。</li>')
        elif '待核实' in apps.values():
            notes.append(f'<li>实际运行的应用待核实。执行 <code>{execution}</code>，'
                         f'目标 {apps["target"]}，基线 {apps["baseline"]}。</li>')
        if behavior['order_difference']:
            order_changes = behavior.get('order_changes', ())
            if not order_changes:
                notes.append(f'<li>执行 <code>{execution}</code>，两侧已观测的共同事件发生顺序不同。</li>')
            for change in order_changes:
                values = '，'.join(f'{label} '+ ' → '.join(event_label(event) or escape(_object(event)) for event in change[side])
                                   for side,label in _SIDES)
                notes.append(f'<li><strong>应用事件顺序不同</strong>。执行 <code>{execution}</code>，{values}。</li>')
        for gap in behavior['event_differences']:
            position = _POSITION[gap['position']]
            if gap.get('actual_applications') and not behavior['application_difference']:
                observed = gap['actual_applications']
                notes.append(f'<li><strong>{position}实际运行的应用不同</strong>。执行 <code>{execution}</code>，'
                    f'目标 {escape(observed["target"])}，基线 {escape(observed["baseline"])}。</li>')
            for count in gap.get('counts', ()):
                t,b = count['target'],count['baseline']
                coverage = tuple(count[f'{side}_coverage_complete'] for side, _ in _SIDES)
                event = count['event']
                label = event_label(event) or escape(_object(event))
                if event.get('name') and event['name'] != event.get('trace_point'):
                    label += f' · {escape(event["name"])}'
                scope = stage_interval_label(dict(start=gap.get('previous'), end=gap.get('next')))
                where = f'{position}（{scope}）' if scope else position
                differences[where, label, (t>b)-(t<b), coverage].update(
                    target=t, baseline=b, executions=1)
    for (where, label, _, coverage), counts in sorted(differences.items()):
        sides = '，'.join(f'{label}观测到 {counts[side]} 次' if counts[side] else
                         f'{label}未观测到' if covered else f'{label}侧采集证据不足'
                         for (side, label), covered in zip(_SIDES, coverage))
        notes.append(f'<li>{where}，{label}（{counts["executions"]} 处），{sides}。</li>')
    return notes
