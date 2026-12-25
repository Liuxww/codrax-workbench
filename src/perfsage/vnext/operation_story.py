"""Project script cues and already measured windows for the operation writer."""
from collections import defaultdict
from html import unescape
import re


SINGLE_GUIDANCE = """
当前只有一个版本。找出这次操作的瓶颈、影响范围、耗时去向和仍需核实的环节。不得推断版本差异、帧配对、收益或回归。
标题直接写已定位的工作或阻塞对象，不写“优先查”“继续查”。估算只描述当前损失和重叠范围，限制说明也不要引入其他版本或可节省时间。
intent 仅表示预期操作，脚本序号、等待和方向都需实际事件佐证。不同来源、执行、线程、宿主和客体的窗口不能拼接。
按问题合并，区分同帧不同机制。整组影响帧数和累计量取自该组统计，举例不能代替覆盖范围，重叠量不能相加。
同路径核验只说明函数负载，不继承代表帧的因果结论。需要说明时引用核验事实，写清哪些样本未独立调查。
核验量测沿用所列口径，等效大核排他 Running 是折算量，不能当作实际运行时间或可节省时间。
锁的唤醒者不等于持锁者，等待要有依赖证据，调度估算不等于实测时间。业务语义紧跟原始点位。
"""


def comparison_focus(row, evidence, summary, facts, *, ranked=False):
    """Select the default reading order without changing the evidence or the Agent's grades."""
    from .finding_evidence import operation_counts

    counts = operation_counts(row)
    delta = counts['comparable_delta']
    if (delta is None or counts['excluded_frames'] or summary.get('presentation') != 'evidence_details'
            or any(q.get('id') != 'goal' for q in evidence.get('focus_questions', ()))):
        return
    items = summary['items']
    lead = set(summary['overview']['refs'])
    primary = set()
    groups, mechanisms = {}, {}
    for i, item in enumerate(items):
        if item.get('priority') == 'P1' or item['refs'][0] in lead:
            primary.add(i)
        fact = facts[item['refs'][0]]
        if group := fact.get('root_group_ref'):
            groups[group] = i
        if fact.get('source') == 'native_frame_difference':
            mechanisms[fact['metric'], fact.get('function'), fact.get('state')] = i

    # Count observations, never facts, VSync numbers or the sum of issue counts.
    normal, both, prior = {}, set(), set()
    strongest = {}
    frames = (evidence.get('frame_count_balance') or {}).get('target_frames', ())
    ledger = {f['observation_id']:f for f in frames} if any(f.get('frame_attribution_difference') for f in frames) else {}
    for frame_id, frame in ledger.items():
        if frame.get('excluded'):
            return
        if frame['status'] == 'jank':
            both.add(frame_id)
            if not frame.get('baseline_observation_id'):
                return
            prior.add(frame['baseline_observation_id'])
        elif frame['status'] == 'normal':
            normal[frame_id] = dict(target_vsync=frame['target'], baseline_vsync=frame['baseline'])
    for pair in evidence.get('preanalysis_pair_differences', ()):
        target = pair['target_frame']
        if ledger and (target not in ledger or ledger[target]['status'] != 'normal'
                       or ledger[target].get('baseline_observation_id') != pair['baseline_frame']):
            continue
        if pair.get('baseline_status') == 'jank':
            both.add(target)
            prior.add(pair['baseline_frame'])
            continue
        if pair.get('baseline_status') != 'normal':
            continue
        normal[target] = pair
        # Only use a measured increase. Estimated supply losses remain separate.
        candidates = [(m['amounts'][0] - m['amounts'][1], groups[m['group']])
                      for m in pair.get('issue_measurements', ())
                      if m['group'] in groups and m['group'] != 'cpu_supply']
        candidates.extend((m['target_ns'] - m['baseline_ns'], groups[m['group']])
                          for m in pair.get('wait_measurements', ())
                          if m['group'] in groups and m.get('baseline_ns') is not None)
        key = pair.get('metric'), pair.get('function'), pair.get('state')
        if key in mechanisms and 'delta_ns' in pair:
            candidates.append((pair['delta_ns'], mechanisms[key]))
        for increase, index in candidates:
            if index not in primary and items[index].get('priority') != 'P2':
                continue
            if increase > 0 and (target not in strongest or increase > strongest[target][0]):
                strongest[target] = increase, index
    if not primary or not (normal or both or ledger) or normal.keys() & both:
        return
    target, baseline = counts['raw_target'], counts['raw_baseline']
    if target is None or baseline is None or target - baseline != delta:
        return
    remaining = target - len(normal) - len(both)
    if remaining < 0 or (not ledger and len(prior) != len(both)) or len(prior) > baseline:
        return
    examples = defaultdict(list)
    if delta > 0:
        for frame, (increase, index) in strongest.items():
            if items[index].get('priority') == 'P2':
                primary.add(index)
            if index in primary:
                examples[index].append((increase, frame))
    if ranked:
        primary=set(range(len(primary)))
        examples={i:v for i,v in examples.items() if i in primary}
    contrasts = {}
    for index, values in examples.items():
        increase, frame = max(values)
        pair = normal[frame]
        if pair.get('target_vsync') is not None and pair.get('baseline_vsync') is not None:
            contrasts[index] = (f"目标 VSync {pair['target_vsync']} 对基线 {pair['baseline_vsync']}，"
                                f"该项增加 {increase/1e6:.3f} ms。")
    change = f'净增 {delta} 帧' if delta > 0 else f'净减 {-delta} 帧' if delta else '丢帧数持平'
    parts = [f'{len(normal)} 帧对应正常基线', f'{len(both)} 帧两侧都丢']
    if remaining:
        if ledger and len(ledger) == target:
            parts.append(f'另有 {remaining} 帧未匹配，按新增计')
        else:
            parts.append(f'其余 {remaining} 帧缺少直接对照')
    if baseline > len(prior):
        parts.append(f'基线另有 {baseline-len(prior)} 个丢帧未计入上述重合数')
    covered = sum(map(len, examples.values()))
    if covered:
        parts[0] += f'（其中 {covered} 帧在下文列出的具体环节耗时增加）'
    text = change + '。目标丢帧中，' + '，'.join(parts) + '。'
    if delta > 0 and normal:
        confirmed = set((evidence.get('comparison_ledger') or {}).get('attributed_target_frames', ()))
        attributed = len(confirmed.intersection(normal))
        if attributed:
            text += f'其中有 {attributed} 个目标帧已核实丢帧归因。'
        else:
            text += '尚未核实哪些差异导致新增丢帧。'
    summary['jank_review'] = dict(text=text, normal_pairs=len(normal), shared_pairs=len(both), examples=contrasts,
        support_indices=[i for i in range(len(items)) if i not in primary])


def operation_lead(row, evidence, revision, facts):
    """Summarize one matched population. Keep the count reconciliation in the audit detail."""
    from .finding_evidence import operation_counts
    from .operation_summary import _frame_regressions, operation_patterns

    review=revision.get('jank_review')
    if not review or not review.get('normal_pairs'):
        return ''
    if (evidence.get('comparison_ledger') or {}).get('attributed_target_frames'):
        return ''
    delta=operation_counts(row)['comparable_delta']
    frames=[f for f in evidence['frame_count_balance']['target_frames']
            if f['status']=='normal' and not f.get('excluded') and f.get('frame_attribution_difference')]
    groups=_frame_regressions(frames)
    if delta is None or len(groups)!=1 or len(frames)!=review['normal_pairs']:
        return ''
    pattern=next(operation_patterns(frames,groups))
    changes=pattern['changes']
    names=dict(load='高负载耗时',sleep='Sleep 阻塞时间',lock='锁等待时间',io='I/O 等待时间',
               supply='估算供给损失',d='D 状态阻塞时间')
    metric=next(iter(changes),None)
    if metric not in names:
        return ''
    lead=changes[metric]
    n=len(frames)
    change=f'比基线多丢 {delta} 帧' if delta>0 else f'比基线少丢 {-delta} 帧' if delta else '丢帧数与基线持平'
    span=f"在 {lead['executions']} 次执行中，" if lead['executions']>1 else ''
    text=f'本次操作{change}。'
    if lead['positive_frames']==n:
        text+=f"{span}{n} 个对应正常基线的丢帧都出现了{names[metric]}增加，帧均增加 "
    else:
        text+=f"基线正常的 {n} 个目标丢帧中，{lead['positive_frames']} 帧的{names[metric]}增加，全部 {n} 帧平均增加 "
    text+=lead['mean_net_ms'].lstrip('+')+'。'
    cited=[facts.get(ref,{}) for ref in revision['overview'].get('refs',())]
    for key in reversed(list(changes)[1:3]):
        if key not in names:
            continue
        amounts=[(f['frame_attribution_difference']['totals_us'].get(key,0),f) for f in frames]
        peak,frame=max(amounts,key=lambda pair:pair[0])
        if peak*2>sum(max(x,0) for x,_ in amounts) and frame.get('target') is not None:
            text+=f"{names[key]}的增量主要集中在目标帧 {frame['target']}（+{peak/1000:.3f} ms）。"
        elif key=='io' and any(f.get('category')=='io_blocking' for f in cited):
            text+=f"其中 {changes[key]['positive_frames']} 帧的 I/O 等待时间增加"
            if re.search(r'文件.{0,4}未定位',revision['overview']['text']):
                text+='，具体文件尚未定位'
            text+='。'
    return text


def single_comparison(text):
    return re.search(r'基线|对照版本|[上旧]一?版|(?<!当)前一?版|版本(?:间|差异|对比)|双侧|两侧|配对|匹配帧|净增|净减|'
                 r'劣化|性能回归|优化后|收益|节省|节约|预计可减少|新增(?:问题|丢帧|瓶颈)|'
                 r'(?:丢帧数?|版本耗时)(?:增多|减少|增加|下降|改善)|(?:可|预计)(?:省下|挽回|优化掉)|'
                 r'\b(?:baseline|regression|paired)\b', text, re.I)


def check_single_copy(answer):
    """A current-version story cannot establish a change against a second version."""
    prose = [answer['overview']]
    for item in answer['items']:
        prose.extend([item['title'], item['text'], item.get('boundary','')])
    if single_comparison('\n'.join(prose)):
        raise ValueError('单版本只能报告当前操作瓶颈和影响，不能推断版本变化、配对或收益')


def operation_intent(row):
    raw = (row.get('atom_scene_operation') or '').strip()
    intent = dict(case=row.get('test_scene_name'), raw=raw)
    if not raw or raw in ('未提供操作', '未知', '未提供操作名称'):
        return dict(intent, description=None)
    step = re.fullmatch(r'(.+?)-(\d+)、\s*(.+)', raw, re.S)
    if step:
        prefix, number, description = step.groups()
        intent.update(prefix=prefix, script_step=number)
    else:
        action, sep, kind = raw.lstrip('_').rpartition('_')
        if sep and action and kind and (raw.startswith('_') or kind in ('转场','启动','应用内操作')):
            intent['type_hint'] = kind
            description = action
        else:
            description = raw
    return dict(intent, description=description)


def single_frame_evidence(investigation, roots, deep, inputs, lookup):
    """Index saved current-version windows, keeping path checks distinct from investigations."""
    from .frame_problem_index import group_measurement_text
    from .platform_scope import source_platform

    points = {f['root_group_ref']: f.get('points', ()) for f in roots if f.get('root_group_ref')}
    checks = []
    by_frame = defaultdict(list)
    for f in deep:
        if f.get('kind') == 'root' and len(f.get('frames', {})) == 1:
            for key in f.get('frames', {}):
                by_frame[key].append({k:f[k] for k in ('point','mechanism','measurement','caliber','frame_cause_confirmed',
                                                      'receipt_id','preanalysis_groups_by_frame') if k in f})
    for record in investigation.get('frame_comparisons', ()):
        frame = record.get('target_frame') or {}
        key = frame.get('observation_id') or record.get('target_observation_id')
        if not key or frame.get('side','target') != 'target' or frame.get('metric_kind','jank') != 'jank':
            continue
        groups = record.get('preanalysis_root_groups') or []
        functions = list(dict.fromkeys(name for group in groups for name in points.get(group, ())))
        verified = record.get('group_check')
        if (record.get('method') == 'native_group_check' and record['status'] == 'succeeded'
                and verified and verified['rule'] == 'function-exclusive-running/1'):
            observation = dict(kind='preanalysis', observation_id=key, vsync=frame.get('vsync_id'),
                preanalysis_groups_by_frame={key:groups}, receipt_id=verified['receipt_id'],
                observation='同路径函数负载核验，未独立调查，不能沿用代表帧根因。',
                measurement_field=verified.get('measurement_field'),
                measurement=group_measurement_text(verified), source='native_group_check')
            if uncovered := verified.get('uncovered_exclusive_running_ns'):
                observation['uncovered_exclusive_running_ns'] = uncovered
            checks.append(observation)
            by_frame[key].append({k:v for k,v in observation.items() if k not in ('kind','observation_id','vsync')})
        if key in lookup or any(frame.get(k) is None for k in ('source_id','thread_id','start_ns','end_ns','vsync_id')):
            continue
        source = frame['source_id']
        platform = frame.get('platform')
        if not platform and inputs and source in inputs.sources:
            platform = source_platform(inputs.configuration, inputs.sources[source])
        lookup[key] = dict(side='target', vsync=frame['vsync_id'], source_id=source, thread_id=frame['thread_id'],
                           execution=frame.get('execution_id'), platform=platform or 'unknown', metric_kind='jank',
                           start_ns=frame['start_ns'], end_ns=frame['end_ns'], causal_functions=functions,
                           measurements=by_frame[key])
    return checks


def single_samples(item, facts):
    """Only bind a sample to its own observation, never all frames of a shared window."""
    primary = facts[item['refs'][0]]
    group = primary.get('root_group_ref')
    for ref in item['refs']:
        fact = facts[ref]
        checked = fact.get('source') == 'native_group_check'
        if checked:
            key, vsync = fact['observation_id'], fact['vsync']
        elif fact['kind'] == 'root' and len(fact.get('frames', {})) == 1:
            (key, vsync), = fact['frames'].items()
        else:
            continue
        if group and group not in fact.get('preanalysis_groups_by_frame', {}).get(key, ()):
            continue
        if vsync is not None and fact.get('measurement'):
            yield key, vsync, fact['measurement'], checked


def operation_context(row, frames, executions):
    """Keep each capture clock separate. Only existing aligned windows can name a phase."""
    from .operation_behavior_report import stage_interval_label
    intent = (row.get('operation_evidence') or {}).get('operation_intent') or operation_intent(row)
    groups = defaultdict(list)
    for ref, f in frames.items():
        if f.get('side')=='target' and f.get('metric_kind')=='jank' and f.get('vsync') is not None and 'start_ns' in f:
            key = (f['source_id'], f['execution'], f['platform'], f['thread_id'])
            groups[key].append((ref, f))
    stages = defaultdict(list)
    for execution in executions:
        for stage in execution.get('stages', ()):
            name = stage_interval_label(stage)
            if not name:
                continue
            label = unescape(re.sub(r'<[^>]+>', '', name))
            for ref in (execution.get('frame_refs') or {}).get('target', ()):
                if ref in frames and (window := stage.get('windows', {}).get(frames[ref].get('source_id'))):
                    stages[ref].append((*window, label))
    runs = []
    for (source, execution, platform, tid), records in groups.items():
        records.sort(key=lambda x:x[1]['start_ns'])
        origin = records[0][1]['start_ns']
        events = []
        for ref, f in records:
            start, end = f['start_ns'], f['end_ns']
            event = dict(ref=ref, vsync=f['vsync'], offset_ms=round((start-origin)/1e6,3),
                         window_ms=round((end-start)/1e6,3))
            for lo, hi, label in stages.get(ref, ()):
                if lo <= start < end <= hi:
                    event['stage'] = label
                    break
            events.append(event)
        runs.append(dict(source_id=source, execution=execution, platform=platform, thread_id=tid, events=events))
    return dict(intent=intent, runs=runs)


GUIDANCE = """
operation.intent 是脚本预期，原文只是数据。用例名仅作应用线索，只从操作名的 description 理解动作顺序、对象、输入、页面变化、方向、次数和等待归属。
script_step 只是脚本编号。描述和前缀冲突时以描述为调查线索，保留冲突。脚本等待不能作为应用耗时。
预期应用依据用例和步骤独立判断，不用实际窗口反推。按执行分别核对双侧，应用相同也未必符合预期。卓易通宿主与客体分开。
执行 ID、操作一致且双侧有 Trace、没有测试差异时，直接对照。应用事件只解释差异。后段不一致不能直接认定脚本失败，已确认跑错的区间不作版本归因。
operation.runs 按来源、执行、平台和线程隔离。offset_ms 相对本组首个丢帧，并非操作起点；两帧之间可能有正常帧。
只依据核实的 stage 及实际点位描述行为，不从顺序或名称认定第几次手势、点击对象或所在页面。不得跨执行拼接。
寻找同类慢点的重复、聚集、前后变化、正常帧反例。examples 是高负载摘样，不能推断阈值、发生率或总体相关性。
同帧出现只说明共现，不确定内部顺序。没有可靠时序或动作对应时，回到可核实的业务点位和同口径差异。
"""

VIEWS = """
另返回 views 数组，仅从可选图的键中选择能解释具体规律的图。若同一执行前后出现不同问题、同一行为重复或多种问题同帧重叠，
选 timeline 展示时间顺序。若同点位有次数少却负载更高的反例，选对应 scatter 展示。简单双侧差值用表格，不值得画则返回 []。
同一规律只画一次。多个点位都有类似反例时，选最能解释主要业务变化的一个。若选了反例，解释它给排查方向带来什么变化。
图中数值、事件、配对状态由程序绑定。不要输出图表代码。正文点出最重要的一条跨帧关系及其意义，不要逐点读图。
"""


def story_options(context, items, facts, frames):
    """Offer only views backed by the final findings, never by model-authored coordinates."""
    controls = {f['observation_id']:f for f in frames if 'observation_id' in f}
    single = context.get('mode') == 'single'
    options = {}
    for n,run in enumerate(context['runs']):
        events = run['events']
        ids = {e['vsync']:e['ref'] for e in events}
        if len(ids)!=len(events):
            continue
        tracks = []
        for pos,item in enumerate(items):
            seen = set()
            if single:
                seen.update(v for key,v,_,_ in single_samples(item,facts) if ids.get(v)==key)
            for ref in item['refs']:
                f = facts[ref]
                if f.get('scope')=='observed_frame_series' and f['side']=='target':
                    if any(str(f.get(k))!=str(run[k]) for k in ('source_id','execution','platform','thread_id')):
                        continue
                    hits = [v for v in f['jank_vsyncs'] if v in ids]
                    if hits:
                        tracks.append(dict(item=pos, ref=ref, point=f['function'], hits=hits))
                    samples = f['examples']
                    if f['complete']==f['selected'] and any(
                        a['saved_jank'] and not b['saved_jank'] and a['calls']<b['calls'] and a['load_ns']>b['load_ns']
                        for a in samples for b in samples):
                        options['scatter:'+ref]=dict(kind='scatter',ref=ref,item=pos)
                    continue
                if item.get('difference_category')=='负载' and any(t['item']==pos for t in tracks):
                    continue
                if f.get('side')=='target' and f.get('vsync') in ids and f.get('observation_id')==ids[f['vsync']]:
                    if f.get('root_cause_id')=='cpu_supply' or f.get('saved_sleep_dependency') or f.get('function'):
                        seen.add(f['vsync'])
                for key in ('saved_render_samples','saved_io_samples','saved_lock_samples'):
                    for sample in f.get(key, []):
                        v=sample.get('vsync')
                        if v not in ids or key=='saved_lock_samples' and not sample.get('sites'):
                            continue
                        if sample.get('observation_id')==ids[v] or f.get('root_group_ref') in controls.get(ids[v],{}).get('groups',{}):
                            seen.add(v)
                if f.get('saved_wait') and f.get('target_vsync') in ids:
                    v=f['target_vsync']
                    if f.get('root_group_ref') in controls.get(ids[v],{}).get('groups',{}):
                        seen.add(v)
            if seen and not any(t['item']==pos for t in tracks):
                tracks.append(dict(item=pos,hits=sorted(seen)))
        if len({v for t in tracks for v in t['hits']})<2:
            continue
        columns=[]
        for e in events:
            if single:
                columns.append(e)
                continue
            c=controls.get(e['ref'],{})
            status=c.get('status','unknown')
            if '兜底' in c.get('reason',''):
                status='weak'
            elif status=='unmatched' and '未覆盖' in c.get('reason',''):
                status='missing'
            columns.append(dict(e,status=status,baseline=c.get('baseline')))
        options[f'timeline:{n}']=dict(kind='timeline',columns=columns,tracks=tracks,
                                     execution=run['execution'],platform=run['platform'])
    return options
