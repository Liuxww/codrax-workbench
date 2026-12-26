"""Project saved high-level application evidence into the operation summary."""
from collections import Counter, defaultdict
from html import escape, unescape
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


def _ranked_work(detail, new):
    remainders = detail.get('load_remainders', {})
    for row in detail.get('functions' if new else 'function_changes', ()):
        if row.get('frame_entry'):
            continue
        if new and row.get('work_wrapper') and remainders.get(row['role'], {}).get('root_cause_id'):
            continue
        if 'load_parts' in row:
            for part in row['load_parts']:
                yield dict(part, role=row['role'], path=row.get('path'))
        else:
            yield row
    for role, rest in remainders.items():
        if rest.get('root_cause_id') or role == 'blocker':
            yield dict(rest, role=role, is_remainder=True, name=rest.get('root_cause_id', 'unassigned'),
                       load_label=rest.get('title', '未对应负载'))


def issue_deltas(detail, new):
    """Project exclusive native changes before the per-frame example limit."""
    signed = Counter()
    for row in _ranked_work(detail, new):
        signed['load', row['role'], row['name']] += row['load_us' if new else 'delta_us']
    for row in detail.get('lock_groups' if new else 'lock_changes', ()):
        signed[('lock', row['role'], *row['lock_group'])] += row['duration_us' if new else 'delta_us']
    return [[*key, us] for key, us in signed.items() if us]


def issue_operands(target, baseline, delta):
    """Retain the two operands of the native ledger, including equal observations."""
    from .blocking_evidence import _NAMES, _ROLES, waiter_label
    new = delta['status']=='new_frame'
    values = {}
    def record(key, title, current, prior, detail=''):
        entry = values.setdefault(key, dict(key=list(key), title=title, target_us=0, baseline_us=0))
        entry['target_us'] += current
        entry['baseline_us'] += prior
        if detail:
            entry['detail'] = detail
    format_point = None
    def work_title(row):
        nonlocal format_point
        name = row['name']
        points = row.get('trace_points_us' if new else 'target_trace_points_us') or row.get('baseline_trace_points_us') or {}
        point = row.get('load_label') or (next(iter(points)) if len(points)==1 else name)
        if (row.get('specialty') or '').startswith(('gc_', 'shader_')) or re.search(r'[0-9]|<number>|(?:^|:)Et:', point):
            if format_point is None:
                from .ledger_overview import load_point_formatter
                format_point = load_point_formatter()
            point = format_point(point, row.get('display_title'), row.get('specialty'))
        return point
    for row in _ranked_work(target if new else delta, new):
        record(('load',row['role'],row['name']),work_title(row),
               row['load_us' if new else 'target_us'],0 if new else row['baseline_us'])
    for side, source in enumerate((target,baseline)):
        for lock in source.get('lock_groups', ()):
            key = ('lock',lock['role'],*lock['lock_group'])
            amount = lock['duration_us']
            record(key,lock['title'],0 if side else amount,amount if side else 0)
        if delta.get('comparable_compute',True):
            supply = source.get('breakdown_us',{}).get('supply',{})
            for part, amount in supply.items():
                if part in _NAMES or part=='priority_insufficient':
                    record(('supply',part),_NAMES.get(part,'优先级不足'),0 if side else amount,amount if side else 0)
            # The native cluster breakdown already partitions the cluster total.
            for part, amount in source.get('cluster_us',{}).items():
                if part in _NAMES:
                    record(('supply',part),_NAMES[part],0 if side else amount,amount if side else 0)
        if amount := source.get('totals_us',{}).get('io'):
            roles = dict.fromkeys(_ROLES.get(r['role'],r['role']) for r in source.get('io_details',()))
            record(('io',),'IO 阻塞',0 if side else amount,amount if side else 0,
                   '' if side else '、'.join(roles))
    for group in ('sleep','d'):
        for r in (target if new else delta).get('wait_rows',{}).get(group,()):
            mechanism = _NAMES.get(r['part'].removeprefix('blocker_'))
            if not mechanism or not r.get('thread_name'):
                continue
            identity = r.get('single_worker_key') or r.get('worker_key', r['thread_name'])
            key = (group,r['role'],r.get('process_name'),identity,r['part'])
            who = waiter_label(r)
            worker = r.get('display_thread_name') or r['thread_name']
            relation = who+'被'+worker+'阻塞，'
            if r['part']=='blocker_load' and 'blocker' in r.get('load_remainders', {}):
                for fn in _ranked_work(r, new):
                    label = work_title(fn).removeprefix('高负载·')
                    if not fn.get('is_remainder'):
                        label = re.sub(r'(?:高负载|占用关键帧|耗时)$', '', label) + '高负载'
                    representative = fn.get('display_thread_name') or worker
                    issue = (*key,fn['name'])
                    if fn.get('path'):
                        issue = (*issue,fn['path'])
                    record(issue,who+'被'+representative+'阻塞，'+label,
                           fn['load_us' if new else 'target_us'],0 if new else fn['baseline_us'])
                continue
            record(key,relation+mechanism,
                   r['impact_us' if new else 'target_us'],0 if new else r['baseline_us'])
    return list(values.values())


def frame_ledger_evidence(row, paired):
    """Keep the selected card's native attribution separate from point measurements."""
    metrics = row.get('frame_metrics') or {}
    delta = metrics.get('frame_attribution_difference')
    target = metrics.get('frame_attribution') or {}
    if not target and not delta:
        return {}
    result = dict(platform=target.get('platform'), domain=target.get('domain'),
                  target_totals_us=target.get('totals_us'))
    if not delta:
        return result
    base = row.get('baseline') or {}
    if paired:
        result.update(baseline_observation_id=base.get('observation_id'),
                      baseline_totals_us=(base.get('frame_attribution') or {}).get('totals_us'))
    if delta.get('status') == ('measured' if paired else 'new_frame'):
        result['frame_attribution_difference'] = delta
    else:
        result['attribution_gap'] = delta.get('status')
    return result


def target_frame_balance(plan, flow):
    """Account for the original target jank population before restricting comparison work."""
    from .operation_execution_flow import frame_membership_ranges
    ranges = frame_membership_ranges(flow['executions'])
    labels = dict(load='负载', supply='供给不足', sleep='Sleep 阻塞', d='D 状态阻塞',
                  lock='锁阻塞', io='IO 阻塞', unresolved='原因待确认')
    frames = []
    paired_jank = set()
    for identity in plan.targets:
        row = plan.rows[identity]
        if row.get('metric_kind') != 'jank':
            continue
        sid = row['source_id']
        metrics = row.get('frame_metrics') or {}
        match = row.get('comparison') or {}
        base = row.get('baseline') or {}
        paired = bool(base and (match.get('matched') or match.get('reference_only')))
        status = base.get('frame_status') if paired else 'unmatched'
        if status == 'jank':
            paired_jank.add(base.get('observation_id') or (base.get('source_id'), base.get('thread_id'), base.get('start_ns'), base.get('vsync_id')))
        inside = any(lo <= row['start_ns'] < row['end_ns'] <= hi for lo, hi in ranges[sid])
        primary = next(iter(row.get('conclusions') or ()), {})
        local = metrics.get('frame_local_observation') or {}
        head = metrics.get('single_head') or {}
        native = metrics.get('frame_attribution') or {}
        amounts = sorted((native.get('totals_us') or {}).items(), key=lambda item: -item[1])
        cost_labels = dict(labels, unresolved='未归因时段', trace_truncated='Trace 截断') if native.get('trace_truncation') else labels
        costs = '，'.join(f'{cost_labels[key]} {us/1000:.3f} ms' for key, us in amounts if us and key in cost_labels)
        execution = plan.sources.get(sid, {}).get('test_case_execution_id') or (row.get('scope') or {}).get('test_case_execution_id')
        frames.append(dict(observation_id=identity, execution_id=execution,
            target=metrics.get('vsync_id'), duration_ms=metrics.get('frame_duration_ms'), inside=inside,
            status=status, baseline=base.get('vsync_id') if paired else None,
            baseline_ms=base.get('frame_duration_ms') if paired else None,
            cause=head.get('label') or local.get('root_cause') or metrics.get('root_cause') or primary.get('root_cause') or '原因待确认',
                           evidence=(head or local or primary).get('evidence') or '', costs=costs,
                           groups={c['root_group_ref']:c['root_cause'] for c in row.get('conclusions', ())
                                   if c.get('root_group_ref') and c.get('root_cause')},
                           **frame_ledger_evidence(row, paired)))
        if identity in flow.get('restricted_pairs', {}):
            frames[-1]['excluded'] = True
    if not frames:
        return
    counts = Counter(f['status'] for f in frames)
    new = counts['normal'] + counts['unmatched']
    text = (f'目标丢帧 {len(frames)} 帧，双方均丢帧 {counts["jank"]} 对。'
            f'按帧匹配结果计新增 {new} 帧，其中基线正常 {counts["normal"]} 帧，'
            f'未匹配基线 {counts["unmatched"]} 帧。')
    if (plan.operation.get('count_comparison_available') and
            new + counts['jank'] == plan.operation['target_count'] == len(frames)):
        remaining = plan.operation['baseline_count'] - len(paired_jank)
        net = len(frames) - plan.operation['baseline_count']
        text += f'基线另有 {remaining} 帧丢帧未抵消，净差 {net:+d} 帧。'
    # Baseline-only jank is not represented by any target pair. Use each baseline
    # card's thresholded identities, including rows below the display cutoff.
    baseline=[r.get('frame_metrics',{}) for r in plan.rows.values()
              if r.get('side')=='baseline' and r.get('metric_kind')=='jank']
    result=dict(text=text, target_frames=frames)
    if len(baseline)==plan.operation.get('baseline_count') and all('qualified_keys' in m for m in baseline):
        result['baseline_issue_keys']=[list(k) for k in dict.fromkeys(
            (m['frame_attribution'].get('platform'),m['frame_attribution'].get('domain'),*key)
            for m in baseline for key in m['qualified_keys'])]
    return result


def mean_impact(total_us, count):
    """Round the group mean once, to the nearest microsecond (ties away from zero)."""
    us = (2 * abs(total_us) + count) // (2 * count)
    return f'{"-" if total_us < 0 else "+"}{us/1000:.3f}'


def affected_issues(sample):
    """Use the same target observations on both sides, including zero baselines."""
    issues = defaultdict(list)
    for frame in sample:
        for issue in frame['frame_attribution_difference'].get('issue_operands', ()):
            if issue['target_us'] > 0:
                issues[tuple(issue['key'])].append((issue, frame))
    return issues


def _ledger_table(sample, kind):
    ids = escape(' '.join(f['observation_id'] for f in sample))
    if kind != 'regression':
        widths = (14,34,12,12,14,14)
        headers = ('一级分类','二级分类','影响帧数','涉及占比','累计影响 (ms)','帧均影响 (ms)')
    else:
        widths = (12,29,13,11,11,12,12)
        headers = ('一级分类','二级分类','劣化帧数','目标帧均 (ms)','基线帧均 (ms)','帧均增加 (ms)','累计增加 (ms)')
    columns = ''.join(f'<col style="width:{width}%">' for width in widths)
    table = [f'<div class="root-cause-table-wrap"><table class="root-cause-table" data-frame-ledger="{kind}" data-observations="{ids}">',
             f'<colgroup>{columns}</colgroup><thead><tr>',
             ''.join(f'<th scope="col">{h}</th>' for h in headers), '</tr></thead>']
    # The report uses the same selected rows as each side's frame cards.
    if not sample:
        table.append('<tbody><tr><td colspan="7">缺少可用的差异量测</td></tr></tbody>' if kind=='regression'
                     else '<tbody><tr><td colspan="6">基线无丢帧</td></tr></tbody>')
    return ''.join(table) + '</table></div>'


def aligned_operation_statistics(row, evidence, document):
    """Project the same frame observations and native stage lanes used by the summary."""
    account = evidence.get('frame_count_balance') or {}
    frames = account.get('target_frames', ())
    groups = defaultdict(list)
    by_execution = defaultdict(list)
    for frame in frames:
        by_execution[str(frame.get('execution_id'))].append(frame)
        if not frame.get('excluded') and (frame.get('target_totals_us') or frame.get('frame_attribution_difference')):
            groups[frame.get('platform'),frame.get('domain')].append(frame)
    # Execution membership includes baseline-only jank. A selected match may be a normal frame.
    executions = (evidence.get('execution_flow') or {}).get('executions', ())
    baseline = dict.fromkeys(ref for ex in executions if (ex.get('execution_review') or {}).get('scope')!='excluded'
                             for ref in ex.get('frame_refs', {}).get('baseline', ()))
    if not groups and not baseline:
        return document, evidence

    segment = '<details class="root-statistics-section"><summary><h3 style="display:inline">'
    before, marker, rest = document.partition(segment+'预分析根因统计</h3></summary>')
    if not marker:
        return document, evidence
    # The saved population statistics remain available to the investigation.
    # Replace only the report section, up to the existing detail insertion slot.
    _, slot, after = rest.partition('<!-- operation-difference-details -->')
    if not slot:
        return document, evidence
    platforms = dict(guest='卓易通客体',aosp='安卓',android='安卓',harmony='鸿蒙',openharmony='鸿蒙')
    sections = [marker, '<p>下表按帧卡展示的根因统计。总结中的目标和基线帧数按原始根因记录统计。</p>']
    for (platform, domain), targets in sorted(groups.items(), key=lambda item:str(item[0])):
        label = escape(platforms.get(platform, platform or '')+' '+(domain or '').upper())
        sample = [f for f in targets if f.get('frame_attribution_difference')]
        net = sum(f['frame_attribution_difference']['duration_us'] for f in sample)
        duration = f' · 帧长差 {net/1000:+.3f} ms' if sample else ''
        sections.append(f'<h4>目标比基线劣化统计 · {label} · {len(sample)} 帧{duration}</h4>')
        unmatched = sum(f['status']=='unmatched' for f in sample)
        if unmatched:
            sections.append(f'<p>其中 {unmatched} 帧未选定基线，基线按 0 记账。</p>')
        if len(sample)<len(targets):
            sections.append(f'<p>另有 {len(targets)-len(sample)} 帧缺少差异量测，未计入劣化统计。</p>')
        if any(f['frame_attribution_difference'].get('window_basis_changed') for f in sample):
            sections.append('<p>部分帧的分析窗口口径发生变化，详见帧卡。</p>')
        sections.append(_ledger_table(sample,'regression'))
    for (platform, domain), targets in sorted(groups.items(), key=lambda item:str(item[0])):
        label = escape(platforms.get(platform, platform or '')+' '+(domain or '').upper())
        sections.append(f'<h4>目标丢帧单帧根因统计 · {label} · {len(targets)} 帧</h4>')
        sections.append(_ledger_table(targets,'target'))
    if baseline or row.get('baseline_count')==0:
        sections.append(f'<h4>基线丢帧单帧根因统计 · {len(baseline)} 帧</h4>')
        sections.append(_ledger_table([dict(observation_id=ref) for ref in baseline],'baseline'))
    elif row.get('baseline_count'):
        sections.append('<h4>基线丢帧单帧根因统计</h4><p>缺少基线丢帧清单，无法按帧统计。</p>')
    skipped = len(frames)-sum(map(len,groups.values()))
    if skipped:
        sections.append(f'<p>另有 {skipped} 帧因执行排除或缺少根因账本未计入统计。</p>')
    sections.append('</details>')
    before = before.replace('有同执行基线；帧配对以复核为准','有同执行基线')
    document = before + ''.join(sections) + slot + after

    lanes = row.get('operation_alignment')
    details = evidence.get('details_html','')
    if lanes:
        flow = evidence.get('execution_flow') or {}
        counts = {str(ex['execution_id']):ex.get('comparable_counts') for ex in flow.get('executions',())}
        aligned = [segment+'执行对照明细</h3></summary>',
                   '<p>分段按各自操作起点计时。对应组只在同次执行、同一行内有效。阶段帧数按帧起点统计，'
                   '区间内丢帧按连续可比区间完整覆盖统计，区间外保留原帧对。</p>',
                   '<div class="root-cause-table-wrap"><table class="root-cause-table" data-operation-alignment>'
                   '<thead><tr><th>执行 ID</th><th>目标绘制阶段</th><th>基线绘制阶段</th><th>对照结果</th></tr></thead><tbody>']
        shown = set()
        for lane in lanes:
            identity = str(lane['execution_id'])
            cells = []
            for side,_ in _SIDES:
                clock = lane.get(side)
                if not clock or not clock['frames']:
                    cells.append('未观察到绘制帧')
                    continue
                text = [f"{escape(clock['application'])} · TID {clock['thread_id']} · {clock['frames']} 帧"]
                for start,end,_,pair,blocked,n,jank in clock['stages']:
                    state = '不可比' if blocked else f'对应组 {pair}' if pair else '未确定对应'
                    text.append(f'{start/1e6:.3f}–{end/1e6:.3f} s · {state} · {n} 帧，丢 {jank} 帧')
                text.extend(f'排除 {lo/1e6:.3f}–{hi/1e6:.3f} s' for lo,hi in clock['missing'])
                cells.append('<br>'.join(text))
            notes = []
            if 'onset_delta_ns' in lane:
                notes.append(f"起绘差 {lane['onset_delta_ns']/1e6:+.3f} ms")
            if identity not in shown:
                shown.add(identity)
                if c := counts.get(identity):
                    notes.append(f"区间内丢帧 {c['target']} / {c['baseline']}（目标 / 基线）")
                entries = by_execution[identity]
                if entries:
                    paired = Counter(f['status'] for f in entries)
                    notes.append(f"本执行基线正常 {paired['normal']} 帧，双方丢帧 {paired['jank']} 对，未匹配 {paired['unmatched']} 帧")
                    for f in entries:
                        if not f['inside']:
                            peer = ' → '+str(f['baseline']) if f['baseline'] is not None else ''
                            notes.append('未完整落入区间 '+escape(str(f['target'])+peer))
            name = escape(identity)+'<br>'+escape(platforms.get(lane['platform'],lane['platform']))
            aligned.append('<tr>'+''.join('<td>'+cell+'</td>' for cell in (name,*cells,'<br>'.join(notes) or '—'))+'</tr>')
        aligned.append('</tbody></table></div></details>')
        prefix, existing, suffix = details.partition(segment+'执行对照明细</h3></summary>')
        if existing:
            details = prefix + suffix.partition('</table></div></details>')[2]
        evidence = dict(evidence,details_html=''.join(aligned)+details)
    return document, evidence


def drawing_observations(lanes):
    """Describe the original clocks, including time outside the paired callbacks."""
    for lane in lanes:
        sides=[]
        for side,label in _SIDES:
            clock=lane.get(side)
            if not clock:continue
            if not clock['frames']:
                sides.append(f'{label}未观察到绘制帧')
                continue
            text=(f'{label} {clock["application"]} 线程 {clock["thread_id"]} 共 {clock["frames"]} 帧，'
                  f'起绘 {clock["before_first_ns"]/1e6:.1f} ms，末帧结束至窗口结束 {clock["after_last_ns"]/1e6:.1f} ms')
            phases=[]
            for begin,end,level,pair,blocked,frames,jank in clock['stages']:
                state='不可比' if blocked else f'对应组 {pair}' if pair else '对应不确定'
                phases.append(f'{begin/1e6:.2f}–{end/1e6:.2f} s {frames} 帧（丢帧 {jank}），{state}')
            if phases:
                text += '。按帧起点归段，' + '、'.join(phases)
            if boundaries := clock.get('behavior_boundaries'):
                labels = {'focus_change': '窗口焦点变化', 'visibility': '窗口可见性变化',
                          'page_show': '页面显示', 'page_hide': '页面隐藏',
                          'performStart': '组件启动', 'performResume': '组件恢复',
                          'performPause': '组件暂停', 'performStop': '组件停止',
                          'ability_foreground': '进入前台', 'ability_background': '进入后台'}
                text += '。双侧对齐的行为边界为' + '、'.join(
                    f'{at / 1e6:.3f} s {labels.get(kind.partition(":")[0], kind)}'
                    for at, kind in boundaries)
            if clock['missing']:
                text+='。排除局部区间 '+'、'.join(f'{a/1e6:.3f}–{b/1e6:.3f} s' for a,b in clock['missing'])
            sides.append(text)
        if 'onset_delta_ns' in lane:
            sides.append(f'起绘时差（目标减基线）{lane["onset_delta_ns"]/1e6:+.1f} ms')
        elif any(c.get('frames') for c in (lane.get('target',{}),lane.get('baseline',{}))):
            sides.append('未建立双侧绘制对应')
        platform={'aosp':'安卓','guest':'卓易通客体','harmony':'鸿蒙'}.get(lane['platform'],lane['platform'])
        yield f'执行 {lane["execution_id"]} · {platform}。'+'。'.join(sides)


def stage_interval_label(stage, *, compact=False):
    endpoints = []
    for key in ('start', 'end'):
        pair = stage.get(key) or {}
        labels = []
        for side, _ in _SIDES:
            event = pair.get(side) or {}
            if compact and event.get('kind') == 'focus_change':
                labels.append('窗口焦点变化')
            elif compact and (meaning := EVENT_KIND_LABELS.get(event.get('kind'))):
                labels.append(meaning)
            else:
                labels.append(event_label(event))
        target, baseline = labels
        if not target or not baseline:
            return None
        endpoints.append(target if target == baseline else f'目标 {target}、基线 {baseline}')
    return ' → '.join(endpoints) if compact else f'从{endpoints[0]}到{endpoints[1]}'


def execution_stage_labels(execution, stages):
    """Show the operation edges without adding them to the common stages."""
    def display(stage, note=''):
        label = stage_interval_label(stage, compact=True)
        if not label:
            return '区间起止事件待核实'
        detail = escape(unescape(re.sub(r'<[^>]+>', '', stage_interval_label(stage))))
        return f'<span title="{detail}">{label}</span>'+note

    labels = [display(stage) for stage in stages]
    sources = execution.get('paired_sources') or {}
    boundaries = execution.get('operation_boundaries') or {}
    for index, key, direction in ((0, 'start', 1), (-1, 'end', -1)):
        kind = 'operation_' + key
        anchor = stages[index].get(key) or {}
        if all(anchor.get(side, {}).get('kind') == kind for side, _ in _SIDES):
            continue
        edge, times = {}, []
        for side, _ in _SIDES:
            boundary = boundaries.get(sources.get(side)) or {}
            point = anchor.get(side) or {}
            if boundary.get('status') != 'verified' or point.get('timestamp_ns') is None:
                break
            distance = direction * (point['timestamp_ns'] - boundary[key+'_ns'])
            if distance < 0:
                break
            times.append(distance)
            edge[side] = dict(kind=kind, evidence=[dict(boundary=boundary)])
        if len(times) != len(_SIDES):
            continue
        bounds = dict(start=edge, end=anchor) if key=='start' else dict(start=anchor, end=edge)
        if any(times):
            duration = ' / '.join(f'{ns/1e6:.2f} ms' for ns in times)
            note = f'（仅起止时长 {duration}）'
        else:
            note = '（起点重合）' if key=='start' else '（终点重合）'
        labels.insert(0 if key=='start' else len(labels), display(bounds, note))
    return '<br>'.join(labels)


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


def jank_stage_distribution(executions):
    """Count recorded jank inside and outside verified stages of the same paired executions."""
    inside = dict(target=0, baseline=0)
    outside = dict(target=0, baseline=0)
    pairs = 0
    stage_names = set()
    stage_deltas = []
    for execution in executions:
        comparable = execution.get('comparable_counts')
        observed = execution.get('counts')
        if comparable is None or observed is None:
            continue
        pairs += 1
        stages = execution.get('stages') or ()
        stage_names.add(stage_interval_label(stages[0], compact=True) if len(stages) == 1 else None)
        if len(stages) == 1 and (delta := stages[0].get('delta_ns')) is not None:
            stage_deltas.append(delta)
        for side in inside:
            inside[side] += comparable[side]
            outside[side] += observed[side] - comparable[side]
    if any(outside.values()):
        common_stage = next(iter(stage_names)) if len(stage_names) == 1 else None
        result = dict(execution_pairs=pairs, inside=inside, outside=outside, common_stage=common_stage)
        if common_stage and len(stage_deltas) == pairs:
            result['stage_duration_delta_ns'] = min(stage_deltas), max(stage_deltas)
        return result
    return None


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


def has_stage_application_difference(behavior):
    return any(gap['position'] != 'whole' and gap.get('actual_applications')
               for gap in behavior.get('event_differences', ()))


def _behavior_comparisons(executions):
    for execution in executions:
        for part in (execution, *execution.get('fragment_comparisons', ())):
            behavior = part.get('behavior')
            # Legacy fragments with only captures contribute observations in _application_comparisons.
            if not behavior or (part is not execution and behavior.keys() == {'captures'}):
                continue
            yield part, behavior


def application_mismatch_evidence(executions, *, check_shared=False):
    for part, behavior in _behavior_comparisons(executions):
        if check_shared or behavior['application_difference'] or any(
                gap.get('actual_applications') for gap in behavior['event_differences']):
            yield part


async def review_application_name(operation, executions, settings, check):
    from .summary_agent import infer_operation_application

    case, name = operation['test_scene_name'], operation['atom_scene_operation']
    evidence = dict(test_case_name=case, operation_name=name)
    answer = await infer_operation_application(settings, evidence, check)
    if not isinstance(answer, dict):
        return None
    expected, cue = answer.get('application'), answer.get('cue')
    if not isinstance(expected, str) or not expected.strip() or not isinstance(cue, str) or not cue.strip():
        return None
    cue = cue.strip()
    cue_word = cue.casefold()
    match = re.search(re.escape(cue), case, re.IGNORECASE) or re.search(re.escape(cue), name, re.IGNORECASE)
    if (not match or re.fullmatch(r'(?:test|case)?[ _-]*\d+', cue_word)
            or cue_word in {'test', 'case', '启动', '打开', '应用', '启动应用', '打开应用'}):
        return None

    expected = expected.strip()
    package = expected.encode('utf-8')
    expected_names = {package, package[-15:]}
    if package == b'com.whatsapp':
        # The existing WhatsApp execution uses this saved trace spelling.
        expected_names.add(b'com.hatsapp')
    reviews = []
    for execution_index, item in enumerate(executions):
        behavior = item['behavior']
        gaps = [(index, gap['position'], gap['actual_applications'])
                for index, gap in enumerate(behavior['event_differences']) if gap.get('actual_applications')]
        if has_stage_application_difference(behavior):
            regions = [region for region in gaps if region[1] != 'whole']
        elif ((behavior['application_difference'] or gaps or answer.get('unique') is True) and item.get('event_scope_complete') is not False
              and not item.get('fragment_comparisons')):
            actual = {capture['side']: actual_applications(capture) for capture in behavior['captures']}
            actual = {side: {expected if app.encode('utf-8') in expected_names else app for app in apps}
                      for side, apps in actual.items()}
            whole = {side: next(iter(apps)) for side, apps in actual.items() if len(apps) == 1}
            regions = [(None, 'whole', whole)] if whole.keys() == {'target', 'baseline'} else gaps
        else:
            regions = gaps
        for gap_index, position, actual in regions:
            for side, peer in (('target', 'baseline'), ('baseline', 'target')):
                shared = (gap_index is None and answer.get('unique') is True and '.' in expected
                          and actual.get(peer) == actual.get(side) and '.' in (actual.get(side) or ''))
                if ((shared or actual.get(peer, '').encode('utf-8') in expected_names) and actual.get(side)
                        and actual[side].encode('utf-8') not in expected_names):
                    reviews.append(dict(execution_id=item['execution_id'], position=position,
                                        execution_index=execution_index, gap_index=gap_index,
                                        side=side, actual=actual[side]))
    return dict(application=expected, cue=match.group(0), executions=reviews) if reviews else None


def _application_review_item(mismatch, scope=None, *, occurrence=None, stage=None, windows=None, paired_sources=None):
    sides = dict(_SIDES)
    side = sides[mismatch['side']]
    position = _POSITION[mismatch['position']] if mismatch['position'] != 'whole' or scope is None else ''
    if windows and not stage:
        source_labels = {source: sides[key] + ' ' for key, source in (paired_sources or {}).items()}
        stage = ' / '.join(f'{source_labels.get(source, "")}{escape(source)} [{lo}, {hi}) ns'
                           for source, (lo, hi) in windows.items())
    if stage:
        position = f'{position}（{stage}）' if position else stage
    execution = f'执行 <code>{escape(mismatch["execution_id"])}</code>'
    if occurrence is not None:
        execution += f' · 第 {escape(str(occurrence))} 次同名操作'
    location = f'，{position}' if position else ''
    exclusion = (f'{scope}不参与 codrax agent 双帧对比调查。' if scope
                 else '这条应用核对记录未注明是否因此跳过双帧对比调查。')
    return (f'<li data-conclusion-kind="application-mismatch"><strong>{side}疑似跑错应用</strong>。'
            f'{execution}{location}，从名称推断的待测应用为 {escape(mismatch["application"])}'
            f'（线索「{escape(mismatch["cue"])}」），{side}实际运行 {escape(mismatch["actual"])}。'
            f'{exclusion}</li>')


def application_mismatch_notes(executions):
    notes = []
    for execution in executions:
        for part in (execution, *execution.get('fragment_comparisons', ())):
            occurrence = part.get('occurrence', execution.get('occurrence'))
            paired = part.get('paired_sources')
            if mismatch := part.get('application_mismatch'):
                fragment = part is not execution
                for note in part.get('application_mismatches',[mismatch]):
                    notes.append(_application_review_item(note, '该录制片段' if fragment else '本次操作',
                        occurrence=occurrence, windows=part.get('observed_windows') if fragment else None,
                        paired_sources=paired))
                continue
            for gap in (part.get('behavior') or {}).get('event_differences', ()):
                if mismatch := gap.get('application_mismatch'):
                    stage = stage_interval_label(dict(start=gap.get('previous'), end=gap.get('next')))
                    notes.append(_application_review_item(mismatch, '涉及该时段的帧', occurrence=occurrence,
                        stage=stage, windows=mismatch.get('windows'), paired_sources=paired))
    return notes


def render_application_review(review):
    return '<ul>' + ''.join(_application_review_item(
        dict(item, application=review['application'], cue=review['cue']), occurrence=item.get('occurrence'))
        for item in review['executions']) + '</ul>'


def append_application_review(summary, review):
    before, closing, after = summary.rpartition('</section>')
    note = render_application_review(review)
    return before+note+closing+after if closing else summary+note


def _application_comparisons(executions):
    scopes = {}
    for index,item in enumerate(executions):
        behavior = item.get('behavior') or {}
        fragments = item.get('fragment_comparisons', ())
        segmented = 'operation_captures' in item or bool(fragments)
        if 'operation_captures' in item:
            captures = [(item,capture) for capture in item['operation_captures']]
        else:
            captures = [(part,capture) for part in (item,*fragments)
                        for capture in (part.get('behavior') or {}).get('captures',())]
        if not captures:
            continue
        bounds = []
        for part,capture in captures:
            side = capture['side']
            source = capture.get('source_id') or (part.get('paired_sources') or {}).get(side)
            operation = (part.get('operation_windows') or {}).get(source)
            observed = (part.get('observed_windows') or {}).get(source)
            if capture.get('start_ns') is not None and capture.get('end_ns') is not None:
                observed = capture['start_ns'],capture['end_ns']
            if source:
                bounds.append((source,tuple(operation or ()),tuple(observed or ())))
        execution, occurrence = item['execution_id'], item.get('occurrence')
        matched = execution and len(bounds)==2 and all(operation and observed for _,operation,observed in bounds)
        key = (execution,occurrence,tuple(bounds)) if matched and not segmented else (index,)
        scope = scopes.setdefault(key,dict(execution=execution,occurrence=occurrence,bounds=bounds,
            apps={side:defaultdict(set) for side,_ in _SIDES},switches=set(),material=False,
            segmented=segmented, capture_notes={}, scoped_application_difference=False))
        scope['scoped_application_difference'] |= any(part.get('application_mismatch') or
            has_stage_application_difference(part.get('behavior') or {}) for part in (item, *fragments))
        for part,capture in captures:
            side = capture['side']
            apps = scope['apps'][side]
            for app in capture['applications']:
                if app['role'] in ('foreground_candidate','dispatch_recipient'):
                    apps[app['layer']].add(app['application'])
            if segmented:
                source = capture.get('source_id') or (part.get('paired_sources') or {}).get(side)
                start,end = capture.get('start_ns'),capture.get('end_ns')
                span = f' [{start}, {end}) ns' if start is not None and end is not None else ''
                names = sorted({f"{app['layer']} / {app['application']}" for app in capture['applications']
                                if app['role'] in ('foreground_candidate','dispatch_recipient')})
                note = f'{dict(_SIDES)[side]} {source or ""}{span}：'+('、'.join(names) or '无应用正向观测')
                events = Counter((event.get('application'),event.get('kind'),event.get('name'))
                                 for event in capture.get('events',()) if event.get('kind'))
                if events:
                    note += '；本段事件 '+ '、'.join(
                        f'{app or ""} {EVENT_KIND_LABELS.get(kind,kind)} {name or ""}（{count} 次）'
                        for (app,kind,name),count in events.items())
                scope['capture_notes'][note] = None
            activations = defaultdict(dict)
            for event in capture.get('events',()):
                if event.get('activation') and event['application'] in apps.get(event['layer'],()):
                    activations[event['layer']].setdefault(event['application'],event['timestamp_ns'])
            scope['switches'].update((side,layer) for layer,names in activations.items()
                                     if len(set(names.values()))>1)
        scope['material'] |= (item.get('reason')=='actual_application_difference' or bool(behavior.get('application_difference')))
    return scopes.values()


def system_startup_notes(executions):
    """Project native references separately from app stages and paired counts."""
    labels = {'first_layout': '首次布局', 'visibility_change': '窗口可见性变化'}
    for execution in executions:
        for part in (execution, *execution.get('fragment_comparisons', ())):
            if (execution.get('reason') == 'application_mismatch' or
                    part.get('reason') in ('application_mismatch', 'actual_application_difference')):
                continue
            for ref in (part.get('behavior') or {}).get('system_startup_references', ()):
                identity = str(part['execution_id'])
                if part.get('occurrence') is not None:
                    identity += f" 的第 {part['occurrence']} 次同名操作"
                frames = []
                for side, label in _SIDES:
                    frame = ref[side]
                    duration = (frame['end_ns'] - frame['start_ns']) / 1e6
                    frames.append(f"{label}帧 {frame['frame_id']}（{frame['source_id']}，线程 {frame['thread_id']}）"
                                  f" {duration:.2f} ms")
                yield (f"执行 {identity}，{ref['application']} 的系统启动画面"
                       f"{labels[ref['phase']]}，" + '，'.join(frames) + '。')


def render_behavior(executions, *, application_checks=None, comparison_details=None):
    executions = list(executions)
    notes = application_mismatch_notes(executions)
    drawing=[item for execution in executions for item in (execution.get('fragment_comparisons') or [execution])
             if (item.get('behavior') or {}).get('alignment_basis')=='drawing']
    admitted=[item for item in drawing if item.get('stages') and item.get('comparable_counts') is not None]
    if admitted:
        count=sum(len(item['stages']) for item in admitted)
        target,baseline=(sum(item['comparable_counts'][side] for item in admitted) for side,_ in _SIDES)
        notes.append(f'<li>按绘制分布核对了 {len(admitted)} 组采集，共 {count} 个可比区间。'
                     f'连续可比区间合并计数，目标丢帧 {target} 帧，基线 {baseline} 帧。'
                     '其余丢帧仍计入操作总数并逐帧说明。</li>')
    if len(admitted)<len(drawing):
        notes.append(f'<li>{len(drawing)-len(admitted)} 组采集未确认共同绘制区间，'
                     '仅凭阶段位置无法判断帧是否对应。</li>')
    differences = defaultdict(Counter)
    different_apps = defaultdict(set)
    for scope in _application_comparisons(executions):
        execution = escape(scope['execution'] or '')
        if scope['occurrence'] is not None:
            execution += f' · 第 {scope["occurrence"]} 次同名操作'
        source_spans = []
        for source,operation,observed in scope['bounds']:
            span = observed or operation
            source_spans.append(f'{source} [{span[0]}, {span[1]}) ns' if span else source)
        bounds = ' / '.join(source_spans)
        if scope['segmented']:
            bounds = '；'.join(scope['capture_notes'])
        layers = sorted(set().union(*scope['apps'].values()))
        for layer in layers or [None]:
            identities = {side:scope['apps'][side].get(layer,()) for side,_ in _SIDES}
            apps = {side:'、'.join(map(escape,sorted(names))) or '待核实' for side,names in identities.items()}
            single = all(len(names)==1 for names in identities.values())
            different = single and identities['target']!=identities['baseline']
            if scope['segmented']:
                different = all(identities.values()) and identities['target']!=identities['baseline']
            detail = f'执行 <code>{execution}</code>，目标 {apps["target"]}，基线 {apps["baseline"]}'
            if layer:
                detail += f'（{escape(layer)}）'
            if bounds:
                detail += ' · '+escape(bounds)
            if scope['segmented']:
                detail = '各已录片段的应用观测：'+detail
            if different and not scope['scoped_application_difference'] and (comparison_details is not None or layer!='host'):
                destination = notes if comparison_details is None else comparison_details
                title = '两侧已录片段观测到的应用不同' if scope['segmented'] else '两侧实际运行的应用不同'
                destination.append(f'<li><strong>{title}</strong>。{detail}。</li>')
                if scope['material'] and layer!='host':
                    if scope['segmented'] and destination is not notes:
                        notes.append(f'<li><strong>{title}</strong>。目标 {apps["target"]}，基线 {apps["baseline"]}。</li>')
                    elif not scope['segmented']:
                        different_apps[apps['target'],apps['baseline']].add((execution,bounds))
            elif not single or application_checks is not None:
                checks = notes if application_checks is None else application_checks
                qualification = [label+('观测到应用切换' if (side,layer) in scope['switches'] else '应用归属不明确')
                                 for side,label in _SIDES if len(identities[side])>1]
                prefix = '实际运行的应用待核实。' if not single else ''
                if scope['segmented'] and all(identities.values()):
                    prefix = ''
                    qualification = []
                suffix = '，'+'、'.join(qualification) if qualification else ''
                checks.append(f'<li>{prefix}{detail}{suffix}。</li>')
    for item, behavior in _behavior_comparisons(executions):
        if item.get('reason') == 'application_mismatch':
            continue
        execution = escape(item['execution_id'] or '')
        if (occurrence := item.get('occurrence')) is not None:
            execution += f' · 第 {occurrence} 次同名操作'
        material = (item.get('reason')=='aligned_stage_unavailable' and item.get('event_scope_complete') or
                    item.get('reason')=='actual_application_difference')
        destination = notes if material or comparison_details is None else comparison_details
        if behavior['order_difference']:
            order_changes = behavior.get('order_changes', ())
            if not order_changes:
                destination.append(f'<li>执行 <code>{execution}</code>，两侧已观测的共同事件发生顺序不同。</li>')
            for change in order_changes:
                target,baseline = (' → '.join(event_label(event) or escape(_object(event)) for event in change[side])
                                   for side,_ in _SIDES)
                if target!=baseline:
                    destination.append(f'<li><strong>应用事件顺序不同</strong>。执行 <code>{execution}</code>，'
                                       f'目标 {target}，基线 {baseline}。</li>')
                elif comparison_details is not None:
                    comparison_details.append(f'<li>执行 <code>{execution}</code> 的事件顺序有差异，'
                                              '现有事件显示名不足以区分对应实例。</li>')
        stage_app_difference = has_stage_application_difference(behavior)
        for gap in behavior['event_differences']:
            if gap.get('application_mismatch'):
                continue
            stage = stage_interval_label(dict(start=gap.get('previous'), end=gap.get('next')))
            position = _POSITION[gap['position']]
            if stage:
                position += f'（{stage}）'
            if gap.get('actual_applications') and (gap['position'] != 'whole' or
                    not stage_app_difference and not behavior['application_difference']):
                observed = gap['actual_applications']
                if observed['target'] and observed['baseline'] and observed['target']!=observed['baseline']:
                    destination.append(f'<li><strong>{position}实际运行的应用不同</strong>。执行 <code>{execution}</code>，'
                        f'目标 {escape(observed["target"])}，基线 {escape(observed["baseline"])}。</li>')
            for count in gap.get('counts', ()):
                t,b = count['target'],count['baseline']
                if t==b:
                    continue
                coverage = tuple(count[f'{side}_coverage_complete'] for side, _ in _SIDES)
                event = count['event']
                label = event_label(event) or escape(_object(event))
                if event.get('name') and event['name'] != event.get('trace_point'):
                    label += f' · {escape(event["name"])}'
                differences[position,label,(t>b)-(t<b),coverage,material].update(
                    target=t, baseline=b, executions=1)
    if comparison_details is not None and different_apps:
        count = len(set.union(*different_apps.values()))
        if len(different_apps) == 1:
            target, baseline = next(iter(different_apps))
            detail = f'目标为 {target}，基线为 {baseline}'
        else:
            detail = f'涉及 {len(different_apps)} 种应用组合，具体应用见执行明细'
        notes.append(f'<li><strong>{count} 组执行对照中，两侧实际运行的应用不同</strong>。{detail}。</li>')
    for (where, label, _, coverage, material), counts in sorted(differences.items()):
        sides = '，'.join(f'{label}观测到 {counts[side]} 次' if counts[side] else
                         f'{label}未观测到' if covered else f'{label}侧采集证据不足'
                         for (side, label), covered in zip(_SIDES, coverage))
        destination = comparison_details if comparison_details is not None and not (material and all(coverage)) else notes
        destination.append(f'<li>{where}，{label}（{counts["executions"]} 处），{sides}。</li>')
    return notes
