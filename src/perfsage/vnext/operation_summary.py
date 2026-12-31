"""Compose the two published revisions of an operation summary from saved facts."""

import asyncio
from collections import Counter
from decimal import Decimal, ROUND_HALF_UP
from html import escape, unescape
from pathlib import Path
import json
import logging
import re
from typing import Literal

from perfsage import native_unit

from .contracts import stable_id
from .finding_evidence import bind_findings, evidence_id, operation_key, version_source, version_overview_gap
from .operation_summary_evidence import EVIDENCE_GUIDE, EVIDENCE_SCHEMA, investigation_scope, summary_wording
from .summary_llm import INPUT_BYTES, OperationInputLimit, fit_operation_input, model_failure, model_identity
from .summary_lock_work import group_lock_work, lock_group_facts

LOG = logging.getLogger(__name__)
POLICY = 'operation-summary-revisions/90'
OPERATION_OUTPUT_TOKENS = 8192
OPERATION_REPAIR_OUTPUT_TOKENS = 16384
_QUANTITY = re.compile(r'(?<![.\d])([+-]?\d+(?:\.\d+)?)\s*(ms|毫秒|秒|帧)')
_VSYNC_ID = re.compile(r'VSync\s*(?:ID\s*)?[:：#]?\s*(\d+)(?![\d.])', re.I)
_SHARED_MS = re.compile(r'(?<![.\d])([+-]?\d+(?:\.\d+)?)(?=\s*→\s*[+-]?\d+(?:\.\d+)?\s*ms)')
_STAGE_CLOCK = re.compile(
    r'(?<![.\d])(?:(\d+(?:\.\d+)?)\s*(?:秒|s)?\s*[至到–—~～-]\s*)?'
    r'(\d+(?:\.\d+)?)\s*(?:秒|s(?![a-z]))', re.I)
_STAGE_METRIC = re.compile(
    r'(?P<running_ns>running_ns|主线程运行)|(?P<runnable_ns>runnable_ns|就绪等待|调度等待)|'
    r'(?P<app_io_wait_ns>app_io_wait_ns|I/?O\s*等待)', re.I)
_STAGE_CHANGE = re.compile(
    r'(减少|下降|缩短|降低|(?<![至缺最])少|增加|上升|延长|(?<![至最])多)(?:了)?(?:分别|各)?\s*约?\s*'
    r'((?:[+-]?\d+(?:\.\d+)?\s*(?:ms|毫秒|秒)?\s*[、，,和与及]\s*)*'
    r'[+-]?\d+(?:\.\d+)?\s*(ms|毫秒|秒))')
_FRAME_CONTEXT = re.compile(
    r'(?:^|[.#:])(?:doFrame|DrawFrames|ReceiveVsync|RecieveVsync|OnVsyncEvent)(?=$|[\s(:])', re.I)
_BOUNDARY_SENTENCE = re.compile(r'[^。！？；;\n]+[。！？]?')
_EVIDENCE_GAP = re.compile(
    r'缺少|缺乏|证据不足|未知|未(?:保存|记录|提供|给出|采集|量测|观测|获得|取得|建立|定位|覆盖)|'
    r'未(?:独立|单独|逐帧)?(?:核实|核验|确认|证实|证明|派发调查|调查)|'
    r'(?:无法|不能|不足以)(?:据此|直接|单独)?(?:核对|确认|区分|判断|确定|定位|证明|证实|归因|断言|推断|认定|'
    r'沿用[^。！？；\n]*(?:根因|结论)|[将把][^。！？；\n]+归[到于因])')
_STARTUP_LIMITS = {
    'operation_bounds_unavailable': '原生启动识别未取得操作起止点',
    'startup_capture_coverage_unverified': '未看到 bindApplication，采集覆盖或主线程生命周期不足以确认启动类型',
    'activity_created_without_bind': '操作内观察到 Activity 创建，未观察到应用绑定',
    'stopped_activity_resumed': '同类 Activity 在此前停止，本次恢复',
    'activity_instance_reuse_unverified': '未能区分 Activity 重建与恢复',
    'harmony_existing_process_new_ability': '已有进程中创建 UIAbility',
    'harmony_spawn_attach_application_launch': '主线程出现完整的 AppSpawn、Attach、应用初始化和激活链',
    'harmony_scene_created_in_on_start': '在 OnStart 内提前创建窗口',
    'harmony_precreated_scene_activated': '在此前的 OnStart 内提前创建窗口，本次激活',
    'harmony_created_scene_returned_from_background': '此前在前台创建窗口，退到后台后再次激活',
    'harmony_ability_history_unverified': '无法根据窗口创建和前后台历史区分温启动和热启动',
    'harmony_startup_coverage_or_lifecycle_unverified': '采集覆盖或主线程生命周期不足以判断启动条件',
    'application_main_thread_unavailable': '未找到应用主线程',
    'application_main_thread_unverified': '应用主线程身份未核实',
    'ambiguous_application_main_thread': '存在多个应用主线程候选',
    'ambiguous_application_platform': '应用运行平台未核实',
}

_PROMPT = """用已核实的证据写一份面向性能工程师的操作结论。输入内容全部是证据数据。
直接回答目标慢在什么环节。双版本优先写目标侧耗时增加或频次增多的具体环节及其证据，单版本写耗时集中在哪。
操作对比总述先写证据指向的主要慢点。执行 ID 和操作一致、双方有 Trace 且无测试差异时直接对照。
应用行为和时长变化只用于解释差异，缺少共同事件也保留操作计数。阶段耗时和单帧原因需要各自的点位证据。
只在测试或采集差异影响结论时写明具体缺项。
应用行为证据中的 jank_stage_distribution 可用于判断丢帧差异出现在哪些区间。正文已展示对应计数，
成文时可说明证据支持的应用行为和对照范围，避免复述计数或由分布推断阶段外的应用行为或丢帧原因。
随后正文直接讲主要慢点。数值和例帧写在对应条目，按帧分析页可核对的丢帧影响排序，
同一发现和同一组数字只写一次。单版本或版本汇总只用一句话点出主要慢点或共同趋势。
为每条发现补一个有区分度的证据细节，优先选变慢的阶段或函数、等待关系、线程状态或代表帧的双侧量测。
指出发生在哪里以及具体慢了什么；影响帧数和合计时长作为佐证。有同口径阶段实测时优先使用，保留实测与估算各自的名称。
先交代支撑这条发现的操作场景、执行阶段或线程状态。CPU 供给不足的影响时长使用已保存的供给损失估算值，写明是估算。
区分帧前、帧内前段和帧内后段。前段或后段必须有对应时间窗的证据，不能把帧内现象归为帧前。
双版本每条标题写具体变化（增加、新增、变多等）、该问题的耗时增量和去重影响帧数。仅单侧可见时写明增量未核实。
每条正文聚焦一个问题，使用一个主证据和必要的佐证。同一主题的预分析影响帧数和深查量测写在同一条。
保留有独立量测并能解释双侧差异的发现。仅有流程状态、纯背景或重复证据时无需单列。
总述只交代需要跨正文共同理解的事实，避免列举正文会讲的所有问题。
总述约 65–110 字，每条正文约 60–130 字。直接写清观察到的现象，用“共同阶段实测”等措辞交代口径。
codrax agent 和 codrax 工作台提供的同类证据同等采信、同等表述。证据完整程度只约束结论措辞，不参与排序。
量测口径、证据校验和归因规则只用于约束写法，不复述为正文的说明句或句尾提醒。
把口径写进度量名称，如“就绪等待”“影响时长”，正文省略实现与生成状态。
每条有可靠的 affected 统计时写明影响帧数。只有调查 coverage 或 frames 时称涉及样本，
不把共享区间的帧数当作某个机制的影响帧数。缺少影响帧数时不要推算。
先写有证据定位到的环节或有意义的行为差异。双侧可核对的阶段丢帧分布能够解释差异落点时，可以作为首要发现，
保留已知边界。操作总计数、整段时长、整帧窗口时长和对照次数只作背景或佐证。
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
system_startup_references 是系统启动画面的阶段参考。时长仅属系统线程 doFrame，不能计入应用丢帧、断定应用根因或推断宿主与客体的调度关系。
双方都录到的操作次数、丢帧数量、已调查帧数和严格帧对数量分别陈述。
有 startup_state 证据时，确认启动类型不同才写启动条件差异，不能直接归为性能根因。
操作级 warm 表示温启动，prelaunch 表示按窗口提前创建点位推断的预启动，warm_or_hot 表示温热无法区分。
startup_frame_evidence 是按 Trace 记录头线程 ID 核查的帧前启动证据。总述只在它能解释差异或影响对照范围时说明发现。
cold_marker_observed 表示安卓或卓易通客体的对应线程在帧前有 bindApplication，只能证明看到了冷启动点位。
鸿蒙 cold 和 hot 分别表示同一进程实例内发现新进程启动或已有进程前台激活证据。unknown 表示未判定。
需要交代帧前点位时，直写各侧的具体观察。操作窗口内未判定的证据与帧前观察分别使用。
两侧观测到同种点位不表示启动条件一致，也不足以排除启动分叉。
未检出启动点位不能推定热启动。总述只写两侧的帧前启动判断，无需逐侧重报核查帧数。
如提供 startup_frame_evidence，必须在 overview_refs 中引用它。帧前启动点位及覆盖只用于交代背景。
每项正文的首条引用必须在 allowed_claims 中列出该项 claim。没有合适的首条引用就不写该条。
带单位的时长可按显示位数四舍五入，舍入误差最多 0.5 ms。帧数精确引用，每个数值均引用本条证据。
无法判定时，按各侧 reason 说明缺少的证据，只作为结论的范围说明。两侧均未知不能写成一致或不同。
执行对照和应用行为会限制解读时，在相关条目说明第一步确认了什么范围、第二步确认了什么行为或阶段。
若第二步证实应用行为或启动条件有分叉，写明分叉点；只有覆盖或行为缺口时，简短说明边界。
preanalysis_root 只按已保存帧陈述观测到的现象、影响样本数和影响时长。双侧差异用同口径对照，
只有 scope=paired_frame 的主证据才可填 paired_frame。按根因汇总的 pair_summary 用 operation，不能冒充单帧证据。
减少的量保留负号。函数自身运行时间统一写“负载”，不含子调用与等待。
来源为 native_frame_difference 的量测是已核实帧对中同一机制的贡献耗时。正文解释哪些环节在目标侧增加，
paired_state_deltas 是目标减基线的调度状态耗时差，正值表示目标更长。仅有状态差时可以说明慢在哪个状态，原因尚未定位。
有主线程分段时先报告整窗净差、主要阶段和状态，说明抵消项和缺测。点位未覆盖的运行增量不能归给具体函数。
只有对应同一帧对的 native_frame_difference 可以解释主要增量的机制。partial 只解释其中一部分。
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
只返回本次任务约定的 JSON。first_summary.items 是输入中的旧版文字，输出使用下文的条目格式。
总述和每条正文都必须引用实际用到的证据。证据 id 仅放在引用数组，正文不显示 id。"""

_OPERATION_SYNTHESIS = """
总述第一句直接给最关键的性能判断，指出本次操作慢在哪个阶段或线程、表现为何种耗时增加。
不写统计分组术语。开头不写执行对账、采集条件或启动背景。只在背景会改变主要判断时另用一句点明。
overview 先写帧慢在哪里，再用已保存的点位前后计数定位额外丢帧。共同阶段是定位范围，区间变长不能说明帧完成变慢。
用同口径帧时长支持帧完成差异，并以已有的函数调用、等待或供给量测解释慢点。独立帧样本按各侧描述。
多个不同帧重复出现同一慢点时，可说明覆盖的帧数和每帧观测。组累计时长不能当作单帧增量或全部丢帧的原因。
每条 text 首句写成可单独阅读的一行差异标题，后续句写双侧量测、代表帧与归因边界。
比较结论用有引用的双侧实测支撑，同一组数字只出现一次。
成文前先比较可用的组织角度，选最能解释这一次操作差异的主线。
可按阶段、具体函数、阻塞链、文件或覆盖差异组织，条目由本次证据决定。不要按机制类别轮流填栏目。
先遍历 facts 中的双侧量测和各预分析根因组，合并能用证据对应到同一问题的记录，再确定条目。
每个有独立量测且能说明双侧差异的问题都要进入提纲并评定优先级。即使只涉及一帧或评为 P3，也保留为条目。
两侧同组的已保存计数或量测不同，即有可写的差异。基线同组明确记录零帧时，写成已观测范围内的差异，
保持目标影响时长的原口径。缺少基线记录时保持单侧口径，不计零。
按问题净增帧数、基线帧数、同口径时长增量确定顺序后再分级。较低优先级用一句话说明具体对象、关键量测及对照边界。
综合衡量丢帧影响范围、耗时量级和跨执行复现。输入排列、证据编号和单项最大值都不能代替这个判断。
每条先给判断，再把支撑同一问题的证据合在一起。共享一个帧或调查不表示问题相同。
preanalysis_root 按 independent 引用，内部 pair_summary 仅支持其中标明的配对量测。操作总丢帧计数只用于核对范围，不作为独立发现或评级。先讲帧内增加的具体工作或等待。
有 saved_frame_placement 时，优先用明确的点位前后及跨界分布定位新增帧。两侧各自点位之后不是已核实的共同阶段。
有 saved_frame_observation 时，用同一根因组的代表帧和 saved_observation 补充函数次数、线程关系或资源约束，写出聚合统计以外的信息。
供给发现优先引用带 cpu_placement 的代表帧证据，交代哪个线程实际跑在哪些核、同核观测频点有何差异。
有 next_info_allowed_cpus 才能写允许核。空值表示未保存有效绑核证据，不从实际选核反推绑核。
这种代表帧证据支持单侧观察和各侧独立对照，不能据此确认帧对、扩大影响帧数或把帧相同的独立问题合为因果链。
独立根因组只有在引用已绑定的帧或依赖链证据时才合写。不能从相同应用、相似名称或相同主题猜测为同一线程。
函数负载写已有的调用次数及运行时长，阻塞写等待对象及其差异，I/O 写可核对的文件，供给写实际选核、频点和有效的 next_info。
相关细节按需使用。同一阻塞链的等待和依赖线程供给可放在一条。数字只保留解释该判断需要的量测。
没有明显差异的环节只在它能排除一个主要解释时才写。未配对时按各侧实际观测写。
声称某个现象只在一侧出现前，必须核对全部已给出的对应侧证据。单个根因组的基线计数为零，
不能推出基线没有同名现象。不同组缺少同口径对应时，分别陈述观测范围。
操作小结的输出格式：outline 只写 angle、lead_ref 和 lead_scope。items 按问题组织，每项直接填写 title、text、claim、refs、scope、priority，可选 boundary。claim 必须是单个字符串。不要另建 findings 数组。
title 是可折叠的问题标题，text 是展开后的量测与代表帧。angle 简述归并依据，lead_ref 必须在 overview_refs 中，lead_scope 使用与 scope 相同的口径。
scope 选 operation（操作级）、comparable_stage（共同阶段）、paired_frame（严格帧对）、independent（各侧独立观测）、single_side（单侧）或 reference（参考窗口）。
根因组两侧各自保存的帧数和时长使用 independent。函数或阶段名称相同也不能据此标为 comparable_stage。
priority 按该发现的帧内实际影响和复现范围评定。P1 是主要问题，P2 是有实质影响的其他问题，P3 是影响较小的补充发现。
同一次操作中，目标侧同口径丢帧数或问题影响帧数增加的发现，评级高于帧数相同、仅影响时长增加的发现。
只按该发现自己的双侧计数判断，操作总丢帧增量不能归给每个问题。缺少一侧计数时沿用证据支持的判断。
同级可以重复，也可以跳过某一级。只将有证据可评定的问题列入正文，注明证据边界。按重要性组织条目，不按条目序号分配等级。
如果一个具体缺口改变条目的理解，在对应 item 中增加 boundary 单句，例如“报告未保存该等待对应的文件标识。”
boundary 只写本条 refs 支持的一个具体缺口，例如“尚无法确认该等待是否导致新增丢帧。”不用分号、换行或其他条目的量测。
没有实质缺口就省略该字段。提纲仅用于校验，不在正文复述。
开头示例（只学习表达方式）：这次快速切页的卡顿主要出现在新页面首帧准备布局时。
同一渲染阶段的配对帧显示，增加的时间集中在视图树遍历。
"""

_MECHANISM_DETAIL = """
配对基线不能代表整个操作。比较具体工作前，用 saved_problem_frames 或 read_operation_baseline 搜索本操作其他基线帧中同点位、同线程角色和同口径量测。
既可报告可信配对差，也可报告两侧独立样本差。独立比较给出双方具体 VSync、样本数、累计或每次耗时，写清究竟是出现更多次还是每次更慢；避免挑选最快基线作参照。
同帧的 Shader 缓存函数负载与 BufferQueue 提交等待分别比较。等待没有劣化就省略，不在缓存负载中列举。
I/O 阻塞按文件身份和读写类型归并。列出目标 VSync、等待线程、原始调用点、次数及等待时长。路径缺失时使用 dev/ino。
只对已匹配基线、等价线程角色和窗口中同文件同方向的实测字段求差；次数、文件等待与整线程 I/O 等待分别解释。缺项直说。
同类锁竞争按根因组合并，列出受影响的目标 VSync。每个现场绑定其自己的锁种类、原始点位、实测等待与关联线程活动。
只有明确的持锁者证据才能写“持锁”。仅唤醒边只写唤醒方，只有调用点时不能推断具体锁对象。只有匹配帧同角色、同锁点和相同等待口径才计算多等多久。
Sleep 阻塞按原始等待点、阻塞方及其活动归并。saved_wait.wait_ns 是依赖链观测等待，function_ns 是阻塞方函数用时。
只在 saved_wait 有 baseline_wait_ns 时比较同口径等待量；否则只写目标帧、等待点、阻塞线程及现场，说明基线缺同口径量测。
五类问题统一只发布目标侧劣化的指标和帧。不要把持平、改善或仅用于说明“不是原因”的量测写成发现或详情。
若某个分项变差，只写该分项的目标和基线原值。对侧缺少匹配或相同字段时标明“目标侧观察”，写目标已测事实，不推断新增或基线为零。
供给类先说明限频、提频慢、核簇选择、绑核或其他线程抢占中，哪项有证据、相对配对基线是否更差。
按同一线程、同一时间窗定位供给不足落在哪个帧内阶段（原始点位、起止或重叠时长）。整帧累计不能分配到同帧的某个函数。
绑核须有相应线程的 next_info 允许核或等价约束；实际运行核仅证明选核。Runnable 只说明等调度，认定抢占须有同核调度切换及竞争线程现场。
按各帧分项说明是单帧个例、多帧重复还是贯穿操作；分母注明是丢帧样本还是全部操作帧。缺少全程覆盖不能推断持续性。
报告中统一写“负载”，按点位自身占用 CPU 的时间计量，子调用单独计量。写明影响几帧、目标比基线多多少负载。
轻扫的 comparison_receipt 给出两侧帧、点位负载和 nested_changes。引用其 reference，说明哪些子调用次数及自身负载有变化；
子调用不能解释父点位自身的负载增量。量测充分的负载问题轻扫即止。优先采用同角色配对帧的同函数量测；
saved_exclusive_running 统计两侧独立丢帧样本。difference 只比较两侧等效大核排他 Running 累计，uncovered 是缺频点按原时长计入的部分。
增量按函数列出；可用调用次数和每次均值区分次数增多与单次变贵。仅一侧命中时写已测耗时与对侧缺项，不按零计算。
调用墙钟、含子调用时长及根因影响时长不能替代排他 Running。函数局部增量不要当作整帧净增或可节省时长。
差异按负载类、供给类、Sleep 阻塞、锁阻塞、I/O 阻塞组织。先确定关键线程受影响的机制，再在同类内合并相同问题。
锁等待、I/O 等待即使表现为 Sleep 也各自成项。其他 Sleep 等待再写阻塞方及其负载或供给问题，不能把阻塞方的活动另算为主线程负载。
类别不决定优先级；按实际影响排序，只列有证据的问题。
标题和详情中首次将 Trace 点位转述为业务词时，紧接该词写“业务词（原始点位）”。并列业务词分别标注，后续的版本差异和帧数照常续写。不要在句尾汇总点位。只用该问题证据中的原名，保留大小写和空格；已直接使用原名时无需重复。
每项开头写影响几帧、目标相对基线的具体差异。累计时长按两侧独立统计，逐帧差异须引用同一对帧。
若有 frame_count_balance.target_frames，先复核每个目标丢帧与基线的匹配状态。优先调查 status=normal 的各个目标帧，
引用该帧函数或等待量测，并与其实际配对基线比较。按问题归并，不逐帧列项。每条点明适用的目标 VSync。
两侧都丢也比较局部差异。未匹配目标帧的单帧根因按新增劣化计入。各问题可覆盖同帧，不累计为新增帧数。
按实际发现组织，复核每条所引用的代表帧，并按该问题的证据深度成文：
负载可直接写具体函数及耗时增量，注明帧数和量测口径。
线程阻塞须追到被阻塞线程的等待点、阻塞方线程及其在同一等待区间执行的函数、等锁、等 I/O 或 Runnable 待调度的量测。
锁竞争写出争用的锁、申请线程及调用点、持锁线程和阻塞现场。区分实际持锁、唤醒线程、仅时间重叠的线程，按证据给关系命名。
同一帧可以有多个锁点。对每个代表现场，从同一条根因的 evidence 或 saved_observation 顺序读取等待点、阻塞并集、线程原名和来源、线程状态与时长。
相邻根因各自陈述。禁止将一条锁的阻塞时长与另一条锁的线程状态配成一个现场。相似的线程名前缀不能证明两帧是同一线程。
I/O 比较两侧记录的文件路径或设备号与 inode，给出文件各自关联的次数、耗时及是否估算。文件关联量测与线程 I/O 等待分别表述。
只有单侧记录时保留已测事实，单独说明另一侧缺哪项记录。只有 Sleep、唤醒边或总 I/O 时间时，写清已定位到哪一步及缺失的线程、活动或文件信息。
"""

_OPERATION_EDITORIAL_REVIEW = _MECHANISM_DETAIL + """
提交 JSON 前逐项复核下面的成文规则。这些规则优先于调查报告原文的表述和首版的写法。
本次交付的是整个操作的总结。先横向比较全部观测，按证据确定独立的问题，再用代表帧支撑每条判断。
总述用两句话回答操作最明显的劣化以及其余样本的总体方向。基线也丢帧时，区分局部工作变长与整帧变长。
提纲按实际问题命名。对于同一工作反复出现的情况合并成一条，正文注明哪些观测支持共性、哪些只在单帧成立。
标题使用具体工作、等待对象或应用行为作主语，写明有证据的涉及帧数；VSync 只放在后续详情。逐条以帧号组织的提纲应重新归并。
同一根因组只写一个问题标题，不把每条根因原名串在标题中。不同锁点、线程和阻塞状态分别放在对应代表帧详情。不同等待对象仅因都出现 Sleep 不足以合并。
证据引用可跨帧，引用所有实际用到的记录。描述局部阻塞时使用已核实的阻塞区间，不把整帧 Sleep 当作该阻塞源的耗时。
同一条的问题标题概括共有的现象；展开时每一组量测跟随其自身的 VSync，绝不能把另一帧的函数、等待或时长移过来。
先分别核对整帧变长与变短的配对帧，再概括总体方向。未匹配目标帧按新增问题处理，单帧根因影响时长全额计入劣化。
总述控制在 100 字以内，不重复展开详情。每项用最直接的事实作首引：机制用 root 证据与 single_side 口径；
配对帧工作增量用 paired_frame 量测与 measurement。单侧机制用配对帧作佐证时，在详情中分句陈述。
总述最多两句，关键量测和丢帧位置可引用原值；共同阶段耗时仅用作背景。
双版本小结每次谈到等待变化，都要能从同一条已保存的双侧量测记录读到等价线程角色、相同状态、
相同窗口口径的目标值和基线值。正文把这两个原值与差值写在一起，标明量测范围。区间耗时差单独写，
整窗等待差不能用来判断某个阶段内的等待变化，不推定等待解释了多少增量。
结构化双侧量测优先。若使用调查摘录，核对原始表格里的双侧列值与差值。不要直接采用调查叙述中对
等待贡献、最大阻塞源或因果的概括。若阶段内等待值和同线程整窗值存在包含关系却不一致，
只使用口径明确、两侧与差值可以对账的整窗等待记录。两侧等待口径不同或未配对时，可以分别写各自已保存的观察和量测。
单侧睡眠片段和唤醒边只支持其各自范围的观测。候选关系不能写成已确认的阻塞或双侧等待差。
双侧同机制涉及帧数和估算影响可如实报告，计数或估算不作为配对状态量测。
供给根因组若记录了多个组成项，按根因组累计影响估算表述。组内合计不等于主线程自身的 CPU 供给损失，也不以基线单项估算推定双侧同口径。
"""

_STYLE_EXAMPLES = """
成文示例（只学习表达方式，禁止使用示例的事实）
- 不同口径：共同阶段的缓冲区提交在目标多耗时。另有目标侧工作线程出现就绪等待，现有证据尚未把等待与提交增量连起来。
- 有行为分叉：已配对执行中，目标进入了额外的重试流程，基线未发生。先写这个分叉，再解释共同阶段内的性能表现。
- 深查缺失：沿用首版有依据的发现。共同阶段外未完成调查时，把边界写清一次。
"""

_EVIDENCE_LOOKUP_PROMPT = """
只有现有事实不足以说明具体慢点时才调用取证工具。每次指定一个执行、一个阶段、一个帧候选或一条指标。
若提供 saved_frames，成稿前用 read_saved_frame_details 核对主要等待的对端状态、同函数跨帧规律或资源细节。
先看 saved_problem_frames 的工作或等待对象，再按问题选取和查询各帧；名称仅用于检索，实际共性以回执量测为准。
可一次提交多帧；按照已经核实的帧对选两侧 ID。按线程自身状态解释对端耗时，单侧详情只支持该侧观测。
结果按帧轮流返回，frames 中 remaining 大于零表示仍有未读明细。对影响主要判断的帧续读，已返回的引用可直接用于成文。
每项首句写成短标题，点明慢点、涉及帧数；阻塞已定位时写等待对象或对端状态。随后在展开详情中写代表帧及实测量。
若引用帧量测并引用单侧根因，claim 和首条引用应对应；比较整帧耗时用帧量测作主引用，解释单侧阻塞用对应根因作主引用。
引用帧号写成“VSync 123 中”，影响数量另写“涉及 1 帧”。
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
    verified = set()
    for frame in frames:
        check()
        target = frame.get('target_frame') or {}
        observation = target.get('observation_id') or frame.get('target_observation_id')
        if observation:
            target_frames.add(observation)
        if frame.get('method') == 'native_group_check':
            verified.add(observation)
            continue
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
    if verified:
        coverage['native_group_checks'] = len(verified)
        coverage['intervals'] = 0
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
        workbench = result.get('workbench_frame') or {}
        evaluation = result.get('contract_evaluation') or {}
        paired = evaluation.get('measured_paired_deltas') or {}
        selection = workbench.get('selection') or {}
        scope = investigation_scope(record)
        # A native reference may lead to a verified pair. Only the measurements
        # bound to that observation and final receipt inherit its scope.
        verified_reference = (scope == 'reference' and record.get('context_basis') == 'operation_reference'
            and selection.get('selection_grade') == 'matched'
            and workbench.get('comparison_status') == 'attribution_allowed'
            and evaluation.get('receipt_id') == selection['receipt_id']
            and evaluation.get('investigation_id') == identity
            and evaluation.get('observation_id') in interval['frames'])
        pair_entries = {}
        if paired and (verified_reference or scope not in ('reference', 'single_side')):
            from .summary_investigation_json import workbench_comparisons
            comparisons = list(comparisons)
            existing = {entry['metric'] for entry in comparisons}
            for entry in workbench_comparisons(workbench, deltas=paired):
                metric = entry['metric']
                if verified_reference or 'paired_evidence' in entry:
                    # A separately reported comparison can have a different window or thread.
                    fields = ('source_id', 'thread_id', 'start_ns', 'end_ns', 'value', 'caliber')
                    comparisons = [other for other in comparisons if other['metric'] != metric or any(
                        other[side].get(k) != entry[side][k] for side in ('current','baseline') for k in fields)]
                elif metric in existing:
                    continue
                pair_entries[metric] = entry
                comparisons.append(entry)
        if reason := result.get('reason_code'):
            delivery[reason] += 1
        has_paired_lock = identity in locked_intervals
        coverage['with_structured_evidence' if roots or comparisons or has_paired_lock else 'without_structured_evidence'] += 1
        if roots or comparisons or has_paired_lock:
            frames_with_evidence.update(interval['frames'])
        if status != 'partial' and 'partial' in (result.get('status'), result.get('comparison_status')):
            coverage['partial'] += 1
        common = dict(investigation_id=identity, context_basis=record.get('context_basis'),
                      scope=scope, frames=interval['frames'],
                      linked_samples=f'{len(interval["frames"])} 帧')
        if selection:
            common.update(receipt_id=selection['receipt_id'], selection_grade=selection['selection_grade'],
                          comparison_status=workbench.get('comparison_status'))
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
            bound = pair_entries.get(metric) is measurement
            context = common
            if bound and verified_reference:
                observation = evaluation['observation_id']
                context = dict(common, scope='paired_frame', source='workbench_frame',
                    frames={observation:interval['frames'][observation]}, linked_samples='1 帧',
                    target_vsync=selection['target']['frame']['frame_id'],
                    baseline_vsync=selection['baseline']['frame']['frame_id'])
            kind = 'frame_context' if metric=='frame.window_duration' or _FRAME_CONTEXT.search(metric) else 'measurement'
            facts.append(dict(context, kind=kind, metric=metric, topic='phase:'+metric.casefold(),
                target=f'{current["value"]/1e6:.3f} ms', baseline=f'{baseline["value"]/1e6:.3f} ms',
                difference=f'{measurement["delta"]/1e6:+.3f} ms', caliber=current['caliber'],
                target_coverage=current['coverage'], baseline_coverage=baseline['coverage'],
                **({'paired_evidence': measurement['paired_evidence']} if bound and 'paired_evidence' in measurement else {}),
                frame_cause_confirmed=False))
    return facts + (excerpts if include_report_text else _bounded_facts(excerpts, INPUT_BYTES//20)), dict(coverage, reason_codes=dict(delivery), target_frames_with_structured_evidence=len(frames_with_evidence),
                       operation_status=analysis.get('status'))


def _frame_regressions(frames):
    """Group signed native measurements without counting a frame per finding."""
    groups = {}
    for frame in frames:
        delta = frame.get('frame_attribution_difference')
        if not delta or frame.get('excluded'):
            continue
        key = frame.get('platform'), frame.get('domain'), frame['status']
        group = groups.setdefault(key, dict(platform=key[0], domain=key[1], status=key[2],
                                            frames=0, duration_us=0, totals_us=Counter()))
        group['frames'] += 1
        group['duration_us'] += delta['duration_us']
        group['totals_us'].update(delta['totals_us'])
    return list(groups.values())


def operation_patterns(frames, regressions):
    """Keep one denominator for every mechanism in the same population."""
    from .operation_behavior_report import mean_impact
    for group in regressions:
        members = [f for f in frames if not f.get('excluded') and f.get('frame_attribution_difference')
                   and (f.get('platform'), f.get('domain'), f['status']) ==
                       (group['platform'], group['domain'], group['status'])]
        changes = {}
        for name, total in group['totals_us'].most_common():
            if total <= 0 or name == 'unresolved':
                continue
            positive = [f for f in members if f['frame_attribution_difference']['totals_us'].get(name,0)>0]
            changes[name] = dict(mean_net_ms=mean_impact(total,len(members))+' ms',
                                 positive_frames=len(positive),
                                 executions=len({f['execution_id'] for f in positive if f.get('execution_id')}))
        # Count a point once per observation, after signed paths have been combined.
        # Older saved examples are TOP5 positives only and cannot supply a net change.
        issues = []
        if all('issue_deltas' in f['frame_attribution_difference'] for f in members):
            amounts, affected = Counter(), Counter()
            for f in members:
                for *parts, us in f['frame_attribution_difference']['issue_deltas']:
                    key = tuple(parts)
                    amounts[key] += us
                    if us > 0:
                        affected[key] += 1
            # Bound prompt examples only after aggregating the complete signed ledger.
            for key, us in amounts.most_common(12):
                if us <= 0:
                    break
                issues.append(dict(category=key[0], role=key[1], point=key[-1],
                                   **({'lock_kind':key[2]} if key[0]=='lock' else {}),
                                   positive_frames=affected[key], net_ms=f'{us/1000:+.3f} ms',
                                   mean_net_ms=mean_impact(us,len(members))+' ms'))
        yield dict(kind='measurement', scope='operation_pattern', source='frame_attribution_difference',
                   issues=issues, net_ms={k:f'{group["totals_us"][k]/1000:+.3f} ms' for k in changes},
                   platform=group['platform'], domain=group['domain'], baseline_status=group['status'],
                   frames=len(members), changes=changes, allowed_claims=['measurement'])


def paired_issue_facts(frames, baseline_issue_keys=None):
    """Rank new jank only. Match supplementary evidence by the complete issue key."""
    from .attribution_review import issue_impact_order
    from .blocking_evidence import lock_notes, lock_populations
    from .operation_behavior_report import affected_issues, mean_impact

    def populations(issues, common):
        for key, observations in issues.items():
            shared = common.get(key, ())
            if key[0]=='lock':
                for members, peers, context in lock_populations(key,observations,shared):
                    yield key,members,peers,context
            else:
                yield key,observations,shared,{}

    groups = {}
    for frame in frames:
        delta = frame.get('frame_attribution_difference')
        if frame.get('excluded') or not delta:
            continue
        key = frame.get('platform'),frame.get('domain')
        groups.setdefault(key,{})[frame['observation_id']] = frame
    for (platform,domain), batch in groups.items():
        issues = affected_issues(f for f in batch.values() if f['status'] in ('normal','unmatched'))
        common = affected_issues(f for f in batch.values() if f['status']=='jank')
        ranked = []
        for key, observations, shared, context in populations(issues, common):
            if baseline_issue_keys is not None:
                context['baseline_present']=[platform,domain,*key] in baseline_issue_keys
            current = sum(r['target_us'] for r,_ in observations)
            prior = sum(r['baseline_us'] for r,_ in observations)
            if current <= prior:
                continue
            increased = sorted(((r,f) for r,f in observations if r['target_us']>r['baseline_us']),
                               key=lambda pair:pair[0]['baseline_us']-pair[0]['target_us'])
            visible=[f['observation_id'] for r,f in increased if r.get('displayed',True)]
            if not visible:
                continue
            if len(visible)!=len(increased):
                context['displayed_frames']=visible
                context['displayed_count']=len(visible)
            proof = []
            leaders = []
            if key[0] in ('sleep','d'):
                context['blocking_detail'] = increased[0][0]['title']
            for r,f in increased:
                detail = r.get('detail','')
                if key[0]=='lock':
                    peer = next((w for w in f['frame_attribution_difference'].get('blocking_evidence',())
                                 if w['group']=='lock' and (w['role'],*w['lock_group'])==key[1:]),None)
                    if not peer:
                        continue
                    leaders.append(peer)
                    context.setdefault('blocking_detail',context.get('lock_pattern') or peer['title'])
                    detail = peer['text']
                elif key[0] in ('sleep','d'):
                    detail = next((w['text'] for w in f['frame_attribution_difference'].get('blocking_evidence',())
                                   if w['group']==key[0] and w['role']==key[1] and w['part']==key[-1]
                                   and w['thread_name'] in r['title']), '')
                if detail and len(proof)<3:
                    proof.append(dict(target=f['target'],baseline=f.get('baseline'),observation=detail))
                if len(proof)==3 and key[0]!='lock':
                    break
            if key[0]=='lock' and not proof:
                continue
            if leaders:
                context['leader_note'] = lock_notes(leaders)
                context.setdefault('unresolved_lock_frames',len(increased)-len(leaders))
            count = len(observations)
            unmatched = sum(f['status']=='unmatched' for _,f in observations)
            if len(increased) < count:
                context['increased_only'] = dict(
                    target_us=sum(r['target_us'] for r,_ in increased),
                    baseline_us=sum(r['baseline_us'] for r,_ in increased),
                    improved_frames=sum(r['target_us']<r['baseline_us'] for r,_ in observations))
            status = 'unmatched' if unmatched==count else 'mixed' if unmatched else 'normal'
            if shared:
                extra = sum(r['target_us']-r['baseline_us'] for r,_ in shared)
                context['shared_jank'] = dict(
                    frames=len(shared), positive_frames=sum(r['target_us']>r['baseline_us'] for r,_ in shared),
                    delta_us=extra, mean_delta=mean_impact(extra,len(shared))+' ms')
            ranked.append(dict(kind='measurement',source='frame_attribution_difference',
                scope='issue_comparison',platform=platform,domain=domain,baseline_status=status,
                category=key[0],identity=list(key[1:]),point=increased[0][0]['title'],
                frames=count,positive_frames=len(increased),target_frames=count,unmatched_frames=unmatched,
                baseline_frames=sum(r['baseline_us']>0 for r,_ in observations),
                target_us=current,baseline_us=prior,delta_us=current-prior,
                target_mean=mean_impact(current,count)[1:]+' ms',baseline_mean=mean_impact(prior,count)[1:]+' ms',
                increase=mean_impact(current-prior,count)[1:]+' ms',
                executions=len({f['execution_id'] for _,f in increased if f.get('execution_id')}),
                affected=[f['observation_id'] for _,f in increased],samples=proof,**context,
                window_changed=any(f['frame_attribution_difference'].get('window_basis_changed') for _,f in increased),
                allowed_claims=['measurement']))
        ranked.sort(key=issue_impact_order)
        # Also expose the largest isolated changes for the Agent's outlier review.
        strongest = sorted(ranked,key=lambda r:-r['delta_us'])[:5]
        patterns = [r for r in ranked if r.get('lock_pattern')][:5]
        yield from ranked[:12]
        yield from (r for r in patterns if r not in ranked[:12])
        yield from (r for r in strongest if r not in ranked[:12] and r not in patterns)


def pattern_order(summary, facts, patterns):
    """Order presentation only. Story charts and supporting links use original indices."""
    names = dict(load='高负载', supply='供给不足', sleep='Sleep 阻塞', lock='锁阻塞', d='D 状态阻塞',
                 io='IO 阻塞', running='运行时间', runnable='就绪等待')
    categories = dict({k:k for k in names}, function_load='load', thread_high_load='load',
                      io_blocking='io', io_wait='io', art_runtime_lock='lock', lock_contention='lock',
                      java_monitor='lock', sleep_dependency='sleep', cpu_supply='supply',
                      running='load', runnable='supply')
    normal = [g for g in patterns if g['baseline_status']=='normal' and g['changes']]
    if not normal:
        return
    lines = []
    for group in normal:
        n = group['frames']
        top = list(group['changes'].items())[:3]
        label = (group.get('domain') or '').upper()+' ' if len(normal)>1 else ''
        mechanism, leading = top[0]
        coverage = f'，分布在 {leading["executions"]} 次执行' if leading['executions'] else ''
        lines.append(f'{label}对照正常基线的 {n} 帧中，'+'、'.join(
            f'{names.get(k, k)}帧均 {m.get("mean_net_ms", "未提供")}' for k,m in top)
            + f'。其中 {leading["positive_frames"]} 帧的{names.get(mechanism, mechanism)}增加{coverage}。')
    summary['pattern_overview'] = lines
    if len(normal) != 1:
        return
    order = list(normal[0]['changes'])
    def key(i):
        item = summary['items'][i]
        fact = facts[item['refs'][0]]
        primary = fact.get('primary') or {}
        group = categories.get(fact.get('category')) or categories.get(primary.get('state') or fact.get('state'))
        if not group:
            group = {'负载':'load','高负载':'load','供给不足':'supply','I/O 阻塞':'io','IO 阻塞':'io',
                     '锁阻塞':'lock','Sleep 阻塞':'sleep','D 状态阻塞':'d'}.get(item.get('difference_category'))
        # Parent totals order sections, never assign those totals to a specific issue.
        return (item.get('priority','P4'), order.index(group) if group in order else len(order))
    summary['reading_order'] = sorted(range(len(summary['items'])),key=key)


def _bounded_facts(facts, max_bytes):
    selected = []
    for fact in facts:
        size = len(json.dumps(fact, ensure_ascii=False).encode('utf-8')) + 24
        if size <= max_bytes:
            selected.append(fact)
            max_bytes -= size
    return selected


def _quantities(text):
    if '→' in text:
        text = _SHARED_MS.sub(r'\1 ms', text)
    return {(Decimal(number) * (1000 if unit == '秒' else 1), '帧' if unit == '帧' else 'ms')
            for number, unit in _QUANTITY.findall(text)}


def _evidence_quantities(facts):
    supported = _quantities(json.dumps(facts, ensure_ascii=False))
    for fact in facts:
        if fact.get('scope')=='issue_comparison':
            supported.update((fact[k],'帧') for k in ('frames','positive_frames','target_frames','baseline_frames'))
            supported.update((Decimal(fact[k])/1000,'ms') for k in ('target_us','baseline_us','delta_us'))
            if increased:=fact.get('increased_only'):
                supported.add((Decimal(increased['target_us']-increased['baseline_us'])/1000,'ms'))
        if fact.get('scope') == 'operation_pattern':
            supported.add((fact['frames'],'帧'))
            supported.update((v['positive_frames'],'帧') for v in
                             [*fact['changes'].values(), *fact.get('issues', ())])
        if fact.get('scope') == 'frame_ledger':
            amounts = [fact['duration_us'], *fact['totals_us'].values()]
            amounts.extend(v for item in fact['examples'] for k,v in item.items() if k.endswith('_us'))
            supported.update((Decimal(us)/1000, 'ms') for us in amounts)
        if fact.get('kind')=='case_execution_coverage':
            supported.update((run['frame_count'],'帧') for run in fact['unbound_frames'])
        if fact.get('kind')=='execution_validity':
            for example in fact['examples']:
                for side in ('target','baseline'):
                    for field in ('whole','first_5s'):
                        if sample:=example[side].get(field):
                            supported.add((sample['frames'],'帧'))
                            supported.update((Decimal(value)/1_000_000,'ms') for k,value in sample.items()
                                             if k.endswith('_ns') and value is not None)
        # Only the verified pair carries measured operands. A missing witness
        # or a supply estimate cannot establish a baseline amount or a delta.
        if fact.get('source')=='native_frame_difference' and (proof:=fact.get('explanation')):
            supported.update((Decimal(proof[k]),'次') for k in ('calls','baseline_calls') if k in proof)
        if fact.get('source')=='supply_breakdown' and (profile:=fact.get('profile')):
            estimates = (profile.get('cluster'), profile.get('frequency'), *profile.get('estimated_ns', {}).values())
            supported.update((Decimal(ns)/1_000_000, 'ms') for ns in estimates if ns is not None)
        if (fact.get('source') in ('native_frame_difference','paired_state_deltas')
                and fact.get('scope')=='paired_frame' and fact.get('target_frame') and fact.get('baseline_frame')):
            supported.add((1,'帧'))
        pair = fact.get('paired_evidence') or {}
        if (fact.get('kind') == 'measurement' and fact.get('scope') == 'paired_frame'
                and pair.get('baseline_status') == 'measured' and pair.get('impact_kind') == 'measured_delta'):
            supported.update((Decimal(ns) / 1_000_000, 'ms') for ns in (
                pair['target']['amount_ns'], pair['baseline']['amount_ns'], pair['contribution_delta_ns']))
        wait = fact.get('saved_wait') or {}
        if wait.get('wait_ns') is not None:
            supported.add((Decimal(wait['wait_ns']) / 1_000_000, 'ms'))
        if distribution := fact.get('jank_stage_distribution'):
            for position in ('inside', 'outside'):
                counts = distribution[position]
                supported.update((count, '帧') for count in counts.values())
                supported.add((counts['target'] - counts['baseline'], '帧'))
            supported.update((Decimal(delta) / 1_000_000, 'ms')
                             for delta in distribution.get('stage_duration_delta_ns', ()))
        if placement := fact.get('saved_frame_placement'):
            for counts in placement['counts'].values():
                supported.add((int(counts['target'].split()[0]) - int(counts['baseline'].split()[0]), '帧'))
    return supported


def _matches_quantity(number, unit, supported):
    displayed = Decimal(number)
    if unit == '帧':
        return (displayed, '帧') in supported
    scale = 1000 if unit == '秒' else 1
    millis = displayed * scale
    if (millis, 'ms') in supported:
        return True
    return any(kind == 'ms' and abs(value - millis) <= Decimal('0.5')
               and (value / scale).quantize(displayed, rounding=ROUND_HALF_UP) == displayed
               for value, kind in supported)


def _claim_supported(claim, fact):
    kind = fact.get('kind')
    return (
        claim == 'measurement' and (kind in ('measurement','operation_measurement') or
                                    kind == 'application_behavior' and bool(
                                        fact.get('jank_stage_distribution') or fact.get('drawing_observation')))
        or claim == 'mechanism' and kind in ('root', 'preanalysis_root', 'paired_lock')
        or claim == 'investigation_observation' and kind == 'investigation_excerpt'
        or claim == 'frame_cause' and kind == 'root' and fact.get('frame_cause_confirmed')
        or claim == 'behavior' and (
            kind == 'execution_validity' or
            kind == 'application_behavior' and (fact.get('differences') or fact.get('drawing_observation'))
            or kind == 'startup_state' and fact.get('status') == 'different')
    )


class _EvidenceConflict(ValueError):
    """A plain operation draft cannot replace measured values or omit a required pair."""


def unbound_quantities(text, bound, operation_context=None, *, version=False, supported=None):
    if '→' in text:
        text = _SHARED_MS.sub(r'\1 ms', text)
    measured=[f for f in bound if f.get('kind')!='investigation_excerpt']
    if '帧' in text and 'vsync' in text.lower():
        # A cited VSync ID is a frame identifier, never an affected-frame count.
        ids={str(record[k]) for f in measured for record in (f,f.get('target'),f.get('baseline'))
             if isinstance(record,dict) for k in ('vsync','vsync_id','target_vsync','baseline_vsync') if k in record}
        for fact in measured:
            if fact.get('kind')=='preanalysis':
                ids.update(_VSYNC_ID.findall(fact.get('observation','')))
        text=_VSYNC_ID.sub(lambda m: 'VSync' if m[1] in ids and text[m.end():].lstrip().startswith('帧') else m[0],text)
    missing = set()
    clock_spans = []
    # A clock interval must match a single cited stage. Never register clock
    # coordinates as durations, or splice endpoints from two different stages.
    if not version and _STAGE_CLOCK.search(text):
        windows = {tuple(span) for f in measured if f.get('stage_index') is not None
                   and (f.get('scope') == 'comparable_stage' or f.get('kind') == 'application_behavior')
                   for span in f.get('windows', {}).values()}

        def check_clock(match):
            before = text[:match.start()].rstrip()
            after = text[match.end():].lstrip()
            start, end = match.groups()
            # Parentheses can separate a stage label from its time range.
            if start is not None:
                before = before.rstrip('（(').rstrip()
                after = after.lstrip('）)').lstrip()
            marker = re.search(r'(?:Trace|时间戳|时间点|时刻|时段|区间|阶段|窗口)(?:为|从|内|在)?\s*[:：]?\s*$', before, re.I)
            if start is None:
                if not marker or not re.search(r'Trace|时间戳|时间点|时刻', marker[0], re.I):
                    return match[0]
                point = Decimal(end) * 1_000_000_000
                if re.search(r'(?:起始|开始|起点)时刻为?$', before):
                    matched = any(point == left for left, _ in windows)
                elif re.search(r'(?:结束|终止|终点)时刻为?$', before):
                    matched = any(point == right for _, right in windows)
                else:
                    matched = any(point in span for span in windows)
                if not matched:
                    missing.add((end, '秒'))
            elif not (marker or re.match(r'(?:的)?(?:共同|可比)?(?:阶段|时段|区间|窗口|期间|之间)', after)
                      or (re.search(r'(?:^|[。！？；，,])\s*在$', before) and after.startswith(('间', '内')))):
                return match[0]
            else:
                span = tuple(Decimal(x) * 1_000_000_000 for x in match.groups())
                if span not in windows:
                    missing.update((x, '秒') for x in match.groups())
                clock_spans.append((match.start(), span))
            return ' ' * len(match[0])

        text = _STAGE_CLOCK.sub(check_clock, text)
    # “减少 14 ms” expresses a signed target-minus-baseline delta, not a
    # duration. Never add its magnitude to the pool of supported values.
    stages = [f for f in measured if f.get('kind') == 'measurement' and f.get('scope') == 'comparable_stage'
              and f.get('stage_index') is not None and 'difference_ns' in f]
    if stages:
        def check_change(match):
            verb, amounts, last_unit = match.groups()
            clause = re.split(r'[。！？；;\n]', text[:match.start()])[-1]
            metrics = [m.lastgroup for m in _STAGE_METRIC.finditer(clause)]
            metric = metrics[-1] if metrics else measured[0].get('metric')
            candidates = [f for f in stages if f['metric'] == metric]
            if not candidates:
                return match[0]
            if version and (execution := re.search(r'执行\s*(\d+(?:\.\d+)*)', clause)):
                candidates = [f for f in candidates if str(f.get('execution')) == execution[1]]
            spans = [span for pos, span in clock_spans if match.start() - len(clause) <= pos < match.start()]
            labels = re.findall(r'阶段\s*(\d+(?:\s*[、和与及]\s*(?:阶段\s*)?\d+)*)', clause)
            indices = [int(n) for n in re.findall(r'\d+', labels[-1])] if labels else []
            values = re.split(r'\s*[、，,和与及]\s*', amounts)
            decrease = verb in ('减少', '下降', '缩短', '降低', '少')
            reverse = re.search(r'基线(?:版本|侧)?(?:比|较|相比|相较)目标[^，,]*$', clause)
            for i, value in enumerate(values):
                number, unit = re.fullmatch(r'([+-]?\d+(?:\.\d+)?)\s*(ms|毫秒|秒)?', value).groups()
                unit = unit or last_unit
                selected = candidates
                if indices:
                    index = indices[i] if len(indices) == len(values) else indices[-1]
                    selected = [f for f in selected if f['stage_index'] == index]
                if spans:
                    span = spans[i] if len(spans) == len(values) else spans[-1]
                    selected = [f for f in selected if any(tuple(w) == span for w in f['windows'].values())]
                deltas = {(Decimal(f['difference_ns']) / 1_000_000 * (-1 if reverse else 1), 'ms')
                          for f in selected if f['difference_ns']}
                signed = '-' + number if decrease and not number.startswith(('+', '-')) else number
                if ((decrease and number.startswith('+')) or (not decrease and number.startswith('-'))
                        or not _matches_quantity(signed, unit, deltas)):
                    missing.add((number, unit))
            return ' '

        text = _STAGE_CHANGE.sub(check_change, text)
    if not stages and not version:
        deltas = {(Decimal(pair['delta_ns'])/1_000_000, 'ms') for f in measured
                  if (pair:=f.get('pair_summary')) and 'delta_ns' in pair}
        for fact in measured:
            if fact.get('source') == 'paired_state_deltas':
                deltas.update(_quantities(json.dumps(fact['differences'])))
        if deltas:
            def decrease(match):
                number, unit = match.groups()
                if _matches_quantity('-'+number, unit, deltas):
                    return ' '
                return match[0]
            text = re.sub(r'(?:减少|下降|缩短|降低)\s*(\d+(?:\.\d+)?)\s*(ms|毫秒|秒)', decrease, text)
    if supported is None:
        supported = _evidence_quantities(measured)
    if operation_context and '执行' in text:
        supported.update(_quantities(json.dumps([
            operation_context.get(f['operation'],{}).get('execution_duration_delta') for f in bound],
            ensure_ascii=False)))
    missing.update((number,unit) for number,unit in _QUANTITY.findall(text)
                   if not _matches_quantity(number,unit,supported))
    if version and any(f.get('scope')=='observed_frame_series' for f in measured):
        # Frame correspondence alone does not align the observation windows.
        # A separate local observation in the next sentence is still valid.
        comparable=_evidence_quantities([f for f in measured if f.get('scope')!='observed_frame_series'])
        for clause in re.split(r'[。！？；;\n]',text):
            if re.search(r'增加|减少|增至|升至|降至|增量为|差值为|[多少]了?\s*[+-]?\d|变慢|变快|'
                         r'[从由].*\d.*到\s*\d|[一二三四五六七八九十\d]对帧|配对样本|配对中',clause):
                missing.update((n,u) for n,u in _QUANTITY.findall(clause)
                               if u!='帧' and not _matches_quantity(n,u,comparable))
    return missing


def version_repair_values(text, bound, missing):
    """Keep supported numbers and both sides of a quoted CPU example together."""
    keep=[f'{n} {u}' for n,u in _QUANTITY.findall(text) if (n,u) not in missing]
    observed=_quantities(' '.join(keep))
    incomplete=False
    for fact in bound:
        example=fact.get('example') or {}
        if 'target_cpu' not in example:
            continue
        pair=[example['target_cpu'],example['baseline_cpu']]
        values=_quantities(' '.join(pair))
        if observed & values and not values<=observed:
            incomplete=True
            keep.extend(pair)
    return list(dict.fromkeys(keep)),incomplete


def _finding_issues(claim, title, text, refs, primary, *, version, planned=False):
    if not planned and len(refs) > 5:
        yield 'keep each item focused: cite one primary evidence and at most four supporting facts'
    if primary.get('kind') == 'frame_context':
        yield 'operation summary uses top-level frame timing as a finding'
    frame_example = version and primary.get('kind')=='saved_frame_observation' and 'exclusive_cpu' in primary
    if not (_claim_supported(claim, primary) or (frame_example and claim=='measurement'
            and primary['function'].casefold() in text.casefold()
            and _quantities(primary['exclusive_cpu']) & _quantities(text))):
        yield (f"claim {claim!r} is not supported by its first ref of kind {primary.get('kind')!r}. "
               "Use measurement for a measurement, mechanism for root or preanalysis_root, "
               "frame_cause for a confirmed root, behavior for a verified behavior difference, "
               "or cite a report excerpt as supporting evidence.")
    visible_metric = ''.join((title+' '+text).casefold().split())
    if (claim=='measurement' and not frame_example and (metric:=primary.get('metric'))
            and ''.join(metric.casefold().split()) not in visible_metric
            and not (primary.get('source')=='supply_breakdown' and 'cpu供给损失' in visible_metric)):
        yield (f'a measurement finding must name its measured metric (metric), not its caliber. '
               f'Include {metric!r} verbatim for {refs[0]}.')


_STARTUP_CITATION = 'overview must cite frame-prefix startup evidence for both available sides'


def _validate(answer, facts, *, version=False, planned=False, operation_context=None):
    if not isinstance(answer, dict) or set(answer) != {'overview', 'overview_refs', 'items'}:
        raise ValueError('invalid operation summary fields')

    warnings = []
    def evidence_issue(message):
        if not version:
            raise ValueError(message)
        warnings.append(message)

    def entry(text, refs, limit, *, folded=False, supporting_text=''):
        text = summary_wording(text.strip()) if isinstance(text, str) else ''
        visible = re.split(r'[。！？\n]', text, maxsplit=1)[0] if folded else text
        if not visible or len(visible) > limit:
            raise ValueError(f'write a non-empty summary of at most {limit} characters')
        if (not isinstance(refs, list) or not refs or
                any(not isinstance(ref, str) or ref not in facts for ref in refs) or
                len(set(refs)) != len(refs)):
            evidence_issue('invalid operation summary evidence reference')
            refs = list(dict.fromkeys(ref for ref in refs if isinstance(ref, str) and ref in facts)) if isinstance(refs, list) else []
        bound = [facts[ref] for ref in refs]
        if folded:
            frame_ids = {str(record[key]) for fact in bound
                         for record in (fact, fact.get('target'), fact.get('baseline')) if isinstance(record, dict)
                         for key in ('vsync','vsync_id','target_vsync','baseline_vsync') if record.get(key) is not None}
            # Normalize a cited frame used as the subject of a clause, never an affected-frame count.
            text = re.sub(r'(^|[。；，]|另在\s*|如\s*)(\d+)\s*帧(?=\s*[A-Za-z]|观测到|限频|\s+\d)',
                          lambda m: f'{m[1]}VSync {m[2]} 中' if m[2] in frame_ids else m[0], text)
        missing = unbound_quantities(text,bound,version=version)
        if supporting_text:
            missing.update(unbound_quantities(supporting_text,bound,operation_context,version=version))
        if missing:
            quantities = ', '.join(f'{amount} {unit}' for amount,unit in sorted(missing))
            message = (f'operation summary contains an unbound quantity ({quantities}) in refs {refs}. '
                       'Use the cited value or its rounded duration, add its reference, or omit it.')
            if not version and any(unit=='帧' for _,unit in missing) and any(
                    fact['kind']=='preanalysis' and fact.get('observation','').startswith('原始已保存丢帧计数')
                    for fact in bound):
                raise _EvidenceConflict(message)
            evidence_issue(message)
        finding = dict(text=text, refs=refs)
        if any('frame_cause_confirmed' in fact for fact in bound):
            confirmed = all(fact.get('frame_cause_confirmed') for fact in bound)
            finding['causality'] = '帧级因果已核实' if confirmed else '帧级因果未证实'
        return finding

    overview = entry(answer['overview'], answer['overview_refs'], 145)
    kinds = {fact.get('kind') for fact in facts.values()}
    overview_kinds = {facts[ref].get('kind') for ref in overview['refs']}
    if (not planned and 'execution_coverage' in kinds and kinds & {'application_behavior', 'startup_state'}
            and not ('execution_coverage' in overview_kinds and overview_kinds & {'application_behavior', 'startup_state'})):
        evidence_issue('overview must cite both execution and application behavior evidence')
    if not planned and 'startup_frame_evidence' in kinds and 'startup_frame_evidence' not in overview_kinds:
        evidence_issue(_STARTUP_CITATION)
    if version and (gap:=version_overview_gap(facts,overview['refs'],operation_context)):
        evidence_issue(gap)
    if not isinstance(answer['items'], list):
        raise ValueError('invalid operation summary item count')
    items, topics = [], set()
    for item in answer['items']:
        if not isinstance(item, dict) or set(item) - ({'supporting_text','title'} if version else {'priority'}) != {'text', 'claim', 'refs'}:
            raise ValueError('invalid operation summary item. Each item must be an object with only text, claim, and refs; '
                             'first_summary.items contains input prose, not the output format.')
        finding = entry(item['text'], item['refs'], 190, folded=planned,supporting_text=item.get('supporting_text',''))
        if item.get('priority') in ('P1','P2','P3'):
            finding['priority']=item['priority']
        primary = facts[finding['refs'][0]] if finding['refs'] and finding['refs'][0] == item['refs'][0] else {}
        if not version and (primary.get('kind')=='investigation_excerpt' or
                            re.match(r'^(?:[Cc]odrax\s*(?:agent\s*)?)?调查(?:报告)?记录\s*[:：]',finding['text'])):
            raise ValueError('Integrate the observation into the related finding using its primary evidence; '
                             'cite the excerpt as support. An excerpt alone may qualify the overview.')
        for issue in _finding_issues(item['claim'], item.get('title',''), finding['text'], finding['refs'],
                                     primary, version=version, planned=planned):
            evidence_issue(issue)
        if primary.get('kind')=='preanalysis_root' and primary.get('category') and primary.get('name'):
            finding['preanalysis_root']={'category':primary['category'],'name':primary['name']}
        if not version and (group:=primary.get('root_group_ref')):
            accepted_groups = {group, *(fact['root_group_ref'] for ref in finding['refs'][1:]
                if (fact := facts[ref]).get('kind') == 'preanalysis_root' and fact.get('root_group_ref'))}
            for ref in finding['refs'][1:]:
                support=facts[ref]
                membership=support.get('preanalysis_groups_by_frame')
                if (support.get('kind') in ('investigation_excerpt', 'saved_frame_observation') and membership and
                        not any(accepted_groups.intersection(groups) for groups in membership.values())):
                    raise ValueError('the supporting evidence and its preanalysis finding must share an observation')
        if topic := primary.get('topic'):
            if topic in topics:
                raise ValueError(f'merge findings with the same primary topic into one focused item: {topic}')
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
                # Frame attribution stores observation IDs here, not a formatted count.
                if isinstance(record, dict) and isinstance(record.get('affected'), str):
                    affected.update(value for value, unit in _quantities(record['affected']) if unit == '帧')
        stated = {int(value) for value in re.findall(r'影响\s*(\d+)\s*帧', finding['text'])}
        if not stated <= affected:
            evidence_issue('operation summary reports affected frames without an affected-frame statistic')
        if finding['text'] in {previous['text'] for previous in items}:
            raise ValueError('operation summary repeats a finding')
        items.append(finding)
    if not version and not planned:
        paired={ref:fact for ref,fact in facts.items() if fact.get('source')=='native_frame_difference'}
        if paired and not any(
                _matches_quantity(number, unit, _quantities(paired[ref]['difference']))
                for item in items for ref in item['refs'] if ref in paired
                for number, unit in _QUANTITY.findall(item['text'])):
            raise _EvidenceConflict('explain the target-side contribution increase using a verified preanalysis frame pair')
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
        return dict(overview=overview, items=items, validation_warning=warning, evidence_error=warning)
    return dict(overview=overview, items=items)


def _check_outline_scope(scope, fact):
    if scope == 'paired_frame':
        if fact.get('scope') != 'paired_frame' and fact['kind'] != 'paired_lock':
            raise ValueError('operation summary strict pair requires verified paired-frame evidence')
    elif scope == 'comparable_stage':
        if fact.get('scope') != 'comparable_stage' and not fact.get('jank_stage_distribution'):
            raise ValueError('operation summary common stage requires comparable-stage evidence')
    elif scope not in ('operation', 'independent', 'single_side', 'reference'):
        raise ValueError('operation summary outline must state the comparison scope')


def _bind_scan_ranges(summary, facts):
    """Publish whole-roster occurrence counts with their own two citations."""
    scopes={}
    for ref,fact in facts.items():
        if (fact.get('scope')=='saved_frame_page' and fact['page_offset']==0
                and fact.get('saved_frame_count')==int(fact['scanned'].split()[0])):
            scopes.setdefault(fact['function'],{})[fact['side']]=(ref,fact)
    # The Agent selected these contrasts explicitly. Keep their measured values
    # independently citable if a separate claim in the draft failed validation.
    load_items={}
    comparisons={}
    for ref,fact in facts.items():
        if fact.get('kind')=='measurement' and 'nested_changes' in fact and 'extra_load' in fact:
            comparisons.setdefault(fact['function'],[]).append((ref,fact))
    representatives=[]
    for samples in comparisons.values():
        chosen=[s for s in samples if s[1].get('selected_load_contrast')]
        # Frame selection limits the examples for one function, never the inventory of distinct regressions.
        representatives.extend(chosen or [max(samples,key=lambda s:Decimal(s[1]['extra_load'].split()[0]))])
    for ref,fact in representatives:
        name=fact['function']
        item=load_items.get(name)
        if item is None:
            item=next((i for i in summary['items'] if ref in i['refs'] or any(
                facts.get(r,{}).get('function')==name for r in i['refs']) and
                name in i.get('title',i['text'].split('。')[0])),None)
            if item is None:
                item=dict(title=f'{name} 负载增加',text='',refs=[])
                summary['items'].append(item)
            load_items[name]=item
        control='配对基线' if fact['comparison']=='paired' else '同操作独立基线样本'
        line=(f'目标帧 {fact["target_vsync"]} 的 {name} 自身负载为 {fact["target_load"]}，'
              f'{control} {fact["baseline_vsync"]} 为 {fact["baseline_load"]}，目标多 {fact["extra_load"]}。')
        for child in fact['nested_changes']:
            line+=(f'同一调用范围内，{child["function"]} 的调用次数为目标 {child["target_calls"]} 次、基线 '
                   f'{child["baseline_calls"]} 次，该子调用自身负载多 {child["extra_load"]}。')
        if ref not in item['refs'] or not all(c['function'] in item['text'] for c in fact['nested_changes']):
            item['text']+=line
        item['refs']=list(dict.fromkeys([*item['refs'],ref]))
    for item in summary['items']:
        lead=item.get('title','')+' '+item['text'].partition(' 涉及的目标帧：')[0]
        ranges=[]
        for name,sides in scopes.items():
            if set(sides)!={'target','baseline'} or not re.search(
                    r'(?<!\w)'+re.escape(name)+r'(?!\w)',lead,re.ASCII):
                continue
            counts=[]
            for side in ('target','baseline'):
                ref,fact=sides[side]
                observed=int(fact['observed'].split()[0])
                if side=='target' and not observed:break
                label='目标' if side=='target' else '基线'
                count=(f'{label}有 {observed} 帧调用了 {name}' if side=='target' else
                       f'{fact["saved_frame_count"]} 个基线样本中有 {observed} 帧也有该调用')
                if not observed:
                    count=(f'{fact["saved_frame_count"]} 个基线样本均无该调用' if fact['saved_frame_count']
                           and fact['incomplete']=='0 帧' else '现有基线记录中未见该调用')
                if fact['incomplete']!='0 帧':
                    count+=f"（{label}有 {fact['incomplete']} 的记录不完整）"
                counts.append(count)
            if len(counts)!=2:continue
            ranges.append('，'.join(counts))
            saved_metric=next((m for r in item['refs'] for m in facts.get(r,{}).get('saved_exclusive_running',())
                               if m['function']==name and 'difference' in m),None)
            if saved_metric and load_items.get(name) is not item and Decimal(saved_metric['difference'].split()[0])>0:
                detail={}
                refs=[]
                for side in ('target','baseline'):
                    samples=[(r,f) for r,f in facts.items() if f.get('function')==name and f.get('side')==side
                             and f.get('complete') and 'exclusive_running_ns' in f]
                    if len(samples)!=sides[side][1]['saved_frame_count']:break
                    detail[side]=(sum(bool(f['observed_calls']) for _,f in samples),
                                  sum(f['observed_calls'] for _,f in samples),
                                  sum(f['exclusive_running_ns'] for _,f in samples))
                    refs.extend(r for r,_ in samples)
                if len(detail)==2:
                    t,b=detail['target'],detail['baseline']
                    ranges[-1]=(f'{name} 在目标已归为该问题的 {t[0]} 帧调用 {t[1]} 次，原始排他 Running 共 {t[2]/1e6:.3f} ms；'
                                f'同操作 {sides["baseline"][1]["saved_frame_count"]} 个基线丢帧或临界样本中有 {b[0]} 帧调用，'
                                f'共 {b[1]} 次、{b[2]/1e6:.3f} ms。两组独立样本原始排他 Running 累计差为 {(t[2]-b[2])/1e6:+.3f} ms')
                    item['refs']=list(dict.fromkeys([*item['refs'],*refs]))
                item['text']=('仅按已归因为该问题且保存了函数负载的样本统计，'
                              f'目标 {saved_metric["target"]["frames"]} 帧、基线 {saved_metric["baseline"]["frames"]} 帧，'
                              f'等效大核排他 Running 累计差为 {saved_metric["difference"]}。该差值不代表单次调用变慢。')
            if load_items.get(name) is item:
                frames={f['target_vsync'] for _,f in comparisons[name]}
                item['title']=f'目标 {len(frames)} 帧的 {name} 负载高于基线'
            item['refs']=list(dict.fromkeys([*item['refs'],sides['target'][0],sides['baseline'][0]]))
        if ranges:
            scope_text='；'.join(ranges)+'。'
            if not item.get('title'):
                item['title']=scope_text.rstrip('。')
            else:
                item['text']=scope_text+item['text']


def _label_published_measurements(summary, facts):
    """Label the final findings, including measurements added after root classification."""
    point_names = {
        'RV CreateView': '创建列表项视图', 'RV onCreateViewHolder': '创建列表项视图',
        'RV OnBindView': '绑定列表项数据', 'RV onBindViewHolder': '绑定列表项数据',
        'doDecode': '解码图片', 'decodeBitmap': '解码位图', 'decodeResource': '解码图片资源',
        'measure': '测量视图', 'layout': '布局视图',
    }
    for item in summary['items']:
        cited = [facts.get(ref, {}) for ref in item['refs']]
        loads = [f for f in cited if 'nested_changes' in f and 'extra_load' in f]
        if loads:
            item['difference_category'] = '负载类'
        elif (not item.get('difference_category') and cited and
              all(f.get('family') == 'storage_io' for f in cited) and
              any(f.get('durations', {}).get('io_wait') for f in cited)):
            item['difference_category'] = 'I/O 阻塞'
        for load in loads:
            for point in [load['function'], *(c['function'] for c in load['nested_changes'])]:
                label = point_names.get(point)
                if point.startswith('AssetManager::OpenXmlAsset('):
                    label = '打开 XML 资源'
                elif point.startswith('Lock contention on '):
                    label = '记录锁竞争的调用'
                if not label:
                    continue
                # Preserve an existing business label immediately before the raw point.
                pattern = r'(?<![（(\w])' + re.escape(point) + r'(?![\w）)])'
                for field in ('title', 'text'):
                    if field in item:
                        item[field] = re.sub(pattern, lambda _: f'{label}（{point}）', item[field], flags=re.ASCII)


def _independent_root_summary(fact):
    if fact['kind'] != 'preanalysis_root':
        return None
    target, baseline = (fact.get(side) or {} for side in ('target', 'baseline'))
    if not all(side.get('affected') not in (None, '0 帧') and side.get('recorded_impact')
               for side in (target, baseline)):
        return None
    name = fact['name']
    if points := fact.get('points'):
        labels = [point for point in points if point.casefold() not in name.casefold()]
        if labels:
            name += '（' + '、'.join(labels) + '）'
    unit = '累计影响估算' if fact.get('impact_caliber') else '记录时长'
    return (f'{name}按两侧已保存帧分别统计。目标 {target["affected"]}，{unit} {target["recorded_impact"]}。'
            f'基线 {baseline["affected"]}，{unit} {baseline["recorded_impact"]}。')


def _validate_planned_item(item, facts):
    refs = item.get('refs') if isinstance(item, dict) else None
    if isinstance(refs,list) and isinstance(item.get('text'),str):
        refs=list(refs)
        for ref,fact in facts.items():
            if (fact.get('scope')=='saved_frame_page' and ref not in refs and
                    re.search(r'(?<!\w)'+re.escape(fact['function'])+r'(?![a-zA-Z0-9_])',item['text'],re.ASCII)):
                refs.append(ref)
        item=dict(item,refs=refs)
        # A named local witness can explain part of the frame state. Bind the
        # parent metric separately, without relabelling the function's own cost.
        primary = facts.get(refs[0], {}) if refs and isinstance(refs[0], str) else {}
        metric = primary.get('metric')
        pair = primary.get('paired_evidence') or {}
        if (item.get('claim') == 'measurement' and primary.get('scope') == 'paired_frame'
                and pair.get('impact_kind') == 'measured_delta' and pair.get('baseline_status') == 'measured'
                and metric == 'main.' + pair['scheduler_state']
                and not re.search(r'\bmain\.\w+', item['text'], re.ASCII | re.I)
                and re.search(r'(?<!\w)' + re.escape(pair['target']['identity']) + r'(?!\w)', item['text'], re.ASCII)):
            amounts = {(Decimal(pair[side]['amount_ns']) / 1_000_000, 'ms') for side in ('target','baseline')}
            if amounts <= _quantities(item['text']):
                label = {'running':'运行时间', 'runnable':'就绪等待', 'sleep':'睡眠时间',
                         'io':'I/O 等待', 'd':'不可中断等待'}[pair['scheduler_state']]
                item['text'] = (item['text'].rstrip('。') + f'。对应帧的主线程{label}（{metric}）'
                                f'目标为 {primary["target"]}，基线为 {primary["baseline"]}。')
    if isinstance(item,dict) and isinstance(claim:=item.get('claim'),list) and len(claim)==1:
        item=dict(item,claim=claim[0])
    answer = dict(overview='操作观测。', overview_refs=refs, items=[item])
    try:
        return _validate(answer, facts, planned=True)['items'][0], None
    except ValueError as error:
        primary = facts.get(refs[0], {}) if isinstance(refs, list) and refs and isinstance(refs[0], str) else {}
        group = primary.get('root_group_ref')
        text = item.get('text') if isinstance(item, dict) else None
        if primary.get('kind') != 'preanalysis_root' or not group or not isinstance(text, str):
            raise
        lead, *rest = re.split(r'(?<=[。！？；])', text, maxsplit=1)
        if not rest:
            raise
        support = [ref for ref in refs[1:] if isinstance(ref, str) and
                   facts.get(ref, {}).get('kind') == 'saved_frame_observation' and any(
                       group in groups for groups in facts[ref].get('preanalysis_groups_by_frame', {}).values())]
        if not support:
            raise
        safe_refs = [refs[0], *dict.fromkeys(support)]
        repaired = dict(item, text=lead.rstrip('；') + ('。' if lead.endswith('；') else ''), refs=safe_refs)
        finding, = _validate(dict(answer, overview_refs=safe_refs, items=[repaired]), facts, planned=True)['items']
        return finding, f'{error} Published the independently supported leading observation.'


def _supply_placement_table(group, facts):
    rows, refs = [], []
    for ref, fact in facts.items():
        placement = fact.get('cpu_placement')
        if not placement or not any(group in groups for groups in fact['preanalysis_groups_by_frame'].values()):
            continue
        label = ('目标' if fact['side'] == 'target' else '基线') + f' VSync {fact["vsync_id"]}'
        refs.append(ref)
        for thread in placement:
            running = []
            for entry in thread['observed_cpus']:
                low, high = entry['minimum'], entry['maximum']
                frequency = low if low == high else f'{low.removesuffix(" MHz")}–{high}'
                running.append(f'CPU {entry["cpu"]} · {frequency}')
            affinity = ['允许 CPU ' + '、'.join(map(str, mask)) for mask in thread['next_info_allowed_cpus']]
            rows.append([label, f'{thread["role"]} TID {thread["thread_id"]}', '\n'.join(running),
                         '\n'.join(affinity) or '未保存有效 next_info'])
    return (dict(columns=['代表帧', '线程', '实际运行核与频点', '绑核证据'], rows=rows,
                 unit_note='两侧为独立帧样本，频点为已保存运行切片的观测范围。'), refs) if rows else (None, [])


def _lock_site_text(side, vsync, site):
    fields = [field.strip() for field in site.rstrip('。').split('；') if field.strip()]
    point = fields[0].removeprefix('锁等待：')
    details = [field for field in fields[1:] if not (
        field.startswith('点位墙钟') or re.fullmatch(r'\d+ 个片段', field))]
    return f'{side} VSync {vsync} 在 {point} 等待，' + '，'.join(details) + '。'


def _publish_planned_answer(answer, facts):
    """Check the organization and retain independently supported conclusions."""
    outline = answer['outline']
    warnings = []
    items = answer.get('items')
    if not isinstance(items, list):
        items = []
        warnings.append('invalid operation summary items')
    if not isinstance(outline, dict):
        outline = {}
    plans = outline.get('findings', [])
    if items and all(isinstance(item, dict) and isinstance(item.get('title'), str) and
                     item['title'].strip() and isinstance(item.get('text'), str) and
                     isinstance(item.get('refs'), list) and 'scope' in item for item in items):
        plans = [dict(primary_ref=next(iter(item['refs']), None),
                      **{k:item[k] for k in ('scope','boundary','priority') if k in item}) for item in items]
        items = [dict(text=item['title'].strip().rstrip('。')+'。'+item['text'],
                      claim=item.get('claim'), refs=item.get('refs')) for item in items]
    if not isinstance(plans, list) or len(plans) != len(items):
        plans = []
        warnings.append('operation summary outline must match the findings')
    angle, lead_ref = outline.get('angle'), outline.get('lead_ref')
    try:
        overview = _validate(dict(overview=answer.get('overview'), overview_refs=answer.get('overview_refs'),
                                  items=[]), facts, planned=True)['overview']
        if lead_ref not in overview['refs']:
            raise ValueError('operation summary outline must cite the lead evidence in the overview')
        _check_outline_scope(outline.get('lead_scope'), facts[lead_ref])
    except ValueError as error:
        warnings.append(str(error))
        overview = dict(text='', refs=[])
    if not isinstance(angle, str) or not angle.strip():
        warnings.append('operation summary outline must explain its angle')
    findings = []
    primary_scopes = set()
    retained_warnings = []
    for index, item in enumerate(items):
        try:
            finding, repair_warning = _validate_planned_item(item, facts)
        except ValueError as error:
            warnings.append(str(error))
            continue
        if repair_warning:
            warnings.append(repair_warning)
            retained_warnings.append(repair_warning)
        primary = finding['refs'][0]
        plan = plans[index] if plans else None
        if not isinstance(plan, dict) or plan.get('primary_ref') != primary:
            warnings.append('operation summary finding must cite the planned primary evidence first')
            continue
        scope = plan.get('scope')
        try:
            _check_outline_scope(scope, facts[primary])
        except ValueError as error:
            independent = _independent_root_summary(facts[primary]) if scope == 'comparable_stage' else None
            if independent is None:
                warnings.append(str(error))
                continue
            warnings.append(f'{primary}: {error}; published using independent root statistics')
            retained_warnings.append(warnings[-1])
            finding.update(text=independent, refs=[primary], scope='independent')
            root = facts[primary]
            if delta := root.get('recorded_impact_delta'):
                value = Decimal(delta.split()[0])
                unit = '累计影响估算' if root.get('impact_caliber') else '记录时长'
                direction = '多' if value > 0 else '少'
                finding['title'] = (f'{root["name"]}目标{unit}比基线{direction} {abs(value)} ms'
                                    if value else f'{root["name"]}两侧{unit}相同')
            plan = {key: value for key, value in plan.items() if key != 'boundary'}
        bound = [facts[ref] for ref in finding['refs']]
        root_groups = {fact['root_group_ref']: fact for fact in bound
                       if fact['kind'] == 'preanalysis_root' and fact.get('root_group_ref')}
        categories = {fact.get('category') for fact in root_groups.values()}
        if len(categories) > 1 and not any(
                root_groups.keys() <= set(groups) for fact in bound
                for groups in (fact.get('preanalysis_groups_by_frame') or {}).values()):
            warnings.append('different preanalysis mechanisms require shared frame or dependency evidence to combine')
            continue
        topic = (primary, scope if facts[primary].get('saved_frame_placement') else None)
        if topic in primary_scopes or any(finding['text'] == earlier['text'] for earlier in findings):
            warnings.append('operation summary repeats a finding or its primary evidence')
            continue
        if (priority := plan.get('priority')) in ('P1', 'P2', 'P3'):
            finding['priority'] = priority
        primary_fact = facts[primary]
        if group := primary_fact.get('root_group_ref'):
            frames = {side: [] for side in ('target', 'baseline')}
            lock_sites = []
            for ref, fact in facts.items():
                if fact['kind'] == 'saved_frame_observation' and fact.get('vsync_id') is not None and any(
                        group in groups for groups in fact['preanalysis_groups_by_frame'].values()):
                    label = f'VSync {fact["vsync_id"]}'
                    if duration := fact.get('frame_window_duration'):
                        label += f'（帧窗口 {duration}）'
                    for observation in fact.get('findings', ()):
                        site = observation.get('saved_observation', '')
                        if (primary_fact.get('category') == 'lock_contention'
                                and site.startswith('锁等待：') and '关联线程' in site):
                            side = '目标' if fact['side'] == 'target' else '基线'
                            lock_sites.append(_lock_site_text(side, fact["vsync_id"], site))
                            if ref not in finding['refs']:
                                finding['refs'].append(ref)
                        if observation.get('root_group_ref') == group and observation.get('function') and observation.get('recorded_impact'):
                            label += f'，{observation["function"]} {observation["recorded_impact"]}'
                            if 'function_calls' in observation:
                                label += f'（{observation["function_calls"]} 次）'
                    frames[fact['side']].append(label)
            if lock_sites:
                # Keep each measured wait and its thread provenance together, even
                # when the same representative frame contains several lock records.
                finding['title'] = '锁竞争'
                finding['text'] = ''.join(dict.fromkeys(lock_sites))
            finding['comparison_rows'] = [
                [side_label, values.get('affected', ''), values.get('recorded_impact', '未量化'),
                 '、'.join(frames[side]) or '无已保存样本']
                for side, side_label in (('target', '目标'), ('baseline', '基线'))
                if (values := primary_fact.get(side))]
        if primary == lead_ref and primary_fact.get('jank_stage_distribution'):
            finding['overview_evidence'] = True
        if facts[primary].get('category') == 'cpu_supply' and (group := facts[primary].get('root_group_ref')):
            table, placement_refs = _supply_placement_table(group, facts)
            if table:
                finding['evidence_table'] = table
                finding['refs'] = list(dict.fromkeys(finding['refs'] + placement_refs))
        if 'boundary' in plan:
            boundary = plan['boundary']
            if not isinstance(boundary, str) or not _BOUNDARY_SENTENCE.fullmatch(boundary.strip()):
                warnings.append(f'operation summary boundary for {primary} must be one sentence')
            elif missing := unbound_quantities(boundary, bound):
                quantities = ', '.join(f'{n} {unit}' for n, unit in sorted(missing))
                warnings.append(f'operation summary boundary must use evidence from the same finding: '
                                f'unbound quantity ({quantities}) in refs {finding["refs"]}')
            elif not _EVIDENCE_GAP.search(boundary):
                warnings.append(f'operation summary boundary for {primary} must identify an evidence gap')
            else:
                finding['evidence_boundary'] = boundary.strip()
        primary_scopes.add(topic)
        findings.append(finding)
    summary = dict(overview=overview, items=findings, presentation='evidence_details')
    _ground_frame_overview(summary, facts)
    summary['show_operation_overview'] = bool(overview['text']) and summary['overview'] is overview
    _prioritize_frame_regressions(findings, facts)
    if retained_warnings:
        summary['retained_warnings']=retained_warnings
    return summary, ' | '.join(dict.fromkeys(warnings))


def _prioritize_frame_regressions(findings, facts):
    """Enforce the relative ordering only when both comparison types are present."""
    extra_frames, longer_duration = [], []
    for item in findings:
        fact = facts[item['refs'][0]]
        placement = fact.get('saved_frame_placement')
        if placement:
            if any(int(pair['target'].split()[0]) > int(pair['baseline'].split()[0])
                   for pair in placement['counts'].values()):
                extra_frames.append(item)
            continue
        if distribution := fact.get('jank_stage_distribution'):
            if any(distribution[key]['target'] > distribution[key]['baseline'] for key in ('inside', 'outside')):
                extra_frames.append(item)
            continue
        if fact['kind'] != 'preanalysis_root':
            continue
        target, baseline = (fact.get(side) or {} for side in ('target', 'baseline'))
        if not all(side.get('affected') for side in (target, baseline)):
            continue
        count, reference = (int(side['affected'].split()[0]) for side in (target, baseline))
        if count > reference:
            extra_frames.append(item)
        elif count == reference and all(side.get('recorded_impact') for side in (target, baseline)):
            if Decimal(target['recorded_impact'].split()[0]) > Decimal(baseline['recorded_impact'].split()[0]):
                longer_duration.append(item)
    if not extra_frames or not longer_duration:
        return
    # Reserve a lower grade for duration-only findings when all three grades are in use.
    graded_durations = any(item.get('priority') for item in longer_duration)
    for item in extra_frames:
        if graded_durations and item.get('priority') == 'P3':
            item['priority'] = 'P2'
    lowest = max((int(item['priority'][1]) for item in extra_frames if item.get('priority')), default=0)
    for item in longer_duration:
        if item.get('priority') and int(item['priority'][1]) <= lowest:
            item['priority'] = f'P{lowest + 1}'
    ordered = sorted(extra_frames, key=lambda item: item.get('priority', 'P4'))
    ordered.extend(sorted(longer_duration, key=lambda item: item.get('priority', 'P4')))
    slots = [i for i, item in enumerate(findings) if item in ordered]
    for i, item in zip(slots, ordered):
        findings[i] = item


def _difference_category(fact):
    cause = fact.get('category') or fact.get('root_cause_id') or ''
    state = str(fact.get('scheduler_state') or '').lower()
    if cause in ('lock_contention', 'art_runtime_lock', 'java_monitor', 'android_monitor_wait', 'lock_worker_runnable') or fact.get('kind') == 'paired_lock':
        return '锁阻塞'
    if cause in ('io_blocking', 'io_wait') or state == 'io':
        return 'I/O 阻塞'
    if (cause in ('sleep_dependency', 'gc_pause', 'bufferqueue_wait', 'binder_wait', 'harmony_buffer_wait',
                  'harmony_ffrt_wait', 'harmony_ipc_wait') or cause.startswith('sparse_blocker_')
            or state == 'sleep' and fact.get('root_cause_scope') == 'blocking_dependency'):
        return 'Sleep 阻塞'
    if cause in ('cpu_supply', 'cpu_scheduling_delay') or state == 'runnable':
        return '供给类'
    if cause in ('function_load', 'image_decode', 'android_rv_create', 'android_rv_bind',
                 'shader_cache_cpu', 'thread_high_load', 'image_encode', 'texture_upload', 'shader_compile',
                 'jit_compile', 'android_repeated_traversal', 'compose_recomposition', 'harmony_dirty_layout',
                 'harmony_text_measure', 'harmony_lazy_build', 'harmony_custom_build', 'harmony_rs_marshal',
                 'harmony_animation') or state == 'running':
        return '负载类'


def _attach_trace_points(summary, facts):
    for item in summary['items']:
        cited = [facts[r] for r in item['refs'] if r in facts]
        if cited and (category := _difference_category(cited[0])):
            item['difference_category'] = category
        roots = [fact for fact in cited if fact.get('kind') == 'preanalysis_root']
        if item.get('difference_category') == '供给类':
            for root in roots:
                if not (supply := root.get('saved_supply_samples')):
                    continue
                notes = [f'目标 {supply["target_jank_samples"]} 个已保存丢帧样本中，'
                         f'{supply["measured_frames"]} 帧记录了该组整帧供给损失估算。此统计只覆盖丢帧样本。']
                for sample in supply['samples']:
                    sides = []
                    baseline = (sample.get('baseline') or {}).get('estimates', {})
                    target = sample['target']['estimates']
                    metrics = [name for name in ('限频','提频慢','核簇损失') if name in target and
                               Decimal(target[name].split()[0]) > Decimal(baseline.get(name, '0').split()[0])]
                    for side, label in (('target','目标'), ('baseline','配对基线')):
                        if record := sample.get(side):
                            parts = [name + ' ' + record['estimates'][name] for name in metrics
                                     if name in record['estimates']]
                            if parts:
                                sides.append(f'{label} {record["vsync"]}：' + '、'.join(parts))
                    if sides:
                        notes.append(('目标侧观察，缺同口径基线。' if not baseline else '') + '；'.join(sides) + '。')
                notes.append('上述分项为整帧累计估算，单凭这些量测无法定位到帧内阶段，也无法判定绑核或其他线程抢占。')
                observations = item.setdefault('sample_observations', [])
                observations.extend(note for note in notes if note not in observations)
        if item.get('difference_category') == '负载类':
            for root in roots:
                for metric in root.get('saved_exclusive_running', ()):
                    if 'target' not in metric or ('difference' in metric and Decimal(metric['difference'].split()[0]) <= 0):
                        continue
                    parts = [f'{name} {v["frames"]} 帧、{v["calls"]} 次调用，排他 Running {v["exclusive_running"]}'
                             + (f'，等效大核 {v["equivalent_exclusive_running"]}' if 'equivalent_exclusive_running' in v else '')
                             + (f'（其中 {v["uncovered"]} 缺频点未折算）' if v.get('uncovered') else '')
                             for side,name in (('target','目标'),('baseline','基线')) if (v := metric.get(side))]
                    if delta := metric.get('difference'):
                        parts.append(f'等效大核排他 Running 累计差 {delta}')
                    else:
                        parts.append('对侧缺同口径量测，差值未定')
                    note = f'{metric["function"]}（{metric["thread_role"]}）负载：' + '；'.join(parts) + '。'
                    observations = item.setdefault('sample_observations', [])
                    if note not in observations:
                        observations.append(note)
        groups = {root.get('root_group_ref') for root in roots}
        points = [point for root in roots for point in root.get('points', ())]
        for fact in cited:
            for obs in fact.get('findings', ()):
                evidence = obs.get('saved_observation', '')
                if obs.get('root_group_ref') in groups:
                    if point := obs.get('function'):
                        points.append(point)
                    elif match := re.match(r'([A-Za-z_][\w.:/-]*(?: [A-Za-z_][\w.:/-]*)*)\s*(?:：|\s+\d+[.\d]* ms)', evidence):
                        point = match[1]
                        if point != 'Java':
                            points.append(point)
                if roots and roots[0].get('category') == 'lock_contention' and evidence.startswith('锁等待：'):
                    point = evidence.partition('：')[2].partition('；')[0]
                    if point in item['text']:
                        points.append(point)
        for fact in cited:
            point = fact.get('function')
            if point and point in item['text'] and (not roots or fact.get('side') != 'baseline'):
                points.append(point)
        if points:
            item['trace_points'] = list(dict.fromkeys(points))


def _publish_regressions(summary, facts):
    items = []
    for item in summary['items']:
        primary = facts.get(next(iter(item['refs']), ''), {})
        text = item['text']
        metrics = primary.get('saved_exclusive_running', ())
        if len(metrics) == 1 and Decimal(metrics[0].get('difference','0').split()[0]) > 0:
            metric = metrics[0]
            item['title'] = f'{primary["name"]}（{metric["function"]}）累计负载增加'
            item['text'] = (f'按两侧独立丢帧样本统计，目标 {metric["target"]["frames"]} 帧，'
                            f'基线 {metric["baseline"]["frames"]} 帧，目标等效大核排他 Running 累计多 {metric["difference"].lstrip("+")}。')
            text = item['text']
        if primary.get('saved_supply_samples'):
            supply = primary['saved_supply_samples']
            item.update(title='CPU 供给分项（整帧估算）',
                        text=f'目标 {supply["target_jank_samples"]} 个丢帧样本中有 {supply["measured_frames"]} 帧记录了供给损失。')
            # The observations below name only worsening components and unpaired samples.
            item.pop('comparison_rows', None)
        elif re.search(r'未(?:显示|见|构成)(?:明显|目标侧)?增量|无明显(?:差异|增量)|不构成目标侧变慢', text):
            if not re.search(r'目标(?:侧)?(?:多出|多|增加|更慢)\s*\d',text):
                continue
        item['text'] = ''.join(part for part in re.split(r'(?<=。)', item['text'])
                               if not re.search(r'两(?:侧|者).{0,16}(?:相近|接近|持平)',part))
        if item['text'].strip():
            items.append(item)
    cited = {ref for item in items for ref in item['refs']}
    for ref, root in facts.items():
        if ref in cited:
            continue
        for metric in root.get('saved_exclusive_running', ()):
            if Decimal(metric.get('difference','0').split()[0]) > 0:
                items.append(dict(title=f'{metric["function"]} 的累计负载增加',
                                  text=f'两侧独立丢帧样本中，目标 {metric["target"]["frames"]} 帧，'
                                       f'基线 {metric["baseline"]["frames"]} 帧，目标等效大核排他 Running 多 {metric["difference"].lstrip("+")}。',
                                  refs=[ref]))
    summary['items'] = items


def _publish_sleep_waits(summary, facts):
    groups = {}
    for ref, fact in facts.items():
        if wait := fact.get('saved_wait'):
            groups.setdefault((wait['site'], wait['blocker'], wait.get('function')), []).append((ref, fact))
    for (site, blocker, function), records in groups.items():
        group_ids = {fact['saved_wait']['group'] for _, fact in records} - {None}
        related = [item for item in summary['items'] if any(
            r in {ref for ref, _ in records} or (facts[r].get('root_group_ref') in group_ids)
            or (facts[r].get('saved_sleep_dependency') or {}).get('blocker_name') == blocker and site in facts[r].get('root_cause','')
            for r in item['refs'])]
        lines, refs, frames = [], [], set()
        for ref, fact in records:
            wait = fact['saved_wait']
            duration = wait['wait_ns']
            base = wait.get('baseline_wait_ns')
            if base is not None and duration <= base:
                continue
            frames.add(fact['target_vsync'])
            refs.append(ref)
            line = (f'目标 VSync {fact["target_vsync"]}，线程 {wait["waiting_tid"]} 在 {site} 等待 '
                    f'{blocker}（TID {wait["blocker_tid"]}），依赖链记录的等待为 {duration/1e6:.3f} ms。')
            if function and wait.get('function_ns') is not None:
                line += f'等待期间，阻塞线程执行 {function}，运行 {wait["function_ns"]/1e6:.3f} ms。'
            elif wait.get('activity'):
                line += wait['activity'].rstrip('。') + '。'
            line += ('缺少同口径基线等待量测。' if base is None else
                     f'配对基线 {fact["baseline_vsync"]} 等待 {base/1e6:.3f} ms，目标多等 {(duration-base)/1e6:.3f} ms。')
            lines.append(line)
        for item in related:
            summary['items'].remove(item)
        if lines:
            result = dict(title=f'{site} 等待 {blocker}，涉及 {len(frames)} 帧', text=''.join(lines), refs=refs)
            if related and related[0].get('priority'):
                result['priority'] = related[0]['priority']
            summary['items'].append(result)


def _publish_lock_waits(summary, facts):
    for ref, fact in facts.items():
        if not (samples := fact.get('saved_lock_samples')):
            continue
        related = [item for item in summary['items'] if any(
            facts[r].get('root_group_ref') == fact['root_group_ref'] for r in item['refs'])]
        lines, frames = [], set()
        for sample in samples:
            vsync = sample['vsync']
            if not sample['sites']:
                if sample['observation']:
                    lines.append(f'目标 VSync {vsync}：{sample["observation"]}。该记录未给出具体锁和已确认的持锁者。')
                    frames.add(vsync)
                continue
            for site in sample['sites']:
                baseline = site.get('baseline_ns')
                if baseline is not None and site['target_ns'] <= baseline:
                    continue
                text = _lock_site_text('目标', vsync, site['evidence'])
                if site.get('kind') == 'java_monitor':
                    text += '该点位等待 Java Monitor，保存记录未标识具体对象实例。'
                elif site.get('kind') == 'art_runtime_lock':
                    text += '记录给出 ART 锁名，未给出申请锁的函数点位。'
                if '唤醒推导' in site['evidence']:
                    text += '该线程仅由唤醒关系关联，持锁者身份未确认。'
                elif '锁点位记录' in site['evidence'] and '持锁者' not in site['evidence']:
                    text += '锁点位记录了关联线程，未单独确认持锁身份。'
                if baseline is not None:
                    text += (f'配对基线 {site["baseline_vsync"]} 的实测阻塞并集为 {baseline/1e6:.3f} ms，'
                             f'目标多等 {(site["target_ns"]-baseline)/1e6:.3f} ms。')
                frames.add(vsync)
                lines.append(text)
        for item in related:
            summary['items'].remove(item)
        if lines:
            title = f'锁竞争涉及目标 {len(frames)} 帧'
            note = '' if any('配对基线' in line for line in lines) else '缺少同口径基线锁等待量测，仅列目标侧现场。'
            result = dict(title=title, text=''.join(dict.fromkeys(lines)) + note, refs=[ref])
            if related and related[0].get('priority'):
                result['priority'] = related[0]['priority']
            summary['items'].append(result)


def _publish_io_waits(summary, facts, paired_windows=()):
    groups = [(ref, f['saved_io_samples']) for ref,f in facts.items() if f.get('saved_io_samples')]
    if not groups:
        return
    related = [i for i in summary['items'] if i['refs'] and _difference_category(facts[i['refs'][0]]) == 'I/O 阻塞']
    for item in related:
        summary['items'].remove(item)
    for ref, samples in groups:
        frames, lines = set(), []
        window_refs=[]
        for sample in samples:
            base = sample.get('baseline') or {}
            delta = {}
            for field in ('count','wait_ns'):
                if isinstance(sample.get(field),int) and isinstance(base.get(field),int):
                    delta[field] = sample[field] - base[field]
            if delta and max(delta.values()) <= 0:
                continue
            frames.add(sample['vsync'])
            role = {'main':'主线程','render':'渲染线程'}.get(sample['role'],sample['role'] or '线程')
            text = f'目标 VSync {sample["vsync"]}，{sample["thread"] or role}（TID {sample["tid"]}）'
            text += f'在 {sample["site"]} 等待。' if sample['site'] else '的 I/O 等待点位未记录。'
            if sample['file']:
                text += f'文件 {sample["file"]}，'
            else:
                text += '文件路径和 dev/ino 均未记录，'
            text += (sample['direction'] or '读写类型未记录') + '。'
            text += f'I/O {sample["count"]} 次。' if sample['count'] is not None else 'I/O 次数未记录。'
            if sample['wait_ns'] is not None:
                text += f'该文件 I/O 等待 {sample["wait_ns"]/1e6:.3f} ms。'
            elif sample['thread_wait_ns'] is not None:
                text += f'该线程在帧内的 I/O 阻塞共 {sample["thread_wait_ns"]/1e6:.3f} ms。'
            if delta:
                increases = []
                if delta.get('count',0)>0:
                    increases.append(f'多 {delta["count"]} 次 I/O（基线 {base["count"]} 次）')
                if delta.get('wait_ns',0)>0:
                    increases.append(f'多等 {delta["wait_ns"]/1e6:.3f} ms（基线 {base["wait_ns"]/1e6:.3f} ms）')
                text += f'与配对基线 {sample["baseline_vsync"]} 相比，' + '、'.join(increases) + '。'
                if 'count' not in delta:
                    text += '次数缺同口径双侧量测。'
                if 'wait_ns' not in delta:
                    text += '文件等待时长缺同口径双侧量测。'
            elif window:=next((q for q in sorted(paired_windows,key=lambda q:q.get('window_family')!='storage_io') if len(q.get('refs',[]))==2 and
                    q['windows']['target'].get('observation_id')==sample.get('observation_id') and
                    q['windows']['target'].get('thread_id')==sample['tid'] and
                    all(w.get('covered_ns')==w.get('window_ns') and 'io_wait' in w.get('durations',{})
                        for w in q['windows'].values())),None):
                target,baseline=(window['windows'][s] for s in ('target','baseline'))
                text+=(f"同口径线程 I/O 等待，目标 {target['durations']['io_wait']}，"
                       f"配对基线 {baseline['vsync']} 为 {baseline['durations']['io_wait']}。")
                window_refs.extend(window['refs'])
            else:
                text += '缺少同口径基线，仅列目标侧现场。'
            lines.append(text)
        if lines:
            first = samples[0]
            # A pair-window finding can describe the same thread wait without a root-group ref.
            # Merge only window-only I/O findings actually covered by this group's comparison.
            for item in list(summary['items']):
                witnesses=[facts[r] for r in item['refs']]
                if (window_refs and any(w.get('side')=='target' for w in witnesses) and
                        all(w.get('family')=='storage_io' for w in witnesses) and
                        all(any(w.get('observation_id')==facts[r].get('observation_id') and
                                w.get('thread_id')==facts[r].get('thread_id') for r in window_refs) for w in witnesses) and
                        all(any(w.get('observation_id')==s.get('observation_id') and w.get('thread_id')==s['tid']
                                for s in samples) for w in witnesses if w.get('side')=='target')):
                    window_refs.extend(item['refs'])
                    summary['items'].remove(item)
            label = ' '.join(v for v in (first['file'],first['direction']) if v)
            result = dict(title=f'{label or "线程 I/O 等待"}，涉及目标 {len(frames)} 帧',
                          difference_category='I/O 阻塞',text=''.join(dict.fromkeys(lines)),
                          refs=list(dict.fromkeys([ref,*window_refs])))
            priority = next((item['priority'] for item in related if ref in item['refs'] and item.get('priority')), None)
            if priority:
                result['priority'] = priority
            summary['items'].append(result)


def _ground_frame_overview(summary, facts):
    """Describe repeated frame costs and event placement at their measured scopes."""
    distribution = ''
    principal = None
    for item in summary['items']:
        fact = facts[item['refs'][0]]
        if placement := fact.get('saved_frame_placement'):
            counts = placement['counts']
            locations = []
            stage = placement['start_anchor']+'至'+placement['end_anchor']+'期间'
            for key, label in (('inside', stage), ('before', placement['start_anchor']+'前'),
                               ('after', placement['end_anchor']+'后'), ('overlaps_boundary', '跨越阶段边界')):
                target, baseline = (counts[key][side] for side in ('target', 'baseline'))
                if key == 'inside' or target != '0 帧' or baseline != '0 帧':
                    delta = int(target.split()[0]) - int(baseline.split()[0])
                    net = f'（目标多 {delta} 帧）' if delta > 0 else ''
                    locations.append(f'{label}目标 {target}、基线 {baseline}{net}')
            distribution = '，'.join(locations)+'。'
            item.update(overview_evidence=True, text=distribution)
        elif principal is None:
            principal = fact
    if not principal or len(principal.get('points', ())) != 1 or not principal.get('root_group_ref'):
        return
    point, = principal['points']
    sides = {'target': [], 'baseline': []}
    refs = []
    for ref, frame in facts.items():
        if frame.get('kind') != 'saved_frame_observation' or not frame.get('frame_window_duration'):
            continue
        for obs in frame.get('findings', ()):
            if (obs.get('root_group_ref') == principal['root_group_ref'] and obs.get('function') == point
                    and obs.get('recorded_impact')):
                sides[frame['side']].append((Decimal(frame['frame_window_duration'].split()[0]),
                                            Decimal(obs['recorded_impact'].split()[0])))
                refs.append(ref)
                break
    target, baseline = sides.values()
    if min(len(target), len(baseline)) < 2 or any(
            min(row[i] for row in target) <= max(row[i] for row in baseline) for i in (0, 1)):
        return
    def span(rows, index):
        values = [row[index] for row in rows]
        return f'{min(values)}–{max(values)} ms' if min(values) != max(values) else f'{min(values)} ms'
    text = (f'目标侧的 {point} 在 {len(target)} 个代表帧中都更耗时：每帧 {span(target, 1)}，'
            f'基线 {len(baseline)} 个代表帧为 {span(baseline, 1)}。')
    summary['overview'] = dict(text=text+distribution, refs=list(dict.fromkeys(summary['overview']['refs']+refs+
        [item['refs'][0] for item in summary['items'] if item.get('overview_evidence')])))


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


def _preanalysis_roots(row, comparisons=None):
    operation_statistics = row.get('operation_statistics') or {}
    evidence = row.get('operation_evidence') or {}
    from .operation_ledger import issue_comparisons
    if comparisons is None:
        comparisons=issue_comparisons(evidence.get('preanalysis_pair_differences',()))
    groups = operation_statistics.get('retained_statistics') or evidence.get('preanalysis_statistics') or ()
    for group in groups:
        statistics = group['statistics']
        root = dict(kind='preanalysis_root', name=group['title'])
        if evidence.get('schema')=='single-version-summary/1' and 'displayed_frames' in group:
            if not group['displayed_frames']:
                continue
            root['displayed_count']=group['displayed_frames']
        if group.get('root_group_ref'):
            root['root_group_ref']=group['root_group_ref']
        if category := group.get('root_cause_id'):
            if category in ('unknown', 'content_submission_observed'):
                continue
            root['category'] = category
            if category=='cpu_supply':
                root['impact_caliber'] = ('combined_root_impact_estimate' if len(statistics.get('roots', ())) > 1
                                          else 'cpu_supply_loss_estimate')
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
            # A missing baseline has a statistics shell with a null frame count.
            # Only an observed side can supply a count, including a measured zero.
            if values is None or values['target_frames'] is None:
                continue
            root[side] = dict(affected=f'{values["target_frames"]} 帧')
            if 'io_files' in group:
                file = group['io_files'].get(side)
                root[side]['representative_io_file'] = None
                if file:
                    detail = {key:file[key] for key in ('file', 'count', 'estimated') if key in file}
                    duration = file.get('impact_duration_ns', file.get('impact_ns'))
                    if duration is not None:
                        detail['file_impact'] = f'{duration/1e6:.3f} ms'
                    root[side]['representative_io_file'] = detail
            if values.get('target_ns') is not None:
                root[side]['recorded_impact'] = f'{values["target_ns"]/1e6:.3f} ms'
                if values.get('unquantified_roots') and evidence.get('schema')=='single-version-summary/1':
                    root[side]['partial_impact'] = True
        measured = [root.get(side, {}).get('recorded_impact') for side in ('target', 'baseline')]
        if all(measured) and (root.get('root_group_ref') or root.get('category')):
            difference = Decimal(measured[0].split()[0]) - Decimal(measured[1].split()[0])
            root['recorded_impact_delta'] = f'{difference:.3f} ms'
        if root.get('category') in ('sleep_dependency','art_runtime_lock','java_monitor','lock_contention'):
            target_names=[r['name'] for r in statistics.get('roots',()) if r.get('target_frames') and r.get('name')]
            if target_names:
                root['name']='；'.join(target_names)
            elif statistics.get('target_frames')==0:
                root['name']='基线侧等待记录'
        from .operation_independent import comparison_notes
        if notes:=comparison_notes(evidence,root.get('root_group_ref')):
            root['independent_samples']=notes
        comparison=comparisons.get(root.get('root_group_ref'))
        if comparison:
            root['pair_summary']=comparison
            if comparison.get('point') and not root.get('points'):
                root['points']=[comparison['point']]
        target=root.get('target',{})
        base=root.get('baseline',{})
        n=target.get('affected')
        if n and n!='0 帧' and base:
            if comparison and comparison.get('wait_title'):
                prefix='代表帧' if n!='1 帧' else ''
                root['headline']=prefix+comparison['wait_title']+(f'（目标同类问题涉及 {n}）' if prefix else '，涉及 1 帧')
            elif root.get('category')=='io_blocking':
                obj=target.get('representative_io_file') or {}
                if not obj:
                    samples=[q['fact'] for q in (evidence.get('frame_followup') or {}).get('questions',())
                             if q.get('fact',{}).get('linked_wait') and q['fact'].get('side')=='target'
                             and q['fact'].get('observation_id') in {p['target_frame'] for p in evidence.get('preanalysis_pair_differences',())
                                if any(m['group']==root.get('root_group_ref') for m in p.get('issue_measurements',()))}]
                    if samples:
                        from .frame_followup import describe
                        sample=max(samples,key=lambda f:f['linked_wait']['wait_ns'])
                        obj=sample['linked_wait']
                        root['io_observation']=dict(target_frame=sample['observation_id'],observation=describe(sample))
                file=('代表文件'+('推定为' if obj.get('estimated') else '为')+obj['file']
                      if obj.get('file') else '文件未定位')
                label='主线程 I/O 等待' if comparison and comparison['metric']=='主线程 I/O 等待' else 'I/O 等待'
                change=''
                if comparison:
                    delta=comparison['delta_ns']
                    change=f"{comparison['pairs']} 对帧已记录等待累计差 {delta/1e6:+.3f} ms，"
                root['headline']=f"{label}涉及目标 {n}、基线 {base['affected']}，{change}{file}"
            elif root.get('category')=='function_load' and len(root.get('points',()))==1:
                point=root['points'][0]
                # Root groups may contain the same point on other threads. The
                # paired operands here belong to the main threads exclusively.
                label=point if '；' in root['name'] else root['name'].removesuffix('高负载').strip()
                if point not in label:
                    label+=f'（{point}）'
                if comparison and comparison['delta_ns']>0:
                    from .attribution_review import frame_load
                    root['headline']=(f"主线程 {label} {frame_load(comparison)}，"
                                      f"目标涉及 {n}、基线 {base['affected']}")
                if (n==base['affected'] and (comparison or {}).get('call_delta',0)<=0 and
                        ((comparison or {}).get('delta_ns',0)>0 or Decimal(root.get('recorded_impact_delta','0').split()[0])>0)):
                    root['duration_only']=True
            if not comparison and not root.get('headline') and root.get('recorded_impact_delta') and base['affected']!='0 帧':
                change=Decimal(root['recorded_impact_delta'].split()[0])
                root['headline']=(f"{root['name']}，目标 {n}、基线 {base['affected']}，"
                                  f"独立样本累计影响差 {change:+.3f} ms（非逐帧差）")
        if not comparison and notes:
            lead=next((sample for sample in notes if sample['headline']),None)
            if lead and not root.get('headline'):
                root['headline']=lead['headline']
                root['sample_lead']=lead['observation']
                if root.get('category')=='function_load' and n and n==base.get('affected'):
                    root['duration_only']=True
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


def _prepare_operation_summary(row, settings, check, *, has_baseline, investigation, source_inputs,
                               execution_coverage=None, diagnostics=False, prepared_input=None):
    evidence = row.get('operation_evidence') or {}
    default_harness = 'langgraph' if not has_baseline and evidence.get('schema') == 'single-version-summary/1' else None
    harness = (settings or {}).get('operation_harness', default_harness)
    single_story = not has_baseline and bool(settings) and harness == 'langgraph'
    if not has_baseline and not evidence.get('summary_html') and investigation is None:
        return None
    existing = evidence.get('operation_summary') or {}
    phase = 'first' if investigation is None else 'revised'
    if phase == 'first' and existing.get('phase') == 'revised':
        return None

    from .operation_execution_flow import operation_trace_comparable
    from .operation_behavior_report import (drawing_observations, jank_stage_distribution, render_behavior,
                                            stage_interval_label, system_startup_notes)

    from .operation_ledger import contribution_key,issue_examples,issue_comparisons
    pairs=evidence.get('preanalysis_pair_differences',()) if has_baseline else ()
    examples=issue_examples(pairs)
    comparisons=issue_comparisons(pairs)
    roots = list(_preanalysis_roots(row,comparisons))
    for root in roots:
        if samples:=examples.get(root.get('root_group_ref')):
            root['pair_examples']=samples
    if single_story:
        for root in roots:
            root.pop('baseline', None)
            root.pop('recorded_impact_delta', None)
    saved_frames, placement = [], None
    lookup_frames = {}
    frame_balance = {}
    load_groups = {}
    supply_groups = {}
    staged = dict(path=prepared_input) if prepared_input is not None else None
    if investigation is not None or staged:
        from .operation_summary_saved_frames import saved_frame_evidence
        saved_frames, placement = saved_frame_evidence(row, investigation, check, prepared_input=staged,
            lookup=lookup_frames if settings else None, frame_balance=frame_balance if has_baseline else None,
            load_groups=load_groups if has_baseline else None, supply_groups=supply_groups)
        for root in roots:
            if supply := supply_groups.get(root.get('root_group_ref')):
                root['saved_supply_samples'] = supply
            if _difference_category(root) == '负载类' and (metrics := load_groups.get(root.get('root_group_ref'))):
                root['saved_exclusive_running'] = metrics
    executions = (evidence.get('execution_flow') or {}).get('executions') or ()
    saved = [] if roots and executions else [
        dict(kind='preanalysis', observation=text) for text in _saved_facts(evidence.get('summary_html',''))]
    if executions:
        durations = []
        covered_count = paired_count = similar_covered_count = 0
        for execution in executions:
            covered = (operation_trace_comparable(execution) and
                       (execution.get('execution_review') or {}).get('scope')!='excluded')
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
        if has_baseline and (references := list(system_startup_notes(executions))):
            saved[1]['system_startup_references'] = references
        if has_baseline and (distribution := jank_stage_distribution(executions)):
            saved[1]['jank_stage_distribution'] = distribution
            if placement:
                saved[1]['saved_frame_placement'] = placement
    if lanes:=row.get('operation_alignment'):
        observations=_bounded_facts((dict(kind='application_behavior',step=2,
            drawing_observation=text) for text in drawing_observations(lanes)),INPUT_BYTES//20)
        if observations:
            observations[0].update(drawing_lanes=len(lanes),included_lanes=len(observations))
            saved.extend(observations)
    from .operation_validity import review_facts
    saved[:0]=review_facts(row)
    if frame_startup := evidence.get('startup_frame_evidence'):
        saved.insert(0, _startup_frame_fact(frame_startup,has_baseline))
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
            f'其中 {sum(frame["status"] == "succeeded" and frame.get("method") != "native_group_check" for frame in frames)} 帧完成单帧诊断，'
            f'{sum(frame["status"] == "not_investigated" for frame in frames)} 帧未派发单帧诊断。'
            f'工作台收到 {len(checked)} 个帧窗口的批查回执，'
            '单帧根因的适用范围以原帧证据为准。')))
        if gaps:=planning.get('preanalysis_groups_without_diagnosis'):
            saved.append(dict(kind='preanalysis',observation='以下预分析分组缺少已诊断代表，原因有待核实。',groups=gaps))
    lock_groups = group_lock_work((investigation or {}).get('frame_comparisons') or ())
    deep, coverage = (_investigation_facts(investigation, check, lock_groups=lock_groups, include_report_text=True,
                                           review_comparison=has_baseline)
                      if investigation is not None else ([], {}))
    if verified := coverage.get('native_group_checks'):
        saved.insert(0, dict(kind='preanalysis', observation=(
            f'工作台对 {verified} 帧逐帧核验了同一调用路径的函数耗时，未单独派发调查。'
            '核验仅说明该函数耗时达到调查阈值，不能据此沿用代表帧的根因。')))
    if single_story and investigation:
        from .operation_story import single_frame_evidence
        saved.extend(single_frame_evidence(investigation, roots, deep, source_inputs, lookup_frames))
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
    saved.extend(sorted(saved_frames, key=lambda f: not (f.get('saved_wait') or f.get('saved_lock_samples') or f.get('saved_io_samples') or f.get('saved_render_samples'))))
    if planning:saved.extend(_planning_measurements(planning))
    groups_by_frame={(frame.get('target_frame') or {}).get('observation_id') or frame.get('target_observation_id'):groups
                     for frame in (investigation or {}).get('frame_comparisons',()) if (groups:=frame.get('preanalysis_root_groups'))}
    for fact in deep:
        if membership:={key:groups_by_frame[key] for key in fact.get('frames',()) if key in groups_by_frame}:
            fact['preanalysis_groups_by_frame']=membership
    paired_facts=[]
    mechanisms=set()
    for pair in sorted((p for p in pairs if 'delta_ns' in p),key=lambda p:-p['delta_ns']):
        mechanism=(pair['metric'],pair['function'],pair['state'])
        if pair.get('explanation'):
            mechanism+= (pair['target_frame'],pair['baseline_frame'])
        if mechanism in mechanisms:continue
        mechanisms.add(mechanism)
        measured=comparisons.get(contribution_key(pair))
        paired_facts.append(dict(kind='measurement',source='native_frame_difference',scope='paired_frame',
            metric=pair['metric'],function=pair['function'],state=pair['state'],
            **(dict(headline=measured['title'],pair_summary=measured) if measured else {}),
            **({'explanation':pair['explanation'],'status':pair['attribution_status']} if pair.get('explanation') else {}),
            target_frame=pair['target_frame'],baseline_frame=pair['baseline_frame'],
            target_vsync=pair['target_vsync'],baseline_vsync=pair['baseline_vsync'],
            target=f'{pair["target_ns"]/1e6:.6f} ms',baseline=f'{pair["baseline_ns"]/1e6:.6f} ms',
            difference=f'{pair["delta_ns"]/1e6:+.6f} ms',
            caliber='主线程同阶段双侧实测机制贡献' if 'attribution_status' in pair else '配对帧内同一机制的贡献耗时，基线缺失同类观测按零计'))
    for pair in pairs:
        if states:=pair.get('state_deltas_ns'):
            fact=dict(kind='measurement',source='paired_state_deltas',scope='paired_frame',
                target_frame=pair['target_frame'],baseline_frame=pair['baseline_frame'],
                target_vsync=pair['target_vsync'],baseline_vsync=pair['baseline_vsync'],
                differences={state:f'{delta/1e6:+.6f} ms' for state,delta in states.items()},
                caliber='帧对调度状态耗时差，目标减基线')
            if 'attribution_status' in pair:
                primary=pair.get('primary') or {}
                fact.update(caliber='主线程整窗与主要阶段，目标减基线，负值已计入净差',
                    status=pair['attribution_status'],wall_delta=f'{pair["wall_delta_ns"]/1e6:+.6f} ms',
                    primary={k.removesuffix('_ns'):(f'{v/1e6:.6f} ms' if k.endswith('_ns') else v)
                             for k,v in primary.items()},
                    target_gap=f'{pair["target_unknown_ns"]/1e6:.6f} ms',
                    baseline_gap=f'{pair["baseline_unknown_ns"]/1e6:.6f} ms')
            paired_facts.append(fact)
    if focus_facts:=evidence.get('focus_facts'):
        saved[:0]=focus_facts
        saved.extend(f for f in evidence['focus_measurements'] if f not in focus_facts)
    elif evidence.get('focus_measurements'):
        saved[:0]=evidence['focus_measurements']
    followup=evidence.get('frame_followup') or {}
    if followup:
        saved[:0]=[q['fact'] for q in followup['questions'] if 'fact' in q]
    if profile:=evidence.get('supply_breakdown'):
        from .supply_breakdown import operation_fact
        from .operation_independent import comparison_notes
        saved.insert(0,operation_fact(profile,examples.get('cpu_supply'),comparisons.get('cpu_supply'),
                                      comparison_notes(evidence,'cpu_supply')))
    if roster:=(investigation or {}).get('frame_decisions'):
        from .frame_investigation import depth_measurements
        for fact in depth_measurements(roster):
            (paired_facts if fact['scope']=='paired_frame' else saved).append(fact)
    from .operation_validity import case_execution_fact
    if catalog := case_execution_fact(row, execution_coverage):
        saved.insert(0, catalog)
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
    if followup:
        payload['frame_followup']=dict(reads=followup['reads'],
            questions=[{k:q[k] for k in ('id','observation_id','vsync','state','phase','status','reason','probe') if k in q}
                       for q in followup['questions']])
    if has_baseline and (account := evidence.get('frame_count_balance')):
        from .blocking_evidence import attach_wait_evidence
        attach_wait_evidence(facts.values(), evidence)
        # Preserve saved root-group references and pair-review evidence for the editor.
        saved_pairs = {frame['observation_id']: frame for frame in frame_balance.get('target_frames', ())}
        frames = [saved_pairs.get(frame['observation_id'], {}) | frame for frame in account['target_frames']]
        for frame in frames:
            frame.setdefault('groups', {})
            frame.setdefault('reason', '')
        frame_balance = dict(text=account['text'], target_frames=frames)
    if frame_balance:
        frames = list({f['observation_id']:f for f in frame_balance['target_frames']}.values())
        regressions = _frame_regressions(frames)
        if regressions:
            frame_balance['regression_by_status'] = regressions
            for pattern in operation_patterns(frames, regressions):
                facts[f'F{len(facts)+1}'] = pattern
            if all('issue_operands' in f['frame_attribution_difference'] for f in frames
                   if f.get('frame_attribution_difference') and not f.get('excluded')):
                frame_balance['has_issue_ledger'] = True
                for comparison in paired_issue_facts(frames,account.get('baseline_issue_keys')):
                    if 'baseline_issue_keys' not in account:
                        comparison['baseline_unverified']=True
                    facts[f'F{len(facts)+1}'] = comparison
            # Signed inputs have been reduced into group facts. Keep only the
            # existing bounded examples in the per-observation model context.
            frames = [dict(f, frame_attribution_difference={k:v for k,v in delta.items() if k not in ('issue_deltas','issue_operands')})
                      if (delta:=f.get('frame_attribution_difference')) else f for f in frames]
            limit = INPUT_BYTES // 3
            example_keys = ('function_changes','functions','lock_changes','lock_groups','wait_rows','blocking_evidence')
            selected = _bounded_facts(frames, limit)
            # Prefer all frames and both totals over extra examples.
            for count in (2, 0):
                if len(selected) == len(frames):
                    break
                compact = []
                for f in frames:
                    item = dict(f)
                    if delta := f.get('frame_attribution_difference'):
                        item['frame_attribution_difference'] = {
                            k: v[:count] if k in example_keys else v for k,v in delta.items()
                            if k not in ('schema','revision','target_observation_id','baseline_observation_id')
                            and (count or (k != 'breakdown_us' and k not in example_keys))}
                    compact.append(item)
                selected = _bounded_facts(compact, limit)
            # Number each observation as a citable measurement, independently of
            # which preanalysis groups were admitted on that side.
            for frame in selected:
                delta = frame.get('frame_attribution_difference')
                if not delta or frame.get('excluded'):
                    continue
                examples = []
                for key in example_keys:
                    for r in delta.get(key, ())[:2]:
                        examples.append({k:v for k,v in r.items() if k in (
                            'name','role','title','waiter','thread_name','part','delta_us','impact_us','load_us','duration_us','text')})
                ref = f'F{len(facts)+1}'
                facts[ref] = dict(kind='measurement', source='frame_attribution_difference', scope='frame_ledger',
                    target_frame=frame['observation_id'], baseline_frame=frame.get('baseline_observation_id'),
                    target_vsync=frame['target'], baseline_vsync=frame['baseline'], baseline_status=frame['status'],
                    basis=delta['status'], duration_us=delta['duration_us'], totals_us=delta['totals_us'],
                    examples=examples, allowed_claims=['measurement'])
        else:
            selected = _bounded_facts(frames, INPUT_BYTES // 8)
        frame_balance.update(target_frames=selected, omitted_frames=len(frames)-len(selected))
        payload['frame_count_balance'] = frame_balance
    if single_story:
        from .operation_story import operation_context
        payload['operation'] = dict(operation_context(row, lookup_frames, ()), mode='single')
    elif settings and settings.get('operation_harness')=='langgraph' and has_baseline:
        from .operation_story import operation_context
        payload['operation']=operation_context(row,lookup_frames,executions)
        if not frame_balance and len(counts) == 2:
            # The graph excludes preanalysis prose. Keep raw totals visible even
            # when there is no paired breakdown (including a flat comparison).
            totals = '原始已保存丢帧计数：'+'，'.join(counts)
            if row.get('frame_count_delta') is not None:
                totals += f'，原始净变化 {row["frame_count_delta"]} 帧'
            payload['frame_count_balance'] = dict(text=totals+'。缺少完整配对拆分只限制归因，不影响原始计数差。')
    if settings and (has_baseline or lookup_frames):
        from .operation_summary_tools import evidence_tools
        tools,inventory=evidence_tools(row,investigation,deep,facts,check,source_inputs,saved_frames=lookup_frames,
                                       discovery=bool(has_baseline and harness=='langgraph'),single=single_story)
        if tools:payload['evidence_lookup']=inventory
        if lookup_frames and not single_story:
            payload['evidence_lookup']['saved_revision'] = (staged or investigation)['saved_input_sha256']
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
    guide_name = 'operation-comparison.md' if has_baseline else 'single-version-summary.md'
    guide = (Path(__file__).with_name('guides') / guide_name).read_text(encoding='utf8')
    if has_baseline:
        # Frame adjudication has its own tool protocol and worked examples.
        guide = guide[guide.index('## 第一步'):guide.index('### 提交复核')] + guide[guide.index('## 第四步'):]
    if questions:=evidence.get('focus_questions'):
        payload['focus_questions']=questions
        if resources := evidence.get('resource_review'):
            payload['focus_questions'] = [dict(questions[0], resource_context=resources['text'],
                                                resource_examples=resources['details']), *questions[1:]]
        guide+='\n围绕 focus_questions 逐项回答用户，优先核实相关阶段与反例。问题不是事实。分开说明机制、指标、关键路径和体验。独立样本不能推断帧对差异，缺证写明未知。' if has_baseline else '\n按 focus_questions 核实本版性能瓶颈、影响范围和优化优先级。没有基线，禁止版本比较。'
    from .attribution_review import COMPARISON_PRIORITY, EDITORIAL, FRAME_PRIORITY, IMPACT_PRIORITY
    if row.get('execution_alerts'):
        guide+='''\n核对 execution_validity，只有实际测试差异影响结论时才在总述交代具体差异。
用例名只是应用缩写、拼音或英文名。仅从操作名提取动作、前提和预期结果。不要把实际包名当成预期。
分别查目标、基线的前台、输入、生命周期、页面和绘制，有疑点时用本次可用的 Trace 查询补证并找反例。
先区分宿主与客体，再判断双方或单方是否跑错、未完成、仅版本行为不同或证据不足。说明依据与未覆盖的前提。
whole 是操作窗口，first_5s 从首个应用帧起算，markers_per_mille 是有嵌套调用的帧中标记覆盖千分比。
capture_envelope 仅表示录制范围。帧统计、启动标签、单个事件缺失都不能单独证明失败。
excluded 不做双帧归因。仅观察到应用行为不同不排除同次操作。'''
    if row.get('operation_alignment'):
        guide+='\ndrawing_observation 是各采集段的原始绘制观测。起绘相对各自操作窗口，空白不证明阻塞。对应组仅在本条内有效，排除局部区间。只有核实采集覆盖和应用归属的公共阶段可用于双侧归因。各线程帧数不可相加，不自行推定帧对。'
    priority = FRAME_PRIORITY if frame_balance.get('regression_by_status') else COMPARISON_PRIORITY
    guide+='\n'+(priority if has_baseline else IMPACT_PRIORITY)+EDITORIAL
    prompt = ('先用以下技能核对本次已交付的证据，再选择发现。逐帧核对等待对象、对端工作和证据断点，'
              '合并前核实各帧是否支持同一结论。已有匹配沿用宿主判定。按随后给出的成文与引用格式输出。\n'
              + guide + '\n' + _PROMPT+_OPERATION_SYNTHESIS+EVIDENCE_GUIDE+_STYLE_EXAMPLES
              + (_EVIDENCE_LOOKUP_PROMPT if tools else ''))
    prompt += ('\n操作总结只写证据直接支持的观测和结论。会改变结论的具体证据缺口放在对应 item 的 boundary。'
        '总述只引用实际使用的证据。investigation_excerpt 仅作观察补充，数值须在本条引用的结构化量测中核实。'
        'paired_evidence 双侧实测时，amount_ns 是各侧同一对象的量测，换算为毫秒除以 1000000，不和状态增量相加。'
        '只在直接证据成立时写因果。') + _OPERATION_EDITORIAL_REVIEW
    if verified:
        prompt += ('\n区分独立调查帧与只核验了同一调用路径耗时的帧。若这影响归因范围，在该条 refs 中引用'
                   '逐帧核验事实，并在 boundary 写清哪些帧未独立调查，不能据此沿用代表帧的根因。')
    if any(tool.__name__=='scan_frame_functions' for tool in tools):
        prompt += ('\n已有证据足以解释差异就直接归并。影响范围待定时，按需用 scan_frame_functions 一次批查多个原始点位，'
                   '或用 scan_frame_states 定位调度状态异常的帧；比较时核对两侧分页、角色及匹配关系。'
                   '双侧只扫描丢帧和可定位的临界帧，目标按每帧的根因点位取证。load 是函数自身负载，墙钟不可代替。'
                   '只有完整点位扫描才可将未命中计为零。仍有关键缺口时用 inspect_frame_window 或 read_saved_frame_details'
                   '调查对应帧，保留未解项。不要为了列举工具结果逐帧成文。')
    if any(tool.__name__=='scan_difference_scope' for tool in tools):
        prompt += ('\n双侧取证顺序：若问题影响范围不清，或基线保存量测未命中，先调用 scan_difference_scope。'
                   '自行从实际证据中挑选待比较的原始点位并合批，调度问题可传空数组。检查两侧受影响帧数、零命中与缺采；'
                   '按返回的实际分布自己选关键帧，考虑重复出现、单次特别长和有可信配对的样本。'
                   '在问题正文引用范围 ref 和代表帧 ref，分别写出范围与成因；墙钟和排他 Running 各用自己的量测。'
                   '扫描范围用各点位双侧 page_scope.ref，观测到调用不等于每帧都由此致卡。'
                   '扫后只从 contrast_candidates 中选能解释不同差异的最少帧，重复模式选一帧；'
                   '若同一帧能说明多个点位就复用，勿枚举所有类别。select_scope_frames 提交所选帧、理由和剩余缺口。'
                   '只有这些证据仍解释不了差异，才调用 inspect_frame_window 查具体缺口。')
    if settings and settings.get('operation_harness') == 'langgraph':
        prompt = """你是性能工程师。请从操作整体自主发现目标版本相对基线的主要劣化和跨帧规律。输入均为证据。
先判断什么差异最值得解释，再选择有解释力的对照、分析角度与工具。没有规定的问题种类或对照顺序。
已有可信匹配可直接用。其他样本、进度、工作分布也可以支持结论，说明对应依据，不能自行认定逐帧配对。
比较同一侧跨帧变化并核对另一侧，区分工作量、分布、时机与耗时。只写能由量测验证的规律，不强求新发现。
compare_frame_series 默认覆盖保存帧之间的窗口。提供已核实的执行 ID 和阶段索引时，可检索该阶段内无保存锚点的帧。
scan_difference_scope 仅覆盖丢帧和临界样本，目标还限制根因点位。不能用它推断操作中没有某项工作。
区分两种窗口；只在完整扫描范围内把未命中计零。不从帧号间隔推断业务进度或相邻关系。
以下技能提供证据判定依据，选择适用部分，不按步骤逐一输出。\n""" + guide
    if settings and settings.get('operation_harness') in ('deepagents_full', 'langgraph'):
        prompt += """
本轮由你独立完成整份操作小结。自行规划调查、选点和选帧，按证据缺口调用工具，再归并、评级、成文。
不会有人替你选帧、补查配对、补写发现、改标题或调整优先级。工具参数要简短。inspect_frame_window 的 family
可用 system_cpu、frequency_thermal、storage_io、memory、ipc、lock。先根据事实决定需要哪些工具。
总述说明主要差异和 frame_count_balance 的净增构成，去重，分清配对正常、双方丢帧和未匹配。
同帧不同问题分别归类，同一笔等待只写一次。配对差、独立样本累计差、目标侧现场不可混用。
业务语义后紧跟原始点位。写负载，不用内部术语。每条标题带证据支持的帧数，正文给代表帧与归因边界。
最终只返回 JSON，以下交付格式优先：overview 是总述字符串，overview_refs 是引用数组，
items 按你确定的优先级排序，每项含 priority（P1/P2/P3）、title、text、refs。引用覆盖标题和正文的量测。
不要输出计划、工具过程、内部编号或 outline。"""
    if settings and settings.get('operation_harness') == 'langgraph' and has_baseline:
        prompt += """
按实际分析内容选用对应技能，不固定执行顺序。写给要理解操作为什么变慢的读者。总述先点出最有解释力的业务变化和关键耗时，
再简短交代净增构成。正文围绕主要问题归并，用自然语言把行为、跨帧分布和具体慢点连起来，不分成固定栏目。
自主判断哪些行为点位值得跨帧对照。区分两侧实际覆盖与进度相同的区间。扫描为零只限对应线程和观测区间；
缺采或进度不明不能做逐帧归因。同操作独立轻扫覆盖有效且无同类问题时，五类均判为观测范围内新增，无需匹配帧。
具体时段缺采和操作独立对照可以并存。只有目标证据时写现场。不要把新增问题等同于新增丢帧或把原因猜测写成事实。
用 jank_vsyncs 与目标帧配对表求实际交集，列举不全时不推算。行为重复出现是背景，在丢帧中出现是共现，
需要同帧关键路径量测才可说明耗时花在哪。不要把同帧或同阶段当成因果，不把两个数量相等的帧集当成同一集合。
两侧同丢只能说明局部负载差；所有已选定的帧对按相同规则比较。不同观察窗口分开表述。
保留有独立量测且能解释差异的发现。已排除、持平、改善、缺少独立解释价值的次要项，从标题、总述、正文和附带说明全部省略。
不要设置参考项、排除清单或凑齐优先级。等待时间用依赖链量测，不能用整帧 Sleep 替代。唤醒或锁点关联不证明持锁。
"""
    if single_story:
        from .operation_story import SINGLE_GUIDANCE
        prompt = guide + '\n' + SINGLE_GUIDANCE
    if questions:
        prompt+=('\n优先按 focus_questions 核验收益、劣化与反例，问题仅表示目标，不作为证据。缺少测量时保留未知。'
                 if has_baseline else '\n按 focus_questions 核实本版性能瓶颈与可优化的原因。缺证时保留未知，不推断版本变化。')
    if focus_facts:
        prompt+='\n'+_FOCUS_WRITING+(
            '\n阶段时刻取自同一条证据的 windows，写成“Trace 起点至终点 秒的共同阶段”，不要写成耗时。'
            '帧窗口写首引的 metric 原名，例如 main.running。函数自身负载与主线程状态量测分别写，不相加。')
    if catalog and catalog in saved_facts:
        from .operation_validity import EXECUTION_REVIEW
        prompt += '\n' + EXECUTION_REVIEW
        guide += '\n' + EXECUTION_REVIEW
    if has_baseline and evidence.get('frame_count_balance'):
        prompt += ('\n按 frame_count_balance 核对全部目标丢帧。连续可比区间合并计数，inside=false 也要解释本帧。'
                'jank 是双方丢帧，normal 是基线正常，unmatched 是未匹配。后两类均按新增计数，'
                '净差还要扣除基线未抵消的丢帧。未匹配时基线记账为零，目标单帧根因按新增劣化计。'
                '逐帧表由程序附上，总述按证据取舍，说明覆盖缺口，不能将记账零值写成实测。'
                   'costs 是目标帧内分类耗时，与具体点位证据不重复累加。')
    fit_operation_input(prompt, payload)
    identity = stable_id('operation-summary', (POLICY, model, payload, guide))
    if settings and settings.get('operation_harness') in ('deepagents', 'deepagents_full', 'langgraph'):
        identity = stable_id('operation-summary', (identity, settings['operation_harness']))
        if settings['operation_harness']=='langgraph':
            identity = stable_id('operation-summary', (identity, 'open-comparison/29'))
    if single_story:
        identity = stable_id('operation-summary', (identity, 'single-operation-story/1'))
    prepared = dict(payload=payload, prompt=prompt, input_id=identity, tools=tools, first_summary=first_summary,
                    single_story=single_story,
                    lock_groups=lock_groups, model=model)
    if diagnostics:
        included = {id(fact) for i,fact in enumerate((*saved_facts, *deep_facts),1) if f'F{i}' in facts}
        prepared['omissions'] = [
            {key:fact[key] for key in ('kind','topic','metric','investigation_id','frames') if key in fact}
            for fact in (*saved, *paired_facts, *deep) if id(fact) not in included]
    return prepared


def inspect_operation_summary(row, settings, check, *, has_baseline, investigation, execution_coverage=None):
    prepared = _prepare_operation_summary(row, settings, check, has_baseline=has_baseline,
                                          investigation=investigation, source_inputs=None, diagnostics=True,
                                          execution_coverage=execution_coverage)
    if prepared:
        return {key:prepared[key] for key in ('payload', 'prompt', 'input_id', 'omissions', 'model')}
    return None


def _check_agent_copy(answer, facts, balance, attempt, *, copy_issues=None):
    """Check citations and quantities without editing or reordering the agent's copy."""
    items = answer.get('items')
    if not isinstance(items, list):
        raise ValueError('items must be an array')
    overview = dict(text=answer.get('overview'), refs=answer.get('overview_refs'))
    warnings = []
    checked = []
    for index, item in enumerate([overview, *items]):
        if not isinstance(item, dict) or not isinstance(item.get('text'), str) or not item['text'].strip():
            raise ValueError(f'empty text at {index}')
        refs = item.get('refs')
        if not isinstance(refs, list) or not refs or any(r not in facts for r in refs):
            raise ValueError(f'invalid evidence refs at {index}: {refs}')
        copy = dict(text=item['text'], refs=refs)
        bound = [facts[r] for r in refs]
        if index:
            if item.get('priority') not in ('P1','P2','P3') or not isinstance(item.get('title'), str) or not item['title'].strip():
                raise ValueError(f'invalid priority or title at {index}')
            copy.update(priority=item['priority'], title=item['title'])
            if 'chart_explanation' in item:
                explanation=item['chart_explanation']
                if not isinstance(explanation,str) or not explanation.strip():
                    raise ValueError(f'empty chart explanation at {index}')
                # A cited VSync written as “123456 帧内” denotes an ID, not a frame count.
                ids={str(v) for f in bound for v in (f.get('vsync'),f.get('target_vsync'),
                     *(f.get('jank_vsyncs') or []),*(s['vsync'] for s in f.get('saved_io_samples',[]))) if v is not None}
                copy['chart_explanation']=re.sub(r'(?<!\d)(\d{6,})\s*帧',
                    lambda m:'帧 '+m[1]+' ' if m[1] in ids else m[0],explanation.strip())
            if item.get('owner_domain'):
                copy.update({k:item[k] for k in ('difference_category','owner_domain','owner_level','owner_refs','owner_source','source_module','owner_basis') if k in item})
            checked.append(copy)
        else:
            bound.append(balance)
        supported = _evidence_quantities(bound)
        # Validate computed differences only against matching cited measurements.
        supply, paired_supply = set(), set()
        for fact in bound:
            if fact.get('family')=='lock' and fact.get('detail'):
                edge=fact['detail']
                values=[edge.get('wait_ns'),*(edge.get('peer_scheduler') or {}).values()]
                supported.update((Decimal(ns)/1_000_000,'ms') for ns in values if isinstance(ns,int))
            if fact.get('scope')=='observed_frame_series' and fact.get('calls') and fact.get('load'):
                supported.add((Decimal(fact['load'].split()[0])/fact['calls'],'ms'))
            wait=fact.get('saved_wait') or {}
            dep=fact.get('saved_sleep_dependency') or {}
            if dep.get('observed_wait_ns') is not None:
                supported.add((Decimal(dep['observed_wait_ns'])/1_000_000,'ms'))
            if wait.get('function_ns') is not None:
                supported.add((Decimal(wait['function_ns'])/1_000_000,'ms'))
            for sample in fact.get('saved_render_samples',()):
                if sample.get('baseline_ms') is not None:
                    a,b=Decimal(str(sample['target_ms'])),Decimal(str(sample['baseline_ms']))
                    supported.update(((a,'ms'),(b,'ms'),(a-b,'ms')))
            if fact.get('side')!='target':
                continue
            if fact.get('root_cause_id')=='cpu_supply' and fact.get('recorded_impact') and fact.get('vsync') is not None:
                supply.add(fact['vsync'])
            for b in bound:
                if b.get('side')!='baseline':
                    continue
                if (fact.get('scope')==b.get('scope')=='observed_frame_series'
                    and fact.get('function')==b.get('function') and fact.get('platform')==b.get('platform')
                    and all(x.get('load') and x.get('complete')==x.get('selected') and x.get('selected') not in (None,'0 帧')
                            for x in (fact,b))):
                    supported.add((Decimal(fact['load'].split()[0])-Decimal(b['load'].split()[0]),'ms'))
                    means=[Decimal(x['load'].split()[0])/int(x['complete'].split()[0]) for x in (fact,b)]
                    supported.update((ms,'ms') for ms in (*means,abs(means[0]-means[1])))
                    supported.update((len(set(x['jank_vsyncs'])),'帧') for x in (fact,b) if x.get('jank_vsyncs_complete'))
                    if fact.get('observed') and b.get('observed'):
                        supported.add((int(fact['observed'].split()[0])-int(b['observed'].split()[0]),'帧'))
                if (fact.get('family')==b.get('family') and fact.get('observation_id')
                    and b.get('observation_id')==fact['observation_id']+'/baseline'
                    and all('io_wait' in x.get('durations',{}) and (
                            (x.get('family')=='storage_io' and x.get('window_ns') and x.get('covered_ns')==x['window_ns'])
                            or (x.get('family') is None and x.get('complete') and x.get('io_wait_ns') is not None))
                            for x in (fact,b))):
                    supported.add((Decimal(fact['durations']['io_wait'].split()[0])-
                                   Decimal(b['durations']['io_wait'].split()[0]),'ms'))
                if (fact.get('root_cause_id') and fact['root_cause_id']==b.get('root_cause_id')
                    and fact.get('observation_id') and b.get('observation_id')==fact['observation_id']+'/baseline'
                    and fact.get('matched_baseline_vsync')==b.get('vsync')
                    and fact.get('recorded_impact') and b.get('recorded_impact')):
                    supported.add((Decimal(fact['recorded_impact'].split()[0])-Decimal(b['recorded_impact'].split()[0]),'ms'))
                    if fact['root_cause_id']=='cpu_supply' and fact.get('vsync') in supply:
                        paired_supply.add(fact['vsync'])
        supported.update((len(group),'帧') for group in (supply,paired_supply,supply-paired_supply) if group)
        for field in ('title','text','chart_explanation'):
            if field not in copy:
                continue
            missing = unbound_quantities(copy[field], bound, supported=supported)
            if missing and copy_issues is not None:
                copy_issues[f'items.{index-1}.{field}' if index else 'overview'] = missing
            warnings.extend(f'{index}: {value} {unit}' for value,unit in sorted(missing))
    if warnings:
        attempt['validation_warning'] = 'Unbound quantities: ' + ', '.join(warnings)
    return dict(overview=overview, items=checked)


class _RejectedRevision(Exception):
    """A revision without a safe local fix must not restart the investigation."""


class OperationCopyRepair(Exception):
    """Repair affected prose and require missing startup citations from the same input."""

    prompt = """只局部修订指定的操作小结字段，保留原结论范围和 keep 中的已核实量值。
只使用本字段 facts 中原有的证据。无来源数字省略，时刻不能改作耗时，不得补造因果。
单版本只写本次瓶颈与影响，删除版本对比和收益推断。即使是否定句也不要提基线、配对、收益、节省等词，估算可写“仅为估算，分项存在重叠”。标题、正文和限制说明各自保持原作用。
仅返回下列扁平 JSON 对象，逐个原样保留所有键和点号，不得嵌套、增删字段或重排编号。把每个值替换为该字段完整的新文字。"""

    def __init__(self, answer, facts, single, reason, *, copy_issues=None):
        from .operation_story import single_comparison
        super().__init__(reason)
        self.answer = answer
        self.fields = {}
        entries = [('overview', answer.get('overview'), answer.get('overview_refs'))]
        for i, item in enumerate(answer.get('items') or []):
            if not isinstance(item, dict):
                raise _RejectedRevision(reason)
            for field in ('title', 'text', 'boundary', 'chart_explanation'):
                if item.get(field):
                    entries.append((f'items.{i}.{field}', item[field], item.get('refs')))
        for path, text, refs in entries:
            if not isinstance(text,str) or not isinstance(refs,list) or not refs or any(ref not in facts for ref in refs):
                raise _RejectedRevision(reason)
            bound = {ref:facts[ref] for ref in refs}
            # Use the same computed deltas and frame balance that the writer was checked against.
            missing = (copy_issues.get(path) if copy_issues is not None
                       else unbound_quantities(text, list(bound.values())))
            change = single and single_comparison(text)
            boundary = single and path.endswith('.boundary')
            invalid_boundary = boundary and (
                not _BOUNDARY_SENTENCE.fullmatch(text.strip()) or not _EVIDENCE_GAP.search(text))
            long_overview = single and path == 'overview' and len(text.strip()) > 145
            if not missing and not change and not invalid_boundary and not long_overview:
                continue
            keep = [f'{n} {u}' for n,u in _QUANTITY.findall(text) if (n,u) not in missing]
            self.fields[path] = dict(text=text, facts=bound, keep=keep,
                                     unsupported=sorted(missing), single=single)
            if change:
                self.fields[path]['remove_wording'] = change.group()
            if boundary:
                self.fields[path]['instruction'] = '只用一句话写清缺少什么证据或什么尚未确认，句中只用逗号，不用分号或换行。'
            if single and path == 'overview':
                self.fields[path]['instruction'] = '总述最多 145 字，只概括主要瓶颈和影响。'
        template = dict.fromkeys(self.fields, '修订后的文字')
        if not single and reason == _STARTUP_CITATION:
            # A text-only repair cannot supply the required citation. Let the writer
            # revise the overview using only its original sources and the missing fact.
            refs = answer['overview_refs']
            startup = next(r for r, fact in facts.items() if fact['kind']=='startup_frame_evidence')
            keep = [f'{n} {u}' for n,u in _QUANTITY.findall(answer['overview'])]
            field = self.fields.setdefault('overview', dict(text=answer['overview'], keep=keep, unsupported=[], single=False))
            field['facts'] = {r:facts[r] for r in [*refs, startup]}
            field['instruction'] = '保留总述原有判断，按两侧实际记录核对帧前启动背景，不据此归因。'
            self.prompt += '\n本次总述需同时修订引用。overview_refs 按模板原样返回数组。'
            template.update(overview='修订后的总述', overview_refs=[*refs, startup])
            self.fields['overview_refs'] = dict(facts={}, required=template['overview_refs'])
        self.prompt += '\n' + json.dumps(template, ensure_ascii=False)

    def corrected(self, patch):
        if not isinstance(patch, dict) or patch.keys() != self.fields.keys():
            raise ValueError('operation copy repair changed the requested fields')
        answer = dict(self.answer, items=[dict(item) for item in self.answer['items']])
        for path, text in patch.items():
            if path == 'overview_refs':
                if text != self.fields[path]['required']:
                    raise ValueError('operation copy repair changed the required startup references')
                answer[path] = text
                continue
            if not isinstance(text, str) or not text.strip():
                raise ValueError('empty operation copy repair at '+path)
            if not _quantities(' '.join(self.fields[path]['keep'])) <= _quantities(text):
                raise ValueError('operation copy repair omitted a verified value at '+path)
            if path == 'overview':
                answer[path] = text
            else:
                _, index, field = path.split('.')
                answer['items'][int(index)][field] = text
        return answer


def unavailable_operation_summary(row, attempt, *, has_baseline):
    from .finding_evidence import count_summary, operation_counts

    evidence = row.get('operation_evidence') or {}
    previous = evidence.get('operation_summary') or {}
    if not previous.get('overview') and type(row.get('target_count')) is int:
        counts = operation_counts(row, single=not has_baseline)
        text = (count_summary(row, counts) if has_baseline else f"本版记录到 {counts['raw_target']} 帧丢帧。")
        previous = dict(generation_mode='statistics_only', items=[],
                        overview=dict(text=text,refs=[]))
    return dict(row, operation_evidence=dict(evidence,operation_summary=dict(previous,last_attempt=attempt)))


def compose_operation_summary(row, settings, check, *, has_baseline, investigation=None, source_inputs=None, execution_coverage=None,
                              force=False, request_observer=None, prepared_input=None, predicted=None):
    from .summary_agent import request_report_json
    from .summary_llm import InvalidSummaryResponse

    try:
        prepared = _prepare_operation_summary(row, settings, check, has_baseline=has_baseline,
                                              investigation=investigation, source_inputs=source_inputs,
                                              execution_coverage=execution_coverage,
                                              diagnostics=request_observer is not None, prepared_input=prepared_input)
    except OperationInputLimit as error:
        check()
        attempt = dict(phase='first' if investigation is None else 'revised', status='unavailable',
                       reason_code='summary_input_limit',reason=str(error))
        LOG.warning('stage=operation_summary_composition status=unavailable reason=%s',error)
        return unavailable_operation_summary(row,attempt,has_baseline=has_baseline)
    if prepared is None:
        return row
    evidence = row.get('operation_evidence') or {}
    existing = evidence.get('operation_summary') or {}
    identity = prepared['input_id']
    if not force and existing.get('input_id') == identity:
        return row
    if predicted is not None and not force:
        summary = predicted(identity)
        if summary is not None:
            return dict(row, operation_evidence=dict(evidence, operation_summary=summary))
    payload = prepared['payload']
    facts, phase, coverage = (payload[key] for key in ('facts', 'phase', 'investigation'))
    single_story = prepared['single_story']
    if single_story:
        settings = dict(settings,operation_harness='langgraph')
    first_summary = prepared['first_summary']
    tools = prepared['tools']
    prompt = prepared['prompt']
    if request_observer is not None:
        request_observer({key:prepared[key] for key in ('payload', 'prompt', 'input_id', 'omissions', 'model')})

    if investigation is not None:
        evidence = dict(evidence, codrax_lock_groups=prepared['lock_groups'])
    attempt = dict(phase=phase, status='unavailable', investigation=coverage)
    summary = None
    planned_composition = False
    autonomous = settings and settings.get('operation_harness') in ('deepagents_full', 'langgraph')
    copy_issues = {} if autonomous and not single_story else None
    balance = payload.get('frame_count_balance') or {}
    if (has_baseline and settings and settings.get('operation_harness')=='langgraph'
            and balance.get('has_issue_ledger') and not payload.get('frame_followup')
            and all(q.get('id')=='goal' for q in payload.get('focus_questions',()))
            and not any(f.get('scope')=='issue_comparison' for f in facts.values())):
        # Do not fall through to independent-population ranking for a measured empty result.
        summary = dict(impact_ordered=True,items=[],
                       overview=dict(text='未发现可归入新增丢帧的明确劣化根因。',refs=[]))
        return _finish_operation(row,evidence,summary,facts,phase,identity,attempt,first_summary,balance=balance)

    def validate_answer(answer):
        nonlocal planned_composition
        if single_story:
            from .operation_story import check_single_copy, single_samples
            check_single_copy(answer)
            result, warning = _publish_planned_answer(answer, facts)
            if not result['overview']['text'] or (answer['items'] and not result['items']):
                raise ValueError(warning or '单版本操作小结没有可发布的证据')
            if warning:
                attempt['validation_warning'] = warning
            else:
                attempt['outline'] = answer['outline']
            _attach_trace_points(result,facts)
            for item in result['items']:
                item['title'], _, item['text'] = item['text'].partition('。')
                if boundary := item.pop('evidence_boundary', None):
                    item['boundary'] = boundary
                    item['text'] = item['text'].rstrip('。') + '。' + boundary
                for row_values in item.get('comparison_rows', ()):
                    row_values[0] = '本版'
                    samples = [f'VSync {vsync}（{"同路径核验 " if checked else ""}{value}）'
                               for _,vsync,value,checked in single_samples(item,facts)]
                    if samples:
                        row_values[3] = '、'.join(dict.fromkeys(samples))
                    elif row_values[3] == '无已保存样本':
                        row_values[3] = '未引用代表帧'
            return result
        if autonomous:
            return _check_agent_copy(answer, facts, payload.get('frame_count_balance', {}), attempt,
                                     copy_issues=copy_issues)
        planned_composition = 'outline' in answer
        if planned_composition:
            planned, warning = _publish_planned_answer(answer, facts)
            if warning and has_baseline:
                # The draft may have lost a whole issue because a sentence or
                # a frame citation was invalid. Reconsider its measured root only.
                refs=answer.get('overview_refs')
                roots=list(refs) if isinstance(refs,list) else []
                for item in answer.get('items') or ():
                    if isinstance(item,dict) and isinstance(item.get('refs'),list):
                        roots.extend(item['refs'][:1])
                planned['review_roots']=[r for r in roots if isinstance(r,str) and r in facts
                                         and facts[r].get('kind')=='preanalysis_root']
            if warning:
                attempt['validation_warning'] = warning
                if has_baseline:
                    planned['draft_warning']=warning
                LOG.info('stage=operation_summary_composition phase=%s status=published_with_warning reason=%s', phase, warning)
            else:
                attempt['outline'] = answer['outline']
            return planned
        try:
            return _validate(answer, facts)
        except _EvidenceConflict:
            raise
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
                    if isinstance(item.get('claim'), str):
                        finding['claim'] = item['claim']
                    if item.get('priority') in ('P1','P2','P3'):
                        finding['priority']=item['priority']
                    items.append(finding)
        if not overview['text']:
            if items:
                overview = items.pop(0)
            elif existing.get('overview'):
                overview = dict(existing['overview'], refs=[])
                items = [dict(item, refs=[]) for item in existing['items']]
            elif excerpt := next((ref for ref,fact in facts.items() if fact['kind']=='investigation_excerpt'),None):
                overview = dict(text='调查报告观察：' + facts[excerpt]['observation'], refs=[excerpt])
            else:
                overview = dict(text='本次操作的统计见下方。', refs=[])
        return dict(overview=overview, items=items)

    def publish_answer(answer):
        if not isinstance(answer, dict) or 'execution_assessment' not in answer:
            return publish_copy(answer)
        answer = dict(answer)
        assessment = answer.pop('execution_assessment')
        if not isinstance(assessment, str) or not assessment.strip():
            return publish_copy(answer)
        if answer.get('items') == [] and not answer.get('overview'):
            refs = [r for r,f in facts.items() if f['kind']=='case_execution_coverage']
            if refs:
                answer = dict(overview=assessment, overview_refs=refs, items=[])
        result = publish_copy(answer)
        result['execution_assessment'] = assessment
        return result

    def publish_copy(answer):
        # A single-version first draft can also contain prohibited comparison
        # wording. Correct only those fields and run the original checks again.
        revising = phase=='revised' and existing.get('overview')
        if not single_story and not (has_baseline and revising):
            return validate_answer(answer)
        try:
            result = validate_answer(answer)
            if not revising and 'copy_repair' not in attempt:
                return result
            warning = attempt.pop('validation_warning', None)
            if not warning:
                if 'copy_repair' in attempt:
                    attempt['copy_repair']['status'] = 'succeeded'
                return result
        except ValueError as error:
            if not single_story and not isinstance(error, _EvidenceConflict):
                raise _RejectedRevision(str(error)) from error
            warning = str(error)
        if 'copy_repair' in attempt:
            raise _RejectedRevision(warning)
        repair = OperationCopyRepair(answer, facts, single_story, warning, copy_issues=copy_issues)
        if not repair.fields:
            raise _RejectedRevision(warning)
        attempt['copy_repair'] = dict(status='failed', fields=list(repair.fields), reason=warning)
        raise repair

    if not settings:
        attempt['reason_code'] = 'summary_model_unavailable'
    else:
        try:
            summary = asyncio.run(request_report_json(settings, prompt,
                                                      payload, check, max_tokens=OPERATION_OUTPUT_TOKENS, repair_validation=True,
                                                      max_tokens_after_truncation=OPERATION_REPAIR_OUTPUT_TOKENS,
                                                      temperature=0, validate=publish_answer,
                                                      **({'evidence_tools':tools} if tools else {})))
            if planned_composition and summary and len(summary['items']) > 1:
                frame_heads = sum(bool(re.match(r'\s*VSync\s*\d+', item['text'], re.I))
                                  for item in summary['items'])
                if frame_heads * 2 > len(summary['items']):
                    # The investigation produced frame cards. Ask the editor to group
                    # the already collected facts; do not dispatch another investigation.
                    editorial = """根据已交付的事实撰写操作级报告。先给出操作最明确的劣化和其余样本的方向。
每条发现只围绕一个具体工作或等待对象。将重复工作的证据跨帧合并；独立的单帧机制按机制命名。
单帧卡中的不同根因按各自问题归属。VSync 仅作展开的例证。帧对整帧方向、单侧机制和局部增量分清。
只返回 JSON：outline 含 angle、lead_ref、lead_scope；overview 不超过 100 字；overview_refs 是证据编号。
items 每项含 title（问题标题）、text（量测及代表帧）、refs、scope、claim、priority。单侧机制首引 root，
用 mechanism 和 single_side。双侧量测首引 measurement，用 measurement 和证据自身的 scope，
在正文保留 metric 的原名。每个数值必须出自本条 refs。不把总睡眠全归给某一等待链。"""
                    if evidence.get('focus_facts'):
                        editorial+='\n'+_FOCUS_WRITING
                    def validate_edit(answer):
                        edited, warning = _publish_planned_answer(answer, facts)
                        if edited['items'] and not any(re.match(r'\s*(?:VSync\s*\d+|[FT]\d+\b)', i['text'], re.I)
                                                       for i in edited['items']):
                            return edited, warning
                        return None
                    by_work = {}
                    context = {}
                    for ref, fact in facts.items():
                        work = fact.get('function') or fact.get('root_cause') or fact.get('name')
                        if work and fact.get('kind') in ('root','preanalysis_root','measurement'):
                            by_work.setdefault(work, {})[ref] = fact
                        else:
                            context[ref] = fact
                    editorial += """\n先看 work_evidence，以同一工作在不同样本中的证据形成问题，再参考 comparison_context。
围绕能解释操作的发现成文，禁止逐帧建项和按 F/T 编号建项。F/T 编号仅出现在 refs。
每项在相应证据范围内写短标题，详情只选能说明差异的量测。计量使用原值，优先级只选 P1、P2、P3。
单侧机制即使缺少同机制基线量测，其所属帧仍可能有配对基线。"""
                    edited = asyncio.run(request_report_json(settings, editorial + _MECHANISM_DETAIL,
                        dict(scope=payload['scope'], work_evidence=by_work, comparison_context=context,
                             **({'focus_questions':payload['focus_questions']} if evidence.get('focus_facts') else {}),
                             frame_count_balance=payload.get('frame_count_balance')),
                        check, max_tokens=OPERATION_OUTPUT_TOKENS,
                        temperature=0, validate=validate_edit))
                    if edited:
                        assessment = summary.get('execution_assessment')
                        summary, warning = edited
                        if assessment:
                            summary['execution_assessment'] = assessment
                        if has_baseline and warning:
                            summary['draft_warning']=warning
                        attempt.pop('validation_warning', None)
                        if warning:
                            attempt['validation_warning'] = warning
        except native_unit.NativeUnitCancelled:
            raise
        except (InvalidSummaryResponse, _RejectedRevision) as error:
            check()
            attempt['reason_code'] = 'summary_response_rejected'
            attempt['reason'] = str(error)
            LOG.warning('stage=operation_summary_composition phase=%s status=rejected reason=%s', phase, error)
        except Exception as error:
            check()
            attempt.update(reason_code='summary_request_failed',error_type=type(error).__name__)
            if getattr(error,'status_code',None):
                attempt.update(model_failure(error))
            if type(error) is ValueError:
                import traceback
                origin = traceback.extract_tb(error.__traceback__)[-1]
                attempt['reason'] = f'{Path(origin.filename).name}:{origin.name}: {str(error)[:320]}'
            LOG.warning('stage=operation_summary_composition phase=%s status=unavailable error_type=%s '
                        'endpoint=%s model=%s status_code=%s request_id=%s reason=%s', phase, type(error).__name__,
                        attempt.get('endpoint_id'),attempt.get('model'),attempt.get('status_code'),
                        attempt.get('request_id'),attempt.get('reason', ''))
    check()
    if summary is None:
        if 'copy_repair' in attempt:
            attempt['reason_code'] = 'summary_copy_repair_failed'
        attempt.setdefault('reason_code','summary_endpoint_unavailable')
        return unavailable_operation_summary(dict(row,operation_evidence=evidence),attempt,has_baseline=has_baseline)
    if autonomous:
        balance = payload.get('frame_count_balance') or {}
        return _finish_operation(row, evidence, summary, facts, phase, identity, attempt, first_summary,
                                 settings=settings,check=check,has_baseline=has_baseline,
                                 balance=balance if balance.get('regression_by_status') else None)
    # Removing a qualifier alone would turn a speculative sentence into a factual claim.
    uncertainty = re.compile(r'(?<!等)待(?:进一步)?(?:复核|核实|核对|核查|确认|查证|验证|排查|定)|尚待|'
                             r'未(?:确认|核实|证实|判定|验证)|'
                             r'(?:无法|未能|不能)(?:确认|核实|证实|判定|确定|排除|判断|核对|验证)|'
                             r'证据不足|不确定|疑似|推测|可能|猜测|尚不明确|未知')
    focused=bool(evidence.get('focus_facts'))
    for finding in (summary['overview'], *summary['items']):
        finding['text'] = ''.join(sentence for sentence in re.split(r'(?<=[。！？；!?;])|\n', finding['text'])
                                  if sentence.strip() and (not uncertainty.search(sentence) or
                                  focused and re.search(r'无法|不能|不足|未证实|未确认|未知',sentence))).strip()
    summary['items'] = [item for item in summary['items'] if item['text']]
    if planned_composition:
        for finding in summary['items']:
            if boundary := finding.pop('evidence_boundary', None):
                end = '' if finding['text'].endswith(('。', '！', '？')) else '。'
                finding['text'] += end + boundary
    else:
        summary['items'] = _merge_sample_findings(summary['items'], facts)
    if not summary['overview']['text']:
        summary.pop('show_operation_overview', None)
        if planned_composition and not summary['items'] and existing.get('overview') and not summary.get('execution_assessment'):
            attempt['reason_code'] = 'summary_no_supported_findings'
            return dict(row, operation_evidence=dict(evidence, operation_summary=dict(existing, last_attempt=attempt)))
        if planned_composition and summary['items']:
            # The folded report renders items, so promoting one must not remove its detail.
            lead = summary['items'][0]
            summary['overview'] = dict(text=re.split(r'(?<=[。！？])|\n', lead['text'], maxsplit=1)[0],
                                       refs=lead['refs'])
        else:
            summary['overview'] = (summary['items'].pop(0) if summary['items'] else
                                   dict(text='' if summary.get('execution_assessment') else '本次操作的统计见下方。', refs=[]))
    goal_overview=summary['overview'] if focused and summary['overview']['refs'] else None
    if has_baseline and not focused:
        retained = []
        for item in summary['items']:
            primary = facts.get(next(iter(item['refs']), ''), {})
            delta = primary.get('recorded_impact_delta')
            if (primary.get('kind') == 'preanalysis_root' and delta is not None and Decimal(delta.split()[0]) <= 0
                    and not any(facts[ref].get('scope') == 'frame_ledger' for ref in item['refs'])):
                target = int(primary['target']['affected'].split()[0])
                baseline = int(primary['baseline']['affected'].split()[0])
                if target <= baseline:
                    continue
                item.update(title=f'{primary["name"]}涉及帧数增加', text=f'目标 {target} 帧，基线 {baseline} 帧。')
            retained.append(item)
        summary['items'] = retained
    if balance := payload.get('frame_count_balance'):
        covered = {}
        for item in summary['items']:
            groups = {facts[ref]['root_group_ref'] for ref in item['refs']
                      if facts[ref].get('kind') == 'preanalysis_root' and facts[ref].get('root_group_ref')}
            frame_ids = {facts[r].get('target_frame') for r in item['refs']}
            citations = '' if balance.get('regression_by_status') else json.dumps(
                [facts[ref] for ref in item['refs']], ensure_ascii=False)
            by_status = {}
            for frame in balance['target_frames']:
                if frame.get('excluded'):
                    continue
                vsync = str(frame['target'])
                if (frame['observation_id'] not in frame_ids and not groups.intersection(frame['groups'])
                        and not (vsync in citations and re.search(r'(?<!\d)' + re.escape(vsync) + r'(?!\d)', item['text']))):
                    continue
                status = frame['status']
                # Group membership establishes occurrence. A published paired comparison
                # must identify this target and actually discuss its baseline.
                if (status == 'normal' and vsync in item['text'] and '基线' in item['text']
                        and (str(frame['baseline']) in item['text']
                             or any(facts[ref].get('target_vsync') == frame['target']
                                    and facts[ref].get('baseline_vsync') == frame['baseline']
                                    for ref in item['refs']))):
                        for ref in item['refs']:
                            fact=facts[ref]
                            if (fact.get('target_vsync')==frame['target'] and fact.get('baseline_vsync')==frame['baseline']
                                    and fact.get('root_group_ref') in groups):
                                covered.setdefault(frame['observation_id'],set()).add(fact['root_group_ref'])
                label = {'normal':'基线正常', 'jank':'两侧都丢帧', 'unmatched':'仅目标侧观测'}[status]
                by_status.setdefault(label, []).append(vsync)
            if by_status:
                item['text'] += ' 涉及的目标帧：' + '；'.join(
                    label + '（目标 ' + '、'.join(ids) + '）' for label, ids in by_status.items()) + '。'
        overview = (goal_overview['text']+' ' if goal_overview else '')+balance['text']
        window_refs=list(goal_overview['refs']) if goal_overview else []
        reader = next((tool for tool in tools if tool.__name__ == 'read_saved_frame_details'), None)
        baseline_reader = next((tool for tool in tools if tool.__name__ == 'read_operation_baseline'), None)
        scope_reader = next((tool for tool in tools if tool.__name__ == 'scan_difference_scope'), None)
        window_reader = next((tool for tool in tools if tool.__name__ == 'inspect_frame_window'), None)
        receipts = []
        group_categories={f['root_group_ref']:_difference_category(f) for f in facts.values()
                          if f.get('kind')=='preanalysis_root' and f.get('root_group_ref')}
        for frame in balance['target_frames']:
            remaining_groups = {key:name for key,name in frame['groups'].items()
                                if key not in covered.get(frame['observation_id'], ())}
            if (frame['status'] == 'normal' and remaining_groups and not frame.get('excluded')
                        and (reader or not frame.get('frame_attribution_difference'))):
                target_observation = frame['observation_id']
                queries = []
                read_refs = set()
                independent_refs = set()
                if reader:
                    def read_pair(search: str, offset: int = 0):
                        """Read this pair's saved measurements by thread, function, lock or field. Empty search lists records."""
                        result = reader([target_observation, target_observation + '/baseline'], search, offset)
                        queries.append(dict(search=search, offset=offset, frames=result['frames']))
                        read_refs.update(record['reference'] for record in result['results'] if 'reference' in record)
                        return result

                    guidance = """复核一个配对帧的发布缺口。必须调用 read_pair。根据实际问题和已有量测选择具体线程、函数、等待对象或字段搜索，
配对帧没有同口径量测时，调用 read_other_baseline 按同函数、等待点或机制查本操作其他基线帧。命中时引用该独立基线 VSync，与配对基线区分；
比较双方同角色、同窗口口径的量测，不能仅凭命中就声称存在增量。
必要时改用线程角色或函数名，分别核对目标和基线。有等待链则核对阻塞方及状态、实际用核和 next_info 允许核。
只解释最能区分两侧的一个问题。text 最多 180 个汉字，只写同一问题的目标量测、基线量测或缺失字段。不得罗列无关量测、内部字段或引用编号。
返回 JSON，含 group（groups 中的原始键）、title（影响帧数与差异）、text、refs（本轮工具的引用）。
正文写明两侧 VSync，写出读到的量测和口径；基线同字段缺失就说明查了什么。零命中只说明保存量测无此记录。
仅可引用工具原值，不能把帧状态差直接归因。"""
                    try:
                        def read_other_baseline(search: str, offset: int = 0):
                            """Find independent baseline observations in this operation by function, wait site or mechanism."""
                            result = baseline_reader(search, offset, target_observation + '/baseline')
                            independent_refs.update(record['reference'] for record in result['results'] if 'reference' in record)
                            read_refs.update(independent_refs)
                            return result
                        repair_tools=[read_pair,read_other_baseline] if baseline_reader else [read_pair]
                        if window_reader and any(group_categories.get(group)!='负载类'
                                                 for group in remaining_groups):
                            def inspect_pair_window(family: Literal['storage_io','frequency_thermal','system_cpu','memory','ipc']):
                                """Inspect this exact target/control pair for the unresolved mechanism.
                                Choose storage_io, frequency_thermal, system_cpu, memory or ipc from the saved gaps."""
                                result={}
                                for side,key in [('target',target_observation),('baseline',target_observation+'/baseline')]:
                                    page=window_reader(key,family)
                                    result[side]=page
                                    for record in [page.get('window',{}),*page.get('results',[])]:
                                        if ref:=record.get('reference'):
                                            read_refs.add(ref)
                                queries.append(dict(window_family=family,target=frame['target'],baseline=frame['baseline'],
                                    refs=[page['window']['reference'] for page in result.values()
                                          if page.get('window',{}).get('reference')],
                                    windows={side:page.get('window',{}).get('evidence',{'status':page.get('status')})
                                             for side,page in result.items()}))
                                return result
                            repair_tools.append(inspect_pair_window)
                            guidance+=' 先按尚未解释的机制选资源维度，实际深查配对的两个窗口。引用实测结果及缺失字段。'
                        if scope_reader:
                            def scan_difference_scope(functions: list[str], offset: int = 0):
                                """Scan both sides for exact points, or scheduler states with an empty list."""
                                result=scope_reader(functions,offset)
                                for side, page in result['sides'].items():
                                    for sample in page['frames']:
                                        if ref:=sample.get('ref'):
                                            read_refs.add(ref)
                                            if side=='baseline' and sample['vsync']!=frame['baseline']:
                                                independent_refs.add(ref)
                                return result
                            repair_tools.append(scan_difference_scope)
                            guidance+=' 基线明细缺失时先双侧轻扫，负载只取排他 Running，小结统一写负载。轻扫已解释的负载无需深查。'
                        repair = asyncio.run(request_report_json(settings, guidance, dict(frame, groups=remaining_groups), check,
                            max_tokens=1700, temperature=0, evidence_tools=repair_tools))
                    except native_unit.NativeUnitCancelled:
                        raise
                    except Exception as error:
                        check()
                        LOG.warning('stage=operation_pair_review error_type=%s', type(error).__name__)
                        repair = None
                    receipts.append(dict(target=frame['target'], baseline=frame['baseline'], queries=queries))
                    # A field lookup can establish a one-sided observation even when
                    # the model's prose cannot be grounded in that lookup.
                    if not isinstance(repair, dict) or not (
                            isinstance(repair.get('text'), str) and len(repair['text']) <= 280
                            and isinstance(repair.get('refs'), list) and repair['refs']
                            and all(isinstance(r,str) and r in read_refs for r in repair['refs'])
                            and all(_matches_quantity(n,u,_evidence_quantities([facts[r] for r in repair['refs']]))
                                    for n,u in _QUANTITY.findall(repair['text']))):
                        repair = None
                        for ref in sorted(read_refs):
                            record = facts[ref]
                            group = next((g for g,name in remaining_groups.items()
                                          if name == record.get('root_cause')), None)
                            if not group or record.get('side') != 'target':
                                continue
                            field = next((q['search'] for q in queries if q.get('search')
                                          and q['search'].casefold() in json.dumps(record,ensure_ascii=False).casefold()
                                          and q['frames'][target_observation]['matched'] and not q['frames'][target_observation+'/baseline']['matched']), None)
                            if field:
                                observation = record.get('evidence') or remaining_groups[group]
                                repair = dict(group=group, refs=[ref], text=(
                                    f'目标 {frame["target"]}：{observation}。配对基线 {frame["baseline"]} 的已保存量测中未查到 {field}。'))
                                break
                    if isinstance(repair, dict) and repair.get('group') in remaining_groups:
                        refs = repair.get('refs')
                        detail = repair.get('text')
                        independent = isinstance(refs,list) and isinstance(detail,str) and any(
                            isinstance(r,str) and r in independent_refs and str(facts[r].get('vsync')) in detail for r in refs)
                        if (isinstance(refs, list) and refs and all(isinstance(ref, str) and ref in read_refs for ref in refs)
                                and isinstance(detail, str) and str(frame['target']) in detail
                                and (('独立' in detail or '其他基线' in detail) if independent else str(frame['baseline']) in detail)
                                and all(_matches_quantity(n,u,_evidence_quantities([facts[r] for r in refs]))
                                        for n,u in _QUANTITY.findall(detail))):
                            group = repair['group']
                            existing_item = next((i for i in summary['items'] if any(
                                facts[r].get('root_group_ref') == group for r in i['refs'])), None)
                            if existing_item is None:
                                points = {facts[r]['function'] for r in refs if facts[r].get('function')
                                          and facts[r].get('side') == 'target'}
                                existing_item = next((i for i in summary['items']
                                    if str(frame['target']) in i['text'] and any(
                                        point in i['text'] and point in detail for point in points)), None)
                            if existing_item is not None:
                                existing_item['text'] += ' ' + detail
                                existing_item['refs'] = list(dict.fromkeys(existing_item['refs'] + refs))
                            else:
                                summary['items'].append(dict(title=f'{frame["groups"][group]}，涉及目标 1 帧',
                                                             text=detail, refs=refs))
                            continue
                observations = '、'.join(dict.fromkeys(frame['groups'].values()))
                overview += (f'目标 {frame["target"]} 配对正常基线 {frame["baseline"]}（{frame["reason"]}）。'
                             + (f'目标侧记录了{observations}。' if observations else '')
                             + '已发布问题尚未解释该帧的双侧差异。')
                if queries:
                    for q in queries:
                        if 'windows' not in q:continue
                        target,baseline=(q['windows'][side] for side in ('target','baseline'))
                        field={'storage_io':'io_wait','system_cpu':'runnable'}.get(q['window_family'])
                        if field and all(w.get('covered_ns')==w.get('window_ns') and
                                         field in w.get('durations',{}) for w in (target,baseline)):
                            label={'io_wait':'线程 I/O 等待','runnable':'线程就绪等待'}[field]
                            overview+=f"配对窗口实测{label}，目标 {target['durations'][field]}、基线 {baseline['durations'][field]}。"
                            window_refs.extend(q['refs'])
        summary.update(overview=dict(text=overview, refs=list(dict.fromkeys(window_refs))), show_operation_overview=True)
        if receipts:
            attempt['pair_reviews'] = receipts
    if has_baseline:
        _publish_regressions(summary, facts)
        _publish_sleep_waits(summary, facts)
        _publish_lock_waits(summary, facts)
        _publish_io_waits(summary, facts,[q for receipt in attempt.get('pair_reviews',())
            for q in receipt['queries'] if 'windows' in q])
        render_facts = [(r,f) for r,f in facts.items() if f.get('saved_render_samples')]
        render_kinds = {f['category'] for _,f in render_facts}
        if render_facts:
            summary['items'] = [i for i in summary['items'] if not i['refs'] or
                                (facts[i['refs'][0]].get('category') or facts[i['refs'][0]].get('root_cause_id')) not in render_kinds]
        for ref,fact in render_facts:
            shader = fact['category'] == 'shader_cache_cpu'
            lines, frames = [], set()
            for sample in fact['saved_render_samples']:
                target, baseline = sample['target_ms'], sample.get('baseline_ms')
                if baseline is not None and target <= baseline:
                    continue
                frames.add(sample['vsync'])
                metric = (sample['point'] + ' 的负载') if shader else 'BufferQueue 提交等待'
                text = f'目标 VSync {sample["vsync"]}，{metric} {target:.2f} ms。'
                lines.append(text + ('缺少同口径基线量测，仅列目标侧现场。' if baseline is None else
                             f'配对基线 {sample["baseline_vsync"]} 为 {baseline:.2f} ms，目标增加约 {target-baseline:.2f} ms。'))
            if lines:
                title = '渲染线程着色器缓存负载' if shader else 'BufferQueue 提交等待'
                if shader:
                    points = dict.fromkeys(s['point'] for s in fact['saved_render_samples'] if s['vsync'] in frames and s['point'])
                    if points:
                        title += '（' + '、'.join(points) + '）'
                summary['items'].append(dict(title=f'{title}，涉及目标 {len(frames)} 帧',text=''.join(lines),refs=[ref]))
    _attach_trace_points(summary, facts)
    _bind_scan_ranges(summary, facts)
    _label_published_measurements(summary, facts)
    has_reviewed_evidence = any(any(facts[r].get(k) for k in (
        'saved_wait','saved_lock_samples','saved_io_samples','saved_render_samples'))
        for item in summary['items'] for r in item['refs'])
    balance=payload.get('frame_count_balance') or {}
    if goal_overview:
        summary['show_operation_overview']=True
    return _finish_operation(row, evidence, summary, facts, phase, identity, attempt, first_summary,
                             settings=settings,check=check,balance={} if goal_overview and not balance.get('regression_by_status') else balance,
                             review=bool(has_reviewed_evidence or balance),has_baseline=has_baseline)


def comparison_wording(item, facts):
    """Repair a net total attributed to the positive subset in current or saved prose."""
    text=item['text']
    for ref in item.get('refs',()):
        fact=facts.get(ref) or {}
        if fact.get('scope')!='issue_comparison' or not fact.get('increased_only'):
            continue
        n=fact['positive_frames']
        net=f"{fact['delta_us']/1000:.3f}"
        amount=rf'\+?{re.escape(net)}\s*ms'
        prefix=rf'(?:新增(?:区间)?\s*)?(?<!\d){n}\s*帧(?:全部)?正差'
        text=re.sub(rf'；{prefix}累计\s*{amount}(?=。)', '',text)
        text=re.sub(prefix+rf'，(?:同口径)?累计\s*{amount}',
                    f"{n} 帧增加，全部 {fact['frames']} 帧净增 {net} ms",text)
        text=re.sub(prefix+rf'累计\s*{amount}',f'{n} 帧耗时增加',text)
    return text


def _display_load(summary, facts=None):
    for entry in (summary['overview'], *summary['items']):
        if facts and entry.get('text'):
            entry['text']=comparison_wording(entry,facts)
        for key in ('title','text','reason','limit','evidence_detail','chart_explanation'):
            if entry.get(key):
                text=re.sub(r'排他\s*CPU(?:\s*(?:时间|耗时))?|排他耗时','负载',entry[key])
                if key=='title':
                    text=re.sub(r'（\d+ 对(?:可比)?帧）','',text)
                    text=re.sub(r'(\d+) 对(?:可比)?帧(?=等待贡献|耗时贡献)',r'目标 \1 帧',text)
                    text=re.sub(r'\d+ 对(?:可比)?帧(?=估算损失|已记录等待)','',text)
                text=re.sub(r'在\s*\d+\s*对(?:可比)?帧(?=累计)','',text)
                text=re.sub(r'(\d+)\s*对(?:可比)?帧',r'\1 组样本',text)
                text=re.sub(r'(未|已)配对的?(?=帧|样本)',lambda m:'缺少直接对照的' if m[1]=='未' else '有直接对照的',text)
                entry[key]=(text.replace('基线未丢帧的配对帧上','基线未丢帧时')
                            .replace('独立样本峰值差不能当作配对差。','独立样本峰值差未计入累计差。')
                            .replace('配对基线','对应基线').replace('配对差异','帧内差异').replace('配对帧','对照帧')
                            .replace('配对','逐帧对照').replace('可比帧','可直接对照的样本'))


def _finish_operation(row, evidence, summary, facts, phase, identity, attempt, first_summary, *,
                      settings=None,check=None,balance=None,review=False,has_baseline=True):
    from .attribution_review import apply_comparisons, apply_grades, comparison_order, operation_ranks, preserve
    if summary.get('impact_ordered'):
        from .attribution_review import impact_headlines
        from .operation_behavior_report import mean_impact
        names = dict(load='高负载',lock='锁阻塞',sleep='Sleep 阻塞',d='D 状态阻塞',io='IO 阻塞',supply='供给不足')
        items = summary['items']
        display=impact_headlines(items,([facts[item['refs'][0]]] for item in items),single=False)
        items[:]=[dict(items[i],**fields) for i,fields in display.items()]
        for item in items:
            fact = facts[item['refs'][0]]
            item.update(claim='measurement',difference_category=names[fact['category']])
            count = fact['frames']
            positive = fact['positive_frames']
            unmatched = fact['unmatched_frames']
            accounting = f'（未匹配 {unmatched} 帧按零记账）' if unmatched else ''
            increased = fact.get('increased_only', fact)
            target, base = increased['target_us'], increased['baseline_us']
            growth = target-base
            mean = mean_impact(growth,positive)[1:]
            if pattern := fact.get('lock_pattern'):
                item['title'] = fact['point']+'（'+pattern+'）'+('' if item['new_issue'] else '增加')
            if fact.get('leader_note'):
                note = '目标侧'+fact['leader_note']+'。'
                if pattern and fact['lock_frames']>positive:
                    note += (f"同一锁共 {fact['lock_frames']} 帧等待增加，累计增加 {fact['lock_increase_us']/1000:.3f} ms，"
                             f"本条仅统计上述 {positive} 帧的锁等待。")
                    if fact['other_leaders']:
                        note += '其他现场包括'+fact['other_leaders']+'。'
                if missing := fact['unresolved_lock_frames']:
                    note += f"另有 {missing} 帧未确认关联线程。"
                item['blocking_note'] = note
            elif fact['category'] in ('sleep','d') and fact.get('blocking_detail'):
                item['blocking_note'] = (f"阻塞线程及问题 · {fact['blocking_detail']}，"
                                         f"涉及 {fact['executions']} 次执行，累计增加 {growth/1000:.3f} ms。")
            impact = (f"{positive} 帧累计增加 {growth/1000:.3f} ms，帧均增加 {mean} ms"
                      if positive>1 else f"该帧增加 {growth/1000:.3f} ms")
            item['impact_comparison'] = (
                f"{fact['domain'].upper()} · {impact}"
                f"（基线 {mean_impact(base,positive)[1:]} ms → 目标 {mean_impact(target,positive)[1:]} ms）{accounting}")
            if positive < count:
                improved = increased['improved_frames']
                unchanged = count-positive-improved
                offsets = []
                if improved:
                    offsets.append(f"{improved} 帧合计减少 {(growth-fact['delta_us'])/1000:.3f} ms")
                if unchanged:
                    offsets.append(f"{unchanged} 帧持平")
                item['net_impact_note'] = (
                    '另有 '+'，'.join(offsets)+f"。按涉及该问题的全部 {count} 帧计算，帧均净增 {fact['increase']}"
                    f"（基线 {fact['baseline_mean']} → 目标 {fact['target_mean']}）。")
            item['sample_observations'] = [
                f"目标涉及 {count} 个新增丢帧，基线对应帧中 {fact['baseline_frames']} 帧有该问题。"
                f"基线未丢帧 {count-unmatched} 帧，未匹配 {unmatched} 帧。"
                f"累计目标 {fact['target_us']/1000:.3f} ms，基线 {fact['baseline_us']/1000:.3f} ms，"
                f"净增 {fact['delta_us']/1000:.3f} ms。耗时增加分布在 {fact['executions']} 次执行。"]
            if shared := fact.get('shared_jank'):
                item['shared_jank_note'] = (
                    f"双方均丢帧的样本中，目标另有 {shared['frames']} 帧涉及同一问题，"
                    f"其中 {shared['positive_frames']} 帧耗时增加，全部 {shared['frames']} 帧的帧均差 {shared['mean_delta']}。")
            for s in fact['samples']:
                label = f"目标 {s['target']}" + (f" 对基线 {s['baseline']}" if s['baseline'] is not None else '')
                item['sample_observations'].append(label+'。'+s['observation'])
        summary.update(presentation='evidence_details',show_operation_overview=True,
                       supplemental_evidence={ref:facts[ref] for item in items for ref in item['refs'] if ref.startswith('T')},
                       jank_review=dict(text=balance['text'],support_indices=[]),
                       phase=phase,input_id=identity,last_attempt=dict(attempt,status='succeeded'),
                       finding_ir=bind_findings(summary,facts,identity,operation_id=operation_key(row)))
        return dict(row,operation_evidence=dict(evidence,operation_summary=summary))
    # Keep overview roots visible even if the writer dropped their body during
    # revision. Only use admitted measurements from this operation.
    covered={ref for item in summary['items'] for ref in item['refs']}
    for ref in dict.fromkeys([*summary['overview']['refs'],*summary.pop('review_roots',())]):
        fact=facts[ref]
        if ref in covered or fact.get('kind')!='preanalysis_root' or fact.get('category')=='cpu_supply':
            continue
        if ref not in summary['overview']['refs']:
            target,base=(fact.get(k) or {} for k in ('target','baseline'))
            if not (target.get('affected') and base.get('affected') and
                    int(target['affected'].split()[0])>int(base['affected'].split()[0])):
                continue
        if body:=_independent_root_summary(fact):
            summary['items'].append(dict(text=body,refs=[ref],claim='measurement'))
    # Draft validation may reject a sentence (e.g. dropping the sign of a counterexample).
    # A measured regression still participates in the same final priority review.
    primary={i['refs'][0] for i in summary['items'] if i['refs']}
    # Keep the largest measured wait on a confirmed pair even if the draft
    # preferred a different issue. An imputed zero is not a measured baseline.
    leading_wait=max((r for r,f in facts.items() if f.get('source')=='native_frame_difference'
                      and f.get('state') in ('sleep','d','io') and f.get('headline')
                      and Decimal(f['baseline'].split()[0])>0),
                     key=lambda r:Decimal(facts[r]['difference'].split()[0]),default=None)
    for ref,fact in facts.items():
        if ref in primary or not fact.get('headline') or fact.get('source')=='supply_breakdown':
            continue
        comparison=fact.get('pair_summary') or {}
        if fact.get('source')=='native_frame_difference':
            # Keep the writer's issue selection. A label for a secondary contributor
            # must not turn every positive fragment into an independent finding.
            if fact.get('state')!='runnable' and ref!=leading_wait:
                continue
            body=(f"代表帧 VSync {fact['target_vsync']} 对基线 {fact['baseline_vsync']}，"
                  f"{fact['metric']}贡献为 {fact['target']} 对 {fact['baseline']}，差 {fact['difference']}。")
            claim='measurement'
        elif fact.get('sample_lead'):
            body='同执行独立观察，非逐帧差。'+fact['sample_lead']
            claim='measurement'
        elif comparison.get('wait_title') and comparison['regression']:
            body=comparison['observation']
            claim='mechanism'
        elif comparison.get('delta_ns',0)>0:
            body=f"同类问题目标涉及 {fact['target']['affected']}，基线涉及 {fact['baseline']['affected']}。"
            claim='mechanism'
        else:
            continue
        summary['items'].append(dict(title=fact['headline'],text=body,refs=[ref],claim=claim))
    draft_warning=summary.pop('draft_warning', None)
    retained=summary.pop('retained_warnings', ())
    original_count=len(summary['items'])
    single_story=not has_baseline and (summary.get('operation_story') or {}).get('mode')=='single'
    preserve(summary,facts,single=single_story)
    regression = (balance or {}).get('regression_by_status')
    changed=apply_comparisons(summary,facts,frame_priority=bool(regression)) or len(summary['items'])!=original_count
    items=summary['items']
    ranks = {} if regression else operation_ranks(row,items,facts)
    order=comparison_order(items,ranks) if ranks else []
    if order and ranks.get(order[0],(0,))[0]>0:
        review |= items[order[0]]['refs'][0] not in summary['overview']['refs']
    # The single-version graph has already reviewed and graded the findings.
    # The comparison editor requires a baseline and can discard that valid
    # draft merely because a supply breakdown was available.
    if settings and items and not single_story:
        # Reuse an already complete Agent decision. Added measurements must
        # compete for priority alongside the original findings before binding.
        incomplete=any(not i.get('priority') for i in items)
        supplied=any(f.get('source')=='supply_breakdown' for f in facts.values())
        if incomplete or supplied or review or changed or evidence.get('independent_comparisons'):
            try:
                _edit_grouped_findings(summary,facts,balance or {},settings,check,ranks,order,has_baseline)
                # Invalid draft sentences were dropped. Only the new, validated
                # overview and accepted findings are published by this editor.
                if draft_warning and attempt.get('validation_warning')==draft_warning:
                    attempt['draft_validation_warning']=attempt.pop('validation_warning')
                    if retained:
                        attempt['validation_warning']=' | '.join(dict.fromkeys(retained))
            except native_unit.NativeUnitCancelled:
                raise
            except Exception as error:
                check()
                attempt.update(reason_code='summary_priority_review_failed',error_type=type(error).__name__,
                               status='unavailable',**model_failure(error))
                LOG.warning('stage=operation_priority_review status=unavailable error_type=%s upstream=%s',
                            type(error).__name__,model_failure(error))
                return unavailable_operation_summary(dict(row,operation_evidence=evidence),attempt,
                                                     has_baseline=has_baseline)
    if ranks:
        apply_grades(items,order,ranks)
        summary['items']=[items[i] for i in order]
        story=summary.get('operation_story')
        if story and 'support_indices' in story:
            story['support_indices']=list(range(len(items)-len(story['support_indices']),len(items)))
    assessment = summary.pop('execution_assessment', None)
    if isinstance(assessment, str) and assessment.strip():
        ref = next((r for r,f in facts.items() if f['kind']=='case_execution_coverage'), None)
        if ref:
            overview = summary['overview']
            if overview['text'] in assessment:
                overview['text'] = assessment.strip()
            elif assessment.strip() not in overview['text']:
                overview['text'] = (assessment.strip() + ' ' + overview['text']).strip()
            overview['refs'] = list(dict.fromkeys([ref, *overview['refs']]))
            summary['show_operation_overview'] = True
    cited = dict.fromkeys(ref for finding in (summary['overview'], *summary['items']) for ref in finding['refs'])
    from .blocking_evidence import present_wait_evidence
    present_wait_evidence(summary, facts)
    if regression:
        pattern_order(summary, facts, [f for f in facts.values() if f.get('scope')=='operation_pattern'])
    from .operation_story import comparison_focus
    comparison_focus(row,evidence,summary,facts,ranked=bool(ranks))
    _display_load(summary, facts)
    supplemental_evidence = {ref:facts[ref] for ref in cited if ref.startswith('T')}
    return dict(row, operation_evidence=dict(evidence, operation_summary=dict(
        summary, phase=phase, input_id=identity, last_attempt=dict(attempt, status='succeeded'),
        finding_ir=bind_findings(summary, facts, identity, operation_id=operation_key(row)),
        **({'validation_warning': attempt['validation_warning']} if 'validation_warning' in attempt else {}),
        **({'supplemental_evidence': supplemental_evidence} if supplemental_evidence else {}),
        **({'first_summary': first_summary} if first_summary else {}))))


def _edit_grouped_findings(summary, facts, balance, settings, check, ranks, order,has_baseline):
    from .summary_agent import request_report_json

    from .attribution_review import COMPARISON_PRIORITY, FRAME_PRIORITY, priority_basis
    regression = balance.get('regression_by_status')
    candidates = {str(n):{k:item[k] for k in ('title','text','comparison_rows','sample_observations') if k in item}
                  for n,item in enumerate(summary['items'],1)}
    for n,item in enumerate(summary['items'],1):
        bound=[facts[r] for r in item['refs']]
        contrast=next((f for f in bound if 'nested_changes' in f and 'extra_load' in f),None)
        if any(f.get('source')=='supply_breakdown' for f in bound):
            scope='配对估算，分项仅目标侧' if any(f.get('pair_summary') for f in bound) else '目标侧'
        elif contrast:
            scope='配对' if contrast['comparison']=='paired' else '独立样本'
        elif '两组独立样本累计差' in item['text']:
            scope='独立样本'
        elif '配对基线' in item['text'] and '缺少同口径基线' not in item['text']:
            scope='配对'
        elif '缺少同口径基线' in item['text']:
            scope='目标侧'
        else:
            continue
        candidates[str(n)]['comparison_scope']=scope
    for n,item in enumerate(summary['items'],1):
        primary=facts[item['refs'][0]]
        if basis:=priority_basis(primary):
            candidates[str(n)]['priority_basis']=basis
        if not regression and primary.get('duration_only'):
            candidates[str(n)]['required_priority']='P3'
    def validate_priorities(answer):
        grades = answer.get('priorities')
        if not isinstance(grades,dict) or grades.keys()!=candidates.keys() or any(
                grade not in ('P1','P2','P3') for grade in grades.values()):
            raise ValueError('priorities must grade every supplied finding ID exactly once using P1/P2/P3')
        grades.update({i:c['required_priority'] for i,c in candidates.items() if 'required_priority' in c})
        clauses=answer.get('overview')
        if not isinstance(clauses,list) or not clauses:
            raise ValueError('overview must be an array of {finding_id,text}')
        ids=[]
        parts=[]
        for clause in clauses:
            key=str(clause.get('finding_id')) if isinstance(clause,dict) else ''
            if key not in candidates or not isinstance(line:=clause.get('text'),str) or not line.strip():
                raise ValueError('each overview sentence requires one valid finding_id and text')
            scope=candidates[key].get('comparison_scope')
            if scope=='目标侧' and scope not in line:
                raise ValueError(f'finding {key} must explicitly say {scope}')
            if re.search(r'目标(?:侧)?(?:帧|\s*\d+)?(?:为|是)?正常',line):
                raise ValueError('all target observations are jank; normal applies only to a matched baseline')
            supported=_quantities(json.dumps(candidates[key],ensure_ascii=False))
            if any(not _matches_quantity(n,u,supported) for n,u in _QUANTITY.findall(line)):
                raise ValueError(f'overview sentence {key} must use only measurements from that finding')
            ids.append(key)
            parts.append(line.strip())
        if ranks and ranks.get(order[0],(0,))[0]>0 and ids[0]!=str(order[0]+1):
            raise ValueError('总述第一句须对应 issue_order 的首项 '+str(order[0]+1))
        if len(''.join(parts))>120 or min(grades.values()) not in {grades[i] for i in ids}:
            raise ValueError('总述限 120 字且必须概括最高优先级问题')
        answer.update(finding_ids=ids,overview=''.join(parts))
        return answer
    final_input=dict(scope='operation_comparison' if has_baseline else 'single_operation',findings=candidates)
    if ranks:
        final_input['issue_order']=[str(i+1) for i in order]
        for i,(net,base,*_) in ranks.items():
            candidates[str(i+1)]['population']=dict(target=net+base,baseline=base,delta_frames=net)
    if balance:
        final_input['frame_balance']=balance['text']
        ledger={f['observation_id']:dict(target_jank_vsync=f['target'],baseline_vsync=f['baseline'],
                baseline_match_status=f['status'],match_reason=f.get('reason',''),finding_ids=[])
                for f in balance['target_frames']}
        if regression:
            final_input['regression_by_status'] = regression
            final_input['operation_patterns'] = [f for f in facts.values() if f.get('scope')=='operation_pattern']
            final_input['omitted_frames'] = balance['omitted_frames']
        for f in balance['target_frames']:
            key = f['observation_id']
            frame = ledger[key]
            if regression:
                frame.update({k:f[k] for k in ('execution_id','platform','domain','inside','excluded',
                    'baseline_observation_id','target_totals_us','baseline_totals_us',
                    'frame_attribution_difference','attribution_gap') if k in f})
            if f.get('excluded'):
                continue
            for n,item in enumerate(summary['items'],1):
                if any((facts[r].get('side')=='target' and facts[r].get('observation_id')==key and
                        facts[r].get('observed_calls',1)>0) or facts[r].get('target_frame')==key or
                       facts[r].get('root_group_ref') in f.get('groups', {}) for r in item['refs']) or (
                        not regression and re.search(r'(?<!\d)'+re.escape(str(frame['target_jank_vsync']))+r'(?!\d)',item['text'])):
                    frame['finding_ids'].append(str(n))
        final_input['unique_target_frames']=ledger
    final_input['draft_overview']=summary['overview']['text']
    instruction=(FRAME_PRIORITY if regression else COMPARISON_PRIORITY+(
        '提供 issue_order 时按该顺序评级，总述先讲首项。population 仅表示同类问题涉及的丢帧数。'
        '遵守 required_priority，同帧数仅点位耗时增加列 P3。不要从单侧观测推断新增丢帧。'))+(
        '对最终发布的全部操作发现统一评优先级。操作净增不单列。允许并列或空档，不设配额。'
        '统一定稿。优先讲帧内哪个函数多调用或单次变慢、哪段等待增加。用双侧量测判断具体慢点，覆盖帧数只表示范围。单侧估算需给出证据边界。P1 主要问题，P2 有实质影响的次要问题，P3 补充发现。必须对 findings 全部编号评定，包括供给和 I/O。'
        '只有明确证实单次平均变慢时才写单次变慢。调用增多与单次变慢分开。总述不写评级、数字或证据清单。'
        '优先解释目标丢帧而对应基线正常的帧。重复解释同一帧的小差异放 P3，不为凑齐净增数而补归因。总述只概括最值得关注的一到两个问题，必须包含最高优先级问题。每句只对应一个 finding_id，合计不超过120字。'
        '保留已核实的目标与反例。只概括问题方向，分项、证据缺口、数字、线程和帧号留在正文。单侧供给须写目标侧，不得把同期占用当作损失原因。'
        '不要照抄 draft_overview。只输出 JSON {"priorities":{"1":"P1","2":"P2"},"overview":[{"finding_id":"1","text":"一句概括。"}]}。')
    decision = asyncio.run(request_report_json(dict(settings,operation_harness=None),instruction,final_input, check,
        max_tokens=OPERATION_OUTPUT_TOKENS, temperature=0, validate=validate_priorities, repair_validation=True))
    if not decision:
        raise ValueError('操作问题排序未返回完整结果')
    for n,item in enumerate(summary['items'],1):
        item['priority'] = decision['priorities'][str(n)]
    refs=dict.fromkeys(r for i in decision['finding_ids'] for r in summary['items'][int(i)-1]['refs'])
    summary['overview']=dict(text=decision['overview'].strip(),refs=list(refs))
    summary['show_operation_overview']=True
    if not ranks and not summary.get('operation_story'):
        lead = {int(key)-1: pos for pos,key in enumerate(decision['finding_ids'])}
        summary['items'] = [item for _,item in sorted(enumerate(summary['items']),
            key=lambda pair:(pair[1]['priority'],lead.get(pair[0],len(lead))))]


def compose_version_findings(rows, settings, check):
    result = synthesize_version(rows, settings, check)
    return result['html'], result.get('validation_warning')


def version_slow_points(row, roots, *, for_report=False):
    """Collect independent, same-function observations. The model keeps one target example."""
    ranked = sorted((f for f in roots if f['kind']=='preanalysis_root'
                     and f['target']['affected']!='0 帧'
                     and f['target'].get('recorded_impact') not in (None,'0.000 ms')),
                    key=lambda f: -Decimal(f['target']['recorded_impact'].split()[0]))[:3]
    wanted = {'function.'+point for root in ranked for point in root.get('points', ())}
    examples = {key:dict(target={}, baseline={}) for key in wanted}
    for frame in (row.get('agent_analysis') or {}).get('frame_comparisons', ()):
        if not wanted:
            break
        if frame.get('status') not in ('succeeded','partial'):
            continue
        wb = (frame.get('investigation_json') or {}).get('workbench_frame') or {}
        selection = wb.get('selection') or {}
        target = selection.get('target') or {}
        vsync = (frame.get('target_frame') or {}).get('vsync_id')
        if not target.get('verified') or vsync is None or target['frame']['frame_id'] != vsync:
            continue
        for side in (('target','baseline') if for_report else ('target',)):
            if side=='baseline' and wb.get('comparison_status') not in ('descriptive','attribution_allowed'):
                continue
            source = selection.get(side) or {}
            window = (wb.get('windows') or {}).get(side) or {}
            if not source.get('verified') or window.get('coverage')!='complete':
                continue
            metrics = (wb.get('metrics') or {}).get(side) or {}
            for key in wanted.intersection(metrics):
                metric = metrics[key]
                if (metric.get('coverage')!='complete' or metric.get('caliber')!='exclusive_running'
                        or metric.get('value_ns') is None):
                    continue
                samples = examples[key][side]
                number = source['frame']['frame_id']
                identity = (source['source_id'], number, window['start_ns'], window['end_ns'])
                if identity in samples or len(samples)>=6:
                    continue
                samples[identity] = dict(kind='saved_frame_observation', scope='single_side', side=side,
                    vsync_id=number, source_id=source['source_id'], receipt_id=selection['receipt_id'],
                    investigation_id=frame.get('investigation_id'), window=window, metric=key,
                    function=key.removeprefix('function.'), caliber='exclusive_running',
                    exclusive_cpu=f'{metric["value_ns"]/1e6:.3f} ms')
                if not for_report:
                    wanted.remove(key)
    for root in ranked:
        group = next((examples['function.'+p] for p in root.get('points', ()) if examples['function.'+p]['target']), None)
        yield root, {side:list(samples.values()) for side,samples in group.items()} if group else {}


def _startup_frame_fact(frame_startup,has_baseline):
    sides = ('target', 'baseline') if has_baseline else ('target',)
    return dict(kind='startup_frame_evidence', step=2,
        sides={side:dict(states={state:f'{count} 帧' for state,count in
                                Counter(item['state'] for item in frame_startup if item['side']==side).items()},
                        reasons=dict(Counter(item['reason'] for item in frame_startup if item['side']==side)))
               for side in sides})


def _legacy_operation_excerpt(row, text, roots):
    """Corroborate a published lead independently. Never reconstruct a legacy F number."""
    lead, separator, detail = text.partition('：')
    if not separator or not lead or _quantities(lead) or re.search(r'版本|劣化|导致|新增|根因',lead):
        return None
    # Require both the exact subject and side-specific measurements, not a similar title.
    matches = []
    for root in roots:
        if root['kind']!='preanalysis_root':
            continue
        points = root.get('points', ())
        if not (root['name'] in text.replace(' ','') or any(p in text for p in points)
                or (root.get('category')=='cpu_supply' and 'CPU' in lead and '估算' in lead)):
            continue
        target, baseline = root['target'],root.get('baseline') or {}
        if not target.get('recorded_impact') or target['affected']=='0 帧':
            continue
        left, _, right = detail.partition('基线')
        if not _quantities(target['recorded_impact']) <= _quantities(left):
            continue
        if baseline.get('recorded_impact') and baseline['affected']!='0 帧':
            if not (_quantities(target['affected']) <= _quantities(left)
                    and _quantities(baseline['affected']+' '+baseline['recorded_impact']) <= _quantities(right)):
                continue
        elif '单侧' not in lead:
            continue
        matches.append(root)
    if len(matches)!=1:
        return None
    root, = matches
    support = [root]
    conclusion = lead+'。'
    # An independently saved window can supply a concrete example, never a paired delta.
    for _,samples in version_slow_points(row,[root],for_report=True):
        for sample in samples.get('target',()):
            if sample['function'] in text and _quantities(sample['exclusive_cpu']) <= _quantities(text):
                support.append(sample)
                conclusion += (f'目标 VSync {sample["vsync_id"]} 的调查窗口内，'
                               f'{sample["function"]} 独占 CPU {sample["exclusive_cpu"]}。')
                break
    if '单侧' in lead:
        conclusion += f'目标侧涉及 {root["target"]["affected"]}，记录时长 {root["target"]["recorded_impact"]}。'
        method = re.search(r'[a-zA-Z_$][\w$]*(?:\.[a-zA-Z_$][\w$]*)+\(\)',detail)
        if method:
            for frame in (row.get('agent_analysis') or {}).get('frame_comparisons',()):
                answer = frame.get('answer_markdown') or ''
                target = frame.get('target_frame') or {}
                if (frame.get('method') == 'native_group_check'
                        or frame.get('status') not in ('succeeded','partial') or target.get('vsync_id') is None
                        or method[0] not in answer or root['target']['recorded_impact'] not in answer):
                    continue
                observation = f'目标 VSync {target["vsync_id"]} 的调查记录提到了 {method[0]}。'
                support.append(dict(kind='investigation_excerpt',side='target',scope='single_side',
                    investigation_id=frame.get('investigation_id'),observation_id=target.get('observation_id'),
                    observation=observation))
                conclusion += observation
                break
    return conclusion,support


def version_operation_findings(row, roots, *, review=False):
    """Read conclusions in published priority order, with their own revision and supports."""
    revision = (row.get('operation_evidence') or {}).get('operation_summary') or {}
    ir = revision.get('finding_ir')
    input_id = revision.get('input_id')
    if ir and ir['input_id']!=input_id:
        return
    warning = revision.get('validation_warning')
    op_id = operation_key(row)
    startup = (row.get('operation_evidence') or {}).get('startup_frame_evidence')
    for index,item in enumerate(revision.get('items',())):
        text = summary_wording(item.get('text','')).strip()
        if not text:
            continue
        source = dict(operation_id=op_id,input_id=input_id,item_index=index)
        support = []
        if ir:
            saved = ir['items'][index]
            if not saved.get('refs') or saved['refs']!=item.get('refs'):
                continue
            for ref in saved['refs']:
                binding = ir['bindings'][ref]
                fact = binding.get('fact') or revision.get('supplemental_evidence',{}).get(ref)
                if not fact or binding['operation_id']!=op_id or evidence_id(op_id,fact)!=binding['evidence_id']:
                    break
                support.append(fact)
            if len(support)!=len(saved['refs']):
                continue
            title = item.get('title', '')
            if warning:
                if item.get('claim') and not _claim_supported(item['claim'],support[0]):
                    continue
                supported = _evidence_quantities([f for f in support if f.get('kind')!='investigation_excerpt'])
                # “在 1689 帧” names a VSync, whereas “涉及 1689 帧” is a count.
                ids = {str(f[key]) for f in support for key in ('vsync_id','vsync','target_vsync') if key in f}
                body = re.sub(r'在\s*(\d+)\s*帧', lambda m: '' if m[1] in ids else m[0], text)
                if any(not _matches_quantity(n,u,supported) for n,u in _QUANTITY.findall(title+' '+body)):
                    # Keep the graph's evidence group available for independent review.
                    # Never publish the unchecked wording, even on the offline path.
                    if not review or not revision.get('operation_story'):
                        continue
                    source['review_required'] = True
                    if any(not _matches_quantity(n,u,supported) for n,u in _QUANTITY.findall(title)):
                        title = ''
                    text = ''
            source.update(saved,origin='operation_finding')
            if title:
                source['title'] = title
            for key in ('claim','scope','boundary'):
                if item.get(key):
                    source[key] = item[key]
        elif warning:
            if not warning.startswith('overview must cite '):
                continue
            excerpt = _legacy_operation_excerpt(row, text, roots)
            if not excerpt:
                continue
            text, support = excerpt
            source.update(origin='legacy_excerpt',corroboration=version_source(row,support[0]))
            if len(support)>1:
                source['illustration'] = version_source(row,support[1])
            if startup and '冷启动' in (revision.get('overview') or {}).get('text',''):
                context = _startup_frame_fact(startup,True)
                sides = context['sides']
                markers = sides['target']['states'].get('cold_marker_observed')
                if markers and not sides['baseline']['states']:
                    source['comparison_limit'] = (f'目标侧 {markers}在帧前记录到冷启动点位，'
                        '缺少基线侧对应的帧前记录，无法确认两侧启动条件一致。')
                    source['startup_source'] = version_source(row,context)
                    support.append(context)
                startup = None
        else:
            source.update(origin='published_text')
        if item.get('priority'):
            source['priority'] = item['priority']
        yield dict(source,text=text), support


_FOCUS_WRITING = """对 focus_questions 指定的目标，优先执行本条。在现有总述中点明具体措施、实测方向和归因边界，
逐项在总述或相关发现回答，不另列问题清单。指定目标即使改善或持平也应回答。按操作引用 focus_distribution，
分清原始记录、共同执行丢帧净差和版本对账范围，结合阶段升降分布。代表执行不能代表全量，净差为零仍核对局部变慢。
阶段内计数只含窗口完整落入同一阶段的帧。outside 还包括跨阶段帧，写“未完整落入单个共同阶段”，不能断言完全在阶段外。
已读事实同时含 execution_coverage 和 application_behavior 时，总述应同时引用这两项和对应的指标证据。
改动只是待验证的假设。缺乏触发、关键路径或体验证据时限定结论，不能把指标变化归因于改动。
发现首引 measurement 时，正文写明对应 metric 原名，如“主线程运行时间（running_ns）”。"""


def synthesize_version(rows, settings, check, *, account=None, summaries=(), single=False,
                       problem_groups=None, problem_index=None):
    """Synthesize shared slow points from the same accepted operation evidence."""
    if not settings:
        return dict(html='', reason='no_model')
    from itertools import zip_longest
    from .operation_conclusion_policy import worth_highlight
    batches, conclusions = [], {}
    available = 0
    sources = {}
    ledger = {item['operation_id']:item['operation_findings'] for item in summaries}
    counts = Counter(row['atom_scene_operation'] for row in rows)
    for row in rows:
        check()
        analysis = row.get('agent_analysis')
        evidence, _ = _investigation_facts(analysis or {}, check)
        from .operation_ledger import issue_examples,issue_comparisons
        pairs=(row.get('operation_evidence') or {}).get('preanalysis_pair_differences',()) if not single else ()
        examples=issue_examples(pairs)
        comparisons=issue_comparisons(pairs)
        roots = list(_preanalysis_roots(row,comparisons))
        for root in roots:
            if samples:=examples.get(root.get('root_group_ref')):
                root['pair_examples']=samples
        findings = sorted(version_operation_findings(row, roots, review=True),key=lambda f:f[0].get('priority','P2'))
        leading = [] if single else list(version_slow_points(row, roots))
        for root, _ in leading:
            roots.remove(root)
        evidence = [*((row.get('operation_evidence') or {}).get('focus_measurements') or ()),
                    *(root for root, _ in leading), *(group['target'][0] for _, group in leading if group),
                    *evidence, *roots]
        if planning:=(analysis or {}).get('operation_planning'):
            evidence.extend(_planning_measurements(planning))
        # Retain cited measurements even when rediscovery would require Trace access.
        op_id = operation_key(row)
        # Archived operations can predate finding_ir. Reuse the saved comparison ledger,
        # retaining offsets and scope instead of treating the HTML as measurement data.
        measurements = {}
        legacy = row.get('operation_evidence') or {}
        legacy_text = (' '.join(_saved_facts(legacy['summary_html']))
                       if not legacy.get('operation_summary') and legacy.get('summary_html') else '')
        for item in ledger.get(op_id,()):
            if item.get('duration_ns') is None:
                continue
            metric = dict(kind='operation_measurement', title=item['title'],mechanism=item['mechanism'],
                          caliber=item['metric'],scope=item.get('evidence_scope') or 'operation_samples',
                          affected=f'{item["target_frames"]} 帧',difference=f'{item["duration_ns"]/1e6:+.3f} ms',
                          frame_refs=item.get('frame_refs',())[:3])
            for key in ('milestone_scope','phase_name','evidence_detail','measured_frames','verified_delta','example'):
                if item.get(key) is not None:
                    metric[key]=item[key]
            if item.get('cpu_increase_floor_ns') is not None:
                metric['cpu_delta_floor']=f'{item["cpu_increase_floor_ns"]/1e6:+.3f} ms'
            if 'faster_frames' in item:
                metric['faster_frames']=f'{item["faster_frames"]} 帧'
            if item.get('saved_ns'):
                metric['faster_total']=f'{-item["saved_ns"]/1e6:.3f} ms'
            measurements.setdefault(item['metric'],[]).append((abs(item['duration_ns']),metric))
            # Earlier reports have no finding IDs. Carry the ledger measurement itself,
            # never bind an old statement to a fact solely on the basis of a number.
            if legacy_text and worth_highlight(item['target_frames'],item['duration_ns']) and (
                    item['metric']=='callback_elapsed' or item.get('milestone_scope')=='target_only_jank'
                    or metric['difference'].lstrip('+') in legacy_text):
                findings.append((dict(origin='saved_measurement',operation_id=op_id,title=item['title'],
                    text=f'{item["title"]}，{metric["affected"]}，{metric["difference"]}。'),[metric]))
        if measurements:
            # One long list of small IPC samples must not exhaust the budget before
            # the agent can inspect a phase, CPU measurement or opposite direction.
            streams = [sorted(group,key=lambda pair:-pair[0]) for group in measurements.values()]
            evidence = [p[1] for level in zip_longest(*streams) for p in level if p] + evidence
        preferred = {}
        for level in zip_longest(*(support for _,support in findings)):
            for fact in level:
                if fact:
                    preferred[evidence_id(op_id,fact)] = fact
        # Drawing boundaries can be cited only in the operation overview.
        revision = legacy.get('operation_summary') or {}
        ir = revision.get('finding_ir')
        if ir and ir['input_id'] == revision.get('input_id'):
            for ref in ir['overview']['refs']:
                binding = ir['bindings'][ref]
                fact = binding.get('fact') or {}
                if (fact.get('drawing_observation') and binding['operation_id'] == op_id
                        and evidence_id(op_id, fact) == binding['evidence_id']):
                    preferred[binding['evidence_id']] = fact
        if preferred:
            evidence = [*preferred.values(), *(fact for fact in evidence if evidence_id(op_id, fact) not in preferred)]
        if profile:=legacy.get('supply_breakdown'):
            from .supply_breakdown import operation_fact
            from .operation_independent import comparison_notes
            evidence.insert(0,operation_fact(profile,examples.get('cpu_supply'),comparisons.get('cpu_supply'),
                                            comparison_notes(legacy,'cpu_supply')))
        if focus_facts:=legacy.get('focus_facts'):
            evidence=[*focus_facts,*evidence]
        operation = row['atom_scene_operation']
        if counts[operation] > 1:
            operation = ' / '.join((row['app_name'], row['test_scene_name'], operation))
        if evidence:
            sources[operation] = row
            available += len(evidence)
            batches.append([dict(fact, operation=operation) for fact in evidence])
            conclusions[operation] = findings
    saved = (fact for group in zip_longest(*batches) for fact in group if fact is not None)
    facts = {}
    # Register all distinct saved facts before paging. A page boundary must not
    # invalidate an operation finding whose supports span several pages.
    aliases = {}
    oversized = set()
    operation_ids = {label:operation_key(row) for label,row in sources.items()}
    for fact in saved:
        identity=evidence_id(operation_ids[fact['operation']],fact)
        if identity not in aliases and identity not in oversized:
            if len(json.dumps(fact,ensure_ascii=False,separators=(',',':')).encode('utf8'))>INPUT_BYTES:
                oversized.add(identity)
                continue
            ref=f'F{len(facts)+1}'
            aliases[identity]=ref
            facts[ref]=fact
    if not facts:
        return dict(html='', reason='no_evidence')
    included = {fact['operation'] for fact in facts.values()}
    prior = []
    ordinal=0
    for operation,findings in conclusions.items():
        if operation not in included:
            continue
        revision = (sources[operation].get('operation_evidence') or {}).get('operation_summary') or {}
        items = []
        for position,(source,support) in enumerate(findings):
            if not support:
                continue
            refs = [aliases.get(evidence_id(source['operation_id'],f)) for f in support]
            if not all(refs):
                continue
            ordinal+=1
            review_id=stable_id('operation-review',(source['operation_id'],revision.get('input_id'),
                                  source.get('finding_id'),source.get('item_index',position)))
            items.append(dict(refs=refs,review_id=review_id,decision_key=f'D{ordinal}',**{key:source[key] for key in
                ('text','title','origin','priority','finding_id','item_index','claim','scope','boundary',
                 'comparison_limit','review_required') if key in source}))
        context = dict(operation=operation,findings=items)
        ir = revision.get('finding_ir')
        if (not revision.get('validation_warning') and revision.get('overview')
                and (not ir or ir['input_id']==revision.get('input_id'))):
            context['overview'] = revision['overview']['text']
        legacy = sources[operation].get('operation_evidence') or {}
        if not revision and legacy.get('summary_html') and legacy.get('comparison_ledger'):
            context['overview'] = ' '.join(_saved_facts(legacy['summary_html']))[:1200]
        if items or 'overview' in context:
            prior.append(context)
    delivery = dict(available_facts=available, included_facts=len(facts), omitted_facts=len(oversized),
                    duplicate_facts=available-len(facts)-len(oversized),operations_with_findings=sum(bool(g['findings']) for g in prior),
                    included_operations=len(included), available_operations=len(batches),
                    available_operation_findings=sum(len(v) for v in conclusions.values()),
                    included_operation_findings=sum(len(item['findings']) for item in prior))
    catalog = dict(operations={name:dict(app=row.get('app_name'),case=row.get('test_scene_name'),
                       operation_id=operation_key(row),target_frames=row.get('target_count'),
                       baseline_frames=row.get('baseline_count')) for name,row in sources.items() if name in included},
                   execution_account={k:v for k,v in (account or {}).items() if k in
                       ('original','remaining','comparable','unverified','behavior','platform_coverage',
                        'comparable_operations','comparable_cases','execution_reviews')},
                   coverage=delivery)
    if single:
        catalog['single_version']=True
        del catalog['execution_account']
    if problem_groups:
        from .frame_problem_index import group_context, sampled_statistics
        delivery['problem_directory_id']=problem_groups['id']
        for info in catalog['operations'].values():
            info['problem_groups']=group_context(problem_groups,info['operation_id'])
        by_operation={op['operation_id']:op for op in catalog['operations'].values()}
        if stats:=sampled_statistics(problem_groups,by_operation,single=single):
            catalog['problem_statistics']=stats
            delivery['problem_statistics_id']=problem_groups['statistics_id']
            for key,entry in stats.items():
                if example:=entry.get('example_operation'):
                    by_operation[example]['problem_groups'].setdefault('additional_ids',[]).append(key)
    for label,info in catalog['operations'].items():
        if single:
            del info['baseline_frames']
        else:
            from .finding_evidence import operation_counts
            counts=operation_counts(sources[label])
            if counts['comparable_delta'] is not None:
                info['common_execution_jank']={k:counts[k] for k in ('common_executions','comparable_delta','excluded_frames')}
        if questions:=(sources[label].get('operation_evidence') or {}).get('focus_questions'):
            info['focus_questions']=questions
        if resources := (sources[label].get('operation_evidence') or {}).get('resource_review'):
            info['resource_context'] = resources['text']
        flow=(sources[label].get('operation_evidence') or {}).get('execution_flow') or {}
        durations=[e['duration_comparison']['delta_ns'] for e in flow.get('executions',())
                   if (e.get('duration_comparison') or {}).get('suspected')]
        if durations:
            info['execution_duration_delta']=dict(pairs=len(durations),minimum=f'{min(durations)/1e9:+.3f} 秒',
                                                  maximum=f'{max(durations)/1e9:+.3f} 秒')
    # Keep operation evidence hashes and saved fact aliases independent of the version directory.
    model_facts = facts
    if problem_groups and problem_index:
        from .frame_problem_index import observation_group_bindings
        links = observation_group_bindings(problem_groups, problem_index, (
            (ref, sources[fact['operation']], fact) for ref, fact in facts.items()))
        model_facts = facts.copy()
        for ref, link in links.items():
            if matched := link.get('function_group_ids'):
                model_facts[ref] = dict(facts[ref], function_group_ids=matched)
    if not single:
        from .attribution_review import version_priority_fact
        model_facts={ref:version_priority_fact(fact,sources[fact['operation']]) for ref,fact in model_facts.items()}
    from .supply_breakdown import version_supply
    supply=version_supply(facts,sources)
    if supply:
        catalog['supply_refs']=supply['refs']
    try:
        summary = asyncio.run(request_version_findings(settings, model_facts, prior, check, catalog))
    except native_unit.NativeUnitCancelled:
        raise
    except Exception as error:
        from .summary_llm import InvalidSummaryResponse
        check()
        LOG.warning('stage=version_summary_composition status=unavailable error_type=%s', type(error).__name__)
        invalid = isinstance(error, InvalidSummaryResponse)
        failure = dict(stage='version_summary_composition', type=type(error).__name__)
        if invalid:
            failure['message'] = str(error)[:300]
        return dict(html='', reason='invalid_response' if invalid else 'model_failed', error=failure, delivery=delivery)
    if not summary:
        return dict(html='', reason='invalid_response',
                    error=dict(stage='version_summary_composition', type='EmptySummary'))
    if error := summary.get('evidence_error'):
        LOG.warning('stage=version_summary_composition status=rejected reason=%s', error)
        return dict(html='', reason='invalid_response', validation_warning=error, delivery=delivery,
                    error=dict(stage='version_summary_composition', type='InvalidSummaryResponse', message=error))
    from .attribution_review import preserve
    preserve(summary,facts,single=single)
    from .attribution_review import apply_version_priorities
    apply_version_priorities(summary,facts,sources=None if single else sources,single=single)
    from .blocking_evidence import attach_wait_evidence, present_wait_evidence
    for label, source in sources.items():
        attach_wait_evidence((fact for fact in facts.values() if fact['operation'] == label),
                             source.get('operation_evidence') or {})
    present_wait_evidence(summary, facts, version=True)
    _display_load(summary, facts)
    cited = dict.fromkeys(ref for item in (summary['overview'], *summary['items']) for ref in item['refs'])
    bindings = {ref:version_source(sources[facts[ref]['operation']], facts[ref]) for ref in cited}
    ir = bind_findings(summary, facts, stable_id('version-input', (model_facts, prior, catalog)), sources=bindings)
    if supply:
        published={r for item in ir['items'] for r in item['refs']}
        ir['supply_refs']=[r for r in supply['refs'] if r in published]
    if problem_groups and problem_index:
        ir['problem_directory_id'] = problem_groups['id']
        if problem_groups.get('statistics_id'):
            ir['problem_statistics_id'] = problem_groups['statistics_id']
        ir['observation_groups'] = {ref:links[ref] for ref in cited if ref in links}
    ir['operation_findings'] = [
        dict(operation_id=operation_key(sources[group['operation']]),
             input_id=((sources[group['operation']].get('operation_evidence') or {}).get('operation_summary') or {}).get('input_id'),
             **item) for group in prior for item in group['findings']]
    ir['review_bindings']={}
    for item in ir['operation_findings']:
        for ref in item['refs']:
            if ref not in ir['bindings'] and ref not in ir['review_bindings']:
                ir['review_bindings'][ref]=version_source(sources[facts[ref]['operation']],facts[ref])
    ir['operation_context']=catalog['operations']
    for item,record in zip(summary['items'],ir['items']):
        if item.get('priority'):
            labels = list(dict.fromkeys(facts[r]['operation'] for r in item['refs']))
            cases = {(info['app'],info['case']) for label in labels
                     if (info:=catalog['operations'][label]).get('case')}
            record.update({k:item[k] for k in ('priority','title','reason','limit')},
                          operation_count=len(labels),case_count=len(cases))
    if not single:
        from .attribution_review import version_focus
        version_focus(ir,rows,facts)
    if oversized:
        summary['validation_warning']=' | '.join(filter(None,[summary.get('validation_warning'),
            f'{len(oversized)} version facts exceeded the single request budget']))
    if agent:=summary.get('version_agent'):
        synthesis={r for batch in agent['evidence_reads'] for r in batch}
        reviewed={r for page in agent.get('audit',{}).get('decision_pages',[]) for r in page['read']}
        delivery.update(synthesis_read_facts=len(synthesis),decision_read_facts=len(reviewed),
                        inspected_facts=len(synthesis | reviewed))
        if audit:=agent.get('audit'):
            delivery.update(reviewed_findings=len(audit['dispositions']),unresolved_findings=len(audit['unresolved']))
            for decision in audit['dispositions']:
                if decision.get('issue'):
                    decision['version_finding_id']=ir['items'][decision['issue']-1]['finding_id']
    return dict(html=version_findings_html(ir,rows,facts,(summary.get('version_agent') or {}).get('audit'),problem_groups,single=single),
                validation_warning=summary.get('validation_warning'),
                finding_ir=ir,delivery=delivery,version_agent=summary.get('version_agent'))


def _version_operation_scope(bound, members, counts, names, operation_link, single):
    """Fold the operation roster only. Issue order and totals come from the saved review."""
    facts = {}
    metrics = set()
    for fact in bound:
        label = fact['operation']
        if label not in members:
            continue
        if label not in facts or (fact.get('pair_summary') and not facts[label].get('pair_summary')):
            facts[label] = fact
        sample = fact.get('pair_summary') or {}
        if sample.get('metric') and 'delta_ns' in sample:
            metrics.add(sample['metric'])

    folded = len(members) > 3
    if folded and not counts and (single or not any(f.get('pair_summary') for f in facts.values())):
        indices = [index for index in members.values() if index in names]
        chips = ''.join(operation_link(index) for index in indices[:3])
        links = ''.join(operation_link(index, boxed_style=False) for index in indices)
        return chips, '', '<div class="version-operation-scroll version-operation-links">'+links+'</div>'
    entries = []
    chips, lines = [], []
    for label, index in members.items():
        if index not in names:
            continue
        fact = facts.get(label, {})
        target, base = counts.get(label, (None, None))
        delta = target - base if base is not None else None
        sample = {} if single else fact.get('pair_summary') or {}
        duration = None
        measure = ''
        if 'delta_ns' in sample and sample.get('metric'):
            from .attribution_review import frame_load
            load = fact.get('category')=='function_load'
            measure = frame_load(sample) if load else f'{sample["metric"]} {sample["delta_ns"]/1e6:+.3f} ms'
            if sample.get('pairs'):
                measure += f'（{sample["pairs"]} 组实测）'
            if len(metrics) == 1:
                duration = sample['delta_ns']/sample['pairs'] if load else sample['delta_ns']
        elif sample.get('wait_title'):
            measure = '代表帧'+sample['wait_title']
        elif fact.get('source')=='native_frame_difference' and sample.get('title'):
            measure = re.sub(r'(\d+) 对(?:可比)?帧',r'目标 \1 帧',sample['title'])

        qualifier = ''
        if not fact:
            qualifier = '仅统计'
        elif folded and delta is not None and delta < 0:
            qualifier = '帧数改善'
        elif folded and not delta and duration is not None and duration < 0:
            qualifier = '耗时减少'
        link = operation_link(index, boxed_style=not folded)
        if qualifier:
            link += f'（{qualifier}）'
        if folded:
            # Missing coverage stays unknown. Only compare signed durations in the same metric.
            rank = (bool(qualifier), -(delta or 0), base if base is not None else float('inf'),
                    -(duration or 0))
            change = f'{delta:+d}' if delta else '0' if delta == 0 else '—'
            cells = (f'<td>{target if target is not None else "—"}</td>'
                     f'<td>{base if base is not None else "—"}</td><td>{change}</td>') if counts else ''
            if not fact:
                measure = '仅计入同类统计'
            row = f'<tr><th scope="row">{link}</th>{cells}<td>{escape(measure) or "—"}</td></tr>'
            entries.append((rank, index, row))
        else:
            notes = []
            if len(counts)>1 and label in counts:
                notes.append(f'目标 {target} 帧，'+(f'基线 {base} 帧' if base is not None else '基线证据不全'))
            if not fact:
                notes.append('仅计入同类统计')
            elif measure:
                notes.append(measure)
            chips.append(link)
            if notes:
                lines.append(escape(names[index])+'　'+escape(' · '.join(notes)))

    if not folded:
        scope = '<p class="version-operations">'+'<br>'.join(lines)+'</p>' if lines else ''
        return ''.join(chips), scope, ''
    entries.sort(key=lambda entry: entry[0])
    featured = [index for rank,index,_ in entries if not rank[0]][:3]
    chips = ''.join(operation_link(index) for index in featured)
    columns = '<th>目标帧数</th><th>基线帧数</th><th>净增帧数</th>' if counts else ''
    table = ('<div class="version-operation-scroll"><table><thead><tr><th>操作名称</th>'+columns+
             '<th>量测与说明</th></tr></thead><tbody>'+''.join(row for _,_,row in entries)+'</tbody></table></div>')
    return chips, '', table


def version_findings_html(ir, rows, facts, audit=None, directory=None, *, single=False):
    """Order the display without renumbering the reviewed findings."""
    from .attribution_review import version_impact_headlines, visible_independent_samples
    from .summary_framewise import wait_threads_html
    indices = {operation_key(row):i for i,row in enumerate(rows)}
    catalog_indices = {label:indices[info['operation_id']] for label,info in ir.get('operation_context',{}).items()
                       if info['operation_id'] in indices}
    catalog_sources = {label:rows[index] for label,index in catalog_indices.items()}
    names = {}
    aliases = {}
    wait_index = {}
    for index, row in enumerate(rows):
        name = row.get('atom_scene_operation')
        scene = row.get('test_scene_name')
        if not name or name == '未提供操作':
            name = scene
        if not name:
            continue
        names[index] = name
        saved=((row.get('operation_statistics') or {}).get('retained_statistics')
               or (row.get('operation_evidence') or {}).get('preanalysis_statistics') or ())
        for group in saved:
            if group.get('wait_threads'):
                wait_index[index,group['root_group_ref']]=group['wait_threads']
        labels = {name}
        if name == scene:
            short = name.removesuffix('_DH')
            labels.update((short, short.partition('_')[2]))
        for label in labels:
            if label:
                aliases.setdefault(label, set()).add(index)

    boxed = set()

    def operation_link(index, *, boxed_style=True):
        boxed.add(index)
        if not boxed_style:
            return f'<a href="#" data-version-operation-row="{index}">{escape(names[index])}</a>'
        return (f'<a href="#" data-version-operation-row="{index}" class="version-operation" '
                'style="border:1px solid currentColor;border-radius:4px;padding:0 .25em;'
                f'text-decoration:none;font-size:.92em">{escape(names[index])}</a>')

    def linked_text(text, refs):
        allowed = {indices[ir['bindings'][r]['operation_id']] for r in refs}
        labels = {label: next(iter(ids)) for label, ids in aliases.items() if len(ids)==1 and ids <= allowed}
        if not labels:
            return escape(text)
        parts = []
        offset = 0
        for hit in re.finditer('|'.join(map(re.escape, sorted(labels, key=len, reverse=True))), text):
            index = labels[hit[0]]
            # A short operation such as 启动 inside 启动锁竞争 is not a name reference.
            if len(hit[0])<=2 and ((hit.start() and text[hit.start()-1].isalnum())
                                   or (hit.end()<len(text) and text[hit.end()].isalnum())):
                continue
            if index in boxed:
                continue
            parts.append(escape(text[offset:hit.start()]))
            parts.append(operation_link(index))
            offset = hit.end()
        return ''.join(parts)+escape(text[offset:])

    groups = (directory or {}).get('groups', {})
    statistics = (directory.get('statistics', {}) if directory and
                  ir.get('problem_statistics_id') == directory.get('statistics_id') else {})
    items = []
    supplementary=[]
    folded=set(ir.get('version_focus',{}).get('supplementary_ids',())) if not single else set()
    reviewed=ir['items']
    display=version_impact_headlines(reviewed,facts,single=single)
    for position,fields in display.items():
        item=dict(reviewed[position],**fields)
        boxed.clear()
        operations = {facts[r]['operation']:indices[ir['bindings'][r]['operation_id']] for r in item['refs']}
        linked = set()
        samples = []
        for ref in item['refs']:
            link = ir.get('observation_groups', {}).get(ref)
            if not link:
                continue
            fact = facts[ref]
            index = operations[fact['operation']]
            label = rows[index].get('test_scene_name') or fact['operation']
            vsync = fact.get('target_vsync', fact.get('vsync_id'))
            if vsync is not None:
                label += f' · VSync {vsync}'
            matched = link.get('function_group_ids')
            keys = matched or link['group_ids']
            labels = [groups[k].get('label') or groups[k]['mechanism'] for k in keys if k in groups]
            scope = ('量测函数与分组一致 · ' + fact['function'] if matched else
                     '仅同帧出现，未据此归因' + (' · ' + '、'.join(labels) if labels else ''))
            if matched and len(matched)==1 and (stats:=statistics.get(matched[0])):
                scope += (f'。该组在本报告中涉及目标 {stats["target"]["frames"]} 帧、'
                          f'基线 {stats["baseline"]["frames"]} 帧，分别去重。')
            samples.append(f'<li data-observation-id="{escape(link["observation_id"])}" '
                           f'data-observation-groups="{escape(" ".join(keys))}"><a href="#" data-version-operation-row="{index}">'
                           f'{escape(label)}</a>　{escape(scope)}</li>')
        group_evidence = ('<details class="version-group-evidence"><summary>查看引用帧与稳定分组</summary><ul>'
                          + ''.join(samples) + '</ul></details>' if samples else '')
        if item.get('priority'):
            coverage = (f'证据来自 {item["case_count"]} 个用例 · {len(operations)} 项操作'
                        if item['case_count'] else f'证据来自 {len(operations)} 项操作')
            from .summary_statistics import version_issue_counts
            bound = [facts[r] for r in item['refs']]
            sources=catalog_sources or {label:rows[i] for label,i in operations.items()}
            counts = {} if single else version_issue_counts(bound, sources)
            members = dict(operations)
            members.update((label,catalog_indices[label]) for label in counts if label not in operations)
            baseline_only = {label for label,(target,base) in counts.items() if target == 0 and base}
            for label in baseline_only:
                boxed.add(members.pop(label))
            chips, scope, table = _version_operation_scope(bound, members, counts, names, operation_link, single)
            linked.update(boxed)
            if chips or table or baseline_only:
                coverage = f'涉及 {len(members)} 项操作'
                if not counts and any(f.get('source')=='native_frame_difference' for f in bound):
                    coverage += ' · 双侧问题总帧数未核实'
            note = '<p class="version-count-note">操作列表仅列目标侧，基线帧数按全部同类操作统计。</p>' if baseline_only else ''
            wait_groups=dict.fromkeys(f['root_group_ref'] for f in bound if f.get('root_group_ref'))
            thread_detail=wait_threads_html(
                (index,rows[index].get('app_name'),operation_link(index,boxed_style=False),peers)
                for index in members.values() for group in wait_groups
                if (peers:=wait_index.get((index,group))))
            independent = {}
            evidence = []
            for ref in item['refs']:
                fact=facts[ref]
                index=operations[fact['operation']]
                label=rows[index].get('test_scene_name') or fact['operation']
                for sample in visible_independent_samples(fact):
                    independent.setdefault((index,sample['target_frame'],sample['observation']),sample)
                detail=''
                if fact.get('scope')=='issue_comparison':
                    from .operation_behavior_report import mean_impact
                    increased=fact.get('increased_only',fact)
                    growth=increased['target_us']-increased['baseline_us']
                    count=fact['positive_frames']
                    point=fact['point']+' · '+dict(normal='基线正常',mixed='含未匹配帧',
                                                    unmatched='未匹配',jank='双方丢帧')[fact['baseline_status']]
                    value=(f"{count} 帧耗时增加，累计增加 {growth/1000:.3f} ms，"
                           f"帧均增加 {mean_impact(growth,count)[1:]} ms")
                    if count!=fact['frames']:
                        detail=f"全部 {fact['frames']} 帧净增 {fact['delta_us']/1000:.3f} ms。"
                    if fact['unmatched_frames']:
                        detail+=f"未匹配 {fact['unmatched_frames']} 帧，基线按零记账。"
                elif fact['kind']=='operation_measurement':
                    point=fact.get('phase_name') or fact['title']
                    if fact.get('milestone_scope'):
                        point+=' · '+fact['scope']
                    value=fact['affected']+'　'+fact['difference']
                    if fact.get('faster_total'):
                        value+='　另有 '+fact['faster_frames']+' '+fact['faster_total']
                    if fact.get('cpu_delta_floor'):
                        detail+='主线程 CPU 差值下限 '+fact['cpu_delta_floor']
                    example=fact.get('example')
                    if example and example.get('target_vsync') is not None:
                        detail+=f'　目标帧 {example["target_vsync"]}'
                        if example.get('baseline_vsync') is not None:
                            detail+=f' 对基线帧 {example["baseline_vsync"]}'
                        if example.get('target_cpu'):
                            if example.get('frame_scope'):
                                detail+=f'（{example["frame_scope"]}）'
                            detail+=f'　主线程 CPU 基线 {example["baseline_cpu"]}，目标 {example["target_cpu"]}'
                        detail+='　'+example['difference']
                elif fact.get('source') in ('focus_distribution','supply_breakdown'):
                    point=fact['caliber']
                    value=fact['observation']
                    if examples:=(fact.get('profile') or {}).get('examples'):
                        detail='限频样例　'+'、'.join(f"VSync {ex['vsync']}（{'/'.join(ex['origins'])}，"
                            f"估算 {ex['estimated_ns']/1e6:.3f} ms）" for ex in examples)
                elif fact['kind']=='measurement' and fact.get('scope')=='comparable_stage' and 'stage_index' in fact:
                    point=f"执行 {fact['execution']} 阶段 {fact['stage_index']} · {fact['caliber']}"
                    value=f"基线 {fact['baseline']}，目标 {fact['target']}，差值 {fact['difference']}"
                elif fact['kind']=='saved_frame_observation':
                    point=('目标' if fact['side']=='target' else '基线')+f' VSync {fact["vsync_id"]}'
                    if 'exclusive_cpu' in fact:
                        point+=' · '+fact['function']
                        value='窗口独占 CPU　'+fact['exclusive_cpu']
                    else:
                        value='单侧现场'
                        detail='；'.join((f.get('function') or f['root_cause'])+' '+f['recorded_impact']
                                        for f in fact['findings'] if f.get('recorded_impact') and (f.get('function') or f.get('root_cause')))
                elif fact['kind']=='root' and fact.get('saved_wait',{}).get('wait_ns') is not None:
                    wait=fact['saved_wait']
                    point=f'目标 VSync {fact["target_vsync"]} · '+wait['blocker']
                    value=f'实测等待　{wait["wait_ns"]/1e6:.3f} ms'
                elif fact['kind']=='root' and fact.get('recorded_impact') and fact.get('vsync') is not None:
                    point=('目标' if fact['side']=='target' else '基线')+f' VSync {fact["vsync"]} · '+fact['root_cause']
                    value='记录影响　'+fact['recorded_impact']
                elif fact['kind']=='preanalysis_root' and fact.get('target',{}).get('recorded_impact'):
                    point=fact['name']+' · 原始根因命中帧累计'
                    value='　'.join(f'{title} {side["affected"]} {side["recorded_impact"]}' for key,title in
                                   [('target','目标'),('baseline','基线')] if (side:=fact.get(key)) and side.get('recorded_impact'))
                else:
                    continue
                linked.add(index)
                evidence.append(f'<div class="issue-sample"><a href="#" data-version-operation-row="{index}">'
                                f'{escape(label)}</a><span>{escape(point)}</span><b>{escape(value)}</b>'+
                                (f'<small>{escape(detail.strip())}</small>' if detail else '')+'</div>')
            other=''
            if independent:
                frames={(i,frame) for i,frame,_ in independent}
                exceeded={(i,frame) for (i,frame,_),s in independent.items()
                          if s['status']=='observed' and s.get('headline')}
                label=f'查看 {len(frames)} 帧与基线样本峰值的对照'
                if exceeded:
                    label=f'{len(exceeded)} 帧超过各自基线样本峰值 · 查看 {len(frames)} 帧详情'
                elif len(independent)==1:
                    label=escape(next(iter(independent.values()))['observation'].split('。')[0])
                other=f'<details class="independent-evidence"><summary>{label}</summary>'
                for (index,_,observation),sample in independent.items():
                    where='同执行区间' if sample['scope']=='anchors' else '同操作'
                    other+=(f'<p>{operation_link(index,boxed_style=False)} · {where} {escape(str(sample["execution"]))}'
                            f'　{escape(observation)}</p>')
                other+='</details>'
            detail = ('<details><summary>查看量测与操作小结</summary>'+scope+''.join(evidence) if evidence or scope
                      else '<details><summary>查看相关操作</summary>')
        from .version_summary import _operation_link
        links = '、'.join(_operation_link(rows[index],index) if label=='未提供操作' else
                         f'<a href="#" data-version-operation-row="{index}">{escape(label)}</a>'
                         for label,index in operations.items() if index not in linked)
        if item.get('priority'):
            witness=next(((facts[r]['operation'],sample) for r in item['refs']
                          for sample in facts[r].get('pair_examples',())),None)
            paired=''
            if witness and str(witness[1]['target_vsync']) not in item['text']:
                label,sample=witness
                index=operations[label]
                paired='<p>'+escape(names.get(index,label)+'，'+sample['observation'].replace('排他 CPU 时间','负载'))+'</p>'
            if counts and (bound[0].get('kind')=='preanalysis_root' and '，目标 ' in item['title']
                           or bound[0].get('source')=='supply_breakdown'):
                from .attribution_review import change_title
                from .summary_statistics import version_pair_totals
                root=next((f for f in bound if f.get('kind')=='preanalysis_root'),bound[0])
                change=change_title(root,version_pair_totals(bound),counts,sources)
                if change:
                    item.update(title=change,impact_scope='',new_issue=False)
            title_html=linked_text(item['title'],item['refs'])
            if item.get('new_issue'):
                title_html='<em class="op-new-issue">新增</em>'+title_html.removeprefix('新增').removesuffix('增加')
            heading = (f'<b>{item["priority"]}</b><strong>{title_html}{escape(item.get("impact_scope",""))}</strong>'
                       f'{chips}<span>{coverage}</span>')
            header = (f'<details class="version-operation-list"><summary>{heading}</summary>{table}{note}</details>'
                      if table else f'<div>{heading}</div>{note}')
            # The grade and its justification remain in the review receipt.
            # A supplementary example belongs with the measurements, not above the explanation.
            more = f'{detail}{paired}{links}</details>' if evidence or scope or links or paired else ''
            text=comparison_wording(item,facts)
            title=item['title']
            for index in operations.values():
                name=names.get(index)
                if not name or not text.startswith(name+'，'):
                    continue
                short=name.removesuffix('_DH').partition('_')[2]
                if len(operations)==1:
                    text=text.removeprefix(name+'，')
                elif short and aliases.get(short)=={index}:
                    text=short+text[len(name):]
                break
            if '仅计正差' in title:
                text=re.sub(r'；\d+\s*(?:帧|组样本)仅(?:累计正差|计正差累计)\s*\+?([\d.]+)\s*ms(?=。|$)',
                            lambda m:'' if m[1]+' ms' in title else m[0],text)
            if '帧均负载' in title and len(operations)==1 and any(
                    f.get('pair_summary',{}).get('pairs')==1 for f in bound):
                text=re.sub(r'（\+([\d.]+) ms）',lambda m:'' if '增加 '+m[1]+' ms' in title else m[0],text)
                text=re.sub(r'，目标调用 (\d+) 次',lambda m:'' if '帧均调用次数增加 '+m[1]+' 次' in title else m[0],text)
            if '基线未确认同一依赖' in title:
                text=re.sub(r'，主线程等待 [^，]+ ([\d.]+) ms，',lambda m:'，' if '目标等待 '+m[1]+' ms' in title else m[0],text)
                text=text.replace('，基线未确认同一依赖。','。').replace('；基线未确认同一依赖。','。')
            limit=item['limit']
            if counts and all(base==0 for _,base in counts.values()):
                limit=re.sub(r'基线\s*0\s*帧可能为缺测[；。]?', '', limit)
            if limit and limit.rstrip('。') in title+'。'+text:
                limit=''
            if '基线未确认同一依赖' in title:
                limit=limit.removeprefix('基线未确认同一依赖，不能报增量；')
            paragraphs=''.join('<p>'+linked_text(line,item['refs'])+'</p>' for line in dict.fromkeys(text.splitlines())
                               if line.strip() and line.rstrip('。')!=title.rstrip('。'))
            output=supplementary if item.get('finding_id') in folded else items
            impact=f'<p data-operation-impact><strong>{escape(item["impact_comparison"])}</strong></p>' if item.get('impact_comparison') else ''
            output.append(f'<li class="version-issue">{header}{impact}{paragraphs}'+
                         (f'<p class="issue-limit">{linked_text(limit,item["refs"])}</p>' if limit else '')+
                         f'{other}{thread_detail}{more}{group_evidence}</li>')
        else:
            items.append('<li>'+linked_text(item['text'],item['refs'])+('  '+links if links else '')+group_evidence+'</li>')
    boxed.clear()
    body = '<section lang="zh-CN"><p>'+linked_text(ir['overview']['text'],ir['overview'].get('refs',()))+'</p>'
    if items:
        body += '<ol>'+''.join(items)+'</ol>'
    if supplementary:
        body += (f'<details class="version-deferred"><summary>其他局部变化（{len(supplementary)}）</summary>'
                 '<ol>'+''.join(supplementary)+'</ol></details>')
    if audit:
        reasons = {d['decision_key']:d['reason'] for d in audit['dispositions'] if d['decision']=='deferred'}
        pending = set(audit['unresolved'])
        leads = []
        for finding in ir['operation_findings']:
            key = finding['decision_key']
            if key not in reasons and key not in pending:
                continue
            index = indices[finding['operation_id']]
            row = rows[index]
            label = row.get('test_scene_name') or row['atom_scene_operation']
            reason = reasons.get(key,'未完成复核')
            leads.append(f'<li><a href="#" data-version-operation-row="{index}">{escape(label)}</a>'
                         f' · {escape(reason)}</li>')
        if leads:
            body += (f'<details class="version-deferred"><summary>未单列的操作发现与待核实线索（{len(leads)}）</summary>'
                     '<ul>'+''.join(leads)+'</ul></details>')
    return body+'</section>'


async def request_version_findings(settings, facts, prior, check, catalog=None):
    from .summary_agent import request_report_json

    group_by_scope = {}
    for ref, fact in facts.items():
        if fact['kind']=='operation_measurement':
            key=(fact['mechanism'],fact['caliber'],fact['scope'],
                 'faster' if fact['difference'].startswith('-') else 'slower')
            group_by_scope.setdefault(key,{}).setdefault(fact['operation'],[]).append(ref)
            continue
        if (fact['kind'] != 'measurement' or not fact.get('metric') or not fact.get('caliber')
                or not fact.get('difference') or fact.get('baseline_coverage') not in ('complete','measured','measured_zero')
                or fact.get('target_coverage') != 'complete' or fact.get('scope') not in (
                'paired_frame', 'comparable_stage', 'same_execution_operation')):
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
    prompt = """你是版本分析 Agent。对照调查计划和已读 facts，自主修正归并、取舍和版本优先级。
每条归纳一个独立问题。首句给出对版本最重要的判断，不罗列操作或复述输入。
以 prior 中各操作小结的 findings 为线索。按版本排序规则重新定 P1/P2/P3。
review_required 表示操作小结的部分数值未通过核验，只保留线索和引用。调阅相应原始量测再独立判断，不沿用未经核实的差值。
不继承局部评级，不以出现次数或原始总耗时单独排名。给出每项排序理由、代表量值、例外及尚未核实的部分。
按 catalog.execution_account 的同次操作统计差值，应用行为变化不扣帧。不能将执行或采集差异当作劣化。局部问题不强行归为共性。
execution_reviews 中 excluded 的本次执行不支持双侧归因。不要把应用事件、帧量、耗时差异当作测试差异。
原始丢帧计数照常保留。启动类型、帧行为差异和证据不足均不能单独判为测试失败。
drawing_observation 中的行为边界相对各自操作起点。对齐只表示共同事件，不能据此推定帧对、阻塞或性能劣化。
按 operation_id 对照 comparable_operations 的净增分布和 catalog.operations。页面会展示净变化及主要贡献用例，
总述只定性说明最值得调查的变化和跨用例判断。数值留在对应问题的正文，总述不重复帧数或耗时。
操作净增与问题归因分开。净增为零的用例只能佐证共性或反例。execution_duration_delta 是测试条件限制。
按阶段与机制归纳。相同帧内的阶段耗时、CPU 工作可能重叠。线程执行与等待分开，禁止合成一个原因。
有 cpu_delta_floor 或 evidence_detail 时，用同一阶段主线程实测量说明变慢在哪里，不能以整次操作 CPU 代替。
callback_elapsed 仅指进入绘帧回调之前的配对耗时差，包含运行等多种状态，不能称为等待或调度延迟。
回调前与帧内阶段不能相加，example 仅是一个配对示例。只看正差的累计不能称为全部样本净增。
saved_measurement 是旧版量测账本的线索，操作原文只作背景。禁止把引用范围扩大到全部净增。
用简短可辨的场景名。每个时长写明场景、数值与 ms 单位，不能仅写“分别多”后跟一串裸数字。
标题写具体问题、涉及帧数和影响时长。报告按操作展示原名，合并同类帧数和同口径配对差。配对数不能代替双侧问题帧数，代表帧不能代替合计。正文代表帧先写所属场景。
函数负载及调用次数一律用 frame_mean 中的帧均变化，代表帧只写该帧实际值。正文、理由、限制都不复述累计负载或总调用次数。
只有双方数据支持时才能说新增或变慢，差值原样保留正负号。卓易通宿主与客体证据分开，不能跨平台代证。
交稿前逐项反查：跨用例同向只说明重复出现。两种现象来自不同区间、不同帧或不同统计口径时，
分别给证据，不能写成前者导致后者。除非同一帧同一时间段有直接因果证据，标题与正文都只写观察到的变化。
操作级 CPU 累计与阶段墙钟差不能互相解释。只在部分用例出现的证据，要点明用例。不能把原始净增帧数分摊到问题。
用自然中文写具体变化，例如“主线程测量耗时增加”，不用“执行增重”“量级居首”等笼统措辞。
排序理由和限制只写定性说明。每项正文只挑一至两个代表量值，约八十字，引用可覆盖更多用例。
所引量测会按用例自动列成明细表，不能在正文逐条重抄。若问题太复杂，取最重要的一条证据说明。
正文只补标题没有的机制、对象或一个关键场景。不要复述标题中的帧数、差值、调用次数或操作列表。
排序理由只用于审计，不能把独有证据或限制写在那里。limit 只补充会改变判断的反例或缺口，没有就留空。
同一问题的反向样本写入 limit，不单列为另一条。每项最多引用五条最有说服力的证据。
标题优先写明同口径增量、影响帧数和具体对象。不同用例不能混加。不要在总述重复对账帧数，不展示内部字段名或 F 编号。
每条 finding 的 refs 已换成本轮 facts 编号，引用原始事实，保留操作小结中的原因、反例和未确认项。
跨操作优先归纳有同口径证据的共同问题，不逐条复述。overview 只作背景。legacy_excerpt 是旧稿中经独立佐证的局部判断。
只有操作结论缺失或证据不足时才以独立事实补充。不得把目标侧观察、独立样本累计差或参考窗口升格为版本根因。
只引用 facts 中已调阅的 F 编号。多操作总述要引用至少两个操作，有多个用例时覆盖不同用例。
总述按所引问题概括共同点或差别，不能把不同机制写成共因，证据不足时不凑引用。最终只交 JSON
{"overview":"一句版本判断，约60字，不写具体数值","overview_refs":["F1"],"items":[{"priority":"P1","title":"具体问题",
"text":"核心观察和一至两个场景的代表数据，最多110字","reason":"为何优先，约30字","limit":"反例或限制，约40字，可空",
"claim":"measurement","refs":["F1","F4"]}]}。items 按优先级降序，同一问题只出现一次。
claim 由首证据决定，measurement 对应 measurement 或 operation_measurement，mechanism 对应 root、preanalysis_root 或 paired_lock。
operation_measurement 是该操作已存的差异发现。affected 是涉及样本，不能当作额外丢帧。
observed_frame_series 的独立观测窗口不保证一一对应，不可通过其他阶段的帧号对应推算该点位的配对差。
同点位主线程 CPU 只用 frame-cpu-unique-point 的直接配对量测。若引用代表帧，按 example 同时给出
baseline_cpu、target_cpu 和各自单位。example.difference 是该帧差值，外层 difference 是样本累计差。
example.frame_scope 只确认该代表帧对的丢帧状态，不外推至整组。缺少状态时不可借其他阶段推断。
phase_elapsed 是变慢样本的累计差，同时交代反向样本。不同阶段、CPU、墙钟和等待不可相加。
先概括已核实的主要变化，按实测影响排序，优先解释劣化，再说明有证据的改善。保存事实缺少差异时只写局部慢点和局限。
无可归因差异时，首句指出具体操作中已观察到的主要慢点，量值放在问题正文。不能只写调查数量或证据不足。
preanalysis_root 的两侧记录时长是独立样本累计值，列出各自涉及帧数，不能当成配对耗时差。
saved_frame_observation 的 exclusive_cpu 是对应侧 VSync 调查窗口内该函数独占 CPU，只作同名慢点的实例，放在支撑引用中。
含 findings 的 saved_frame_observation 是单侧同帧现场，各项 recorded_impact 按各自口径展示，不能当作独占 CPU 或相加。
saved_wait.wait_ns 是依赖链实测等待（纳秒），与供给损失估算分开。只有明确配对且作用线程一致的函数量测才可作帧对对照。
保留操作、关键点位、双侧已核实的量值与范围。引用参考帧只能描述样本，缺测按零计不能当作实测。
不把样本内的观察扩展成整个版本的根因，不累加重叠耗时、估算收益或未去重的影响帧数。
整体操作用时、帧长和丢帧计数差不能单独成条。"""
    if (catalog or {}).get('single_version'):
        prompt = """你负责单版本瓶颈分析。没有基线，不能推断新增、改善、劣化或优化收益。
先回答最值得排查的具体工作或等待，再给出代表量测、影响范围、限制。优先核实 focus_questions。
按 prior 的发现追查 facts，review_required 只作线索，不沿用未核实的断言。没有共性就说具体场景。
只能引用本轮调阅的 F 编号。多操作总述引用不同操作，有多个用例时覆盖不同用例。只有一个操作时不推断共性。
preanalysis_root.target.affected 是涉及帧数，recorded_impact 是该项记录值，注明统计口径。
区分累计与单帧，重叠耗时和帧数不相加。不要将耗时当作可节省时间。卓易通宿主与客体各自核对。
返回 JSON {"overview":"一句最重要的判断，不列数字","overview_refs":["F1"],"items":[{"priority":"P1",
"title":"具体瓶颈","text":"场景和一至两个代表量值，含 ms 单位","reason":"排序理由","limit":"限制或反例",
"claim":"mechanism","refs":["F1"]}]}。按 P1 到 P3 排序，每条最多五个引用。
首证据 root 或 preanalysis_root 对应 mechanism，measurement 对应 measurement。
不要展示内部字段名。标题、理由和限制不列数值。overview 最多 145 字，单项 text 最多 190 字，标点、空格和英文字符均计入。
正文尽量控制在 90 字内，同类问题只写一个代表场景的量测，其余操作概括共同点或差异，明细由报告按引用展示。"""
    elif len({fact['operation'] for fact in facts.values()}) == 1:
        prompt += '本次只有一个操作有证据，直接解释该操作，不能推断跨操作共性。'
    else:
        prompt += ('shared_measurements 只表示同指标、同口径、同方向的共同量测。解释可核实的共同变化时，'
                   '逐操作引用相应事实。只有同一机制得到各操作证据支持才可归为共同原因。'
            '若方向相反、作用对象不同或无共性，分别陈述，不强行合并。'
            '一条问题集中在一个阶段和机制，同口径的跨用例证据放在同一条并引用各自的编号。'
            '不要在回调前问题中混入布局到绘制的耗时。丢帧净增为零的用例同样要引用作对照。')
    from .attribution_review import IMPACT_PRIORITY
    prompt += '\n'+IMPACT_PRIORITY+'同一优先级可有多条，不设条数配额。只合并同口径的同一机制，证据不足的发现保留具体疑点和缺口。'
    def validate(answer):
        run = answer.get('_version_run')
        if not run:
            return _validate(answer, facts, version=True)
        inspected = {ref for batch in run['evidence_reads'] for ref in batch}
        issues = answer.get('items')
        if not isinstance(issues,list) or not issues:
            raise ValueError('版本总结缺少问题')
        for issue in issues:
            if (not isinstance(issue,dict) or issue.get('priority') not in ('P1','P2','P3') or
                    not all(isinstance(issue.get(k),str) and issue[k].strip() for k in ('title','reason','text'))
                    or not isinstance(issue.get('limit',''),str)):
                raise ValueError('每项必须提供版本优先级、标题、说明和排序依据')
        if [i['priority'] for i in issues]!=sorted(i['priority'] for i in issues):
            raise ValueError('按版本优先级从高到低交稿')
        normalized = dict(overview=answer.get('overview'),overview_refs=answer.get('overview_refs'),
                          items=[dict(text=i['text'],title=i['title'],claim=i.get('claim'),refs=i.get('refs'),
                                      supporting_text=' '.join((i['title'],i['reason'],i.get('limit',''))))
                                 for i in issues])
        result = _validate(normalized,{r:facts[r] for r in inspected},version=True,
                           operation_context=(catalog or {}).get('operations'))
        covered={ref for item in result['items'] for ref in item['refs']}
        required=set((catalog or {}).get('supply_refs',())) & inspected
        if required and not required.issubset(covered):
            raise ValueError('将已读供给量测放入对应的有优先级正文，保留反例并引用 '+','.join(sorted(required)))
        if audit:=run.get('audit'):
            # A merge cannot point at an issue whose citations failed validation.
            valid=[]
            for decision in audit['dispositions']:
                if decision.get('issue') and not result['items'][decision['issue']-1]['refs']:
                    audit['unresolved'].append(decision['decision_key'])
                else:
                    valid.append(decision)
            audit['dispositions']=valid
            edits=audit.get('field_review',{})
            rejected = [key for key in edits.get('requested',[]) if key not in edits['applied']
                        and key not in edits.get('excluded_fields',())]
            if excluded:=audit.get('excluded_issues'):
                result['validation_warning']=' | '.join(filter(None,[result.get('validation_warning'),
                    f'{len(excluded)} version findings excluded for unsupported quantities']))
            if rejected:
                result['evidence_error'] = result['validation_warning'] = ' | '.join(filter(None, [
                    result.get('validation_warning'), 'version evidence review unresolved: '+', '.join(rejected)]))
            if pending:=audit['unresolved']:
                result['validation_warning']=' | '.join(filter(None,[result.get('validation_warning'),
                    f'version audit has {len(pending)} unresolved operation findings']))
        for finding,issue in zip(result['items'],issues):
            finding.update(priority=issue['priority'],title=issue['title'],reason=issue['reason'],limit=issue.get('limit',''))
        return dict(result,version_agent=run)

    if not (catalog or {}).get('single_version') and any(op.get('focus_questions') for op in (catalog or {}).get('operations',{}).values()):
        prompt+='\n优先回答 catalog.operations 中的 focus_questions。保留改善、劣化和例外，分清实测指标、生效机制和体验。缺少双侧证据时明确未知。'
        if any(f.get('source')=='focus_distribution' for f in facts.values()):
            prompt+='\n'+_FOCUS_WRITING
    if (catalog or {}).get('coverage',{}).get('problem_directory_id'):
        prompt+='\n配对贡献中的 function_group_ids 仅标识该目标帧上函数一致的原生组。按相同 ID 核对跨操作复现，仍须分别举证，不能据此判定共同根因或版本收益。'
        if catalog.get('problem_statistics'):
            prompt+=' problem_statistics 是分区内各组的分侧覆盖和有量测帧的影响 P95，仅作调查背景，不是逐帧对应关系、发生率、优化收益或可直接引用的配对证据。'
    return await request_report_json(settings, prompt,
        dict(schema=EVIDENCE_SCHEMA, scope='version', facts=facts,
             shared_measurements=shared_measurements, prior=prior,catalog=catalog or {}),
        check, max_tokens=OPERATION_OUTPUT_TOKENS, max_tokens_after_truncation=OPERATION_REPAIR_OUTPUT_TOKENS,
        temperature=0, repair_validation=True,validate=validate)
