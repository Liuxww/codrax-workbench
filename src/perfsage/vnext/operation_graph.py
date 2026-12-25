"""Plan and check evidence before composing one operation summary."""
import json
import re
from typing import TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from openai import BadRequestError, LengthFinishReasonError
from .summary_llm import _json, fit_operation_input
from .operation_domains import attribution, owner_evidence, source_candidates
from .attribution_review import (COMPARISON_PRIORITY, FRAME_PRIORITY, IMPACT_PRIORITY,
                                 impact_headlines, is_new_issue, issue_impact_order, load_change)
from pydantic import ValidationError


class Investigation(TypedDict, total=False):
    remaining: int
    calls: list
    receipts: list
    plan: list
    execution_assessment: str | None
    audit: bool
    rechecking: bool
    focus: list
    patterns: list
    selection: dict
    result: dict
    done: bool


def conflicting_overview(text, frames):
    return any(str(frame.get('target')) in sentence and
               frame['status']=='unmatched'
               for sentence in re.split('[。！？]', text)
               if re.search('可信对照|可信配对|确认劣化|确认新增', sentence)
               for frame in frames)



SCAN_RULE = """
五类问题共用新增判断。operation_issue_scan 的 verdict=new 表示同操作基线有效覆盖且无同类问题，按独立对照
判定目标新增，basis=distribution。即使未配对、对应时段缺采或不清楚原因也保留该结论。不能说新增了相同数量的丢帧。
present 表示基线也有，unknown 不能判零。对照仅限相同线程角色、点位及指标。供给的 Runnable 不代表限频，线程 I/O 不能代证某个文件。
锁按同一 lock_group 归并。target_jank 为同线程已核对的锁等待影响帧，observed_jank 仅为出现过竞争，不可替代。
锁阻塞须有实际锁等待点位或锁竞争记录。只有 Sleep 依赖、唤醒线程、锁标签或空的锁查询时，按 Sleep 阻塞讲等待与对端。
有锁等待点位但只有唤醒关系，仍可说明锁竞争，不得确认持锁者。
其他类需结合原始量测判断影响。同帧不同问题不得共用新增结论，只有原因不明才深入查窗口。"""

QUALITY = SCAN_RULE + """
按实际问题归并、按帧内实际影响评级，新增丢帧优先于同帧数耗时增加，不强制五类都有。以下口径在调查、遗漏检查和成文均适用。
负载：比较相同线程角色的函数自身负载（排他 Running），写出增量落点，有依据再讲下层哪些调用次数和负载增加，不能用墙钟代替。
供给：用 read_saved_frame_details 核对不同丢帧的同口径估算与 paired_baseline。配对差与缺配对的单侧损失分段归为同一问题。
区分帧内阶段和跨帧范围，比较实际选核、频点、next_info 允许核及抢占证据；区分限频、提频慢、绑核与竞争，不能凭低频推因。
Sleep：写原始等待点、等谁、阻塞方当时慢在哪及同口径等待差，整帧状态差不能代替具体等待。
锁：与 Sleep 分开，合并同类锁，说明锁名、申请点、持锁方与持锁现场及等待差。唤醒或关联不等于持锁。
同帧不同线程、不同等待区间不能串成同一阻塞链。按来源、等待方、对端 TID、点位及等待区间核对。
只有锁记录或已核实的命名空间映射支持持锁归属；wakeup_edge 只说明唤醒。优先级变化或 sched_pi_setprio
不能确定捐赠方。只比较覆盖完整且工作相当的 Running、Runnable 和频点，区分排队、负载与下游阻塞，重叠不累加。
有截止时间和关键路径证据才判断等待增量是否足以跨过截止时间。没有时只说已量测差异和未解释部分。
I/O：按文件和读写类型合并，写线程、点位、文件路径（缺失查 dev/ino）、次数及等待差，未记录就说明。线程等待与文件采集分开。
同帧不同机制独立判断，同一笔只写一次。匹配帧、其他独立基线样本、单侧观察分清。缺对照仅写目标现场，改善或持平不列。
只补查影响判断的缺口，不能因优先级低漏掉有独立量测、能解释差异的问题。"""

PATTERNS = """先比较双侧业务行为，再选代表帧。只看操作级变化，不写小结。
series 的 load 只量函数自身 CPU 负载。等待只读 waits 的等待时长，阻塞方函数负载仅解释对端的工作。
没有等待量测只能描述点位出现，不能用函数负载估算等待。profile 的单位时间负载仅反映已观测区间。
对比行为是否出现、工作量、发生范围、负载集中在哪些丢帧，区分动作本身与其内部工作。双侧累计差要考虑样本量和覆盖差，不能冒充配对差。
对照不同点位的丢帧集合，找重叠与例外，不把共现当因果。按解释价值选出需要核查的业务差异，
为每个差异选最能区分解释的代表帧和待核查问题，不逐帧列举。缺采、未记录不能当零。
仅返回 JSON {"patterns":[{"change":"简明的业务变化和跨帧规律","refs":["双侧编号"],"examples":[目标帧号],"question":"待解释的慢点"}]}。"""

PLAN = """自主选择操作级业务行为、跨帧规律与对照，先取证，不写报告。批量核对业务动作本身（例如滚动）和具体工作；
若有六步技能，按当前工作选用，可跳过、交叉、回看，不逐步打卡。执行核对看窗口与缺采，行为看原始里程碑与进度，
匹配看可信度与替代样本，工作和依赖看关键路径与去重，资源看同阶段的实际记录，归纳按新增丢帧的实际影响排序。
需要原文时可返回 {"read_skill":[3,4]}，可同时 read_refs。无需为阅读而单独调用分析工具。
优先批量用 compare_frame_series 对照操作动作本身和内部工作点位。已有 patterns 时围绕其中的问题选代表帧，
只补查能区分解释的证据，可修正原判断。不要把全量已保存帧翻页读一遍，不为每个帧寻找一个问题。
history 中已查的结果按 index 回读，不重复调用。已有证据足够就停止，必要时继续调查，不为凑类别查单帧。查同进度可用已匹配帧，缺采只作现场。
第一批用 scan_operation_issues 一次查各类问题，传主线程关键原始点位和等待点（最多8个），锁会自动分组。
随附 resource_overview 按各自区间归一到每秒。仅当资源差异能解释主要问题时，按需用 compare_resource_series
看峰值分布、inspect_resource_window 看对应切片。saved_anchors_only 仅为各侧观测背景，不能当整操作或配对差。
busy_pct_series 按时间分组，仅含完整切片，跨组重叠丢帧不能累加。相同序号不可对齐，字段缺失并非零。
资源共现、频率均值和后台进程占用不能直接归因，须有关键线程证据。没有新增解释就略过。
按轻扫中仍需解释的主要等待的 observation_id 查 inspect_frame_window，核对同类问题对端在等待期间的共同瓶颈。
若整帧未配对、基线无丢帧或已有样本覆盖不足，可按 comparable_stages 提供的 execution_id 与 stage_index
调用 compare_frame_series 双侧找相同行为，再用代表和反例的 observation_id 补查。局部样本只支持局部对照，
不代表严格帧对、整操作覆盖或锁身份相同。没有可靠阶段或未覆盖的窗口不算零，不按序号配对。
inspect_frame_window 支持 system_cpu、frequency_thermal、storage_io、memory、ipc、lock。
锁等待对端或供给差异未明时查 lock。只追能改变操作级判断的窗口，已有证据充分就停止。
说基线未核实前先查已保存的同操作明细和双侧轻扫。正常配对帧可能不在轻扫页，用 inspect_frame_window 的 paired_baseline
核对双方同一线程角色、同口径的状态差。线程角色和状态定义一致而无文件、调用栈时只写状态差。不可用主线程点位零次代替锁、内核事件或其他线程证据。
源码入口不能判责。结合调用栈、回调边界、子调用与各自负载，缺失时保留待确认。父区间排他负载可能包含未打点的回调。
scan_difference_scope 限于丢帧和临界样本，compare_frame_series 可含正常帧；只在同一线程和完整可测范围内解释零次。
需要重看索引中的原量测可返回 {"read_refs":["F1"]}。"""

FINDINGS = """调查结束只交结构化发现 JSON，格式
{"items":[{"finding":"简短的业务现象、可验证差异和归因边界","basis":"distribution","examples":[整数目标丢帧号],"refs":["证据编号"]}]}。
basis 只能为 paired（可信帧对）、distribution（观测分布）、target_only（仅目标现场）。保留关键行为点位、配对和阻塞方的引用。
发现的单位是操作中的问题，不是帧。先按业务行为、共同慢点或依赖机制跨帧归并，再选例帧。
同类同因跨帧只交一条，不能把每帧的预分析标签各列一条。同帧不同机制有独立解释价值才分别保留。
独立量测能定位主要耗时或解释业务差异才纳入，不因只有一帧或缺配对而排除。单纯状态不单列。不要输出标题、优先级或总述。"""

SYNTHESIS = """现在决定操作小结应讲哪些问题。先从 patterns 和双侧序列确定业务变化、工作量差异与跨帧规律。
先比较操作内同名行为的累计负载与丢帧交集，不能因父级调用次数相同、缺少子方法栈或仅一对可信帧而漏掉整组差异。
最后逐一复核 measured 中独立量测的阻塞链与函数负载，有独立解释价值的保留。缺可信配对不影响单侧现场。
同一帧中的供给估算、负载和等待机制分开。严格区分自身负载与唤醒链贡献，不能用前者替代后者。
windows 内仅两侧各自 complete=true 或 covered_ns 等于各自 window_ns 时比较同口径状态时长。完整窗口记录的 0 可用，缺字段不算 0。
已有双侧状态差时用 paired 引用双方编号，不能因缺具体文件或调用栈而遗漏状态差。线程状态不能代替具体机制的耗时。
结合 nested 中子调用及其负载变化判断耗时位置。子调用负载独立于父点位排他负载，不能拿它分摊父项或推断未采集的方法栈。
候选调查只提供证据，不是一项对应一个标题。对每项问：去掉帧号后，读者能否知道目标相对基线有什么不同？
同一业务变化下的负载、分布与代表帧连成一条。不同机制不合计，代表帧上的独立等待可作为补充证据，不能说由该业务引起。
先明确最能解释丢帧分布的业务主线，再独立审视每种机制。用 measured 中的独立量测核对候选遗漏，
特别注意同一帧中不同机制、不同线程角色与跨帧重复的瓶颈。每条问题须能回答目标额外做了什么、哪种等待变长，
或什么有量测的障碍占据了关键路径。缺少基线记录时只描述现场，不用缺采本身作为问题名。
单侧观察数量由证据决定，可为零或多条。相同机制与业务场景跨帧归并，不相关的问题不能仅因同属单侧而合并。
不按帧拆分，不用状态汇总或单一根因标签代替机制。能够用独立样本比较的先给双侧累计差，不因缺配对而丢弃。
保留独立可量化差异，区分可信配对、两侧独立样本累计差和单侧现象。只返回以下结构的 JSON：
{"contrasts":[{"difference":"目标相对基线多做了什么，或哪项负载、等待增加","finding":"代表帧如何解释上述差异",
"primary_refs":["标题直接描述的工作所对应的目标侧序列编号，不含背景或共现点位"],
"basis":"distribution或paired","examples":[],"refs":[]}],"observations":[{"finding":"具体问题、量测、覆盖及边界","examples":[],"refs":[]}]}。
只有具备明确双侧比较或可验证的业务行为分布变化，才能进入 contrasts。相同的预分析根因标签不构成规律。
先核对所有与主要行为相关的双侧序列，比较调用次数、各自样本范围与累计负载。明确写出差值。
refs 包含所用双侧序列与代表帧证据。不要把同帧出现解释成新增丢帧归因。
最终取舍：只收录目标更差或目标独有且有解释力的工作，基线更耗时、持平、已排除的一律丢弃，哪怕有候选。
同一候选有改善也有新增工作时仅保留后者。主体行为与伴随动作区分，primary_refs 仅列标题直接描述的点位。
无序列对照时 primary_refs 为空数组。分布变化要按两侧实际观测范围比较，工作量受样本规模影响须写清。"""

GROUP = """确定正文的问题层次，不写正文。按实际问题归并 observations。同类、同一业务区间反复出现的相关等待
可用同一个标题概括，保留各自机制、持锁边界与时长，不相加。不同类型的阻塞、独立的负载与供给问题不能因同帧合并。
单侧观察有几种独立问题就保留几种。不同帧号不是拆分依据。能用双侧同点位比较的补上独立样本范围和累计负载差，
即使单个代表帧没有配对也可作观测分布对比。只描述目标额外工作，不外推。只返回 JSON
{"groups":[{"members":[从0起的观察序号],"topic":"该组的共同问题和范围","basis":"paired或distribution或target_only","comparison":"双侧同口径增加才填明确差值，否则留空"}]}。
已有可信配对差必须保留 paired，只有独立样本累计比较才写 distribution。缺文件或函数不妨碍比较线程状态。
每个序号必须且只能出现一次。不要用帧号作序号。"""

HEADINGS = """标题概括归并后的业务问题和实际涉及的丢帧数。即使只有一帧也用问题作主语。
每条标题用“增加、变多、延长、新增”等词写变化，不能只写静态根因名或正号。注明该问题本身的毫秒差和去重影响帧数。
new_points 表示独立基线无同类问题，标题写“相比基线新增”及影响丢帧数，有同口径新增时长时一并写明，不得写成新增丢帧。
先写通俗的业务行为，紧跟全角括号内的 Trace 原始点位，格式为 业务语义（原始点位）。多个动作逐一对应。
按 functions、sites、等待点、正文核对原名，不能改写、翻译或猜测点位。线程状态统计或估算没有具体函数时注明统计依据或“未记录点位”。
不把线程名、计量字段冒充函数。只写目标涉及的丢帧数，程序另行绑定基线侧帧数。
标题用一句短语说清“什么工作或等待，比基线多多少，涉及几个丢帧”。不写帧号、线程编号、原始调用栈或分析过程。
负载与调用次数只用实测帧均差。独立样本各自除以完整观测帧数后相减。其他量测标明范围，不把累计差写成每帧差。
分布中基线完整可测且为零时，增量等于目标累计量；多点位可分别写增量，不能叠加嵌套耗时。
缺时长差可用可验证的次数差或帧数差。只有目标侧现场时标题明确标注“仅目标侧”或“缺基线对照”，
用目标等待时长、影响范围或估算值说明量级，不得写成增量。标题末尾写“涉及 X 个丢帧”。
影响范围按证据中的目标丢帧交集去重，不能用例帧数量推算。"""


CORE_SELECTION = """你负责在成文前决定哪些差异值得读者优先处理。覆盖复核确保没有漏查；小结只写能改变操作劣化判断的问题。
先概括本次操作最值得优先处理的业务变化，再核对有力的配对增量、反复的阻塞和孤立严重等待是否独立改变排查方向。
同一批丢帧反复出现的多种锁等待要作为一个跨帧现象横向衡量，保留各锁的独立量测，缺采时不外推同期差值。
同帧的另一独立增量不能仅因只有一个可信正常基线对照而降级。核心项 business 要写能直接嵌入总述的简短中文问题名，
含动作和慢因，不带帧号、优先级或数字，不可只写“负载”“阻塞”。
先读 frame_evidence 找同一执行内的聚集、反复和反例，再看各项。按共同业务解释不同机制，保留各自证据和标题。
实测问题和点位出现分开看。共现不代表因果，基线正常不表示该点位有配对量测。等待一律以 waits 为准，
判断理由中只引用等待时长和明确标为阻塞方的负载，不得用点位 CPU 负载否定等待。
profile 对照样本规模、每次和单位时间负载、重帧反例。scale_sensitive 标注观测更久且每次和单位时间负载均未上升的点位。
只有这类点位时，须有独立的局部帧内量测才能列为核心，说明优化哪种局部工作，不能凭总量提升优先级。
局部重帧仅证明该处工作集中。样本不等长、基线也有重帧时不可断言整体变慢。
先把全部候选放在一起做三个判断，再给每组定级。
1. 是否同一业务行为，能否一起解释？优化方向相同、覆盖重叠的同一业务工作优先合并，分别保留各点位量测。
相同 load_group 只表示双侧统计口径兼容，允许 merge，不代表业务相同。其他候选若仅重复已有结论，不另列核心。
2. 去掉这一组，其他核心合起来会少解释哪些丢帧，或失去哪种独立机制？子集不能冒充额外覆盖。
共同帧对照 load_samples 中各点位的实际负载与等待增量。样本缺失不代表零，点位出现不能证明导致丢帧。
帧集合相同也可保留独立机制，须说明慢在哪里、为何改变优化方向。不得把同帧负载和阻塞并成一个原因。
3. 与最有竞争力的另一组相比，为什么值得优先处理或同列？比较正常基线对照帧上的实测差、重复性、影响范围及证据边界。
不能把同丢帧的峰值套到正常对照帧，也不能仅凭累计量大或点位数多挤掉更有解释力的问题。
先回答目标相对基线哪里变慢，哪项同口径增量影响最大，涉及哪些目标丢帧、其中哪些有正常基线对照。
逐项反问：删掉它会不会改变核心结论、解释的帧或下一步优化方向？不会则归入 evidence，说明原因。
优先可信配对目标丢帧而基线正常且存在实测增量，或多帧反复出现、基线有效覆盖未见的新增工作或等待。
只在双方同丢帧里出现的微小差异、累计量随样本数增加、孤立单侧现象、与已有问题重复的单帧例子通常只作依据。
同帧不同机制有独立解释价值时可分别保留。帧号交集不证明归因，不累加。供给估算不可叠加到实测差。
资源趋势用来检验多个慢帧是否有共同背景。缺采不判零，忙碌率共现不能单独作为根因。
paired_normal 为涉及正常基线的可信对照数，paired_jank 为同丢，without_control 为弱匹配或未配对。
没有整帧对照仍可用同一操作有效的独立对照。只有目标侧证据时，须能实质解释操作异常且明确归因限制才能入选。
优先级按实际丢帧影响决定，允许同级，不设数量、类别和等级配额。没有可支撑的核心问题允许全部归入 evidence。
对每个问题判断具体应优先改变什么。仅证明某个指标增加、没有改变优先优化方向的证据、量小或只作背景的现象一律归入 evidence。
相同一批帧上的多个差异，只有分别改变排查方向且具备实质量测时才分别入选。没有文件不等于没有 I/O 等待证据。
按各自的 comparison_frames 判断基线是否丢帧。不得用一帧的对应关系描述另一帧。
最终分三层。core 只回答本操作主要劣化在哪里。要有操作级主线或明确改变丢帧结果的有力独立对照。
support 保留有用的次要证据，包括同帧叠加的独立等待、局部峰值、估算、同一批帧上不同锁的现场。不同排查方向本身不足以进入正文。
如果删掉后仅少了一个例子、一条线索或局部解释，用 support。没有增量、重复或不可靠的内容用 evidence，不发布。
跨帧负载按实际执行范围、发生帧数、总次数、每次成本与丢帧交集判断，明确是覆盖面变大、帧内重复还是少数重帧集中。
有已核实的主线程配对 I/O 增量至少作为 support 保留，缺文件只限制文件归因。次要问题也按影响评级，角色和优先级分开决定。
cross_frame_load 表示同点位有多个丢帧内的负载证据、累计负载和涉及丢帧数均增加。至少保留为 support，交代独立样本边界。
有对端函数佐证的新增等待保留为支撑，等待点自身 CPU 负载再小也不能用来否定等待。support 须用 P1、P2 或 P3，evidence 代表完全不发布。
仅返回 candidates 全部编号各一次的 JSON 对象，各键对应 {"decision":"P1 或 P2 或 P3 或 evidence","role":"core 或 support","reason":"取舍和相对优先级的具体依据"}。
合并成员改填 {"decision":"merge","into":"主项编号","reason":"共同业务和合并依据"}，主项须直接保留，按整组评级。
每个 core 另填 business（归并后的业务行为）和 mechanism（独立量测、机制和优化价值的简短说明）。
同帧上的不同机制可以合并说明，覆盖由程序按观测去重，不输出 extra_frames，不宣称独占解释。还有其他未合并的候选时，
core 必填 against（最值得比较的另一候选编号字符串，可选未入选项），在 reason 中明确比较。"""


def _wait_metrics(facts):
    rows={}
    for ref,f in facts.items():
        w=f.get('saved_wait') or {}
        if w.get('wait_ns') is None:
            continue
        rows[ref]=dict(目标帧=f.get('target_vsync'),等待点=w.get('site'),等待方线程号=w.get('waiting_tid'),
                       等待时长=f"{w['wait_ns']/1e6:.3f} ms",阻塞方线程=w.get('blocker'),
                       阻塞方线程号=w.get('blocker_tid'),阻塞方函数=w.get('function'),
                       阻塞方函数负载=f"{w['function_ns']/1e6:.3f} ms" if w.get('function_ns') is not None else None)
        if w.get('baseline_wait_ns') is not None:
            rows[ref]['基线等待时长']=f"{w['baseline_wait_ns']/1e6:.3f} ms"
            rows[ref]['等待差']=f"{(w['wait_ns']-w['baseline_wait_ns'])/1e6:.3f} ms"
    return rows


def _wait_conflict(text, waits):
    """Check wait-only claims against typed quantities, including rounded displays."""
    from .operation_summary import _QUANTITY, _matches_quantity, _quantities
    durations=_quantities(' '.join(w[k] for w in waits.values() for k in ('等待时长','基线等待时长','等待差') if k in w))
    peer=_quantities(' '.join(w['阻塞方函数负载'] or '' for w in waits.values()))
    for clause in re.split('[。，；！？]',text):
        allowed=durations
        if ('负载' in clause or 'Running' in clause or '对端' in clause
                or any(w['阻塞方函数'] and w['阻塞方函数'] in clause for w in waits.values())):
            allowed=durations|peer
        if any(unit!='帧' and not _matches_quantity(n,unit,allowed) for n,unit in _QUANTITY.findall(clause)):
            return True
    return False


def _ground_patterns(patterns, series, waits):
    """Do not propagate a first-pass CPU sample as a wait into discovery and ranking."""
    if not waits:
        return patterns
    grounded=[]
    for pattern in patterns:
        refs=pattern.get('refs',[])
        matching={r:w for r,w in waits.items() if r in refs or any(
            f['function']==w['等待点'] and f.get('side')=='target' and w['目标帧'] in f.get('jank_vsyncs',[])
            and f.get('thread_id')==w['等待方线程号'] for ref in refs if (f:=series.get(ref)))}
        if matching and _wait_conflict(pattern['change']+'。'+pattern.get('question',''),matching):
            pattern=dict(pattern,refs=list(dict.fromkeys([*refs,*matching])),
                         change='按等待方的实际等待量测核对，点位自身负载不能代替等待。',waits=matching,
                         question='这些等待是否反复出现，对端在等待期间做了什么，有无同口径基线？')
        grounded.append(pattern)
    return grounded


def _load_profile(f):
    """Display the denominators of one measured series for comparison, never extrapolate a subset."""
    profile={k:f[k] for k in ('selected','complete','observed','calls','interval_ms','vsync_filter') if k in f}
    if not f.get('load') or f.get('selected') in (None,'0 帧') or f['selected']!=f.get('complete'):
        return profile
    total=float(f['load'].split()[0])
    if f['calls']:
        profile['per_call_ms']=round(total/f['calls'],3)
    if f.get('interval_ms') and not f.get('vsync_filter'):
        profile['load_ms_per_s']=round(total*1000/f['interval_ms'],3)
    peak=next((s for s in f.get('examples',[]) if s['saved_jank'] and s.get('load')),None)
    if peak:
        profile['heavy_jank']={k:peak[k] for k in ('vsync','calls','load')}
    return profile


def _longer_sample_without_higher_cost(target, baseline):
    return (all('load_ms_per_s' in x and 'per_call_ms' in x for x in (target,baseline))
            and target['interval_ms']>baseline['interval_ms']
            and target['load_ms_per_s']<=baseline['load_ms_per_s']
            and target['per_call_ms']<=baseline['per_call_ms'])


def _frame_evidence(plan, facts, frames, operation):
    """Join only measured findings to the operation clock. Keep occurrences in the series scope."""
    from collections import Counter
    counts=Counter(f['target'] for f in frames if 'target' in f)
    events={e['ref']:(i,e) for i,run in enumerate(operation.get('runs',[])) for e in run['events']}
    by_frame={}
    for i,item in enumerate(plan):
        hits=set(item.get('measured_frames',[])) if item.get('load_deltas') else set()
        hits.update(x['target'] for x in item.get('thread_io_pairs') or [])
        for r in item.get('refs',[]):
            f=facts[r]
            if (f.get('saved_wait') or {}).get('wait_ns') and f.get('side')!='baseline':
                hits.add(f.get('target_vsync'))
            if (f.get('saved_sleep_dependency') or {}).get('observed_wait_ns') and f.get('side')=='target':
                hits.add(f.get('vsync'))
            if (f.get('scope')=='operation_issue_scan' and f['category']==item.get('category')
                    and not item.get('thread_io_pairs')):
                hits.update(x['vsync'] for x in f['examples'] if x.get('linked') and x['vsync'] in f['target_jank'])
            if item.get('category')=='锁阻塞':
                hits.update(s['vsync'] for s in f.get('saved_lock_samples',[]) if s.get('sites'))
                if f.get('family')=='lock' and f.get('side')=='target' and f.get('detail',{}).get('lock_group'):
                    hits.add(f['vsync'])
        for v in hits:
            if counts[v]==1:
                by_frame.setdefault(v,[]).append(str(i))
    result=[]
    for frame in frames:
        v=frame.get('target')
        if v not in by_frame:
            continue
        reason=frame.get('reason','')
        status=('基线未覆盖' if '未覆盖' in reason else
                '未匹配' if not frame.get('baseline') or frame['status']=='unmatched' else
                '双方同丢' if frame['status']=='jank' else '基线正常')
        entry=dict(target=v,control=status,issues=by_frame[v])
        if event:=events.get(frame.get('observation_id')):
            run,e=event
            entry.update(run=run,offset_ms=e['offset_ms'])
            if e.get('stage'):
                entry['stage']=e['stage']
        result.append(entry)
    return result


def _lock_repeats(plan, frame_evidence):
    """Keep the intersection of measured lock sites on one run and stage, independent of owner identity."""
    groups={}
    for frame in frame_evidence:
        if 'run' not in frame:
            continue
        for key in frame['issues']:
            if plan[int(key)].get('category')=='锁阻塞':
                groups.setdefault((frame['run'],frame.get('stage')),{}).setdefault(key,[]).append(frame)
    repeats=[]
    for (run,stage),locks in groups.items():
        same_frames={}
        for key,rows in locks.items():
            if len(rows)>1:
                same_frames.setdefault(tuple(r['target'] for r in rows),[]).append(int(key))
        for targets,issues in same_frames.items():
            if len(issues)<2:
                continue
            rows=locks[str(issues[0])]
            offsets=[r['offset_ms'] for r in rows]
            repeats.append(dict(run=run,stage=stage,issues=issues,targets=list(targets),
                                span_ms=round(max(offsets)-min(offsets),3),
                                uncovered=all(r['control']=='基线未覆盖' for r in rows)))
    return repeats


def _core_candidates(plan, facts, controls):
    candidates={}
    groups={}
    waits=_wait_metrics(facts)
    for i,finding in enumerate(plan):
        detail=dict(title=finding.get('difference',''),text=finding.get('finding',''))
        scope=finding.get('headline_scope') or {}
        comparison={v:('无可信对照' if v not in controls or not controls[v].get('baseline') or
                    controls[v]['status']=='unmatched'
                    else '双方同丢' if controls[v]['status']=='jank' else '基线正常')
                    for v in scope.get('vsyncs',finding.get('examples',[]))}
        row=dict(_priority_evidence(detail,finding,controls),
                 category=finding.get('category'),scope=scope,comparison_frames=comparison,
                 paired_io=finding.get('thread_io_pairs'),load_deltas=finding.get('load_deltas'),
                 cross_frame_load=finding.get('cross_frame_load'))
        candidates[str(i)]=row
        if details:={r:waits[r] for r in finding.get('refs',[]) if r in waits}:
            row['waits']=details
        if finding.get('category')=='Sleep 阻塞':
            dependencies=[]
            for ref in finding.get('refs',[]):
                fact=facts[ref]
                dep=fact.get('saved_sleep_dependency') or {}
                if dep.get('observed_wait_ns') and fact.get('side')=='target':
                    dependencies.append(dict(目标帧=fact['vsync'],等待方=dep.get('waiting_thread_id'),
                        关联线程=dep.get('blocker_name'),线程号=dep.get('blocker_tid'),片段数=dep.get('segments'),
                        实测等待=f"{dep['observed_wait_ns']/1e6:.3f} ms",关联贡献=fact.get('recorded_impact')))
            if dependencies:
                row['sleep_dependencies']=dependencies
        if not finding.get('load_deltas') or finding.get('category')!='负载':
            continue
        profile={}
        for ref in finding['load_refs']:
            f=facts[ref]
            profile.setdefault(f['function'],{})[f['side']]=_load_profile(f)
        row['profile']=profile
        row['scale_sensitive']=[point for point,sides in profile.items() if 'baseline' in sides
                                and _longer_sample_without_higher_cost(sides['target'],sides['baseline'])]
        row['measured_frames']=finding.get('measured_frames',[])
        row['load_samples']={facts[r]['function']:{s['vsync']:dict(calls=s['calls'],load=s['load'])
            for s in facts[r].get('examples',[]) if s['saved_jank'] and s.get('load')}
            for r in finding['primary_refs']}
        if (scope.get('baseline_count') is None or finding['basis']!='distribution'
                or any(facts[r].get('vsync_filter') for r in finding['load_refs'])):
            continue
        # A group denotes compatible sample populations, not a business classification.
        populations=frozenset(tuple(facts[r].get(k) for k in
            ('side','platform','source_id','execution','thread_id','selected','interval_ms'))
            for r in finding['load_refs'])
        if len(populations)==2 and all(None not in p for p in populations):
            row['load_group']=groups.setdefault(populations,len(groups))
    return candidates


def _core_plan(plan, decisions, candidates, facts):
    """Apply the Agent's grouping and check coverage against the other selected groups."""
    if set(decisions)!={str(i) for i in range(len(plan))}:
        raise ValueError('核心问题筛选未覆盖全部候选编号')
    groups={}
    for i,finding in enumerate(plan):
        row=decisions[str(i)]
        if (not isinstance(row,dict) or row.get('decision') not in ('P1','P2','P3','evidence','merge')
                or not isinstance(row.get('reason'),str) or not row['reason'].strip()):
            raise ValueError(f'候选 {i} 缺少有效的取舍或依据')
        candidate=candidates.get(str(i),{})
        if waits:=candidate.get('waits'):
            if _wait_conflict(row['reason']+' '+str(row.get('mechanism','')),waits):
                raise ValueError(f'候选 {i} 的评级混用了量测。请按 waits 的等待时长和阻塞方函数负载重新评估，不引用其他耗时')
        if row['decision']=='merge':
            parent=str(row.get('into'))
            group=candidates[str(i)].get('load_group')
            if group is None or parent not in candidates or candidates[parent].get('load_group')!=group:
                raise ValueError(f'候选 {i} 只能合并到同一 load_group 的主项')
            groups.setdefault(parent,[]).append(str(i))
    separate={k for k,row in decisions.items() if row['decision']!='merge'}
    if any(k not in separate or decisions[k]['decision']=='evidence' for k in groups):
        raise ValueError('合并须直接指向保留的主项，不能链式合并或丢弃整组')
    selected=[]
    cores={}
    for i,original in enumerate(plan):
        key=str(i)
        row=decisions[key]
        if key not in separate:
            continue
        if row['decision']=='evidence':
            if original.get('thread_io_pairs') and original['basis']=='paired':
                raise ValueError(f'候选 {i} 有配对主线程等待增量，须保留为支撑证据或核心问题')
            continue
        finding=dict(original,priority=row['decision'])
        sensitive=[point for k in [key,*groups.get(key,[])] for point in candidates.get(k,{}).get('scale_sensitive',[])]
        if sensitive:
            finding['scale_sensitive']=sensitive
        if key in groups:
            parts=[original,*(plan[int(k)] for k in groups[key])]
            for field in ('anchors','refs','primary_refs','load_refs','examples','new_points','measured_frames'):
                values=list(dict.fromkeys(v for part in parts for v in part.get(field,[])))
                if values:
                    finding[field]=values
            for field in ('finding','difference'):
                finding[field]='。'.join(part[field].rstrip('。') for part in parts if part.get(field))
            if 'load_deltas' in original:
                finding['load_deltas']={k:v for part in parts for k,v in part['load_deltas'].items()}
                finding['headline_scope']=_series_scope(finding,facts)
                finding.pop('cross_frame_load',None)
        if row.get('role')=='support':
            finding['supporting']=True
        elif row.get('role')=='core':
            if sensitive and set(sensitive)==set(finding['load_deltas']) and not finding.get('measured_frames'):
                raise ValueError(f'候选 {key} 只有不同观测范围的累计差，缺少局部帧内负载依据，不能作为核心问题')
            if not isinstance(row.get('business'),str) or not row['business'].strip():
                raise ValueError(f'核心候选 {i} 缺少归并后的业务行为 business')
            if len(separate)>1 and str(row.get('against')) not in separate-{key}:
                raise ValueError(f'核心候选 {i} 须用 against 指明另一候选并比较优先级')
            finding['business']=row['business']
            cores[key]=finding
        else:
            raise ValueError(f'候选 {i} 未区分核心问题与其他问题')
        selected.append(finding)
    for key,finding in cores.items():
        row=decisions[key]
        if extra:=row.get('extra_frames'):
            # Examples can disprove exclusivity, but cannot establish full coverage.
            frames=(finding.get('headline_scope') or {}).get('vsyncs',[])
            if finding.get('load_deltas'):
                frames=set(frames).intersection(finding.get('measured_frames',[]))
            shared={v for other,item in cores.items() if other!=key
                    for v in (item.get('headline_scope') or {}).get('vsyncs',item.get('examples',[]))}
            if (not isinstance(extra,list) or not all(isinstance(v,int) and v in frames for v in extra)
                    or not shared.isdisjoint(extra)):
                raise ValueError(f'核心候选 {key} 的 extra_frames 无帧内量测或与其他核心重叠，须核对独立机制')
        elif not isinstance(row.get('mechanism'),str) or not row['mechanism'].strip():
            raise ValueError(f'核心候选 {key} 需说明额外覆盖 extra_frames 或独立机制 mechanism')
    return sorted(selected,key=lambda x:x['priority'])


def _supporting_distributions(review, published):
    """Keep independently confirmed measurements visible without promoting them to a regression."""
    rows=[]
    for ref,item in review.items():
        if ref in published or len(set(item.get('confirmed_load_frames',{}).values()))<2:
            continue
        series=item['series']
        target=series[ref]
        baseline=next(f for f in series.values() if f['side']=='baseline')
        if not all(f.get('observed') and f.get('calls') and f.get('jank_vsyncs_complete') for f in (target,baseline)):
            continue
        if len(target['jank_vsyncs'])<=len(baseline['jank_vsyncs']):
            continue
        rows.append(dict(point=target['function'],delta_ms=item['delta_ms'],target=target,baseline=baseline))
    return rows


def _heading_issue(title, basis, scope):
    if re.search(r'\d{6,}|(?:tid|线程)\s*\d',title,re.I):
        return '不要写帧号或线程编号'
    counts = re.findall(r'(\d+)\s*(?:个)?(?:目标侧?|共同)?丢帧',title)
    if not counts or scope and str(scope['count']) not in counts:
        return '写明这个问题涉及的目标丢帧数'
    if basis=='target_only':
        if re.search(r'新增|劣化|导致|帧对|比基线|较基线|增加|多\s*\d|\+\s*\d',title):
            return '单侧量测不能断言劣化'
        if not re.search(r'仅目标|单侧|缺.*对照|无.*对照|基线未覆盖|缺采',title):
            return '注明仅目标侧'
    elif basis=='new':
        if '新增' not in title or '新增丢帧' in title or re.search('仅目标|缺.*对照|配对基线',title):
            return '标题写相比基线新增该问题，区分涉及帧数与净增丢帧'
    elif basis in ('paired','distribution'):
        if basis=='distribution' and '基线' in title and re.search(r'帧均负载(?:持平|(?:增加|减少)\s*\d+(?:\.\d+)?\s*ms)',title):
            return None
        if not ('基线' in title and re.search(r'多|增加|新增|高出|延长|加重|上升',title)
                and re.search(r'\d\s*(?:ms|毫秒|次|秒|%)',title,re.I)):
            return '写明相比基线的量化增量，涉及帧数不是增量'
        if basis=='distribution' and '累计' not in title:
            return '标明累计差'
    return None


def _series_scope(item, facts):
    if item.get('basis')!='distribution':
        return None
    series = {r:facts[r] for r in item['refs'] if r in facts and facts[r].get('scope')=='observed_frame_series'}
    primary = [series[r] for r in item.get('primary_refs',[]) if r in series and series[r]['side']=='target']
    if not primary:
        primary = [f for f in series.values() if f['side']=='target']
        if len({f['function'] for f in primary})!=1:
            return None
    names = list(dict.fromkeys(f['function'] for f in primary))
    def count_side(rows):
        if {f['function'] for f in rows}!=set(names) or not all(
                f.get('jank_vsyncs_complete') and f.get('selected')==f.get('complete')
                and f.get('selected') not in (None,'0 帧') for f in rows):
            return None
        return len({(f.get('source_id'),f.get('execution'),v) for f in rows for v in f['jank_vsyncs']})
    count = count_side(primary)
    if count is None:
        return None
    samples = (facts[r] for r in item['load_refs']) if 'load_refs' in item else facts.values()
    baseline = [f for f in samples if f.get('scope')=='observed_frame_series'
                and f['side']=='baseline' and f['function'] in names
                and f.get('platform') in {p.get('platform') for p in primary}]
    scope = dict(functions=names,count=count,vsyncs=sorted({v for f in primary for v in f['jank_vsyncs']}))
    if {f.get('platform') for f in baseline}=={f.get('platform') for f in primary}:
        scope['baseline_count'] = count_side(baseline)
    return scope

OVERVIEW = """顶部总述用两三句串起操作级主线。先写目标、基线和净增丢帧数，概括最有解释力的业务变化和影响范围。
要覆盖每个核心问题。把重复工作和独立等待放在相应情境中，说明哪个有正常基线帧对照，哪个只能确定目标现场。
不把缺乏配对写成没有问题，不强行建立因果，不用“其余净增尚未解释”替代具体的捕获边界。
结合 frame_evidence 先讲可信正常基线对照中的差异，再讲同次执行反复出现的异常，区分未匹配、缺采和同丢。未匹配目标帧的单帧根因按新增劣化计，保留未匹配依据。
同一问题的点位覆盖与有直接量测的帧分开，缺采时保留目标现场，不将净增逐帧分摊。没有截止时间证据不声称足以造成丢帧。
不展开配对抵扣算式，不逐条罗列问题。帧号、线程、函数和原始点位、调用次数、耗时、内部字段及单帧因果链只放详情。"""

WRITE = OVERVIEW + HEADINGS + """
每项先写操作中的变化及跨帧分布，再选代表帧说明时间花在哪里。不要逐个帧号开段。只写 plan 中归并后的问题。
标题有 headline_scope 时必须涵盖其中全部工作且帧数用其 count，不能把并集写成其中一部分的数量。
凡目标持平、更快、被排除的内容，标题与正文都删除，即使在候选中。每个问题只举一个最有解释力的代表帧，
其余帧说共性，不要逐帧报数。相同工作双侧累计有增加时写出负载差。正文避免内部分组名称。
以 difference 为主句，finding 只是佐证。累计负载的对照写明各侧样本范围与累计差。正文先讲跨帧共性再举例，
不列帧状态清单、不讲改善或排除项。先讲双侧业务主线，独立机制按重要性排序，单侧观察分清现场与边界，不做劣化判断。
每个选中的问题均应写到，不因为同帧或缺基线而忽略独立证据。用通俗业务名称，紧跟原始点位，使用“负载”表述排他运行时间。
涉及具体等待时必须带出 saved_wait 中的阻塞方、函数与函数负载。不要在报告里写出字段名。
同一项中的背景点位与主要工作分别说清丢帧交集，不能用全部点位并集替代其中某个工作的覆盖。标题简短，不写校验说明。
根据已复核的发现一次写成操作小结。以下要求用于问题详情。面向性能工程师，用自然中文连接业务行为、跨帧分布、与具体丢帧同帧的关键负载或等待。
每项按影响决定优先级，标题突出实际涉及的丢帧数，不能用总出现帧数、样本数或代表帧数替代。同一业务多个点位可分列各自丢帧数，
不可直接相加。非丢帧不写入标题。全部出现帧数可留在详情。基线完整可测、同线程零次就说“基线无此行为”，不列扫描分母和命中过程。
缺采只写“基线未覆盖，无法比较”，不得将未采集解释为零，不把共现当成丢帧原因。滚动等行为给出原始点位及其与丢帧的实际交集。
正文每项约 100 至 160 字，精选能解释差异的量测和例帧。描述负载只用自身运行时间。具体等待用 specific_waits，写明等待对象及对端工作，
低分配对只作参考。关联和唤醒不证明持锁，不能把不同机制合计为锁等待。去掉已排除的次要内容，不写调试或查证过程。
仅返回 JSON {"overview":"总述","overview_refs":["编号"],"items":[{"index":从0起的发现序号,"priority":"P1或P2或P3","title":"标题","text":"正文"}]}。
按优先级排序。index 始终使用原发现的 index，禁止按成文顺序重新编号。同一发现不要拆为多条。
引用沿用发现，不能新增未经核对的点位或数值。"""


def _index(facts):
    return {ref: {k:f[k] for k in ('kind','name','side','function','metric','root_cause','site','family',
            'vsync','vsync_id','target_vsync','baseline_vsync','scope','observed','jank_vsyncs','jank_vsyncs_complete','load',
            'complete','selected','calls','io_wait_ns','blocked_ns','running_ns','runnable_ns','durations',
            'stage_index','observation_id','thread_id','wait_site','holder_site','verdict','point','target_jank','category') if k in f}
            for ref,f in facts.items()}


CHART_COPY = """
最后逐项写图旁解读。标题和图已展示双侧总量、差值、总次数、丢帧数、阻塞双方及耗时。直接从图上看不到的机制说起。
每项只写一到两句，尽量在80字内。禁止复读标题、图表、领域和“仅目标侧”标签。图旁不写任何毫秒数或双侧总次数。
对照的键均为目标丢帧号，值是配对基线的状态。不得把基线正常写成目标正常。非锁问题不谈持锁，不重复无关的归因边界。
每项独立使用自己的量测，不得借用另一项的均值、线程或归因。不同现象用具体动作说明，避免“属多次累计负载”等分析术语。
基线完整覆盖且无调用时，不得推测漏采。概括成批执行或单次重负载的分布。双方均有调用且有跨帧分布时，
结合发生帧数差和重复调用差解释重负载是否集中，允许引用帧数和占比。不写帧号、不混入另一个点位。
若标记为累计差受范围影响，先说明观测范围不同、累计差不足以证明整体变慢，再讲有依据的局部规律。
独立样本长短不同，调用覆盖更多不等于频率变高。不要把个别帧当累计差的原因。配对负载说明时间花在哪里；子调用不包含在父点位自身负载中。
供给有对照时先说哪一分项贡献了主要增量，哪些原因只解释了一部分。另有单侧估算时再讲该帧损失构成。
限频与提频慢只解释部分频率损失，不能与频率损失并列相加。仅同帧出现时不推断先后或唤醒延迟的原因。
等待解释对端执行的是哪种工作、哪些时间仍无法归因。唤醒或关联不能确认也不能否定持锁。segments 是等待分段，不是锁竞争次数。
对照相同锁点位时先核对等待区间、线程和身份来源。未核实的不同线程调度现象不作为该锁归因。
优先级观测不能确定捐赠方。不能由单次调度事件断言主线程传递优先级。
I/O 缺明细只说定位止于哪一步。
count 缺失时只有等待总量，不能写“一次”或“多次”。不得将线程名推测为业务对象。点位同帧出现不代表各自负载有劣化。
共现不能写成造成丢帧，也不能断言没有影响。不得推测触发业务、缓存失效或代码缺陷。正文不重复“缺可信对照”等通用提示。
输出 explanations 对象，键为问题序号字符串，值为解释正文。不使用列表、内部字段名或分析过程。
"""


def _chart_copy_issue(text, row):
    if not text or re.search(r'\d\s*(?:ms|毫秒|秒)|\b(?:normal|unmatched|jank|contention_payload|wakeup_edge|owner_source)\b',text,re.I):
        return True
    if row.get('跨帧分布') and (re.search(r'(?<!\d)\d{6,}(?!\d)|基线更[重高快]',text) or
                            not re.search('帧|覆盖|集中|分散|占比|分布',text)):
        return True
    for vsync in row.get('对照',{}):
        if re.search(rf'正常帧\s*{vsync}(?!\d)|(?<!\d){vsync}\s*(?:为|是|属于)正常帧',text):
            return True
    if any(f.get('完整覆盖且无调用') for f in row['量测'].values()) and re.search('漏采|未采集|缺采',text):
        return True
    if row.get('类别')=='锁阻塞' and any(
            re.search('主线程(?:把|将)?(?:自身)?优先级(?:传递|捐赠)给|继承了主线程(?:的)?优先级',clause)
            and not re.search('不能|无法|未确认|未证明|不确定|没有证据',clause)
            for clause in re.split('[，。；]',text)):
        return True
    io=[s for f in row['量测'].values() for s in f.get('saved_io_samples',[])]
    return bool(io and all(s.get('count') is None for s in io) and
                re.search(r'(?:\d+|[一二三四五六七八九十两多几]+)\s*次(?!数)',text))


def _lock_measurement(fact):
    edge=fact['detail']
    times={k.removesuffix('_ns'):f'{v/1e6:.3f} ms' for k,v in (edge.get('peer_scheduler') or {}).items()
           if k in ('running_ns','runnable_ns','sleep_ns','blocked_ns','io_wait_ns') and v is not None}
    return dict(目标帧=fact.get('vsync'),等待线程=edge.get('waiting_thread_id'),点位=edge.get('marker'),
                对端=edge.get('thread_name'),detail={k:edge[k] for k in
                    ('thread_id','owner_source','peer_priority_observations') if k in edge},
                关系='锁点位采样时持有' if edge.get('owner_source')=='contention_payload' else '仅关联，持锁未核实',
                等待时长=f"{edge['wait_ns']/1e6:.3f} ms" if edge.get('wait_ns') is not None else None,
                对端状态时长=times)


def _chart_context(item, facts, controls):
    rows = {}
    series = {}
    profiles = {}
    series_points={facts[r]['function'] for r in item['refs'] if facts[r].get('scope')=='observed_frame_series'}
    groups={facts[r].get('root_group_ref') for r in item['refs'] if facts[r].get('root_group_ref')}
    for ref in item['refs']:
        f = facts[ref]
        if f.get('scope')=='observed_frame_series':
            row = {k:f[k] for k in ('side','function','selected','calls','jank_vsyncs')}
            profile=_load_profile(f)
            profiles.setdefault((f.get('platform'),f['function']),{})[f['side']]=profile
            if 'load_ms_per_s' in profile:
                row.update(interval_ms=profile['interval_ms'],load_ms_per_s=profile['load_ms_per_s'])
            if f['side']=='baseline' and not f['calls'] and f.get('complete')==f['selected']:
                row['完整覆盖且无调用']=True
            if f['calls'] and f.get('load'):
                row['mean_ms']=round(float(f['load'].split()[0])/f['calls'],3)
                if f.get('observed') and f.get('complete')==f['selected']:
                    row['observed']=f['observed']
                    heavy={x['vsync']:x['load_ns'] for x in f.get('examples',[]) if x['saved_jank'] and 'load_ns' in x}
                    total=float(f['load'].split()[0])
                    if heavy and total>0:
                        row['重帧样本']=dict(丢帧样本数=len(heavy),占本侧该点位累计负载百分比=round(sum(heavy.values())/1e4/total,1))
            if f['side']=='target':
                sample=next((x for x in f['examples'] if x['saved_jank']),None)
                if sample:
                    row['最重丢帧']=dict(帧号=sample['vsync'],帧内调用次数=sample['calls'],
                                      统计口径='单次负载' if sample['calls']==1 else '多次累计负载')
            series.setdefault((f.get('platform'),f['function']),{})[f['side']]=row
        else:
            row = {k:f[k] for k in ('side','vsync','target_vsync','function','saved_io_samples')
                   if k in f}
            if f.get('nested_changes') and f.get('function') not in series_points:
                row['另计的子调用']=f['nested_changes']
            if wait:=f.get('saved_wait'):
                row['等待']={k:wait.get(k) for k in ('site','blocker','function')}
                if wait.get('function_ns') and wait.get('wait_ns'):
                    row['对端函数只覆盖部分等待']=wait['function_ns']<wait['wait_ns']
            if f.get('saved_lock_samples'):
                row['锁现场']=[s for s in f['saved_lock_samples'] if s['sites']]
            if f.get('scope')=='operation_issue_scan':
                row['独立对照']=f
            if f.get('scope') in ('operation_resource_trend','resource_window'):
                row['资源背景，仅作关联']=f
            if f.get('scope')=='stage_frame_series':
                row['阶段独立样本']=f
            if f.get('kind')=='paired_lock':
                row['锁对照依据']=f
            elif f.get('family')=='lock' and f.get('detail'):
                row['锁对照依据']=_lock_measurement(f)
            if f.get('root_cause_id')=='lock_worker_runnable':
                row['同帧调度现场，须核对是否同一对端']=dict(tid=f.get('thread_id'),evidence=f.get('evidence'))
            if f.get('root_cause_id')=='cpu_supply':
                row['损失分项']=dict(re.findall(r'(频率损失|核簇供给损失|限频|提频慢|未归因)\s*([\d.]+)\s*ms',f.get('evidence','')))
                peer=f.get('matched_baseline_vsync')
                if f.get('side')=='target':
                    if peer is not None and any(facts[r].get('side')=='baseline' and facts[r].get('vsync')==peer
                            and facts[r].get('root_cause_id')=='cpu_supply' and facts[r].get('recorded_impact')
                            and f.get('observation_id') and facts[r].get('observation_id')==f['observation_id']+'/baseline'
                            for r in item['refs']):
                        row['配对基线']=peer
                    else:
                        row['仅有目标侧估算']=True
            for finding in f.get('findings',[]):
                if finding.get('root_group_ref') in groups:
                    row['现场']=dict(机制=finding['root_cause'],线程=finding.get('thread_role'),状态=finding.get('scheduler_state'))
            if dep:=f.get('saved_sleep_dependency'):
                row['dependency']={k:dep[k] for k in ('blocker_name','segments','function','mechanism') if k in dep}
            if not row.keys()-{'side','vsync','target_vsync','function'}:
                continue
        rows[ref]=row
    patterns=[]
    for (platform,point),sides in series.items():
        if 'baseline' in sides and 'target' in sides:
            t,b=sides['target'],sides['baseline']
            if not b['calls']:
                b['对照']='未观察到该行为，缺少单次耗时'
                t.pop('mean_ms',None)
            else:
                t['调用次数差']=t['calls']-b['calls']
                if 'mean_ms' in t and 'mean_ms' in b:
                    t['单次均值是否上升']=t['mean_ms']>b['mean_ms']
                if all('observed' in x for x in (t,b)):
                    diff=int(t['observed'].split()[0])-int(b['observed'].split()[0])
                    patterns.append(dict(点位=point,发生帧数差=diff,各帧首次以外调用次数差=t['调用次数差']-diff,
                                         目标重帧样本=t.get('重帧样本'),基线重帧样本=b.get('重帧样本')))
                    scales=profiles[platform,point]
                    if _longer_sample_without_higher_cost(scales['target'],scales['baseline']):
                        patterns[-1]['累计差受范围影响']=True
            del t['calls'],b['calls']
    vsyncs={v for row in rows.values() if row.get('side')=='target' for v in row.get('jank_vsyncs',[])}
    vsyncs.update(s['vsync'] for row in rows.values() for s in row.get('saved_io_samples',[]))
    return dict(类别=item.get('difference_category'),领域依据=item.get('owner_basis'),量测=rows,跨帧分布=patterns,
                对照={v:controls[v]['status'] for v in sorted(vsyncs) if v in controls})


def _reconcile_lock_sites(facts):
    """Resolve a mixed saved lock group against explicit window measurements, site by site."""
    groups={r:f for r,f in facts.items() if f.get('scope')=='operation_issue_scan'
            and f['category']=='锁阻塞' and f.get('baseline_complete') and f['verdict']=='new'}
    covered=set()
    if not groups:
        return covered
    for ref,f in facts.items():
        samples=f.get('saved_lock_samples')
        if not samples:
            continue
        resolved=[]
        for s in samples:
            if not s.get('sites'):
                resolved.append(any(b.get('side')=='target' and b.get('vsync')==s['vsync']
                    and b.get('thread_id')==s.get('thread_id') and b.get('saved_sleep_dependency')
                    and b.get('evidence')==s.get('observation') for b in facts.values()))
            for site in s.get('sites',()):
                matches=[(g,b) for g in groups.values() for b in facts.values()
                    if b.get('family')=='lock' and b.get('vsync')==s['vsync'] and b.get('side')=='target'
                    and b.get('thread_id')==s.get('thread_id') and s['vsync'] in g['observed_jank']
                    and b.get('detail',{}).get('lock_group')==[g['metric'],g['point']]
                    and site.get('kind')==g['metric'] and g['point'] in site['evidence']]
                resolved.append(len(matches)==1)
                if len(matches)==1:
                    group,window=matches[0]
                    if s['vsync'] not in group['target_jank']:
                        d=window['detail']
                        group['target_jank']=sorted([*group['target_jank'],s['vsync']])
                        group['target_count']=f"{len(group['target_jank'])} 帧"
                        group['examples'].append(dict(vsync=s['vsync'],observation_id=window['observation_id'],
                            duration=f"{d['wait_ns']/1e6:.3f} ms",linked=True,peer=d.get('thread_name'),
                            tid=d.get('thread_id'),source=d['owner_source']))
        if resolved and all(resolved):
            covered.add(ref)
    return covered


def _coverage_review(facts, pairs):
    """Independent measurements to account for after free-form discovery."""
    from .operation_summary import _difference_category

    review = {}
    covered_locks=_reconcile_lock_sites(facts)
    series = {r:f for r,f in facts.items() if f.get('scope')=='observed_frame_series'
              and f.get('load') and f.get('selected')==f.get('complete') and f.get('selected') not in (None,'0 帧')}
    waits={(f['target_vsync'],f['saved_wait']['blocker_tid']):r for r,f in facts.items()
           if f.get('target_vsync') and f.get('saved_wait',{}).get('blocker_tid') and f.get('side')!='baseline'}
    wait_sites={f['saved_wait']['site'] for f in facts.values() if (f.get('saved_wait') or {}).get('site')}
    sources={f['observation_id']:f['source_id'] for f in facts.values() if f.get('observation_id') and f.get('source_id')}
    paired_threads={(facts[t].get('observation_id'),facts[t].get('thread_id'),facts[b].get('thread_id'))
                    for t,b in pairs.items() if facts[t].get('thread_id') and facts[b].get('thread_id')}
    for ref,f in facts.items():
        if f.get('side')=='baseline' or ref in covered_locks:
            continue
        if ref in series and f.get('jank_vsyncs'):
            if f['function'] in wait_sites:
                continue
            peers=[r for r,b in series.items() if b['side']=='baseline' and b['function']==f['function']
                   and b.get('platform')==f.get('platform')]
            if len(peers)==1 and sum(t['side']=='target' and t['function']==f['function'] for t in series.values())==1:
                peer=peers[0]
                delta=float(f['load'].split()[0])-float(series[peer]['load'].split()[0])
                if delta>0:
                    corroboration={r:b['vsync'] for r,b in facts.items() if b.get('kind')=='root'
                        and b.get('side')=='target' and b.get('function')==f['function']
                        and b.get('vsync') in f['jank_vsyncs'] and b.get('thread_id')==f.get('thread_id')
                        and b.get('scheduler_state')=='running' and b.get('recorded_impact')
                        and f.get('source_id') and f.get('thread_id')
                        and (b.get('source_id') or (b.get('measurement_scope') or {}).get('source_id')
                             or sources.get(b.get('observation_id')))==f['source_id']}
                    review[ref]=dict(category='负载',delta_ms=round(delta,3),basis='distribution',
                                     series=_index({ref:f,peer:series[peer]}),support=[peer,*corroboration],
                                     confirmed_load_frames=corroboration,required=bool(corroboration))
            continue
        if f.get('scope')=='operation_issue_scan' and f['verdict']=='new':
            # A measured state inside a marker may support an independent finding, but
            # it does not by itself establish a second cause of a missed deadline.
            if not any(x.get('linked') for x in f['examples']):
                continue
            support=[r for r,b in facts.items() if b.get('side')=='target' and b.get('family')=='lock'
                     and b.get('vsync') in f['target_jank']
                     and b.get('detail',{}).get('lock_group')==[f['metric'],f['point']]]
            review[ref]=dict(category=f['category'],measurement=f,support=support,required=True)
            continue
        if f.get('kind')!='root':
            continue
        category=(_difference_category(f) or '').removesuffix('类')
        if not category:
            continue
        support=[]
        detail_pairs=[]
        dep=f.get('saved_sleep_dependency') or {}
        if (f.get('vsync'),dep.get('blocker_tid')) in waits:
            continue
        if f.get('saved_wait'):
            support=[r for r,b in facts.items() if b.get('side')=='target' and
                     waits.get((b.get('vsync'),(b.get('saved_sleep_dependency') or {}).get('blocker_tid')))==ref]
        if f.get('saved_render_samples'):
            samples=f['saved_render_samples']
            if all(x.get('baseline_ms') is not None and x['target_ms']<=x['baseline_ms'] for x in samples):
                continue
            support=[r for r,b in facts.items() if b.get('side')=='target' and f.get('root_group_ref')
                     and any(x.get('root_group_ref')==f['root_group_ref'] for x in b.get('findings',[]))]
        elif f.get('saved_io_samples'):
            ids={s.get('observation_id') for s in f['saved_io_samples'] if s.get('role')=='main'}
            support=[r for t,b in pairs.items() if facts[t].get('observation_id') in ids
                     and facts[t].get('family') in (None,'storage_io') for r in (t,b)]
            detail_pairs=[dict(target=facts[t]['vsync'],baseline=facts[b]['vsync'],
                               target_wait=facts[t]['durations']['io_wait'],baseline_wait=facts[b]['durations']['io_wait'])
                          for t,b in pairs.items() if t in support and facts[t].get('family')=='storage_io'
                          and all('io_wait' in facts[r]['durations'] for r in (t,b))]
        elif not (f.get('saved_wait',{}).get('blocker_tid') or f.get('saved_lock_samples')
                  or dep.get('observed_wait_ns')
                  or category=='供给' and f.get('recorded_impact') and f.get('scheduler_state')=='running'):
            continue
        detail={k:f[k] for k in ('root_cause','vsync','target_vsync','saved_wait','saved_render_samples',
                'saved_io_samples','saved_lock_samples','evidence') if k in f}
        if dep:
            detail['dependency']={k:dep[k] for k in ('blocker_tid','blocker_name','observed_wait_ns','function') if k in dep}
        if category=='供给' and f.get('matched_baseline_vsync') is not None:
            for r,b in facts.items():
                if (b.get('side')=='baseline' and b.get('observation_id')==f['observation_id']+'/baseline'
                    and b.get('vsync')==f['matched_baseline_vsync'] and b.get('root_cause_id')==f['root_cause_id']
                    and b.get('root_cause_scope')==f.get('root_cause_scope') and b.get('recorded_impact')
                    and (b.get('thread_role') and b['thread_role']==f.get('thread_role') or
                         (f['observation_id'],f.get('thread_id'),b.get('root_cause_thread_id')) in paired_threads)):
                    support.append(r)
                    detail['baseline']=b.get('evidence',b['recorded_impact'])
                    detail['baseline_vsync']=b['vsync']
        wait=f.get('saved_wait') or {}
        required=bool(support and wait.get('function_ns') and wait.get('wait_ns') and
                      (wait.get('baseline_wait_ns') is None or wait['wait_ns']>wait['baseline_wait_ns']))
        if detail_pairs:
            detail['thread_io_pairs']=detail_pairs
            required=any(float(x['target_wait'].split()[0])>float(x['baseline_wait'].split()[0]) for x in detail_pairs)
        if f.get('saved_render_samples') and support:
            detail['execution']=[x['saved_observation'][:165] for r in support for x in facts[r]['findings']
                                 if x.get('root_group_ref')==f['root_group_ref'] and x.get('saved_observation')]
            required=bool(detail['execution'] and any(x.get('baseline_ms') is not None and
                          x['target_ms']>x['baseline_ms'] for x in f['saved_render_samples']))
        if wait.get('site') and wait.get('wait_ns'):
            target=[s for s in series.values() if s['side']=='target' and s['function']==wait['site']
                    and s.get('thread_id')==wait.get('waiting_tid') and f.get('target_vsync') in s['jank_vsyncs']]
            if len(target)==1:
                peers={r:b for r,b in facts.items() if b.get('side')=='baseline' and b.get('scope')=='observed_frame_series'
                       and all(b.get(k)==target[0].get(k) for k in ('function','execution','platform'))}
                if peers and all(r in series and b.get('calls')==0 for r,b in peers.items()):
                    detail['new_point']=wait['site']
                    support.extend(peers)
        review[ref]=dict(category=category,measurement=detail,support=support,required=required)
    return review


COVERAGE = SCAN_RULE + """复核并重组操作级发现。draft 是前轮草案，可能漏项、混写或把独立样本错当配对。
anchors 和 excluded 只能填 review 的键。independent 中其余编号放 refs。同一行为中的次级状态不单列，不要让它替代实际负载。
有 confirmed_load_frames 的独立负载不得以其他点位或供给已覆盖为由省略。先核对每项 required，再交稿。
以 review 为准，已合并的旧锁组不必再列。new_point 表示同操作已观测基线无该等待点，写新增等待，引用 saved_wait.wait_ns，
禁止用等待点自身 CPU 负载代替等待或否定对端耗时。只有唤醒、关联或锁标签，不写成确认持锁。
已核实 new 的证据优先，按其 point 归并，和重复旧样本在同一条引用。不同锁分开，长等待引用 support 中对端调度实测。
先列出全部 required=true 的独立量测，它们有交叉印证，必须出现在 items 的 anchors，不可排除。
再处理其余编号，作为核心证据写入一个问题的 anchors，或在 excluded 中逐项说明排除依据。
先按实际业务问题归并，禁止不同大类共用一个问题。同类也要区分不同阻塞对象与业务行为。
同一业务动作下可以一起解释的多个点位共用一项，保留各自 anchors 和量测。点位名称不同不必分题。
同一帧可以有不同问题；同一阻塞链只写一次。独立量测的显著等待即使没有可信配对也保留目标现场。
有双侧累计负载增量时以其为主，不能因单个例帧未匹配或更上层点位相同退成单侧。分布差不能外推到单帧。
有 confirmed_load_frames 的增量已由同源同线程丢帧内负载量测印证，必须归入相应业务问题，不得用单次均值排除。
累计负载增量包括调用量增加，不能要求次数相等。不同业务行为分别成条，非主因的微小增量可排除。
优先保留能解释丢帧的独立变化，只有重复、持平、改善、量测定义不同或没有独立解释价值的次要项才能排除。
支持编号 support 会自动附上。其他证据用 refs 引用。草案中 review 之外的有价值发现仍可保留，anchors 可为空。
同时保留可信正常基线。同一线程角色同口径的 CPU 供给损失归为一个问题，配对差和单侧估算在详情中分段，不能相加。
配对供给的 examples 只列 measurement 有 baseline 的目标帧。跨帧供给问题保留明确增加的配对和有解释价值的单侧估算，
不能因为它们同属供给而在 excluded 中剔除其中一种。帧数不相加，单侧估算不能当增量。
refs 不能引用其他机制或其他 anchors，仅补充当前机制必要证据。不同等待对象、不同锁须分开，同锁多帧合并。
渲染配对比较 saved_render_samples 的 target_ms 与 baseline_ms，同属机制影响量；整个唤醒链贡献另计，不用于该差值。
只返回 JSON {"items":[{"anchors":["编号"],"refs":["额外证据编号"],"examples":[目标例帧号],"basis":"paired或distribution或target_only",
"finding":"简述一个问题、机制和边界","difference":"配对差或双侧累计差，单侧留空"}],"excluded":{"编号":"具体理由"}}。
不写正文、优先级或排查过程。"""


def _apply_review(answer, review, facts=None):
    used=set()
    support_category={s:x['category'] for x in review.values() for s in x['support']}
    skipped={r for r,reason in answer.get('excluded',{}).items() if reason and r in review}
    assigned={r for item in answer['items'] for r in item['anchors']} | skipped
    for item in answer['items']:
        # A model can put a merged measurement in refs rather than anchors.
        supplemental=[r for r in item['anchors'] if r not in review]
        if supplemental and (not facts or any(r not in facts for r in supplemental)):
            return '存在未知证据编号 '+str(supplemental)
        anchors=[*(r for r in item['anchors'] if r in review),
                 *(r for r in item.get('refs',[]) if r in review and r not in assigned)]
        if len(anchors)!=len(set(anchors)) or any(r not in review or r in used for r in anchors):
            return '核心编号重复或不存在，支持证据放 refs'
        used.update(anchors)
        categories={review[r]['category'] for r in anchors}
        if len(categories)>1:
            return '分开不同机制 '+str(anchors)
        if categories:
            item['category']=categories.pop()
        item['anchors']=anchors
        if item.get('category')=='供给':
            paired=[review[r]['measurement']['vsync'] for r in anchors if 'baseline' in review[r]['measurement']]
            if paired:
                item.update(examples=paired,basis='paired')
        primary=[r for r in anchors if 'series' in review[r]]
        if primary:
            if item['basis']!='distribution':
                return '双侧累计负载用 distribution '+str(primary)
            item['primary_refs']=primary
            item['measured_frames']=sorted({v for r in primary for v in review[r]['confirmed_load_frames'].values()})
            item['load_refs']=[ref for r in primary for ref in review[r]['series']]
            item['load_deltas']={review[r]['series'][r]['function']:review[r]['delta_ms'] for r in primary}
        item['refs']=list(dict.fromkeys([*anchors,*supplemental,*(r for r in item.get('refs',[]) if r not in review
                                        and (r not in support_category or support_category[r]==item.get('category'))),
                                        *(s for r in anchors for s in review[r]['support'])]))
    missing=[r for r,x in review.items() if x['required'] and r not in used]
    if missing:
        return '遗漏有独立量测与交叉印证的问题，必须纳入 anchors '+str(missing)
    if used & skipped or used | skipped != set(review):
        return '缺失或重复处理的编号 '+str(sorted((set(review) ^ (used | skipped)) | (used & skipped)))
    return None


def _series_means(series):
    means={}
    for side,row in series.items():
        n=int(row['complete'].split()[0])
        means[side]=float(row['load'].split()[0])/n,row['calls']/n
    return means


def _load_summary(finding, facts):
    lines=[]
    for point in finding['load_deltas']:
        series={facts[r]['side']:facts[r] for r in finding['load_refs']
                if facts[r].get('scope')=='observed_frame_series' and facts[r]['function']==point}
        parts=[]
        means=_series_means(series)
        if point in finding.get('scale_sensitive',[]):
            parts.append('观测范围不同，帧均差异不能说明单次负载增加')
        if series['target'].get('execution')!=series['baseline'].get('execution'):
            parts.append(f"独立样本对比（目标 {series['target']['execution']}、基线 {series['baseline']['execution']}），非配对帧差")
        for side,label in [('target','目标'),('baseline','基线')]:
            row=series[side]
            load,calls=means[side]
            parts.append(f"{label}实测 {row['complete']}，帧均负载 {load:.3f} ms，帧均调用 {calls:.3f} 次，涉及 {len(set(row['jank_vsyncs']))} 个丢帧")
        lines.append(f"{point} "+'。'.join(parts)+'。')
    return ''.join(lines)


def _merge_supply(plan, facts, controls):
    """Keep comparable estimates together without treating an unmatched estimate as a delta."""
    groups={}
    for item in list(plan):
        if item.get('category')!='供给' or any(facts.get(r,{}).get('verdict')=='new' for r in item['refs']):
            continue
        rows=[(r,facts[r]) for r in item.get('anchors',[]) if r in facts and facts[r].get('root_cause_id')=='cpu_supply']
        if not rows:
            continue
        plan.remove(item)
        for ref,f in rows:
            v=f['vsync']
            control=controls[v]
            key=(f.get('platform'),f.get('thread_role'),f.get('root_cause_scope'),f.get('measurement_basis'))
            peer=next((r for r in item['refs'] if r in facts and facts[r].get('side')=='baseline'
                       and facts[r].get('root_cause_id')=='cpu_supply'
                       and facts[r].get('observation_id')==f['observation_id']+'/baseline'
                       and control.get('baseline')==facts[r].get('vsync') and control['status']!='unmatched'),None)
            target=float(f['recorded_impact'].split()[0])
            if peer:
                base=float(facts[peer]['recorded_impact'].split()[0])
                if target<=base:
                    continue
            if key not in groups:
                groups[key]=dict(category='供给',basis='target_only',refs=[],anchors=[],examples=[],
                    supply=dict(paired=[],target_only=[]),finding='同口径 CPU 供给损失估算。配对差和单侧现场分开，不能相加。')
                plan.append(groups[key])
            group=groups[key]
            group['anchors'].append(ref)
            group['refs'].append(ref)
            sample=dict(vsync=v,target_ms=round(target,3),ref=ref)
            breakdown=re.search(r'其中频率损失[^；。]+(?:；核簇供给损失[^；。]+)?',f.get('evidence',''))
            if breakdown:
                sample['detail']=breakdown[0]
            if peer:
                group['refs'].append(peer)
                group['basis']='paired'
                sample.update(baseline_vsync=control['baseline'],baseline_ms=round(base,3),delta_ms=round(target-base,3))
                group['supply']['paired'].append(sample)
            else:
                group['supply']['target_only'].append(sample)
    for group in groups.values():
        pair=group['supply']['paired']
        group['examples']=[x['vsync'] for x in pair or group['supply']['target_only']]
        group['difference']='按 supply 中的 paired 比较损失估算；target_only 仅写目标实测窗口内的估算及原因边界。'


def _supply_copy(supply):
    paired=supply['paired']
    single=supply['target_only']
    title=f"CPU 供给损失估算（整帧统计）涉及 {len({s['vsync'] for s in paired+single})} 个目标丢帧"
    lines=[]
    if paired:
        values=[s['delta_ms'] for s in paired]
        delta=f"{min(values):.3f}" if min(values)==max(values) else f"{min(values):.3f}–{max(values):.3f}"
        title+=f"，其中 {len(paired)} 帧比配对基线多 {delta} ms"
        lines.append('配对差异　'+'。'.join(
            f"目标帧 {s['vsync']} 估算损失 {s['target_ms']:.3f} ms，配对基线帧 {s['baseline_vsync']} 为 {s['baseline_ms']:.3f} ms，多 {s['delta_ms']:.3f} ms"+('。目标侧'+s['detail'].removeprefix('其中') if s.get('detail') else '')
            for s in paired)+'。')
    if single:
        title+=f"，{'另 ' if paired else ''}{len(single)} 帧仅有目标侧估算"
        lines.append('单侧估算　'+'。'.join(f"目标帧 {s['vsync']} 估算损失 {s['target_ms']:.3f} ms"+('，'+s['detail'] if s.get('detail') else '') for s in single)
                     +'。缺少可信同口径对照，无法确定增量。')
    return title,lines


def _priority_evidence(item, finding, controls):
    scope=finding.get('headline_scope') or {}
    frames=set(scope.get('vsyncs') or finding.get('examples',[]))
    trusted={v:controls[v]['status'] for v in frames if v in controls and controls[v].get('baseline')
             and controls[v]['status']!='unmatched'}
    return dict(title=item['title'],basis=finding['basis'],text=item['text'],new_points=finding.get('new_points'),
                paired_normal=sum(s=='normal' for s in trusted.values()),
                paired_jank=sum(s=='jank' for s in trusted.values()),
                without_control=len(frames)-len(trusted),
                baseline_jank=scope.get('baseline_count'),
                independent_jank_delta=scope['count']-scope['baseline_count'] if scope.get('baseline_count') is not None else None,
                estimates=finding.get('supply'))


def _lock_sites(rows):
    sites={s['vsync'] for f in rows for s in f.get('saved_lock_samples',[]) if s.get('sites')}
    sites.update(v for f in rows if f.get('scope')=='operation_issue_scan' and f.get('category')=='锁阻塞'
                 for v in f.get('target_jank',[]))
    sites.update(f['vsync'] for f in rows if f.get('side')=='target' and f.get('family')=='lock'
                 and f.get('detail',{}).get('lock_group'))
    return sites


def _wait_category(rows):
    if _lock_sites(rows) or any(f.get('kind')=='paired_lock' or f.get('root_cause_id') in
                                 ('art_runtime_lock','java_monitor','android_monitor_wait') for f in rows):
        return '锁阻塞'
    if any((f.get('saved_sleep_dependency') or {}).get('observed_wait_ns') or f.get('saved_wait')
           or f.get('scheduler_state')=='sleep' for f in rows):
        return 'Sleep 阻塞'
    return '其他阻塞'


def _separate_waits(plan, facts):
    """Separate a dependency on another frame from measured lock sites in the same saved group."""
    for item in list(plan):
        if item.get('category')!='锁阻塞':
            continue
        rows={r:facts[r] for r in item['refs'] if r in facts}
        sites=_lock_sites(rows.values())
        if not sites:
            item['category']=_wait_category(rows.values())
            if item['category']!='锁阻塞':
                item['finding']='未确认锁关系，只描述已量测的等待与关联线程。'+item.get('finding','')
            continue
        if item.get('basis')!='target_only':
            continue
        dependencies={}
        for r,f in rows.items():
            dep=f.get('saved_sleep_dependency') or {}
            if (f.get('side')=='target' and f.get('vsync') not in sites and dep.get('blocker_tid')
                    and dep.get('observed_wait_ns')):
                dependencies.setdefault(dep['blocker_tid'],[]).append(r)
        if not dependencies:
            continue
        detached={r for refs in dependencies.values() for r in refs}
        if item.get('anchors') and set(item['anchors'])<=detached and sites.isdisjoint(item['examples']):
            # Saved groups may include unrelated lock sites from earlier frames.
            item['category']='Sleep 阻塞'
            item['refs']=[r for r in item['refs'] if not rows[r].get('saved_lock_samples')]
            continue
        item.update(refs=[r for r in item['refs'] if r not in detached],
                    anchors=[r for r in item['anchors'] if r not in detached],examples=sorted(sites),
                    finding='只归纳 examples 内有实际锁点位的同类竞争和关联线程，区分锁等待并集和影响估算。')
        for refs in dependencies.values():
            plan.append(dict(category='Sleep 阻塞',basis='target_only',anchors=refs,refs=refs,
                             examples=sorted({rows[r]['vsync'] for r in refs}),
                             finding='按阻塞对象归并。等待量取 observed_wait_ns，recorded_impact 是关联影响，'
                                     '不能相加或替代实际等待。未记录锁点位，不能由唤醒关系认定持锁。'))


def _check_finding(item, facts, controls):
    refs = item.get('refs')
    if not isinstance(refs, list) or not refs or any(not isinstance(r,str) or r not in facts for r in refs):
        return 'refs', '只引用存在且支持这条发现的编号'
    if item.get('basis')=='paired' and all(facts[r].get('scope')=='observed_frame_series' for r in refs):
        return 'basis','仅引用了独立帧序列。load 为整次执行的累计负载，使用 distribution，按执行对比，禁止把累计值归到首帧、具体帧号或同帧。'
    if item.get('basis')=='paired' and any(facts[r].get('comparison')=='independent' for r in refs) and not any(
            facts[r].get('kind')=='paired_lock' or facts[r].get('scope')=='paired_frame' or
            facts[r].get('side')=='baseline' and facts[r].get('comparison')!='independent' and
            facts[r].get('observation_id','').endswith('/baseline') for r in refs):
        return 'basis','阶段或其他帧的局部样本不能当作整帧配对，使用独立样本或单侧现场'
    if not controls:
        return None
    examples = item.get('examples')
    if isinstance(examples, list):
        examples = [int(v) if isinstance(v,str) and v.isdecimal() else v for v in examples]
        item['examples'] = examples
    if not isinstance(examples,list) or any(type(v) is not int or v not in controls for v in examples):
        return 'examples', '只列真实目标丢帧编号，分布差可以为空'
    if item.get('basis') not in ('paired','distribution','target_only'):
        return 'basis', '选 paired、distribution 或 target_only'
    if item['basis']=='paired' and (not examples or any(
            controls[v]['status']=='unmatched' or not controls[v].get('baseline') for v in examples)):
        return 'basis', '缺可信配对，收窄到有证据的观测分布或单侧现场，并修改 finding'
    return None


async def investigate(model, messages, tools, evidence, invoke, validate, check, repair_tokens=None):
    from .operation_story import GUIDANCE, SINGLE_GUIDANCE, VIEWS, story_options
    operation = evidence.get('operation')
    single = evidence.get('scope') == 'single_operation'
    facts = evidence['facts']
    initial = {r:f for r,f in facts.items() if f['kind'] not in ('preanalysis','preanalysis_root')}
    catalog = {r:f for r,f in initial.items() if f['kind']=='case_execution_coverage'}
    pre = {r:f for r,f in facts.items() if f['kind']=='preanalysis_root' and
           f.get('target',{}).get('affected')!='0 帧'}
    balance = evidence.get('frame_count_balance', {})
    frames = balance.get('target_frames', ())
    from collections import Counter
    regression = balance.get('regression_by_status')
    priority_guide = FRAME_PRIORITY if regression else COMPARISON_PRIORITY
    patterns = {r:f for r,f in initial.items() if f.get('scope')=='operation_pattern'}
    comparisons = {r:{k:v for k,v in f.items() if k!='shared_jank'} for r,f in initial.items()
                   if f.get('scope')=='issue_comparison' and f['baseline_status']!='jank'}
    if single or not validate or evidence.get('frame_followup') or any(
            q.get('id')!='goal' for q in evidence.get('focus_questions',())):
        comparisons = {}
    # The legacy tools index by VSync. A repeated number has no unique control.
    counts = Counter(f['target'] for f in frames if 'target' in f)
    controls = {f['target']:{k:v for k,v in f.items() if k not in ('groups','target','frame_attribution_difference')}
                for f in frames if 'target' in f and counts[f['target']] == 1 and not f.get('excluded')}
    from .frame_followup import TOOL_ALLOWANCE
    allowance = TOOL_ALLOWANCE + 5 * sum(f['status']=='normal' and bool(f['groups']) for f in frames)
    followup = evidence.get('frame_followup') or {}
    allowance -= followup.get('reads', 0)
    available = model.bind_tools(list(tools.values())) if tools else None
    writer = model.bind(response_format={'type':'json_object'})
    skill = getattr(messages[0], 'content', '') if messages else ''
    sections = {i: part for i, part in enumerate(
        re.split(r'(?m)(?=^## 第[一二三四五六]步)', skill.partition('本轮由你独立完成')[0])[1:], 1)}

    async def request(stage, prompt, data, runnable, *, large=False):
        if (single or comparisons) and IMPACT_PRIORITY not in prompt:
            prompt += '\n' + IMPACT_PRIORITY
        if catalog and stage=='调查与发现':
            from .operation_validity import EXECUTION_REVIEW
            data.setdefault('facts', catalog)
            if EXECUTION_REVIEW not in prompt:
                prompt += '\n' + EXECUTION_REVIEW
        turns = [SystemMessage(content='【'+stage+'】'+prompt),
                 HumanMessage(content=json.dumps(data, ensure_ascii=False, separators=(',', ':')))]
        for attempt in range(2):
            check()
            bound = runnable
            extra = dict(getattr(model,'extra_body',None) or {})
            # Keep the output budget for structured reconciliation after discovery.
            if (stage in ('双侧影响调查','双侧影响筛选','双侧影响定稿','核心劣化筛选','新增证据复核','操作差异归并','独立量测覆盖复核','问题标题修正','遗漏发现补写','标题格式局部修正','样本口径复核','点位业务名称','总述局部修正','劣化优先级复核','遗漏检查','观察按问题归并') and
                getattr(model,'model_name','').startswith('deepseek-') and 'thinking' not in extra):
                extra['thinking']={'type':'disabled'}
                bound=runnable.bind(extra_body=extra)
            if repair_tokens and (attempt or large):
                if 'max_tokens' in extra:
                    extra['max_tokens'] = repair_tokens
                bound = runnable.bind(max_tokens=repair_tokens, extra_body=extra)
            try:
                response = await invoke(bound, turns)
            except LengthFinishReasonError as error:
                if attempt:
                    raise ValueError(stage+'重试仍超出输出上限') from error
                turns[0] = SystemMessage(content='【'+stage+'重试】'+prompt+' 上次输出截断，请精简为完整 JSON。')
                continue
            if response.tool_calls:
                return {'calls':response.tool_calls}
            try:
                # LangChain's Responses API returns content blocks even for a JSON answer.
                answer = json.loads(response.text if isinstance(response.content,list) else response.content)
                if isinstance(answer,dict):
                    if stage in ('问题标题修正','标题格式局部修正') and isinstance(data,dict) and set(answer)!=set(data):
                        turns[0]=SystemMessage(content='【'+stage+'】'+prompt+
                            '上次拆分或遗漏了问题。输出对象只保留这些键 '+','.join(data))
                        continue
                    return answer
            except json.JSONDecodeError:
                pass
            turns[0] = SystemMessage(content='【'+stage+'重试】'+prompt+' 上次未返回完整 JSON，请精简输出。')
        raise ValueError(stage+'未生成完整 JSON')

    async def decide(state):
        audit = state.get('audit', False)
        receipts = state['receipts']
        if comparisons:
            if available and state['remaining'] and not state.get('audit'):
                # Investigate against the actual traces before choosing which mechanisms to report.
                guidance = """核实操作中重复出现的劣化和反例。先调查新增丢帧，双方都丢帧只作补充。
从 issues 选择需要核验的点位，按实际情况调用工具，合批调查两侧真实绘制序列、等待对象、调用次数或文件。
使用原始函数名。独立绘制序列用于验证规律，不能替代配对数据。不要输出小结，证据够了返回 {"done":true}。"""
                data = dict(issues=comparisons, counts=balance.get('text'), operation=operation,
                            lookup=evidence.get('evidence_lookup'), latest=receipts[-len(state.get('calls',())):])
                choice = await request('双侧影响调查',guidance,data,available)
                calls = choice.get('calls',[])
                if not receipts and 'scan_operation_issues' in tools and not any(
                        c['name']=='scan_operation_issues' for c in calls):
                    names = list(dict.fromkeys(f['point'] for f in comparisons.values() if f['category']=='load'))
                    calls.insert(0,dict(name='scan_operation_issues',args=dict(functions=names[:8])))
                if calls:
                    return dict(calls=calls,audit=bool(receipts))
            return dict(done=True,calls=[],plan=[])
        if single:
            can_query = bool(state['remaining'] and available is not None)
            primary_refs = [ref for ref,fact in facts.items()
                            if fact['kind']!='investigation_excerpt' and fact.get('allowed_claims')]
            data = dict(operation=operation, facts=facts, investigation=evidence.get('investigation'),
                        primary_refs=primary_refs,
                        focus_questions=evidence.get('focus_questions'), lookup=evidence.get('evidence_lookup'),
                        remaining=state['remaining'], history=[(x['tool'],x['args']) for x in receipts])
            if receipts:
                data['latest'] = receipts[-len(state['calls']):]
            prompt = skill + """
本轮只做调查和问题归并。先按当前操作的证据确定调查角度。只在证据不足时调用工具，side 只能是 target。
先看全组量测、重复性和反例，按需选择窗口。不要逐帧写清单，不将核验样本写成独立调查。
按独立瓶颈提交 {"items":[{"finding":"具体工作及影响","refs":["F1","F2"]}]}。
每项 refs 的第一项只能选 primary_refs 中的编号，优先引用 preanalysis_root。其余引用只能选 facts 中实际支持该问题的量测、样本和缺口。
仅有文字摘录不可作主证据。没有可证实的瓶颈可交空数组。"""
            if not can_query:
                prompt += '\n本轮不再调工具，用现有材料提交 JSON。'
            answer = await request('调查与发现',prompt,data,available if can_query else writer)
            if can_query and answer.get('calls'):
                return dict(calls=answer['calls'])
            plan = []
            for item in answer['items']:
                refs = list(dict.fromkeys(item['refs']))
                if not refs or refs[0] not in primary_refs or any(r not in facts for r in refs[1:]):
                    raise ValueError('单版本问题须首引本操作的结构化证据')
                plan.append(dict(finding=item['finding'], refs=refs))
            return dict(plan=plan, calls=[], done=True, execution_assessment=answer.get('execution_assessment'))
        visible = {r:f for r,f in facts.items() if r in initial or r.startswith('T') or (audit and r in pre)}
        data = dict(controls=controls, balance=balance.get('text'), remaining=state['remaining'])
        if regression:
            data['regression_by_status'] = regression
            data['operation_patterns'] = patterns
        if followup:
            data['frame_questions'] = followup['questions']
            data['frame_scope'] = ('补查问题仅为线索。frame_followup 量测只适用于目标帧对应区间，'
                                   '说明哪些假设仍待核实。唤醒关系不能证明阻塞起因。')
        if evidence.get('focus_questions'):
            data['focus_questions']=evidence['focus_questions']
        if 'patterns' in state:
            data['patterns'] = state['patterns']
        if sections:
            data['skill'] = {i:part.splitlines()[0] for i,part in sections.items()}
            data['guidance'] = [sections[i] for i in state.get('focus',[]) if i in sections]
        if not receipts and not audit and not state.get('focus'):
            data.update(lookup=evidence.get('evidence_lookup'), facts=initial, scope=evidence.get('scope'),
                        investigation=evidence.get('investigation'))
            prompt = skill + '\n本阶段只调查，以下格式取代成文要求。' + PLAN
        else:
            data.update(index=_index(visible), history=[(x['tool'],x['args']) for x in receipts],
                        focus={r:visible[r] for r in state.get('focus',[]) if r in visible})
            prompt = PLAN if state['remaining'] else (
                '工具预算已用完，本轮不再调用工具。根据已有的 patterns、latest 和 index 汇总发现。'
                '如需重读已取得的证据，可返回 {"read_refs":["F1"]} 或 {"read_skill":[3]}。'
                '证据不足时标明限制，不把独立样本当成配对，不把缺测当零。只返回 JSON。')
            if not audit:
                data['latest'] = receipts[-len(state['calls']):] if state.get('calls') else []
                data['saved_frames'] = evidence.get('evidence_lookup',{}).get('saved_frames')
            else:
                cited = {r for i in state['plan'] for r in i.get('refs',[])}
                data['plan'] = state['plan']
                data['unreviewed'] = {r:f for r,f in pre.items() if r not in cited}
                if state.get('calls'):
                    data['latest'] = receipts[-len(state['calls']):]
                if state.get('rechecking'):
                    prompt += ('\n根据刚补查的窗口复核 plan。只对证据直接推翻的发现，在 withdraw 中返回从 0 开始的下标。'
                               'items 只交更正或新增的独立发现。缺测不能推翻原结论。无变化返回 {"items":[]}。')
                else:
                    prompt += ('\n现在仅做末次遗漏检查，不要求逐项解释。只补能改变操作判断的独立问题，不补逐帧清单。'
                               '不要重写已有发现，无需补充就返回 {"items":[]}，否则 items 仅交新增的独立发现。')
        can_query = not state.get('rechecking') and state['remaining'] and available is not None
        if operation:
            data['operation']=operation if not receipts else dict(intent=operation['intent'])
            prompt+=GUIDANCE
        answer = await request('遗漏检查' if audit else '调查与发现', prompt+FINDINGS+QUALITY, data,
                               available if can_query else writer, large=bool(receipts and not can_query and not audit))
        if not receipts and can_query and 'scan_operation_issues' in tools:
            names=[f['saved_wait']['site'] for f in initial.values() if (f.get('saved_wait') or {}).get('site')]
            names.extend(n for call in answer.get('calls',()) for n in call['args'].get('functions',[]))
            calls=list(answer.get('calls',()))
            if not any(c['name']=='scan_operation_issues' for c in calls):
                calls.insert(0,dict(name='scan_operation_issues',args=dict(functions=list(dict.fromkeys(names))[:8])))
            if operation and 'inspect_frame_window' in tools:
                # A marker scan cannot establish the main thread's whole-window I/O delta.
                waits={s['observation_id']:s['thread_wait_ns'] for f in initial.values()
                       for s in f.get('saved_io_samples',[]) if s.get('role')=='main' and s.get('thread_wait_ns')
                       and s.get('observation_id')}
                requested={c['args'].get('observation_id') for c in calls
                           if c['name']=='inspect_frame_window' and c['args'].get('family')=='storage_io'}
                gaps=[f for f in frames if f.get('observation_id') in waits.keys()-requested
                      and f['status'] in ('normal','jank') and f.get('baseline')]
                if gaps:
                    key=max(gaps,key=lambda f:(f['status']=='normal',waits[f['observation_id']]))['observation_id']
                    pos=next(i for i,c in enumerate(calls) if c['name']=='scan_operation_issues')
                    calls.insert(pos+1,dict(name='inspect_frame_window',args=dict(observation_id=key,family='storage_io',offset=0)))
            return dict(calls=calls,focus=[])
        if answer.get('calls'):
            return dict(calls=answer['calls'],focus=[])
        focus = [r for r in answer.get('read_refs',[]) if r in visible]
        focus.extend(i for i in answer.get('read_skill',[]) if i in sections)
        if focus:
            return dict(calls=[],focus=focus)
        items = answer.get('items')
        if not isinstance(items,list):
            raise ValueError('调查未返回结构化发现')
        previous=state.get('plan',[])
        if state.get('rechecking') and answer.get('withdraw'):
            withdrawn=answer['withdraw']
            if not isinstance(withdrawn,list) or any(type(i) is not int or not 0<=i<len(previous) for i in withdrawn):
                raise ValueError('补查撤回的发现编号无效')
            previous=[item for i,item in enumerate(previous) if i not in withdrawn]
        plan=previous+items
        review = {} if audit else dict(execution_assessment=answer.get('execution_assessment'))
        if not audit and controls and plan and 'scan_frame_states' in tools:
            scanned={r['args']['side'] for r in receipts if r['tool']=='scan_frame_states' and 'results' in r['result']}
            if any(r['tool']=='scan_difference_scope' and not r['args'].get('functions') and
                   'sides' in r['result'] for r in receipts):
                scanned.update(('target','baseline'))
            missing=[dict(name='scan_frame_states',args=dict(side=side)) for side in ('target','baseline')
                     if side not in scanned][:state['remaining']]
            if missing:
                return dict(plan=plan,calls=missing,focus=[],audit=True,done=False,**review)
        return dict(plan=plan, calls=[], focus=[], audit=True, done=audit or not (pre or controls), **review)

    async def collect(state):
        receipts = list(state['receipts'])
        remaining = state['remaining']
        for call in state['calls'][:remaining]:
            check()
            remaining -= 1
            name, args = call['name'], call['args']
            cached = next((r for r in receipts if r['tool']==name and r['args']==args), None)
            if cached:
                receipts.append(cached)
                continue
            result = {'status': 'unknown_tool'}
            if name in tools:
                try:
                    result = await tools[name].ainvoke(args)
                except ValidationError as error:
                    result = {'status':'invalid_arguments', 'reason':str(error)}
            receipts.append(dict(tool=name, args=args, result=result))
        update = dict(receipts=receipts, remaining=remaining)
        if comparisons:
            return update
        if state.get('rechecking') and not any('window' in r['result'] for r in receipts[len(state['receipts']):]):
            return dict(update, calls=[], done=True)
        if not single and 'patterns' not in state and not state.get('audit'):
            series = {r:f for r,f in facts.items() if f.get('scope')=='observed_frame_series'}
            if series:
                resources={r:f for r,f in facts.items() if f.get('scope')=='operation_resource_trend' and not f.get('metric')}
                waits=_wait_metrics(facts)
                answer = await request('业务变化与跨帧规律',PATTERNS+(GUIDANCE if operation else '')+
                                       '结合资源分布识别持续压力和反例。不同起点的分组不能按序号配对，资源重叠只提供背景。',
                                       dict(series=series,profile={r:_load_profile(f) for r,f in series.items()},
                                            waits=waits,resources=resources,controls=controls,balance=balance.get('text'),operation=operation),
                                       writer,large=bool(operation))
                update['patterns'] = _ground_patterns(answer['patterns'],series,waits)
        return update

    async def select_core(plan, candidates, context):
        stage, prompt = '核心劣化筛选', priority_guide+CORE_SELECTION
        if regression:
            context['frame_count_balance'] = balance
            context['operation_patterns'] = patterns
        if single:
            stage, prompt = '核心瓶颈筛选', SINGLE_GUIDANCE + """
逐项权衡实际影响帧数、重复性、关键路径和耗时。保留独立问题，不按帧数简单相加，不限制条数。
返回以编号为键的 JSON 对象，每项填 decision、reason。decision 为 P1/P2/P3 时加 role=core 或 support。
core 填 business、mechanism，存在其他独立候选时用 against 写另一候选编号并在 reason 中说明取舍。
support 是独立的其他问题，不能包装成核心问题的原因。只有背景信息用 evidence。相同 load_group 且属同一问题可用 merge，into 填保留项编号。
"""
        for attempt in range(2):
            choices = await request(stage, prompt+' 可用编号仅限 '+','.join(candidates), context, writer)
            try:
                selected = _core_plan(plan,choices,candidates,facts)
                if single and selected and all(i.get('supporting') for i in selected):
                    raise ValueError('保留问题时须区分主要瓶颈与其他问题')
                return selected
            except ValueError as error:
                if attempt:
                    raise
                context['error']=str(error)
                if 'extra_frames' in str(error):
                    context['error'] += '。移除所有 extra_frames，改填有实测依据的 mechanism。不能证明独立机制时归入 support 或 evidence。'

    async def review(state):
        if comparisons:
            scanned = {r:f for r,f in facts.items() if r.startswith('T')}
            prompt = """根据实际调查结果筛选本操作最有解释力的具体问题。用 F 编号引用 issues 中的同点位归并量测。
仅筛选目标新增丢帧中的问题。normal 表示基线正常，unmatched 表示未匹配，mixed 合并这两种情况，未匹配的基线按零记账。
新增和已有问题加重按相同影响口径比较。用 increased_only 的 baseline_us 判定，没有 increased_only 时用该条的 baseline_us，零为新增。
优先选择劣化帧数多、净增量大的共性问题。不得选双方都丢帧的问题。不要累加同帧不同问题。
同一原因同一组只选一次，不用内部函数名或调度状态代替具体问题。锁须有具体的关联线程及其问题。
用 tools 中 T 编号提供相关的调查佐证，不能跨点位挪用证据。没有相关回执时用空数组。
选取最多五项，输出 JSON {"items":[{"issue":"F1","evidence":["T2"]}]}。"""
            data = dict(issues=comparisons, tools=_index(scanned),counts=balance.get('text'),operation=operation)
            choice = await request('双侧影响筛选',prompt,data,writer)
            chosen = {}
            for item in choice['items']:
                ref = item['issue']
                if ref not in comparisons:
                    raise ValueError('未知的双侧量测编号 '+str(ref))
                chosen[ref] = [ref, *dict.fromkeys(r for r in item.get('evidence',()) if r in scanned)]
            # Keep the leading measured regression even when the editor only picked
            # smaller findings with detailed tool receipts.
            lead = min(comparisons, key=lambda r:issue_impact_order(comparisons[r]))
            for ref,fact in comparisons.items():
                if fact.get('lock_pattern') or ref==lead:
                    chosen.setdefault(ref,[ref])
            ranked = sorted(chosen,key=lambda r:issue_impact_order(comparisons[r]))
            return dict(plan=[chosen[r] for r in ranked[:5]])
        plan = state['plan']
        if followup and state['remaining'] and 'inspect_frame_window' in tools:
            from .frame_followup import review_calls
            calls=review_calls(followup['questions'],evidence['evidence_lookup']['followup_targets'],
                               state['receipts'],state['remaining'])
            if calls:
                return dict(calls=calls, audit=True, done=False, rechecking=True)
        if single:
            candidates = {str(i):dict(item,load_group=facts[item['refs'][0]].get('root_group_ref'))
                          for i,item in enumerate(plan)}
            cited = {r:facts[r] for item in plan for r in item['refs']}
            context = dict(candidates=candidates, facts=cited, focus_questions=evidence.get('focus_questions'))
            selected = await select_core(plan,candidates,context) if plan else []
            display=impact_headlines(selected,([facts[r] for r in item['refs']] for item in selected),single=True)
            for i,fields in display.items():
                selected[i]['priority']=fields['priority']
            selected=[selected[i] for i in display]+[item for i,item in enumerate(selected) if i not in display]
            return dict(plan=selected,selection=dict(candidate_count=len(plan)))
        states={(f['observation_id'],f.get('family')):r for r,f in facts.items()
                if f.get('durations') and f.get('observation_id') and
                (f.get('complete') or f.get('window_ns') and f.get('covered_ns')==f['window_ns'])}
        pairs={r:states[key+'/baseline',family] for (key,family),r in states.items()
               if (key+'/baseline',family) in states and facts[r].get('side')=='target'}
        if 'patterns' in state or len(plan)>1 or pairs:
            evidence_index = _index({r:f for r,f in facts.items() if f.get('scope')=='observed_frame_series'})
            measured = {r:{k:f[k] for k in ('side','category','root_cause','function','vsync','target_vsync','thread_id','source_id',
                          'baseline_vsync','recorded_impact','evidence','saved_wait','saved_io_samples',
                          'saved_lock_samples','saved_sleep_dependency','saved_render_samples') if k in f}
                        for r,f in facts.items() if f.get('kind')=='root' and
                        (f.get('recorded_impact') or any(k.startswith('saved_') for k in f))}
            for r,f in facts.items():
                if f.get('side')=='target' and f.get('findings'):
                    remaining=[dict(point=x.get('root_cause'),role=x.get('thread_role'),detail=x['saved_observation'][:260])
                               for x in f['findings'] if x.get('saved_observation') and x.get('recorded_impact')
                               and not any(v.get('vsync')==f.get('vsync_id') and v.get('root_cause')==x.get('root_cause')
                                           for v in measured.values())]
                    if remaining:
                        measured[r]=dict(vsync=f.get('vsync_id'),findings=remaining)
            measured.update({r:f for r,f in facts.items() if f.get('kind')=='paired_lock' or f.get('blocking_detail')
                             or f.get('scope') in ('frame_ledger','operation_pattern') or
                             f.get('family')=='lock' or f.get('scope') in ('stage_frame_series','operation_issue_scan')})
            measured.update({r:facts[r] for item in plan for r in item.get('refs',[])
                             if facts.get(r,{}).get('scope') in ('operation_resource_trend','resource_window')})
            answer = await request('操作差异归并',priority_guide+SYNTHESIS+QUALITY,
                dict(patterns=state.get('patterns',[]),candidates=plan,evidence=evidence_index,measured=measured,
                     windows=[{r:facts[r] for r in (t,b)} for t,b in pairs.items()],
                     nested={r:f for r,f in facts.items() if f.get('nested_changes')},
                     controls=controls,balance=balance if regression else balance.get('text')),writer)
            plan = answer['contrasts']
            for item in plan:
                primary = [r for r in item.get('primary_refs',[]) if r in evidence_index and evidence_index[r]['side']=='target']
                item['refs'] = list(dict.fromkeys([*item['refs'],*primary]))
            observations = answer['observations']
            if len(observations)>1:
                layout = await request('观察按问题归并',GROUP,
                    dict(observations=[dict(row,index=i) for i,row in enumerate(observations)],
                         series={r:evidence_index[r] for row in observations for r in row['refs'] if r in evidence_index}),writer)
                groups = layout['groups']
                if sorted(i for group in groups for i in group['members'])!=list(range(len(observations))):
                    raise ValueError('观察归并存在遗漏或重复')
                for group in groups:
                    rows = [observations[i] for i in group['members']]
                    comparison = group.get('comparison')
                    basis='target_only'
                    if comparison:
                        basis='paired' if group.get('basis')=='paired' or all(
                            any(pairs.get(r) in row['refs'] for r in row['refs']) for row in rows) else 'distribution'
                    plan.append(dict(finding=group['topic'],details=[row['finding'] for row in rows],
                                     basis=basis,difference=comparison or '',
                                     refs=list(dict.fromkeys(r for row in rows for r in row['refs'])),
                                     examples=list(dict.fromkeys(v for row in rows for v in row['examples']))))
            else:
                plan.extend(dict(row,basis='target_only') for row in observations)
        review_points=_coverage_review(facts,pairs) if controls else {}
        if review_points:
            context=dict(draft=plan,review=review_points,controls=controls,
                         independent={r:{k:f[k] for k in ('category','point','metric','verdict','target_jank')}
                                      for r,f in facts.items() if f.get('scope')=='operation_issue_scan' and r not in review_points},
                         states={r:facts[r]['durations'] for x in review_points.values() for r in x['support']
                                 if facts[r].get('durations')})
            for attempt in range(2):
                decision=await request('独立量测覆盖复核',COVERAGE,context,writer)
                problem=_apply_review(decision,review_points,facts)
                if not problem:
                    plan=decision['items']
                    _merge_supply(plan,facts,controls)
                    break
                if attempt:
                    raise ValueError(problem)
                context.update(error=problem,previous=decision,required_anchors=[r for r,x in review_points.items() if x['required']])
        _separate_waits(plan,facts)
        # Some models also put sample frame numbers in refs. Only remove known frame IDs.
        baseline_ids = {str(f['baseline']) for f in frames if f.get('baseline') is not None}
        targets = {str(v) for v in controls}
        frame_ids = targets | baseline_ids
        baseline_only = baseline_ids - targets
        for item in plan:
            check()
            if isinstance(item.get('refs'),list):
                item['refs'] = [r for r in item['refs'] if str(r) not in frame_ids or str(r) in facts]
                item['refs']=[r for r in item['refs'] if facts.get(r,{}).get('scope')!='operation_issue_scan'
                              or facts[r]['category']==item.get('category',facts[r]['category'])]
                additions=[facts[r] for r in item['refs'] if r in facts and facts[r].get('scope')=='operation_issue_scan'
                           and facts[r].get('baseline_complete') and facts[r]['verdict']=='new'
                           and facts[r]['category']==item.get('category',facts[r]['category'])]
                new_points=[f['point'] for f in additions]
                new_points.extend(point for r in item.get('anchors',())
                                  if (point:=review_points.get(r,{}).get('measurement',{}).get('new_point')))
                if new_points and item.get('basis')!='paired':
                    item.update(basis='distribution',new_points=new_points)
                    if item.get('category')=='锁阻塞':
                        item['examples']=sorted({v for f in additions for v in f['target_jank']})
            if isinstance(item.get('examples'),list):
                item['examples'] = [v for v in item['examples'] if str(v) not in baseline_only]
            for attempt in range(3):
                error = _check_finding(item, facts, controls)
                if not error:
                    break
                field, reason = error
                if attempt == 2:
                    raise ValueError(reason)
                context = dict(item=item, error=reason, controls=controls)
                if field == 'refs':
                    context['available'] = _index(facts)
                if field == 'basis' and all(facts[r].get('scope')=='observed_frame_series' for r in item['refs']):
                    context['series_totals']={r:{k:facts[r].get(k) for k in ('side','execution','function','observed','load')}
                                              for r in item['refs']}
                patch = await request('发现局部修正', 'basis 仅可用 paired、distribution、target_only。只返回修正字段 '+field+
                    ' 的 JSON 对象。basis 改变时同步返回修正后的 finding。不要重写其他发现。', context, writer)
                patch = patch.get('item',patch)
                item[field] = patch[field]
                if field=='basis' and item[field]=='target_only':
                    item.pop('difference',None)
                if field == 'basis' and 'finding' in patch:
                    item['finding'] = patch['finding']
                    if 'series_totals' in context:
                        item.pop('difference',None)
                        item['load_refs']=list(item['refs'])
            for ref in list(item['refs']):
                if ref in pairs and pairs[ref] not in item['refs']:
                    item['refs'].append(pairs[ref])
            # A complete main-thread pair supports a state delta even if file identity is absent.
            if item.get('category')=='I/O 阻塞':
                # The frame state scan and the storage window expose the same whole-thread counter.
                # Only accept the scan for the thread pair verified by a storage window.
                roles={(facts[r].get('source_id'),facts[r].get('thread_id'),facts[pairs[r]].get('source_id'),facts[pairs[r]].get('thread_id'))
                       for r in item['refs'] if r in pairs and facts[r].get('family')=='storage_io'}
                io_pairs={facts[r]['vsync']:r for r in item['refs'] if r in pairs
                          and (facts[r].get('family')=='storage_io' or
                               facts[r].get('family') is None and facts[r].get('thread_id') and facts[pairs[r]].get('thread_id')
                               and (facts[r].get('source_id'),facts[r]['thread_id'],facts[pairs[r]].get('source_id'),
                                    facts[pairs[r]]['thread_id']) in roles)
                          and facts[r].get('vsync') in controls
                          and controls[facts[r]['vsync']].get('baseline')==facts[pairs[r]].get('vsync')
                          and controls[facts[r]['vsync']]['status'] in ('normal','jank')
                          and 'io_wait' in facts[r]['durations'] and 'io_wait' in facts[pairs[r]]['durations']}
                if item.get('examples') and set(item['examples'])==set(io_pairs):
                    thread_io_pairs=[dict(target=v,baseline=facts[pairs[r]]['vsync'],
                        target_wait=facts[r]['durations']['io_wait'],baseline_wait=facts[pairs[r]]['durations']['io_wait'])
                        for v,r in io_pairs.items()]
                    if all(float(x['target_wait'].split()[0])>float(x['baseline_wait'].split()[0]) for x in thread_io_pairs):
                        item.pop('new_points',None)
                        item.update(basis='paired',thread_io_pairs=thread_io_pairs,
                                    headline_scope=dict(count=len(io_pairs),vsyncs=sorted(io_pairs),functions=[]),
                                    difference='标题只写主线程 I/O 等待的配对增加和配对目标丢帧数，按 thread_io_pairs 对照。'
                                               '点位内的独立统计仅作明细，不扩大标题帧数，不推断文件级差异')
            if scope := _series_scope(item,facts):
                item['headline_scope'] = scope
                if (scope.get('baseline_count') is not None and scope['count']>scope['baseline_count']
                        and any(len(set(review_points[r]['confirmed_load_frames'].values()))>1
                                for r in item.get('primary_refs',[]) if r in review_points and 'series' in review_points[r])):
                    item['cross_frame_load']=_chart_context(dict(refs=item['load_refs']),facts,controls)['跨帧分布']
                if 'load_refs' not in item:
                    item['refs'].extend(r for r,f in facts.items() if r not in item['refs'] and
                        f.get('scope')=='observed_frame_series' and f.get('side')=='baseline'
                        and f['function'] in scope['functions'])
        if not (operation and validate and plan):
            return dict(plan=plan)
        candidates=_core_candidates(plan,facts,controls)
        context=dict(candidates=candidates,balance=balance.get('text'),patterns=state.get('patterns',[]),
                     frame_evidence=_frame_evidence(plan,facts,frames,operation))
        context['repeated_locks']=_lock_repeats(plan,context['frame_evidence'])
        selected=await select_core(plan,candidates,context)
        observations=_supporting_distributions(review_points,{r for x in selected for r in x.get('primary_refs',[])})
        return dict(plan=selected,selection=dict(candidate_count=len(plan),load_observations=observations,
                    reviewed_refs=list(dict.fromkeys(r for item in plan for r in item['refs']))))

    async def publish(answer):
        from ..native_unit import NativeUnitCancelled
        from .operation_summary import OperationCopyRepair
        try:
            return validate(answer)
        except OperationCopyRepair as repair:
            # Reuse the current model deadline without returning to decide or collect.
            prompt = '【操作量值局部修订】'+repair.prompt
            fit_operation_input(prompt,repair.fields,repair=True)
            turns = [SystemMessage(content=prompt), HumanMessage(content=_json(repair.fields))]
            check()
            try:
                response = await invoke(writer, turns)
                patch = json.loads(response.text if isinstance(response.content,list) else response.content)
            except NativeUnitCancelled:
                raise
            except BadRequestError as error:
                raise repair from error
            except Exception as error:
                check()
                # A transport failure here must not retry the whole tool graph.
                raise ValueError('operation copy repair failed: '+type(error).__name__) from error
            return validate(repair.corrected(patch))

    async def write(state):
        plan = state['plan']
        if comparisons:
            prompt = """你是报告的最终执笔人。按 order 中的问题逐一写结论，用中文向性能工程师解释跨帧规律。
overview 和每条结论只解释目标新增丢帧，包含基线未丢帧和未匹配基线。双方均丢帧不写入总述、标题或正文。
title 使用原始点位或官方业务语义。change 为新增时写“新增”加问题名，为增加时写问题名加“增加”。
新增仅表示耗时增加的这些帧对应基线贡献为零，不能推断整个基线没有该问题。未匹配基线按零记账，不写成实测。
text 用一句短句写出跨执行规律、负载来源或具体阻塞现场，提供标题以外的实测信息。
复现范围只看每项 executions（劣化涉及的执行数），与 samples 的条数无关。executions 为 1 是单次现象，大于 1 是多次执行中出现。
normal 只表示本组目标丢帧匹配到的基线帧正常。只描述对应帧组的变化，不评价基线整体，不推断因果，不写后续工作。
每项首条记录是配对量测，其余工具结果只提供背景。只讲该问题的事实，两侧时长、帧数、增量由程序附加。
若包含 blocking_detail，直接把该短语融入句中。锁问题用锁名作标题，正文写代表样本的关联线程及其问题，保留关联关系。
有 lock_pattern 时按该规律独立写一条结论，不另列同锁的上层问题。锁等待增量只对应这些帧，不能当成关联线程自身的耗时增量。
leader_note 记录目标侧线程及机制，不把一个代表线程解释为所有帧的持锁者。正文不重复下方的线程统计。
其他依赖阻塞用 blocking_detail 和变化词作标题，正文只解释该机制的变化和复现范围。
只输出面向读者的分析。保留原始点位名，可写 executions 的实际执行次数。不要引用样本耗时、帧数、帧号，避免用汉字转述时长。
总述先概括 order 首项的实际影响，不自行比较名次。禁止引述指令、出现“原文”、添加通用免责声明或写统计规则。
P1 是主要问题、P2 是次要问题、P3 是补充。按给出的排序从高到低评定。每项最多两句话。
仅返回 JSON {"overview":"简短总述","items":{"F1":{"priority":"P1","title":"问题变化","text":"原因及证据边界"}}}，items 的键必须与 order 完全一致。"""
            order = [refs[0] for refs in plan]
            change = {r:'新增' if is_new_issue(comparisons[r]) else '增加' for r in order}
            # Keep single-side timings in the investigation receipts. They use a
            # different denominator from the paired means displayed below each item.
            issues = {}
            for refs in plan:
                evidence_rows = []
                for ref in refs:
                    fact = comparisons.get(ref, facts[ref])
                    if fact.get('scope')=='single_side':
                        fact = {k:fact[k] for k in ('scope','side','function','observed_calls','complete') if k in fact}
                    evidence_rows.append(fact)
                issues[refs[0]] = evidence_rows
            data = dict(order=order,change=change,counts=balance.get('text'),operation=operation,
                        issues=issues)
            for attempt in range(2):
                draft = await request('双侧影响定稿',prompt,data,writer)
                items = draft.get('items',{})
                if not isinstance(items,dict) or set(items)!=set(order):
                    data['correction'] = 'items 必须逐项保留 order 的所有编号。'
                    continue
                errors = {}
                for ref in order:
                    item = items[ref]
                    if not isinstance(item,dict) or item.get('priority') not in ('P1','P2','P3') or not item.get('text'):
                        errors[ref] = '缺失正文或优先级。'
                        continue
                    title = item.get('title','')
                    copy = title + item['text']
                    detail = comparisons[ref].get('blocking_detail','')
                    executions = comparisons[ref].get('executions',0)
                    if change[ref] not in title or (change[ref]=='增加' and re.search('新增(?!丢帧)|由零|从零',copy)):
                        errors[ref] = '按双侧量测使用“'+change[ref]+'”。'
                    elif re.search(r'双方(?:均|都)?丢帧|两侧(?:均|都)丢帧',copy+draft['overview']):
                        errors[ref] = '总述与结论只写目标新增丢帧。'
                    elif detail.replace(' ','') not in copy.replace(' ',''):
                        errors[ref] = '完整保留 '+detail
                    elif executions>1 and re.search('单次现象|仅在?一次执行|仅在?单次执行',copy):
                        errors[ref] = '实际涉及多次执行，样本只是例子。'
                    elif executions==1 and re.search('多次执行|多个执行|多次复现',copy):
                        errors[ref] = '只在一次执行中出现。'
                    elif '原文' in copy or '不能写成' in copy:
                        errors[ref] = '直接写观察结果，删除引用标签和写作提示。'
                    elif any(int(n)!=executions for n in re.findall(r'(\d+)\s*次执行',copy)):
                        errors[ref] = '执行次数与 executions 不一致。'
                    elif re.search(r'\d\s*(?:帧|ms)|毫秒',copy):
                        errors[ref] = '删除帧数和耗时，保留定性变化。'
                if not errors:
                    break
                data.update(previous=draft,correction=errors)
            else:
                raise ValueError('双侧影响定稿校验失败 '+str(data['correction']))
            answer = dict(overview=draft['overview'],overview_refs=order,
                          items=[dict(items[refs[0]],refs=refs) for refs in plan])
            result = await publish(answer)
            result['impact_ordered'] = True
            return dict(result=result)
        if not validate:
            return dict(result=dict(items=plan))
        selection=state.get('selection')
        if catalog and not plan and (assessment := state.get('execution_assessment')):
            # An execution observation is publishable without a performance finding.
            refs = list(catalog)
            answer = dict(overview=assessment, overview_refs=refs, items=[])
            if single:
                answer['outline'] = dict(angle='执行覆盖', lead_ref=refs[0], lead_scope='single_side')
            result = await publish(answer)
            result['show_operation_overview'] = True
            return dict(result=result)
        if single:
            cited = {r:facts[r] for item in plan for r in item['refs']}
            if plan:
                data = dict(plan=[dict(item,index=i) for i,item in enumerate(plan)], facts=cited,
                            operation=operation,focus_questions=evidence.get('focus_questions'))
                draft = await request('正式成文', SINGLE_GUIDANCE + """
只写当前操作。总述用一两句覆盖核心瓶颈和影响，最多 145 字，不重复单帧细节。supporting=true 的问题只写在各自条目。
每个 index 输出一次，标题以业务语义和原始点位概括问题，有统计时带影响帧数。正文解释耗时去向、代表量测和跨帧规律。
每项只用本项 refs 的事实。需要交代限制时用 boundary 单句说明缺少什么证据或什么尚未确认，句中只用逗号，不用分号或换行。不重复总述或列调查过程。
只有在同一执行中能从多帧顺序看出问题分布时才选择 show_timeline。时序和量值由程序从引用中投影。
仅返回 JSON {"overview":"总述","items":[{"index":0,"title":"问题标题","text":"证据与解释","boundary":"可选"}],"show_timeline":false}。
""", data, writer, large=True)
                entries = {item['index']:item for item in draft['items']}
                if len(draft['items']) != len(plan) or set(entries) != set(range(len(plan))):
                    raise ValueError('单版本操作小结须逐项覆盖选定问题')
                overview = draft['overview']
                refs = list(dict.fromkeys(r for item in plan if not item.get('supporting') for r in item['refs']))
            else:
                overview = '现有量测不足以定位本次操作的主要瓶颈。'
                refs = list(facts)[:1]
            items = []
            for i, finding in enumerate(plan):
                entry = entries[i]
                primary = facts[finding['refs'][0]]
                items.append(dict(title=entry['title'],text=entry['text'],refs=finding['refs'],
                    priority=finding['priority'],scope='single_side',claim=primary['allowed_claims'][0],
                    **({'boundary':entry['boundary']} if entry.get('boundary') else {})))
            answer = dict(overview=overview,overview_refs=refs,items=items,
                          outline=dict(angle='操作瓶颈与影响',lead_ref=refs[0],lead_scope='single_side'))
            result = await publish(answer)
            supporting = {item['refs'][0] for item in plan if item.get('supporting')}
            views = []
            if plan and draft.get('show_timeline') is True:
                views = [view for view in story_options(operation,result['items'],facts,()).values()
                         if view['kind']=='timeline']
            result['operation_story'] = dict(mode='single',layout='core',intent=operation['intent'],views=views,
                candidate_count=selection['candidate_count'],load_observations=[],
                support_indices=[i for i,item in enumerate(result['items']) if item['refs'][0] in supporting])
            return dict(result=result)
        if selection and not plan:
            answer=dict(overview='现有对照证据不足以确认造成操作劣化的主要原因。',overview_refs=selection['reviewed_refs'],items=[])
            result=validate(answer)
            result['operation_story']=dict(intent=operation['intent'],views=[],layout='core',
                                           load_observations=selection['load_observations'])
            return dict(result=result)
        cited = {r for item in plan for r in item['refs']}
        for item in plan:
            points = set(item.get('headline_scope',{}).get('functions',[]))
            for r,f in facts.items():
                if f.get('nested_changes') and f.get('function') in points and f.get('target_vsync') in item.get('examples',[]):
                    if r not in item['refs']:
                        item['refs'].append(r)
                    cited.add(r)
        selected = {r:f for r,f in facts.items() if r in cited or (not selection and f.get('saved_wait'))}
        for item in plan:
            if item.get('category')=='锁阻塞':
                for r in item['refs']:
                    if samples:=selected[r].get('saved_lock_samples'):
                        selected[r]=dict(selected[r],saved_lock_samples=[s for s in samples
                            if s.get('sites') or not any(i.get('category')=='Sleep 阻塞' and s['vsync'] in i['examples'] for i in plan)])
        # Include the other side of a distribution even when it has no occurrences.
        points = {f['function'] for f in selected.values() if f.get('scope')=='observed_frame_series'}
        selected.update({r:f for r,f in facts.items() if f.get('scope')=='observed_frame_series'
                         and f['function'] in points})
        waits = {r:f"{f['saved_wait']['wait_ns']/1e6:.3f} ms" for r,f in selected.items()
                 if (f.get('saved_wait') or {}).get('wait_ns') is not None}
        numbered = [dict(item,index=i) for i,item in enumerate(plan)]
        data = dict(plan=numbered, facts=selected, specific_waits=waits, controls=controls, balance=balance.get('text'))
        if selection:
            data['frame_evidence']=_frame_evidence(plan,selected,frames,operation)
        if evidence.get('focus_questions'):
            data['focus_questions']=evidence['focus_questions']
        answer = await request('正式成文', sections.get(6,'')+'\n按适用证据归纳，不按步骤输出。只使用各自 refs 中的证据。'
                               '总述只讨论核心问题。围绕 business 写共同的业务行为，归并项分述点位量测，重叠帧只计一次。'
                               'supporting=true 的其他问题单独简述，不暗示与核心问题有因果关系。沿用 plan 中的优先级。'
                               '所有 index 均须保留，遵循各项 category，禁止将不同机制并入同条。'+WRITE+QUALITY+
                               f'\n逐项输出，items 必须覆盖原 index {list(range(len(plan)))}，标题和正文对应各自的 finding 和 basis。', data, writer, large=True)
        keys = [str(item.get('index','')) for item in answer['items']]
        if len(set(keys))!=len(keys) or any(not k.isdecimal() or int(k)>=len(plan) for k in keys):
            patch = await request('发现引用局部修正',
                '按标题顺序匹配原始发现，返回 JSON {"indices":[原始index,...]}。同一发现可对应多个标题，不改正文。',
                dict(plan=numbered,titles=[item['title'] for item in answer['items']]),writer)
            keys = patch['indices']
        grouped = {}
        for key,item in zip(keys,answer['items'],strict=True):
            grouped.setdefault(int(key),[]).append(item)
        missing=[row for row in numbered if row['index'] not in grouped]
        if missing:
            patch=await request('遗漏发现补写',WRITE+QUALITY+
                                f"\n只返回 items，index 依次为 {[row['index'] for row in missing]}。只写 missing，不得重复 priorities 中已完成的条目，不写 overview。",
                                dict(missing=missing,facts={r:selected[r] for row in missing for r in row['refs']},
                                     priorities=[(i['title'],i['priority']) for i in answer['items']]),writer)
            if sorted(i['index'] for i in patch['items'])!=[i['index'] for i in missing]:
                raise ValueError('成文未完整覆盖已选发现')
            for extra in patch['items']:
                grouped[extra['index']]=[extra]
            grouped=dict(sorted(grouped.items(),key=lambda pair:pair[1][0]['priority']))
        items = []
        heading_review = {}
        platforms = {f['platform'] for f in facts.values() if f.get('platform') and f.get('side')=='target'}
        platform = next(iter(platforms)) if len(platforms)==1 else None
        for key,parts in grouped.items():
            if not 0 <= key < len(plan):
                raise ValueError('成文引用了未知发现')
            refs = plan[key]['refs']
            item = parts[0]
            if len(parts)>1:
                item = await request('同一发现归并',HEADINGS+QUALITY+
                    '同一发现被拆写成了多项。合并为一项，概括共性与差异，代表帧仅用作证据，'
                    '不累加重叠时长或帧数。只返回 JSON {"title":"标题","text":"正文"}。',
                    dict(finding=plan[key],parts=parts,facts={r:selected[r] for r in refs}),writer)
                item['priority']=parts[0]['priority']
            single_side = plan[key].get('basis')=='target_only'
            title = item['title']
            scope = plan[key].get('headline_scope')
            basis = plan[key].get('basis')
            if plan[key].get('new_points') and not plan[key].get('load_deltas'):
                basis='new'
                confirmed={v for r in refs if selected[r].get('verdict')=='new' and
                           selected[r]['category']=='锁阻塞' for v in selected[r]['target_jank']}
                confirmed.update(selected[r]['target_vsync'] for r in refs if selected[r].get('target_vsync')
                                 and (selected[r].get('saved_wait') or {}).get('site') in plan[key]['new_points'])
                if confirmed:
                    scope=dict(count=len(confirmed),functions=plan[key]['new_points'])
                    plan[key]['headline_scope']=dict(scope,vsyncs=sorted(confirmed))
            issue = _heading_issue(title,basis,scope)
            if controls and (platform or issue or '（' not in title or single_side and len(plan[key].get('examples',[]))>1):
                heading_review[len(items)] = dict(text=item['text'],single_side=single_side,category=plan[key].get('category'),
                    measurements={r:selected[r] for r in refs if selected[r].get('scope')!='observed_frame_series'},
                    owner_options=owner_evidence(platform,{r:selected[r] for r in refs}),
                    modules=source_candidates(platform,[selected[r] for r in refs]),
                    basis=basis,new_points=plan[key].get('new_points'),issue=issue,difference=plan[key].get('difference'),load_deltas=plan[key].get('load_deltas'),
                    series=_index({r:selected[r] for r in refs if selected[r].get('scope')=='observed_frame_series'}),
                    title=title,headline_scope=scope,finding=plan[key].get('finding'),
                    points=[selected[r].get('saved_wait',{}).get('site') or selected[r].get('function')
                            for r in refs if selected[r].get('saved_wait') or selected[r].get('function')],
                    sites=[(selected[r]['vsync'],selected[r]['root_cause']) for r in refs
                           if selected[r].get('root_cause') and selected[r].get('vsync')],
                    coverage=[selected[r]['jank_vsyncs'] for r in refs if selected[r].get('jank_vsyncs')])
            items.append(dict(item, index=key,refs=refs))
        if heading_review:
            points=list(dict.fromkeys(k for row in heading_review.values() if row['headline_scope']
                                      for k in row['load_deltas'] or {}))
            names={}
            if points:
                result=await request('点位业务名称','将每个界面或业务 Trace 点位译成简短中文业务名称。'
                    '不写原文、括号或数值。仅返回 JSON 字典，键为原始点位，值为中文名称。',points,writer)
                names={k:result[k]+'（'+k+'）' for k in points}
            for attempt in range(2):
                if attempt:
                    tasks={f'p{pos}':{k:row[k] for k in ('issue','title','points','basis','new_points','difference','headline_scope','text')}
                           for pos,row in heading_review.items()}
                    parts=await request('标题格式局部修正',HEADINGS+
                        '逐项按 issue 纠错。把每个标题拆成三个字段，action 是简短中文业务名称，不重复点位，point 取正文或 points 中的原始点位，'
                        '缺点位留空。点位只保留函数名或锁名，Java 方法不带签名与参数。conclusion 只写差异与丢帧数，单侧注明仅目标侧。'
                        '所有标题明确写“涉及 N 个丢帧”，不可简写为“涉及目标 N 帧”。'
                        'basis=new 仅需翻译 action 和 point，新增标识与影响帧数由证据绑定。无需写括号。'
                        '每个问题原键对应一个对象。仅返回 JSON 如 {"p0":{"action":"业务名称","point":"原始点位","conclusion":"差异和帧数"}}。',tasks,writer)
                    titles=[]
                    for key in tasks:
                        part=parts[key]
                        point=part['point'] or '未记录点位'
                        if ' ' in point.partition('(')[0] and '.java:' in point:
                            point=point.partition('(')[0].split()[-1]
                        action=part['action'].removesuffix(' 与 '+point)
                        task=tasks[key]
                        if task['basis']=='new' and task['headline_scope']:
                            conclusion=f"相比基线新增，涉及 {task['headline_scope']['count']} 个丢帧"
                        else:
                            conclusion=part['conclusion']
                        titles.append(f"{action}（{point}）{conclusion}")
                    patch=dict(titles=titles)
                else:
                    patch = await request('问题标题修正',HEADINGS+SCAN_RULE+
                    f'严格返回 {len(heading_review)} 个标题与 {len(heading_review)} 个标签。一个输入下的多个函数保持归并，不得拆分。'
                    'basis=new 时无论配对状态如何均须写新增该问题，不能退为仅目标。不要把对端唤醒、标签或优先级变化写成确认持锁或优先级继承。'
                    '若有 headline_scope 以其为准。单侧问题依据 finding 与 sites 核对实际出现该问题的不同帧号，'
                    '不要把基线缺采帧数当作问题帧数。每条按主要性能机制选一个大类：负载、供给、Sleep 阻塞、锁阻塞、I/O 阻塞，'
                    '确有不同机制才补充简短类别。按主问题原始点位从 modules 选择一个源码模块键，只有关联、无对应模块或证据不足用空字符串。'
                    '已有 category 必须沿用。module 仅为源码入口。独立判断责任领域 owner，看目标调用栈、嵌套调用、实际负载及阻塞关系。'
                    '从 owner_options 按证据编号 ref 选择该编号支持的领域 key，标注的是证据允许的最高等级。'
                    '明确领域限单一有实际执行或阻塞证据的耗时位置，不推断缺陷责任。候选领域列有依据的排查方向，'
                    '若界面回调负载无法拆分应用与框架，应同时列 app 和对应框架。非系统应用只称三方应用，key=app。'
                    'supply 指系统调度与功耗管理。只看到等待状态无定位依据才用待确认、domains 为空。'
                    'reason 用一句话说明依据或缺口，不复述数据或输出编号。不用伴随点位代替主因。业务语义括号优先用对应 points 原文。'
                    '逐项核实正文。按帧、线程和点位核对次数与负载，不可把多次合计再乘次数，不能把不同点位写成各相同次数。'
                    '两侧状态定义一致时纠正遗漏的状态差，不推断具体文件或持锁人。找不到次数依据就删除该次数。'
                    '有错误时在 corrected_text 返回修正后的完整正文，否则留空。'
                    '标题必须包含全角括号，例如业务动作（Trace点位）比配对基线多 X ms，涉及 N 个丢帧。'
                    +('每个问题的原键只能对应一个对象。不得拆分，不得错位。仅返回 JSON 如 {"p0":{"title":"标题","category":"大类","module":"模块键或空字符串",'
                    '"owner":{"level":"明确领域或候选领域或待确认","domains":[{"key":"领域键","ref":"证据编号"}],"reason":"依据或缺口"},"corrected_text":""}}。'
                      if platform else '按顺序返回 JSON {"titles":["标题"]}。'),
                                      {f'p{pos}':row for pos,row in heading_review.items()} if platform else list(heading_review.values()),writer,large=True)
                    if platform:
                        labels=[patch[f'p{pos}'] for pos in heading_review]
                        patch=dict(titles=[x['title'] for x in labels],labels=labels)
                pending = {}
                for n,(pos,title) in enumerate(zip(heading_review,patch['titles'],strict=True)):
                    row = heading_review[pos]
                    if platform and not attempt:
                        label = patch['labels'][n]
                        if label.get('corrected_text'):
                            items[pos]['text']=row['text']=label['corrected_text']
                        category=row['category'] or label['category']
                        if not row['category'] and category.removesuffix('类')=='锁阻塞':
                            category=_wait_category(row['measurements'].values())
                        items[pos]['difference_category']=category
                        for field in ('owner_source','source_module','owner_basis','owner_refs'):
                            items[pos].pop(field,None)
                        items[pos].update(attribution(label,row['modules'],row['owner_options']))
                    supply=plan[items[pos]['index']].get('supply')
                    if supply:
                        title,lines=_supply_copy(supply)
                        items[pos].update(title=title,text='\n'.join(lines))
                        continue
                    if row['load_deltas'] and row['headline_scope']:
                        deltas=row['load_deltas']
                        changes=[]
                        for point in deltas:
                            refs=plan[items[pos]['index']]['load_refs']
                            means=_series_means({selected[r]['side']:selected[r] for r in refs if selected[r]['function']==point})
                            load,calls=means['target']
                            prior,prior_calls=means['baseline']
                            changes.append(names[point]+'较基线'+load_change(load-prior,calls-prior_calls))
                        title='，'.join(changes)+f"，涉及 {row['headline_scope']['count']} 个丢帧"
                    if row['basis']!='new' and '（' not in title and not any(row['points']) and not row['modules'] and not row['series']:
                        title=re.sub(r'(?=比配对基线|比基线|仅目标侧)', '（未记录点位）',title,count=1)
                    issue = _heading_issue(title,row['basis'],row['headline_scope'])
                    if not re.search(r'[\u4e00-\u9fff].*（[^）]+）',title) or (
                            row['basis']=='new' and row['headline_scope'] and not attempt):
                        issue = '中文业务名称后紧跟（Trace原始点位），无点位时注明统计依据'
                    if issue:
                        pending[pos] = dict(row,title=title,issue=issue)
                    else:
                        items[pos]['title']=title
                if not pending:
                    break
                heading_review = pending
            else:
                raise ValueError('标题修正未通过：'+next(iter(pending.values()))['issue'])
        copies=[]
        for pos,item in enumerate(items):
            finding=plan[item['index']]
            scope=finding.get('headline_scope') or {}
            if finding.get('load_deltas') and scope:
                examples={}
                for r in finding['primary_refs']:
                    sample=max((x for x in selected[r].get('examples',[]) if x['vsync'] in finding['examples']),
                               key=lambda x:x['load_ns'],default=None)
                    if sample:
                        examples[selected[r]['function']]={'帧号':sample['vsync'],'调用次数':sample['calls'],'负载':sample['load']}
                copies.append(dict(pos=pos,series=examples,
                    nested=[selected[r] for r in item['refs'] if selected[r].get('nested_changes')]))
            elif not finding.get('new_points') and item.get('difference_category')=='I/O 阻塞':
                text=re.sub(r'[^。！？]*(?:少于基线|低于基线)[^。！？]*。','',item['text'])
                copies.append(dict(pos=pos,text=text,category=item.get('difference_category')))
        if copies and platform:
            patch=await request('样本口径复核',
                '只改下列正文，保留实际机制和代表帧。'
                '有 series 的项只用一句话写代表帧帧号、具体函数名称、实际调用次数和负载。多次写“共调用 N 次，累计负载 X ms”。'
                '每个点位最多举一个负载最高的内层调用，不列锁名。不要推测业务原因，不加小标题。'
                'I/O 阻塞只写 I/O，对同帧的运行状态和其他负载不重复引用。'
                '其他项删除目标改善或持平的对比，保留确认劣化的配对差值、单侧现象和证据边界。'
                '使用负载一词。仅返回 JSON {"texts":["按输入顺序的修正正文"]}。',copies,writer)
            for row,text in zip(copies,patch['texts'],strict=True):
                item=items[row['pos']]
                finding=plan[item['index']]
                item['text']=(_load_summary(finding,selected) if 'series' in row else '')+text
        for item in items:
            finding = plan[item['index']]
            scope = finding.get('headline_scope') or {}
            baseline = scope.get('baseline_count')
            if re.search(r'基线\s*\d+\s*(?:个)?(?:丢)?帧',item['title']):
                continue
            if baseline is not None:
                item['title'] += f'，基线 {baseline} 个丢帧'
            elif finding.get('basis')=='paired':
                pairs = [controls[v] for v in finding['examples'] if v in controls]
                if pairs:
                    count = len({p['baseline'] for p in pairs if p['status']=='jank'})
                    item['title'] += f'（配对样本中基线 {count} 个丢帧）'
        rerank = bool(selection) or controls and any('anchors' in row for row in plan)
        if selection:
            for item in items:
                item['priority']=plan[item['index']]['priority']
            items.sort(key=lambda i:(i['priority'],i['index']))
        elif rerank:
            candidates = [_priority_evidence(item,plan[item['index']],controls) for item in items]
            ranking=await request('劣化优先级复核',
                priority_guide+'按操作实际丢帧劣化对全部成品问题重新评优先级，不依赖输入顺序。'
                '优先可信配对中目标丢帧、基线正常且实测机制增加的差异；同机制影响丢帧数增加且有独立负载证据的跨帧变化也应优先。'
                'paired_normal 是涉及该问题且基线正常的可信配对数，paired_jank 为双方均丢帧。'
                'independent_jank_delta 是同点位双侧丢帧交集数量之差，不能当作净增归因；共现不等于因果。'
                '两侧同丢仅时长增加低于有丢帧量劣化的问题。仅单侧或估算证据降权，不能因单帧时长长或已定位问题领域就给最高级。'
                '供给仅看配对样本差值与其丢帧状态，不能把单侧估算叠加到差值。相近时看跨帧重复性及增量大小。'
                '每项只能从 P1、P2、P3 中选择。按实际证据决定使用几级，不设各级配额。仅返回 JSON {"priorities":["P1","P2",...]} 与输入顺序一一对应。',
                dict(findings=candidates,frame_count_balance=balance) if regression else candidates,writer)
            for item,level in zip(items,ranking['priorities'],strict=True):
                item['priority']=level
            items.sort(key=lambda i:i['priority'])
        if rerank and not single and not regression:
            from .attribution_review import comparison_order, apply_grades
            ranks={}
            for i,item in enumerate(items):
                finding=plan[item['index']]
                scope=finding.get('headline_scope') or {}
                if scope.get('baseline_count') is None:
                    continue
                baseline=scope['baseline_count']
                metric=duration=None
                if len(finding.get('load_deltas',{}))==1:
                    means=_series_means({selected[r]['side']:selected[r] for r in finding['load_refs']})
                    metric='独立样本帧均负载'
                    duration=means['target'][0]-means['baseline'][0]
                    if scope['count']==baseline and means['target'][1]<=means['baseline'][1] and duration>0:
                        item['priority']='P3'
                ranks[i]=(scope['count']-baseline,baseline,metric,duration,0)
            order=comparison_order(items,ranks)
            apply_grades(items,order,ranks)
            items=[items[i] for i in order]
            if ranks:
                visible=sum(not plan[item['index']].get('supporting') for item in items)
                for i,item in enumerate(items):
                    plan[item['index']]['supporting']=i>=visible
        answer['items'] = items
        views=[]
        if rerank or missing or conflicting_overview(answer['overview'], frames) or re.search(
                r'saved_wait|\d\s*(?:ms\b|毫秒|次)|(?<!\d)\d{6,}(?!\d)',answer['overview'],re.I):
            topics=[]
            for pos,item in enumerate(items):
                finding=plan[item['index']]
                if finding.get('supporting'):
                    continue
                scope=finding.get('headline_scope') or {}
                topic=finding.get('business') or item['title']
                topics.append(dict(序号=pos,业务=topic,引用=item['refs'],优先级=item.get('priority'),
                    口径='基线已观测范围未见同类问题' if finding.get('new_points') else
                         {'distribution':'独立样本累计差','paired':'可信配对中目标更慢',
                        'target_only':'仅目标现场，缺可信对照'}.get(finding.get('basis')),
                    涉及目标丢帧数=scope.get('count'),涉及基线丢帧数=scope.get('baseline_count')))
            context=dict(业务差异=topics,丢帧统计=balance if regression else balance.get('text'))
            if selection:
                ordered=[plan[item['index']] for item in items]
                context['frame_evidence']=_frame_evidence(ordered,selected,frames,operation)
                context['repeated_locks']=_lock_repeats(ordered,context['frame_evidence'])
            options=story_options(operation,items,selected,frames) if operation else {}
            if operation:
                context['operation']=dict(intent=operation['intent'])
                context['待核实规律']=[p for p in state.get('patterns',[]) if p.get('refs') and
                                    all(ref in selected for ref in p['refs'])]
                context['可选图']={k:(v if v['kind']=='timeline' else
                    dict(v,point=selected[v['ref']]['function'],examples=selected[v['ref']]['examples']))
                    for k,v in options.items()}
            if rerank:
                context['图文问题']={}
                for i,item in enumerate(items):
                    finding=plan[item['index']]
                    points=finding.get('load_deltas')
                    refs=[r for r in item['refs'] if not points or selected[r].get('scope')!='observed_frame_series'
                          or selected[r]['function'] in points]
                    context['图文问题'][str(i)]=_chart_context(dict(item,refs=refs),selected,controls)
            patch = await request('图文归纳' if rerank else '总述局部修正',OVERVIEW+
                                  '总述尽量在150字内。每个业务差异的“业务”原词都要自然写入总述，逐个说明慢因及对照边界，'
                                  '即使两者没有因果关系也不能漏掉。只引用这些核心项的量测。'
                                  'frame_evidence 的 issues 对应图文问题序号，只按同一行的实测项讲共现，不累加，跨帧规律限同一 run。'
                                  '总述只讨论业务差异中的核心问题，图文问题中的其余项只写各自解读，不写进总述。业务差异为空时说明尚无充分依据确认主因。'
                                  '同一帧只算一次，未核实的部分不作净增归因。不写帧号、其他发现或配对算式。仅有目标侧估算不作配对归因。返回 JSON 包含 overview 和 overview_refs。'
                                  +(CHART_COPY if rerank else '')+(GUIDANCE+VIEWS if operation else ''),
                                  context,writer,large=rerank)
            if options and isinstance(patch.get('views'),list):
                views=[view for key,view in options.items() if key in patch['views']]
                views.sort(key=lambda view:view['kind']!='timeline')
            if rerank:
                if selection and topics:
                    missing_topics=[t['业务'] for t in topics if t['业务'] not in patch['overview']]
                    if missing_topics:
                        fix=await request('总述局部修正',OVERVIEW+
                            '只改总述，必须逐字包含业务差异中每个“业务”的原词。保持自然中文，区分配对、独立对照与缺采。'
                            '返回 JSON {"overview":"总述"}。',dict(上稿=patch['overview'],遗漏=missing_topics,
                            业务差异=topics,丢帧统计=balance.get('text'),frame_evidence=context['frame_evidence']),writer)
                        patch['overview']=fix['overview']
                        if any(t['业务'] not in patch['overview'] for t in topics):
                            raise ValueError('总述仍未覆盖全部核心业务')
                    patch['overview_refs']=list(dict.fromkeys(r for t in topics for r in t['引用']))
                # Some answers cite the chart indices instead of the underlying measurement IDs.
                refs=patch.get('overview_refs')
                if refs and all(str(r) in context['图文问题'] for r in refs):
                    patch['overview_refs']=list(dict.fromkeys(ref for r in refs for ref in items[int(r)]['refs']))
                rewrites={i:row for i,row in context['图文问题'].items()
                          if _chart_copy_issue(patch.get('explanations',{}).get(i),row)}
                if rewrites:
                    fixed=await request('图旁解释修正',CHART_COPY+'只重写指定序号，不写时长和配对状态。保留输入序号。只返回 JSON 对象 {"explanations":{"序号":"解释"}}。',
                                        rewrites,writer)
                    for i in rewrites:
                        text=fixed['explanations'][i]
                        if _chart_copy_issue(text,rewrites[i]):
                            raise ValueError('图旁解释仍含重复量测、内部状态或未经证实的归因与次数')
                        patch.setdefault('explanations',{})[i]=text
                for i,item in enumerate(items):
                    item['chart_explanation']=patch['explanations'][str(i)]
            answer.update(overview=patch['overview'],overview_refs=patch.get('overview_refs'))
            if conflicting_overview(answer['overview'],frames):
                raise ValueError('总述把未匹配帧当作可信对照')
        if not answer.get('overview_refs') or any(r not in selected for r in answer['overview_refs']):
            patch = await request('引用局部修正','仅返回 overview_refs 数组所在的 JSON 对象，引用直接支撑总述的编号。',
                                  dict(overview=answer['overview'], available=_index(selected)), writer)
            answer['overview_refs'] = patch['overview_refs']
        corrections={}
        for i,item in enumerate(items):
            finding=plan[item['index']]
            details=[selected[r] for r in item['refs']]
            new=finding.get('new_points')
            wait=next(iter(_wait_metrics({r:selected[r] for r in item['refs']}).values()),None)
            locks=[f for f in details if f.get('category')=='锁阻塞' and f.get('scope')=='operation_issue_scan']
            unverified=item.get('difference_category')=='锁阻塞' and not any(
                f.get('detail',{}).get('owner_source')=='contention_payload' for f in details)
            if (new and (wait or locks) or unverified and '持有' in item['text']
                    or re.search('基线更[高好快]|低于基线',item.get('chart_explanation',''))):
                corrections[str(i)]=dict(title=item['title'],new_points=new,owner_unverified=unverified,
                    wait=wait,
                    locks=locks,frames=finding.get('examples'),
                    evidence=[_lock_measurement(f) if f.get('family')=='lock' and f.get('detail') else
                              f.get('detail') or f.get('saved_sleep_dependency') or
                              [s for s in f['saved_render_samples'] if s.get('baseline_ms') is not None
                               and s['target_ms']>s['baseline_ms']]
                              for f in details if f.get('detail') or f.get('saved_sleep_dependency') or f.get('saved_render_samples')])
        if corrections and rerank:
            repaired=await request('新增证据复核',SCAN_RULE+
                '依据提供的事实写正文和图旁解读。new_points 有值时明确同操作基线观测范围没有同类问题，'
                '不用整帧配对。正文按目标代表帧逐项给等待量，不合计。时长已换算毫秒，直接引用，不得再转换。'
                '等待方在等待点等待阻塞方。阻塞方线程执行阻塞方函数，不能将其写成等待方。函数负载只覆盖等待的一部分。'
                'owner_unverified 为真只能说唤醒或关联线程，禁止断言持锁。contention_payload 表示锁点位记录了当时的持有者，不等于全程持锁。'
                '区分关联影响和总等待。不要说性能改善、持平或排除的工作。'
                'explanation 只讲具体慢在哪里，简短中文，保留线程名及关键函数，勿复述表格中的毫秒数。不使用内部字段。'
                '只知道唤醒关系时，不推断该线程释放了锁或拖慢锁释放。'
                '仅返回原键对应的 JSON 对象，例如 {"1":{"text":"正文","explanation":"图旁解读"}}。',corrections,writer)
            rewrites={}
            for key in corrections:
                item=items[int(key)]
                updated=repaired[key]
                if corrections[key]['owner_unverified'] and re.search(
                        r'持锁线程\s*[\w-]+|[\w-]+\s*持有的',updated['text']+updated['explanation']):
                    raise ValueError('未核实的持锁归因')
                item['text']=updated['text']
                row=_chart_context(item,selected,controls)
                if _chart_copy_issue(updated['explanation'],row):
                    rewrites[key]=corrections[key]
                else:
                    item['chart_explanation']=updated['explanation']
            if rewrites:
                fixed=await request('图旁解释修正',
                    '用一句中文解释每个问题的耗时去向。不写数字、时间、计数或判定过程，线程、函数名称保留原文。'
                    '只能保留英文线程名、函数名、Trace 点位，禁止照抄 JSON 字段。直接使用具体线程名称作主语。'
                    '对于等待，写对端线程执行了什么函数和它只能解释部分等待。不评价点位自身长短。'
                    '没有持锁证据时只说明主线程等待的关联线程和缺失的工作信息，不得写持有或持锁。'
                    '只说目标更差的工作，不提其他改善。仅返回 JSON {"explanations":{"原序号":"解释"}}。',rewrites,writer)
                for key,source in rewrites.items():
                    explanation=fixed['explanations'][key]
                    item=items[int(key)]
                    if (_chart_copy_issue(explanation,_chart_context(item,selected,controls))
                            or re.search(r'\b(?:blocker|owner|owner_unverified|new_points)\b',explanation)
                            or source['owner_unverified'] and re.search(r'持锁线程|持有的',explanation)):
                        # Use the verified full explanation when the optional chart copy overclaims.
                        item.pop('chart_explanation',None)
                    else:
                        item['chart_explanation']=explanation
        result=await publish(answer)
        if operation:
            result['operation_story']=dict(intent=operation['intent'],views=views)
            if selection:
                result['operation_story'].update(layout='core',candidate_count=selection['candidate_count'],
                                                 load_observations=selection['load_observations'])
                if context['repeated_locks']:
                    result['operation_story']['repeated_locks']=context['repeated_locks']
                result['operation_story']['support_indices']=[i for i,item in enumerate(items) if plan[item['index']].get('supporting')]
        return dict(result=result)

    graph = StateGraph(Investigation)
    graph.add_node('decide', decide)
    graph.add_node('collect', collect)
    graph.add_node('review', review)
    graph.add_node('write', write)
    graph.add_edge(START, 'decide')
    graph.add_conditional_edges('decide', lambda s: 'collect' if s.get('calls') else
                                'review' if s.get('done') else 'decide')
    graph.add_conditional_edges('collect', lambda s: 'review' if s.get('rechecking') and s.get('done') else 'decide')
    graph.add_conditional_edges('review', lambda s: 'collect' if s.get('calls') else 'write')
    graph.add_edge('write', END)
    final = await graph.compile().ainvoke(dict(remaining=allowance, receipts=[]),
                                         config={'recursion_limit': 2 * allowance + 10})
    result = final['result']
    if catalog and validate and final['plan'] and final.get('execution_assessment'):
        result['execution_assessment'] = final['execution_assessment']
    return result
