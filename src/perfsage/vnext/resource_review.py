"""Project existing native operation windows into the default workbench review."""
from collections import Counter, defaultdict

from .operation_conclusion_policy import worth_highlight
from .operation_resources import DIMENSIONS, FOCUS_METRICS, FRAME_RELATIONS, METRICS
from .summary_statistics import ms


def _amount(value, unit):
    return f'{value/1e6:.3f} ms' if unit == 'ns' else f'{value} 次'


_MAIN = {'runnable_ns': '主线程等待 CPU', 'app_io_wait_ns': '主线程等待 I/O', 'running_ns': '主线程运行'}
_RECLAIM = {'mm_vmscan_direct_reclaim': '应用直接回收内存', 'mm_compaction': '应用内存规整'}


def _activity(item):
    if item['metric'] == 'explicit_application_span_ns':
        return _RECLAIM[item['subject']]
    return ('客体' if item['layer'] == 'guest' else '') + _MAIN[item['metric']]


def _duration(item):
    return _activity(item) + (' 的时间' if item['metric'] in ('runnable_ns', 'app_io_wait_ns') else '时间')


def _priority(item):
    # A longer wait directly delays the thread. More CPU work alone need not delay a frame.
    return (item['metric'] in ('runnable_ns', 'app_io_wait_ns'), item.get('delta', item['target']))


def operation_review(windows, *, single, leads=(), stages=()):
    """Choose a scoped example per metric and direction without summing windows."""
    examples = {}
    observed_deltas = defaultdict(list)
    outliers = {(lead['execution'], lead['metric']) for lead in leads}
    highlight = None
    covered = Counter()
    limits = set()
    failed = False
    for window in windows:
        scopes = [window] if single else list(window['coverage'].values())
        if any(s.get('reason') or (s.get('trace_integrity') or {}).get('status') == 'loss_observed'
               for s in scopes):
            failed |= any(s.get('reason') == 'resource_query_failed' for s in scopes)
            limits.add('部分窗口查询或采集不完整')
            continue
        guest = any(s.get('layer') == 'host_or_guest_unresolved' or s.get('main_thread_layer') == 'guest'
                    or s.get('platform') == 'guest' for s in scopes)
        if guest:
            if single or not all(s.get('main_thread_layer') == 'guest' for s in scopes):
                limits.add('宿主与客体归属未核实')
                continue
            limits.add('客体主线程已核实，缺少宿主进程映射，不能将系统负载归因于宿主')
        for family, group in window.get('families', {}).items():
            if guest and family != 'application_cpu':
                continue
            if family == 'application_cpu':
                sides = [group] if single else [group.get(side) or {} for side in ('target','baseline')]
                if any(side.get('main_scheduler_coverage') == 'incomplete' for side in sides):
                    if not single and all(side.get('main_scheduler_coverage')=='complete'
                                          or side.get('main_running_coverage')=='complete' for side in sides):
                        limits.add('仅核实主线程运行时间，缺少唤醒点，无法完整比较就绪等待')
                    else:
                        limits.add('主线程调度覆盖不完整')
                        if not single:
                            continue
            observed = False
            for m in group.get('metrics' if single else 'shared_metrics', ()):
                metric = m['metric']
                if metric not in FOCUS_METRICS[family] and metric != 'shell_temperature_residence_ns':
                    continue
                if family == 'application_cpu' and m['object'] != 'main':
                    continue
                observed = True
                direction = 'observed' if single else 'up' if m['delta'] > 0 else 'down' if m['delta'] < 0 else 'flat'
                main = metric in _MAIN and m['object'] == 'main'
                reclaim = metric == 'explicit_application_span_ns' and m['object'] in _RECLAIM
                key = (family, metric, direction, m['object'] if reclaim else main)
                previous = examples.get(key)
                if single:
                    candidate = main and (window['execution'], metric) in outliers
                    if previous and (not candidate or ((previous['execution'],metric) in outliers
                                                       and previous['target'] >= m['value'])):
                        continue
                else:
                    if main:
                        observed_deltas[metric].append((str(window['execution_id']),window['index'],m['delta']))
                    if previous and abs(m['delta']) <= abs(previous['delta']):
                        continue
                    candidate = (main or reclaim) and m['unit'] == 'ns' and worth_highlight(1, m['delta'])
                sample = dict(family=family, metric=metric, direction=direction, subject=m['object'],
                              unit=m['unit'], layer='guest' if guest else 'native')
                if single:
                    sample.update(execution=window['execution'], source_id=window['source_id'],
                                  window_id=window['window']['id'], target=m['value'])
                else:
                    sample.update(execution=window['execution_id'], stage_index=window['index'],
                                  windows=window['windows'], target=m['target'], baseline=m['baseline'], delta=m['delta'])
                if candidate and (highlight is None or _priority(sample) > _priority(highlight)):
                    highlight = sample
                examples[key] = sample
            if observed:
                covered[family] += 1
    missing = [key for key in DIMENSIONS if key not in covered]
    total = len(windows)
    status = ('failed' if failed else 'unavailable' if not covered else 'partial'
              if missing or limits or any(n < total for n in covered.values()) else 'answered')
    scope = '操作窗口' if single else '共同阶段'
    if failed:
        limits.add('资源查询失败')
    lines = []
    if covered:
        lines.append(f'共核对 {total} 个{scope}。' + '、'.join(
            f'{DIMENSIONS[k]}有 {covered[k]} 个窗口可用' for k in DIMENSIONS if k in covered) + '。')
    labels = {(str(s['execution_id']), s['index']): s for s in stages}
    for item in sorted(examples.values(), key=lambda m: m != highlight):
        where = '执行 ' + str(item['execution'] or '编号未知')
        if not single:
            where += f' · 第 {item["stage_index"]+1} 阶段'
        if item['subject'] == 'main' and item['metric'] in _MAIN:
            title = _activity(item)
        elif item['metric'] == 'busy_ns':
            title = f'CPU {item["subject"]} 忙碌时间'
        else:
            title = f'{item["subject"]} {METRICS[item["metric"]]}'
        value = _amount(item['target'], item['unit'])
        if not single:
            value = f'基线 {_amount(item["baseline"], item["unit"])}，目标 {value}'
        lines.append(f'{where} · {title}，{value}。')
    lines.extend(note+'。' for note in sorted(limits))
    if missing:
        lines.append('缺少同口径证据的项目包括' + '、'.join(DIMENSIONS[k] for k in missing) + '。')

    if failed:
        highlight = None
        text = '部分资源查询失败，无法完整判断资源影响。'
    elif not covered:
        text = ('阶段内主线程调度记录不完整，无法判断资源瓶颈。' if '主线程调度覆盖不完整' in limits
                else '资源证据不足，无法判断是否存在资源瓶颈。')
    elif single and highlight:
        text = (f'执行 {highlight["execution"]} 中，{_activity(highlight)} 共 {ms(highlight["target"])}，'
                '占比明显高于同操作的其他执行。需核实等待是否发生在丢帧期间。')
    elif single:
        text = ('主线程调度覆盖不完整，暂时无法确认资源瓶颈。' if '主线程调度覆盖不完整' in limits else
                '现有量测不足以确认资源瓶颈。')
    elif highlight:
        from .operation_behavior_report import EVENT_KIND_LABELS
        metric = highlight['metric']
        stage = labels.get((str(highlight['execution']), highlight['stage_index']))
        where = f'第 {highlight["stage_index"]+1} 个阶段'
        if stage:
            start, end = (stage.get(k, {}).get('target', {}).get('kind') for k in ('start', 'end'))
            if start == end == 'focus_gain':
                where = '在窗口两次获得焦点之间'
            elif start != end and start in EVENT_KIND_LABELS and end in EVENT_KIND_LABELS:
                where = f'从{EVENT_KIND_LABELS[start]}到{EVENT_KIND_LABELS[end]}'
        deltas = observed_deltas[metric]
        # Report a range only for the same aligned segment in distinct executions.
        if (stage and start and end and len(deltas)>1 and len(deltas)==total
                and len({key for key,_,_ in deltas})==total
                and all(delta>0 and all((labels.get((key,i)) or {}).get(edge,{}).get('target',{}).get('kind')==kind
                         for edge,kind in (('start',start),('end',end))) for key,i,delta in deltas)):
            least = min(delta for _,_,delta in deltas)
            text = (f'{where}，{total} 次执行的{_duration(highlight)}均高于基线，'
                    f'单次增加 {ms(least)} 至 {ms(highlight["delta"])}。')
        else:
            text = f'执行 {highlight["execution"]}，{where}，{_duration(highlight)}比基线多了 {ms(highlight["delta"])}。'
        if any(m['metric']==metric and m['subject']==highlight['subject'] and m['direction']=='down'
               for m in examples.values()):
            text += '另有窗口的时间缩短。'
        elif metric == 'running_ns':
            text += '应先核对这段时间主线程多做了哪些工作。'
        elif metric == 'explicit_application_span_ns':
            text += '需核对这些内存操作是否阻塞了关键线程。'
        else:
            text += '还需核对这段等待是否与丢帧重叠。'
    elif any(m['subject'] == 'main' and m['metric'] in _MAIN for m in examples.values()):
        text = '已测阶段未见明显的主线程资源开销增加。'
    else:
        text = '只有运行背景记录，证据不足以判断资源劣化。'
    if not failed and highlight and highlight['layer']=='guest':
        # Display the native counters in the very same stage as the main-thread example.
        # These are trace-wide observations, never host attribution or shared_metrics.
        stage=next(w for w in windows if w['execution_id']==highlight['execution']
                   and w['index']==highlight['stage_index'])
        readings=[]
        for side,label in (('target','目标'),('baseline','基线')):
            cpu=stage['families'].get('system_cpu',{}).get(side) or {}
            counters=defaultdict(dict)
            for row in cpu.get('metrics',()):
                if row['metric'] in ('busy_ns','observed_ns'):
                    counters[row['object']][row['metric']]=row['value']
            observed=sum(c.get('observed_ns',0) for c in counters.values())
            if observed and all('busy_ns' in c and 'observed_ns' in c for c in counters.values()):
                busy=sum(c['busy_ns'] for c in counters.values())
                readings.append(f'{label} {busy/observed:.1%}')
                lines.append(f"{label}同阶段记录 {len(counters)} 个 CPU，忙碌 {ms(busy)}，"
                             f"观测合计 {ms(observed)}，占已观测核时的 {busy/observed:.1%}。")
        if len(readings)==2:
            lines.append(text)
            text=(f"执行 {highlight['execution']} 的第 {highlight['stage_index']+1} 阶段，"
                  f"{_duration(highlight)}增加 {ms(highlight['delta'])}，"
                  '已观测 CPU 时间中的忙碌占比为'+'、'.join(readings)+'，尚不能判定存在宿主争用。')
    if '宿主与客体归属未核实' in limits and not covered:
        text = '宿主与客体归属未核实，不能据此判断资源影响。'
    return dict(status=status, scope=scope, total=total, covered=dict(covered), missing=missing,
                limits=sorted(limits), examples=list(examples.values()), highlight=highlight,
                text=text, details=lines)


def with_frame_evidence(review, packet):
    """One representative observation, never the sum of overlapping findings."""
    if review['status'] == 'failed' or '宿主与客体归属未核实' in review['limits']:
        return review
    for finding in packet['findings']:
        sample = finding['sample']
        obs = sample.get('resource_observations') or {}
        budget = obs.get('bottleneck')
        if not budget or obs['layer'] != 'native' or sample['scope'].get('platform') == 'guest':
            continue
        kind = budget['kind']
        if kind not in ('running_ns', 'runnable_ns', 'io_wait_ns', 'blocked_ns'):
            continue
        amount = budget[kind]
        if not worth_highlight(1, amount):
            continue
        evidence = dict(budget, observation_id=obs['id'], finding_id=finding['id'],
                        platform=sample['scope'].get('platform'), layer=obs['layer'],
                        **{key:sample[key] for key in ('source_id','thread_id','frame_id','start_ns','end_ns')})
        context = budget['context']
        text = f'代表丢帧 Vsync {sample["frame_id"]} 的 {ms(budget["duration_ns"])} 分析窗口内，'
        if kind == 'running_ns':
            load = budget.get('exclusive')
            if load:
                text += (f'{load["function"]} 独占 CPU {ms(load["running_ns"])}，'
                         f'占帧线程运行时间的 {load["share_permille"]/10:g}%。'
                         f'该线程等 CPU {ms(budget["runnable_ns"])}，优先检查 {load["function"]} 的计算量。')
            else:
                text += f'帧线程运行了 {ms(amount)}，具体执行热点待核实。'
        elif kind == 'runnable_ns':
            text += f'帧线程有 {ms(amount)} 已就绪却未获得 CPU。'
            if busy := context.get('eligible_cpus_busy'):
                text += f'其中可运行核同时忙碌 {ms(busy["duration_ns"])}。'
            elif peer := context.get('direct_run_overlap'):
                text += f'同核接替线程 {peer["object"]} 与等待重叠 {ms(peer["duration_ns"])}，其他核是否可用待核实。'
            else:
                text += '尚不能确定竞争线程。'
        elif kind == 'io_wait_ns':
            text += f'帧线程等待 I/O {ms(amount)}，需核对阻塞调用和设备请求。'
        else:
            text += f'帧线程阻塞 {ms(amount)}，缺少能确认阻塞来源的证据。'
        if '主线程调度覆盖不完整' in review['limits']:
            text += '整段操作的调度记录不完整。'
        lines = [f'帧线程 {sample["thread_id"]} 在该窗口运行 {ms(budget["running_ns"])}，'
                 f'等待 CPU {ms(budget["runnable_ns"])}，等待 I/O {ms(budget["io_wait_ns"])}。']
        for key, item in context.items():
            if item:
                lines.append(f'{FRAME_RELATIONS[key]} {item["object"]}，{ms(item["duration_ns"])}。')
        return dict(review, frame_attribution=evidence, text=text,
                    details=lines + review['details'][review.get('frame_detail_count', 0):],
                    frame_detail_count=len(lines))
    return review


_STATES = {'main.running':'运行', 'main.runnable':'等待 CPU 的', 'main.io':'等待 I/O 的',
           'main.d':'阻塞', 'main.sleep':'睡眠'}


def with_paired_evidence(review, analysis, operation_id):
    """Use only final paired witnesses bound by the workbench handoff."""
    from .summary_investigation_json import workbench_comparisons

    if review['status'] == 'failed' or '宿主与客体归属未核实' in review['limits']:
        return review
    candidates = []
    for record in analysis.get('frame_comparisons') or ():
        if record['status'] != 'succeeded' or record.get('operation_id') != operation_id:
            continue
        result = record.get('investigation_json') or {}
        work = result.get('workbench_frame') or {}
        contract = result.get('contract_evaluation') or {}
        selection = work.get('selection') or {}
        if (work.get('comparison_status') != 'attribution_allowed' or selection.get('selection_grade') != 'matched'
                or not contract.get('receipt_id') or contract['receipt_id'] != selection['receipt_id']
                or contract['investigation_id'] != record.get('investigation_id')
                or contract['observation_id'] != record.get('target_observation_id')):
            continue
        states = []
        for m in workbench_comparisons(work, deltas=contract['measured_paired_deltas']):
            witness = m.get('paired_evidence')
            if not witness or not witness.get('impact_duration_ns') or m['metric'] not in _STATES:
                continue
            if m['baseline']['coverage'] != 'measured' or not worth_highlight(1, m['delta']):
                continue
            states.append(m)
        if states:
            states.sort(key=lambda m: (m['metric'] in ('main.runnable','main.io'),m['delta']), reverse=True)
            candidates.append(dict(kind='paired', states=states, receipt_id=contract['receipt_id'],
                observation_id=contract['observation_id'], investigation_id=contract['investigation_id'],
                platform=states[0]['paired_evidence']['target']['platform'],
                target_vsync=selection['target']['frame']['frame_id'],
                baseline_vsync=selection['baseline']['frame']['frame_id']))
    if not candidates:
        return review
    best = max(candidates, key=lambda c:(c['states'][0]['metric'] in ('main.runnable','main.io'),
                                         c['states'][0]['delta']))
    guest = best['platform']=='guest' or any(s.get('layer')=='guest' for s in review['examples'])
    best['layer'] = 'guest' if guest else 'native'
    text = ('客体应用的' if guest else '') + (
        f'目标帧 {best["target_vsync"]} 与基线帧 {best["baseline_vsync"]} 的对应分析窗口内，')
    details = []
    for i, state in enumerate(best['states']):
        label = _STATES[state['metric']]
        witness = state['paired_evidence']
        target, baseline = witness['target'], witness['baseline']
        line = f'主线程{label}时间从 {ms(state["baseline"]["value"])} 增至 {ms(state["current"]["value"])}。'
        if witness['mechanism'] == 'priority_insufficiency':
            line += (f'等待期间占时最长的优先级从 {baseline["selected_priority"]} 变为 '
                     f'{target["selected_priority"]}，尚不能确定优先级变化导致等待增加。')
        elif witness['mechanism'] == 'function_load':
            line += f'其中 {target["identity"]} 的运行时间增加了 {ms(witness["contribution_delta_ns"])}。'
        elif witness['mechanism'] == 'cpu_scheduling_delay':
            line += f'与 {target["identity"]} 执行重叠的时间增加了 {ms(witness["contribution_delta_ns"])}。'
        else:
            line += witness['interpretation']
        if i == 0:
            text += line
        else:
            details.append(line)
    if any(m['direction']=='down' and m['subject']=='main' for m in review['examples']):
        text += '另有阶段开销下降。'
    details.append(review.get('stage_text', review['text']))
    return dict(review, text=text, frame_attribution=best, stage_text=details[-1],
                details=details + review['details'][review.get('frame_detail_count', 0):],
                frame_detail_count=len(details))


def missing_window_reason(flow):
    if flow.get('scope_catalog_status') == 'not_installed':
        return '导入时操作目录工具不可用，未生成操作窗口，未执行阶段资源对比。'
    return '目标与基线没有对齐的操作阶段，未执行阶段资源对比。'


def version_review(checks, rows):
    """Surface one repeated or prominent change without combining different operations' times."""
    groups = defaultdict(list)
    frames = defaultdict(list)
    names = Counter(rows[c['operation_id']]['atom_scene_operation'] for c in checks)
    observed = False
    for check in checks:
        row = rows[check['operation_id']]
        review = (row.get('operation_evidence') or {}).get('resource_review') or {}
        status = review.get('status', 'unavailable')
        check['goals']['system_resources'] = dict(status=status, covered=review.get('covered', {}),
            total=review.get('total', 0), missing=review.get('missing', list(DIMENSIONS)),
            limits=review.get('limits', []))
        if status != 'answered':
            check['gaps'].append('system_resources')
        observed |= (status != 'failed' and review.get('scope') in ('共同阶段','可比阶段')
                     and 'application_cpu' in review.get('covered', {}) and 'highlight' in review)
        if review.get('frame_attribution') or review.get('highlight'):
            name = row['atom_scene_operation']
            if name=='未提供操作' and row.get('test_scene_name'):
                name=row['test_scene_name']
            elif names[name] > 1:
                name = ' / '.join(dict.fromkeys((row['app_name'], row['test_scene_name'], name)))
            if frame := review.get('frame_attribution'):
                check['goals']['system_resources']['frame_observation'] = frame['observation_id']
                kind = frame['kind']
                point = (frame['states'][0]['metric'] if kind == 'paired'
                         else (frame.get('exclusive') or {}).get('function'))
                frames[frame['platform'],frame['layer'],kind,point].append((name,frame))
            if item := review.get('highlight'):
                groups[_activity(item)].append((name,item))
    if frames:
        (_,layer,kind,point), group = max(frames.items(), key=lambda pair: (
            len(pair[1]), pair[0][-1] in ('main.runnable','main.io'), bool(pair[0][-1])))
        group.sort(key=lambda pair: pair[1]['states'][0]['delta'] if kind=='paired' else pair[1][kind], reverse=True)
        name, first = group[0]
        who = '、'.join(n for n,_ in group[:2]) + (f'等 {len(group)} 项操作' if len(group)>2 else '')
        if kind == 'paired':
            state = first['states'][0]
            prefix = '卓易通客体应用中，' if layer=='guest' else ''
            example = f'以{name}为例，' if len(group)>1 else '该项'
            return (f'{prefix}{who}的代表帧对应窗口内，主线程{_STATES[point]}时间增加。'
                    f'{example}从 {ms(state["baseline"]["value"])} 增至 {ms(state["current"]["value"])}。')
        if kind == 'running_ns' and point:
            load = first['exclusive']
            return (f'{who}的代表丢帧都应优先检查 {point}。' if len(group)>1 else f'{who}优先检查 {point}。') + (
                f'{name}的 Vsync {first["frame_id"]} 分析窗口内，该函数独占 {ms(load["running_ns"])}，'
                f'占帧线程运行时间的 {load["share_permille"]/10:g}%，帧线程等 CPU {ms(first["runnable_ns"])}。')
        if kind in ('runnable_ns','io_wait_ns','blocked_ns'):
            what = {'runnable_ns':'等待 CPU','io_wait_ns':'等待 I/O','blocked_ns':'阻塞'}[kind]
            return f'{name}的代表丢帧 Vsync {first["frame_id"]} 中，帧线程在 {ms(first["duration_ns"])} 分析窗口内{what} {ms(first[kind])}。'
    if not groups:
        if observed:
            return '已测阶段未见明显的主线程资源开销增加。'
        return ''
    group = max(groups.values(), key=lambda g: (len(g), max(_priority(m) for _,m in g)))
    group.sort(key=lambda pair: _priority(pair[1]), reverse=True)
    name, first = group[0]
    who = '和'.join(n for n,_ in group[:2]) + (f'等 {len(group)} 项操作' if len(group)>2 else '')
    what = _activity(first)
    if 'delta' not in first:
        return f'{who}有个别执行的等待占比偏高。建议核对{what}时是否发生了丢帧。'
    duration = _duration(first)
    if len(group)>1 and all(m['delta']==first['delta'] for _,m in group):
        return f'优先排查{who}。在各自的对应阶段，{duration}均比基线多了 {ms(first["delta"])}。'
    if len(group)>1:
        return f'{who}的{duration}均有增加，其中{name}在一个阶段多了 {ms(first["delta"])}。'
    return f'{name}有一个阶段，{duration}比基线多了 {ms(first["delta"])}。'
