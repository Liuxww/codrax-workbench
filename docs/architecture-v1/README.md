# codrax 开发架构与 UML V1

公共操作时间线和回放共享页面、输入及绘制观察，帧匹配单独决定锚点准入。见[原始观察与回放](contracts.md#公共操作时间线与回放观察)。

新建无关注点的中高强度单、双版本分析采用 `version-goal/14`。工作台先做操作小结和局部取证，原生内核按问题和代表性提名，工作台复核后只发出单帧或已确认的一对帧。详见 [调查契约](contracts.md#版本调查选帧) 和 [迁移范围](migration.md#版本调查选帧)。

跨模块改动先看[版本分析统一实施与验收](migration.md#版本分析统一实施与验收)。
这里汇总本轮交付顺序、模块分工和联合验证。各专项文档保留算法细节与历史记录。
当前任务见[版本分析 P0 / P1 设计与验收](version-analysis-priorities.md)，优先验证无分析思路的单、双版本任务。

[统一结果存储与恢复](contracts.md#统一结果存储与恢复)规定已完成帧、同库聚类摘要、
按平台取证、渐进预览和独立终稿的所有权及生命周期。[联调验收](migration.md#统一结果存储联调)覆盖读写量、分段资源观测、恢复和输出等价。

[版本问题身份与验收基线](problem-identity-phase1.md)记录聚类与资源查询的对照。
帧卡机制索引、函数调用路径分组和代表帧优先调查见[接口契约](contracts.md)。
版本结论按实际引用关联目标帧和原生分组。配对函数量测须同时核对操作帧对及函数签名。
主 Agent 和版本总结按同一分组读取去重逻辑帧、来源、执行、操作及影响时长分布。
分侧统计只描述观测范围，配对量测仍需逐项查证。轻扫与发布复用边界见[契约](contracts.md#2026-12-14-轻扫与帧结果发布)。
同盘共享输入的缓冲条件、启动行为目录的完整性和统一回放要求见[联合验收](migration.md#版本分析统一实施与验收)。
单版本函数负载已接入代表帧回执和组内逐帧核验。跨应用同因确认仍待建设。
启用主 Agent 的中、高强度单版本任务复用 LangGraph 版本调查，按瓶颈、影响范围和反例排序，详见[接口契约](contracts.md)。
[组内核验对照](migration.md#单版本按组核验的离线对照)记录真实 Trace 的准入范围、复现命令和证据缺口。

[工作台主 Agent 演进方案](workbench-main-agent.md)说明对话和后台任务如何共用决策能力、双版本小包优化验证的首版实现范围和待验收项。

双版本单操作总结的现行设计和实现进度见[六步操作总结](operation-summary-design.md#双版本操作总结设计)。
单版本从第 2 步开始，流程见[单版本操作总结设计](operation-summary-design.md#单版本操作总结设计)。
双版本总结的第一步见[执行与采集范围对账设计](version-summary-execution-notes.md)。
第二步见[基于操作总结提炼版本主要变化](version-summary-findings.md)。
新任务默认中强度。生成操作总结或版本总结时默认使用服务配置的 LangChain 模型。
操作采用已核验的帧匹配时，LangChain 仍基于保存事实生成总结。显式低强度或服务模型不可用时展示确定性结果。
下文按日期保留各次迁移的实现记录。

2026-11-24 调用预算更新：每次 codrax agent CLI 启动时按北京时间 UTC+08:00 分配预算，
09:00（含）至22:00（不含）75分钟，其余60分钟；跨时段不重置预算。
不增加操作或总结阶段总超时，原有显式更短调用期限仍生效。区间调查超时不重试，
保留有效部分回答并继续其他区间；共享报告和前台调查复用既有进程树回收。
本条仅取代下文总结流程中 Codrax CLI 单次无限等待的约定，直接模型总结保持原约定。

2026-11-17 区间调查补充：操作总结在匹配复核后按对齐事件区间合并调查，不再每帧
独立调用。优先双方共同关键事件之间的区间，其次同执行同操作窗口，最后使用所选
原始 Trace 范围。每侧只取包含待分析帧的一份原始 Trace；不同来源组合拆开调查。
区间前后各加 200ms 并限制在各自原始 Trace 边界。内核仅复用既有轻量注释和源
边界输出 `codrax_context`，不新增扫描或 Trace 事实。帧匹配和根因以自然语言作为
调查参考，Codrax 解释整个目标区间相对基线的问题；多帧共享报告并关联回各帧按钮。
本条取代下文“每帧独立调用”的调度与裁切说明，其余统计、取消、并发和发布约定保持。

2026-11-17 总结恢复补充：新 framewise 非低强度的适用运行，须有对应 run_id 的最终
发布收据才算总结完成。已完成原生计算但缺总结收据时，仅经证明的显式恢复继续补总结，
检查点照常复用，服务不得复用为完整结果；普通 completed、低强度及旧任务保持原语义。
恢复前保留标记并撤销旧总结的无限墙钟状态，权限及所有权仍由既有 authority 裁决。

2026-11-17 当前总结流程取代下述 11-16 显式实验和一小时预算说明：新 Trace 任务默认
中强度，LangChain 复核原匹配 → 排除已确认的测试执行覆盖差异 → 其余全部目标丢帧
通过裁片及标准 `--request` 逐帧调用 Codrax → LangChain 只读操作统计和逐帧原文汇总版本。
低强度无 Agent、无版本总结；中强度沿用选中操作策略，高强度覆盖所有原始丢帧差值
大于零的操作（单版本为所有有丢帧的操作）。每个可执行文件同时执行一项深查，操作并发
按去重后的可执行文件总数计算。总结不设墙钟总期限，取消及所有权校验仍有效，报告在“总结中”持续可下载。
原有基线不能因复核不足变成无匹配，只降为参考并撤下旧双帧差异展示；新候选替换及
所需原生 pair 重算尚未支持。临时 SummarySourceInputs 仅借入裁片所需输入并释放，
复用各 unit 既有轻量扫描，不构建整 Trace 事实。当前类图见
[逐帧标准请求流程](operation-framewise-standard-20261116.svg)，契约和验证边界见同日条目。

2026-11-16 共享流水线：普通Trace在200/500ms配置下不再按检测mode限制窗口准入；
共享登记的unverified_trace以同一输入适配函数推导SYS/文本解析提示，提前冻结窗口身份，
内容仍由C++验证。启动、显式Fence窗口和规划探测保持原路径，显式null继续关闭。
预取按挂载轮转但不改计算顺序；帧卡片串行投影只取1个计算槽且不持磁盘写许可，
落盘阶段计算槽计数为0。增加原生阶段/加载lane的线程CPU、墙钟与真实lane数诊断。
严格窗口缺少窗外调度端点时仍给未知证据，不宣称与全量事实无条件等价。
本轮独立视图：[共享流水线类图](08-shared-pipeline.svg)，编辑源仍为uml-model.json。

2026-12-13 共享目录的部署预检、启动授权顺序、登记与任务恢复由 Python 服务层负责。
数据准备状态与当前授权分开投影。详见 [共享输入授权契约](contracts.md#共享输入授权与恢复)。

2026-11-14 共享目录分析提交复用已登记规范路径，冻结输入可用性按实际分配 workers
并行校验；准备目录关联只做词法匹配，导入按父目录缓存最近输入根。复制按首次扫描的
设备号分池，每挂载最多8路、全任务最多64路；容量复用已扫描 size（含0）。完成帧
保持原事务与反压上限，消除重复UTF-8编码并记录编码/SQL/checkpoint分段耗时。
这些属于Python输入IO与运行编排，不修改C++分析规则；现场CIFS与写盘验收尚未完成。

2026-11-13 unit吞吐第一批：按source数授予1—4个计算slot，独立租用版本下载额度，
无工具/有序回调约束时允许ready尾部补位；轻量原生窗口加载不按原文件大小限并行。
不新增Trace/事实副本，部署须配对更新Python和原生库；验证边界见migration同日条目。

2026-11-13 IO第一批（1—3）已接入：checkpoint/报告先在锁外准备并同步，再有门禁发布；
部署配置冻结版本Trace、checkpoint及结果根，计算结果移交有界writer并按设备共享IO额度。
本批不改C++计算、代理双写或证据校验；本机验收与Linux现场验收边界见migration同日条目。

2026-11-13 同名基线线程不再因数量大于 1 整组排除；C++ 复用真实 PID/进程名，并按
来源/PID/TID 独立标注事件和评分。进程归属、线程角色、匹配证据与操作内帧量共同选择，
缺失进程名不以 comm/业务标签补造。详情见 contracts 同日“进程身份与独立线程匹配序列”。

2026-11-13 AOSP/guest 雷达分类在 C++ ScopePlanner 统一完成：只有有效计数超过阈值
（默认 6）为丢帧，其余为正常。MatchingEngine 在事件对应约束后优先有效雷达标记、
较长的已有帧窗口、行为与位置；strict/reference_only 语义保留。详见同日 contracts。

2026-11-12 共享原始采集扫描跳过 eventlog/static/details/log/tmp/components/failjs/pid_info/report
目录子树；prepare 使用独立 limits.prepare_workers IO 预算（默认 8，可设 16），不占分析 workers。
公共内存门禁、路径互斥和取消清理保持；不改变 C++ 计算或分析结果。部署与回退见 contracts 同日条目。

2026-11-12 操作/版本总结按schema清理多余元数据，原预算内最多三轮纠正并允许缺证据补读；
仅对情境归属唯一的混合操作主题自动拆分。耗尽后保留校验通过的部分或明确无可靠归纳，
回执用synthesis_status标明完整/部分/不可用，部分及失败结果下次调用重试，原生分析不变。

2026-11-12 完成帧改为最多 500 行／4 MiB 一批的 WAL/NORMAL 有门禁事务，用户接受
掉电或系统崩溃后丢失最近提交并重跑；原生任务按完成顺序
消费并在锁外回收资源，最终引用仍按原输入顺序归并。默认 prepared_batches 有序行为
保留，工具预算准入、来源完整性和积压保护不变。取消时当前批回滚，已提交批可恢复。
详细边界见 contracts.md“完成帧批量持久化与完成顺序回收”，验证记录见同日 migration.md。
同轮按用户追加要求改为 unit 独立 SQLite 文件及写锁，已有读取器直接读多库；仅完成头
使用任务发布锁，SQLite 最终 checkpoint 在该锁外，旧单库保留只读兼容。

2026-11-11 登记摘要贯通任务提交、Trace 导入和上传复用，取消这四处已有身份文件的全文重哈希。
内部可选参数 registered_digests 复用原 request.sources 和 importer.scan，不新增任务状态；
无登记摘要仍首次计算。详见 contracts.md“登记摘要贯通任务与导入”。

2026-11-11 输入复用按用户约定仅检查可用性与归属，删除 Trace/inode/操作文件在准备
复用、提交、执行、复制、恢复及总结轻查中的重复内容哈希和属性变化拦截；首次摘要与
缓存/恢复标识保留。下载长度、路径权限、解析失败和取消仍检查，报告/检查点校验不变。
详见 contracts.md“输入复用取消重复内容与属性校验”。


本文按日期保留架构演进。相互替代的说明以较新修订及 `contracts.md`、`migration.md` 为准；2026-10-18 的分工、台账和“本周”措辞是历史快照，不代表当前任务状态，也不授权恢复暂停工作。

2026-11-11 inode 接入改为延迟路径提取：准备只下载登记原始采集文件；分析保存原生
source/dev/ino；最终汇总用既有 ijson 按采集来源流式提取命中路径。跳过 dev 0:0 和
/mnt 子树，不提前全量加载或复制字典。具体恢复、过滤与验收边界见 contracts.md 的
“采集组 inode 延迟路径提取”。这属于 Python 输入/展示适配，不改变原生根因决策。


2026-11-10 操作与版本总结改为有界 LangChain 查证归纳：操作保留同类根因的多种情境，
版本优先复用操作总结和已校验引用，完整库存仅用于补查缺口，不再重复调查同一操作或拼接 TOP3。
仅新增一个内存原生帧序列轻查工具，复用既有帧检测与统计；
C++ 保存同源同线程 ±500 ms 标记上下文，覆盖未知不推断空闲或因果。轻查不写派生文件，
不扩展整任务调度。该条取代下文操作 /15 直连、版本 /8 本地拼接的现行说明。
实现、验证与回退见同日 contracts.md、migration.md“总结查证归纳”。

2026-11-09 CPU 执行补充根因统一复用逐函数排他 Running；鸿蒙 UI/RS、GC、网络回调
和混合 CPU 机制以该值准入及排序。阶段耗时只作上下文，原始主根因与等待计量保持；
计量契约及验证边界见 contracts.md 和 migration.md。

2026-11-09 后台帧匹配 API 复用现有数据接入和完整 Trace 分析任务，新增独立提交、
匹配结果 JSON 与汇总 HTML 视图。Python 只投影已发布帧卡片和既有汇总，C++ 匹配、
根因和统计规则不变；这不是跳过根因计算的轻量内核。接口见
`../backend-frame-matching-api.md`，验证边界见 migration.md。

2026-11-04 逐帧 codrax agent 交接修订：每帧复用原生导出，生成帧窗口前后各
200 ms 的独立 ftrace 附件，保持原始绝对时间。有效 agent 根因按普通结论追加，
保留来源、证据和影响口径，进入共用报告与统计；不再统一降为模型候选。
agent 自身未确认或调用失败仍明确保留，不改原生首因或历史完成任务。
本条优先于下文历史“追加为候选”描述，部署须配对重建原生库，详见同日契约。

2026-11-11 共享目录 inode 输入按排序后的源文件集合去重产物，保留逐目录挂接；
DirectoryMaps 在单次运行内按已准备路径共享规范化字典。同一准入原因持续等待每满
60 秒记录 USS、预算及驻留量，预算策略不变。契约与部署回退见同日记录。

2026-11-10 确定性根因语义展示复用既有原生展示投影及组件对象解析；
原始点位、根因身份与计量保留，详见 [展示契约](../root-cause-semantic-display.md)。
本次无新增类关系；结论合并ABI升级到5，需配对发布。

2026-11-10 根因原始事件标记复用已有原生调用引用、有界预览与报告标记；
供给结论使用已有供给条定位，不改变根因规则和唤醒链。详见同日契约。

2026-11-10 鸿蒙雷达取证以ReceiveVsync结束为锚点，按同帧最大skipppedFrameTime
向前回溯，并保留完整回调；原始帧身份和取证范围分开。详见contracts.md同日条目。

2026-11-08 已观测事实分析：未知调度状态只保留逐帧调度卡片计量，不再作为计量、
调查、机制验证、对比、估算、排序、建议或汇总门禁。函数计算资格与marker闭合独立于
调度覆盖；未知时间不补成其他状态。此前要求调度全覆盖的相关条目以本条及contracts.md
同日修订为准，其他事实缺失、身份、预算与取消条件保持。

2026-11-04 前台 codrax agent 调查使用同 profile 的多个兼容可执行文件，按认证用户
有界轮转排队，非阻塞取得任一共享槽位；同一用户一次一轮。仍由 OS 文件锁约束后台及
前台总容量，默认等待接口和原任务预算不变；不新增调度进程、分析任务或恢复重放。
旧运行时回移及 capacity_key 边界见 migration.md，公平性限于单 HTTP app。

2026-11-04 单版本操作丢帧总结补齐：按当前丢帧数量降序选择TOP5操作，复用既有
操作总结和版本本地拼接，每操作详情TOP10、版本TOP3；总览提供查看分析入口。
单版本不显示基线、增量或匹配结论；对比版本继续按正增量选择。仅修改保存事实的
编排与报告投影，原生根因、计数及取证范围不变。

2026-11-04 已完成任务的定点追问新增独立 codrax agent 交接入口。只在用户追问时读取
既有报告索引、原 Trace 引用和保存的帧／线程／原始纳秒窗口；不改变任务提交、原生分析、
报告生成或缓存版本。已有结论作为待核验上下文，调查继续解释其形成原因，不覆盖原根因
和统计。助手仍使用 assistant_model，codrax agent 使用任务关联配置的 codrax.executables
及可执行文件自己的模型配置。实现边界和验收见 contracts.md、migration.md 同日条目。

2026-11-03 帧匹配在已有轻扫事实上增加互斥路由：已有有效关键事件校准的帧只走
严格路径，失败不转兜底；校准不足时只建立同操作参考。跨执行参考只复用原 demand
已接纳的候选，不扩大事件、线程或行为特征提取。参考可复用但观测去重，不计入
严格匹配率，不触发确认性差异调查。契约、部署和回退见 contracts.md、migration.md
的同日“关键事件路由与同操作参考”条目；不代表真实 Trace 或现场验收完成。

2026-11-03 当前操作总结采用LLM辅助分级、重点选择和优化建议；名称、双侧帧数、
影响时长、问题帧数差及证据标签仍由主机基于完整保存事实和既有C++投影确定。
目标与基线影响并列表格展示，版本继续本地拼接各操作TOP3，不额外调用LLM。
操作总结 /15 保留完整基线结论、函数身份与准确配对身份，并明确根因缺失边界；
版本拼接 /8，Fence及逐帧调查的模型路径不变。

2026-11-02 当前汇总展示：版本每个操作最多TOP3，操作详情最多TOP10，标题带影响帧数
及影响时长，各根因展示目标/基线统计。完整保存事实经现有C++整数投影去重累计，
证据仅用真实Vsync ID；每项时长为所含根因时长累计，部分缺失列已知合计及缺失数。
累计可含重叠，不代表帧墙钟或可节省时长。版本仍本地拼接、不调用LLM。

2026-11-02 当前版本汇总改为本地拼接：不调用LLM，不再生成版本全帧JSONL；等正增量
TOP5操作总结完成后，按操作丢帧增量降序、组内P1/P2/P3顺序展示各操作TOP10问题、
建议与证据。失败/缺失明确展示，保留覆盖边界；标题不变。操作/Fence仍直连原配置API。
历史完成任务不自动改写，更新运行包并重跑后生效；下述版本直连记录为此前方案。

2026-11-02 操作总结/7：主要问题从最多三项改为TOP10，分批与合并使用相同上限；
醒目重点仍最多三条，操作选择仍为正差值TOP5，版本/Fence总结仍最多三项。

2026-11-02 汇总改为直连：版本/7、操作/6及Fence总结复用 deployment.assistant_model 的
同一个API、模型、凭据和thinking设置。服务通过worker stdin门禁传入运行时参数，
不写入任务配置、导入快照或原生请求；启动与逐帧agent调查保持原路径。
总结先给数量、基线同类问题、匹配差异和未匹配问题，再突出重点并给分优先级的建议；
配对基线与既有差异完整交接。大输入完整分批归纳，不静默裁剪；最多三次临时失败重试，
共用1800秒预算。细则与回退见contracts.md、migration.md，不代表现场验收完成。
本次类图导出见[直连汇总与保留的agent边界](version-agent-summary-20261031.puml)，
由uml-model.json的同名视图生成。

2026-11-01 完整事实交接修订：版本/6、操作/4使用既有--log完整源和log_query分页/原文查询，
主机先校验字节数、记录数和哈希；模型不再重复shell对账。版本、Fence及操作报告明确
按1800秒执行，即使冻结配置仍写1200；启动/逐帧仍遵循自身配置。日志记录配置值、实际值和代次。

2026-11-01 总结修订：版本/5以主要问题、重点操作、已有根因证据和具体优化动作为主体，
交接已有帧耗时、状态、函数及优化建议。操作/3对已统计正差值TOP5生成解释，覆盖不完整
时明确仅限已分析范围，不因整版不可比而全部跳过；表格显示未生成/未纳入等实际状态。

2026-10-31 操作分析修订：/2共用完整事实读取要求，不再因回答超过1600字符而失败。
总览表格仅保留“查看分析”，右侧窗口展示完整回答并剥离原始问题；版本总结仍为/4。

2026-10-31 总结读取修订：/4 请求附带 header 关键字段原值，要求工具在完整性校验后
继续输出 header 与结论所用事实内容，避免将校验结果等同于业务内容已进入模型上下文。
完整 JSONL 仍为权威输入，旧 /3 总结不复用为 /4；不改变原生规则与统计。

2026-10-31 帧匹配修订：相同操作内取消置信度准入和同分拒配；同分选择最长基线帧，
低分时最长帧兜底。保持已执行操作/交互序次、一对一顺序和可达覆盖，不优化跨帧总分。
具体版本、执行缺失边界、部署和回退见 [接口契约](contracts.md) 与 [迁移记录](migration.md)。

2026-10-31 版本总览总结：仅版本级（能选测试用例）及窗口 Fence 丢帧报告在最终发布时，三档强度均只在总览
调用一次 codrax agent 总结已保存事实。低强度仍不做逐帧 agent 调查；中、高强度
的逐帧规则不变。普通单 Trace、普通对比和启动不新增此总结。总结不重新读取 Trace，不改写原生根因与统计。

2026-10-31 强度策略补充：丢帧中强度将原生原因未明确的目标/基线帧全部交给
codrax agent，低强度不调用，高强度仍全部调用。此约定优先于下文旧的低/中策略。

2026-10-31 cleanup 修订：普通丢帧任务选择高强度时，识别出的目标及基线丢帧均
通过既有原生工具计划交给 codrax agent；取消残差准入与比例抽样限制。原生首轮
根因保留，agent 调查追加为候选证据；低强度保持原生分析，中强度按上述补充策略。

Python 负责业务、运行和 Agent 编排，C++ 负责主要事实查询、匹配、确定性根因和双侧差异计算。本设计首先解决 2000 份目标与 2000 份基线分析耗时几十小时的上线问题，同时为多人开发、分布式计算及长期分析能力演进建立稳定边界。

状态为目标设计 V1，契约修订 v1.1 已补齐评审项，待检视冻结；不表示这些类已经实现。业务已确认 4000 份量级版本对比单机上线底线为 8 小时内，分布式理想目标 2–4 小时。硬件、数据和资源验收配置仍须明确。当前生产行为仍以 [当前实现架构](../architecture-implementation.md)为准；暂停中的 C++ 改造不因本设计自动恢复。

## 2026-10-28 核心功能精简

当前在 `codex/core-only-cleanup` 逐项删除低使用率、疑似高耗时逻辑，`master`
保留裁剪前 `3e230762`。第一步删除两种模式的操作页全链路，只保留丢帧操作归属及
启动；本节修订优先于下文旧页面的历史描述。接口、行为变化和 Git 回退要求见
[当日契约](contracts.md)及[迁移记录](migration.md)。全 Trace 选择性读取尚待后续改造。

第二步删除应用页与根因页的生产、落盘、归并和展示链路，包括资源透镜、根因分类
目录及工作责任摘要。普通/Fence 报告仅保留总览与帧页，独立启动报告和共用帧根因
规则保留。此修订优先于历史的全功能页面设计；并行任务改动在独立工作树之外处理。

第三步删除独立 OH RS 异常帧补充扫描、测量、调查、汇总和报告卡片；应用帧根因所需的 RS 关联证据保留，契约以当日删除说明为准。

## 本轮实施状态（2026-10-18）

本周唯一进度与文件所有权见 [A00 台账](../agent-tasks/sprint-20261018/ledger.json)，
接口以 [首轮 IO](../agent-tasks/sprint-20261018/io-freeze.md) 为开发基准。
现有控制台 jobs 与 runtime 目标架构分开；不恢复独立分析 CLI、Python oracle 或原生分析阶段的旧模型委托。
解释比例不足时交接给 codrax agent 深入分析的产品设计保留，不能将原生阶段边界解释为平台排除 AI。P5/P6 离线演进保留。类图中新业务观测导入标为设计，未声明已经接入。

当前 G00 范围见[五条主线与P1–P6](../agent-tasks/implementation-v2/priority-and-depth.md)
及[实际设计映射](../agent-tasks/sprint-20261018/g00-design-map.md)。丢帧、启动慢、操作响应慢
使用共用确定性内核完成首轮分析；响应入口显式扩展原trace任务，解释比例不足时交接给 codrax agent 继续深入分析。跨范围候选、知识查询、
助手计划/收据为目标设计，UML标明未实施。P4和外围B/T/X/Z/配置重构暂不派发，历史成果保留。

## 阅读与开发入口

新增与修改必须遵循根目录 `AGENTS.md` 及 [实现语言门禁](migration.md#新增与修改的实现语言门禁)：
已迁移职责直接修改 C++；已规划但未迁移的职责随本次需求局部迁移并在 C++ 实现；
未规划进入内核的职责保留 Python。该规则不授权恢复无关暂停任务，也不改变冻结分析输出约束。

- [离线 UML 图册](index.html)：模块总览及七个领域类图，可打开 SVG 放大。
- [接口契约与验收](contracts.md)：输入输出、身份、所有权、错误、性能和安全约束。
- [丢帧／启动源码与点位链路](public-execution-source-map.md)：固定公开源码、发射语义、控制流、现有实现与优化缺口。
- [性能优化六层范式](optimization-patterns.md)：14类范式、86个具体模式，逐项列目标、实施策略、证据、排除条件、代码变换和验证；覆盖单帧到跨版本，仅设计。
- [当前结论逐项映射](optimization-conclusion-mapping.md)：核对公共C++机制、别名、动态族、阶段／提交／未知出口，连接上述模式并标明实际能力缺口，不改变原根因和统计。
- [卓易通／AOSP原生优化方案](../native-optimization-advice.md)：20种共用C++改法；OA2将已有捕获／GPU同步候选接通有外部事实时的二级准入、实际启用位置和变换；未附构建／业务资料仍一级，不代表全部模式完成。
- [AOSP 16 完整绘制链专项审查](aosp16-drawing-source-study.md)：当前研究最高优先级；输入与帧前、View／Compose／列表、HWUI／GPU、Buffer／SF／呈现及独立内容旁路，逐项区分已核源码、规则缺口和设备证据；本轮仅研究。
- [AOSP 16 P1 资源、图形同步和合成事实](aosp16-p1-mechanisms.md)：后续源码核对、共用 C++ 工作解释及优化方向，区分已接通能力和仍待 flow／GPU／目标输出证据的缺口。
- [AOSP／OH／卓易通帧分析流水线](render-pipeline-analysis-design.md)：设计稿；平台流水线、共用角色、阶段裁切与组合、统一根因及待实施验收，不代表已接通。
- [OH 原生与卓易通优先链路](oh-guest-native-frame-chain.md)：OH／卓易通专项入口；OH 命令／直接 Surface 双入口、卓易通直接 Buffer 关联线索、RS 共用调查及窗口长帧策略，仅设计。
- [卓易通 RS 多路径关联审查](../native-guest-rs-link-audit.md)：BufferQueue 成功消费替代点位、DoFlush、硬件提交上下文、Binder 多中转及断点诊断；区分资源释放依赖与逐 Buffer 呈现的剩余缺口。
- [卓易通／AOSP Buffer 背压责任链](../native-buffer-backpressure.md)：共用原生资源等待取证、既有递归子调查、队列释放关联与贡献并集；不把释放线程自动视作整段延迟责任者。
- [Buffer代次与二级归还方案](../native-buffer-release-solution.md)：真实Acquire／Release代次、已有依赖范围内工作及源码／资源效果合同联合准入；保留同一release Fence，不要求提前等GPU完成；缺证据保持一级。
- [按操作、目标内容与呈现判断丢帧](content-target-jank-design.md)：目标集合／需求／呈现准入；Fence 双生产者反查及雷达独立提交观测已局部接入，共用分类 ID；目标可见呈现及正向正常分类仍待完整事实适配，实施边界见 contracts.md。
- [AOSP 内容更新路径](aosp-content-update-paths.md)：RT 自驱动画／动态图像、GL／Canvas／Vulkan、媒体／相机、属性事务／系统动画、sideband／shared、远程内容及 TextureView 输入输出边界；仅设计，列明源码审查深度与待补来源。
- [共同 RS 事务与关联审查](../native-guest-rs-link-audit.md)：普通 OH 帧、Fence 与补充证据的共同关联边界；旧事务选择记录已退役，历史契约保留。
- [图层与呈现实施记录](../native-layer-presentation.md)：OH Buffer 消费节点、标准 Perfetto SQLite FrameTimeline 和显示侧端点验证；普通命令事务缺 node 点位、原始 protobuf 与操作可见性仍未完成。
- [ArkUI 与 RS 源码机制研究](arkui-rs-source-study.md)：状态更新、标脏／布局、绘制命令、RS 场景准备、同步／缓存／合成、节点计数与多应用贡献口径；固定源码、现有实现缺口和后续优先级，仅研究。
- [流水线源码与 Trace 完整性审查](render-pipeline-source-audit.md)：所有宿主／框架的缺口与优先级、已补核的共同身份链和呈现边界，区分源码与实际采集能力；仅设计。
- [流水线续查与设备证据清单](render-pipeline-source-continuation.md)：VSync 交付／模拟恢复、UiFirst、session 首内容、RN marker、Flutter 输入和 Blink 发射；单独列出设备需求与公开研究未完成项，仅设计。
- [DVSync 来源、混合绘制与多显示续查](render-pipeline-mixed-display.md)：扩展检索记录、Flutter PlatformView／Software／Vulkan、UiFirst 消费与离线回退、OH／AOSP 多输出分支与剩余缺口；仅设计。
- [OH Flutter 的 UI—Raster—RS 帧关联](oh-flutter-frame-association.md)：固定移植层源码、HiTrace 点位、帧与 Buffer 身份、渲染模式及关联缺口；仅设计，未接入生产。
- [OH RNOH 的更新—挂载—RS 帧关联](oh-rnoh-frame-association.md)：固定 Fabric／CAPI 源码、实际线程、HiTrace、节点和宿主事务边界；仅设计。
- [OH WebView／ArkWeb 的内容—Buffer—RS 帧关联](oh-webview-frame-association.md)：OH Chromium 点位、帧身份、Surface／Texture 分支和跨输出关联缺口；仅设计。
- [迁移与团队开发计划](migration.md)：现有代码映射、实施依赖和阶段门禁。
- [类图权威模型](uml-model.json)：所有视图复用同一份类型与关系定义。
- [实现验收样例](acceptance-cases.json)：评审要求及合成场景，不是生产测试结果。
- [性能验收配置](performance-profile.json)：业务时限已指定，部署环境字段待冻结。
- [当前内核与过时方案清理](../native-kernel-doc-cleanup-20261111.md)：已删除的独立 RS 方案、旧调查链与过渡迁移计划，以及保留的原生实现。
- [本周 A00–A17 分工](../agent-tasks/sprint-20261018-assignment.md)：正式职责与公共文件归属；不沿用已退役迁移任务编号。
- [当前最小 IO](../agent-tasks/sprint-20261018/io-freeze.md)：现有请求、收据、状态、字段所有权及未实施的新输入合同。
- [唯一进度台账](../agent-tasks/sprint-20261018/ledger.json) 与 [集成门禁](../agent-tasks/sprint-20261018/integration-checklist.md)：分清现有实现、本轮交付和待验收。

图册的命名元素包含接口、服务、实体、值对象和 C++ 模块，不是必须实例化的业务类数量。无状态数值模块可实现为命名空间与纯函数；接口在 Python 中采用窄 Protocol，值对象采用不可变结构。禁止为了图中的名称引入无必要的抽象基类、服务容器或动态插件框架。

- [列表、IO和图片二级方案](../native-resource-solutions.md)：绑定真实原生工作、外部语义输入与源码内容，计算局部通知、重复pread复用和BitmapFactory采样；缺资料仍一级。
- [RS2共享证据接入](../agent-tasks/resource-solutions-rs2/evidence-intake.md)：已有source_contexts显式资料冻结、原生紧凑引用与共用源码核验；实际接入、集中结果与遗留见[集成记录](../agent-tasks/resource-solutions-rs2/integration-results.md)。

## UML 图册

| 图 | 开发范围 | 源码与矢量图 |
| --- | --- | --- |
| 模块总览 | 跨模块依赖和适配边界 | [PlantUML](00-overview.puml) · [SVG](00-overview.svg) |
| 应用与接入 | 请求、授权、准备、任务提交 | [PlantUML](01-application.puml) · [SVG](01-application.svg) |
| 任务运行 | 工作流、工作单元、资源租约、发布与清理 | [PlantUML](02-runtime.puml) · [SVG](02-runtime.svg) |
| 多源事实 | 解析适配、能力、时间映射、事实和证据 | [PlantUML](03-facts.puml) · [SVG](03-facts.svg) |
| C++ 内核 | 会话、索引、匹配、规则、依赖图、差异与投影 | [PlantUML](04-kernel.puml) · [SVG](04-kernel.svg) |
| Agent 调查 | 深化、独立审查、工具、模型和裁决 | [PlantUML](05-agents.puml) · [SVG](05-agents.svg) |
| 代码与演进 | 代码版本、修复建议、回放、影子验证与发布 | [PlantUML](06-code-evolution.puml) · [SVG](06-code-evolution.svg) |
| 历史分析 | 可比样本、跨版本产品、范围、劣化与归档 | [PlantUML](07-history.puml) · [SVG](07-history.svg) |

图中虚线箭头为依赖，虚线空心三角为接口实现，实线箭头为关联，实心菱形为生命周期所有权。数字表达实例关系，不代表调度配额。总览将适配器折叠为端口名称；部署拓扑和调用顺序不应从类图箭头推断。

## 模块职责与依赖方向

| 目标模块 | 语言与责任 | 依赖的窄接口 |
| --- | --- | --- |
| presentation | Web/API 与流式事件展示，不拥有业务任务状态 | application |
| application | AnalysisApplication、MetadataPreparation；授权、请求快照、操作及 inode 信息 | InputPreparationPort、MetadataProviderPort、WorkflowPort、TaskRepository、AuthorizationPort |
| runtime | AnalysisWorkflow、WorkPlanner、ResourceScheduler、AnalysisWorker；持久运行和全局资源 | WorkExecutorPort、ResourceBudgetPort、TaskRepository、KernelClientPort |
| ingestion | AdapterSelection、输入适配和 FactMaterializer；发现、解析、规范化 | InputAdapter、FactStorePort |
| native | KernelSession 与内核模块；共享事实上的计算与决策 | 只读事实视图、预算、取消；不依赖 Python、CLI、Web 或报告 |
| investigation | InvestigationCoordinator 与调查角色；规划、语义理解和审查 | ModelPort、FactQueryPort、KnowledgeReadPort、HistoryQueryPort |
| knowledge | CodeKnowledgeService、RepairAdvisor、EvolutionWorkflow；版本知识和受控演进 | CodeRepositoryPort、ReleaseRegistry |
| history | HistoryAnalysisService；基于已存结果轻量查询 | HistoryStorePort、ArchivePort |
| publication | PublicationService、ReportProjector、RetentionService；提交、展示与清理 | ArtifactRepository、ArtifactStorePort |
| infrastructure | Temporal、数据库、存储、模型、代码仓库及 C ABI 适配 | 实现上述端口，不提供另一套业务规则 |

所有装配放在 composition root，显式构造依赖。不可将完整应用、工作台 Store 或通用服务容器传入分析策略。横向依赖通过窄端口传递，禁止内核向上调用业务服务。角色与访问域来自服务端，不能由模型或客户端自行授予。

## 数据与生命周期

控制面持有请求、任务和租约；存储持有版本化对象；Worker 持有本地读取租约；KernelSession 借用只读列缓冲。父会话关闭前不得释放仍被计算借用的数据。EvidenceRef 是持久定位信息，不是进程内指针。计算槽位、会话驻留内存、本地存储分别记账；工作单元完成不等于全部驻留资源释放。失联容量隔离，节点 watchdog 停止计算并提供释放凭证，不能仅靠提交 fencing 保证资源上限。

工作流、消息队列和数据库事件只保存小描述和 ObjectRef。Trace、函数树、调度状态列、官方工具 DB 不作为消息载荷。跨机器调度传递对象引用，计算节点按亲和性下载或映射；进程内句柄不跨进程、更不跨机器使用。

多个阶段流水执行，工作单元独立租用资源。一个业务执行 ID 是比较的连续性边界，不是全局串行屏障。每个阶段都可与其他执行 ID 的阶段交错，同源计算尽量保持在同一节点和会话，避免不断重开或重复解析。阶段队列按待处理及未消费的实际字节背压；调查选择与预算由冻结计划决定，不受完成先后影响。重试复用预算身份，墙钟截止造成的覆盖限制单独记录。

共享及版本数据先获得清单、操作和 inode 元数据，再按需获取 Trace；同一执行 ID 内按准确操作时间归属。拿不到信息时保留明确的降级层级，不虚构操作或用例。双侧基础测量优先复用权威指标或兼容资产，否则检测；目标问题决定深度取证范围。目标零丢帧不能跳过必要基线测量而遗漏改善；基线未测量不当作零，不输出完整净差。轻量检测若仍需官方解析，其成本计入总时限。

## 规则 机器学习与 LLM

codrax 采用确定性内核与 AI 深入分析协作。`deterministic-native/1` 只标识首轮原生分析策略：版本化 C++ 机制生成可复现的基础结论，匹配使用事件锚点、行为序列和版本化传统模型；对于解释比例不足的问题，交接给 codrax agent 继续深入分析未解释部分。LLM 同时用于离线源码研究、提出可证伪候选和验证计划，以及控制台交互。不得将该策略概括为“只走确定性根因”“非 AI 平台”或“AI 仅用于离线研究”。

同输入、配置、内核、知识版本及冻结预算计划的原生分析阶段应产生一致结论；temperature=0 本身不提供此保证，该保证也不直接外推为 Agent 深化输出逐字一致。当前新任务准入冻结该策略并关闭原生阶段 `codrax/llm/window_llm` 旧委托，不修改已有任务快照和对话助手配置。解释不足后的 codrax agent 交接属于产品设计要求，自动触发与实际链路的实现、部署和验收状态须分别核验，不由此声明已经完成。

交接应包含原始分析范围、已有结论及证据引用、解释比例与计算口径、未解释部分及证据缺口；解释比例不可计算时明确未知，不能当作已充分解释。本文不凭空设定触发阈值。深化调查保留证据来源与不确定性，模型候选不直接计入已确认影响统计。

DeepeningAgent 可以读取确定性结果；IndependentReviewer 首轮只获得原始范围、质量和事实摘要，不获得主路径结论。独立审查使用自己的状态和预算，ToolGateway 按溯源隔离派生历史摘要、缓存回答和同观测结论；先提交不可变独立判断才允许对照。审查发现分歧形成补充取证，不以模型多数票判真。VerdictValidator 对事实、机制、版本差异和收益分别检查可执行条件；引用真实不等于依赖链成立，未知机制保留候选与验证计划。

Agent 默认不阻塞确定性结果发布。后续深化采用新的结果修订与来源记录，不静默改写已发布的主根因和统计。框架会话记忆与任务工作流状态分别管理，不能让两者互相争夺取消与恢复所有权。

## 代码理解 修复建议与自动演进

外部知识迭代先研究清楚导致丢帧和应用启动慢的端到端代码链路，再固化事实、因果
与可执行优化条件。范围包括单帧、跨帧、跨操作、跨用例、跨应用和跨版本；最终
产出必须能指导具体优化和代码修改，阶段解释只是中间证据。执行链路、各范围的
关联／统计边界及方案验收见 [外部优化闭环](external-optimization-loop.md)。

当前 Trace 使用对应构建的组件版本集合 CodeVersion 解释；应用、三方框架、Android 与鸿蒙组件分别定位仓库与版本。最新代码用于观察变化、形成知识与策略候选。代码索引包括符号、调用关系、点位与日志产生条件，不仅是文本向量检索。缺失某组件映射只限制该组件，不误用最新代码或作废其他已知组件。

RepairAdvisor 只在有必要且证据充分时输出 RepairProposal，包含精确仓库版本、位置、修改方向、风险和验证计划。配置或资源问题不强行转为代码补丁；修改源码、创建 PR 和部署修复需要另行授权。

EvolutionWorkflow 自动提出知识、策略或匹配模型候选，经过固定样本回放、独立验收、影子验证和审批后发布。开发样本与独立验收样本隔离，标签和晋级门槛先冻结；兼容不等于更正确。批准绑定内容摘要、评估与门槛，变更后重新验证。知识更新、规则语义更新和模型更新独立版本化，不以一次更新改写旧分析结果。涉密代码及衍生知识继承访问域。

### P5/P6 外部直接迭代（2026-10-16）

公开能力由当前 Codex 对话直接研究、实现和验证：固定公开源码提交 → 研究丢帧／启动
端到端执行依赖链 → 对照生产能力与多范围证据缺口 → 明确机制、可执行优化条件与
反例 → 修改共享 C++ 实现 → 一批修改完成后集中构建、行为对照和性能检查 →
记录源码依据、可落地方案、已实现能力及剩余缺口。无需内部模型 API、
研究脚本、提案导入或另一个 Agent 交接；下述工具入口继续供内部受限环境使用。

直接迭代仍保留独立验收与发布边界，不以开发测试冒充质量批准。运行时不研究源码、
不查询可变研究账本；发布知识与内核固定摘要，原任务快照及首条根因统计不回写。
本轮核对及 ART JIT／应用镜像更新的实际接线见 [外部迭代记录](../external-knowledge-iterations.md)。

### P5/P6 首批实现与运行入口

内部单Git／repo源码根目录的全量研究、冻结commit、断点续跑和完成后增量研究，使用[统一源码研究操作说明](../source-workspace-research.md)与`scripts/research_source_workspace.py`。仅配置源码根目录及内网LLM API，自动生成提案和私有Agent任务包；研究完成不代表代码已实现或获准上线。

首批公开机制包括 AOSP 16 UI/RenderThread 同步等待、渲染状态同步，以及 OpenHarmony 6 UI 布局、渲染任务、RS 事务命令处理，共五类。依据位于 `src/perfsage/knowledge/public_mechanism_baseline.json`，含源码提交、文件、blob、符号与边界；C++ 绑定其规范化摘要。只追加实测阶段解释，不覆盖原始首条根因。公开上游不能证明商业鸿蒙、卓易通或设备构建版本兼容；ProcessCommandUni 不等于反序列化，postAndWait 不证明整个 GPU/送显阶段都阻塞 UI。

`src/perfsage/evolution` 提供只读 Git 对象增量扫描、待研究队列、可选模型研究、持久预算账本。十二个公开仓库入口是覆盖计划，**不代表已完整研究全部代码**。语法点位盘点不等于控制流证明；内部源码默认禁止发给模型，必须由服务端明确开放 internal 域。

项目根目录运行：

```bash
bash scripts/run_capability_evolution.sh init
bash scripts/run_capability_evolution.sh sync-public
bash scripts/run_capability_evolution.sh once
```

配置位于 `runtime/capability-evolution/config.json`。按需设置 llm.enabled、endpoint、model 和预算；密钥仅放 CODRAX_RESEARCH_API_KEY 环境变量或权限 600 的环境文件。配置后后台运行：

```bash
sudo bash scripts/run_capability_evolution.sh start /绝对路径/config.json /绝对路径/credentials.env
bash scripts/run_capability_evolution.sh status /绝对路径/config.json
sudo bash scripts/run_capability_evolution.sh stop /绝对路径/config.json
```

watch 是前台持续模式；start 使用独立 systemd 服务，unit 原文件、队列和账本均在项目 runtime，不修改控制台服务。初次公网同步显式执行；持续更新公开镜像需设置 sync_public=true。未变化 blob 不调用模型，默认每日最多两次研究请求、20,000 预留额度。预留按 UTF-8 字节加输出余量估计，不是任意供应商计费的硬上限。失败和用量未知不退额、不自动重试；报超额后停止当日后续请求。

后台只产出未验证候选，**不自动执行或部署模型补丁**。当前 release 仅为内容绑定的批准记录接口；通用候选编译、独立语料评测、影子晋级与生产部署闭环尚未完成，不能把批准记录当作验证通过。在线普通分析不读取研究 SQLite 或源码 HEAD。

### Luna 提案交接与离线证据门禁

源码扫描之后可以导出增量研究包，交给 Luna；返回完整提案后使用同一脚本导入。以下第三个参数在 import-proposals 中是 JSON 文件，在 start 中仍是凭据环境文件：

```bash
bash scripts/run_capability_evolution.sh export-research /绝对路径/config.json
bash scripts/run_capability_evolution.sh import-proposals /绝对路径/config.json /绝对路径/mechanisms-addendum.json
bash scripts/run_capability_evolution.sh review-candidates /绝对路径/config.json
```

导出文件保存在配置 workspace 的 exports，文件名为内容摘要，不覆盖源码。延迟到下日的预算队列仍可导出给人工研究；默认只导出 public 域，不导出模型配置或密钥。导入通过服务端配置的 repositories 定位本地 Git，核对精确 commit、普通文件 blob、原文和行号；禁止用提案给出的本地路径或分支查源码，也不触发 Git 懒拉取。仓库 URL 必须对应配置 url、可信 origin 或服务端 research_url_aliases；内部源默认不读取，确有需要才配置 research_import_domains。research_export_domains 独立控制导出权限，两者不由模型授予。

合格候选标为 source_verified_pending_behavior_review，只表示源码一致；不表示因果成立、行为测试通过或批准发布。错误证据进入 source_rejected，重复导入按内容摘要去重。代码、修改方向和 code_guidance 仍需 Codex 审查，不能从源码核验状态直接装载到在线 C++。在线分析不读取候选库，本入口不改变已发布机制、配置或任务结果。

通用提案包 schema 为 codrax-mechanism-candidates/1，包含 proposals，每项有 mechanism_id 和 source_evidence；同时显式接受已有 Luna R01 初稿和补充包。每条证据必须包含 repository、commit、path、blob、line_range（单一连续起止行）和 exact_excerpt。源码核验不替代原研究任务包中机制条件、反例、测试与建议的人工审查。

### 内外双实例、单一在线内核（P5/P6 实施边界）

公开侧可采用上述 Codex 直接迭代，内部侧保留 evolution 工具；使用工具时，两侧的配置、源仓库、候选库、预算账本、评测库和发布权限隔离。**不是两套互相覆盖的分析引擎。** 外部主内核承载公开确定性机制；内部扩展只深化获准事实和调查问题，不能重写核心事实、首条聚类根因、任务状态或冻结统计口径。

建议目录分离：`/opt/codrax-core` 为外部发行物，`/srv/codrax-private` 为内部 Git、扩展源码和 Agent 工作区，`/var/lib/codrax-evolution` 为候选与审核账本，独立大容量目录保存 Trace 和结果。外部 ZIP 只更新 core；不覆盖 private、配置、密钥或运行资产。升级采用新目录校验后切换，不在 Agent 正在编译的核心目录原地覆盖。运行任务固定核心和扩展摘要，新发行不改变已开始任务的机制集合。

在线目标调用链：Python 装配引用 → C++ 主分析引擎形成待解释现象 → 按 manifest 的字面点位／事实能力索引选择扩展 → 隔离扩展 Worker 批量处理 IR → 核心验证事实与因果 → 合并追加解释 → 结果投影。一次调用交付一批问题，不为每个函数点位跨语言或远程调用；大型列留在节点本地，IR 只传内容寻址引用。扩展不可用时明确记录未深化原因，主结果仍按既定规则发布，不静默以另一套 Python 规则替代。

只设三个窄组合点：私有事实标准化、批量调查、源码指导查询。内部新增未知业务机制时，使用自身命名空间的 mechanism_id、调查问题 ID、事实引用和关系描述说明解释了什么；外部不必预先枚举业务名称，但必须理解共享事实与关系。遇到核心不能表达的新事实族／因果边，提交接口扩展请求，不能靠自由文本或任意 SQL 绕过验证。

共享边界定义见 [IR schema](../../src/perfsage/evolution/contracts/analysis-ir.schema.json) 和 [扩展 manifest](../../src/perfsage/evolution/contracts/extension-manifest.schema.json)。JSON 是离线与跨进程控制契约，不是逐事件数据格式；同机目标采用只读批量列视图和版本化 C ABI，跨机在 Worker 本地解析相同事实契约。C++ 插件不得传 STL 对象或裸指针跨进程。取消、超时与租约失效必须终止实际子进程并回收会话后再释放资源。

**已实现**：共享 schema 与准入校验、提案源码核验、增量研究队列、预算控制、私有 Agent 任务包和受限验证入口。**尚未实现**：原生扩展 SDK／C ABI、在线 manifest 注册与隔离 Worker 调度、核心因果验证和发布端到端闭环。因此当前内部代码不能仅写好 manifest 就被在线调用；不可将这些定义描述成已接通的插件能力。

### 内部迭代交接流程

1. 在 core 之外初始化 config，设置独立 workspace、repositories 的 internal 域与 private_workspace；两个实例不共用 SQLite。内部实例显式设置 research_import_domains、research_export_domains 和 llm.allowed_domains，缺省不允许内部源码流入模型或导出包。endpoint 只配置批准的内网服务，密钥仅由环境文件引用，不写提案。
2. `once`／`watch` 确定性扫描变化、按 blob 去重并排队。LLM 只研究变化片段；跨文件机制使用 export-research 包补充上下文，不能把切片扫描当作完整语义分析。Qwen 返回 JSON 提案，不返回可直接执行命令。
3. `import-proposals` 核验固定版本源码；审查因果条件、可观测事实、反例与建议。`prepare-implementation` 冻结核心快照和维护人员配置的检查命令，生成 private/agent-tasks 交接 JSON，供 DeepSeek Agent 阅读实现。不假定内部 Agent CLI 参数，也不自动调用其执行代码。
4. Agent 只修改内部仓库的 C++ 计算与薄编排，返回代码、开发测试、机制验证和风险。核心缺少 SDK 能力时返回接口申请；不得造假接口、改主仓、重写预期或自行发布。
5. `verify-implementation` 只在非 root Linux 验证 Worker 上运行维护人员冻结的 argv。要求 core 只读挂载，部署层另需禁网、无密钥、CPU／内存／磁盘及子进程限制；脚本不是完整沙箱。命令有超时和日志额度，环境不继承模型密钥。Agent、验证器、审批／发布使用不同系统身份；config 与审核 SQLite 不授予 Agent 写权限，冻结 argv 的可执行文件由维护者管理。私有源码构建可能执行构建脚本，仍按不可信代码隔离。Windows 本机不冒充隔离执行通过。
6. 通过状态仅为 operator_checks_passed，不是独立验收或发布批准。独立验收集由维护者只读提供，Agent 不可编辑；发布须绑定候选、私有产物、核心、IR、语料与门槛摘要。公开／内部各自批准制品，部署方选择允许组合。完整独立评测与发布执行器仍待实现。

```bash
# 首次配置放在外部发行目录以外；编辑配置后再运行
bash scripts/run_capability_evolution.sh init /var/lib/codrax-evolution/config.json
bash scripts/run_capability_evolution.sh once /var/lib/codrax-evolution/config.json
bash scripts/run_capability_evolution.sh export-research /var/lib/codrax-evolution/config.json
bash scripts/run_capability_evolution.sh import-proposals /var/lib/codrax-evolution/config.json /绝对路径/proposals.json
bash scripts/run_capability_evolution.sh prepare-implementation /var/lib/codrax-evolution/config.json 候选ID
# 在隔离 Linux Worker 上启用 implementation_checks_enabled 后：
bash scripts/run_capability_evolution.sh verify-implementation /var/lib/codrax-evolution/config.json 任务ID
bash scripts/run_capability_evolution.sh validate-ir /var/lib/codrax-evolution/config.json /绝对路径/reply.json /绝对路径/request.json
bash scripts/run_capability_evolution.sh validate-manifest /var/lib/codrax-evolution/config.json /绝对路径/manifest.json
```

### 外部公开能力基石覆盖计划

当前只完成部分公开机制，不足以称为基石完成。公开范围固定为 AOSP 16／OpenHarmony 6.0 及明确列出的三方框架，不承诺“全部开源软件”。[覆盖账本](../../src/perfsage/knowledge/public_foundation_plan.json) 列出 14 个主题、缺口与优先级：绘制送显、IPC、FFRT、GC、锁、调度、启动、输入消息、IO、网络、GPU 媒体、动效匹配、Trace 完整性、三方框架。先研究丢帧与启动端到端代码链，打通多范围诊断到可实施优化建议的纵向闭环，再按影响扩展专项；内部工具链不阻断公开调研。

每个主题交付固定源码位置与 blob、点位产生条件、事实身份、区间语义、机制准入条件、反例和缺证据行为、C++ 决策、独立测试与性能记录、代码建议。扫描完仓库、模型生成提案或源码核验通过都不计为主题完成。不能用新机制强行解释不具备相同观测的旧数据；机制包固定已核验版本，组件版本未知时限制源码定位的确定性。

已补充 [IPC／FFRT 三项研究候选](../../src/perfsage/knowledge/public_ipc_ffrt_candidates.json)：oneway 驱动完成与业务回复区分、FFRT 观测条件、串行队列提交与执行区分；6 处原文按固定 Git 对象核验。原生落地包含 FFRT 执行 Running、单向 IPC 归因拒绝，并以 public_lifecycle ABI 1 从原始 Binder 四端点接通有界上游调查和 FFRT 提交／分段执行关联，见 contracts.md。运行时不读取候选库；驱动完成身份、FFRT ready／terminal 与观测开关证据仍不补造。`foundation-status` 查看覆盖账本，不输出虚假的总体完成百分比。

## 历史比较与结果资产

ResultAsset 保留样本身份、检测及分析版本、测量、决策、证据摘要和质量；ReportProjector 只读取已提交资产。HistoryAnalysisService 默认不创建 Trace KernelSession，不读取原始 Trace，即可完成统计、范围和变化筛选。历史数值计算通过 HistoryComputePort 和薄 LocalHistoryComputeClient 交给 C++ 聚合与影响估计模块；Python 仅管理可比样本、查询和调查请求。读取历史结果列不等于重新解析 Trace。

原始观测、运行尝试、测量修订和解释修订独立标识；同观测重跑不增加分母，内容相同的两次真实采集不因此合为一次。查询固定提交水位与修订规则，报告、图表和导出共享快照；Agent 晚到解释只在新快照可见。

跨产品、硬件和检测规则先经过 ComparabilityPolicy。RegressionInvestigator 从已存双侧摘要提出候选，证据足够时给出解释，不足时请求定向补充调查。可优化空间使用不重复的有效贡献，不把重叠根因简单求和，也不当作实测收益。

原始文件清理后可比较的能力取决于 ResultAsset 保留的信息。证据不存在时明确 evidence_unavailable，不承诺重新加载报告就能恢复原始事实。ArchivePort 可以加载证据包，但不代表永久保留所有 Trace。

## 部署与实现组织

目标基础设施为 Python 应用与 Worker、Temporal 持久工作流、PostgreSQL 控制面元数据，以及可替换的本地／共享／对象存储。历史测量采用分区列式结果，首期不强制引入另一个专用分析数据库。

Python 生产分析路径不实现 C++ 规则的第二套永久逻辑。旧 Python 求解与独立分析 CLI 已退役，不再提供执行 oracle 的开关或默认求解回退。已保存的历史对照、检查点及报告读端继续保留。训练和策略评测允许独立的离线 Python 工具，不进入生产数值热路径。

现仓库 Python 最低版本为 3.8。引入新工作流 SDK 前，先验证受支持运行时和离线依赖部署方案，不能不经确认直接提高安装要求。Temporal 工作流代码保持确定性，解析、模型调用、数据库和 C++ 计算放 Activity／Worker，工作流仅编排引用与状态。PostgreSQL 任务及工作单元提交记录裁决对外状态；启动和取消意图有 outbox，重试先检查提交，发布同时验证所有者、请求版本和取消状态。

长任务分解为有心跳、增量提交和可重试的工作单元，单个进程退出不取消业务任务。记录可获得的退出、OOM／监督器与租约证据，未知原因不猜测。短单元和恢复降低损失，但不是满足时限的替代品。

## 图册维护

`uml-model.json` 是类定义与关系的唯一编辑源。同一类型在多个视图中引用同一份成员，避免图间漂移。接口签名是设计契约，不是完整 Python/C++ 编译声明；其中领域别名和错误条件见 contracts.md。

重新生成需要 Node.js、`@viz-js/viz`，可选 PNG 需要 `sharp`：

```powershell
node docs/architecture-v1/render-uml.cjs --png
```

输出为本地 SVG、PlantUML、Graphviz 和离线图册；不调用外部图服务，不读取真实 Trace。生成器验证引用和接口实现关系，图形渲染由 Graphviz 完成；接口行为仍需实现阶段的契约测试验证。

## 设计产物验证

2026 年 10 月 13 日生成八个视图，类引用、关系和接口实现成员一致性检查通过。离线图册验证八个视图均可切换、图片均可加载，1440、736 和 360 像素窗口没有外层横向溢出，页面无脚本错误。SVG 可放大，PNG 为预览，PlantUML 为同源导出；未使用 PlantUML Java 编译器验证导出语法。

契约修订 v1.1 保持原有模块与八个视图，补齐评审七项及组件版本、性能和长任务故障要求。新增 31 个合成验收场景，设计模型／接口／场景对应的静态测试 19 项通过；图册已按修订重新生成并检查。没有新增目标服务，也没有执行目标业务行为或真实规模性能测试。

这些验证仅覆盖设计模型与图册，不表示目标接口已有实现或 4000 Trace 性能已达标。本轮没有变更生产分析代码、数据库或服务。

2026-11-07 独立图层提示沿用帧根因与总览问题条目。普通帧按独立提交按需关联有界宿主 RS/Fence，实际呈现需完整原始链；同层合并、异层分项，未确认的提交保留帧级调查数据，不写入其他根因详情。契约与迁移细则见同日条目。

2026-11-10 shared runtime update: supplementary CPU causes use function-exclusive
Running and the existing admission floor. The OH-only stage/node/transaction
context collector and report product are retired; historical descriptions of
that product below are superseded by contracts.md. OH object attribution remains
bounded transient query evidence and short text on existing conclusions. GC waits
require observed waiting; Ark GC/JIT execution points reuse existing root IDs.
This cleanup publication is not a local-service deployment or wall-time acceptance.

2026-11-13 IO/compute 第二批：工具链持锁 IO 清理、C++ source 持续补位、最终结果内存证据池已接入；行为边界和验收层级见 contracts.md 同日条目，Linux 满盘现场验收仍由部署侧执行。

2026-11-13 规划热点批次：C++子段计时与保守正则前置、completed frames header复用、单槽批量准入；验证及大unit尾部限制见contracts.md同日条目。

2026-11-14：单槽批量准入改为按 source 数确定最低槽数，不足时等待释放；详见 contracts.md 同日条目。
