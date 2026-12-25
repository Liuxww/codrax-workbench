"""Compose version operation results; direct LLM synthesis remains for Fence."""
from .run_pipeline import summary_directory
from pathlib import Path
import hashlib
import json
import logging
import os
from time import perf_counter

from perfsage import native_unit
from perfsage.report_recovery import atomic_json
from .summary_llm import REPORT_TIMEOUT_SECONDS,invoke_summary,model_settings,model_identity,policy_identity
from .artifact_io import write_text_chunks
from .contracts import stable_id
from .execution_control import check_cancelled
from .importer import digest
from .summary_statistics import cause_ref,root_group_ref
from . import summary_editor

SCHEMA='version-jank-summary/7-direct-llm'
LOG=logging.getLogger(__name__)
TWO_STEP_GUIDES=('version-execution-comparison.md','version-findings-summary.md')
TWO_STEP_POLICY='version-execution-and-operation-findings/9'


def _two_step_enabled(result):
    rows=(result['overview'].get('operation_comparison') or {}).get('rows') or ()
    return ((result.get('report_layout') or {}).get('has_baseline') is not False and
            any((row.get('operation_evidence') or {}).get('execution_flow') for row in rows))


def _version_guides():
    root=Path(__file__).with_name('guides')
    return {name:digest(root/name) for name in TWO_STEP_GUIDES}


def _saved_findings(row):
    from collections import defaultdict
    from .operation_radar_work import crossing_differences
    from .operation_behavior_report import frame_scope_label
    from .operation_ledger import (_difference_category, _frame_cpu_highlights, _MEASUREMENT_TOPICS,
                                   _paired_ipc_highlights, _saved_sleep_highlights,
                                   _shared_render_highlights, _sleep_root_detail, milestone_state_range,
                                   MILESTONE_SCOPE_LABELS)

    evidence=row.get('operation_evidence') or {}
    ledger=evidence.get('comparison_ledger') or {}
    findings = [dict(title=item['title'], mechanism=item['mechanism'], direction=item['direction'],
                 target_frames=len(item['target_frames']), baseline_frames=item['baseline_affected_count'],
                 verified_delta=item['verified_delta'], duration_ns=item['delta_ns'],
                 metric='measured_delta',category=_difference_category(item['mechanism']),
                 topic=_MEASUREMENT_TOPICS.get(_difference_category(item['mechanism']),'other'),
                 frame_refs=(item['attributed_frames'] or item['target_frames'] or item['baseline_frames'])[:3])
            for item in ledger.get('findings',()) if item['direction']=='target']
    for group in evidence.get('preanalysis_statistics', ()):
        stats=group['statistics']
        baseline=stats.get('baseline_comparison') or {}
        delta=baseline.get('frame_delta')
        t,b=stats.get('target_ns'),baseline.get('target_ns')
        longer=(t is not None and b is not None and t>b and len(stats.get('roots',()))==1
                and not (stats.get('unquantified_roots') or baseline.get('unquantified_roots')))
        if (group.get('root_cause_id') in ('unknown','content_submission_observed')
                or delta is None or (delta<=0 and not longer)):
            continue
        title=group.get('display_title') or group['title']
        findings.append(dict(title=title,mechanism='root-statistics:'+group['root_group_ref'],
            direction='target',target_frames=stats['target_frames'],baseline_frames=baseline['target_frames'],
            verified_delta=None,duration_ns=None,frame_refs=[],metric='root_occurrence',
            target_impact_ns=t,baseline_impact_ns=b,root_type=group.get('root_cause_id')))
    if ledger.get('transitions'):
        for item in [*_paired_ipc_highlights(ledger),*_shared_render_highlights(ledger)]:
            findings.append(dict(title=item.label,mechanism=item.source+':'+item.label,
                direction='target',target_frames=item.target_count,baseline_frames=item.baseline_count,
                verified_delta=None,duration_ns=item.delta_ns,frame_refs=sorted(item.frames)[:3],
                evidence_detail=item.evidence_note,metric='closed_dependency'))
        for sleep in _saved_sleep_highlights(ledger):
            root=sleep['saved_sleep_root']
            findings.append(dict(title=root['title'],mechanism='supported-sleep-root:'+root['title'],
                direction='target',target_frames=1,baseline_frames=None,verified_delta=None,
                duration_ns=None,frame_refs=[],evidence_detail=_sleep_root_detail(sleep,include_title=False),
                metric='closed_dependency'))
    for item in _frame_cpu_highlights(ledger.get('frame_cpu', ())):
        scope = {
            'frame-cpu-candidate-group': '已核验绘帧区间，基线候选组均值',
            'frame-cpu-unique-point': '一对一配对中的同名点位',
            'frame-cpu-shared-point': '仅共有点位，逐帧采用所有参考中的最小差额，整帧待核实',
        }[item.source]
        findings.append(dict(title=item.label,mechanism=item.source+(':'+item.metric if item.metric else ''),
            direction='target',target_frames=item.target_count,baseline_frames=None,
            verified_delta=None,duration_ns=round(item.delta_ns),frame_refs=sorted(item.frames)[:3],
            evidence_scope=scope,evidence_detail=item.evidence_note,metric='cpu_running',
            **(dict(example=item.cpu_example) if item.cpu_example else {})))
    if ledger.get('radar_before_frame') and ledger.get('transitions'):
        measured = [r for r in ledger['radar_before_frame']
                    if r['side']=='target' and r['focal']['status']=='measured']
        by_basis = defaultdict(list)
        for record in crossing_differences(ledger,measured):
            by_basis[record[1]['focal']['basis']].append(record)
        for basis, pairs in by_basis.items():
            slower = [p for p in pairs if p[0]>0]
            if not slower:
                continue
            delta, example, base = max(slower,key=lambda p:p[0])
            findings.append(dict(title='进入绘帧回调更晚',mechanism='before_callback:'+basis,
                metric='callback_elapsed',direction='target',target_frames=len(slower),baseline_frames=None,
                verified_delta=None,duration_ns=sum(p[0] for p in slower),measured_frames=len(pairs),
                faster_frames=sum(p[0]<0 for p in pairs),saved_ns=-sum(p[0] for p in pairs if p[0]<0),
                frame_refs=[r['observation_id'] for _,r,_ in slower],milestone_scope='target_only_jank',
                evidence_scope='基线正常、目标丢帧',example=dict(target_vsync=example['frame_id'],
                    baseline_vsync=base['frame_id'],difference=f'{delta/1e6:+.3f} ms'),
                evidence_detail=f'目标帧 {example["frame_id"]} 对基线帧 {base["frame_id"]}，'
                    f'进入 {example["focal"]["callback"]} 前多 {delta/1e6:.3f} ms。'
                    + (f'目标窗口主线程运行 {example["focal"]["scheduler"]["running_ns"]/1e6:.3f} ms，'
                       '这是单侧执行量，不能当作等待时长或配对差。' if example["focal"].get("scheduler") else '')))
    for group in ledger.get('frame_milestones', ()):
        scope=group.get('scope','target_only_jank')
        by_points=defaultdict(list)
        for item in group['rows']:
            focal=item['focal']
            by_points[focal.get('start_point'),focal.get('end_point')].append(item)
        for (start,end),items in by_points.items():
            slower=[item for item in items if item['duration']['delta_ns']>0]
            if not slower:
                continue
            faster=[-item['duration']['delta_ns'] for item in items if item['duration']['delta_ns']<0]
            cpu=[milestone_state_range(item,'running_ns') for item in slower]
            phase_name=('布局完成到开始绘制' if group['id']=='layout_to_draw'
                        else frame_scope_label(group['id']))
            phase=(f'布局完成（{start}）到开始绘制（{end}）' if group['id']=='layout_to_draw' and start and end
                   else phase_name)
            peak=max(slower,key=lambda r:r['duration']['delta_ns'])
            findings.append(dict(title=f'{phase}耗时增加',phase=phase,
                phase_name=phase_name,mechanism=f'frame-milestone:{group["id"]}:{start}:{end}:{scope}',
                direction='target',target_frames=len(slower),
                baseline_frames=None,verified_delta=None,measured_frames=len(items),
                faster_frames=len(faster),saved_ns=sum(faster),
                duration_ns=round(sum(item['duration']['delta_ns'] for item in slower)),
                frame_refs=[item['target_frame'] for item in slower[:3]],
                supporting_frames=[item['target_frame'] for item in slower],
                cpu_increase_floor_ns=sum(bounds[0] for bounds in cpu) if all(cpu) else None,
                phase_points=[start,end],milestone_scope=scope,
                example=dict(target_vsync=peak.get('target_vsync'),baseline_vsync=peak.get('baseline_vsync'),
                             difference=f'{peak["duration"]["delta_ns"]/1e6:+.3f} ms'),
                evidence_scope=MILESTONE_SCOPE_LABELS[scope],
                evidence_detail=_milestone_version_detail(slower),metric='phase_elapsed'))
    return findings


def _milestone_version_detail(rows):
    from collections import Counter
    from .operation_ledger import milestone_cpu_pairs

    pairs = list(milestone_cpu_pairs(rows))
    if not pairs:
        return ''
    observed = [sum(pair[side]['operation_scheduler']['running_ns'] for pair in pairs) for side in (0,1)]
    totals = (Counter(),Counter())
    classes = Counter()
    call_count = 0
    for pair in pairs:
        for side, window in enumerate(pair):
            for point in window['cpu_work']['points']:
                totals[side][point['category']] += point['running_ns']
                if side==0 and point['category']=='class_definition':
                    classes[point['name']] += point['running_ns']
                    call_count += point['closed_count']
    text = (f'{len(pairs)} 对帧的主线程 CPU 已观测为目标 {observed[0]/1e6:.3f} ms、'
            f'基线 {observed[1]/1e6:.3f} ms。')
    baseline_gap = sum(base['end_ns']-base['start_ns']-base['operation_scheduler']['covered_ns']
                       for _,base in pairs)
    lower = observed[0]-observed[1]-baseline_gap
    if baseline_gap and lower>0:
        text += f'计入基线 {baseline_gap/1e6:.3f} ms 的调度覆盖缺口后，目标至少多执行 {lower/1e6:.3f} ms。'
    if classes and totals[0]['class_definition']>totals[1]['class_definition']:
        name, ns = classes.most_common(1)[0]
        name = name.removeprefix('L').removesuffix(';').rsplit('/',1)[-1]
        text += f'目标记录到 {call_count} 次类定义相关点位，CPU {totals[0]["class_definition"]/1e6:.3f} ms'
        text += (f'，基线已观测 {totals[1]["class_definition"]/1e6:.3f} ms。'
                 if totals[1]['class_definition'] else '，基线未观测到该类点位。')
        text += f'其中 {name} 占 {ns/1e6:.3f} ms。'
    traversal = totals[0]['traversal']-totals[1]['traversal']
    if traversal>0:
        text += f'traversal 内没有更细点位的 CPU 时间多 {traversal/1e6:.3f} ms，现有 Trace 无法定位具体方法。'
    return text


def _version_conclusions(operations, summaries, totals):
    """Fold verified operation evidence into a version-wide narrative."""
    from collections import Counter, defaultdict
    from html import escape
    from .operation_behavior_report import concentrated_jank_stage, jank_stage_totals
    from .operation_radar_work import crossing_delays

    if not operations or not totals:
        return ''
    stages_by_operation = []
    ledgers = []
    for operation in operations:
        evidence = operation.get('operation_evidence') or {}
        ledger = evidence.get('comparison_ledger') or {}
        stages = jank_stage_totals(evidence.get('execution_flow'),ledger.get('raw'))
        if not ledger.get('frames') or ledger.get('raw')!=ledger.get('comparable'):
            return ''
        stages_by_operation.append(stages)
        ledgers.append(ledger)
    identities = [frame['identity'] for ledger in ledgers for frame in ledger['frames'] if frame['jank']]
    if len(identities)!=len(set(identities)) or any(
            sum(ledger['raw'][side] for ledger in ledgers)!=totals[side] for side in ('target','baseline')):
        return ''
    combined = {}
    if all(stages.keys()==stages_by_operation[0].keys() for stages in stages_by_operation):
        combined = {label:dict(
            counts=sum((Counter(stages[label]['counts']) for stages in stages_by_operation),Counter()),
            executions=sum(stages[label]['executions'] for stages in stages_by_operation))
            for label in stages_by_operation[0]}
    stage = concentrated_jank_stage(combined)
    top = ''
    if stage:
        target,baseline = (stage['counts'][side] for side in ('target','baseline'))
        top = (f'<p><strong>净增丢帧集中在{stage["label"]}。</strong>该段丢帧 {target} 比 {baseline}，'
               f'其余区间两侧各 {totals["target"]-target} 帧。{stage["executions"]} 对执行均有对应记录。</p>')
    findings = [f for item in summaries for f in item['operation_findings']]
    points = defaultdict(list)
    for f in findings:
        if f.get('metric')=='phase_elapsed' and f['milestone_scope']=='target_only_jank':
            points[f['phase']].append(f)
    phase, samples = max(points.items(),key=lambda pair:sum(f['target_frames'] for f in pair[1]),default=(None,[]))
    frames = [frame for f in samples for frame in f['supporting_frames']]
    items = []
    if frames and len(set(frames))==len(frames):
        ms = sum(f['duration_ns'] for f in samples)
        items.append(summary_editor.fact_html(
            f'<li><strong>{escape(phase)}变长</strong>{len(frames)} 对由正常转为丢帧的样本，'
            f'该阶段累计多 {ms/1e6:.3f} ms。</li>', 'problem-drawing',len(frames),ms))
    delays = [record for ledger in ledgers for record in crossing_delays(
        ledger,[row for row in ledger.get('radar_before_frame', ())
                if row['side']=='target' and row['focal']['status']=='measured'])]
    if delays:
        ns = sum(delta for delta,_,_ in delays)
        items.append(summary_editor.fact_html(
            f'<li><strong>进入绘帧回调更晚</strong>有同口径雷达窗的 {len(delays)} 对样本累计多 '
            f'{ns/1e6:.3f} ms。</li>', 'problem-before-drawing',len(delays),ns))
    work_prefix = 'exclusive-work:in_frame:running_ns:'
    by_point = defaultdict(list)
    for ledger in ledgers:
        for finding in ledger['findings']:
            key = finding['mechanism']
            if key.startswith(work_prefix) and finding['direction']=='target' and (finding['delta_ns'] or 0)>0:
                by_point[key.removeprefix(work_prefix)].append(finding)
    candidates = []
    for point,entries in by_point.items():
        measured = [ref for f in entries for ref in f['target_frames']]
        if len(entries)>=2 and measured and len(measured)==len(set(measured)):
            candidates.append((len(measured),sum(f['delta_ns'] for f in entries),point))
    if candidates:
        count, measured_ns, point = max(candidates)
        items.append(summary_editor.fact_html(
            f'<li><strong>主线程 <code>{escape(point)}</code> 更耗 CPU</strong>{count} 个目标丢帧样本'
            f'累计多占 {measured_ns/1e6:.3f} ms CPU。</li>', 'problem-frame-work',count,measured_ns))
    if ipc := max((f for f in findings if f['mechanism'].startswith('paired-ipc:') and f.get('duration_ns')),
                  key=lambda f:f['duration_ns'],default=None):
        overview, *branches = ipc['evidence_detail'].splitlines()
        body = escape(overview)
        for branch in branches:
            heading, _, detail = branch.partition('。')
            body += f'<div class="summary-subproblem"><strong>{escape(heading)}</strong><p>{escape(detail)}</p></div>'
        items.append(summary_editor.fact_html(f'<li><strong>{escape(ipc["title"])}</strong>{body}</li>',
                                              'paired-ipc',ipc['target_frames'],ipc['duration_ns']))
    for root_type, label in (('io_blocking','I/O 阻塞'),('art_runtime_lock','ART 运行时锁竞争')):
        candidates = [(item['operation'],f) for item in summaries for f in item['operation_findings']
                      if f.get('root_type')==root_type and f['target_frames']>f['baseline_frames']]
        if candidates:
            op,f = max(candidates,key=lambda pair:pair[1]['target_frames']-pair[1]['baseline_frames'])
            text = (f'{escape(op["atom_scene_operation"])}的{label}从 {f["baseline_frames"]} 帧增至 {f["target_frames"]} 帧')
            a,b = f.get('baseline_impact_ns'),f.get('target_impact_ns')
            if a is not None and b is not None:
                text += f'，记录影响时长从 {a/1e6:.2f} ms 增至 {b/1e6:.2f} ms'
            items.append(summary_editor.fact_html(f'<li><strong>{label}增加</strong>{text}。</li>',
                                                  root_type.replace('_','-'),f['target_frames']))
    if not items:
        return ''
    pending = sum(len(ledger['gaps']['target_transitions_without_causal_attribution']) for ledger in ledgers)
    gap = f'<p>{pending} 对由正常转为丢帧的样本仍缺少完整触发链。</p>' if pending else ''
    return top+summary_editor.section_html('version',items)+gap


def _scope_html(account, counts):
    target, baseline, delta = (counts.get(key) for key in ('target_frame_count','baseline_frame_count','frame_count_delta'))
    parts = []
    if counts.get('count_comparison_available', True) and all(type(n) is int for n in (target, baseline, delta)):
        change = f'净{"增" if delta > 0 else "减"} {abs(delta)} 帧' if delta else '丢帧数持平'
        parts.append(f'目标 {target} 帧，基线 {baseline} 帧，{change}。')
    if account:
        for removal in account.get('removed',{}).values():
            if removal['target'] or removal['baseline']:
                parts.append(f"{removal['label']}，目标 {removal['target']} 帧，基线 {removal['baseline']} 帧。")
        excluded=sum(r['scope']=='excluded' for r in account.get('execution_reviews',()))
        if excluded:
            parts.append(f'有 {excluded} 次操作疑似跑错应用，保留原始计数，排除双侧归因。')
    return '<p>'+''.join(parts)+'</p>' if parts else ''


def render_version_result(body, *, lead='', note=''):
    """Use one report layout for the current version and comparisons."""
    header = ''
    if lead:
        header = ('<div class="version-lead"><strong>'+lead+'</strong>'+
                  (f'<p class="scope-note">{note}</p>' if note else '')+'</div>')
    return '<div class="version-result">'+header+body+'</div>'


def _version_result_html(body, account, counts, rows=()):
    from html import escape
    from .finding_evidence import operation_key

    scope = _scope_html(account, counts)
    known = (account or {}).get('comparable')
    if (not known or not counts.get('count_comparison_available', True)
            or not all(type(counts.get(k)) is int for k in ('target_frame_count','baseline_frame_count','frame_count_delta'))):
        return render_version_result(scope+body)

    raw = counts['frame_count_delta']
    delta = known['target'] - known['baseline']
    partial = any(known[side]!=counts[side+'_frame_count'] for side in ('target','baseline'))
    if not delta:
        lead = ('双方都执行的操作中，' if partial else '') + ('两侧丢帧数持平' if known['target'] else '两侧均未记录丢帧')
    elif partial:
        lead = f'双方都执行的操作中，目标版本{"多" if delta>0 else "少"} {abs(delta)} 帧'
    else:
        lead = f'本版本丢帧净{"增" if delta>0 else "减"} {abs(delta)} 帧'

    cases = account.get('comparable_cases', ())
    if delta>0 and len(cases)>1 and cases[0]['delta']>cases[1]['delta']:
        top = cases[0]
        label = escape((top['case'] or top['app'] or '未命名用例').removesuffix('_DH'))
        ids = top['operations']
        if len(ids)==1:
            index = next(i for i,row in enumerate(rows) if operation_key(row)==ids[0])
            label = f'<a href="#" data-version-operation-row="{index}">{label}</a>'
        lead += f'，其中 {top["share_percent"]:g}% 来自{label}' if 'share_percent' in top else (
            f'，{label}增加最多（+{top["delta"]} 帧）')
    lead += '。'

    note = f'全部记录中，目标与基线相差 {raw:+d} 帧。' if partial else ''
    details = '<details class="version-scope"><summary>查看丢帧统计范围</summary>'+scope+'</details>'
    return render_version_result(body+details, lead=lead, note=note)


def with_investigation_coverage(summary, rows, check):
    """Count saved dispatches independently of the number of accepted findings."""
    from collections import Counter
    from html import escape
    from .finding_evidence import operation_key

    totals = Counter()
    investigated = []
    for index, row in enumerate(rows):
        check()
        intervals = {}
        for frame in (row.get('agent_analysis') or {}).get('frame_comparisons', ()):
            identity = frame.get('investigation_id') or frame.get('comparison_id')
            if identity and frame.get('status') in ('succeeded','partial','failed','timed_out','cancelled'):
                if identity not in intervals or not intervals[identity].get('investigation_json'):
                    intervals[identity] = frame
        if intervals:
            investigated.append(index)
        for frame in intervals.values():
            totals[frame['status']] += 1
            if frame['status'] not in ('succeeded','partial'):
                continue
            result = frame.get('investigation_json') or {}
            wb = result.get('workbench_frame') or {}
            if result.get('roots'):
                totals['with_roots'] += 1
            if any(m.get('value_ns') is not None for m in (wb.get('metrics') or {}).get('target',{}).values()):
                totals['with_target_measurement'] += 1
            if wb.get('comparison_status') == 'descriptive' and wb.get('deltas'):
                totals['with_descriptive_deltas'] += 1
            if (result.get('contract_evaluation') or {}).get('measured_paired_deltas'):
                totals['with_measured_paired_deltas'] += 1
    bindings = (summary.get('finding_ir') or {}).get('bindings')
    cited = {binding['operation_id'] for binding in bindings.values()} if bindings is not None else None
    if summary.get('operation_citations'):
        cited = {item['operation_id'] for item in summary['operation_citations']}
    coverage = dict(intervals_by_status={status:totals[status] for status in
                    ('succeeded','partial','failed','timed_out','cancelled')},
                    **{key:totals[key] for key in ('with_roots','with_target_measurement',
                                                  'with_descriptive_deltas','with_measured_paired_deltas')},
                    cited_operations=len(cited) if cited is not None else None)
    body = summary['html']
    if investigated and not summary.get('operation_citations') and not summary.get('version_agent'):
        indices = [i for i in investigated if cited and operation_key(rows[i]) in cited] or investigated
        links = '、'.join(f'<a href="#" data-version-operation-row="{i}">{escape(rows[i]["atom_scene_operation"])}</a>'
                         for i in indices[:3])
        body += (f'<p>已开展帧调查的操作共 {len(investigated)} 项，成功完成 {totals["succeeded"]} 个调查区间。'
                 f'查看操作小结：{links}。</p>')
    return dict(summary, html=body, investigation_coverage=coverage, investigated_operation_count=len(investigated))


def _operation_link(row, index):
    from html import escape
    name=row['atom_scene_operation']
    scene=row.get('test_scene_name') or ''
    if scene and name=='未提供操作':
        name=scene
    return f'<a href="#" data-version-operation-row="{index}">{escape(name)}</a>'


def _window_evidence(samples):
    """Describe displayed windows separately. Never infer a frame pair from row order."""
    from html import escape

    if not samples:
        return ''
    function = escape(samples['target'][0]['function'])
    columns = []
    values = {side:[float(w['exclusive_cpu'].split()[0]) for w in windows]
              for side,windows in samples.items()}
    scale = max(values['target'] + values['baseline']) or 1
    for side,label in (('target','目标'), ('baseline','基线参考')):
        windows = samples[side]
        if not windows:
            continue
        rows = ''.join(f'<li>VSync {escape(str(w["vsync_id"]))} '
                       f'<i aria-hidden="true" style="--value:{value/scale:.3%}"></i>'
                       f'<b>独占 CPU {w["exclusive_cpu"]}</b></li>'
                       for w,value in zip(windows,values[side]))
        columns.append(f'<div><b>{label} · {len(windows)} 个窗口</b><ul>{rows}</ul></div>')
    target = values['target']
    baseline = values.get('baseline')
    if baseline:
        high = max(baseline)
        above = sum(value>high for value in target)
        observation = (f'目标 {len(target)} 个窗口中，{above} 个高于基线参考最高值 {high:.3f} ms。'
                       if above else f'目标最高 {max(target):.3f} ms，基线参考最高 {high:.3f} ms。')
    else:
        observation = f'目标最高 {max(target):.3f} ms，无同口径基线窗口。'
    return (f'<details class="window-proof"><summary>{observation}<span>查看窗口</span></summary>'
            f'<div class="window-inspection"><p>{function} 独占 CPU · 每侧按调查顺序最多展示 6 个完整窗口。'
            '两侧使用相同刻度，窗口独立列出，不按行配对。</p><div class="window-columns">'+
            ''.join(columns)+'</div></div></details>')


def _saved_slow_points(operations, citations, *, supporting=None):
    """Keep statistics under the findings they support, or rank them when no finding survived."""
    from html import escape
    from .finding_evidence import version_source
    from .operation_summary import _preanalysis_roots, version_slow_points

    candidates = []
    if supporting is not None:
        for index, root in supporting:
            for fact, samples in version_slow_points(operations[index], [root], for_report=True):
                candidates.append((index, fact, samples))
    else:
        for index, row in enumerate(operations):
            for fact, samples in version_slow_points(row, _preanalysis_roots(row), for_report=True):
                candidates.append((index, fact, samples))
        candidates.sort(key=lambda item: -float(item[1]['target']['recorded_impact'].split()[0]))
    if not candidates:
        return ''
    first = candidates[0][1]
    title = '主要慢点'
    if not first.get('impact_caliber'):
        title = '主要慢点 · '+escape(first['name'])
        delta = first.get('recorded_impact_delta')
        if delta and float(delta.split()[0])>0 and first['baseline']['affected']!='0 帧':
            title += '，目标侧累计多 '+delta
    if supporting is not None:
        title = '支撑数据 · 两侧独立统计'
    link = _operation_link(operations[0],0) if len(operations)==1 and supporting is None else ''
    items = []
    for index, fact, samples in candidates[:3]:
        row = operations[index]
        name = fact['name']
        if fact.get('category')=='cpu_supply' and 'CPU' not in name:
            name = 'CPU '+name
        points = [p for p in fact.get('points', ()) if p.casefold() not in name.casefold()]
        label = escape(name)
        if points:
            label += '<small>'+escape('、'.join(points))+'</small>'
        if len(operations)>1:
            label += _operation_link(row,index)
        target = fact['target']
        baseline = fact.get('baseline') or {}
        unit = '估算影响' if fact.get('impact_caliber') else '累计'
        text = f'目标 {target["affected"]}{unit} {target["recorded_impact"]}'
        base = '缺少同口径时长'
        difference = '—'
        if baseline.get('affected') not in (None, '0 帧') and baseline.get('recorded_impact'):
            base = f'<b>{baseline["recorded_impact"]}</b><small>{baseline["affected"]}</small>'
            text += f'，基线 {baseline["affected"]}{unit} {baseline["recorded_impact"]}'
            delta = fact.get('recorded_impact_delta')
            if delta and not fact.get('impact_caliber'):
                difference = ('+' if float(delta.split()[0])>0 else '')+delta
                if delta!='0.000 ms':
                    text += f'，目标侧累计{"少" if delta.startswith("-") else "多"} {delta.lstrip("-")}'
        else:
            text += '，基线缺少同口径时长'
        text += '。'
        source = version_source(row, fact)
        if samples:
            example = samples['target'][0]
            text += (f'目标 VSync {example["vsync_id"]} 的调查窗口内，'
                     f'{example["function"]} 独占 CPU {example["exclusive_cpu"]}。')
            source['example'] = version_source(row, example)
            source['window_sources'] = [version_source(row,w) for side in samples.values() for w in side
                                        if w is not example]
        citations.append(dict(source, text=name+'。'+text))
        proof = _window_evidence(samples) or ('估算影响，非实测等待。' if fact.get('impact_caliber') else '无对应窗口量测。')
        if fact.get('impact_caliber'):
            label += '<small>估算影响</small>'
        items.append(f'<tr><th scope="row">{label}</th>'
                     f'<td><b>{target["recorded_impact"]}</b><small>{target["affected"]}</small></td>'
                     f'<td>{base}</td><td><b>{difference}</b></td><td>{proof}</td></tr>')
    return (f'<section class="slow-points" lang="zh-CN"><div class="slow-title"><strong>{title}</strong>{link}</div>'
            '<table><thead><tr><th>慢点</th><th>目标 · 累计</th><th>基线 · 累计</th><th>累计差</th>'
            '<th>函数独占 CPU · 调查窗口</th></tr></thead><tbody>'+''.join(items)+'</tbody></table>'
            '</section>')


def published_operation_findings_html(operations, counts, *, citations=None, single=False):
    """An unranked excerpt of saved judgments for the fallback disclosure."""
    from html import escape
    from .operation_summary import _preanalysis_roots, version_operation_findings

    excerpts=[]
    for index,row in enumerate(operations):
        roots=list(_preanalysis_roots(row))
        for source,support in version_operation_findings(row,roots):
            excerpts.append((index,source,support))
    if not excerpts:
        return ''
    display={}
    if single:
        from .attribution_review import impact_headlines
        display=impact_headlines([source for _,source,_ in excerpts],
                                 (support for _,_,support in excerpts),single=True)
    groups={}
    supporting={}
    for position in [*display,*(i for i in range(len(excerpts)) if i not in display)]:
        index,source,support=excerpts[position]
        fields=display.get(position,{})
        text=escape(source['text'])
        if source.get('comparison_limit'):
            text+=f'<span class="comparison-limit">{escape(source["comparison_limit"])}</span>'
        if title:=fields.get('title',source.get('title')):
            text=f'<strong>{escape(title+fields.get("impact_scope",""))}</strong>　'+text
        groups.setdefault(index,[]).append(text)
        if citations is not None:
            citations.append(source)
        for fact in support:
            if fact['kind']=='preanalysis_root' and fact.get('root_group_ref'):
                supporting.setdefault((index,fact['root_group_ref']),(index,fact))
    sections=[]
    for index,findings in groups.items():
        link=_operation_link(operations[index],index)
        details=''.join(f'<li>{text}</li>' for text in findings[1:])
        sections.append(f'<div class="slow-title"><strong>操作小结</strong>{link}</div><p>{findings[0]}</p>'+
                        (f'<ul>{details}</ul>' if details else ''))
    evidence=[]
    table='' if single else _saved_slow_points(operations,evidence,supporting=supporting.values())
    if citations is not None:
        for item in evidence:
            for source in citations:
                if (source['operation_id']==item['operation_id'] and
                        (source.get('finding_id') in item.get('finding_ids',()) or
                         source.get('corroboration',{}).get('evidence_id')==item['evidence_id'])):
                    source.setdefault('supporting_statistics',[]).append(item)
    return ('<section lang="zh-CN" class="operation-judgments">'+_scope_html(None, counts)+
            ''.join(sections)+'</section>'+table)


def _saved_findings_preview(account, rows, citations):
    """Keep local findings scoped to operations with a verified positive delta."""
    from html import escape
    from .finding_evidence import operation_key

    if not account or account.get('status') != 'verified':
        return ''
    by_id = {operation_key(row): (index, row) for index, row in enumerate(rows)}
    leads = []
    for change in sorted(account.get('comparable_operations', ()), key=lambda item: -item['delta']):
        if change['delta'] <= 0 or change['operation_id'] not in by_id:
            continue
        titles = [source['title'] for source in citations if source.get('origin')=='operation_finding'
                  and source['operation_id']==change['operation_id'] and source.get('title')]
        if not titles:
            continue
        index, row = by_id[change['operation_id']]
        findings = ''.join(f'<li>{escape(title)}</li>' for title in titles[:2])
        leads.append(f'<p>{_operation_link(row,index)} 净增 {change["delta"]} 帧。</p><ul>{findings}</ul>')
        if len(leads)==3:
            break
    return (''.join(leads)+'<p>以上是操作内的观测，尚未核实各项对版本净增丢帧的贡献。</p>') if leads else ''


def _deterministic_version_summary(account, operations, summaries, *, behavior_only=False):
    """Render operation evidence when the model is disabled or unconfigured."""
    from collections import defaultdict
    from html import escape
    from .operation_conclusion_policy import worth_highlight

    concise = _version_conclusions(operations,summaries,account.get('comparable'))
    if concise:
        return dict(status='succeeded',schema=SCHEMA,transport='saved-operation-findings/1',
                    generation_mode='deterministic_saved_operations',operation_rollup_policy=TWO_STEP_POLICY,
                    operation_count=len(operations),investigated_operation_count=len(summaries),
                    input_coverage='saved_operation_findings',
                    html=f'<section lang="zh-CN">{concise}</section>')
    groups=defaultdict(list)
    measurements=defaultdict(list)
    for item in summaries:
        for finding in item['operation_findings']:
            metric=finding.get('metric')
            frames=finding['target_frames']
            delta_ns=finding.get('duration_ns')
            root_delta=None
            if metric=='root_occurrence':
                baseline=finding['baseline_frames']
                root_delta=frames-baseline
                t,b=finding.get('target_impact_ns'),finding.get('baseline_impact_ns')
                delta_ns=t-b if t is not None and b is not None else t if baseline==0 else None
            if (not finding['mechanism'].startswith('supported-sleep-root:')
                    and not worth_highlight(frames,delta_ns,root_frame_delta=root_delta,
                                            verified_delta=finding.get('verified_delta'))):
                continue
            if metric=='measured_delta' and not finding.get('verified_delta'):
                measurements[finding['category'],finding['topic']].append((item['operation'],finding))
            elif finding.get('verified_delta') or finding.get('metric') in (
                    'cpu_running','phase_elapsed','root_occurrence','closed_dependency'):
                groups[finding['direction'], finding['mechanism']].append((item['operation'],finding))
    def root_increase(entries):
        return sum(f['target_frames']-f['baseline_frames'] for _,f in entries)

    phases, roots, dependencies, other = [], [], [], []
    for entries in groups.values():
        metric = entries[0][1].get('metric')
        {'phase_elapsed':phases,'root_occurrence':roots,'closed_dependency':dependencies}.get(metric,other).append(entries)
    phases.sort(key=lambda group:-len(group))
    roots.sort(key=lambda group:(-len(group),-root_increase(group)))
    dependencies.sort(key=lambda group:-max(f['target_frames'] for _,f in group))
    headline=''
    for group in phases:
        selected=[f for op,f in group if f['milestone_scope']=='target_only_jank'
                  and (op.get('frame_count_delta') or 0)>0]
        refs=[ref for f in selected for ref in f.get('supporting_frames',())]
        if not refs or len(refs)!=len(set(refs)) or len(refs)!=sum(f['target_frames'] for f in selected):
            continue
        elapsed=sum(f['duration_ns'] for f in selected)
        estimates=[f.get('cpu_increase_floor_ns') for f in selected]
        scope=escape(selected[0]['phase'])
        headline=(f'<p class="summary-primary"><strong>净增丢帧的操作，主要慢在{escape(selected[0]["phase_name"])}。</strong>'
                  f'{len(refs)} 对由正常转为丢帧的样本，{scope}累计多 <strong>{elapsed/1e6:.3f} ms</strong>。')
        if all(value is not None for value in estimates) and sum(estimates)>0:
            headline+=f'其中主线程至少多执行 <strong>{sum(estimates)/1e6:.3f} ms</strong>。'
        traversal=max((sum(f['target_frames']>f['baseline_frames'] for _,f in group)
                       for group in roots if any('视图树遍历' in f['title'] for _,f in group)),default=0)
        if traversal>=2:
            headline+=f'{traversal} 个操作的视图树遍历高负载记录都增加了。'
        headline+='</p>'
        break
    for group in phases:
        if group[0][1]['milestone_scope']=='target_only_jank':
            continue
        frames=[ref for _,f in group for ref in f['supporting_frames']]
        if len(frames)!=len(set(frames)):
            continue
        f=group[0][1]
        duration=sum(row['duration_ns'] for _,row in group)
        headline+=(f'<p class="summary-reference">{escape(f["evidence_scope"])}中，'
                   f'{len(frames)} 个目标样本在{escape(f["phase"])}累计多 {duration/1e6:.3f} ms。</p>')
    storage=max(((op,f) for group in roots for op,f in group if f.get('root_type')=='io_blocking'
                 and f['target_frames']>f['baseline_frames']),
                key=lambda item:item[1]['target_frames']-item[1]['baseline_frames'],default=None)
    if storage:
        op,f=storage
        headline+=(f'<p class="summary-secondary"><strong>I/O 阻塞也增加。</strong>'
                   f'{escape(op["atom_scene_operation"])}，记录到 I/O 阻塞的丢帧从 '
                   f'{f["baseline_frames"]} 帧增至 {f["target_frames"]} 帧。</p>')
    ordered = phases + roots + dependencies + other
    findings=[]
    for entries in ordered:
        title=escape(entries[0][1]['title'])
        phase_example=max((f for _,f in entries if f.get('metric')=='phase_elapsed' and f.get('evidence_detail')),
                          key=lambda f:f['duration_ns'],default=None)
        details=[]
        if phase_example:
            positive = [f for op,f in entries if f['milestone_scope']=='target_only_jank'
                        and (op.get('frame_count_delta') or 0)>0]
            refs = [frame for f in positive for frame in f.get('supporting_frames',())]
            if positive and len(refs)==len(set(refs))==sum(f['target_frames'] for f in positive):
                ns=sum(f['duration_ns'] for f in positive)
                details.append(f'净增丢帧的操作中，{len(refs)} 对从正常变为丢帧的样本在这段累计多 {ns/1e6:.3f} ms。')
        for operation,f in entries:
            label=escape(operation['atom_scene_operation'])
            if f.get('metric')=='phase_elapsed':
                details.append(f'{label}（{escape(f["evidence_scope"])}）的 {f["target_frames"]}/{f["measured_frames"]} '
                               f'个样本累计多 {f["duration_ns"]/1e6:.3f} ms。')
                if f['faster_frames']:
                    details.append(f'另有 {f["faster_frames"]} 个合计少 {f["saved_ns"]/1e6:.3f} ms。')
                continue
            if f.get('metric')=='root_occurrence':
                target,baseline=f['target_frames'],f['baseline_frames']
                text=f'{label}，目标 {target} 帧、基线 {baseline} 帧'
                t,b=f.get('target_impact_ns'),f.get('baseline_impact_ns')
                if t is not None and b is not None:
                    text+=f'，记录影响时长从 {b/1e6:.2f} ms 增至 {t/1e6:.2f} ms' if t>b else ''
                details.append(text+'。')
                continue
            if f.get('metric')=='closed_dependency':
                details.append(f'{label}，{escape(f["evidence_detail"])}')
                continue
            impact=(f'已核实影响 {f["verified_delta"]} 帧' if f['verified_delta'] else
                    f'涉及 {f["target_frames"]} 个目标丢帧样本')
            elapsed=f'，差额 {f["duration_ns"]/1e6:+.3f} ms' if f['duration_ns'] is not None else ''
            scope=f'（{escape(f["evidence_scope"])}）' if f.get('evidence_scope') else ''
            evidence=f.get('evidence_detail') or ''
            details.append(f'{label}，{impact}{elapsed}{scope}。{escape(evidence)}')
        if phase_example:
            example_op=next(op['atom_scene_operation'] for op,f in entries if f is phase_example)
            details.append(f'以{escape(example_op)}为例。{escape(phase_example["evidence_detail"])}')
        kind=entries[0][1].get('metric') or 'verified-impact'
        if kind=='root_occurrence' and len(entries)>1:
            kind='root-repeated'
        elif kind=='closed_dependency':
            prefix=entries[0][1]['mechanism'].partition(':')[0]
            kind='saved-sleep-root' if prefix=='supported-sleep-root' else prefix
        highest=max((f for _,f in entries),key=lambda f:f['target_frames'])
        findings.append(summary_editor.fact_html(f'<li><strong>{title}。</strong>'+''.join(details)+'</li>',
            kind.replace('_','-'),highest['target_frames'],highest['duration_ns']))
    for (category,topic),entries in measurements.items():
        by_mechanism=defaultdict(list)
        for op,f in entries:
            duration=(f'多 {f["duration_ns"]/1e6:.3f} ms' if f['duration_ns'] is not None
                      else '等待核实耗时')
            by_mechanism[f['title']].append(
                f'{escape(op["atom_scene_operation"])} {f["target_frames"]} 帧，{duration}')
        text='<br>'.join(
            f'<strong>{escape(name)}</strong>。{"。".join(values)}。' for name,values in by_mechanism.items())
        highest=max((f for _,f in entries),key=lambda f:f['target_frames'])
        findings.append(summary_editor.fact_html(
            f'<li><strong>{escape(category)}的对照差异</strong><br>{text}</li>',
            'measured-'+topic,highest['target_frames']))
    investigated=sum(bool(item['operation_findings']) for item in summaries)
    body=(summary_editor.section_html('version',findings) if findings else
          '<p>测试执行、采集覆盖和应用行为差异见操作小结。</p>' if behavior_only else
          '<p>已保存的操作结果中，缺少可确认的版本级根因或 CPU 差异。</p>')
    html=f'<section lang="zh-CN">{headline}{body}</section>'
    return dict(status='succeeded',schema=SCHEMA,transport='saved-operation-findings/1',
                generation_mode='deterministic_saved_operations',
                operation_rollup_policy=TWO_STEP_POLICY,operation_count=len(operations),
                investigated_operation_count=investigated,input_coverage='saved_operation_findings',html=html)


def _operation_frame_handoff(analysis, findings):
    from .summary_trace_intervals import version_frame_results
    frames=analysis.get('frame_comparisons') or []
    if findings:
        refs={ref for finding in findings for ref in finding['frame_refs']}
        frames=[frame for frame in frames if (frame.get('target_frame') or {}).get('observation_id') in refs]
    return version_frame_results(frames)


def _reuse_saved_rollup_parts(run,directory):
    """Reuse content-addressed receipts; the caller revalidates each binding."""
    import hashlib
    import shutil
    from .summary_llm import _json
    root=Path(run).resolve()/'operation-summaries'
    target=Path(directory).resolve()
    if os.name=='nt':
        root=Path('\\\\?\\'+str(root));target=Path('\\\\?\\'+str(target))
    target.mkdir(parents=True,exist_ok=True)
    for pattern in ('version-investigation-*/reduction/p-*.json','version-retry-*/version-investigation-*/reduction/p-*.json'):
        for source in root.glob(pattern):
            destination=target/source.name
            if source==destination:continue
            saved=json.loads(source.read_text('utf8'))
            if (source.name!='p-'+saved['identity'][:16]+'.json' or
                    saved['answer_sha256']!=hashlib.sha256(_json(saved['answer']).encode('utf8')).hexdigest()):
                raise ValueError('saved version rollup part changed: '+source.name)
            if destination.exists():
                if json.loads(destination.read_text('utf8'))!=saved:
                    raise ValueError('conflicting saved version rollup part: '+source.name)
            else:shutil.copyfile(source,destination)


def _large_saved_rollup(context,directory,packet,settings,cancelled):
    """Reuse the existing bounded map/reduce writer for large saved answers."""
    from . import summary_llm
    from .summary_llm import _json,render_saved_summary
    from .summary_statistics import evidence_label
    path=directory/'saved-codrax-results.jsonl';labels={};evidence={};count=0
    sources={item['source_id']:item for item in context.manifest.get('sources') or []}
    with path.open('w',encoding='utf8') as stream:
        header=dict(record_kind='header',input_coverage='saved_codrax_answers_and_auxiliary_statistics',
            has_baseline=packet['has_baseline'],overview=packet.get('version_overview'),
            operation_coverage=[dict(operation_id=op['operation_id'],operation=op.get('operation'),
                status=op.get('status'),statistics=op.get('auxiliary_statistics'),
                execution_coverage=op.get('execution_coverage'),
                operation_findings=op.get('operation_findings'),
                operation_behavior=op.get('operation_behavior'),
                frame_coverage=op.get('frame_coverage'),
                successful_frames=sum(f.get('status')=='succeeded' for f in op.get('frame_results') or []),
                unavailable_frames=sum(f.get('status')!='succeeded' for f in op.get('frame_results') or []))
                for op in packet['operation_summaries']])
        stream.write(_json(header)+'\n');count+=1
        for operation in packet['operation_summaries']:
            for frame in operation.get('frame_results') or []:
                check_cancelled(cancelled)
                target=frame.get('target_frame') or {};identity=target.get('observation_id')
                text=frame.get('answer_markdown')
                available=frame.get('status')=='succeeded' and isinstance(text,str) and bool(text.strip())
                shared=frame.get('status')=='succeeded' and bool(frame.get('shared_answer_from'))
                row=dict(record_kind='saved_codrax_answer' if available else 'saved_codrax_answer_reference' if shared else 'unavailable_frame_analysis',
                    operation=operation.get('operation'),comparison_id=frame.get('comparison_id'),
                    target_frame=target,baseline_frames=frame.get('baseline_frames'),
                    matching_review=frame.get('matching_review'),status=frame.get('status'),
                    answer_markdown=text if available else '',error=frame.get('error'))
                if frame.get('investigation_id'):
                    row.update(investigation_id=frame['investigation_id'],shared_answer_from=frame.get('shared_answer_from'),
                        investigation_target_ids=frame.get('investigation_target_ids') or [])
                if available or shared:
                    row.update({key:target[key] for key in ('observation_id','source_id','side','thread_id','start_ns','end_ns')})
                    source=sources.get(target['source_id']) or {}
                    scope=dict(target,frame_metrics=dict(vsync_id=target.get('vsync_id')),
                        trace_name=Path(source.get('path') or target['source_id']).name)
                    evidence[identity]=scope
                    labels[identity]=' / '.join(str((operation.get('operation') or {}).get(k) or '') for k in
                        ('app_name','test_scene_name','atom_scene_operation'))+' · '+evidence_label(scope)
                stream.write(_json(row)+'\n');count+=1
    derived=dict(analysis_task='version_investigation_summary',summary_from_operations_only=True,
        run_id=packet['run_id'],has_baseline=packet['has_baseline'],evidence_path=str(path),
        version_two_step=packet.get('version_two_step', False),
        input_sha256=digest(path),input_bytes=path.stat().st_size,input_record_count=count)
    _reuse_saved_rollup_parts(summary_directory(context),directory/'reduction')
    report=summary_llm.invoke_summary(settings,directory/'reduction',derived,REPORT_TIMEOUT_SECONDS,cancelled,
        task_name='saved Codrax version rollup')
    display=dict(report['display_answer'],presentation='compact/1',hide_priorities=True,
        has_baseline=packet['has_baseline'])
    import re
    pattern=re.compile('|'.join(re.escape(ref) for ref in sorted(labels,key=len,reverse=True))) if labels else None
    def human(text):return pattern.sub(lambda match:labels[match[0]],text) if pattern else text
    for key in ('summary','other_issues','limitations'):display[key]=human(display[key])
    display['highlights']=[human(text) for text in display['highlights']]
    for issue in display['issues']:
        issue['evidence_labels']=[labels[ref] for ref in issue['evidence_refs']]
        for key in ('title','detail','recommendation'):issue[key]=human(issue[key])
    projected=render_saved_summary(directory/'reduction',display,evidence,operation=False)
    return dict(report,**projected,display_answer=display,synthesis_status='complete',
        generation_mode='bounded_saved_codrax_rollup')


def reusable_version(summary, retry_version_input):
    """A previous warning can be revisited only for the requested, still active revision."""
    if summary.get('status')!='succeeded' or summary.get('synthesis_status','complete')!='complete':
        return False
    editor=(summary.get('editor_receipt') or {}).get('status')
    if editor=='deterministic_fallback':
        return False
    return not (retry_version_input and editor=='published_with_warning'
                and retry_version_input==(summary.get('finding_ir') or {}).get('input_id'))


def reviewed_version(summary,composition):
    """Publish a verified graph decision and the receipts reviewed by the main agent."""
    warning=composition.get('validation_warning')
    receipt=(dict(status='published_with_warning',validation_warning=warning)
             if warning else dict(status='langchain_verified'))
    summary=dict(summary,html=composition['html'],
                 generation_mode='langchain_operations_with_warning' if warning else 'langchain_verified_operations',
                 editor_receipt=receipt,finding_ir=composition['finding_ir'])
    if composition.get('version_agent'):
        summary.update(version_agent=composition['version_agent'],transport='langgraph-version-review/1')
        if composition['version_agent'].get('audit',{}).get('excluded_issues'):
            summary['synthesis_status']='partial'
    return summary


def saved_operation_rollup(result,error):
    """Publish saved operation conclusions when cross-operation synthesis fails.

    This is an explicitly partial index, never a substitute causal investigation.
    Native counts and the existing per-operation report remain untouched.
    """
    from html import escape
    rows=(result['overview'].get('operation_comparison') or {}).get('rows') or []
    sections=[];coverage=[]
    for row in rows:
        analysis=row.get('agent_analysis') or {}
        findings=_saved_findings(row)
        if not analysis and not findings:continue
        label=' / '.join(str(row.get(key) or '') for key in ('app_name','test_scene_name','atom_scene_operation'))
        text=(analysis.get('synthesis') or {}).get('summary') or analysis.get('summary') or analysis.get('conclusion')
        if analysis.get('summary_architecture')=='langchain-framewise-codrax/1':text=analysis.get('conclusion')
        usable=analysis.get('status')=='succeeded' and analysis.get('synthesis_status')!='unavailable' and bool(text)
        coverage.append(dict(operation=label,status='available' if usable or findings else 'unavailable',
            synthesis_status=analysis.get('synthesis_status','complete') if usable else 'unavailable'))
        if findings:
            detail='<ul>'+''.join('<li>'+escape(item['title'])+
                (f'，已解释 {item["verified_delta"]} 帧' if item['verified_delta'] else
                 f'，涉及目标 {item["target_frames"]} 帧')+'</li>' for item in findings)+'</ul>'
        else:
            detail='<p>'+escape(str(text) if usable else '操作调查结果暂不可用。')+'</p>'
        sections.append('<li><strong>'+escape(label)+'</strong>'+detail+'</li>')
    available=sum(item['status']=='available' for item in coverage)
    if not available:
        return dict(status='failed',schema=SCHEMA,error='version_summary_investigation_failed',
            synthesis_status='unavailable',operation_coverage=coverage,error_type=type(error).__name__)
    return dict(status='succeeded',schema=SCHEMA,synthesis_status='partial',
        generation_mode='saved_operation_rollup',input_coverage='available_saved_operation_summaries',
        operation_coverage=coverage,available_operations=available,unavailable_operations=len(coverage)-available,
        error_type=type(error).__name__,html='<section><h3>版本总结（部分结果）</h3><ul>'+''.join(sections)+'</ul></section>')

def _group_side_text(label, side):
    parts=[f'{label} {side["frames"]} 帧',f'{side["sources"]} 份 Trace',
           f'{side["operations"]} 项操作']
    if side['executions'] is not None:
        parts.append(f'{side["executions"]} 次执行')
    else:
        parts.append('执行次数未知')
    if side['measured_frames']:
        parts.append(f'影响时长中位数 {side["median_impact_ns"]/1e6:.2f} ms，'
                     f'P95 {side["p95_impact_ns"]/1e6:.2f} ms，峰值 {side["peak_impact_ns"]/1e6:.2f} ms'
                     f'（有量测 {side["measured_frames"]}/{side["frames"]} 帧）')
    elif side['frames']:
        parts.append('影响时长缺测')
    return '，'.join(parts)


def publish_problem_groups(summary, directory, rows, index, *, single=False):
    """Publish the native inventory independently of the writer's choice of findings."""
    from collections import defaultdict
    from html import escape
    from .finding_evidence import operation_key, resolve_source
    groups=directory['groups']
    order=sorted(groups,key=lambda k:(-groups[k]['operations'],-sum(groups[k]['observations']),k))
    summary['problem_groups']=dict(directory_id=directory['id'],group_ids=order,
                                   assigned=directory['assigned'],unassigned=directory['unassigned'])
    if statistics_id:=directory.get('statistics_id'):
        summary['problem_groups']['statistics_id']=statistics_id
    if (ir:=summary.get('finding_ir')) and ir.get('problem_directory_id') != directory['id']:
        from .frame_problem_index import observation_group_bindings
        operations={operation_key(r):r for r in rows}
        cited=((ref,row,resolve_source(row,source)) for ref,source in ir['bindings'].items()
               if (row:=operations.get(source['operation_id'])) is not None)
        ir['observation_groups']=observation_group_bindings(directory,index,cited)
        ir['problem_directory_id']=directory['id']
    if not order:
        return
    links=defaultdict(list)
    shown=set(order[:10])
    for i,row in enumerate(rows):
        op=directory['operations'].get(operation_key(row),{})
        for key in shown.intersection(op.get('memberships',{})):
            if len(links[key])<3:
                links[key].append(_operation_link(row,i))
    items=[]
    for key in order[:10]:
        group=groups[key]
        target,baseline=group['observations']
        level='调用路径' if group['revision']=='frame-call-path/1' else '机制'
        name=group.get('label') or group['mechanism']
        counts=f'本版 {target} 条' if single else f'目标 {target} 条，基线 {baseline} 条'
        statistics=directory.get('statistics',{}).get(key)
        detail=''
        if statistics:
            detail='<br>'+_group_side_text('本版' if single else '目标',statistics['target'])
            if not single:
                detail+='<br>'+_group_side_text('基线',statistics['baseline'])
        examples='、'.join(links[key])
        items.append(f'<li data-problem-group="{escape(key)}">{level} · {escape(name)}'
                     f'（{escape(group["environment"])}）{counts}，涉及 {group["operations"]} 项操作'
                     +('，如 '+examples if examples else '')+'。'+detail+'</li>')
    limit='（前 10 组）' if len(order)>10 else ''
    summary['html']=summary.get('html','')+('<details class="version-problem-groups"><summary>帧问题分组 · '
        f'{len(order)} 组{limit}</summary><p>已归组 {directory["assigned"]} 条观察，'
        f'未归组 {directory["unassigned"]} 条</p><ol>'+''.join(items)+'</ol></details>')


def add_investigation(context,result,facts,settings,*,cancelled=lambda:False,scans=None,investigations=None,
                      allow_trace_supplement=True,retry_version_input=None):
    """Keep completed operation summaries when version preparation/publication fails."""
    if not _version_scope(context.manifest):return result
    try:
        updated=_add_investigation(context,result,facts,settings,cancelled=cancelled,scans=scans,investigations=investigations,
                                   allow_trace_supplement=allow_trace_supplement,retry_version_input=retry_version_input)
    except native_unit.NativeUnitCancelled:raise
    except Exception as error:
        check_cancelled(cancelled)
        LOG.exception('stage=version_investigation status=failed phase=prepare_or_publish')
        updated=dict(result,overview=dict(result['overview'],agent_version_summary=saved_operation_rollup(result,error)))
    overview=updated['overview']
    if (directory:=overview.get('version_problem_groups')) and updated is not result:
        publish_problem_groups(overview['agent_version_summary'],directory,
                               (overview.get('operation_comparison') or {}).get('rows',()),updated['frame_problem_index'])
    return updated


def _add_investigation(context,result,facts,settings,*,cancelled=lambda:False,scans=None,investigations=None,
                       allow_trace_supplement=True,retry_version_input=None):
    """Synthesize across all saved operations, not only displayed TOP3 issues."""
    from . import summary_agent
    from .summary_investigation_json import rank_investigations, refresh_investigation_html
    check_cancelled(cancelled)
    path,count=facts
    overview=result['overview']
    operation_rows=(overview.get('operation_comparison') or {}).get('rows') or []
    operations={stable_id('operation',(row['app_name'],row['test_scene_name'],row['atom_scene_operation'])):row
                for row in operation_rows}
    has_baseline=(result.get('report_layout') or {}).get('has_baseline') is not False
    two_step=_two_step_enabled(result)
    unified = two_step or (has_baseline and context.manifest.get('config',{}).get('summary_architecture')
                           == 'langchain-framewise-codrax/1')
    operation_summary_policy=None
    if unified and not allow_trace_supplement:
        from .operation_summary import POLICY
        operation_summary_policy=POLICY
    account=None
    if two_step:
        from .version_comparison_scope import account as account_scope
        input_digest=hashlib.sha256()
        account,_=account_scope(path,context.manifest,operations,overview.get('version_comparison') or {},
                                lambda:check_cancelled(cancelled),input_digest=input_digest)
        checksum=input_digest.hexdigest()
        overview=dict(overview,version_execution_account=account)
        result=dict(result,overview=overview)
    else:
        checksum=digest(path)
    behavior_by_operation={}
    for observation in (account or {}).get('operation_behavior', ()):
        if observation['behavior_difference']:
            behavior_by_operation.setdefault(observation['operation_id'],[]).append(observation)
    summaries=[]
    for identity,row in operations.items():
        analysis=row.get('agent_analysis') or {}
        findings=_saved_findings(row) if unified else []
        behavior=behavior_by_operation.get(identity,[])
        revision = (row.get('operation_evidence') or {}).get('operation_summary') or {}
        if not analysis and not findings and not behavior and not revision.get('finding_ir',{}).get('items'):
            continue
        frames=analysis.get('frame_comparisons') or ()
        roots=rank_investigations(frames,compare=False) if unified else []
        summaries.append(dict(operation_id=identity,operation={key:row.get(key) for key in
            ('app_name','test_scene_name','atom_scene_operation','target_count','baseline_count','frame_count_delta')},
            status='succeeded' if findings else analysis.get('status','not_selected'),
            synthesis=analysis.get('synthesis'),auxiliary_statistics=analysis.get('retained_statistics') or [],
            execution_coverage=analysis.get('comparison_coverage') or {},
            **(dict(operation_findings=findings, operation_behavior=behavior,
                    frame_coverage=dict(total=len(frames),succeeded=sum(frame.get('status')=='succeeded' for frame in frames),
                                        delivery='supporting_examples' if findings else 'all_saved_results')) if unified else {}),
            frame_results=_operation_frame_handoff(analysis,findings),
            **({'codrax_ranked_comparisons': ranked} if (
                ranked := (row.get('operation_evidence') or {}).get('codrax_ranked_comparisons')) else {}),
            **({'codrax_ranked_roots': roots} if roots else {}),
            codrax_investigations=analysis.get('codrax_investigations') or []))
    summary_only=(context.manifest.get('config',{}).get('summary_architecture')=='langchain-framewise-codrax/1' or
        any((row.get('agent_analysis') or {}).get('summary_architecture')=='langchain-framewise-codrax/1' for row in operation_rows))
    focus_inputs=[(ev['focus_questions'],ev['focus_facts']) for row in operation_rows
                  if (ev:=row.get('operation_evidence') or {}).get('focus_facts')]
    if summary_only and not summaries and not focus_inputs:
        from html import escape
        counts=overview.get('version_comparison') or {}
        labels=[('目标丢帧','target_frame_count')]
        if (result.get('report_layout') or {}).get('has_baseline') is not False:
            labels.extend([('基线丢帧','baseline_frame_count'),('原始差值','frame_count_delta')])
        text='；'.join(label+' '+str(counts.get(key,'未提供')) for label,key in labels)
        summary=dict(status='succeeded',schema=SCHEMA,transport='saved-operation-statistics/1',
            generation_mode='no_operation_investigations',input_coverage='saved_operation_statistics_only',
            operation_count=len(operation_rows),investigated_operation_count=0,
            html='<section><h3>丢帧统计</h3><p>'+escape(text)+'</p></section>')
        return dict(result,overview=dict(overview,agent_version_summary=summary))
    comparison={key:value for key,value in (overview.get('operation_comparison') or {}).items() if key!='rows'}
    global_overview=dict(version_comparison=overview.get('version_comparison'),operation_comparison=comparison)
    if directory_groups:=overview.get('version_problem_groups'):
        global_overview['problem_directory_id']=directory_groups['id']
        if statistics_id:=directory_groups.get('statistics_id'):
            global_overview['problem_statistics_id']=statistics_id
    if account is not None:
        global_overview['execution_account']={key:value for key,value in account.items()
                                            if key not in ('details','operation_behavior')}
    if investigations is not None and has_baseline:
        counts=investigations.execution_coverage()
        counts={k:v for k,v in counts.items() if k!='executions'}
        expected=global_overview.get('version_comparison') or {}
        counts['report_totals_match']=(counts['totals']['target_frames']==expected.get('target_frame_count') and
            counts['totals']['baseline_frames']==expected.get('baseline_frame_count'))
        global_overview['execution_coverage_comparison']=counts
    revisions=[(row.get('operation_evidence') or {}).get('operation_summary') or {} for row in operation_rows]
    identity=stable_id('version-investigation',dict(schema=summary_agent.SCHEMA,input_sha256=checksum,
        operations=summaries,overview=global_overview,has_baseline=has_baseline,
        model=model_identity(settings) if settings else None,policy=summary_agent.policy_identity(version=True),
        **(dict(saved_projection=(TWO_STEP_POLICY,summary_editor.POLICY)) if unified else {}),
        **(dict(operation_summary_policy=operation_summary_policy,version_evidence_validation='paged-finding-review/23',
                operation_revisions=[stable_id('revision',revision) for revision in revisions])
           if operation_summary_policy else {}),
        **(dict(operation_story_review=1) if any(r.get('operation_story') for r in revisions) else {}),
        **(dict(focus=focus_inputs) if focus_inputs else {}),
        **(dict(rollup_guide_sha256=digest(Path(__file__).with_name('guides')/'version-operation-summary.md')) if summary_only else {}),
        **(dict(version_guides=_version_guides()) if two_step else {}),
        investigation=investigations.identity() if investigations is not None else None))
    directory=path.parent/identity;directory.mkdir(parents=True,exist_ok=True)
    marker=directory/'completed.json';frozen=directory/'input.jsonl'
    if frozen.exists() and digest(frozen)!=checksum:raise ValueError('version frozen summary facts changed')
    os.replace(str(path),str(frozen))
    if marker.is_file():
        saved=json.loads(marker.read_text('utf-8'))
        if saved['identity']!=identity:raise ValueError('version summary identity changed')
        report=saved.get('report')
        if report and any(digest(report[key+'_path'])!=report[key+'_sha256'] for key in ('html','markdown')):
            raise ValueError('version saved report changed')
        if reusable_version(saved['summary'],retry_version_input):
            return dict(result,overview=dict(overview,agent_version_summary=saved['summary']))
    packet=dict(schema=summary_agent.SCHEMA,analysis_task='version_investigation_summary',run_id=context.manifest['run_id'],
        evidence_path=str(frozen),input_sha256=checksum,input_bytes=frozen.stat().st_size,input_record_count=count,
        has_baseline=has_baseline,
        version_overview=global_overview,operation_summaries=summaries,summary_from_operations_only=summary_only,
        version_two_step=two_step)
    report=None;error=None
    try:
        if unified:
            atomic_json(directory/'request.json',packet,ensure_ascii=False)
            html=''
            summary=dict(status='succeeded',schema=SCHEMA,operation_rollup_policy=TWO_STEP_POLICY,
                         operation_count=len(operation_rows),investigated_operation_count=len(summaries),
                         input_coverage='saved_operation_findings',transport='saved-operation-findings/1')
            if operation_summary_policy:
                from .operation_summary import synthesize_version
                composition=synthesize_version(operation_rows,settings,lambda:check_cancelled(cancelled),
                                                account=account,summaries=summaries,problem_groups=directory_groups,
                                                problem_index=result.get('frame_problem_index'))
                html=composition['html']
                error=composition.get('error')
                if 'delivery' in composition:
                    summary['version_input_coverage']=composition['delivery']
            if not html:
                summary.update(_deterministic_version_summary(account or {},operation_rows,summaries))
            if html:
                summary=reviewed_version(summary,composition)
            elif operation_summary_policy and summary_only:
                citations=[]
                saved_html=published_operation_findings_html(operation_rows,{},citations=citations)
                if saved_html:
                    summary.update(html=saved_html,generation_mode='deterministic_published_operation_findings',
                                   operation_citations=citations)
                elif not any(item['operation_findings'] for item in summaries):
                    if points := _saved_slow_points(operation_rows, citations):
                        summary.update(html=points,operation_citations=citations)
                summary['html']=(_saved_findings_preview(account,operation_rows,citations)+
                                 '<details class="version-scope"><summary>查看已保存的操作证据（未作版本归纳）</summary>'+
                                 summary['html']+'</details>')
                summary['editor_receipt']=dict(status='deterministic_fallback' if error else 'deterministic')
                summary['synthesis_reason']=composition['reason']
                if error:
                    summary['synthesis_status']='partial'
            else:
                summary['html'],summary['editor_receipt']=summary_editor.edit(
                    settings,summary['html'],lambda:check_cancelled(cancelled))
                if summary['editor_receipt']['status']=='langchain_verified':
                    summary['generation_mode']='langchain_verified_operations'
                batches=[(' / '.join(item['operation'][key] for key in
                           ('app_name','test_scene_name','atom_scene_operation'))+'：', ranked)
                         for item in summaries if (ranked := (item.get('codrax_ranked_comparisons') or []) +
                             (item.get('codrax_ranked_roots') or []))]
                summary=refresh_investigation_html(summary,'html',batches,settings,lambda:check_cancelled(cancelled),
                                                   compare=True,section='version')
            if operation_summary_policy and summary_only:
                summary['html']=_version_result_html(summary['html'],account,overview.get('version_comparison') or {},operation_rows)
                summary=with_investigation_coverage(summary,operation_rows,lambda:check_cancelled(cancelled))
            with context.publication_guard():
                check_cancelled(cancelled)
                atomic_json(marker,dict(identity=identity,summary=summary,report=None,error=error),ensure_ascii=False)
            return dict(result,overview=dict(overview,agent_version_summary=summary))
        if summary_only and len(summary_agent._json(summaries).encode('utf8'))>summary_agent.TOOL_BYTES:
            (directory/'reduction').mkdir(exist_ok=True)
            atomic_json(directory/'request.json',packet,ensure_ascii=False)
            report=_large_saved_rollup(context,directory,packet,settings,cancelled)
        else:
            report=summary_agent.invoke_summary(settings,directory,packet,REPORT_TIMEOUT_SECONDS,cancelled,
                task_name='version investigation',scans=scans if allow_trace_supplement else None,
                **({'investigations':investigations} if investigations is not None else {}))
        summary=dict(status='succeeded',schema=summary_agent.SCHEMA,transport=report['transport'],
            html=Path(report['html_path']).read_bytes().decode('utf-8'),synthesis=report['answer'],agent_status=report.get('agent_status'),
            generation_mode=report.get('generation_mode'),comparison_scope=report.get('comparison_scope'),
            input_coverage='saved_operation_statistics_and_codrax_results' if summary_only else 'all_saved_frame_records',operation_count=len(operation_rows),
            investigated_operation_count=len(summaries),
            codrax_investigations=report.get('codrax_investigations') or [])
        if summary_only:
            summary['operation_rollup_policy']=TWO_STEP_POLICY if two_step else summary_agent.OPERATION_ROLLUP_POLICY
        if report.get('version_trace_facts'):
            summary['trace_facts']=report['version_trace_facts']
        if report.get('synthesis_status','complete')!='complete':
            summary['synthesis_status']=report['synthesis_status']
        if report.get('synthesis_status')=='unavailable':
            summary=saved_operation_rollup(result,RuntimeError('version investigation unavailable'))
    except native_unit.NativeUnitCancelled:raise
    except Exception as exc:
        check_cancelled(cancelled);error=dict(type=type(exc).__name__,message=str(exc))
        LOG.warning('version investigation failed: %s',exc)
        summary=saved_operation_rollup(result,exc)
    with context.publication_guard():
        check_cancelled(cancelled)
        atomic_json(marker,dict(identity=identity,summary=summary,report=report,error=error),ensure_ascii=False)
    return dict(result,overview=dict(overview,agent_version_summary=summary))


def _header_context(header):
    """Fixed metadata for the saved request receipt, without large issue lists."""
    comparison=(header.get('overview') or {}).get('version_comparison') or {}
    return dict({key:header[key] for key in ('analysis_kind','analysis_status','input_coverage')},
        version_comparison={key:comparison[key] for key in ('target_frame_count','baseline_frame_count',
            'frame_count_delta','frame_count_delta_ratio','count_comparison_available') if key in comparison})


def _summary_causes(causes):
    """Keep saved root identity and impact equally for either report side."""
    from ..analysis.result_formatting import saved_io_objects
    result=[]
    for cause in causes:
        value={key:cause[key] for key in ('root_cause','root_cause_id','rank','status','evidence',
            'impact_duration_ns','impact_duration_ms','scheduler_state','impact_admission','impact_kind',
            'causal_qualifier','impact_caliber','code_guidance','function','primary_function','resource_name',
            'thread_name','priority','causal_claim','target_contribution_ns','baseline_contribution_ns',
            'contribution_delta_ns','thread_id','thread_role','root_cause_thread_id','root_cause_scope',
            'measurement_basis','impact_is_additive','investigation_parent','original_root_cause_id',
            'original_root_cause_ids','source','lock_kind','lock_group','application',
            'application_environment') if key in cause}
        measured=cause.get('state_hypothesis') or {}
        if isinstance(measured,dict):
            scope={key:measured[key] for key in ('source_id','thread_id','thread_role','root_cause_scope',
                'start_ns','end_ns','state','unknown_ns','measurement_basis') if key in measured}
            if scope:value['measurement_scope']=scope
        # Older single-thread reports keep the admitted marker only on the hypothesis.
        # Preserve the saved root identity. Use this name solely to query both exact windows.
        if (cause.get('root_cause_id')=='function_load' and cause.get('impact_admission')=='admitted'
                and isinstance(measured,dict) and measured.get('status')=='supported'
                and measured.get('root_cause_id')=='function_load' and measured.get('function')
                and measured['function']==(measured.get('function_detail') or {}).get('name')):
            value['probe_function']=measured['function']
        function=cause.get('function') or cause.get('primary_function') or (cause.get('function_detail') or {}).get('name')
        if function:value['function']=function
        # A single-thread frame may have no joint frame_analysis.candidate_audit.
        # Retain the native measurement without copying per-call or sibling trees.
        if cause.get('root_cause_id')=='function_load' and (detail:=cause.get('function_detail')):
            value['function_detail']={key:detail[key] for key in ('name','function_key','exclusive_running_ns',
                'equivalent_exclusive_running_ns','uncovered_exclusive_running_ns','equivalent_exclusive_running_delta_ns',
                'baseline_equivalent_exclusive_running_ns','baseline_uncovered_exclusive_running_ns',
                'inclusive_wall_ns','calls','measured_call_path') if key in detail}
            if 'impact_threshold_ns' in cause:value['impact_threshold_ns']=cause['impact_threshold_ns']
        if owners:=cause.get('lock_owners'):
            chain={(item['thread_id'],item.get('owner_source')):item['root_cause']
                   for item in cause.get('blocking_chain',()) if (item.get('root_cause') or {}).get('status')=='supported'}
            value['lock_peers']=[]
            for owner in owners:
                if not owner.get('thread_id'):
                    continue
                peer={k:owner[k] for k in ('thread_id','thread_name','owner_source','owner_tid_raw') if k in owner}
                root=chain.get((owner['thread_id'],owner.get('owner_source')))
                if root and (title:=(root.get('root_cause_display') or {}).get('title')):
                    peer['activity']=title
                    if root.get('mechanism')=='cpu_scheduling_delay':
                        ready=(root.get('priority_detail') or {}).get('runnable_observations') or {}
                        if ready.get('measured_runnable_ns'):
                            peer['runnable_ns']=ready['measured_runnable_ns']
                value['lock_peers'].append(peer)
        sleep=cause.get('sleep_detail') or {}
        root=sleep.get('root_cause') or {}
        if (cause.get('status')=='supported' and sleep.get('status')=='supported'
                and root.get('status')=='supported'):
            local=root.get('local_root_cause') or root
            subject=sleep.get('blocked_subject') or {}
            value['saved_sleep_dependency']=dict(blocker_tid=sleep.get('blocker_thread_id'),
                blocker_name=sleep.get('blocker_thread_name'),segments=sleep.get('sleep_segment_count'),
                observed_wait_ns=sleep.get('observed_dependency_contribution_ns'),
                waiting_thread_id=subject.get('thread_id'),source_id=subject.get('source_id'),
                waiting_site=subject.get('name') or sleep.get('blocked_function'),
                intervals=[(span['start_ns'],span['end_ns']) for span in subject.get('wait_scope_refs', ())],
                function=root.get('function'),function_ns=(root.get('function_detail') or {}).get('exclusive_running_ns'),
                runnable_ns=(local.get('priority_detail') or {}).get('runnable_observations',{}).get('measured_runnable_ns'),
                mechanism=local.get('mechanism'))
        if (cause.get('root_cause_id')=='sleep_dependency' and cause.get('status')=='supported'
                and root.get('status')=='supported' and sleep.get('sleep_segment_count')==1):
            priority=root.get('priority_relation') or {}
            local=root.get('local_root_cause') or root
            value['saved_sleep_root']=dict(blocker_tid=sleep.get('blocker_thread_id'),
                blocker_name=sleep.get('blocker_thread_name'),
                observed_wait_ns=sleep.get('observed_dependency_contribution_ns'),
                impact_ns=sleep.get('contribution_ns'),title=cause['root_cause'],
                waiting_priority=priority.get('waiting_priority'),blocker_priority=priority.get('blocker_priority'),
                intervals=value.get('saved_sleep_dependency',{}).get('intervals',[]),
                runnable_ns=(local.get('priority_detail') or {}).get('runnable_observations',{}).get('measured_runnable_ns'))
        if cause.get('root_cause_id')=='io_blocking':
            objects=saved_io_objects(cause)
            if objects:
                value['io_objects']=[{key:obj[key] for key in (
                    'file','file_identity_kind','count','impact_duration_ns','impact_ns','estimated')
                    if key in obj} for obj in objects]
        value['root_cause_ref']=cause_ref(value);value['root_group_ref']=root_group_ref(value)
        waits=[]
        for i, entry in enumerate(cause.get('native_investigation_evidence') or ()):
            for j, observation in enumerate([entry, *(entry.get('merged_explanations') or ())]):
                detail = observation.get('investigation_detail') or {}
                if observation.get('root_cause_id') == 'bufferqueue_wait' and type(detail.get('wait_ns')) is int:
                    wait = dict(wait_ns=detail['wait_ns'], thread_id=detail.get('thread_id'),
                        accounting=detail.get('accounting'), status=detail.get('status'),
                        evidence_ref=f"{value['root_cause_ref']}#native_investigation_evidence/{i}/observation/{j}")
                    if detail.get('wait_intervals_ns'):
                        wait['wait_intervals_ns'] = detail['wait_intervals_ns']
                    if linked := detail.get('linked_producer_waits'):
                        path = f"{value['root_cause_ref']}#native_investigation_evidence/{i}"
                        if j:
                            path += f'/merged_explanations/{j - 1}'
                        wait['linked_producer_waits'] = [
                            dict(candidate, evidence_ref=f'{path}/investigation_detail/linked_producer_waits/{k}')
                            for k, candidate in enumerate(linked)]
                    waits.append(wait)
        if waits:
            value['buffer_wait_observations']=waits
        if type(cause.get('presented_buffer_count')) is int:
            value['presentation_observation']={key:cause[key] for key in ('presented_buffer_count',
                'fence_linked_frame_count','max_presentation_gap_ns','presentation_claim','queue_id',
                'first_presented_ns','last_presented_ns') if key in cause}
        result.append(value)
    return result


def _frame(row):
    from .operation_count_projection import operation_key
    page=row.get('frame_card') or {};frame=page.get('target') or {}
    app,case,operation=operation_key(row)
    value={key:row[key] for key in ('observation_id','source_id','side','thread_id','start_ns','end_ns','metric_kind','count') if key in row}
    value.update(record_kind='frame',application=app,test_case=case,trace_name=frame.get('trace_name') or row.get('trace_id'),
        operation=operation,comparison=page.get('baseline_match'),
        frame_metrics={key:frame[key] for key in ('vsync_id','frame_duration_ms','scheduler_states','metrics','function_name',
            'scheduler_accounting','scheduler_threads','main_states_ns','main_unknown_ns','special_frame_tags') if key in frame},
        optimization_proposals=frame.get('optimization_proposals') or [],
        conclusions=_summary_causes(frame.get('analysis_results') or []),
        agent_investigation=frame.get('agent_investigation'),agent_candidates=frame.get('llm_candidates') or [])
    value['scope']={key:value for key,value in (row.get('scope') or {}).items() if key in (
        'test_case_execution_id','operation_index','operation_type','operation_start_us','operation_end_us',
        'page_name','platform','application_environment','frame_type','frame_types','frame_window_status',
        'detector','analysis_window_basis','analysis_start_ns','analysis_end_ns','analysis_end_basis','do_frame_start_ns',
        'do_frame_end_ns','on_vsync_start_ns','previous_do_frame_end_ns','frame_window_reason',
        'marker_start_ns','marker_end_ns','declared_jank_frames','jank_frame_period_ms',
        'receive_vsync_start_ns','receive_vsync_end_ns','vsync_id')}
    for key in ('operation_alignment','baseline_operation_alignment','preanalysis_candidates'):
        if key in page:value[key]=page[key]
        elif key in row:value[key]=row[key]
    value['summary_context']=frame.get('summary_context') or dict(status='unavailable',input_coverage='unknown')
    # Reuse saved paired causes, never observational delta summaries, without
    # transporting large investigation/Trace trees.
    cause_keys=('root_cause','root_cause_id','rank','status','evidence','impact_duration_ns','function',
        'scheduler_state','impact_admission','causal_claim','target_contribution_ns',
        'baseline_contribution_ns','contribution_delta_ns','code_guidance')
    baseline=page.get('baseline')
    if baseline:
        value['baseline']={key:baseline[key] for key in ('vsync_id','trace_name','frame_status','frame_duration_ms',
            'function_name','scheduler_states','scheduler_accounting','scheduler_threads','main_states_ns','main_unknown_ns','special_frame_tags',
            'observation_id','source_id','thread_id','start_ns','end_ns','count') if key in baseline}
        value['baseline']['summary_context']=baseline.get('summary_context') or dict(status='unavailable',input_coverage='unknown')
        if baseline.get('scope'):value['baseline']['scope']=baseline['scope']
        # Normal matched baselines can carry their platform only on the card.
        if baseline.get('platform') and not (baseline.get('scope') or {}).get('platform'):
            value['baseline']['platform']=baseline['platform']
        value['baseline']['analysis_results']=_summary_causes(baseline.get('analysis_results') or [])
    for role, source, output in (('target', frame, value['frame_metrics']), ('baseline', baseline or {}, value.get('baseline', {}))):
        if role == 'target' and row.get('side') == 'target' and source.get('root_cause'):
            output['root_cause'] = source['root_cause']
        local = source.get('frame_local_observation') or {}
        if (role == 'target' and row.get('side') == 'target' and local.get('domain') == 'frame_local_absolute'
                and local.get('root_cause_id') == 'unknown_cpu_execution'):
            output['frame_local_observation'] = {key:local[key] for key in
                ('root_cause', 'root_cause_id', 'domain', 'causal_claim', 'evidence')}
        info = source.get('frame_information') or {}
        attribution = source.get('frame_attribution') or info.get('frame_attribution') or {}
        if attribution:
            output['frame_attribution'] = {key:attribution[key] for key in
                ('schema','revision','platform','domain','window_basis','duration_us',
                 'totals_us','breakdown_us','display_titles','trace_truncation') if key in attribution}
            if role=='target' and row.get('side')=='baseline' and not attribution.get('trace_truncation'):
                heads=page.get('ledger_heads') or {}
                if 'qualified_keys' in heads:
                    output['qualified_keys']=heads['qualified_keys']
            if role == 'target' and attribution.get('trace_truncation'):
                head = (page.get('ledger_heads') or {}).get('single')
                if head:
                    output['single_head'] = head
        difference = source.get('frame_attribution_difference') or info.get('frame_attribution_difference')
        if difference and difference.get('status') == 'trace_truncated':
            output['frame_attribution_difference'] = difference
        elif role == 'target' and row.get('side') == 'target' and difference:
            delta = output['frame_attribution_difference'] = {key:difference[key] for key in
                ('schema','revision','status','basis','duration_us','target_duration_us','baseline_duration_us',
                 'target_observation_id','baseline_observation_id','window_basis_changed','comparable_compute',
                 'rolled_up','totals_us','breakdown_us') if key in difference}
            # Examples explain the signed ledger. They are never added to its totals.
            from .blocking_evidence import blocking_evidence
            peer = baseline or {}
            prior = peer.get('frame_attribution') or (peer.get('frame_information') or {}).get('frame_attribution') or {}
            if waits := blocking_evidence(attribution, difference, prior):
                delta['blocking_evidence'] = waits
            new = difference.get('status') == 'new_frame'
            detail = attribution if new else difference
            from .operation_behavior_report import issue_deltas, issue_operands
            delta['issue_deltas'] = issue_deltas(detail, new)
            delta['issue_operands'] = issue_operands(attribution, {} if new else prior, difference)
            if 'difference_keys' in (page.get('ledger_heads') or {}):
                visible=page['ledger_heads']['difference_keys']
                for operand in delta['issue_operands']:
                    operand['displayed']=operand['key'] in visible
            for key, amount, fields in (
                ('functions' if new else 'function_changes', 'load_us' if new else 'delta_us',
                 ('name','display_title','stage','calls','target_calls','baseline_calls','count_delta_us','mean_delta_us','clipped')),
                ('lock_groups' if new else 'lock_changes', 'duration_us' if new else 'delta_us', ('title','lock_group')),
                ('wait_rows', 'impact_us', ('waiter','thread_name','thread_id','part'))):
                rows = detail.get(key, ())
                if key == 'wait_rows':
                    rows = [dict(r, group=group) for group, group_rows in detail.get(key, {}).items() for r in group_rows]
                positive = sorted((r for r in rows if not r.get('frame_entry') and r.get(amount, 0) > 0),
                                  key=lambda r: -r[amount])
                if positive:
                    keep = ('group','role','target_us','baseline_us',amount,*fields)
                    delta[key] = [{k:r[k] for k in keep if k in r} for r in positive[:5]]
        if measured := (row.get('workbench_main_states') or {}).get(role):
            output.update(measured)
        if analysis := source.get('frame_analysis'):
            compact = {key: analysis[key] for key in ('start_ns', 'end_ns', 'work_states_ns',
                'unknown_ns', 'impact_threshold_ns', 'work_coverage', 'supply') if key in analysis}
            from .frame_card_records import SUMMARY_CANDIDATE_FIELDS, FUNCTION_MEASUREMENTS
            compact['candidate_audit'] = []
            for candidate in analysis.get('candidate_audit', []):
                item = {key: candidate[key] for key in SUMMARY_CANDIDATE_FIELDS if key in candidate}
                if detail := candidate.get('function_detail'):
                    item['function_detail'] = {key: detail[key] for key in FUNCTION_MEASUREMENTS if key in detail}
                compact['candidate_audit'].append(item)
            output['frame_analysis'] = compact
        if presentation := source.get('presentation_validation'):
            output['presentation_validation'] = {key: presentation[key] for key in ('status', 'reason') if key in presentation}
    if row.get('side')=='target' and 'single_keys' in (page.get('ledger_heads') or {}):
        from .summary_statistics import displayed_root
        for cause in value['conclusions']:
            cause['displayed']=displayed_root(cause,page['ledger_heads']['single_keys'])
    from .report_conclusions import admitted_differences
    value['difference_results']=[{key:c[key] for key in cause_keys if key in c}
        for c in admitted_differences(page)]
    investigation=page.get('difference_investigation')
    attr=(investigation or {}).get('attribution')
    if attr:
        # Summaries need the signed main clock and the selected phase, not parallel
        # totals or the full per-thread trace coordinates from the report.
        investigation=dict(status=investigation['status'],state_deltas_ns=attr['main_state_deltas_ns'],
            attribution={k:v for k,v in attr.items() if k!='phases'})
    value['difference_investigation']=investigation
    return value


def _version_scope(manifest):
    """Version synthesis requires business scope, not an implementation choice."""
    config=manifest.get('config',{})
    return (config.get('report_summary_scope')=='version' or
        (config.get('prepared_local_tools') or {}).get('source_kind')=='version' or any(
        source.get('acquisition_ref') or source.get('acquired_ref') for source in manifest.get('sources',[])))


def _eligible(manifest,result):
    if result.get('kind')=='startup':return False
    if result.get('kind')=='fence-gap':return True
    if not result.get('frame_card_schema'):return False
    config=manifest.get('config',{})
    if config.get('summary_architecture')=='langchain-framewise-codrax/1' and (result.get('overview',{}).get('operation_comparison') or {}).get('status')=='available':return True
    return _version_scope(manifest)


def _window(row):
    window=row.get('window') or {}
    return dict(record_kind='window',window_id=row.get('window_id'),
        source_id=row.get('window_source_id') or (row.get('raw_trace_window') or {}).get('source_id'),
        window={key:window[key] for key in ('row','application_name','app_name','platform','test_case_name','pid','start_ms','end_ms') if key in window},
        status=row.get('status'),skipped_invalid=row.get('skipped_invalid'),error=row.get('error'),
        frame_decision=row.get('frame_decision'),explanations=row.get('explanations') or [],
        explanation_diagnostics=row.get('explanation_diagnostics') or [])


def add_summary(context,result,*,cancelled=lambda:False):
    """Preserve numerical/native results even if optional narrative generation fails."""
    manifest=context.manifest
    if manifest.get('config',{}).get('analysis_intensity')=='low':return result
    if not _eligible(manifest,result):return result
    if result.get('kind')!='fence-gap' and not _version_scope(manifest):return result
    if result.get('kind')!='fence-gap':
        from .operation_agent_summary import add_summaries
        return add_summaries(context,result,cancelled=cancelled)
    fence=result.get('kind')=='fence-gap'
    if fence:
        from .window_report import build_fence_window_payload
        # Preserve the established model input; alignment is a UI projection.
        overview=build_fence_window_payload(result,align_issue_list=False)['overview']
    else:overview=result['overview']
    from .run_control import cancellation_requested
    def stopped():return cancelled() or cancellation_requested(context.run)
    def check():check_cancelled(stopped)
    check();root=summary_directory(context)/'version-summary';root.mkdir(parents=True,exist_ok=True)
    evidence=root/'input.jsonl'
    rows=result['windows'] if fence else result['findings'];summary_rows=getattr(rows,'summary_records',None)
    coverage='all_saved_window_records' if fence else 'all_completed_frame_records' if summary_rows else 'published_frame_records_only'
    header=dict(record_kind='header',schema=SCHEMA,analysis_kind='fence-gap' if fence else 'version',
        analysis_fingerprint=context.analysis_fingerprint if fence else result['analysis_fingerprint'],
        input_coverage=coverage,analysis_status=result['status'],coverage=result.get('coverage'),delivery=result.get('delivery'),
        overview={key:value for key,value in overview.items() if key!='agent_version_summary'},
        sources=[{key:source[key] for key in ('source_id','side','status','error','error_code','analysis_skipped',
                    'skipped_invalid','target_detection_status','test_case_name','capture_name') if key in source}
                 for source in result.get('sources',manifest.get('sources',[]))])
    input_record_count=1
    def lines():
        nonlocal input_record_count
        yield json.dumps(header,ensure_ascii=False,allow_nan=False)+'\n'
        for row in summary_rows() if summary_rows else rows:
            check();input_record_count+=1
            yield json.dumps((_window if fence else _frame)(row),ensure_ascii=False,allow_nan=False)+'\n'
    write_text_chunks(evidence,lines)
    marker=None
    try:
        config=model_settings(context)
        checksum=digest(evidence)
        identity=stable_id('version-summary',dict(schema=SCHEMA,input_sha256=checksum,
            model=model_identity(config),policy=policy_identity()))
        directory=root/identity;directory.mkdir(parents=True,exist_ok=True)
        marker=directory/'completed.json'
        frozen=directory/'input.jsonl'
        if frozen.exists() and digest(frozen)!=checksum:raise ValueError('version summary saved input changed')
        os.replace(str(evidence),str(frozen));evidence=frozen
        if marker.is_file():
            saved=json.loads(marker.read_text(encoding='utf-8'))
            if saved['identity']!=identity:raise ValueError('version summary frozen input/agent identity changed')
            if saved.get('report'):
                report=saved['report']
                if digest(report['html_path'])!=report['html_sha256'] or digest(report['markdown_path'])!=report['markdown_sha256']:
                    raise ValueError('version summary saved report changed')
            summary=saved['summary']
            if saved.get('report'):summary=dict(summary,html=Path(saved['report']['html_path']).read_text(encoding='utf-8-sig'))
        else:
            from .phase_progress import PhaseProgress
            packet=dict(schema=SCHEMA,analysis_task='fence_window_summary' if fence else 'version_jank_summary',run_id=manifest['run_id'],
                evidence_path=str(evidence),input_sha256=checksum,input_coverage=coverage,
                input_delivery='inline_jsonl',
                effective_timeout_seconds=REPORT_TIMEOUT_SECONDS,
                input_bytes=evidence.stat().st_size,input_record_count=input_record_count,header_context=_header_context(header))
            started=perf_counter()
            try:
                with PhaseProgress('version_agent_summary',heartbeat_seconds=None,run_id=manifest['run_id']):
                    report=invoke_summary(config,directory,packet,REPORT_TIMEOUT_SECONDS,stopped,
                        task_name='Fence summary' if fence else 'version summary')
                if digest(evidence)!=packet['input_sha256']:raise ValueError('version summary input changed during agent execution')
                summary=dict(status='succeeded',html=Path(report['html_path']).read_text(encoding='utf-8-sig'),
                    input_sha256=packet['input_sha256'],input_coverage=coverage,endpoint_id=report['endpoint_id'],
                    transport='direct_llm',model=report.get('model'),
                    input_bytes=packet['input_bytes'],input_record_count=packet['input_record_count'],input_delivery=packet['input_delivery'],
                    elapsed_ms=round((perf_counter()-started)*1000,3))
            except native_unit.NativeUnitCancelled:raise
            except Exception as error:
                LOG.warning('stage=version_agent_summary status=failed run_id=%s phase=generate error_type=%s reason=%s',
                    manifest['run_id'],type(error).__name__,error,exc_info=True)
                check();report=None
                summary=dict(status='failed',error_type=type(error).__name__,error=str(error),
                    input_sha256=packet['input_sha256'],input_coverage=coverage,elapsed_ms=round((perf_counter()-started)*1000,3))
            with context.publication_guard():
                check();atomic_json(marker,dict(identity=identity,report=report,summary=summary),ensure_ascii=False,allow_nan=False)
    except native_unit.NativeUnitCancelled:raise
    except Exception as error:
        LOG.warning('stage=version_agent_summary status=failed run_id=%s phase=prepare_or_checkpoint error_type=%s reason=%s',
            manifest['run_id'],type(error).__name__,error,exc_info=True)
        if marker is not None and marker.exists():raise  # Never overwrite or reuse a corrupted frozen summary.
        check();summary=dict(status='failed',error_type=type(error).__name__,error=str(error),input_coverage=coverage)
    return dict(result,overview=dict(overview,agent_version_summary=dict(summary,schema=SCHEMA,transport='direct_llm')))
