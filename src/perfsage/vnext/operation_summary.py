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
from .operation_summary_evidence import EVIDENCE_GUIDE, EVIDENCE_SCHEMA, investigation_scope, summary_wording
from .summary_llm import INPUT_BYTES, model_identity
from .summary_lock_work import group_lock_work, lock_group_facts

LOG = logging.getLogger(__name__)
POLICY = 'operation-summary-revisions/34'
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
直接回答目标慢在什么环节。双版本优先写目标侧耗时增加或频次增多的具体环节及其证据，单版本写耗时集中在哪。
操作对比总述先写证据指向的主要慢点。执行或应用行为差异会影响性能对照时，接着说明具体差异。
区分“已核对范围内没有发现差异”和“证据不足、未确认”，不能从同执行 ID 推定整个流程一致。
没有共同阶段且没有完整应用行为对照时，写行为差异未能核对。双侧覆盖已核对且整段用时接近时，
直接肯定两侧操作执行用时接近，具备对照参考价值。省略这类执行的时长差、方向及复核阈值。
只有时长差触发复核时才交代执行侧差异的方向和范围，再说应用行为。
应用行为证据中的 jank_stage_distribution 可用于判断丢帧差异出现在哪些区间。正文已展示对应计数，
成文时可说明证据支持的应用行为和对照范围，避免复述计数或由分布推断阶段外的应用行为或丢帧原因。
随后正文直接讲主要慢点。数值和例帧写在对应条目，按影响和证据强度排序，
同一发现和同一组数字只写一次。单版本或版本汇总只用一句话点出主要慢点或共同趋势。
为每条发现补一个有区分度的证据细节，优先选变慢的阶段或函数、等待关系、线程状态或代表帧的双侧量测。
指出发生在哪里以及具体慢了什么；影响帧数和合计时长作为佐证。有同口径阶段实测时优先使用，保留实测与估算各自的名称。
先交代支撑这条发现的操作场景、执行阶段或线程状态。CPU 供给不足的影响时长使用已保存的供给损失估算值，写明是估算。
区分帧前、帧内前段和帧内后段。前段或后段必须有对应时间窗的证据，不能把帧内现象归为帧前。
每条正文聚焦一个问题，使用一个主证据和必要的佐证。独立的调度、编译、阻塞等只选重要的，
不要把调查清单搬进正文。对于同一主题，预分析的影响帧数和深查的测量差放在同一条。
总述只交代需要跨正文共同理解的事实，避免列举正文会讲的所有问题。
总述约 65–110 字，每条正文约 60–130 字。直接写清观察到的现象，用“共同阶段实测”等措辞交代口径。
codrax agent 和 codrax 工作台提供的同类证据同等采信、同等表述。按证据范围、测量口径和核验情况排序。
量测口径、证据校验和归因规则只用于约束写法，不复述为正文的说明句或句尾提醒。
把口径写进度量名称，如“就绪等待”“影响时长”，正文省略实现与生成状态。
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
startup_frame_evidence 是按 Trace 记录头线程 ID 核查的帧前启动证据。总述只在它能解释差异或影响对照范围时说明发现。
cold_marker_observed 表示安卓或卓易通客体的对应线程在帧前有 bindApplication，只能证明看到了冷启动点位。
鸿蒙 cold 和 hot 分别表示同一进程实例内发现新进程启动或已有进程前台激活证据。unknown 表示未判定。
需要交代帧前点位时，直写各侧的具体观察。操作窗口内未判定的证据与帧前观察分别使用。
两侧观测到同种点位不表示启动条件一致，也不足以排除启动分叉。
未检出启动点位不能推定热启动。总述只写两侧的帧前启动判断，无需逐侧重报核查帧数。
总述用到帧前启动证据时，把 startup_frame_evidence 放在 overview_refs。帧前启动点位及覆盖只用于交代背景。
每项正文的首条引用必须在 allowed_claims 中列出该项 claim。没有合适的首条引用就不写该条。
带单位的数值保持证据中的精度和正负号，正文中的每个数值都要能从本条引用直接读到。
无法判定时，按各侧 reason 说明缺少的证据，只作为结论的范围说明。两侧均未知不能写成一致或不同。
执行对照和应用行为会限制解读时，在相关条目说明第一步确认了什么范围、第二步确认了什么行为或阶段。
若第二步证实应用行为或启动条件有分叉，写明分叉点；只有覆盖或行为缺口时，简短说明边界。
preanalysis_root 只按已保存帧陈述观测到的现象、影响样本数和影响时长。双侧差异用同口径对照，
来源为 native_frame_difference 的量测是已核实帧对中同一机制的贡献耗时。正文解释哪些环节在目标侧增加，
paired_state_deltas 是目标减基线的调度状态耗时差，正值表示目标更长。仅有状态差时可以说明慢在哪个状态，原因尚未定位。
结合对应函数或调度状态，引用代表帧对的目标值、基线值和差值。不得将机制贡献差当成整帧时长差，
也不得把基线贡献为零解释为整个基线没有这个问题。首版和深查后总结都要保留有依据的增量解释。
整帧时长和收益各用自己的证据。正文不追加“该量不是整帧耗时”或“仍属根因统计”等提醒。
仅根因证据的 frame_cause_confirmed 为真时，才可描述其已证实的帧级因果。区间测量只定位耗时差，
证据不支持因果时直接陈述已观察到什么以及结论止于哪里，不把类名、点位或线程活动猜成原因。
已经测到具体环节更慢时，直接指出慢在哪。双侧阶段差和有实测量级的单侧机制分别归纳。
多条同类单侧观察写成一条，只选代表性数值，说明是否有基线同口径测量或因果证据。
不写“帧级因果未证实”之类的固定标签。只有会影响本条解读时才用具体措辞说明缺少什么，并且只写一次。
双侧测量必须直接写出 metric 对应的环节，包含该名称。如果 metric 是英文函数名，在中文说明后附上原文。
caliber 只说明怎么量，不能用“完整同步区间”等口径描述替代具体指标。不要在正文显示内部 ID、字段名或布尔值。
调查结束后，综合 first_summary、预分析和深入调查，重新撰写完整的操作总述和排序后的发现。
调查证据的 preanalysis_groups_by_frame 按目标 observation_id 列出该帧已有的 root_group_ref，与预分析根因对应；
同帧且同一问题的观测写入同一条，引用双方，说明调查怎样解释、收窄或纠正原判断。
同一调查、同一代表帧的多个阶段耗时、线程状态或同步调用若只是在描述这个样本，合成一条发现。
先给这个样本说明的差异，再写有区分度的细节。已经证实的独立原因或有其他样本支持的问题可单列。
只有证据显示调用包含关系时才写阶段归属，重叠耗时不相加。
调查正文摘录可用于描述原报告中的观察。把可归属的观测写入对应发现，证据等级沿用原调查。
正文直接写调查后的判断，不另列“调查记录”或按来源追加条目。新证据支持独立问题时可单列该问题。
保留首版仍被证据支持的独立发现，深查未覆盖的发现继续按原口径说明；合并同一问题的新增证据，
只有新证据推翻或收窄原判断时才修正。不要用深查发现替换整份首版结论。
失败、无结构化结果和省略的证据说明调查覆盖。全部无结构化结果时，保留有依据的首版结论；
有调查正文摘录时可补充正文记录的具体观测，并保留其原有不确定性。
只返回 JSON，例如 {"overview":"一句总述","overview_refs":["F1"],"items":[{"text":"一句结论","claim":"measurement","refs":["F2"]}]}。
items 的每个元素只允许 text、claim、refs 三个字段。first_summary.items 是输入中的旧版文字，输出仍使用上述对象格式。
总述和每条正文都必须引用实际用到的证据。证据 id 仅放在引用数组，正文不显示 id。"""

_OPERATION_SYNTHESIS = """
总述第一句直接给最关键的性能判断，指出本次操作慢在哪个阶段或线程、表现为何种耗时增加。
开头不写可比性、执行对账、采集条件或启动背景。只在背景会改变主要判断时另用一句点明。
整个 overview 只写定性判断，耗时、差值、比例、次数、帧数和样本编号全部放在对应 items。
比较结论用有引用的双侧实测支撑，同一组数字只出现一次。
由你决定哪些独立发现值得写及先后顺序，并通过 items 的顺序交付判断。
综合衡量解释范围、受影响帧数、耗时量级和证据强度。输入排列、证据编号和单项最大值都不能代替这个判断。
每条先给判断，再把预分析和深查中能支撑同一慢点的关键证据合在一起解释。数字只保留解释该判断需要的量测。
没有明显差异的环节只在它能排除一个主要解释时才写。未配对时按各侧实际观测写。
声称某个现象只在一侧出现前，必须核对全部已给出的对应侧证据。单个根因组的基线计数为零，
不能推出基线没有同名现象。不同组缺少同口径对应时，分别陈述观测范围。
证据边界单独成句，让已经成立的性能判断读起来完整。
开头示例（只学习表达方式）：这次快速切页的卡顿主要出现在新页面首帧准备布局时。
同一渲染阶段的配对帧显示，增加的时间集中在视图树遍历。
"""

_OPERATION_EDITORIAL_REVIEW = """
提交 JSON 前逐项复核下面的成文规则。这些规则优先于调查报告原文的表述和首版的写法。
总述直接以主要性能判断起句，最多两句。总述不含数字、编号或证据对账。
双版本小结每次谈到等待变化，都要能从同一条已保存的双侧量测记录读到等价线程角色、相同状态、
相同窗口口径的目标值和基线值。正文把这两个原值与差值写在一起，标明量测范围。区间耗时差单独写，
整窗等待差不能用来判断某个阶段内的等待变化，不推定等待解释了多少增量。
结构化双侧量测优先。若使用调查摘录，核对原始表格里的双侧列值与差值。不要直接采用调查叙述中对
等待贡献、最大阻塞源或因果的概括。若阶段内等待值和同线程整窗值存在包含关系却不一致，
只使用口径明确、两侧与差值可以对账的整窗等待记录。无法核对双侧等待原值时，只写已核实的阶段变化。
单侧睡眠片段、唤醒边和候选阻塞记录留在深入调查明细，双版本小结正文不引用它们来写等待。
双侧同机制涉及帧数和估算影响可如实报告，计数或估算不作为配对状态量测。
"""

_STYLE_EXAMPLES = """
成文示例（只学习表达方式，禁止使用示例的事实）
- 不同口径：共同阶段的缓冲区提交在目标多耗时。另有目标侧工作线程出现就绪等待，现有证据尚未把等待与提交增量连起来。
- 有行为分叉：已配对执行中，目标进入了额外的重试流程，基线未发生。先写这个分叉，再解释可比较区间内的性能表现。
- 深查缺失：沿用首版有依据的发现。共同阶段外未完成调查时，把边界写清一次。
"""

_EVIDENCE_LOOKUP_PROMPT = """
只有现有事实不足以说明具体慢点时才调用取证工具。每次指定一个执行、一个阶段、一个帧候选或一条指标。
execution_id、observation_id、stage_index 和 metric 取自输入的 evidence_lookup。工具返回 not_saved 时保留证据缺口。
工具回执的 reference 可放在正文 refs，但主张仍受其 allowed_claims、对照等级和实际时间窗约束。
"""


def _saved_facts(html):
    # This is the host-rendered first-pass evidence, never an agent document.
    html = re.split(r'<!-- (?:codrax|single-version)-investigation-summary -->', html, maxsplit=1)[0]
    html = re.sub(r'<!--.*?-->|<h2>操作总结</h2>', '', html, flags=re.S)
    return [
        line for block in re.split(r'</(?:p|li|h[1-6]|tr|summary)>', html)
        if (line := ' '.join(unescape(re.sub(r'<[^>]+>', ' ', block)).split()))
    ]


def _reported_window_thread_states(markdown, common):
    """Project explicit paired table rows, keeping the original reporting scope."""
    columns = {}
    for line in markdown.splitlines():
        row = [cell.strip() for cell in line.strip().strip('|').split('|')]
        if not line.lstrip().startswith('|') or len(row) != 4:
            columns = {}
            continue
        if row[0] in ('对比项', '指标') and row[3] == '差值':
            columns = {cell[:2]: i for i, cell in enumerate(row[1:3], 1)}
            continue
        if columns.keys() != {'目标', '基线'}:
            continue
        if not (state := re.fullmatch(r'主线程\s+(sleep|running|runnable)\s+整窗', row[0])):
            continue
        sides = [re.fullmatch(r'(\d+(?:\.\d+)?)\s*ms', row[columns[side]]) for side in ('目标', '基线')]
        difference = re.fullmatch(r'(?:推算\s*)?([+-]?\d+(?:\.\d+)?)\s*ms', row[3])
        if not all(sides) or not difference:
            continue
        target, baseline = (Decimal(side[1]) for side in sides)
        delta = Decimal(difference[1])
        if target - baseline == delta:
            metric = '主线程整窗 ' + state[1]
            yield dict(common, kind='measurement', source='investigation_window_state_table',
                       metric=metric, topic='window_state:'+state[1], caliber='双侧调查报告整窗状态',
                       target=f'{target} ms', baseline=f'{baseline} ms', difference=f'{delta:+} ms',
                       frame_cause_confirmed=False)


def _investigation_facts(analysis, check, *, lock_groups=None, include_report_text=False, review_comparison=False):
    from .summary_answer import answer_html, answer_markdown
    from .summary_investigation_json import root_proves_frame_cause

    frames = analysis.get('frame_comparisons') or ()
    lock_groups = group_lock_work(frames) if lock_groups is None else lock_groups
    locked_intervals = {sample['investigation_id'] or sample['comparison_id']
                        for group in lock_groups for sample in group['samples']}
    intervals = {}
    target_frames = set()
    undispatched = set()
    for frame in frames:
        check()
        target = frame.get('target_frame') or {}
        observation = target.get('observation_id') or frame.get('target_observation_id')
        if observation:
            target_frames.add(observation)
        if frame['status'] == 'not_investigated':
            if observation:
                undispatched.add(observation)
            continue
        identity = frame.get('investigation_id') or frame.get('comparison_id') or frame['target_observation_id']
        interval = intervals.setdefault(identity, dict(record=frame, frames={}))
        if observation:
            interval['frames'][observation] = target.get('vsync_id')
        if not interval['record'].get('investigation_json') and frame.get('investigation_json'):
            interval['record'] = frame

    coverage = Counter()
    coverage['target_frames'] = len(target_frames)
    if undispatched:
        coverage['not_investigated'] = len(undispatched)
        coverage['intervals'] = 0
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
        if include_report_text or (not roots and not has_paired_lock and status in ('succeeded', 'partial')):
            markdown = record.get('answer_markdown')
            html = record.get('answer_html')
            excerpt = answer_markdown(markdown).strip() if markdown else ''
            if not excerpt and html:
                excerpt = '\n'.join(_saved_facts(answer_html(html)))
            if excerpt:
                coverage['with_investigation_text'] += 1
                states = (list(_reported_window_thread_states(excerpt, common))
                          if review_comparison and common['scope'] in ('paired_frame', 'comparable_stage') and comparisons else [])
                if states:
                    facts.extend(states)
                else:
                    if not include_report_text:
                        excerpt = _QUANTITY.sub('（数值未核验）', excerpt)
                    limit = 4000 if include_report_text else 800
                    excerpts.append(dict(common, kind='investigation_excerpt', observation=excerpt[:limit],
                                         excerpt_truncated=len(excerpt)>limit))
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
    return facts + (excerpts if include_report_text else _bounded_facts(excerpts, INPUT_BYTES//20)), dict(coverage, reason_codes=dict(delivery), target_frames_with_structured_evidence=len(frames_with_evidence),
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

    warnings = []
    def evidence_issue(message):
        if not version:
            raise ValueError(message)
        warnings.append(message)

    def entry(text, refs, limit):
        text = summary_wording(text.strip()) if isinstance(text, str) else ''
        if not text or len(text) > limit:
            raise ValueError(f'write a non-empty summary of at most {limit} characters')
        if (not isinstance(refs, list) or not refs or
                any(not isinstance(ref, str) or ref not in facts for ref in refs) or
                len(set(refs)) != len(refs)):
            evidence_issue('invalid operation summary evidence reference')
            refs = list(dict.fromkeys(ref for ref in refs if isinstance(ref, str) and ref in facts)) if isinstance(refs, list) else []
        bound = [facts[ref] for ref in refs]
        quantitative = [fact for fact in bound if fact.get('kind') != 'investigation_excerpt']
        if missing := _quantities(text) - _quantities(json.dumps(quantitative, ensure_ascii=False)):
            quantities = ', '.join(f'{amount} {unit}' for amount,unit in sorted(missing))
            evidence_issue(f'operation summary contains an unbound quantity ({quantities}) in refs {refs}. '
                             'Use exact evidence values, add the reference containing the value, or omit it.')
        finding = dict(text=text, refs=refs)
        if any('frame_cause_confirmed' in fact for fact in bound):
            confirmed = all(fact.get('frame_cause_confirmed') for fact in bound)
            finding['causality'] = '帧级因果已核实' if confirmed else '帧级因果未证实'
        return finding

    overview = entry(answer['overview'], answer['overview_refs'], 145)
    kinds = {fact.get('kind') for fact in facts.values()}
    overview_kinds = {facts[ref].get('kind') for ref in overview['refs']}
    if ('execution_coverage' in kinds and kinds & {'application_behavior', 'startup_state'}
            and not ('execution_coverage' in overview_kinds and overview_kinds & {'application_behavior', 'startup_state'})):
        evidence_issue('overview must cite both execution and application behavior evidence')
    if 'startup_frame_evidence' in kinds and 'startup_frame_evidence' not in overview_kinds:
        evidence_issue('overview must cite frame-prefix startup evidence for both available sides')
    if version and len({fact['operation'] for fact in facts.values()}) > 1:
        if len({facts[ref]['operation'] for ref in overview['refs']}) < 2:
            evidence_issue('version overview must cite evidence from at least two operations')
    if not isinstance(answer['items'], list) or (version and len(answer['items']) > 3):
        raise ValueError('invalid operation summary item count')
    items, topics = [], set()
    for item in answer['items']:
        if not isinstance(item, dict) or set(item) != {'text', 'claim', 'refs'}:
            raise ValueError('invalid operation summary item. Each item must be an object with only text, claim, and refs; '
                             'first_summary.items contains input prose, not the output format.')
        finding = entry(item['text'], item['refs'], 190)
        if len(finding['refs']) > 5:
            evidence_issue('keep each item focused: cite one primary evidence and at most four supporting facts')
        primary = facts[finding['refs'][0]] if finding['refs'] and finding['refs'][0] == item['refs'][0] else {}
        if not version and (primary.get('kind')=='investigation_excerpt' or
                            re.match(r'^(?:[Cc]odrax\s*(?:agent\s*)?)?调查(?:报告)?记录\s*[:：]',finding['text'])):
            raise ValueError('Integrate the observation into the related finding using its primary evidence; '
                             'cite the excerpt as support. An excerpt alone may qualify the overview.')
        if primary.get('kind') == 'frame_context':
            evidence_issue('operation summary uses top-level frame timing as a finding')
        if not _claim_supported(item['claim'], primary):
            evidence_issue(f"claim {item['claim']!r} is not supported by its first ref of kind {primary.get('kind')!r}. "
                             "Use measurement for a measurement, mechanism for root or preanalysis_root, "
                             "frame_cause for a confirmed root, behavior for a verified behavior difference, "
                             "or cite a report excerpt as supporting evidence.")
        if primary.get('kind')=='preanalysis_root' and primary.get('category') and primary.get('name'):
            finding['preanalysis_root']={'category':primary['category'],'name':primary['name']}
        if not version and (group:=primary.get('root_group_ref')):
            for ref in finding['refs'][1:]:
                support=facts[ref]
                membership=support.get('preanalysis_groups_by_frame')
                if (support.get('kind')=='investigation_excerpt' and membership and
                        not any(group in groups for groups in membership.values())):
                    raise ValueError('the excerpt and its preanalysis finding must share a target observation')
        if item['claim'] == 'measurement' and (metric := primary.get('metric')) and metric.casefold() not in finding['text'].casefold():
            evidence_issue(f'a measurement finding must name its measured metric (metric), not its caliber. '
                             f'Include {metric!r} verbatim for {finding["refs"][0]}.')
        if topic := primary.get('topic'):
            if topic in topics:
                raise ValueError('merge findings with the same primary topic into one focused item')
            topics.add(topic)
        finding['claim'] = item['claim']
        if primary.get('kind') == 'paired_lock':
            if any(facts[ref].get('kind') == 'paired_lock' and facts[ref]['topic'] != primary['topic']
                   for ref in finding['refs'][1:]):
                evidence_issue('a paired lock finding must cite only one lock mechanism group')
            finding['paired_lock'] = True
        affected = set()
        for ref in finding['refs']:
            fact = facts[ref]
            for record in (fact, fact.get('target'), fact.get('baseline')):
                if isinstance(record, dict):
                    affected.update(value for value, unit in _quantities(record.get('affected', '')) if unit == '帧')
        stated = {int(value) for value in re.findall(r'影响\s*(\d+)\s*帧', finding['text'])}
        if not stated <= affected:
            evidence_issue('operation summary reports affected frames without an affected-frame statistic')
        if finding['text'] in {previous['text'] for previous in items}:
            raise ValueError('operation summary repeats a finding')
        items.append(finding)
    if not version:
        paired={ref:fact for ref,fact in facts.items() if fact.get('source')=='native_frame_difference'}
        if paired and not any(
                _quantities(paired[ref]['difference']) <= _quantities(item['text'])
                for item in items for ref in item['refs'] if ref in paired):
            raise ValueError('explain the target-side contribution increase using a verified preanalysis frame pair')
        supporting_roots={ref for finding in items for ref in finding['refs'][1:]
                          if facts[ref].get('kind')=='preanalysis_root'}
        if any(len(item['refs'])==1 and item['refs'][0] in supporting_roots for item in items):
            raise ValueError('merge the repeated preanalysis finding into the item citing it as supporting evidence')
    overview_quantities = _quantities(overview['text'])
    if any(overview_quantities & _quantities(item['text']) for item in items):
        raise ValueError('operation summary repeats quantities from the overview in its findings')
    for item in items:
        if version and item['claim'] == 'investigation_observation' and not item['text'].startswith('调查记录：'):
            item['text'] = '调查记录：' + item['text']
    if warnings:
        warning = ' | '.join(dict.fromkeys(warnings))
        LOG.warning('stage=version_summary_composition status=published_with_warning reason=%s', warning)
        return dict(overview=overview, items=items, validation_warning=warning)
    return dict(overview=overview, items=items)


def _merge_sample_findings(items, facts):
    """Keep observations confined to one investigated frame under one finding."""
    merged = []
    samples = {}
    for item in items:
        evidence = [facts[ref] for ref in item['refs']]
        sample_keys = {
            (fact.get('investigation_id'), tuple(fact.get('frames', ()))) for fact in evidence
        }
        if len(sample_keys) == 1 and all(
                fact['kind'] in ('measurement', 'root', 'investigation_excerpt', 'frame_context')
                and not fact.get('frame_cause_confirmed') for fact in evidence):
            key, = sample_keys
            if key[0] and len(key[1]) == 1:
                if first := samples.get(key):
                    details = first.setdefault('sample_observations', [])
                    if item['text'] != first['text'] and item['text'] not in details:
                        details.append(item['text'])
                    first['refs'] = list(dict.fromkeys(first['refs'] + item['refs']))
                    continue
                samples[key] = item
        merged.append(item)
    return merged


def _preanalysis_roots(row):
    operation_statistics = row.get('operation_statistics') or {}
    evidence = row.get('operation_evidence') or {}
    groups = operation_statistics.get('retained_statistics') or evidence.get('preanalysis_statistics') or ()
    for group in groups:
        statistics = group['statistics']
        root = dict(kind='preanalysis_root', name=group['title'])
        if group.get('root_group_ref'):
            root['root_group_ref']=group['root_group_ref']
        if category := group.get('root_cause_id'):
            if category in ('unknown', 'content_submission_observed'):
                continue
            root['category'] = category
            if category=='cpu_supply':
                root['impact_caliber']='cpu_supply_loss_estimate'
        points = [item.get('function') for item in statistics.get('roots', ())]
        if functions := list(dict.fromkeys(point for point in points if point)):
            root['points'] = functions[:3]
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


def _planning_measurements(planning):
    from .operation_summary_tools import behavior_measurements
    batch_facts=[]
    checked=planning.get('checks') or {}
    for frame, batch in checked.items():
        measurement = behavior_measurements(batch)
        for sequence in measurement.get('sequence', ()):
            batch_facts.append(dict(kind='measurement', source='workbench_behavior_sequence',
                frames=[frame], metric='相邻行为点位间隔', layer=sequence['layer'],
                first=sequence['from'], second=sequence['to'], elapsed=f'{sequence["elapsed_ns"]/1e6:.6f} ms',
                event_indices=[sequence['first_event'],sequence['second_event']],
                caliber='帧窗口内同层同进程相邻已观测事件的时间差，仅表示先后顺序'))
        for item in measurement.get('observations', ()):
            if item['count']:
                batch_facts.append(dict(kind='measurement', source='workbench_behavior_batch',
                    scope='target_frame_window', frames=[frame], metric='操作行为事件数',
                    layer=item['layer'], category=item['category'], count=item['count'],
                    coverage=item['coverage'], caliber='目标帧窗口内已观察到的事件，仅限该层及类别'))
    return batch_facts


def _prepare_operation_summary(row, settings, check, *, has_baseline, investigation, source_inputs, diagnostics=False):
    evidence = row.get('operation_evidence') or {}
    if not has_baseline and not evidence.get('summary_html') and investigation is None:
        return None
    existing = evidence.get('operation_summary') or {}
    phase = 'first' if investigation is None else 'revised'
    if phase == 'first' and existing.get('phase') == 'revised':
        return None

    from .operation_execution_flow import operation_trace_comparable
    from .operation_behavior_report import jank_stage_distribution, render_behavior, stage_interval_label

    roots = list(_preanalysis_roots(row))
    executions = (evidence.get('execution_flow') or {}).get('executions') or ()
    saved = [] if roots and executions else [
        dict(kind='preanalysis', observation=text) for text in _saved_facts(evidence.get('summary_html',''))]
    if executions:
        durations = []
        covered_count = paired_count = similar_covered_count = 0
        for execution in executions:
            covered = operation_trace_comparable(execution)
            covered_count += covered
            if not (duration := execution.get('duration_comparison')):
                continue
            paired_count += 1
            if duration['suspected']:
                delta = duration['delta_ns']
                durations.append(dict(target=f'{duration["target_ns"]/1e9:.3f} 秒',
                    baseline=f'{duration["baseline_ns"]/1e9:.3f} 秒', delta=f'{delta/1e9:.3f} 秒',
                    direction='目标用时更短' if delta < 0 else '目标用时更长', magnitude=f'{abs(delta)/1e9:.3f} 秒'))
            elif covered and duration.get('trace_coverage_complete', True):
                similar_covered_count += 1
        execution_fact = dict(kind='execution_coverage', step=1,
            covered_operations=covered_count,
            missing_executions=dict(Counter(execution.get('missing_side') for execution in executions
                                            if execution.get('reason') == 'missing_execution')),
            suspected_duration_differences=durations)
        if paired_count:
            execution_fact['duration_comparison'] = dict(
                paired_count=paired_count, similar_covered_count=similar_covered_count, flagged_count=len(durations))
        stages = dict.fromkeys(
            unescape(re.sub(r'<[^>]+>', '', label))
            for execution in executions for stage in execution.get('stages', ())
            if (label := stage_interval_label(stage)))
        behavior = render_behavior(executions, application_checks=[], comparison_details=[])
        saved[:0] = [execution_fact, dict(kind='application_behavior', step=2, common_stages=list(stages),
            differences=_saved_facts(''.join(behavior)),
            complete_executions=sum(bool(execution.get('event_scope_complete')) for execution in executions))]
        if has_baseline and (distribution := jank_stage_distribution(executions)):
            saved[1]['jank_stage_distribution'] = distribution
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
    planning = (investigation or {}).get('operation_planning')
    if planning:
        frames = investigation.get('frame_comparisons') or ()
        checked = planning.get('checks') or {}
        saved.insert(0, dict(kind='preanalysis', observation=(
            f'操作中共有 {len(frames)} 帧进入调查候选。'
            f'其中 {sum(frame["status"] == "succeeded" for frame in frames)} 帧完成单帧诊断，'
            f'{sum(frame["status"] == "not_investigated" for frame in frames)} 帧未派发单帧诊断。'
            f'工作台收到 {len(checked)} 个帧窗口的批查回执，'
            '单帧根因的适用范围以原帧证据为准。')))
        if gaps:=planning.get('preanalysis_groups_without_diagnosis'):
            saved.append(dict(kind='preanalysis',observation='以下预分析分组缺少已诊断代表，原因有待核实。',groups=gaps))
    lock_groups = group_lock_work((investigation or {}).get('frame_comparisons') or ())
    deep, coverage = (_investigation_facts(investigation, check, lock_groups=lock_groups, include_report_text=True,
                                           review_comparison=has_baseline)
                      if investigation is not None else ([], {}))
    single_side_wait_quantities = set()
    if any(fact.get('source') == 'investigation_window_state_table' and fact['topic'] == 'window_state:sleep'
           for fact in deep):
        comparison_roots = []
        for root in roots:
            target = root.get('target', {}).get('recorded_impact')
            baseline = root.get('baseline', {}).get('recorded_impact')
            if root.get('category') == 'sleep_dependency' and bool(target) != bool(baseline):
                single_side_wait_quantities.update(_quantities(target or baseline))
            else:
                comparison_roots.append(root)
        roots = comparison_roots
    saved.extend(roots)
    if planning:saved.extend(_planning_measurements(planning))
    groups_by_frame={(frame.get('target_frame') or {}).get('observation_id') or frame.get('target_observation_id'):groups
                     for frame in (investigation or {}).get('frame_comparisons',()) if (groups:=frame.get('preanalysis_root_groups'))}
    for fact in deep:
        if membership:={key:groups_by_frame[key] for key in fact.get('frames',()) if key in groups_by_frame}:
            fact['preanalysis_groups_by_frame']=membership
    paired_facts=[]
    mechanisms=set()
    pairs=evidence.get('preanalysis_pair_differences',())
    for pair in sorted((p for p in pairs if 'delta_ns' in p),key=lambda p:-p['delta_ns']):
        mechanism=(pair['metric'],pair['function'],pair['state'])
        if mechanism in mechanisms:continue
        mechanisms.add(mechanism)
        paired_facts.append(dict(kind='measurement',source='native_frame_difference',scope='matched_frame',
            metric=pair['metric'],function=pair['function'],state=pair['state'],
            target_frame=pair['target_frame'],baseline_frame=pair['baseline_frame'],
            target_vsync=pair['target_vsync'],baseline_vsync=pair['baseline_vsync'],
            target=f'{pair["target_ns"]/1e6:.6f} ms',baseline=f'{pair["baseline_ns"]/1e6:.6f} ms',
            difference=f'{pair["delta_ns"]/1e6:+.6f} ms',caliber='配对帧内同一机制的贡献耗时，基线缺失同类观测按零计'))
    for pair in pairs:
        if states:=pair.get('state_deltas_ns'):
            paired_facts.append(dict(kind='measurement',source='paired_state_deltas',
                target_frame=pair['target_frame'],baseline_frame=pair['baseline_frame'],
                target_vsync=pair['target_vsync'],baseline_vsync=pair['baseline_vsync'],
                differences={state:f'{delta/1e6:+.6f} ms' for state,delta in states.items()},
                caliber='帧对调度状态耗时差，目标减基线'))
    saved_facts = _bounded_facts(saved, INPUT_BYTES//5) + _bounded_facts(paired_facts, INPUT_BYTES//5)
    priority = {'paired_lock': 0, 'measurement': 1, 'root': 2, 'frame_context': 3}
    structured = sorted((fact for fact in deep if fact['kind'] != 'investigation_excerpt'),
                        key=lambda fact: (priority[fact['kind']], not fact.get('frame_cause_confirmed')))
    excerpts = _bounded_facts((fact for fact in deep if fact['kind'] == 'investigation_excerpt'), INPUT_BYTES//4)
    deep_facts = _bounded_facts(structured, INPUT_BYTES//2 - sum(
        len(json.dumps(fact, ensure_ascii=False).encode('utf-8')) + 24 for fact in excerpts)) + excerpts
    facts = {f'F{i}': dict(fact, allowed_claims=[claim for claim in ('measurement','mechanism','frame_cause','behavior','investigation_observation')
                                              if _claim_supported(claim, fact)])
             for i, fact in enumerate(saved_facts + deep_facts, 1)}
    payload = dict(schema=EVIDENCE_SCHEMA, scope='operation_comparison' if has_baseline else 'single_operation',
                   phase=phase, facts=facts, investigation=coverage,
                   omitted_facts=len(saved) + len(paired_facts) + len(deep) - len(facts))
    tools=[]
    if has_baseline and settings:
        from .operation_summary_tools import evidence_tools
        tools,inventory=evidence_tools(row,investigation,deep,facts,check,source_inputs)
        if tools:payload['evidence_lookup']=inventory
    first_summary = existing.get('first_summary')
    if phase == 'revised':
        if existing.get('phase') == 'first' and existing.get('overview'):
            first_summary = dict(overview=existing['overview']['text'],
                                 items=[item['text'] for item in existing['items']])
        if first_summary:
            if single_side_wait_quantities:
                # Keep the published first draft intact. Exclude its one-sided wait
                # figures from the context used to draft the paired comparison.
                overview = first_summary['overview']
                payload['first_summary'] = dict(
                    overview='' if _quantities(overview) & single_side_wait_quantities else overview,
                    items=[text for text in first_summary['items']
                           if not _quantities(text) & single_side_wait_quantities])
            else:
                payload['first_summary'] = first_summary
    model = model_identity(settings) if settings else None
    identity = stable_id('operation-summary', (POLICY, model, payload))
    prompt = _PROMPT+_OPERATION_SYNTHESIS+EVIDENCE_GUIDE+_STYLE_EXAMPLES+(_EVIDENCE_LOOKUP_PROMPT if tools else '')
    prompt += ('\n操作总结只写证据直接支持的观测和结论，省略推测、待复核、待确认和其他不确定表述。'
        '总述只引用实际使用的证据。可以用 investigation_excerpt 陈述报告记载的观察和原有数值，'
        '只在直接证据成立时写因果。') + _OPERATION_EDITORIAL_REVIEW
    prepared = dict(payload=payload, prompt=prompt, input_id=identity, tools=tools, first_summary=first_summary,
                    lock_groups=lock_groups, excerpts=excerpts, model=model)
    if diagnostics:
        included = {id(fact) for fact in (*saved_facts, *deep_facts)}
        prepared['omissions'] = [
            {key:fact[key] for key in ('kind','topic','metric','investigation_id','frames') if key in fact}
            for fact in (*saved, *paired_facts, *deep) if id(fact) not in included]
    return prepared


def inspect_operation_summary(row, settings, check, *, has_baseline, investigation):
    prepared = _prepare_operation_summary(row, settings, check, has_baseline=has_baseline,
                                          investigation=investigation, source_inputs=None, diagnostics=True)
    if prepared:
        return {key:prepared[key] for key in ('payload', 'prompt', 'input_id', 'omissions', 'model')}
    return None


def compose_operation_summary(row, settings, check, *, has_baseline, investigation=None, source_inputs=None,
                              force=False, request_observer=None):
    from .summary_agent import request_report_json
    from .summary_llm import InvalidSummaryResponse

    prepared = _prepare_operation_summary(row, settings, check, has_baseline=has_baseline,
                                          investigation=investigation, source_inputs=source_inputs,
                                          diagnostics=request_observer is not None)
    if prepared is None:
        return row
    evidence = row.get('operation_evidence') or {}
    existing = evidence.get('operation_summary') or {}
    identity = prepared['input_id']
    if not force and existing.get('input_id') == identity:
        return row
    payload = prepared['payload']
    facts, phase, coverage = (payload[key] for key in ('facts', 'phase', 'investigation'))
    first_summary = prepared['first_summary']
    excerpts = prepared['excerpts']
    tools = prepared['tools']
    prompt = prepared['prompt']
    if request_observer is not None:
        request_observer({key:prepared[key] for key in ('payload', 'prompt', 'input_id', 'omissions', 'model')})

    if investigation is not None:
        evidence = dict(evidence, codrax_lock_groups=prepared['lock_groups'])
    attempt = dict(phase=phase, status='unavailable', investigation=coverage)
    summary = None

    def publish_answer(answer):
        try:
            return _validate(answer, facts)
        except ValueError as error:
            attempt['validation_warning'] = str(error)
            LOG.info('stage=operation_summary_composition phase=%s status=published_with_warning reason=%s', phase, error)

        def entry(text, refs):
            return dict(text=text.strip() if isinstance(text, str) else '',
                        refs=list(dict.fromkeys(ref for ref in refs if isinstance(ref, str) and ref in facts))
                        if isinstance(refs, list) else [])

        overview = entry(answer.get('overview'), answer.get('overview_refs'))
        items = []
        if isinstance(answer.get('items'), list):
            for item in answer['items']:
                if isinstance(item, str):
                    item = dict(text=item)
                if isinstance(item, dict) and (finding := entry(item.get('text'), item.get('refs')))['text']:
                    items.append(finding)
        if not overview['text']:
            if items:
                overview = items.pop(0)
            elif existing.get('overview'):
                overview = dict(existing['overview'], refs=[])
                items = [dict(item, refs=[]) for item in existing['items']]
            elif excerpts:
                text = '调查报告观察：' + excerpts[0]['observation']
                overview = dict(text=text, refs=[ref for ref, fact in facts.items()
                                                if fact['kind']=='investigation_excerpt'][:1])
            else:
                overview = dict(text='本次操作的统计见下方。', refs=[])
        return dict(overview=overview, items=items)

    if not settings:
        attempt['reason_code'] = 'summary_model_unavailable'
    else:
        try:
            summary = asyncio.run(request_report_json(settings, prompt,
                                                      payload, check, max_tokens=OPERATION_OUTPUT_TOKENS, repair_validation=True,
                                                      max_tokens_after_truncation=OPERATION_REPAIR_OUTPUT_TOKENS,
                                                      temperature=0, validate=publish_answer,
                                                      **({'evidence_tools':tools} if tools else {})))
        except native_unit.NativeUnitCancelled:
            raise
        except InvalidSummaryResponse as error:
            check()
            attempt['reason_code'] = 'summary_response_rejected'
            attempt['reason'] = str(error)
            LOG.warning('stage=operation_summary_composition phase=%s status=rejected reason=%s', phase, error)
        except Exception as error:
            check()
            attempt.update(reason_code='summary_request_failed',error_type=type(error).__name__)
            LOG.warning('stage=operation_summary_composition phase=%s status=unavailable error_type=%s',
                        phase, type(error).__name__)
    check()
    if summary is None:
        attempt.setdefault('reason_code','summary_endpoint_unavailable')
        return dict(row, operation_evidence=dict(evidence, operation_summary=dict(existing, last_attempt=attempt)))
    # Removing a qualifier alone would turn a speculative sentence into a factual claim.
    uncertainty = re.compile(r'(?<!等)待(?:进一步)?(?:复核|核实|核对|核查|确认|查证|验证|排查|定)|尚待|'
                             r'未(?:确认|核实|证实|判定|验证)|'
                             r'(?:无法|未能|不能)(?:确认|核实|证实|判定|确定|排除|判断|核对|验证)|'
                             r'证据不足|不确定|疑似|推测|可能|猜测|尚不明确|未知')
    for finding in (summary['overview'], *summary['items']):
        finding['text'] = ''.join(sentence for sentence in re.split(r'(?<=[。！？；!?;])|\n', finding['text'])
                                  if sentence.strip() and not uncertainty.search(sentence)).strip()
    summary['items'] = _merge_sample_findings([item for item in summary['items'] if item['text']], facts)
    if not summary['overview']['text']:
        summary['overview'] = (summary['items'].pop(0) if summary['items'] else
                               dict(text='本次操作的统计见下方。', refs=[]))
    cited = dict.fromkeys(ref for finding in (summary['overview'], *summary['items']) for ref in finding['refs'])
    supplemental_evidence = {ref:facts[ref] for ref in cited if ref.startswith('T')}
    return dict(row, operation_evidence=dict(evidence, operation_summary=dict(
        summary, phase=phase, input_id=identity, last_attempt=dict(attempt, status='succeeded'),
        **({'validation_warning': attempt['validation_warning']} if 'validation_warning' in attempt else {}),
        **({'supplemental_evidence': supplemental_evidence} if supplemental_evidence else {}),
        **({'first_summary': first_summary} if first_summary else {}))))


def compose_version_findings(rows, settings, check):
    """Synthesize shared slow points from the same accepted operation evidence."""
    if not settings:
        return '', None
    saved, prior = [], []
    for row in rows:
        check()
        analysis = row.get('agent_analysis')
        revision = (row.get('operation_evidence') or {}).get('operation_summary') or {}
        if not revision.get('overview'):
            continue
        evidence, _ = _investigation_facts(analysis or {}, check)
        evidence.extend(_preanalysis_roots(row))
        if planning:=(analysis or {}).get('operation_planning'):
            evidence.extend(_planning_measurements(planning))
        operation = row['atom_scene_operation']
        if evidence:
            saved.extend(dict(fact, operation=operation) for fact in _bounded_facts(evidence, INPUT_BYTES//12))
            if not revision.get('validation_warning'):
                prior.append(dict(operation=operation, overview=revision['overview']['text'],
                                  findings=[item['text'] for item in revision['items']]))
    facts = {f'F{i}': fact for i, fact in enumerate(_bounded_facts(saved, INPUT_BYTES//2), 1)}
    if not facts:
        return '', None
    try:
        summary = asyncio.run(request_version_findings(settings, facts, prior, check))
    except native_unit.NativeUnitCancelled:
        raise
    except Exception as error:
        check()
        LOG.warning('stage=version_summary_composition status=unavailable error_type=%s', type(error).__name__)
        return '', None
    if not summary:
        return '', None
    items = ''.join(f'<li>{escape(item["text"])}</li>' for item in summary['items'])
    html = '<section lang="zh-CN"><p>'+escape(summary['overview']['text'])+'</p>'+(
        '<ol>'+items+'</ol>' if items else '')+'</section>'
    return html, summary.get('validation_warning')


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
本次生成版本总结，正文最多三条。每条证据的 operation 标识所属操作。prior 是操作总结，只用于了解上下文。
shared_measurements 列出同指标、同口径、同方向且各有实测证据的操作。总述先交代有实测支持的共性，
直接指出具体指标和有实测的操作数量或名称，只允许列出该组 operation_refs 的操作。
额外操作只有已保存的根因统计时，按对应范围陈述观察，不能纳入共同实测的范围。
如果没有共同实测，说明各操作共同观察到的现象及它的证据类型。
正文讲共同点和少量场景特有差异，每项只写一次。涉及跨操作共性时引用各操作的证据。
不把样本内的观察扩展成整个版本的根因。
整体操作用时、帧长和丢帧计数差不能单独成条。"""
    return await request_report_json(settings, prompt,
        dict(schema=EVIDENCE_SCHEMA, scope='version', facts=facts,
             shared_measurements=shared_measurements, prior=_bounded_facts(prior, INPUT_BYTES//8)),
        check, max_tokens=1300, temperature=0, repair_validation=True,
        validate=lambda answer: _validate(answer, facts, version=True))
