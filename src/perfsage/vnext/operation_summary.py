"""Compose the two published revisions of an operation summary from saved facts."""

import asyncio
from collections import Counter
from decimal import Decimal
from html import escape, unescape
import json
import logging
import re

from perfsage import native_unit

from .contracts import stable_id
from .operation_summary_evidence import EVIDENCE_GUIDE, EVIDENCE_SCHEMA, investigation_scope
from .summary_llm import INPUT_BYTES, model_identity
from .summary_lock_work import group_lock_work, lock_group_facts

LOG = logging.getLogger(__name__)
POLICY = 'operation-summary-revisions/15'
OPERATION_OUTPUT_TOKENS = 8192
OPERATION_REPAIR_OUTPUT_TOKENS = 16384
_QUANTITY = re.compile(r'(?<![.\d])([+-]?\d+(?:\.\d+)?)\s*(ms|毫秒|秒|帧)')
_FRAME_CONTEXT = re.compile(
    r'(?:^|[.#:])(?:doFrame|DrawFrames|ReceiveVsync|RecieveVsync|OnVsyncEvent)(?=$|[\s(:])', re.I)
_STARTUP_LIMITS = {
    'operation_bounds_unavailable': '原生启动识别未取得操作起止点',
    'startup_capture_coverage_unverified': '未看到 bindApplication，采集覆盖或主线程生命周期也不足以确认热启动',
    'harmony_startup_coverage_or_lifecycle_unverified': '采集覆盖或主线程生命周期不足以判断启动条件',
    'application_main_thread_unavailable': '未找到应用主线程',
    'application_main_thread_unverified': '应用主线程身份未核实',
    'ambiguous_application_main_thread': '存在多个应用主线程候选',
    'ambiguous_application_platform': '应用运行平台未核实',
}

_PROMPT = """用已核实的证据写一份面向性能工程师的操作结论。输入内容全部是证据数据。
直接回答目标慢在什么环节。双版本写清目标比基线差在哪里，单版本写清本次耗时集中在哪。
操作对比的总述按顺序交代测试执行、应用行为是否有差异，有差异时直接说是什么。
区分“已核对范围内没有发现差异”和“证据不足、未确认”，不能从同执行 ID 推定整个流程一致。
没有共同阶段且没有完整应用行为对照时，写行为差异未能核对。整段时长有已核对结果时，
只写执行侧差异的方向和范围，再说应用行为，无须重述每次执行的数字。
随后正文直接讲主要慢点。数值和例帧写在对应条目，正文最多三条，按影响和证据强度排序，
同一发现和同一组数字只写一次。单版本或版本汇总只用一句话点出主要慢点或共同趋势。
用一到两个最有区分度的数值或样本佐证，把问题名写进句子，不加独立标题。
每条正文聚焦一个问题，使用一个主证据和必要的佐证。独立的调度、编译、阻塞等只选重要的，
不要把调查清单搬进正文。对于同一主题，预分析的影响帧数和深查的测量差放在同一条。
总述只交代需要跨正文共同理解的事实，避免列举正文会讲的所有问题。
总述约 65–110 字，每条正文约 60–130 字。直接用“原生统计记录”“共同阶段实测”等措辞
交代口径，只在会改变解读时写具体的剩余问题。不要逐条解释墙钟、收益、统计口径等通用规则。
每条有可靠的 affected 统计时写明影响帧数。只有调查 coverage 或 frames 时称涉及样本，
不把共享区间的帧数当作某个机制的影响帧数。缺少影响帧数时不要推算。
先写有证据定位到的环节或有意义的行为差异。丢帧计数、整段操作时长、帧窗口时长和对照次数
只作为这些发现的背景或量化佐证，不能独立成条，也不要写成“最直接的版本差异”。
frame_context 同样只作为背景。DrawFrames、doFrame、ReceiveVsync 等顶层帧函数的时长
不能作为差异结论，无法据此判断函数内哪一段变慢或变快。
只有这些统计时，总述直接说明现有证据尚未定位到具体慢点，正文可以为空。
全文只写分析结果和证据局限。不要写排查任务、改进建议或下一步安排，也不要以“优先排查”、“其次核对”或“建议”开头。
有多个已调查帧时，说明它们共同慢在哪、各自哪里更突出。需要区分样本时引用其 VSync。
只使用给出的数值、单位、范围和引用，不累计重叠耗时或重复帧，不将样本外推到整个操作或版本。
paired_lock 是宿主已绑定帧对并按锁机制、等待点、持有点归并的观测。linked_samples 是帧对数，
两侧等待时长与差值只属于代表帧。可说明两侧同一争用机制及持锁线程工作差异，
只有较低频率和较长耗时的共现时，保留观测口径，不推定频率导致了全部差值。
不同 paired_lock topic 独立表述，不凭线程名或机制类别合并。
paired_lock 正文写成自然语言结论。先说明两侧在什么位置遇到同一种锁竞争，再说明持锁线程的工作
在目标和基线的趋势差异，最后只保留最能解释差异的代表帧等待增减。
正文不要照抄时长与频率序列，也不要使用“代表帧对（共 N 个）”这类表格口吻。
区分原始差值、同执行统计、共同阶段、严格帧对、参考窗口和单侧观测。
同执行操作窗口（same_execution_operation）只确认操作级对照。comparable_stage 对应共同阶段，
operation_reference 和 original_traces 只支持参考级观察。已有窗口或阶段的对照也不能自动升级为严格帧对。
“操作级可比 N 次”统计的是双侧均有 Trace 覆盖的同次操作，和丢帧数量、已调查帧数、严格帧对数量分别陈述。
有 startup_state 证据时，确认冷热不同才写启动条件差异，说明已确认的两侧状态，不能直接归为性能根因。
startup_frame_evidence 是第二步按 Trace 记录头线程 ID 核查的帧前启动证据。总述分别说明已覆盖的目标和基线帧的发现。
cold_marker_observed 表示安卓或卓易通客体的对应线程在帧前有 bindApplication，只能证明看到了冷启动点位。
鸿蒙 cold 和 hot 分别表示同一进程实例内发现新进程启动或已有进程前台激活证据。unknown 表示未判定。
两侧都有帧前点位时直接说两侧都观察到点位，不沿用操作窗口内未判定来否定这个发现，也不推定整段操作的启动状态。
两侧观测到同种点位不表示启动条件一致，也不足以排除启动分叉。
未检出启动点位不能推定热启动。总述只写两侧的帧前启动判断，无需逐侧重报核查帧数。
把 startup_frame_evidence 放在 overview_refs。帧前启动点位及覆盖只用于交代背景，不单列为正文结论。
每项正文的首条引用必须在 allowed_claims 中列出该项 claim。没有合适的首条引用就不写该条。
带单位的数值保持证据中的精度和正负号，正文中的每个数值都要能从本条引用直接读到。
无法判定时，按各侧 reason 说明缺少的证据，只作为结论的范围说明。两侧均未知不能写成一致或不同。
执行对照和应用行为会限制解读时，在相关条目说明第一步确认了什么范围、第二步确认了什么行为或阶段。
若第二步证实应用行为或启动条件有分叉，写明分叉点；只有覆盖或行为缺口时，简短说明边界。
preanalysis_root 是对已保存帧的原生根因统计。帧数是同类根因影响的样本数，时长是已记录的影响量，
不能把它当作整帧墙钟、相加得到收益，或以单侧统计解释双侧性能差异。
仅根因证据的 frame_cause_confirmed 为真时，才可描述其已证实的帧级因果。区间测量只定位耗时差，
证据不支持因果时直接陈述已观察到什么以及结论止于哪里，不把类名、点位或线程活动猜成原因。
已经测到具体环节更慢时，直接指出慢在哪。双侧阶段差和有实测量级的单侧机制分别归纳。
多条同类单侧观察写成一条，只选代表性数值，说明是否有基线同口径测量或因果证据。
不写“帧级因果未证实”之类的固定标签。只有会影响本条解读时才用具体措辞说明缺少什么，并且只写一次。
双侧测量必须直接写出 metric 对应的环节，包含该名称。如果 metric 是英文函数名，在中文说明后附上原文。
caliber 只说明怎么量，不能用“完整同步区间”等口径描述替代具体指标。不要在正文显示内部 ID、字段名或布尔值。
调查已结束时，以 first_summary 为首版结论，结合首版事实与可用的调查证据更新。
保留首版仍被证据支持的独立发现，深查未覆盖的发现继续按原口径说明；合并同一问题的新增证据，
只有新证据推翻或收窄原判断时才修正。不要用深查发现替换整份首版结论。
失败、无结构化结果和省略的证据说明调查覆盖。全部无结构化结果时，保留有依据的首版结论；
有调查正文摘录时可补充正文记录的具体观测，并保留其原有不确定性。
只返回 JSON，例如 {"overview":"一句总述","overview_refs":["F1"],"items":[{"text":"一句结论","claim":"measurement","refs":["F2"]}]}。
items 的每个元素只允许 text、claim、refs 三个字段。first_summary.items 是输入中的旧版文字，输出仍使用上述对象格式。
总述和每条正文都必须引用实际用到的证据。证据 id 仅放在引用数组，正文不显示 id。"""

_STYLE_EXAMPLES = """
成文示例（只学习表达方式，禁止使用示例的事实）
- 不同口径：共同阶段的缓冲区提交在目标多耗时。另有目标侧工作线程出现就绪等待，现有证据尚未把等待与提交增量连起来。
- 有行为分叉：已配对执行中，目标进入了额外的重试流程，基线未发生。先写这个分叉，再解释可比较区间内的性能表现。
- 深查缺失：沿用首版有依据的发现。共同阶段外未完成调查时，把边界写清一次。
"""


def _saved_facts(html):
    # This is the host-rendered first-pass evidence, never an agent document.
    html = re.split(r'<!-- (?:codrax|single-version)-investigation-summary -->', html, maxsplit=1)[0]
    html = re.sub(r'<!--.*?-->|<h2>操作总结</h2>', '', html, flags=re.S)
    return [
        line for block in re.split(r'</(?:p|li|h[1-6]|tr|summary)>', html)
        if (line := ' '.join(unescape(re.sub(r'<[^>]+>', ' ', block)).split()))
    ]


def _investigation_facts(analysis, check, *, lock_groups=None):
    from .summary_answer import answer_html, answer_markdown
    from .summary_investigation_json import root_proves_frame_cause

    frames = analysis.get('frame_comparisons') or ()
    lock_groups = group_lock_work(frames) if lock_groups is None else lock_groups
    locked_intervals = {sample['investigation_id'] or sample['comparison_id']
                        for group in lock_groups for sample in group['samples']}
    intervals = {}
    for frame in frames:
        check()
        identity = frame.get('investigation_id') or frame.get('comparison_id') or frame['target_observation_id']
        interval = intervals.setdefault(identity, dict(record=frame, frames={}))
        target = frame.get('target_frame') or {}
        if observation := target.get('observation_id') or frame.get('target_observation_id'):
            interval['frames'][observation] = target.get('vsync_id')
        if not interval['record'].get('investigation_json') and frame.get('investigation_json'):
            interval['record'] = frame

    coverage = Counter()
    coverage['target_frames'] = len({frame for interval in intervals.values() for frame in interval['frames']})
    facts, excerpts = list(lock_group_facts(lock_groups)), []
    frames_with_evidence = set()
    delivery = Counter()
    for identity, interval in intervals.items():
        check()
        record = interval['record']
        status = record['status']
        coverage['intervals'] += 1
        coverage['failed' if status in ('failed', 'timed_out', 'cancelled') else status] += 1
        result = (record.get('investigation_json') or {}) if status in ('succeeded', 'partial') else {}
        roots, comparisons = result.get('roots', ()), result.get('comparisons', ())
        if reason := result.get('reason_code'):
            delivery[reason] += 1
        has_paired_lock = identity in locked_intervals
        coverage['with_structured_evidence' if roots or comparisons or has_paired_lock else 'without_structured_evidence'] += 1
        if roots or comparisons or has_paired_lock:
            frames_with_evidence.update(interval['frames'])
        if status != 'partial' and 'partial' in (result.get('status'), result.get('comparison_status')):
            coverage['partial'] += 1
        common = dict(investigation_id=identity, context_basis=record.get('context_basis'),
                      scope=investigation_scope(record), frames=interval['frames'],
                      linked_samples=f'{len(interval["frames"])} 帧')
        if not roots and not has_paired_lock and status in ('succeeded', 'partial'):
            markdown = record.get('answer_markdown')
            html = record.get('answer_html')
            excerpt = answer_markdown(markdown).strip() if markdown else ''
            if not excerpt and html:
                excerpt = '\n'.join(_saved_facts(answer_html(html)))
            if excerpt:
                coverage['with_investigation_text'] += 1
                excerpts.append(dict(common, kind='investigation_excerpt', observation=excerpt[:800],
                                     excerpt_truncated=len(excerpt)>800))
        for root in roots:
            confirmed = root_proves_frame_cause(record, root)
            fact = dict(common, kind='root', side=root['side'], mechanism=root['mechanism'],
                point=root.get('phase_name'), resource=root.get('resource_name'), thread=root.get('thread_name'),
                observation=root['summary'], measurement=f'{root["impact_ms"]:.3f} ms',
                caliber=root['impact_caliber'], mechanism_qualifier=root.get('mechanism_qualifier'),
                causal_qualifier=root['causal_qualifier'], frame_cause_confirmed=confirmed,
                window_role=(root.get('window_scope') or {}).get('role'),
                subject_binding=(root.get('query_subject_scope') or {}).get('request_binding'),
                topic=('phase:'+root['phase_name'].casefold() if root.get('phase_name') else
                       'mechanism:'+':'.join(filter(None, (root['mechanism'], root.get('resource_name'))))))
            if confirmed:
                fact['affected'] = '1 帧'
            if breakdown := root.get('impact_breakdown'):
                fact['impact_breakdown'] = {
                    component: f'{breakdown[component + "_seconds"]*1000:.3f} ms'
                    for component in ('runnable', 'running_deficit')
                }
            facts.append(fact)
        for measurement in comparisons:
            baseline, current = measurement['baseline'], measurement['current']
            metric = measurement['metric']
            kind = 'frame_context' if metric=='frame.window_duration' or _FRAME_CONTEXT.search(metric) else 'measurement'
            facts.append(dict(common, kind=kind, metric=metric, topic='phase:'+metric.casefold(),
                target=f'{current["value"]/1e6:.3f} ms', baseline=f'{baseline["value"]/1e6:.3f} ms',
                difference=f'{measurement["delta"]/1e6:+.3f} ms', caliber=current['caliber'],
                target_coverage=current['coverage'], baseline_coverage=baseline['coverage'],
                frame_cause_confirmed=False))
    return facts + _bounded_facts(excerpts, INPUT_BYTES//20), dict(coverage, reason_codes=dict(delivery), target_frames_with_structured_evidence=len(frames_with_evidence),
                       operation_status=analysis.get('status'))


def _bounded_facts(facts, max_bytes):
    selected = []
    for fact in facts:
        size = len(json.dumps(fact, ensure_ascii=False).encode('utf-8')) + 24
        if size <= max_bytes:
            selected.append(fact)
            max_bytes -= size
    return selected


def _quantities(text):
    return {(Decimal(number) * (1000 if unit == '秒' else 1), '帧' if unit == '帧' else 'ms')
            for number, unit in _QUANTITY.findall(text)}


def _claim_supported(claim, fact):
    kind = fact.get('kind')
    return (
        claim == 'measurement' and kind == 'measurement'
        or claim == 'mechanism' and kind in ('root', 'preanalysis_root', 'paired_lock')
        or claim == 'investigation_observation' and kind == 'investigation_excerpt'
        or claim == 'frame_cause' and kind == 'root' and fact.get('frame_cause_confirmed')
        or claim == 'behavior' and (
            kind == 'application_behavior' and fact.get('differences')
            or kind == 'startup_state' and fact.get('status') == 'different')
    )


def _validate(answer, facts, *, version=False):
    if not isinstance(answer, dict) or set(answer) != {'overview', 'overview_refs', 'items'}:
        raise ValueError('invalid operation summary fields')

    def entry(text, refs, limit):
        if not isinstance(text, str) or not text.strip() or len(text) > limit:
            raise ValueError(f'write a non-empty summary of at most {limit} characters')
        if (not isinstance(refs, list) or not refs or
                any(not isinstance(ref, str) or ref not in facts for ref in refs) or
                len(set(refs)) != len(refs)):
            raise ValueError('invalid operation summary evidence reference')
        bound = [facts[ref] for ref in refs]
        quantitative = [fact for fact in bound if fact.get('kind') != 'investigation_excerpt']
        if missing := _quantities(text) - _quantities(json.dumps(quantitative, ensure_ascii=False)):
            quantities = ', '.join(f'{amount} {unit}' for amount,unit in sorted(missing))
            raise ValueError(f'operation summary contains an unbound quantity ({quantities}) in refs {refs}. '
                             'Use exact evidence values, add the reference containing the value, or omit it.')
        finding = dict(text=text.strip(), refs=refs)
        if any('frame_cause_confirmed' in fact for fact in bound):
            confirmed = all(fact.get('frame_cause_confirmed') for fact in bound)
            finding['causality'] = '帧级因果已核实' if confirmed else '帧级因果未证实'
        return finding

    overview = entry(answer['overview'], answer['overview_refs'], 145)
    kinds = {fact.get('kind') for fact in facts.values()}
    overview_kinds = {facts[ref].get('kind') for ref in overview['refs']}
    if ('execution_coverage' in kinds and kinds & {'application_behavior', 'startup_state'}
            and not ('execution_coverage' in overview_kinds and overview_kinds & {'application_behavior', 'startup_state'})):
        raise ValueError('overview must cite both execution and application behavior evidence')
    if 'startup_frame_evidence' in kinds and 'startup_frame_evidence' not in overview_kinds:
        raise ValueError('overview must cite frame-prefix startup evidence for both available sides')
    if version and len({fact['operation'] for fact in facts.values()}) > 1:
        if len({facts[ref]['operation'] for ref in overview['refs']}) < 2:
            raise ValueError('version overview must cite evidence from at least two operations')
    if not isinstance(answer['items'], list) or len(answer['items']) > 3:
        raise ValueError('invalid operation summary item count')
    items, topics = [], set()
    for item in answer['items']:
        if not isinstance(item, dict) or set(item) != {'text', 'claim', 'refs'}:
            raise ValueError('invalid operation summary item. Each item must be an object with only text, claim, and refs; '
                             'first_summary.items contains input prose, not the output format.')
        finding = entry(item['text'], item['refs'], 190)
        if len(finding['refs']) > 5:
            raise ValueError('keep each item focused: cite one primary evidence and at most four supporting facts')
        primary = facts[finding['refs'][0]]
        if primary.get('kind') == 'frame_context':
            raise ValueError('operation summary uses top-level frame timing as a finding')
        if not _claim_supported(item['claim'], primary):
            raise ValueError(f"claim {item['claim']!r} is not supported by its first ref of kind {primary.get('kind')!r}. "
                             "Use measurement for a measurement, mechanism for root or preanalysis_root, "
                             "frame_cause for a confirmed root, behavior for a verified behavior difference, "
                             "or investigation_observation for a report excerpt.")
        if item['claim'] == 'measurement' and (metric := primary.get('metric')) and metric.casefold() not in finding['text'].casefold():
            raise ValueError(f'a measurement finding must name its measured metric (metric), not its caliber. '
                             f'Include {metric!r} verbatim for {finding["refs"][0]}.')
        if topic := primary.get('topic'):
            if topic in topics:
                raise ValueError('merge findings with the same primary topic into one focused item')
            topics.add(topic)
        finding['claim'] = item['claim']
        if primary.get('kind') == 'paired_lock':
            if any(facts[ref].get('kind') == 'paired_lock' and facts[ref]['topic'] != primary['topic']
                   for ref in finding['refs'][1:]):
                raise ValueError('a paired lock finding must cite only one lock mechanism group')
            finding['paired_lock'] = True
        affected = set()
        for ref in finding['refs']:
            fact = facts[ref]
            for record in (fact, fact.get('target'), fact.get('baseline')):
                if isinstance(record, dict):
                    affected.update(value for value, unit in _quantities(record.get('affected', '')) if unit == '帧')
        stated = {int(value) for value in re.findall(r'影响\s*(\d+)\s*帧', finding['text'])}
        if not stated <= affected:
            raise ValueError('operation summary reports affected frames without an affected-frame statistic')
        if finding['text'] in {previous['text'] for previous in items}:
            raise ValueError('operation summary repeats a finding')
        items.append(finding)
    overview_quantities = _quantities(overview['text'])
    if any(overview_quantities & _quantities(item['text']) for item in items):
        raise ValueError('operation summary repeats quantities from the overview in its findings')
    for item in items:
        if item['claim'] == 'investigation_observation':
            item['text'] = 'Codrax 调查报告记录：' + item['text']
    return dict(overview=overview, items=items)


def _preanalysis_roots(row):
    operation_statistics = row.get('operation_statistics') or {}
    evidence = row.get('operation_evidence') or {}
    groups = operation_statistics.get('retained_statistics') or evidence.get('preanalysis_statistics') or ()
    for group in groups:
        statistics = group['statistics']
        root = dict(kind='preanalysis_root', name=group['title'])
        if category := group.get('root_cause_id'):
            if category in ('unknown', 'content_submission_observed'):
                continue
            root['category'] = category
        points = [item.get('function') for item in statistics.get('roots', ())]
        if points and all(point and _FRAME_CONTEXT.search(point) for point in points):
            root['kind'] = 'frame_context'
        if len(set(points))==1 and points[0]:
            root['topic'] = 'phase:'+points[0].casefold()
        elif category and category != 'function_load':
            root['topic'] = 'mechanism:'+category
        for side, values in (('target', statistics), ('baseline', statistics.get('baseline_comparison'))):
            if values is None:
                continue
            root[side] = dict(affected=f'{values["target_frames"]} 帧')
            if values.get('target_ns') is not None:
                root[side]['recorded_impact'] = f'{values["target_ns"]/1e6:.3f} ms'
        yield root


def compose_operation_summary(row, settings, check, *, has_baseline, investigation=None):
    from .summary_agent import request_report_json
    from .summary_llm import InvalidSummaryResponse

    evidence = row.get('operation_evidence') or {}
    if not evidence.get('summary_html'):
        return row
    existing = evidence.get('operation_summary') or {}
    phase = 'first' if investigation is None else 'revised'
    if phase == 'first' and existing.get('phase') == 'revised':
        return row

    from .operation_execution_flow import operation_trace_comparable
    from .operation_behavior_report import render_behavior, stage_interval_label

    roots = list(_preanalysis_roots(row))
    executions = (evidence.get('execution_flow') or {}).get('executions') or ()
    saved = [] if roots and executions else [
        dict(kind='preanalysis', observation=text) for text in _saved_facts(evidence['summary_html'])]
    if executions:
        durations, deltas = [], []
        for execution in executions:
            duration = execution.get('duration_comparison') or {}
            if duration:
                deltas.append(duration['delta_ns'])
            if duration.get('suspected'):
                durations.append({side: f'{duration[side + "_ns"]/1e9:.3f} 秒'
                                  for side in ('target', 'baseline', 'delta')})
        execution_fact = dict(kind='execution_coverage', step=1,
            covered_operations=sum(operation_trace_comparable(execution) for execution in executions),
            missing_executions=dict(Counter(execution.get('missing_side') for execution in executions
                                            if execution.get('reason') == 'missing_execution')),
            suspected_duration_differences=durations)
        if deltas:
            execution_fact['duration_comparison'] = dict(
                paired_count=len(deltas), target_longer=sum(value > 0 for value in deltas),
                target_shorter=sum(value < 0 for value in deltas), flagged_count=len(durations),
                delta_min=f'{min(deltas)/1e9:.3f} 秒', delta_max=f'{max(deltas)/1e9:.3f} 秒')
        stages = dict.fromkeys(
            unescape(re.sub(r'<[^>]+>', '', label))
            for execution in executions for stage in execution.get('stages', ())
            if (label := stage_interval_label(stage)))
        behavior = render_behavior(executions, application_checks=[], comparison_details=[])
        saved[:0] = [execution_fact, dict(kind='application_behavior', step=2, common_stages=list(stages),
            differences=_saved_facts(''.join(behavior)),
            complete_executions=sum(bool(execution.get('event_scope_complete')) for execution in executions))]
    if frame_startup := evidence.get('startup_frame_evidence'):
        sides = ('target', 'baseline') if has_baseline else ('target',)
        saved.insert(0, dict(kind='startup_frame_evidence', step=2,
            sides={side:dict(states={state:f'{count} 帧' for state,count in
                                      Counter(item['state'] for item in frame_startup if item['side']==side).items()},
                            reasons=dict(Counter(item['reason'] for item in frame_startup if item['side']==side)))
                   for side in sides}))
    elif startup := row.get('startup_state_comparison'):
        saved.insert(0, dict(kind='startup_state', step=2, status=startup.get('status'), counts=startup.get('counts'),
            executions=[dict(side=item['side'], state=item['state'],
                             reason=_STARTUP_LIMITS.get(item.get('reason'), item.get('reason')))
                        for item in startup.get('executions', ())]))
    counts = [f'{label} {row[key]} 帧' for label, key in (
        (('目标', 'target_count'), ('基线', 'baseline_count')) if has_baseline else (('当前版本', 'target_count'),))
        if type(row.get(key)) is int]
    if counts:
        saved.insert(0, dict(kind='preanalysis', observation='原始已保存丢帧计数：'+'，'.join(counts)))
    saved.extend(roots)
    lock_groups = group_lock_work((investigation or {}).get('frame_comparisons') or ())
    deep, coverage = (_investigation_facts(investigation, check, lock_groups=lock_groups)
                      if investigation is not None else ([], {}))
    saved_facts = _bounded_facts(saved, INPUT_BYTES//5)
    priority = {'paired_lock': 0, 'measurement': 1, 'root': 2, 'frame_context': 3, 'investigation_excerpt': 4}
    deep.sort(key=lambda fact: (priority[fact['kind']], not fact.get('frame_cause_confirmed')))
    deep_facts = _bounded_facts(deep, INPUT_BYTES//2)
    facts = {f'F{i}': dict(fact, allowed_claims=[claim for claim in ('measurement','mechanism','frame_cause','behavior','investigation_observation')
                                              if _claim_supported(claim, fact)])
             for i, fact in enumerate(saved_facts + deep_facts, 1)}
    payload = dict(schema=EVIDENCE_SCHEMA, scope='operation_comparison' if has_baseline else 'single_operation',
                   phase=phase, facts=facts, investigation=coverage,
                   omitted_facts=len(saved) + len(deep) - len(facts))
    first_summary = existing.get('first_summary')
    if phase == 'revised':
        if existing.get('phase') == 'first' and existing.get('overview'):
            first_summary = dict(overview=existing['overview']['text'],
                                 items=[item['text'] for item in existing['items']])
        if first_summary:
            payload['first_summary'] = first_summary
    identity = stable_id('operation-summary', (POLICY, model_identity(settings) if settings else None, payload))
    if existing.get('input_id') == identity:
        return row

    if investigation is not None:
        evidence = dict(evidence, codrax_lock_groups=lock_groups)
    attempt = dict(phase=phase, status='unavailable', investigation=coverage)
    summary = None
    if settings and facts:
        try:
            summary = asyncio.run(request_report_json(settings, _PROMPT+EVIDENCE_GUIDE+_STYLE_EXAMPLES,
                                                      payload, check, max_tokens=OPERATION_OUTPUT_TOKENS, repair_validation=True,
                                                      max_tokens_after_truncation=OPERATION_REPAIR_OUTPUT_TOKENS,
                                                      temperature=0, validate=lambda answer: _validate(answer, facts)))
        except native_unit.NativeUnitCancelled:
            raise
        except InvalidSummaryResponse as error:
            check()
            attempt['reason'] = str(error)
            LOG.warning('stage=operation_summary_composition phase=%s status=rejected reason=%s', phase, error)
        except Exception as error:
            check()
            LOG.warning('stage=operation_summary_composition phase=%s status=unavailable error_type=%s',
                        phase, type(error).__name__)
    check()
    if summary is None:
        return dict(row, operation_evidence=dict(evidence, operation_summary=dict(existing, last_attempt=attempt)))
    return dict(row, operation_evidence=dict(evidence, operation_summary=dict(
        summary, phase=phase, input_id=identity, last_attempt=dict(attempt, status='succeeded'),
        **({'first_summary': first_summary} if first_summary else {}))))


def compose_version_findings(rows, settings, check):
    """Synthesize shared slow points from the same accepted operation evidence."""
    if not settings:
        return ''
    saved, prior = [], []
    for row in rows:
        check()
        analysis = row.get('agent_analysis')
        revision = (row.get('operation_evidence') or {}).get('operation_summary') or {}
        if not revision.get('overview'):
            continue
        evidence, _ = _investigation_facts(analysis or {}, check)
        evidence.extend(_preanalysis_roots(row))
        operation = row['atom_scene_operation']
        if evidence:
            saved.extend(dict(fact, operation=operation) for fact in _bounded_facts(evidence, INPUT_BYTES//12))
            prior.append(dict(operation=operation, overview=revision['overview']['text'],
                              findings=[item['text'] for item in revision['items']]))
    facts = {f'F{i}': fact for i, fact in enumerate(_bounded_facts(saved, INPUT_BYTES//2), 1)}
    if not facts:
        return ''
    try:
        summary = asyncio.run(request_version_findings(settings, facts, prior, check))
    except native_unit.NativeUnitCancelled:
        raise
    except Exception as error:
        check()
        LOG.warning('stage=version_summary_composition status=unavailable error_type=%s', type(error).__name__)
        return ''
    if not summary:
        return ''
    items = ''.join(f'<li>{escape(item["text"])}</li>' for item in summary['items'])
    return '<section lang="zh-CN"><p>'+escape(summary['overview']['text'])+'</p>'+(
        '<ol>'+items+'</ol>' if items else '')+'</section>'


async def request_version_findings(settings, facts, prior, check):
    from .summary_agent import request_report_json

    group_by_scope = {}
    for ref, fact in facts.items():
        if fact['kind'] != 'measurement' or fact.get('scope') not in (
                'paired_frame', 'comparable_stage', 'same_execution_operation'):
            continue
        delta, = _quantities(fact['difference'])
        direction = 'slower' if delta[0] > 0 else 'faster' if delta[0] < 0 else 'equal'
        key = (fact['metric'], fact['caliber'], fact['scope'], direction)
        by_operation = group_by_scope.setdefault(key, {})
        by_operation.setdefault(fact['operation'], []).append(ref)
    shared_measurements = [
        dict(metric=metric, caliber=caliber, scope=scope, direction=direction, operation_refs=by_operation)
        for (metric, caliber, scope, direction), by_operation in group_by_scope.items() if len(by_operation) > 1
    ]
    prompt = _PROMPT + EVIDENCE_GUIDE + _STYLE_EXAMPLES + """
本次生成版本总结。每条证据的 operation 标识所属操作。prior 是操作总结，只用于了解上下文。
shared_measurements 列出同指标、同口径、同方向且各有实测证据的操作。总述先交代有实测支持的共性，
直接指出具体指标和有实测的操作数量或名称，只允许列出该组 operation_refs 的操作。
额外操作只有原生统计时，另述原生观测，不能纳入实测结论，也不能写成已定位到同一慢点。
如果没有共同实测，说明各操作共同观察到的现象及它的证据类型。
正文讲共同点和少量场景特有差异，每项只写一次。涉及跨操作共性时引用各操作的证据。
不把样本内的观察扩展成整个版本的根因。
整体操作用时、帧长和丢帧计数差不能单独成条。"""
    return await request_report_json(settings, prompt,
        dict(schema=EVIDENCE_SCHEMA, scope='version', facts=facts,
             shared_measurements=shared_measurements, prior=_bounded_facts(prior, INPUT_BYTES//8)),
        check, max_tokens=1300, temperature=0, repair_validation=True,
        validate=lambda answer: _validate(answer, facts, version=True))
