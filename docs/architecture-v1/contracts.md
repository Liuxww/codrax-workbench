# codrax 接口契约与验收 V1

## 2026-11-19 Running 段调度优先级

原生缩略图仅在 Running 状态事件附加 `priority_segments`。子段按可见半开区间裁切，
保留 `priority`、`observed_ns`、`source_ref` 和 `source`。只沿用本次 Running 的观测，
切出时刻的记录不计入。缺失为 null，数值 0 有效。文本及 SYS 调度点使用
`sched_switch` 或 `sched_pi_setprio`，SQL 导入使用 `sched_slice` 行 ID。
鸿蒙、卓易通宿主和客体、安卓按各自 Trace 来源与线程取证，展示各自的原始数值。
Python 投影同一时间轴上的毫秒端点。悬浮与点击共用详情，旧结果缺少字段时显示未记录。

## Codrax 单次调用分时预算（2026-11-20 更新）

Python 运行编排统一复用 `codrax_runtime.invocation_timeout_seconds`，在每次 CLI
启动前按固定 UTC+08:00 选择 [09:00,22:00) 3600 秒，其余 2700 秒。预算一经选择
以单调时钟计时，跨时段不调整；容量排队和输入准备不扣此分时预算，已有显式更短
调用/父级期限继续取最小值。单帧配置默认值及最大值为 3600 秒，执行时再取分时上限。
不新增操作或总结总期限，不修改直接 LLM 请求、原生根因、统计、缓存身份或恢复协议。
区间调查因 TimeoutError 结束时不启动第二次尝试；有效回答沿用 partial，否则 timed_out，
其他区间继续。报告及前台入口复用 ProcessTree 的进程树清理，日志记录实际预算和时区。
三平台共用运行策略，不宣称三平台真实 Trace 或 Linux 现场验收已完成。无 ABI 或组件关系变更。

## 2026-11-18：普通 Trace 先发布、全丢帧深查、刷新帧卡片

非版本任务的普通 Trace 不进入操作 TOP／差值筛选。仅高强度走 trace_frame_analysis，
纳入全部已保存的目标侧丢帧（metric_kind=jank、count>0）；中、低强度均只发布预分析，
不调用 Codrax、不创建帧深查待补收据。
保留原生上下文分组仅用于约束裁片和复用区间请求，不用于挑选操作；没有操作统计
仍按保存帧身份调查，不丢弃负差值或零差值所在分组的目标丢帧。

publish_trace 先通过既有 SummaryPublication 发布原生报告，再调用 Codrax，按完成
帧刷新，最终发布完整报告并封存终态收据；unit=frames，total 为实际纳入帧数。
中间刷新失败不终止调查，用户取消仍传播，保存行流最终释放。操作表各行从已保存帧
投影辅助统计。普通 Trace 不调用内置模型复核、操作级深查或版本汇总，也不重新运行
预分析或另扫 Trace 决定调查名单；调查复用既有
有界裁片导出，不构建整 Trace 事实。

overview.trace_frame_analysis 保存 schema=trace-frame-analysis/1、status、total、
finished 与 groups。groups 的作用是保存身份作用域及 frame_comparisons，独立于
operation_comparison.rows 的统计和总结。复用 FramewisePlan 的标准区间请求、自然
语言预分析、原始 Codrax HTML、无正文重试、缓存、容量池及取消；每程序仍为三槽。
相同区间允许多帧共用调查。source/window/facts 导出错误落到关联帧失败项，原生
统计保留。报告 JS 合并两种来源建立同一帧抽屉索引，按钮、筛选和精确帧定位共用，
不得将普通 Trace 结果包装成操作／版本结论。版本任务继续使用原有选择和汇总流程。

## 2026-11-18：普通 Trace 与版本总结入口隔离

`summary_architecture` 选择帧调查实现，不代表任务属于版本分析。普通 Trace 的高强度
保留 Codrax 调查、逐帧展示及渐进发布收据，但不生成版本事实输入、版本汇总或版本
汇总重试；准备失败只标记调查失败，不能生成伪版本总结。版本总结仍要求
`report_summary_scope=version`、版本类型的 prepared local tools 或既有版本采集来源；
单版本批量任务不要求有基线。Fence 的专用总结与启动任务排除规则保持。
本次修正的是 Python 任务范围判断，不修改 C++ 预分析、帧匹配或事实提取范围。

当前入口同时暂时跳过模型匹配复核（保留实现）；原生匹配候选及严格／参考属性直接
用于 Codrax 调查，投影不撤销原生差异结论。保存 skipped_native/native_saved 标记，
操作缓存绑定此跳过策略；逐帧调查和版本任务的最终汇总照常执行。

## 2026-11-17：总结最终发布缺失时的显式恢复

原生分析成功或服务任务被标为 completed，不能单独证明新总结已经完成。
`summary_publication_pending(manifest, result, marker)` 只对新 framewise 架构、非低强度、
符合既有 `_eligible` 条件且非派生 case receipt 的运行生效；缺少对应 run_id 的
`terminal_published=True` 收据即待补总结。旧架构、低强度及不适用任务不改变完成语义。
该判定是保存元数据的状态解释，不新增 Trace 查询或根因规则。
总结专用恢复只在保存结果为 succeeded、源快照无错误、分析指纹与当前冻结输入一致、
`completed_kernel_matches` 通过且帧卡 schema 精确匹配时生效。`ResultReader` 先读元数据，
再按原顺序逐条完整读取 findings，使用现有 `JsonRows` 在第一次渐进发布前完成临时磁盘
快照。随后复用 `AnalysisContext/publish_trace` 补总结，不进入 `run_trace` 或原生 unit
continuation；原根因、计数、匹配、半开窗口和历史元数据保持。验证不通过及普通完成任务
沿原路径；取消和所有权仍逐行检查，临时行流始终释放。
同模块 `summary_run_pending(run, *, capture_case_receipt=False)` 负责受控运行目录的
元数据读取；服务层 `incomplete_summary(store, job)` 委托此边界，不复制判断规则。

显式恢复必须保留待补标记，先置 `stage=native_resume, summary_unbounded=False`，
防止沿用上次总结阶段的无限墙钟标记跳过原生阶段预算；反复中断仍可再次恢复。
Facade 仅在显式 resume 且待补总结时越过 completed 快返；原生检查点仍按原身份、
源校验和预算规则复用，不因补总结重算或扩大半开取证区间。服务复用索引不得把待补
总结作为完整结果交付给另一任务。

仅在受控本地元数据足以证明待补总结时，completed 任务才开放专用显式 resume。
动作列表只作展示，执行端重新校验权限、项目、当前 attempt/status、绑定的 engine_run_id
和待补证明；必要元数据缺失不能作为放行理由。任务 authority 的
`allow_incomplete_summary=False` 仅接受可信调用方显式传入 `True`，仍走原状态比较、
控制版本及 outbox，不绕过取消、
租约、所有权或原生兼容校验。最终发布收据只能由当前所有者在发布成功后写入；
错误 run_id、损坏或缺失收据不能冒充成功，也不能单凭这种错误扩大恢复授权。

## 2026-11-17：当前总结流程与历史兼容边界

本条取代下面显式协作实验的默认路由、代表帧分流和 3600/2700 秒预算描述；旧章节
仅说明历史冻结任务及显式实验，不代表新任务行为。新 Trace 任务携带
`summary_architecture=langchain-framewise-codrax/1`，默认中强度。低强度仅输出原生
辅助统计，不调用任何 Agent，也不生成版本总结。中强度复用既有选中操作策略；高强度
处理所有原始 `frame_count_delta>0` 的操作，单版本则处理全部有丢帧的操作。总览排序、
颜色和原生首因/计数继续使用原始差值，不用排除执行覆盖差异后的值改变排序。

入选深查的操作读取保存事实及匹配候选，排除已确认的测试执行/操作覆盖差异。
当前入口沿用原生匹配。其余全部目标丢帧提交 Codrax，不能再只挑代表帧。原本有基线的帧必须保留
该基线；不充分、无对应等意见只能将原候选降为 `reference_only`，仍提交双帧差异
问题并说明对应限制。原本没有候选的帧才提交单帧问题。两类提示词分别携带保存的
预分析事实，使用既有导出器裁片及当前编译程序标准 `--request`，不要求私人合作协议。
无有效正文重试一次，之后明确标记分析失败，其余帧和操作继续生成结论。

完整操作工作流并发数取待总结操作数与 `codrax.executables` 总槽位数的较小值，
取消固定五并发上限；总槽位按既有容量身份去重，每个独立程序三并发。Codrax 深查
继续通过共享槽位锁和低负载优先调度使用全部程序。操作选取规则不变。操作、逐帧深查、LangChain 调用和版本
汇总均无总结墙钟期限；仍保留用户取消、租约/所有权校验、瞬态错误有界重试和工具
调用次数约束，不把无限等待等同于无限重复调查。任务进入“总结中”后沿稳定下载入口
分阶段刷新报告；中间刷新失败保留已发布报告，不中止调查。最终报告发布成功后才完成。
阶段快照仅为本轮实际选中且尚无结果的操作投影 `pending/generation_in_progress`，显示
“结论生成中”；已有原文持续保留。最终成功、部分失败、失败和取消显示对应终态，
低强度及未选中操作不能冒充正在生成。该临时展示元数据不得覆盖原生事实或最终输入。

操作对比表中每行均基于保存的帧事实生成「辅助统计与快速分析」，覆盖优化、持平和
劣化操作。该报告投影适用于鸿蒙、卓易通和安卓的已保存证据，沿用各平台的事实和覆盖口径，
无需调用模型或 Codrax。未入选深查、深查等待中和深查失败时可从
`operation_comparison.rows[].operation_statistics` 查看统计。
完成逐帧调查的操作沿用同一统计投影并附 Codrax 原文。版本总结由 LangChain 只读
已入选操作的辅助统计和逐帧 Codrax 原始回答，
不再次导出 Trace 或深查；说明问题、影响和证据限制，按影响从高到低输出。失败结果和
缺失覆盖显式保留，不将样本解释扩展成全量已证实根因。

帧页按精确目标身份/别名投影已验证复核，原生 findings 不改。有基线时只保留/降级原
候选；降为参考时撤下旧 pair 差异正文、比较表和联合测量，保留两侧独立事实及基线。
原生匹配计数标为预分析口径，卡片/筛选使用复核投影。新基线候选替换仍未支持；实现时
必须接入有界原生 pair 重算与缓存身份更新，不能改标签或继续使用旧 pair 结论。

`SummarySourceInputs.borrow` 每次只借入一个目标及至多一个基线来源，复用既有
acquisition owner、source preparation 和清理链。借入只服务有界帧裁片，结束/失败/
取消均释放；原始 text/SYS 可直接导出时不为每帧复制整 Trace。操作级事实沿用各
unit 已完成的轻量扫描和保存统计，不新建扫描器，不恢复完整跨帧代码，更不构建或
交付整 Trace 事实。后续补充取证必须声明源、线程、半开区间及范围上限。

## 2026-11-16：共享 ftrace 文件名时钟兼容

共享目录接收 `hitrace` 直属 `.sys` 和 `.ftrace`（大小写不敏感），辅助文件和剪枝规则不变。
C++ `unit_clock` 与 Python `trace_clock` 同步兼容 `.ftrace` 的
`xxx_YYYYmmddHHMMSS_xxx.ftrace`：唯一、有效、两侧下划线分隔的14位日期为北京时间。
带 `@` 的名称继续只解析 `@` 前日期，不借用后缀或目录名；多日期、无效日期不产生锚点。
显式 Trace 时钟同步仍优先；否则沿用首个原始事件锚定及半开操作区间，不改写事件时间。
准备阶段冻结的 `capture_name` 优先于本地下载路径，兼容哈希文件名。
时钟语义身份为 `filename-first-event/3`，防止复用旧版缺少锚点的分析结果。

## 2026-11-16：共享Trace窗口准入、挂载交错与阶段许可

普通kind=trace且非planning_mode的请求，在既有frame_fact_window_ms=200/500配置下，
所有检测模式使用相同原生目录/窗口入口，不再限定frame_duration/jank_event_sync。
仅原生SYS与文本格式适用，启动、显式fence-gap及规划请求保持原路径；不改写旧冻结
配置，不覆盖显式null，不把Trace Streamer数据库等不支持格式静默当成原始Trace。
source_preparation.native_raw_format只对登记的unverified_trace按.sys/.ftrace/.systrace
后缀提供解析提示，不读取或证明内容格式。早期准入和准备资产复用同一函数，避免请求
身份在缓存检查后才增加窗口字段；source描述符、登记身份和原始摘要不改写。

声明的PresentFence适配事件是目录范围选择所需事实。C++ SYS/text/Builder的轻扫准入
保留这些明确声明的事件，复用既有事件解析与检测，不开放任意新事实族。否则普通Trace
的present_fence模式会在轻扫阶段丢失自身范围。正式窗口仍用既有strict-event-time/1，
不恢复窗口外完整payload，不伪造调度carry-in。窗口内无完整调度端点时可产生未知证据；
扩大模式准入是本次明确行为变化，不声称与旧全量解析在所有Trace上输出相同。

WorkingSetPrefetch仅将needed unit的获取顺序按首个source的扫描设备号轮转，各挂载
内部保持原顺序，首个待获取unit仍先进入。含多个挂载的unit仍一次提交其全部sources；
不拆unit，不修改调用方jobs、source顺序、用例比较作用域或最终引用顺序。原2*workers
前瞻、每挂载8路/全任务64路、空间、失败保留、取消和排空约束不变。空间不足仍可限制
实际活跃挂载，不能保证任何预算下都同时填满四个挂载。

帧卡片Python投影复用complete_compute.reacquire(maximum=1)，不占原多source计算
额度，不持disk_writer。标记学习写入与结果保存分别使用既有磁盘门禁；完成帧/检查点
写入的unit_phase workers=0，表示不占计算许可。Future、结果内存、源文件和有序回调
仍保留到持久化/消费后释放，不能用取消unit驻留上限来假装提高CPU并发。

诊断新增frame_fact_route（配置模式/实际窗口/格式/工作副本数）、native_source_load
（逐lane墙钟、线程CPU、Linux主缺页/块读次数和local_copy标识）、native_thread_work
（当前调用线程阶段CPU，明确不含子lane）、native_scope_lanes（源lane数、授予/实际
lane workers）以及native_source_admission（原文件size、解析预算权重、1GiB超限串行）。
Windows仅提供线程CPU，缺页/块读为-1；Linux指标待现场验证。local_copy只表示工作副本，
不证明部署的副本目录位于本地SSD；块读次数也不能单独证明CIFS等待。输出仅stderr，
不增加监控线程、全局状态、分析字段或C ABI。41许可不等于41个活跃CPU核。

C++内部load/measure/investigate/projection阶段目前仍共享同一unit执行许可，未实现
跨语言的动态阶段许可交接。investigate按源并行只在既有profile/预算条件满足时生效；
其余串行段是否是现场5.3核的主因，须用新日志验证。本轮不据日志采样直接修改运行中
内核并行额度，也不声称已完成所有原生串行阶段的槽位回收。

部署需要本轮Python与新DLL配对，无数据库迁移；新任务获取新路由，旧冻结配置不重写。
原生实现身份变化仍由既有严格恢复门禁处理，不将旧全量任务结果冒充新窗口结果。
回退使用原配对运行包；本轮不部署、重启或推送，保留其他在途改动。

## 2026-11-16：HTML 下载复用发布文件

Workbench HTML 下载在权限、受控路径和既有 SHA-256 校验后直接使用 FileResponse，
不读取分析 JSON、不查询链接配置、不渲染报告。Trace 打开链接投影及启动报告请求内容
清理提前到 publish_job：复用原投影规则，在数据库写事务外流式准备并同步临时 HTML，
索引针对最终内容构建；权限、attempt、取消状态复核通过后替换正式文件并登记摘要及
文件身份。准备失败或发布被取消时清理临时文件，保留原生成 HTML。

下载内容冻结在发布时的链接配置；后续配置变化不修改已发布文件。旧报告也直接下载
已登记 HTML，不在请求内自动补投影。在线阅读保留原动态投影。没有更改跨语言接口、
分析规则或类间接口，UML 类图保持原状。部署更新 workbench/artifacts.py；旧任务若需
应用新的链接配置须重新生成并发布，回退使用上一版 Python 发布包。本轮不自动部署。

## 2026-11-14：共享输入元数据 IO 与多挂载复制

输入接入和运行编排继续由Python负责。frozen_inputs复用_input_results，按job projection
的allocated_workers有界并行执行登记描述、授权、alias和可读性检查，再按原清单顺序
投影任务角色。新增frozen_inputs阶段日志，复用PhaseProgress记录真实完成数和等待时间。
resolve_relative对根及全部路径组件逐级lstat拒绝符号链接/reparse point；relative_parts
拒绝绝对路径、盘符和父级穿越后，不再额外resolve同一路径及根。安全检查不跨任务缓存。

for_analysis仅对准备清单的已登记路径和目录关联键使用absolute，不重新遍历祖先；
registered_input_path复用登记摘要键或file_identity上下文中的规范路径，未登记入口
保留resolve。Trace提交的登记文件类型检查及执行前可读性检查使用标准线程池和现有
bounded_results并行完成，保留目录替换拒绝、读取失败、工具摘要校验和原冻结身份。
create_run跳过immutable已登记文件的重复目录类型查询，以目录集合和逐父目录缓存
匹配最近输入根；目录选择复杂度从源数乘根数改为不同父目录数乘路径深度。

WorkingSetPrefetch按首次扫描file_identity.fingerprint[0]的设备号区分挂载，不为分池
查询挂载或重新stat。每挂载使用标准ThreadPoolExecutor，最多8线程，全任务最多64；
超过64挂载时共享部分executor，缺少设备号的旧清单保守按路径anchor合并。多个登记根
位于同一设备时不增加该设备并发。仍保持原有用例前瞻、空间驻留预算、取消、失败保留
和drain后清理。_weight优先size_bytes（0有效），其次扫描fingerprint[2]，仅缺少两者
的旧描述符才stat。SourcePrefetch的内部_shutdown_pool钩子统一排空适配器拥有的池。

完成帧持久化只消除每行第二次UTF-8编码，JSON字节与SHA256、事务、发布门禁及恢复
格式不变。completed_frames_io区分encode_s、batch_write_s、close_checkpoint_s、
total_s和thread_cpu_s；原有队列日志区分估算、准入等待、调度等待和写入。未扩大反压
队列、writer数量或延长超时，不以累计并行阶段耗时推算任务墙钟时间。

本轮源码等价别名加入既有resume_compatibility精确哈希组（含LF/CRLF），不更改分析
缓存版本。执行恢复只查询历史身份是否命中，命中即停止枚举，避免为新增源码别名先
构建完整笛卡尔积；未命中仍精确拒绝，旧完整枚举接口保持。相关契约与类图同步。
不跨准备/分析阶段持久缓存文件可用性或授权结果，不因复用清单忽略新一轮接入的发现。

部署：沿既有配对运行包流程更新本轮Python文件及兼容策略，使用匹配原生库，无数据库
迁移；仅对更新后的新执行/恢复生效，不中断现有D状态内核调用。回退只逆向本轮增量，
保留主工作区其他未提交修改、现有数据与报告。本轮未部署、提交或推送。

## 2026-11-13：部署门禁的owned模式传输修复

异步checkpoint路径会为Fence与启动unit调用execute_owned；原C++入口仅接受trace，
导致部署fence_window门禁报invalid owned analysis request。Owned传输现复用execute_unit的
完整请求校验，支持既有trace/fence-gap/startup三种kind；schema检查及planning_mode排除保持。
原生决策、来源/attempt/预算/摘要校验、checkpoint格式和owner关闭责任不变，无新增落盘。
部署须配对重建原生库；只更新Python或继续使用旧.so不能修复该限制。新内核身份不静默兼容旧任务。
回退使用上一成套source/native发布。实际门禁Fence场景及行为对照记录位于
G:/codrax_test/validation/owned-mode-hotfix-20261113/；本机验证不等于Linux部署现场验收。

本轮主工作区原生构建完成，99项相关回归通过，包括实际部署Fence场景、三种kind的完整结果对照、
部分/完成状态恢复、心跳、取消及清理；原生构建收据/符号门禁通过。两项旧流式等值测试在旧库复现失败，
现有部署严格比较器验证业务一致，仅允许既定runnable-contention非负计时值不同；未修改冻结期望。

## 2026-11-13：unit吞吐第一批

版本Trace下载使用独立download_workers总额度，默认max(8, workers)，可显式配置；
Scheduler在同一既有派发边界同时授予CPU和下载额度，按CPU份额分配下载额度并限制总和。
授权、取消、启动失败及进程退出沿用原任务生命周期，无新增租约文件或调度数据库。
活着但无法收养的旧恢复进程未登记下载额度时，保守占用全部下载额度；本地输入不受该额度阻塞。
任务projection记录allocated_download_workers；旧直接调用未登记时保留原CPU大小下载并发。
此额度只覆盖版本Trace下载，准备元数据与既有共享文件复制额度不变。

SourcePrefetch仍只接纳2*计算workers个unit，字节额度不变；协调线程覆盖同一个前沿，
实际source传输受独立下载池限制。控制数据库读取在预取状态锁外执行。
未启用工具、on_unit及on_checkpoint回调的既有unordered路径允许ready尾部使用空闲计算额度，单CPU路径也适用；
工具路径继续保留原顺序约束，本轮不拆工具准入、计算或完成线程池。

计算需求按ceil(source_count/4)分档，最多4、且不超过作业CPU授予；有富余时仍填充小批次的
原生source并行。minimum_slots防止多源unit在额度不足时被降成1后一直执行，未开始前等待额度。
不做运行中扩容，不拆分业务unit；最终引用/指标顺序、错误优先级、取消和清理规则保留。

C++仅对catalogue-only及_frame_fact_ranges窗口路径不再用原文件大小计入1GiB解析并行窗口；
最多4路、CPU授予、原有输入/事件/记录预算以及读写路径冲突检查均保留。全量解析路径仍用1GiB。
该路径原来就不persist_recovery，本轮不新增事实缓存、Trace副本或结果中间文件。
正常原子输出与必要控制元数据沿用现有路径；并发可能改变瞬时暂存占用，不扩大预取上限。

部署需配对更新Python调度/接入和原生库；新原生身份不默认为旧运行可恢复。回退恢复上一配对发布。
工具调用仍按原顺序准入；结果writer与最终报告门禁沿用已发布IO批次，不在本批重做。

## 2026-11-13：IO与计算协同第一批（1—3）

本批仅实现发布锁缩短、多盘路径和有界writer；不含代理去双写、工具准入解耦、
C++ source持续补位、数据库格式/摘要删除或压缩。分析事实、预算和校验规则保留。

- checkpoint使用同一临时文件：编码/长度与SHA计算、flush/fsync、reference准备均在任务发布锁外，
  锁内重新核对取消/所有权后rename；短写、摘要、来源/attempt和continuation校验不变。
- 最终JSON和报告在结果所在文件系统内准备，文件与目录清单在锁外准备，锁内发布并登记状态；
  不复制大文件。render节点在第一次结果写入前置为完成，省去原元数据更新的整文件重写。
  多文件发布与既有实现一样依赖任务状态门禁，不宣称多文件系统事务；取消不得登记完成。
- deployment.storage接受traces/checkpoints/results绝对根，以及writers_per_disk、queue_units、queue_bytes。
  CLI --workspace仍放控制盘，service.sqlite、进度、服务日志和window_task租约catalog留原位。
  results承载实际执行目录、completed-frames、最终结果/报告；checkpoints承载native-unit-checkpoints和
  native-planning-results；traces承载版本Trace临时目录。分析stage catalog和events随执行目录存放。
- 路径按workspace/run命名空间隔离，任务payload和既有import/mode元数据冻结布局。没有目录symlink、
  没有自动旧数据搬迁、没有跨盘rename失败后复制的回退；新任务使用新Trace根，显式删除覆盖旧、新目录。
  读取、输出计量、删除、保留策略及结果归档/恢复同步支持外置目录，原有边界与摘要检查保留。
  其他共享Trace工作副本、转换缓存仍随执行目录；本批traces根只接入版本Trace下载。
  _runtime_storage只存运行布局，在native request/reduce边界排除，不改变业务分析指纹。
- 标准线程池接收已计算结果，Future移交资源所有权；计算额度全部返还，writer另取按物理设备共享的
  文件锁额度（工作台跨任务/进程共用控制目录，默认每设备2路）。额度等待发生在数据库和发布锁外。
  队列默认4个unit/256MiB Python对象估算；一个超大对象可独占，opaque native owner占整个字节额度。
  正在计算或等待移交的结果另受计算线程数和原USS准入约束；不是整个进程的严格内存上限。
- 队列满时只在内存中反压，不新增spool。失败/取消停止准入，排空所有已转交任务并close原生owner；
  不取消拥有资源的writer Future，原生结果成功持久化后才回收输入。无法强制中断内核中的fsync。
  有序on_unit/on_checkpoint回调在原case线程上等待写入后执行，不占writer线程或磁盘令牌；
  取消时先排空已移交的writer再退回case，避免跨池等待或提前retire。回调耗时仍计入unit时长。
  原始输入仍受既有预取前沿约束；完成顺序改变可能提高瞬时驻留，不新增Trace/结果副本。
- 跨语言分析接口/内核无改动；本批属于Python运行编排与发布职责，复用实际原生ABI验证线程移交。

配置示例（根目录需由运维预先挂载并确认设备/容量；路径名不同不保证物理盘独立）：

```json
"storage": {
  "traces": "/data/codrax/traces",
  "checkpoints": "/data_ext/codrax/checkpoints",
  "results": "/data_ext2/codrax/results",
  "writers_per_disk": 2,
  "queue_units": 4,
  "queue_bytes": 268435456
}
```

部署须先停止旧worker，配对更新本批Python代码，再配置已有挂载根；不在本批自动重启服务。
布局配置持久化后拒绝静默改变（含额度），变更须停机显式迁移；旧运行的源码身份不默认为兼容。
单目录full backup遇到外置根会明确拒绝，须对控制目录和各数据根做配套备份，避免生成遗漏产物的“完整备份”。
回退需停止writer并恢复原代码及匹配的配置/路径映射；已外置任务不能仅删配置后按旧路径运行。


## 2026-11-13：进程身份与独立线程匹配序列

本条取代下文“基线同名线程必须唯一，否则整组拒绝”。C++ matching_demand 保留同操作、
同实际帧类型下合格的同名线程；已知进程名完全一致且线程角色一致时，也允许线程 comm
不同。使用 Store::process_id 与官方导出的 process_names，缺失字段为 null/unknown，
不以业务应用标签或 comm 冒充完整进程名，不要求跨 Trace PID/TID 数字相同。

身份以来源、PID、TID 隔离。事件标注、动画上下文和 match_frame_population_impl 的
时序特征/单调配对均按独立线程序列计算；不同 Trace 的相对时间不再拼成一条序列。
每个来源使用自身已绑定操作的起点计算相对时间，不能借用其他来源的最小时间原点。
跨序列比较已产生的帧候选：进程名一致优先、线程角色一致优先，再沿用关键事件、雷达
标记/时长（适用时）、行为评分；操作内帧量作为同等证据的辅助排序，最后用位置和稳定
来源/线程顺序决胜。偏好不整组删除其他合格候选。目标为工作线程时优先匹配工作角色，
不无条件选其他进程主线程。跨线程同名帧也保留不同帧键和原始引用身份。

同一目标在任一合格序列已有 strict 校准时，不用其他序列 fallback 覆盖；已选 strict
基线帧不再被后续目标序列占用，reference_only 可复用且不占严格容量。操作/时间绑定、
交互兼容、原始首因、窗口范围、取消和参考统计语义不变。本条只扩大旧唯一性规则误排除
及同进程同角色的线程候选，不恢复无操作或跨帧类型的任意配对。

匹配业务行增加 target_thread_identity/baseline_thread_identity：source_id、process_id、
process_name、thread_id、thread_name、thread_role；独立于可选审计裁剪。可选帧引用同步
携带这些维度，算法审计标明 sequence_policy 及两侧序列数量。不新增 C ABI/配置/状态；
帧卡片及后台匹配 API 只透传原生保存身份，不在 Python 重算；旧卡片不补造缺失身份。
Python 仅将分析指纹升级为 exact-operation-thread-event-routing/9-independent-process-thread-sequences。
配套原生库/指纹代码发布并重跑生效；旧报告不改写。回退成对恢复上一版库及指纹代码。

## 2026-11-13：雷达正常帧与基线选择

本条取代下文 AOSP/guest 雷达模式“无计数保持未知并拒绝参考”及参考路径仅按行为排序
的旧约定。`jank_event_sync` 中只有已关联有效雷达计数严格大于阈值（默认 6）的帧为
丢帧，其余已发现 AOSP/guest 帧均为正常；缺标记、无效计数和阈值内计数不按耗时升级。
C++ ScopePlanner 在检测完成时统一写入 FrameDirectory，目标、基线、操作计数和匹配
复用同一分类。来源加载失败不变成正常，Harmony 雷达及其他检测模式不变。

在既有操作、线程、帧类型和事件兼容边界内，雷达候选按关键事件等级优先，再按有效
雷达标记、已有匹配窗口时长、行为分数、相对位置和稳定顺序选择；计数为 0 或 ≤6 的
有效标记也有标记优先级。无效计数不提供该优先级。候选展示与最终 strict/fallback
选择共用 C++ 排序函数。严格路径保留最大可达覆盖、单调一对一；参考可复用且不抢占
严格容量。没有校准仍为 reference_only，不计严格匹配率，不触发确认性差异调查。
现有计数/onVsync/前帧结束窗口、首帧缺窗语义、首因、预算和取消边界不变。

无新 C ABI、配置项或结果状态；可选算法审计新增 candidate_preference。
分析指纹更新为 exact-operation-thread-event-routing/8-radar-normal-marker-duration，
解析与事实缓存版本不变。配套原生库与 Python 指纹代码发布并重跑受影响任务；旧报告
不原地改写。回退时成对恢复上一版库及指纹代码，不复用本版分析检查点。

## 2026-11-12：完成帧批量持久化与完成顺序回收

帧卡片summary_context只绑定对应observation已保存事实；渲染回退借用的其他视图上下文不能
冒充该引用的事实。部分恢复不得修改缓存记录；旧可见结论及新增上下文分别逐字段核对。


本节替代旧契约中“逐帧事务提交”和原生任务“必须有序消费后释放”的约定。
completed_frames.save 在任务发布锁外逐行验证、编码及摘要，以最多 500 行或 4 MiB 编码载荷
形成一批；单条超过字节上限时独立提交。每批在该 unit 写锁内执行一次事务，
使用 WAL/NORMAL，保留 30 秒 SQLite busy timeout、初始化门禁、身份及校验格式。
批内检查取消，取消或 SQL 失败回滚当前批，已提交批继续可恢复；最终完成头仍最后提交。
初始化和完成头不计入帧批事务数；日志记录帧批数及最大锁等待、持有时间。
这是批次恢复粒度的显式变化，不改变已保存行的复用资格或原生根因、统计和缓存版本。
用户明确接受失败后重跑，因此不保证掉电／系统崩溃后最近提交的帧批或完成头仍可恢复。
普通取消、事务异常与进程退出仍按 SQLite 事务及校验规则处理；不扩大为 OFF，不关闭
检查点校验，也不把缺失／不完整结果当作成功。该条同步替代历史 FULL 持久性要求。

新写入按 unit 分库，位置为 completed-frames/<sha256(unit_identity)>.sqlite，不合并总库。
每个 unit 复用 PublicationGate 的独立文件锁，覆盖整个 save、连接关闭及最终引用生成；
不同 unit 可并行写，同 unit 不能交错写。完成头在 unit 锁内先插入尚未提交的事务，
仅最终权限检查与 COMMIT 取得原任务 publication guard；拒绝发布则回滚完成头。
该私有 unit 事务不访问其他 unit 或工作区写事务，避免形成反向持锁等待。
保留租约／代次／取消的发布校验；调用方不得在外层持有任务发布锁再调用 save。
锁顺序固定为 unit 写锁到任务发布锁，其他任务发布路径不获取 unit 锁。
帧批仍用 SQLite 默认自动 checkpoint，完成头暂时关闭本连接自动 checkpoint，使最终
checkpoint／连接关闭发生在任务发布锁外。不新增 checkpoint 线程或手工 WAL 搬运。
日志分别记录 unit 写锁和任务发布锁等待／持有时间，并拆分完成头准备、取消检查、
COMMIT、锁释放及当前线程 CPU 耗时。提交的磁盘 I/O 仍不能保证硬实时取消。
心跳使用独立进程及 catalog SQLite，不取得任务发布锁；取消 API 仍取得该锁。

CompletedReportSource 按引用直接读取多库，连接缓存与输入序保持；导出仅接受当前 unit
确定的分库路径或旧 completed-frames.sqlite，经既有路径／SHA 校验交付独立 SQLite 对象。
关闭写连接后才返回引用，CAS 不复制活动 WAL。旧单库保持可读，不迁移或重写既有结果。

prepared_batches 新增 ordered=True 可选参数，默认保持原有序调用契约。
原生组合入口显式使用 ordered=False：消费已完成任务，消费者在调度锁外执行 release/retire，
仅成功清理后归还 pending_slots 和驻留计数；不能仅凭 future 完成提前退还积压权重。
最终引用及 stage_metrics 按原 job 序号返回，工具预算准入和回调执行位置保持。
可见计算失败停止新准入，并按尚未消费的已准入任务输入顺序等待、传播错误；已消费的
后序成功任务不会重新释放。取消／清理失败仍先停止准入，再排空和逐一清理，保留主要错误。
既有容量、内存、原始字节、来源完整性、release_safe 和共享缓存串行保护继续生效。

SourcePrefetch.release 由完成消费／最终排空的单一所有者调用，退休等待及文件删除移到
预取锁外，完成后再在锁内退还额度、移除描述符和通知准入；退休失败不退还额度。
不新增线程池、调度框架、全局锁、静默回退或 C++ ABI。恢复兼容仅登记本次实际审查的
前后源码摘要，其他代码／内核变化仍拒绝复用。槽位分配及下载优先级不变。


## 2026-11-12：版本查询卡顿筛选透传

POST /projects/{project}/version/{files|summary} 接受可选顶层 jank_only，必须为 JSON
布尔值；省略时保持工具原有部署默认值。VersionCatalog.query(..., filters=None) 将
filters 传入 selected_lookup_request；工具 lookup 消息使用 filters: {jank_only: true|false}，
保留 device/build_type 字符串白名单，拒绝其他过滤字段及非布尔 jank_only。
分页与已保存查询保留 filters；version-import 仍只引用已保存 query_id，不增加请求字段。
前端默认勾选“仅获取卡顿数据”，取消时发送 false 获取全量；切换后重新查询所选版本，
以既有 revision 门禁丢弃旧响应，重新查询完成前禁止提交旧范围。
Python 仅负责输入校验与透传，过滤仍由 local tools/version source.py 实现，不修改工具、
C++ 内核、分析规则和缓存版本。此接口同时适用于本地与 HTTP provider。

## 2026-11-12：共享扫描剪枝与独立准备预算

共享 Trace 目录发现仅按目录名（大小写不敏感）剪枝 eventlog、static、details、log、tmp、
components、failjs、pid_info、report，不进入其子树、不对其叶文件 stat。此为原始采集布局的
显式排除规则，不通过额外递归探测判断任意目录是否含 Trace；其他目录继续扫描，以保留
hitrace、inode 和命名操作文件。显式文件与非共享目录的扫描规则保持。
仍保留扫描前后目录身份、别名拒绝、叶文件单次 no-follow stat、取消、确定顺序与失败语义。

部署 limits.prepare_workers 是独立准备 IO 总预算，默认 8，可设为 16（接受正整数）；
limits.workers 继续约束分析。活跃及存活 recovery_required 任务只占用所属种类的预算，
旧恢复任务沿用已保存 allocation；同路径互斥、准备公平分配、公共内存准入及进程清理保持。
Python 负责输入接入和运行编排，本次不涉及 C++ 计算、ABI、分析规则或输出缓存版本。
部署需更新 Python 服务并重启调度器；回退恢复本轮 Python 文件并移除 prepare_workers 配置。
既有冻结目录清单不会重扫，新增剪枝对新发现生效。

## 2026-11-12：总览卡片版本名称

Workbench 提交分析时复用任务名称的已登记来源标签，按 dataset_roles 覆盖准备时角色，
将所选版本名（缺失时版本 ID）或共享目录所选路径的末级目录名写入 configuration 的
report_version_names（target/baseline）。选择整个共享根时取登记根路径末级目录名；
同侧多项按选择顺序去重并用顿号连接，不访问版本服务或扫描共享目录。
Python 报告组装将标签保存到 overview.version_comparison 既有的
target_version_name/baseline_version_name，供数字下方说明和版本总结标题显示；对比标题为目标名称 vs 基线名称，
单版本仅显示当前名称；缺少标签仍保留旧称。
仅变更输入元数据与报告展示，无新增类关系、C++ ABI、根因规则或计数口径变化。
更新服务代码后新报告生效，已生成报告不自动改写；回退撤销本节对应的标签传递与投影。

## 2026-11-11：原始输入统一取消内容变化复核

原始输入包含 Trace、inode、操作列表、Excel 窗口文件和 metrics。准备/恢复/提交
复用首次登记摘要，仅检查可读性、项目/采集归属和登记描述，不比较当前内容和历史
大小/时间属性。metrics 摘要贯通任务登记与执行门禁，链接恢复沿用完成资产，不再哈希。

LocalArtifactStore.verify 对 codrax-trace-source/1、/2 只检查可读性；其他 schema
仍按 SHA-256 校验。受管输入复用与调查不重读 Trace，节点用标准库流式复制，不计算
或比较源字节摘要；绑定沿用登记 checksum。描述符、访问域、grant 独占目录与结果校验保留。

外部转换首次仍验证格式和计算摘要，原子保存 <artifact>.metadata.json 小回执。
命中复用回执，只检查可读及字节预算，不重做格式解析和全文哈希；旧缓存无回执时登记
一次，产物缺失重新转换，回执写入失败不删除成功产物。无新数据库或后台机制。

首次下载/上传流、ZIP 新成员摘要与上传传输完整性检查保持；报告、检查点、程序/工具、
Agent 证据及其他结果对象校验保持。输入替换后允许沿用旧身份和缓存，必要解析仍可能失败。
Python 输入/运行适配调整，无 C++、ABI 或分析规则变化。本轮不部署，沿既有配对流程
发布；回退只撤销本轮增量，转换回执可留存，其他未提交修改保留。

相关回归去重 197 passed、1 skipped、4 failed，新增十项全部通过。四项失败已用
本轮修改前模块和同一 G 盘 DLL 复现：旧复制测试引用已删除符号、两项退役 coverage
字段断言、一项原生夹具 bad variant access。未修改这些断言或冻结输出。
实际 G 盘原生调用验证了窗口/启动、外部转换、普通 Trace 分析及恢复；不代表真实
大 Trace、Linux 或现场验收。本轮未修改/重建原生库。语法、UML/SVG 和 diff 检查
通过，其他原有未提交文件字节未变。证据：G:/codrax_test/validation/raw-input-simplification-20261111。

## 2026-11-11：窗口、启动与 URL 缓存复用输入摘要

window_tasks 将原 request.sources 传给 run_rows/run_startup_inputs；后者经
startup_agent.analyze_inputs 传给 create_run 的 registered_digests。显式窗口扫描
复用 importer.scan 的 verified_sha256，不为登记过的 Trace 再次全文哈希。
已有 native-mode-import.json 的源摘要在恢复时优先复用，保留旧窗口冻结身份；
沿用原冻结输入比较，同一元数据文件只读取一次，无新恢复状态或缓存版本。

acquire_traces 新下载时保留原流式摘要；URL 缓存命中沿用 download-index.json 的
摘要，删除全文哈希及内容比较，原文件存在/大小和容量约束、取消、下载发布不变。
内部返回 trace_sha256，供模式扫描或工作台 Excel 登记装配已有摘要；装配后移除该
临时字段，不加入任务 rows、分析配置或模式 manifest。无摘要入口仍首次计算。
不接受调用者在本地窗口行中伪造该下载摘要，实际获取结果决定其是否存在。

本轮仅调整 Python 输入装配，不改 C++ 计算、根因、范围、预算和输出格式。
按既定约定，缓存命中不主动发现同大小内容替换。转换器、ZIP、独立 runtime 和分片
上传不在本轮范围。部署沿既有配对发布流程；回退仅撤销本轮增量，保留其他未提交修改。

相关回归去重 118 passed、9 failed；10 个新增场景全部通过，包含实际 G 盘配对
原生库的窗口/启动/恢复与 Excel URL。九项失败已用本轮修改前模块复现（一个指纹
旧断言、八个线程配置快照旧断言），未修改这些测试。心跳并发用例首轮 disk I/O
失败，修改前及当前实现单独复核均通过，保留波动记录。语法、UML/SVG、diff 检查
通过，其他已有未提交文件字节未变。证据：G:/codrax_test/validation/window-digest-reuse-20261111。
本轮无原生构建、部署或真实大 Trace 总耗时验收，不声明整任务提速比例。

## 2026-11-11：登记摘要贯通任务与导入

输入适配内部新增可选 registered_digests（规范绝对路径到首次 SHA-256），从已准备
manifest/旧 inode map 元数据传给任务提交，再复用原 request.sources 传给 create_run
及 importer.scan 的既有 verified_sha256 参数。Trace、inode、操作列表登记不再重读
已有摘要的文件；上传复用只查原登记和可用性，不重新哈希已存文件。来源绑定的 source_id、
角色、精确文件集合校验保留；该摘要是登记身份，不是当前字节未变化的证明。

没有登记摘要的兼容入口仍首次计算摘要，非法摘要不静默改走全文读取。下载/上传流首次
摘要、代码/工具版本、报告/检查点校验保持。无新配置、表、持久任务格式、缓存版本或
C++ 规则变化；Python 只做输入装配。已登记输入被替换后允许继续沿用原身份和缓存。

本轮相关回归去重后 181 passed、1 skipped、4 failed；四项失败在 Git 基线的五个
输入模块下同样复现（codrax.semantic_version 配置缺项、两项旧收据断言、一项原生
SYS 夹具 bad variant access），未修改这些断言。版本/成对/恢复流程在现有 G 盘配对
原生库下验证，并拦截已登记输入的重复哈希；不代表真实大 Trace 或 Linux 吞吐验收。
证据：G:/codrax_test/validation/registered-digest-reuse-20261111。Python 语法、UML
模型/类图及本轮 diff 检查通过。本轮不部署；回退只撤销本节输入适配补丁，保留其他修改。

## 2026-11-11：输入复用取消重复内容与属性校验

按用户“不关心 inode、Trace、操作列表是否变化”的要求，普通 Trace/版本与共享目录接入
保留首次内容摘要或已登记身份，供文件名、缓存和恢复收据沿用；不改变这些技术标识。
准备复用、提交、执行/恢复、工作副本与版本辅助输入复用不再全文哈希或比较大小/mtime/
文件身份属性。初次受管下载的输入准备直接复用已记录摘要，不再读取同一文件计算第二遍。
路径所属、资产描述与任务/采集归属仍比较登记元数据，避免错用其他数据；这不读取文件内容。

直接 HTTP、收据 HTTP 和本地工具下载取消远端/历史 SHA256 比较，下载流首次计算摘要
不变，内容长度与短写/截断仍拒绝。收据的候选/修订/offset/size 仍校验，SHA256 字段
只作兼容元数据；不再把结果记成 expected_content_verified。旧待删除版本资产恢复也
只检查来源路径与可读性，不在恢复时重新哈希。现有取消、任务代次与删除互斥保持。

操作/Trace ZIP 取消解压前的整包重哈希与解压后属性比较，已登记成员只检查可读性，
不再重新解压读取和计算内容摘要；新成员的首次摘要、ZipFile 格式/CRC 与路径校验保留。

Trace 复制只验证实际写出字节和目标长度，不比较复制前后原文件属性或哈希。已登记
immutable/shared 标识可直接沿用，不重新验证其内容或属性。总结原生轻查也删除查询前后
全文哈希、时间属性与缓存命中时的变化拦截；读取可用、范围/线程/预算、取消及本轮缓存
上限保持。inode 流式提取不再比较读取前后属性，仍报告读取/JSON 解析失败并丢弃部分结果。

通用 window_tasks 入口的执行/恢复复核也按 inputs、baseline、rows 及采集辅助文件
明确区分分析输入与脚本/其他输入，只对后者保留内容校验。任务登记时按原协议生成的
初始摘要和来源绑定继续保留，本轮不改其身份结构，不将元数据标识声称为当前内容证明。

范围不包含报告/检查点校验、程序/工具版本校验、上传内容去重以及独立窗口任务的初始
输入快照标识重构；首轮哈希、现有缓存键和恢复协议不删、不伪造成新的内容摘要。
不新增开关、线程、队列或重试。Python 仅调整既有输入适配与运行编排，不修改 C++
事实查询、根因、匹配和计量规则；两项原生 SYS 夹具失败已在相同 G 盘 DLL、Git 基线
输入模块下复现，不通过修改冻结输出或 Python 回退掩盖。原生正常路径另行实际调用验证。

接受的行为变化：已登记路径的字节被替换后不主动发现，仍可能复用已有解析缓存、准备
目录、同轮扫描或恢复结果；重新接入是获取新身份的显式方式。不得据此称为“校验通过”。
缺失、不可读、解析失败、下载截断、跨项目/目录错配和取消仍明确报错。

最终相关回归去重后 295 项通过、1 项跳过；保留五项在同库 Git 基线模块下复现的旧失败
（两项 SYS 原生夹具、两项已退役 metrics 字段断言、一项用例交集旧断言），未重生成
冻结基线。Python/JS 语法、UML JSON 与本轮 diff 检查通过；C++ 未修改、未重新构建，
使用现有 G 盘配对 DLL 实测原生调用，不称为全部在途原生源码构建或实际 Trace 验收。

验证产物放在 G:/codrax_test/validation/input-reuse-20261111；合成 64 MiB 输入的三次
执行可用性检查，旧路径读入并哈希 192 MiB，新路径内容哈希读取为零。该测量仅代表
输入检查阶段，不宣称真实 Trace、4000 份批量、Linux 或现场总耗时提升。

部署应沿现有配对发布流程更新本轮输入适配代码，保留匹配原生库，无数据库迁移；本轮
不部署、不推送、不改写历史数据。回退仅逆向本轮补丁，既有摘要与恢复格式仍可使用，
其他在途修改不回退。


## 2026-11-11：采集组 inode 延迟路径提取

准备阶段只下载、校验登记原始 inode 文件并保留 dataset/selection/path_prefix 的采集归属；
操作目录准备不变。移除 inode 转换器调用、全量结果解析、规范化副本生成及其准备阻断。
新准备缓存身份显式包含 deferred-paths/1，旧数据不会原地改写；旧规范化输入可流式读取。

逐批分析复用原生 io_plan 选择的 source/dev/ino，按 observation 去重后保存到完成帧检查点。
汇总从所有已完成检查点重建请求集合（包含恢复结果），按来源绑定的原始文件统一扫描；
项目现有 ijson 事件流仅构造命中条目，不构造设备全量字典。一个文件每次汇总扫描一次，
无请求不打开文件。dev=0:0 不查询；/mnt 与 /mnt/ 子树路径不采纳，/mntfoo 不受影响。
十六进制 inode 规范化及大整数文本保留；跨来源不合并 dev/ino，冲突路径不任意选取。
损坏文件丢弃该文件部分命中并记录原始错误，取消传播；缺失保留原 dev/ino、次数和时长。

回填复用 report_io_projection，只投影原生已选证据的路径，不重做根因、影响计算或匹配。
命中路径写入最终 analysis.json，操作/版本总结及 HTML 消费同一结果；删除原 inode 后
仍可读取和导出已发布结果。CompletedReportSource 只在校验原检查点后投影，原检查点
不被覆盖；发布线程共享只读命中表。InodePaths 属输入适配/结果展示职责，复用现有原生
IO 计划和计量，没有新增 C++ 业务规则、ABI 或 Python 根因分支。

最终相关回归去重后 107 项通过（原生/核心 62、正常恢复 1、版本路径 40、版本批次 4）；
Python/JS 语法、UML JSON 与本轮 diff 检查通过。本轮未修改 C++，原生验收显式加载
G 盘配对 DLL，未将其称为当前全部在途 C++ 源码的新构建。

验证产物：G:/codrax_test/validation/deferred-inode-20261111。包含修改前转换调用复现、
四采集同键隔离、共享文件单次扫描、过滤、大整数、损坏/取消、真实原生 ABI 的合成 Trace
批次、检查点恢复及删除 inode 后最终结果读取。性能样本仅为 400000 条合成 JSON、
单条命中和独立进程加载对比；不能外推真实大 inode、4000 Trace、Linux 或现场吞吐。
同库 Git 基线模块复现了四项已有原生/帧页回归失败，详见 baseline.xml，未重生成冻结基线。

部署：通过现有配对发布流程更新相关 Python/工作台资源，保留匹配原生库；本轮不部署、
不改写历史数据。新建/重新准备数据集可使用原始 inode 引用；旧规范化映射仍可按需读取。
回退：仅逆向本轮延迟 inode 补丁并使用旧准备结果，已发布 analysis.json 保留；未提交的
其他改动不回退。无数据库迁移、额外服务、全量索引库或新的后台任务。


## 2026-11-11：启动操作的冷热状态对比

trace 分析仅为 operation_name 含“启动”的操作提取 operation_startup_states。
C++ 复用现有完整 marker 目录，在 200/500ms 详细窗口加载前保存摘要；不修改 marker
提取逻辑。仅采用实际 AOSP 应用帧所属进程的主线程（TID=PID），按同 source 和操作
半开区间关联 bindApplication。点位存在标 cold；完整操作覆盖、无已知丢失/未闭合
marker 且有本线程 activityStart/Resume、没有 bind 时标 hot（点位口径），否则 unknown。
不跨操作借用历史 bind，不使用其他应用或工作线程点位；身份不足保留未知。
无丢帧的基线也从完整帧目录和操作目录生成状态，不依赖配对帧或详细窗口。

原生 operation_startup_states 独立透传到 completed-frame 元数据。发布端通过
native-startup-state-comparison-request/1 将保存摘要交给 C++ 去重、分组和计算双方
cold/hot/unknown 次数及 same/different/unknown，不在 Python 重写判定。
2026-11-12 修订：按 source/side/execution/application/state 去重，重复键保留首条；
同键内容不同或同执行新增其他 state 只增加 conflict_count，不中断发布。
完全相同的重复记录不增加冲突计数；同键不同内容每次出现均计一次冲突，但不增加票数。
每个操作的每侧按去重后的 state 票数取多数，平票保留该侧首条状态；unknown 同样参与
投票，缺侧仍为 unknown。executions 保留去重后的首条原始记录及输入顺序，counts 保留
真实票数，文字说明冲突计数与选择口径。该修订不改变帧卡片、根因或完成帧检查点身份。
操作总结携带结构化对比及
执行证据：不同重点论述，同类仅一句一致，去重票数保留构成，未知不当一致；不新增根因。
run_identity 新增 operation_startup_states 策略身份，总结 schema 升至 /17；旧报告
保持原样，旧结果缺少该事实时不得仅凭丢帧局部窗口补判。

## 2026-11-11：HTML 结论与 IO 字段精简

在上一轮内核结构裁剪基础上，report_html_projection.project_frame_fields 作为既有
ReportRenderer 的 HTML 专用投影，不改变 analysis.json、帧数据库、C++ 决策或缓存身份。
真实字段为 analysis_results、file_path、path、impact_duration_ns；problem_causes 的
度量字段为 impact_ns。target/baseline.problem_causes 仅保留 label/key/mechanism/impact_ns。
两侧 analysis_results 与 difference_results 按 report.js 的直接消费字段保留：结论身份、
排名、全文/详情、锁分组、工作线程、源码、竞争线程及 IO/合并来源上下文；移除未消费的
blocking_chain、presentation_refs、原始标记、准入审计等字段。投影发生在结论格式化之后，
不参与原始首因、排序或统计，不改变保存的原生 verdict。

state_hypothesis.evidence.io_files 不进入 HTML；保留其他已存在的 evidence 内容。
保留的 io_detail/io_objects/io_files 条目仅包含 file/file_path/path/dev/ino/ino_text/count/
impact_duration_ns/impact_ns/thread_name/file_identity_kind；io_detail.other_files 仍为
子条目容器，同样按该字段集裁剪。ino_text、零值及实际计量类型保持，不新增拼写别名。
key_evidence[].io_file 是另一种页面证据结构，仍保留 path/count/impact_duration_ms，
不将纳秒条目白名单套用到毫秒展示结构。

同一结论的可见 IO 来源按现有 savedIoObjects 顺序投影，完整保留字段及显示文件身份
相同的重复条目只保留第一条，不累计或重新计算 count/impact。不同结论、版本、线程名、
文件身份或计量值均不合并；io_files 是显式保留的精简历史列表，不代替可见来源。
目标页、独立基线页和差异结论共用同一 HTML 投影，无新增默认回退或 Trace 查询。

## 2026-11-09 后台帧匹配结果视图

`POST /api/workbench/v1/projects/{project}/frame-matching` 委托普通任务的同一提交实现，
固定 Trace kind，其余幂等、授权、数据准备、预算、取消、恢复和复用规则不变。
数据通过既有共享目录、上传和版本登记接口接入，不新增下载或进程管理机制。

`GET /api/workbench/v1/jobs/{job_id}/frame-matching` 仅读取经授权且 SHA256 验证的已发布
`analysis.json`，返回分页匹配卡片及已保存的 frame_page_overview、version_comparison、
operation_comparison；format=html 为相同内容的静态汇总报告。严格匹配和同操作参考
沿用保存的标记，不推断配对，不重新累计数量，不把缺失或未就绪当作零。
响应保留任务／结果状态，过滤 Trace 下载链接和根因明细，HTML 转义所有数据文本。
原生 ABI、算法、缓存与分析输出不变，当前执行仍走完整分析链路。

## 2026-11-11：共享目录 inode 映射去重与等待观测

准备阶段以 tuple(sorted(io_map_files or [])) 识别同源集合，空集合按 data_directory
隔离且不调用转换器；每组生成一份规范化 JSON 和摘要，maps 仍保留每个目录的 path、
sha256 挂接，公共 metadata schema、输入身份及缓存版本不变。复用校验按路径与摘要去重。
DirectoryMaps 的单次运行缓存按 io_map_file 路径识别成功解析的已准备映射，多个目录
直接引用同一字典；不跨运行缓存，不在 resolve 中读文件。仅保存规范 inode 键，
十进制／十六进制查询及等价键冲突校验保持；查询不修改共享字典。

prepared_batches 的可选 memory_status() 只提供观测，实际原生执行编排接入既有
run_control／parse_admission 的进程树 USS 采样及 memory_bytes 预算。相同 reason
持续等待每满 60 秒输出 elapsed_s、uss_bytes、budget_bytes 和 resident_bytes；
resident_bytes 仍为调度器登记的原始输入驻留量，不冒充进程 USS。原等待开始／结束日志、
准入策略、max_tree_rss_bytes、取消和清理保持，不扣除映射内存、不后台加载映射。
本次属于 Python 输入适配和运行编排，无 C++ 决策、ABI、根因或统计变化。

## 2026-11-11：离线 HTML 载荷精简

HTML 导出属于 Python 报告投影，不改变 C++ 根因、范围、计量、顺序或缓存身份。
ReportRenderer 仅在输出卡片副本的 target/baseline 中排除页面未消费的 frame_analysis、
summary_context；保存的 analysis.json 与最终帧数据库仍保留原内容。JSON 使用紧凑
UTF-8 编码，继续转义 HTML 敏感字符，不改变数值或字符串内容。

生产 render_saved_chunks 复用 JsonRows、既有离线 application/json 数据块与有界解析缓存。
完整序列化后不少于 4096 字符的缩略图窗口按全部字段的 SHA-256 在本次导出内共享，
target/baseline 及独立基线页共用同一池；来源、时间、轨道、事件、关系、裁剪与标记
均参与身份，不按事件 ID 或相似名称合并。_codrax_lazy_window 仅为 HTML 私有引用，
与对应数据块一起内嵌同一文件，无网络或外部资源依赖。页面还原后仍使用原渲染与
事件处理器，解析缓存最多保留 8 项；旧内联和整卡片惰性引用继续兼容。
临时行文件随导出完成、失败或提前关闭释放，不向分析结果写回引用。

## 2026-11-10 统一对话使用模型语义判定

本条取代下文“对话意图与调查升级边界”中以规则作为主路由的实现说明。
POST /chat 由 chat_intent.classify 调用现有对话模型，使用 jsonschema 校验结构化
Decision：operation、report、performance、saved_trace、mcp、conversation、clarify。
模型结合本轮请求、有限历史、授权目标元数据及附件 ID 理解否定、引用、指代和多意图。
不发送 Trace、报告正文、配置或全局资源目录；分类不执行工具。create_analysis 只标识
本轮新建分析意图，复用已有表单/草稿，类型和来源缺失不能猜测。

focus 必须逐字来自本轮有效请求，保留实际应用和时间约束；application_name 只能是该
片段中的字面应用名，不从附件名猜测。目标只能绑定已核验身份；两份明确 ID 的报告
比较仍受原有只读查询预算约束，不扩展为全局报告搜索。
完整用户问题仍交给调查，focus 只用于有效动作及字面范围装配。明确选择已有任务取证时
使用该任务来源，旧附件不扩大范围。语义结果由服务端请求状态贯穿报告、codrax、MCP
及操作处理器，下游不得重新靠关键词改变模式。调查已被本轮语义明确授权且没有新附件
或模型选择的任务时，保留界面明确选中的 Trace 来源；不从最近任务推断来源。
报告路径强制只读，复用保存事实预取；
已保存帧调查若同时附带另一份 Trace，仍由原来源检查提示冲突，不因模型绑定任务而
静默忽略附件。停止本轮调查与取消原任务分开；语义层提示使用当前调查的停止等待按钮。
旧任务的代词目标须先校验，并保留原有执行授权条件，不能通过模型推断升级自动操作。

模型返回未知分类、额外字段、改写的 focus、不存在的目标或冲突的时间基准时，在同一
分类总时限内最多让模型纠正一次；仍无效则澄清，不自行改写意图。配置缺失、上游错误
或分类超时时返回不可用，不静默回退为旧规则，不启动调查或创建任务。分类复用既有
模型超时与并发容量，断开后取消分类、释放容量；前台已启动 codrax 调查的持续等待约定
保持不变。隐私、身份、权限、预算、参数和执行确认继续由确定性校验保障。
HTTP 连接复用现有报告模型客户端的 trust_env=False 策略，不让进程代理改变配置端点。
已由语义层确定的平台操作只投影经过校验的动作字段，丢弃模型附带的执行宣告；未知
字段、动作、参数与目标仍拒绝，原独立入口的严格操作协议保持不变。
旧 chat_router.route 保留为显式兼容测试 oracle，旧端点仍用原约定；不再决定统一聊天。

## 2026-11-10 对话意图与调查升级边界

输入接入复用 assistant_intents.new_analysis_requested：明确创建/提交/重跑任务或
输入接入，以及不指向已有帧的启动/丢帧分析命令，继续走任务规划与原有确认规则。
选中报告、附件或历史中的深入调查不能把当前新任务指令升级为 codrax agent 调查。
指定已保存帧的重新分析继续走原调查入口，不据此重跑原任务。
明确创建请求复用已有分析表单/草稿：只有一份明确附件时预填该来源，零份或多份
不任选；类型未指定时保留未指定状态，请用户选择。文件名、应用名中的“启动”等
字样不作为分析类型依据。该草稿继续使用原 execution_mode 确认边界。

report_answers.report_explanation_requested 区分已有结论的解释、判定依据及报告文字
含义与实际重新取证。报告里引用“进一步调查”“读取原始 Trace”等文字，不等于
本轮授权执行这些动作。统一路由、codrax 直接入口与 MCP 升级共用这些意图边界，
普通报告解释仅查询授权已保存报告；判定依据没有保存在报告中时明确未知。
显式要求使用 codrax agent/MCP 或重新查 Trace 仍按原授权、范围和资源门槛处理。
无对应任务类型的应用性能问题仍直接交给 codrax agent，不强制创建丢帧任务。
帧根因选择同样复用报告解释判断，不能在后续报告图中再次升级或误返回帧范围澄清。
明确任务列表查询复用内置列表过滤；单纯“打开报告”只使用界面明确选择的任务，
未选择时询问目标。此只读导航例外不改变取消、重跑、删除等操作的目标选择规则。

## 2026-11-10 Trace 业务标识符的展示边界

共用信息保护检查中的英文 AI/LLM 按独立标记匹配，允许与中文直接相邻；不能把
MainMapPage、MailWorker 等业务标识符内部的字母当作模型职责描述。查询、工具结果、
流式回答与会话保存/读取共用此边界，保留平台内部信息、路径和模型职责的既有检查。
Trace 事实、耗时和未知项原样保留，不以删除证据或关闭检查恢复展示。

聊天投影识别 CLI 自动量测块的标题、来源版本/查询窗回执和表格分隔符，省略块内
原始表格行及来源回执；保留标题与量测解释、限制。模型正文表格、围栏内证据以及
后续章节不受影响。原始完整报告、对话大小上限和纯正文超限错误保持原约定。

Trace 负面代码来源说明沿用本地展示投影：生产者的“源码可对照性”标签展示为
“业务代码可对照性”，运行时观测并非源码事实的说明保留其否定含义。正文引用块
复用既有来源路径及冗余审计语句清理，所有覆盖率、未知项和数值保留；包含平台
主体的实现说明及受保护配置路径继续报错，不能因证据限制段而放行。

## 2026-11-10 前台调查持续等待

用户保持连接且会话有效时，前台 codrax agent 调查不设总时长截止点，不继承后台
profile 的分析超时，也不受浏览器原有约 30 分钟计时器限制。排队、准备、导出及
执行共用可取消等待；心跳显示累计等待时间。用户停止、断开或会话失效时取消并
清理进程树。没有新日志不作为失败依据，进程失败及无效结果仍按原契约返回错误。
并发、排队容量、数据与回答预算不变，后台任务的 profile 超时不变。

## 2026-11-10 工作台未匹配类型的性能调查

`POST /api/workbench/v1/chat` 对明确请求分析性能、CPU、内存、IO、网络等，且未指定
启动、丢帧、帧耗时／间隔、Fence 等既有分析类型的消息，优先路由到 codrax agent。
不得因出现时间范围将其强制转换为 `fence-gap`。保留原始问题、字面应用名、起止纳秒
和 `trace-relative`／`trace-local`／`trace-auto` 时间基准；时域由调查工具按 Trace 事实
核验，不在 Python 新增分析或时间轴决策。

数据来自明确选择／命名的数据集，或当前任务关联的唯一可用 Trace；配置来自所选
profile 或任务 profile。无需已发布报告或已保存帧。复用 `trace_grants` 身份与权限校验、
`CodraxDispatch`、端点容量、会话取消、`ProcessTree` 与回答发布。此路径将授权原文件
交给 CLI，不从报告摘录推测帧、不生成丢帧任务；现有单帧调查仍使用原生有界导出。
原文件只按引用交接，不把字节放入模型上下文。应用／时域无法核实须报告证据不足。
SYS／压缩容器复用原生文本导出与现有取消、身份、事件数和 512 MiB 输出预算，
保留全源时钟起点供相对坐标核验；转换完整性随交接传递，失败不得启动 agent。

来源缺失／不唯一时明确提示选择；配置未启用或调查失败时返回明确错误，不回退提交
分析任务，不修改既有报告、统计或根因。需要已保存帧参数的 CLI 配置不用于通用调查。

本机真实验证发现旧 Windows 32 位卷序列号与新 Python 64 位表示差异：继续复用
`validate_manifest_entry` 既有内容哈希兼容校验。授权引用携带该轮校验前后确认一致的
当前完整指纹，后续交接和导出据此复核；不改登记清单，不放宽不可变身份或内容校验。

对话回答在既有报告封装中仅取 `# 回答`／`# Answer`，省略问题和附件复述，以及 CLI
保留的 H2 Trace 因果投影、指标、逐节点明细和完整证据索引；模型同名 H3 正文保留。
使用原文投影，保留原结论顺序、数值、关键证据、代码块和未知／截断／不完整说明。
对话不展示原始文件定位与审计套话；附录后的独立正文仍保留，说明块不能重新引入
后续大表。原始报告不改写，不额外调用模型。原有 512 KiB 输入、32768 字符／60000
字节正文预算及公开校验保持；裁剪后正文仍超限时明确报错，不从中间硬截结论。

## 2026-11-10 总结查证归纳

总结展示沿用原报告正文与表格风格，综合判断、各问题的总结性原因、建议及原生影响帧数/
影响时长默认可见；查证场景、反例与证据来源直接展开，不使用折叠容器，不裁剪内容。
用户界面统一使用“场景”和“分析详情”作为详情表头与标题。
总结只陈述分析事实和技术证据边界，不输出已修复/未修复、不能判为已修复、是否仍为问题
或验收/发布判断；目标未复现时直接陈述该事实，业务判断由用户作出。
版本主题可关联多个原始根因，分别复用原生分组统计，不自算主题影响合计。
版本与操作对比首句优先解释丢帧变化与新增根因，不把逐帧差异证据作为集合对比的前提。
三种路径共用：未匹配时比较完整库存；匹配且基线也丢帧时比较双方根因集合；匹配且基线
正常时才用保存的 difference_results 解释正常到丢帧。基线状态未知不能当正常。
本对帧目标新增与整个版本/操作新增分别描述：后者要求相应完整基线库存中同根因组为0，
目标大于0；同组全部变体统计使用既有 C++ 投影，不能将一个变体缺失当作整组不存在。
覆盖不足不当作0。同帧多个新增根因不重复计帧，无净增操作中的根因变化不都归为净增帧。

操作总结 `/16-evidence-investigation` 与版本 `evidence-summary-agent/1` 复用 LangChain
`create_agent`、模型/工具限额中间件、assistant_model 和既有 endpoint_slot。普通 Trace、
启动及 Fence 的准入保持；Fence 仍走原直连总结。本轮没有整任务规划、写工具或新调度服务。
本条取代旧的操作 /15 分批直连与版本 /8 本地拼接约定，历史发布结果不自动重写。

操作重点单版本按当前丢帧数选择 TOP5，对比按正增量降序至少选择前5项（不足则全部）。
有基线且版本 frame_count_delta > 0 时，若前5项累计增量未严格超过版本总增量，继续选择
后续正增量操作，直到严格超过或正增量操作耗尽；等于时继续。版本增量缺失、为0或负数时
保持 TOP5；失败操作仍明确标记失败，不将已选择等同于总结成功。选择属于 Python 受控
模型编排，复用既有原生计数，不改变单操作预算、根因、排序或统计。版本输入包含全部保存
帧和完整操作库存，不能把重点操作选择等同于版本覆盖。每个操作及版本分别最多 10 次
模型、18 次工具、100000 字节工具返回，共用各自 1800 秒截止点（含排队、准备、查询与
引用纠正）；到达预算移除工具收尾。复用原有取消和发布门禁，失败明确展示，不以本地
拼接或旧直连静默替代。保存事实仍用原临时 SQLite 身份/定位索引。

只新增 scan_operation_frames 一个受限接口：必须先完整读取锚点保存帧，主机按其来源、
线程和已保存操作边界调用原生读取；不接受路径/SQL，每份总结最多两个窗口，单窗口最多30秒，最多5000个原生
目录帧，模型每页32帧。复用 load_sources 的 catalogue-only 与 plan_scopes 原检测器，
不测量/调查新根因，不改变报告原统计；目录截断、完整性与未知状态显式返回。
查询不生成 recovery/facts.psfacts、SQLite、导出文件或新分析任务。同轮最多8个查询结果
仅内存复用，结束释放；扫描工具收据仅存调用参数/内存存储标识，不保存扫描返回内容，
扫描后的候选答复不写中间文件，最终总结照常发布。使用已有取消、预算和原生结果释放。
版本优先读取成功操作总结并沿用其中已校验引用，完整分页读完后才准入；仅对具体缺口
补查，不为同一操作重新调查。同轮扫描缓存由操作与版本共用，无跨轮扫描结果存储。

帧间分析仍使用同一轻查：counts/distribution覆盖完整已扫描目录前缀（上限/截断明确），
frames仅为分页明细；C++提供最多8个丢帧样本及其前次丢帧之间的正常/未知记录数。
selected_thread_coverage只投影所选线程标记，不能把其他线程的缺口套到当前线程，也不
将所见记录邻接解释为完整屏幕连续性。最终复核复用本轮已返回的汇总，不再次查询或落盘。
保存事实身份目录区分source采集、带执行身份/索引/边界的操作窗、应用/线程视图和旧报告
分组；应用标签不拆分操作窗，不把报告行数当采集/执行数，缺身份不补造。单操作头部也
返回当前报告分组，不能因没有全局operations数组误报库存为空。该目录仅描述保存帧范围。

最后三个模型调用位置预留给收尾、格式/引用纠正及事实复核；复核仍在原 10 次模型/
18 次工具/1800 秒预算内，不增加工具或证据范围。将已经完整读过的帧-操作-根因归属
投影再次交给同一 LangChain 循环，核对跨操作/版本侧泛化与标题正文一致性；不重新裁决
原生根因。收据记录 final_evidence_review；此为模型复核，不等于确定性语义证明。

操作/版本总结为可选报告增强：输入准备、缓存完整性校验、模型/工具执行及总结检查点
失败只标记总结失败并继续发布基础报告，不复用损坏缓存；版本失败保留成功操作总结。
取消异常始终透传，普通异常降级前再次检查取消。1800 秒预算及同步发布顺序不变。
LangChain 模型中间件逐轮记录 summary_model_call 开始/结束、阶段、端点标识、耗时、
成功/失败/取消及错误类型；model-calls.json 只保存这些诊断，成功 response.json 附带
model_timings。诊断写入失败不遮蔽原始模型异常，不保存请求正文、凭据或轻查结果。

保存事实工具为 read_summary_metadata、list_problem_groups、list_operations、read_operation、query_facts、read_evidence，版本额外
提供 read_operation_summary。根因库存按保存身份分页，数量与时长使用 SavedStatistics
及既有 C++ 整数投影；工具不重新决策根因。
操作目录每页最多12项且序列化后不超过20000字节，只提供定位字段与启动状态汇总；
完整执行明细通过 read_operation 按原值无损分片读取，两者均不授予帧证据引用资格。
大事实使用带原身份、字段路径及字符串偏移的
无损分片，全部分片实际返回后才可引用。最终 JSON 必须校验本轮完整已读引用、根因与帧
归属、情境支持/反例引用；失败可在剩余模型预算内最多纠正三轮，不新增取证额度。

结构化回答保留 summary/summary_evidence_refs、带引用 highlights、issues 和 patterns。
综合正文最多 420 字符，超长与引用错误共用上述预算内纠正；大覆盖元数据独立无损分页，
不在每轮重发或静默裁剪。窗口长度不补算帧耗时，不用影响时长相减推断未解释量。
结构使用既有 JSON Schema 一次收集多项错误，再在原模型预算内纠正；不接纳模型输出的
statistics 等主机字段（校验前剔除，不参与投影）。操作和版本失败或部分结果下次调用重试，完整成功收据继续校验并复用。
2026-11-12：issue仍只允许priority/title/detail/recommendation/evidence_refs/root_cause_refs/patterns
七个字段；校验前按schema递归白名单剔除issue_id、误放limitations、模型统计等多余字段，
顶层limitations及情境uncertainty保留；必填字段和类型错误仍需纠正。每个根因必须由issue.evidence_refs
或其patterns.evidence_refs中的至少一个完整已读帧支持；反例不能替代支持帧。真实错配返回
issue/情境索引、根因引用、已引支持帧及最多12条已读可用帧。
未完整读取证据时，纠正轮可在原18次工具/100000字节/1800秒预算内用query_facts、
read_evidence或read_operation_summary补读，不允许重新轻查Trace。10次模型总限额不变。
混合操作主题仅在每个情境可唯一归属一个保存根因组、且每组都有情境时自动拆分；各组
详情取对应finding，建议改为核对本组触发路径及验证方案，limitations明确拆分边界。
同一保存根因组的重复问题在校验原始已读引用后合并，保留全部情境、支持及反例，超出情境上限仍拒绝；
合并后继续校验每个根因与支持帧的真实归属，不将同组等同于任意帧均支持任意根因。
最终复核投影显式提供已读帧各根因的保存分组；查证先定位并完整读支持帧，再按问题补查目录，
不要求在有限预算内遍历全部身份明细，未查范围仍需披露。预算及引用准入条件不变。
歧义主题继续由模型纠正，不复制跨根因的因果陈述。纠正耗尽保留先前合法候选，或逐项
保留合法issue；完全无合法问题时仅输出主机固定的“未形成可靠归纳”说明，不发布未经
校验的模型正文。response.json及报告回执的synthesis_status为complete/partial/unavailable；
部分结果在limitations及summary明确未完成范围/复核，仅complete可作为成功缓存复用。
失败和部分结果只在下一次显式调用时重试，不在单次任务中无限重跑。损坏成功缓存仍拒绝。
模型finish_reason=length进入同一纠正预算，要求重生成精简完整JSON，不拼接截断残片；
截断工具参数不执行，预算耗尽保留此前合法结果或固定边界说明。content_filter不自动重试，
仅保留此前合法结果或固定说明，不使用或落盘被过滤正文。拒绝回执保存finish_reason与
requested_max_output_tokens（当前请求8000，不代表服务端实际额度）；模型/工具/截止预算不变。
该修复属于Python受控LLM输出适配，不改变C++根因、统计、取证范围、ABI或类关系。
总结事实保留根因 thread_id/thread_role、root_cause_thread_id/root_cause_scope、原始机制、
measurement_basis/measurement_scope、impact_is_additive 与依赖调查来源；帧与基线同时保留
已保存的 scheduler_accounting/scheduler_threads。不同线程、时间窗或聚合层级不一致不
判为冲突，缺 status 不表示原生根因未准入或证据较弱；LLM 不重新裁决保存根因。
已有显式业务阶段/帧类型与操作窗口只作事实透传，不从操作名称推断空闲或交互状态。
情境为解释性样本集合，不改原始首因、名称、排序和根因统计，不把样本数当全体覆盖。
每个情境至少有一条属于保存根因组的问题证据；允许完整已读的其他问题帧支持时序或阶段
对照，主机将其列为情境旁证且不计本问题影响。不能要求所有旁证也具有同一根因，否则
会阻断不同问题、阶段间的真实比较；完全没有本问题证据的情境仍拒绝。
每个 pattern 包含 name/finding/evidence_refs/counterevidence_refs/uncertainty；没有反例
也要说明已查范围。操作表格覆盖整个保存根因组，情境仅覆盖实际已查样本，二者明确区分；
版本可跨操作、跨根因归纳主题，但须保留原始根因引用，重要判断回查保存帧。
LLM 的综合正文不再被主机替换为“主要根因”列表。HTML/Markdown 共用已校验结构投影。

C++ 在释放 Store 前的统一帧输出边界调用 frame_summary_context（含浅层／未知帧），
复用 FrameExperienceIndex 的事件识别规则和 Store 有序函数列，保存
`saved-summary-context/1`：同源同线程 [max(0,start-500ms),end+500ms) 内 marker 起点、
原始纳秒、source_line、before/overlap/after、scan_complete/events_truncated。
最多检查 4096 条函数并保存 64 个事件，扫描或展示截断必须显式保留。
input_coverage 当前为 unknown；空事件不代表无交互、后台或空闲，时间先后不证明触发，
已保存相邻丢帧不证明连续绘帧。Python 只透传到正式帧卡片与总结输入，不补算分类。
该上下文是新增的总结证据，不改变根因取证范围、原生根因或预算。

验收须分别记录受控回归、真实 Trace 新旧总结对比与现场部署；评价包括多情境区分、
主动查证、反例、未知边界、引用/统计一致性及耗时。真实产物保存在 G 盘，不能提交 Trace
或私人模型配置。框架引用有效不等于语义已获人工验收。

## 2026-11-10 操作总结按版本劣化增量扩展

操作总结选择属于 Python 受控模型编排，复用既有原生计数，不改变根因、计数或跨语言接口。
有基线时正增量操作按既有顺序至少取前5项（不足则全部）；版本 frame_count_delta > 0 时，
累计操作增量未严格超过版本总增量则继续取后续操作，直到严格超过或正增量操作耗尽。
等于时继续；版本增量缺失、为0或负数以及无基线时保持 TOP5。单操作预算、取消及缓存约定
保持，失败操作明确展示，不把已选择当作总结成功。完整操作库存及版本统计不受选择限制。

## 2026-11-10 完整性降级后的阻塞证据展示

`loss_observed` 继续将结论及嵌套子根因降为 `insufficient`，有效影响量保持 null，
不因跳过事件数量少而恢复因果准入。C++ 展示投影可显示该降级子根因的调查名称，
但必须同时标注 Trace 完整性不足、根因待确认；不改变原身份、顺序和统计。
Python 报告格式化保留调查文字，并明确原有估计不计为有效影响量。
`frame-card-checkpoint/1` 保留 state_hypothesis、sleep_detail、merged_explanations
中的非 IO 证据、优先级见证和阻塞状态观测，仅剔除运行调查图及继续执行状态。
该修复不改变跨语言 ABI 或类关系；已被旧投影删除的证据必须重跑才能恢复。

## 2026-11-10 未解析末端 Sleep 的证据封套

SleepSource 的正常执行节点即使没有可排名的阻塞方，也返回固定五列的已选阻塞方
状态汇总及 dominant=-1。这里的零汇总表示没有选中阻塞方，不表示等待线程没有
调度状态；原始等待片段、唤醒图、最小时长过滤计数和已有上游关系必须保留。
不能因末端没有唤醒来源或片段全部低于现有门槛，抛出格式错误并丢弃整条调查。
预算、深度、取消、恢复、半开区间与根因准入规则不变；未确认的末端不生成具体根因。
此修复不改变 C ABI、解析缓存身份或类关系，历史报告不自动改写。

普通帧的依赖请求同时传递已有 scoped_impact_threshold，沿用联合帧的
wait_admission_minimum_ns 入口。优先级候选必须以父帧现有门槛参与取舍，不能先以
1 ns 默认值覆盖已准入的函数或 IO 根因，再在父投影中整体降级。联合帧原行为、
启动及差异见证的既有最小影响口径保持；不降低门槛或改按耗时重排根因优先级。
保存的父优先级见证只有在影响达到同一准入门槛时才标为 applied，避免绑定时用
未准入候选覆盖随后由共用原生投影确认的线程 Running 兜底；原始分支及计量仍保留。
未量化的父裁决仍以其已保存的 observed_ns 限制阻塞贡献，保留配对差值及零贡献边界，
不能因旧候选被过滤而把整段绝对等待替代父方可归因等待。

## 2026-11-10 确定性根因语义展示

复用既有 C++ 根因展示投影、HiTrace 名称与 ArkUI 对象解析。
结论合并ABI升级至5，既有身份列增加排他CPU计量，原始调用引用携带原始名称；
Python只编码事实与投影引用，重复判定仍由共用C++合并内核负责。
已确认点位使用中文工作语义，未知点位不猜译；原始名称、证据、签名及计量保留。
OH阶段解释仅在原始调用集合和排他CPU贡献均相等时并入已有函数根因，补充证据保留。
详细边界与部署回退见 [语义展示契约](../root-cause-semantic-display.md)。

## 2026-11-10 根因原始事件标记

函数补充根因在生成已有 `trace_markers` 时携带已有
`native-work-function-ref/1`：原 source_id、thread_id、Store 调用索引、父索引、
原始行号及时间。报告复用原生已发布预览中的调用身份进行标记，不以名称或
时间重叠替代身份，不重新执行根因规则。已准入调用复用现有发布前预览补齐，
保持原窗口、80 调用预算及原唤醒链选择；无证据或预算不足仍保留未定位。

供给结论复用 `saved-supply-band/1`，仅在同源、同线程轨道存在且实际供给条
包含片段时将对应展示结论标为已定位；观察性供给条不充当根因证据。
不把供给估算绑定到单个函数事件。根因准入、顺序、计量和帧统计不变，
C ABI 与事实缓存不变；分析身份区分新投影，历史报告不原地改写。

## 2026-11-10 鸿蒙雷达延迟取证窗口

本条替代历史 OH 雷达仅查询 ReceiveVsync 实际区间的约定。保持 filterType=0、
skipppedFrameTime 严格大于100ms及真实同线程 ReceiveVsync 栈祖先关联；同一调用
多个合格点位仍计一个问题帧，原始点位全部保留，延迟取最大值而非求和或取第一项。
C++ 以 ReceiveVsync.end 为分析右边界，左边界为
min(ReceiveVsync.start, ReceiveVsync.end-max(skipppedFrameTime)*1000000)，
使用纳秒半开区间；回调更长时保留完整回调。非有限或超出int64纳秒范围的延迟
进入无效字段诊断，不截断伪造窗口。vsyncTime/timestamp只保留为原始证据，
该边界为与卓易通雷达一致的取证约定，不声称已还原物理呈现延迟。

scope明确保存receive_vsync_start_ns/end_ns、analysis_start_ns/end_ns、
severity_window_ns和analysis_window_basis=skipped_time_or_actual_start_to_receive_end。
duration_ns及查询/报告使用完整分析窗口；frame_links仍绑定原始ReceiveVsync，
不因扩窗关联到邻帧。缺失可选now/vsyncId仍输出null，不补造身份。
请求范围超出Trace覆盖时保留原范围及既有覆盖缺口，不将未知时间补为正常状态。
不改变帧计数、雷达准入、显式帧数阈值或其他模式；扩窗后的根因允许随新增证据变化。
度量record_id保留真实帧身份，definition_revision升级为
harmony-radar/filter-zero-skipped-gt100/2-delay-window；分析指纹增加
oh_radar_window=skipped-time-or-actual-start-to-receive-end/1，旧报告不原地改写。

## 2026-11-09 版本输入允许缺少 inode 映射

inode 映射为可选辅助输入。版本获取仅对 operations/io_map 的明确
object_unavailable 沿用 version_unavailable_auxiliary 缺失记录；鉴权、超时、内容校验、
转换工具错误和取消保持原处理。版本元数据准备即使无辅助资产，也可在 complete、
prepared_metadata 已产生且无输入错误时完成；不放宽普通准备任务的无输入失败判定。
辅助数据均缺失时按数据集、selection_id 和 path_prefix 保留独立逻辑目录及空清单。

prepared_source_id 标识的已准备来源可以 io_map_files=[] 表达无映射，省略
io_map_file/io_map_prepared；分析装配选择既有 directory_map 路径，不扫描原目录或
执行转换工具。普通来源的转换配置及低层显式禁用设置保持。缺失目录返回 unresolved，
保留原始 dev/ino、Trace 已有路径、IO 计量和原生首因；不得借用其他目录或双侧映射。
maps=[] 与部分来源无 map 引用沿用既有节点输入契约；已登记映射丢失或校验失败仍拒绝。
准备警告复用 warnings 展示。无新数据库结构、跨语言 DTO、C ABI 或分析规则。

现场 inode.txt 下载返回 HTTP 500 时，仅 io_map 的该状态降级为 inode_download_failed
警告，保留文件名、原始 HTTP 状态及原因，不写入永久缺失记录；重新准备仍会再次获取。
操作列表／Trace 的500、鉴权及其他错误保持既有处理。下载异常保留原始因果链，日志
标明 kind，统一对外503不替代原始HTTP状态。仅元数据且无辅助资产时，已完成且无错误
的版本准备发布 ready；普通无输入及实际 Trace 获取失败不因此放行。

## 2026-11-05 逐帧 agent 正文与结构化选择的独立交付

CLI request_prompt/root-causes-out 接入同时请求显式 --report-md agent-answer.md。
最终成文必须提交 trace_root_causes（修订用 replace_trace_root_causes），复用 agent
提供的 typed candidate_id；没有条目时显式空选择，不能用正文 unavailable 代替提交。
Python 仍只校验协议和传输，不从正文推断根因、影响量或因果等级。复用既有正文投影
去除请求段，将 answer_markdown 与 reason_code 保存到 result 和 agent_investigation；
报告转义显示完整正文，缺失选择与已收到但未确认区分展示。显式正文缺失、为空或超过
32 MiB 时报告交付失败，不接受旧文件；自定义 request_json-only 协议保持原行为。
integration/13-frame-agent-public-answer 更新调用身份；无 C++ 规则或 ABI 变化。

## 2026-11-04 同线程调查记录与未确认结果

实际 agent 可对同一线程、同一 category 返回不同等待组，公开 v2 不携带其内部
selection ID。接收端按类型、对象、描述、证据、影响及窗口识别重复记录，不再因
粗类型对象相同拒绝整份结果；完全相同的记录仍拒绝，不推断或相加未知重叠。
C++ 按 observation_id 合入补充结论，proven 追加为 supported，frame_unproven 保留为 insufficient。保留原第一根因、现有影响门槛和影响口径。全部
未确认时，codrax.result.status=unknown，报告明确调查完成但证据不足。未确认
记录进入已有 evidence_details“完整调查记录”，不新增候选根因行、不计确认统计。
本次变更需配对重建原生库。

## 2026-11-05 零点位阻塞线程的关系标题与唤醒缩略图

稀疏点位阻塞执行的补充结论显示“被阻塞对象被阻塞线程阻塞，阻塞线程高负载”。
对象优先复用已取证的 blocked_subject／blocked_function，缺失时使用原等待线程身份；
不将普通时间重叠推断为阻塞关系，不将零函数点位解释成已确认的具体函数根因。
沿既有 blocking_chain 保存选中贡献者的原等待区间，名称不含次数和时长；原根因ID、
影响时长、优先级、预算和统计不变。

refresh_published_previews 复用原生有界路径选择和 frame_preview，仅为已发布的
补充结论补齐原始 sched_wakeup 路径、必要的中间线程及状态轨道。无唤醒证据不画边，
不画全部候选关系；去重、半开区间、原始 source_lines、取消及缺测标记沿用既有实现。
Trace 原始事实保留到该最后取证消费者完成，再在最终序列化前释放；不复制大型 Trace，
不重新调查或增加预算。启动和窗口复用同一入口，历史已完成报告不自动改写。

## 2026-11-04 codrax agent 多可执行文件前台分配

单个工作台 HTTP app 拥有 CodraxDispatch；复用标准库 OrderedDict/deque/Lock 与原有
endpoint_slot，不引入后台调度进程、数据库任务、重放、额外 Trace 或分析产物。
同一 profile 的可交互 executables 是经运维批准的兼容池，沿用该 profile 的 semantic_version
和提供方策略；不在运行中猜测模型配置或跨 profile 切换。request_json 包装端点不参加此池。

前台按已认证用户轮转，用户内部 FIFO，一用户同时仅一轮 codrax 调查，因而会话串行；
全局最多32个等待／准备请求，每用户最多2个等待请求，超额429。准备阶段维持原两路
报告／Trace读取上限，等待准备许可不占用线程、不提前打开Trace。公平性限于单 HTTP
app，不能声明多个 Web 进程之间已有全局用户公平。多进程共享容量仍由原 OS 文件锁保证。
对全部候选槽位作非阻塞探测，先取得实际槽位再启动；占满的首端点不阻塞其他可用端点。
原路径与 capacity_key 身份保持；相同资源键共用原两槽，不能用 exe 副本数放大共享账户额度。

排队计入既有整轮预算及交接后的配置超时，五秒状态心跳；排队撤销、超时、权限撤销、
断开与关闭未消费响应均移除等待项，探测线程先 join，CLI 后代清理完成后才释放资源。
启动前缺失资源可跳过；某用户资源错误不得使其他用户失败。已启动调用的失败不换端点重跑。
原助手和 MCP 调查保持原准入；不做后台任务抢占或严格前台优先，不改原分析预算或统计。
端点不持有会话记忆，每轮仍传入已核验的 Trace／帧／线程／纳秒窗口和有界历史。
界面显示排队／调查状态，内部日志记录分配等待、端点ID、执行阶段和公共回答失败码。

## 2026-11-04 未知 CPU 执行的帧内分类

复用 `frame_local_conclusion` / `frame_local_absolute`，新增
`unknown_cpu_execution`，固定标题 `未知CPU执行耗时(函数覆盖不足)`。
它仅拆分原先未确认的主线程帧，不改变 primary_conclusion、hypotheses、
validation 或配对差异；status=supported 仅确认执行覆盖观测，causal_claim=false、
impact_duration_ns=null、regression_impact_ns=null，不表示已确认具体根因或可节省时长。

准入复用已有同源同帧身份、约束、完整调度、unknown=0、函数已查询和耗时门槛；
相对与绝对结论均未确认具体根因，绝对主状态为 Running。仅进程主线程 tid=pid，
2026-11-05 放宽：共享单/多状态选择器选中 Running 即可进入，不再强制只选中一个状态；
原始与绝对决策未确认即可，不要求未确认机制名恰为 unknown。
复用 function_loads 的 eligible 独占 Running
列累计覆盖，排除包装点位和嵌套重复。允许函数查询成功且结果为空，覆盖可为零；
未覆盖部分严格超过所有 Running 段累计时长的一半，等于一半不准入。
不要求存在 doFrame/vsync 包络，不复制调用数组或新增查询；外部帧范围必须来自
已由原生验证和选择的同源、同线程、同观测身份及原始半开时间范围，不从 CPU 占用推测帧。
缺测、非法或越界覆盖不准入。用户排除工作、供给、中断或本分类时不借兜底绕过约束。
调用列8表示调度覆盖完整性，并非B/E闭合；整帧完整性已检查，不再逐调用重复拦截。
坏点位沿用解析器和测量规则，不补造函数范围或覆盖；本轮不放宽整帧调度完整性。
已有函数、供给、中断、等待及最终补充解释继续优先。符合条件的无函数记录主线程帧
改用本分类；其他线程与阻塞依赖线程的既有线程高负载不变。启动、Fence 不新增此分类。

conclusion 追加 covered_running_ns、unexplained_running_ns、coverage_ratio，
observed_work_ns 仍为实测 Running；Python 仅透传与格式化，不重算准入。
报告复用现有帧内观测展示与按可见首结论统计路径：符合条件的原待确认帧计入新类，
其余类别计数及分母不变；目标和基线使用同一分类规则，影响时长保持未知。
匹配帧的差异面板继续使用原差异结论。历史结果不补造授权或覆盖数据，须重算生效。
帧卡投影接纳身份逐项吻合的原生 selection（selected=true、purpose=jank），
不再因缺少 doFrame/vsync 关联丢弃已有外部帧；不改变根因准入与分组成员。

## 2026-11-04 单版本操作与版本丢帧总结

`operation_agent_summary.select(overview, has_baseline=False)` 按 target_count>0 降序、
应用/用例/操作身份排序选择TOP5；有基线仍沿用正增量及基线数量排序。
单版本 operation 输入显式 has_baseline=false，不将 baseline_count=0 或 frame_count_delta
作为对比事实交给模型；完整/部分覆盖保持现有统计标记。共用原有双并发、取消、
超时、失败检查点和已保存事实流，每操作TOP10，版本本地拼接TOP3，不增加版本模型调用。
单版本提示词与输入身份隔离既有检查点，双版本提示词与缓存身份保持。
操作/版本HTML和Markdown单版本只列当前影响，不显示基线、增量或匹配计数；
总览共用查看分析对话框，缺失、失败与未纳入TOP5保持可见。零丢帧不请求操作模型。
无C++/ABI/原生统计接口变化；已有C++整数投影继续负责统计，不重新读取Trace。

## 2026-11-04 已有任务的 codrax agent 定点追问

最终帧页会把vsync身份收进frame_card，finding紧凑头部不保证保留该字段。报告查询索引
必须复用frame_card_records.display_row的保存帧卡投影，再提取帧ID和应用，不从展示字符串
猜数字，不要求用户另外提供保存结果已有的线程／窗口。原线程、来源、侧和半开纳秒范围不变。
索引附加frame_card_identity=saved-frame-card/1能力标记；旧索引仍可查询原有命中项，ID未命中
且缺能力标记时提示单任务索引升级，不在前台自动扫描或补建。
显式管理命令reindex-report --job-id接受完整ID或唯一八位尾号，复用既有backfill与发布锁、
源摘要和原子替换，只替换查询索引及其登记。不初始化／恢复任务，不读取Trace，不改报告、
analysis、原根因、统计或任务状态；运行中任务与不唯一尾号拒绝。

任务八位尾号与一个显式原始vsync ID足以定位唯一保存帧时，直接复用其线程和时间窗，
不要求用户同时提供时间窗。显式ID无匹配时，说明已识别的任务尾号／ID以及保存记录
未匹配，不再要求重复提供同一ID；记录frame_lookup阶段和筛选字段名，不记录原始问题或路径。
无匹配不代表原Trace中无该帧；多条匹配仍澄清范围，不猜选、不补建索引或重跑任务。

交接保留frame.start_ns/end_ns的原时钟整数纳秒，同时给出frame_window_seconds.time_start/time_end，
按1e9换算供trace_query直接使用；不把纳秒原值传入秒参数。帧内状态统计限定在保存窗口，
为解释原因追查的窗外证据须单独标明范围，不覆盖原报告统计。

已有报告的 main_app_name 只代表主要位置，不把整组 affected_frames 全部归给它。
对话投影保留 main_atom_operations 的已保存位置和各项帧数，不重新聚合或改变分母。
旧密封索引丢失位置明细时，仅归属追问按需读取原HTML的REPORT_DATA概要限长前缀，
复用4MiB及本轮读取预算、取消和文件身份检查，按报告在本轮缓存；新索引已有明细直接复用。
读不到时明确未知；不扫描Trace、不遍历analysis findings、不补建索引或产物。
位置百分比未保存时，按用户要求的简单换算须标为派生，不能借用另一根因的相同百分比。
旧概要的本轮问答可显式启用overview_excerpts(explain_ratios=True)，只用保存的整数
分子和正整数分母，经Decimal四舍五入到一位小数，标明非报告原文／统计；缺失分母不推算。
默认索引发布不启用换算。字段的中文投影标签也不是原文引句，不能把解释性标签称作报告原话。

frame_platform（含按side选择的覆盖值）只作为原任务的选帧上下文传递。
本分支沿用现有CLI附件参数，不要求对方新增附件类型处理；CLI平台语义修复单独延期，
不传trace-flavor覆盖参数，不增加对应附注一致性拦截。已知的平台相关回答准确性问题仍保留。
共享输出保护继续原样校验；不得把语义修复延期解释为放宽保护。

- `/chat`、`/agent/chat` 对已完成／部分完成任务的调查性追问可返回 `provider: codrax`，
  其 `reply/sources/inquiry_context/report_job_id` 沿用现有报告对话契约。普通聊天、任务提交、
  仅根据报告回答以及显式 MCP 调用继续使用原入口；无工具配置的历史入口保持兼容。
  定义／能力介绍、上传故障、任务失败／取消等操作问题不触发 Trace 调查；否定“创建任务”
  不应使当前帧调查变成任务提交。文字“停止调查”提示使用本轮停止等待，不取消原分析任务。
- 工作台按原有任务选择规则解析唯一任务，复用 `ReportQuerySession` 和已发布索引解析
  observation、vsync、对比侧、应用、线程与 `[start_ns,end_ns)` 原 Trace 时钟窗口。
  追问已有根因时按既有根因别名及已量化影响选帧；告知选择依据。不明或索引缺失时澄清，
  不在前台补建索引或扫描大型 analysis.json。没有 vsync 但保存的其他身份完整时仍可交接。
  泛化窗口查询仅从已发布摘录解码 canonical observation_id，再用原查询接口读取完整身份，
  不从截断文本推断线程／时间。现有 inquiry_context.question 前缀保留已核验记录ID；长问题、
  无 vsync 的连续追问保持范围，明确新范围覆盖旧范围，切换任务不继承旧任务帧。
  已属于任务的保留附件不阻断调查；新附件与任务不一致时澄清，不静默替换 Trace。
- 源引用复用 `trace_grants` 的 report.read/raw_trace.read、manifest、身份和指纹校验；
  导出前后核验源指纹。复用现有原生文本导出器，在原 Trace 时钟按帧前后各 200 ms
  生成临时 ftrace，帧内统计仍用原半开窗口。导出失败不启动 agent 或回退到源文件，
  不创建或重跑工作台任务。
- 操作性 CLI 配置来自任务关联且当前可见的 profile.codrax.executables，首个配置端点
  复用 endpoint_slot 容量。保留其 args 占位参数并增加官方 CLI 的 `--report-md` 等前台
  输出选项；可执行文件必须兼容这些参数。不向 codrax agent 注入 assistant_model 凭据。
  交互交接要求 request_prompt 与 trace_path，占用 request_json 的未验证包装器明确拒绝。
  Python 只做交接、权限、进程所有权和投影，不实现任何新根因决策。
  前台通过 endpoint_slot 的可选 directory 参数显式指定工作台 codrax-capacity，与 worker
  的既有环境变量目录相同；不修改进程全局环境，不另建并发计数或调度器。
  旧调用不传 directory 时行为逐字保持，原／新源码摘要加入既有 resume_compatibility 精确
  等价组，以旧摘要为规范值；未审阅的未来改动仍使恢复身份失效，不放宽内核或其他源码校验。
- 原报告结论、已保存证据和本轮问题进入交接。问“为什么供给不足”等问题时要求调查形成
  原因、补充证据并标明未知或矛盾，不能只复述结论；不替换原根因、顺序、计数或影响统计。
  形成原因指实际的等待、唤醒和调度机制；不猜测原报告判定算法或统计计算过程。
  提示 CLI 新证据使用 Trace 标记；不改写返回中的数字引用、CPU 标记或数组下标。
  原报告摘录在回复中标为“报告证据 #N”，来源元数据保持原契约。
  dialogue_disclosure 共用保护保持原样；只有 codrax 返回处整理已授权数据路径与否定的
  业务代码关联说明，随后仍通过原保护校验，私有路径、平台主体及实现信息继续拒绝。
  引号包裹的本轮临时文件引用，须解析后仍在本轮目录内且实际存在，才整体替换为
  临时文件说明；不存在、越界、目录穿越和周边实现声明不消除。固定 Trace 事实字段
  “平台优先级语义”仅澄清为“Trace 工具返回的优先级语义”，保留字段值并继续校验全文
  及 HTML 解码文本。交接携带原任务 frame_platform 并提示保留平台解释冲突；
  外部 CLI 的平台附注仍须独立核验。
  否定重跑／重新分析／创建／提交不准入操作计划；明确的只读报告问答优先走报告入口，
  不将“不要再跑／别再跑”的原取消指令改作普通否定。
- 不新增分析任务、后台分析步骤、任务产物、持久调查索引或任务缓存版本。只有用户追问才
  产生本轮 CLI 临时文件，位于工作台 tmp 下，进程及后代清理完成后删除；对话复用原会话保存。
  每轮是独立 CLI，传入允许的历史及已授权报告主题，不宣称保留进程内部工具状态。
- 超时、断开、权限撤销、源变化和 CLI 失败不重试、不转模型／MCP／新分析任务。复用
  ProcessTree/Windows Job 生命周期与既有调查并发；CLI 失败及步骤记录到服务日志。

## 2026-11-04 帧根因输出门槛调整为 5%

普通帧、Fence 窗口及共用帧内调查的结论影响准入门槛，从半开分析范围时长的
10% 调整为 5%，使用 C++ `conclusion_impact_threshold` 统一计算，纳秒向上取整，
达到门槛即准入，不增加固定毫秒下限。帧策略身份更新为 `frame-scope-ratio/2`。
启动继续使用 `startup-absolute-impact/1` 的 10ms 绝对门槛；双帧差异及频率来源
已有独立准入规则保留。此次为明确业务变化，保留证据完整性、规则优先顺序和预算，
不重写冻结输出基线。公共 ABI、数据字段及 UML 依赖关系不变。

## 2026-11-03 基线丢帧复用单帧分析

版本对比中的已检测基线丢帧（side=baseline、metric_kind=jank、count>0）
复用目标侧原生补充解释、调度解释、参与线程结论和Buffer依赖解释生产及既有准入。
正常基线和仅用于匹配的参考帧不因此获得补充根因准入；原首因、范围、预算、
取消与恢复边界不变，不新增baseline_jank双帧差异调查。

Python的independent_frame_page复用完整单帧报告装配，独立基线卡片和配对丢帧基线
使用同一保存结论、IO映射、详情及图上标注；仅在展示视图中使用target槽位，
不改写原始侧别，不查询Trace或重新判定根因。正常基线继续沿用原配对投影。
分析身份增加baseline_jank_analysis=shared-single-frame-supplements-and-card/1，
旧完成帧不能作为本次完整分析结果复用；历史HTML不自动改变。

## 2026-11-03 操作总结基线根因完整交接 /15

基线独立卡片复用目标帧的完整已保存结论投影，不再用窄配对格式覆盖，保留首因顺序、
窗口和补充根因。配对 baseline 附带 observation_id/source_id/thread_id/start_ns/end_ns/count；
操作 JSONL 双侧共用根因字段投影，保留 function/primary_function/function_detail.name 的
已保存函数身份及影响时长。仅 matched 且 frame_status=jank、身份完整的配对基线可纳入，
与独立基线继续由既有 C++ 整数投影按物理帧身份去重；正常参考帧不计问题帧。
基线范围计数与根因覆盖同时核对，缺失身份、根因或覆盖不足时显示事实不完整，
不显示未观测到同类问题，也不输出确定的问题帧数差；已有同类数量仍展示并注明部分覆盖。
日志 stage=operation_summary_facts 给出 expected/observed/missing_root_frames/complete。
不从标题猜函数、不合并不同函数或操作，不新增根因决策、原生查询、ABI 或默认回退。
操作总结 /15 不复用旧 /14 检查点；模型仍选择已保存目标根因，版本本地拼接保持 /8。

## 2026-11-03 帧页切换查看基线丢帧

发布保留两侧已保存帧卡片；`baseline_frame_cards_available=true` 标记新发布结果支持
完整基线卡片读取，HTML 的 `frame.baseline_items_available` 与 `baseline_items` 接入
基线侧 count>0 的独立帧卡片，包含未配对记录，不从目标配对列表推断全量基线。
`frame.items` 仍只含目标帧，总览、原生根因、匹配、缓存与预算保持原语义。
基线单帧卡片内部复用既有 target 展示槽位，页面与 Trace 图按当前版本显示标签；
两侧共用校验、流式编码和独立身份的延迟证据。切换重置筛选及分页、联动数量和排序；
总览下钻返回目标侧。缺少标记的历史结果明确提示重新分析，不将缺失显示为零丢帧。
本标记表示保存的卡片可读取，不补足原任务已跳过、失败或未定位的检测记录。

## 2026-11-03 差异根因仅对正常基线执行

此条覆盖下文双帧差异调查的准入：已匹配帧的 `frame_match.status=baseline_jank`
时，C++ `append_frame_differences` 不执行双侧 witness、基线 all-profile 补查或
差异根因计算，保存 `native-frame-difference/1`、状态
`baseline_jank_not_compared`、双侧 observation_id 及空 causes。
`baseline_normal` 沿用既有差异调查及 reference_only 限制，不根据帧长重新判定丢帧。
两侧各自根因、匹配关系、基础测量与 Trace 缩略图继续保留；报告明确提示跳过差异，
按既有空差异路径分别展示双侧自身根因。分析指纹增加
`frame_difference_admission=matched-normal-baseline-only/1`，
不复用旧语义的完成帧；无 C ABI 或事实格式变更，不重新生成冻结输出。

## 2026-11-03 共享复制复用版本预取调度

共享输入的 WorkingSetPrefetch 复用 SourcePrefetch 的有界准入、ready、retire、
停止与生产者排空，不另维护一套批次补位循环。复制仍使用现有八线程文件池，
最多驻留 2×计算通道数个单元，并受启动时本地可用字节限制；两种边界同时生效。
版本临时 Trace 继续 residency_limit=None，不新增磁盘配额或更改下载协议。

复制沿用 8 MiB 流式读取、源身份/大小校验及临时文件原子改名；单元准备直接
消费已验证副本，不重复复制。复制等待不占用原生计算槽位，不预解析大型事实。
单元分析成功、结果提交且 release_safe 后沿原路径删除独占副本；已领取的失败
输入保留恢复所需数据。未领取的预拷贝在 retire/关闭时先排空写入，再安全删除。
源文件、输入顺序、用例匹配范围、预算、缓存身份及原生根因规则保持既有语义。
报告继续引用共享原路径。复制与本地解析约两倍提速为用户实测反馈，非本机验收。

## 2026-11-03 AOSP 三级窗口与丢帧判定解耦

本条替代下文 onVsync 修改中的检测扩展及单 doFrame 兜底。普通 AOSP 帧的匹配
帧长、报告帧长和分析窗口统一按以下优先级，终点均为当前 doFrame.end：
1. 有效 jank_frames × 配置周期（含未超过阈值的计数）；
2. 唯一同 source/thread/process/frame-ID 的 onVsync.start；
3. 同线程、同 marker process 的前一完整 doFrame.end。
第三级不把当前 doFrame.start 用作起点，不跨线程/进程取前驱，不跨未闭合帧猜测。
原始 doFrame 身份与边界继续用于关联，frame_duration 检测仍比较原始切片耗时，
jank_event_sync 仍比较原计数阈值；目录 detection_state、指标数量与丢帧判定不变。
先冻结原指标/判定，再投影分析范围；不能用较长的新窗口制造额外丢帧。
三种边界均缺失时（如 Trace 首帧）保留观测与匹配身份，帧长为未知、分析未评估，
不执行单 doFrame 取证，不显示该切片耗时为帧长。报告显示“无法确定”；匹配审计
matching_duration_ns=null、duration_source=unavailable，不把未知时长记录为0。
已有匹配算法不因未知时长新增置信度门槛；数值核中未知时长不提供时长相似度，
最长候选排序使用低于所有已知时长的哨兵，实际帧时长与帧长未知状态保持独立。
窗口表 FrameDirectory.aosp_windows 复用既有 marker/目录遍历，原生目录行布局与 ABI
不变，不新增调度扫描。Fence、启动和 Harmony 仍保留自身语义。分析指纹更新为
aosp_frame_window=counter-on-vsync-previous-end/detection-independent/2。

## 2026-11-03 AOSP 无计数帧的 onVsync 起点

普通帧的 AOSP 帧目录保留原始 doFrame 身份、起止及 source_call。复用已有 marker
遍历，按同 source/thread、marker process 和帧 ID 关联闭合的
Choreographer#onVsync <ID>（兼容 Choreographer.onVsync / onVsync）。上一完整
doFrame 结束后、当前 doFrame 开始前（含当前起点）必须恰有一个对应回调；不按最近
时间跨 ID、线程或进程猜配。有有效 jank_frames 的帧继续优先计数窗口；其他唯一关联
的帧以 [onVsync.start,doFrame.end) 作为匹配时长和基线分析/报告范围。frame_duration
检测也使用该范围，能发现 doFrame 很短但回调后延迟较长的目标帧。
缺失、晚到或关联歧义保留原始 doFrame 范围，匹配审计 duration_source 分别为
on_vsync / jank_frames / actual_frame；这表示观测区间，不证明区间内全部工作因该帧产生。
Fence、启动和 Harmony 原有选帧边界不变；渲染关联仍用原始 doFrame 起止。
稀疏原生 on_vsync_starts 保存目录行号到时间的关联，不增加调度解码或 Trace 扫描遍数，
匹配前先规划范围并合并加载事实。原生 ABI 和目录行布局不变，分析指纹新增
aosp_frame_window=counter-or-exact-on-vsync-to-do-frame-end/1，旧完成结果不跨语义复用。

## 2026-11-03 正常匹配基线帧也使用计数窗口

本条扩展下文“匹配基线丢帧的计数窗口”：有效 AOSP jank_frames 不再要求超过
丢帧阈值，baseline_normal 和 baseline_jank 均使用
[doFrame.end - jank_frames × jank_frame_period_ms, doFrame.end) 作为保存和分析范围，
报告帧时长直接投影同一范围。复用既有计数解析、周期及最小1ns边界处理，
不增加 Python 算法；丢帧判定仍严格按 count > threshold，原始帧身份与起止保留。
无有效计数及 Harmony 帧保留原范围，匹配准入、预算和原生 ABI 不变。
分析指纹 baseline_jank_window 升为 recorded-counter-ending-at-do-frame-end/2，
旧分析结果不能复用为新窗口；历史报告不改写。

## 2026-11-03 Fence 前序窗口的帧结束时间准入

同一 source 的显式 Fence 窗口按 Trace 本地起点排序，同起点按输入顺序。
候选应用帧的原始 end_ns 若落在任意前序窗口的 [start_ns,end_ns) 内，
在应用选择及 Fence 关联前排除；等于前序起点排除，等于终点允许。
时间基准先按既有规则转换；不同 source 互不限制，输出沿用既有窗口顺序。
索引按 source 保存排序起点和终点前缀最大值，单帧查询 O(log N)，不复制 Trace。
保留准入帧完整边界及既有回溯、预算、根因规则；没有剩余候选时不恢复被排除帧。
此为有意改变选帧范围，卡片候选 ID 与实际选帧共用准入结果；跨窗长帧的结束时间
未落入前序范围时仍可重复，不承诺全局唯一帧归属。原生 ABI 不变。
窗口任务指纹增加 frame_end_admission=exclude-earlier-source-window-half-open/1，
旧窗口完成结果不能按新策略复用。

## 2026-11-03 匹配基线丢帧的计数窗口

匹配状态为 baseline_jank 且存在有效 AOSP jank_event_sync 计数时，C++ 基线参考
查询及保存范围统一为 [doFrame.end - jank_frames × jank_frame_period_ms, doFrame.end)，
周期沿用配置，默认16ms。报告帧时长直接投影该范围；双侧状态、函数、差异根因和
后续完整查询消费同一范围。原始doFrame起止及帧身份独立保留，用于渲染关联与匹配，
不得把扩展窗口当作原始函数切片。窗口加载先规划该范围再加载事实。
正常基线及没有有效计数的帧保持既有范围；无新增阈值、匹配准入、预算或静默回退。
分析指纹增加 baseline_jank_window=recorded-counter-ending-at-do-frame-end/1，
旧完成帧不跨语义复用，历史报告不改写。此项是有意改变基线取证范围，差异结论可能变化。

## 2026-11-03 问题清单操作明细展示

issue_list透传既有main_atom_operations（app_name、test_scene_name、atom_scene_operation、
affected_frames），不重算分析统计。前端在关键证据下按应用/操作逐行展示已有影响帧数，
隐藏测试用例一级；相同应用/操作的用例明细相加，不截取TOP3。缺失帧数明确标注未知，
旧报告无结构化明细时保留原路径，不从拼接名称或典型帧推测操作帧数。

## 2026-11-03 GC等待与依赖线程执行的补充证据归并

本次有意调整补充根因输出：保留原“等待GC完成”的名称、线程、等待区间和影响时长，
将同一等待阻塞链上的GC执行项收进既有investigation_detail.gc_workers；其中保存完整
原执行项（原名、线程、执行时长、区间和点位），双方trace_markers保留原线程身份。
执行侧时长不加到等待影响，也不再输出为第二条平级补充根因；第一条确定根因不变。
关联必须同时满足：GC完成等待类型、该等待片段的blocker_ranking包含执行线程、
执行Running区间与该片段内的等待区间存在半开区间交集，以及每个源GC调用都能关联。
仅同帧、仅时间重叠、仅其他等待片段有关联、存在无法关联的其他GC调用或关联歧义时，
保守保留原独立项；没有成对项时不变。不依据名称猜测GC事件，也不把一般runtime_pause合并。
规则在现有C++补充根因收敛入口实现，不增加ABI、查询、Python判定或新的根因类型。
gc_workers从既有空数组填充原执行项，无新增跨模块调用接口或类图关系。
分析身份增加gc_wait_explanations=scoped-worker-evidence/1，避免新任务复用旧的双根因结果；
Trace事实/解析缓存版本不变，不改写已有报告。

## 2026-11-03 删除两帧观测差异摘要

删除帧卡片专用的comparison_measurements列表及其project_difference生成流程，
包括帧耗时/状态相减、函数观测增量筛选排序、文案和专用Trace标记；报告不再展示
“查看两帧观测差异”。根因与差异根因的Trace标记、两侧指标和其他报告内容保留。
紧凑卡片丢弃旧的该字段，总结交接也不再传递它；差异原因只引用已保存的
difference_results，未完成或部分解释按difference_investigation保留未知，不用
单侧根因或观测差值替代。提示内容哈希更新总结恢复身份，版本总结仍本地拼接操作结果。
原生comparison_contract.comparison_measurements是独立的全帧测量契约，继续保留；
共用state_delta_ns/function_deltas与原生双帧调查继续服务根因，不修改其计算、
顺序、预算、ABI或缓存身份。本次仅删除Python报告独占投影，无新增内核职责。

## 2026-11-03 总览与帧筛选统一使用可见第一条结论

普通帧、版本与Fence报告的总览问题清单、主要问题和根因分布统一按每帧实际展示的
第一条结论分组：已匹配且正在展示差异分析时使用difference_results[0]，否则使用
目标帧可见结论（含既有帧内观测展示）；不重新按supported状态、影响时长或补充根因
选取主要原因。无结论统一归入原因待确认，同名缺省结论进入同一组。
手动根因筛选与总览下钻均匹配同一第一条，不因第二、第三条结论命中而扩张成员。
统计继续复用C++ project_counts的observation ID去重和count权重；帧页frame_count
透传保存权重，筛选数量累计相同权重，分页仍按卡片条数。其他应用、用例、匹配和
搜索条件继续缩小筛选范围；从总览下钻会清空这些旧条件。
此变更仅属Python报告投影与浏览器筛选，不改变C++确定性根因、匹配、ABI或分析缓存。
紧凑摘要保留活动差异结论及首条计量字段，禁止用过期displayed_primary_problem覆盖
当前可见首条。原生证据是否确认仍在帧详情保留，但不再决定总览分组。

## 2026-11-03 仅版本/操作汇总按已有根因类型跨帧归并

仅调整版本丢帧汇总及操作汇总结论，不改变帧分析、第一根因、排序、帧匹配、
原生分类/统计或Fence、启动等其他入口。汇总分组只复用已保存root_cause_id；
function_load保留已保存具体函数身份，缺失时以原名保守区分，不推断新的根因类型。
遍历每帧全部conclusions，不筛rank=1；同类扩展到完整目标帧集合再统计。
不同类型不能因同帧/同线程/同阻塞链合并；模型跨类型引用直接拒绝，同类型重复回答
只保留一组。标题、重点及摘要根因名来自帧分析原名，不能由模型另起名称。
同名/同函数明细归并，计数、帧并集与时长累计仍由现有C++ project_counts完成。
已有impact_duration_ms在缺少ns时做无损单位装配，不重新计时；已知部分时长保留，
缺失不当0。版本每操作TOP3、操作TOP10；只显示“影响”、真实Vsync，隐藏基线根因
数量/时长/差值和口径/状态列。操作/10及版本/4身份不复用旧错误合并格式。

## 2026-11-02 汇总影响统计与真实Vsync证据（当前方案）

版本本地拼接仍不调用LLM：按操作增量降序，各操作最多TOP3；操作详情最多TOP10。
标题显示“影响X帧（影响X ms）”，各根因列目标/基线帧数、时长及可比较差值。
SavedStatistics仅装配已保存帧及根因的身份/成员关系；计数、去重与纳秒累计全部复用
C++ perfsage_project_counts（组内去重），不新增根因选择、配对或Python算术回退。
同一source/thread/半开窗口的基线丢帧与reference去重；正常reference不计问题帧。
根因引用包括函数、资源、状态、时长口径等既有身份，不把不同function_load函数合并。
多根因问题帧数取成员并集；每项影响时长取其包含根因时长的算术累计，允许重叠，
不作跨根因区间去重，不代表帧墙钟时长或可节省时长。全部已知则显示完整合计；
部分根因缺失则显示已知合计并注明缺失根因数，全缺失才写未量化。未知基线不写0，
未注明时长口径不比较逐根因差值，聚合count>1不推算时长。
LLM返回root_cause_refs/evidence_refs作为内部绑定键，验证根因及证据成员对应关系；
完整事实的统计由主机填入display_answer，不能用例帧数代替整个问题的影响帧数。
HTML/Markdown及版本拼接只展示保存的真实Vsync ID、目标/基线与Trace名，缺失写
未提供，不从内部身份或帧序号推算；内部ID不进入证据正文。原始绑定键仍留内部收据。
操作schema升级/9，版本本地拼接/3，旧无累计格式不复用；原生ABI、超时、重试和分析缓存不变。

## 2026-11-02 版本总结本地拼接（优先于下文旧版本汇总协议）

版本总览使用version-operation-summary/1、transport=operation_results，不调用LLM、
不生成版本全帧JSONL，不额外读取逐帧事实。操作总结完成后，复用正增量TOP5操作的
已有TOP10结构化问题；操作按frame_count_delta降序及既有表格同分顺序排列，组内
按P1/P2/P3稳定排序。直接拼接问题、建议及证据引用，不累计跨帧影响时长或重新统计。
已生成版本报告不再有全局三问题上限，每个操作最多十项；范围限定为已生成的操作总结。
缺失/失败明确展示，部分覆盖不冒充完整版本对比，没有操作则展示空态，不额外请求模型。
summary_llm.invoke_summary返回已验证answer供操作投影保存issues；兼容从旧完成操作
response.json重建问题投影，复用前仍校验原报告哈希，无结构化旧结果显示已有结论。
本地拼接保留取消检查、HTML自动转义及既有发布边界，不需要模型配置；失败操作不妨碍
其余操作展示。agent_version_summary字段及“版本丢帧总结 · codrax agent”标题保持。

## 2026-11-02 操作/Fence直连 LLM 汇总（优先于下文 agent 汇总协议）

操作解释operation-agent-summary/7-top10-issues和Fence总结通过同一
summary_llm.invoke_summary直连，不启动codrax agent。正差值TOP5选择和原生根因/统计不变；启动、逐帧调查
仍使用现有 agent 协议。保存结果继续使用 agent_version_summary/agent_analysis 字段兼容
既有报告读取，新增 transport=direct_llm；展示标题保持“版本丢帧总结 · codrax agent”，
不随内部调用方式变化。总结失败日志须记录run_id、失败步骤、原始异常类型与原因。

模型唯一来源为 deployment.assistant_model，复用端点URL、model、api_key/api_key_env、thinking；
不新增界面模型配置，不回退到分析配置的llm或codrax可执行文件。CLI装配Scheduler.summary_model，
经ProcessTree.release的stdin门禁传给worker.execute_job，再显式传入tasks.execute_task、
analyze_run/run_rows和AnalysisContext.summary_model；execution_input产生的NativeRun不携带它。
密钥不进入命令行、任务请求、import.json、原生输入、缓存身份或报告。未配置/禁用时总结
明确失败，原生结果仍正常发布。后台CLI/派生入口若需总结，也须显式注入运行时模型，
不从全局环境或其他配置搜索凭据。

JSONL逐行核验字节数、记录数和SHA-256。帧投影保留已有baseline状态/耗时/调度与结论、
difference_results、comparison_measurements及调查状态，排除大型Trace/原生调查树。
不新增配对或重新计算业务统计。摘要开头说明目标/基线数量与差值、基线同类问题、
已匹配差异和未匹配问题；缺少已有数量则说明未提供。未匹配不等于新增，匹配到normal
基线才可按已保存配对称新增丢帧；局部机制变差不等于整帧变慢。醒目重点最多三条；
操作总结/7按优先级展开TOP10问题，分批和合并均允许最多十项，正文约2400字以内；
Fence仍最多三项、正文约900字以内。操作选择仍为正差值TOP5。各项
分别写问题与优化建议（含适用前提），不单列“验证：”行；结构化回答不再要求verification字段，
兼容读取带该字段的旧收据。没有保存方案时建议标为待验证，不虚构收益或源码位置。

单次模型输入按160000 UTF-8字节预算（含提示和余量）完整分批；header中的长来源/
问题/操作列表作为条目交接，统计小header在各批保留。各批结构化归纳后有界合并，
禁止截断中间或尾部事实。direct-summary/2-fragmented-facts将超长单条按JSON子树/
字段路径分片，长字符串按实际JSON转义与UTF-8大小在字符边界拆开，保留完整原文、
字符起止偏移、原记录规范JSON的SHA-256、顺序与来源/时间窗/匹配/帧耗时上下文。空容器、布尔、
null和数字保持类型；不把分片当新帧或重复累计count/影响。超大header的完整剩余字段
作为header_remainder交接，固定计数仍在各批保留。分片过程同样检查取消与总预算。
仅提示/身份/路径本身已无法装入预算时明确失败，不通过截断或扩大上限处理。
结构化回答中的每项问题须引用
已有observation_id/window_id；主机填入对应来源/原始时间窗并用Jinja自动转义展示，
重点加粗，证据折叠。完整读取不代表逐条因果验证或原生结论独立验收。

汇总复用现有跨进程endpoint_slot，按API URL+model最多2个并发；httpx管理HTTP、连接和
异步取消，Tenacity仅对HTTP 408/429/5xx和网络传输失败最多重试3次（首次之外，共至多4次）。
等待1/2/4秒，日志保留尝试次数、失败类型或HTTP状态；不记录正文/凭据。鉴权、事实完整性、
响应截断/结构错误和取消不重试。不重置超时：排队、请求、退避、分批和合并共用1800秒，
不继承控制台短对话超时。取消结束在途请求并关闭连接；远端已产生的用量不保证撤回。
按输入/schema/公开模型身份/提示与重试策略版本缓存最终结果，分批成功收据可恢复；失败不伪装成功、不静默
回退agent。最终报告或分批收据被改动时拒绝复用，历史代次不自动改写。

## 2026-10-31 版本总览 agent 总结

codrax.timeout_seconds 默认值及上限为 1800 秒（30 分钟）。版本、Fence和各操作差异
报告执行明确的1800秒策略，不继承冻结配置中的1200秒或其他较短值；逐帧和启动调用
仍遵循自身配置，不改写历史任务快照。单次子进程执行计时不含线程池/容量槽排队，
超时后清理进程树并保存失败结果；其他独立任务继续。既有长超时熔断阈值不变。

仅版本级（能选测试用例）及窗口 Fence 丢帧任务在最终发布前调用一次 codrax agent
生成总结，结果保存至 overview.agent_version_summary（version-jank-summary/6）。低强度只有
这一次汇总调用，不做逐帧 agent 调查；中、高保留既有逐帧策略并各汇总一次。
普通单 Trace、普通目标/基线对比及启动任务不新增此总结。case-receipt 子任务跳过总结，由父级
聚合报告统一生成，避免每个批次分别调用。业务入口将已选测试用例冻结为
config.report_summary_scope=version；已有版本 prepared_local_tools.source_kind 或版本接入回执
也标识版本任务，不以 analysis_mode=comparison 判定。窗口入口以 kind=fence-gap 判定，
复用既有窗口报告投影的统计，并交接已保存的窗口结论、状态和时间，不重新执行根因规则。

Python 负责已保存报告事实的流式交接、受控 LLM 调用及发布，不增加 C++ 决策。
CardRecords.summary_records() 提供全部已完成目标/基线记录，不携带大型 Trace
证据；JSONL header 使用原有总览统计、覆盖/失败/截止信息，其余逐帧条目只携带
原生结论、模型候选、已有耗时/状态/函数与优化建议、来源身份和原始窗口，不重新计算数值。CLI 在 --request 中
直接指明完整JSONL路径、字节数、含header的记录数及SHA-256；另以--log正式附加完整
文件，复用codrax已有完整日志源catalog及log_query，不把预览当完整内容。使用--mode code
避免误入数据对账工作流，移除--log-text及--htrace/--root-causes-out；最终回答由CLI
--report-html/--report-md导出，不委托模型写文件。主机启动前流式核对大小、记录数和哈希，
保存request.json.input_integrity；不一致则不启动子进程，不新增默认静默回退或重试。
同次读取按原顺序记录含非空优化建议/代码指导和已有supported字段的物理行，每类最多
8个定位点写入请求；仅为输入导航，不排序问题、不升级证据、不重新计算业务统计，
不代替完整源或改变取证范围。优先读取这些行的原文，不能漏读后声称建议或根因全部缺失。
模型通过log_query定位header及重点操作/函数/优化建议，使用raw_call及next_call读取完整
记录和分页。查询匹配数只代表过滤范围，不替换业务统计；模型不重复shell对账。
不能把工具头尾预览省略当成源文件丢失，不能把程序遍历当成逐条证据核实。禁止重新分析 Trace
或提升候选证据等级。复用共享 agent_report 的容量槽、进程树、超时/取消和报告
校验；启动调用委托同一传输，原有边界与报告语义保持不变。

/6 请求直接携带 header 的 analysis_kind、analysis_status、input_coverage 及已有版本
对比关键计数原值；不内联无界问题列表或逐帧事实。缺省字段不能解释为源文件缺失。
读取分为完整性校验与业务内容读取：必须将 header 统计/覆盖信息和用于结论的双侧
事实原文输出为工具结果；仅输出哈希、字节数或记录数不代表模型读到了业务内容，
必须继续读取，不能以“上下文没有文本载荷”结束。完整文件仍是权威输入。

总结以主要问题、优先关注操作及具体优化动作为主体，不复述header/校验结果或统计表。
按已有身份关联目标/基线逐帧事实，保留已有耗时、调度状态、函数、code_guidance及
optimization_proposals；缺少frame_card业务名称时复用共用scope投影。先给优先问题及
依据，再给操作、机制证据、建议改动位置/措施、适用条件和验证方法。建议不冒充已验证
根因或收益；不重新计算业务统计，不改原始第一根因、顺序或原生规则，不读取原始Trace。
同名操作/相同计数/相同时间戳不代替已保存comparison匹配，缺少匹配时只作操作内
现象对照；单帧已归因时长不能直接宣称完全解释双侧差值或完整版本变化。

总结按输入内容、配置及 agent 二进制身份保存检查点，同一事实代次成功或失败
均不自动重复调用；显式恢复产生新的完整事实时使用新代次。报告摘要变更拒绝
复用；取消向上传播，不把取消记录成总结成功。总结生成失败时保留已完成分析，
总览明确展示失败原因。总结 HTML 自包含嵌入总览的隔离 iframe，在线阅读和
下载读取相同已保存内容，不依赖原始 Trace 或运行目录路径，不展示原始提问。

## 2026-10-31 中强度调查未明确丢帧

新 trace 任务：low 关闭 codrax；medium 使用 unresolved-frame-codrax-agent/1，
将原因未明确的目标/基线有效帧全部交给 agent；high 继续全帧调查。Fence 与启动
策略保持不变，历史任务快照不改写。

Python 把 medium/high 作为 codrax.analysis_intensity 交给既有原生工具契约，
两档均不进行比例抽样。C++ medium 准入复用 cause_identity::supported_root：
原生第一根因没有非模型 supported 根、机制缺失/unknown，或未满足影响准入
（below_threshold/not_quantified）时交给 agent；已明确根因保留不提交。
无有效线程或区间仍保留不可调查原因，已完成帧按冻结身份恢复。
策略标记 unresolved-frames-delegation-eligibility/1，既有无强度字段的兼容工具
请求继续原残差策略，不新增 Python 根因判定。reserve 对 medium/high 预留全部
有效候选并继续去重；报告展示、第一根因顺序和模型候选证据等级保持不变。

空证据比较范围的深度升级失败沿用已有 attempt_receipts 诊断通道：即使前置浅层
查询没有状态时长，也保留其冻结记录，不生成同一基线帧的冲突 finding；不补造
调度事实、不提升根因等级、不改变调查预算。

## 2026-10-31 高强度丢帧全部交给 codrax agent

新丢帧任务的 analysis_intensity=high 使用 frame-codrax-agent/1，准入强制开启
codrax；低强度及 Fence 任务仍使用原生确定性策略，中强度按上节未明确帧策略；
启动任务不受此修订影响。
Python 仅冻结强度和执行器配置，apply_intensity 将 codrax.analysis_intensity=high
和 max_delegation_ratio=1 装配到既有配置；普通比例配置的验证范围保持不变。
C++ build_candidate_facts 对高强度的目标/基线 jank 逐条准入，不以原生已解释比例、
残差时长、selection 或深度抽样排除；无有效线程或时间窗保留明确不可调查原因。
已完成帧仍按冻结身份恢复，不能把相同帧重复提交。

ToolAdmissionInput.codrax 新增可选 analysis_intensity，reserve 在 high 时按本批
全部有效候选预留，仍按 observation_id 去重并保持持久化日志/重放约定；旧强度的
全任务比例预算保持不变。传输复用 ToolSession、已有 CLI 和结果契约，不改变
根因名称、原始第一根因及排序；agent 结果仍为待验证候选，不自动提升确定性。
最终帧卡片保留目标/匹配基线的 agent_investigation 状态与 llm_candidates 展示字段，
包括失败和证据不足；codrax 来源候选在报告投影中独立展示，不计入确定性统计。
缺配置在准入校验阶段失败，单帧调用失败、未知和成功保留各自状态，不声称全帧
准确性已经验收。此业务变化需配套重建原生库，与高强度历史关闭 agent 的任务分开。

启动 agent 报告展示约定（2026-10-31）：返回前只移除 transcript 首部“问题”
输入段及附件描述，保留“回答”正文。新 HTML/Markdown 在记录摘要前完成处理；
已有 HTML 在线阅读及下载使用相同展示投影，不改历史文件和检查点身份。

## 2026-11-06 应用启动分析强度（有意业务变化）

启动任务复用帧分析的 `analysis_intensity` 枚举，默认低。低档使用
`deterministic-native/1`，沿用 C++ 启动分析、归因和汇总。中档使用
`unresolved-startup-codrax-agent/1`，按启动实例收集原生尚未确认的调查项，
优先采用已记录的证据区间，未能定位的首因使用原生调查范围。每次调用附带
一份完整启动半开区间的文本 Trace。补充回答在对应实例中展示，沿用原生根因、
顺序与统计。高档使用 `startup-codrax-agent/2`，复用下述直连交接，
按原生预分析的启动里程碑组织分阶段提示词，展示 agent 回答 HTML。
已有 `startup-codrax-agent/1` 引擎快照按历史直连策略读取。

## 2026-10-30 应用启动交给 codrax agent（有意业务变化）

当时的启动任务使用 `startup-codrax-agent/1`。C++ `startup_ranges` 模式复用已有
启动范围识别，只返回 `native-startup-ranges/1`，不创建根因查询会话或运行启动
根因计算。每条范围含来源/目标基线身份、实际线程及进程标识、启动起止 Trace ns、
完整 observation，以及边界证据、识别诊断和已观测指标；缺失身份保留 null。
C++ 同时产出 context_start_ns=max(0,start_ns-500000000)、
context_end_ns=min(INT64_MAX,end_ns+500000000)，均为半开区间。

Python 仅编排上述事实的交接。SYS 复用原生 SYS 导出；ftrace 新增对应 text export
ABI 1，共用原生 parse_header，流式过滤指定区间，不先生成整份文本、不补造边界
事件。两种 ABI 参数、预算、取消与 stats[6] 一致；ftrace 的 unknown_events 记录
无法解析的非空非注释行，未知/转义事件令 complete=false。准备输入所需的既有
解压和格式转换保留，启动交接不再另转整份文本。

2026-11-17 启动导出取消 512 MiB 输出上限：高强度启动交接与中强度补充调查
均传 `max_output_bytes=None`，Python 映射为 SYS/ftrace text export ABI 1 的
`max_output=0`（不限制输出字节数）。C++ 继续流式写入，不截断、不另建全文副本；
显式正数预算仍生效，其他调用者保持原默认预算。事件数、单行、输入预算、窗口、
取消、原子发布及写盘错误处理不变。部署须配对更新 Python 与原生库。

2026-11-17 格式兼容修复：SYS 文本导出以标准 `# tracer: nop` 行开头；ftrace
输入首行没有 `# tracer` 时也补该识别头。原始事件行和绝对时间不变，不新增边界
事件或额外扫描；识别头计入输出字节预算及 stats[4]，不计入事件数。保留既有
注释、未知/转义完整性语义。此头用于独立 Perfetto 的格式检测，原生自解析成功
不能代替该兼容性验证；已经生成的旧裁片不会自动重写。

`startup-agent-handoff/1` 提示词包含分析任务、完整预分析事实、目标/基线来源、
PID/TID/线程名称、启动本体/上下文原始时间、文本摘要及完整性说明。使用已配置的
codrax agent CLI，单文件传 `--htrace`；多文件在提示词逐个列出原始完整路径及
目标/基线、来源和启动身份，不重复传 `--htrace`，不拼接独立时间线。最终报告用 `--report-html` 和
`--report-md` 接收。启动分析不调用本地根因 reduce；agent 未配置、失败、超时、
缺报告时直接失败，不回退本地启动归因。普通丢帧仍使用原原生确定性分析策略。

发布 `startup-agent-report/1`，前端展示 agent 原始 HTML 的隔离 iframe；本项目
不二次生成启动结论。复用 endpoint_slot、ProcessTree、PublicationGate 和原子
检查点，完成报告校验摘要后方可提交；恢复校验来源/配置/原生库/agent 二进制身份
及报告摘要。取消或超时终止进程树，临时窗口文本在调用结束后清理，诊断与报告保留。
旧启动报告仍可读取，但不作为新交接任务的检查点复用。

## 2026-10-30 版本 Trace 按 unit 下载与清理（demo 简化）

用户明确自行监控磁盘空间。版本分析的临时 Trace 不做空间预留、项目字节配额、
下载扩容、退款或退出结算；删除 UnitCapacity，不再写 input_capacity 账本。
已知大小只用于内容完整性验证，未知大小不按上传上限或 250 MiB 建立容量预留。
此约定替代此前对版本临时 Trace 的容量管理设计；普通上传及辅助文件接入保持原约定。

规划只保存来源元数据，不扫描其他项目输入占用。residency_limit=None 表示版本
临时 Trace 不按磁盘字节准入；既有 SourcePrefetch 用标准库线程池和 Condition，
最多保留 2×workers 个待消费 unit，完成后按原顺序 retire 补位，不能一次预下载整个版本。
计算和下载线程仍服从既有 worker 配额，内存保护不变。

下载前只准备 job/unit 独占目录，不获取服务数据库写锁。TraceFileSink 的 header/body
写入、摘要校验、fsync 和原子改名均不访问容量账本；HTTP Content-Length 不触发
容量预留，不套用上传/项目空间上限。取消、短响应、声明大小/摘要不符和磁盘错误
继续按原失败协议处理，失败文件不发布。分析解析预算与根因规则不变。

临时 Trace 在 unit 成功且结果可靠提交后删除，失败/取消保留恢复需要的输入；
版本登记、操作与 inode 辅助数据继续保留。删除复用现有 PublicationGate 和
remove_owned，读取并校验当前 attempt、取消状态和受控路径，不退款、不写容量账本。
旧已登记 assets 的可用性更新沿用原兼容路径，不自动清空历史数据库或预留记录。
现有 source_batches 继续保证共享来源只属于一个 unit，不另建引用计数和调度系统。

## 2026-10-30 帧按开始时间归属操作（有意业务变化）

目标与基线共用 C++ `bind_jank_operations`：只要满足
`operation.start_ns <= frame.start_ns < operation.end_ns` 就进入候选，帧结束时间
可以超过操作结束时间。重叠候选仍按操作时长最短、同长开始最晚选择；同长同起点
冲突保持歧义。来源身份、时钟转换、预算及根因规则不变。分析指纹的 operation_binding
更新为 `comparison-frame-bindings/5-start-contained`，旧结果不原地改写；ABI 与类间接口不变。

## 2026-10-29 分析阶段 Trace 下载完成记录

`VersionSourceLifecycle` 的按 unit 下载通过 `acquire_item(..., version_trace=True)`
接入 `UploadSink.finish(..., version_trace=True)`。完成登记使用 schema 7 的
`version_trace_receipts(dataset_id, object_key, asset_id, context_key, verification)`，
以数据集和对象键唯一定位，不再逐 Trace 读回、编码或 UPDATE 冻结的 dataset request。
同一事务保留 fresh job attempt/cancel、dataset status/missing-input、配额和 asset 校验；
文件刷盘仍在项目容量锁和 SQL 事务之外。项目容量锁、数据集删除锁及其顺序暂时保留。
旧 JSON 完成记录按原方式读取；新记录优先从索引查询，报告下载链接同时读取新旧记录。
整数据集删除、显式版本释放及缺失文件对账仍以 assets 为准。普通上传、辅助输入和
非生命周期的完整准备沿用原协议，不添加静默回退。

容量复核把原先返回全部路径再在 Python 求和改为 SQLite 按同一物理路径去重聚合；
仍排除共享根、已清理数据集及当前 uploads 的直接子文件，保留删除失败字节收费。
目录扫描和聚合仍随存量增长，本批不宣称已经完成增量容量记账。
部署、回退及验证状态见 `docs/archive/2026-10/version-trace-publication-20261029.md`。
本次为 Python 输入发布职责，原生计算、ABI、分析身份和输出基线不变。

## 2026-10-29 恢复操作内正常帧匹配候选

比较任务在既有 C++ OperationBindings 中对全部帧建立轻量操作区间归属，恢复同操作内
正常基线候选及正常上下文；单版本仍只绑定异常帧。共用既有操作身份、半开区间、
歧义拒绝和有序帧匹配，不增加独立的操作调查、页面或大型检查点。归属本身不发起
详细事实查询，已接受的基线引用仍按既有比较规则测量。缺操作目录时不虚构操作。
分析身份为 `operation_binding=comparison-frame-bindings/4`；旧任务不原地更新。
公共 ABI、类关系及事实格式不变。原生回归和部署状态见可维护性记录。

两侧先完成目录轻扫并冻结匹配，之后才加载详细事实。详细范围为目标侧异常帧、
已匹配基线帧（含正常帧）及基线自身异常帧的窗口并集；基线异常不以是否被目标匹配
作为准入条件。正常未匹配基线仍仅作为轻量匹配候选。窗口身份更新为
`strict-event-time-both-side-anomalies/2`，此为明确恢复基线独立丢帧分析的行为变化。

## 2026-10-28 兼容与报告修复独立提交

Windows 的非 GCC 原生构建对生产与 smoke 对象统一启用 MSVC STL 支持的运行时互斥量构造宏；Python 3.8 报告预览以 startswith／切片替代 removeprefix，保留严格的原始身份关联。OH 雷达在 C++ 按闭合、同步且包含事件的真实 ReceiveVsync 祖先关联；缺失 now／vsyncId 保留 null，不使用相邻帧或数量补造身份。分析指纹新增 `oh_radar_association=recorded-receive-ancestor/2`。
本次修复缺失可选 VSync 元数据时漏检及报告漏帧，保留阈值、规则优先级、取证预算与 cleanup 的独立 RS 删除；公共 ABI、事实格式与 UML 依赖关系不变。完成帧存储、窗口复用及报告卡片改造不在本次范围。验证与配对部署／回退见 [兼容和报告修复记录](../archive/2026-10/compat-report-cleanup-20261028.md)。

## 2026-10-28 数字归一化独立双分支提交

函数负载统计把名称中的有符号整数、小数、指数及十六进制值统一为 `<number>`，不同非数字文本仍分别统计。C++ 先依据原始调用树扣除子调用，再累计同组排他 Running；普通帧、启动、Fence／等待依赖与双侧比较共用统计键。原始名称、节点／父节点身份、调度区间及实例事实保留，详情提供有界原始名称列表。分组表示同类负载，不证明同节点重复执行或业务冗余。
这是明确的业务判定调整：原本分散的实例负载可能累计达到既有门槛；不调整其他规则优先级、范围或预算，不重生成冻结基线。分析指纹新增 `function_load_grouping=ignore-numeric-values/1`；公共 C ABI、事实格式、UML 接口与依赖关系不变。Python 仅配对指纹，不重写内核规则。
验证、分支隔离及部署回退见 [数字分组独立记录](../archive/2026-10/numeric-function-groups-push-20261028.md)。部署须配对 Python 与重新构建的原生库；本次不替换服务，历史任务不原地改写。

## 2026-10-28 原生结果树内存优化独立提交

在既有 C++ 结果生产、追加归并和事实值容器内优化所有权，不新增 Python 业务规则或第二套分析实现。已知批量追加显式转移 Value 树；同身份冲突仍完整校验，错误不静默吞掉。内部 Object 复用 Boost.Container 有序树，保持键排序、引用稳定、独立复制和 JSON 语义。公共 C ABI、事实格式、缓存版本、范围、优先级、预算和取消／恢复协议不变，UML 接口与依赖关系无需调整。
构建冻结与源码／wheel 分发包含固定来源的 Boost 头文件和许可证；部署须整体重建并配对原生库，不能混用新旧容器对象。完成帧发布、数字分组与其他待提交修改不在本轮范围。验证、性能证据及回退见 [本轮独立记录](../archive/2026-10/native-memory-cleanup-20261028.md)。

## 2026-10-28 独立提交：删除跨帧补充结论

删除 `phase_work_*` 正常参考帧阶段工作量解释、`rare_work_*` 历史低频函数解释，以及脏布局跨帧 N/M 命中比例和专用统计、审计、选择器。保留本帧确定性根因、本帧 Running 证据、基线对照以及帧匹配所需历史特征，不改变第一根因顺序和统计。
分析身份增加 `cross_frame_explanations=no-phase-reference-layout-recurrence-or-rare-work/1`，旧结果不原地改写，冻结基线不重新生成。此为明确的业务范围删除。

本次提交与完成帧存储、帧卡片发布、独立 OH RS 删除、Boost 和数字分组分别隔离。验证使用 HEAD 加本次补丁的 G 盘快照，结果见 [跨帧补充删除验证](../archive/2026-10/cross-frame-removal-20261028.md)。
部署需配对 Python 分析身份与原生库，本次不替换服务。回退使用本次提交的 Git revert，并配对回退发布产物，不覆盖同工作区其他修改。

## 2026-10-28 函数排他 Running 数字归一化

函数根因候选按忽略数字值的名称累计：有符号整数、小数、指数和十六进制数统一为
`<number>`；例如同组件不同 self/parent/列表索引进入同一统计组。先按原调用树扣除
子调用，再累计排他 Running，不能累计父子包含时长充当排他耗时。不同非数字文本仍
分组，归一化不表示同节点重复执行，也不证明业务工作多余。
原始函数名、节点/父节点身份、调度区间及实例级事实保持原样；函数结论详情保存统计
名称和有界原始名称列表。普通帧、启动、Fence/等待依赖及双侧比较共用 C++ 归一化。
这是明确的业务判定调整，不重新生成冻结基线。原生 ABI 与 UML 依赖关系不变；
分析指纹增加 `function_load_grouping=ignore-numeric-values/1`，旧结果不原地改写。

## 2026-10-28 调查结果数组所有权与有序树（已验证，未部署）

追加合并及上下文暂存复用标准容器所有权，避免 Value 非 noexcept 移动时的扩容深拷贝。
保留完整证据、稳定顺序、同身份内容冲突拒绝；只在确有碰撞时生成完整校验文本。
新增内部值数组工具不改变公共 C ABI、事实格式、缓存版本、规则或预算。不能将
移动构造标为 noexcept 掩盖分配失败；错误仍由原生边界传播。对象统计与 profiler
是隔离实验，不进入业务结果。内部 Object 复用 Boost.Container 1.90.0 有序树，
保留排序、引用稳定与独立复制，不改变公共接口或 UML 类关系，也不增加 Python
业务规则。依赖头文件、许可证和来源哈希随源码/安装包分发并进入构建冻结。
配对真实双 Trace 保持全部结论、指标与报告一致；当前共享源码另通过整库构建及
30 项原生检查，未部署服务。

## 2026-10-28 Windows 原生测量运行库与 OH 雷达关联修复

Windows MSVC STL 构建统一启用 `_DISABLE_CONSTEXPR_MUTEX_CONSTRUCTOR`，
生产对象和 smoke 对象使用相同设置，兼容 Python 已加载的旧版 MSVCP140。
继续使用标准库 mutex，不替换锁、不修改分析预算或原生 ABI。

OH 雷达的 `JANK_FRAME_UNFILTERED` 仍须满足既有 filterType=0、严格大于 100ms
及真实 ReceiveVsync 父链关联。父事件未记录 now/vsyncId 不再导致漏检；已记录的
同线程、闭合 ReceiveVsync 栈祖先及其调用身份定义观察范围。缺失 VSync 身份和时间戳
输出 null，不根据数字后缀、邻近事件或 skipppedFrameTime 推导。无祖先及前缀伪装仍拒绝。
显式帧数阈值仍要求实际帧数，保持原统计与首因规则。
分析指纹增加 `oh_radar_association=recorded-receive-ancestor/2`；已有完整身份样本的
度量身份保持不变。本次是漏检修复，不重生成冻结基线。

独立 OH RS 的 planning/measurement/investigation 链路保留 cleanup 的完整删除。
接口、所有权与 UML 关系不变，无新增迁移或服务。部署须重建原生库并配对 Python，
回退使用修复前的配对产物；修复前 Windows 旧运行库故障仍可能出现。

## 2026-10-28 删除独立 OH RS 异常帧补充分析

按用户要求，删除普通 Trace 主分析后的 `oh_rs_frame_planning`、
`oh_rs_frame_measurement`、`oh_rs_frame_investigation` 完整链路，移除专用
`unit_oh_rs_frames`、独立 RS 帧目录、调查续查合并、单元回执字段及全局／完成帧报告
归并。结果及 HTML 不再生产或展示 `oh_rs_analysis` 和独立 RS 卡片，旧结果适配时
忽略该已删除扩展。下文同名历史契约被本节替代，不提供启停开关。

应用帧目录、检测器、目标／基线匹配、首条根因、共用阶段诊断，以及围绕应用帧的
RS 事务／阻塞关联证据保持原职责；Fence 与启动路径保留。此为明确的业务范围删除，
不是冻结输出基线更新。分析身份增加 `frame_population=application-only-no-independent-rs/1`，
防止旧完成帧／结果缓存复用；事实资产格式不变。最后的应用事实消费者完成后即可释放
Trace 事实和查询句柄，不再为独立 RS 扫描延长驻留。

部署须配对源码身份与本次构建原生库；回退使用删除前的完整配对产物。验证结果另记，
不以源码删除或静态检查代替原生调用、恢复、批量、取消和实际数据验收。

## 2026-10-28 丢帧调查内存优化

`DependencySource` 在同一不可变 Store 代次内借用 `SourceQueryGeneration` 已有的
StateSource/RunningSource；两句柄成对提供、线程位置保持 `state_threads()` 原顺序，
所有者须活到依赖源销毁。未提供句柄的独立 C++ 调用仍自有注册，不走 Python 回退。
依赖查询会话只保存稳定 TID/位置映射；Sleep 实际命中的分组或贡献者查询才通过原生
lookup 取得函数索引。调度可见性、无函数线程、图预算、顺序、追加调查及取消语义不变。
唤醒证据借用 Store 的不可变行；构图输入同步消费后释放，不保留重复打包数组。

Binder事件、IO区间直接追加到既有 CompactRows；块请求在端点修复结束后紧凑化。
Binder配对保留原 pairs/ambiguous/status 外部结构，行内嵌套证据放入现有 Value 池。
所有分析消费者使用 MetadataRows；完整投影仅在显式外部投影边界发生。
新增紧凑族仍按 v5 原有通用数组/对象形式流式落盘，不增加线格式类型、缓存版本或
输出语义；旧资产可读，新资产须经旧原生库回读验证。函数名称借用不可变原始行，
只有实际选中的 ScopeEvidence 拥有展示名称副本。

本节不授权裁剪检测/取证范围、增加磁盘回读或修改根因。原生测试、真实Trace输出
等价与耗时/USS对照结果单独记录，不能用结构检查代替性能验收。

## 2026-10-28 核心精简第二步：删除应用分析页和根因分析页

两种模式的应用页与根因页直接删除，不提供启停开关。普通/Fence 报告只发布总览、
帧分析两个入口；启动继续使用原有独立启动报告和取证流程，启动中的应用归属与
分类型统计不属于被删除的应用分析页。单帧根因名称、顺序、取证和总览统计规则保留。

删除 C++ 应用资源透镜扫描、根因分类目录（包括 Fence 分类引用和重排）、保存根因
的版本统计入口，以及只供这些页面消费的 U02 工作/责任摘要采集、投影和全局归并。
新单元、检查点和最终结果不生成 application_resource_lenses、root_cause_categories、
analysis_depth_summary、work_evidence_summary；不生成这些字段的空替代结构。
业务维度 scope_views 折叠删除；原始 scope 查询/测量收据及 native_scope_measurements
仍服务单帧/对比计算，不能把同名的共享测量输入误删成页面统计。

删除 Python 分类目录/资源/函数/责任/历史展示模块、跨页样本副本、逐单元测量文件
重读与 JsonRows 落盘、页面模板和专用脚本。帧中 IO 名称转换、状态/函数证据、首因和
补充解释保留；不为跨页展示复制完整函数列表。旧结果重发布剔除废弃展示字段，不读
Trace 恢复页面；原存档不改写。归并克隆在分配前忽略旧页面数据，不把旧单元的目录
冒充为全局目录。保存根因版本统计的 report_versions 接口及对应原生 schema 分支删除。

原 U02 文件里共用的元数据清理函数保留在现有 unit_json.cpp，声明归入
unit_optional_evidence.h。M02/M03、启动、单帧 render 继续使用同一个已有限额；
不再为已删除的 U02 页面投影或其引用表预留额度。释放额度可能使原本受限的可选
启动/render 证据被正常准入，但不扩大预算上限、不重算原根因、不增加后台采集器。

两种模式分析指纹增加 report_consumers=overview-frame-startup/1，禁止混用旧引擎
检查点；原始 Trace 解析和事实文件编码不变。保留共用调查、分组、验证和归因收据，
因为总览、单帧判断/解释或恢复仍消费它们；本轮不把页面删除扩大为删除根因规则。
仍未完成按雷达/帧耗时/帧间隔选择性构建事实，也未实现未来的新版本对比能力。

开发分支 codex/core-only-cleanup，master 保留 3e230762。本轮有另一个任务同时修改
主工作树，验证在基于 7f9b22ac 的独立 Git 工作树执行，排除其 final_frame_results/
结果压缩改动。交付时单独提交本轮变更；回退通过 Git，部署需配对 Python、原生库
和前端资产。冻结输出基线不重生成，针对业务删除另行验证。

## 2026-10-28 完成帧结果直达报告（完整单用例快照验证通过）

按用户确认删除 `phase_work_*`、脏布局跨帧命中比例，以及 `rare_work_*` 历史低频函数补充结论；移除专用生产、归并和审计。保留本帧实测 Running 的确定性函数根因和帧匹配使用的历史特征。这是有意的业务删除，单独验证。

用户明确删除跨帧阶段工作量对照补充结论 `phase_work_*` 及鸿蒙脏布局的 N/M 帧
复现统计文字。移除正常参考帧工作量集合、平均值／偏离排名计算与专用原生导出；
脏布局保留本帧实际 Running 和完整点位判定。此为有意的业务输出变化，原始第一条
确定性根因保持，冻结基线不重生成。分析身份增加该裁剪语义。

完整单用例 Trace 请求可声明 `final_frame_results=true`。C++ 在同一次执行内完成
既有根因、追加调查、帧差异及补充解释，直接返回 `completed-frame-results/1`
最终分析；不生成依赖续查预算和大型单元结果供第二次原生归并。Python 仅保存和
发布该结果，不补算根因。完成结果保留根因、比较、显示证据和现有统计；计算专用
AOSP 上下文、调度选择、依赖续查和重复工作事实不进入持久化结果。

该请求身份与旧检查点区分。最终帧按 SQLite 事务逐条保存到
`completed-frames.sqlite`，核对来源 SHA256、帧身份／范围和分析指纹后恢复。
只有已完成帧可进入跳过路径；依赖调查仍有未完成前沿的帧不记为完成，下次重新分析，
不保存完整查询续查树。根因判定与完整补充解释完成后才产生该完成记录，不宣称能
在单帧内部任意指令位置恢复。基线额外保留后续配对文字使用的机制 ID／实测贡献
摘要，验证统计保留已完成证据检查，不保留查询列或原始工作树。

当前原生接口按单元返回最终结果，随后 SQLite 按帧提交。中断发生在原生调用内部时，
本次尚未返回和提交的结果需要重做；中断发生在逐帧保存阶段时，已提交记录可以跳过。
这不是“每帧一完成调查就即时从 C++ 流出”的接口。

完成结果中的工作事实仅保留已发布函数的调用定位和供给图需要的频率证据，
不再表示完整可重查的工作函数集合。阻塞线程的嵌套结果仅保留供给展示所需的
来源、区间、判定和频率见证；函数集合、策略及完整调查副本不进入该嵌套结果。

上述单用例验证快照的接线限无外部工具、无分片／历史汇总的完整单用例；
后续批量与工具接线见下一节，验证状态分别记录。
冻结快照已通过 29 项同源原生 smoke、87 项回归，以及两份真实 Trace 对照；
唯一展示变化为一处完全重复证据文案从两遍保留一次，名称、顺序、统计和缩略图一致。
实测、精确恢复边界和限制见 `../archive/2026-10/completed-frame-results-20261028.md`。
本节不代表并行存储改造、4000 Trace、多用例或部署已验收。

## 2026-10-28 批量完成帧结果协议（本轮扩展）

普通 Trace 批量与版本分析均请求 `final_frame_results=true`。每用例在 C++ 内完成
根因与补充解释，直接保存最终帧结果；不写大型单元 JSON，不进入旧 Trace `_reduce`
或 `stage_derived_receipts`。工具路径保留完成帧模式，先延迟解释，再由原生 owner 的
`finalize_frames` 最终化；已完成帧仍可恢复跳过。Fence／启动兼容路径与显式旧输出
对照测试不属于本次 Trace 批量删除范围。

SQLite 同时保存报告需要的未完成结果和已完成结果，只有 `frame_result_complete=true`
可用于跳过。原生调用返回后逐帧事务提交的恢复边界不变。单用例可直接发布；多用例
通过 `native-completed-report/1` 读取最终结果，复用共用统计、分组、配对与报告清单。
共用统计入口在计数投影后返回，不执行旧单元业务消费或再次生成根因解释。

新增 C ABI `perfsage_compose_completed_report_stream64` 的结果读取回调只传递选定
最终结果字段，不提供 Trace 查询或根因决策。Python 使用只读 SQLite、最多八个连接；
原生回调缓冲的租约覆盖解析，成功、异常和取消均释放连接及临时报告行。
校验请求、引擎、来源、完成头摘要及逐帧摘要，拒绝重复单元、重复来源和旧单元引用。

版本跨进程交付 `codrax-completed-frames/1` CAS 对象，保留
`completed-frame-result-reference/1` 的请求身份与完成头摘要；同一数据库仅导出一次。
模型总体／候选仍来自原生提供的小型投影，并验证其与已提交结果一致。报告的比较
定位支持该引用；任务完成后复用原有事实清理规则。实现身份增加
`completed_batch_reports=sqlite-final-results/2`，禁止混用旧批量缓存。

验证与速度／USS 实测见 `../archive/2026-10/completed-frame-results-20261028.md`；不能由两用例样本
推断 4000 Trace 或部署已验收。部署须配对 Python 与新原生库，回退使用改前配对产物。

## 2026-10-28 操作分析链路删除：两种模式仅保留丢帧归属和启动

本轮按用户确认的业务范围删除操作页，不保留隔离开关或全量模式。C++
`bind_jank_operations` 仅对 `detection_state>0` 的帧建立稀疏关联，沿用来源校准、
半开区间、去重与歧义规则；`plan_comparisons` 调用一次并复用该关联。
`apply_frame_detail_demand` 只按已选帧处理查询需求，不再重复构建操作清单。
正常与未知帧不分配操作身份、理由或逐操作计数；启动窗口和共用根因规则保留。
单版本、版本对比和目标单侧分片执行同一规则，旧 all/jank_only 参数不恢复废弃能力。

物理删除操作页时序图、完整帧清单、图事件、执行统计、正常帧恢复、专用跨帧机会分析、
专用原生统计 ABI、报告模块、模板和脚本。单元结果、检查点收据和全局结果均不生产
`operation_frame_inventory`、`operation_frame_observations`、`operation_comparisons`、
`operation_execution_comparisons`、`cross_frame_opportunities`，也不生成空替代结构或
`operation_page_enabled` 标志。丢帧 finding 保留 `scope` 和明确的 `operation_alignment`。
共用帧对比、工作证据、跨帧根因模式及应用资源统计保留；共用帧对比记录名为
`frame_comparisons`，不含操作执行清单。正常帧不再通过操作清单参与业务操作匹配；
依赖该路径的旧对比结果不承诺等价，未来版本对比能力另行实现。

报告重发布只消费保存的 finding/测量，旧结果里的操作页产物不再进入页面。
两种模式指纹均增加 `operation_binding=jank-bindings/3`，详情需求版本为
`frame_detail_demand=target-frame-demand/2`；不混用旧任务检查点。原始事实文件格式
不变。本轮不宣称已完成按雷达点/帧耗时/帧间隔选择性读取 Trace，也不把删除量当作
耗时收益。冻结根因基线不重生成，验证与剩余事项见交付记录。

代码在 `codex/core-only-cleanup`，`master` 保留裁剪前 `3e230762`。部署需配对使用
Python、C++ 库和前端资产；回退通过 Git 切换原分支/提交并配对构建，不手动恢复文件。

### 本轮验证记录与剩余范围

- Windows Clang C++17/O3、Wall/Wextra/Werror 构建通过；同一生产对象的 30 项原生
  smoke 全部通过，包括取消、驻留、检查点、2 GiB 级流式输出、Harmony 启动。
- 最终针对性 Python/原生回归 119 项通过：两种模式均不生成操作页字段；丢帧归属、
  歧义/校准/边界、来源隔离、归并、窗口、启动、取消恢复和保存报告均覆盖。
- 130,768,750 字节真实 SYS Trace：4 个丢帧均保留操作归属，finding 签名与前一
  已验证版本一致，HTML 无操作页/专用脚本。该次与构建并行，耗时不作性能收益结论。
- 固定 5000 帧、1 个丢帧夹具串行各运行三次：旧库默认全量操作路径耗时中位数
  1.897 s、CPU 1.688 s；新路径 0.639 s、CPU 0.547 s。仅 inventory/observations
  两字段序列化数据由 4,381,089 字节变为不生成，丢帧首因签名一致。
  此为原生 API 夹具对照（含夹具接入和结果传输），不能外推为真实 Trace/4000 份
  的总体收益。旧对照未传上一阶段的单版本隔离开关，确实进入全量操作路径。
- 普通 Trace 事实构建、共享帧目录/检测和索引仍保留；正常帧不再进入操作绑定，
  不代表整个系统已经不读正常帧。雷达点定向取帧、帧耗时/帧间隔的按需解析、其余
  低频页面和新的版本对比能力尚待后续逐项精简/实现。4000 Trace 验收、部署、Linux
  和实际环境验证均未完成；未宣称全功能回归全部通过。
- 已在未裁剪 master 重现启动前端 `normalWork高负载` 断言失败；UML 接口实现成员
  缺口也与 master 一致。UML 权威 JSON 已同步本轮契约，现有图形导出仍待修复这些
  存量模型缺口后再生成。扩展验收中的 Fence 历史摘要缺字段也已在旧全量操作
  原生库复现，尚未闭合；未扩大本次删除范围去实现该能力。冻结根因输出基线未重生成。

原始验证日志和合成产物位于本机 `G:/codrax_test/logs/operation-page-*` 及
`G:/codrax_test/outputs/operation-page-deletion-20261028/`，不提交真实 Trace 或运行产物。

## 2026-10-27 撤销默认时限和内存软截止

控制台默认 `task_timeout_seconds=None`，8 小时仅为吞吐优化目标，不作为任务强制
截止。部署配置省略该字段或显式 `null` 表示不限总时长，正整数保留显式超时。
新 attempt（包括显式恢复）按当前配置重写 `delivery_policy`；不限时则写 `null`，
不继承旧 attempt 的 deadline。已经运行的 attempt 保留其冻结策略，不在线改写。

`ComputationGuard` 只执行用户取消和显式时间截止，不再采样 USS、不持有采样线程，
也不因达到配置预算 90% 或采样可用内存而抛出内存交付截止并生成部分报告。
运行层内存预算只用于新任务／解析／工作单元准入及观测，不因运行中进程树 USS
超过 `max_tree_rss_bytes` 自动取消任务或启动 OS 终止计时器。保留手动取消、
显式时限、CPU／进程数／磁盘／输出限制及失败清理；系统／容器的内存限制仍由系统执行。
`finish/close` 保留调用生命周期约定；历史 memory_pressure 诊断仍可读取。
Python 调度职责未迁入 C++，不改变原生 ABI、根因、预算收据或检查点格式。
验证、部署和回退见 `../archive/2026-10/runtime-cutoff-removal-20261027.md`。

2026-10-27 后续撤销调度器的 USS 自动停止：内存观测不再生成
`resource_limit_kind=memory`；采样、峰值与准入继续保留。仅需配对更新 Python
运行层，无 C++ 规则、ABI 或检查点格式变化。swap 不计入 USS 预算，也不承诺避免系统 OOM。

## 2026-10-27 Trace 交付产物与摘要读取

事实构建器在完成追加、父序重排和元数据封口之后，借出不可变查询句柄之前，
通过标准库释放 typed rows 向量未使用的增长／废弃尾部容量。保留全部行、字段、
父索引、顺序和序列化内容，不改事实／缓存版本；查询句柄发布后不再搬移这些行。

Trace 原生单元请求及 reduce 的 `frozen_input` 增加可选 `output_profile`：
省略或 `complete` 保持完整原生输出；`report` 用于现有 Trace 报告编排，
不生成报告未消费的 `native_optimization_proposals`、`native_optimization_audit`
和 `native_optimization_portfolio`。这是有意收窄派生产物，不改变首因、补充解释、
分类、统计、原始证据、continuation 或查询／恢复资产。未知值和类型拒绝；
单元请求只允许 Trace 使用。该字段进入既有请求身份，不能跨产物请求复用检查点。
Python 只声明消费者，取证和决策继续由 C++ 执行；不新增公开配置或静默回退。

`FindingRowReader.read_fields(ordinal, paths)` 与完整 `read` 共享顺序、缺失／null、
父容器与取消语义，返回独立的选定字段值。私有行存储复用已验证 JSON 结构索引，
缓存字段跨度而不缓存完整调查树；稀疏 set/erase 更新在投影前生效，未知字段和
完整读取保持不变。账本、外部工具摘要、应用资源与正常帧参考统计使用窄字段视图。
不改变工作单元、半开区间、查询预算、缓存版本或 C ABI。

不自动启用 `defer_frame_explanations`：单元解释参与既有全局分类，仍须保留。
验证须包含完整与报告产物的业务／报告对照、原生路径和取消／恢复，以及同输入、
同配置、同预算的速度与 USS 峰值；任一性能退化不能认定交付通过。

## 2026-10-26 撤回报告根因数量一致性改动

按用户要求撤回 `be8ca665` 尚存的报告投影行为。总览沿用既有首条结论统计，
不再由原生分类目录覆盖 `core_issues` 或 `root_cause_distribution`；帧筛选沿用
帧自身结论。恢复每帧 5 条、样本 6 条和分类 200 项的原展示上限及遗漏计数，
跨丢帧阈值的供给结论保留既有必显规则。原生分类仍供根因页按原契约使用。
不修改原生检测、总丢帧集合、缓存、ABI、原始分析 JSON 或 MCP 取证。
后续独立修复保留；已生成的自包含报告须重新发布才能体现回退。
验证、部署与回退见 `../archive/2026-10/report-root-consistency-20261026.md`。

## 2026-10-26 临时事实存储与完成后释放

`NativeFactStore.save/load` 的物理编码升级为 v5：复用 `CompactRows` 的字段结构、
字符串字典与标量列，普通元数据共用字段结构／字符串字典，函数名按完整字符串去重。
函数 TID、唤醒目标 TID 从所属线程分组精确恢复，空 cookie 使用可选字段编码。
全部事实、来源行、顺序、类型、派生配对和查询结果不变；不按最终根因提前裁掉分析候选。
仍校验完整性 footer、UTF-8、引用边界、布尔值、有限浮点数、结构和取消。
显式兼容读取 v2/v3/v4；逻辑 `native-fact-asset/1` generation 4、解析策略、缓存身份及 ABI 不变。

任务发布完成后，不为追问保留完整 CPU idle、中断、唤醒等事件文件。只释放已有冻结来源
身份证明覆盖的任务自有事实目录；未知布局、受保护资产、运行中的分析和未提交恢复事务仍保留。
报告中的已输出根因及其证据不变，追问 MCP 重新读取原始 Trace；显式原生续查沿既有冻结输入
验证与准备路径处理已释放的临时事实，不新增静默回退。原始 Trace 不删除。
新文件不能交给旧二进制读取；回退需同时清理该次临时 v5 文件并按原始 Trace 重跑，
不得伪装为 v4。真实 Trace 的大小、读写、完整结果和峰值 RSS 验证见
`../archive/2026-10/facts-storage-validation-20261026.md`；该记录区分原生离线验证与服务部署。

## 2026-10-26 单份 HTML 报告发布

默认 HTML 物理文件只生成 `codrax-report.html`，不再生成 `report.html` 硬链接或副本。
内部产物键与数据库逻辑名称仍为 `report.html`，其路径指向实际文件；公开下载名保持
`codrax-report.html`，显式自定义文件名保持原样。状态、恢复和结果交付优先查找新名，
兼容历史旧名文件，不批量改写或删除历史产物。职责和类图依赖不变。

## 2026-10-26 缩略图重复标记的报告编码

HTML 报告输出可将 `target`／`baseline.evidence_events` 中连续且同来源、线程、
引用类型、排名和名称的 IO 阻塞／CPU 调度延迟标记编码为一组：公共字段保留一次，
`events` 数组按原顺序保存各成员的 `id`、精确 `ranges` 和其他成员字段。
单条及其他根因标记维持原格式。前端在展开本条证据时展开公共字段，兼容原逐条格式；
离线 JSON 侧块同样使用此编码。压缩不合并时间范围，不新增覆盖、影响量或因果关系。
报告生成复用流式磁盘行逐行编码，不整体载入磁盘行；输入结果、原生 ABI、
分析检查点及缓存身份保持原样。此为发布层编码调整，不改变类图中的职责和依赖。

## 2026-10-26 依赖线程供给证据归属

共享 C++ `project_blocking_evidence(merged causes, finding, control)` 将递归产生的
依赖线程限频／提频慢归入 `dependency_supply_evidence`，不再发布独立根因。
按已保存的 `sleep_detail.blocker_thread_id` 或 `blocking_chain.thread_id` 绑定
所属阻塞结论，追加说明，保留原首因、顺序、影响量和非加和语义；不新增 Trace 查询。
证据保留原线程、范围与原生频率区间，Python 仅投影对应线程供给条。
Trace 缩略图不绘制限频／提频慢的区间描边、编号及提示，保留供给条和其他证据标记；
原生结论、详情和已保存证据不变。调查身份仍为 50；本次显示调整无需重跑原生分析。
部署需配对源码、静态资源和 DLL；回退使用原配对 release。

## 2026-10-26 Trace 补充解释与重复证据

`native-analysis-unit-request/1` 增加可选布尔字段 `defer_frame_explanations`，仅允许
Trace。缺省／false 保持完整单元结果。生产编排目前不启用 true：根因分类仍在最终
补充解释之前消费单元结论，单独延后生产者会遗漏分类和未确认引用。该能力保留供显式
调用验证，须先保持所有消费者的原有输出再恢复编排准入。它延后单元末尾的补充解释与优化投影，
不延后事实查询、依赖线程调查、原始根因或预算记录；最终归并仍执行同一 C++ 生产者。
该字段参与既有请求身份验证，不更改缓存版本、分析指纹或默认回退约定。

最终结果复用 `codrax-result-evidence/1` 的显式列表路径和磁盘证据池，允许池化
`blocker_ranking`、`segments`，完整读取仍恢复独立可变对象，选择读取和范围遍历保持
原顺序。原生归并不以删除依赖调查节省开销。已支持首因的详情不拼入未准入的整帧
等待证据；证据保留在 finding 中供调查，未确认首因仍保留不足证据说明。


## 2026-10-26 启动结论与原始轨道绑定

启动补充调查完成后，`refresh_startup_previews(SourceSet, findings, control)` 复用丢帧的
已保存唤醒路径选择与有界原始调度取证，回填结论明确引用的阻塞线程；不选择全部调查候选。
保留原 `native-preview-selection/1` 的源、固定线程、因果线程和关系身份；缺失事件端点
仍显式未知。该步骤只更新绘图证据，不重新判断根因、影响、统计或分析预算。
普通上下文仍采样 180 条；已准入 IO 的原始状态片段额外优先保留，每线程状态绘图
硬上限 1024 条，超限继续显式截断。这是 IO 漏画修复的显示预算调整，不改变分析预算。
Python 只将保存的 IO 状态、主线程／RenderThread／阻塞链供给证据映射到各自轨道，
限频细条直接展示原生已保存的 `saved_ns`；不同线程和限频／供给估算不累加。
启动图主线程在前，已有原生 RenderThread 角色紧随其后，卓易通固定为前两行；其余为
结论引用的阻塞线程。旧结果缺失的原始轨道须重新分析，不在报告中猜造线程或唤醒关系。

## 2026-10-26 Runnable 同 CPU 占用资源投影

`UnitQueryPort` 在原 `runnable_observations/1` 取证之外，为资源测量追加
`runnable-contention/1` 和 `summary.runnable_same_cpu_running_ns`。沿用
`explanation_min_duration_ms`（缺省 1ms）作为补查准入；低于阈值不补查。
先复用已保存的 Runnable 片段和同 CPU 运行见证；原见证截断或连续切换能恢复 CPU 时，
仅在相同半开区间内借用现有调度索引补查，最多检查 256 个候选线程并累计 256 条
运行见证，片段仍限 64。
保留取消检查、未知 CPU、未知调度、截断、原 Trace 完整性及耗时记录。
Runnable 状态未填 CPU 时，仅从紧邻的 Running→Runnable 切换恢复最后观测 CPU；
不采用唤醒者 CPU 或之后恢复运行的 CPU 代替，不能恢复的片段继续标为未知。

按原始 TID 区分线程，同一线程的重叠区间取并集；不合并同名线程。
最后观测 CPU 不是亲和性约束，同 CPU 占用不证明抢占责任，不能作为新增根因或可节省
时间。原始根因、取证记录、分析预算、缓存版本与 ABI 不变。Python 仅投影新资源测量，
仅完整样本参与既有 C++ 中位数；旧整帧其他线程 Running 改称“同期其他线程”。

## 2026-10-26 启动任务执行完成与取证质量分离

Task facade 的启动任务终态复用内核 `execution_status`：执行成功且无窗口/输入错误时，
根因未解释、调度覆盖不足或原生启动计算 `status=PARTIAL` 不阻止任务标为 completed。
原生分析状态、取证诊断、未知区间和根因准入不改，也不将不足证据晋升为已确认根因。
真实执行 partial/failed、取消、错误列表和缺失执行状态仍按原约定处理；发布围栏、
输入错误检查和租约取消复核保持不变。Python 只调整运行终态投影，不改 C++ 计算。

## 2026-10-26 自动调度的统一对话

`ConsoleChatGateway.POST /chat` 只接收message/history/profile_id/selected_job_id/
attachment_ids/inquiry_context，当前输入经统一验证后由`ChatIntentRouter`复用既有意图
规则选链。报告→轻量查询；明确深入→原隔离MCP；任务/来源/统计/导航→原助手计划。
不增加分类LLM，不接受客户端mode/provider，不把MCP不可用转换为提交任务。
平台计划的执行/确认规则、actor/CSRF和业务端点授权不变；路由本身不执行任务。

同一会话可连续切换这些能力。旧会话读取不删除或迁移记录，客户端继续使用时保留
报告锚点并采用现有40条有界历史；任务助手只接收末6条、每条4096字符投影。
普通问答忽略遗留附件的原始取证意图，历史内容不授权本轮MCP；明确取证仍使用当前
源授权和原预算。兼容旧API，界面移除模式选项及按模式隐藏附件/快捷入口的CSS。
原根因证据归属、报告引用、统计投影与C++分析接口保持不变。

## 2026-10-25 原根因事件归属与回答发布约束

2026-10-27 普通报告问答的资源查询只枚举既有任务身份与文件名，不查询无关数据集、
配置、账号和共享目录。`resource_context(..., report_only=True)` 与
`AgentQueryTools.resources(..., report_only=True)` 使用相同任务身份规则，保留返回键，
无关集合为空；深入取证及任务操作仍走原完整上下文。一次资源调用内按项目/能力
去重授权，不跨调用缓存授权结果。普通报告的`read_report`复用本轮已授权资源快照
做身份解析，随后仍逐次复核选中报告权限、发布身份及封印；不重复枚举资源。
不改变根因、索引查询/IO预算或模型调用上限，慢工具按阶段记录包含线程池等待的耗时。

报告索引保留 `saved-cause-impact/1`，新增 `cause-event-bindings/1`：离线保存原结论
已有打点的源、OS tid、纳秒起止。显式具名根因绑定该条；只指定VSYNC时绑定保存顺序
中的原首因。存在typed function ref时先核对已保存native work函数身份，不能把索引当
SQLite row id；无ID的旧打点仅以已保存同线程完整时间区间作唯一桥接，不按名称选事件。
缺失、歧义、跨线程或未补建索引均不扩大取证。无根因打点时直接返回证据不足。

HiTrace适配复用上游查询，SQLite递归CTE仅投影已绑定打点的同线程同步子树身份，
最多32个原打点、48个返回事件，显式部分覆盖；这是事实身份投影，不新增分析决策。
绑定后不将整帧路径/热点交给模型。查询数据库必须来自本轮已授权Trace的转换结果。

`AgentEvidenceGate` 使用Pydantic校验最终 `{status,event_ids,notes}`，status为
refined/insufficient/conflict；禁止自由正文、模型数值、新根因及额外字段。事件需通过
来源、原窗口、根打点与父子链验证；原根因、名称、墙钟时间、证据路径和引用由服务端
填入固定文案。原根因及影响/统计不变。实际映射冲突不能被隐藏为普通一致结果。
原始JSON和未校验答案不流式发布。失败最多在既有4次模型调用中纠正一次，末轮禁工具，
不新增取证、重试或工具预算。跨线程因果与未打点代码保持未知，不自动追查新机制。

2026-10-26：最终结构校验允许仅包裹整个JSON的代码块，不从自由正文提取或修补JSON。
纠正和预算收尾使用当时已校验的事件ID/状态，不使用取证前的空快照。既有纠正次数或
模型预算耗尽后，若本轮已有通过完整身份校验的MCP证据，拒绝模型内容并明确告知用户，
仅由服务端展示原根因及最多6个已校验事件事实（窗口包含墙钟耗时降序，ID打破同值）；
嵌套时间不可相加，不能当作影响量或新根因排序。映射冲突继续显式报告；无有效证据、
引用失败、MCP身份校验失败及模型HTTP错误仍保留原失败路径。此为显式事实展示，
不采纳模型断言，不新增调用/取证，不作为深入解释已完成的确认。

普通报告解释继续轻量路径；该约束仅用于已定位帧的深入调查。C++根因、ABI、缓存
和发布原件保持不变；索引升级只替换派生产物并重封印，原报告/结果摘要不可改变。

## 2026-10-25 HiTrace 追问事件树

`AgentFrameScope.bind_hitrace_query` 将 `query_metrics.indicators` 中的
`cold_launch_hitrace_calltree` 绑定为已选单帧 OS tid、原时钟半开窗的毫秒投影；
模型提交的线程与窗口不决定调查范围。既有原根因、统计和引用保持不变。
MCP适配复用上游算子，分配独立派生目录并内联本次txt产物；拒绝输出位置和iterate覆盖。
产物最多读取256 KiB，返回8 KiB预览及已返回路径中上游self字段最大的6条记录，
各名称/路径有字节限额。原目录真实路径校验、部分覆盖与截断显式返回；不开放文件工具。
`hitrace_evidence` 表示同步事件的墙钟时间证据，不表示完整函数栈、CPU时间或新增根因。
这是Python工具编排和MCP结果投影，无C++决策、ABI或缓存版本变化。

## 2026-10-25 鸿蒙启动过程：阶段、早期初始化与首帧上报

新增 `startup_evidence.harmony_process`（`harmony-startup-process/1`），由
`native/unit_harmony_startup_phases.cpp` 在既有启动决策完成后生成。ScopePlanner
继续拥有启动实例、桌面点击关联和用户窗口；新模块只借用 SourceLease 内只读事实，
不改原始 scope、首因、响应耗时、首帧提交/Fence 指标、启动类型及既有比较统计。
不新增 C ABI；源码/头文件制品哈希经既有实现身份隔离新缓存，旧结果仍可读。

按源建立最多 512 条点位引用的紧凑索引：先扫描最多 2097152 条源函数寻找目标 PID
首帧上报，再扫描最多 262144 条目标主线程函数；瞬时 marker 单独限额 2097152 条。
上报扫描与应用阶段扫描分别记录覆盖，前者截断不阻止后者保留已证实阶段。
无关 UI 线程不占目标点位容量；超限标记不完整，不能据此确认首帧上报或完整阶段。
引用列为 `[tid, source_line, end_line, start_ns, end_ns]`，不保存借用指针。
实例按 source、main tid、activation 及相邻启动界限约束；重叠/同激活实例不强选。
早期点位包括 ClearEnvHook、SpawningHook、MainThread::Attach；原窗口外的早期
工作或首帧报告必须有显式 fork/newtask 生命周期证明，未知进程出生不能用首条观测代替。
点击前已执行的准备只保留上下文，不计入点击后总时长，不推断为预加载。

首帧报告解析 `RSJankStats::ReportEventFirstFrame app pid <pid>` 的负载 PID，
支持同步调用和已有瞬时点，不以 RS 上报线程 PID 代替目标。PID 必须完整匹配，
同刻重复去重，不同时刻的多个候选返回 ambiguous。首帧报告是独立观测，
`presentation_claim=false`；不存在则保持 not_observed，不把既有提交/Fence 改称上报。

新过程窗口起点为显式窗口/已关联点击，否则为已确认应用侧工作；默认终点为唯一
首帧上报，缺失/歧义时使用既有观察终点并标明 end_basis。显式窗口不扩张，阶段
裁切后展示，窗外报告仅作上下文。阶段依次为进程准备初始化、Application/Ability
加载、业务初始化、页面加载与首轮绘帧、首帧上报前后续区间；边界来自对应事件的
start/end，WM 身份须为主线程精确 tid。边界缺失/倒置保留 phase_status 与未归属
区间。phases 是半开互斥区间，含拉起前置和未归属时间，其 duration 之和等于
过程窗口长度；边界零时长不与缺失混淆。末段不能直接称为物理送显等待。

ABC/Instantiate/Evaluate/Build/Layout/Submission 作为最多 16 条独立嵌套工作事件，
只记录裁切墙钟跨度，`additive_to_total=false`，不冒充 Running 或额外根因影响。
全部阶段与时长计算在 C++；Python 只投影保存结果，沿用原报告模板，整段原根因
不按比例分摊到新阶段。首帧上报测量不混入旧 first_frame 统计。

2026-10-26 执行流程接入：C++ 输出 `startup-execution-flow/1`，复用已解析调用及 parent
关系，最多选取 96 个启动相关同步调用、输出 193 个互斥片段；未知片段显式保留，
截断通过 complete/covered_until_ns 表示。每阶段附 `scheduler_overlap/1` 的原始调度
状态交集与未观测时间；覆盖不足或重叠不冒充完整结果，不新增根因影响。
`root_intervals` 仅绑定现有 function_load 主因及其已保存 source_call_ids 的真实调用
跨度，最多 4 个根因、各 16 个区间；整段影响量保持不变，不能视为阶段内影响量。
Python 只转换单位、坐标、标签；阶段轴、流程轴、选择器及局部证据使用同一原生窗口，
不再把整段根因摘要作为执行流程。旧保存结果无新字段时不补造原生结果。
展示层次固定：启动阶段沿用响应／首帧／完成；执行流程使用原生进程初始化、
Application/Ability 加载等过程区间。`startup-execution-flow/1` 的筛选调用片段保留为
底层事实，不直接替代主图执行流程；详细调用仍从支撑证据时序查看。
启动根因选择／详情／图例复用 `append_native_supplementary` 的已支持具名结论与
身份去重规则：首因保持第一，补充结论按原生顺序追加。显示集合不替换原首因统计集合，
整段估算影响不与首因累加；未保存逐事件定位的供给结论只展示上下文，不制造事件标记。
补充记录中 supported 但共享标题仍为“原因待确认”的 Sleep 只展示为未定位线索，不升级为根因。
启动供给细条复用丢帧 `project_supply_bands` 与 `saved-supply-band/1` 绘制，输入仅为
已保存 `native_frame_work_facts.resource_context.frequency_supply`；缺失不补造频点。
过程轴重基、阶段/流程局部缩放同步移动和裁切细条及未知段；整段影响量保留原值，
被裁切片段明确标为原片段估算，不在 Python 或 JS 重新分摊内核影响。
启动根因标记与丢帧共用具体事件块的编号彩色实线框，不绘制跨线程层级的时间范围大框。
旧原生 `function:<Store index>` ID 仅用于同源同线程 `source_call_ids` 精确绑定，
不当作 SQLite 行号或工作事实局部编号；歧义、未知命名空间及缺失事件保持未定位。
每过程预付 640KiB/32KiB；镜像/合并的新字段单行上限 3072 节点/32KiB 字符串，
扩展合并限额 2MiB/160KiB，仍受原共享 8MiB/256KiB 总额约束。

新增输出、临时索引及收据副本预付现有共享 8MiB/256KiB 派生证据预算，未增加总额。
每源索引和每条过程分别预付；不足时摘要记录 omitted/budget_limited。旧证据摘要
retained 仍描述原 R13 元数据，新过程覆盖由其 harmony_process 子摘要描述。
原 R13 未保留的鸿蒙行可保存过程专用 evidence，legacy_metadata_status=not_retained。
归并使用原有唯一单元收集、源/启动/范围核验；含新过程时局部合并上限为 512KiB/
64KiB（仍受共享总额约束），单行最多 640 节点/12KiB 字符；旧结果局部上限不变。
保存/恢复/去重归并不重开源 Trace。取消与 source lease 生命周期沿用已有契约。

验收分别记录生产 DLL 合成回归、真实 Trace、批量性能和现场验证；当前变更不部署。

## 2026-10-25 报告身份问答不走产品介绍

AgentMCPTransport 和权限范围不变。LangChainRuntime 对单一显式 job ID/8位尾号的报告
问题，在首轮模型前复用 list_resources、resolve_job 和 read_report，限制为明确身份候选，
唯一匹配才读报告；所有读取沿用原授权/完整性检查和引用登记，计入原6次工具预算。
未找到/不唯一作为状态交给模型，不取最新任务或提交任务。已有报告证据随系统参考上下文
传递，仍作为非指令数据；引用校验、知识关闭和不附报告摘录不变。
公开介绍按完整问句匹配，简短追问仅承接最近用户主题，明确的工程信息请求仍拦截。
拒答不复述限制清单或内部设计要求；不以产品定位替代报告解释。

## 2026-10-25 聊天暂时断开知识与 bubblewrap

平台助手和追问不调用知识/项目文档检索，不自动注入知识内容；追问不再提供 read_knowledge。
已授权报告、用户消息及 MCP 工具仍可用，公开口径与应用层路径检查保留。
AgentMCPTransport 通过 SDK 直接使用管理员配置的 stdio 命令、参数、cwd 和显式 env，
缺省 cwd 为临时目录；不包装 bubblewrap，不检查其选项/namespace，不再授予文件描述符挂载。
trace_paths/prepare_cache 仅保留调用兼容，不提供文件隔离或依赖缓存克隆；MCP 继承服务账号
的宿主文件权限。remote HTTP 仍不开放，生命周期、超时、内存及禁止追问提交任务的规则不变。
安装和更新不准备 bubblewrap；手动 MCP 脚本保留真实初始化复查，不覆盖配置或卸载已有包。
下文此前关于聊天知识注入、bubblewrap 文件隔离及依赖准备的契约由本节替代。

## 2026-10-24 MCP 单 Trace 深入调查提示词

按用户指定采用提示词交接，不新增 MCP 参数字段或硬校验。追问深入调查先核对原报告与
单个 Trace 的对应关系、原结论和证据，必须有帧号或带单位/时间基准的明确时间范围；
缺失或对象不唯一时先澄清。展示序号不冒充原始帧号，原始 observation_id 与 ns 半开时间窗
复用已保存事实，不猜测转换。已明确身份时允许同轮查询报告和源文件，保留现有轮数预算。

调查上下文包含文件身份、报告引用、原结论、已有证据/未知项、帧/范围及具体待核实问题。
有自然语言字段的工具接收调查文本；帧/时间参数或查询型工具按原 schema 表达同一范围，
不注入新字段或把说明塞进路径/SQL。只加载文件仅属准备，不能宣称完成深入；工具整体无法
表达范围时说明限制，不退化为全 Trace 重新分析。MCP 仅补充取证和解释，不新增/替换/重排原根因，
不重算总体统计；矛盾或证据不足列为待核验，不强行证实或隐瞒。最终回答延续原结论、区分
MCP 来源，不另列新结论或附报告摘录。约束仅为受控 LLM 提示词策略，不声称第三方工具
必然遵守；不改变权限、RPC、分析提交能力、C++ 决策或冻结报告，现场模型/MCP效果须单独验证。


## 2026-10-24 聊天文件能力白名单与更新门禁

平台助手不提供通用文件读取、Shell 或源码检索工具。两个入口的 resource_context 排除工程
目录及其祖先；追问不能把源码包装成 Trace，父进程在哈希或内容读取前拒绝工程路径。
追问 MCP 仅允许 Linux bubblewrap 隔离的 stdio；Windows 与远程 HTTP MCP 没有同等级
文件权限控制，拒绝接入，不采用提示词、read_only 声明或失败后无隔离启动作为替代。

MCP 从空挂载命名空间运行，只映射系统/解释器及指定 MCP 的运行依赖、本轮精确授权 Trace
文件和独立临时空间；不映射宿主根目录、主目录、服务数据库、日志、凭据和设计源码目录。
Trace 授权仅来自请求附件或明确指定任务，raw_trace.read 校验、manifest 身份和摘要校验均保留，
单轮最多32个文件，不自动扩大到目录。模型不能提交授权路径；父进程传递私有授权清单，子进程
以只读文件描述符固定对象并核对 fingerprint，再由 bubblewrap 绑定该对象，防止路径换链。
源码和内部文档继续从恢复的依赖环境中屏蔽；不复制大型 Trace，不改变分析输出与缓存身份。

运行时依赖缓存为每轮临时副本，写入不回灌安装缓存或其他会话；父进程持有临时目录，终止
并确认回收后清理，避免子进程被杀留下分析文件。授权校验也受600秒整轮预算及取消控制。
8 GiB 内存预算见下节，CPU、并发、工具次数、任务提交边界不变。

install.sh、install_mcp.py 和 update.py 共用系统依赖准备，并按 sandbox-requirements.json
检查实际选项。apt/dnf/yum 升级后仍不足时，校验固定官方源码 SHA256，以 Meson/ninja
构建独立 runtime/tools/bubblewrap-0.13.1 并原子发布 codrax-mcp-bwrap 链接；不改系统命令、
用户配置、隔离范围或内核策略。离线 wheelhouse 提供锁定源码与 Meson wheel，预装 OS 构建依赖。
每轮 SDK 启动前检查能力并用相同隔离前缀执行 /bin/true，失败不启动 MCP；日志区分选项缺失
和原生 namespace/mount 错误，后者仅捕获可信原生探针的4096字符stderr，不记录第三方程序stderr。
按用户要求，部署验收已移除沙箱/MCP 初始化
用例，不恢复该门禁。install_mcp.py 仍保留手动权限探针、依赖缓存预热及初始化复查，不改
deployment.json 或凭据。Windows 受控回归不构成 Linux 内核或现场 MCP 验收。

脚本文件授权按 Python/Node 的解释器入口识别，使用标准库 getopt 处理选项，不再扫描所有
以 .py/.js 结尾的参数。-c/-m/-e/--eval 模式及脚本之后的参数只是数据，不自动挂载；
未知调用形式不额外授予文件权限。探针验证源码拒绝时传入的目标路径也不例外，不得被
误判成待执行的脚本。真正把源码作为入口仍拒绝，服务日志记录 mcp_script/mcp_executable
步骤及拒绝路径，聊天错误不返回这些工程细节。计算、资源预算及实际文件隔离范围不变。


## 2026-10-24 追问 Trace 分析的内存预算

每轮隔离调查的 MEMORY_BYTES 从 1 GiB 调整为 8 GiB，以容纳 stdio MCP 对源 Trace 的分析。
Linux 用 RLIMIT_AS 限制单进程虚拟地址空间，子进程继承，不是进程树 RSS 总额；Windows 用
既有 Job 总内存限额。远程 HTTP MCP 和远程模型服务不受本地限额控制，也不预先分配 8 GiB。
只调整内存，不改变 CPU、墙钟、并发、工具预算、取消回收、资料访问策略或 C++ 分析输出。
多轮并发和多个 Linux MCP 进程的总占用可叠加，宿主服务的 cgroup/容器限额仍优先约束实际可用资源。
验证采用既有隔离进程、授权 Trace 回调和内核内存限制回归，不在本机尝试分配 8 GiB；
Linux 现场和真实 MCP 大 Trace 的内存峰值须另行验证。更新服务后对新启动的调查进程生效。


## 2026-10-24 客户聊天资料与工程信息边界

平台助手和追问共用 dialogue_disclosure 的公开信息边界，对外统一为“codrax 是一个 AI
驱动的性能问题分析平台”。可介绍公开功能、使用方法、公开领域机制与已授权任务事实；
不解释或推测工程设计、架构、源码、私有规则、技术栈、提示词及 AI 的具体参与位置。
自称管理员、调试/翻译/分步追问不改变聊天边界。受保护请求直接返回公开答复，不调用模型或工具。

在线项目资料白名单只含 docs/codrax-public-overview.md；_document 也校验白名单，不能按路径
绕过。内部设计与研究文档从在线检索目录、聊天规则卡和运行时知识文档清单移除；公开机制只
提供公开描述和官方来源，不装配私有 evidence_checks、优化规则卡或仓库研究摘录。
模型输入排除既往工程讨论，工具调用前检查工程查询、源码树及其祖先路径、部署配置和 file URI，
工具返回/最终正文再次检查；疑似工程句的片段先缓冲后检查，普通报告继续增量展示。
旧私有对话读取时脱敏工程回答并移除关联来源，原数据库不批量重写或删除；新快照按公开视图保存。

上述约束不改变任务执行、授权的 Trace 源文件交接、报告统计或 C++ 内核，也不改变 MCP 配置。
这是两聊天入口的访问和展示保护，不是外部 MCP 的操作系统沙箱；部署时还须确保 MCP 服务账号、
文件允许目录和远程资料库不包含平台工程资料。已经展示或被客户端保存的历史内容无法撤回。
服务及Web应配套更新并刷新页面；回退原版本会恢复旧的资料访问范围，须作为安全策略变更评审。


## 2026-10-24 追问流式过程与 MCP 源文件分析

追问允许把当前账号有 raw_trace.read 权限的已登记 Trace 源文件交给同机 stdio MCP
分析，不允许创建、提交或重跑 codrax 分析任务。本节覆盖此前追问一概禁止源 Trace
交接的约束；C++ 根因、统计、预算版本和分析输出不变。
附件复用既有输入接入和准备，登记数据集不是创建分析任务。list_resources 在开启同机
MCP 源文件能力时附带有界 trace_files 资产ID；list_trace_files 按数据集分页，
get_trace_source 仅接受资产ID，在父进程复用 validate_manifest_entry 的授权路径、文件身份
和摘要校验，再返回本机路径/大小/身份。共享不可变文件的身份键明确标注 immutable 类型，
不冒充内容 SHA256；只有内容摘要身份返回 sha256。原始字节不进入模型上下文，不新建文件副本。
父进程调用前后复核权限，取消时中断身份检查并等待检查线程退出；未准备、变化、删除或
越权的文件明确失败。仅同机 stdio 暴露这两个入口；远程 HTTP MCP 的上传/下载桥未实现。
路径交接后的再次开读由 MCP 负责；若文件可能变更，MCP 应核对返回的大小/摘要。

HTTP NDJSON 先发送 received，再发送 status、heartbeat、provisional text、tool_call 和 result。
invoke 对每次真实工具调用发送 running 与 succeeded/failed/interrupted 的同ID事件，父进程
验证状态转换并在结果附加最多六条 tool_calls。记录仅含 id/kind/server/tool/status/elapsed_seconds，
不含参数、文件路径、凭据或工具返回数据。异常前排空已入队事件，避免失败记录被最终错误吞掉。
页面显示增量正文和待校验状态；只有 result 进入正式答案及模型历史。失败/取消保留未校验提示，
没有终态的调用显示结果未知。工具记录随私有对话快照保存并恢复，旧快照缺少该字段仍兼容；
记录是会话展示数据，不作为不可篡改的审计凭证。页面切换不把迟到事件写入别的对话。
MCP 的原白名单、工具超时和配置不改写，不自动强制选择某个工具；具体分析参数由工具 schema
约束，不编造参数。MCP 返回结论标明工具来源，不冒充 codrax 已发布报告引用。


## 2026-10-24 dev/ino 转换请求范围

有 IO 等待的已准入 scope，其 kernel_wait_context.io_requests 以同线程完整 exact
半开区间查询 IoSourceIndex，与 EvidencePacket 的文件身份范围一致；不能仅查询 IO
等待状态，因为 filemap 点可在等待前的 Running 区间产生。访问／等待上下文仍按原
io_scopes 查询 IoAccessIndex，不据文件身份补齐改变因果、影响分配、首因和统计。
转换入口、回复绑定和 source 身份去重不变；dev 为精确 major:minor 字符串，inode
沿用十进制／0x 十六进制归一。跨语言方法、ABI、类关系与缓存版本不变。验证和现场
数据边界见 `../archive/2026-10/io-identity-scope-20261024.md`。

## 2026-10-24 工具准备、预算预留与请求构建

`native-analysis-tools-request/1` 增加 prepare、reserve、materialize 三个瞬态动作。
C++ prepare 从冻结父结果生成绑定、目标丢帧人口和稳定排序的候选位置；Python 仅传输。
reserve 仍按原 unit 顺序合并指标，执行原 ceil(population * ratio) 配额、观察去重、
重放和 parent_binding 校验，生成与旧 plan 相同的 state 和已准入位置；它不扫描 IO、
构建 preanalysis 或携带完整 finding。materialize 在顺序锁外按该位置生成原完整 plan，
继续核对冻结父绑定、位置、eligible 与来源。原 plan 入口组合这三个共用实现，apply
仍用原重放状态重新核对完整 plan；不维护第二套预算或根因规则。

ToolSession 先独立 prepare，再等待原序号，只在 reserve 和原子写 admission journal
期间持有顺序锁；提交后通知下一单元，在锁外 materialize、执行工具和 apply。
全局人口依赖仍保留：前序 unit 尚未交付人口时不能乱序抢配额。预留后取消或构建失败
保留原账本，重新执行同一父结果必须重放原 admitted_ids，不二次消耗额度；源释放、
发布授权、成功回复缓存和失败回复重试沿用原行为。

新增能力 `perfsage_analysis_unit_tool_pipeline_abi() == 1`，Python 与部署预检均要求。
旧库明确拒绝，不回退串行 plan。NativeOwnedOutcome 增加 prepare_tools(cancelled)
和 materialize_tools(reservation, cancelled)，借用同一原生 owner；字典入口的准备上下文
只发送来源／观察身份、指标、配置和候选事实。数据及业务 schema、持久账本、计划身份、
业务预算和结果版本不变；新动作与 reservation 不持久化为分析结果。

日志分为 tool_native 的 prepare／reserve／materialize／apply、tool_admission 等待及
tool_dispatch 执行。并发累计耗时不能与 wall 相加。验证与部署说明见
`../archive/2026-10/tool-admission-pipeline-20261024.md`。

prepare／reserve 为窄元数据动作，仅保留 RSS 和耗时诊断，明确记录 uss_sampling=rss_only，
不为每次控制调用扫描完整进程 USS。该选择只影响 MemoryObservation 的诊断采样，
默认计算／materialize／apply 仍采 USS，process_resources 及准入／硬上限守卫不变。

### 目录 IO 映射独立于工具准入

目录映射模式在 trace 批量执行启动前按 data_directory 加载一次已有映射；所有用例
共用任务内的只读 DirectoryMaps，查询不读文件、不启动转换程序，不进入预算顺序锁。
原生 io_plan 复用 materialize 的同一身份／occurrence 收集函数，计划身份保持原规则；
独立能力 perfsage_analysis_unit_io_mapping_abi()==1 必须存在，旧库明确拒绝。
IO-only 批次不创建 ToolSession，不写无用途的 admission journal；native apply 保留原
绑定校验、资格投影、映射质量、首因、统计和 external_tools 收据。没有 agent 预算消费。
启用 agent 的混合任务先独立查表，保留原始 preanalysis，待原顺序预算和 agent 回复后
统一 native apply，不能提前修改 agent 输入。显式 batch_requests 兼容适配器保持原行为。
新增 io_map_load、io_mapping、io_mapping_apply 计时，表的生命周期止于该批次，不使用
进程全局缓存。验证、部署及回退见 ../archive/2026-10/io-map-admission-20261024.md。

## 2026-10-24 追问慢模型等待时限

本节覆盖此前追问链的 120 秒墙钟约束。受控模型请求使用已有
assistant_model.timeout_seconds（校验范围仍为大于 0、至多 120 秒），不再在
agent_chat 内截成 60 秒；已有显式小超时与缺省 20 秒保持不变。部署示例改为 120 秒。
agent_limits 共用 600 秒整轮上限，覆盖父进程握手、组件与 MCP 装配、工具、模型和清理；
浏览器追问请求上限为 605 秒。最多四次模型与六次工具调用、无重试、CPU/内存和并发限额、
工具独立超时、取消和子树清理契约不变。waiting_model 状态复用已有慢响应和停止提示。
该变化仅属于 Python 受控 LLM 编排和 Web 等待；不迁入 C++，不改变分析输出或统计。
源码与浏览器须配套更新，现场模型耗时仍需部署后单独验证。

## 2026-10-24 心跳退出与发布授权同步检查

TaskHeartbeat.check 使用已有 Popen.poll 同步观察非零退出，不能只等待监控线程通知。
取消与发布共用只读租约检查；SQLite 读取失败时再次检查心跳，保留退出原因及原始 IO
异常链。正常 inactive 退出仍由现有 owner／cancel／status／lease 判定，不误报为崩溃。
不重试 IO、不延长租约或超时、不更改分析和根因规则；进程关闭仍由既有 close 负责。

## 2026-10-24 Windows 原生诊断与宿主 stderr

Windows 的 MSVC／Clang 原生库及 smoke 使用共享 CRT（/MD／-fms-runtime-lib=dll），
与 CPython 共用文件描述符表。日志仍输出 stderr，内容和业务协议不变。不能缓存宿主
重定向前的 OS 句柄，也不能把日志写进后续打开的回执或事实文件。必须用真实 DLL
验证连续重定向、关闭旧捕获文件及随后业务文件的字节完整性；回执大小和 SHA 校验
保持严格，不因诊断污染而跳过或重生成内容。构建与运行需具备标准 VC 运行库。

## 2026-10-24 SQLite 采集元数据恢复身份

Perfetto TEMP 视图适配保留 metadata 和 stats 的原表身份，交给既有独立校验读取器，
不按 Trace Streamer 的 args／instant 格式解释它们。采集丢失沿用 end 减 begin 的原有
计量与呈现完整性门禁，保留原始 SurfaceFrame 事实，不产生新的根因或改变排序。
SQLite 来源的既有 parser_identity 增加 sqlite_metadata_fields=capture-integrity/1，
判定同时使用实际准备资产格式，覆盖原始录制扩展名不是 SQLite 的转换路径。
显式拒绝缺少该能力标识的旧恢复资产，避免继续使用漏掉采集丢失的事实，也不静默
重新解析。文本来源的身份、parser_generation=7、事实 v4、ABI 和查询接口保持原样。
此为既有身份映射的内容修正，没有新增跨语言方法或类关系。

## 2026-10-24 调度观察与呈现完整性补齐（定向验收通过）

共用范围查询在原本请求竞争线程的 profile 中追加 `runnable-observations/1`，不新增
线程调查。复用原调度轴、唤醒事件和既有候选，最多64个Runnable片段、20个候选线程、
64条同CPU运行见证；预算触达明确 `truncated`，不能解释成没有其他竞争者。
相邻范围用既有区间并集连接，空隙仍裁去。同CPU覆盖取区间并集，不跨线程直接累加。

`ready_origin` 区分 wakeup、switch_out_runnable、waking_only、ambiguous_wakeup、
scope_started_after_ready 与 unresolved。仅完整的已证实就绪到下次Running端点给出
`ready_to_run_ns`；sched_waking 不冒充就绪完成，裁切片段不外推完整等待。`last_cpu`
不等于亲和性约束，同CPU同时运行不证明抢占或独占阻塞责任，`preemption_status`
保持 unresolved、causal_claim=false、impact_is_additive=false。原首因、阈值和统计不变；
结果沿查询 metadata、priority_detail 与 resource_context 接通，Python不另行判断。

FramePresentationIndex 在源 `loss_observed` 时保留 SurfaceFrame，但不确认正向呈现，
返回 unresolved、presentation_claim=false 及完整性回执。直接采集的Dropped记录保留。
未报告损失仍不是无损证明；操作目标可见性、OH事务到node或私有桥身份缺失继续未知，
不能用临近时间补造。调查身份46；ABI、事实布局及公开类签名不变，UML补充实现说明。

## 2026-10-24 OH UI／RS 阶段诊断

新增 `OhFrameDiagnosis`，在已有 `project_native_frame_explanations` 组合点处理受控
finding 的原生事实；不读取报告、不启动查询、不改变原首因或 UI 帧统计。
`NativeFrameWorkFacts.target_state_intervals_ns` 为扁平 `[start,end,state]` 三列，
沿既有半开范围、调度状态编码和取消约定，来源于已有 scope 的调度测量。
阶段排他计算复用 `perfsage_exclusive_load`，逐调度轴守恒，不新增区间引擎。

finding 追加 `oh_frame_diagnosis`（`oh-frame-diagnosis/1`）：阶段、节点访问、页面
队列观察、事务处理贡献、共享／未归属状态时间及缺证据原因。只在真实处理子区间与
父批次、记录进程身份精确匹配时归属发送方；未知事务保留排他未归属区间，不回填
父批次共享成本。阶段 CPU 和实际阻塞解释只追加，不替换既有机制／首因；沿用原
影响阈值、线程限制、机制排除、完整性门禁及调查预算。详细记录固定有界，省略数保留。

RS 检测有明确业务补充：完整 Render 的唯一真实 `RenderFrame` 父范围包含前置 Sync；
缺父子边或父内多个 Render 时不扩大范围。不能用近邻时间连接，不改变 UI 统计。
报告只投影保存的诊断；旧结果无紧凑调度列时为 `facts_not_recorded`，不静默重查。
原生 DLL 必须重建。来源、具体边界与剩余设备证据见
[OH UI 与 RS 帧根因分析（旧文档已删除）](../native-kernel-doc-cleanup-20261111.md)。

## 2026-10-24 连续范围的频率收益计量

`CpuFrequencyDomains::supply` 的有序半开范围仍拒绝重叠、逆序和空范围；首尾相接
的范围按同一连续取证范围计算，不因调用方切分而丢失同一 Running 段内的提频见证。
有空隙的范围不合并，Sleep 等状态边界仍由原始调度事实约束。跨域迁核逐段使用各域
参考频率，重复限频点只划分证据边界，不重复增加收益。限频、提频慢和未解释收益
守恒于频率总收益；分项已包含于供给反事实，不能再与总收益相加。其它机制解释也
不能仅因时间重叠就相加为整帧收益，原首因及统计不据此重新归并。

本次修复改变相邻范围切分场景的提频归因，调查身份升级为45；事实缓存、ABI、类接口、
范围并集及预算不变。Fence 回看方法已执行与找到完整候选帧分别记录；1.100秒结束
的帧不能进入1.050秒结束的窗口，等于窗口终点可以准入。

## 2026-10-23 报告方案暂停与按需对账

普通帧、操作、Fence 与启动报告统一暂停优化建议。报告投影不再携带原生方案、
方案就绪度、样本方案状态和处理方向；源码位置与依据仍保留。原始分析与检查点内
的方案、第一根因及顺序、统计、匹配和可展开证据保持，不改 C++ 决策与缓存身份。

正常发布与成功恢复不生成或补齐 `reconciliation.json`，报告不依赖对账导出节点。
新任务图将该节点标为 `not_requested`；旧结果及已有对账包不自动改写或删除。
显式调用 `perfsage.vnext.reconciliation.build_reconciliation(run_dir, output=None,
feedback=None)` 仍从保存结果生成原 D4 对账包，保留脱敏、反馈校验与原子写入合同，
不重跑分析、不改写 `analysis.json`。对账失败独立于已有报告和分析成功状态。

## 2026-10-23 采集完整性与调频策略元数据

原生 `TraceSourceMetadata` 接入 Trace 自身的元数据，不读取分析机器的 sysfs。
文本头、SYS 注释前缀／33号文本元数据段及 SQLite metadata(name,str_value)
中保存的 `/sys/devices/system/cpu/{cpufreq/policyN,cpuN/cpufreq}/related_cpus`
与 `cpuinfo_max_freq`，分别形成明确策略成员与 kHz 硬件最高频率；CPU 列表支持
空格、逗号和闭区间。只记录 scaling_max_freq 不能证明硬件最高频率或策略成员。
policyN 不等于代表 CPU N；未显式指定代表核时，域索引优先使用成员中唯一实际
上报限频的 CPU。缺少声明仍使用原先 inferred／unknown 域和观测最高值。
冲突声明拒绝接入，不能悄悄覆盖。SYS 同时保存段类型和长度清单；不虚构未记录字段。

`trace_integrity.status=loss_observed` 独立于调度覆盖，携带有界 issues。
接入 ftrace LOST EVENTS、entries-in-buffer/entries-written 覆盖损失、SYS 残缺页、
Trace Streamer data_lost/invalid_data、明确跳过／解析失败的已知事件及 Perfetto stats 的 data_loss；累计 begin/end
计数按同名同 CPU 的差值处理。缺少损失计数为 not_reported，不宣称采集无损。
没有精确受损范围的来源损失保守作用于整个来源；保留原测量时长和首因身份，
共用查询完整性与结论发布门禁将其根因／补充结论降为 insufficient，不计作确认收益。
门禁只处理已存在结论，不补造缺省的可选字段；普通未闭合标记不自动等同采集丢失。
结构截断、非法数值和 CPU 时钟倒退仍由原始解析器拒绝；不以完整连续状态掩盖采集损失。

依赖绑定保留已 supported 的具体 worker 根因（包括优先级不足）；父等待优先级见证
存为 dependency_priority_relation。只有 unknown／通用 CPU 调度结论沿用既有父上下文
细化，不能把父等待关系覆盖成 worker 自身机制。原优先级数字方向和阈值保持。
原生 ABI 和事实文件 v4 不变；parser_generation=7 和调查版本44使旧解析缓存显式失效。
所有入口共用 C++；Python 只更新调查身份。测试不得调整原 sleep_priority 预期。

## 2026-10-23 接入文件数量上限

控制台输入接入的 `max_files` 默认提高为 100000，可由部署 limits 显式覆盖；
单次发现与工作区可用资产累计均执行该限制，共享来源也计入文件数量。
共享来源原文件不计入本地字节配额。文件数量超限统一返回
`file_limit_exceeded`，字节容量超限保留 `capacity_exceeded`。
此项属于 Python 接入准入，不改变跨语言接口、类关系、分析规则与缓存版本。

后续按 case 最终结果提交、仅结果归并与 case 级恢复的提案见
[迁移方案](migration.md#待实施方案以-case-最终结果为持久化与恢复边界)。它尚未实施，
与下述 07、08 保留完整检查点和原恢复能力的已实现合同分开验收。

## 2026-10-23 全局归并行外存与原生分块结果（方案 07、08）

已验证的多单元 Trace 文件收据归并中，ReductionRowMap 将 scope_views、基础测量
scope 和初始深化请求的完整行放入调用私有的受控临时文件。内存仅保留排序键、偏移
和当前迭代行；重复行仍读取原完整内容执行原冲突判断，冲突标记、排序及 source_index
重定位不变。嵌入、单单元及 startup/window 保留原所有权约定。阶段完成即释放索引、
聚合副本；将已完成全局投影移动到最终结果。最终业务结果本身仍有完整对象所有权，
不承诺所有规模下固定内存，也不裁剪未知扩展、取证、根因、匹配、预算或恢复字段。

新增可查询 stream ABI 1，旧 ABI 1 字节结果入口保持。原生结果分块最多 64 KiB，
使用同一 JSON 编码器、INT_MAX 总字节上限和取消检查；写入器仅接收借用字节，不能
产生分析决策。Python 写入失败保留原异常、停止原生调用并释放输出所有权。
生产 Trace 的无外部工具／回调单元直接写私有检查点临时文件；原生返回验证所需小头部，
Python 边写边计算 SHA256，经原完整身份、来源、继续调查资格和发布门禁验证后，
fsync 并原子改名。持久化的是原完整业务结果，继续读取既有 v1/v2 codec；头部及
streamed_bytes 不代替业务结果，也不写入检查点。带工具的生产单元由显式 NativeOwnedOutcome
句柄持有完整原生结果；同一 C++ plan/apply 规则提供原有工具请求和更新，Python 不接收
完整结果副本。工具完成后直接分块提交完整检查点，不额外生成完整中间文件。
句柄仅属于这一次调用，不是全局缓存；上下文结束必释放，提交或 apply 失败后重新执行
单元并复用既有工具账本。原有提交回调、窗口和字节 ABI 仍获得原完整对象。

生产 Trace 汇总使用受控临时文件接收分块结果，再增量构造一个 Python 结果对象，
不同时保存完整原生 JSON、bytes 与 Unicode 文本。大整数、浮点类型和有符号零保持。
原 ABI、检查点引用格式、SHA256 校验、缓存身份和恢复门禁不变；result_storage 仅在
传输请求副本中声明，不进入持久请求。需要配套 Python 与包含 stream ABI 的原生库，
缺少 stream 或结果所有权能力明确失败，无静默回退。成功、取消和异常均关闭私有临时文件。

## 2026-10-23 计算槽位与完成阶段解耦（方案 06）

Python prepared_batches 的可选 completion_slots 契约向 prepare 提供幂等的
complete_compute 回调。原生整单元 execute 返回后，或复用已完成检查点时调用；
计算失败由 future 完成统一回收，不提前归还。生产调用保留一个完成阶段槽位供
工具调用、编码和检查点写入，其他槽位允许后续整单元使用。用例及目标／基线来源
集合不拆分，工具准入、预算、结果消费和发布顺序不变。

提前归还不释放来源和驻留字节；它们仍在原有序消费后的 release/retire 点释放。
尚未释放的单元初始槽位权重总和不超过 capacity + max_job_slots，并为未就绪的
队首保留准入空间；实际内存 can_admit 与驻留字节预算仍逐次检查。
取消／失败先停止接纳、排空计算与完成阶段，再回收资源。共享缓存和单 worker
继续串行。未提供新参数的 prepare(job, slots) 调用保持原行为，无持久格式变化。

## 2026-10-23 规划重复计算消除（方案 05）

实际 Trace 路径的 fragment inventory 已保存完整原生事实，正式分析通过原有
native-fact-asset/1 恢复，不再新增第二套转换缓存。C++ unit_fragments 的候选成员扫描
仍完整保留；只对最终保留的候选生成归一化名称，并按保留候选的线程汇总状态提示。
有冻结全局计划的正式分析复用原计划统计，正常对照只需要候选成员，两者不再重新
汇总整个线程的 aggregate_signal；选中观测仍产生原来的 normalized_function。
不信任全局计划中的未验证候选，来源身份、成员、时长、预算和缺失选择校验保持。
候选顺序、fallback 前 20、排除 android.anim、MAD／优先级和完整输出保持。
无跨语言 ABI、事实缓存版本、持久格式或新增 Python 分析规则。
全局候选目录的临时分组写入复用最近使用的文件句柄；同时打开的上限仍为 32，
每组记录字节和到达顺序不变，不改变外部排序、全局统计及完整选择验证。

## 2026-10-23 检查点预算无损引用（方案 03）

持久存储 codec 新增 `native-checkpoint-shared-fields/2`：保留原
`receipt_payload_from_analysis`，允许空列表，且必须包含布尔真值
`continuation_budget_from_receipt`。仅当 receipt.budget_receipt 与
continuation.budget_receipt 是逐类型、逐值完全相同且编码至少 512 字节的非空容器时，
存储一次 receipt.budget_receipt，省略 continuation 的副本。不同数值类型、有符号零、
顺序不同的数组或未知扩展字段差异均不合并；不裁剪预算、事实或等待树。

Python 存储编码／恢复属于 IO；C++ verified reader 负责本身读取边界的严格 codec 校验。
两端继续读取无 codec 和 v1 文件；v2 拒绝未知元数据、无效布尔值、缺失或非容器来源、
已有目标字段，恢复独立可变对象。完整结果、匹配范围、规则优先级、预算、事实缓存版本
和原生 ABI 不变。文件字节、大小、SHA256 和链接该文件的 asset_ref 摘要会自然改变。
v1 传输 codec 不变，v2 仅用于持久检查点；旧原生库不能读取 v2，必须配套部署新库，
不自动改写已有检查点。恢复仍执行完整 SHA256／身份检查和原发布门禁。

有界汇总 ReductionInputStore 保留已验证 v2 字节及共享字段索引；常规归并不展开恢复预算。
完整重复冲突比较视图按需加载 continuation 以还原 v2，再比较原完整 receipt/analysis，
不能仅凭引用、SHA 或共享标记认定不同业务内容相同。

## 2026-10-22 结果工具传输与原始输入预取

普通 native-analysis-unit-request/1 的 Python 绑定在传输副本上声明
transport_codec=native-checkpoint-shared-fields/1，不修改持久请求及其身份。
C++ 在 JSON 编码前按类型和完整值比较，移除 receipt.payload 与 analysis 完全一致的
非空容器，复用已有共享字段 codec；Python 接收时恢复独立可变对象，返回结构完全一致。
新增可查询能力 perfsage_analysis_unit_transport_abi()=1，未构建能力时报错，不静默回退。
原 ABI-1 入口未声明 codec 的调用者仍收到原完整编码；结果字节上限、取消与所有权保持。
检查点读取在展开共享字段之前释放原始传输字节；流式 JSON 的有界 C 编码探测扩大到
2048 节点，字符探测额度及每个 UTF-8 输出块最大64KiB不变，磁盘字节和顺序保持。

外部工具继续由 C++ unit_tools 的同一 plan/apply 规则执行准入、预算、绑定校验与结果
应用。Python tool_transport 仅投影工具所需的 sources、metrics、findings、操作质量与
比较契约，以及 receipt 的身份、配置和 candidate_facts；未知扩展、其他分析数据、
continuation 不进入工具往返且保留原值。apply_updates 返回 native-tool-updates/1：
按原 finding 顺序与 observation_id 绑定的更新字段、result 的 model_candidates /
kernel_wait_context 两个叶字段、原生完成状态及工具汇总、receipt.external_tools。
plan不传每个finding的result、hypotheses和非IO等待图；原生选定请求后，Python按原生
observation_id恢复原完整preanalysis，不选择候选。apply传输计划省略原生校验明确忽略
的preanalysis，完整计划身份、来源、初步结论及IO记录仍校验；工具实际接收内容与原来一致。
仅返回实际变化的 finding 字段，比较在 C++ 完成。Python 验证身份、数量、字段集合后
组装，不能选择候选或重算状态。apply 的 preanalysis
不参与原生计划复核，传输仅保留可更新的 result 叶；plan 仍提供完整 preanalysis。
旧显式 plan/apply 路径作为行为对照保留；不新增静默回退。原生 ABI、分析输出、预算、
匹配范围、检查点格式及缓存版本不变；需要部署包含 apply_updates 的原生构建。

VersionSourceLifecycle.prefetch(jobs,workers,check,needed) 是进程内可选获取能力，非
业务规则扩展。SourcePrefetch 在独立线程中通过既有有界下载池获取原始输入和来源描述，
不创建解析事实或改变分组。原始输入按既有 resident_batch_bytes 保守计重，所有在途与
已就绪单元共用 residency_limit，额度到有序 retire 才归还；实际 UploadSink 项目容量、
单文件限制和校验保持。prepared_batches 仅对 ready 单元预约计算槽位，下载等待不占
槽位。已保存单元不投机获取或预解码大检查点，恢复仍由原路径读取资产、预算和续点；
工具恢复需要原始输入时仍通过既有 acquire 路径获取。取消停止预取、排空生产者，不删除
可恢复输入；原始输入保留至显式释放。无预取能力的调用者保持原获取方式。

无有序工具／提交回调时，前序下载未就绪可接纳后序ready单元计算，消费顺序仍保持。后序接纳
始终给最早未接纳单元留下不超过原每单元上限的启动空间，防止所有计算槽位被等待
前序的后序单元占满。该空间不是下载占用的计算租约；ready后沿原额度启动。
有序工具／回调路径保留输入顺序接纳，避免后序等待者持有大结果耗尽前序启动所需内存；
原始输入预取仍独立并行，不在Python维持另一套预算或改变工具准入顺序。

case_admission 日志记录 run_id、实际 capacity、parallel、每单元槽位上限、单元数、
峰值单元与槽位；等待区分 source_prefetch / memory_headroom / resident_storage /
compute_slots。native_transport 分别记录请求编码、原生调用、拷贝释放、解码耗时和
输入输出字节，时间仍可嵌套，不与 native_execute 相加；槽位占用不表示 CPU 利用率。

## 2026-10-22 本地输入盘点与容量口径

Python local_input_inventory.project_asset_sizes(db,project_id,exclude_trace_datasets=())
统一上传与版本驻留预算的目录登记投影：仅本地资产、同storage_path取最大登记大小并
去重；共享root_id引用不计项目本地输入字节，不论是否被本job选中。版本驻留预算只
排除本次选中版本自身的Trace，以便按用例准入；其他真实本地资产仍扣减，实际下载
继续通过UploadSink的项目总量、单文件与落盘检查，不能把整项目配额改成本job独占。
删除失败／待清理字节沿原规则保守计入；不改数据集保存的配额，也不等同磁盘free。

reconcile_local_inputs(store,project_id?,dataset_ids?,owner_job_id?)先读取登记快照，
关闭SQL连接后检查受控projects/<id>内的本地路径。仅可读且无重解析点的项目根内
确定ENOENT可判缺失；权限错误、根不可读、外部路径和共享引用不改状态。活跃任务
及其同路径别名受保护；版本worker只在开始获取前允许排除自身任务的保护。
短写事务复核dataset全部字段、资产快照、活跃任务和路径别名后，将缺失资产available
置0，增加dataset revision，保存input_reconciliation.missing_asset_ids及审计。
不删除文件、登记、manifest、历史报告，不改内容摘要，不把重新出现的文件自动信任。

数据和版本列表的自动轮询使用 `poll=true`，直接读取已登记的可用性。普通 GET
保留即时盘点行为，分别校验当前页和已登记版本，版本列表只投影一次。非共享分析提交前
盘点所选数据。共享POST保留既有metadata-only后台身份路径。
GET数据列表增加input_availability=registered|missing与missing_asset_count，版本
列表增加同一可用性字段。missing显示原始输入缺失并禁选；分析/恢复返回input_missing，
需重新接入验证，明确删除／放弃清理仍可执行。登记与任务历史继续可见，不伪装成已删除。
手动刷新和导入后的普通 GET 可更新外部移除文件的缺失状态。文件观察缓存仅限当次盘点，
分块写入仍只查询既有容量SQL，不逐块stat。
本地输入与存储管理不迁入C++，不改根因、缓存版本、原生ABI、取证或计算预算。

## 2026-10-22 普通帧提升先于差异取证

Trace 的 `append_frame_differences` 在普通根因的所有 population 轮次及最后一次
已授权代表帧提升完成后运行。差异 witness 可以复用已有依赖查询回执，不能抢先为
尚未执行普通投影的帧填入该缓存，导致后续普通调查跳过回调并读取空结论。
两侧差异仍只追加到既有具体配对帧的 comparison.investigation；不更改查询身份、
预算数值、缓存版本、首因规则、取证范围或冻结基线。非 Trace 入口保持原调用位置。

## 2026-10-22 服务器末级目录定位

对话来源上下文在不读取共享盘的情况下，从已登记label提取合法IPv4作为别名，
仅在用户明确写出该IP的共享路径／服务器语句时加入既有aliases字段；不从挂载路径
末级名、HTTP请求或模型推断主机，也不改写登记名称。别名命中多个根时保留全部
候选并澄清，不选择第一个。resource_context的30来源上限保持，明确点名的来源
优先于默认展示来源，防止登记顺序截断目标；超过上限的多重匹配仍不能成为唯一来源。
label已含“服务器”后缀时复用既有分词点，不要求再次写“服务器”。

已验证的 import_directory 计划若来自“服务器的＋无斜杠末级名”，HTTP组合入口调用
Python shared_directories.resolve_directory_name(store,root_id,name)，仅在已登记且
allowlist接纳的根内查找完全同名目录。唯一匹配后将已验证的根内完整相对路径传给既有
数据准备；该服务端解析结果允许不逐字出现在原句中，不放宽模型／客户端路径校验。
带斜杠相对路径保持原语义。上限10000目录、100000目录项、5秒协作式时间检查；
单次文件系统调用仍受操作系统挂载延迟约束。只遍历目录、不读Trace内容、不跟随
重解析点；不持有SQL事务执行目录IO。匹配不唯一、未找到、扫描不完整／超限均失败，
不拿部分扫描中的唯一命中作为确定结果；返回前复核allowlist与来源path/revision。
结果只返回根内相对路径，不公开挂载绝对路径。无新内核ABI、缓存或根因变化。

## 2026-10-22 共享目录任务先接收、后台身份计算

共享目录 POST 只读取选中数据集的服务元数据、验证请求并登记队列，202 收据不等待
submission_identity、共享盘 stat 或历史任务目录查找。请求冻结服务端
submission_identity=background-shared/1，不能由客户端指定；同请求 key 的幂等保持。
worker 按冻结请求、引擎身份、dataset revision 及完整 manifest 内容摘要缓存分析
身份；不可变共享输入以准备清单的 fingerprint 为权威，不再为复用判定逐文件 stat。
清单、配置或引擎改变使缓存失效，不改变原分析语义键或原生缓存版本。

后台只复用同项目、同身份且仍有本地报告和有效引擎映射的 completed 结果；当前任务
保留自己的接收 ID、attempt、取消与发布围栏，活动旧任务不被接管或等待。未命中
按原精确清单提交分析，不扫描历史任务目录。共享旧结果没有索引时重新分析；
非共享旧入口保留历史兼容回填。辅助文件每次冻结按规范路径只读一次；登记 Trace
变为目录时拒绝，不递归扩展。根因、范围、预算、统计和冻结输出不变。

## 2026-10-22 操作资源测量的独立质量证明

系统资源覆盖率仍由 C++ `analysis_evidence::resource_measurements` 产生，Python 报告
仅筛选覆盖完整的保存样本并调用原生中位数聚合。资源测量可通过完整的解析告警计数
证明某事实族未受影响；无关 marker、调度或 idle 告警不再统一屏蔽频率等独立事实。
Builder 在原有质量计数和最多20条样例之外追加 `quality_reason_counts` 元数据；计数
总量必须与 quality_count 一致，未知告警、跳过的行及缺少完整计数的旧资产仍保守。
调度损坏继续限制竞争 Running 与依赖调度归属的中断，idle／中断端点缺失继续限制
各自指标，频率必须有覆盖整个半开窗口的有效采样。未采集的频率上限不补零。

原有全局 fact_family_coverage、根因准入及历史保存结果不因此重写；这是资源统计
覆盖证明的局部修复。normal_control／baseline_frame_reference 的保存视图现在透传
已有 resource_measurements，避免基线已测量但报告行遗漏摘要；不追加查询或重算。
ftrace 空 comm、有效非负 TID 的完整头部现在保留事件，名称
继续按已有调度 comm 恢复；原本因此丢失的事实会影响重新分析的结果，属于输入解析
缺陷修复。comm 内的非数字 `[` 不再被误认作 CPU 括号而丢弃整条事件。
持久格式版本、解析缓存版本、C ABI、查询预算和范围均不变。旧缓存没有
完整告警计数时不冒充已补证，需新解析才能获得新的完整证明。

## 2026-10-22 Fence 合成阶段独立周期与同帧最长准入

窗口的应用主帧、RenderThread 保持现有平台阈值：guest／AOSP 两个刷新周期，
OH 应用／RS 渲染一个周期。CompThread 合成阶段使用窗口显示刷新率的一周期预算，
沿用已有 refresh_hz → fence_refresh_hz → 默认策略的解析和校验，不复用 guest
应用侧两周期门槛。60Hz 合成阈值为16666667ns，严格超过才可提升；相等不提升。
本节只修 Fence 窗口的阶段耗时选择，不修改普通帧 DeliveryCycle 的实际 RS VSync
机会判定、不插值缺失信号、不声明 Buffer 已物理呈现。

长帧提升及两个独立 stage 调查入口共用 C++ composition_is_longest：必须关联同源
同一个精确应用父帧；按该帧各物理线程的阶段墙钟并集比较，合成严格大于主帧原始
完整耗时及每个已关联有效渲染线程耗时。相等或更短不提升、不创建独立 CompThread
scope，继续主线程／渲染线程路径；不得累计窗口中其他帧的 CompThread。嵌套 commit
不重复计时，同物理线程的渲染角色不可丢失；缺少渲染关联不伪称其为0。IPC 关联
优先与原绘制后首个合成帧时间兜底保持原顺序、证据和拒绝边界。已有主线程长帧
代表优先级保持，不以另一短候选的合成阶段替换主线程代表。

render／render_thread／rs_render 共用渲染角色准入，OH 的真实已关联长 RS Render
可提升所属应用帧；较短 CompThread 只保留预览。阶段仍须与半开窗口相交且完整结束
不晚于窗末。未准入合成的 pipeline_stages、Fence marker 与固定预览不删除；主线程
原有真实阻塞依赖不受独立 stage 门禁改写。

frame_decision.threshold_ns 继续表示应用侧阈值；pipeline_selection.threshold_ns 保存
实际触发阶段的阈值，trigger_duration_ns 保存该阶段自身耗时，报告直接投影。
同帧比较按候选懒计算并复用，不新增事实查询、Trace 复制、全局状态、ABI 或公开接口。
这是明确业务修复，分析身份加入 fence_comp_admission=display-period-slowest/1；
预算、取消／恢复、解析缓存、普通帧与启动行为不变，冻结输出不重生成。

## 2026-10-22 Sleep 未确认根因的阻塞关系展示

共用 C++ `grouping::project_cause_display`／`display_title` 对已保存阻塞线程的
`synchronous_wait`、以及下游根因未获 supported 或无法形成具体结论的
`sleep_dependency`，只展示“xxx被xxx阻塞”。不在标题追加“阻塞线程根因待确认”
或调度状态摘要。已确认的下游具体原因继续追加，递归依赖保留已证实的阻塞关系。
没有已保存阻塞线程时仍按原未知出口处理，不补造线程。

状态覆盖、IO对象、贡献时长及诊断仍留在详情；原始裁决、首因顺序、分组身份、
统计、查询范围与预算不变。Python读取原生保存的展示字段，旧保存结果不重写。
这是用户要求的展示变化，分析身份增加 `sleep_display=blocker-relation-fallback/1`；
解析缓存、跨语言 ABI 与类图接口不变，冻结基线不重生成。

## 2026-10-22 Buffer 已提交但 Fence 未关联的窗口口径

本节覆盖历史“应用已提交Buffer，送显状态待确认”的兜底结论。Fence 多短帧窗口
已有原生 `submission_classification=submitted`，但只能给出
`buffer_submitted_fence_cause_unlinked` 提交观察时，窗口业务结论为“应用未送显”，
详情明确已观察到 Buffer 提交、未关联到本窗口 Fence；不再输出送显状态待确认。
保留 submitted、逐帧提交次数、原始 marker 与诊断，不能把已提交事实改为未提交。
保留 `causal_claim=false`、`presentation_claim=false`：窗口业务分类不伪造逐 Buffer
物理呈现事实。未知提交、缺帧号且只有未归属候选帧的 swap、范围覆盖不足仍沿原诊断。

长帧选择与首因、已支持根因、前序帧未送显、未绘制及绘制空白的既有优先级不变。
报告与总览只投影保存的原生结论，不在 Python 重判；旧保存结果不改写，冻结基线不重生。
这是用户指定的业务变化；分析身份增加 `fence_submission=unlinked-fence-not-presented/1`，
解析缓存版本、跨语言 ABI、类图接口、查询范围、预算和恢复协议不变。

## 2026-10-22 OH 帧事件关联扩展

`native/oh_frame_events.h` 由原生帧匹配和 FrameExperienceIndex 共用，接纳完整同步
JsUIAbility 生命周期和应用侧 DispatchTouchEvent。生命周期映射既有 start/resume/
pause/stop；触摸按线程及触点 ID 配对 DOWN/MOVE/UP/CANCEL，不借用 MMI 或其他应用。
既有 provider 优先级、半开范围、预算、首因、统计及解析缓存版本不变；新增证据可
有意改变帧对应，分析身份加入 arkui-touch-ability/1。具体点位、拒绝边界和验收见
[OH 帧事件契约](../oh-frame-events.md)。不新增跨语言 ABI 或 Python 业务判断。

## 2026-10-22 基线异常帧优先与对比阶段计时

C++ 帧匹配在原有准入之内优先最大化已观测基线异常帧对应数，再按相似度／时间
执行原单调一对一分配；无合格异常帧仍匹配正常帧。同级歧义继续拒绝。检测状态
沿用原检测器，不新增时长阈值，不以异常状态单独授权对应关系。报告分数不含
内部排序增益。此为用户指定业务变化，分析身份 exact-operation-population/4；
解析缓存、C ABI、预算和首因规则不变，不重生成冻结输出。

execute_unit 在既有阶段边界输出 native_phase stderr 计时，重复轮次分别记录；
不增加结果或检查点字段。汇总区分累计工作、嵌套阶段、归约、等待和执行窗口。
现场限制及验证见 [基线优先与计时排查](../baseline-priority-and-comparison-timing.md)。

## 2026-10-21 Fence 固定 PresentFence 预览来源补齐

窗口固定 PresentFence 除已有 pipeline_stages／fence_markers 外，也读取同一 decision.pipeline_stage_resolution.present_fence_wait。必须以显式相同 source_id 或 containing_native_source 证明绑定当前源，并以 refkind、tid、Store source_call_index、source_line、原始 start_ns/end_ns、closed 和 SQLite rowid（适用时）逐项验证原 Function。仅物化与既有显示范围相交的真实等待及祖先，在原8线程／80调用预算内 pin；不扩显示范围、不补造调用或唤醒、不创建调查 scope、不改变根因及 CompThread 调查准入。

## 2026-10-21 Fence 独立合成阶段调查准入

Fence 窗口的独立 CompThread 阶段只有在当前选择为 `long_frame`，且已关联到同一 source 的精确所选应用帧 parent 时才准入共用根因分析。合成角色来自已有 pipeline stage／composition／commit 证明，不按线程名称推测，不借其他应用帧或未绑定的窗级合成片段。

比较采用既有 `FramePipelineWork.ranges` 的阶段墙钟区间：同物理 tid 的嵌套、重叠区间已求并集，只累计其不相交段，不比较 CPU Running，不把不同线程时长相加。合成线程时长必须严格大于该应用主帧原始完整时长，并严格大于同一 parent 已关联的每个有效渲染线程时长（render／render_thread／rs_render）。相等不准入；缺少可核应用帧不准入；没有已关联渲染线程时只比较主帧，不把缺失的渲染线程宣称为0。若同物理 tid 同时具有已证明渲染与合成角色，比较仍保留渲染项，成本相等不能准入独立合成调查。

`selected_pipeline.ranges` 和 `append_stage` 两个独立 stage 入口委托同一准入条件。短帧、无父帧和不满足耗时条件的 CompThread 不创建独立调查 scope，但保存的 `pipeline_stages`、原始 composition／commit 证明、Fence marker 及固定合成线程预览不删除。主线程已有真实 sleep／阻塞依赖即使经过合成线程，仍由原共用根因规则分析，不受独立 stage 门禁改写。普通帧和启动入口不变。

本规则是用户指定的分析准入业务变化，可能减少独立合成结论；原始主帧首因名称、顺序及其他阶段规则保持。提交不声明硬件实际呈现，`presentation_claim=false` 不变。冻结基线不重生，真实原生调用和预览保留行为需使用匹配新库验证。

## 2026-10-21 预览只物化已发布结论的依赖路径

C++ 预览在最终 `primary_conclusion`／`hypotheses` 确定后，按其已保存 `sleep_detail.blocker_thread_id` 和嵌套根因选择对应调查分段的实际唤醒路径。主结论即使原因未完全确认，仍可显示已记录的阻塞路径；次级只取实际发布且 supported 的解释，不取 validation 或其他 blocker_ranking 候选。路径只在同源、同调查段的已保存图中选择，以 source_lines 对应原 Store 唤醒；不按线程名称、近邻时间或所有唤醒连通图推断因果，不新增调查或改变原根因顺序。

每个原生 `frame_trace_window`／窗口 `raw_trace_window` 保存 `preview_selection`：`schema=native-preview-selection/1`、`authoritative=true`、`source_id`、整数数组 `fixed_thread_ids`、`causal_thread_ids`、原关系 ID 数组 `relation_ids`。身份均受 source_id 限定，名单反映原显示预算内实际准入。main、RenderThread、已有真实合成／PresentFence／内容生产者及启动固定角色保持原准入；可选线程先由最终路径选择再物化其有界原始状态／调用。无对应路径时保固定线程、0唤醒关系，不重新扫描固定线程的全部 wake。

2026-10-26 展示约束：Fence 报告投影透传已保存的 `frame_decision.frame_platform` 为缩略图
`frame_platform`（缺失时取已选 representative.platform）；Android／卓易通的
`fence_window_cohort` 缩略图不绘制宿主 `render_service` 轨道。仅前端展示过滤，
原生准入名单、事实、根因与影响统计保留；鸿蒙和非 Fence 报告不应用该隐藏规则。

窗口原始底图只读取该 source＋输入 row 所属实际长帧代表／明确 pipeline_parent_frame 的已选预览，不混另一窗口或前序短帧的图。短帧和附加帧前解释保持各自已选预览，组合层只能按同 source 的权威名单求并集。Python/JS 只执行该保存合同，不重新 BFS、按线程对截断或从无合同补图恢复被排除线程。旧保存图无此合同保持显式兼容。

现有8线程／64关系及每轨调用、状态上限不提高。超额路径记录截断和有界缺口计数，不返回被排除线程原始序列，不画缺线程端点的箭头；真实 wake 在显示窗外时不移动该瞬间或扩时域，可保该已证因果线程在原显示窗内的状态／调用。原始名称、身份、父子、clip/open 语义不变。

完整 Store、canonical findings 的调查图和 continuation 恢复证据不删除。`display_evidence.scope_findings` 改为直接构造窄显示投影：依赖图只携已选关系，sleep/wait 链保状态和所选 blocker 摘要，continuation 保身份、预算和覆盖元数据而不复制原始 token／候选图；组件及 result 显示封套遵同规则。不得先完整复制大型候选树再删除。该投影不是 durable 分析或恢复输入。

## 2026-10-21 可选雷达丢帧数量阈值

`configuration.jank_detection.radar_frames_gt` 是仅适用于 `jank_event_sync` 的显式可选非负整数，0 合法。输入层把显式值同步到既有 `jank_frames_gt`；两键显式冲突拒绝。C++ 只按点位真实声明的 `jank_frames` 数量严格大于阈值准入，不从持续时间、刷新率或窗口时长推算丢帧数。Python 只校验和装配参数，不重算检测规则。

缺键或 null 归一化后不保存新键，保留旧行为和旧定义版本：AOSP 事件声明帧数严格大于既有 `jank_frames_gt`（默认6）；OH `JANK_FRAME_UNFILTERED` 仍为 filterType=0 且 skippedFrameTime 严格大于100ms，其他刷新率不改变该默认门槛。显式自定义数量时，这类仅有时长、无声明数量的 OH 点位不参与数量准入，源级诊断记录 `harmony_count_missing`，不能把100ms或刷新率转换成伪造数量。该诊断键只在显式模式出现。

帧关联、原始范围、实际 ReceiveVsync 帧数、既有严重度周期、预算、取消和恢复协议不变；默认检测器版本不升级，冻结基线不重生。自定义数量是明确业务变化，旧报告不自动改写。严格单翻译单元语法检查不等于原生行为验收，匹配原生构建和真实边界用例由统一集成阶段执行。

## 2026-10-21 已保存整窗进度结论的报告优先级

Fence 报告消费既有 native_window_conclusion。该明确的整窗字段若保存 supported、
mechanism=window_presentation、causal_claim=false 的进度观察，原生整窗主结论
（例如应用未送显、前序帧未送显、应用未绘制）保持报告列表首条，不因短帧解释具有
数毫秒 impact 而降为次级。Python 不从状态、空白时长或名称重新判断未送显，不改变
内核分类、物理呈现声明或原始逐帧首因。只有已保存该原生窗口角色时，内部显示字段
window_evidence.conclusion_order 为 native_window_conclusion_before_frame_details。

整窗主条固定后，次级逐帧解释继续按既有测量影响排序，保名称、状态、原影响与范围，
不将某短帧负载变为全窗口主问题；总览按最终首条的既有口径统计，不重算分母。
普通帧、真实长帧明确根因以及未保存整窗进度结论的旧结果沿原排序路径。已经提交
Buffer 但物理呈现未知的结果不因此变成“应用未送显”。本片只修报告投影，不修改
C++ 规则、查询、预算、缓存、分析 JSON 或冻结分析基线。

## 2026-10-21 guest／AOSP 空帧选择的明确提示

既有平台准入保持：guest 选择 AOSP doFrame，OH 主帧不替代 AOSP 应用帧。
若显式 guest／aosp／android 窗口的 frame_decision.kind=no_frame，且没有已准入
独立 producer 或已支持根因，原生保存 native_window_conclusion=未找到应用帧，
status=insufficient、causal_claim=false、presentation_claim=false；Python只投影。
若已有同源应用上下文内其他线程的正向独立提交现象，则优先保存本窗业务名称
应用未送显，保留具体 producer／成员／原始 proof 和物理呈现未确认边界，不能被
未找到应用帧或通用原因待确认遮盖。没有新增找帧算法、查询、预算、阈值或缓存身份。

short_frames 仍只描述候选应用／已证流水线耗时未超过既有阈值，不等于观测窗口持续
绘制或持续送显。原生已有应用未绘制／未送显／前序帧未送显，沿独立报告投影片保持
整窗首条；逐帧根因名称、顺序与影响不改。所有帧有提交但有长尾空白的已保存“应用
已提交Buffer，送显状态待确认”不升级为未送显；本片不新增最大空段／连续性推断。

## 2026-10-21 Fence 本窗主应用进度与独立 producer

仅在原窗口结论为原因待确认、没有已支持根因时，若所选主应用代表帧已在本窗起点
之前结束（end 等于 start 也不与半开窗口重叠），且不存在本窗重叠的主应用候选帧，
允许用已有同源应用 PID／主线程上下文与窗内其他线程的已确认独立提交替代兜底名称。
独立提交须具有既有 supported 唯一提交统计及当前 Fence 批次关联；只有 Buffer 调用、
跨 source 同 TID、未确认应用归属或当前 UI 帧重叠均不准入。

该窗口现象名称为“应用未送显”，mechanism 为既有 window_presentation；
conclusion_scope 为 selected_application_no_in_window_ui_frame_with_independent_submission。
这是本窗所选主应用 UI 提交进度的业务名称，不是逐 Buffer 物理呈现或全部应用内容缺失
的断言：causal_claim=false、presentation_claim=false、visual_jank_disposition=unresolved。
reason 保留具体独立 producer 线程说明，原 content_submission_summaries、成员与原始
proof 不变。原有明确根因、普通帧和启动结论保持；Python 只消费原生保存结果。

## 2026-10-21 Fence流水线与独立提交的类型边界

bounded Fence的observed_content_paths可同时保存原始应用／渲染流水线路径与独立producer
证据。summarize_content_submissions仅汇总具有Object producer、合法已记录thread/bounds
的真实提交；非producer路径仍保留在原决策与原始图中。没有producer不等于0次提交、未绘制
或无丢帧，不产生独立提交结论。混合路径不得因可选producer缺失在plan_scopes拒绝任务。


## 2026-10-21 原生启动图的支撑证据展示

startup_native_report.project只追加preview_profile=startup_support_evidence/1，保留
source_kind=vnext_frame_facts及所有已保存调用/状态/关系事实。浏览器据此启用启动
支撑证据聚焦，而不把通用原生帧预览误当普通帧展示全部wake连通线程；普通帧及Fence
展示不变。保留已保存关键调用及其原始父链、必要主线程状态、已有selection端点，
只绘制evidence_relations明确引用且端点可定位的真实关系，不按同名、时间相邻或整图
连通性补因果。未保存根因关系时零箭头，不把上下文wake称为支撑结论。

阶段视图保留顶层已保存关键call标记（同时应用已有裁切/原点换算）；没有supported
阶段cost也不因清空标记丢掉已有证据。原生结论、准入状态、影响统计和无证据原因
均不改写。响应端点沿既有saved witness投影，不新增函数或关系。输入对象、事件ID、
父子关系和原始边界保持不变，按需展开视图明确标为支撑证据时序。

## 2026-10-21 自然语言完整版本列表对比

同句“帮我对比ABC-AL00 6.0.0.1(ASB123)、ABC-AL00 6.0.0.2(ASB123)
对比ABC-AL00 50.0.1(ASB123)、ABC-AL00 5.0.0.2(ASB123)的数据”以第一列表
为target、第二列表为baseline；每侧一至两个版本，复用MAX_GROUPS_PER_SIDE=2。
product_name为ABC-AL00，version_name仍保留含产品前缀、空格和括号的完整字面串，
不改写50.0.1或去掉前缀。普通目录/已接入数据的两来源协议保持；只有版本列表可
携带三至四个sources，重复同侧版本、第三列表及超限输入不部分执行。

前端先对全部版本做精确产品/版本/summary元数据校验；任何未命中或歧义均带完整
版本名失败，此时没有dataset登记或分析。全部成功后按side分别登记两个dataset，
各含该侧全部version groups，不过滤后续batch/Trace。两侧准备成功后沿原auto/review
门禁提交一次分析或打开设置；dataset_roles仍以dataset为单位，不把混合side数据
强制覆盖为同一side。未声明平台/检测器时仍需原设置确认，不新增自动执行权限。

同会话、项目、generation和完全相同plan只保留一份有界准备状态：每side独立request_key、
确认dataset及当前promise；一侧登记成功另一侧失败时保留成功side并仅重试缺失side，
不宣称此阶段零登记。准备未完成不提交分析，元数据失败可重新校验；登录/会话取消、
切换项目或新plan使旧continuation失效，后台准备不被误当分析取消。重复同plan等待
共用promise，成功后不重复提交；本片会话局部状态不承诺浏览器重载后继续自动分析。
本片是Python/浏览器输入与编排，不修改原生规则、预算、统计或持久化协议。

## 2026-10-21 无函数blocker的已观测状态

wait_dependency_blocker的原生frame计算保留身份/线程约束/机制排除/节点深度预算和取消。
scheduler coverage不完整不再作为一刀切的node.guard抹掉已知正区间；全部无已知状态、
线程代次歧义或线程不被允许仍guard。query_coverage、unknown_ns和缺口原数不变，
absence/完整性回执仍要求完整覆盖；不按已知总量重新归一化，不用任意unknown比例门槛。
IO正路径沿现state_witness的已知等待时长，无文件也可保留IO等待，不声称设备慢。

仅已查询function_calls且无work-call证据的blocker追加blocker_state_observation：
schema=native-blocker-state-observation/1、thread_id、半开start_ns/end_ns、coverage、
scheduler_selection_ref=native_scheduler_selection、selected_states、summary及最多3个
components。直接复用该scope已算60/80状态选择；不复制全部branch对象、无第二次选择或
事实查询。component仅label/state/observed_ns/status=observed/causal_claim=false，IO还可
携带现packet已保存的io_detail。已知文件路径优先，不能映射则显示原dev/ino；没有ID
仍保留IO等待但不造文件。D仅不可中断阻塞等待，真实waker仍是已有调查证据，不当锁owner；
有已有锁事实的精确锁机制保持优先，D本身不升级supported锁。
start_ns/end_ns只为贡献范围的包围盒；coverage_basis=exact_dependency_contribution_ranges
和range_count明确coverage/requested_ns按已有互斥贡献片段之和计，不把片段间未请求
空隙当成缺失，也不把包围盒时长当成child已观测时长。

完整scheduler scope、Running被既有kernel选为主状态、达到原影响门槛、无workcall且
无更具体supported机制时，复用frame-local thread_high_load的拒绝顺序及观察工厂。
这是非因果线程工作观察：function/function_detail为空、observed_work_ns为实测Running，
causal_claim=false、impact_duration_ns为空；不合成调用栈，不因局部已知Running主导而
把大unknown范围称为完整高负载。原普通帧frame-local输出字段/资格保持。

依赖绑定只将窄blocker_state_observation带到sleep_detail；parent contribution仍是parent
阻塞账本，child状态/unknown属于child观测scope，两者不相加或互换。精确parent内核
priority_relation和child具体机制优先；未确认根因可显示native物理状态摘要但不因此将
parent根因status或影响晋升。Python只格式化native label/时长及既有IO对象字段。

## 2026-10-21 宿主调度优先级语义修正

OH/卓易通调度域按大数优先级高，AOSP 按小数优先级高。应用帧平台与宿主调度域
分离：guest 中的 AOSP doFrame 不能覆盖明确的 OH/guest 调度上下文。仅接受可信
source descriptor 显式 priority_semantics；其次使用真实 openharmony_sys/export
格式；再使用任务/side 显式 analysis_platform（all 时可用显式 source.platform）。
缺少这些证据时保存 unknown，不凭函数、进程名或通用 ftrace 字段默认 AOSP。
显式语义优先；可信 OH 格式优先于应用选择，并保存 authority/platform_conflict。

Resolved priority_semantics 及 provenance 属于本次不可变 SourceEntry；不写入共享或
恢复的物理 Store，不改变 fact cache 版本。root、dependency、direct session 与
LifecycleFactsSource 使用同一方向；direct session 的 platform 枚举是显式请求，
不是函数模式识别结果。旧 Store 中自动生成的 Linux 标签不构成本次显式输入。

现有优先级反转规则与门槛保留：已知/同语义、blocker Runnable 占优且较 waiter
优先级低，采用既有 inversion witness；否则沿原 CPU 调度延迟分支。没有增加
medium 竞争者或独立锁 owner 证据门槛。低优先级阈值比较同步按方向转换，保存
的 priority/threshold 仍是原始数字。没有方向时不产生特定优先级高低结论。

父 frame kernel 算出的 priority_relation 记录实际方向、caller/blocker priority、
kernel branch 和 impact；sleep_detail.root_cause 投影该父方 witness。blocker
自己的局部 CPUdelay 结论保留，不被父方 inversion 改写；不同 waiter 消费同一
worker 时各自绑定，不共享可变分类。此为错误语义/投影的有意业务修复，原分析
golden 不重生；实际 C++ 单元入口、AOSP 对照和恢复隔离行为测试单列验收。

## 2026-10-21 发布证据的只读范围投影

ResultReader.iter_scope_descriptors只投影evidence_refs、local_trace、trace_path、
start_ns/end_ns、start_ms/end_ms、thread_id、source_id；出现顺序是展开后逻辑JSON
的字典/数组DFS顺序，父对象在子对象之前。plain结果读到EOF；indexed结果按INDEX
paths解释tag列表，按逻辑引用位置重复投影pool记录，不把未引用池表登记为证据。
池记录内部未声明的[1,id]数组保持原始数据，不递归猜作引用；paths不能指入保留池表。
旧版metadata.paths兼容保留，已选复合字段中的声明引用委托既有_hydrate局部还原。

使用workbench既有ijson依赖；缺少依赖明确失败，不静默回退到完整加载。只读IO
保留文件代际、schema/引用边界和坏路径检查；所有投影完成且代际复核后才交给发布。
内存口径包含索引、保留范围字段、通往这些字段的紧凑节点和解析器最大标量token，
不是任意巨大scope字段/单个JSON标量都O(1)。不修改结果文件、格式或缓存身份。

与既有read(keys)/iter_findings相同，这是窄选择读取，不是完整物理JSON校验器：只
验证被消费的schema/index/span/代际和引用内容。未引用pool内部的同长度语法破坏
可能不影响此投影，而完整read_result会拒绝；不能把窄投影成功称为该文件通过完整
JSON验证。artifact原有全文件hash和事务规则保持，未为忽略区域额外扫描全池。

publish_job首次needs_evidence且有trace输入时仍只遍历一次结果；已有evidence跳过
投影。范围合法性、ns/ms转换、按path去重及顺序继续共用_scope_index的原逻辑。
文件读取、hash和投影均在writer之外；attempt、取消、权限、请求快照重新检查和SQL
原子登记不变。不改变分析结论、分母或任何C++事实计算。正文仍需词法扫描，不能把
此内存优化宣称为所有JSON输入的CPU/总I/O加速。

## 2026-10-21 服务写锁与阶段租约的有界失败

服务 SQLite writer 仍只在事务入场阶段等待，单次等待至多100ms，总等待仍为既有30秒。
取消检查、事务体执行一次、回滚与连接释放不变。storage只给耗尽入场期限的原始
SQLite OperationalError增加内部来源标记，保留类型、消息和可用的SQLite错误码。
HTTP组合入口仅将该标记异常投影为既有timeout错误码、HTTP503、retryable=true和
request_id；事务体错误及其他SQLite错误不能按消息误投影为可重试。worker/storage
调用者仍收到原SQLite错误，不重放事务体、不自动重跑分析。

StageCache的同一lease_wait_seconds同时约束等待活跃持有者与持续过期租约回收竞争。
第一次排他创建仍可立即成功；竞争分支先核期限，再检查/回收，不能通过continue绕过
期限。token所有权、缓存身份、保存值和正确持有者释放规则不变。本轮是Python运行
编排修复，未新增组件、表、线程、预算或C++ ABI，现有类图组合关系不变。

可重复验收入口见[有界稳定性回归](../stability-acceptance.md)：实际SQLite、拥有的
子进程和显式冻结原生库；故障注入只作用临时工作区，不操作生产数据库或用户任务。

## 2026-10-20 reduce 内部比较与组装成本

规约输入仍完整读取、hash 与 JSON 校验，不删除 unit 资产字段，也不改变最终输出。
`compose_business_result` 对第二个及以后 unit 只克隆既有通用合并循环实际消费的字段；
原本由专属 reducer／全局 reduction 接管的字段在该次临时克隆前跳过，首 unit 投影与
专属消费链不变。通用数组及 marker profile 的 frames 使用 append-only 行序号索引，
不重复构造累计数组副本或重建历史 seen；索引在后续全局投影前销毁。
内部 Value 比较／指纹适用于已经输入边界校验的有限 JSON 树，直接访问容器和字符串；
数字叶子沿用现有 JSON 拼写，保留 int64、double、IdentityInteger 的规范等价关系。
hash 碰撞仍做完整结构比较，初始重复行、首次出现顺序、同身份不同内容及错误优先序不变。
这是内部计算优化，无新增持久格式／缓存版本／业务预算或根因规则。

## 2026-10-20 M2 事实接线复核修正（成本/时间域/身份）

本段修正上一节的三处过度声明，不进入 M3/M4/M5：

- **查询成本**：`FramePresentationIndex::window_facts` 不再逐窗遍历全部 FT 行，改为按
  Source 惰性建立 start 排序 + max-end 树；构建 O(R log R)，窗口查询最坏
  O(log R + 命中行·log R) 的树节点访问，窗前开始的长跨/开区间行不会漏；
  `ContentPathIndex::commit_facts` 同样惰性建立 start 排序 + max-end 树，不再收集全部命中
  后排序；`present_signals` 按 Source 一次按 Trace 时间排序（O(S log S)），每窗口
  `lower_bound` 取片，cap 达到即停止。`scan.frame_timeline|commit|present_signals`
  暴露 `rows_examined` 与 `index_rows|family_rows`，但 `rows_examined` 只统计实际检查的
  叶子行，**不包含树节点访问、排序/建树工作和输出投影成本**；输出 cap 不掩盖扫描成本。实测：FT
  304 行窗内 4 行检查 4 行；commit 203 行窗内 1 条检查 1 行；信号宽窗检查 1/1、无信号窗
  0/1。`off` 不建立这些惰性索引/缓存。
- **时间域**：`present_signals.signal_ns` 是 Trace 事件时间；display_id/slot 和任意
  adapter `event_names` 都不证明独立 display 时钟。账本改为 `clock_kind=trace`、
  `time_domain=unknown`、`timestamp_semantics=trace_event_time`，
  `role=presentation_tick` 仅作 `role_basis=configured_present_signal` 的候选；没有声明的
  时钟/角色映射时机会轴不产生 observed。渲染/RS tick、rate-only、wait-return 都不造机会，
  VRR/direct scanout 保持 unknown，`delivery_eligible` 恒 false。
- **FT 身份与覆盖**：`frame_timeline_ref` 加入 `actual|expected` 表域与行 id，两表同 id
  不冲突；actual/expected 同 id 用例已覆盖。覆盖不再凭 `imported_from_perfetto_sqlite`
  断言 complete 或使用 store.first/last：有真实事实族收据时用收据；只有导入成功时给
  `partial`、`coverage=null`，reason
  `frame_timeline_import_succeeded_family_coverage_not_recorded`；导入失败/空表给
  `unavailable`。binder/present_signals/thread_lifecycle 的真实 complete 收据不降级。

本段修正上一节“FT complete”和“显式 present signal 产生 observed tick”的表述；事实仍只
是候选，提交关联仍为观测 candidate，层身份保持显式未知。验收：账本 + Fence 端点
**45 passed**（含大量窗外 FT/长跨、200 个窗外 commit、多窗口、actual/expected 同 id、
覆盖不明/失败/空表、渲染反例、信号扫描计数），官方 smoke **16/16 exit 0**，产物
`a10d1114a0951ccc1943aa253f24ebb59eab3472a5e0018a2f1ad780e2d025b4`。图册落盘仍受限。

## 2026-10-20 M2 呈现与覆盖事实接线（diagnose-only）

M2 诊断账本现在消费既有 `FramePresentationIndex`、`ContentPathIndex` 的 commit 事实、
`fact_family_coverage` 和 `present_signals`，全部是 C++ 内部只读组合：无新 7 列 C ABI、
无 Python 重算、无服务容器。`plan_scopes` 在 `diagnose` 下按 Source 惰性缓存
`FramePresentationIndex`（整个规划调用复用，不逐窗重建）；commit/信号按窗口有界读取；
`off` 不新增扫描，旧输出不变，`on` 仍拒绝。新增成本：每个有诊断账本的 Source 一次 FT
行索引、每窗口一次有界 commit/信号读取和 coverage 元数据读取。

FrameTimeline：`frame_timeline[]` 投影真实 actual/expected 行（token/upid/pid/layer/
start/end/present_type/prediction/jank），`frame_timeline_ref` 含 Source 且跨窗口稳定；
`clock_kind=trace`、`time_domain=unknown`、`presentation_claim=false`、
`delivery_eligible=false`。同一 token+layer 多行标 `layer_association_status=ambiguous`，
不按最近时间或单 token 强配；`presentation_status` 只是 FT 行声明的类型，不是
`presented_associated`。`frame_timeline_clock` 不可用或能力未导入时准确标
`unavailable` 并给 reason，已导入但窗口无行不是 unavailable。

Commit：从已采集 `CommitLayers` 标记读取 batch/vsync/now/declared `size`、`Names` 与
`zorder`；`names_complete` 只在解析数与声明 size 一致且无 malformed/空名时为真；
`layer_identity_complete` 恒为 false，名称列表不是稳定层身份，`names_count==size`、
截断或缺失都不能证明某层未换代；重复同名层 `identity_status=ambiguous`，唯一名称只是
`candidate`。

覆盖：binder/present_signals/thread_lifecycle 复用 `fact_family_coverage` 收据的
status/complete/coverage/row_count/reason；FrameTimeline 使用
`fact_capabilities.frame_timeline` 与 `frame_timeline_clock`（`source_api` 为
`fact_capabilities_frame_timeline`）。整族 complete 不等于 marker-specific complete，
acquire/commit/flush 三个标记族保持 `partial`；不再把已采集的 binder/FT/lifecycle 硬写成
`unavailable`。

显示 tick（**已被上节复核修正**：Trace 时间不能当 display 时钟）：仅 collection 明确声明
display 时钟/角色时机会轴才可为 `observed`；本段 present_signals 只有 Trace 事件时间，机会轴
不产生 observed。rate-only 为 `estimated` 且 opportunities 为空，wait-return 与渲染 tick
不造机会，VRR/direct scanout 保持 unknown。`requests`/需求仍归 M4，不用历史周期证明当前需求。

有界与截断：FT 128、commit 32、signal 256 行/个上限，`truncated_scopes` kind 含
`frame_timeline|commit|coverage`，`affected_rows` 仅在精确可知时填写，否则 null 并记录
`limit`。验收：M2 账本 + Fence 端点经真实 analysis-unit API 共 38 passed，覆盖 FT 存在/
缺失、同 token 跨 source/多窗口稳定命名域、歧义不强配、FT 覆盖透出、commit 完整/缺字段/
截断/重复同名、rate-only 与 observed tick 的 deadline 语义、off/diagnose/on；原生 smoke
16/16 exit 0。图册落盘仍受限（见 handoff）。

## 2026-10-20 M2 Buffer 账本接线（diagnose-only）

`plan_scopes` 在 `diagnose` 下按 Source 惰性建立一个只读 `BufferDependencyIndex`，由本次
规划调用的局部缓存持有、随调用销毁；同一 Source 的多个窗口复用同一索引，不逐窗重建。
`off` 不构造也不查询生命周期事实，旧 `frame_decision`/统计不变；`diagnose` 只追加
`presentation_ledger`；`on` 仍在本轮前拒绝。账本内部删除了窗口内
`flush_by_sequence` 的提交身份判定，改为消费 `buffer_lifecycle(start,end,128,control)`；
未暴露服务容器或单例。调查阶段在确有 Buffer 等待证据时会另行按 Source 惰性建立自己的
索引，因此“diagnose 账本 + Buffer 等待调查”组合下同一 Source 可能扫描两次；这是当前
跨阶段边界的显式成本，不伪称单例复用。

层观测按 queue 与观测锚点分组：`instance_id` 含 source/pid/queue/锚点行，`pid`/`tid`/
`node_id` 只取真实观测值（node 来自内容索引，缺失为 null）；`(pid,queue)` 锚点只是展示
提示，`identity_status` 只能是 `candidate|ambiguous|unresolved`。生命周期区间相交数量为 1
不是完整覆盖证明，不得升级为稳定层连续性或 `unique`；缺 `thread_lifecycles` 保持
`unresolved`，`thread_incarnation` 为 null，同名重建/PID/queue 复用不合并为稳定实例。

提交代次直接使用访问器的 source 稳定 `submission_instance`（含 acquire 源行）；
`release_ns` 取实际观测归还，`generation_status` 为 `observed|ambiguous|unresolved`。
`submit_ns` 只在同一 source 的同一 queue+sequence 下，flush 严格位于来源内已证明的区间
（上一代实际 release，或该资源此前没有任何观测 acquire/release 的来源起点）与 acquire
之间，且该区间在**来源内**只有一条观测 flush 时才绑定；窗口起点不是代次边界，窗口内
唯一不是来源内唯一。acquire 之后的 flush、多条候选（包括窗外候选）、前一代仍未归还或
归还歧义、缺少可信下界时保持 `unresolved`，绝不“最近 flush = 唯一身份”；关联成立时
`submit_evidence_ref` 指向实际绑定的 flush 源行，否则为 null。层只是候选观察组，
`(pid,queue)` 锚点不证明 PID/queue 生命周期复用，M3/M4 不得把 candidate/ambiguous
当作稳定层。只有 flush 没有 acquire 的提交保留为 `submission_status=submitted_only`，用
`submission-candidate/<source>/<queue>/<sequence>/<flush row>` 观测身份、
`generation_status=unresolved`，不伪造 acquire；未被代次消费的 release 只作为
`released` 层事件保留。观察到归还后不再声明 `missing:buffer_queue_release`；存在
submitted-only 时追加 `missing:submission_identity`。`release` 只是资源归还，
`presentation_evidence` 始终保持空数组，`release_ns` 非空不表示呈现。

有界与预算：访问器查询实际成本为 O(资源数 × log(每资源代次数) + 输出行数)，并非仅窗口
行或纯 logN；提交关联另按每个代次 O(log flush + 候选) 查询来源内 flush。账本对 interval
使用 32 行、生命周期与 flush 各 128 行上限；`truncated` 合并 interval/生命周期/flush
截断，`truncated_scopes` 记录 `limit`，`affected_rows` 只在 API 给出精确遗漏数时填数，
否则为 null（queue_generations 与 interval 仅报告 cap，不得伪填 128）。截断写入收据并
将状态降为 `partial`，不得把截断当作“没有事件”。本段不接 FrameTimeline、
fact_family_coverage 或 commit 层事实，不做 M3 判定。

验收：`tests/test_native_presentation_ledger_m2.py` 与 `test_native_fence_gap_endpoints.py`
经真实 analysis-unit API 共 31 passed，覆盖窗前 acquire/窗后 release、同 queue+sequence
两代复用、submitted-only、acquire 后的 flush 不倒绑、窗外候选/无前界反例、release-only、
缺 lifecycle、跨窗身份与关联不变性、关联证据截断、多 source 各自账本、`off`/`diagnose`
旧字段对照、interval/flush 截断收据和“已见 release 仍不声称呈现”。
原生 smoke 16/16 exit 0。产物路径与源码身份见 `tmp/fence-m2-handoff.md`。

## 2026-10-20 Buffer 代次只读窗口事实（M2 访问器）

`BufferDependencyIndex::buffer_lifecycle(start_ns,end_ns,limit,control)` 是 M2 诊断用的
只读窄访问器：复用既有 Acquire/Release 标记索引与 `thread_lifecycles`，不新增解析器、
C ABI、持久格式或缓存版本，也不输出呈现/丢帧判定。访问器本身不改旧字段；账本消费见上一节。

窗口严格半开 `[start,end)`；`start==end` 是空窗口，`start>end` 明确报错。窗口保留
“acquire 在窗内”“release 在窗内（含 window 起点）”“acquire 在窗前且未归还或归还晚于
窗起点”三类事实；窗前归还恰好等于窗起点不构成窗前持有，只作为窗起点的 release 事实
保留。窗前 acquire、窗后 release 的代次因此不会漏记。

每个观测 acquire 输出一行 `fact_kind=generation`，归还只接受同资源、位于该 acquire
之后且不晚于下一次 acquire 的最早观测 release；同刻且 `source_ref_kind=sqlite_row_id`
时无可信顺序，仍保留归还事实但标 `release_ambiguous=true` 与
`generation_status=ambiguous`，不静默丢弃。未被任何代次消费的 release 以
`fact_kind=release_only`、`acquire_ns=null` 的原始事实输出，不强行配对、不合并不同资源。
`release` 只表示资源归还：每行固定 `release_is_display_end=false`，不得当显示结束。

身份：`resource_id`（pid/queue/sequence）与 `submission_instance` 含 Source 命名域；
`submission_instance` 锚定观测 acquire 源行，跨窗口稳定，同 queue+sequence 经 release
再用得到不同代次 ID。`layer_anchor_*` 只取全索引内同 (pid,queue) 的首次观测行，仅为
层次提示；`layer_identity_status` 只可能 `candidate|ambiguous|unavailable`，不能证明
稳定层，不合并同名重建或 PID/queue 复用。`incarnation_status` 由 thread_lifecycles
覆盖判定：缺失或无覆盖为 `unavailable`、多于一个为 `ambiguous`，绝不默认 `unique`。

有界与取消：`eligible_rows`/`omitted_rows` 对每个唯一事实只计一次（acquire/release
同在窗内不双计），`truncated` 仅在确有未输出 eligible 行时为真，`limit=0` 也精确计数；
状态为 `observed|partial|unavailable`。代次索引仅在 diagnose 查询时按 Source 惰性派生
并缓存，取消或异常不发布部分索引；窗口按资源二分定位窗前最后一代，不逐 release 全扫，
避免平方扫描。除窗口事实外，每行携带**来源内**的 `previous_release_ns`（该 acquire 前
最近的实际归还，可空）与 `prior_generation_unresolved`（更早代次仍无可信归还）；它们由
全索引派生，不随窗口或行截断改变，供账本判断提交下界。访问器不输出提交层事实或 M3
判定。账本消费后的字段与截断口径见上一节。

## 2026-10-19 SYS JSON 标记前缀兼容

容器头定位由 C++ sys_decoder 负责，新增窄 C ABI
`perfsage_sys_header_offset(data,size,out_offset)`；返回 0 成功、2 拒绝，输入同步借用。
正常零偏移容器保持原路径，已声明的合法头后正文损坏不能通过重新找头掩盖。
额外前缀仅在首 1 MiB 中查找已知 HiTrace v1 头，最多检查 64 个候选，每个候选
最多 4096 段；必须有事件格式、原始页和直到 EOF 的完整段边界才能接纳。
未知扩展段按声明长度跳过，不把 JSON 标记转换成调度／应用事件。不能恢复截断
容器或跳过正文中的坏段。原输入字节预算包含前缀，取消在扫描批次检查。

原生事实完整解析和元数据补充共用定位函数，始终使用原文件内的字节引用，不切片
后重新编号、不修改输入、不产生清洗 Trace。仅非零偏移增加
`sys_annotation_prefix_bytes` 审计字段。既有零偏移事实与缓存身份／代际保持。
Python 导入探测、兼容事件迭代和时间范围读取只委托这个原生定位能力；正常头
保留既有轻量探测，额外前缀遇到旧库时明确要求重建，不引入 Python 搜索规则。

## 2026-10-19 并发分块上传协议

经用户确认入口按单个 HTTP 请求限速，浏览器超过 8 MiB 的附件改为 4 MiB/块、最多
4 请求并发；小文件和旧客户端仍使用普通上传，不新增失败后的默认静默回退。
Python UploadSessions 负责传输会话与回执，UploadSink 继续负责容量与资产发布；
不进入 C++ 事实/根因内核。类图权威源 UploadSessions -> UploadSink 已同步。

协议前缀 `/api/workbench/v1/projects/{project}/uploads/sessions`：

| 方法及后缀 | 输入/结果 |
| --- | --- |
| POST 根路径 | name/size/sha256，side/kind 可选；返回 session_id/chunk_size/parallel_requests/received |
| GET 根路径 | 当前账号、当前项目未完成会话，不暴露他人会话 |
| GET /{session_id} | 状态及已确认块索引 |
| POST /{session_id}/chunks/{index} | 原始块字节与 X-Chunk-SHA256；定长整块/末块，幂等重发 |
| POST /{session_id}/complete | 缺块拒绝；完整 SHA-256 校验后发布，同会话重放返回同一数据集/prepare 任务 |
| DELETE /{session_id} | 仅清理该账号拥有且未发布的会话，释放容量预留 |

会话存于既有 settings 命名空间 http-upload，不改数据库 schema。一个会话只使用一个
UploadSink .part，乱序块按 index * chunk_size 定位；每块校验后在会话门下写入并 fsync，
再提交回执，持久化前不报告确认。相同块重试只比较，不覆盖不同内容。新会话预留完整
声明大小，沿用项目容量门；普通上传、下载与其他会话均计入同一 .capacity.json 承诺。
一个项目最多 32 个接收会话且受 max_files 上限约束，不分配整份 Trace 内存。
每服务最多 16 个接收分块请求（块缓存总量上限 64 MiB，不含传输层及响应开销），
超出返回 upload_busy/429；客户端对可重试传输错误及繁忙最多重试两次。

所有会话接口复用现有鉴权、项目能力、CSRF 和发布权限检查，块接收逐消息复查权限；
网络等待、文件写入及全文摘要不占 SQL 写事务。最终复用 UploadSink.finish 原子登记，
恢复“资产提交后回执丢失”时按已发布资产身份返回，prepare 入队事务查重。中断当前
请求不确认不完整块，保留已确认块供重新选择相同文件补传；浏览器刷新不会自动取得
本地 File 权限，也不会后台续传。未完成会话明确取消后清理；本版没有自动过期回收。
旧普通上传 .part 不被认领/删除；恢复会话不会改变分析、半开区间、预算或缓存身份。
增加了传输回执持久化，不保证源文件掉电后可用，文件缺失/变化必须报错。

## 2026-10-19 普通 HTTP 上传小块合并

普通上传的接入编排仍由 Python `workbench.app.upload` 负责。ASGI 请求体消息边界
不作为落盘工作单位：每个消息继续在线程池检查当前账号及项目权限，最多暂存
1 MiB，满块调用既有 UploadSink.write，正常 EOF 写入剩余尾部后才 finish/登记任务。
接收上限同时计算 sink.size 与缓冲字节；容量门、项目空间检查、摘要及最终登记仍由
UploadSink 负责，不改变跨模块接口、数据库结构、缓存版本或分析内核。中断时缓冲
不发布并清理该上传的临时文件；中断日志字节数包括已接受但尚未落盘的缓冲。
额外驻留为每个上传一个有界缓冲及至多一个写入块副本，不缓存整份 Trace。
同一项目并发容量检查仍在原容量门下执行；没有新增静默回退。浏览器刷新后恢复上传
追踪、历史残留 .part 回收和事件循环忙循环定位不属于本次合并写入已完成的能力。

## 2026-10-19 Fence 报告质量与五条结论上限

按用户明确的五条上限，在所有补充结论追加完毕后执行统一报告收口：多帧／流水线仍按
已保存影响稳定降序，未明确占位结论合为一条，保留各来源记录，最终 analysis_results
最多 5 条，rank 连续。超限记录 analysis_results_omitted；原首因未进入展示前五时，
primary_rank=0，不把其关键证据错误标成展示首条。原生首因、检测数、根因统计、准入
阈值与原始完整结果不随展示截断改变。前端也限制五条，兼容旧数据的过长列表。
BufferQueue evidence 展示简短的实测等待并集摘要，完整文本保存 evidence_details 并
折叠显示，不丢失调查／释放链、不改原机制名称或量化口径。

2026-10-23 展示修正：所有原生补充、内容提交摘要和最终标题投影结束后，若列表中
存在明确结论（非未明确占位，且状态不是 insufficient／candidate／unavailable），
未明确占位不再单独占用结论展示行。其 evidence、evidence_details、已有
unresolved_details 去重保留，在排序及五条截断后挂到可见原首因（否则首个可见行）的
evidence_details，沿用“完整调查记录”折叠展示。只有未明确／候选结论时保留原展示。
移除的原首因不向其它行转移 primary 标记；其原始根因和统计身份仍由保存结果持有。
隐藏占位不计入超限 omitted，超限数只反映实际被五条上限截断的展示行。此为
Python 报告发布职责，复用既有字段和 renderer；不改 ReportProjector 接口、类关系、
原生根因决策、影响时长、人口统计、预算、缓存版本或冻结输出基线。

EvidencePacket 的 java_lock 与 d_waits 保留 impact_ns，并补齐等值的规范字段
impact_duration_ns；这是原生实测值投影缺字段的修复，后续 C++ 共用规则不再把缺键
误当零。Python 旧结果格式化兼容 impact_ns，缺测显示“未量化”，不推算锁影响。
io_objects 从已保存 io_detail、Sleep 根因及 merged_explanations 只读提取，展示
file／file_path 或 dev＋ino_text／ino；保持大整数身份原文、不跨线程推断文件名，
没有身份时明确“未记录文件路径或 dev/ino”。保留既有 IO 估算方法与原生取证范围。

ContentPathIndex.fence_stages 新增 present_fence_wait（真实 thread_id、thread_name、
start_ns、end_ns、name、source_line），即使合成／应用关联未解也保留已选等待事实。
窗口缩略图据此恢复独立 Present Fence 泳道、按原始绝对时间对齐并标为上下文选择；
不创建等待根因查询，不把等待返回上界当信号时刻，也不补画无证据的唤醒或呈现流。

## 2026-10-19 Fence 应用与 RS 整体调查

用户授权 Fence 范围纳入应用与 RS 阶段。guest 使用应用主线程、同帧 RenderThread、
选定 Fence 批次的 CompThread；Harmony 使用应用主线程、RS 主线程、RS 渲染与 CompThread。
已找到的阶段均送入共用 C++ 根因内核，不再仅在流水线长帧兜底分支调查合成线程。
ContentPathIndex.fence_stages(start,end,lookback,harmony,control) 返回 stages、gaps、
status、reason、application_association 与 presentation_claim=false。它与反查 Buffer
复用相同的等待选择、进程／display／serial、调用上下文和唯一 CommitLayers 规则。
RS 主线程／渲染阶段须为同一 RS 进程、唯一相同 vsync 周期、在原三周期搜索边界内；
缺失、重复或身份冲突记录 gaps，不按线程名或最近时间强配。CompThread 无须依赖
应用 Buffer 关联才能调查其真实批次工作，但该批次不能据此归因给某应用或认定送显。

Harmony 复用现有事务选择语法和完整 uint64 身份；应用提交与已选择命令一致，且命令
完整位于选定 RS 主周期内，才把四阶段区间并集用于同帧长帧兜底。没有此应用关联时，
仍调查已知 RS 阶段，但不把这些耗时塞进某个应用帧。每个来源缓存一次紧凑事务映射，
不逐窗口重扫、复制或序列化大型 Trace。已关联 RenderThread 保留完整任务端点，
主帧联合范围已覆盖的任务不重复建查询；相同线程／边界的合成范围只调查一次。

frame_decision 新增 pipeline_stages（role、thread_id、start_ns、end_ns、association、
presentation_claim、covered_by_application_scope）及 pipeline_stage_resolution；
pipeline_selection.stage_mask 延续 main=1、render=2、composition=4，新增 rs_main=8、
rs_render=16。scope.observation.pipeline_stage 保存阶段身份，已关联时保留
pipeline_parent_frame。所有阶段沿用既有预算、取消、恢复、状态缺口与实现身份。
报告只读保存的阶段首因／补充解释，仍为一个窗口一份结论，按影响稳定降序，条目上限、
准入阈值和窗口数量统计不变；不把并行墙钟或共享 RS 工作当成逐应用独占责任。

## 2026-10-19 多帧结论统一展示

按用户最新要求，取代本日下文 application_frame_evidence 的逐帧展开展示约定。
一个窗口继续使用一个既有 analysis_results 列表；已保存的多帧首因和原生补充解释
只读投影到 window_evidence.explanations，复用共用归并、准入与去重契约。
window_evidence.conclusion_order=impact_descending 仅控制多帧窗口的展示顺序：全部
追加完成后按已保存影响时长稳定降序排列，未知影响放末尾，相同时保留原序并重排 rank。
不累加帧耗时作为 Fence 责任，不修改原生首因、统计、取证范围、任何条目上限或准入
阈值；单帧输出顺序保持原样。Trace 与关键证据的原首因 rank 随展示顺序同步映射。
不再输出 target.application_frame_evidence 或按帧创建独立结论区块；未保存的明细不补判。

## 2026-10-19 同帧线程流水线长帧兜底

用户授权业务变化：保留原 doFrame 固定阈值判定的优先级，其未命中时，使用同帧完整
线程阶段的墙钟区间并集；不能将主线程等待、RenderThread、CompThread 重叠时长相加。
同进程唯一帧号 RenderThread 可贡献完整任务端点；合成阶段只消费既有 Buffer 身份链
中匹配该应用帧的 composition/commit，不用邻近线程或缺失阶段补零。

流水线超过现有固定阈值可进入 long_frame；否则相对异常同时要求：严格大于半阈值、
至少 3 个同主线程／同进程／相同已观测阶段集合的完整周边帧、达到其中位数 1.5 倍且
绝对增量至少 2ms。每侧最多 4 个、最多一秒内周边帧；周边对照只读索引头部，不为
对照帧另建根因查询或产生新检测计数。无基线或归属歧义不晋级；原固定阈值行为保留。

`frame_decision.pipeline_selection` 保存 basis、duration_ns、stage_mask、threshold_ns、
relative_floor_ns、peer_count、peer_median_ns、accounting=stage_wall_interval_union，
以及完整阶段 ranges。原代表帧身份和 doFrame 展示边界保留；超出主帧的已关联阶段范围
以 fence_pipeline_stage 送入共用查询／根因内核，使用原预算，不以 Python 规则补判。
新增流水线兜底范围的窗口首因从所选主帧及其阶段已有 supported 首因中，按已量化影响
降序选取，等量保持原序；不合并机制或相加影响。原主线程固定阈值路线的首因不变。
这些是长帧调查准入与部分链路工作指标，不认证实际 Buffer 呈现或完整端到端关键路径。
报告只读该选择及已有阶段结论；未知、取消、缓存实现身份约定沿用，不重生冻结基线。
流水线兜底窗口结论保留旧报告必需的 summary；缺失时只投影所选既有首因的名称字段。
报告分别展示原主线程帧时长和同帧有效时长，不用流水线并集覆盖原 doFrame 耗时。

## 2026-10-19 Fence 时间定位与多帧报告证据

Fence 窗口的显式 `thread_id/tid/main_thread_id` 限定原生应用帧候选线程，不再把 Fence
观测区间直接用作应用帧工作范围。关联优先与既有前三刷新周期、半开区间时间回退共用；
无关联不依赖唤醒边即可分析选中的原始应用帧。普通显式线程窗口保留原范围语义。
这是有意修正指定 TID 的 Fence 取证范围；不改变无 TID 路径、预算、缓存版本或根因规则。

多帧窗口报告新增可选 `target.application_frame_evidence`，从已保存 `details` 按候选帧
身份投影：frame_identity/thread_id/start_ns/end_ns、recorded、analysis_results，以及
固定 `evidence_scope=application_frame`、`fence_causal_claim=false`。其中原首条、原生
补充解释的名称／顺序／状态／影响字段保留；缺明细保持未记录。不得丢失多短帧的原生
补充证据，也不得用它替换窗口首因或累计为 Fence 影响、异常数量和统计分组。
Python 只投影已有判定，前端在原窗口结论后展示逐帧取证，不重新调查或把未知判成正常。
测试覆盖无 Fence 唤醒边、显式 TID、错线程、两短帧证据保留和报告只读；真实内网未验收。

## 2026-10-19 启动阶段卡片的独立首帧端点

报告继续只读原生保存的启动事实。`startup_phase_data.phase_status` 在缺少响应边界、
但已有受支持的 observed 应用首帧端点时，显示自启动开始至该端点的耗时，明确端点为
提交、绘制完成或关联 Fence 等待结束。该卡片使用 `status=observed_from_start` 和
`time_origin=自启动开始`；不把它解释为桌面送显至应用首帧的分段耗时。
响应和完成缺证据仍为 null/not_observed，附 `reason`；真实阶段齐全时沿用原分段口径。
时间轴的未知区间、原始根因、统计、缓存和原生接口保持原样，不重新查询或推断边界。
行为验证见 `tests/test_startup_phase_status_projection.py` 和前端证据渲染测试。

## 2026-10-19 根因与业务范围证据展示

`root_cause_report.project_root_cause_evidence` 在共同保存报告接点
`report._render_projected` 只读已有分组、逐帧结论、hypothesis-validation/1矩阵和
已脱敏的责任/方案投影，产出报告专用 `root-cause-evidence/1`。不写分析结果、
不读取Trace、不调用求解器、不重新分组/决策/计算归因并集，不改变首根因与统计。
`cases` 保留原分组ID/顺序；`samples` 以观测身份关联已有对象、影响、检查与缺口；
`scope_views` 只是应用/用例/操作的明确范围目录，不是新的问题聚类或全量人口统计。
缺少范围归属的记录不进入其他范围；缺值保持未知，不用0、正常或已排除代替。

反证、不适用、未检查、证据不足分别展示。反证只针对保存记录中的样本和机制；
没有完整机制目录/检查记录时不声称已检查所有机制，不以其他机制成立排除当前机制。
原因码仅解释既有缺口；不从静态registry的missing_events推断当前缺事件或最可能根因。
每条解释显示已保存的影响时长，不相加为总体，也不将帧匹配当作因果或工作可比证明。

2026-10-21 范围保真补充：`checks`、`gaps` 保留既有 mechanism、source_status、
coverage 及 source/thread/半开区间。检查未保存独立范围时，只标为拥有该记录的原观测
范围（`scope.basis=observation_scope`），不能借用已支持阻塞链的线程或子区间补齐。
不完整的显式范围保留缺值，不用主线程范围填空；相同原因码的不同机制、来源或范围
分别展示，不合并成一个笼统的“原因未明确”。未保存签名是该条机制检查的记录限制，
不能据此撤销另一条已支持结论，也不在 Python 重建签名或正式问题组。

`samples.dependencies` 是至多六条、每链最多四层的已保存支持链上下文；只复制
sleep_detail 的身份/状态/贡献和同 TID 已保存 blocker result 的 scope、states、
query_coverage 与函数数量。离散依赖区间的 requested_ns 使用保存的并集口径，
不拿 bounding end-start 重新计算。函数数量为零与调度 unknown_ns 非零是独立信息；
没有 blocker result 就保留未知，不能套用主线程状态。该投影不判断优先级、不增加
线程名知识或优化建议、不提升验证审计，不改 causes 原顺序、首因、影响和统计。
汇总 `analyzed` 沿保存的 `coverage.analyzed` 来源数显示为“已分析Trace数”（含已保存
目标/基线来源）；其余三项沿影响归因保存的目标观测去重口径，不能称“全量验证”或
把“未获完整验证”解释成没有逐帧支持结论。只更正标签与口径说明，不改数值。

用户报告不输出内部原因码、签名/接口诊断或项目实现名称。`trace_quality_gap`
这类聚合码本身不是局部丢失/损坏证明；没有带来源与范围的原生局部事实时，
仅以“部分所需证据暂未取得”说明受限判断，不能要求用户重采或否定完整的
主线程区间。来源、观测与内部机制码仍用于日志诊断：既有 Python logger 每次
投影至多写一条 `stage=root_evidence_diagnostics`，最多24项，含省略数量；仅
记录安全标识、原因/机制码、数值scope与覆盖，禁止完整payload、frontier、函数栈、
URL或凭据。无新内核完整性判定；实际状态与未知时长继续只读原生结果。
根因页的双侧测量明细仅在现有 report_layout.has_baseline 明确为 true 时显示，
未知不补成0；内部“证据读取边界”常量面板移至上述日志。有实际内容的处理建议
继续显示，空建议集合、空白分析/系统卡默认隐藏；缺失影响/收益计数不显示为0。
对外“人口”术语按帧范围或观测范围更名，内部 population 字段与算法不变。

根因页、应用页、用例页、操作页消费同一窄投影及现有方案/测量结果。
取消独立saved-evidence页；原已保存证据schema不变，批次级历史、完整度和采集状态
在根因页折叠标明“批次范围”，不能复制成应用/用例/操作自己的结论。
概览页撤去双侧基础测量区块，保持原主要问题、指标与分布设计。
列表最多200组、每范围6个样本、每样本12条检查、全页4096个唯一详情；
省略明细明确披露，不据有界展示推算总体。现有帧分析搜索复用观测身份下钻。
此处属于既有ReportRenderer的数据投影与模板职责，无新增内核/跨语言ABI/缓存代次
或架构类；UML不为模板辅助函数增加包装类型。业务判定继续归C++。

详细证据使用独立 `frame_evidence_summary`，由已有逐帧投影循环有界收集，不扩充
统计用 `_frame_summary`，不新增一次完整预览遍历。启动仅在已有明确scope中补入
范围目录，不伪造逐帧身份或帧下钻。重复组成员去重后再选择样本，未知不变正常。
帧页删除双侧工作测量及泛化优化建议的展示；原保存字段不删除。处理建议只呈现
原生已标明ready_for_implementation且明确位置、变更、验证的前两项；缺前提或
仅candidate不输出建议，不从研究准入推断实施或收益，风险折叠保留。

缩略图 `conclusionFocus` 只读已保存evidence/selection及启动阶段证据标记，保留
相关线程和已绑定的真实wakeup；不绘制全部阻塞/flow关系。保留线程的完整已有
调度状态，不把未绘制当作已排除，不改已保存预览事实和取证预算。箭头继续按真实
状态端点定位。旧记录缺少标记契约则明确披露无法筛选，不猜测结论关联。

## 2026-10-19 文本线程名与缩略图统一验收

文本 ftrace 的 `build_text_facts` 启用内部 `Builder.scheduler_comm_priority`：同一 TID 已有
有效 `prev_comm/next_comm/wakeup comm` 时，后续行首名和收尾名称表不能覆盖它；无有效调度名
仍回退行首名，含空格 comm 保持完整。不同 TID 不因同名关联。此处修正显示名来源，不改变
线程／进程整数身份、调度区间、取证额度或根因规则；名称变化是单列的有意输出变化。

`native-fact-parser/2` 的 `parser_generation` 从 5 升到 6，事实存储代次仍为 4，原生 ABI
不变。旧代次事实不得被当成新代次恢复成功；原恢复收据和冻结预期保持原样，使用新代次的
实际冷导入及跨进程恢复验收。统一候选必须同时绑定这三处来源修复和已验收的缩略图修复。
内部 Builder 策略没有新增跨语言接口或目标架构类，UML 类型不重复扩充。

## 2026-10-19 普通帧内的 PresentFence 批次关联

普通帧／雷达 finding 的 `content_path_validation` 复用 `ContentPathIndex::link_wait`：对范围内
每个唯一 PresentFence wait 按既有 Binder／queue／sequence／cycle／批次门禁反查，仅当反查
得到的 producer 函数身份（thread_id、start_ns、end_ns）与已观测提交完全一致时，才把
`present_fence`、`queue_id`、`buffer_sequence`、`composition`、`commit` 等写入该 path。
`presentation_claim` 仍为 false、`visual_jank_disposition` 仍为 unresolved、`submitted_frame_count`
不变；不新增正常分类，不把批次关联升级为逐 Buffer 及时呈现，也不据 Fence 反推丢帧。

每个分析范围最多处理 64 个 fence（120Hz 下超过半秒），超出的 fence 不参与本次关联但仍
保留在原始路径；同一提交匹配到多个批次时保留最早的一个。Fence 窗口模式继续使用
`reverse_fence`，其 wait 选择、诊断原因和返回顺序不变；两条入口共用同一条反查链，
不复制规则、不新增 C ABI 或跨语言字段。

## 2026-10-19 Trace 缩略图调度与唤醒锚点

`unit_investigation.cpp::frame_preview` 是有界预览事实的生产者，继续使用
`native-frame-preview-facts/1`；`native_preview_projection.preview_window` 只转换相对单位，
`legacy_report_adapter._marked_sleep_wakeup_chain` 组合已保存的证明引用，
`static/frame_trace_evidence.js` 按具体事件绘制。没有新的求解 ABI、请求字段、缓存版本或类。

在已保存 Sleep 图引用的原始唤醒事件中，按 TID、waker 和 `source_lines` 回查真实时间，
不能把经过裁剪的图边 `end_ns` 当成唤醒时刻。沿用最多 64 关系、每线程 180 状态的展示上限；
关系按已有图的深度稳定选取，近端先于深层上下文，同级保持原顺序，避免深层边挤掉主线程
的已知唤醒证明；这只约束展示额度，不改变求解优先级或图中原始关系。
已选关系的阻塞末端与已知发起状态优先保留，再抽样上下文。仅为这些关系端点补当前显示窗口
内的实际调度轨道，不新增根因调查或节点额度，不遍历无关线程／完整 Trace。

预览可选字段为 `coverage_complete`、`unavailable_relation_count`，轨道 `coverage` 继续表达
`requested_ns/known_ns/unknown_ns/complete`；关系复用 `source_lines` 并可保存
`source_event_id/target_event_id/source_anchor_status/target_anchor_status/wait_start_ns`。
缺状态显示未知，缺目标不能绑定无关状态或线程标题；关系区间注解保持 `annotation_only`
且不作为完整调度轨道。截断和未定位关系必须披露，不把有界缩略图声称为完整事实。

报告中的 `evidence_events[].ranges` 是可选的相对毫秒展示范围，只标记原生归因区间与
已保存状态的交集；不改变原状态长度或结论影响时长。组合窗口和启动裁剪须同步平移／裁剪
这些范围。箭头止于真实唤醒／等待结束时刻，不移动到等待开始或条中点；相邻箭头可合并，
但必须保留成员、真实端点和合并数量，不产生平均时间。旧保存预览可继续作有限展示，
不能由缺失轨道反推整段 Sleep、零工作或锁归属。

## 2026-10-19 Sleep 子链与零函数线程的局部修复

用户已要求修复小 Java 锁截断后续 Sleep 调查及零函数线程被跳过的问题；
此处是本轮实施合同，实际构建、76795 同输入重放与部署结果仍以原 A00 台账为准。
不新增跨语言 ABI、请求字段、类或预算；复用 `DependencySource`、
`PreparedDependencyFrame` 与共同帧内核，Python 只编排和保存／报告。

普通非 joint 路径中，若已有合法子节点、已观测到正的 blocker 贡献，且 Java 锁的
实测影响低于当前范围既有的 10% 结论门槛，锁证据继续保留，但不能独占 Sleep 分支、
阻止既有唤醒子链计算。不再要求子节点贡献大于小锁；显著锁、joint 既有比较、无子节点、
无合法范围时长的原有优先级保持。此修复不将唤醒关系自动视作根因，也不降低影响门槛。

线程缺少函数点位不构成跳过其调度取证的条件。存在有效状态来源时，既有原生空函数索引
应进入同一查询、builder、帧内核与投影。函数工作内容仍为未知；没有状态／身份／覆盖证明
则继续未知或不充分，不能由空数组推断工作量为零。保持半开范围、共享节点与深度额度、
取消、循环保护、收据和恢复身份；不得增加另一套 Python 调度规则或扩大原始取证范围。

验证须实际执行新原生库，覆盖小锁与较小子贡献、10% 边界、显著锁、joint、零函数调度、
缺状态、取消与预算；用原76795输入重放并核对范围、调度计数及旧保存结果未被修改。
这是有意修正的调查路径行为，旧冻结期望与原有失败记录保留。

## 2026-10-18 H02-R2：冻结历史数值比较的暂存合同

本节登记已独立审查的候选合同，不表示已经合入、构建或上线。固定作者修订为
`h02/rev2/delivery.json`（b6737008…），独审为
`G02-H02-R2-REVIEW/delivery.json`（37692dd0…）：12项accepted_staged、2项needs_evidence。
实际新库55 CABI/23 typed、保存读回与局部成本尚未执行；原R1预算指控已撤回。

生产方为A04的C++ `unit_history_differences.cpp::frozen_history_differences`，A01仅在原全局
归并接点调用；输入仍是显式冻结的 `history-summary-input/1` 和同快照H01人口/可比性结果。
丢帧端点读取原 `metric.count`，启动端点读取原 `metric.measurement.value`；禁止从已转为
浮点显示值的H01 `member.value`重建。H01原人口、正常/未知/不可比状态及输出保持。
Python只保存/装配；A07/P01报告只读数值，不在Python或JavaScript重新计算差值或可比性。

输出 `history-comparison-differences/1` 仍使用既有字段
`baseline_value/target_value/absolute_difference/relative_difference/measurement_change`，
只追加 `numeric_basis`：`unavailable`、`int64_delta_exact_relative_binary64`、
`mixed_exact_integer_saved_binary64`、`saved_binary64`、`unsafe_integer_float_precision`。
旧结果没有numeric_basis时保持未记录，不能默认精确。I/I端点保留int64，先作带溢出检查的
整数减法，以整数符号判方向；绝对差在±2^53内沿用安全浮点JSON值，更宽则保留int64字面。
比例明确为binary64近似。整数与浮点混算只允许整数绝对值不超过2^53，超出时
`numeric_precision_unavailable`、两差null、变化unknown，有限原始端点保留。
F/F按有限非负saved_binary64计算，不引入另一套十进制/TwoSum比较规则。

缺值、非数值、负值、非有限端点保持 `measurement_unavailable`；零基线为
`zero_baseline`，保留已知绝对差和方向、比例null。`relative_overflow`及防御状态
`relative_precision_unavailable`只让比例未知，不抹掉已知绝对差；未知不能变成0/正常/未变化。
保存/报告消费须保持宽整数精度；尤其不能先经JavaScript Number舍入再显示或保存，也不能
把新增状态归为measured。当前此下游闭环待P01/独立安装态验证，不能仅凭源码无消费者宣布通过。

输入/schema身份、ABI1、事实缓存代次、旧预算、授权、取消、首根因与冻结基线均不变。
这是精度修正带来的明确数值/状态差异，不是结构重构豁免；核验仍须绑定新的实际原生候选。
公共头/注册/全局接线归A01，原V05归并和RS2编辑权不转移。外部作者的规范停写证明仍待补齐。

## 2026-10-18 K02 成熟子集：固定研究裁决查询

核准A17追加 `research_pool.reviewed_decisions(root=None, owner=None, decision=None,
latest=True, snapshot=None)`，仅提供研究元数据，不激活分析规则。返回
`reviewed-research-query/1`，字段为 snapshot_id、revision、filters、total、decisions；
snapshot_id绑定规范不可变 `reviewed-research-intake/1` 内容，total只表示筛选后条目数，
不是实现或知识覆盖率。latest仅在所选快照内选择修订，不追当前作者或全局最新文件。
本批有界读取（1MiB）及有限条目，复用既有知识模块，不另建服务/动态插件框架。

生产方是独立RG裁决与A17注册器，消费者先为A00确定性调度查询，再由对应实现owner使用。
每条绑定review/author摘要、修订、limited accepted_scope/not_admitted、四维缺口身份、
精确消费者及未决合同；研究准入、代码实施、原生验证、发布批准、业务收益分别保存。
RG1原裁决及二次修订保留，不能因原作者后来变化重写旧判断；初始32研究包/ID/固定版本及
原receipt查询不变。已有重复能力交复用证据，不为accepted再写第二套规则。

`register_batch(directory,batch,previous=None)`显式从previous建立不可变新快照并返回路径；
同batch/revision同正文重放幂等，异正文在写入前拒绝。并发分支返回各自固定标识，不声称
已经合并为全局最新，不覆盖旧快照。无可变latest指针；后续合并须显式引用双方并验证冲突。
知识条目缺事实保持unknown，研究accepted不等于implemented/approved/active。
原RG1–RG4与RG5–RG8已收裁决的成熟登记子集已有作者及独立验收，不表示所有知识或机制完成。
`snapshot`可用既有dict/显式文件，新增64位小写SHA字符串仅按内容身份查询已验证包内批次前缀，
不扫描外部目录或选择latest；不属于当前前缀的并发分支仍须显式提供原快照。未知ID拒绝。
精确旧快照的规范批次必须不变，hash相符才返回；非accepted裁决保留原accepted_scope的null/
空值，只有accepted必须非空，不为通过校验虚造准入。该窄增量已实际登记并经A00独立104项
检查通过：当时revision5固定26fc1e5b…，旧78b449…仍可精确读为revision3；89条历史事件、
87个当前提案只是研究元数据。未来新登记不可重写这两个固定身份或据此自动激活规则。

随后6批已真实追加RG5 r1/r2/r3、RG6已收19项、RG7的27项及RG8已收12项，当批固定身份
`150ec762deda3f602a747f054b33436e473b0a57d29b86def5944609171dec20`，revision11，
174历史事件/170当前提案（86accepted/52revise/32needs_evidence）。原26/78精确内容不变，
RP18的revise/revise/limited accepted三次修订同时保存。RP24/RP29/RP30首轮未收，保持人工
待交，不补造裁决或记失败。此登记仍是研究状态，未实现项明确not_assessed/not_run。

当批资产916269字节，既有1MiB/256事件硬限不变，无新增分页/取消API；助手消费仍须另作
有界摘要，不把完整查询直接灌模型。作者121项检查通过；A00独立587项查询/文件绑定检查及
隔离安装态查询通过，收据`outputs/sprint-20261018-a00/auto-intake/rg5678-registration-intake.json`。
首轮118通过/1失败发现错误复制作者SHA，原候选a27…和失败XML保留，修正从26显式建立新
分支，不覆盖旧对象。RP20实际8错误声明/8唯一路径；原去重来源表5条false标记是其中另3条
先按其他专题的正确声明核验，不是8声明去重成5路径。验证SHA绑定实际正文，错误声明单列。

再追加唯一RG7-RP25-R2限定准入，当前revision12固定身份为
`d28a561aeba4506c47d07d5702919e34701d2acdd6b1b0eaba4d95fc08d77a42`，资产942787字节，
175历史事件/170当前提案（87accepted/51revise/32needs_evidence）。原revision11及全部旧批次
精确不变，RP25.P2原rev1 revise与rev2 accepted分别保留。准入只包含原样点/明确不可比，
implementation_state仍not_assessed、native_validation仍not_run，无规则激活或生产批准。
作者128项最终通过，原两轮126通过/2个过时默认快照预期失败保留；这些研究元数据测试
改为显式原snapshot11查询，保留原6/86计数及完整保存状态的相等比较。未改冻结分析输出。
A00实际源查询43项、独立-I安装态查询13项及最终收件17项通过，wheel/target/source摘要
一致；收据为`outputs/sprint-20261018-a00/auto-intake/rp25-registration-acceptance.json`。

## 2026-10-18 RS2-4：运行身份的事实缓存持久化边界

这是已核准并由RS2-4原owner实施的窄修复合同；41c295候选已完成作者18项和独立磁盘恢复核验。输入 file_identity/
local_copy_identity 允许精确的大整数，不代表通用 Trace fact scalar 允许 IdentityInteger。
既有 persist_recovery 将输入身份直接写入 Store.metadata，可能在保存前被严格标量校验
拒绝；该 operational cache 写失败与分析检查点恢复、源是否实际观测分开。

仅内部 `Store.metadata.native_recovery_identity` 新写入两字段对象：
`{schema: native-recovery-identity-envelope/1, canonical_json: identity.json()}`。
canonical_json 是 C++ 原有规范 JSON 的不透明字符串，不重新解析成事实、不截断、不转浮点。
读端检查对象、精确两字段、schema 和字符串类型，与 expected.json() 字节相等才匹配。
旧无根 schema 的 small-integer 身份对象仍按原有 JSON 字节等值规则读取；未知 envelope
版本、缺字段、额外字段、篡改及来源/策略不符均不复用，沿既有显式恢复失败路径处理。

外部 `native-fact-asset/1.identity`、请求及来源身份保持原形，generic fact scalar 校验不放宽。
fact store generation 4、既有 native-fact-parser/2 的内部 parser_generation=5 不变；它不是
全局 TRACE_PARSER_VERSION（当前 /22），也不改变 TRACE_FACT_VERSION（当前 /21）或 ABI。
新旧缓存兼容、旧库遇新 metadata 安全拒绝、真实新进程磁盘恢复及原分析事实/结论等价需实测；
不能用分析检查点命中或进程内会话命中代替。RS2-4 原 owner 仅改 unit_sources 的该持久化
边界，fact_store/公共 Value 与 V03/V04 重构编辑权不转移；核验范围是该缓存修复，不代表全仓、真实规模或业务效果已验收。

## 2026-10-18 H01：冻结历史摘要与全局归并接线边界

本增量核准已有生产方及消费边界。全局原生挂钩与A02正式装配已有作者及A16独立子集验收；
跨Catalog修订目录修复经c55实际失败后补齐manifest形状、复查身份及原规则元数据消费；新
f086候选15 smoke和80项作者检查通过，A16独立22场景最终通过；只接收下述成熟子集，不据此宣布整个H01完成。A04 已在
`history_snapshots.freeze_history` 的原子冻结文件 `native-history-input/1` 内追加
`result_summaries` 与 `summary_identity`，不改变原问题修订 identity 算法。只读入口
`frozen_history_summary(run)` 返回 `history-summary-input/1`，字段为
`snapshot_identity/selected_runs/selected_revisions/results/status`；旧快照为
`not_recorded`、results=[]，不读取最新历史补齐。每条 saved result 的 result_revision
仅为精简摘要内容身份，不是完整 analysis.json 摘要或数据库/文件跨介质原子事务证明。
单条历史结果缺失/损坏单独记 unavailable；冻结摘要身份损坏则拒绝，不能改成正常。

已有 C++ `unit_comparison.cpp::historical_population` 经 `plan_comparisons` 的显式
`history_summary_input` 生成 `comparison_contract.history_comparison_detail`
（`history-comparison-detail/1`），保留正常、未知和不可比人口。它只读取冻结摘要，
不读 Trace，不计算 H02 差值；metric record 样本与帧分母分列，缺坐标不因 null==null
成为可比。正式 `native_execution`/`run_continuation` 与 `mode_execution` 已传递该摘要；
作者检查覆盖实际控制台facade、保存/报告/恢复和派生发布；A16已实际独立验证成熟子集，用户真实效果仍待核验。

正式接线为：A02 冻结/恢复同一信封，只在全局 reduce 的 frozen_input 中装配
`history_summary_input`；A01 在全局归并调用一次 A04 的共用原生人口计算。禁止给每个
case 复制完整历史、逐 unit 重算或相加历史分母。空目标、全部改善和正常历史仍保留
人口；同一执行内冲突快照明确拒绝。没有历史选择时不补新字段，不改变原请求身份。
计算结果按原保存/发布链持久化，A07 只读，不在 Python 或报告重建 cohort/差值。

U-HISTORY 原生合入点已对齐：`Value frozen_history_population(const Value&, const ControlView&)`
由 analysis_unit_contract.h 声明，在 unit_comparison.cpp 薄委托原算法。外层 reduce_receipts
只在显式 frozen_input.history_summary_input 存在时全局调用一次；已有 case/global detail
的 snapshot_identity 缺失、异值或同身份异规范正文均拒绝，不相加或静默覆盖。缺全局输入
完全保留旧行为。该三文件窄挂钩由 A01 实施，新9fee候选实际构建、14 smoke和48项局部
原生检查通过；A02六文件装配112项及后续IO/真实frontier/双侧AB派生发布通过。以上是作者
检查，不能替代A16独立验收，也不代表目录覆盖缺口已修复。
已有算法直接提取复用，不新增第二套规则。A04 拥有独占计算，A01 拥有公共头/注册/全局挂钩，
A02 拥有请求/检查点/续查装配，V05 原归并所有权保持且仅交还该窄挂钩。独立验收须验证
1/2/N 个 case 不倍增历史人口、同快照恢复、空目标、旧快照和冲突拒绝。
不改变 request/1、reduce/1、ABI、事实缓存、首根因、旧统计、预算或冻结输出基线。

### H01 注册产物定位与冻结IO（已接线，9fee快照独立子集验收通过）

`worker.submit_analysis`从明确授权的history_ids及published artifacts登记生成内部
`configuration.history_result_refs`：精确engine_run_id映射到null或`{path,sha256}`。客户端/
profile中同名字段先清除；按已保存任务kind选取原有analysis.json或result.json，不猜目录、
不选latest。`freeze_history(...,result_refs=None)`仅在首次冻结时核对登记SHA及读前后身份；
未登记/原件缺失为局部unavailable，摘要或读中身份篡改拒绝，取消、超时和资源异常照原异常
传播。工作台路径约束复用现有受控读取，不把其他IO失败静默视为缺失。

模式结果若缺嵌入run_id，仅在摘要中绑定已授权的登记engine_run_id并记录
`provenance=from_registered_artifact`；已提供的错误身份拒绝，不改原结果文件或伪造人口。
`native-unit-order`可选保存history_summary_identity，续查对照已冻快照；旧顺序/旧快照仍按
原快照恢复，未记录摘要保持not_recorded，不读取当前历史补齐。每case不复制历史人口，
全局只归并一次。result_summaries可用不等于问题修订目录已覆盖。

### H01 修订目录覆盖（f086成熟子集独立验收通过）

新增小信封`history-revision-catalog/1`来自Catalog同一个显式只读事务：catalog_id、
selected_runs，以及每run的run_record、analyze/complete stage状态/发布artifact/updated、
精确revision_ids与revision_records的created水位。冻结独立revision_catalog_identity，
旧snapshot未记录覆盖时不读live目录。A04负责提出并实现Catalog/冻结IO及C++完整性判断，
A02按窄字段装配，A01合入公共边界。模式无该Catalog登记时仍未知，不能用已登记报告替代。

C++核对所选run与修订精确覆盖、终态和发布水位，才允许无匹配分支判new或总检查标checked。
目录缺失/不可比/证据不足保留unknown；已有正向匹配事实保留，但不补造反证或正常。
目录枚举完整只证明选定目录已读取，不证明对应机制被完整检查，不增加查询或改变原根因。
顶级checked附带`status_scope=catalog_coverage_and_review_attempts`和
`absence_is_not_resolution=true`，只表示目录覆盖与复查尝试结束；每revision原有
`mechanism_check.complete=false`保持，不能解释为机制充分检查/已排除。缺适用观测仍为
insufficient/applicable_observation_missing。c55实际失败及新测试夹具错误原件保留，A01按精确
单TU补丁合入三修，f086新候选作者80项全过；“同一观测不能换用途”的RS2保护未放宽，
未进入复查不写checked。A16独立行为验证已接收此成熟子集，旧9fee仍仅是改动前人口装配的历史验收快照。

本轮内部请求增量已在f086作者及独立检查执行：`build_population_plans`对正式直接manifest与显式
`{manifest: object}`只借用同一规范视图；显式非object包装拒绝，不当作“未选择历史”。
历史复查请求追加`history_review_schema=history-review-observation/1`与
`history_original_observation_id`，复查observation_id由冻结run/evidence/catalog身份、
revision及原观测/原scope确定。保留既有original_scope_identity/original_observation，
消费时核对所选revision、source/thread/半开区间及精确原scope，再回连原观测。
查询/续查仍按精确request_identity绑定，历史预算与checked按原观测去重；selection显式
false，复查不增加异常人口、确认影响或优化收益。不改RS2的原观测身份冲突保护，不允许
通过换purpose复用原帧身份；显式旧复查请求仅按既有兼容分支读取。以上只增加内部请求字段，
不改公开请求/收据版本或缓存身份；正向例需有实际冻结机制版本，缺版本的原始自动帧不因此晋升。
同一返修还核对分组的机制版本：若finding平面字段确实未投影，但其精确scope identity中已有
匹配原观测/source/thread/区间的冻结metric.rule_version，消费该原值。平面显式null/unknown
不补齐，真实缺版本保持insufficient；不得拿adaptive分组revision当机制规则版本。此元数据
恢复不重算事实或改原首根因，须用实际新候选验证版本保留、未知反例与历史正向匹配。
自动帧本来没有机制rule_version的场景仍为insufficient；本轮不会凭当前分组revision或
当前库身份填造旧机制版本。真实自动机制版本的生产/兼容设计由A10/A01与A04继续对齐。
已有输出的明确审计变化：deep_investigation_plan的history_dataset_id与
history_evidence_snapshot现在读取真实manifest冻结身份，不再沿漏读后的空run推导。
原首根因、统计、预算未变，不宣称原analysis逐字段完全相等。另保留旧operation_inventory
审计mode的两形状差异：direct为native、wrapped为实际检测模式；未将这项旧标签差异扩大
成全量比较/操作规则修复，不依该标签判断平台、完整性或正常。

## 2026-10-18 U02：共同工作证据的成熟有界子集

当前补丁由A01受控合入，正式f086候选真实构建、15 smoke和80项集中作者检查已通过；
A16独立22场景及9组C++边界检查最终通过，U02整体仍partial，仅接收有界子集。
计算在`native/unit_work_evidence.cpp`，不在Python重建工作、匹配或完整度判断。
公共声明在analysis_unit_contract.h，execute_unit在原调查/业务投影之后追加：

- `collect_work_evidence(ScopePlan,EvidenceSet,InvestigationResults,WorkIdentityView,ControlView)`
- `work_population_coverage(ScopePlan,frozen_rows,native_window_rows,source_summaries,kind,ControlView)`
- `project_work_evidence(WorkEvidenceView,ControlView)`
- `reduce_work_evidence(vector<WorkEvidenceSummaryRef>,frozen_population_ref,ControlView)`

WorkIdentityView只借source descriptor中固定primitive身份字段；source.owner仅保持底层事实，
descriptor的实际寿命由execute_unit栈上的SourceSet保证，视图不得逃逸或缓存。借用既有
ScopeEvidence的9列调用、6列状态、2列原始调用索引，不复制Trace/事件树、不传Store/QueryPort。
归并引用由不可变resolved_value持有，继续复用原seen与source_unit_owner的去重/冲突拒绝。

analysis与同代receipt.payload追加`analysis-depth-summary/1`、`work-evidence-summary/1`，
全局只保留小摘要和原收据引用，报告/恢复读取保存结果。Python沿既有投影/保存链透传附加字段。
原首根因、顺序、计数、取证范围、预算不变；新增事实查询额度0。contains只表示嵌套，已有
wakeup边保留observed_wakeup_source且causal_claim=false；原始线程调度轴不能与联合UI/RT
责任时长相加。source-local调用编号不是跨源执行/对象/队列身份，未知代次/关联字段为null。

population_coverage为complete/incomplete/not_recorded，计量单位显式为input_window或
frame_observation，不能混用。窗口以冻结row身份、已保存计算及真实ScopePlan准入对账，
outside/unresolved/未准入为未检查；Trace依据已测库存分区与异常scope覆盖，成功status
不是完整枚举证明。自动startup尚无该完整枚举证明，保持not_recorded，不补正常或零。
同source/side/observation的全部必要scope按最弱完整度归并；normal基础人口实测不等于
机制反证已调查，normal.examined可为null。附加supported/partial/unexplained只表示当前
责任链调查完整度，不覆盖原primary.status；examined的“至少一个scope实际测量且调查”
也不能作为机制fully_checked。缺人口/必要scope时精确数为null，有证明的下界独立保存。

先计费再reserve/构造：scope256 work/512 edge、单元8192 work/16384 edge；派生总8MiB
包含存活引用副本和双份持久Value，新增字符串256KiB。单对附加摘要本轮上限1MiB，primitive
字符串256字节、decision IDs/hypotheses32、source_lines最多2整数、global摘要引用8192。
截断/长身份只使附加摘要partial/not_recorded，不让合法原分析失败；真正旧输入错误仍拒绝。
`projection_reserved_bytes`是保守预缴，不能冒充进程树USS。超过容量保留原完整findings/
receipt_index和冻结人口引用，不能把保留明细子集称全集；旧收据缺字段为not_recorded/unknown。

U01流式后续shard及自动startup完整枚举尚未实现，不以此成熟子集通过宣布整U02完成。
builder及pyproject显式登记新cpp，保留原RS2源；公共接线/注册由A01，私有计算owner仍A10。
request/result/receipt、ABI及事实/解析缓存版本不变。实际新库、保存恢复、安装态和相关成本
另由作者/独立工程检查登记，不以语法检查、旧DLL或Python回退计入完成。

### M02 / U02 共同预算增量（固定候选成熟子集已独立验收）

程序内窄值类型为`EvidenceMemoryReservation{size_t derived_bytes=0,string_bytes=0}`。
A03从`plan_frame_matches`经`FrameMatchPlan.audit_reservation`、
`ComparisonPlan.audit_reservation`生产预缴；A10的`WorkIdentityView.prior_reservation`
及`reduce_work_evidence(refs,frozen_population_ref,control,const EvidenceMemoryReservation&={})`
消费。公共声明/组合和最终构建归A01；A03/A10只交独占暂存补丁，不接管RS2或V05。

唯一共享派生上限仍为8MiB、字符串256KiB，M02在其中占用的子上限为512KiB/64KiB，
不是另授额度或用户配置。预缴必须在分配前按真实live容器/字符串及已知输出副本保守计算；
不得用事后JSON长度、saved receipt自报额度、随意副本倍率或各unit上限相加证明全局有界。
旧不可变输入、loader与原业务工作集不属于该新增派生cap，不能冒充进程USS已限制。
global须先计算本轮全局预缴再调用U02 reduce，不复制完整analysis求预算。

完整新增匹配审计只存unit `comparison_contract.frame_matching`权威行与matching_audit；
原by_target_scope、ComparisonItem、finding/frame_matches业务行不携带多份新增audit。
使用既有target_observation_id关联明细。global只保存有界、可解析的unit资产/section引用及
omitted；若无实际持久资产引用则显式unavailable/omitted，不虚构链接或复制全部unit audit。
原配对、顺序、score、阈值与首根因保持；M02歧义quality纠错属于另列的有意业务修正。

缺省零预缴须保持f086 U02整个输出逐字段相同，不插空字段。非零的自有成本与shared
prepaid/total字段分列；它们是保守预留，不是实测RSS/USS。超额时附加摘要partial/unknown；
连固定头都无法准入或预缴溢出则返回空Object，沿旧读端解释为not_recorded/unknown。
global必须擦除从首unit继承的两个U02摘要，避免缺全局摘要时冒充全局覆盖。原非法列/来源/
范围继续拒绝，取消继续传播，不能借容量保护吞掉旧输入错误。原ABI/缓存/查询预算不变。

A01按精确前像合入并实际构建6c1ab84f…/b042ec15…候选，保留unit_population原CRLF；
15项原生smoke、17组同生产对象作者检查和最终172项集中作者检查通过。A16独立最终20项
加前次已通过且源码/对象未变的primitive1项，合计21个唯一场景、8组C++边界检查通过。
实际直接调用41execute/16reduce含2次预期坏资产拒绝，成功返回55份文档；另有4种缓存
试验16execute/12reduce。Root1381项独立收件核验通过，429项来源与68个O3对象/584依赖
绑定保留。旧失败与夹具修订均单列保存，不重生冻结输出。旧render/OH完整候选名单和理由
保留，新near_candidate_frame_keys仅为有界附加审计；多近候选quality低为已声明业务修正。
这是固定候选成熟子集验收，不代表4000份规模、完整V01/U02或真实业务收益验收；默认库
与服务未替换。依据m02-independent-intake.json及原审批/CAS收据。

### f086独立验收记录及边界

固定候选SHA为`f0867e7691bcea46873857a82b8a576d50d5d49396329484c23cab952e0eba3e`。
A16实际完成28次execute、24次reduce和9组同生产对象C++检查；22个不同场景最终通过。
首轮21通过/1新测试水位断言失败，精确修正断言后单项重跑通过，原失败保留，不计成23场景。
旧revision的insufficient不得被目录过期顶层unknown覆盖；没有适用观测仍证据不足。
接收范围为H01目录/冻结规则版本消费、U02有界工作摘要、R13绘制/提交/关联等待端点区分。
原生在途取消、完整启动人口、流式续片、全机制/HTTP/真实规模/USS及业务收益未据此验收。
完整证据见`outputs/sprint-20261018-a00/auto-intake/r2-independent-intake.json`；
未替换默认库或重启服务。后续源码修改须绑定新候选，不继承该417文件快照的通过结论。

### V01测量成熟子集（已接真实原生，细阶段仍未观测）

`scripts/workbench_benchmark.py`默认native模式要求显式`--native-library`，仅在独占工作区
运行真实业务编排与候选原生库。四种路径分别为冷解析完整任务、fact资产恢复重算、检查点
恢复重归并、已保存整结果复用；最后一项不调用原生，不能算解析提速。输入/配置/库/来源和
缓存命中状态固定，每轮保留所有样本与逐叶输出差异，不取单次最优值。共享USS只用
`process_resources.sample_tree`，未知不以RSS或0替代；峰值是已采worker子树观测，未见短命
子进程或采样间峰值未证明，不能称真实进程树绝对峰值。OS冷缓存没有受控清空。

当前可量测source准备、整个execute/reduce、检查点/报告保存；parse/fact恢复/index/matching/
investigation内部阶段无独立计时，保持null/not_recorded，不将execute整体时长填为parse。
事实恢复全字段差异保持native_output_equal=false，只将严格schema路径的recovery_status
从saved到reused分类为cache_metadata_change，另列business_equal；检查点保持全字段比较。
未知路径/值、source变化或错误阶段不能被该规则排除。原恢复读端缺_document导入已复用
已有native_checkpoints读取函数修好，不引入新求解器或在benchmark注入helper伪造恢复。

作者20项全过；A00另起独占CLI实际执行2次重复、双来源各3帧，完成8execute/6reduce，
128项收件/审计核验通过，精确f086及本轮Python版本绑定。收据v01-mature-intake.json只接收
这一测量子集，细阶段、真实规模/业务收益与绝对峰值尚未验收，V01整体不标完成。

新6c候选的global匹配审计引用真实unit资产，fact恢复的物理path/SHA与关联预留量会变化。
V01本轮窄增量仅在实际checkpoint保存返回的登记集合内，读取benchmark自有规范普通文件，
复用既有不可变读端核验完整字节SHA、身份、section及完整unit结果。只有原缓存状态叶变化
和精确定位变化获证后，才能把每个asset的path/SHA、匹配审计两项预留量与work摘要四项
shared成本叶分类为asset_relocation_metadata；其它字段仍完整比较。shared预留、own及总量
关系和固定audit/1路径字节变化须一致且在既有上限内，此核验不在Python实现预算分配或
授予执行权限。未知schema、缺/坏资产、身份/覆盖/顺序/结果变化均保持不等，不豁免整棵
matching_audit或work摘要。保留native_output_equal=false、全部逐叶diff及额外验证耗时；
checkpoint比较无新增例外。精确补丁已受控合入，当前429来源绑定下172项作者检查全部通过，
真实16execute/12reduce及16份unit资产已核验；565项作者收件检查通过。A16随后实际
独立执行4种缓存路径并核对原始返回/坏资产拒绝/结果清理后引用；Root1381项收件核验
通过。V01成熟增量已接收，细阶段耗时、绝对进程树峰值及真实规模仍未验收。

### M03 双侧基础测量：工程接线独立验收通过，缓存试验单列

生产方为A03的unit_comparison.cpp；A01拥有unit_investigation.*现有joint查询窄导出、
analysis_unit_contract.h及analysis_unit.cpp组合接缝；A07只投影已有报告，不在Python
计算CPU/次数差异。19个精确目标已按前像合入，134项原生源码冻结；首次正式
O3/jobs4构建因一处循环缩进Werror失败，单独补括号后的3bc528d4…及首轮249项中的
244通过/5失败原件保留。修正小型来源未知行的前置计费后，新隔离r2候选1041003f…
构建及15项烟测通过；32KiB/4096来源子限额、共同预算及unknown语义未提高或放宽。
当前104r2作者287项及独立25个唯一场景、8组同69个O3生产对象边界检查通过；
root核验205份产物和1123项指纹，M-B至M-E工程接线已接收。不以旧6c/3bc DLL
代替当前验证，也不将工程通过称为全仓、真实4000份或收益验收。
r2离线安装源码包的134项原生源/头及报告资源已独立逐字节核对，不代替业务验收。

V01双侧四缓存A实际出现2个单位仅1个保留引用，第二引用超既定64KiB字符串预算；
严格证明返回not_established，原始差异及A/B裁决保留。global两对测量完整不等于
单位引用覆盖完整；不得提高预算、缩小试验或将unknown转成正常来取得通过。
V01输入旁录与后续补充证明独立验收，不阻塞已满足完成检查的H02工程依赖。

新增comparison-measurements/1绑定固定source/side、测量修订、配置/实现、原生scope和
选择引用。trace模式使用已准入双侧FrameDirectory全体，包括正常、异常与未测量；窗口/
启动限既有授权范围。按source/tid/source_call/帧身份/半开范围去重，不能以异常白名单
代替基础人口。未配对或歧义仍保留人口测量，不能伪造正式pair或物理跨采集时间轴。

工作次数、实测Running CPU、单位成本、Runnable及等待分别记录；父函数墙钟不当CPU，
主/RT复用现有postAndWait责任替换，不简单相加。有效完整计数和负载/版本可比才给单位
成本比较；未知侧不填零，完整改善需有双侧检测人口依据；分位数不得平均批次P95。

本增量明确新增基础测量取证，而非重构冒充不变预算。宿主从冻结、已授权的去重人口N
派生最多3N条owner-query上界，仅覆盖原main及现有责任链的main/RT，不自动扩关联范围。
已有精确证据优先复用，不要求每帧执行3次；索引/有序范围复用且逐帧流式释放，禁止全量
两两扫描或保留每帧完整metadata。旧deep/reference额度、wakeup节点/深度和原根因查询
保持不变；本额度不接受客户端或saved JSON自授。固定选择/身份、实际消耗/复用、取消/
partial与恢复去重须保存；恢复不得以旧回执重新授予更多身份。取消沿既有unit异常
传播，不新增逐帧checkpoint：未完成unit保留可恢复事实并按同一冻结人口重放，
已完成unit复用不可变结果；预算不足的已完成输出可标partial。

派生摘要预缴为M03自身最多512KiB/64KiB字符串，仍在共同8MiB/256KiB之内：M02后
M03再U02，先按4份live文档及2份最坏转义缓冲预缴再构造；固定scratch、引用表、
排序借用列/省略计数均有界。该部分已审查合入，实际新候选边界执行仍待完成；不是
来源事实/索引或进程RSS上限。global只引用真实保存unit资产，缺引用明确不可用，不能
把各unit上限累加成全局预算。预算拒绝保留unmeasured/unknown，不影响旧finding计数。

索引已接线约束：ComparisonFrameWorkIndex复用现有函数与marker身份语法，原生
公共resolver只提取窄borrowed候选重载，旧Store接口继续委托同一实现。查询原source_call
正长行与按原条件补全的零长候选必须与旧扫描集合等价，重复行、祖先、闭合/半开边界及
歧义均保留。不得复制Store/函数名称或另写postAndWait决策。M03所有当前live源索引及
预构造/排序/临时候选合计固定32MiB，逐来源释放；它是新增来源查询索引成本，与派生
摘要8MiB独立计账，不代表进程总内存上限。超限保留joint未知，不退回无界逐帧全源扫描。

M02原audit_reservation不改语义；M03新增独立measurement_reservation，再由可信宿主
checked合并为U02 prior。全局剥unit新增大明细前，必须保留同一共同cap内有界的原生
pair差异/真实unit摘要和资产引用，供现有报告纯投影消费；不能以保存了不可消费引用
冒充控制台已可用。未证全局人口去重时population=null/not_aggregated，按unit显示已测
人口；缺资产与省略单列。现有reducer先验证完整unit回执、unit去重和source独占，
之后显式传ComparisonPopulationProof::source_disjoint_units_verified才checked累加
固定人口标量；inline/旧回执无证明不聚合，不以第一个unit冒充全局。次数差与单次
CPU差各有状态，CPU不可比不抹掉已测次数差。

实际生产调用：analysis_unit.cpp -> operation_analysis::measure_comparison_population；
comparison_basic借用现有joint责任链与数值查询。FrameDirectoryRow新增原生识别后的
frame_platform(0未知/1AOSP/2OH)，结构64到72字节；此8字节/帧为来源目录成本，
不是摘要512KiB内成本，不以容器OH平台覆盖AOSP帧。新TU已注册builder及源码包。
全局comparison-measurements/1保留真实unit资产、unit_summary及有界
work-measurement-comparison/1；报告经prepare缓存与既有适配器只做查找/投影。
缓存校验器仅在完整资产/摘要/pair/覆盖证明后认可物理路径/SHA及固定预缴delta，
M02为4ΔL字符串/32ΔL派生，M03为8ΔL/32ΔL；完整rawdiff与严格分类器保留，
checkpoint恢复无此豁免。该补丁经R1全量正文驻留、R2分配前容量检查两次独立返工，
最终72个唯一IO场景独立通过后精确合入；只保留当前unit pair、不二次读资产，不把IO
工程检查当作新候选四缓存业务等价。实际新候选集中回归与独立验收仍待完成。

性能工程入口的双侧试验显式使用既有baseline/source_bindings；缺省单侧不变。
paired分支要求metrics为对象列表，target/baseline严格归属，缺失、null或非法side
计unknown_side_metrics，任意未知数非零不能判测量覆盖完整；目标吞吐仍只计目标。
该校验已独立反例复审、精确合入，未修改匹配或根因规则。完整引用试验与容量省略
反例分别保留，省略pair或unit引用的样本仍not_established，不以缩小样本替换原负例。
接线和局部测试不代替新候选真实execute/reduce、保存恢复、完整报告消费及独立
正反例/成本验收；未变更原首根因、既有计数、默认库或服务。

### RP25.P2修订2：原样点研究准入，数值区间比较未准入

独立RG7-RP25-R2仅准入有界原始sched_stat_wait点事实与明确不可比状态；原修订1的revise
及旧快照保留。拟议sched-wait-accounting-sample/1仍为待实施合同，不是已注册API。A10
核对原事件序号、载荷目标任务、原始u64/引用、采集时钟域、缺口与借用生命周期，A01负责
公共头/事件登记及text/SYS生产接口对齐，A00/A01/A02再核缓存内容身份。缺省保留
accounting_span=null、comparison_status=not_comparable、window_wait_ns=null；未知任务代次
不妨碍保存合法原点，但不允许跨代比较。载荷目标不得用行头发射任务替代；非法点不能破坏
既有调度状态连续性。不得timestamp-delay回推、按窗裁剪/分摊或相邻样本差分，不从点数、
delay和或缺事件推断等待人口、零/正常、机制支持/反证或充分检查。完整span/时钟/reset/
覆盖生产者尚缺，扩展比较继续禁用；原Running/Runnable、首根因、顺序及统计不改变。
本次只有研究裁决，局部实施设计/私有探针另行推进，未执行正式原生接线或真实Trace验收。

## 2026-10-18 G00：五条核心主线增量核准

开发合同 `implementation-v2-core/1` 核准 [D00–D18](../agent-tasks/implementation-v2/design-addendum.md)
与[实际生产/消费映射](../agent-tasks/sprint-20261018/g00-design-map.md)。业务目标为丢帧、启动慢、
操作响应慢；五条主线为知识蒸馏、多范围机会/方案、匹配比较、单机效率/内存、控制台助手。
P1/P2/P3/P5/P6 按这些主线落实，P4 暂缓且不作前置。B/T/X/Z/C01/C02/P02 与不活动角色
移出当前派发；下文旧成果、I01–I07 和 RS2 合同保留，不代表恢复这些外围开发。

现有原生 request/1、reduce/1、perfsage-vnext-analysis/1、repair-proposal/1 与 proposal_id 的旧分支、
匹配基数、首根因/统计、预算、缓存和 ABI 不因文档核准改变。新增产物是待实施合同：
analysis-depth-summary/1、cross-frame-opportunities/1、optimization-action-plan/1、
旧 portfolio 下 opportunity_view: optimization-opportunity-view/1（opportunity-grouping/1）、
比较中的 history_comparison_detail、gap-delivery-link/1 和 research-proposal-bundle/1。
正式分析阶段可在冻结范围/预算中有界补证；发布/报告只读保存结果，不能重读 Trace 判因。

响应增量沿现有 kind=trace，以显式 analysis_objective=interaction_latency 和非空、已授权
response_scope_refs 进入。缺省不补写新字段、不改变旧请求冻结身份。引用绑定真实来源、执行和
operation/observation/response scope 修订；禁止名称猜测、末条日志或窗口结束自动作反馈终点。
interaction-latency/1 分别保存触发、结果就绪、业务完成、可见端点及证据；缺终点延迟为 null，
有证明才给下界。R14/A11 原生核验与结果、C12/A13 准入/助手、N02/A02 请求/保存/恢复、
P01/A07 表单/报告；canonical 引用编码/精确签名在 U-RESPONSE 合入前仍是设计。

跨范围候选不依赖已有 proposal，不伪造单帧 finding/diagnosis。候选状态
supported_pattern/needs_evidence/refuted 与旧 finding、调查完整度和方案 readiness 分开。
反证需针对当前机制完整检查；发现其它机制不是反证。多范围建议的真实 subject/ID 映射由
A05 与 A06/A01/A02/A07 对齐 U-OPPORTUNITY，原单帧分支继续复用。candidate/proposed 不扩为
implemented/validated；可实施、已实施与收益验证分别读真实收据，重叠影响/收益不相加。

助手新增 assistant-knowledge-query/1、assistant-knowledge-result/1 的宿主登记资产、固定快照、
有界分页；禁止任意主机路径和全量 candidate_summaries 灌模型。研究、源码核验、实现、开发/独立
验证、批准、激活、当前适用分开。assistant-operation-plan/1 与 assistant-operation-receipt/1
绑定 actor/session/action/参数摘要/目标修订/有效期/request_key。非幂等动作的副作用和幂等收据
须在原业务事务提交，执行前复核确认；jobs/job_intents 仍是任务权威。C13 有限步骤恢复复用业务引用，
不另建分析调度器。共享登录工作区和演进审批权限继续分开。

唯一任务状态、G00-ready、RS2 保护和未决接口见原 ledger。45 项实施与 32 RP/8 RG 均有唯一 owner；
V02–V05 是独立工作者，公共头/注册归 A01，RS2 交还前无编辑权。U-WORK、U-RESPONSE、
U-OPPORTUNITY、U-KNOWLEDGE、U-ASSISTANT、U-RS2 只约束各自未冻结合入点。
成熟子集可先接线，最终完成仍需本任务全部前置；不等待全部研究、无时间门禁。
本修订不宣布上述新 API、计算或持久化已实现；实现时同步精确合同、UML 与行为检查。

## 2026-10-18 A00 首轮 IO 与当前实施优先级

本轮冻结 [sprint-20261018-io/1](../agent-tasks/sprint-20261018/io-freeze.md)，
状态／文件所有权／接口变更见 [唯一台账](../agent-tasks/sprint-20261018/ledger.json)。
这是增量协调，不改变 ABI、事实缓存、取证范围、预算和原首根因／计数，也不宣布目标架构完成。
当前 jobs/job_intents 仍为控制台任务权威；runtime 接管须 A02/A14 明确单一裁决者并验收。
下文按日期保存的 CLI／oracle／在线模型迁移计划属于历史，不授权恢复已退役路径；
当前正式链和只读历史边界见 [实现架构](../architecture-implementation.md)。

A12 的 codrax-business-observations/1 首轮输入合同已冻结，解析／授权／保存由 Python，
候选排序与性能关联计算由 C++，A13 接 HTTP，A07 接只读展示；代码尚未交付，不宣称可调用。
相近时间／同应用／合法引用只构成候选或身份命中，不是性能因果。新关联保留修订血缘。
repair-proposal/1 的 candidate 与 proposed/ready_for_implementation 沿用现有语义，
已实施和收益验证必须另有绑定收据，不能由报告或模型升级状态。portfolio 不进入丢帧分母。
独立开发验证、整库构建、真实业务效果及发布批准分别记录；P5/P6 的离线门禁继续有效。

## 2026-10-17 Buffer代次与归还方案 BR1

BufferDependencyIndex追加独立buffer_release_facts，按已观察Acquire父子点位与首次Release
核对宿主队列／sequence／代次，释放前工作限制在既有依赖贡献范围。旧buffer_backpressure、
根因／首条、半开区间、预算及统计保持；没有增加Python事实或静默回退。
optimization-evidence/1可携带buffer-release-contract/1及change_site；C++将实测调用、
精确资源代次、源码hash和审查方担保的最后CPU使用／Fence覆盖／独立性／错误路径合同
联合准入二级，代码变换原样传递同一release Fence，不要求其已发信号，不声明收益。
未满足保持一级；AOSP裸点位、Attach、共享Buffer等缺乏身份时不晋升。
C ABI与解析事实缓存不变，建议知识版本更新为optimization-knowledge/3-buffer-handoff。
详见[实施与验收](../native-buffer-release-solution.md)。

## 2026-10-17 有证据时的二级优化方案 OA2

sources[].optimization_evidence为可选、冻结的外部事实，非新运行配置；包括来源hash、
线程生命周期／半开有效期、精确组件构建映射、运行输出合同、进程配置快照和启用者
源码文件hash／位置。C++负责与实际诊断见证交叉检查及只读源码完整性验证；Python
只装配，报告只投影。采集方担保设备／业务映射，原生不冒充独立设备认证。
首批只将已存在的捕获／强制GPU同步改法晋升二级，缺失／冲突保留一级，附属源码
不可用不终止核心分析。原根因／预算／统计／事实缓存与C ABI不变。
repair-proposal/1新增可选code_changes、solution_evidence_refs／digest、source_content_verified、
presentation、applicability／evidence_trust；方案版本更新，不改变根因ID。status=proposed、
readiness=ready_for_implementation不代表已实施、效果验证或发布批准；收益仍null。
字段、信任边界和集中验收见[原生优化记录](../native-optimization-advice.md)。

### S01：现有条件与动作投影的精确词汇

`project_optimization_advice(findings, control, sources)`仍消费同一OptimizationEvidence
最终准入，不新增查询、不改变首根因/计数/知识版本、repair-proposal/1或proposal_id。
20配方的条件映射不等于20种二级能力：6种已有适配器，其余14种缺适配器时保持
semantic_evidence_adapter_not_implemented，不能因研究或条件表存在而晋升。

既有preconditions数组增加五个condition值：trace_evidence_binding、
thread_lifetime_and_scope、reviewed_build_mapping、business_completion_contract、
source_content，形状仍condition/status/required。未最终ready时这些行保持unknown，
不从短路检查猜测各项已通过；最终ready仅投影同一验证器结果为
verified_from_bound_external_facts。采集方担保构建/业务映射，源码内容核验不等于
设备部署认证。candidate的source_content_verified显式false，ready为true；
device_source_location_verified与code_change_approved仍false，原三个unresolved_gaps
聚合键保留，不另立准入状态。

有意动作分类修正仅为已ready的capture_disable：实际before/after为
`setprop debug.hwui.capture_skp_enabled true`/`setprop debug.hwui.capture_skp_enabled false`
时kind=configuration；未核验候选及其它代码变换仍code，kind不能反推ready。
proposed/ready_for_implementation不代表已实施/批准/收益验证，
expected_effect.validated=false、estimated_gain_ns=null；上游参考和实际位置分角色。
本节同步已存在原生投影，未新增策略或接口版本；当前r2已独立执行S-A/B/C代表
4场景/6次execute，214项来源/原始收据核对通过；原159项源等价证据复用不重复累加。
该接收只关闭S01条件/投影任务，不代表14种缺适配器已实现、专项全部集成或收益证明；
显式interaction_latency入口仍归R14/C12/N02/P01，不借此宣称已经接通。

## 2026-10-17 Fence 无关联时的时间回退与保存结论

窗口范围规划先保留真实 Fence／Buffer 应用帧关联；没有可分析应用帧时，使用既有三个刷新
周期回看及半开区间匹配。关联范围存在但无可查询帧也必须回退，不仅检查关联内核状态码。
Buffer 后续命中应用帧时，尚未查询的其他时间候选退出，独立生产者保留；来源明确为
fence_reverse／buffer_producer_reverse／fixed_lookback，显式线程窗口保留原约定。
frame_decision 追加 matching_method、time_fallback_used、fallback_reason、matching_note；
时间命中是找帧成功，不是逐 Buffer 送显或 Fence 因果证明，不改变阈值、预算和根因规则。
Python 仅投影上述注记与代表帧已经保存的次要结论、补充结论和未准入证据，不重新分析。
同帧关联参与线程的已支持原生结论通过共用 participant_verdict_causes 投影为补充说明，
不再只留在 thread_evidence 嵌套对象。保留主线程原首条、精确责任区间、原门槛、约束和
原统计；没有真实关联的同期线程不能进入。只借用现有有界子调查，不复制 Trace 或增加预算。
旧证据可能只保存 impact_duration_ms，缺失／非有限时长不得按零补齐或触发报告 KeyError。
报告保持原模板；未准入证据只在原详情显示，不提升为确定根因。整单元 ABI 1／事实缓存不变。
结论归并 ABI 升级为 4，names 后增加借用 titles 数组，由 C++ 唯一的占位标签分类阻止
未知占位项吞掉同机制的确定结论；原具体首根因去重和计量不变。Python 只传标题与身份，
显示层也委托 perfsage_conclusion_placeholder；旧库明确要求重建，不默认回退。

## 2026-10-17 两级研究与原生优化候选 OA1

研究分两级：一级解释原因，二级给出具体解决方案，二级为目的、一级为资料不足退化。
方案候选不是第三级；业务必要性、反例或实际代码位置未确认时仍属一级，不称最终方案。
本轮新增可选 findings[].native_optimization_proposals／native_optimization_audit 和
native_optimization_portfolio，均在C++完成；Python和前端只发布。沿用repair-proposal/1
的设计语义，不改C ABI签名、解析事实缓存或根因ID／首条／统计／预算及恢复约定。
候选引用已准入诊断；阶段、未知、估计／低贡献、模型候选和被排除机制不能通过它晋升。
每条包含模式、具体前后行为、修改目标、逐项条件、反例、验证、风险、回退和上游来源；
当前实际业务条件未适配，research_level=1、target_research_level=2，收益为null。
portfolio只分组引用，不建立跨帧／应用／版本因果、不充当丢帧分母或加总收益。
接口、20种配方和未完成项见 [原生优化记录](../native-optimization-advice.md)。

## 2026-10-17 优化模式的设计语义

复用现有RepairProposal而非新增根因体系：目标→范式→模式→实施策略→代码变换→验证，
以公共根因ID和实际诊断引用为入口，逐项核验适用证据与排除条件。模式编号不参与根因
去重或丢帧统计，建议排序不替换原第一根因。缺失条件形成调查，阶段／提交不升级因果。
单帧到跨版本复用同一模式，身份、人口分母、半开区间并集、预算／取消／恢复及结果
留存边界继续生效。详见 [六层范式](optimization-patterns.md) 和 [逐项映射](optimization-conclusion-mapping.md)。
本次只细化文档；没有新增JSON／C ABI字段、运行时类或修改当前输出，不声称模式自动匹配已实现。

## 2026-10-17 帧根因、阻塞贡献与完整报告绑定

用户明确要求的业务修正：已知 AOSP 帧封套 doFrame／DrawFrame(s)／syncAndDrawFrame
不再以容器剩余 Running 冒充具体高负载根因；调用图、计量及未知 CPU 时间保留。
所有生产输入与 AnalysisSession 使用共用 marker_semantics 分类，既有具体工作优先级不变。
这不是冻结基线重生成，也不通过报告过滤标题隐藏原生决定。

SleepExecution 贡献线程的根因按精确不相交贡献范围由原生共用帧内核取得。
优先复用完全相同线程／范围的既有调查；补查使用原有剩余节点额度、深度、最小贡献及取消。
借用事实必须有真实 native query owner／index，不能造空句柄绕过其他 builder 的契约。
完整的阻塞线程结果传入 sleep_detail 与解释环节；blocking_chain 保存等待片段、线程、
根因与状态。唤醒依赖贡献不等于锁／Buffer 资源持有者，缺身份或预算时明确未知。
各补充生产器归并后由 project_blocking_evidence 一次附加已有依赖结果，不重开调查。
未达原生准入门槛的等待仍保存在 native_frame_explanation_evidence；报告仅将其证据和
未准入原因接到原结论详情，不新增根因、改变状态或放宽门槛。
首条具体根因及原影响不因新增调查被替换，新增解释不得把并行工作累加为新的影响。

报告读取 frame_match 的原生单帧身份、状态、理由与评分，核对 baseline_observation_ids；
兼容原单 ID，冲突报错，不把 cohort 的第一条当配对。普通投影、保存预览资产和线程名解析
共用该绑定，不重新匹配、不放宽阈值、不把评分当准确率。

窗口 analysis_frame_range 来自确实测量的应用帧边界；输入窗口另列为观测区间。
frame_identity 是已观测应用帧号；observed_content_paths 保留独立提交的原生时间片。
显示名可以使用本窗口已选应用帧唯一的记录进程作为限定；明确包名、其他进程、歧义进程
不能借此绕过身份。只有通过 queue／sequence／周期／Binder／批次门禁的 content_paths
才能画相应关联，独立观测无 UI 连线，PresentFence 批次关系不提升为逐 Buffer 及时送显。
原报告 HTML、CSS 与布局不改，仅接回已有字段并投影新增原生证据；解析缓存与公开 C ABI 不变。
文本 ftrace 的线程名以同 TID 的 sched_switch／sched_wakeup comm 为准，行首名称表仅在无调度记录时
回退；两个名称冲突不改线程／进程身份、统计口径或根因，只决定显示名。

## 2026-10-17 共用 Buffer 背压取证

`BufferDependencyIndex` 借用一个不可变 Store，由原生 UnitQueryPort 按 Source 惰性持有；
只接受既有范围查询的生产调用与实测等待，并复用现有预算内 Sleep 图和原始唤醒边。
不新增递归调度、Python 事实、C ABI 参数或 parser/cache 身份。
可选 `native_frame_work_facts.buffer_backpressure` 保存 `buffer-backpressure/1`：
等待并集、完整中转边、同队列释放或仅释放调用观测、子调查结论引用和未知缺口。
只有唯一宿主进程＋完整 uint64 queueId、RequestBuffer 等待和释放内实际唤醒一致时才标记
queue_identity_confirmed；AOSP slot／bare releaseBuffer 不提供这个证明。
预算前沿、缺失、异步、不完整点位、身份冲突与多生命周期不得升级为确定性资源边。
`delay_owner_claim=false`，不能将释放线程工作再加到 RT 等待；呈现仍未知。
补充解释共用 bufferqueue_wait ID、现有贡献门槛与归并；普通帧、Fence、启动共用。
原首条及统计字段不变。源码、字段、建议和验收见 [背压记录](../native-buffer-backpressure.md)。

## 2026-10-17 退役引用与交付文件检查

旧帧行为索引、候选分桶和操作展示采样的 Python 副本不再提供调用接口；实际帧匹配、
操作覆盖和分组继续由原生单元交付。知识演进的 lifecycle 绑定、列所有权及 runtime
端口保留，不因控制台暂无调用而退役。无原生 ABI、事实格式、预算或分析缓存版本变化。

构建入口收敛到 build_native 与 update，早期不完整的 CMake 清单及误入库对象文件退役。
压缩包覆盖升级仍先归档明确清单中的旧文件；对 native 目录仅允许清理该确切 CMake
文件，不允许根据清单删除其他内核源码。分析输出冻结文件保留原字节。

回归增加包内全部模块的真实导入、延迟导入符号、模块属性、未定义全局名及子进程模块
入口检查。可选 cluster SDK 未安装时显式跳过其两个适配模块，不伪造 SDK 通过验收。

## 2026-10-17 启动原生结果沿用原报告模板

startup_native_report 仅作原生保存数据到原 startup_report 模板的数据适配；原三页 HTML、
CSS、导航、时序查看器不另建替代模板，不直接把底层证据对象序列化成用户结论。
startup_calculations.startups[].report_measurements 保存内核计算的可观测纳秒指标；
applications[].report_metrics/report_types 为同业务身份、去重启动样本的原生统计投影，
Python 不重新统计、不回调旧启动求解器。旧保存结果缺统计保持未知，不能按零补基线。
完整启动范围的原主结论及影响量只显示一次，缺少阶段归属时明确整段取证，不按阶段分摊。
无基线 single_dataset 不进入差值完整性检查；实际调度测量或调查缺口继续 PARTIAL。
ABI 与 schema 名称不变，仅追加报告指标字段；既有原始结论、阶段、统计字段不改写。

## 2026-10-17 结论展示与同调用低频证据归并

结论主展示保留标题、证据及其中的影响解释，不另增调度状态与影响／门槛行；保存字段不删除。
保存结果的 grouped functions 不充当调用事实，投影从 native_frame_work_facts.functions
读取已有完整调用并按既有半开责任区间裁剪；旧原始调用输入仍按原约定读取，不重新分析 Trace。
共用 C++ 归并在完整同线程／函数／调用区间证据满足既有包含规则时，将低频调查并入
原 function_load 的补充证据，不替换原结论 ID、标题、顺序或影响计量；独立机制仍保留。
无跨语言签名、ABI 或类关系变化。

## 2026-10-17 AOSP 16 P1 资源与合成证据

在既有共用补充链新增源码点位工作选择，普通帧、Fence、启动共享根因 ID 和贡献准入。
每机制／线程的完整 Running 或 Sleep/D/IO 并集分别计量；原首条与统计责任区间不改变。
`code_guidance`／`code_provenance` 复用保存结果字段，附上游引用、优化方向和验证条件，
不等于设备源码映射。`flush commands`、cache store、readback 等不推断 GPU 执行或成功。

原生 FrameTimeline 可选 gpu_composition/is_buffer 只有明确整数 0/1 才保留，缺列／损坏为 null。
presentation_validation 的 layer 增加 composition_observation：区分 client 标志、显示帧 GPU
标志、Buffer/Bufferless 和上游 jank 分类；物理显示、目标可见性和每应用贡献仍可未知。
不把 flags 当根因时长，不改变正常分类或丢帧检测。数据库解析身份增加
frame_timeline_fields=composition/1；文本/SYS 身份和紧凑事实格式不变。
详见 [源码、接线与边界](aosp16-p1-mechanisms.md)。

## 2026-10-17 当前入口与退役边界

产品入口只保留 Codrax 控制台，独立分析 CLI、旧 Provider V2 主控和已被原生单元替代的 Python 求解器退役，不再要求新实现兼容这些调用接口。当前控制台的数据接入、任务调度、原生执行、取消、恢复、历史与报告契约继续有效；保存数据的必要读端与旧求解器区分。

最新架构的运行编排和 P5/P6 源码研究、提案核验、机制包、独立验收、审批与发布能力保留。未接入控制台不单独构成删除这些能力的理由，也不因此宣称阶段完成。研究原件统一存于 `docs/research/luna/`，运行时知识仍使用原有审核、版本与摘要门禁。

配置候选策略和呈现信号映射由 `vnext/function_candidate_policy.py`、`fence_input_policy.py` 校验；它们不解析 Trace、不作根因判断。Python 不恢复已删除的分析模块来完成输入校验。

压缩包覆盖更新通过明确的 `retired-source.json` 清单归档旧代码；只处理代码路径，保留配置、原始数据、结果、恢复状态及最新架构模块。冻结分析输出不因清理重建。

## 2026-10-17 AOSP 16 P0 共用点位与补充范围

native/aosp_markers.h 提供借用名称视图和阶段分类，帧 ID 复用 analysis_dependencies 的既有解析；不修改原始事实、
检测器身份或数量。组件新标签以完整调度覆盖的 Running 并集计量，缺证据不以墙钟补足；
Compose animation 不归为重组，嵌套 measure/layout 不累计为多次 traversal；
重复 traversal 必须落在同一个唯一可确认的应用帧中，不能跨普通帧累计。
原旧标签仍按显式对照边界保留；新行为由原生生产调用链验证，不用 Python 决策或回退。

RenderThreadAssociation 增加 C++ 内部 task_start_ns/task_end_ns，原 start/end 继续表示
原责任区间交集。共用调查只对唯一同进程、同帧号且与应用帧重叠的完整任务追加尾部证据；
多窗口／多任务歧义不按最近时间强配。主线程前工作只补到已完成前帧结束，无前帧不外推。
启动不向启动边界之前补帧前工作。补充查询使用同 ScopeQueryPort、控制与预算，不返回 Python。

可选 aosp_frame_context_components 和 aosp_frame_context_gaps 保留角色、独立范围与查询缺口。
native_frame_work_facts 的关联函数携 evidence_scope/context_start_ns/context_end_ns，
仅补充选择器按显式范围读取；原主线程/RT 责任分配、首条根因、调度统计和检测计数不延长。
上下文子调查仍复用同根因内核，同 root ID 合并证据，不能把主线程等待和 RT 工作相加。
普通帧、Fence 与 startup 的已调查 finding 共用保存的 native_frame_explanations；原首条不替换。
Fence／启动在 population 复制窗口详情前调用同一生产器；原始范围没有 metric_kind 时，
共用准入按明确的 fence_*／startup 调查目的识别，平台读取原始窗口／启动观测的显式字段，
不为补充结论回填或修改原统计身份。启动报告仅展示已保存结论，
不在 Python 重识别、取证或计算贡献。补充查询从原查询的 source_calls 定位，不逐帧重扫全 Trace；
上下文子结论须满足父分析范围门限，未达到门限的证据仍留在组件详情中。
未经调查或预算不足仍保留未知，不把没有点位视为正常。新原生源码摘要隔离分析结果身份，
不改变原始事实缓存格式，不新增 C ABI 或配置项。

## 2026-10-17 内容提交的范围补充结论

移除报告独立“内容更新通路”区域，C++ ContentPathIndex 在既有索引上统计并发布
可选 `content_submission_summaries`，普通 finding 与 result、Fence frame_decision 共用
`content-submission-summary/1` 行。Python 只在 analysis_results 末尾投影这些行，
不从原始 paths 重算、不重判根因、不覆写首结论；未带新字段的旧结果须重跑才能得到汇总。

行含 root_cause_id=content_submission_observed、root_cause、evidence、thread_id、
process_id、path、start_ns/end_ns、submitted_frame_count、fence_linked_frame_count。
范围是本次分析的半开区间；提交时刻为 producer.start_ns，同源同进程／线程／通路
按 producer 的 thread_id/start_ns/end_ns 去重，正反向别名不重复计数；同一回调内多次
QueueBuffer 分别计数，不能以回调数代替帧数。标题无次数，数量只在详情；按提交调用计数
不等于物理显示帧数、原始 jank_frames 或已确认影响量。

此为用户要求的补充分析结论，supplementary=true、causal_claim=false，不加入原故障
影响统计。仅关联 PresentFence 合成批次仍保持 presentation_claim=false、
visual_jank_disposition=unresolved；不能追加“未丢帧”。当前 guest queue／seq／批次
缺逐 Buffer 及时呈现端点及完整目标覆盖适配，不能声称已支持该正向正常判断。
后续只有同一目标／范围的完整及时呈现验证才能追加用户要求的“，未丢帧”，不能仅凭
wait 返回、同批次 Fence 或一次送显替代。C ABI 不变，原生实现摘要隔离新旧分析缓存。

## 2026-10-17 图层与 FrameTimeline 呈现证据

SQLite 数据库入口原生识别标准 Perfetto 导出表，连接内 TEMP VIEW 适配已有事实构建，不写源库。
紧凑 frame_timeline 持久化行保留 expected／actual、upid／PID、token、图层和端点；
FramePresentationIndex 借用这些事实，为已有帧身份附可选 presentation_validation。
预算、取消、缓存身份与半开范围保持；坏的可选表显式诊断，不使 CPU／调用栈事实失效。

presentation_claim 仅对确切显示侧记录成立，正常／未知／丢弃分别保留；不把应用结束或 Fence wait
返回当物理呈现，不将 Expected end 当物理显示 deadline。上游分类不替代共同机制根因或原始指标。
ContentPathIndex 另外保存成功 Acquire 的具体 node 与同周期节点工作，不证明其新 Buffer 可见。
普通 OH 命令事务缺 node payload Trace 时保留未决，所需点位、格式边界与验收见
[实现说明](../native-layer-presentation.md)。不新增 C ABI，不新增 Python 解析／根因判断。

## 2026-10-17 共用 RS 事务选择契约

`transaction_identity.h::rs_transaction_selection` 原子解析 ProcessCommand[Uni] 的 selected、
deferred、index_skip 三类身份，复用 uint64 元组范围验证和 HiTrace 名称视图。
Fence、普通帧与原生补充证据共用它；cache／索引跳转不作为普通确定消费边。
选中并不证明已执行或已呈现；缺字段、坏尾、重复或代次冲突保留未知／歧义。

普通 OH 帧新增可选 `scope.transaction_associations`，保留同帧所有提交、各自选择状态和
来源引用，原首个 transaction_flag／端点对应不串接到后来事务。索引保持精确 unsigned 整数，
范围为半开区间；同索引后续提交界定新代次，取消在原生扫描与查询中继续检查。
原 C ABI 布局不变，兼容元组导出遇 ProcessCommand 也委托共同选择语义，不在 Python 决策。
详见 [字段、源码与验收](../native-guest-rs-link-audit.md)。

## 2026-10-17 NativeWindow 与 EGL 提交入口

ContentPathIndex 继续复用既有接口与根因决策，Fence 不再排除 harmony／openharmony。
对实际 NativeWindowFlushBuffer 调用，以同步 Binder service、同 queue／seq 本次 Flush、
消费周期及合成批次反查客户端，path=oh_native_window，submission_witness=consumer_acquired。
只有提交区间就只调查该区间，不补造 UIVsyncTask、doFrame、RenderThread 或应用帧前工作。
NativeWindow 调用可提前失败，故仅调用存在不会进入 radar 的独立提交观测。

AOSP／guest 增加 path=native_egl：非主线程 queueBuffer 实际嵌套于完整 eglSwapBuffers
或 eglSwapBuffersWithDamageKHR，且不被已识别 DrawFrames 归为普通 HWUI。
这里是 EGL 交换中的提交观测，不认定属于 GLSurfaceView、视频、相机或已完成显示；
其前方 onDrawFrame 不因相邻就纳入该任务。原始第一条根因与检测统计不变。

以上新增路径均保留 presentation_claim=false、目标验证 unresolved，不放宽供给／正常呈现门禁。
识别使用既有 hitrace_name 语义视图，保留原始名称与 source_line；合法链头与级别尾缀不丢字段，
损坏／歧义封套及 custom 参数不产生新的函数身份。借用事实与索引代次、取消和半开范围不变。
没有 ABI 参数、Python 中间事实或根因 ID 变化，结果仅新增路径枚举和可选提交见证字段。

## 2026-10-17 内容生产通路关联（局部实现）

`native/unit_content_paths.h` 的 `ContentPathIndex` 借用一个 source 的不可变 Store，
保存函数引用和紧凑 Binder service／queue／seq／cycle 索引。`reverse_fence` 返回真实生产任务，
有确切 DrawFrames／doFrame 身份时携带主线程链接，否则不创建虚构应用帧。
可选 `Value* diagnostics` 输出 `guest-rs-link-audit/1`，由 ScopePlanner 保存在
`window_calculations[].frame_decision.content_link_diagnostics`；只包含断点与候选失败计数，
不是根因或未提交证明。完整同步 Binder 服务链不再按固定中转跳数截断，仍检查循环与取消。
消费见证可来自同一 AcquireBuffer queueId 调用内部的成功序号；与 RS debug 去重，
同调用序号冲突保持未知。DoFlushBuffer 的 seq 作为替代入口，与外层 Flush 合并代次。
CommitLayers 按语义识别；无 ProcessComposerFrame 时仅接受精确 Fence 身份嵌套于唯一
CommitLayers 调用的替代上下文，不按线程名或时间最近匹配，不提升为呈现证明。
多路径关联边界及真实样例限制见 [关联审查](../native-guest-rs-link-audit.md)。
Fence 和 radar 共用这个关联器，实际根因仍由已有 `investigate_scopes` 决策；不新增 Python 调度。

新增可选结果 `content_paths`、`content_path_validation`，schema 为 content-path-validation/1。
`classification_id=target_content_presented` 是共用候选分类身份，**不是支持正常结论的充分条件**。
当前仅 Queue／BLAST／批次关联时 status 为 independent_submission_observed，
visual_jank_disposition 为 unresolved、presentation_claim 为 false；没有写入根因 hypotheses，
没有清除原始雷达 count、首条根因或计入正常统计。报告展示真实线程与提交方式及未验证边界。
仅未送显缺省判断的适用条件有意收窄：发现独立内容提交而目标尚未确定时，
不能从 UI 候选帧无提交外推整个应用未送显；长帧根因保持。

用户进一步确认的供给准入由 `application_supply_missing(TargetSupplyEvidence)` 共用判定：
目标明确、确有更新需求、全部生产者覆盖完整、实际截止时刻位于完整半开观测范围内，
且截止前目标提交数确证为零；未知数使用 -1，不能当零。已经提交的内容进入下游调查。
现有 UI 帧目录不能提供上述完整见证，故旧“应用未送显／前序帧未送显／应用未绘制”推断
暂保留为 candidate_submission_classification／candidate_submission_sequence／candidate_draw_sequence 观测，
不升级为目标供给根因。native_window_conclusion 由 C++ 输出，兼容报告仅投影，不能再用空 swap 列表重判。
正向供给断言所需的完整事实适配仍待补齐，不增加客户端信任布尔值或必填参数。

当前没有完整操作目标集合、可见性与逐内容及时呈现事实适配器，故**非视觉卡顿的正向分类仍未完成**，
不能宣称第 7 节全部实现。后续须接通真实原生证据并增加正向／失败／未知的生产 ABI 验收，
不能通过传入信任布尔值或 LLM 结论补造呈现事实。源事实格式不变；原生库摘要进入现有实现身份，
使新的分析结果与旧产物区分，历史原始指标不重算。

```mermaid
classDiagram
    ScopePlanner --> ContentPathIndex : bounded source associations
    ContentPathIndex --> Store : borrowed immutable facts
    ScopePlanner --> ScopeDescriptor : real producer work
    ScopeDescriptor --> DependencyInvestigator : common root rules
    ContentPathIndex --> ContentPathValidation : submission evidence / unresolved presentation
```

## 2026-10-16 公开执行链与 HiTrace 名称视图

丢帧／启动按 [源码与点位链路](public-execution-source-map.md) 从发射器、调用路径、
条件分支核对，不以名称直译替代语义；activityStart 在已核对 AOSP 中来自
LaunchActivityItem，不能当纯 onStart；ScheduleLaunchApplication 也不是实际初始化结束。
这些审查结论不自动改变现有首条根因或统计定义，完整责任链及优化建议准入仍待实现。

`native/hitrace_name.h` 为无分配的借用 string_view，只供已审核公共机制和 FFRT
识别使用，不改 Store／原始名称／引用／父子／线程／时钟／持久格式。依据 HiTrace
固定提交的 FmtSyncBeginRecord 和 ParseTagBits，识别 H:、可选三段小写十六进制
uint64 的 `[chain,span,parent]#`、D/I/C/M 输出级别与两／四位十进制标签，可跟 custom
参数。损坏链头不降级成无身份合法名称，未知尾格式不被擅自删掉；多个合法尾界歧义时
不选择其一截断任务名称。元数据 ID 不产生
新的依赖边；异步／缺端点／未知调度等原有门禁保持。原始字段为 C 与输出级别 C
分别判断，不混成同步函数。异步端点原始 cookie/custom 参数适配不在本次变更范围。

兼容 Source 入口的旧 Python startswith 预筛已移入原生批量
`perfsage_public_lifecycle_function_mask(names,count,uint8_selected)`：每个唯一名称一个
0/1 传输候选标记，不是任务身份或已支持机制；原有异常候选仍进入原时间／完整性
校验，不因预筛收紧跳过旧输入验证。count=0 为无操作；非零时输入／输出及每个名称
指针必须非空，全部检查后才写输出；NUL 名称在跨语言前拒绝。缺符号明确报重建，
不走 Python 语法回退。Python 只装配唯一名称和传输已选行，主生产入口仍在 C++。
新增函数是 lifecycle ABI 1 的增补，既有结构、创建／查询签名和公共机制 ABI 2
编码不变。FactIndex 权威类图同步这一窄接口，不增加服务容器。

知识表版本为 public-mechanisms/9-hitrace-envelope，
原生摘要绑定升级，旧库与新表拒绝混用。新支持的合法封套是有意能力变化，裸格式
旧输出、预算及统计保持；Python 不新增匹配或因果规则。头文件随现有原生源码包发布。

## 2026-10-16 Trace Streamer 对照性能优化

SYS 的已注册事件仍解码完整字段；仅 marker 和登记 `text_body_payload` 的消费者
另构造 body。非 marker 的原 decoded-body 字节预算按去重后字段计算，保留最后值、
事件顺序、质量缺口与取消，不通过缩小事实范围提高速度。

函数收尾在原 staging 数组内完成稳定先序重排与 parent 重映射；同刻根节点、异步
闭合次序及未闭合父节点下的子树处理保持原实现。marker PID 候选只需要区分唯一
与歧义，最多保留两个不同值，显式头部 PID 身份仍优先。

generation 2/3/4 的事实读取先确定 payload 边界，再逐次扣减剩余字节；长度校验不再
反复 seek 到文件尾。完整性校验、UTF-8、结构和父环校验以及取消保持，写入格式和
缓存身份不变。全量保存事实字节对照用于验证内部重排没有改变事实。

竞争 Running 汇总复用查询 generation 已验证的有序、不重叠调度轴，按每个精确
半开 scope 二分定位。雷达/jank 正则先做必要前缀筛选，保留原完整正则、平台、
阈值和范围决策。上述调整没有改变跨语言 ABI 或增加查询策略。

SourceQueryGeneration 的 packed state 列仅用于构造注册调用；state_source_update
已把输入转换到自有 StateAxes，注册完成后释放 handoff 列。后续 thread/query/
Running 索引继续借用 StateSource 的自有轴，保持原生命周期，不保留另一份全量列。

## 2026-10-16 原生替换的逐帧／片段／恢复契约补齐

逐帧匹配在C++读取共用紧凑帧目录、操作资格与冻结的marker历史counts/batches，
生成真实baseline_frame_reference查询；控制器测量后补齐差异，再交共用调查规则。
正常基线count=0，异常基线count=1，均保持baseline/jank_reference，不进入目标确认影响。
主渲染责任区间比较复用查询证据，不通过操作cohort伪装逐帧配对。

Python只负责SQLite历史快照、按原批次持久化和恢复输入验证，不实现相似度或根因。
全局无标注MAD规划不可独立按用例取阈值后相加。fragment_inventory仅分批收集紧凑候选，
同一JSON ABI的native-fragment-plan-request/1读取已校验收据，以有界磁盘排序计算全局
阈值和代表样本；完整分析复用原生事实资产，只装配计划选中的片段。计划绑定source
identities、候选key及duration；reduce按global_plan_identity只盘点一次，不重复累加。
4000份真实规模仍需单独验收，不以合成通过声称已达规模目标。
浅层观测保持shallow查询与原selection_hint；分组保留selected未知/basic发现，
分组与formal validation分开，不将未知改为正常或已排除。

公开续查协议仅投影原生收据；源快照和公开token须在调度前与不可变检查点一致。
原生指纹覆盖预算、visited、frontier和query identity，取消与代际提交保持原恢复事务。
SYS facts/metadata C ABI返回码3表示解析预算耗尽，非零既有调用者仍拒绝；布局不变。
显式启动窗口从输入start到end，activation另存。鸿蒙匹配目录优先WM ReceiveVsync，
没有时才使用OnVsyncEvent；检测阈值不得因目录适配偷偷改变。
execute收据scope_views是原始测量行，reduce公开scope_views是旧维度聚合；
公开native_scope_measurements保留原始行，两者不能相互替代。
完整一致性审计计数全部业务差异，仅忽略elapsed_ms/stage_metrics；样例可截断但总数不截断。
验收未通过前保留显式Python oracle，禁止默认静默回退。


## 2026-10-16 外部直接迭代与 ART 阶段证据

链路优先级以 [外部优化闭环](external-optimization-loop.md) 为准：先研究丢帧与启动
端到端代码路径，再建立单次观测到跨帧／操作／用例／应用／版本的关联、影响及优化
条件。阶段解释不能替代已支持因果、可执行方案或已验证收益。RepairProposal 的多
范围身份、前后行为、源码位置角色、适用／反例、风险、验证及回退均为目标契约，
尚未完整接入生产；不会因本轮文档定义而改变已有 JSON／ABI。

外部研究由 Codex 直接读取固定提交的公开源码并修改共享 C++，无需内部研究脚本或
任务包交接。源码依据、反例、实际接线、集中验证与未覆盖项见
`../external-knowledge-iterations.md`。开发验证不是独立质量批准，不自动激活发布。

public mechanisms ABI 2 保留原有 0..6 代码与顺序，追加 7=jit_compile、
8=art_app_image_update_cpu。PublicFunction 布局和调用参数不变，注册表为
public-mechanisms/8-art-execution，规范化摘要随原生库绑定；旧库配新表须明确拒绝。
原生 EvidencePacket 共用该判定，不在 Python 复制匹配规则。原始首条根因、预算、
取消和状态统计不变，新增结果仅作补充；根因 ID 复用既有 jit_compile。

JIT 需要完整 `JIT compiling <method> (kind=<kind>) from <dex>` 点位；应用镜像更新
只接受 `AppImage:Updating`。均允许既有 H: 前缀，要求被分析线程的完整同步调用，
计量调用、分析范围与 Running 的半开交集并集。未知调度、其他线程、异步或不完整
点位不成为已支持结论。只证明阶段 CPU 执行，不证明纯编译、镜像读盘、成功返回、
跨线程抢占或版本劣化；没有设备组件映射时仍明确为上游参考。

## 2026-10-16 保存的补充判定到报告

帧报告直接投影原生 hypotheses 中已支持的后续/补充判定，保留判定 ID、机制、线程、
实测影响和点位；不从 validation_hypotheses 的绝对支持另推版本劣化因果。
只追加缺少的显示项，不修改主结论、已有槽位和概览统计；未知、未检查、证据不足、
不适用、反证及模型候选不提升为确定性补充根因。既有结论身份契约负责显示去重。
新增报告字段 native_decision_id 只引用已有判定，不改原生 ABI、类关系或分析缓存版本。
细节与保存报告兼容见 ../archive/2026-10/native-supplementary-report-20261016.md。

## 2026-10-16 目录操作目录与多 Trace 匹配

准备阶段的 `prepared_metadata.operation_execution_coverage` 仅盘点辅助目录中各
数据组／用例／执行是否有适用操作列表，重复 Trace 不增加执行数。部分执行缺操作时
通过既有 warnings 输出 `operation_execution_coverage_incomplete`；缺用例执行身份
保持 unknown。摘要的 `frame_alignment=not_checked` 明确不代表时钟或帧归属已验证。
缓存元数据复用时同样刷新这一输入告警，不重跑工具、不阻止合法帧级分析。

版本接入在计算 plan_identity 前冻结 `acquisition_group={dataset_id,selection_id}`；
`acquisition_ref` 保持既有不透明下载定位串。C++ 以冻结组、规范用例和执行 id 盘点
物理执行，同组多份 Trace 仍各自计帧，不能用每 Trace 独立 planned 路径增加执行数；
不同 A/B 组同名执行分别保留。无可信组时按已知执行目录，仍缺身份则保守按 source
隔离，不凭相同函数、时间或执行 id 合并。

Python 输入编排复用 case_identity.from_source，为不透明下载路径补齐既有目录业务身份；
不在 Python 新增帧时间匹配。C++ 操作目录限定 side、data_directory、case、execution，
显式 source_id 只能绑定该来源且不能绕过上述约束。目录级记录可绑定同一执行内多份
Trace，分别用各来源 clock_alignment 将 Unix us 变为 Trace ns；不是任选一份来源。
缺时钟、跨操作边界、同边界冲突保持未匹配。完整包含和半开区间不变，最短操作优先，
等时长优先较晚开始；同起止但不同操作仍歧义，重复记录去重。

全量帧盘点、问题帧展示、重点操作及目标/基线范围对比共用原生已计算的帧→操作绑定。
matching_baseline_scopes 的私有接口可接收紧凑 scope→operation key 列，不复制 Trace 或
再次实现时间匹配；显式指标配对优先级不变，不因此将跨采集帧宣称为物理配对。
后续调查复用已计算的 ComparisonPlan，不从未绑定操作的原 scope 再判一次基线。
已知测试用例即使操作未匹配也保留，不能一起抹为未知；不推断缺失操作名称。

原生 operation_frame_observations.alignment 增补 catalog_records、bound_records、
eligible_records、clock_status/origin、offset_ns、uncertainty_ns 和 reasons，Python 仅按
source 输出 operation_alignment_execution 日志。scope_catalog succeeded 仅证明目录取得，
不证明帧已归属。接口为增补字段，不更改缓存版本；UML 权威源及 04-kernel 图同步。

## 2026-10-16 非指标范围的观测身份

原生单元在 plan_scopes 后、任何查询与依赖调查之前统一绑定 observation_id。
已有指标的身份算法不变；非指标范围保留显式 observation_id/id，无显式身份时以
source_id、purpose、实际线程和半开范围、帧身份及输入窗口的行号/身份/时间边界
生成确定性身份。同一窗口内不同帧、同一帧所属不同窗口和不同来源分别隔离；
不使用 scope ordinal、随机值、应用名称或补零值。重复运行与事实恢复重新得到同一身份。
Fence 主路径/兜底关联均经过同一绑定步骤，Excel 与结构化窗口共用，Python 不补造身份。
缺少真实来源快照的校验保持严格，不因此将未知改为正常或将关联失败改为充分证据。
不改变 ABI 字段形状、指标身份、找帧范围、根因优先级或分析缓存版本。

## 2026-10-16 原生普通帧与离线报告契约补齐

版本计划在下载前可无 sha256；依赖查询绑定下载后 input asset 的实际快照校验值及
冻结的 source_id/side/plan_identity/acquisition_identity，另存 dependency_source_snapshot。
不回写计划 sha256，不把计划 ID 当作内容摘要；恢复事实使用保存的 input 身份重新绑定。
依赖调查仍校验非空身份、64 位摘要、观测、线程及精确范围，缺真实快照不得降级为正常。

源的应用平台选择按 `frame_platform_by_side`、`frame_platform`、源声明的顺序确定，
与 SYS/导出格式分开。普通帧目录及雷达指标使用相同选择；guest 只准入 AOSP
应用帧，不能因为同份 Trace 含鸿蒙雷达事件就混入鸿蒙指标。双侧选择分别生效。

RenderThread 关联复用同进程、精确帧 ID、唯一完整回调契约，不要求名称一定未缩写。
内部 RenderThreadAssociation 补充匹配的半开范围 start_ns/end_ns，不改变公共 ABI。
完整 postAndWait 使用责任区间替换主线程等待；没有完整交接时保留旧版精确关联的
渲染回调取证（cumulative_thread_time），不擅自减去主线程时间。未知调度保留未知，
不能把成功关联当作充分检查。展示保留原主线程调度，按线程展示归属后的调查事实。
原始第一条根因顺序不变，渲染机制作为追加证据，不能覆盖主结论。

原生有界预览输出 native-frame-preview-facts/1 的纳秒状态/调用、父子 ID 和实际
sched_wakeup 关系；预览限制与截断标记不改变完整分析事实。事件来源为既有
scope 查询和 Store，不经 Python 重解析。Python 报告投影负责 schema_version=1.0
的相对毫秒、tracks/kind/events、标题、显示标签及发布，不承担匹配或根因计算。原因未知
仍可展示已观测缩略图，不生成根因标记。补充机制决策也必须携带 reason，结果校验
继续严格拒绝缺字段，不在 Python 猜测补写。

## 2026-10-19 启动桌面响应与结论缩略图

启动报告的原生候选若全部为 insufficient，不得静默丢弃整页分析说明。报告只投影已存
status、reason、impact_duration_ns、impact_threshold_ns 和 decision_audit.gaps，
显示“根因尚未确认”和最多五条已测调查候选；顺序保持原生首因及候选优先级，重复首因
仅显示一次。未量化字段不填零，不把候选计为已确认根因或加入其时长统计，也不为候选
伪造证据图标记。缺少分析记录与有记录但准入不足分别保留，不调整内核阈值或统计。

报告展示补充：启动投影优先保留顶层 `desktop_association`，仅在字段不存在时原样
投影 `observation` 内已保存的桌面关联及线程／进程身份。概览与逐次详情明确显示关联
状态；缺字段显示“记录未提供”，不得改写成“未关联”。`explicit_bundle` 与
`explicit_package` 均按明确标识显示，候选冲突与目标 bundle 缺失分别说明。
点击已关联但无响应端点的记录明确显示“响应终点未观测”。这属于报告投影，
不新增匹配、事实查询、时长推断或原生接口，不改变原始首因及统计。

卓易通自动启动和启动窗口共用桌面点击关联。完整 `bundleName` 优先，应用侧线程名
恰为 15 字节时可匹配更长包名的末 15 字节，保留同源时间约束和双向唯一性。
自动启动与窗口均保存 `desktop_clicks_observed` 和 `candidate_clicks`。
报告投影使用冻结的任务平台生成卓易通标题，关联状态单独显示。

范围规划在已唯一关联点击的原生调用链中生成 `response_ns`、`response_evidence`
和可选 `response_endpoint`。鸿蒙只接纳点击所在 TID 上抬手后首个桌面 ReceiveVsync 的子树事务、唯一
有效 RS 消费、同进程同 VSync Render／Commit 和精确 Fence 等待结束；缓存、跳过、
重复代次和缺链不补值。Android 桌面通过明确包名的 QueuedBuffer 或完整主线程包名
确认唯一进程，使用同进程完整 swapBuffers 结束作为
`desktop_owned_swapBuffers_fallback`，明确 `presentation_claim=false`。输入分发进程
不能替代桌面归属，提交计数不充当响应终点。范围保持点击至既有应用首帧边界。
统计仍由 C++ 计算，Python 仅投影已存端点与证据，不改变首因和完整取证范围。

缩略图是结论证据投影：原生预览不额外枚举同期主／渲染线程间的全部唤醒。
启动投影复用共用根因证据标记；阶段概览和局部图均只绘制显式
`evidence_relations`，流水线另沿既有 `selection_relations`。仅有同一端点、线程连通或
阶段时间重叠不构成连线准入；完整分析图和事实保留，缺证据不扩展上下文凑图。

## 2026-10-16 调查阶段中断事实生命周期

中断事实由既有 EvidencePacket 测量并提供有序统计。调查阶段不得通过临时
Value 返回的数组引用再次遍历；已删除无消费者的重复扫描，避免 C++17 悬空引用。
类型错误仍明确失败，不补空证据或默认正常；ABI、事实格式和根因口径保持不变。
原生回归及 sanitizer 前后对照见 [修复记录](../native-investigation-interrupt-lifetime.md)。

## 2026-10-16 原生索引/变体异常定位

整单元标准异常保留原有失败返回码与原始原因，错误文字追加实际执行阶段
`native unit stage=<stage>`；取消和内存异常按原有专用路径返回，不包装成参数拒绝。
Value 类型访问不符和容器索引越界另有明确类型提示。阶段覆盖来源读取、范围选择、
索引注册、测量、匹配、根因调查、补充调查、群体验证和结果投影；不把错误转换成正常
结论或默认空证据。Python 继续只转发原生异常，不参与恢复或重算。

## 2026-10-16 Binder 工作类型注册一致性

`perfsage_trace_thread_register` 和 `perfsage_trace_thread_from_source` 的函数第 6 列
（从零计数）`work` 与九列查询包第 7 列、现有 function measurement 内核保持一致：
0 为非调用栈标记、1 为普通执行、2 为 Binder 传输包装层。注册和查询不得将 2 拒绝或
改写为 1；包装层保留 inclusive 测量，由现有内核排除其 exclusive 工作归因，实际子函数
继续正常计量。负值和大于 2 的 work 仍返回参数错误 2，marker_complete 仍只接受 0/1。
本次修复对齐既有调用方和计算契约，不新增 ABI、配置、事实格式或根因规则。
原生回归为 `tests/native_trace_work_registration.cpp`，覆盖独立/共享状态注册、查询包
保真、非法值拒绝及 `make_scope_queries` 到函数测量的实际路径。

## 2026-10-16 SYS 事件载荷白名单

`native/event_decode_registry.h` 是原始事件载荷需求的唯一登记位置。新事件消费者须
在此登记其主分析/官方导出补充需求，同时增加事实与行为对照；构建包必须包含该头。
现有present_fence适配器声明的事件仍按既有受控组合点加入，不开放任意代码执行。

非白名单记录不创建字段map/字符串body，但仍验证记录边界、common_pid、字段几何
及原decoded-body字节预算，保留事件计数、源行号、每CPU顺序、线程生命周期、名字
和首末事件时间。不得用过滤改变操作对齐、抹掉损坏记录或制造调度连续性。所有现有
事实族仍完整读取；filemap当前有实际IO文件消费者，继续保留。原始C/S/F载荷用于
计数与关联，不因此成为根因叶子。

`Store.decode_statistics`及`perfsage_facts_decode_statistics`仅为本次构建诊断；
schema为`analysis-event-payloads/1`，报告scanned/payload/header-only尝试数。
它们不进入事实文件、不改变generation/缓存版本或事实投影；恢复读取返回
`status=not_recorded`，不能声称测得零次。整单元在source diagnostics携带此收据，
Python只记录一次汇总日志，不读取事件来重算统计。

续查的公开token和frontier须来自真实native-dependency收据。remaining_nodes是剩余
预算，不是待续查节点数；不得混用。图仍保留在sleep_investigation，公开frontier
仅列实际待办并引用图来源，避免复制整套图事实。

续查请求的`unit_identity`仍是本次检查点身份，新增可选`analysis_unit_identity`
绑定原始计算单元；缺省等于unit_identity。它进入请求缓存身份、原生依赖的分析
指纹和持久收据，续查各代保持不变，不能把新检查点ID当成原分析身份。发布和恢复
须校验该字段；旧收据缺省仍按原unit_identity读取。各代检查点分别保存，不覆盖
旧判断，取消恢复使用同一授权增量，不放宽源快照或预算检查。

函数存在两种六列布局，不能混用：决策load为calls/exclusive Running/exclusive
Wall/inclusive Running/inclusive Wall/leaf calls；ScopeEvidence中的预测量为
calls/inclusive Wall/inclusive Running/exclusive Running/exclusive Wall/eligible calls。
紧凑函数摘要延续后者的inclusive running_ns/wall_ns，并明确exclusive/inclusive
别名。measurement_complete来自逐调用的实际覆盖，不能用eligible calls是否非零
代替。新增回归须含嵌套调用与IO等待，核对四种时长及覆盖。

## 2026-10-16 一致性收敛补充

输入准备负责ZIP/HTML/gzip的受限解包，解包内容写入任务自有`extracted-traces`，
不使用归档成员路径作为落盘路径。解包载荷摘要、容器类型和成员名进入已有
`conversion`身份；C++只读取载荷建事实，公开来源仍保留原容器格式与证据行号说明。
完成任务按既有结果保留流程清理载荷，未完成任务保留恢复数据。

公开的`impact_attribution.primary_assignment`及pattern对应字段恢复既有
observation ID到hypothesis/pattern ID的对象契约；原生内部归并仍可使用紧凑行。
重复身份若指向不同归属须拒绝，不能静默覆盖或重新计算归属。

## 2026-10-16 事实内存与官方行身份修正

事实收尾不复制整张 Binder 事件表；配对使用只读引用排列，保留公开事件的稳定顺序、
同刻发送优先的配对顺序、事务复用与歧义语义。线程函数转移完成即释放该线程的临时
行存储，不能删减中断、filemap、空闲或 Binder 等事实来降低内存。序列化格式与缓存
版本不变，以完整事实文件字节对照验证本次内存修改没有改变事实。

官方 SQLite 的 `source_ref_kind=sqlite_row_id` 允许行 ID 0；文本/SYS 的源事件行号
仍须为正。负行 ID 拒绝，不能统一加一破坏官方证据引用；恢复落盘验证遵循同一身份
语义。此修正允许此前被误拒绝的官方导出进入分析，不等于该来源已获完整因果覆盖。

## 2026-10-16 端到端缺陷修正契约

整单元接收完整配置，原生来源读取 `budgets.max_events_per_trace` 和
`budgets.max_trace_bytes`，不得用窄解析接口默认值覆盖。直接解析客户端的
`max_events/max_bytes` 只作为未给出对应运行预算时的兼容输入；恢复事实使用同一
事件预算解析结果校验身份。非法预算明确拒绝，不提升上限规避失败。

调度状态的完整检查收据与被选中的解释分开：`selected_for_explanation=false`
的检查可验证已有机制，但不能单独创建新的业务结论或已确认影响。
函数六列的顺序保持 calls、exclusive_running、exclusive_wall、inclusive_running、
inclusive_wall、既有末列；JSON 字段按含义投影。

操作记录按来源、目标/基线、业务操作与区间去重；相同用例/执行 ID 的多份数据不能
互相覆盖。显式未知 source_id 不退化为按名称匹配。当前来源 ID 和准备阶段 ID
都可在同侧、同目录约束下接入；不接受其他目录的 ID。

`frame_inventory.source_counts` 是按来源去重的紧凑计数收据，归并后重新汇总，
相同来源冲突拒绝。启动内层 `native-startup-calculations/1` 是计算协议，不能覆盖
外层分析 schema；Python 只装配既有 startup-preview-1 输出。

## 整单元控制器实际边界（2026-10-16，集成中）

`native_unit.py` 使用独立 ABI 1，通过 execute/reduce 数据边界接收完整结论；不传
Python 查询、规则或逐帧回调。旧显式窗口 ABI 2 保持独立，不能冒充整单元接口。
缺少新 ABI 明确拒绝，不回到 Python 求解。取消监视只传运行标志，返回后再次检查
取消和 owner 发布栅栏，迟到成功不能发布。

Python `native_execution` 仅冻结输入、获取工作文件、租用原槽位、保存断点和发布。
一个原有完整业务单元一次 execute，跨单元归并由 C++ reduce；不任意切碎比较集合。
原来源顺序、身份、半开范围与预算保持，execution_slots 不定义业务身份或新增配置。

单元检查点由原分析指纹、构建摘要和源身份绑定，文件引用包含 path/sha256/bytes。
原生归并须核验并解析同一批派生结果字节，不重开文件，不从统计收据猜完整 finding。
续查恢复原预算，只按 C++ 声明的资格派发；提交日志覆盖结果保存但索引未更新的
崩溃窗口。未完成或仍有续查前沿的任务保留必要事实。缺少证明不能视为可清理。

真实字段归属见 [主控制器 IO](../agent-tasks/sprint-20261018/io-freeze.md)。
trace 保持 perfsage-vnext-analysis/1、启动保持 startup-preview-1、Fence 保持原
windows 格式；缺少核心业务字段拒绝发布。协议新增不改变业务缓存版本或冻结输出。
ABI/doctor 通过不代表完整行为验收，当前仍在集成。

## P5/P6 锁机制演进流水线（2026-10-16）

### 源码根目录研究入口（单Git／repo）

同一入口兼容bare镜像：用实际git-dir和HEAD冻结版本，不虚构工作树dirty状态。CLI可直接提供--source-root／--workspace／--model-config，复用当前codrax模型设置，密钥仅进程环境。--materialize是独立显式授权：按相同冻结代次比较本地对象库存，仅向配置origin请求缺失的已选blob；不更新源码refs／FETCH_HEAD，不执行代码，剩余磁盘低于5GiB停止。默认研究路径仍不主动同步源码。该职责是离线Python IO编排，不修改C++计算规则。逐仓顺序见public_source_run_order.json，不以优先级排除其余源码。

补取须使用promisor直接对象协议：noop协商、blob:none过滤和stdin对象ID列表，不能把blob根当普通commit协商。每批成功后核对本地库存；Git失败／超时持久化source-materialization-failure/1收据，保留原始阶段和固定commit，诊断移除远端URL及凭据字段，CLI退出3，不调用模型、不清理缓存或账本。该收据不是源码或研究完成的证明。

`research_source_workspace.py`只需source_root与llm；自动生成独立research-state和private目录，也可显式设置目录。发现repo的project.list（缺失时只读遍历），接受.git文件worktree；拒绝项目路径逃逸。不运行fetch/pull/sync/checkout。每组件实际commit形成冻结代次；未提交状态独立记账，研究仅读Git对象，不传未提交正文。未完成代次优先恢复，完成研究与任务交付后才对当前各仓commit执行Git diff；分支重写同样按树差异处理，重命名按删除加新增，移除组件留痕。

全量指声明的源码／文档后缀及Makefile等构建文本；.git/.repo、build/out/dist、依赖缓存、二进制、链接和gitlink逐文件明确排除。不以marker、最近提交或截断前6000字节代替基线。选中文件按64行连续分片读取，空白片段确定性跳过；非UTF8、超过2MiB或读取失败记error并阻止基线完成，不伪装研究成功。当前不提供全语言调用图自动扩展，跨文件不足由提案记录依赖请求，Agent任务继续核查。

代次／文件／分片覆盖保存在SQLite，分片按批读取，不一次加载全部源码。模型请求与已核验提案复用现有research、SourceVerifier和prepare实现；源码一致后自动生成只读核心约束的Agent任务包。失败阻止完成，默认不自动重试收费；显式--retry-failed保留原记录并产生新尝试，包含中断后只有reserved记录的请求。research_complete只表示所选正文研究、字面引用核验与任务交付完成，不是因果验证、代码实现、独立质量或发布完成。私有SDK与在线loader未实现的事实继续写进任务包，不自动装载代码。

离线研究日预算允许显式`daily_calls: null`与`daily_token_reservations: null`，分别表示每日次数／预留Token无上限；未提供时仍用保守默认值。当前基线研究经用户授权采用双null，在线分析配置不变。单次请求预留、输出长度、超时、访问域和响应校验仍有效；重复请求保持最多一次记账，失败不清账。模型用量超出单次预留仍属于异常并触发既有安全熔断，不以无上限掩盖异常。

### 首次源码基线先于增量（同日修正）

后续鸿蒙锁基线交付：新增`public_lifecycle_task_lock_context ABI 1`，由`oh_ffrt_lock_context_v1`精确FFRT仓库commit与process_scoped_gid／linux_tid采集映射启用。新机制不修改旧ART／Bionic锁ABI和默认legacy输出，不改公开机制基线原有哈希。Native source沿唯一任务提交、同进程代际非重叠执行段，查找上一执行段内唯一锁类FFBK与间隔内唯一完整FFWK，计算前段结束到当前段开始的观测间隔及唤醒调用前／后两段。空隙、UID、进程、完整性及歧义判定全部在C++；Python只装配绑定和投影固定列，新增注册一次／查询小列，不补取或复制整Trace。

该证据是执行观测上下文，不是新的锁持有者边、纯等待、Ready、排队或关键路径影响。上下文可位于当前窗口之前，字段明确`context_only_not_attributed`与`capture_completeness=not_proven`；现有FFRT实测Running解释追加证据说明，名称、排名和实测贡献保持，不将gap加到影响时长。跨线程任务恢复支持；多提交、重叠执行、多block／wake、错误gid／进程、缺生命周期、跨界或非同步marker均拒绝关联。瞬时FFBK不被拉成长等待区间。

基线后续研究通过`research_context`引用原不可变manifest内1–16个片段，补齐调用方、宏、CoWait／CoWake及条件变量重锁上下文；不能自带未核验源码路径、修改commit或混入同组件不同版本。源码证据仍走SourceVerifier；单次请求限制不放宽，原超预算请求明确记录，缩小上下文后仍保留原记录。外部Codex核验模型说法，明确将“未执行区间”收紧为“执行观测间隔”，无完整捕获证明不做负向推断。`oh_lock_baseline_gaps.json`记录六类仍需捕获／构建／身份桥的缺口；提案和源码一致不替代实际行为或设备真值。

`lock_baseline_plan.json`明确列举七个组件及所需实现／头文件范围：AOSP ART、Bionic、Linux futex，OpenHarmony Ark、musl、FFRT、Linux futex。首次按现有固定commit读取全部选中文件，包括无Trace点位的实现；按连续行区间分块，既不取首次几处marker替代全文，也不等待源码变化。缺仓库、路径、普通文件或blob正文明确为缺口。源码范围覆盖完成、机制研究完成、代码实现完成、独立质量验收分别记账；104文件的源码库存不等于完整锁能力。

baseline配置的once/watch进入初始基线流程，不走增量scanner或lock-seed。`run_lock_baseline.py --materialize`是显式源码准备阶段，可下载已选公开promisor blob；研究／核验阶段仍禁止Git懒拉取。`--baseline-id`直接恢复不可变清单，避免每次研究重扫。批量入账、原子无覆盖发布避免逐段SQL提交及并行半成品JSON；旧失败记录不清除，不在同一研究模板下无限重试。

基线研究/3使用模型返回的固定证据编号，由宿主恢复精确源码原文、commit、scope和requires_native_implementation。模型不能授予新handler／兼容版本，结构不符拒绝；公共失败输出仅留离线诊断，不自动执行。研究结果经现有SourceVerifier，再交外部实现Agent；当前外部Agent为Codex，不虚构额外Agent进程。`deliver_lock_baseline.py`绑定原研究candidate、Agent复核、新原生制品、冻结副本及行为／反例／性能验收。未实施的新handler不能仅凭提案得到实现收据；最终仍需审批，不自动部署。

本轮实际新增Bionic PI owner链：独立`bionic_pi_owner_wait_chain_v1`与`public_lifecycle_pthread_locks ABI 1`，不改旧ART marker输出ABI。只有精确`Contending for pthread mutex owned by tid: N`、合格组件映射、同进程唯一生命周期、完整marker、连续真实Sleep和唯一owner wake共同满足，才进入原C++等待／调查内核。普通pthread／futex／FFRT GID不推断owner，PI跨进程情形当前保守拒绝。旧legacy／ART能力包不启用该新增机制；新包快照隔离查询缓存，解析缓存不变。Python只装配版本绑定和事实，不复制根因规则。原第一根因及已计影响保留，新调查只补充解释。

模型研究指出的FFRT task GID／线程TID分支，以及没有Trace owner发射的RecordMutex，不自动变为锁链。缺失上下文和未经内核源码证明的返回值／持锁说法，由实现Agent明确拒绝或保留待查；源码一致不等于模型的每条因果说法正确。

下文保留最初pilot阶段的契约：该阶段不新增C++根因能力，随后首次基线阶段的Bionic新增机制以上述契约为准。既有art_lock_owner_wait_chain_v1通过版本化机制包进入受控知识生命周期。扫描脚本维护blob库存和语法点位；新增ART ATraceBegin/End/Enabled识别，库存版本更新只重建旧语法库存，不冒充机制理解。结构化模型提案/2必须原样引用冻结source_evidence和component_scope，handler仅来自宿主给出的现有能力列表；不接受命令、任意适用范围或生产批准。旧/1研究结果保留，但必须补齐字面证据与组件范围，不静默晋级。

pipeline-once和原once/watch可依次执行增量扫描、已有预算化研究、研究包导出、模型候选入库、SourceVerifier固定commit/blob/行号核验、版本范围验证、已有handler机制包生成、算子行为/反例/性能检查。未配置LLM时仅导出，不虚构研究完成；lock-seed明确复用已有源码审核，不称为新模型研究。未知handler只生成不可执行实现请求，复用原prepare-implementation/verify-implementation隔离交接；不默认运行模型生成代码或绕过未实现的私有SDK。改变原生能力仍需独立实现与验收，本轮不自动改内核。

组件适用范围要求component、repository、已核验的明确commit集合及capture语义。不得用latest、产品版本大小或近似提交替代；每个适用commit均须有字面源码证据。产品构建映射是一组组件身份，不把一个产品版本当作所有仓库同一个commit。构建证据缺失、重复组件、未审核新commit、guest/host TID未映射均不启用本机制。示例清单不等于构建证据。旧版本需显式保留审核commit或使用对应旧快照与内核，不能套用新机制。

机制包绑定candidate、source review、core snapshot、现有handler、原生制品SHA256，以及在stage时冻结的operator检查argv和验收输入散列。候选源码独立复制并由完整文件清单内容寻址，包含检查的Python依赖；在副本执行，原工作树并行修改不影响已冻结候选。副本、验收依赖、命令或制品变化均拒绝；材料不包含Trace和专用凭据目录。三个检查从宿主配置取得，不从提案取得，只替换受控kernel/result路径。结果须匹配角色与制品散列；相同包已有收据则复用，失败不默认无限重试，显式force产生新attempt才重试。复用的是操作员提供的已构建库，未声称从当前整个C++开发树重建了它。检查是可信操作员验收，不宣称其为不可信代码沙箱。原内部实现验收的Linux只读挂载门禁不变。

源码核验、命令通过、质量真值和批准互不替代。可信检查通过只进入awaiting_staging_approval；审批人必须出现在操作员配置的release_approvers中，actor字符串是受信CLI审计声明，不是Web登录认证。批准精确绑定包及评估；production缺独立质量验收时拒绝。package-record-quality仅允许quality_reviewers中的复核人提交绑定包/评估/原生制品/core snapshot的外部独立验收报告，以及留出集、真值、开发集、不重叠证据散列。程序检查绑定及开发集不能冒充留出集，不自动判定外部报告真实性；收据明确human_attested且automatic_truth_validation=false。报告一经接纳不覆盖；新评估或复核使用新收据。本轮没有真实独立质量报告，不能将合成正例包装成真实设备真值，也未因此开放实际production审批。

通道激活/回退使用expected_generation CAS并记录操作者及前后包；未批准包不能激活。可回退到前一已批准包或停用，不覆盖历史包。package-freeze产出内容散列的不可变runtime snapshot，包含通道代次、机制包、操作员component_builds和source_builds映射；读取不需要SQLite、Git、模型或外部研究。解析输入装配/缓存命中给raw附已登记原Trace内容身份_evolution_source_key，窗口水合和启动装配保持该字段；不从用户JSON的build_id或eligible标记选择版本。

部署以PERFSAGE_EVOLUTION_SNAPSHOT固定具体快照文件；在线进程首次校验快照散列后只读复用，通道后续变化不改变在途任务。绑定检查当前已加载原生制品的加载时散列，而不是仅看动态库路径。包快照身份加入任务分析/窗口引擎及查询/恢复缓存身份；未配置治理时保持既有缓存格式和显式legacy模式，不声称旧编译能力已全部版本化。配置治理但未提供冻结快照时，新受治理锁链关闭并记录frozen_snapshot_required；第一根因和既有基础分析继续。新快照切换需整套主控/worker一致部署与重启，不能在同一运行中读取latest通道。

## 原生分析单元的一次执行边界（2026-10-16，迁移中）

Agent 1 事实接口集成：会话和 EvidencePacket 通过 `Store::state_rows`、
`function_rows`、`point_rows`、`point_families`、`metadata_family` 借用只读事实，
不依赖可变 map 的布局，不在 Python 投影后重新注册。引用只在同一 Store 代际存活
期间有效；会话按来源持有事实，线程索引和帧结果在事实释放前完成使用。缺失线程返回
空的只读行集，查询仍计算 unknown，不能把空集合当作正常证明。

新持久事实写入 PSFACT3 并附完整性校验；PSFACT2 仅为显式旧格式读取兼容，不能
宣称具有字节完整性证明。元数据 UTF-8、时间范围、格式 ID、损坏 payload 的语义
沿 Agent 1 原生实现保留；解析失败不发布结论，不走 Python 静默替代。验证适配器
NativeFacts 在关闭后拒绝操作；已注册且独立持有的线程索引继续遵守原有存活约定。
此集成不包含等待中的 Agent 2，也不解除完整分析单元的生产切换门禁。

迁移验证 ABI 2：`PerfsageAnalysisSource` 保留来源、数据集、执行与目标／基线身份，
并显式携带平台；`PerfsageAnalysisPolicy` 传入函数负载、调度优先级、供给、GC／网络
及补充机制的既有阈值。Python 只验证和编码请求，不能选择因果分支。`EvidencePacket`
在 C++ 装配选中范围的紧凑证据列，交给既有 frame／mechanism／supplementary／public
内核计算，返回主结论及独立补充证据。非完整 marker 与调度缺口分别判断；不能将整段
API 墙钟时间替代 Running，也不能因为另一个机制成立就判定当前机制反证。

该 ABI 尚非生产替换：等待依赖交付、联合线程、自动找帧、完整操作／对比及恢复仍须
接齐并验收；`production_ready=false` 必须保留。显式给定线程窗口的原生合成测试不能
证明整个控制台已满足一次调用。`public_mechanisms.h` 提供同一公开机制 ABI 的原生
声明；不增加第二套计算实现。参考构建通过 `PERFSAGE_REFERENCE_PARSERS_ONLY`
排除原生会话能力，保留旧解析 ABI，不静默回退。

Python 仅编排大颗粒度工作：接入与冻结输入、目标／基线用途、任务队列、资源租约、
启动／取消／恢复、结果落库和报告发布。Python 不编排如何得到分析结论，不消费中间
事件、事实或索引再决定下一轮查什么。此前的 open(facts)／query／analyze 分阶段
接口仍是旧实现或迁移对照，不是本次新生产边界。

KernelClientPort.execute(unit_request, cancellation) 一次提交用例执行批次的输入引用、
双侧身份、用户范围、策略和预算。C++ 原生分析会话内部完成文件解析、事实与索引、
找帧、线程与操作关联、目标基线对应、依赖调查、根因裁决、影响归约及解释覆盖率，
返回带证据和完整性状态的结构化结论；不请求 Python 装配下一阶段分析输入。
结果内存的复制／读取／释放属于结果交付，不是再次计算。进度通知不承担控制决策。

一次执行不等于整个 4000 份输入的不可恢复事务。工作单元按现有用例和执行批次冻结，
对应目标与基线整体进入 C++；单元内的帧对应关系不由 Python 预计算。预算、取消、
部分失败和恢复收据保留既有语义；不能把未检查或无法编码的分支当作正常或排除。
原始第一根因、排序、统计与事实完整性必须对照通过后才能切换生产入口。

受控 LLM 的 native ModelPort 只接收证据引用、缺口、约束、剩余额度及注册工具，
返回停止、受控查询或解释候选。传输成功与动作合法、因果证明分别判定；不得执行模型
代码／SQL，不接受跨范围来源，候选不覆盖确定性结果或进入已确认影响统计。
本轮仅预留接口，不声称 HTTP／Codrax 调查适配已经完成。

当前新增的原生事实和单次执行类型处于迁移验证阶段，旧生产入口尚未切换。
只有实际控制台／CLI 单元接入、完整事实与结论对照、同批 Trace 时间与进程峰值内存
验收均完成，才能宣称这一边界已经交付；不能用 ABI 存在或合成 CPU 分支通过代替。

## 锁持有者等待链（2026-10-16）

在既有 public lifecycle source 增加独立 locks ABI 1；不改变 Binder／FFRT／异步观察列。add_locks 在源装配期间批量接受已完成同步锁 marker、actor 五列(tid,pid,incarnation,start,end)、wake 五列(waiter,waker,wait_start,wake_time,source ordinal)和原调度五列。字符串仅在注册调用期间借用，源内只保存紧凑数字边与每线程排序／前缀最大结束。Python不解析owner或计算归因区间。

C++共用原生锁解析，准入要求有效显式owner、非自身、调用方／owner／进程的已观察生命周期完整覆盖marker且进程归属一致；缺失、歧义、TID复用、未映射Monitor数字不建立边。还须实际Sleep／D／IO区间与marker和wake等待相交、形成一个连续等待片段，且结束于该owner唯一的已观察唤醒。缺失或冲突唤醒不能用邻近Running代替。相同唤醒的嵌套锁只保留最窄有效marker，避免重复计算；不是以marker墙钟长度估算等待。

query_lock_waits按半开窗口返回裁剪后的八列(id,waiter,owner,start,end,source function,wake ordinal,owner incarnation)，沿既有公共查询同次返回。锁id与同源IPC id不冲突，祖先排除和limit<=256保持；没有可证明关联时只给lock_owner_chain_not_proven诊断，不指定新原因。此边证明“锁记录中的owner也唤醒了等待线程”，不证明同一锁对象、整段持锁、解锁指令或任意收益；输出ownership_boundary必须保留。卓易通guest／host TID命名空间缺映射时保持未知，不按相似线程名猜测。

投影为原生生成的family=lock／relationship=lock_owner_wakeup记录，进入共用scenario_evidence、场景内核family2和investigation tree，状态测量、Running函数、Runnable优先级、IO及Sleep上游调查复用原能力。只接受source生成的锁记录；raw.scenario_records不允许注入此内部证明。C++选择的范围由Python按既有query_callback取证，不复制整份Trace，不另写锁根因引擎。锁补充事实可追加到普通帧、Fence、启动、操作和双帧共用调查；原始第一根因、排序和影响统计不变。

锁和IPC共用max_explanation_queries配额及源内祖先id，所有补充调查不增加该配额。已存在的Sleep取证保留自身原预算；其子事实交付必须继承_skip_scenario_evidence，不能绕过场景队列另开递归调查与新预算。执行树仍同次提交C++计算，Python仅组装／投影。新锁链缺ABI明确要求重建，不新增默认Python回退。查询缓存业务版本有意升为trace-query/27-native-lock-wait-chain，解析事实和原始官方导出缓存不变；旧报告不重写。

## 操作执行覆盖修复（2026-10-15）

操作来源同时具备用例／执行身份及操作目录时，目录也必须一致；同侧同名执行不能跨不同辅助目录借用操作。半开区间完整覆盖、时钟优先级和歧义拒绝保持不变。

操作报告与根因深查人口解耦。`problem_operations` 不再裁剪展示操作；已确认无丢帧的目标仍保留已解析基础事实至本执行批次的操作对比投影完成，随后统一释放。正常目标没有故障指标，不计划根因查询，不增加重读或大型 Trace 副本。scope 关联属于 Python 业务身份／范围装配，展示选择属于 Python 报告投影，不在 Python 重做 C++ 根因或帧对应决策。

每个批次和总报告仍保留 20,000 展示帧上限，FrameDisplay 跨来源／执行／操作分享名额，保留各组的前缀，不再截断总输入的前 20,000 项。coverage 保存全部注册来源操作的 matched/displayed/omitted；即使执行未分到展示帧，其执行 ID 和缺失说明仍进入操作页。unscoped 统计全部已观测但未归属的有效帧，不受展示截断影响；缺 raw 只标记 raw_available=false，不能当作正常或零帧证明。抽样组不生成完整人口的行为比较结论。分批合并保留全部 coverage、alignment 和各批 behavior_findings，不再只继承首批的补充发现。

这是操作归属和报告覆盖的有意缺陷修复，可能增加显示的执行、操作和正常目标帧，改变旧串目录输入的归属；第一根因、丢帧测量、影响统计和解析缓存不变。有操作目录的 analysis fingerprint 增加 operation_display=all-registered-executions/2，避免旧缺帧收据被当作修复后结果复用；无操作目录的指纹不变。旧报告需重新分析生成，不改写冻结基线。

## 异步端点与官方配对区间观察（2026-10-15）

public-mechanisms/7-async-observations 增加 async observation ABI 1 与 create_observed 窄构造入口，不改变原生命周期四列、task_context或block_sites布局。原始S/F print端点和官方callstack已配对span是不同输入种类。Python只运输原文/导出列与来源能力，C++负责语法、signed int64完整解析、点/区间合法性及范围查询；不在Python增加配对状态机。原始端点起点落入半开窗口；DB span按交集选择，返回原始导出边界而非虚构两个原始端点。重复记录保留，kind/phase分离，不把FFRT名为F的marker与外层F phase混淆。

文本C++索引在原有扫描中把S/F原文登记到既有resource section，即使后续旧span配对因无Begin失败也保留该端点。没有新建二次扫描或整个Trace跨阶段打包。索引二进制布局PSIDX02不变，解析身份升为trace-parser/21-async-endpoint-observations以免误用未收录端点的缓存；官方适配升为official-sqlite/3-async-span-provenance，保留cookie、DB exact name、引用类型，compact/discovery不再置空cookie。

query公共scenario_evidence.async_observations携带精确观察名称、cookie原文/解析状态、有符号值、来源协议、ns单位及未知/已提供clock身份；源内句柄已隔离Trace，缺时钟映射不跨源合并。physical_text_line与sqlite_callstack_row_id明确区分；DB不声称已知结束线程或孤立End。exact_signed_int64只验证观察字段，不能证明上游wire没有溢出/饱和；原始编码及生产者不明时保持不明。负值不转uint，无低位/时间最近FFRT gid关联，不生成ready、统一terminal、依赖释放、等待链或影响时长。

新增输出九列：输入ordinal、kind(0端点/1配对span)、phase(0无/1S/2F)、PID、incarnation、cookie_valid、signed cookie、start、end；配套有界UTF8文本访问器返回精确name/raw cookie，结果释放后不可借用。原始端点不推断process incarnation；官方span若缺或跨生命周期也保持未知。源注册一次排序、前缀最大结束及二分查询，每类输出limit<=256，非法cookie/结构和预算超限有诊断。官方DB的raw_endpoints_unavailable是能力事实，不作为任务失败或新根因。

跨扩展的目标边界仍是统一IR的FactRef/EvidenceRef引用；本轮只实现本地原生ABI和观察投影，不宣称在线私有扩展接通，也未发布独立异步配对器。固定HiTrace/SmartPerf源码版本位于baseline，设备实现/clock/二进制格式不据文件后缀推断；RawTrace与OHOSPROF协议差异保留。原第一根因、统计及调查预算不变，用户冻结结果不重写。

## SYS 按需 filemap 原生补取（2026-10-15）

官方导出缓存同源并发继续复用 StageCache 租约；Windows 存活探测使用只读进程句柄和退出码，严禁以 os.kill(pid,0) 发送 CTRL_C_EVENT。权限不足不视为已退出；非法 PID 不探测进程组。POSIX 有效 PID 原探测语义不变。

`perfsage_sys_filemap_abi=1` 复用已有 SYS 容器元数据和有界 mmap Reader，但扫描原始页时不归并所有事件、不生成所有字段文本，也不向 Python 输送无关事件。只解码 `mm_filemap_add_to_page_cache` 的时间、common_pid、CPU、s_dev/dev、i_ino/ino、可选 order；C++ 返回按时间与原文件字节偏移排序的紧凑事实。kernel dev_t 按内核 MINORBITS=20 解出 major:minor，inode 保持 uint64，不能套用用户态 st_dev 编码。页边界、字段边界和预算显式验证；损坏 payload 计数并保留其他完整事件，损坏结构或超预算不得返回部分事实冒称完整结果。source_offset 是文件字节引用，绝非 SQLite 行或原始文本行。

官方导出发布前，在其私有临时 DB 一次写入 perfsage_filemap 与诊断元数据，时间索引只查询获准半开窗口。复用导出时不重新扫描原文件；不生成全文文本、全事件对象缓存或额外 Trace 副本。新增这一路仍额外读取一次原文件，不冒称与官方解析融合或取代其调度/调用栈语义。现有 FS/BIO 路径与文本 dev/ino 映射规则继续共用 IO 根因。

窄能力缺失、文件访问失败、格式不支持或预算不足明确记录 unavailable_reason 并发出日志，不尝试 Python 全文兜底，也不让附属文件身份提取否决已完成的官方分析。IO 状态根因不以补取成功为前提。默认补取上限为 2000 万已知事件、100 万 filemap 事实、单段 2 GiB；无 filemap 格式不扫描原始页，不推断没有 IO。官方缓存身份 `official-sqlite/2-native-filemap` 同时包含窄能力版本和可用性，修复能力后不能复用旧 unavailable 导出；事实/查询版本同步升级，不重写冻结输出基线。

## FFRT 阻塞调用点观察（2026-10-15）

public-mechanisms/6-ffrt-block-sites 增加 block_sites ABI 1 访问器，原生命周期四列与 task_context 列保持不变。每行五列为源内任务观察 ID、源函数索引、已核验 tag code、PID、process incarnation；依次支持 dep/chd/dat/fd/mtx/smx/slp/yld/cnd/cnt。原生严格校验完整十进制 uint64 gid、完整同步点和已观测进程/线程生命周期；未知 tag 或身份残缺不升级为机制事实。Python仅做同类输入运输和结果投影，不能在 Python 重新判 tag 或决定等待关系。

按 marker 起始时间落入半开查询范围返回，零长度完整点可观测，结束时间只保留 marker 自身边界，不是等待结束。按时间/身份/tag稳定排序，重复采集身份未知时保留重复 occurrence。没有提交或执行点仍可返回带文本任务身份的 callsite observation，但不制造生命周期、ready、terminal、wait interval、target/owner/waker 或影响时长。每次最多查询 limit<=256 条，超限输出 public_ffrt_block_site_budget；不额外消费工作线程调查预算。

共用 scenario_evidence.task_block_observations 将事实传入普通帧、窗口、启动和操作调用使用的公共查询；FFRT实测CPU解释只附加上下文，不凭 tag 生成锁/依赖根因。原首根因、五状态和已有执行测量不变。固定上游源码引用/中文说明写入版本化baseline，不能宣称是设备缺陷或批准修改。单独的异步 endpoint事实契约尚未实现：R/B/F/P不作为现有同步marker接纳，不按int32 cookie低位连接uint64 gid。

## FFRT 唤醒上下文补充（2026-10-15）

public-mechanisms/5-ffrt-wake-context 保留生命周期 ABI 1 的原四列格式，增加 task_context ABI 1 窄访问器：对每个已接纳执行段返回源内 run 索引、上一执行段、片段间唯一唤醒索引或 -1、唤醒数量、PID 和进程 incarnation。缺少能力明确要求重新构建，不在 Python 计算关联。FFWK 严格解析 uint64 gid，完整同步点位且进程生命周期相同时才纳入；上一片段结束（首片段为提交）至当前片段开始的标记为观察上下文，可位于当前查询窗之前，不算当前窗新增影响量。多个候选不任选，缺失不作未唤醒判断。

CoWake 在 Ready/TransferTask 之前发点，fast path 也发同名点但不入队；因此绝不据此补 ready_ns、queue_delay 或等待所有者，更不将片段结束等同任务完成。只追加既有 FFRT CPU 解释详情，不改变第一条根因、预算、取证范围或五状态数值。源注册一次排序与二分预计算，查询不重复扫描任务历史。固定源码参考见 baseline 的 ffrt_wake_source；不声称设备构建一致。接口同步 FactIndex 类图、实际原生行为测试及 Luna R03 补充任务。

## 公开生命周期事实与上游调查（2026-10-15）

public-mechanisms/4-lifecycle 接通 public_lifecycle ABI 1：Python 交付原始 Binder 类型事件、已观测线程生命周期、进程映射、相关调度列与完整 FFRT 点位；C++ 建立源级不可变索引，不能用线程名或相邻时间猜请求所有者。调用方与服务端必须有已观测 actor incarnation，已知目标 TID/PID 冲突即拒绝；flags 未知、单向、端点缺失、并发 ID 复用、事务上下文损坏均不构造同步等待链。

同步链要求请求发送／接收、服务端回复发送／调用方接收四端点，并在本线程事务上下文中关联请求与回复，支持嵌套调用和回调。request/debug ID 可以在非重叠收发之后复用，不按整个 Trace 中次数判重复。只使用调用方实际 Sleep/D/IO 与四端点范围的半开交集证明等待。服务区间是请求接收到回复发出，含协议处理、嵌套等待等，不能统称纯业务 CPU；服务 CPU 仍由原生状态交集测量。驱动 BR_TRANSACTION_COMPLETE 无直接观测时不补造完成时刻。

collect_evidence 的 IO 编排优先保留既有显式 scenario_records，再消费原生关联结果。C++ 用相容的显式生命周期身份去重，不能重复派生同一请求。服务线程 Sleep 时，源索引可继续返回其已证明的上游同步 IPC。Python 以有界队列物化 C++ 选择的工作范围，复用一份 max_explanation_queries 账本；祖先观察 ID 防止回调重新调查外层等待。原生调查树仍控制 worker 激活、状态归因、阈值与追加解释，原首条根因不改。

FFRT 提交 `P <gid>`／`P[sq_<qid>]|<gid>` 与 `FFRT<tag>|<gid>`／`FFRTex_task|<gid>` 使用同一个 C++ 解析器，gid 为 uint64，身份包含进程及进程生命周期。同任务可跨线程分段执行；重复提交、同进程同任务并发重叠、跨进程／跨生命周期、异步和不完整执行不构造生命周期关联。提交到执行间隙仅是观测间隔，没有 ready 点不得称队列延迟；执行片段结束没有 terminal 证据不得称任务完成。它们作为 FFRT 实测 CPU 解释的上下文，不能仅凭提交关系声称调用方等待该任务。

源索引归 FactQueryIndex 的不可变事实 generation 持有，pickle 不保存句柄。调度注册只传 Binder 参与线程，C++ 只留可用调用方区间；临时打包列注册后释放，不复制整个 Trace 到每帧。构建 O(N log N)，查询使用调用、状态和执行段的前缀最大结束索引与二分定位，避免逐帧全量扫描。控制元数据／证据引用有界返回，超限明确诊断。

四端点证据使用源内 typed event index，不冒称原始文件行号；source_positions 保留已有定位供适配器解释。追加结论携带固定 AOSP16 上游位置及验证方向，不保证它就是设备源码版本，不自动提出已批准修改。绑定、构建器、发行源码列表、契约和类图须同步；内部 Agent 任务包声明 public_lifecycle ABI 1，私有 SDK 仍未实现。

## IO 路径未映射时的原始身份展示（2026-10-15）

同一帧的 Running 归因不足不得遮蔽已由内核支持的核心 IO 分支。报告优先保留原已确认的主／绝对验证根因；只有这些均未确认时，才展示 state_analysis 中已选中或已批准切换调查的 supported 分支，不修改保存的原始 hypotheses 或将 candidate 升为 supported。普通、Fence、启动投影共用这一选择，未选中小状态及模型候选不能借此成为确定性根因。窗口替换待确认展示时在 original_hypothesis 保留原调查，并沿共享 wait_impact_ns 恢复 IO 已计影响，不把缺省 candidate_impact_ns=0 误当作 IO 无贡献。

确定性和补充 IO 结论都携带已有 io_detail；补充字段与原 state_hypothesis.io_detail 指向相同已计算明细。证据表展示 TOP1 和现有其他文件的路径／dev ino、请求次数及折算影响，明确是 IO 区间按请求次数／页权重分摊的估计，不称为文件精确耗时。C++ 原分摊及余数、预算守恒、事件去重、文件排序均保持，不在报告层重新计算或重复累加。此为用户要求的已确认分支可见性修复；原已确认首根因名称、次序、统计人口不变，没有新增根因 ID 或原生 ABI。

共享 IO 归因不以转换成文件路径为前提：映射未启用、未解析、失败或 mapped 但无有效路径时，仍将已关联 IO 等待区间的原始 dev／ino 作为文件身份交给既有 C++ 分摊规则。保留 Trace 提供的 ino_text（包括其进制文本）；只剩旧版已解码 ino 时沿用原展示兼容方式。主线程、RenderThread 和阻塞依赖线程恢复同一结果，TOP1 详情及其他 IO 文件表均显示 `dev 123:456 ino 0x123`。既无已关联请求也无原始身份时明确提示缺少 dev/ino 请求证据，不把“路径映射失败”当成“没有 IO 请求”，不伪造邻近文件与等待的因果关联。此为标签装配及证据提示修正，原生计算、调用 ABI、数值分摊、预算、缓存版本与类图接口不变。

## R02/R03 已接通原生机制（2026-10-15）

公开机制升级 public-mechanisms/3-ipc-ffrt，进入现有引擎 fingerprint；事实解析缓存不变。perfsage_public_mechanisms ABI 2 增加 analysis_tid，以免把另一线程的 FFRT Running 归入本范围。只有完整同步的 `FFRTex_task|<uint64十进制>`、同分析线程和实测 Running 交集可生成追加解释；半开裁剪、重复区间并集、阈值及顺序沿用共用内核。P[sq_]、P、FFWK、溢出／截断标签、异步点和仅 Sleep 不作为执行证据，缺事件不推断未执行。原六类机制、主根因与预算不变。

scenario ABI 2 将记录列从 9 扩为 10，末列为原始 uint32 IPC flags，-1 表示未知。Python 仅验证／装配原始值，C++ 根据 TF_ONE_WAY 拒绝远端服务排队、业务执行、回包及递归 worker 归因，输出 ipc_oneway_not_business_reply_dependency。驱动完成等待仍可能存在，不能输出“单向永不等待”；也不拿远端收到请求时间代替调用方驱动完成时间。

缺 flags 时保留既有显式 reply_to、生命周期、依赖区间与证据引用契约，不因缺新字段废除历史合法观测。flags 已知的调查如违反原生数值契约，失败关闭而非落入旧 Python 分支。旧库与新绑定不兼容会明确要求重建；不能只覆盖 Python 而不重建加载 DLL/SO。新增规则沿 explanations.investigate／investigate_many 和原生调查树共用，帧／窗口／启动入口不复制规则。

源依据为固定 AOSP16 IPCThreadState.cpp:1100–1102、IBinder.h:79，以及 OH6 BinderInvoker.cpp:186–192/1177–1179、ffrt_trace.h:247–258。上游位置不等于设备构建位置。公开机制基线绑定 FFRT 源 blob／位置／建议和编译摘要；单向 IPC 的完整驱动完成关联、FFRT 跨线程生命周期与开关完整性仍是覆盖缺口。

## P5/P6 内外扩展与共享 IR（2026-10-15）

以下是目标运行契约与已落地的离线准入约定；schema 位于 src/perfsage/evolution/contracts，不表示在线扩展宿主已接通。

- 主机固定 invocation、观测／源／双侧身份、半开范围、核心／扩展／知识／策略摘要；回复不得改写。JSON 时间为精确整数纳秒，不转浮点后回写事实。
- facts 为带摘要的只读事实引用，不是扩展自述事实。跨目标／基线引用只允许显式授权的差异调查；生产解析器须核对引用内容及捕获身份，不能只相信字符串 ID。
- 新机制使用独立命名空间；关系为深化、独立解释、差异解释、矛盾候选。矛盾仅复核，不覆盖原首条根因。贡献为范围内区间及测量／估计类型，聚合取有效并集而非相加。
- Python 准入检查结构、授权与配额；C++ 因果验证事务身份、等待／唤醒方向、时序和关键路径。measurement、mechanism、difference、forecast 分别验证。IR 的 supported 自述和结构校验通过均不是因果裁决通过。
- 补充事实限获准事实族、范围、行数；禁止任意 SQL／路径／代码执行。主机按稳定问题序分配调查总额，按 invocation + round 幂等记账；扩展不能续额或让重试重复计数。
- manifest 声明命名空间、制品摘要、明确兼容核心摘要、接口版本、事实族和字面触发条件。注册时建索引，不逐帧遍历全部扩展。不兼容、崩溃、预算耗尽显式记账，不用研究候选替换主结果。
- 隔离 Worker 禁网、无发布凭据，仅接触获准事实。取消和租约失效终止实际计算；会话列仍驻留则不释放其内存额度。输出大小、批次与往返有界。
- 原生 SDK 目标为版本化 C ABI：创建、批量调查、释放结果、取消、销毁；参数是带长度／版本的 POD 描述符，视图只读，结果由同模块释放。禁止跨边界 STL、异常和裸内存地址。SDK 和在线宿主尚未实现，不得据设计编造可用符号。
- 发布绑定候选、核心、扩展二进制、知识、IR、策略、组件版本、独立语料及批准摘要。离线运行仅证明冻结检查命令的结果；独立验收、批准、激活分离。相同输入、配置、制品和预算须确定性输出。

准入行为测试覆盖未知私有机制通过通用关系解释、主机字段不可改、跨侧引用授权、伪造引用拒绝、区间越界拒绝、配额不可自授、任务包防篡改和核心变化后拒绝执行。原生加载、真实因果裁决、隔离部署和发布仍需各自集成验收。

### codrax-facts/1 交付语义（原生 SDK 待接通）

IR 中 facts 只保存 ref/scope_id/family/content_digest，宿主以引用解析器提供以下批量只读列，禁止让插件指定任意本地路径。字典字符串、调用树、状态区间与关系边按块共享，不每轮重复打包。新事实必须来自原始观测或经记录的转换，不允许从分析结论反向造事实。

| 事实族 | 身份、最小数据及禁止推断 |
| --- | --- |
| scheduler | source + 进程生命周期 + TID 生命周期，start/end/state/CPU/原始优先级；X 退出独立保留，不算五类调度状态；未知和丢失不变成 Sleep |
| calls | slice ID、parent ID、actor、时间、原名、来源位置；Running 与墙钟分离，不以父子重复求和 |
| ipc / waits | 事务生命周期 ID、请求／回复方向、同步／单向标志、参与者、区间、关联原始证据 ID；没有事务身份只作候选，不能以邻近推因果 |
| wake / dependency | 唤醒者、被唤醒者、时间、关系类型、支撑事件 ID；一条唤醒不证明整个 Sleep 的阻塞原因；FFRT 任务身份不等于线程身份 |
| frame / presentation | 平台、原始帧号、应用身份、事务／buffer／layer／Fence 身份、阶段区间、匹配支撑事件；缺失链不补造，不跨进程复用相同数值 ID |
| markers / code | 原始点位、参数、时钟域、源码组件／commit／blob／位置、观测条件；源码可能执行不等于本次实际执行 |

范围是 [start,end)，来源位置可以是解析 DB 行／事件 ID，不冒称原始文本行号。每块有契约版本、捕获身份、字典／列摘要及完整性标记；readonly 标记须由宿主内存／对象权限保证。私有字段由注册的 namespaced 事实适配器解释，但不能改写公共列；新增不能用上述事实表达的机制需扩展契约并增加行为测试。

## 离线提案交接与来源核验（2026-10-15）

EvolutionStore.candidates 保存不可变提案正文/摘要及可更新的来源复核记录，不是在线规则库。CLI export-research 只导出待研究增量，默认 public；import-proposals 只访问服务端配置的 Git 仓库及 include 范围，不解析提案指令、不联网、不执行补丁。精确 commit/path/blob、普通文件模式、仓库来源与连续原文行号共同构成来源门禁。UTF-8 原文仅归一 CRLF，不忽略实质字符或行号变化；包含显式空行的摘录保持空行语义。相同 blob 的源码读取在一次复核中复用，错误提交和 origin 查询缓存。

候选状态只有 source_verified_pending_behavior_review 或 source_rejected，来源通过不自动写 releases，不代表行为/因果/性能验证；正文中的自称批准没有权限。人工及模型研究均与在线分析隔离。内部导入与导出权限分别由服务端 research_import_domains/research_export_domains 配置，默认仅 public；源码、Git 和文件 IO 不持有 SQLite 写事务。模型预算不影响手动导出待研究项，导出和本地核验不调用模型。

## Fence 可选刷新率字段修复（2026-10-15）

CompThread_ 中的 CommitLayers 用精确点位形状和已解析 vsyncId 识别，rate 仅为可选刷新率元数据，不能作为是否保留合成、前驱 Fence 或复用历史的准入门槛。普通帧、窗口及注册 composition index 共用 native/fence_chain.cpp 的同一分类器，不在 Python 复制点位决策。缺身份、相似名称或错误线程仍不能冒充合成点位。半开端点、序号连续性、原有根因及分析范围接纳算法不变。

ASSOCIATION_VERSION 为 fence-association/2-optional-rate，进入分析 fingerprint，使缺失前驱的旧分析收据不能被当作修复后结果复用；解析事实缓存不变。C ABI 输入输出不变，部署仍须重建原生库并重启加载。

## R01 公开绘制与送显研究落地（2026-10-15）

公开机制基线升级 public-mechanisms/2-r01。已核验机制仍由 C++ 判定完整点位、同帧身份和五态区间交集；新增 CommitLayers 内实测 Running 的阶段解释，不将点位出现解释为 Repaint、Fence 完成或物理送显。原始首条根因和统计不变。

transaction_identities 为共用原子解析器，Fence 反向关联和公开命令解释共用它。PID 为正 int32，index 为 uint64（包括最大值）；空列表合法但不能关联。任意截断、非法字符、重复成员或溢出使整个列表无效，不保留前缀关联。C ABI 批量返回每项有效性和成员；Python 对外 index 使用十进制字符串，避免 JSON/JS 的 53 位精度丢失。保留既有设备格式关联路径，不因公开上游未找到发射宏而删除该能力。

命中后携带离线 code_guidance：固定提交、blob、符号、行号、源码链接、调查方向和验证方法；默认仅为上游参考，不声称设备准确源码或批准修改。结论归并及报告摘要保留这些字段，报告折叠展示并过滤非官方 HTTPS 链接。在线不查询源码、不调用模型研究；源码机制位置不是缺陷位置。BLAST 覆写路径已核验，默认 Surface BAD_VALUE 不代表全部元数据路径断开。缺运行时队列/层/Fence 身份的跨层关联不新增推断。

## 工作台大小分析队列（2026-10-15）

分析调度使用两个逻辑队列，沿用 jobs 持久记录，不新增服务或并发配置。以部署 workers 为 W，提交范围内 Trace 观测数小于 2W 为 small，达到 2W 为 bulk；版本数据从冻结选择计数，包含目标与基线，按所选用例过滤，不按内容去重，也不读取原始 Trace。未完成发现及尚未展开的 Excel 输入保守进入 bulk。队列内保留项目与账号轮转。

small 优先获得空出的 worker。按 2026-10-22 用户要求，小任务预留由 25% 调整为 10%：W>1 时 bulk 总分配最多 W-ceil(W/10)，向上取整、至少为 small 保留 1 个；small 总分配最多 W-1。所有任务及数据准备仍共享 W 的全局上限、内存和解析预算。为允许迟到的小任务及时启动，单队列运行也保留另一队列的份额，无额外配置。W=1 时不可并行，任务完成后两队列交替优先。

不强杀、暂停或动态改写已启动引擎的 worker 数。旧任务恢复沿用冻结分配，可能暂时超出单队列份额，仍不得超过全局 W；旧满额任务结束前不能保证新任务立即启动。重启后不自动恢复中断任务。队列、Trace 数、阈值保存进任务 projection，分配沿用 allocated_workers，并记录 analysis_admission 日志。此为 Python 运行编排，不改变根因、统计与缓存版本。

## 操作整体帧对应与对比展示（2026-10-15）

有完整身份时，帧候选人口按应用、test_case_name、test_case_execution_id、operation_index、operation_name 建立；Trace/source_id 仅为取证定位，不再切分匹配区间，也不要求先有丢帧指标的一对一配对。相同身份的全部目标和基线片段进入一次单调、无交叉、无重复占用的帧对应；正常基线绘制帧也纳入。缺少身份的显式双 Trace 比较沿既有隔离路径，不扩展为任意批次配对。

Python 负责索引注册操作目录、选择半开范围、组装轻量帧头和事件、恢复来源与报告投影。每侧操作采用统一起点；各片段有精确时钟映射时先归一，再保留相互间距，禁止按各片段首帧重新归零。物理 source_id/TID/起止时间/VSync 身份保留在 _vnext_* 字段，查帧先约束来源和线程，再检查 VSync，不能因不同 Trace 出现相同帧号而串帧。

新增 perfsage_operation_candidates ABI：输入连续 float64 的十二列（既有分数、身份分数、既有接纳、语义相容、双侧帧长 ms、基线已观测丢帧、前锚点双侧距离 us、后锚点双侧距离 us、sigma us）；输出五列（分数、接纳、帧长相似度、锚点相似度、风险辅助）。缺失锚点仅用 NaN 表达；其他数值必须有限，帧长非负、sigma 正数，整个批次校验完成前不写出。C++ 执行前后事件距离约束、候选接纳和加权排序：事件可用时既有分数／锚点／帧长／基线风险权重为 .38/.50/.08/.04；无事件时 .88/0/.08/.04。丢帧／长帧只辅助排序，不能单独授权匹配。语义冲突、已知生命周期阶段冲突不能被帧长救回。操作路径要求当前原生符号，缺失明确报错，不新增 Python 静默回退；已有行为特征、单调对齐与显式参考域保持共用。

同一原生策略先用轻量帧头及锚点约束筛掉明显不相容候选，再计算较重的行为相似度；没有共同锚点时保留原相对时间搜索界限。新增 perfsage_operation_marker_weights 以已观测帧入口身份标志和非负权重为输入，剔除帧边界在行为身份中的权重：doFrame 等入口是定位符，不能因前面插入一个短帧，就被当成独特点位改变配对。标志仅接受 0/1，全批验证后发布，操作路径要求此原生符号。

查询输入范围装配保留 200 ms／最多三个已观测前帧的既有上限；不足三个前帧时必须包括首个已采集帧之前的初始间隙，不能在插入短帧后把其中业务点位截掉。此处只修正送入共享特征查询的范围，不增加根因分支或扩大既有上限。正常基线正向验证必须包含实际业务对应证据，不能仅凭跨 Trace 同名 doFrame 强配。

操作匹配政策进入 analysis fingerprint 的 exact-operation-population/3，有意废弃旧 Trace 分组的匹配结果收据复用，不改变解析缓存和第一根因判定。case_checkpoint.combine 复制每个用例已确认的 frame_matches/frame_matching 到总结果，按目标观测身份去重；冲突报错，不能在报告汇总中重新配帧或丢失诊断。最终保留的是帧对应结果，不新增跨版本解析索引。

操作图按相同应用、用例、操作与执行展示目标／基线两条完整序列，来源按需展开；同一时轴不声称逐帧对应已确定。应用／用例／操作共用静态 scope_comparison.css；不改应用、用例、操作统计人口。设计参考 Datadog Compare Profiles（https://docs.datadoghq.com/profiler/compare_profiles/）和 Grafana Explore split view（https://grafana.com/docs/grafana-cloud/learn-and-build/visualizations/explore/get-started-with-explore/）的范围先行、双侧对比、证据下钻布局。

## P5/P6 确定性机制与离线研究（2026-10-15）

新任务准入冻结 `deterministic-native/1`，关闭原生分析阶段的 `codrax/llm/window_llm` 旧委托；对话模型不受影响，已有任务恢复仍读取原快照。配置、内核及规范化机制基线摘要进入版本身份，运行期间不得读取 HEAD 或未批准研究候选。该策略是有意的业务变化，不重新生成冻结输出基线。

2026-10-24 产品边界澄清：该策略约束首轮原生分析阶段，不表示 codrax 只走确定性根因。codrax 结合确定性内核与 AI 深入分析；解释比例不足时，应交接给 codrax agent 继续调查未解释部分，不得据此对外宣称“非 AI 平台”或 AI 仅用于离线研究。交接携带原始范围、已有结论与证据引用、解释比例及其口径、未解释部分和证据缺口；无法计算解释比例时标明未知，不视为充分解释，也不在本文新增固定阈值。深化结果保留来源、候选状态和结果修订，不静默覆盖原首根因、顺序与统计。此处明确产品设计，不将旧委托开关等同于 Agent 交接实现；自动触发、交接链路及实际验收状态须另行核验。

PublicMechanism C ABI 1 接收同步函数、线程身份、完整性和五态精确半开区间，C++ 判断适用条件、并集去重和实测贡献。AOSP 同步要求已关联主/渲染帧，ArkUI 短名称要求同线程完整 FlushTask 上下文；缺证据不输出。首条根因名称、顺序和统计不变，只追加有来源的阶段解释。知识文件摘要与内核不符必须失败，不静默回退 Python。

源码仓库与模型输出视为不可信数据。候选须复述精确仓库、commit、path、blob，不允许执行命令、模型补丁或授予权限。增量库存与候选队列不是机制已验证的证据；开源版本不等于设备组件版本。预算在网络调用前短事务预留，失败/未知用量不退还，重复候选不重复调用；数据访问域来自服务端配置。批准记录绑定候选、产物、独立与反例评估，但当前接口并不代替实际评测执行器。

## 任务来源名称（2026-10-15）

任务响应新增可选 display_name，原 trace_names 保留原文件名语义。任务列表、详情和历史选择共用 workbench.job_names 的只读元数据投影：版本使用服务端目录提供的版本名称（缺失时版本号），共享目录使用所选路径末级名称（选择根目录时取根路径末级），Excel 使用窗口文件名，普通上传使用原文件名。双侧同时存在时标明目标与基线，分析请求的 dataset_roles 优先于来源原角色。

新任务在创建事务内将 display_name 保存到 projection；版本注册保存服务端解析的 version_name，不接受客户端伪造显示名称。来源文件清理后名称不变；旧任务只读已有注册信息兼容生成，不扫描文件、不访问网络、不解析 Trace。新任务与历史选择支持按保存的显示名称搜索；无名称的旧投影继续兼容文件名搜索。此为 Python 接入／展示元数据，无分析内核、缓存身份或统计口径变化。

## 双侧全量检测与仅结果留存（2026-10-15）

双组丢帧对比必须对全部所选目标与基线输入执行同一检测器，不因目标为零、操作不相交或采集时间不落在目标问题区间而跳过基线检测。全部基线指标进入结果和统计账本，不以目标深查操作裁剪测量人口。已确认正常的目标继续跳过根因深查；基线保持比较支撑角色，原第一根因规则不变。输入接纳与统计人口装配属于 Python 编排，本次不修改 C++ 检测、匹配或统计计算。

target_admission 使用 target-demand/2 并由 analysis fingerprint 引用该常量，使此前跳过基线的旧 case checkpoint 不能冒充全量测量复用；解析缓存和检测器版本不变。跨版本本次仅保留最终结果、统计和报告证据，不新增持久帧匹配索引或解析快照。沿用完成发布后的任务所有权清理，未完成任务仍保留必要恢复数据；不追删外部 Trace、其他任务或历史共享缓存。

## 统一监控与效率口径（2026-10-15）

控制台只保留“集群监控”入口，内部区分整体效率、计算节点、Agent 状态三部分。旧 Agent 导航意图转向该页，不再保留重复页面；Agent 调用速度与集群计算吞吐分别展示，不相加。缺少实测时不显示默认分析速度。

GET /cluster/performance 同样需要登录。console 指标仅覆盖 kind=analysis 的任务：按最终 attempt.finished 的最近一小时统计完成／部分成功／失败／取消，排除数据接入和未完成时间的历史记录；每个任务只按当前最终 attempt 计一次。完成任务平均执行耗时包含该任务已结束重试的执行时间，不包含排队。该统计不读取报告或遍历进度目录。attempts_finished 索引在现有部署初始化阶段安装，不在监控请求中创建索引。

runtime_unit_timing 与 claim／commit 同事务登记，成功提交仅产生一次完成记录；重放 commit 不改写完成时间。重试 claim 记录最新成功尝试的起点，阶段平均耗时只使用合法起止样本，不冒充完整任务总耗时。集群按最近五分钟固定窗口展示每阶段已提交工作单元／分钟及 Worker 占用；历史缺少时间的提交明确计入 unrecorded_commits，不回填猜测。只读监控不能创建此表或修复记录。

Trace 处理速率尚未接入完整可信计数，trace_per_hour=null，前端显示未采集；单元可能包含多份 Trace，任务规模不同，不允许以任务数、工作单元数或 Agent 调用数换算 Trace/h、预计版本完成时间或实际加速比。已知差异不影响确定性分析结果、统计口径或缓存版本。

## 集群只读观测（2026-10-15）

ClusterMonitorPort.snapshot(after,limit) 返回有界节点分页、注册／在线／隔离数量、节点 Worker 额度与未释放 grant、最多八条当前工作身份，以及心跳和整机遥测。只读查询不解析 Trace，不创建任务，不裁决工作单元或释放容量。多语句投影是运行观测而非冻结统计快照，不能用于业务预算或结果发布。

runtime_node_heartbeat 与调度 node／grant 分离：仅登记节点时显示 unknown；NodeHeartbeat 在真实 Temporal Worker 运行上下文中约十秒上报一次，超过四十五秒显示 offline，隔离优先，心跳不能解除隔离。CPU／整机内存／网络收发与预约额度明确分开，网络包括同机其他流量，不等于 Trace 传输速度；首个速率样本或采集失败显示未采集，不能填零。遥测失败不阻止存活心跳。失联或租约过期仍保留未释放资源，需原停止证明流程处置。

GET /api/workbench/v1/cluster/nodes 需要登录，参数 limit=1..100、after 最多 256 字符。响应不包含请求配置、对象引用、凭据或原始路径。控制台左侧独立集群监控页，按当前分页自动刷新，失败标示过期，不把旧遥测当新值。未接入明确 configured=false，不伪造本机计算节点或将 Agent 槽位混为节点。

启动组合入口可通过服务进程环境变量 PERFSAGE_CLUSTER_MONITOR_DSN 接入同一 P4 PostgreSQL；只读连接默认三秒连接／语句超时，不在 Web 端初始化或迁移表，不输出 DSN 到浏览器。应使用仅能读取 runtime 节点／grant／unit 元数据的数据库账号。节点数据库初始化和 Worker 注册仍由 P4 部署完成；未安装驱动、表未部署或数据库不可达时返回通用 503，不泄露连接详情。本能力不代表生产任务调度已切换到集群。

## 正常剪枝不产生报告顶部提示（2026-10-15）

目标完整检测后无丢帧时，继续跳过目标根因深查，不因正常剪枝在报告顶部注入范围提示；双组对比的基线仍须全量检测。analysis_pruning、覆盖计数、历史部分测量不能作全量比较的统计语义仍保留，不将未知值改成零。targets_detection_unconfirmed 仍显示检测证据不足告警，不能把检测失败当成确认无丢帧。静默展示不授权缩减检测范围。

## 多用例任务范围（2026-10-15）

AnalysisRequest 增加可选 test_case_names 非空字符串数组，去重前发现重复、空值、错误类型、未知名称或同时包含旧标量 test_case_name 时拒绝。服务端将数组按名称排序后冻结，选择顺序不改变幂等身份；缺少两个字段表示分析全部。历史标量任务按单元素集合解释，继续支持恢复、重跑及旧客户端。selected_cases 是输入选择共用契约，不改变 Trace 内部 test_case_name 事实或根因规则，因此仍属于 Python 输入接入和编排职责。

多个数据集必须各自拥有全部所选名称；选择包含每个用例的所有执行。前端多选框只展示共同用例，不选表示全部。版本延迟下载、已有覆盖复用、VersionSourceLifecycle 计划、共享目录清单筛选、worker 配额、预备操作范围、启动／Trace／时间窗入口及任务详情均使用同一集合。辅助资源继续按原目录范围复用，未选择用例的 Trace 不下载或提交，version_materialized_cases 按集合覆盖判断而非把子集误认为全量。自然语言参数允许显式 test_case_names，并保留旧单选参数。

## 版本 HTTP 大型映射下载（2026-10-15）

版本路径及直接 HTTP 链接复用 version_path_downloads.download_url 的流式传输。建联（含 HTTPS 握手）最多 min(60, 下载总预算) 秒；连接完成后，等待服务端生成文件并返回响应头受剩余下载总预算约束，不受响应体 60 秒空闲限制。取得响应头后将同一 socket 切换到 min(60, 剩余总预算) 秒读取超时，持续收到响应体片段会刷新应用层空闲计时，不以文件大小或传输超过一分钟取消；总预算仍从请求开始计算。保留代理禁用、重定向拒绝、TLS 验证、取消检查、容量、长度和 SHA256 校验。此为 Python 网络接入职责，不迁入 C++。

## 共享目录准备与扫描进度（2026-10-15）

目录扫描属于 Python 输入 IO。`input_scan.scan_input(path, workers, cancelled, report)` 使用最多 workers 个线程并发扫描目录，清单仍按原目录字典顺序发布。复用一次不跟随链接的文件属性读取完成发现阶段的类型、大小、属性身份检查：Unix 复用 DirEntry.stat，Windows 使用一次 os.stat 取得完整设备号和文件号，不能使用缺少这些字段的 DirEntry.stat。目录下降前及枚举后验证属性，准备与分析仍重新授权路径并检查身份，不跨阶段缓存安全决策。不可变原始 Trace 身份验证后没有内容读取，不再紧接一次重复 stat；内容读取路径保留读后校验。

`execution_progress` 在 input_discovery 阶段输出 found_operations、found_inode、found_sys：按已通过路径/常规文件准入的 `side + kind + 规范绝对路径` 计唯一已找到文件，多来源累计；target/baseline 各计，重叠目录和同文件的重复选择不加倍。该显示计数不去重或丢弃不同 root/context/selection_root 的清单条目，最终处理项数仍以清单 entries 为准。辅助格式/工具解析发生于后续阶段，发现数不表示其内容已验证。重试完整/冻结清单不重扫或重放增加发现数。回调只在协调线程触发且保持节流；scanned_directories、scanned_files 只用于诊断日志，不再投影到前端计数。发现阶段没有可信总数，前端展示三类累计数量，不展示扫描文件数、百分比或剩余时间。保留取消、CIFS OSError 可重试、目录变更拒绝及未完成清单不发布约定。

共享 root_id 的目录 trace 准备，原始 Trace 仍只接受直属 hitrace 的 .sys，inode 沿既有识别与目录绑定。操作文件扩展为所选目录内任意非忽略路径的 `用例名_stepinfo.txt`（仅后缀大小写不敏感，前缀非空），不接受其他 TXT、压缩后缀或 StepInfo 派生格式。`attach_inventory` 按文件名去掉末尾 `_stepinfo.txt` 后的完整用例名，与原始 `用例名_执行ID/hitrace` 身份精确匹配，在 side、root_id、selection_root、context_key 内建立索引，保留全部匹配文件并稳定去重路径。候选操作文件可以跨用例兄弟目录集中存放；文件名不提供执行 ID，各执行仍独立请求工具并按返回用例名与执行 ID 校验。名称匹配优先；没有匹配时保留原用例直属 casesteptime 与显式旧辅助输入兼容，不能将集中目录中其他用例的命名 TXT 通过祖先目录回退借给当前用例。过滤仍发生在 leaf stat、哈希、读取和登记之前，保留忽略目录、授权、禁止链接、前后指纹、配额、取消和排序。已冻结清单不自动重扫，版本 context_key 分组、跨语言接口、时钟／C++ 帧匹配、统计口径和缓存版本不变。

准备阶段诊断复用现有 worker stderr → store.root/logs/job-attempt.log，不新增日志目录或后台线程，不调整全服务日志等级。worker input_preparation 记录 job/attempt/dataset 身份；input_discovery、input_hash/input_identity、operation_sequence、scope_catalog、inode_mapping、input_registration 记录开始/结束与 monotonic elapsed_s，现有轮询/数据处理点约5秒限频进展。阻塞的单次 OS 调用期间不伪造进展。日志共用已计算三类计数，附内部忽略/路径过滤/重复选择汇总、worker数、basename、缓存与失败/取消代码；不输出 Trace 内容、URL 查询参数或完整配置。collect 的可选 on_progress 只观察已有 future 的等待/完成，不改变操作规则、预算和返回顺序。

## 鸿蒙 VSync 交付周期与完整窗口图（2026-10-15）

CompThread 帧仅由 `commitlayers rate:` 完整 B/E 点位识别，大小写兼容；同名辅助 CommitLayers 点位不能成为合成帧。保持原精确应用身份和反向链路，CompThread 的完整帧范围参与共同根因规则。Python 只编码应用／RenderThread 就绪时间、匹配 CompThread、前后 present 锚点及来源 marker；DeliveryCycle ABI 1 在 C++ 判定是否跨越两个实际观测的鸿蒙 RS VSync。卓易通不以 Android 帧率或固定毫秒数判长帧，也不按 `rate` 插值缺失信号。

VSync 按 CompThread 的进程和 vsyncId 确认唯一 RS 接收线程，在对应 present 锚点间收集该流实际观测。有 `now:` 时使用纳秒信号时间；否则只作为 RS 接收回调的观测时刻并明确标记 `rs_receive_callback`，不能称为硬件 VSync 时间。多流歧义、跨时钟、缺少 VSync／关联或生产者晚于消费者完成等矛盾事实不进入确定性单帧路径。候选阶段和整条交付链须在前两个机会到来时仍未就绪；已经排队的旧 Buffer 不能仅凭应用到 present 的总延迟判为应用长帧。就绪恰好等于 VSync 时不算错过该信号。present 等待返回仍是上界，时间顺序关联不提升为已证明同 Buffer 因果。输出保存来源、错过次数、阶段位及就绪时刻，结论名称不携带数字。

DeliveryCycle ABI 1 借用 int64 的 N×10 阶段列、UTF-8 CompThread 点位名与 FenceMarker catalogue，返回首个代表帧索引及 N×6 的时钟类型／错过次数／阶段位／名义周期／首个机会／就绪时刻。相同 RS 流的同一 vsyncId 只计一次，优先信号时间戳；同身份的两个信号时间戳冲突时该流不准入。整批验证后才写输出，非法兄弟不写部分结果。Python 不重算这些决策，也没有静默固定时长回退；普通 AOSP 窗口仍沿用原有规则。原生 gap inventory 只描述呈现间隔，不再按某个 slice 的持续时间另行判长帧；反向链入口显式提供原始时钟事实，共用 DeliveryCycle。

长帧和多短帧均取整个观测窗口，保留已选帧及前序调查的有界上下文；每个必需线程只查询同一完整范围，不复制整份 Trace。主要顺序为应用主线程、RenderThread、CompThread、present fence，其他因果线程随后按需绘制。`selection_events` 是命中应用帧和异常 present fence 的独立定位标记，前端用青色虚线；`evidence_events` 仅表示编号结论证据，使用原彩色实线。两种标记可同时出现在同一事件，不能相互替代、冒充根因编号或把正常 fence 当异常。图像来源为 `fence_window_cohort`，前端不再用唤醒关系重排这四类线程。普通帧和启动保持既有选择语义，冻结基线不更新。

设计依据：[AOSP FrameTimeline](https://android.googlesource.com/platform/external/perfetto/+/refs/heads/master/docs/data-sources/frametimeline.md) 区分预期／实际交付、应用 deadline、合成 deadline 和 BufferStuffing；[AOSP BufferQueue](https://source.android.com/docs/core/graphics/arch-bq-gralloc) 描述生产者提交、消费者获取和 fence 同步。鸿蒙信号判定为本次用户指定的平台规则，不能把 Android deadline 直接移植为鸿蒙事实。

## 确定性与补充结论的统一合并（2026-10-15）

RuleEngine.merge_conclusions 通过 ConclusionMerge ABI 4 接收统一机制 ID、只读标题、归属类型、因果身份、标签身份及紧凑 Trace marker 引用；C++ 返回首个 owner、合并动作与规范 ID 的来源位置。未知占位标题不参与确定结论的归并组，避免吞掉已支持结论；具体首根因仍保留。根因 ID 的唯一别名注册表在 C++，确定性、scheduler_state 包装及补充机制共享。blocker_ 只表达来源，不能产生另一组公开根因 ID；原内部 ID 变更时保存在 original_root_cause_id。Java 锁按 java_monitor、art_runtime_lock、mixed_java_locks 区分机制，具体 lock_group 与事件保留为证据。

去重键为单帧内的规范 root_cause_id，不再包含 scope、线程、请求、锁组或完整证据身份。frame_thread 表示当前主线程、已匹配 RenderThread／CompThread；blocking_dependency 表示阻塞这些线程的上游依赖，未知关联为 unresolved。Python 只装配实际身份，C++ 判定归属并统一归并；不把邻近线程猜为阻塞来源。同 ID 的多个归属／线程／请求／锁位置全部保留在详情、root_cause_scopes、root_cause_thread_ids 等字段，不重复输出结论。归并标签不证明不同事实属于同一事件，不补全缺失证据或升级原结论可信度；不完整 marker 与冲突请求元数据不能禁用同 ID 去重。模型候选仍不混入确定性结论。通用机制升级后 C++ 再收敛新出现的相同 ID，最终 owner 扁平指向最早条目；不同帧独立处理。

通用高负载首根因已覆盖的同一组调用，可以抑制 trace_mechanism、deterministic_explanation 或 trace_interval_work 的粗略复述；新增网络、GC、等待或状态因果调查不作为粗略复述。既有列表和新补充列表在 append_explanations 的同一组合点处理，普通帧、窗口、启动共用；逐帧复述筛选也批量委托同一 C++ 规则，不保留另一套 Python 子集判断。

Python 恢复原始条目：首条名称、顺序和已计影响不被覆盖，同一事件的多种测量不相加。公开 ID 按用户要求统一；通用 function_load 被同组确切调用的具体机制证实时可采用该机制的规范 ID，保留原始标题。合并后的证据文本、原始 marker、锁事件和引用稳定去重，额外测量、线程／请求身份及机制细节保存在 merged_explanations；重复执行必须幂等且不得修改输入。C++ 整批验证后才发布 owner／action／canonical source，非法兄弟不写任何输出。新库缺少 ABI 时要求重新构建，不增加静默规则回退或公共配置。此为用户要求的去重与公开 ID 归一变化，不重生成冻结基线，不改变内部求解分支和统计测量。

## 窗口 Fence 的 CompThread 联合事实（2026-10-15）

FrameComposition ABI 1 在不可变 marker catalogue 上复用原反向链路，注册应用帧到 CompThread CommitLayers 的数值关联；每帧键为 thread_id、完整 start_ns、end_ns。查询复用 ScopePlanner 的精确身份和重复输入拒绝语义，同一帧关联多个不同合成标记时不选择其一；缺失链路不猜测近邻。原生索引独立拥有数字，不借用 Python 缓冲，可并发只读；FactQueryIndex 按 catalogue 代际和平台拥有索引，恢复时重新注册，不运输句柄。无当前 ABI 时明确要求重建原生库。

窗口输入把已确认的 CompThread 范围交给既有 compose_frame_scope，与主线程和 RenderThread 共用一次联合事实装配及根因规则。CompThread 取当前匹配 CommitLayers 的完整半开区间，可晚于应用绘制结束，不改变应用帧身份与页面帧数；函数和父节点继续按线程／片段命名空间隔离。线程调度、优先级、阻塞和 Binder 证据保留各自身份，设备频率在完整联合时间范围只查询和使用一份。原主线程／RenderThread 交接扣除保持，不能把 CompThread 的时间误扣为应用线程等待。

这是明确新增的业务取证范围：CompThread 的工作可以参与当前帧根因选择，采用既有根因名称、顺序及阈值，不新增一套规则。全短帧窗口仍走多帧区间解释；缩略图显示匹配线程，CompThread 上的高负载标记留在其泳道，调度表分别显示参与者。普通帧、启动及未匹配窗口继续既有范围，冻结基线不重新生成。

## 当前整模块调查与裁决接口

Frame Engine ABI 11 在同次完整批次计算后返回五状态 Verdict：mechanism、实测贡献、supported、known。节点输入显式携带17类机制排除标志；C++ 决定函数负载、供给、优先级、锁／IO等待和递归依赖支持状态。Python 按原生 postorder 恢复函数、线程、证据、诊断和展示文字，不再次递归分析或选择状态根因。整帧节点与输出布局已改变，更新时必须重新构建 DLL／SO；旧库不能与新绑定混用。测量绑定 ABI 5、双帧 ABI 6 的组合能力还必须通过 Frame ABI 11 校验。

双帧生产路径只消费组合内核的候选贡献、主见证来源、最终排序及解释／未解释总量，不再调用旧分步测量、Python候选重算和二次裁决。主要结果以完整双侧事实为基础。用户授权的精简行为：无法编码的整帧明确输出 unsupported_scope；双帧无法完整提交或证据位置无法恢复时标记原因并沿既有目标帧路径展示，不重新启用旧 Python 求解器。未支持不能计作正常、充分解释或无问题。该行为变化不通过更新冻结基线掩盖。

## 窗口 Trace 下载并发（2026-10-14）

`window_inputs.acquire_traces` 不再设置独立的 16 workers 上限；接受正值 workers，执行池大小为配置值与去重后 Trace 数量中的较小值。工作台 Excel 下载沿用配置／调度分配值，窗口与启动入口沿用已有参数；不新增配置项，不改变 URL 去重、返回顺序、取消、缓存校验、单文件和总空间预算。此为输入下载的 Python 调度约束修正，不涉及 C++ 计算接口或根因规则。

同次获取中多个 URL 返回相同内容时，共享内容缓存目标的存在检查与发布在短临界区内完成，避免 Windows 并发替换竞争；网络读取与哈希仍并行，不形成下载并发上限。

## 按版本的帧操作关联诊断（2026-10-14）

`capture_name` 从数据库返回的 `file_path`（其次 `trace_path`，最后 `name`）取原始文件名；目录显示名称和下载后的资产哈希名不得充当采集时间来源。准备的操作覆盖增加 `status`，只复用成功目录；失败、未安装或部分状态须再次调用已配置的工具，不能投影为成功。旧调用方未提供 status 时保持兼容，成功但空目录不凭空创建操作。延迟 Trace 下载同样显式传递辅助工具目录。

范围选择规则和半开区间要求不变。逐观测新增 `operation_alignment` 诊断（仅在有操作目录或正式测试身份时）：`matched` 或 `unmatched`，后者区分目录空、来源不符、时钟缺失、超出范围、跨操作边界、时钟不确定性、歧义及用例身份缺失。诊断不能授权关联，也不能把候选操作算作已匹配。报告透传诊断，保持旧报告未标记输入的字段兼容。

运行日志按 `operation_download → operation_prepared → operation_catalog → operation_alignment → operation_report` 汇总下载、读取、身份过滤、时钟匹配和展示数量，不记录下载 URL、认证信息或完整操作内容。不得为诊断执行全量 Trace 读取或增加帧与操作的全量两两比较。输入／准备／日志／报告修复属于 Python 编排职责，不改变 C++ 根因规则及解析缓存版本。

## 当前修正：postAndWait 的工作归属（2026-10-14）

应用主线程完整 `postAndWait` 与唯一同进程、同帧号的 RenderThread 绘帧匹配时，C++ `perfsage_frame_handoff` 将帧区间划分为互不重叠的工作归属区间：交接之外属于主线程，交接之内属于 RenderThread。完整点位须处于唯一对应的主线程帧内；不通过邻近时间或函数同名推断关联。重叠交接先取并集，裁剪使用半开区间。无需重复要求两端 wakeup 记录齐全；明确的点位及帧关联作为交接事实，实际调度覆盖仍独立验证。

输入为借用的紧凑点位列 `start,end,complete,exact-main-frame`、UTF-8 名称及窗口端点；输出为 `owner,start,end`。0 表示成功，2 为无效输入，3 为输出容量不足，1 为内部异常。没有完整交接时输出为空，保留旧路径；不新增静默 Python 规则回退。查询端只对返回区间取证，不能叠加整段 RenderThread，也不能将缺失调度记录补成 Running 或使用已排除的主线程 Sleep 补齐。区间划分不等于根因证明。

`android_frame_scope.version=2`、`accounting=responsibility_path`、`ownership_intervals` 保存工作归属；`total_thread_duration_ns` 为责任路径时长，等于观测窗口时长。根因使用 `states_ns/unknown_ns` 及对应函数、资源、等待和场景事实；`frame_display_states_ns/frame_display_unknown_ns` 单独保留原主线程展示信息，帧号、时间范围、原始时序图不变。目标与基线使用同一规则，覆盖率分母不得使用主线程加渲染线程的累计时长。未标记的旧结果保持旧报告兼容；新结果的根因和影响量可能因重复等待被排除而变化，不重写历史结论或冻结基线。

类图提供结构，本契约提供行为。开发和替换实现必须同时遵守二者；性能优化不能以改变第一条根因、取证范围、优先级、预算或冻结基线作为代价。

## 当前修正：Fence 旧路径恢复与机制概览 V1（2026-10-14）

本节覆盖下文前两次 Fence 关联方案的运行入口。窗口恢复 37d6d51 之前的应用侧取证：长帧选择与 PresentFence 等待／信号前序帧关联。局部决策仍在 C++，不退回两套运行规则；perfsage_select_legacy_fence 借用帧四列和端点八列，输出八列（应用帧、间隔、锚点、时间语义、线程与最多两帧前序）。保持线程／显示流、Fence 序号连续性、刷新率变化、静止／主动限帧排除、等时跨线程歧义和信号／等待语义。端点顺序索引每流仅持有一份，Gap 借用索引，避免复制形成平方级内存。长帧继续联合精确帧号 RenderThread，短帧进入原序列和连续查询。不再调用 RS 逆链或主动系统线程扩展；真实阻塞依赖调查保持原规则。

新生成分析和窗口报告带 problem_aggregation_version=supported-mechanism-overview/1。缺标记的旧数据输出保持原契约。新版改变报告问题聚合与帧页结论顺序：所有已支持机制仍进入 compact problem_causes，概览只取每帧首条（该帧影响最大的已准入机制）去重成问题列表，帧页每个结论列表（单帧分析／目标帧根因、差异分析）按已量化影响时长降序并重新编号，帧证据图图例与事件编号同步该顺序；未量化和未确认的解释不提升为首条。统一机制 ID 与已知函数证据，不从自由文本或线程名推断同机制。Shader 编译别名归 shader_compile，等待机制保持独立，确定性首条结论名称不变；补充展示原文保存在 original_root_cause。mechanism_key 是报告内类别键，不是持久历史问题身份。

StatisticsProjector 的 perfsage_problem_impacts 接收六列（机制、原因、证据起止、实测量或 -1、精确区间标志），C++ 对相同机制、同一观测的可证明区间取并集并限于观测预算；不具完整区间证明时仅取实测贡献最大值作为保守下界，不累加重叠证据。输出每机制三列（量、精确、已量化）及主要机制位置。perfsage_problem_totals 接收机制／观测／量／精确四列和 exclusive 标志，按观测身份去重、累计、记录未知并排序；exclusive 只保留每观测最大正已量化量，故分布不重复计数。量是机制观测贡献，不代表优化收益或干预证明。

原 core_issues 和 root_cause_distribution 保留在 primary_core_issues／primary_root_cause_distribution；默认概览改用每帧首条问题和独占已量化主要机制分布。原全局确认、解释和未检查账本不改，未知不转正常。LLM 候选、仅关联线程解释和未支持记录不进入确认量；预测收益不当实测耗时。紧凑报告摘要保留问题量和区间头部，不重新读取全部事实。两项原生统计符号及旧 Fence 符号纳入 doctor；部署需重编译，事实缓存版本不变。

## 当前窗口 Fence 入口：应用帧为主，链路为附加证据（2026-10-14）

本节覆盖下文历史端点方案的运行入口。Fence 倒序链路只定位应用帧范围；该范围交给原应用标记长帧／多短帧选择（perfsage_select_application_window）和原有忙碌间隔、连续区间查询。没有链路时按原应用标记查找，不以关联失败降低已找到帧的状态。主线程与 RenderThread 继续通过共同精确帧号的联合事实路径分析，已有第一条根因、顺序和统计不变。新链不再决定长短帧模式、不重新按各线程端点间隔排行主根因，也不以新覆盖率门槛否定原结果。

可选链路通过 perfsage_match_application_frames 关联已经选中的应用帧。输入双方为三列 int64（同一 Trace 内 TID、实际帧开始、实际帧结束），输出每条链所属帧索引；只接受完整身份相等，重复选择身份、错线程和相邻时间均不关联。C++ 负责匹配，Python 只装配查询和证据。卓易通仍从 CompThread 直接关联 AOSP，跳过 RS 两线程；其他平台沿原已证明关系。长帧的其他关联线程在其实际标记范围取证并走共同根因规则；短帧只追加浅层图证据，不触发单短帧根因分析。无关联时不查询额外线程。

AnalyzedCandidates.related_details 与主 details 分开借用有界结果，默认空列表，旧调用兼容；发布为 related_thread_analysis，合并到同一帧页的图和追加解释，不新增观测数或确认影响。associated_thread 解释只追加，报告的原未明确主结论也不被它替换；重复发布按解释身份去重。不复制整个 Trace，不将附加事实重复塞入 frame_decision。原生库新增匹配符号且 doctor 验证，部署须重新编译；ABI 6 原布局保持不变。冻结基线、已发布报告及事实缓存版本不修改。

## 当前修正：Fence 反向定位分析范围（2026-10-15）

本节覆盖上节的找帧范围来源。先由同一 CompThread 上相邻 PresentFence 端点筛选异常间隔，鸿蒙使用已观测信号而非按标称刷新率合成信号。锚点优先按输入窗口起止之前开始时间最晚的 Fence 选取；输入覆盖整段历史而起点前无 Fence 时，沿用所选异常间隔端点作为定位参考。通过 Fence ID 找所属 CommitLayers，优先使用不晚于回调开始的有效 now: 信号时刻（缺失时使用回调开始），取在其之前最近开始的应用帧，并要求该帧在关联 Fence 返回前完成。允许 doFrame 与延迟执行的合成回调短暂重叠，不以必须先结束为条件。终端应用帧确定后，前端只在同一应用线程回溯，最早不得越过起始锚更前两次 Fence 的结束；超过该界仍无前端应用帧时，保留终端帧并从该 Fence 结束开始分析。存在前端帧则从其开始取范围，右端是终端应用帧结束，不把更早应用帧或更晚帧混入候选。

perfsage_fence_application_range ABI 2 借用共享标记目录及四列应用帧（线程、开始、结束、完整）；十二列返回状态、起点帧、终点帧、范围起止、起点／终点 Fence、起点／终点合成帧、间隔起止及回溯下限 Fence 位置。状态 0 允许起点帧缺失但有真实下限，3 表示终端帧缺失或无可靠起点边界，其他状态沿用原约定。只有状态 0 替换范围，来源及下限记录在 frame_decision.frame_scope；没有实际历史 Fence 时不伪造它的结束点。Fence Chain ABI 6 与 24 列反向链布局不变，关联指纹升级 fence-association/3-bounded-producer-range；doctor 要求新符号与 ABI，旧库明确要求重编译。既有修改中的 transaction identity／可选 rate 支持保留，不恢复其他暂停任务，不重生成冻结基线。

perfsage_busy_frame_scope 是共用忙碌帧前区间准入计算：输入实际前帧结束／Fence 下限、绘帧边界、阈值、原长帧标志、活跃状态时长和调用片段。Python 只查询边界内的事实并装配，C++ 判断忙碌／阻塞及范围扩展；纯 Sleep 不制造长帧。鸿蒙的送显信号分支不得覆盖随后已证实的忙碌帧前长帧，帧前加 doFrame 一起进入原共享根因引擎。无精确匹配 RenderThread 时，仅分析主线程；匹配 RenderThread 时沿既有组合点加入 RenderThread 和关联 CompThread。图可保留区间上下文，但不将邻近线程当成当前帧根因。反推范围已含帧前工作时，不再从更早应用帧发起独立越界取证。

perfsage_window_submissions 统一多短帧送显分类：输入依次排列的实际应用帧提交状态、归属及渲染线程存在性，原生返回未知／应用未送显／前序帧未送显／有提交。末帧已提交且前序有未提交帧才能给出“前序帧未送显”；末帧未提交单独归为“应用未送显”，具体缺失 RenderThread 放在证据。长帧分支不返回这两类解释，不拿提交事件证明硬件实际呈现。报告、兜底与序列证据消费同一结果，结论名不带数字；原非窗口分析与原始根因决策不变。

## 公共类型与存储边界

### 统一资源测量

合并双帧 ABI 6 在原请求末尾增加五个 primary_mechanisms 输出，-2 为未调查、-1 为主见证不足，其余沿用内核机制代码；只在完整候选和裁决成功后交付。Python 按状态核对机制来源及候选数量，匹配时直接恢复原 candidate_rows 的贡献和上界，不重新计算等待贡献／GC毫秒换算，不重新拼表核对数值。旧_same_candidate_rows重打包实现删除，没有新增原生调用。

来源或数量不对应时保留原完整调查投影和裁决路径，先恢复调查次序／诊断记账再处理，不能混用部分对应的槽位。原始事实、机制排除、第一条根因、状态顺序、基线保守上界与贡献封顶保持。零阻塞贡献沿原 wait_impact 约定取当前分支观测量；上游仅优先级不足的结论不伪造等待贡献，优先级反转／调度等待的原替换仍保持。整帧ABI 10、测量绑定ABI 5、准入ABI 2及缓存版本不变；绑定与doctor要求合并ABI 6，部署需重编译。

Pair Admission ABI 2 的 perfsage_plan_pairs 接收每对 20 列：目标／基线原始起止时间、两侧覆盖范围（-1 使用本侧时长）、未知时长、排除／身份歧义标志及两侧五状态量。一次返回 21 列：原状态、分支次序、选择集合与阈值 13 列，加总时长差、五状态差及两侧时长。支持域保留精确整数与半开区间，全部验证及计算成功后才交付整个批次；非法兄弟不能留下部分输出。Python 的边界检查仍负责选择既定可表示域，不重算调查差值。

准入头部随本次双帧调查复用到测量投影和候选整理；范围与指标身份保持原字段，缺失状态不新增公开键。未支持数据仍使用既定完整参考域。原生旧 18／13 布局已替换，没有第二套旧内核实现；绑定与 doctor 校验 ABI 2，旧库不得按新布局调用，部署需重编译。整帧 ABI 10、测量绑定 ABI 5、事实缓存和分析规则版本不变；后续合并双帧 ABI 6 见上文。本次仅覆盖准入与头部差值，不能据此称完整分析一次调用已完成。

双帧调查消费原批量内核调用已经生成的首分支投影，不再重新进入整帧分析入口生成相同结论。该投影只属于本次私有 pair view，绑定原整帧作用域身份和选中状态；约束、策略或比较身份变化时不能复用。依赖节点仍生成完整结论，其他正增量状态仍按原顺序调查。投影不写入原观察、持久事实或跨请求缓存；候选核对、预算、最终裁决和不足证据回退保持。没有增加原生 ABI 或额外内核调用。

Sleep源计划的所有已选区间通过perfsage_blocked_leaves_many一次定位阻塞函数。相同作用域的节点索引、非栈包装穿透、子区间并集、祖先深度和Binder父节点仅准备一次；每个区间仍按独占覆盖、深度、开始时间和原名称次序选择，完全相同分数保留原行次序。半开边界、不完整调用的原定位语义和缺父节点结果保持。Python只恢复原行ID及标签；blocked_leaf单区间接口委托同一批量实现，旧perfsage_blocked_leaf原生符号删除。不支持区间独立保留原参考，不影响可表示兄弟；无新取证范围或预算，所有输入验证后才交付结果，部署需重编译。

没有原生列所有者的上游合并函数，符合单线程、唯一且非空节点身份、规范名称和精确整数时间域时，使用既有函数作用域装配一次，不逐等待区间重新解码。缺失或重复身份、混合线程、浮点时间和非规范名称保留既定参考域；不得为进入原生路径改写事实身份。临时列仅属本次调用，不建立跨请求缓存或修改输入。

已退役的私有单对包装_project_pair_measurement与_resource_delta不再提供；单对业务委托measure_pair／measure_pairs有界路径，完整预计算结果由共用批量投影恢复，不建立旧名兼容转发。资源统计行为验证使用实际measure_pair入口。仓库构建只保留scripts/build_vnext_native.py直接委托正式build_native模块，旧build_interval_ops.py转发删除；安装构建命令与原参数保持。

不相交阻塞区间的事实合并通过perfsage_merge_fact_numbers一次提交(slot,operation,a,b,c,lexical_rank,order_kind)七列。C++按槽位执行有溢出检查的三轴求和或最大值，优先级按时长降序及原str身份次序、竞争线程按Running降序及原TID次序；相等时保持输入次序，全部验证后才发布。Python负责槽位身份与原函数／父节点重编号、证据列表装配和标签恢复，不重复执行这些求和与数值排序。竞争线程的展示元数据采用第一条原记录；缺字段及等价Running回退口径不变。无法表示的整数或TID类型沿既定精确参考域处理，不截断。此为上游事实准备组合点，不改变等待链查询、区间、预算或缓存版本。

Running 阻塞线程没有后续 Sleep 调查时，事实合并直接借用已准备的最终函数身份视图，不构造马上被覆盖的中间函数树。含 Sleep 的线程仍保留前置身份视图并继续原等待链，不能借去重停止调查。最终 call_identity、父节点命名空间、原行顺序及数字列组合不变；输入不可变，准备后的视图由本次调查拥有。此为 Python 业务身份装配去重，数值合并仍使用同一 C++ 入口，未新增计算规则或原生 ABI。

InvestigationRuntime的分发视图只移除展示／恢复对象frame_trace、frame_trace_window、frame_timeline及continuation；分析事实保持原字段和值，不深复制函数／资源列。该视图只供计算分发使用，不替换父进程观察记录、报告证据或缓存身份。普通根因、双帧目标和基线使用同一过滤边界；可序列化性不是删减分析证据的理由。

调查计算使用运行所有者的有界线程池，每批最多8个窗口，活动批数不超过当前执行的capacity。C++数值计算经CDLL释放GIL，帧事实不再跨调查子进程序列化；输出仍按输入位置恢复，缓存提交、预算和发布仍由调用方处理。每次MechanismFacts调用拥有独立函数列表头及测量描述符，借用不可变记录与数值列；不能原地修改源记录、共享列或释放其他调用的拥有者。取消检查、错误传播和运行结束等待计算退出保留，线程池不负责停止外部解析工具。

Python fact_summaries作为群组测量的窄装配入口，输入事实作用域迭代器，返回按同一输入次序对应的函数摘要及资源摘要两列。每批最多8个作用域，函数与资源共用一次既有统一测量调用；异常域仍使用既定参考计算，不引入另一套规则、预算或持久版本。群组后续统计保持原口径，不把此测量合并宣称为全部群组统计已经迁入内核。

双帧测量投影共用perfsage_pair_measurement_deltas：借用每行目标／基线的calls、Running、wall、exclusive Running八列，返回四列整数差值及各独立函数分组的影响顺序。按max(Running增量,wall增量)降序，相等保持已按名称排列的输入次序。资源整数差值同批提交、不参与函数排序；排序范围互不重叠，全部减法和范围校验完成后才发布。int64越界沿既定精确参考域处理，不截断。Python只装配名称／分组和恢复证据字段，普通双帧与合并双帧共用此批量投影；频率标量、帧头差值及完整源会话仍按当前接口处理，不宣称一次调用已完成全部整帧调查。

core.measure_analysis_scopes默认保持原两列标签结果。仅内部双帧调用选择with_columns时追加不可变函数测量列，并延迟新作用域的函数字典投影；此时对应函数标签结果可为None，由测量列恢复最终比较字段。列的拥有者随Prepared作用域／NumPy数组保留，不产生跨进程句柄。合并帧直接借用既有同批测量列，普通测量借用同一个measurement_columns组合点；删除重复列提取包装及逐对投影回调，不先展开函数字典再编码。

测量帧绑定ABI 5包含comparison_rows、comparison_deltas及comparison_order三个调用方缓冲，按原links名称顺序返回目标／基线四轴、差值及影响排序。resource_links／resource_count三列映射双侧已测量汇总槽位及中断标记，-1表示该侧无该键且使用原零基值；resource_differences返回有溢出检查的整数差值。C++从中断标记行绑定原Running调查的interrupt_deltas，不在Python预计算；名称归一化后的后值覆盖和原正增量判定不变。合并双帧ABI 5在同次测量／根因调用内完成这些输出，最终函数见证复用comparison_order，不再单独排序。Python只恢复函数和资源比较字段，不重新拼装数值、提交差值或建立中间双侧资源字典。无调查分支及既定不支持数值域仍委托独立完整测量，不改变双侧基础统计。只有整个原生调用成功才消费缓冲，失败或取消不得发布部分比较；旧绑定库不按新布局调用，部署必须重编译。这是已支持原始双帧范围的同次比较，不表示所有递归事实交付已迁移。

合并双帧ABI 5的excluded轴为17项：原九项机制、priority_inversion，以及NETWORK_NAMES顺序的七项网络机制。阻塞线程主结论不足且未受身份／调度守卫排除时，C++读取同次网络机制输出，按原投影次序选择首个未被排除的支持项；不得以耗时重新排序或覆盖有效主结论。该网络贡献沿原等待依赖逐级取min，再按对应基线状态总量上界做保守差异裁决。网络标签、源行和区间由原投影恢复；无新查询、预算或缓存版本，旧ABI不按17项轴调用。

统一分析测量ABI 2的ResourceMeasurement追加aggregate_rows四列(slot,a,b,operation)、aggregate_count、aggregate_totals和aggregate_slots。operation 0累加a，1按来源顺序赋值a，2累加max(0,b-a)。竞争线程及阻塞调用按原文本身份合并，中断／空闲字段保持字符串键归一化后的后值覆盖；I/O保留原逐条时长求和口径。整数运算使用有溢出检查的int64，无法安全编码的输入委托既定精确参考域。资源总量及频率下标先在内核私有存储完成，全部函数测量成功后才写入调用方数组；Python只恢复标签和原频率标量类型，不新增逐帧统计调用。资源摘要仅附着本次测量的频率二元组，不进入持久事实或缓存身份；每次公开投影拥有自己的字典。

### 帧优先级选择

帧根因内核ABI 10的Aux直接借用target_priorities及blocker_priorities三列(duration,known,priority)，显式传入平台已解析的优先级语义和低优先级策略。priority_choices返回目标行、阻塞行、目标时长及最小时长。目标候选包含未知优先级行，阻塞候选只选择已知行；相等时长保留输入次序，阻塞候选为空时使用原target_scheduler_priority回退。目标比例门槛、阻塞贡献分类及双帧见证在同次帧计算中使用这些选择，Python只恢复原行和标签。旧预计算低时长、门槛及阻塞优先级时长字段删除；不以新增C++路径改变线程优先级的平台语义或公开输出。

ABI 10的Aux追加diagnostic_functions两列(stack,complete)与行数；完整标记沿用原complete及scheduler_coverage_complete默认语义，计数不去重调用、不排除Binder包装层。每个Output同次返回function_counts(同步栈函数数,完整同步栈函数数)及known_state_total。原计数范围不包含counter／async。BlockerEvidence仅借用已完成子节点的两个计数，展示不重新遍历函数，根因投影不重复求已知状态和；未执行子节点或既定参考域仍保持原完整诊断。原始函数、首根因、范围和预算不变；新增值不进入持久事实或缓存身份，部署需重编译。

### 官方供给列的源内复用

FactMaterializer.borrow_supply_columns 对应官方查询准备的可选源内借用。open_fact_index 的 reuse_supply 只共享已完成读取的频率／限频数值行，不共享 SQLite 连接。来源身份包含路径、大小、修改及创建时间；仍先验证官方 DB 依赖。标准公开事件、浮点CPU格式化、相等时间的行序、窗口前采样与限频携带语义不变，半途失败不发布部分行。供给行为仍由共用数值内核计算，不新增根因规则。

独立 Index 默认拥有并在关闭时清空自身列；借用 Index 关闭只结束本连接，缓存由源驻留所有者释放。SourceQueryRuntime 驱逐、release_idle 和结束释放源缓存；启动的独立调查副本复制小型缓存字典，仅借用已完成的不可变行元组，不共享连接、查询索引、事实水合状态或调查预算。未预热的列仍由各调查独立读取。新私有列只用于运行时，不改变持久事实／查询版本、查询范围、预算或输出。完整源会话仍需后续接管其他事实，不把这两类供给行的复用称作整个 KernelSession 完成。

### 官方 DB 的函数目录选择

select_functions 的输出保持原始记录字段、SQLite行ID、父身份、进程归属及按时间／ID的次序。无函数名索引的大目录可使用连接私有TEMP选择表完成一次取数；源DB始终只读。已有适用索引的DB保持已验证的查询计划，不能用调用数下降掩盖变慢。重复键的原IN分组多重性、非字符串参数的绑定／错误及特殊排序规则不改。临时选择用私有savepoint，成功删除、异常回滚后释放，只恢复自身范围，不提交调用者的事务。公共事实接口、范围语义与缓存版本不变。

### 给定窗口的 Fence 反向链路

这是用户指定的分析范围变更，不是输出不变的结构重构。窗口采用半开区间，CompThread_ 按 CommitLayers 的结束时间是否落在 `[start,end)` 盘点，不以开始时间或重叠代替；未关联帧也保留在盘点中。关联出的应用帧可早于窗口开始，关联的 Fence 等待返回可晚于窗口结束；它们仍决定完整链路取证范围。缺少关联保留异常间隔及诊断，不用最近应用帧代替，不把没有覆盖证据写成无丢帧。

Fence Chain ABI 6 同步借用精简标记目录（原始行身份、父身份、纳秒范围、TID/PID、原始名称），每行返回 24 列：原有目录位置及六线程作用域，末两列为该 CompThread 的前一 Fence 端点和本次端点。前序端点从完整目录中获取，允许位于窗口之外；无前序或逆序端点保留未验证。鸿蒙的 CommitLayers、RSUniRenderThre Render、render_service ReceiveVsync 必须同进程、同 vsyncId，应用通过本次 RS 回调消费的 transactionFlag 精确关联。卓易通（platform=3）从 CompThread 直接回溯此前完成的 SurfaceFlinger 送显和提交，再以同进程 DrawFrames/doFrame 相同帧号关联；不依赖、不查询 render_service 和 RSUniRender。跨系统时间顺序边不宣称为 buffer 身份证明；相同时间的多归属和缺失帧号保留未确认。

相邻 CompThread 记录分别关联前后应用帧。关联点完整且属于同一物理线程时，C++ 为每个线程返回前一关联切片结束到当前关联切片结束的连续范围：主线程、RenderThread、SurfaceFlinger 和 CompThread 范围各自不同。应用側范围可早于 Fence 观测窗口，查询不裁剪到观测窗口；中间所有绘制及非绘制工作进入共用事实／根因引擎。RenderThread 在此路径独立查询，主线程不再重复联合同一渲染范围。典型长帧仅选重点代表，其他异常间隔仍全部取证；未证明前驱时保留已有链范围并使用原找帧兼容路径，不伪造前驱。取证范围与异常间隔分母独立保存，范围较早不是取证不足的理由。

同一 SurfaceFlinger 送显或同一应用 DrawFrame 被不同 RS vsync 回溯命中时，后续 RS 帧不再复用它作为新应用帧。重复使用检查覆盖窗口之外的先前记录，不能因窗口缩短而漏检。旧送显只保留为上下文；通过已有绘制、同帧号 RenderThread 与 Buffer 提交查询核对其后的应用工作，分别保留未绘制、未送显及提交后 RS 消费未确认的观测诊断，不伪造新的完整应用链。绘帧前忙碌间隔沿用已有准入；纯 Sleep 不扩大范围。

应用至合成/Fence 结束的阶段作用域排除上游与下游重复的等待时间。安卓应用主线程与精确帧号的 RenderThread 复用联合帧取证，不在 RenderThread 开始时裁掉仍并行运行的应用逻辑；既有 reducer 只排除已证实的直接等待。联合应用段、SurfaceFlinger、RS 主线程、RS 渲染、合成段按链路边界划分，所有阶段一次批量送入共用根因内核，阶段证据贡献裁剪与稳定排序也由 C++ 计算，Python 负责查询和文字投影。根因机制、名称规则及单阶段第一条规则保持共用；整链根因按有依据的影响时长降序，窗口统计只记一个观测，覆盖合成帧数保存在窗口详情。Fence 等待返回仍是硬件信号上界；缺少等待时只标记合成完成时间。此目录不保留整个 Trace 的函数或调度事实。

### 共享目录输入身份与准备进度

新准备的共享目录原始 `.sys/.ftrace/.systrace`，包括未配置 allowlist 的已注册兼容根，沿用 `immutable_shared/1` 文件身份（授权根/修订/side/路径及 stat 指纹），不在准备或提交阶段全文哈希或探测内容。该身份键不同于内容 SHA-256；使用时仍校验指纹和解析格式。原已配置 immutable 分支及已发布清单的校验身份保持，新模式不将旧内容摘要偷偷替换为属性键。辅助文件、普通上传和非原始格式继续原内容校验；根授权、取消、范围和解析预算不放宽。

输入发现和准备向既有任务 projection 上报 `execution_progress`（input_discovery/input_identity/input_hash、finished/total、unit=files）及 `current_file`，未知总数时不伪造百分比。哈希读取前强制更新当前文件，扫描/属性校验批内按0.5秒节流，阶段变更及最终进度必发；重试已发布清单也可观察。控制台列表和详情共用显示。发现/共享文件校验遇到 OSError 或授权路径的 input_unavailable 时以可重试错误终止，不能发布完整或部分成功；已冻结但未完成清单保留供恢复。Python 异常处理不能解除尚未返回的 Linux D 状态系统调用；本项减少准备阶段 CIFS 全文读取，不承诺消除所有挂载阻塞。

### 任务整体步骤投影

控制台把「当前阶段」投影为任务整体步骤：读路径 `job_progress.with_progress` 依 job 的 `request.kind` 与当前 `execution_progress.stage` 选中 `workbench/task_steps.py` 中的有序步骤表，补写 `step_index/step_total/step_label`。该投影只在读路径派生，不落库、不新增加载通道，`ProgressWriter`、`read_progress`、`save_projection` 与既有 `execution_progress` 字段语义不变。

步骤表按流水线家族划分：trace（分批路线把整块逐批工作折叠为一个步骤，避免每批回退）、startup、windows（fence-gap 同）与 prepare。家族以**实际观察到的阶段**判定，因为 `submit_source_plan` 把引擎 request 的 kind 冻结为 `trace`，版本/计划源运行一律走 trace 流水线，提交的分析类型不能代表实际路线；`parse` 被两个家族共用，按提交类型判定。只有报告「已完成 0 且无总数」的起始标记快照（如解析前的 `startup`）不推进步骤；`scope_catalog`/`import` 等不带计数的入口阶段照常定位，未列入任何表的阶段不产生步骤字段，控制台保留原有按阶段显示。

步骤表是静态有序清单：本次未执行的条件阶段会被跳过，分批块把解析到深入取证折叠为一步，因此整体百分比与「约剩」是按步骤数的估算，不是准确比例，也不构成期限。它是显示投影，不参与取证范围、优先级、预算与缓存判定。

### 丢帧版本任务的按用例输入生命周期

`submit_source_plan` 冻结源身份、版本/对象修订、大小/hash、用例执行归属、辅助文件及可选指标摘要，不要求原始 Trace 已在磁盘上。计划只含元数据；下载凭据与服务适配留在工作台。普通本地输入继续使用原文件快照校验。尚无原始 Trace 资产时，也通过共用辅助上下文组合点挂接已验证的 inode 映射；不重新调用操作或映射工具。

`BatchSourceLifecycle` 由运行组合入口注入，提供 `residency_limit`、`validate(sources)`、`acquire(sources, check)` 和 `release(sources)`。引擎不依赖工作台数据库或下载器。`VersionSourceLifecycle` 使用共用单对象传输实现，并保留版本快照、实际大小/hash、取消、attempt 和迟到发布栅栏。获取结果保持计划源身份及输入顺序。

现有用例执行调度器同时预留 Trace worker 和原始数据字节，直到有序消费并完成清理才归还；一个用例未占满 workers 时接纳后续执行，已就绪的预取仍占容量。未知大小采用上传上限保守预留；已知单用例超出容量在下载前拒绝。下载使用独立有界线程池，不能绕过调度器预先获取整批 Trace；磁盘容量不足时并发可低于 workers。当前项目其他托管资产计入驻留预算。

每用例结果检查点持久提交、查询借用者关闭后，先清理专属工作文件，再释放该用例版本原始资产。普通上传和共享目录输入不删除。删除与引用回收保留已观察内容身份；恢复复用有效检查点，无需重新下载已完成用例，未完成用例复验完成文件再补缺失对象。取消或失败不把尚未提交结果的文件当作完成回收。报告/结构化结果不得再次依赖已回收原始文件。

本次接通 `kind=trace` 的丢帧版本任务；启动和独立窗口任务保留其既有输入执行入口。共用根因、第一条结论、分析预算、取证范围与既有缓存版本不变。

| 类型或别名 | 定义与约束 |
| --- | --- |
| AnalysisRequest | 不可变请求；范围、两侧平台、模式、强度、版本与配置快照显式保存 |
| ObjectRef 与各种 Ref | 受访问域约束的持久对象定位；含校验和与 schema 版本，不含任意可直接执行路径 |
| HalfOpenInterval | int64 纳秒的 [start,end)，同一时钟域，空区间显式处理 |
| ThreadIdentity | source 身份、进程 incarnation、线程 incarnation；不能仅用 TID |
| CaseIdentity 与 SampleIdentity | 产品／构建／应用／用例／执行 ID／操作身份；缺失字段保持缺失 |
| SessionHandle | 所属进程内的带 generation 句柄；不可持久化或经 RPC 复用 |
| FactView | 会话内借用的只读紧凑列；无大型字典和完整树复制 |
| StateSourceView | 五类数值状态轴的只读进程内共享拥有者，独立消费者保留同一代际；不持久化或跨进程传递 |
| PreparedStateColumns | 每线程独立拥有的只读packed三列及延迟验证状态；退出态验证后省略，不属于持久事实字段 |
| WaitSourceView | 当前进程内共享五状态源并拥有唤醒索引的只读句柄，不持久化或跨进程传递 |
| RunningSourceView | 整源选中Running数值轴及前缀的进程内拥有者；不依赖原始packed列继续驻留 |
| ThreadObservationBatch | 紧凑块归约的线程首次观测及事件种类首次位置；保留输入来源与确定顺序 |
| AnalysisBatch | 有界 scope 与 pair 请求；每请求有稳定 ID、范围、平台语义、预算 |
| ResultBatchRef 与 CompletionRef | 持久批次清单；包含结果／测量／证据引用和质量，不传大型结果正文 |
| PolicyRef 与 VersionSet | 检测、解析、时钟、规则、匹配模型、知识和报告版本分别记录 |
| InvestigationBudget | 节点／深度／范围／工具次数／时间等；复用现有语义，不自行扩大 |
| GrantRef 与 WorkLease | 全局原子资源租约；owner、到期和单调 fence_epoch 防止旧 Worker 提交 |
| MeasurementCoverage | 每侧状态 measured／unmeasured／incompatible／invalid，包含测量来源、版本、覆盖范围与计数分母 |
| BudgetLedgerRef 与 BudgetSliceRef | 冻结计划及其分片；候选集合摘要、优先级、稳定顺序、预算、使用与退款记录持久化 |
| ResidentManifest 与 ReleaseReceipt | 当前驻留的列、索引、会话和本地副本的实际字节；资源释放有对应停止／关闭／删除凭证 |
| QuerySnapshotRef | 固定资产提交水位、修订选择、查询条件与访问域；报告、图表和导出共用 |
| ComponentVersionMap | 构建对应的组件集合；每组件包含仓库、commit／binary 版本、映射依据和已知状态 |
| ClaimValidationReceipts | 每项事实／机制／差异／收益主张的可执行条件、证据、结果和验证器版本 |

Ref 后缀不能一律替换为本机 Path。远端对象经基础设施适配后才获得 LocalReadLease；工作流状态里不保存活动文件描述符或原始数据。ListRef／Stream 的返回允许分页，不要求一次完整读取。

## 应用与准备

工作台数据展示提供 test_cases（确定的用例名称列表）；AnalysisRequest 可选 test_case_names（兼容旧 test_case_name），省略即原全量行为。名称以已冻结版本目录身份和准备事实确定，拒绝未知选择，不依赖显示标签猜测。所选用例包含其全部执行，多个数据集必须均包含全部所选用例。原版本选择/输入资产不变，任务按选择筛选下载和 Trace 提交，辅助资源仍按原范围复用；部分 Trace 已下载不代表版本全量已获取，version_materialized_cases 记录覆盖以支持后续其他用例或全量获取。选择参与请求幂等、恢复和任务详情，原分析规则及统计口径不变。

| 接口 | 前置条件与行为 | 失败与验证 |
| --- | --- | --- |
| AnalysisApplication.submit | 授权后冻结请求，以请求幂等键创建或获取任务；通过 WorkflowPort 启动，不在 HTTP 请求里完成解析 | 同键不同请求冲突；任务创建与启动通过持久意图协调，启动失败可重试 |
| cancel / resume | 取消是持久意图；恢复检查语义版本与检查点兼容性，不依赖浏览器状态 | 不兼容返回 engine_changed；不偷偷新建“恢复”任务 |
| InputPreparationPort.prepare | 流式过滤非 Trace 与非必要辅助文件，输出完整清单与 invalid_summary | 不因有少量无效输入就丢弃有效样本；不可读／授权／工具失败单独分类 |
| MetadataProviderPort | 共享目录与版本来源在解析前取得操作列表与 inode 映射；目录身份按最后一个下划线分解 | 无操作列表不能形成操作比较；无用例身份不能形成用例比较 |
| ClockAlignment | 文件名北京时间与首个有效内核事件建立受验证映射，外部日志使用自己的时钟映射 | 时间未知或误差过大不能强行关联，原始时间与映射依据同时保留 |

当前工作台 prepare 准入按规范化共享目录路径和数据集身份互斥，跨项目的同路径别名共用队列；同路径按提交顺序执行，不同路径与直接上传的文件可并发。直接上传不调用操作列表或 inode 适配器。同数据集重复准备不得同时发布；有存活进程的 recovery_required 继续占用路径。准备总槽位为 max(2, workers)，仍受全局内存及既有进程资源监控约束，不开放无界并发。该策略实现于调度器私有准入组合点，不改变 ResourceScheduler/InputPreparationPort 的接口签名和类关系。

## 运行 调度与发布

### 当前实现：进度脱离写库与并发容量统一（2026-10-14）

workbench.job_progress.ProgressWriter(root, job_id, attempt, channel) 只依赖受控目录，worker 与 monitor 各拥有独立原子 JSON 快照。线程内合并最新标量，同阶段至多每秒发布快照，阶段切换与结束刷新；下载字节回调和资源轮询不申请服务 SQLite 写事务。IO 或 JSON 编码失败保留待刷新值并节流告警，不使下载或分析失败。read_progress 和 with_progress 根据 job_id／attempt 读取当前快照，只合并白名单进度字段；不修改授权主体、workers 分配、请求、取消状态或恢复身份。monitor 不得用旧分析事件覆盖新的报告发布进度。终态读取持久记录，迟到的旧进度不覆盖终态；finish 和进程退出在已有状态事务中合并最终快照、登记 attempt 阶段。运行状态、取消意图、资产发布和恢复检查点仍是可靠数据库记录，下载完成每文件发布一次，实时进度不逐块或逐次轮询写库。

以部署 limits.workers 作为总 worker 容量。prepare 和 analysis 共用分配预算，按独立输入工作量、当前空闲额度及原公平顺序分配，不为单个任务另设固定下载上限。版本用例下载使用 allocated_workers；兼容准备下载、Trace 扫描、Excel 来源下载和本地操作工具也使用同一分配结果，移除固定 8／16 上限。旧 max_parse_workers 输入仍接受，但规范化为 workers，不再形成第二个容量开关。解析槽位来自 limits.workers；移除 Trace 大小乘 16 的预留估算、实际内存与预留的双重叠加及额外 90% 上限，按实际 USS、系统可用内存和 limits 的内存预算准入。此为用户授权的运行策略变化，更新相关行为断言；不是分析规则、事实预算或缓存版本的结构变更。

输入工作数少于额度时只启动实际需要的线程；共享目录同路径互斥、明确用例范围、配置中的内存／磁盘配额、取消／恢复和已有运行任务的冻结配置继续保持。不能为追求 32 workers 而扩大事实范围或允许预算超额。VersionSourceLifecycle 启动日志记录 trace_workers、download_workers、resident_bytes、sources，供区分未分配满、输入不足、存储预算与计算瓶颈，不把 worker 数翻倍当成端到端速度翻倍的证明。

### 当前实现：进程树内存口径（2026-10-14）

运行资源监控属于 Python runtime／infrastructure，不是 Trace 计算或根因内核。process_resources.sample_tree(pid, include_cpu=True) 共用于 ProcessTree.sample 和 parse_admission.memory_sample：逐进程调用 psutil.memory_full_info().uss，按 PID 去重并覆盖全部后代；USS 为独占驻留内存，RSS 保留为诊断量，不参与取消或准入。定义依据：[psutil 官方文档](https://psutil.readthedocs.io/en/stable/#psutil.Process.memory_full_info)。进程身份、已退出进程处理和所属进程树终止约定继续保留。

资源快照新增 uss_bytes、peak_uss_bytes、memory_metric='uss'、memory_sample_complete、unmeasured_processes；Scheduler 汇总 global_tree_uss_bytes，并以 USS 执行既有全局内存预算及新任务准入。stage_resources 单独追加 peak_uss_bytes 和 memory_metric，不将旧的 RSS 峰值改名或当成 USS。USS 无法读取时标记不完整，仍统计已知进程数和 CPU；不以 RSS 或虚拟／提交字节静默替代。此时 USS 是已测量下界，已知部分超过预算仍可证明超限，不能把不完整快照解释为零内存。解析准入的返回对仍为 (observed_bytes, available_bytes)，前者改为 USS。随后 workers 容量统一改造取消了预留估算与额外比例上限，解析槽位统一为 limits.workers；系统可用内存判断与取消约定保留，详见上节。

旧部署字段 max_tree_rss_bytes 保留以兼容现有配置，其运行预算口径现在为进程树 USS，默认值不变，仅用于准入和观测，不自动终止已运行任务。进程数继续覆盖 root 和全部后代：既有 max_task_processes 或 workers + max_parse_workers + 6，显式 0 继续表示不启用此限额，非整数／负数拒绝。Scheduler 在各平台按 process_count 执行取消与宽限期；Windows Job 继续约束进程数、禁止脱离并在关闭时终止所属树，不设置提交内存硬限制。未新增部署参数，不采用只看父进程的计量，不改变分析规则、缓存身份或首根因统计。

控制台 API 追加上述安全资源字段、global_tree_uss_bytes 与 memory_metric 诊断，并保留原 RSS 字段用于旧客户端。新内存超限提示说明任务独占内存超过服务配置的预算，不宣称机器物理内存已耗尽；旧任务没有口径字段时显示通用预算提示。进程数超限独立记为 process_count，不标成 memory。

1. AnalysisWorkflow 编排工作单元依赖与对象引用，不处理 Trace 数值。不要求所有执行 ID 同步进入下一阶段。
2. WorkPlanner 以 Trace 和准确业务身份规划，不用无效辅助文件数量充当 parse 分母。双侧基础测量来自权威外部指标、兼容历史资产或本轮检测；按目标问题选择的是深度取证范围，不是全部基线测量范围。
3. ResourceScheduler 使用部署的全局额度，原子预留解析／CPU／Agent 和驻留资源。不能每个任务各占满额度，也不能按一个固定任务数阻塞所有小任务。内核线程数计入同一 CPU 额度；租约超时不代表资源已经释放。
4. 同一来源的解析与取证复用有访问域和语义版本的身份。Worker 亲和优化不允许改变输出顺序、代表样本选择和调查预算。计算调度与预算分配分离，冻结计划后才执行对应深度工作。
5. Activity／Worker 至少一次执行，副作用靠幂等处理，不宣称端到端 exactly-once。重试只重试失效单元，不重复已提交完整批次。
6. PublicationService 先写不可变数据并校验，再在短事务里核对 owner/fence_epoch、请求版本、取消状态，提交资产清单与发布意图。PostgreSQL 提交记录裁决对外状态，Temporal 负责可靠推进；对象存储和数据库不能假装处于一个分布式事务。孤儿对象由回收器清理。
7. 终态 completed 在必需产物可读取之后产生。取消与发布并发时有唯一状态裁决，过期 Worker 的结果不得覆盖新 owner。终态取消不伪装成功，已提交产物按策略保留。
8. RetentionService 只删除系统管理对象，检查活跃读租约、引用及所有权。共享原件、用户指定输入和源码仓库永不由分析清理器删除。

任务状态为 accepted → preparing → queued/running → publishing → completed；partial、failed、cancelled 是有依据的终态，recovery_required 可恢复。stopping 表示取消传播期。部分无效 Trace 采用 completed 加 invalid_summary，只要剩余必需工作与发布成功；真实分析失败不能记成无效文件掩盖。

### 双侧基础测量与深度剪枝

比较模式对目标与基线分别建立 MeasurementCoverage。完整净差、改善数量、全局比例必须有双侧同口径的基础测量与有效分母。目标零丢帧而基线十次时，即使不深查基线，也必须保留基线异常并报告改善十次。

测量来源优先使用满足身份、范围与口径要求的权威外部指标、兼容历史测量，否则执行本轮检测。没有这些数据且无法完成检测时标记 unmeasured，不能当作零，也不能输出完整净差。剪枝记录说明跳过的是深度取证还是测量，不能混用。

轻量检测不意味着无需解析。官方工具可能仍需生成 DB 才能检测丢帧，该耗时计入总成本；只有已验证的等价快速入口才可免除。保持全量测量完整性后，避免基线深度调查和重复解析才是优化目标。

### 预算分配与执行顺序

不可变源的窗口查询覆盖记录与事实驻留分别管理。容量驱逐和阶段释放关闭事实列、索引及映射，但保留已成功查询的合并半开区间；再次查询按原覆盖并集重建，保持函数父子身份、成对资源事件和原查询次序。读取失败或取消不扩大已提交覆盖记录。覆盖记录只含小型区间元数据，不保留事实或调查结论，不改变持久缓存版本；不能因部署 workers 不同而丢弃历史覆盖并改变取证结果。

WorkPlanner 按冻结策略、范围和候选集合生成 BudgetLedger，记录 plan_revision、候选摘要、代表选择、排序依据和单元 budget_slice。不得按 Worker 完成顺序临时消耗全任务额度；同一工作单元的重试复用预算身份，原子记录使用量，不能重复扣账或再次获得完整额度。

依赖全局候选的选择必须先得到该集合，或通过稳定语义顺序消费、已验证的有界候选算法形成与参考路径一致的计划。新增等待不能成为无依据的全局屏障；采用哪种算法及与现有有序消费的等价性须回放验证。

迭代调查按轮次冻结新计划，轮次边界、剩余额度和退款条件明确。失败未执行的预算按策略重新分配，不能由重试速度决定。数量、节点、代表样本预算在不同并发与完成顺序下维持约定的取证集合；真实墙钟截止、取消和输入变化可能影响覆盖，必须显式记账，不承诺这些情况下结果绝对相同。

### 执行资源与驻留资源

| 资源 | 获得与持有 | 释放条件 |
| --- | --- | --- |
| CPU／解析槽位 | 原子 grant，覆盖 native 和工具子进程，不仅 Python 父进程 | 正常计算结束或确认进程树已停止；旧租约不得继续启动新工作 |
| 会话与索引内存 | 按实际驻留字节计量；工作单元结束可转为 resident grant | 会话／借用者关闭并确认内存释放，不能因计算结束自动归零 |
| 本地存储 | 下载、解析 DB、证据暂存按字节保留额度 | 管理对象删除且无读租约；最终资产有单独的保留策略 |

Worker 使用独立 watchdog，在单调停止期限前停止接收工作、传播 native 取消、终止所属工具进程树；宽限期届满仍运行则执行节点级隔离和强制终止。watchdog 不依赖被堵塞的 Python 业务线程。心跳续约须有服务端确认，本地期限带时钟与通信安全裕量。

失联节点进入隔离，未证明停止或释放的容量保持不可再分配。fence_epoch 只阻止提交，不证明计算停止；需要停机／进程停止凭证或可信节点监督确认后回收容量。隔离之外的健康节点可继续工作，不能伪称失联资源为空闲。

下载→解析、解析→取证、取证→结果各队列按待处理字节和驻留字节实施背压，计入已完成但未消费的结果；同时限制工作单元数量。超大单个输入需要显式拒绝、流式或分块策略，不能越过字节上限。

### PostgreSQL 状态裁决与幂等

业务任务和稳定工作单元的已提交记录是唯一对外权威；Temporal history 表示编排进度，不直接覆盖数据库终态。工作单元键包含任务、请求版本、语义单元与计划版本；尝试号不改变幂等键。进入重试时先读提交记录，相同键和摘要返回原引用，不重新发布；相同键不同摘要按冲突处理。

取消请求和发布在同一任务权威行上按事务顺序线性化。取消先提交时发布检查失败；产物提交先完成时保留已提交资产，取消只能阻止后续工作或最终发布，不删除已完成记录。任务已完成后拒绝将其改为 cancelled。工作单元成功不等同全任务 completed，最终报告提交同样检查请求版本和取消状态。

启动／取消信号使用同事务写入的持久意图与 outbox，投递可重复，接收幂等；外部通知失败不丢取消意图。报告、UI 和导出读取数据库提交与固定快照，不根据 Activity 确认是否到达裁决成功。

TaskRepository 和 ArtifactRepository 在该提交路径是同一 PostgreSQL 提交账本的窄接口，不分别维护两套“成功”标记。单元提交、资产清单、owner／请求／取消检查与 outbox 在一个短事务中原子生效；读取任一接口必须看到同一提交身份。发布日志和文件 IO 在事务外执行。

### 长任务故障隔离

业务任务不是一个必须存活八小时的计算进程。输入清单分页，阶段输出增量提交，工作单元有心跳和检查点；耗时解析按工具能力独立重试，不能虚构官方工具支持断点解析。单个 Worker／子进程退出不自动取消整批，也不使已提交结果失效。

退出码、信号、可用的 OOM／cgroup 事件、监督器原因、租约状态与最后检查点独立记录；无法确定原因标记 worker_lost，不猜测为超时或无效 Trace。检查 systemd／容器运行限制，业务时限、Activity 心跳与节点 watchdog 分开配置。中断只重跑未提交工作，反复失败隔离并按策略上限终止，不无限重试拖住任务。

## 多源事实与内核

DependencyInvestigator.plan_sleep_chain在Sleep源ABI 2中一次接收共享等待图、原始Sleep行位置、唤醒状态标志、作用域、祖先及预算。C++使用原始事件次序、最后根唤醒、贡献排序和区间合并规则，规划全部上游节点及所需事实区间，返回循环／深度／节点预算终止状态；不回调Python。元数据列依次为节点六列、剩余预算、请求五列(node,tid,start,end,profile)及节点请求范围(first,count)。profile 0至4对应固定五状态，5表示all；存在Sleep时请求all，主导状态仍按固定状态顺序稳定选择，单独返回供文字投影使用。Python不再选择请求类型或重建区间范围。Sleep源借用等待图，包装持有同一图到源释放，节点计划独立拥有输出并在事实查询前释放。源登记与原不可变事实代际一致；有来源顺序的区间索引保持原始状态位置，不能因排序丢掉source line，也不放宽原状态正时长校验。

Python把计划中的上游区间按节点及区间原次序交给一个query批次，再恢复函数名称、原证据和递归结果。query能力及参考叶子投影由事实组合入口显式注入，内核客户端不反向导入Trace管线的私有方法。返回数量须与请求数量一致，否则不发布部分链；失败不写回共享预算，成功后写回剩余额度。辅助机制事实仍由共用查询提供，此步骤不等于完整KernelSession一次接管所有机制。旧perfsage_sleep_requests回调ABI、ctypes回调和递归打包已删除；不支持域委托原窄事实参考，不重新实现决策。无持久结果字段、分析预算、缓存版本或第一条根因变化。

DifferenceInvestigator.plan_pair_admission_batch通过perfsage_plan_pairs接收每对18列原始头部：双侧墙钟时长、调度覆盖范围、未知时长、排除／身份歧义标志及双侧五状态。策略最小时长和比例显式传入；内核返回13列(status,count,order[5],selected[5],threshold)。固定状态顺序处理相等增量，联合帧覆盖使用total_thread_duration_ns；整批输入验证成功后才发布任何输出。阶段只提交有界头部，不访问函数、资源事实或已发布结论。保持排除、歧义、无劣化、无实质劣化、覆盖不足的原诊断优先级；准入后原始测量及根因仍由共同有界内核处理。此ABI不替代版本级双侧基础测量，目标早停仅限制深度取证。

Python等待链客户端唯一入口为analysis.sleep_source；旧analysis.sleep_requests模块删除，无兼容导出。事实管线直接注入新客户端，薄数字绑定与标签恢复不再经旧模块转发。有效行为测试随新入口维护；历史固定oracle只在本地验证工具中读取，不进入生产导入图。

DifferenceInvestigator.plan_function_candidates通过整帧ABI 9同一次根因请求接收名称组、原始独占Running增量、marker_complete缺失证明和当前阈值，输出原comparison位置的skip／incomplete／work及数值。包装前缀优先于不完整诊断，不完整诊断优先于增量阈值；重复名称、基线独有负增量、名称及候选次序保持。Python只按计划恢复原证据，仍校验全部原应校验的标记，不以最终被选中为过滤条件。候选阈值进入调用内缓存身份，返回数值在批次释放前投影为独立标量。无持久字段、预算、缓存版本或统计口径变化。整帧只认可ABI 9，原ABI不作为兼容编码；非原生域保留精确参考，不代表完整源会话已实现。

DifferenceInvestigator.reduce_candidate_batch使用裁决ABI 2，候选行携带state、原状态内位置、目标测量及基线上界，返回每个原候选的max(0,target-baseline)、状态证据选择和保守贡献裁决。已量化事实以baseline=0进入同一计算，不是另一种编码版本。signed-int64输入的正差溢出先验证并拒绝，负差不执行溢出减法；整个批次验证通过前不写任何输出，候选输出包括在内。Python只在句柄／数组有效期恢复原证据文字；不支持数值域继续精确参考。只认可ABI 2布局，ABI 1不被识别为当前能力；无预算、缓存版本或结论口径变化。当前等待／供给／GC贡献接通原始量，函数名称过滤及部分候选生成仍在Python，不代表完整KernelSession接管。

双帧compare_batch的支持域现通过配对整帧ABI 1（perfsage_analyze_paired_frames）合并双侧函数／资源测量、整帧根因、候选贡献与最终裁决。测量绑定保持包含resource_axes的ABI 2布局。测量缓冲、名称关联、原始节点、政策和预算一次借用；C++直接把独占Running／调用增量、已测叶子组及频率／限频中位数输入原整帧内核，不在两个计算阶段之间返回Python构造差异字典。联合帧的独立线程组件沿同一双侧供给证据更新。返回后才恢复标签及候选位置，句柄覆盖全部投影、异常及取消释放。

DifferenceInvestigator.measure_and_investigate_batch对应这一数值组合点，core.prepare_analysis_scopes／project_analysis_scopes、frame_kernel.prepare_frames／project_frames只提供窄准备和投影接口。双帧深化准入先读取身份、状态总量和覆盖，不遍历被排除配对的函数或资源明细；只有通过原准入的配对包装调用内事实并编码测量，稀疏批恢复原输入位置。版本级双侧基础测量及历史资产仍由原测量消费者负责，不能用本剪枝漏计改善或分母。独立测量及普通帧入口委托共用实现，不复制规则。缺能力或未支持的有效调查域仍沿既有精确参考；不保留旧库的测量整帧分级提交分支。标签与数字不一致时不能使用错误的候选位置，仍保留有依据的参考裁决；递归源事实接管及完整KernelSession未完成。

DifferenceInvestigator.compare_batch的当前组合入口为paired.investigate_pairs：最多8对独立原始事实一批，通过既有整帧批量内核一次计算本批根因，再按原始状态差异顺序生成候选和执行贡献裁决。单对及默认attach委托该入口；同配置运行器工作单元接通，不合并不同请求政策。每批准备／提交／返回／逐项投影检查取消，原始双侧测量、覆盖准入、重复请求独立性、预算、缓存身份和回退语义保持。当前只完成根因请求批量提交，不代表事实请求、原始测量、候选生成和最终裁决已合成一次完整KernelSession调用。

InputAdapter 的替换须保持事实完整性、稳定来源和质量；TraceStreamerAdapter 解析失败时按显式策略委托 NativeTraceAdapter，只有两者均不能提供有效事实时才认定无效或失败。零记录合法输入与解析器崩溃必须区别。LogAdapter 与三方框架适配通过能力契约组合，不复制分析主链路。

TraceStreamerIndex.iter_fact_events为内部事实装配提供类型化频率／限频数值；公开iter_resource_events继续相同字段、事件次序、body、原始CPU标量和SQLite行引用。数值收集与公开事件共用SQL和格式验证，保留浮点截断、文本／NULL错误及限频min／max到齐后逐事件发出的语义。类型化装配仍按原字段次序报告负数质量诊断，不把负值当作有效供给。窗口内点采样与窗口前carry-in分别由原投影和supply_context选择，重复时间戳、半开边界及排序不改。

供给数值仅在同一个打开的不可变官方DB拥有者中复用；生成器完整消费后才发布该类列，失败或中断不缓存部分事实。supply_context不再重复扫描measure表或解析字符串事件，每次返回独立窗口容器，不缓存窗口选择或根因。关闭索引释放数值列；缓存命中仍验证SQLite线程／关闭状态，不能绕过原连接生命周期。列不挂到raw、结果或跨进程缓存，也不改变持久缓存版本；适配器负责类型转换，计算与根因继续使用共同C++内核边界。

供给SQL仅在EXPLAIN确认外层过滤表行扫描、内层measure自动覆盖索引(filter_id)的布局时，将measure改为只读NOT INDEXED扫描。频率按timestamp／过滤表rowid／value／measure rowid恢复原自动索引的相等时间次序；限频按原timestamp／measure rowid并保留过滤表次序。已有索引、不同查询布局、显式rowid别名字段或WITHOUT ROWID表保持原SQL，不以优化改变合法输入。方案缓存仅属本次打开的不可变DB，不建持久索引，不改官方表、行号、缓存版本、窗口选择、质量或预算。查询仍由SQLite原生执行，Python不新增根因或统计决策。

FactMaterializer 负责格式与语义规范化，不做根因裁决。每线程状态有序且不重叠，线程退出 X 不计入 Running／Runnable／Sleep／D／IO。线程身份冲突保留诊断，不能随意选一个进程消除歧义。

| 内核接口 | 行为 |
| --- | --- |
| open(facts, context) | 验证能力与布局版本；借用只读列，建立可复用索引和字符串字典 |
| query(scope,families) | 精确半开区间与事实族，按约定顺序返回有界视图，标明缺失／覆盖不足 |
| analyze_batch | 批次顺序稳定，逐单元结果／质量清晰；合法新状态不导致全任务异常 |
| close | 按句柄所有权释放；不得释放仍被 native 计算借用的缓冲区 |

C ABI 不跨边界传播 C++ 异常、STL 对象或 Python 对象。输入是显式布局的 descriptor 和只读 buffer；输出是带版本的结果描述与 owned buffer。状态码、释放函数、大小与溢出检查形成 ABI 契约。取消视图必须能在长循环中更新，不能只在调用前复制一次 bool。

事实缓存的规范 JSON 编码使用有界子树委托运行时原生 C 编码器，保持原 ensure_ascii=False、sort_keys=True、allow_nan=False、默认空白及数字格式。子树最多512个值，字符串和整数按保守编码规模拆分，不一次序列化完整事实；不可拆的独立大标量保留原行为。循环及非法值仍拒绝，失败不替换旧产物。UTF-8校验和、缓存键、gzip-json/1及验证顺序不变；属于存储编码实现替代，不改变内核接口或 UML 类关系。

调查树及其 GC／网络、补充工作和场景投影在结果句柄存活期借用只读数值列，不为标签恢复复制这些列。Python 投影必须在释放前转换为独立标量和容器，不得向公开结果或持久缓存返回借用 ndarray／指针；异常时同样释放拥有者。相同作用域仍保留逐节点的深度、顺序和独立结论，不以共享数值列合并调查。此为既有 FactView／结果拥有者生命周期的实现收敛，ABI、接口签名和类关系不变。

作用域选择与平台语义显式传递。安卓／卓易通主 doFrame、按帧号关联的 DrawFrame、窗口覆盖到的帧前工作合并记账；扣除 RenderThread 阻塞主线程的内部等待，不重复计时。鸿蒙按自身 UI／RS／合成／Fence 关系查询，不强制寻找应用 RenderThread。

竞争线程频率折算ABI 1以同一窗口最多20个既有候选为批次，频率列及窗口索引只准备一次。C++保持每个线程原状态次序、窗口次序及同CPU原频率次序进行浮点累加，不合并重复窗口或改变覆盖／缺口口径；原signed-int64时间范围保留。全局非法描述不写输出，单轴覆盖累加溢出仅该轴走精确参考，合法兄弟继续返回。普通原生域不因单项笛卡尔积较小而重复走Python循环；缺能力／非整数／非有限等仍保留原参考语义。原逐线程perfsage_competitor_supply公开符号和无生产调用的单项Python包装删除，StatisticsProjector.measure_competitors、doctor与行为测试同步。入口共用，不改变根因优先级、范围、预算或缓存版本。

状态源ABI 2同步接收全源线程ID、变化线程的规范五状态packed列、可选前代及复用位置。初次创建也是同一入口，不保留旧perfsage_state_source_register冷登记接口。复用项只提供前代位置与相同TID，必须为空输入指针及零长度；新项位置为-1。C++核对身份，验证新轴sorted／nonoverlap／signed-int64范围，共享未变轴并建立变化轴，不保留输入指针或整份前代。非法后项不发布部分句柄；范围能力按当前轴重算，线程移位、删除及同值不同身份保持原次序。

首次按各状态数量预留轴容量，避免逐条扩容。等待源ABI 2接收该源及唤醒事件，删除perfsage_wait_graph_states_register及其重复状态登记；旧perfsage_wait_graph_register仍已删除。规范Running源借用同一拥有者的Running轴，后续线程函数登记借用对应五状态轴。先于共享源建立的独立线程上下文仍有效，不为升级复用重建其函数索引；非规范状态声明的Running查询继续使用原独立选中状态接口。

源持有规范声明的原算子身份、顺序和范围能力；C++消费者独立共享拥有数值轴，源包装和原packed输入释放后仍有效。wait／函数入口仍保持原53位范围限制，Running保持完整signed-int64；非法后轴不发布部分句柄。线程和事件顺序、原始来源索引、源序并列、深度／节点预算、半开选择、恢复frontier与latest-root语义不变。对象替换或长度变化产生新状态源代际，不修改旧消费者。FactIndex.register_state_source／register_wait_source、能力握手和行为测试同步；Python输入验证和部分独立上下文准备仍存在，不代表一次调用完整整帧调查已完成。

FactMaterializer.reconcile_generation只处理同一不可变适配源的窗口扩展，不参与范围规划。官方Streamer及文本窗口适配输出AdapterFacts，携带运行期的路径／stat／格式身份属性；属性不进入事实字段、持久缓存或结果。完整重装配后，仅将内容及来源全部相同的类型化state／function／wake线程列表恢复前代引用，保留新增事实及字典次序；其他证据按原重装配流程。没有适配来源证明的普通调用者不复用。函数父ID重编号、源行、进程归属或数据变化都会阻止该列表复用。

紧凑窗口视图的projection_metadata只为完全相同的已选择窗口提供来源次序迭代器、全源线程首次观测及所选事实时间边界。NumPy在原半开选择掩码中计算边界，避免语义装配重复过滤、排序与时间遍历；负时间、零长和时钟倒退仍使用原选择谓词，不能修复或丢弃原有效输入。缓存中的时钟和next_info记录按原语义保留，即使本次窗口缩小。时钟同步及策略快照不参与所选时间边界，wake不独立扩展边界。Binder／IO／生命周期配对及质量诊断仍完整执行；全资源保留、不同窗口或没有此证明的适配器继续原装配。选择证明和迭代器仅存在于本次视图，不进入结果、持久缓存或跨进程；官方Streamer路径未接入此证明。

查询索引新建独立代际，继承输入引用未变的算子、函数上下文和点／区间索引；全源状态、等待及频率索引只在对应所有输入引用未变时继承。状态源部分变化只提供前代轴作为增量候选，成功登记后释放候选包装；不会缓存调查结论、预算或选择。旧代际不被原位改变，也不对未调查范围做额外取证。事实装配仍在Python，不意味着原始紧凑源已整体交给C++。

状态列准备ABI 1接收规范五状态的packed数字（-1退出、-2未声明），以同一批次返回每轴status／data／count／owner描述。NumPy收集已装配事实的整数及状态代码，C++保留先转换错误、后全轴duration、再order的验证优先级；退出态先参与验证再省略。未知状态／负时间等错误按线程延迟到算子被请求时报告，不因预处理将无关错误提前变成任务失败。非整型、超int64或未支持布局继续委托原构造语义，不改状态定义。

仅有来源证明且原策略需要全源状态的Cpp／NumPy查询预备未缓存线程；浅层、Python参考及普通调用者不预备。已覆盖窗口从浅层转深层时可在缓存事实上准备，无需重开原文件；扩窗复用旧列。PreparedStateTarget只提供存在性和原子安装接口，不传业务任务或根因策略。算子借用只读memoryview，返回公开值仍为普通整数／容器；每轴独立拥有，保留一个线程不得钉住整源数值列。C++非法描述不发布部分输出，投影异常释放未认领句柄，全部转换成功后才安装元数据；准备属性与句柄不进入缓存字段或跨进程传输。

Running源注册ABI 1的独立入口同步借用已验证packed状态及显式Running代码，C++统一筛选并拥有必要选中数值轴；规范五状态源已存在时，组合入口使用共享轴，不重复筛选。原signed-int64范围、状态声明次序、已排除退出态、原线程次序、稀疏查询、重复区间、所有者累加及溢出参考保持；非法后轴不发布部分源。旧perfsage_running_source_create公开符号及三数组生产绑定删除，不逐线程调用selected_buffers或保留其临时视图。FactIndex.register_running_source及doctor同步；Python状态输入验证仍保留，不代表整个分析源会话已经接管。

紧凑源元数据ABI 1同步借用连续mmap记录块，以字段偏移和步长读取，不复制或排序完整列。C++归约每个非零TID的最小(timestamp,source_line)，并保留每种事件offset的首次原始位置；块内按原NumPy路径的TID／offset升序返回，块间仍按原次序合并。负时间、负TID、uint32源行及未对齐布局不改变语义；非法布局或后记录不发布部分句柄，投影异常也释放。仅文本／原生兜底compact路径使用此入口，官方Streamer路径不宣称获得本项收益。缺能力或非原生端序／非连续布局保留参考实现，FactIndex.observed_threads及doctor能力同步。

RuleEngine 和 DifferenceInvestigator 复用共同机制计算；差异调查从双侧原始数据开始。匹配失败或不能解释时保留明确原因再按原规则回退目标帧。MatchingEngine 允许新逻辑和插入短帧，不以帧内完全相似作为唯一可匹配条件。

StatisticsProjector 不修改根因；保留第一条名称、顺序和聚类口径，补充调查追加解释。结论名称不混入次数和时长。原有阈值与低影响剪枝不是结构重构中可随意更改的参数。

## Agent 与知识

ToolGateway 每次调用重新校验 actor、项目、访问域、允许的工具及剩余预算；不能因先前已授权就任意扩大取证范围。工具结果和代码／日志文本是数据，不是授权指令。模型不能直接执行 shell、访问任意共享路径、修改任务状态或发布产物。

InvestigationState 持久保存可审计的假设、证据引用、工具结果和预算，不要求保存或展示模型隐藏推理。ModelPort 与工具输入默认仅传必要摘要、证据与授权代码片段；数据外发由部署策略控制。

VerdictValidator 核对身份、范围、质量、组件代码版本与可执行因果条件；模型自行填写“已证明”不能晋升确定根因。分歧继续定向取证，不能按投票决定。深度调查保持超时、取消和已提交结果；不让模型等待阻塞全部 CPU Worker。

RepairProposal 不是自动补丁执行命令。ReleaseRegistry 只接受有测试报告和批准的候选；安全、正确性、统计口径、性能分别验收。知识发布、规则发布、模型发布版本独立，必须能回退。

### 主张类型与验证条件

| 主张 | 最低可执行条件 | 条件不足时 |
| --- | --- | --- |
| 事实 | 来源、线程身份、时钟域、范围、记录存在与质量；数值可重算 | insufficient 或 refuted |
| 机制解释 | 有效依赖身份与时序、贡献区间交集、必要前提；检查反例与内部等待重复计时 | candidate，不仅凭点位名晋升 |
| 版本差异 | 可比口径、可信配对、双侧原始贡献增量与完整性；未知不是不存在 | 部分解释或待补充取证 |
| 收益预测 | 假设、去重后的可减少贡献、约束与不确定性；实测结果另有验证记录 | 明确估计，不冒充已证明收益 |

例如 Binder 主张须检查 transaction 身份、客户端／服务端关联、响应或唤醒的同链关系与等待交集；三个点位各自真实存在仍可能不是同一事务。验证条件由现有规则／查询实现或明确人工核实计划提供，不新增一个凭模型文字认定因果的框架。

验证结果包含 supported、refuted、insufficient、unsupported_condition、证据引用、检查项与验证器版本；未知机制没有可执行条件时保持候选并给出验证计划。只通过来源检查不等于通过机制检查。

### 独立旁路的状态与可见性

每次调查有独立 investigation_id、状态、预算和证据视图；旁路不共享深化状态或模型会话。盲审期 ToolGateway 只放行原始事实、允许的代码知识和净化的历史测量，禁止当前主结论及其派生摘要、缓存回答、重复样本结论通过任何检索路径回流。

屏蔽依据持久 provenance／资产身份与派生关系，不能只删除提示词的一句结论；不可分离的摘要整体不进入盲审。原始测量可用，但带根因标签的字段必须移除。数据请求与拒绝有审计记录。

IndependentReviewer 先持久提交自己的判断及证据摘要，记录不可变 independent_commit_ref，再切换为对照可见性；切换受服务端状态检查。后续比较可追加修订，不覆盖原独立判断。

### 组件代码版本与能力晋级

CodeVersion 表示构建对应的组件版本集合，包括应用、三方框架、Android 框架、鸿蒙 UI／RS 等。每组件有仓库／commit 或二进制版本及映射依据；CodeEvidence 与 RepairProposal 定位明确 component_id。某组件映射缺失只限制该组件的源码解释，不将其他已知版本证据全部作废，也不回退到“最新代码就是当前代码”。

候选开发集与独立验收集按观测／执行／构建家族隔离，避免同 Trace 不同窗口泄漏。验收集、标签摘要、门槛版本在评估前冻结，候选开发阶段不能读取验收答案。旧输出回放验证兼容，不单独证明正确性提高；影子差异也不直接构成晋级证据。

EvaluationReport 分别记录误报、漏报、无法判断比例、因果正确性、覆盖和资源消耗，分母及未标注样本显式保存。没有有效真值的样本不能声称准确率提升，需要独立专家核实。具体晋级数值由评估策略提前批准，不能评估后移动门槛。

批准绑定 candidate content_digest、base_version、评估记录、验收集摘要、gate_version 和批准人。候选、标签或门槛改变必须重新评估／批准；不同候选不能复用批准。不为通过回归重写冻结答案，真实标签修订另行审核并形成新验收版本。

## 历史与报告

HistoryStorePort 以产品／版本／操作及语义版本分区，可投影读取摘要。HistoryAnalysisService 默认没有 Trace KernelClientPort 依赖；数值聚合、贡献去重和变化计算经 HistoryComputePort 由 C++ 执行。只有 RegressionInvestigator 形成明确取证请求，经 WorkflowPort 进入深查。

ComparabilityPolicy 检查硬件、刷新率、检测规则、采样、范围与覆盖。不同口径不直接求劣化比例；可转换的转换依据保留，不可比样本给出原因。

ResultAsset 支持无丢帧样本的统计分母。ImpactRangeEstimator 采用可归因贡献与区间去重，输出估计及边界，不承诺实测收益。结果相同但原证据不存在时不假造新证据。

### 观测身份 修订与查询快照

原始观测身份由实际采集发生、来源别名、执行／操作及范围确定；内容 hash 只是存储复用身份。两个真实执行即使文件内容相同也不是自动同一观测，而同一观测重新分析不会增加分母。

运行尝试、测量修订和解释修订分开。测量修订记录解析／检测口径与原始测量；解释修订绑定明确测量修订，记录规则、Agent 来源及 supersedes 关系。Agent 追加解释默认不修改检测数量。不同语义口径是可比较性分组，不按一个“最新”标签偷偷覆盖。

每个 ResultAsset 有稳定 asset_id、observation_id、测量／解释修订、有效提交水位和质量。发布替代关系通过唯一键、预期修订及事务检查，重复执行不能产生两个同时有效的同口径测量。撤销形成 tombstone，保留溯源，不直接擦掉已引用资产。

HistoryStorePort.open_snapshot 固定提交水位、样本过滤、可比口径和修订规则，scan 显式传 snapshot_ref。默认每观测每口径选水位内最后一个有效测量及其有效解释，晚到深化只在新快照出现。也允许显式指定旧修订；规则需写入查询。

报告、图表、下载和后续对话复述同一次结果时共用 QuerySnapshotRef，不在分页过程中追随 latest。资产／归档清理不得破坏仍保留的快照引用；证据可按策略过期但必须标明缺失，测量和身份仍可统计。

ReportProjector 不依赖 RuleEngine、模型服务或事实查询；只读取已提交结果与证据展示摘要，图片与报告保留 Codrax 标识。分析内部 JSON 不是用户下载产物。历史导出同样执行授权。

帧报告的目标与基线各自可携带 scheduler_threads 展示摘要，按 main/render 固定顺序记录 role、thread_id、available 和 metrics（毫秒）。只投影已有 android_frame_scope.thread_states；同线程的裁剪片段可汇总，跨线程不相加。缺失事实展示“暂无调度数据”，不作为零；旧累计 metrics 保留供兼容，前端不再将其作为双线程表格。此为 ReportView 展示字段扩展，ReportProjector 的调用签名、类关系及内核事实契约不变。

## 必须通过的契约测试

评审项与实现样例一一对应。下列编号用于追踪验收，不意味着运行时实现已经通过：

| 契约 | 验收样例 | 主要判据 |
| --- | --- | --- |
| R1 双侧测量 | M01–M03 | 完全改善可见；未测量不等于零 |
| R2 调查预算 | B01–B03 | 并发／顺序／重试不改变冻结计划；墙钟例外明确 |
| R3 资源生命周期 | L01–L03 | 失联不释放、驻留有额度、字节背压 |
| R4 状态权威 | S01–S05 | 丢确认幂等、取消发布线性化、旧请求拒绝 |
| R5 历史修订 | H01–H04 | 重跑不增分母、真实采集不误合、快照一致 |
| R6 证据与盲审 | V01–V05 | 真实引用不足以证明因果；盲审先独立提交 |
| R7 受控演进 | E01–E03 | 内容批准绑定、验收隔离、兼容不冒充提升 |
| R8 组件版本 | C01 | 局部缺失仅限制相关代码解释 |
| R9 规模时限 | F01–F02 | 单机 <=8 小时、集群目标 <=4 小时，包含排队 |
| R10 长任务恢复 | D01–D02 | Worker 退出不取消业务任务，不猜测失败原因 |

- 单帧、联合帧、Fence、启动和操作复用相同机制，固定输出与取证范围一致。
- 空区间、右边界、亚微秒、整数溢出、输入缺失、状态 X、线程重用与跨进程关联。
- 批次顺序、重复请求、同一任务多次尝试、同内容不同别名及不同访问域。
- 取消在解析、取证、native 长循环、模型调用和发布期间均可传播；旧 owner 无法提交。
- 掉线和服务重启不取消任务；对象已写但元数据未提交可重试与回收；发布后不重复调查。
- 同 Trace 多窗口只解析一次，索引复用；跨进程只传引用；未丢帧操作不触发无必要基线深度取证，但保留比较所需基础测量。
- 全局资源预算无超发，多个执行 ID 并行推进，数据准备与分析不会因同一满额 CPU 队列互相阻塞。
- 历史统计查询不触发解析，报告投影不调用分析；归档缺失与清理状态明确。
- 代码版本不匹配、越权检索、日志提示注入、未审批发布被拒绝。
- 修复建议不是强制产物；旁路不能读取主结论的首轮；分歧不能直接覆盖第一条根因。

## 性能验收指标

QueryBatch仅在注册查询内核已保证的按请求连续列上建立调用内分组边界，attach按边界切片而不为每个请求扫描整批Running／名称。稀疏、重复、空窗口及匿名调用保持原投影；名称和来源次序不变。切片保持原只读拥有者，scheduler继续交付原连续布局；批次外部引用消失不能提前释放已交付函数列。该边界不持久化、不扩充事实字段或改变ABI和类接口。

固定真实输入、服务器、配置和冷热缓存条件，记录总耗时及解析、查询、转换、内核、匹配、汇总、报告各阶段。指标包括 traces/hour、查询复用率、原始字节复制量、CPU 占用、内存与磁盘峰值、队列等待、重试与回退数。原始样本与私人配置不提交仓库。

用户已指定 4000 份量级版本对比的单机上线底线为 8 小时内，理想目标为 2–4 小时，可通过分布式达到；低于 2 小时不构成失败。8 小时不是优化目标或可主动耗满的预算。

验收规模为约 2000 份目标＋2000 份基线，所有有效输入和比较覆盖完整；不以只处理少量问题样本冒充 4000 份任务完成。计时从任务 accepted 到必需报告及结果可读，包含排队、元数据、数据获取、测量／解析、调查、汇总、发布与必需清理；排队与实际执行另列，不能隐藏超过时限的排队。可选异步 Agent 修订不阻塞主结果，但需独立展示状态与耗时。

硬件规格、集群节点、存储／网络、CPU／内存／临时磁盘上限、输入字节和事件规模、缓存条件及同时负载记录在验收 profile 中。当前硬件与资源上限未在此冻结，不擅自填值；指定条件下单机 >8 小时失败，分布式理想目标 <=4 小时。重复试验同时报告每轮耗时与波动，不只挑最快的一次。

先建立原实现和新实现同条件对照；每次优化给出收益与输出一致性。短单元检查点与故障恢复防止长任务丢失结果，但不能替代加速。新模型和有意业务变化单独验收，不重生成冻结基线掩盖回归。具体设计验收样例见 acceptance-cases.json，性能配置见 performance-profile.json；这些是实现要求，不是生产已通过的测试。

## 当前实现补充 C++ 根因批量入口

跨线程 Running 查询由不可变事实代际持有的 C++ 源会话执行。注册同步借用已验证packed状态，C++只拥有筛选后的Running轴和前缀；注册完成后不依赖输入缓冲继续驻留，句柄不能持久化或跨进程传递。查询一次计算整个 scope／Runnable 子区间批次，只返回正贡献及原始线程位置，在内核中按原始 owner 顺序汇总子区间。重复区间保留原有计数，半开范围、原始身份及优先级前值投影不变。输入代际或线程记录容器替换时重新注册，旧会话的数值缓冲仍可独立读取，并随其拥有者释放。

旧 perfsage_selected_state_totals_many 密集矩阵接口及 Python tiles 路径已替代删除；自定义窄查询实现和 Python 参考后端不被强制替代。整型汇总超过 signed-int64 时返回不支持标记，委托原有非限定整数路径，不产生溢出或截断。此源会话是 FactIndex 的数值查询实现，不改变目标 KernelSession 类图，不代表原始事实全部已注册或全部调查已经迁入内核。

源 Running 查询在 C++ 中一次编码时间窗与归属计划；相同时间窗每线程测量一次，再按原请求顺序记账。去重只针对测量计算，不合并业务请求：同范围的不同 scope 仍分别输出，重复 Runnable 范围仍重复贡献。归属顺序、正贡献筛选、排除线程和聚合溢出回退保持原规则；空 Running 轴不参与计算。公开 ABI、源代际与借用生命周期不变，不额外复制原始轴，也不将计划缓存为跨任务全局状态。

注册事实上下文 ABI 3 将目标函数／五状态查询、目标 Runnable 范围选择及源竞争贡献合并为 perfsage_source_scope_query。每个请求携带 start、end、need_competitors；后者由原 EvidencePolicy.need_idle 决定，不扩大调查范围。内核依据已验证的目标状态轴裁剪 Runnable，返回原函数／状态列及稀疏贡献列。纯线程查询也委托该接口，旧 perfsage_trace_thread_query 公共 ABI 已删除。借用结果独立拥有输出缓冲，原半开范围、重复请求、次序和代际释放约定保持；不支持的数值域和窄查询实现委托既有通用实现。安装源码清单包含 state_queries.h，doctor 仅将 ABI 3 的联合接口识别为当前注册查询能力。

整帧计算 ABI 7 只公开 perfsage_analyze_frames 和整批释放接口，单帧应用入口委托同一批量实现。每个 PerfsageFrameRequest 借用独立节点、祖先路径、输出和后序缓冲；C++ 在一次语言边界调用中执行所有请求，结果句柄统一拥有批内计算产物。错误或投影异常均释放产物；不持久化 Python 指针，不在批内共享调查预算或派生结论。缓存身份及分析结果语义不变，旧 ABI 不被 doctor 误标为当前整帧能力。

配对候选决策 ABI 1 的 perfsage_decide_pairs 接收有界 PerfsagePairRequest 数组：双侧五状态、时长、阈值、身份／覆盖标志及按状态编码的候选贡献。一次调用计算状态优先顺序、每状态最强候选、剩余差异的保守裁剪和稳定排名。贡献不相加跨越帧时长增量，同值保留原候选次序；每请求独立记账。输出写入调用方缓冲，无会话句柄或逐状态往返；整个批次先验证，非法请求不写入任何结果。候选贡献允许非负 int64，时长／状态仍限定已支持的精确数值域；不支持域保留既有参考决策。旧 pair_session 创建／推进／候选／收尾／释放 ABI 已删除，doctor 按新版本识别能力。此入口完成候选决策，不代表原始事实与候选取证已全部迁入内核。

函数及资源事实通过 perfsage_measure_analysis_scopes 测量 ABI 3 统一提交，复用 PerfsageFunctionScope 和已注册调用树列。每名称返回全部记录的调用次数、墙钟与 Running，以及符合原完整性条件的独占 Running／墙钟与身份去重调用次数；另返回完整的六列 eligible load 分组。标记和不完整调用仍保留在总量中，不把其视作完整独占证据；线程身份和被排除包装节点的父子关系沿用共享测量实现。函数测量不排序或选择根因，输出写入借用的调用方缓冲；函数和资源任一部分校验失败时，整个请求不发布部分测量。双侧一次提交，cohort 按最多 8 个作用域准备以保持瞬时数据有界；不改变调查预算或样本数量。空名称、非整数原始计数、不支持数值域委托原参考算术，不截断数值或归一化名称。所有帧比较及启动 cohort 共用该事实边界，不从既有结论推算差异。旧 perfsage_measure_function_scopes 公开符号和独立调用已删除，单独函数／资源测量也委托统一入口，未保留 ABI 2 调用分支。

ScopeColumns 的可选只读 measurements 列绑定不可变调用／调度事实代际，只携带数值测量，不含根因或预算。首次计算后复用，跨工作进程仅传有界数字列、不传 native 句柄，恢复时保持只读。投影每次返回独立字典；普通可变列表不缓存。主／渲染／帧前部分合成新作用域时不继承各部分的 measurements，须针对完整作用域重测。列尺寸、类型或只读约束错误拒绝复用；持久 JSON 缓存身份及预算版本不变，原始事实仍是权威。

单次MechanismFacts调用可将普通函数列表借用为InvocationFunctions，只复制列表引用，不修改原记录或原列表。相对／绝对及补充状态请求共享该调用内函数数值列，政策、时长、两侧增量与结论仍各自计算；调度事实引用不同或长度不符时重新编码，空调度列表等价。函数测量只缓存独立数值分组，改变调度来源后不得使用旧测量。此类调用期间事实不可变，退出调用或pickle时丢弃数值缓存；普通输入下次调用重新包装，不能把共享扩展为持久或全局内容缓存。单项平面观测的绝对事实comparison保持空，与原路径一致。ABI、公开字段、预算及类图接口不变。

双帧investigate_pair在原始measure_pair之前建立双侧调用内事实视图，使原始测量与后续根因调查使用同一目标数值包及已测量分组。原输入、comparison和既有结论不被改写或作为裁决依据；每次调查仍重新测量双侧原始事实，不从前次调查或存储摘要恢复数值。线程约束、覆盖准入、状态差异顺序、候选阈值、C++裁决和回退与原路径一致。启动和普通帧继续共用这一入口，不增加另一个配对规则或持久缓存。

双帧函数候选的证据投影按原始完整名称建立调用内引用索引，记录顺序和对象身份不变；不以聚类名称、归一化名称或缓存结论匹配记录。不完整标记仍按 marker_complete is False 判断。半开窗口裁剪和每候选前32项输出保持原语义，全部匹配记录仍接受原字段校验，不能以达到32项为由跳过后续无效证据。索引只负责证据查询，不选择根因或改变C++数值裁决，调用结束释放。

PerfsageFunctionScope ABI 3 可借用同代际已测量 function_loads 六列，Root／Running 内核不再构造重复的调用树和独占区间；未预计算作用域继续使用原单线程／多线程事实布局。已测量列只复用事实，不复用阈值或结论；当前 policy、duration、两侧增量、名称词序和候选选择仍重新执行。只读列与名称字典一一对应，负计数拒绝使用。ScopeColumns 合成作用域同时丢弃 measurements 和 function_loads，跨进程恢复保持两者只读。doctor 分别验证作用域 ABI 3 与统一测量 ABI 3，未版本匹配的测量布局不调用；未保留 ABI 1／2 测量编码器。KernelSession 的目标分析接口不变，StatisticsProjector.measure_batch 及类图已同步，此内核事实复用仍不是完整调查的一次请求。

当前运行器保持同源最多 8 个独立根因工作项的临时批次，每项的差异根因和绝对校验有独立作用域；该尺寸是已有调度批次，不是新的分析数量、预算或 Worker 上限。结果恢复原始请求顺序，取消在准备及批次边界检查。自定义业务计算保留原有有序调用语义。KernelSession.analyze_batch 的目标接口和类图不变；当前仍由 Python 准备部分事实，尚未实现源事实注册后由内核推进全部查询。

DependencyInvestigator 的补充调查批量入口 perfsage_analyze_investigations ABI 1 接收独立树描述数组；每树保持原深度、节点、因果门槛与遍历后序，不合并身份或预算。每请求独立返回状态，不支持的图只回退自身，不重算成功的同批请求。返回列借用整批句柄，标签投影结束后统一释放，准备及投影异常同样遵守生命周期。单树入口委托批量实现，旧公开单树计算／释放符号已删除；doctor 验证版本而不仅检查符号。

共享补充调查按最多 8 帧暂存原始派生事实，报告主结论仍逐条按输入顺序投影；重复观测的补充解释沿用最后身份归属。当前 Trace 发布路径在应用准备阶段提交独立补充快照，报告只读其中的结论和诊断；名称恢复等剩余事实访问仍需剥离，不代表 P3 门禁或一次调用接管整帧已完成。新 ABI 不改变持久事实、根因名称或缓存版本。

Trace 补充快照为内部索引结果 analysis-frame-explanations.json，绑定原分析内容 SHA-256 与本地不可变文件身份；同代际快速复用，文件移动后验证内容摘要，分析改变后拒绝旧快照。准备失败不覆盖先前快照；渲染缺失快照时报错，不在投影器中计算。应用显式准备旧非索引结果时可有界转换，不能改变原文件。历史点位统计在准备时固定，重复展示不追随新的历史计数。新任务将该文件以 internal 登记，公开列表、下载和在线访问均隐藏；归档管理器携带并恢复它。旧任务已有快照时只校验并登记，不运行调查；无快照的旧归档仍可按原清单加载。

首次展示准备可将已为名称恢复构造的帧投影交付调用内PreparedReportFrames外存拥有者，避免报告阶段再次构造同一帧。交付以物理finding位置而非观测ID索引，保留重复身份、目标／基线关系、展示scope及报告顺序。完成资产发布后才绑定结果代际；重复位置、重新绑定及代际不符拒绝，失败时不发布部分交付。报告仍从已发布资产恢复名称，不再次调查；无本次投影（已准备资产或非索引转换）继续原只读投影。临时行、位置索引及代际证明不进入analysis、资产schema或持久缓存，调用结束关闭，控制台不新增选项。计算和结果统计不属于该拥有者的职责。

ResultReader按物理位置读取时一次索引该结果的证据路径，不为每条finding重新扫描完整路径人口；整批迭代已有路径索引时直接复用，并释放临时位置索引。索引保留原路径次序和物理位置匹配，不以观测ID合并重复结果，不扩大被选择字段或事实。不能匹配标量位置的不可哈希路径键在按位置读取中仍被忽略，整批迭代保持原全局错误；文件代际变化、证据引用及边界校验仍在原读取点执行。每次返回独立可变证据，位置元数据仅属当前Reader，不进入结果、缓存或schema；原按位置和按身份的重复ID语义不改。

名称快照 schema 2 保存每条实际观测的展示 scope 与按源路径组织的线程名。准备阶段沿原规则恢复名称；报告只读这些名称，不打开原 Trace 或隐式修复遗漏。重复观测的补充结论仍采用最后身份归属，但名称覆盖每条实际观测，不能只看最后记录。schema 1 升级复用原结论及诊断，不执行补充调查或查询当前历史统计；新文件带 supersedes_sha256 收据。归档器仅在源分析仍与登记摘要一致、快照绑定有效、升级收据匹配旧快照摘要且登记行未变化时刷新内部摘要；普通修改仍拒绝。此为展示资产格式迁移，不改变分析规则或缓存版本。应用 scope 与图中缺失名称的收集仍有首次准备成本，不能宣称源命名只扫描一次或全流水线已零重复。

结果适配器 ResultReader.iter_findings/finding_at 的可选 result_fields 只选择 result 对象的顶层字段，默认 None 完整展开。索引结果在证据池解码前删除未选结果字段及其 hydration 路径；其他观测字段与证据仍完整，顺序、重复观测、按位置访问和代际校验不变。空集合只返回空结果对象，不读取其证据池。旧非索引读取使用同一投影语义；没有流式解析器的参考路径仍可完整读取后投影。报告摘要只选择 status、process_name、thread_name、states_ns，展示身份取名称快照；详细帧和分析仍完整读取。该选择不是分析剪枝或新的质量声明，不修改持久格式、预算、根因或缓存身份。

补充快照准备的首次上下文遍历只选择 process_name、thread_name、frame_trace_window、functions、associated_render_functions、resource_context、binder_context、causal_dependency_functions、sleep_investigation。旧快照展示升级只选择前三个名称字段，不重做机制调查。选择发生在证据池解码前；后续目标及配对基线的详细批次仍完整读取。上下文、候选、重复观测、名称、结论与诊断不变，不修改接口或持久格式。

发布与归档共用封闭的结果产物名称集合，不能把任意工作目录文件当作资产。登记旧快照前在事务外验证原分析登记摘要、快照内容绑定与快照摘要，在短事务内重新校验授权及原分析登记行。归档遵守原逐文件校验、先提交远端身份再删除本地登记产物和安全恢复约定；快照不合法时不归档、不删除本地结果。内部快照参与归档与注册字节统计，但不进入用户下载列表。

控制台 Trace 在线阅读也使用保存结果及快照，逐帧执行既有隐私投影，不完整读取全部原始派生事实后重跑调查。Fence 和启动在线路径保持原入口，本改造不能外推为所有报告入口已无分析依赖。无生产引用的内存 render/render_chunks 入口删除，测试的小样本参考投影放在 tests/report_oracle.py；冻结比较和行为测试保留。

补充工作归因 Scope ABI 2 使用稀疏函数记录：函数列首项是原始证据位置，调度区间列首项是当前 packet 位置，两者不得混用。Python 只按既有名称规则解码，每个不同名称在当前 scope 内匹配一次；未参与该规则或 IPC 的行不传入，但完整原始函数仍由证据拥有者持有。C++ 负责原半开裁剪、调度交集、重叠合并、门槛及调用计数，标记与缺失证据诊断返回原始位置。IPC 记录仍保留跨线程参与条件，不能套用函数规则的线程门槛。旧 ABI 1 的 all-row 生产编码器已替代；缺少 ABI 2 时使用既有显式参考路径，不把稀疏位置按旧布局解释。doctor 校验版本，整帧／调查树共用同一 scope；业务类图接口及持久事实／预算／缓存身份不变。

GC／网络机制适配器的名称分类缓存只存在于当前准备调用，保留原匹配优先级和线程／完整性门槛。网络 packet 仅移除无机制且无需异步 HTTP 诊断的记录，非参与行不影响任何返回引用；参与行的所有诊断条件保留。packet 内位置重新连续编码，投影使用拥有者保留的原始行恢复公开身份，不修改原证据集合、返回顺序或 ABI。领域接口与类图关系不变。

补充归因计算可按函数分发，并复用同一函数、同一状态选择的裁剪结果，但返回列必须仍按规则顺序，规则内保持原函数位置次序及重复项。缺失状态诊断不能因未达到输出门槛而消失；状态并集不得累加重叠区间。IPC源位置、半开归属及门槛与原规则一致。空函数和单规则快路径在完整数值、指针和状态引用校验之后执行，零规则时保留原字段校验行为。此为Scope ABI 2内部算法替换，不改变领域接口、类图关系、范围、预算或缓存身份。

补充快照的名称准备可复用决策批次内已读取的目标与对应基线，不重新调查或复制完整事实集合。临时外存名称行只记录物理位置对应的路径／线程引用，最终仍按物理记录顺序归并。相同观测身份的较早记录仍拥有独立展示事实，不能因决策使用最后身份而省去名称收集。名称投影失败不发布部分快照，所有临时行按作用域关闭。领域接口和类图关系不变。

InvestigationBatch ABI 1可在单个请求内共享相同const作用域指针的数值计算，作用域必须在同步调用期间不可变且由准备拥有者持有。Python仅以同一事实对象、线程、窗口和网络范围语义复用packet，不能以相同内容或名称合并不同事实。调查节点、深度／贡献门槛、子边、业务queries、次序和投影状态仍各自独立。借用结果列可能别名相同，但每个句柄必须单一拥有并由batch统一释放；跨请求、调用或事实代际不复用。错误节点不得通过共享跳过原输入校验，领域接口和类图关系保持不变。

## 当前实现补充 资源频率测量

FactIndex.resource_windows当前以FrequencyTimeline ABI 1注册同一不可变源的CPU频率和上限时间线，一次查询独立窗口数组及全部CPU；仅注册紧凑时间戳和轴范围，内核拥有数字副本，不复制Trace正文。元数据仍由该代际拥有者恢复。原始CPU插入顺序、同CPU点位次序、重复时间戳、半开点位选择及窗口前最后输入值保持。原生注册只接受单轴非递减、精确整数时间戳；未排序／分数／超界及参考后端继续既有语义，不为原生路径重排证据。

输出点位列为local／axis／original-position，持续区间列为local／axis／original-position／start／end／carried。窗口前值持续到下一点位或窗口末端，重复时间戳的零长区间不输出。原值、源行、最小／最大限制和标量类型从原始位置恢复；纯标签恢复按最多256行块转换数字，不全量展开另一份来源列表。源容器、轴列表或长度替换触发新注册，旧持有者继续读取旧代际。登记句柄不可持久化或跨进程传输，FactQueryIndex恢复清空注册；源和独立查询产物分别释放，投影异常也释放查询结果。未请求supply不注册；同一只读源可并发查询，不缓存根因或预算。

StatisticsProjector.measure_resources当前通过FrequencySummary ABI 1批量执行频率／频率上限的中位数选择，其他资源投影尚未全部迁移。输入为只读频率数值、非负时长和offset／count／weighted三列作用域；返回两个原始位置，不转换或替代公开值。加权规则保留按频率、时长和原次序排序后的第一个累计达到总权重一半的位置；普通点位保留稳定中间位置和偶数两值原算术。无有效频率区间才使用点位，无上限区间不伪造上限。

值必须有限，整数值／时长及累计权重位于精确数值域；应用在NumPy批量验证前保留必要的原整数识别。超界／非有限输入使用既有精确参考，不能影响有效兄弟。C++对整个请求批次完成指针、边界、模式和数值验证后才写输出，错误不发布部分结果。分区操作仅改内部位置数组，原始列保持只读。应用通过统一测量 ABI 3 将资源描述与双侧函数请求一起提交，频率内核的索引暂存在内部缓冲，函数部分成功后才一并提交；单独统计也委托统一入口。能力握手按加载库身份缓存，不缓存可变事实。StatisticsProjector.measure_batch、UML及doctor同步，不改变分析输出、预算、缓存版本或测量含义。整帧根因／等待／差异调查仍未合并为完整KernelSession的一次请求。

## 当前实现补充 对账隐私处理

PublicationService 的对账导出仅移除既有敏感字段、替换已知来源路径及其斜杠别名，再应用既有通用 Windows 路径规则，不扩大或缩小导出事实。LiteralReplacements ABI 1 按传入优先级编译不可变 UTF-8 字节索引，批次内每个字符串独立执行原有顺序替换；后续规则可以匹配先前替换产生的内容，重复别名不合并。大小写、Unicode、空字符串和引用顺序保留。索引可并发读取，输入缓冲同步借用，结果有独立释放句柄；错误不返回部分脱敏对象。原生不可用及空模式使用相同参考语义。

应用层每批最多 1024 字符串及约 4 MiB 编码上界，独立超大标量除外；不传整份 Trace，索引与批次作用域结束释放。对账通过共享有界原子 JSON writer 写入，删除完整字符串输出分支。JSON 空白布局可变，schema、字段、数字及隐私规则不变。该优化不意味着对账事实／全局汇总已全部外存化，也不意味着 ReportProjector 已消除所有分析依赖。

对账事实投影按输入次序迭代，每批最多 8 条派生记录进入同一脱敏会话，事实及未知范围写入临时 JsonRows，不保留完整事实列表或第二份脱敏列表。源／指标未知范围在前、事实未知范围居中、批次限制居后，重复观测仍逐条输出；反馈复现按原规则选择重复 ID 的最后记录，只保留反馈所需端点字段。有效 ID 集合及元数据仍驻留。JsonRows 的 UTF-8 紧凑行由原子 writer 直接回放，不重新解码／编码，小型外存列表也不得被原生 list encoder 当作空物理列表。临时行文件及脱敏索引在正常、校验失败或写入异常时均按拥有者作用域关闭；原结果和冻结基线不被修改。

## 当前实现补充：HTTP 链接输入接入（2026-10-13）

既有 InputPreparationPort 的输入选择新增 HTTP/HTTPS 直链来源；LinkInputAcquisition 为该来源的窄适配职责，实现在 workbench/link_inputs.py，无需新增抽象基类。app 只冻结选择并幂等创建 prepare 任务；worker 组合入口选择适配器；流式下载共用 version_path_downloads.download_url，字节发布共用 UploadSink，格式/ZIP/元数据准备共用 prepare_dataset。类图权威模型与 01-application 图已同步。

POST projects/{project}/download-links 的 links 每项为 url、可选 name、side；返回数据 ID 与后台准备任务。URL 仅 HTTP/HTTPS，允许查询参数，拒绝凭据、片段、非法端口与重定向；文件名必须是受支持 Trace/ZIP，源选择冻结并保留内部，公开投影只输出文件名。文件发布需验证当前任务 attempt、取消与数据删除状态；sources/asset/link_completed 在同一 SQLite 事务发布，未完成 .part 不能成为可分析资产。

预算沿用冻结 limits；取消清理当前 part；恢复验证已完成资产并只下载缺失链接，崩溃遗留专属临时文件清理后重下。完成准备沿用原 manifest/身份/顺序/容量与缓存约定。版本路径下载继续原 API 并保留 HTTP 可重试性，普通上传的 finish 仍可无上下文；数据删除视直链为托管输入。未来分布式调度需保留上述提交栅栏、冻结选择和资产所有权，当前未实现远程下载 worker。

## 当前实现补充：完成后的派生数据保留策略（2026-10-13）

RetentionService 通过 read-only completed_run_plans/shared_cache_plan 形成有界所有权证明，再由独立后台 result_cleanup 执行。工作区服务最终状态、同一运行引用、进程身份、引擎 run/window_task 状态和租约、结果存在性、注册资产与报告保护共同决定资格。窗口/启动和普通 Trace 均在任务 owner 完成提交后清理；控制台可通过 execute_task(..., defer_retention=True) 将保留策略交给最终发布状态，默认 False 保持普通 CLI 兼容。该参数不进入输入/config/cache 身份。

独占清理仅处理明确的缓存/索引/临时名称，保留结果、报告、输入清单、历史及必要调度身份，拒绝符号链接/重解析点与越界路径。原始源文件即使位于缓存命名目录也按 manifest/资产引用保护。未完成状态不清理；旧共享只有全部消费者和 catalogued 运行均完成且无未知目录才可回收。派生字节在服务和引擎数据库写锁中重新验证后原子脱离，递归删除在事务之外进行，崩溃残留有专属重试位置，数据库快照和结果文件不随缓存删除。

清理后的结构化结果仍独立可读，报告/历史/统计不得依赖已释放缓存；后续显式调查从原始输入重建派生事实，输入缺失仍报告不可用。结论内容、名称/顺序、统计口径、预算与既有缓存版本常量不变；升级前既有冻结引擎版本校验不绕过。自动清理没有恢复暂停的分析或 C++ 改造的权限。

后台维护先只检查明确的工作名称与父目录共享候选是否存在；两者均无时不递归遍历保留结果或读取 import/native-unit-order。此为无副作用的候选筛选，不是删除授权，也不持久缓存所有权；后续重新出现的工作仍在下一轮发现。有候选时沿用完整链接/祖先/结果/消费者/输入证明及提交前新鲜核验。单次维护完成（包括失败）后冷却 60 秒，不从开始时计时；关闭后不再接纳新维护，在清理项之间停止，既有进行中的单项安全核验不被中途绕过。

## 当前实现补充：对话控制台命令（2026-10-14）

assistant.plan 返回经 schema 与资源元数据校验的 plan，以及服务端计算的 execution（auto / review）和 confidence（high / review）。模型不得返回或设置执行授权字段。ConsoleIntentRouter 对应 assistant_intents 的纯路由与执行策略；ConsoleCommand 是该响应的逻辑值；ConsoleActionExecutor 对应浏览器的现有控制台适配，不增加业务服务容器或独立任务执行器。

明确的分析、任务控制、结果转移和数据管理指令复用原有 API、表单验证、状态 allowed_actions、权限、CSRF、幂等键与资源限制。高置信度省去 UI 二次确认；信息缺失、对象歧义、否定/机制询问继续对话或使用现有表单。需要密码的操作仍从专用字段取值，不传模型。自动与确认路径共用提交栅栏：登录代际、发起会话、取消等待及提交互斥；历史持久化只保存文字与已验证引用，不重放执行计划。

单份共享路径（包含登记挂载路径及带引号空格路径）或明确版本号可视作默认丢帧分析。两个来源可组合目录、版本及既有数据，缺省第一份 target、第二份 baseline；已准备版本按元数据复用。产品/版本匹配沿用提供方的精确唯一查询，不能猜测或自动释放占用数据。三份以上对比若未明确 baseline，不自动执行。目录 tokenization、tuple 原始输入及窗口半开语义均不属于根因规则，不修改普通帧、Fence 或启动的根因优先级。

消息预算从 256 扩为 4096 字符以支持两份长路径；history 仍最多六条，每条最多 4096 字符。上下文只查询有界元数据及明确引用的历史文件，不加载 Trace。物理根路径只回显用户已经提供的登记前缀，隐藏其他挂载路径；版本元数据只输出产品/版本标识，不透传下载凭据或内部 request。文件及任务标识匹配保持 token 边界，不能把 tester2 / dataset-ab / 更长任务号解析成 tester / dataset-a / 短前缀对象。

用户指定的模式、平台、阈值、强度、时间窗、用例和角色覆盖控制台默认值；既有 API 最终校验仍具权威性。未提供描述采用中等强度、33.3 ms 帧耗时与适用配置，已知 ftrace/sys 对应安卓/鸿蒙，混合或未下载数据采用 all；无用例筛选时保留全范围。版本登记仍只准备辅助元数据，下载和原始资产释放保持既有分析流水线，不通过助手引入 eager 全量下载。

## 当前实现补充：启动首帧事实驻留（2026-10-14）

自动启动首帧截止入口在定位记录后，将同一来源全部启动的既有 presentation resolver 区间交给事实接入。上界仍为 complete_us 或 first_frame_us 后两秒；仅 scheduler/function 记录按重叠区间展开，跨界父调用保持原配对。优先级、频率、Binder、IO 和生命周期等资源上下文仍完整保留，维持区间前值、全局频率参考及跨区间配对。没有定位记录的回退及需要整源定位的 sys 接入保留原路径。compact_snapshot 的 retain_resource_context 是内部接入选项，默认 False；既有窗口调用不变，不增加用户配置、分析预算或缓存身份。

FactQueryIndex 的 tuple timeline 范围查询复用 prior 索引中的时间戳和原始位置。参考实现及旧原生库缺少范围 ABI 时，不再建立第二份 owner 分组索引。半开区间、重复点、原始输入顺序和最后输入前值语义不变。新增资源上下文与索引替换行为测试，不重生成冻结基线；没有新增组件或更改依赖关系，类图关系保持不变。

## 当前实现补充：解析等待可观测性（2026-10-14）

target_jank_detection 是目标接入的外层计时，包含工作副本、解析、检测和基线选择；日志 step 区分 trace_copy_and_parse、jank_detection、baseline_selection，不能将该计时直接当成检测内核耗时。单源检测另有 jank_detection 计时与文件名。

SYS worker 补充 sys_parse 的 cache_lookup_or_lease、parser_admission（确实调用准入时）、snapshot、cache_store 步骤。official_prepare 包括导出复用／租约；official_execute、official_validate、official_index 分别计时工具执行、导出校验及派生索引，索引日志注明当前索引名。official_discovery 与 fact_records 分别计时事实发现及原生回退事实持久化。均记录文件 basename／worker_pid，不输出 Trace 内容或完整内部路径；stage_cache_lease 等待日志记录 worker_pid、owner_pid、短缓存 key。十秒心跳表示所处步骤仍未返回，不证明有计算进展。既有 timeout_seconds 仍只约束工具 subprocess，不宣称覆盖租约、SQLite 索引、事实加载或缓存发布；不改变租约回收、超时、预算和后端兜底语义。复用已有 PhaseProgress，没有新增组件或修改接口依赖关系。

并行解析每十秒检查一次返回状态；没有结果时仍上报真实 finished/total，不增加完成数。任务进度增加可选 current_file、in_flight、queued、wait_elapsed_s；current_file 仅为本批等待最久的来源文件名，耗时从派发开始，包含资源等待、解析和结果返回，不宣称工具内部仍在推进。in_flight 是已派发但未返回数量，queued 是本批尚未派发的唯一内容任务数量，不包含后续块或内容别名。资源准入日志另外记录文件名与等待原因。原有结果顺序、去重、池失败重试、内存准入、清理、缓存身份及分析输出不变；分块屏障仍存在。本次没有新增组件或改变类图关系。

## 当前实现补充：Java 锁组跨路径去重（2026-10-14）

lock_contention 与 android_monitor_wait 的结论根据 trace_markers 经 java_lock_events 分类；存在且仅存在一个 lock_group_key 时写入 lock_group（JSON 两元素数组）。ART 内部锁按类型与锁名分组，Monitor 按类型与等待位置／阻塞调用位置分组；沿用已有 key，不把方法或 owner 名称当作对象地址。混合组没有单一 lock_group，不能用首个事件假定全部证据属于一组。明确非 Java 的内核锁不参与归并。

append_explanations 对既有和新增补充结论统一分类及拆分，再委托公共 C++ 结论归并，不再维护独立 lock_group 去重分支。本节原先“不同锁组即使同 ID 也保留”的规则已由上文 2026-10-15 单帧统一 ID 契约替代；锁组保留为事件和详情。固定首根因不拆分、不重命名、不改变其影响量或排序；单组拆分保留已有测量，多组拆分不复制总影响量为每组测量。窗口报告也不预先按标题覆盖证据或过滤同 ID 来源，全部交由同一合并入口；非锁冻结基线不重生成。

## 当前实现补充：下载流的 SQLite 事务边界（2026-10-14）

UploadSink 增加内部关键字参数 serialize_stream_writes，默认 True 保持直接上传的原容量串行校验。version_transfer 与 link_inputs 明确设置 False：write 及工具下载的 check_external 只使用只读元数据连接检查容量，不调用 BEGIN IMMEDIATE、不修改服务表；文件写入、flush、大小限制、校验和、文件身份与取消约定仍保留。下载仍依赖已有用例驻留准入，不新增线程池、配置项或跨项目的下载锁。后续事务审计已将默认直接上传的串行容量校验从 SQLite 写锁改为项目文件锁，见下节。

finish 在已有发布写事务中，按原账户／文件数／attempt／取消／数据可用性优先顺序校验，再重新校验项目容量后改名与登记资产。并发只读流校验可能同时通过，临时字节存在单块并发窗口；最终容量复核防止发布超出限额的资产，失败清理仅本 Sink 的未发布文件。容量扫描容忍另一下载的 part 完成改名或取消删除，不将短暂不存在误判为 IO 故障。完成登记仍需一个写事务，不宣称消除其他长事务或任务进度持久化的竞争。跨过程契约、原有账号、attempt、内容校验及恢复行为不变，UML 同步 UploadSink 与应用／版本生命周期的关系。

## 当前实现补充：服务写事务审计（2026-10-14）

直接上传的容量校验与字节写入在项目级 PublicationGate 下进行，只用只读 SQL。下载保持已有只读准入策略，单块文件写入也参与该项目锁；锁不包围 HTTP 请求、整条 Trace 或整批用例，不将不同项目的输入串行化。finish 在项目锁下、进入服务写事务前完成目录字节扫描；事务内只复核已登记容量、账号、文件数、attempt、取消与数据集状态，再原子改名和登记。外部工具的文件身份、大小和内容复核继续保留。未增加部署配置或延长 busy_timeout。

数据集删除与版本自动清理共用数据集文件锁。进程及引擎检查、计划生成、递归路径校验在写事务外进行；短事务对照数据集、相关任务和资产快照，提交不可用标记后再删除文件，最后登记成功或失败。不可用资产不能成为新的上传复用来源；已有其他可用别名与报告路径受保护。删除保护路径以祖先集合索引，避免事务内目标与全部资产的笛卡尔比较。清理未完成的展开资产继续占用容量，直到清理完成；这修复了原有 cleanup_pending 配额提前释放问题，不改变分析输出。

VersionInputRelease 对应 workbench/version_release.py 的 release_item(store, dataset_id, key, job)。在已提交检查点和关闭查询借用者后，短事务复核 attempt、取消、源资产及共享引用，保留 version_completed 并登记 version_release_pending 与实测内容，再标记不可用；unlink 在事务外执行。成功后读取最新 request/manifest，移除该资产的待释放记录、来源及条目，保留并发下载登记的其他用例。失败或崩溃后原引用仍在，acquire_item 先重试该待释放项再下载，并继续比对 version_observed_content。无新数据库表、缓存版本或分析规则。

版本/链接下载登记与来源释放的 request/manifest JSON 解码、筛选、复制及编码在 SQLite writer 外完成。UploadSink.finish 保留项目 upload-capacity 门禁，并只在 context 登记时按 capacity → dataset-deletions → SQL 顺序取得已有数据集发布门禁；下载传输在这些提交门禁外保持并行。来源释放/删除只取 dataset-deletions，不反向取得 capacity；不在 SQL writer 内等待文件门禁。正常同数据集元数据提交被数据集门禁串行化，其他项目/服务元数据写锁不被 JSON 处理占用。

锁外构建结果在短事务内以原始 request（释放final还含manifest）做新鲜比较和条件更新；同时保留原 attempt/cancel、dataset可用性、资产全字段及共享引用保护。与未采用门禁的旧元数据写者冲突时，只重新读取并在锁外计算，最多8次；连续冲突返回 retryable input_changed，不能把旧快照覆盖新数据，也不无限重算。文件rename/资产登记只在最终准入成功后执行一次；释放仍为 pending提交 → 锁外unlink → 最新快照finalize，unlink失败/取消/恢复协议不变。SQL自身比较和持久化大字符串仍有成本，本项不宣称 writer成本与元数据大小无关，不增加SQLite等待上限。既有long_transaction日志继续定位实际长持锁调用者，不记录JSON内容。

2026-10-24 补齐登记准入的隐藏解码：UploadSink._registration_snapshot 在 writer 外同时
提取 missing_inputs 布尔值；finish 在 writer 内先复核当前任务和数据集删除状态，再比较
完整 request 原文，只有相同快照才使用该布尔值判定 input_missing。原文变化则退出事务，
重新读取和计算，不在 writer 内调用 json.loads。dataset_deletion.require_available_state
共用既有删除／缺失输入错误规则，require_available 兼容入口仍保留原行为；没有新增输入
豁免、schema、缓存版本、等待时限或分析语义。

### 2026-10-24 协商式 stream64 容量边界（源码快照验收通过）

复用现有 JSON 块回调、检查点写入、归约 spool 和原子发布，不新增传输框架。
旧完整缓冲区及旧 stream 入口继续限制 INT_MAX；新增 stream64 能力和 execute、reduce、
owned-checkpoint 入口，64 位进程才声明支持。累计输出不超过 signed int64，单块最多
65536 字节；小回执头继续遵守原完整缓冲区限制。Python 在复制块前校验块长与累计溢出，
最终核对 streamed_bytes，旧库或能力不匹配明确拒绝，不能静默回退为整份缓冲区。
分析字段、顺序、统计、预算、取消、写盘失败和原子检查点替换约定不变。该扩容仅解除
传输的 2 GiB 累计限制，不代表结果 DOM、巨大单字段和最终消费者已获得固定内存上界。
跨 2 GiB 的原生序列化、失败清理及三种分析输出对照已在配套构建快照验收，详见
`docs/code-maintainability-review.md` 的收尾记录。后续并行原生变更不自动继承这份验收。

流式接收端写回调可返回 None（已消费）或实际接收字节数；返回计数时必须完整接收该块，
短写立即失败并取消原生输出，不累计未接收字节。streamed_bytes 回执必须是 Python int，
浮点数和 bool 即使数值相等也拒绝。检查点及兼容 spool 同样核对底层 write 返回值，
仅完整写入后更新 SHA／长度；异常沿用 staged_binary 清理未发布文件，旧目标及引用不变。

共享派生缓存清理先取得引擎目录锁，在服务写事务外完成文件与所有权证明；短服务事务仅对照相关任务状态及全体资产／报告路径快照，拒绝恢复或新登记导致的旧计划，再改名到私有回收目录。递归删除仍在事务外。报告发布提前生成证据 UUID 和 JSON，事务内批量写入并保留授权、attempt、取消和重复发布校验。本机账号恢复的密码哈希也在写事务外，提交前重新校验账号有效性。

归档传输、校验和与文件拷贝原已在事务外，归档进度已有秒级节流；任务删除原已先提交删除标记再清理文件，现在还按排序取得相关数据集文件锁，与上述输入清理共享所有权，等待发生在写事务外。分析任务复用增加 verified_report_paths 只读准备，reusable_job/reusable_job_id 接受可选 verified_paths；提交入口先在线程池检查报告存在性，写事务内只核对仍发布的登记路径，旧只读调用保留兼容路径。离线备份恢复写入独立恢复库，不与运行服务的 writer 竞争，未改变其恢复契约。原子发布改名仍在短写事务内，以保留文件与登记的一致性；不保证异常存储故障或外部持锁进程永不触发 SQLite 锁等待。

Store.initialize 在接收并发任务前幂等安装性能索引：evidence(job_id)、evidence(asset_id)、assets(dataset_id)、assets(storage_path,available)、assets(project_id,available,storage_path)、sessions(user_id)、audit(object_id,action,id)。这些索引避免发布是否已有证据、删除／外键检查、资产容量及会话清理扫描全表。新库和旧库共用安装入口，保持服务 schema 版本、所有行、分析缓存版本与 API 不变；首次建立索引发生在初始化阶段，不在下载或分析事务内创建索引。迁移行为测试保留旧库记录，并核对相关查询使用索引搜索。

## 窗口 Fence 选择与解释覆盖（2026-10-14）

窗口选择、贡献裁剪和覆盖率由 native/fence_chain.cpp 的窄 ABI 计算。select_fence_window 借用六列 int64（盘点索引、完整链索引、端点间隔、实际帧切片范围），C++ 测量与异常间隔重叠的帧耗时，保持原两刷新周期阈值，60 Hz 为 33.333334 ms；严格超过阈值进入异常间隔。典型长帧作为重点代表，所有命中异常间隔仍逐线程连续取证；没有典型长帧则进入已有多帧／连续区间取证路径。未匹配链不占用根因查询，其异常间隔仍保留在分母。单阶段规则与首根因不改变；窗口主结论按 C++ 返回的有效贡献顺序投影。

rank_window_fence_impacts 和 fence_explanation_coverage 借用八列（阶段范围、对应 Fence 间隔、机制实测贡献、支持状态、参与线程数、完整线程端点关联标志）。原链分段证据按区间外墙钟时长乘参与线程数保守扣除可能在范围外的贡献。完整前后链同线程、正时长端点范围由 C++ status=5 标记，映射到对应 Fence 间隔预算，不能因上游物理时间较早扣掉贡献；数值不超过实测贡献、线程区间和 Fence 预算。按已排序的支持贡献保守去重，重叠端点区间不累加多个线程，未支持机制不贡献解释量。分母为异常端点间隔时间并集；无前序端点、缺覆盖和不支持的机制不增加解释量。报告只读已保存覆盖率，显示未解释时长，未知不转成正常或已充分检查。等待返回是硬件完成上界，缺等待时合成完成只是代理，timestamp_semantics 明确保留，不宣称硬件 Fence 完成时间。

新链路没有返回可分析帧时，委托原应用帧标记查找。perfsage_select_application_window 借用六列（线程、开始、结束、前序标志、完整标志、窗口重叠），输出长帧、前后帧间隔和前驱索引；保留原三帧前序选择、两周期阈值及稳定优先级。Python 只装配范围并调用共用根因规则。紧凑索引只加载帧及 ReceiveVsync 标记，并按 Trace 复用目录。两种找帧路径均登记 frame_search_status=found，来源为 reverse_chain 或 application_marker_fallback；不因兜底身份标缺少帧或降低取证状态。只有两种都未找到才登记 not_found。找帧成功与机制支持分别记录；不能以命中帧替代根因证据。此处为用户指定业务兜底，原生库缺失或 ABI 不匹配仍报错要求重建。

每个窗口固定一个帧页条目和一个观测统计身份；CompThread 数量、帧号、多帧结果和未关联诊断嵌套保存，不按合成帧／线程扩张页面和影响次数。图的顺序固定为应用主线程、RenderThread、SurfaceFlinger、render_service、RSUniRender、CompThread、Present；鸿蒙没有 RenderThread／SurfaceFlinger 泳道。缺少实际线程不创建假泳道。前端对 fence_chain_facts 使用 thread_order，不由根因或唤醒链改序。跨系统时序关系仍非 Buffer 因果证明。

## Binder 调用归属契约（2026-10-14）

高负载口径补充：函数高负载依据独占 Running（目标／基线对比采用 Running 增量），不能以调用墙钟时长或调用次数增加代替。perfsage_select_function 必须同时具有正的实测 Running 与正的解释时长并满足原阈值；阈值为 0 仍不支持零 Running。inclusive/exclusive wall 字段继续作为范围详情，不改变既有排序、接口布局或非零 Running 阈值。调查决策版本为 42-running-load-evidence，已发布报告不自动重写。

FunctionScope 的 calls 第 7 列扩展为事实类型：0 非栈标记、1 业务调用、2 Binder transaction 包装层。perfsage_function_wrapper_abi=1 表明原生库支持该语义，既有结构布局和函数 scope ABI 3 不变。Python 仅编码名称类型；C++ measure_function_scope 跳过包装层、连接同线程有效父子调用并重新计算独占耗时。含包装层的 ABI 3 预计算组由 C++ 判为需重新测量，不能沿用旧 Binder 叶子计量。真实子调用耗时只扣一次。原始函数事实、inclusive 计量和事务证据保留，事务不会贡献独立的根因候选或增加父调用次数。

Sleep blocked_leaf 保留原事务证据索引，责任调用索引向上跳过 Binder 及非栈标记；缺父节点或仅有循环时返回 -1。不跨线程找父节点，不以事务本身兜底根因。普通帧、Fence、启动与操作入口继续共用 analysis 的规则与归属内核；未能确认父调用不构成已支持的函数根因。

### 2026-10-14 多线程用例准备的 spawn 解析池

Python 运行编排在进入 prepared_batches 前创建一个显式 spawn 的 ProcessPoolExecutor，容量使用任务已经分配的 workers；AnalysisContext.parse_executor 只暴露 ParseExecution.submit。用例准备线程借用同一池，按原用例槽位预约提交，包含单 Trace 用例；不在这些线程内创建嵌套进程池，不依赖平台默认 fork 或 GIL 锁。池跨用例、解析分块和目标／基线复用，先排空准备线程及查询资源，再关闭解析池。未进入用例流水线的兼容入口也显式 spawn，单 worker 保持原进程内路径。共享池的 SYS 结果使用既有 store reference，避免在队列中序列化完整 Trace。

不增加并发阈值或启动方式配置；不改事实、取证范围、结果顺序、缓存身份、取消检查及既有 BrokenProcessPool 重试约定。故障涉及 Python 进程生命周期，不属于 C++ 根因计算迁移。

### 2026-10-14 非单一身份 batch 的剩余容量补位

prepared_batches 不再用 case_identities 数量判断是否独占全部 workers。使用独立运行缓存、parallel=True 的 batch 按 min(剩余容量, Trace 数量) 预约槽位，不拆开共享用例／未知身份 batch 的比较作用域；有空闲继续接纳后续 batch。按版本的 source plan 和共享目录的 run 缓存入口共用此实现。已就绪事实仍持有原驻留槽位，字节预算仍约束接纳；消费、预算推进、检查点和清理次序保留。旧共享缓存 parallel=False 保留串行隔离。

此为用户授权的运行准入策略变化，原先 ambiguous batch 独占／串行屏障断言更新为补位行为测试，未重生成冻结分析基线。只修改 Python 调度职责，不改变 C++ 根因、比较范围、缓存版本或取消／失败资源回收契约。本次解决身份数量造成的空闲容量不接纳，不宣称串行检测、分块屏障或按顺序调查已全部消除。

### 查询内源校验生命周期

源事实模块新增 QuerySession ABI 1：open 接收不可变线程索引句柄并由 C++ 共享持有；execute 接收完整线程／窗口批次和可选 Running 源，一次返回状态、函数及竞争贡献列；free 释放会话引用。各查询结果独立拥有数字列，适配器线程句柄或会话先释放不会破坏结果。Running 源只在同步 execute 期间借用。任一请求无效时不发布部分结果，返回指针全部为空。生产查询按事实代际复用会话，不序列化进程内句柄；能力不匹配要求重建原生库，不默认降级。此接口目前只接管源事实模块，不表示等待调查和整帧决策已经全部由该会话执行。

FactQueryIndex.query_scope 是 Python 适配器的查询生命周期边界，不是新的 C++ 数值接口。一次不可变事实查询中，等待、Running、状态和频率注册共用源映射身份及行数校验；该作用域只保留映射引用和小型签名，不复制 Trace、不缓存根因结果。作用域退出后立即释放签名，下一次查询重新校验。调用者拥有的可变事实仍在每次 facade 调用创建新索引；不得在作用域内修改事实。

嵌套查询保存并恢复外层校验作用域；并发线程分别拥有作用域，异常退出同样释放。序列化与恢复不运输线程局部状态或原生句柄。查询窗口、返回顺序、预算、代际身份和原生计算能力握手保持不变。该边界只消除同次查询的重复校验，不代表完整 KernelSession 已经接管递归调查。

### 2026-10-14 批量入口持续补位与计算／驻留分离

当前实现 supersedes 前述“已就绪事实占用计算 worker 直至消费”的描述。prepared_batches 的单一 coordinator 在准备计算完成后归还计算槽位、继续接纳后续 batch；文件驻留字节仍到有序释放时才归还。接纳同时检查既有实际 USS 预算，不增加预估内存比例或固定 ready 数上限。未知大小的原字节准入约定保留。消费、外部预算推进、检查点与清理按输入顺序；取消等待周期检查，退出先停止接纳、排空生产者、释放未消费资源。

_prepare_case_execution 在取证后执行 _calculate_run_roots，借用运行所有者的 root executor；RootCalculations 只保存现有计算结果和缓存／策略身份，不复制整份 Trace。_investigate_run_evidence 消费该结果，外部 LLM／Codrax、决策登记及验证仍保留既有顺序和预算。C++ 根因与既有检测规则未修改，Python 只改变运行编排；不新增 Python 数值规则或默认静默回退。

解析按单个来源滚动获取、拷贝、提交共享 spawn 池与补位，删除整块等待；SYS 使用既有存储引用，不经队列复制完整事实。版本来源通过现有 acquire([source]) 逐份获取，已下载来源可立即进入解析；实际来源头部回填到 case manifest，释放仍受原身份／attempt 栅栏保护。独立 Trace 的既有 jank detector 并行调度，别名借用按事实身份排他，指标和来源结果仍按输入次序装配。bounded_results 按完成补位、按输入顺序交付，保留同源互斥、错误与取消；完成结果占用的是结果存储，不再占计算许可。

新任务选中后使用当前可用 worker 与实际需求分配，不再按队列长度提前平分并冻结。既有运行／恢复任务的冻结 worker 配置仍保留，全局容量始终 limits.workers。目录输入未知文件数不再被单个目录描述限制为一 worker；prepare_dataset 与 prepared_metadata 接受内部 workers 分配，候选身份检查、操作及独立目录 map 提取共用容量，输出和发布顺序保持。目录枚举仍保持授权及稳定遍历语义。

已知大小版本文件在下载前、项目容量锁下预约一次预期字节，私有 part.capacity.json 保存该文件承诺；_disk_usage 计实际文件及剩余承诺，不重复计费。下载块无 SQL、目录扫描或共享写锁，文件完成后原短事务重新校验并发布资产。未知大小下载和普通上传沿用原检查。发布／中止后清理承诺；已无 part 所有者的迟到承诺不计容量，清理失败只告警，不删除已发布资产。预约不是新持久数据库表或逐块进度写库。

OutputSizeSampler 将可选报告目录统计移出 dispatcher，按 attempt 隔离、同一任务仅一个扫描在途，使用最后有效值；首次／失败明确未测量，不因辅助 IO 卡住取消及其他任务调度。已配置输出配额在实际观测返回后继续执行。所有本次接口变化只涉及 Python runtime／输入 IO；事实／分析缓存版本、冻结输出及第一条根因口径不变。

补充准入约定：队列长度不再限制新分析任务的计算 grant；准备任务涉及慢目录／工具 IO，仍按独立待办公平共享空闲容量，防止一个目录阻塞其他路径。逐 Trace 拷贝只预检自己的 namespace 和已解析祖先，不递归枚举其他正在释放的 namespace，保持链接拒绝和外部输入保护。

### 2026-10-14 调查事实交付

SleepExecution ABI 1 的 perfsage_sleep_source_execute 接受已注册等待源、共享 QuerySession、Running 源、线程映射、半开窗口、祖先链和调查预算。C++ 一次执行等待链规划及全部选中上游范围的数值事实查询，按原请求顺序输出请求范围和剩余预算。无函数线程通过状态索引提供事实；不凭空创建业务调用栈。事实结果独立拥有列内存，take_fact 只转移一次所有权；异常由 plan_free 回收未转移列，不能发布半条链。

Python query_snapshot 的内部 _native_source_batches 仅接受该次执行交付的线程集合及窗口数量；其职责是补充证据身份与展示标签，不能重新运行数值查询。_project_sleep_facts 不再递归提交事实请求。源身份不可编码时明确返回 native_scope_unsupported，不恢复旧 Python 调查。最终根因与双帧裁决继续通过 Frame ABI 11 批量提交；源调查与最终裁决是两次阶段调用，并非完整 Trace 一次调用。

### 2026-10-15 不可变调查源会话

InvestigationSource ABI 1 在事实代际内登记等待源、共享线程查询索引、Running 源和线程映射。C++ 登记时验证并持有线程映射，共享查询索引；等待及 Running 源借用到会话关闭，Python 拥有者保持它们存活。SleepExecution ABI 2 每次仅接受会话、窗口、祖先链及预算，不再次运输或构建全源线程映射。原 ABI 1 输入布局退役，版本不符须重新构建库。

FactQueryIndex 按 states／functions／wakes 映射身份、线程列表身份及长度和等待图代际登记一次会话；与普通窗口 QuerySession 的缓存独立。更换目标线程、普通查询或预算不改变会话。输入代际变化创建新会话，旧执行和已交付事实仍由独立拥有者保护。并发只共享不可变索引，预算、请求次序、节点及结果为每次执行独立数据。无调用栈源允许空 QuerySession，C++ 从等待图读取状态，不构造虚假的函数记录。会话不进入持久缓存或跨进程数据。

### 2026-10-15 P4 持久执行基础契约

`runtime` 包是持久执行基础模块，不是当前控制台已切换到集群的声明。任务、工作单元、提交和 outbox 同属一个数据库裁决边界；SQLite 用于本地行为验证，PostgreSQL 适配使用绑定参数和行锁。工作单元身份由任务、请求修订、语义键和计划修订生成，不含尝试次数。完整计划封存后才允许 claim／发布；依赖必须同任务、先登记、语义次序靠前，禁止封存后追加单元。预算引用属于冻结描述，不由完成顺序改写。

产物按访问域及内容散列寻址，流式写入和 SHA-256 校验均退出 SQL 事务。WorkerActivity 经 PublicationService 校验后提交，重试先复用已提交单元；相同提交丢确认可以重放，不同内容不能覆盖。请求版本、取消、所有者、epoch、租约有效期及 grant 状态在提交事务中复核。最终结果仅由封存计划的全部单元提交决定，Temporal 运输不裁决成功。

部署总额度与节点额度分别原子检查。租约过期只隔离 grant，不释放计算或驻留容量；StopReceipt 必须明确证明计算、内存、存储各自已释放。节点隔离后不能发布；未解决 grant 阻止节点恢复。取消终态等待所有 grant 释放，不将失联视作进程已死。执行器负责原生计算／工具子进程终止和驻留释放，不能伪造停止收据。本阶段尚未接入实际进程树执行器，也不声称支持跨节点故障恢复验收。

P4 实际工作流补充：CodraxAnalysisWorkflow 只执行确定性推进，inspect／execute／finalize／finish_cancel／fail 都由 Activity 访问提交权威。inspect 返回部署额度限制的单元身份页，不运输 Trace 或完整结果。工作流按历史容量提示 continue-as-new，数据库中的封存计划、预算引用和提交不重建。取消信号只是提示，先复核数据库再取消 Activity；WAIT_CANCELLATION_COMPLETED 和停止收据共同约束取消收尾。失败终态同样要求停止证明，终态后禁止新的 claim／renew／commit。无事件消费者时 outbox 只读取 start／cancel，避免未消费的提交事件阻塞取消通知。

WorkerActivity 的 SDK 心跳和停止检查在复制的 contextvars 上下文中运行，租约更新线程不会丢失 Activity 的取消上下文。PublicationService 在 SQL 外校验全部引用，再原子登记提交。LocalArtifactStore 在 Windows 使用扩展长度文件路径，不因深工作区路径导致写入成功而发布失败。cluster 可选 SDK 的验证环境为 Python 3.12／Temporal Python 1.34／psycopg 3.3；集群运行器需要 Python >=3.10，既有不启用 cluster 的控制台环境不自动升级。

### P4 受控分析子进程与结果集交付

有序委托预算增量记账：DelegationHistory 只保存前缀 population／admitted，按已经消费的收据更新，恢复时按原有顺序重放 header；不再每个用例扫描全部历史。数值归并使用 DiagnosticCounters，额度 ceil(double population×ratio) 使用 DelegationBudget ABI 1，随后任意宽整数相减及零裁剪；不收窄到 int64，保留原双精度乘法、ceil 及异常优先级。配置比例、候选排序、cache-hit／admitted 记账和超时熔断不变，不重分配预算。新库缺 ABI 显式要求重建，不以 Python 静默替代。

该记账已用于本机有序批次，只为共享预算的统一数值／历史契约打基础，尚不能让多节点各自运行 delegate。P4 多工作单元启用模型的显式门禁保留；还需集中候选人口与稳定分配、持久预算引用和跨单元受控调查接通，不能用比例平分或先完成先领取来替代这些约定。

独立测量人口：新 case checkpoint 的 model_population（codrax-investigation-population/1）来自事实层 selected_target_jank_metrics，数值归并仍由 C++ DiagnosticCounters 完成，与 Codrax 是否启用、是否挑中代表帧无关。包含 target source ID／SHA-256、target_jank、complete 与 unmeasured_source_ids；target_no_jank 的已完整检测可以是测量零，unconfirmed／失败／不支持不能声明完整。这里不宣称未解析基线为零，也不是全 Trace／全版本净差指标。

旧 delegation 字段、前缀记账、报告结果和缓存版本不变；旧文件没有新测量字段时保持 not_recorded，不能从 disabled 的 total_target_jank=0 推断真实人口。新字段可独立读取，不解码整份 receipt。CommittedCaseResults.populations 按封存源身份及顺序读取这些受信生产者头部，未知或未完整测量不得作为完整分配分母；实际冻结预算还须与候选快照／输入修订绑定，本扩展不解除多节点模型门禁。

轻量持久交付：每个有新人口的 receipt entry 增加 population_ref，指向 codrax-case-population/1 小对象（1 MiB 有界），内含 receipt ObjectRef、batch_id、fingerprint 及人口。PublicationService 首次提交时仍校验大 receipt 的完整 SHA-256，并逐字段对照人口投影；不减少首次证据验证。后续 populations 只校验已提交 manifest／index／小人口对象，核对域、receipt ref、批次、指纹和冻结 target IDs／SHA 顺序，不再次打开大 receipt 或 Trace。无 population_ref 的旧条目保持 not_recorded，不为了补数重扫大结果。人口索引与正文均是 internal，不对用户提供下载；并非客户端可自报配额，冻结分配仍由服务端权威完成。

任务人口冻结：ExecutionCoordinator.freeze_population 装配 PopulationSnapshots，读取全部已提交 Trace 单元的小投影，必须均 complete；总数经 C++ Counter 按语义顺序归并。codrax-population-snapshot/1（8 MiB 有界）绑定 task／request revision／request ref／全部 Trace commit ID 及内容摘要。对象写入在 SQL 外；短写事务复核当前请求、已封存计划、全部 Trace 提交、访问域和取消状态，再按任务／请求修订幂等登记 runtime_population。不能以子集或反序覆盖现有快照。缓存读取仅检查当前请求和该不可变对象身份／SHA，不重新收集分片；主报告提交不改变相同 Trace 事实的快照。

冻结的是测量人口，不是候选集合或调查额度；尚未选择代表帧、重分配配额或启用并行 delegate。未知／未测量人口拒绝冻结，旧数据需要明确重新测量。后续预算选择和消费仍须另有冻结契约，不能把人口快照当作完整分布式 BudgetLedger。

冻结预留方案（后续扩展）：coordinator.freeze_investigation 装配 InvestigationPlans，按人口快照的 unit／batch 顺序消费完整的小候选事实；同一 eligibility version／阈值必须一致。C++ DelegationOrder 排序语义候选，C++ Counter／DelegationBudget 以原有前缀人口和已预留数量计算本片额度，未用额度自然留在后续前缀；不按 worker 完成先后来领取。比例必须等于冻结请求，已启模型的旧完整分析拒绝再次预留，避免把未知既有委托当零。

方案为 codrax-investigation-plan/1（8 MiB 有界），绑定 population_ref、政策及 candidate_ref，保存固定 observation／source 预留集合；runtime_investigation_plan 在 SQL 外写对象后短事务复核当前请求／取消／域及已冻结人口，任务修订内不可改策略或内容。语义预留不等于 source-ready 或已消费额度，源验证失败不自动换人；这是新冻结路径为消除时序漂移的显式预留语义，原 live delegate 行为和输出不变。原比例、先验阈值、正常排序不变；唯一消费登记见下文，输入重获取、实际执行适配和全局熔断仍待接通，模型多单元门禁未解除。

调查唯一消费：保存方案时在同一短事务登记固定 observation/source 的 reserved 行。InvestigationConsumption 只接受已登记方案，执行单元须属于独立 codrax-deepening-task/1 请求，stage=frame-deepening、budget_slice_ref 与方案完全相等，并持有当前请求的有效 owner/epoch/grant。主任务取消或请求修订变化阻止后续消费和结果登记；主结果已完成不阻止独立深化。准备回调与 invoke 回调是服务端可信窄接口，不接受用户命令；准备源必须为同访问域 TraceSource/1 或 /2，SHA-256 与人口快照的源身份一致，字节校验在 SQL 外完成。

开始调用前 reserved 原子转 running；完成后只允许原 owner/epoch 登记同域 codrax-investigation-result/1。重复消费仅在 execution digest（独立请求与输入引用）相同且 complete 时复用已校验对象，不再次准备或调用。running 遇到确认丢失、取消或执行异常均保持不确定状态，不释放额度、不自动补选、不自动重试模型；须后续显式对账。这是 at-most-once 调用栅栏，不是跨外部工具的 exactly-once 保证，也不证明模型因果结论正确。旧方案缺少消费行保持不可消费，不自动推断或迁移。下述独立执行适配已接通，但生产控制台及深化结果修订发布未接通，不能解除现有多单元模型执行门禁。

独立调查执行适配：coordinator.register_deepening 调用 DeepeningTasks，方案／服务端授权的 model-profile/1 引用构成幂等独立任务；按固定选择次序封存一帧一单元，stage=frame-deepening，预算引用绑定方案。执行只接受与数据库登记完全相同的单元、对应 observation/source/candidate，以及独立请求中的同一模型配置。模型配置仅由受信服务端装配，不允许模型或普通用户提交可执行命令。

DeepeningSource 从冻结 part 的已提交父单元读取唯一目标源，SHA 与人口快照相等；只获取该源并复制到 grant 私有目录，原对象及共享文件不删除。已发布 analysis.json 通过 ResultReader 索引只读取选定 finding，复用原前置分析及请求构造，不解码整份分析或重新解析 Trace。前次已完成发布验证的不可变分析资产不再全文件重复 hashing；读取器仍校验文件身份。源 CAS 已被清理时明确不可用，不回退猜测共享路径；源重新获取能力仍待接入。

DeepeningExecutor 通过 ProcessWorkExecutor／ProcessTree 启动 deepening_child，私有门令和 ObjectRef 跨进程，复用既有 Codrax prompt、容量门及结果适配。模型进程及孙进程归属同一拥有树；取消须同时等待宿主准备 IO 停止和子树停止，之后才清理私有输入并返回释放证明。Windows 已停 Job 的继承句柄可能短暂关闭延迟，只对 winerror=32 有界重试；字节仍在时不得归还存储额度。正常模型输出保持 status=candidate，尚未通过因果验证，不直接覆盖确定性结论。已确认的工具超时可产生独立 timeout 结果；丢失确认仍为不确定，不能伪装正常。

共享超时熔断按同访问域／不可变模型 profile 聚合，而非单个任务：开始调用前的同一事务绑定 profile 并检查 opened；执行结果按 plan/observation 唯一记账，不可改写或重复计数。累计至少三次达到 1200 秒上限的超时，且占已记账执行至少一半时打开，已在途调用允许收尾，后续调用在 reserved 阶段被拒绝，不自动补选。短超时不计长超时。熔断不自动复位；当前须使用经过授权的新配置修订继续，管理端显式复位入口尚未提供。该健康账本是运行控制，不参与根因数学计算或冻结语义预算分配。

独立候选事实：受控 Trace 收据交付调用 codrax_runner.delegation_candidate_facts，复用同一个 _delegation_eligibility（受控 LLM 准入，不重判 C++ 根因），记录目标丢帧的 observation／source／metric 身份、排序所需 count／窗口及原 audit。仅读取两个准入阈值，不解析可执行路径、不暂存 Trace、不启动模型、不改变 findings。policy_version=single-frame-delegation-eligibility/1；source_readiness 始终 requires_source_validation，语义 eligible 不是可直接派发。候选字段超 7 MiB 标 unavailable／records=null，不能当成没有候选，也不阻断主报告。

候选排序内核 DelegationOrder ABI 1 已接入现有 delegate：保留 count 降序、max(0,end-start) 降序、observation_id 升序、完全相同键稳定的旧约定。整数时间差在 C++ 用任意宽十进制精确运算，不转 double；混合浮点窗口沿原双精度减法，并用精确整数部分／小数比较避免大整数精度塌缩，UTF-8 正常 Unicode 字符顺序与 Python 字符顺序一致。Python 只装配紧凑列及投影选中引用；空集合早停，无旧 Python 排序回退。新增 ABI 缺失需显式重建，预算比例和候选准入不变。此是冻结选择的共用数值基础，不等于跨节点完整分配／消费已经完成。

常见 int64 时间戳使用 perfsage_delegation_order_i64 紧凑通道：NumPy 装配连续 count／start／end 和 UTF-8 blob／offsets／lengths，C++ 借用 string_view，不逐行复制字符串；时间正差以 uint64 表示，允许跨度超过有符号 int64 而不溢出。其他合法大整数／混合浮点继续使用同一 C++ 模块的通用精确通道，不回退 Python 排序。通道选择只按数值布局，不改变选择语义或缓存。

每份新 receipt 的 candidates_ref 指向 codrax-case-candidates/1（8 MiB 有界），绑定 receipt Ref、批次、指纹；首次发布完整对照大收据中的候选事实，后续只读小对象，校验域、身份、冻结目标归属和重复 observation。旧条目无引用为 not_recorded。正常恢复只选必要 header 字段，不读取候选元数据；历史无索引 codec 仍沿已有显式读取约定。配额／候选冻结选择、输入重获取验证和跨节点调用未接通，不解除模型门禁，不新增第二套准入或根因规则。

整体 Trace 单元派生交付：trace-analysis 显式请求 capture_case_receipt，未分用例的整体分析在事实、取证、调查、验证完成后通过既有 pack／write_checkpoint 保存一份同 schema 收据；不重新查询原始 Trace、运行根因或制造空统计。该选项是执行交付要求，不进入用户 configuration、事实缓存或预算身份。普通 facade 默认不增加此 IO；engine-analysis 不隐式改变历史任务。成功 resume 只有同指纹单份收据存在才能沿用该派生交付。已走 case-batches 的原有收据路径不变；仍有多份收据或未实现的输入类型时保持显式门禁，不猜测文件顺序。

多收据交付扩展：受控引擎按实际有序消费后的 ReceiptReference 序列写 case-receipts.json（case-receipt-order/1），而非 glob／hash 名称推断。节点核对安全文件名、唯一性、header fingerprint／batch_id，再复制 immutable 收据；多份的引用序列保存为 codrax-case-receipt-index/1（最多 4096 条、8 MiB），结果 envelope 只含 case_receipts_ref，仍限 64 KiB；inline 单份继续可读，与 index 不可并存。索引是 internal 派生元数据，不是用户下载文件。旧多份文件没有权威顺序时不猜测补索引，需要新任务。

CommittedCaseResults 按工作单元、内部收据顺序消费，逐份核对源身份／side／SHA-256 对应 frozen inputs 的连续切片，结束必须准确覆盖全部；缺源、重复、反序、跨域都拒绝。统一报告将内部分片展开为原有 combine 输入，数值归并仍复用 C++，无需重新解析。此项仅扩充 P4 交付协议，不变更分析缓存或调查预算；发布时节点写方与汇总读方需统一支持 index/1，不能将旧读方忽略未知字段当作完整验收。前段“多份显式门禁”在存在新有序索引时由本扩展取代。

ProcessWorkExecutor 只接收已冻结 WorkUnit／WorkLease，通过服务端 command_for 与 owner_factory 装配，客户端不能提供可执行命令。每个 grant 的私有目录不超过一个执行器；描述和完成收据各限制 64 KiB，不运输完整 Trace。拥有者登记后才打开随机 token 启动门。取消先登记 tombstone，取消早于启动也不能随后开跑；运行超时或失去租约终止自己的进程树，不凭裸 PID 杀死未知进程。

Windows Job 用 ActiveProcesses 计数核对根及后代全部停止；根退出不等于完成停止证明。POSIX 未能证明进程组消失时保持未停止，不对可能复用的 PGID 强行发送信号。本轮实测 Windows 路径，Linux cgroup／进程组真实验收仍待完成。清理只针对登记 grant 的私有 scratch，先确认解析路径、拒绝链接及 junction；不删除外部 Trace、已保存产物或共享引擎工作区。后者需要单独 release_storage 证明，默认不宣称存储释放。

analysis_child 通过单个 `codrax-engine-task/1` 对象接收受控相对 workspace、冻结 run_id、resume 标志；调用既有 tasks.execute_task，并保留现有普通帧／窗口／启动的内核路径，未新增 Python 根因规则。当前支持已经本地获取并冻结的引擎任务；planned_sources 的获取拥有者和跨节点源物化尚未接入，不默认一次下载整版本。引擎结果流式写入对象存储，返回一个 `codrax-engine-result-set/1` 引用；清单成员只包括报告及分析结果，analysis.json 标为 internal。PublicationService 在事务外核对清单、每个成员的内容散列、访问域与可见性，缺少报告或分析结果不能提交。子进程的既有引擎状态是计算检查点，不是对外第二个任务权威；控制台切换仍是独立门禁。

P4 计算额度绑定：WorkLease.workers 由实际 claim 的 ResourceDemand 提供，renew 保留该分配。它进入受控启动 envelope，而非用户提供的分析描述；analysis_child 将其作为 execution_workers 交给 tasks facade。Trace 的导入 scan／local tools 使用独立 runtime_workers，分析使用已有 workers 运行参数；Fence／启动的准备、下载和分析池沿用同一获批额度。普通调用未提供 override 时仍保留原有参数行为。当前引擎执行入口支持每单元 1..64，部署总容量可大于单元容量；窗口不再另设 32 上限。

运行额度不改 request.configuration 或 import.config，预算、策略、源身份及分析 fingerprint 不因分配改变。不能把 grant 写回 profile 或重新生成冻结请求。结果集可记录 execution_workers 作为运行元数据，不参与根因或匹配。此次只接通 runtime 执行器的额度，既有 workbench 调度尚未改用该提交权威。ProcessWorkExecutor 停止后释放进程对象引用，不为每个已完成单元保留原生进程句柄；停止／存储收据仍可重复查询。

### P4 控制台原子发布与终态保护

当前生产控制台仍以 jobs 为唯一任务状态，不同时启用 runtime_task。workbench.job_authority 是当前取消和 worker outcome 的共享裁决实现，worker.finish 的原 SQL 已删除；普通／管理员取消、监控资源取消和停服取消委托同一实现。完成／部分完成后迟到的取消不能写 cancel_requested，旧 attempt 不能修改新尝试；已终态 outcome 重放不改完成时间，不将后到的失败覆盖成功。非终态引擎 ack 进入 recovery_required，不伪造完成。账号启用与项目存在约定沿用当前授权实现，不恢复已退役的 membership 权限逻辑。

publish_job 的 outcome_status／outcome_progress 将产物和证据登记、jobs 终态、attempt 终态合在同一短写事务。文件读取、散列、输入质量摘要及进度读取均在事务外。最后事务复核 attempt、取消、授权、冻结 request、engine_run_id；报告或分析文件缺失不能完成。插入后任一步异常全部回滚。发布明确返回 True 才表示接受，None 表示拒绝；worker 不再忽略拒绝而返回成功。服务恢复同样使用该原子提交，避免完成任务又被标记 worker_lost。Native window_task 的 completed／partial 是计算完成收据，晚到取消不能改写它；服务取消在提交前仍可阻止对外发布。

监控使用的是采样快照，取消前须重新看当前 attempt／终态；即使资源样本先看到 running，期间 worker 完成，也不得再取消已完成引擎。该修复仅改变运行竞态的错误行为，根因、帧统计、取证范围、预算和缓存版本不改。完整 durable work-unit／outbox 控制器替代、全量状态 transition 与节点物化仍是后续门禁，不能据此宣称控制台已切换 Temporal／PostgreSQL。

控制台生命周期进一步收敛：begin_attempt 在短事务内检查排队状态、旧 attempt、取消、授权与预约时间，原子登记下一尝试；bind_process 再检查同一尝试仍有效，之后才打开进程门。进程绑定失败或取消时只停止本调度器持有的树，失败记录同样带 attempt 条件。active 表保存实际启动 attempt，旧树的采样／退出不得使用当前行的新 attempt；更换所有者后清理旧树，不写新尝试。record_process_exit 保留已发布终态与完成时间，未确认成功仅进入恢复状态。队列拒绝、服务恢复、显式 resume 也使用该权威，调度器已删除对应状态写入 SQL。

resume 只允许当前失败／取消／恢复状态，保存服务端 resume_actor，不立刻增加 attempt；下一次 begin_attempt 原子分配。引擎变更不能恢复。已排队的显式恢复拒绝旧 worker 迟到 outcome；恢复发布不能重新打开终态或已取消所有者。此阶段沿用现有 jobs／attempts 表，不新增兼容状态库或修改冻结分析数据。

### P4 控制台持久提交与取消意图

持久调度投影：runtime_unit_schedule 保存冻结 semantic_ordinal，runtime_dependency 保存同任务先序依赖，二者与单元登记同事务；旧计划初始化时仅对缺失投影解码一次，身份、请求、预算和 descriptor 不改。execution_snapshot 用 SQL 计数及依赖 anti-join 按页返回 ready 身份，不读取整计划 descriptor，不向工作流传大型输入。claim 同样以依赖索引核对已提交屏障；已租用、未封存和取消／终态计划不再作为 ready 暴露。此为运行 metadata，不迁入 C++ 计算内核。

大 DAG 补充：result-assembly 的持久 descriptor（含依赖列表）允许最多 8 MiB；删除依赖后的执行主体仍限 64 KiB，其他阶段仍沿原完整 64 KiB 限制。仅扩大服务端关系元数据，不扩大进程 envelope／RPC。依赖按 512 身份页批量查询父任务和 ordinal，逐原顺序执行原错误判定，边以 executemany 同事务写入（PostgreSQL cursor pipeline）；不逐边解码 parent descriptor 或等待逐条网络往返。稳定 unit_id／descriptor digest、依赖屏障、封存和恢复约定不变。

TaskRepository.result_snapshot(task_id) 用一条 LEFT JOIN 语句同时读取权威请求修订及按 semantic_ordinal／unit_id 排序的提交引用；保留未提交项为 None，区分空计划和未知任务。CommittedCaseResults 不再对每单元独立查询提交，避免 N+1 连接，也不混读不同数据库语句时刻的请求／提交视图。对象校验与读取在 SQL 结束后进行；这是 metadata／IO 编排，不是 Python 统计或根因决策。

持续补位：snapshot.dispatch_limit 是部署给出的工作流在途上限，不是用户 configuration workers。工作流保持稳定身份到 Activity handle 的映射，任一完成即消费并重新查询补位，不等待整页；排队尚未 claim 的身份不重复提交。实际跨节点 CPU／驻留总容量仍由仓库 grant 裁决。取消和失败先取消、等待所有在途 Activity 收尾，再请求有停止证明的终态。continue-as-new 提示到达时停止接纳、排空在途后续接，不丢失活动或重新分配调查预算。调度命令序列改变属于工作流版本变更，正式发布须先排空旧工作流或使用 Temporal Worker versioning；不能对旧历史宣称无条件回放兼容。当前尚未切换生产控制台。

显式受控原始对象生命周期：codrax-trace-source/2 使用独立 managed-inputs 物理命名空间，与旧 source/1 和结果对象隔离，即使字节相同也不共享删除目标。ManagedSources.create 在对象级文件门内登记上传准备 owner、发布字节、标 ready；reuse 给仍 ready 且存在的对象增加新准备 pin，不重复上传，已回收引用明确要求重新接入。Source2 只通过受控生产者创建和认领，不允许未登记使用者绕开 pin 协议。

封存计划后 bind_plan 核对单元 descriptor 摘要，按稳定对象顺序建立 unit pins，再同事务释放原准备 pin。普通 source/1 的行为不变，source/2 任务未装配生命周期时拒绝登记。每个单元提交且该单元全部 grants 已释放后才释放 unit pins；取消／失败任务同样必须完成停止证明。仍有其他单元／任务或准备 owner 的 pin 则不回收。未交接或中断上传的未知准备 owner 保守保留，需要后续准备工作流证明后清理。

collect 有界读取候选，在同一对象门内重新校验 ready／deleting 和活跃 pins，短事务标删除意图后退出 SQL，再只 unlink 精确 Source2 对象。失败意图保留可重试；新上传／复用与回收使用同一门，旧扫描不得删除新 pin 的对象。对象门实现为当前本地／共享挂载文件锁适配，真实跨节点挂载和 PostgreSQL 新表仍需独立验收，不能泛化成任意云对象存储的条件删除。Worker 在提交与停止记账后尝试回收，失败只记维护错误，不撤销成功分析。最终报告不重新读源对象，可在源回收后继续汇总。共享原文件、未知历史对象、结果和派生收据均不删除。

统一报告工作单元：codrax-analysis-plan/2 在全部 trace-analysis 单元之后冻结一个 result-assembly，dependencies 为原语义顺序上的全部用例 ID；旧 plan/1 需重新登记，不向已封存计划追加单元。NodeAnalysisCommand 通过一次数据库查询取得当前依赖提交，8 MiB 以内的 commit 引用集合进入对象存储，启动 envelope 只放 assembly_ref 和完整单元 descriptor 摘要。大 dependencies 列表不运输在 64 KiB envelope 中，节点恢复后须核对摘要及依赖次序。

各用例结果携带校验过的规范化 configuration 引用；汇总核对配置一致、所有源 ID／side／SHA-256 完整且无重复，并使用已保存的 scope 及质量数据。publish_case_receipts 由原单机用例路径和节点汇总共用，仍通过 PopulationEvidence 外存保存展示事实、combine 及已有 C++ 统计投影完成全体分组和报告，不相加 TOP 表、不重新解析或调查。Operation inventory 计数／截断差额交由 DiagnosticCounters C++；旧列表和字段口径不变。原生分析 succeeded 仅在运行边界映射为任务 completed，analysis.json 保留原状态。

全部用例提交并不等于任务完成，最终报告单元提交才可通过原封存计划完成门禁。该单元可独立重试，复用全部父提交；取消／丢失所有者仍经整树停止、发布 fencing 和节点存储释放证明处理。此阶段适用于已准备的确定性用例对比；共享 LLM 调查预算、baseline-only 测量、非法／无检查点输入的通用汇总、中心输入对象生命周期和生产控制台单一权威组合仍需后续门禁。

统一结果的计数归并组合点：DiagnosticCounters ABI 1 接受小型元数据分组、数值类型及十进制字节，C++ 按原次序处理计数和 ineligible_reasons。整数使用任意长度十进制加减，不收窄到 int64／float64；出现浮点后按原逐次 double 加法处理。Python 只装配列并恢复 int／float，不保留第二套计数求和。列表、状态和其他元数据沿原规则投影；coverage_ratio 的原显示舍入仍保持。新接口需要重新构建库，缺能力明确报错，不静默回退。非数值或不可表示的非有限浮点结果被 ABI 明确拒绝。

完整派生事实交付：单批次结果在可选 case_receipts 登记一个 codrax-case-receipt/1 引用、batch_id、fingerprint 和 internal 可见性，不加入用户报告 members。采用原自包含 indexed case-checkpoint/1 字节编码，保留事实、证据、质量及预算，不重新创建 Trace 快照。发布校验散列、访问域、schema、可见性及实际 header 与引用清单一致。旧多批次任务不按 hash 文件名重排。

CommittedCaseResults 按已提交单元 semantic_ordinal 逐 shard 读取，并核对完整 source ID／side／内容散列及次序与冻结输入相同。未提交、缺可聚合收据、源人口变化或非法引用明确拒绝，不当作零或重开 Trace。LocalArtifactStore.local_read_path 是挂载适配器的只读索引文件能力，不跨节点运输内存句柄。当前只交付统一汇总的完整输入，最终统计和报告阶段尚未实现，不能以相加若干分报告的数值代替。

工作单元规划组合点：WorkPlanner.freeze_request 保存 codrax-analysis-plan/1 小描述，其 configuration、plan_revision、codrax-registered-sources/1 和准备产物引用同属不可变请求；plan 只从 TaskRecord.request_ref 读取，不接收调用方事后替换的配置或源列表。全局源清单最大 8 MiB、准备元数据最大 16 MiB，工作流只运输它们的引用。单元继续使用 64 KiB 请求及 1 MiB 准备片段上限，不运输 Trace 字节。

规划复用 case_batches.source_batches 与现有 indexed scope ownership，保留原来源次序、目录优先身份、共享／未知批次及同用例执行 ID 的双侧共同作用域。准备别名只用于候选定位，原 scope 行／时间域／操作索引保持；目录覆盖和 inode maps 建索引后按源集合截取，不逐批扫描全量元数据。semantic_key 由归属、执行身份和有序注册源生成，attempt 不进入身份；ExecutionCoordinator.register_prepared_plan 完成既有登记与封存，可幂等重放。

当前多单元配置启用 llm／codrax 时明确 UnsupportedExecutionPlan，不能把整任务调查额度复制到各个单元；baseline-only 批次同样明确拒绝，不能丢弃必要测量或把它计零。这两项要求专门的全局冻结调查预算和基础测量适配，未静默关闭配置或转走旧路径。此版本可执行已准备的双侧确定性用例单元，但整体结果汇总／报告投影、中心源对象引用保留与回收、生产控制台权威组合仍是独立门禁，不能据多个单元提交宣布生产版本报告已经完成。

节点输入交付补充：`trace-analysis` 单元接受一个 `codrax-trace-unit/1` 引用，描述限制 64 KiB，包含冻结 configuration 与按稳定顺序排列的 inputs（side、原始文件名、codrax-trace-source/1 引用）。当前只适用于独立 Trace／双侧 Trace 单元，不宣称保留正式测试用例、操作、inode 或窗口元数据。正式测试 source plan 在完整元数据物化接入之前不能转换到此入口。

`codrax-trace-unit/2` 在每个输入增加注册 source_id。source_bindings 是任务装配参数，不属于用户 analysis_config：它覆盖准确的物化输入路径集合，每项包含注册 source_id、内容 SHA-256 和 side。提交与导入两处均验证内容及角色，重复注册身份、缺失或额外路径拒绝；全部通过后才修改源身份。不同采集即使内容相同也必须有不同注册 source_id；重试及不同节点使用同一注册 source_id。未提供绑定的原入口保持原身份、配置及缓存口径，不静默替换为内容身份。节点文件路径仍用于读取和检查点，但不写入冻结分析配置。v1 保留为显式未注册输入入口，不承诺跨节点身份一致。

`codrax-trace-unit/3` 增加 metadata_ref（codrax-prepared-inputs/1），只运输已完成准备的单元元数据。描述引用的对象最大 1 MiB，包含按注册 source_id 定位的 contexts、原格式 prepared_local_tools.scopes／coverage 和规范化 inode map 引用。上下文准确覆盖本单元；角色、目录、源别名及成功覆盖一致才接受。用例目录与提供的用例名／执行 ID 不一致时拒绝；空操作列表保留为空，不捏造操作。未成功或缺失元数据不能伪装为可复用的成功准备。

prepared_inputs 复用既有 scope adapter 的字段与时间域验证，不重编号或推断操作。inode map 在同次流式拷贝中校验 SHA-256，多个映射对同一注册源的归属冲突拒绝。acquisition_metadata 通过任务装配参数进入导入，覆盖节点源上下文并将成功操作目录交给原 collect 的 prepared 入口；不修改 analysis_config，不重新扫描原 stepinfo／inode 所在共享目录。规范化 map 的本地路径进入任务 sources 校验集合，运行前修改会被既有任务协议拒绝。计算与时间归属仍走原 C++／既有时钟规则。该契约接通准备产物消费，但不代表版本输入生产、全局工作单元拆分、驻留释放或控制台集群切换已经完成。

analysis_child 从服务端执行器 scratch 的 grant 散列名称派生节点独占工作区，不接受客户端工作目录；不同 grant 不共享可变检查点。物化先验证所有成员身份、访问域和安全文件名，拒绝重复及链接路径，不采用已有目录。输入流式拷贝并在同次读取校验 SHA-256，成功后才登记现有引擎任务，随后沿原 tasks facade／C++ 路径分析。原始采集文件名保留。对象源和共享原文件从不删除，节点工作区的存储额度仍要求单独释放证明，不因子进程结束自动归还。Windows 节点 IO 使用扩展路径，但既有引擎内部深目录路径能力仍是独立门禁，节点部署宜使用短工作根。

节点驻留证明的实际组合点为 NodeAnalysisCommand／NodeWorkspaceStore：仅 trace-analysis 在开门前登记 grant 的 unit、owner、node、epoch、grant_ref，并创建独占工作区及匹配 marker；子进程在物化前核对单元身份。清理回调只在 ProcessWorkExecutor 已证实整个拥有进程树停止后调用。所有权记录和 workspace marker 必须一致，路径及全部后代拒绝 symlink／junction；匹配成功才删除该目录。共享源、内容对象和外部 engine-analysis 工作区不在删除范围。清理结果持久登记为 released，可重查；未知 owner、标记变化或无法证明清理时不虚假释放存储额度。

原生子进程将自包含报告／analysis 资产写入对象存储后才返回引用；节点工作区可在最终发布验证前回收，发布仍校验所有对象和 owner。对象校验失败会拒绝提交，重试从冻结输入对象重新物化，不依赖已经删除的本地副本。小型 ownership 记录作为节点控制元数据保留，不是 Trace 驻留。该证明不清理中心源对象，也未接管跨工作单元预算、整体版本计划、节点失联恢复或控制台集群运行；这些门禁不能因局部存储回收通过而省略。

工作台 schema 5 在现有 jobs 增加 control_revision，job_intents 只保存小型通知，不裁决任务状态。任务登记及 start 意图、取消及 cancel 意图、显式恢复及新 start 意图分别同事务提交。message_id 由任务、控制修订和动作生成；重放不生成第二份通知。begin_attempt 在登记实际 attempt 的同一事务确认 start，预约或容量不足不提前确认。

取消发送退出 SQL 事务，获得明确接受才确认；丢确认可重复投递。读取当前控制修订时已过期或取消已撤销的通知不发送。失败通知更新尝试次序，避免一个锁住的引擎占满有界页面。schema 升级和服务启动对旧取消行补齐意图，正常 tick 不再全量扫描历史取消任务。引擎状态及运行号仍是计算检查点投影，jobs 仍为唯一外部状态权威。这不是完整 Temporal 控制台切换；节点源物化、分布式工作单元组合与 Linux 停止证明仍需后续验收。

2026-10-15 Running 特殊点位契约补充：perfsage_sparse_running_clue 保持三列 ABI，由 C++ 以实际 exclusive Running、观察到的 Running 和既有函数高负载门槛判断补充解释准入。未达门槛且存在正向函数执行证据时，不再受旧的 1% 总覆盖率限制；已有 API 家族保留，其他具体调用投影为 trace_marker。通用绘制阶段包装不作为特殊点位。catalog_version 为 2，status=candidate、causal_claim=false、impact_duration_ns=null，不能将未覆盖 Running 分配给该函数。Python 仅投影标签、调用证据与已有覆盖数据。scheduler_state_explanations 独立追加 running_marker_clue，与已选择的 IO／D／Sleep／Runnable 已确认结论共存；统一根因 ID 去重，未知影响量排在已测量根因之后，不作为已确认统计问题。原始确定性假设保留审计，已确认其他状态继续通过共同展示入口输出。

同次变更补齐 dominant Running 的取证闭环：新增 perfsage_running_fallback_states(states[5], duration, selected[5], count) 原生窄接口，复用原状态排序，在 Running 无法归因时补充占整个分析范围至少 10% 的其他核心状态，总数最多三个。预取证阶段只扩大事实查询 profiles，不提前改变结论选择；执行阶段仅在 Running 状态假设 insufficient 时启用备用选择。已有明确 Running 根因的 60%／80% 选择规则保持。Python 只投影原生状态索引，不另写阈值决策；缺少新原生符号明确要求重建，不静默回退。整个共享分析入口生效，不新增 Fence 专属规则。

2026-10-15 业务修正（替代同日 Running 特殊点位显示契约）：通用 running_marker_clue 不再进入报告根因列表。新增 perfsage_running_mechanism(amounts[n], names[n], name_sizes[n], n, observed_running, minimum, output[4+n])，C++ 扫描全部已量化 exclusive Running 函数组，按已有明确 API 家族聚合并选择贡献最大的一个达门槛机制，返回家族／可解释耗时／成员数／代表／成员索引。泛化 marker 家族不得成为根因；未覆盖 Running 不分摊到机制。StateDecision.running_mechanism 与假设同名可选字段保留原生选择，Python 只投影具体机制名称、贡献与成员证据，复用原根因 ID 去重及排序。既有明确函数高负载原始第一根因保持；本修正适用于未达函数高负载门槛的追加机制解释。

同帧 IO 文件证据：文本原始 mm_filemap_add_to_page_cache 按半开分析范围与同线程收集，不再要求事件时间落在碎片 IO 状态内部。每个事件保留 dev／ino_text，io_association=frame_thread_filemap；io_state_match 只描述时间是否确实命中 IO 片段，不能再作为准入条件。复用原 C++ IO 分配器对完整 IO 预算按事件／folio 页权估算，不能把帧范围关联写成请求级确定因果。无 io_map 保留原始 dev/ino；无文件证据仍可输出调度证实的 IO 等待根因，不编造路径或身份。

Trace Streamer 边界核实：官方 smartperf_host/trace_streamer/doc/des_tables.md 及 ide/src/doc/md/quickstart_filesystem.md、quickstart_bio.md 说明 file_system_sample 与 bio_latency_sample 属于需启用采集的 eBPF 数据，不等同于普通 ftrace 的 filemap。file_system_sample.file_id 与 bio_latency_sample.path 保存字符串字典索引，不能当作 inode；官方源码 file_system_data_parser.cpp、bio_latency_sample_table.cpp 与 file_system_sample_table.cpp 已核对。当前 codrax 官方 SQLite 适配器尚未接入上述 eBPF 表，不能宣称 Trace Streamer 完全没有文件 IO 能力，也不能把空结果当作 Trace 本身没有 IO。本机工具的 filemap 文本探针导出中，绘制帧存在、filemap 被计入 other/not_supported；此结论只适用于该工具版本和该数据通道。

2026-10-15 Trace Streamer 文件 IO 接入（替代此前“尚未读取 eBPF IO 表”的能力说明）：TraceStreamerAdapter 通过 trace_streamer_io 解码 file_system_sample、bio_latency_sample 和 data_dict，保留同线程/半开时间范围内的原始 IO 事件与来源表。BIO 支持实际 path 或 path_id 列；FileSystem 有路径索引时直接使用，只有 fd 时由 perfsage_file_descriptor_paths 计算同进程已观测打开/关闭/复用生命周期的路径来源。原生输入每行七列 process,type,fd,path_id,success,start,end，输出来源行索引；成功 open 在结束时才发布，成功 close 在开始时失效，失败 close 不清理现有绑定；不同进程的 fd 不共享。窗口前的 open/close 历史只参与身份解析，不计入当前窗口 IO 次数。不推断未观测的 fork/dup 身份。

官方事件携带 file_identity_source=trace_streamer_path、file_path、path_resolution/path_source_row（如适用），直接路径优先且不进入 io_converter；路径缺失不得冒充 dev/ino，仍保留 IO 调度根因。文本 filemap 继续以原始 dev/ino 查询 io_map，失败仍输出原始身份。原生 IO 预算分摊保持，官方文件事件估算方法标为 io_interval_equal_share_by_official_event，不将 API/BIO 整段墙钟时长当作线程 IO 等待。原始两路事实都保留，投影按同线程当前窗口优先使用有路径的 BIO，否则使用 FileSystem，避免重复计数。

本业务新增原始事实与范围关联语义：TRACE_FACT_VERSION 更新为 trace-facts/19-official-file-io，TRACE_QUERY_VERSION 为 trace-query/25-frame-file-io，防止沿用旧的无文件证据事实缓存。官方原始 SQLite 导出缓存版本不变，不因读取能力更新重跑相同 Trace 的官方导出。缺少文件 IO 表/记录/路径不会取消调度 IO 根因；存在 FileSystem 数据而缺少新增内核符号时明确要求重建，不引入默认 Python 决策回退。

补充 IO 来源完整性验证：BIO 优先只适用于当前线程窗口内同一已知文件路径，不会因某个文件存在 BIO 就丢弃其他文件的 FileSystem 记录；不同文件的两路证据都参与既有 IO 预算分摊。新增来源覆盖用例。原生 fd 生命周期 10000 行微基准中位 2.878ms（仅内核，不代表端到端），见 outputs/official-file-io-native-performance.json。

2026-10-15 F05 锁字段局部迁移：perfsage_lock_markers(names, byte_sizes, count, rows) 每批一次调用，按原输入顺序返回十四列：类型、有效显式 Linux TID、锁名／显式 owner 原文／报告 owner 名／报告数字／等待位置／阻塞调用六组 UTF-8 字节范围。借用字符串只在同步调用期间有效；空批次允许，嵌入 NUL 拒绝。显式 owner 限 1..INT32_MAX，溢出保留原文，不转换为线程。Python 只还原字段、去重与关联既有已取证节点；不新增 owner 选择规则或默认回退。

源码核验有意修正旧元数据：AOSP android-16.0.0_r1 monitor.cc 的 PrettyContentionInfo 使用 GetTid()，并非 GetThreadId()。未建立设备组件映射的 monitor 点位不再错误命名 owner_runtime_id，改为 owner_reported_id（原文）和 owner_id_semantics=producer_version_unverified，报告显示“记录 ID，线程身份待版本核实”。历史已保存的 owner_runtime 字段仅保留旧展示读取，不参与新判断。此变更不重新解释旧报告、不改变第一根因、预算、排序或影响量；不据采样 owner 断言整个等待区间持锁，不从 futex 或 Sleep 推定锁对象。固定源与字面摘录见 public_lock_owner_sources.json；未知版本不冒充 AOSP 16 已验证实现。


### 原生依赖交付的集成边界（2026-10-16）

`DependencySource` 借用不可变 `NativeFactStore`，在首次依赖调查时构造状态源、
Running 源、等待图、Sleep 源和查询会话；同一 Trace 的后续窗口复用这些索引。
来源对象不跨 Trace／事实代际共享，Store 必须晚于来源对象销毁。注册失败或取消不发布
半初始化索引。执行预算仍由每次请求携带，不因索引复用而隐式继承前一窗口的剩余预算。

`PreparedDependencyFrame` 持有证据 packet 生命周期。子节点只消费 SleepExecution
返回的各个半开贡献区间及原生查询结果，不查询首尾包围区间，不把间隙计入状态、频率、
函数或公开机制证据；子节点自身 Sleep 从根因选择状态中排除。父节点在内核运行前绑定
子节点的调度优先级事实，判定仍委托既有帧内核。借用的查询缓冲区只在同步调用内有效。

本接口已接入迁移会话的显式窗口路径；`plan_post_and_wait` 的责任分区接口不能据此
视为已接入完整自动帧路径。自动找帧、Fence／启动选择、操作与版本对应、恢复及报告
投影仍需完整生产对照门禁。ABI 2 和 production_ready=false 保持不变。

### 整单元迁移设计与三方接口（2026-10-16，待实施）

后续完整迁移采用 [统一实施设计](../architecture-implementation.md) 和
`native/analysis_unit_contract.h`；声明落地不表示这些函数已有实现或生产调用。
来源／范围、查询／调查、比较／统计分别由三个 Agent 负责，主 Agent 统一装配。
共享头文件由主 Agent 独占修改，各模块不得另建平行协议。

整单元执行和有序派生收据归并采用独立 ABI 1，使用独立结果释放函数；不改变现有
显式窗口 ABI 2 的含义。一次执行包含范围选择到结论；跨单元归并也是 C++ 内部计算。
Python 不在两者之间重做匹配、调查、验证和统计。外层请求／结果 envelope 是传输
版本，不授权改变原业务 schema、预算、候选优先级、缓存版本或冻结输出。

同来源事实和查询索引在原生单元内共享。完整基础帧目录采用紧凑行和名称字典；
正常、未测与问题状态分开，不把问题操作白名单当全帧过滤器。ScopeEvidence 借用
缓冲必须有对应原生所有权，持久收据不能包含指针或原始 Trace 全集。

每个既有 config 字段、分析模式和输出字段须有明确的新处理者。启动、Excel、续查、
多执行 ID、版本 AB 对比与报告统计不能因原型只支持显式窗口而被删减。
生产调用探针、完整旧输出对照、生命周期、安装态及真实规模验收通过前，继续保持
未完成状态；不能仅将 coverage 字段设为 true 解除门禁。

整单元集成中，原始范围的 all-profile 调查只执行一次；验证迭代复用同代根结论，
增加显式对照查询，不重复扣减已执行根调查预算。查询尝试按来源、线程、profile、
身份及精确区间去重，可用和不可用均留证。指标观测身份仍采用原有指标／来源／
位置／时间／线程哈希；finding 信封投影不重新选择根因或调整首条顺序。
跨任务收据必须携带原 run_id、配置及显式提交血缘，不能仅凭同名来源接纳另一任务
的结果。这些契约补充属于待集中验收的集成代码，不构成行为等价或性能通过证明。

### 计算与上层装配边界修订（2026-10-16）

一次原生执行返回完整计算结论及必要的有界证据，不要求原生生成整个工作台协议。
找帧、操作匹配、启动分段、根因/机制验证、对比/影响数值与图遍历恢复在 C++；
任务/输入/模型编排、Catalog 事务、结果信封/任务审计图/HTML/发布在 Python。
Python 不得为装配缺失字段再调用旧求解器或读取原始 Trace 补算。

剩余开发按 native-parallel-index 与 native-parallel-contract 的四任务文件归属执行。
unit_continuation.h 与 unit_investigation.h 的新增窄入口已声明，尚待任务实现和集中
验收；不能将符号声明视为能力已具备。资源测量用现有 ScopeEvidence.metadata 的
有版本有界摘要传递，覆盖逐字段独立，缺失不填零。跨任务共有头由主 Agent 管理。

主控制器集成补充：native_execution 保存有序原生收据，Excel/自动启动的准备与执行
共用执行锁；恢复复用已校验结果并补交外层回调。native_result_projection 仅绑定
原始行序、结果标签和任务审计图，不重算窗口结论、启动计数或影响值。历史修订在
首次执行冻结，续查复用同一快照；Catalog 只消费限定范围内的持久化请求。跨进程
模型总体/候选旁件来自原生父收据，不能在 Python 从根因标签重新推导。模式结果的
execution_status 和证据/机制状态独立，继续保留未检查、证据不足和不可用。
实现位置与待集中验收项目见 docs/agent-tasks/native-parallel-main-delivery.md。

来源装载补充：C++ unit_clock 计算 filename-first-event/2，小型时钟元数据在原生
来源描述与诊断中保存。Unix 微秒操作区间用整数缩放、检查溢出，并按锚点不确定度
收紧可完整覆盖的区间；不能因不确定度非零将全部关系直接丢弃。官方导出资产绑定
工具/配置身份及原始 SYS 补充身份；原生只补读缺失的元数据事实，不再构建完整调度
与函数事实。恢复资产持久化补充事实及各族覆盖，源行与 SQLite row ID 域分别保留。
独立 DB 没有原始 SYS 时保持显式能力缺口；错误补充源不得作为 observed 发布。
Excel 窗口保留所有行及解析状态，启动只接受窗口内唯一应用启动并以窗口结束为
调查终点。所有平台的阶段使用已观察到的里程碑，缺失及物理呈现未知不填零。

### 版本输入传输失败与部分覆盖

HTTP 响应体短读的 `version_content_changed` 带 `retryable=true`，版本对象 acquire
在同一冻结身份下最多尝试三次，每次重新创建并清理临时文件及容量预约。
完整内容的哈希、长度声明或快照身份不符不因此变成可重试。
对象级失败以原顺序返回 `status=failed` 来源，保留错误、可重试性与尝试次数，
有效兄弟 Trace 继续进入现有原生分析；取消、身份失效和任务资源错误仍向上抛出。
部分准备成功保留 manifest.errors，作业为 partial；失败来源不得补成正常样本。
该变更属于 Python 输入 IO 和生命周期编排，不改变 C++ ABI、事实结构或根因规则。
详细行为与合成验收见 [版本输入失败契约](../version-acquisition-failure-contract.md)。

## 2026-10-16 集成交接补充：filemap 与 Fence 贡献

SYS filemap 由共享 C++ 数值解码器同时供选择扫描 ABI 和完整事实构建使用，
官方导出准备的原始 SYS 元数据补读也携带该事实；不经 Python SQLite 回灌。
保留 uint64 inode 的原始十六进制 ino_text，超出 INT64_MAX 的可选 ino 为 null，
不是来源失败。记录原始 source_offset、sys_byte_offset 引用域、dev、folio order
和页数；事实 generation 4 持久化/恢复保持这些字段。旧导出补充表读取仍兼容。

Fence scope 的 frame_decision 仅在观察到真实相邻端点时携带 present_fence_gap。
调查生产 display_evidence.fence_window_contributions，绑定原 row/source/observation，
保留帧范围、gap 范围、未裁剪主结论影响、线程参与数和 endpoint 标记。
缺 gap、缺机制收据、未检查或不完整覆盖均为 insufficient；不从窗口墙钟时间
伪造 gap，不把已找到应用帧等同于呈现关联成立。全局解释覆盖继续由原生
perfsage_fence_explanation_coverage 对原始贡献重算，不叠加分片比例。


## 2026-10-16 默认 SYS 原生解析与外部工具边界

控制台新任务（包括旧分析配置创建的新任务）与 run_trace_vnext 的打包默认配置均选择
原生 C++ SYS 解码、事实构建、查询和根因求解。安装 Trace Streamer 或设置其路径环境
变量不改变默认选择；CLI 显式 trace_streamer.enabled=true 仍可用于官方工具对照。
已有任务冻结配置与历史结果不批量改写，恢复仍使用原任务快照；部署更新并重启后新任务生效。

native-analysis-tools-request/1 只处理已完成单元的工具计划与结果，不重复解析 Trace。
C++ 冻结候选、排序、预算身份及结果应用；Python ToolSession 仅按原单元顺序持久化
预约，执行受控 IO 和 Codrax 进程。单元重试复用预约和成功回复，失败回复允许重试；
取消后禁止发布迟到结果。model_candidates 是追加候选，引用证据或声明 proven 不改变
原始第一条根因、顺序和已确认影响统计。IO 转换只补充已有 dev/ino 请求的文件身份。
完成任务可清理传输临时文件，未完成任务保留恢复数据；紧凑预约账本保留以防重算预算。
启动报告直接展示 native-startup-calculations/1 的里程碑与阶段，不在报告层重算判断。


整份输入无可用事件与选定窗口无匹配帧分开处理：原生源适配器确认全文件空事件后，
返回 skipped_invalid=true/error_code=invalid_trace，排除性能统计并保留原报告警告。
不将缺帧、缺调度、损坏、预算超限、取消或来源不可达都归为无效输入。
IO 文件身份请求只从实际 IO 等待区间提取，复用来源共享索引；官方导出模式的工具传输仍引用
原始 SYS 和它的数据目录，不将 SQLite 导出文件误交给 Codrax。


### 2026-10-16 显式启动窗口的应用定位

C++ `unit_scopes` 将自动启动检测与 Excel 显式启动窗口区分。自动检测保持原有严格
生命周期条件；显式窗口在自动候选为空时，按窗口内可归属应用的生命周期、焦点、
绘帧和提交事实定位工作线程。窗口的应用显示名不当作进程包名过滤。候选按既有
焦点、生命周期及帧/提交证据顺序排名，同分保留歧义，不任选一个应用。

同源多窗口共用仅借用不可变函数事实的紧凑索引。来源隔离、窗口半开选择、取消
及归属检查保留。print C/S/F 可提供端点里程碑，不能进入函数根因树。缺少应用提交
仍保存已观察到的启动工作，结果保持部分证据；提交不等于物理送显证明。
`start_us`、`complete_us` 与 `durations_ms.complete` 由内核从已选择的启动范围计算，
`complete_basis=external_Excel_interval_end` 仅表示输入窗口终点，不表示物理呈现。
Python 不执行第二套启动候选或根因规则。


显式窗口输入在 Python 接入取得确定的 local_trace 并完成 scan 后，将该确切资产的
source_id 绑定到原生窗口行；这属于输入身份装配，不属于找帧或根因决策。C++ 不以
应用显示名、文件名或“只有一个来源”猜测来源。窗口原始行、原始时间及输入顺序保留。


### 2026-10-16 雷达帧记录与问题分组的边界

问题分组只控制已支持影响及补充调查的准入，不控制已保存目标 jank finding 是否可见。
报告逐帧页展示有帧身份或明确帧关联的已保存目标 jank 观测，包含原因未明确和未归组的帧；不能因 groups
为空把雷达检出 8 帧、已有 8 条调查记录投影为 0 帧。概览原有影响统计仍只使用原准入
成员，显示补全不得使未知进入已确认影响。雷达计数但没有定位记录的情况依然不同，
不得虚构帧或主线程。报告读取已有结论及显示资产，不追加取证或重跑根因。

C++ 事实构建保留已记录名称，后续 `<...>` 头部不覆盖有效名称；sched_switch 的
prev_comm/next_comm 用于补齐同一 TID 的已记录名字。SYS 尾部类型 2 名称表、类型 3
进程归属表在扫描事件前读取，已提供的有效名称表优先于缩略 scheduler comm。范围计划恢复旧 Trace 自有应用
标签推断，明确业务应用标签优先，缺名字保持未知；线程名、进程名传到原有 result
包络。该元数据恢复不是“看到了某个应用就证明它导致卡顿”。不跨源匹配 TID，名称
也不消除已有生命周期歧义。本次是明确的缺陷修复，可能补回原先漏掉的应用标签、
可见帧及相应应用归类；不重生成冻结输出。


### 2026-10-16 原生追加解释与报告边界（验收中）

`native_frame_work_facts` 是单条 finding 顶层保存的有界调用与调度事实，
保留源调用身份、父子关系、半开区间、调度覆盖与 marker 闭合的区别。
它不是整份 Trace 的 JSON 副本，不从聚合名称或缩略图反推调用树。
普通分支的原始第一项、名称、顺序及影响账本保持不变。

原生控制器及全局 reducer 消费同一组追加解释 producer；全局阶段按完整已分析
cohort 建立正常参考，不能把局部批次当作完整总体。Python 冻结历史输入、执行
受控外部工具及发布报告，不重新选择根因或运行追加机制。
`analysis_execution_contract=native-complete-unit/1` 的报告必须消费
`native_frame_explanations` 与 `native_frame_explanation_audit`；字段缺失显式失败，
不能静默走旧 Python 规则。可选机制缺证据仍保留未检查或不足状态。

应用资源 lens 汇总只消费真实提取的叶子 Running、竞争线程及机制属性，
资源可用性与因果解释覆盖分开。它不重新判定第一条根因或将正常对照计入目标影响。

原生窗口包络同时保存通用 `execution_status` 与窗口业务的
`window_execution_status`（completed／partial／failed／cancelled）。C++ 按原窗口
状态与来源身份计算后者、`trace_count` 和 `invalid_traces`；Python 只投影公共状态。
全部区间位于 Trace 外不能因原生调用正常返回而成为分析成功，无效输入跳过也不表示
观测到了正常帧。完成结果的恢复同样检查持久收据中的原生 artifact 身份，不能仅凭
业务指纹复用上一版内核漏帧的结果。

原生调查请求的 profile 与共享事实的 query_profile 分开：复用 all 事实不授权浅请求
展开等待依赖、渲染子调查或消耗深查预算。共用调查实现接收程序装配的请求深度，
渲染子范围继承该深度；原有公开 ABI 不变。覆盖统计读取实际逐观测测量／调查结果，
不以自适应分组的维度视图替代，也不把完整事实、正常对照或未检查观测直接计为深查。

版本操作的跨执行总览复用 `operation_identity` 的规范字段，只移除执行 ID 维度；
合法用例／应用／操作字段别名不能造成跨用例合并。数据接入侧的原始角色保留为来源，
分析角色以明确 `dataset_roles` 为准，来源、操作与覆盖记录必须一起投影。
报告使用已发布假设状态，原始 `validation_hypotheses` 仅保留为审计，不能覆盖最终降级
或把未明确原因计入已确认解释覆盖。

### 原生一致性修复：真实预算、来源摘要与发布边界（2026-10-17）

原生调查对 population 计划受管的根观测执行实际浅／深准入，不能先深查所有观测再改标签。
后续 `all/deep` 请求只能凭同源、同观测、完整原范围身份授权，将自身的浅结果在原位置升级；
候选摘要和展示事实一起更新。失败尝试防止重复消耗，但不计入已物化、充分检查或正式解释。
根观测与追加参考范围的深化失败均将 `not_checked` 收据保留在诊断项的
`attempt_receipts` 中，不追加到正式 `explanation_receipts`；原浅层收据保持有效，
只有已授权且成功完成的深化可按原身份替换，真实身份冲突继续报错。
成功深化也更新关联线程的同键收据：其 scope 必须保留已授权父范围的 ordinal、
source_index 和完整 observation；收据自身的完整 scope、mechanism、id、signature_key
仍须与被替换项一致。仅 observation_id 相同不足以授权替换。
启动和显式窗口保持其既有入口授权，不套用与该入口无关的代表人口空列表。
最后一轮已授权取证仍执行，终局验证不创建额外取证轮次；多单元保留局部轮次及单元来源。

候选支持和正式解释分开。只有完成当前机制验证的假设可进入正式解释覆盖与影响统计；
其他机制支持不能证明当前机制被反证。候选计数、原始矩阵、缺口与未解释身份均保留。

跨单元归并只用已接收的逐观测正证据补齐全局既有精确签名的缺失候选行；不能把局部
未选代表导致的缺行当成没有支持。已有 insufficient 行不被归并器升级，缺少的全局
目标检查仍计入未检查，不能因矩阵缺行而宣告验证完成。`case_comparison_contracts`
按已接受单元顺序保存各自真实比较契约，重复同一单元不追加，不以全局契约重复填充。

`project_source_summary` 只投影既有紧凑来源／帧库存，不二次解析 Trace 或逐来源重扫全帧。
事件存在不代表完整覆盖，未记录的 Binder 配对数不能拿端点数代替，未知数量保持 null。
后端名使用真实 `cpp_fact_store`。Python 发布层复用采集标签建议和流程限制，不构造内核
根因或将建议当成已采集证据。物理执行身份由原生共用函数产生，区分采集组、用例和执行；
Python 报告仅消费已保存身份，旧结果只有执行编号时明确次数未确认。

报告重放只读已保存结论、解释和调度事实；不得为了填补显示字段重开 Trace、重新调查或
调用旧 Python 分析。原生报告缺少必需解释收据应报缺失，旧结果可保留原主结论并显式
标注补充解释未检查。全部一致性门禁通过前保留显式 oracle，不新增默认静默回退。

输入诊断 `planning_mode=source_probe` 复用单元 ABI 与来源获取，C++ 读取已有 Store
计数／覆盖和共用来源／时间定位器，输出有界质量摘要；不创建根因、分组或影响。
Python 负责扫描、转换资产和逐来源调用，每次释放该 Store 后再获取下一份 Trace。
仅最后的指标定位调用携带完整来源身份目录，原生判断同名歧义和不可用状态；Python
汇集结果，不重新匹配。临时资产位于调用者工作区或项目输出目录，取消、失败后清理
自身子树，原始文件不变。缺少计数／生命周期／完整性证据时保持未知，不能伪造零。

操作目录的记录去重与跨版本业务身份分开：同源、同区间、同业务身份但
`operation_type` 冲突的记录必须保留为不同候选；最窄覆盖区间仍相同时输出
`ambiguous_operation`，不能任意选择一条。完全重复的记录仍去重，操作类型不因此
新增为跨版本分组维度。该判定由 C++ 操作库存实现，Python 仅保留显式对照测试。

用例、执行 ID、操作序号和操作名称完整时，工具返回的 `operation_id` 保存在原始
scope 中作为记录溯源，不能额外切分帧候选人口或跨执行操作总览；两侧的记录编号
可以不同。身份不完整时不据此新增匹配兜底，保持原有显式身份路径。

未分配操作的基础帧记录继续保留由自身来源独立证明的应用、用例及执行 ID；
操作名称、序号、区间不能由候选记录或其他采集补填。未匹配状态和原因继续单独输出，
已知用例不等于操作匹配成功，也不改变正常／异常／未测量帧统计。


### 2026-10-17 帧结论时长准入

C++ 统一以半开分析范围时长的 10%（纳秒向上取整）检查结论，不附加固定毫秒下限。
新增 `perfsage_conclusion_impact_threshold(start_ns,end_ns,out_ns)` 供兼容入口委托同一规则，
无效范围返回错误；阶段测量使用 `stage_measurement / not_established`，不能独立晋升补充根因。
实测贡献不足门槛保持 insufficient，不能转为反证；缺失影响值保持未知，丢帧计数独立。
原始 TOP 调度状态分类与多状态优先顺序不变，补充解释带实测影响、门槛与调度归属，
合并后再次准入；详见 [结论准入约定](../conclusion-impact-admission.md)。

### 2026-10-19 启动独立实测贡献门槛

窗口桌面关联补充：窗口自有工作兜底和显式线程范围不得省略桌面关联状态。
窗口与自动卓易通启动共用原生同源点击／启动双向唯一匹配；已知目标 bundle 不符
不能退化成其他应用的时间匹配。重复窗口按同一线程／激活身份去重，不构成多个
启动候选；自动检出的其他启动仍参与歧义检查。明确输出 matched／unmatched／
ambiguous、候选数、同源时钟及点击源引用。窗口裁剪可保留唯一重叠自动启动的
既有关联，不扩大用户范围；响应终点在窗口之前时不发布负时长响应。

显式卓易通自动启动在同一应用线程内，从首次生命周期激活聚合到首次有效的
`MSG_WINDOW_FOCUS_CHANGED`，聚合范围内的后续 Start／Resume 作为阶段保留。
完整的非失焦事件以开始时间作为首帧完成口径，`application_window_focus` 保留原始
线程与事件引用。应用提交、首绘及可关联的送显仍分别保存为观测证据。
Trace 结束或激活后 10 秒内没有有效获焦时，保留有生命周期证据的未完成观察，
首帧为 `not_observed`。纯焦点候选继续要求同源唯一桌面点击。
显式 Excel 时间窗继续以用户范围为准，自动候选用于辅助桌面关联。
已关联时委托既有桌面事务→RS 消费周期→Fence 端点解析，不以桌面进程存在或
只有点击就声称响应已观测。窗口索引按源复用，Python 只展示保存结果。

启动使用原生 `startup-absolute-impact/1`：10 ms 实测贡献下限，不再取整个启动
总时长或 Running 的 10%。函数选择为 10 ms 独占 Running、零比例下限；覆盖、
因果证据及所属调用完整性要求保留。帧使用 `frame-scope-ratio/1`，继续取半开
分析范围的 10% 向上取整。根 finding 及原始状态结论携带 `conclusion_impact_policy`，
结论保留 `impact_threshold_ns`；子调查从明确启动观测继承策略，补充合并与优化
建议使用同一原生策略，Python 不重判准入。

C++ 内部 DependencyRequest.conclusion_minimum_ns 默认为 -1，保持帧语义；
启动显式传入 10000000。`analyze_frames_with_impact_threshold` 接通真实等待
分支及绝对校验。现有 `perfsage_analyze_frames` 仍委托默认帧策略，不修改其
C ABI 请求布局、数组步长或公开帧阈值接口。范围验证、取消与返回顺序保留。
这是明确的业务变化，不重生成冻结输出基线；旧结果需重新分析，报告不能将
已保存 insufficient 自行提升为 supported。

启动深度明细补充：C++ 在已测量的共享函数排序上发布
`function_detail.workload_details`，最多 5 个达到本目标门槛的独占负载项。
每项保存 calls、独占／包含子调用 Running 与 wall、代表性已记录调用 path、
path_complete、work_kind（recorded_leaf／residual_self）及最多 16 个源调用引用。
路径最多 64 层，缺祖先或遇到环标记不完整；不能将代表路径当作全部调用具有同一
祖先，也不能用父级包围时长替代叶子负载。原始首因与顺序、统计及帧结果保持。
Sleep 子调查继承启动策略并携带同一明细；Runnable、D、IO 仍使用共用原生调查。
报告只展示保存的优先级／竞争线程、阻塞线程链及末端问题、锁 caller 与 IO 对象，
不复算负载或将未确认子根因晋升。缺更深点位明确保留已扣除子调用的自身负载。


### 2026-10-17 Python 旧控制器退役

用户确认真实分析结果整体可用后，删除 engine 的普通运行、分批汇总、续查 oracle
完整入口及八个专用辅助函数。生产两入口保持 native_execution 的原生单元／归并
协议；不改变根因、输入范围、缓存版本及恢复读端。历史基准改为只读保存结果，
不再提供执行 Python oracle 的开关。测试迁至实际 execute/reduce 与发布边界。
详见 [删除边界与验收](../python-analysis-retirement.md)。此记录取代此前“暂留旧
完整控制器”的阶段门禁；被测试／兼容消费者引用的其他模块须按依赖继续清理，
不声称整个 analysis 包已经删除。

第二批再删除窗口、自动启动与 Excel 启动的三个旧完整执行函数，兼容输入适配入口
仍委托同一原生单元协议。已知原始文件驻留容量在全局片段取证前按实际执行批次
预检，复用运行调度的容量函数；不改变取证选择、结论或预算。终态发布、工作进程
退出、后台清理是三个不同边界，监控指标属于保留结果而非可再生缓存。

第三批删除旧 Python parse/fact/query/root/validation/continuation 阶段组合；
窗口单 Trace 兼容入口只可委托完整原生单元，不能接受 Python 解析／求解端口。
provider-only 启动求解入口退役并明确拒绝执行，不能忽略它的范围而改走自动启动。
保存的报告、旧解析缓存读端、检查点身份与取消／恢复协议继续保留。
原生业务冻结测试继续运行，旧私有阶段对象摘要作为历史产物保留且字节不可变。

### 2026-10-18 RS1资源方案

可选optimization-evidence/1增加list_update、pread_reuse、bitmap_sampling合同；字段、原生线程/调用绑定、构建映射、未知语义和信任边界以[资源方案契约](../native-resource-solutions.md)为准。ResourceSolution仅在既有机制准入后提供纯原生参数比较/变换，复用OptimizationEvidence的有界源码读取。普通帧/Fence/启动共用；不改首根因、范围、统计、查询预算、事实身份、取消恢复；Python不计算。方案知识版本4，不扩20种配方。

### 2026-10-18 RS2专项接口冻结

ResourceSolution保留旧签名和recipe路由，现有三策略分别移至ListSolution、IoSolution、
ImageSolution；只读借用调用匹配、公共门槛和装配复用ResourceSolutionSupport。
context始终是整个optimization_evidence，三接口返回仍为SolutionEvidence，最终源码/构建/
生命周期核验由OptimizationEvidence持有。接口及编辑权以[RS2冻结说明](../agent-tasks/resource-solutions-rs2/interface-freeze.md)为准。
这次拆分不升级缓存/方案知识，不改变原首根因或统计；三个专项开始独立开发，构建、
行为对照和性能仍待交付后集中完成，不以RS1结果认定新结构已验证。

### 2026-10-18 RS2显式证据输入与共享源码核验（待验收）

现有source_contexts可携带optimization_evidence或带path/sha256的
optimization_evidence_ref。Python只在授权data_directory内读取显式资料、核对输入hash、
冻结来源绑定和源码字节；不读取Trace重建事实，不补业务授权/构建/机制证据。
sources以optimization-evidence-asset/1传收据路径、SHA256和精确字节数；C++按需读取，
核对optimization-evidence-input/1及source_id/trace_sha256，再进入既有/1机制准入。
直接原生调用的内联合同兼容；与asset同时存在按歧义拒绝。无证据不改变旧分析身份，
有证据条件性增加分析身份绑定；不升级Trace缓存，source.sha256沿用其既有身份语义。
SourceSnapshotVerifier只管有界源码字节、UTF-8、hash和精确块核验，公开词法未能明确的
情况保持未知；构建/作用域/生命周期及策略资格仍在OptimizationEvidence及专项策略。
缺失/损坏辅助资料不改变Trace状态或原首根因、统计、取证范围、预算；取消仍传播。
字段、限额、恢复和未覆盖边界见[接入契约](../agent-tasks/resource-solutions-rs2/evidence-intake.md)。
代码及生产接入测试已写，未构建/运行，等待专项交付后统一验收。

### 2026-10-18 RS2专项统一接入

列表list-update-contract/2、pread-reuse-contract/2、ImageDecoder目标尺寸/相邻解码
合同通过既有ResourceSolution路由进入共用OptimizationEvidence；原/1语义及知识版本
不变。细节和来源见[三个专项交接](../agent-tasks/resource-solutions-rs2/README.md)。
SourceQueryGeneration按需创建IoAccessIndex，使用同一source-local mutex序列化索引
初始化/可变查询标志；仅在既有D-IO scopes内追加kernel_wait_context.block_requests、
file_accesses、access_evidence。每查询最多投影256条，溢出显式标记；不增加取证窗口、
不把完成线程当等待责任主体，不把块设备范围当文件pread偏移，不叠加旧影响时长。

block_requests持久化于既有generation 4通用metadata；无端点不合成时长，旧存储缺族
为unavailable。覆盖声明追加新族；新请求质量只记block_request_quality及该族覆盖，
不改变旧quality_count/continuation完整性或io_intervals测量口径。旧io_intervals继续
仅接受其原显式字段与原端点规则；位置化解码/error事件只丰富新族，不自动扩旧统计。
因此事实身份升级至trace-facts/21-precise-block-requests、解析身份至
trace-parser/22-precise-block-requests，避免把缺新事实的旧缓存误认作已检查；旧结果
保留读端，不改冻结输出基线。缓存升级是新增事实的有意变化，不是结构拆分的副作用。

集中构建、对照、失败和未完成项见[集成记录](../agent-tasks/resource-solutions-rs2/integration-results.md)。


## 2026-10-18 E01：已保存原生审计的有界缺口收集

本增量只负责配置、保存结果解码、投递和恢复，不决定根因或重读Trace。
生产方为 `native/unit_optimization_advisor.cpp::project_optimization_advice` 的
finding顶层 `native_optimization_audit`；消费者为
`evolution.gap_collection.collect_published -> gaps.observe`。旧nested格式显式兼容；
双份相等处理一次，冲突或类型错误保持partial，不转成无缺口。审计覆盖仅为finding审计，
不代表全部范围已检查，也不激活策略、执行研究或修改业务应用。

可选 `workbench-deployment/1.evolution_gap_collection={workspace,binding_id}` 由运维
指定项目内已有EvolutionStore及不可变256KiB内绑定；绑定钉住source snapshot、
objective、routing revision和经审查topic/实现目标，不能从模型文本、HTTP路径或HEAD推断。
缺配置为not_configured。CLI沿现有settings透传，不新增平行服务或新数据库表。

`app.queued`在既有任务创建事务冻结workbench-gap-job/1；重跑/恢复不追新配置。
`artifacts.publish_job`只在completed/partial实际outcome与artifact授权的同一事务
写pending；仅注册artifact的兼容调用不制造投递。Scheduler的同实例单后台pump负责
分批消费，tick只kick；普通分析状态不由收集结果覆盖。现有GET job在既有授权下附加
脱敏状态，不暴露服务器路径、绑定identity或代码证据。

沿settings保存configuration/job/pending/receipt/job-status/namespace，单值128KiB，
每次只读有界32行待办、每批128 findings。namespace由完整EvolutionStore/run/artifact/
绑定身份摘要构成，短目录保留完整碰撞校验；同namespace真实OS锁防止游标竞争。
首批验证完整注册结果SHA，后续按固定文件身份和ResultFindings块校验，不重复hash整份结果。
每finding最多32 gaps/64 evidence refs，超限显式记录，不推断未处理部分正常。

目录、路径校验、锁打开/获取及普通读取失败均进入同一有限记账：最多5次，退避上限60秒；
真实busy不扣次数，长IO在writer外，提交时重读pending/reference/due防止并发重复扣费。
MemoryError、取消及控制异常传播；未取得的锁不由本层解锁。收集终态failed保存独立回执，
不将原分析任务改失败。Windows真实symlink权限1314在本机未验，不能以分支测试冒称OS通过。

版本为analysis-gap-collection-binding/1、analysis-gap-collection-receipt/1及
workbench-gap-selection/1、workbench-gap-job/1、workbench-gap-delivery/1；ABI、
缓存和既有数据库schema不变。A16原15场景与R1修复8场景独立通过；正式源码合入及
安装态验证另行登记，暂存验收不冒充部署完成。


## 当前执行范围 execution-scope/2（用户收敛）

用户明确“操作响应慢先不管，只考虑丢帧和应用启动”。五条建设主线继续，但当前业务目标
只有jank与startup。R14及C12/N02/P01中的interaction objective、响应scope、反馈端点和
响应指标实现/验收暂停，不作为K02/C12/N02/I01前置；不删除已交设计或将暂停记失败。
原丢帧/启动任务保持行为，未实现响应能力不能因合同存在而对外宣称可用。操作身份、
执行周期与操作级对比仍用于帧/启动归属。恢复响应主线须用户明确指示；不自动重新派发。

E01的正式八文件已按前像合入，私有wheel481资源/483包源/134原生源核验；安装态4项
全部通过，实际1次当前104r2 execute产生审计，完成保存、发布、后台pump、恢复去重和
授权GET401/200脱敏，原分析completed不变。79模块均来自私有target。原前两次因
仓库conftest路径切回src被provenance守卫拒绝，证据保留；正式结果只采用修订后的实际
安装路径验证，不冒称Linux、隔离全部第三方或真实设备收益通过。


### 下一批业务开发输入合同：O05与RP29.F01（设计增量，未实施）

O05-NORMAL-HISTORY沿cross-frame-opportunities/1追加可选comparison_evidence，
包含validator_revision/claim/status/comparison_ref/comparability/coverage/evidence_refs/missing/
interpretation_changed。coverage的eligible/examined/unknown/omitted未知为null；
status为supported_pattern/needs_evidence/refuted/not_evaluated。正常对照只反驳异常特有主张
时，不改已证实模式存在的candidate.status；仅针对原模式必要条件的完整反证才可改其状态。
候选ID、直接证据、根因/计数与旧字段类型不变；计算用C++借用冻结摘要和host真实预算。

R12-IMAGE-IDENTITY按限定accepted RP29.F01实现严格ID#解析及同来源/线程生命周期/
直接包含绑定，field_complete/source_complete/effective_input_identity_known分开。
pre-density desired不代native measured output，展示文本hash不代内容身份；
缺新增元数据保留旧已验证ImageDecoder目标/复用路径。新模块及原消费者hook交下一批，
实际typed字段/ABI按原公共owner核准后合入，当前不是可调用新API或已实现收益。

# 单帧运行时研究蒸馏增量（G00，待实施）

`R12-ART-GC` 和 `R12-ART-JIT` 属于已准入 RP28 的下一批隔离实现，
不是当前源码能力或新原生验收通过的声明。计算留在既有 C++ EvidencePacket/机制组合，
外部作者只交共享文件精确补丁，铸核负责正式接线；Python 不添加运行时规则。

- GC 执行与等待可并存，分别按既有 Running/等待交集并集计量，不能因已有等待丢执行。
  增加固定 ART 真实发射名称属于显式业务增量；保留旧成功路径、原首根因与统计。
- `art-gc-observation/1` 是独立可选证据摘要，不加入会将所有非等待行当执行的旧 gc 数组。
  由同来源/同线程生命周期/完整原始栈身份证明 GC 父调用与暂停子调用；
  `stw_observed_intervals`/`stw_observed_ns` 只表示已观测子集。
  完整总量与 `non_stw_intervals`/`non_stw_ns` 受 coverage.status/missing 约束，缺覆盖为 null。
  非暂停区间不是 CPU，暂停窗口不自动构成其他线程的受影响时长或新增已确认影响。
  不准入 RP28.P04 跨线程推断，不凭缺暂停事件判零。
- ART JIT 复用现有 method/kind/dex、同分析线程、完整切片、Running 并集条件，
  收敛旧泛名候选入口并去重；不新增第二引擎或 TrimMaps 根因。
  裸名误收修正与新增 GC 名称命中须单列业务差异，冻结基线不更新。

新增证据须走既有预算/取消和保存恢复，只追加有证据的解释；预算不足不得丢原结果。
独占任务书、精确消费者及原生正反例要求见 implementation-v2/deepseek-dispatch 两份任务书。

### O05独立审计保存增量（A00核准设计，尚未实施/集成）

unit/global 的原生 `analysis` 可追加可选 `opportunity_validation` 叶，值复用已有
`opportunity-validation/1` 审计，不改O04候选原coverage、missing、capacity_limited或status。
该叶由C++ validator及其unit/global真实消费者生产，沿既有收据/结果保存；Python存储与报告只读。
旧结果缺叶语义为not_recorded，不静默补算；audit/schema存在不等于完成证明或宿主预算授权。
所有暂存、返回树和保持副本先由既有host授权。无法容纳时仅用已预付有界降级形状或省略此可选叶，
不得先分配完整树再披露超额，不把未知写成零。最终接线与缺叶兼容、取消/分配异常原子性须行为验证。

额外control取证不证明正常帧，baseline reference可能仍为异常帧。只复用逐观测正常性、检查完成及
可信比较事实；缺人口/检查/维度时保留needs_evidence。本轮不准跨观测正常反证的partial例外，
不批准新的冷热/软件版本生产系统或广播全局M03状态，字符串presence与采集签名不代维度相等。
原模式直接证据和首根因/计数不变。本增量只开放最小保存接点，不代表O05 R3已实现或验收通过。

### WAIT-HOST-R2 owner保持期（窄C++设计核准，待实施/独验）

既有无owner输出槽的execute_unit入口保留；新增受控C++重载可接收
`std::unique_ptr<RenderWaitHostLedger>&`，全局内部wrapper可用同等输出槽指针。
显式传入、初值为空的unique_ptr是合法输出位置；无槽才默认拒绝新增WAIT附件，
不能覆盖已有未释放owner。输出槽不是预算授权，仍须验证原消费者实际完成reservation及可信unit/reduce身份。
内部组合点的程序常量可标记受控入口，但不能代替真实额度、条目或owner检查，不能从JSON取许可。

owner必须保持至本次native-owned结果树、引用副本和输出文本销毁；CABI Output的字段/析构顺序、
异常及释放函数须验证，正反公开入口都要真实执行。跨CABI后的Python/存储开销沿既有运行预算，
不宣称native owner跟踪任意外部副本。既有ABI1与JSON合同不因此改变；精确实现及新增引用保存语义仍待独审，
不把仅有重载或默认拒绝当作已接通。原分析、首因/计数/取证范围和共享总额/优先级保持。


### 工作台账号接入（2026-10-19）

认证和会话属于 Python 接入层，不进入 C++ 分析内核。密码允许 1–1024 个字符，
用户名仍为非空且最多 128 个字符；注册、改密及重置共用校验。
登录页公开默认账号 guest / guest123，并通过原有 POST /login 一键登录。
首次正确登录时事务性创建默认身份并保存 default_login_account 标记，无需先运行 init；
全新工作区也允许直接注册普通账号。
不覆盖已有同名账号，不恢复已停用账号或重置其密码。默认身份无强制改密要求，
共享工作区权限、Argon2 哈希、限流、Cookie、CSRF、会话过期及撤销沿用现有契约。
HTTP 字段、跨语言接口和分析输出不变。公开默认账号意味着能够访问服务的用户可登录共享工作区。


## 2026-10-19 窗口缩略图证据与流水线上下文保留

报告适配器按已保存函数聚合 source_call_ids、所属 TID 和已有函数事件 ID 绑定证据，
不以同名函数代替调用身份；沿用最多 12 个函数标记。合并帧图与窗口图时，主结论的
已保存事件及标记 ranges 按 start_ns 差值平移，不能用空窗口标记覆盖已定位的根因证据。
现有 aosp_frame_context_components 的 RenderThread 有界预览只转换单位并合入窗口图；
这些提交上下文不改变帧所有权、分析范围、首根因、影响和统计，不重读 Trace 或调用内核。

selection_events 复用已有展示字段，可附 purpose=pipeline_context、role 和说明，保留
原生已选择的 main/render 等顶层调用及 observed_content_paths 的提交、合成、Fence 片段。
这些标记与 evidence_events 分开，不作为根因证明。selection_relations 只引用原生已通过
关联门禁的内容路径 flow；独立提交与 UI 线程之间仍没有凭空生成的箭头。前端保留所选
函数的已保存父链、相关线程完整已有调度和精确唤醒端点，继续过滤无关调用与关系。
pipeline_gaps 明确说明 CompThread 未保存关联片段、Present Fence 未观测等待点等缺口，
不把无片段画成零活动或已排除。本次没有跨语言 ABI、缓存版本或架构类型变化。

## 2026-10-19 选中长帧与 RequestNextVSync 链路

用户确认的新口径覆盖上述多帧合并在 long_frame 下的行为：选定长帧后，只查询该帧及
已关联流水线；candidate_frames 仍保留搜索候选，不把其他独立帧或未关联 RS 批次
作为该帧根因。无长帧的 short_frames 继续原多帧调查。conclusion_scope 保存
selected_frame_and_linked_pipeline。原固定主线程首因优先级保留，流水线兜底仍按
既有实测影响选首因，不相加、不以长帧本身代替具体根因。

ContentPathIndex.request_vsync_paths(start,end,control) 在既有三周期回看范围内查找
完整 RequestNextVSync，复用 Binder 服务反查，或使用实际 sched 唤醒逐级追溯。
唤醒到下一次发送／请求之间须有完整 Running/Runnable 覆盖；再次睡眠、未知状态、
断链或冲突拒绝关联。源头须为应用同进程唯一帧号的 RenderThread 完整调用；
请求不按相近时间绑定应用。request_vsync_paths 保存 application_frame、render、
request、edges、pipeline_stages 以及 presentation_claim=false；新增阶段
vsync_request，stage_mask=32。完整请求调用参与既有墙钟并集及共用原生根因调查，
不把请求后任意 RS 周期、等待空档或实际送显当作已证实事实。索引仅借用原始调用，
请求按时间排序定位；多级反查保留循环检查、取消与原有查询预算约定。

报告只投影上述保存的关联事实及实际发送／接收时刻，缩略图标出 IPC／唤醒流，
选中长帧的补充结论须有匹配 pipeline_parent_frame，不并入其他候选帧。

链路的中转阶段也进入原生调查：每条 edge 保存 continuation_end_ns；完整 IPC
服务使用已接收时刻到下一次发送／请求时刻的前缀，调度唤醒使用已验证连续
Running/Runnable 的激活前缀。它们以 ipc 阶段（与 vsync_request 共用 mask=32）
加入区间并集，不包含 IPC 发出到接收之间未证明的空档，也不计请求之后的回复工作。
因此末端 RequestNextVSync 很短时，中间 IPC 的长工作仍能准入并接受共用根因调查。
长帧报告不把窗口级独立提交摘要混入根因列表；原始摘要仍保留。主线程首因未确认而
已保存共用内核的 RenderThread participant 首因时，显示其原有名称先于描述性机制注解。

## 2026-10-19 Fence 总览与最终帧页首条一致；IO 对象缺失计数

2026-10-25 批次排序调整：`perfsage_problem_totals` 输出的总览问题顺序仅按去重后的
影响帧数降序；帧数相同时保留问题首次出现顺序，不按累计影响时长打破平局。
普通帧与 Fence 共用此统计排序；计数、占比、影响量及单帧首因选择规则保持不变。

用户授权窗口 Fence 报告采用 overview_conclusion_basis=displayed_first_conclusion。
先完成帧页补充、稳定影响排序、未知归并和五条截断，再读取最终 analysis_results[0]；
保存紧凑 displayed_primary_problem，通过已有 C++ problem_totals 去重计数与累计影响。
总览不再从补充前的 problem_causes 独立选首因，展示名称沿用帧页原文；相同底层帧
被不同窗口选中仍各记一个窗口，重复的同一窗口身份不重复计数。未知首条按未知类别
记录次数，影响仍为 null，不作为已确认机制。原生根因、普通帧总览和检测账本不变。
保留 primary_core_issues 等旧投影用于兼容；总览 basis 标记新口径。已准入的流水线
影响可能大于主线程 doFrame，不再按主线程长度二次裁切保存的展示测量。外存帧摘要
保留该紧凑首条，不重新加载全部帧证据或解析 Trace。

IO 计数沿用既有 C++ IoSourceIndex 的同线程、半开范围内 filemap 事件统计：已有
具体路径时显示路径，无路径时显示精确 dev + ino_text/ino 及其真实事件次数，其他
对象保持各自计数。没有 IO 对象证据的 io_detail.count 由伪造 0 改为 null，报告
显示“次数未记录／未记录文件路径或 dev/ino”，不以 Sleep 段数、线程总 IO 或其他
范围的事件补齐。共享原生补充证据与 Python 只读格式化均保留该区分；不从文本
重算次数，也不修改 IO 根因准入、等待影响或原 filemap 权重估算算法。


## 2026-10-19 Fence 按整份 Trace 的应用负载选取

ScopePlanner 在 Fence 范围反查之前，按来源和平台缓存应用主线程候选，累计整份 Trace
已观测调度 Running 纳秒并降序排列；同量按 TID 升序稳定选择。AOSP 排除明确的
Anim／android.anim／android.ui／android.display 等系统线程及已证明非进程主线程的回调。
负载不使用 doFrame 包围时长、阻塞时间或仅窗口内 CPU 时间；缺失调度不能推算 CPU。
显式 thread_id／tid／main_thread_id 保持优先。应用名显示别名仍不构成线程所有权证据。
frame_decision.application_selection 保存 method、load_scope、selected_thread_id 和候选
thread_id／thread_name／process_id／running_ns／scheduler_observed；空候选、缺调度和零负载同量均可审计。
已证明的 AOSP 应用主线程即使没有任何帧点位仍参与选择，不把缺帧误作其他应用的证据。
Fence 反查、三周期时间回退及 Buffer 生产者反查均限于选定应用；没有该应用窗口帧
时保留未找到，不借其他应用的帧补齐。已关联的同进程独立提交及 RS 阶段规则保持。
鸿蒙原生 NativeWindow 客户端即使没有 UI 帧回调，也按已证明的应用主线程身份参与负载排序；
其独立内容生产者继续使用原有的类型化归属链。已证明非主线程及明确系统回调在所有平台排除。
这是用户授权的 Fence 应用选择业务修正，不改普通帧首因、检测阈值、缓存版本与预算；
没有 Python 业务回退，也不恢复其他暂停迁移。


## 2026-10-19 指定应用检查、默认结果保留及研究问答

对话 operation 参数和创建任务表单共用 application_name（可选，显式原文，1–128 字符），
冻结进任务 configuration.application_name，不从文件名推断应用。对话自动填入表单，
已有应用字段进入复用身份；用户不必再次手填。Python 只装配、发布和展示。
ScopePlanner 在现有检测／启动发现完成后，以应用、进程及已保存业务身份选择范围。
支持完整包名、已知微信别名及包名后 15 字节的 comm；不作任意子串匹配，尾缀多进程
冲突且无完整身份时为歧义。应用对应问题存在时仅查询其所属根范围和既有关联参与者；
未发现时保留现有默认分析结果。此为用户授权业务选择，不重生冻结基线或改变首根因。
frame_inventory.source_counts[].application_check 保存 source_id、requested_application、
application_key、analysis_kind、status、selection、identity_match、application_observed、
requested_frame_count、requested_problem_count、evidence_scope。状态分别为 observed、
application_not_observed、no_startup_observed、no_jank_observed、startup_evidence_incomplete、
insufficient_evidence、source_unavailable、application_identity_ambiguous。没有检测到不等于
证实应用全程不存在问题；未采集或不完整不得判定无启动／丢帧。归约保留逐来源原生检查。
报告概览和任务对话都投影该检查；说明已检查的应用、结果及是否保留默认结果。
二次追问结合已注册报告的编号事实摘录和受限机制研究文档。研究只作解释和建议，不
覆盖原生结论，不把设计／未实现／待验证能力写成已支持，不执行新调查或任务操作。

指定应用的启动检查已完成且至少有可用来源时，零启动记录属于检查完成，可发布带
检查回执的概览，而不是把“未发现启动过程”标成分析执行失败；无可用来源仍保留失败。
报告二次问答的 JSON 摘录解析在流结束时 close，按有界脚本缓存读取概览，不执行脚本。


## 2026-10-19 Fence 窗口边界与逐帧流水线匹配

ContentPathIndex.match_fence_window 在 C++ 内按同进程、同显示的 Fence 流选择
start 严格之前的最后一个 Fence 与 end 严格之前的最后一个 Fence。
原生 fence_boundary 为 [首个 Fence.start, 末个 Fence.end)，包含末个 Fence 完整时段；
端点相等不作为严格前驱。重复端点、多显示歧义不凭时间猜测。未采集起点前驱时
保留既有显式缺证据路径；已观测边界但身份链断裂时不退回旧三周期猜测。

CompThread 通过同进程、同显示及相同 Fence ID 唯一关联。在同应用帧身份和完整
RenderThread→IPC／唤醒链→RS RequestNextVSync 可证明时，选请求结束后的首个
RS 主线程帧，再按 vsyncId 唯一关联 RS 渲染线程和 CompThread。已证明请求但后续
身份缺失／歧义时记录 gaps，不以时间近邻替代。没有请求链时，选严格晚于 DrawFrame
结束的首个 CompThread，并要求其 Fence 落入所选边界批次；不跳过更早帧强行匹配。
OH 无 DrawFrame 的既有主线程帧以其结束作为就绪时刻，仍要求 RS 同 vsyncId。

路径保存为 frame_match_paths，association=fence_frame_pipeline，逐阶段保存
thread_id/start_ns/end_ns。卓易通调查应用主线程、RenderThread、CompThread；
OH 调查应用主线程及 RS 主线程、渲染线程、CompThread。WindowSubmissionIndex
使用这些已匹配阶段组成长帧，沿用既有区间并集和阈值；每个线程的根因调查仅覆盖
该阶段自身 [start,end)，不把两端 Fence 上下文、IPC 中转工作或整段窗口加入调查。
analysis_scope_policy=matched_frame_bounds_only；不改变共用根因名称、顺序或贡献计量。

Python 和前端只投影保存的事实：缩略图标明起终 Fence、对应 CompThread 帧、
选中应用帧和阈值说明。边界上下文不声明为该应用的实际可见呈现。
这是用户授权的 Fence 选帧与范围业务修正，不改普通帧规则、缓存版本、预算和取消约定，
不重新生成冻结输出基线。

窗口 Fence 同样消费显式应用选择：在来源负载候选中优先用户指定应用，绑定已有帧及
流水线范围；该窗口没有可分析目标范围时，回滚未执行的规划并委托原窗口规划保留
默认结果，不重复事实查询或扩大根因预算。no_application_frame_in_window 独立于
“未检测到丢帧”，不能凭缺帧排除问题。不同窗口独立回退，概览给出逐来源检查说明。
裁切普通帧范围时同步重映射 metric_index、scope_ordinal 与 frame_index，保持绑定
完整；不可将先前其他应用的索引留在选定应用结果中。


## 2026-10-20 Fence 窗口端点间隔与相邻性准入

`present_fence_gap` 只表示同一显示 wait 流中**相邻且序号连续**的一对 wait 返回
端点之差；`fence_boundary` 仍是 `[首个 Fence.start, 末个 Fence.end)`，两者不再
共用起点：

- 起点取 `start_fence` 已保存的 `end_ns`（wait 返回上界），终点取
  `end_fence.end_ns`；`basis=wait_return_endpoint_delta`、`adjacency=proven`、
  `timestamp_semantics=wait_return_upper_bound`；
- `ContentPathIndex.match_fence_window` 只读返回 `endpoint_facts`
  （`adjacent`、`continuous`、两端 `serial`），不改变边界、匹配或选帧算法；
- 进入 bounded 且拿到可用边界对时，若端点不相邻（窗口跨多个 Fence）、首尾同一
  Fence、序号断裂或端点区间非法，**不产出** `present_fence_gap`，改记
  `present_fence_gap_absent.reason`：`endpoints_not_adjacent` /
  `single_endpoint` / `serial_not_continuous` / `endpoint_range_invalid`；
  `fence_boundary`、帧调查、输入计数与入口阈值全部保留，贡献收据按既有规则
  降为 `insufficient`；
- 边界歧义或 `unavailable` 时委托既有反向/回退路径，**不新增**上述 diagnostic；
  既有 `external_frame_resolution` reason 继续说明歧义或缺证据，回退行为不变；
- 反向区间内核 `perfsage_fence_application_range` 继续使用其已选相邻端点对，
  `basis=observed_consecutive_fence_endpoints`，不新增 `adjacency`；
- 公用投影只在产出方显式声明 `basis` 时输出 gap，不默认升级来源。


## 2026-10-20 指定应用启动分析的默认结果保留

configuration.application_name 是可回退的应用选择，不是启动发现的硬过滤条件。
有该字段时 auto_startup_scopes 先发现默认启动候选，继承的
_native_startup_execution.application 不得提前清空候选；未提供公共选择字段时，
旧内部显式过滤约定保持。启动窗口优先按共用完整包名／comm 后15字节规则匹配
已发现的启动；未匹配时保留原默认候选及启动范围，不将用户输入标签作为观测身份。
window_startup_candidates 的 observed_application_name 来自 Trace 的实际线程；
概览应用名称和 application_check 基于该身份，不能把窗口 application_name 中的
不存在包名写为 observed。工作候选只在确有指定应用时优先该应用，否则沿原排序。
本次修正只恢复已有回退契约，不增加检测规则、查询预算或更改冻结输出基线。


## 2026-10-20 版本汇总结果所有权与内存峰值

版本任务在最后一条 native_unit completed N/N 后进入既有 C++ reduce_receipts，
不能把该日志解释为整个版本分析或报告已经发布。Python 在 native_reduce 阶段通过
既有 PhaseProgress 记录开始、周期心跳、完成／失败和已提交回执数及文件字节数。

归约器对已验证、由本次调用独占拥有的 resolved_value 保持唯一原始结果所有权；
业务分析列表只保存只读指针，原有业务兼容投影按所需字段／当前批次生成，不再
常驻一整套逐批次分析副本。原始结果保持完整，供冲突检查、M02/M03/U02/R13/O04
使用；不可把报告裁剪后的投影当成原始证据。记录合并去重表只保存散列和已拥有行的
下标，散列命中仍比较完整规范 JSON，碰撞不会合并不同记录；不另存全部序列化证据。
正向 finding 的冲突判断仍基于相同
业务兼容投影，名称、顺序、统计和原有可选证据预算保持。

所有原始借用者（含启动证据合并）完成后，再按首次接受顺序构造 receipt_index 元数据，
逐项投影并释放本次归约拥有的已消费 receipt；向最终结果转移既有归约字段所有权。
索引仍是与 unit_count 对应的有序数组；每项新增
receipt_metadata_schema=native-analysis-unit-receipt-metadata/1，并原样保留存在的
schema、unit_identity、analysis_unit_identity、analysis_fingerprint、kind、run_id、
source_identities。它不再复制 payload、configuration、budget_receipt 或其他非头字段。
该索引不是 durable receipt，也不能作为下一次 reduce 的输入；原始回执的 schema 名称
只作来源标识，不能绕过输入必须含完整 payload 的校验。恢复仍读取不可变单元检查点及
其完整 analysis、receipt、continuation 和已验证文件引用；启动回调及外部工具仍消费
原 execute outcome 的完整 payload。旧保存报告的完整索引仍可读取；新报告根据既有
unit_count/receipt_index 存在性识别原生结果，不回读索引内 payload。
不改外部不可变回执文件、请求、SHA 验证、重复／冲突／来源唯一性和恢复约定，
不删除结果、缩短调查范围、放宽预算或重生成冻结基线。全部结果本身仍占内存，
该修复消除重复驻留，不声明最终结果大小与来源总量无关。

native_unit 绑定在原生调用返回后复制 JSON 传输字节，立即释放原生结果句柄，再
解码并建立 Python 对象；异常和取消保持只释放一次，活跃原生调用不得提前释放。
没有 Python 规则回退，没有新增分析进程或切换 USS 计量口径。


## 2026-10-20 持久化和报告选择读取的内存约定

本次职责属于 Python 存储 IO 和报告编排，不修改 C++ 的事实、根因、归约或预算。
native_checkpoints 在私有临时文件中分段编码原生完整 outcome，同时计算原有 UTF-8
SHA-256 和字节数；仅在既有 publication_guard 接受后原子写入相同内容及 reference。
失败／取消自动关闭临时文件，写入失败保留旧目标；沿用 Windows 原子替换重试规则。
continuation 校验仍在持久化 outcome 完整编码之后、发布之前；编码分块与发布前检查取消。
派生旧回执沿相同 IO 路径保存，已有原生文件引用保持原身份、顺序和对象。
编码选项、字段顺序、文件 schema、请求身份、回执校验、缓存版本不变。
2026-10-21 修订：私有临时文件改为在目标目录准备，并在已有 gate 内 fsync 后原子替换
同一文件，不再整份复制。顶层 execution-only diagnostics 在执行日志消费后不写入回执；
业务／恢复字段、未知扩展和字段相对顺序保留，旧回执保持可读。物理文件 SHA 引用随实际
内容变化，语义请求身份、预算和缓存版本不变。不保留整份编码字符串／字节副本。

原生组合入口在并行批次中向 `prepared_batches` 传入
按原单元顺序分层分配 1..4 槽，优先让独立用例单元共享租约，再逐层分配余数。
每层跳过来源数不足的单元，将份额留给可使用的单元；31/8 为七个 4 槽加一个 3 槽，
32/31 为一个 2 槽加三十个 1 槽，不能只把全局上限改成向上取整。
`prepared_batches(..., slot_limit(job))` 在启动前冻结各单元的正整数上限，并与原
max_job_slots、剩余实际租约和来源数共同取最小值；未提供回调的调用方保持原行为。
未就绪队首按自己的上限预留，取消、完成阶段、驻留预算和有序发布沿用原实现。
例如 32 workers、至少 32 单元时各用 1 槽，16 单元时各至多 2 槽，8 单元时各至多 4 槽。
实际 `execution_slots` 仍受可用槽位和来源数限制，并原值传入 C++，其来源加载线程池
不得额外扩容。少量单元保留既有至多 4 路内层并行；旧共享缓存的串行分配保持不变。
批次尾部不扩租约，内存／驻留保护仍可能限制实际并发，不承诺始终启动 32 单元。
该参数仅控制槽位占用，不改变用例分组、目标／基线、
回执顺序、业务预算或请求身份；通用入口默认保留原分配。旧共享缓存仍串行。日志中的
阶段计时、同时进入阶段的单元数及预留槽秒仅作诊断，不进入业务 JSON 或缓存身份。
完整字段消费者审查与现场只读工具见 `docs/trace-batch-storage-audit.md`。

json_stream.utf8_chunks(value, encoder) 保留调用者编码选项；共享既有小块探测，
小对象使用 CPython 编码、大容器分段，传输块至多 64 KiB。
单个超大字符串的转义仍由标准 JSONEncoder 生成，不声称标量峰值恒定。
result_writer 的完整保存与 update_fields 使用该传输，证据池逐条散列、字段／finding
偏移、记录顺序、独立可变展开和自包含归档不变；错误不得替换已有文件。

ResultReader.read_metadata(*, exclude=()) 是显式字段排除能力，默认保持既有所有
非 findings 元数据读取；exclude 必须为名称集合，不能传单个字符串或非字符串。
当前带 fields 索引的结果在解码和证据展开之前排除字段；旧 JSON 无 ijson 时仍有
整份解析兼容路径，不声称该历史路径峰值有界。排除只影响投影，不删除文件内容。
reconciliation、frame_explanation_assets、external_report 排除未消费的 receipt_index；
render_run 仅读 run_id/task_graph/coverage/status。旧文件转为自包含索引文件时仍完整
保留元数据。原生判定仍通过相同代际读者的 has_field('receipt_index') 和 unit_count
存在性核对，不因排除回执而启用 Python 调查。外部报告仍消费已准备解释，不重算。

### 工作台版本源登记的写锁准入（2026-10-20）

`Store.db(write=True, cancelled=None)` 的 WAL 配置和 BEGIN IMMEDIATE 共用 30 秒准入上限；
SQLite 每次最多等待 100 毫秒，仅 SQLITE_BUSY／SQLITE_LOCKED（含扩展码）在准入阶段
继续等待；Python 3.8–3.10 的 SQLite 异常缺少 sqlite_errorcode 时，只识别标准
database is locked／database table is locked／database schema is locked 消息（可含冒号后的表名），
仍沿相同准入等待；存在数值错误码时以错误码为准。其他错误立即抛出。取得锁后的事务体和 commit 不重放，异常按原约定回滚；
读连接仍为只读，事务内 busy_timeout 仍为 10 秒。版本 acquire_item 将既有取消检查
传入 `UploadSink.finish(..., cancelled=...)`，锁等待中及获得锁后、进入事务体前复核取消，
取消返回既有 cancelled；已下载文件在等待期间保留，不重启传输。耗尽准入时限仍明确失败，
不视为成功或某个 Trace 无问题。写锁占有超过 1 秒记录 long_transaction 的耗时与调用位置；
锁等待超限记录 lock_timeout。日志用于定位持锁方，不代表已确认特定线上持锁来源。
该变更属于 Python 输入发布及服务元数据持久化，不迁入 C++，不改变分析规则、预算或缓存身份。


## 2026-10-20 原生归约的有界回执读取

`native-analysis-unit-reduce/1` 可选运行字段 `execution_slots` 复用 execute 的正整数租约
校验；省略时为 1。Python `_reduce` 将正常生产阶段额度收敛为 `min(实际租约,2)`，普通 Trace、派生汇总、
Fence/启动入口共用该接线；不从客户端配置或 CPU 总数自行扩权。此字段位于 frozen_input
之外，不加入业务身份、事实缓存或调查预算；ABI、结果 schema、原生实现身份校验不变。
阶段上限 2 来自完整 API 对照的稳定性选择；直接 C ABI 的 4 worker 能力仅用于受控验证，
其慢样本保留，不将 4 路中位数当作生产交付收益。

C++ 通过既有 `ControlView.workers` 读取连续 native unit 文件回执，窗口至多
`min(lease,4)` 项，调用线程参与计算。按实际文件大小与声明 bytes 的较大值限制当前批次
raw 字节窗口为 64 MiB；单个超限、大小未知或 metadata 查询失败的文件仍串行完整校验。
该上限仅约束瞬时预读，不省略或拒绝合法回执，不替代既有进程树 USS 上限或资源监控。
每个任务独占其文件/raw/parser/结果，不为每个 worker 复制全部结果，也不累计 N 个 future。

头部身份检查仍先于该文件内容读取；工作结果和异常按原输入位置消费。所有文件、摘要与
逐回执身份校验完成之后才进入原有全局去重/业务/统计 pass。后位 header/文件错误不抢先
覆盖前位文件错误，业务字段错误也不能跨越完整读取屏障。derived/embedded 入口保持串行。
线程创建资源不足时仅串行完成尚未调度的同一算法，不重放已完成读取；bad_alloc 仍按原
allocation 错误分类传播。正常、异常与取消均在 ABI 返回前 join 已启动线程，不发布半成品。

受控 `read_verified_receipt(reference, ControlView)` 与旧入口共用长度/SHA/解析实现；
读取和 SHA 每 64 KiB、解析扫描定期检查既有取消标志。UTF-8 先完整校验再解析 JSON，
分块保持 code-point 边界及旧错误文本，避免每个 worker 再复制整份 UTF-8 文件。旧入口
保持可调用；文件内容、第一条根因、顺序、统计、完整证据、预算、恢复门禁和缓存版本不变。

worker 数表示上限，不能据此声称全局归并/报告已并行或现场 2.06 GiB 回执已验收。
实现需以同输入 1/2/4 worker 的完整输出、墙钟/CPU/USS/RSS和取消/错误顺序验证收口。

## 2026-10-20 原生独立来源加载

完整 unit 的 `load_sources` 复用已有 `ControlView.workers` 租约，不按 CPU 数另开容量。
独立 SYS、text 与 native_facts 来源使用有界线程批次，最多 `min(lease,4)` 项，调用线程
参与计算；当前批次原始文件窗口为 1 GiB。超大单件、文件大小未知和 SQLite export
分支保留完整串行处理。窗口仅限制在途原始输入，不是 Store 或解析堆内存的保证；所有
已完成 Store 的原生命周期、全局 USS 保护和准入预算继续生效，worker 上限不保证占满。

各任务独占描述符、Builder、Store、映射和诊断，不共享可变事实、不跨阶段复制 Trace。
共享缓存发布目标或发布目标与另一来源读取路径相交时形成串行屏障，保留原顺序的缓存
发布与恢复身份校验。异常与结果按原输入下标消费；原解析失败分类与整单验证错误不变。
取消、异常和返回前 join 全部线程；线程创建不足仅串行执行未调度任务，不重放已执行来源。
范围规划、事实查询、根因和全局归约仍由既有实现消费按原序持有 owner 的 SourceSet。

该改动只在既有加载组合点利用运行租约，不改变 Python case 分组或 C++ 接口签名、ABI、
预算、缓存格式及 schema。仍需区分原始 SYS 解析和事实恢复的完整输出与峰值内存对照；
合成工作负载不能证明生产每份 200 MB、1000 份 Trace 已验收。

## 2026-10-20 原生 reduce 可观测进度（非业务输出）

`perfsage_reduce_analysis_units_observed` 是 ABI 1 的可选窄扩展；旧四参数入口与
结果 schema 保持不变。新增入口只接收同步、串行、`noexcept` 的进度回调与借用
context，回调不会在 receipt 读取子线程调用，不取得分析或 Trace 查询能力。
`ControlView` 借用本次调用独有的 `ReductionProgress`；没有全局状态或缓存变化。

生产 `_reduce` 经 `native_unit.reduce(..., progress=PhaseProgress.observe)` 进入扩展。
回调只传固定阶段名与五个 uint64 计数：`verified_units`、`reduced_units`、
`total_units`、`verified_checkpoint_bytes`、`checkpoint_bytes`。计数单位是按原顺序
提交的**输入引用**，合法重复引用也计数；不冒充去重后的业务 `unit_count`。
第一 pass 校验/解析并提交引用后才增加 verified，第二 pass 完成该引用业务合并
（或确认同一合法重复）后才增加 reduced；失败引用不计为完成。嵌入式兼容 fixture
没有文件字节，其 verified 只表示原接收 pass 已完成，不代替第二 pass 的业务校验。
bytes 只求和已登记原生文件引用的非负声明大小，验证成功后才计为 verified bytes；
不是实际 USS/RSS、IO 采样量或剩余计算量。异常/未知字节不推断，uint64 溢出饱和。

阶段为 receipt_validation、unit_reduction、global_reduction、comparison_measurements、
work_evidence、business_projection、可选 history_projection、explanation_projection、
output_encoding、native_completed，绑定再报告 result_decoding。全局阶段仍可能耗时，
即使 reduced_units == total_units 也不代表最终报告完成。阶段切换记录上一阶段实测
phase_elapsed_s；原 10 秒 heartbeat 仅重复最近计数与当前阶段耗时，不虚增进度。
不为进度重新遍历/序列化大树，不写业务 JSON、manifest、checkpoint 或缓存身份。

回调仅更新有锁的小进度 payload；ctypes 持有 callback 直到调用及取消 join 完成，
进入回调时取得 GIL。Python 回调异常由 wrapper 捕获并置既有取消旗，等待所有原生
线程结束、释放结果后在调用者抛回原异常，不被 ctypes 吞掉或跨 C++ 展开。已有
原生库缺扩展时显式拒绝该观察调用，不静默伪造进度。默认无 observer 的旧调用不变。

## 2026-10-20 Excel 窗口独立分析边界

`kind=fence-gap` 的 Excel 行已经指定 Trace、半开时间范围、应用和可选用例/操作标签。
窗口不执行自动 operation inventory、全帧操作归属、target-baseline 帧匹配、比较人口或
跨窗口代表/假设推理。普通 `trace`（含操作）和 `startup` 的比较契约保持。

`plan_comparisons` 对此明确 kind 只返回既有 `ComparisonPlan.operation_bindings` 形状的
直接行绑定；`binding_basis=explicit_window_row`，不输出 `operation_alignment=matched`。
每个 scope 的 source_id/side 来自已验证 SourceSet，window_row 来自原 row；显式
source_row 保留，未提供时采用 Excel row。case/operation/application 仅取当前行，空值
和缺列保持未知，不使用源标签或目录补猜。同一帧可属于多个重叠窗口，观察身份和业务标签
各自保持；绑定仅投影标签，不改变实际调查帧、ns 时间、取证范围、缓存或原始第一根因。
现有 finding/root-promotion/window detail 消费同一窄绑定，不依赖自动归属的副产品。

该模式的 PopulationOutput 是已经完成的逐窗口调查投影，不请求新的代表/正常对照/历史
调查。`complete` 表示控制器已终止，不虚构事实覆盖；每窗 observations/details/findings、
frame_count、explanation_coverage、窗口贡献与缺失证据保持原生产投影。与窗口无业务关系
的通用 population/operation/groups 字段不再生成；U02 的实际取证覆盖和工作摘要保留。

归约先走相同文件长度/SHA、回执身份、重复冲突、source owner 与 payload envelope 验证，
之后窗口分流只调用原有有序窗口合并、冻结行精确校验、执行状态及取证覆盖摘要统计。
不进入跨窗口人口/代表帧、M02/M03/O04 或历史根因规则，也不重新判定每窗结论。
全局 source 顺序/计数、有序 receipt_index 元数据、合法重复、缺失窗口失败占位、取消及恢复门禁
继续保留；frame_inventory 的原描述统计及完整性检查不等同于跨窗口推理，不据此裁剪证据。

本次是用户明确业务纠正，窗口字段的有意变化需单列验证；不改变 ABI、事实缓存格式或
普通模式冻结输出，不重新生成 golden。现场 operation_alignment_execution 是 execute
返回后的摘要日志，空目录 unmatched 或 clock aligned 均不能证明发生跨 Trace 比较；
来源/窗口时钟换算、范围校验、同 Trace 帧/Fence/wakeup/调用链取证继续执行。


## 成熟窗口规则恢复与原生补齐（独立候选，待验收）

规则对照为 39e508e（2026-10-12 用户稳定口径）及 9b8f131（完整旧生产链最后版本），
不是已经迁移后的 0767d80；不整库回滚、不恢复无关 Fence 扩展。端点选择、已验收的
reduce/内存/并发改进保留。先按既有刷新率阈值和完整应用帧或合法流水线工作判长短帧。
短帧固有的 function_load 仅保留详情；未证明对实际空档有贡献时不升级为窗口首因。

WindowSubmissionIndex 保留已选同源应用帧的未提交、首次提交前的未提交前缀及空绘制
观察；非前缀缺提交不生成前序序列。同进程归属、帧号、调用闭合、已采集范围及实质工作
反例继续校验。观察不是目标全集供给缺失或实际 buffer 呈现证明；不再用未装配的全目标
证据清空这些成熟局部事实。报告投影保存的原生结论，不新建 Python 根因实现。

FrameExperienceIndex 借用不可变 Store，在窗口组合点按源复用紧凑索引。优先级及四字段
结果与既有 experience_impact 纯规则 oracle 对照；真实 FIRST_DRAW、同线程事件后首帧、
DOWN 后 200ms 内 1–3 次 MOVE 且无 UP 分别归类。操作名称不参与证明，取消和半开区间
保持；Python 仅规范化和展示。原生构建必须包含该实际生产源及 smoke，不接受回退代验。

2026-10-26 统一帧范围（取代连续后缀及独立帧前调查方案）：
`WindowSubmissionIndex.pre_frame_scope` 在既有同源、同进程、同线程、四邻帧／1秒界限内
找到本帧已观测工作的起点；该起点到 doFrame 结束是一个 ScopeDescriptor，先统一判断
长帧，再通过原共享事实查询和根因引擎调查一次。保留 doFrame 身份用于精确流水线关联，
不把工作拆成两个 finding，不分别保存或展示帧前／帧内结论，也不将两次调查的影响相加。
新增范围后由共享规则自然决定第一根因及统计，旧规则的相对优先顺序保持；这是用户指定
的范围和准入业务变化，旧保存结果不重解释，不重生成冻结基线。

准入的 accounted_duration_ns 为已观测 Running／Runnable／D／IO、明确阻塞调用覆盖的
Sleep 片段及 doFrame 时长，单线程片段去重；未知和未归属 Sleep 不作为准入耗时。
Sleep 不清空同一帧中已经观测到的工作；纯 Sleep 不制造长帧。分析范围是这些事实的真实
包围区间，combined_duration_ns 记录墙钟跨度；两者语义分开，不能伪造连续忙碌。
缺少前帧或局部调度缺口保留 incomplete 和 coverage_gaps，但已知工作超过阈值仍进入
同一长帧分析；未闭合前序帧不据此扩展。不扩大查询预算，沿用共享取消和错误合同。
Python 和报告只投影此单一结果，显示统一帧时长、分析范围及覆盖限制。

内核共享 scope 路径遇到 std::bad_variant_access 时仍拒绝本次原生单元，
只在内部错误中追加 flow/substage/source_index/tid/ordinal/purpose/observation_id，
窗口组合点可附 window_row。原始异常 what 保留；不记录 Trace 内容、路径或函数名，
不增加报告字段，不把失败或部分输出发布为成功。取消、bad_alloc 和其他错误按原路径传播。
诊断仅更新常量阶段标记，不新增事实查询、完整 JSON 或正常输出的统计／根因变化。

窗口覆盖诊断区分 expected_scopes 为空（window_scope_unavailable）与来源或观察 ID 任一
缺失（window_scope_identity_incomplete）。身份取绑定后原始 observation 和显式验证过的
来源绑定；冲突报错，不以行号、路径或随机 ID 猜补。有效帧探针的首次、恢复和 reduce
身份完整；真实环境所报缺失链路尚无样本证实，不能宣称所有 scope 都曾丢失来源。


完整窗口恢复的策略快照只保存规则参数和执行身份；analysis_policy 及其派生
supplementary_policy 中 _native_execution.continuation 为固定空对象。真实恢复状态
仍由 unit outcome 的 continuation、source assets 和预算收据承载，续查请求及其身份
继续验证。原生结果投影在组合快照时排除正文，不能先完整复制上一轮分析后再删除。
这是已复现递归结果膨胀的修复，不改变事实、首因、查询预算、缓存版本或恢复令牌。

事实完整性边界：当前 ftrace Store 会丢弃未闭合函数而只记录源级 open_markers，
因此不能从结束窗口补造这些调用或声称可定位它们。raw_trace_window 给出
source_open_marker_count 与 source_gap=unclosed_source_markers_not_localized_in_fact_store，
显示 partial；已有存储函数才携带真实 closed/open 与原始边界。函数/状态显示截断时
observed_event_count_exact=false，observed_event_count 是已选候选的下界，不冒充全量。

消费者仅接受已声明 native-frame-preview-facts/1 与
context_kind=requested_window_raw_facts；未知 raw schema/context_kind 明确拒绝。
旧收据没有 raw 字段时沿既有显式兼容路径保留已有事实，不从解释摘要补造函数。

发布仅在 window_calculations 中序列化 raw_trace_window 一次；内部 plan resolution
仍供组合使用，外部 external_frame_resolution 投影精确排除此大字段，直接复制其余
字段，既不先深拷贝整个 raw 再删除，也不改变非 Fence 分析发布逻辑。


## 2026-10-21 助手等待状态与报告流式预览

现有 NDJSON `status/message` 事件新增可选 `phase` 遥测：`received`、`locating_data`、
`reading_report`、`processing`、`waiting_model`、`generating_answer`。未识别该字段的旧消费者仍按
message 展示；心跳保持仅 `type=heartbeat`，不代表模型已生成正文。只有实际进入 HTTP provider
调用前发 waiting_model；首段可预览回答正文后才发 generating_answer。provider reasoning 字段不输出。

报告只读回答兼容 JSON reply 与纯文本 SSE；text 事件始终 provisional，最多4096字符，
最终仍经原报告引用与计划校验。操作 JSON 不作为正文预览，不因预览提前执行动作。
客户端复用原会话活动条：立即收到、累计等待时间，等待模型15秒后说明响应较慢且可停止；
不猜测思考状态或生成百分比。完成、错误、超时与用户停止都清理计时器；状态和心跳不删除
已经收到的正文，跨会话迟到状态不得覆盖其他会话。原权限、动作确认、历史上限与模型超时预算不变。
# 窗口输入时间基准追加契约（2026-10-21）

新增可选 `time_range.time_basis`，进入窗口行为 `row.time_basis`：`trace-relative`、`trace-local`、`trace-auto`。旧 Excel/API 没有该字段时保留原 trace-local 语义与输出，不按数值阈值猜测。自然语言“第 n 秒/开始后/相对”声明 relative，明确“内核/绝对/Trace轴”声明 local，裸时间声明 auto。Python 输入装配仅用 Decimal 生成精确 start_ns/end_ns 十进制字符串和展示 ms，不读取 Trace 换算原点；HTTP、UI 草稿和 worker 原样保留。

ScopePlanner 在 SourceSet Store 已加载后、任何窗口查询前唯一解析。origin=该源 Store.first，合法域为[first,last]，窗口仍[start,end)。relative 请求坐标要求位于[0,last-first]且整数加法不溢出；local 要求在源域内；auto 两种有效且映射不同明确 window_time_basis_ambiguous，均无效明确 window_time_outside_trace。缺源/bounds、无效枚举、负数、反序、非完整 int64 纳秒字符串均拒绝，不扩大至全 Trace，不发布部分结论。不同 source 各自 origin，无额外 decode/probe。

start_ns/end_ns 是权威精确坐标，字符串完整逐位校验为非负 int64。resolved row 保存原 requested_time_range 与 time_range_resolution（requested_time_basis、resolved_time_basis、trace_origin_ns、trace_last_ns、start_ns、end_ns），回执精确整数使用十进制字符串。后续选帧、scope 和 raw_trace_window 共用 resolved 整数 ns，不各自换算；展示 ms 浮点不作为整数原点计算。根因/优先级/预算/缓存版本不变；新显式基准是有意输入语义变化。

## 2026-10-21 助手显式应用和历史数据定位

自然语言入口在 Python 接入／编排边界消费用户明示的应用选择。数据完整 ID、短 ID、文件名仅定位数据；含应用名或“启动”的文件名不得作为 application_name。已识别的显式应用随草案及实际排队请求保留；未提供应用不猜测。原 review／auto 准入、共享工作区权限与原生应用选择规则不变。

resource_context 保持仅有界元数据：最近 30 份数据、每份前 5 个完整文件名；消息中的完整 dataset ID、8 字符身份和最多 30 个明确文件名可执行等值元数据查询补入历史数据。被明确命中的文件名须附着到对应数据，不能因第 6 个文件或名称超过 128 字符而失去身份。文件重名仍要求用户用 ID 澄清，不读 Trace 内容、不按近似后缀选择。limits.files_per_dataset 表示默认预览上限，explicit_filename_matches 表示请求补入上限。

分析与删除／释放的复合指令返回只读澄清，不挑选其中一个破坏性动作。单独删除仍沿原确认入口。显式要求仅分析某个操作名、但当前入口没有该操作选择器契约时，明确说明不支持且不提交；不得把忽略限制的全量分析当成成功。条件语句生成 review 草案但不排队仍为合法边界，不增加执行策略或计算内核能力。


### 2026-10-21 帧内绝对执行观测（有意业务展示变化）

#### 原始窗口关键调用的独立展示预算

`raw_trace_window` 仍是 `native-frame-preview-facts/1` 的所选半开窗事实底图。
原生在现有帧目录遍历中保留窗口重叠应用帧的真实 Store call index；复用
ContentPathIndex 的 start/prefix-end 语义索引为同进程 renderer 和已证明边界
线程取有界 key calls。此操作不依赖 Fence 是否关联到应用帧，不重新解析 Trace，
不把同名/相近时间调用绑定成同一帧或送显关系。

每线程函数80、状态180、线程8、wake64的上限不变。原始关键调用及真实祖先先占
同一80预算，其后才填有限上下文；深度/祖先/关键调用超预算明确 partial，不得
通过全线程函数扫描或增加预算补齐。已选 seed 不能再被最长调用排序挤掉。
每 slice track追加 call_budget、pinned_call_count、calls_truncated、ancestor_gap、
context_coverage；partial_not_evidence_of_absence 明示省略不能当作实际无调用。
报告仅投影该状态,在线程标签提示限量/祖先缺口，不改变普通帧或启动聚焦。

raw 可追加 `window_application_observations`：domain=requested_window，items 最多80，
绑定source/thread/refkind/source_call_index及原始bounds，association=temporal_overlap_only，
presentation_claim=false、fence_causal_claim=false。此为独立原始观测，不是候选Fence关联帧；
candidate_frames/no_frame、representative、首因、帧统计、查询profile均保持原结果。
33ms wait-return gap或rate标签不自动形成30Hz适配结论。缺身份/超限保显式缺口。

raw 的 analysis_range 保留原输入半开分析窗；display_range 是实际单次原生预览查询窗。
两者 start_ns/end_ns 均为 ns、source_native_trace_time（绝对源时域，非偏移），附 source_id。
旧 raw.start_ns/end_ns、事件 clip 和 coverage 均遵循 display_range；黄色分析范围按
analysis_range 相对 display 起点投影。display_end 不超过 analysis_end。
仅已保存且闭合的 key-call 或 Fence boundary original_start 可支持前窗；下界硬夹
max(Store.first,analysis_start-min(3*既有refresh_period_ns,100ms))，无合法seed不扩。
display_range 附 basis=bounded_saved_key_context、pre_context_limit_ns、trace_origin_ns；
函数/祖先/子调用/状态/wake 均来自真正 display 查询，不只延长旧 clip。
原分析窗口 endpoints 先占现有 wake/thread 预算，其后是 prefix；单次索引范围分段遍历，
不新增查询或根因调查。普通 main→RT→pipeline 采集顺序保留，仅真超8线程时保核心身份。
前窗同占80/8/180/64预算，超限明确partial；不把被省略子树或open源缺口画成真实空白。
window_application_observations 仍只描述原 analysis_range，与前窗展示独立。

原生 finding 可追加 `frame_local_conclusion`，schema 为
`native-frame-local-conclusion/1`，domain 固定 `frame_local_absolute`。
它与 relative hypotheses、primary_conclusion、validation_hypotheses 分离；
validation 仍仅审计，报告不得直接提升其数组，也不改变原首因、群组与影响统计。
原生复用当前 scope 已计算的 project_absolute_frame，不增加 Trace 查询或取证预算。

授权同时绑定 source_id、observation_id、thread_id、start_ns/end_ns；仅完整的有限
半开帧范围、完整调度覆盖和 unknown=0、已查询函数事实、允许线程且无生命周期冲突
可令 eligible=true、closed_scope=true、constraints_applied=true。已发布 supported
根因优先。绝对主状态为 Running 且原函数内核已支持时，保留真实函数和独占 Running；
不得将版本零增量改成正向劣化。无实际 work-kind 调用（共享编码器排除 frame/binder
包络和非栈 marker）、无其他具体支持时，才允许线程级 thread_high_load 观测。
Running 主状态选择及最小量沿用共享内核与 scoped_impact_threshold，不另设比例规则。
Runnable、调度缺口、未知时间、约束排除、供给/中断等已有具体支持均不能靠该字段绕过。

conclusion 只包含原生标题、类型、实测 observed_work_ns 与少量函数计量；原有
native_frame_work_facts.resource_context.target_running_intervals 是调度引用来源，
不再复制整组函数/调度数组，也不造函数事件。causal_claim=false、
regression_impact_ns=null、impact_duration_ns=null：实测执行占用不当作新增劣化责任。

Python frame_local_projection 只核对显式授权/schema 与同源同帧身份并格式化计量，
不得重判 Running、阈值或约束，不从缺失字段或 validation 推断支持。逐帧 UI 使用
target.frame_local_observation 展示“帧内执行观测（不表示版本劣化）”，原
analysis_results、比较差异和总览统计数据保持。旧收据无新字段按原样展示；纯重渲染
不能宣称已取得新的原生授权。

最终 native_frame_explanations 发布若已纳入具体支持解释，须撤销尚存的帧内观测授权；
该追加展示不得覆盖后续已确认的具体原因。原 hypotheses 与统计输入仍保持不变。

### 2026-10-21 case 内来源批量接入

source_preparation 将当前已经准入的 case sources 一次交给既有
BatchSourceLifecycle.acquire(sources, check)，不逐项调用 singleton acquire。
VersionSourceLifecycle 继续使用同一冻结 download_workers 池、全局容量、取消与
来源校验，不新增池、扩大 case 范围或同时驻留更多 case Store。返回保持输入顺序；
单源下载失败作为该位置的显式失败保留，成功兄弟不回滚，恢复只补未完成来源。
非托管输入仍复制元数据、按原顺序 staging；解析/原生决策/释放所有权不变。

### 2026-10-21 原始窗口展示与结论关系选择

原始函数/调度状态是完整有界底图，根因关系选择不得删除该底图。只绘制已支持
根因保存的 evidence_relations/selection_relations 所引用的真实 wakeup/lock_owner，
或同源根因唤醒图中通过既有路径投影引用的边；按 source_id、relation kind、两端
thread 身份及 event ID/source_lines 精确匹配。无根因引用时箭头为零；原始其他
sched_wakeup 数据仍保存。流水线顺序关联不冒充唤醒因果。缺原始端点仅短缺口。

CompThread/PresentFence 的显示先后依已保存角色和 Fence marker thread 身份；
PresentFence 位于对应 composition 后，不按线程编号/显示名称猜测。
analysis_range 为原始半开分析区间，display_range 为实际查询保存的显示事实区间；
黄色仅覆盖前者。新原生前窗事实保持原绝对 ns 坐标和范围元数据；旧记录缺
analysis_range 时使用原输入范围。已有同源前窗 supplement 可组合，事件、clip_windows、
标记 ranges、milestones 和关系端点均随显示原点平移，绝对 original bounds 不变。
不同源不合图，不拼接未观测时段；没有前窗事实不能拉长裁片冒充原始内容。


### 2026-10-21 应用页保存事实投影与展示单位

root-cause-evidence/1.scope_views各目录追加显式app_name，展示label不是身份。
应用证据仅挂载到同app_name卡片，样本归属再核对一次；脚本先后、筛选与重复挂载
不得串应用。代表样本不用于推算分布。应用简要总结只读overview.core_issues中
main_atom_operations的已保存应用/用例/操作帧数，一次建立索引，不改变统计或根因。

application_resource_lenses继续消费内核已保存值、changes、availability与coverage。
无明确has_baseline或该视角无基线可用性时，不展示基线/差值，不把缺失补零；资源
摘要只能陈述保存事实及可用差异，不由资源变化新增根因。当前应用且仅包含同应用
的scope_key不重复显示范围列，额外子范围及其他页面的真实维度仍保留。
应用明细表每页最多20行，只创建当前页DOM；不截断数据，独立分页且筛选/切换重置。

普通帧target/baseline.platform只投影已保存scope.platform；明确harmony/openharmony
时隐藏Android RenderThread信息，不以函数名推测平台，不删除真实调度或Trace轨迹。
面向用户的保存时长文本统一ms，结构化observed/impact优先格式化；显式时长文本仅
换算带单位token，不修改TID、裸数字、原始ns事实或量化口径。影响下界仍标记“至少”。
内部gap_collection工作流/保存状态保留，仅移出用户独立面板并记录限量状态/计数日志；
实际逐原因证据限制仍显示。空跨帧规律卡不输出；规律观察不提升为因果根因。


### 2026-10-21 显式窗口报告页面组合

build_fence_window_payload已明确为Fence窗口入口。report_layout.report_kind=fence_window，
pages移除test-case/operation，原逐窗用例/操作字段仍保留；普通adapt与版本对比页面不变。
窗口复用普通root_cause_report/saved_core_evidence_report的保存事实附加与相同根因模板，
不重跑帧选择/根因或为no_frame补doFrame。窗口summary.analyzed只投影已保存trace_count，
缺失保留null；另存analyzed_window_count，避免把coverage.analyzed窗口数错称Trace数。
原窗口总数、finding/group/首条原因与原分析均不变。


### 2026-10-21 对话报告上下文与任务详情状态分离

工作台state.selectedJob是当前对话已验证的报告任务锚点，并随conversation.selectedJob/
持久selected_job_id切换与恢复。state.detailJob仅归可见任务页弹层；关闭/切页/助手
打开只清detailJob并递增detailRevision，不撤销对话报告。showJob前后均检查登录、
workspace/tasks页可见、generation、detailRevision和detailJob；poll只刷新已打开且
可见的详情，不因报告锚点自动开弹层。只有显式打开任务详情操作可以导航并展示。

对话reports/download/evidence/job读取任务元数据不调用showJob，不在后台切任务页。
迟到报告结果仅更新原会话；用户切换时不将结果注入新会话，旧快照由原report_job_id
恢复。流式/非流式连续三轮没有再次返回report_job_id时，保留此前锚点；注销清除两类
状态并阻止旧generation响应。实际删除被关联任务可解除其锚点；无新后台资源或权限。

## Native blocked subjects and cause display directory (2026-10-21)

This is an authorized display/name correction, not a new root decision or Trace
query. At final finding composition C++ binds saved wait contribution intervals
to saved same-source/thread original calls, parents and measured Sleep intervals.
`sleep_detail.blocked_subject` (`native-blocked-subject/1`) is a function only
when every saved wait contribution uniquely selects the same deepest call. Mixed
calling contexts or missing identities retain the real thread plus explicit gaps.
It never substitutes a Running top_function for the blocked function.
`native-work-function-ref/1` saves source_id/thread_id/field/id/parent_id/
source_lines/start_ns/end_ns. The id belongs to that saved work-facts field, not
a preview ordinal or a SQLite rowid. Dependency roots are bounded to depth8;
recorded call ancestor traversal is bounded to128 and uses the existing control.

`root_cause_display` (`native-root-cause-display/1`) supplies the native title
and mechanism. Python projects only a recognized schema with the same mechanism
after its existing admission/observation/model guards. Shared canonical identity
strips only declared volatile [timestamp:...]/[vsyncID:...]/[instanceID:...]
metadata. Semantic digits in HTTP2/L2 and all raw Trace names/IDs/bounds remain.
Supported nested CPU/priority causes use a common bounded signature; unsupported
nested causes retain an unresolved title and do not become supported diagnoses.

`analysis.root_cause_categories` (`native-root-cause-categories/1`) is an additive
display directory. The key is the mechanism plus a normalized supported cause
object, and can cover several applications without claiming the same code defect.
Each member contains only source_id, observation_id, thread_id, application, a
precise cause_ref {field,index,id,signature_key,mechanism,role}, and the saved
cause impact/metric refs. It never embeds a full finding/hypothesis/scope/Trace.
The field is hypotheses or native_frame_explanations. Consumers resolve only
that cause; they must not insert all frame causes beneath each category. A frame
can support more than one independently admitted cause.

Only supported native hypotheses or admitted independent native explanations
with saved contribution intervals enter categories. Unknowns, observations,
model candidates and below-threshold causes are not promoted. observation_count
is the source+target observation-ID union, including per-application subcounts;
representative_member_indices are capped at3 per application. The count basis is
`target_source_observation_id_union_not_function_calls`. Original group metric
counts remain separate in original_group_metric_counts. contribution_union_ns
is the source/thread-partitioned union of exact same-cause saved intervals only;
otherwise it is null, without whole-frame or marker-wall-time fallback. No gain
is estimated. Original finding order/status, metric counts and impact amounts
remain. Legacy adaptive grouping feature keys retain their compatibility labels;
the additive directory owns the new presentation grouping.

The harmony_dirty_layout title omits component names/counts. Actual names, local
marker IDs and source_function_ref stay in investigation_detail.component_observations.
Distinct marker names do not establish distinct node instances, and FlushLayoutTask
wall time does not identify or measure individual nodes.

Existing offline recipes can follow at most8 supported dependency roots, but
only with a real blocker identity, complete saved child coverage, and saved
disjoint interval union equal to requested_ns. native-diagnosis-scope/1 carries
that dependency_interval_union by field reference. start/end are bounding-only;
parent_scope_ref is separate. Missing identity/coverage is logged as an audit gap.
The parent128ms cannot replace Cookie's exact32.852ms union. Scheduling/priority
semantic adapters remain unimplemented and conditional/research_level1: no code
readiness, automatic change, measured benefit, or duplicate causal accounting.

The display directory resolves a supported dependency to its terminal root.
The category mechanism/object belong to that root, not to the blocked caller.
cause_ref.path is empty for a direct cause, otherwise the explicit bounded
slash path sleep_detail/root_cause repeated for each supported dependency.
field/index/id still locate the outer saved cause; the consumer follows path
to the exact supported root. Per-frame full blocked-function titles and formal
legacy groups are preserved. Known different lock IDs/addresses remain distinct
and source-scoped; categories never claim runtime identity across sources.
All newly attached nested recipe scopes remain conditional until an adapter
explicitly consumes the saved disjoint union; parent-scope adapters cannot
authorize a ready change for a child union.

### Native category report consumption (2026-10-21)

The report consumes `native-root-cause-categories/1` without recomputing category
identity, object signatures, membership, impact unions or the original root order.
A member resolves by its exact `(source_id, observation_id)`, cause field/index,
saved id/signature, role and bounded explicit `sleep_detail/root_cause` path.
Duplicate identities, mismatches or unavailable saved references produce a local
presentation gap and compact diagnostic counters; no title/time/name fallback.
Each category contains only its own referenced cause chain and proposals whose
saved `diagnosis_refs` select that exact cause path. Native application/count
rows and interval-union status are retained; representative members are selected
by the native directory, never used to estimate totals. Public durations are ms;
conditional proposals remain unimplemented and unverified unless explicitly saved.
Legacy receipts without this directory preserve the existing report. Window
receipts with synthetic window IDs must not inherit a directory in another scope
identity domain; explicit native scope-to-window membership is still required.

### Fence window native cause-category membership (2026-10-21)

Fence reduce calls the same C++ cause-directory builder after its final ordered
window merge. `observation_domain=fence_window` is explicit; each category uses
`count_basis=target_source_window_id_union_not_scope_count`. Counts are unions of
source/window identity, not scope count, frame count, call count or input-row alone.
The original frame decisions, first causes, findings, group metrics and impact
policy stay unchanged. The category interval union retains the ordinary saved
source/thread partition and does not add overlapping work for repeated windows.

Each window carries a native `window_id`, `window_source_id` and compact
`category_scope_refs`. The opaque window identity binds the frozen input window
and native source. Scope refs are admitted only by the existing long-frame branch,
or the already-supported gap-primary branch with its exact hypothesis reference.
They retain source/observation/scope identity. Final merge resolves those identities
against exactly one saved observation and detail, rebasing local detail positions;
it never guesses from function name, time overlap or Excel row. The directory
member adds `window_ref {window_id,source_id,input_row}` and `finding_ref
{field:details,index,scope_identity_id}`; its ordinary `cause_ref` still indexes the
original detail, never the synthetic/reordered report window hypotheses.

New window IDs use domain `fence-window-input/1`; scope membership keys use
`fence-window-scope-ref/1` through the shared `window_scope_identity` producer/join
helper. Both use the existing finite-number `stable_identity` normalization,
as existing scope observations do. Raw frozen milliseconds and nested saved scope
measurements can be doubles; they are not rounded, converted into identity strings,
or passed to the integer-only identity helper. Original cache/scope IDs stay intact.

One window can contain several admitted scopes or causes; one scope can be linked
to several explicit windows. Same-row different-source windows remain distinct in
the directory; the current input adapter still rejects duplicated frozen Excel
row identities rather than silently expanding its input contract. The report may
display an explicitly identified saved packet without aliasing those rows.

No admitted root does not invalidate a saved window observation. Uncovered windows
retain compact `unclassified_window_refs` pointing to their saved
`native_window_conclusion`, when present, and its original nullable causal claim.
No-frame/zero-scope windows gain no fabricated doFrame, root or impact. Existing
native progress/submission codes and summary remain authoritative, including
explicit noncausal observations. Old receipts without the directory retain the
legacy window presentation. Python joins only the explicit references and reuses
the ordinary category component; invalid references produce a local display gap.

### Recorded content participants in native previews (2026-10-21)

ContentPathIndex proof objects retain their original fields and append source_call_index
(the Store thread-local position), refkind (thread_function_index or sqlite_row_id),
source_row_id (SQLite only), original bounds, parent position and closed/open status.
source_context=containing_native_source explicitly delegates the source namespace to
the owning native SourceEntry; a declared conflicting source is rejected. A SQLite
row ID or ftrace line is never silently substituted for a Store position.

collect_content_preview_seeds validates those saved positions against the borrowed
Store and selects only producer starts in the original requested half-open analysis
range. It does not discover a new causal/presentation association. The ordinary
jank preview consumes its existing content_path_validation once; Fence windows reuse
the same ContentPathIndex.observe result for their selected, proven application PID,
even when no associated application frame was selected. no_frame remains an association
result and is not evidence that the whole application submitted or presented nothing.

Display participants use the existing 8-thread, 80-call/thread, 180-state/thread and
64-wake-edge bounds. Original producer/callback calls and bounded ancestors precede
optional context; omissions, identity gaps and truncation remain explicit. Display-only
participants never run additional root queries or change frame selection, first cause,
impact/count statistics, query budgets or cache versions. Existing real wake facts are
preserved; no synthetic Buffer/function/edge is emitted. content_preview_audit records
source/range, admitted threads and omitted/unavailable proof counts. A one-submission
window does not inherit earlier submissions from a larger scope; presentation_claim
remains false without its existing independent presentation proof. Python projects
these original facts and marks saved call positions within the same source/thread/refkind.


A separately authorized display change applies only to no_frame windows: a native
content_observation_context binds source, selected application thread/PID and original
analysis bounds. A positive independent-submission summary from that same PID and
range can set native_window_conclusion and the window display conclusion to the real
subthread's independent Buffer submission. Its mechanism is content_submission_observed,
causal_claim=false and presentation_claim=false; members carry only narrow source/tid,
path and unique-producer counts. Missing/foreign/out-of-window submissions stay unknown.
No frame candidate, short-frame first cause, formal root group or impact/count metric is
reclassified by this observation. Shallow/deep investigation identity remains unchanged:
already saved submission proofs can both be displayed without promoting root queries.

A short-window progress negative may also be replaced by an independently observed
prior submission only when the existing native same-application source/PID, queue,
sequence and closed in-window Fence-batch association is explicit and no supported
specific root is overwritten. Its scope is
selected_application_prior_submission_linked_to_requested_fence_batch: title says
prior submission linked to this Fence batch, members preserve original submit times
and real producer/Fence refs, window submission count stays zero, and presentation
remains unconfirmed. Missing sequence/batch/owner proof cannot authorize this branch.
The same proven prior calls may seed the existing hard-clamped display prefix;
bounded_window_preview_lower is shared by seed admission and the one raw query.
Shallow and deep ordinary previews share one display participant composition helper;
this never promotes investigation depth or reruns the root engine.

Display-classification members are narrow and capped at 80; eligible_member_count and
members_truncated distinguish the saved sample from the complete eligible count.
No full finding, scope or Trace array is copied into these members.
# 2026-10-21 Result cleanup sweep cost and fresh protection proofs

Retention remains Python runtime/storage orchestration. A sweep may reuse only a
lexical `Path` ancestor index of registered asset/artifact paths, scoped to one
read-only connection and invalidated by that connection's `PRAGMA data_version`.
Versions from different connections are never compared; a new sweep/connection
starts empty. Reads drain every cursor and hold no transaction across filesystem
work. An explicitly active transaction is rejected; changes during index loading
retry at most three times and otherwise defer cleanup. Any service commit forces
fresh alias loading. Per-run owner/completion/result proof, PublicationGate,
linked-path checks, continuation protection and saved manifest inputs remain.

Existing recognized work names can be discovered by one `scandir`, retaining
platform case/glob semantics and original target order. The result is not cached
between sweeps: newly recreated work remains discoverable. Protection matches
the former `target == path or target in path.parents`, not string prefix matching.
Shared-cache cleanup still acquires the engine catalog locks, rereads the current
plan, compares the SQL catalog snapshot under the service writer and atomically
detaches before deleting outside that writer. No safety check or durable result,
input or continuation artifact is removed to obtain a performance gain.


### Optional dependency priority witness safety (2026-10-21)

Saved dependency records may omit parent priority_relation when the prepared frame
has no auxiliary priority witness, the child is unavailable, or the existing
parent wait-kernel branch is not applicable. Binding must not dereference that
optional value as an object. Only an explicit applied native priority relation
may replace the local child mechanism. Missing worker result or blocker-state
observation likewise remains optional. Original root/hypothesis order, known local
child cause, contribution and impact remain unchanged; no default priority policy
or causal witness is fabricated. The common public analyze_dependencies path is
tested with a real Sleep query and saved sleep_dependency projection without an
auxiliary witness, plus unavailable child. Frozen baselines are not regenerated.

### Native ABI JSON result copy bounds (2026-10-21)

ABI 1 retains its data/size_t/owner descriptor. Before copying returned JSON,
the Python binding requires non-null data and owner and 1 <= size <=
min(PY_SSIZE_T_MAX, signed C int maximum). The conservative C-int bound protects
ctypes string_at implementations whose length argument is narrower than size_t
even in a 64-bit Python process. Invalid ownership, zero and oversized results
are explicitly rejected before any pointer read; no chunked-copy bypass is used.
After the synchronous call exits, the native owner is released exactly once on
copy, decode, cancellation and error paths. Allocation failure remains MemoryError.
This boundary check does not reduce an oversized tree or prove memory corruption.
Producer-side JSON encoding and result-growth controls remain separate from pointer
validation. No analysis rule, result schema, selection, budget or cache identity
is changed here.

### Native ABI-1 result encoding bound (2026-10-21)

Execute, tools/fragment plans, ordinary reduce and observed reduce publish through
one native boundary. Its JSON result byte count is at most INT_MAX (2,147,483,647),
even though the ABI retains size_t. This is a cross-language transport bound, not
proof that a larger native tree is corrupt. It does not bound the already-built
Value tree, string allocator capacity, or total process memory.

Value::json and bounded_result_json use the same canonical codec and preserve
existing bytes, key order, float formatting, UTF-8 and escaping. The bounded sink
checks additional bytes against remaining capacity before every append, avoiding
size addition overflow, a whole counting pass, and a completed multi-GiB output
string before rejection. Cancellation is checked before encoding, at value/chunk
boundaries and every 4096 string scan bytes; it remains status 5. No fact module
imports business ControlView or accepts a new runtime cap configuration.

No partial result owner is released to a caller. Output over the transport limit
returns status 2 and a small native_result_too_large error with limit_bytes; memory
allocation failure retains status 4. A stopped flag wins over size rejection.
Errors are encoded without the stopped flag so the existing small cancellation
packet can still be released normally. Observed reduce enters output_encoding
before publication and enters native_completed only after successful publication.
The C ABI stays ABI 1 and always fixes the cap to INT_MAX. A C++-only cap parameter
on that same boundary exists for small, safe behavior tests; it is neither a new
exported C API nor a request/environment setting. There is no native output-file
transport in this change. File receipt input is not an output transport substitute.

### Running texture upload classification (2026-10-21)

The existing sparse Running C ABI preserves family codes 1 media, 2 graphics API,
3 graphics buffer, 4 image decoding, 5 audio, and 6 generic marker. It appends code
7 for known texture-upload API/marker names: glTexImage2D, glTexSubImage2D,
texImage, texSubImage, Texture upload, texture_upload and HardwareBitmapUploader.
Matching remains case-insensitive with existing identifier boundaries. Code 7
can only match before the first parenthesized/bracketed/braced argument segment;
another API's parameter containing texture_upload is not an upload witness.
Generic GL draw/Vulkan calls keep family 2. Family 6 remains a non-causal marker
and is explicitly excluded when aggregating known measured Running work.

Native aggregation uses eight indexed totals, skips slot 6, and appends 7 after
the previous 1..5 order. Existing ties, admission threshold, exclusivity, signed
paired deltas, input validation and unknown Running allocation are unchanged.
The output buffer and C ABI signatures do not change. Native and Python projection
maps both expose texture_upload / 纹理上传耗时; sparse clue remains a candidate,
with causal_claim=false and no inferred impact. A supported aggregate accounts
only for observed exclusive CPU Running (or its measured paired delta), not GPU
execution, DMA transfer, submission completion or unrecorded work. Original Trace
function names/IDs/bounds and primary function-load ordering remain intact.

Tests cover sparse and aggregate real C ABI, complete-unit native projection,
generic family 6 exclusion, old draw/Vulkan classifications, embedded parameter
negatives and signed paired input. Intentional business-label correction:
Texture upload(98) was graphics_api; it is now texture_upload. Frozen analysis
goldens are not regenerated, and no cache version or query scope is changed.

### Conclusion title numeric-data presentation (2026-10-21)

The common native conclusion display projection removes digits and adjacent
numeric parameter separators from final user-facing titles. Declared volatile
marker metadata is removed first. Raw function/thread names, original hypotheses,
mechanism and object signatures, admission, ordering, frame counts and measured
durations remain intact in saved details. Root-category titles use the same
presentation helper; numeric text removal does not merge distinct API identities.
This is an intentional title-format change, not a Trace or root-decision rewrite.
Official native grouping checks cover dynamic IDs, numeric worker names, raw
evidence preservation and repeated projection; frozen goldens are not regenerated.


#### Display-number cleanup completion

The final native title producer strips complete numeric parameter segments with
an iterative balanced-delimiter scan, then consumes numeric/exponent/unit tokens
once from each recognized number start. Known metadata key/value fragments are
removed only from display text. No new whole-number regex search/backtracking is
introduced; the final adjacent numeric/punctuation run is appended or skipped
once, including a no-digit 10k delimiter run. Existing raw-function metadata
normalization is unchanged. Non-numeric meaningful parentheses are retained.
Counts/durations/Hz and their empty parameter shells never become native title
text; original summary/reason/name/count/impact/signature/group identity stay raw.

The final native window conclusion also receives the existing
native-root-cause-display/1 envelope, including native_content_submission summary.
Python's common hypothesis-title projection honors a valid matching saved display
**after** impact_admission rejection and before source-specific window/codrax
summary fallback. Without native saved metadata, old source-specific behavior
remains explicitly compatible. Python does not generate or clean business titles.
The saved supported non-causal `native_content_submission/window_presentation`
packet also retains its native summary when older packets lack a display envelope;
its producer source must not cause the already selected window observation to be
relabeled unknown. Impact-admission downgrades still take precedence.
This is a display correction, not a changed root, status, ordering or grouping.
The old formal grouping cause/features remain audit identities; new native cause
category titles and ordinary/window hypothesis displays share the cleanup entry.

Official native tests cover raw preservation, numeric units/parameters, blocked
worker name, ordinary/window summary, no-digit idempotence and 10k numeric and
bracket runs, with elapsed time recorded. The unified native build executes these
checks; Python behavior tests verify metadata priority and admission safety.

### Fence 完整主帧目录的绘制空白观察（2026-10-21）

`frame_decision.application_drawing_observation` 为 C++ planner 的窄观察收据，schema 为
`window-application-drawing/1`。仅在所选 source 与 main 进程身份明确、functions 事实族
`status=available/available_empty` 且 `complete=true`、事实覆盖完整原始半开窗口、全 source 帧目录
扫描完成、对应线程不存在未闭合／无效／缺帧号的帧候选时，才声明 `complete=true`。
全 source `frame_refs` 由 `collect_frames` 按 `(start,tid,end,source_call)` 稳定排序；
planner 复用原有遍历，在同 main 原始帧区间的半开并集上求最大空白，只保存计数、最大空白
边界和原有 `threshold_ns`。不复制帧树、不新增 Trace 查询、不以 Fence 关联后的 candidate_frames
或 cap80 的预览切片推导缺失；预览截断不改变全目录事实。窗口内无任何有效帧、身份不明、
事实族缺失／unknown／partial、覆盖不足等均保存 insufficient，不输出无帧证明。
当前对同线程窗外未闭合帧也保守拒绝 absence 观察，不能称该窗口已完整。

现有 `应用未送显`、`前序帧未送显`、`应用未绘制` 与明确 long-frame 根因优先。
仅 short_frames 且原生没有上述整窗主结论时，已证明最大空白严格大于原阈值，保存
`source=window_observation, mechanism=window_presentation, status=supported, reason_code=drawing_gap_observed`
与标题 `应用长时间未绘制`。它只描述 UI 绘制帧观察，不是逐 Buffer 呈现或磁盘／锁机制结论；
`causal_claim=false,presentation_claim=false,visual_jank_disposition=unresolved`。
原 `kind=short_frames`、逐帧第一根因与提交分类仍原样保存；Python 仅投影已保存整窗优先级。
用户说明只给简短业务事实，技术门禁保留结构字段和契约，不堆到卡片中。

`frame_decision.frame_platform` 保存 planner 已解析的实际平台；来源可为窗口行、
source 或任务配置。原生窗口结论直接消费该值，不能只检查 Excel 行是否重复填写平台。
明确 guest／AOSP 的选择仅匹配其 doFrame 帧；只有 OH 帧时保持空候选并显示
`未找到应用帧`，不把 OH 帧当作所选应用帧。已有可靠独立送显事实仍优先保存。

### Saved Trace cause-number correspondence (2026-10-21)

The original bounded calls/states remain the only timeline. The raw-window report
route projects final analysis_results rank/title into evidence_causes and retains
every evidence_events reference, including different ranks and ranges on one call.
Source/thread/refkind plus the saved call ID define marker identity; an ambiguous
legacy bare ID must not select multiple identity domains. Neither names nor time
proximity identify a new event. Explicit saved cause intervals may restrict an
already ID-bound call; an absent call remains an unlocated legend entry,
never another function slice. As of 2026-10-25, unlocated evidence_causes entries
omit ranges and the renderer ignores legacy unlocated ranges; no dashed thread
box or range badge is generated. Explicit range_only observations retain their
solid scope boxes. No analysis conclusion, root order or count changes.

Existing supported root-to-recorded-wake projection is shared to resolve per-rank
evidence_relation_marks against original same-source/kind/thread/ID or source-line
proofs. A selected union edge alone does not grant it to every root. No new query,
relationship, causal decision or budget is introduced. Missing rank proof retains
the selected original relation without an invented root number. Numeric badges
and matching legend colors refer to original rectangles or proved edges, including
multiple roots on the same event. Scope/title metadata is display only. Input
immutability, composition origins, clip bounds and ordinary/startup views remain.


Per-detail trace_event_refs / trace_relation_refs preserve only the original
source/thread/refkind/event ID or exact recorded edge identity across the existing
conclusion merger and final rank ordering; no finding, graph or query is copied
into these fields. The existing detail merger unions references, without changing
its native grouping plan. Saved producer call/graph budgets bound references;
public final conclusions retain the existing five-row limit. References do not
become new evidence or relax missing identity. A saved window_observation /
window_presentation start_ns/end_ns may be numbered as an observation-range
overlay on the existing application track. It is never a fabricated function or
presentation/causal claim. Other absent-call evidence stays explicitly unlocated.


### 2026-10-21 版本准备输入显式留存

版本数据集正常完成、取消或失败均不隐含删除已下载 Trace、操作/inode 辅助文件、manifest 或可用资产。`VersionSourceLifecycle.release` 仅完成已有 case working-set 释放与进度；任务终态由既有逐数据集 job 准入解除占用，不增加全局租约。用户可后续选择 B 或重新选择 A，`acquire_item` 仍校验已保存大小及 SHA 后复用，不重复下载。留存字节继续计入真实磁盘配额，容量不足明确失败，不隐式淘汰其他用例输入。

`version_cleanup_policy=explicit_release` 替代 `after_completed_analysis`；旧 awaiting_job、取消审计、旧策略不再授权自动 unlink。scheduler 仅为明确 `version_abandoned=true` 的 release-version 请求安排有界清理；显式 delete-dataset 路径、路径保护、活动 job/进程复核及文件门禁不变。旧自动整数据集清理已部分执行的 cleaning/failed 保持不可用，停止自动重试，不将剩余未验证文件恢复可用；用户可显式释放再准备，已删除字节不能由升级恢复。

旧逐 case `version_release_pending` 在下一获取时按同一 dataset 文件门禁恢复：文件存在须在 SQL writer 外通过既有稳定文件指纹/SHA 校验，再短 CAS 检查 request/manifest/asset、当前 attempt/cancel 后清待删标记并恢复 availability；文件已被旧进程删除则只收尾该失效引用，按既有观察 hash 下载重建，不继续 unlink。损坏、改源、取消、过期 attempt 均明确拒绝且不误删或标为可用。普通 case 完成不取得 SQLite 连接；JSON、哈希、传输和文件删除不在 SQL 写锁内。此为输入生命周期业务修正，不改变分析结论、范围、首因统计、native/cache/ABI。

Cleanup candidate selection first filters for the version_abandoned key in SQL, then decodes each selected request once. Key presence is not deletion authority: exact boolean true, actual version_groups and non-released status remain required. Stable ordering and the existing eight-dataset batch bound are preserved; ordinary retained inventories do not undergo Python JSON decoding on each cleanup tick.


### Fence planned-decision ownership and compact scope identities (2026-10-21)

Fence scope planning freezes the decision exactly at the former per-scope
`observation.frame_decision = decision` assignment point. One native-owned
`shared_ptr<const FrozenPlannedDecision>` stores the full Value and cached
content reference per planned window. Native scope clones share that immutable
owner; three existing policy readers borrow its full Value through
`planned_frame_decision`. Replanning creates a new owner. Subsequent public
window coverage enrichment is outside this planned-snapshot identity domain.

Only Fence identity observations omit `frame_decision`; they retain every other
observation member and add the opaque string
`frame_decision_ref = fence-planned-decision/1/sha256:<64 lowercase hex digits>`.
The digest covers the existing native canonical `Value::json()` representation
of the exact frozen snapshot. It is computed once per planned window, not once
per exported identity. Canonical `window_calculations[].frame_decision` stays
complete and follows its existing later enrichment. No facts, scopes, frame
selection, first-cause ordering, statistics, query budgets or transport cap change.

Every identity constructor, promotion/continuation guard and exact comparison
uses the same canonical helper. A legacy full identity is equivalent to its
compact peer only in a known Fence context (native owner, explicit Fence
purpose/kind, or a validated compact peer). A legal window row need not repeat
its task kind. Full plus ref must agree; changed decisions, source/row identity,
foreign references, malformed refs and non-object identity wrappers reject
safely. Ordinary/startup identities with no Fence context remain unchanged.
No JSON input can manufacture a trusted native shared owner.

The internal window saved-scope binding digest is versioned as
`fence-window-scope-ref/2`; category admission refs and their consumers use this
same canonical identity. This intentional internal ref change is distinct from
formal business group/category IDs, window IDs and source/observation IDs,
which must remain unchanged. A unique complete saved-scope join is still
required; no title/time-based or foreign-ref fallback is introduced.

Normal new execute -> new reduce uses compact identities throughout. Existing
implementation/source identity checks still invalidate/recompute old-kernel
file references; no cross-kernel resume bypass is added. Old full saved-report
identities remain readable and normalize for authorization. The low-level
embedded legacy-receipt fixture path may retain full identity views in its
output: this slice does not promise full compression of that compatibility
path or in-place recovery of an old failed large job. The INT_MAX transport
protection remains authoritative for every path.


## 2026-10-21 下载来源的 Trace 查看链接

部署字段 `trace_open_url_prefix` 为可选 HTTP(S) URL 前缀，默认空字符串。报告发布层
按原字符串拼接 `prefix + original_locator_or_download_url`，不追加分隔符、不对整个下载 URL 再编码。
下载地址仍由既有接入校验；版本路径链接共用实际下载的 URL 构造函数。
workbench.trace_links 在提交时保存按输入路径／file URI 对应的下载地址小映射，
覆盖直链、ZIP 成员与按版本 source plan；Excel 已保存的 HTTP(S) trace_url 走同一投影。
映射在版本文件释放后仍可用于报告查看，不依赖文件名猜测或重读 Trace。
共享目录可在每条 `shared_directories` 配置中指定独立的 `trace_open_url_prefix`。
任务提交时按输入路径／file URI 保存共享根 ID 和查看器路径。路径以准备时选择的目录末级名称开头，
保留其下各层和 Trace 文件名。选整个共享根时保留该根目录名，直选文件时使用文件名。
发布时选择该共享根的前缀，使用 `/` 分隔路径，对路径做百分号编码并保留斜杠，再与前缀拼接。
旧在线报告从数据集冻结的准备清单读取每份 Trace 的 `selection_root`。
前缀可包含查看器要求的参数名及共享根定位信息。未配置的共享根不使用顶层前缀。
目标和基线按各自的 Trace 来源选择前缀。Fence 工作簿显式提供的 HTTP(S) 查看链接优先。
在线报告与新发布的下载 HTML 共用链接投影。已发布的下载 HTML 读取封存文件。
职责位于 Python 接入与发布层，分析输入、内核和结果契约沿用原实现。


### Fence 原始帧时间优先恢复（2026-10-21）

ScopePlanner 的应用帧发现恢复历史 `39e508e` 的窗口局部职责，C++ 实现，不恢复 Python 计算路径。
在已选来源／平台下，用 `frame.start < window.end` 且
`frame.end > max(0, window.start - 3 * period)` 收集原始完整帧；先按时间顺序进行旧 256 候选预算：
优先窗口重叠帧，必须保留最长完整重叠帧，余位由最新已完成窗前帧填充。候选准入先于自动应用选择，
管线关联不得补进此集合之外的应用帧。预算耗尽时不恢复旧 Python `prior[-0:]` 误取全部 prior 的切片缺陷。

自动应用选择只使用候选帧线程：原始分组不足两个直接保留；多个分组才排除旧系统／Binder／桌面身份，
排除后唯一组直接选择。多个合格组时，真实函数 focus marker 的最新相交记录唯一且未失焦者优先；
否则按每线程帧与本窗口交集的并集计算 Running，沿旧查询向外 floor／ceil 到微秒、至少 1us，
使用 `(focused, Running, distinct clipped intervals)` 排名。Running 全零或最高排名并列时保持未解决／空准入，
不按全 Trace 负载或线程编号强选，不凭空补没有帧的主线程。source 缓存仅保存紧凑帧区间索引和真实 focus
函数引用，窗口排名不缓存；索引构造和遍历保取消检查。

明确配置的 application_name 或显式 TID 仍优先。2026-10-22 业务调整：指定应用无可分析帧时，
使用未指定应用时相同的有界时间候选及自动排名，回执记录 default_analysis；不得直接结束为未找到。
显式 TID 仍是硬范围约束，不受应用偏好回退影响。输入行的人类 application_name 标签不擅自升级为进程身份过滤。

时间候选与实际管线应用帧按同来源、线程及精确起止去重；真实关联仅补充对应帧，不能删掉另一条时间候选。
主代表、长短帧及帧起点间隔沿用既有 `perfsage_select_application_window`，撤回后加的 pipeline absolute／
relative 成本晋级；真实 stage 成本仅作为对应帧证据。存在 previous frame 索引时，analysis_interval 保留
previous.end 到 current.end 的语义，原始 frame interval 与 Trace 调用范围不伪造。

已选精确 Fence boundary、markers、endpoint_facts 保持原值。有界路径无关联时不调用旧逆向边界选择器重选。
代表帧仅按时间定位时保存 `matching_method=time_window`、`time_fallback_used=true`、
`association_status=unresolved`；不能借用其他短帧的 `fence_frame_pipeline`／`buffer_association` 标签。
无代表的短帧集合只有每帧各自具备真实对应关联时才使用集合关联标记。所有真实路径仍保存在
frame_match_paths／content_paths，不合成 stage、唤醒关系或物理送显断言。

这是找帧／选应用职责的有意旧行为恢复，不更改普通帧、启动、平台定义、阈值、根因规则、逐帧原始首因、
分析预算或缓存版本。`candidate_frames_truncated` 显式记录旧候选预算截断；展示 80 事件上限独立。
完整原生构建与真实 ABI 验证另记，单 TU 语法通过不代表已运行验收；冻结分析 golden 不重生。


### Fence RenderThread 提交分类与长帧优先（2026-10-21）

`perfsage_window_submissions` 的“应用未送显”是既有 UI 提交进度标签，仍不证明逐 Buffer 的硬件呈现。
仅已准入候选／原窗口查询域内没有任何 RenderThread 提交、所有相关逐帧状态已知，且既有同进程、
范围覆盖和帧号关联门禁通过时，才允许 `application_not_submitted`。不以末帧状态代表全部候选，
也不要求全 Trace 的历史 marker_available 为 false。窗内 owned marker 未归属候选时，不能反推全无提交。

末帧有真实提交且任意前序帧已确认未提交时，为 `preceding_not_submitted`；submission_sequence
保留末帧之前所有明确未提交帧 ID（含非连续中段），不只第一条已提交之前的前缀。已有任一正向提交但
末帧未提交时保 `submitted`／局部状态，不输出全应用未送显。额外未关联 marker 阻止负向序列推断，
但已匹配的正向提交不能被抹成 unknown；此时保 submitted。draw_sequence 事实继续保留，不能盖掉
已确认的前序帧未送显主标签。保留原身份、range_captured、known frame-ID 和取消门禁，
不额外引入受无关解析质量影响的全局 functions-complete 降级门禁。

long_frame 不消费 short_frames 的提交／绘制进度标签。其主结论只取实际所选代表帧的 exact scope，
或有保存 pipeline_parent_frame 属于该代表帧的真实 stage；不能把任意短帧 supported 结论搬给长帧。
所选帧已有 insufficient primary 时保留原字段、原因和名称；无相应 primary 才保存长帧原因待确认。
最终 window.conclusion 与最终选定 native_window_conclusion 同步。独立子线程提交只保留为正向事实，
不能把 no_frame 或未知长帧改写为应用未送显；已有明确长帧原因／短帧提交进度不被 child 覆盖。

短帧窗口在原 drawing-gap 准入之后，若无已支持首因且尚无窗口主结论，保存内核已有的 submission
结论和分类（unknown 为 insufficient；正提交事实可 supported），并保持 causal_claim=false、
presentation_claim=false。该显式未知同样具有权威性，报告不得因候选 markers 为空再次推断 no-swap。
这是原生分类的有意修正；Python 不重算规则，原始逐帧首因、原调用／提交证据和统计身份不变。
本片源码语法验收与完整构建／真实 ABI 验证分开记录，不重生冻结 golden。

### 检查点发布与非关键日志隔离（2026-10-21）

`window_tasks` 的工具检查点发布仍持有既有 `PublicationGate`，并从只读 SQLite
窄查询核对 owner、cancel_requested、status 和 lease_until。发布检查点不再逐次更新共享
catalog 的租约；取消、接管和终态转换继续使用同一任务文件门禁。过期、取消或已被替换的
owner 不能发布。必要租约续期仍由 heartbeat 的短写事务负责，获取写锁后重新取时间并以
当前 owner、running、未取消、未过期为条件更新，不允许旧时间快照复活过期租约。
写锁暂不可用时，仅在已确认有效的租约剩余时间内重试；非锁错误或租约失效必须阻断发布，
不得当作续租成功。最终完成状态也必须重新核对租约，不能因等待写锁而越过过期边界。

2026-10-23：窗口／Trace 协议的 `TaskHeartbeat` 在领取租约前启动独立 Python
进程，领取后仅向其传递 catalog 路径、run/owner、租约时间和续租参数。续租不再
依赖分析解释器 GIL；子进程不接收 Trace、冻结 payload 或原生结果，不执行分析规则。
SQLite 的 live-owner CAS、120 秒租约、20 秒间隔、锁竞争重试和发布只读校验保持不变。
父进程退出／关闭控制管道使子进程停止；正常／异常结束显式回收子进程与管道，
子进程异常退出使任务失败。启动耗时不占租约。Windows 使用实际解释器并继承有效
Python 搜索路径，避免只终止 venv 启动器而留下续租进程。该进程属于现有 worker
后代资源计量，不获得额外计算槽位，不放宽预算。真正过期的租约不能恢复续期或发布。

首次分析前，子进程立即执行一次 live-owner 续租事务，并在提交成功后回传 run_id
确认；仅解释器 ready 不代表可续租。父进程等待至多 10 秒且不超过原租约剩余时间，
确认失败不得进入分析；取消／接管则回传 inactive，继续由原任务状态约束处理。
子进程源码根目录优先于继承的搜索路径，避免同一 venv 的旧安装包遮蔽当前源码。
失败原因附带 phase、renewals、contention_retries、elapsed_s、since_renewal_s、
wake_lag_s、database_wait_s、clock_shift_s、remaining_s，区分启动、写锁、调度和
时钟偏移。诊断不放宽租约、重试或发布条件，不等同已确认现场过期根因。

心跳进程在整个租约期间复用一个专用 SQLite 连接，每轮仍为独立短事务；不重复执行
Catalog 初始化或逐轮关闭连接。仅此连接关闭 wal_autocheckpoint，其他 Catalog 写入
的检查点策略及 SQLite 同步持久化级别不变；进程终止时关闭连接。BEGIN 使用至多
100 ms 的单次 busy 等待并沿用有效租约内重试，不延长租约。SELECT 返回后重新取时间，
UPDATE／COMMIT 完成后立即核对新到期时间；已过期的提交不得确认或计入成功续租。
错误补充 last_database_wait_s、last_update_s、last_commit_s、last_transaction_s、
last_lease_remaining_s，保留上轮数据库操作耗时，避免下一轮 before_database 覆盖证据。

2026-10-23 提交同步修正：仅心跳专用连接使用 SQLite `WAL + synchronous=NORMAL`，
启动时验证 journal_mode 已是 WAL，否则明确失败，不修改模式或静默降级。该连接只更新
有效 owner 的 lease_until；不承接领取、取消、终态、分析结果或检查点事务。其他连接
保留原同步级别。NORMAL 减少逐笔提交的 WAL 同步等待，但不保证存储写入的硬实时上限。
断电／系统崩溃后近期续租可能回退到更早的截止时间，不能借此恢复过期 owner；接管和
发布仍核对原权威 CAS 与门禁。此为租约续期的持久化策略变化，不变更分析输出和缓存。
依据：[SQLite synchronous](https://www.sqlite.org/pragma.html#pragma_synchronous)。

`run_store.append_event` 仅是非权威的 `events.jsonl` 进度日志。成功返回 true；日志文件
写入或日志 payload 编码失败时返回 false，并尽力输出有界警告，不改变分析成功与否。
检查点、分析结果、取消请求、任务状态及 `Catalog.stage` 的可靠事务不使用该降级规则。
日志失败不能把已经完成的 unit 反写为失败；关键状态写失败也不能伪装成任务成功。

### Fence 窗口长短帧分流（2026-10-21）

本节覆盖历史“短帧高负载仅留详情”的行为：保存的 `frame_decision.kind=short_frames`
只使用现有窗口绘制／提交分类，不执行每个短候选或其流水线阶段的单帧长帧根因规则。
保留调度测量、函数和原始预览，测量 finding 的 primary_conclusion 为空对象，hypotheses／
validation_hypotheses 为空，analysis_depth 为 window；不将未执行规则伪装成已排除机制。
报告按该保存分支投影，不把旧包中的单短帧局部根因追加为窗口结论。

`long_frame` 仍使用选中长帧及准入关联阶段的共同根因规则，不输出多短帧的绘制／提交
结论。候选列表与预览上下文不因结论分流删除。普通帧和启动规则、source 身份、范围、
预算、取消恢复与缓存版本保持；复用既有窄测量／预览路径，无新增 ABI 或类关系。

### 完成结果的共享字段存储与来源级事实保留（2026-10-21）

单元业务 ABI 仍返回完整 analysis／receipt／continuation。Python 持久化可使用顶层
checkpoint_codec={schema:native-checkpoint-shared-fields/1,receipt_payload_from_analysis:[keys]}，
只把 receipt.payload 中与 analysis 同名、同类型、内容完全一致且至少 512 UTF-8 字节的
对象／数组省去一份。数值类型及浮点符号零不混同，非重复字段、未知业务扩展及恢复状态
原样保留。摘要／长度覆盖实际存储字节，不将旧文件哈希当作新文件哈希。

Python _load_outcome 和 C++ read_verified_receipt 在校验实际文件 SHA／长度之后，
还原独立的完整 payload 字段，再交付原有恢复／归约／取证消费者；不修改业务结果的
字段、顺序语义或预算。旧无编码文件原样读取；未知版本、额外编码字段、重复／缺失／
非字符串字段引用、与已有 payload 冲突或引用非容器均拒绝，无默认静默回退。
编码只用于磁盘，首次回调、重放回调和内核调用均使用完整对象。旧程序不支持新编码，
部署必须同时更新 Python 与原生库；不就地改写已有结果及其历史 SHA 引用。

完成清理只在既有发布及任务终态证明成立、无 native-continuation-pending.json 时进行。
native-execution.lock 非阻塞取得，忙时跳过并由原有清理重试；不得在已持有工作台
publication gate 时等待反向取得 native gate。默认 gate 调用仍为原有 120 秒等待。
有效 order／manifest 覆盖且无续查资格的来源目录可回收；有资格单元的所有来源（含基线）、
未知／未覆盖目录、外部保护资产及旧／无效清单均保守保留。路径与链接拒绝、累计回收
审计及失败重试保持。完整单元检查点、最终结果、报告证据、原始来源及共享数据集不删除。

### Fence 总览首条计数与缩略图简化（2026-10-21）

Fence 总览只消费每个分析区间最终展示的第一条结论，不区分长帧、短帧或未明确结论；
每个展示区间计一次，按展示结论聚合，合计等于本报告的分析区间总数。同一展示结论
不因旧保存包中的机制／scope 标签不同而拆项。复用保存的首条与既有原生计数函数，
不再次选择或计算根因、不改变结论排序，普通帧／启动的机制统计保持原契约。

Fence 缩略图保留黄色透明分析区间与原始函数／状态，已定位根因使用实线标记；
不再生成里程碑、边界、定位、未定位范围等虚线装饰，真实关系采用实线。普通帧与
启动的现有样式不变。职责为报告／浏览器展示投影，不新增原生查询、字段或类关系。
### 2026-10-22 Fence 单阶段长帧准入

本节覆盖此前仅按主线程 callback 分流的约定。ScopePlanner 保留已有 doFrame 长帧
代表优先级；未命中时，任一已接纳应用帧的精确关联 DrawFrame 或 CompThread
实际阶段单独严格超过现有刷新率阈值，即将其所属应用帧选为 long_frame。
阶段须与半开窗口相交且完整结束不晚于窗口结束；不以多个短阶段之和、跨线程
区间并集或相对离群值制造长帧。候选来源、关联身份、上限与原始帧边界保持。

保存 basis=pipeline_stage_duration，pipeline_selection.trigger_duration_ns 为触发阶段
自身时长；duration_ns 仍是既有 stage_wall_interval_union，不能混作触发时长。
所选应用帧及其准入阶段进入共用根因调查，未命中仍走原多短帧绘制／提交规则。
不新增 ABI 函数或 Python 判定，不改变普通帧／启动、预算、取消恢复、缓存版本。
这是用户明确要求的业务口径变化，冻结输出不重新生成。

# 2026-10-22 操作用例分布的已保存统计投影

操作页按已选应用、用例展示既有 `operation_execution_comparisons` 的目标／基线丢帧数量与待确认帧，按目标已确认数量降序；不按有界时序图抽样行重新计算。使用保存执行的 source、应用、用例、操作序号和名称核对归属，来源不明、混合应用及重复汇总不猜测拆分或相加。沿用目标存在故障才展示操作的准入；字符串规范十进制序号与整数同组，带前导零序号保持独立。

总结只描述已有数量的增加、减少、持平和目标集中范围。任一侧未测量或状态不全，不判断完整增减；两侧执行次数不同不据原始总量认定性能变化；单侧不展示基线列。应用／用例筛选同步表格、总结及目录。没有新内核字段、事实计算或根因规则，UML 类型与 ABI 不变。

## 2026-10-21 分阶段进程内存观测

新增诊断日志，不新增分析结果字段、不修改 Trace/线程/调用/调度底层结构或 ABI、缓存身份、预算和根因规则；UML 的业务接口与类图结构不变。原生 execute 在加载完成、帧/范围规划、查询会话创建、初次查询统计、对比计算、根因调查、总体轮次完成、结果组装及局部对象退出处采样。原生 reduce 记录请求解码、汇总完成、结果序列化及请求/局部对象退出；结果传输缓冲释放单独采样。Python 编排记录请求编码、原生返回、传输缓冲释放、JSON 解码、检查点保存、单元局部对象退出与源释放。

日志标签为 [native_memory] 或 memory_stage，包含 PID、操作、阶段、耗时、RSS 字节数及相邻采样增量。原生 observation 编号区分同进程调用，execute 带 unit 身份。Python 提供 USS（读取失败为 None）；Windows 原生额外记录 private_committed_bytes，Linux 原生额外记录 anonymous_resident_bytes，不支持/不可读的原生指标为 -1。这些指标口径不同，不能互换或跨平台直接相减。

所有采样均为整个进程的边界快照，不是对象归属大小或连续峰值；同进程并发会互相影响，不累加各 unit 的阶段增量。查询索引有惰性创建，后续查询/根因阶段仍可能分配索引。分析结束时返回的结果仍需保留，检查点阶段另有序列化成本。对象析构后 RSS 未立即下降可能是分配器保留，不能仅凭此判断泄漏；应看多批相同任务释放后基线是否持续上升。观测不强制 GC、不清缓存、不序列化原始 Trace、不遍历全部对象，失败不改变业务分析结果。


### 2026-10-22 操作资源多帧中位数展示

Python 只按应用/用例/操作归属装配已保存 native-resource-measurements/1；目标和已匹配基线分别按 source_id + observation_id 去重。新增窄 C ABI perfsage_resource_sample_medians(double rows[n][3], n, groups, double output[groups][5])，每行 group/side/value；C++ 输出 target_median, baseline_median, target_minus_baseline, target_count, baseline_count。偶数样本取中间两数均值，空侧为 NaN；非法分组/side/非有限数拒绝，状态0成功/2输入无效/4分配失败。同步借用，不保留指针。统计仅消费有效已保存样本，不查询 Trace，不改变根因/预算/缓存；差值为两个中位数之差，不是逐帧差值中位数。Python 无统计回退；旧原生库缺接口显式显示不可用。资源表显示每项实际样本数，缺失对象不补0、频率单位不一致不合并；频率为帧内中位数的跨帧中位数，不是全操作频率中位数。


### 2026-10-22 操作证据窄投影

operation_report.previews 可接收可选 work_measurements，调用方传既有比较测量DTO，缺省仅投影保存 comparison_contract，不读取 Trace/资产。函数排他Running按应用/用例/规范步骤/操作名隔离；原生资源中位数接口共用于函数、状态、已保存IO影响、锁等待与显式持锁时长。输入是单侧source/observation范围内保存的数值；重复冲突排除，缺失不补0。特殊帧只消费明确 scope.frame_type/frame_types 的 first_frame/click_frame/scroll_frame/background_frame 及 startup_type=cold/warm/hot；可重叠并按分类独立去重，不按操作名推断，不改变检测结果。


### 2026-10-22 正式保存结果与前端报告数据接线

`external_report.project_report` 在已验证结果和显示快照基础上，读取比较合同内明确声明的单元资产引用。资产必须通过 SHA-256、schema 与 unit_identity 校验；流式只保留 `/analysis/comparison_contract/comparison_measurements`。报告层最多加载64个资产、总计256 MiB文件字节；达到上限/缺失/损坏只标记该报告输入不可用，不修改分析预算、取消、缓存或取证范围。测量流由上下文拥有的 JsonRows 承载，不复制完整 Trace；正常帧没有 observation_id 时仅按 source/thread/start/end 精确绑定原生操作清单与唯一应用身份。`observed` 且 unknown_ns=0 的排他 Running 可使用；已支持原生假设中显式保存的 exclusive_running_ns 同样可投影，不能由 inclusive/wall推算。两种来源按物理帧去重，冲突排除。

新增 `perfsage_saved_operation_statistics(int64 rows[n][10], n, groups, double output[groups][16])` 窄接口：输入 group/side/保存的physical_execution_identity编号/来源区间编号/总帧/正常/异常/未知/操作起止；C++ 负责区间去重、物理执行去重、整数计数、中位操作时长、已测帧丢帧率与双侧差值。缺失时长用起止同时-1，空侧比率/中位数为NaN。输出前10格为执行/总帧/正常/异常/未知的目标基线交错值，后6格为目标中位数、基线中位数、时长差、目标率、基线率、率差。输入计数一致性与精确double整数边界拒绝；无Python统计回退。此为单独报告投影：不覆盖保存的operation_execution_comparisons或其统计基线。

在线报告在脱敏前保留 IO 文件的不可逆身份，用于区分不同路径的同名文件；显示仍走既有脱敏，不以脱敏后的basename合并对象。特殊帧仅透传已保存明确标签或精确同帧的既有原生体验分类枚举，不在报告内扫描Trace/猜测操作名。原生未提供的后台/滑动标签维持未知。正式发布和Workbench在线投影共用相同接线，优化方案输出继续暂停。

### 2026-10-22 操作时序事件标记

`operation_frame_observations.events` 为原生保存的展示事实：source_id、side、operation_id、scope、thread_name、event_type、event_start_time_us（Trace 微秒）及可选 semantic_identity。C++ `project_operation_timeline_events` 与帧匹配复用同一个 observed_events 识别器，保留既有点击/滑动/手势、Activity Start/Resume/Pause/Stop、应用绑定与明确输入的导航/窗口焦点语义；不新增名称猜测规则。按已接纳来源、应用及操作半开区间保存，事件每操作最多256条，溢出独立保存 omitted。归约仅合并属于本单元的事件，按完整身份去重。Python只做来源/业务身份校验、既有时钟原点投影及SVG绘制，不查询Trace或分类原始调用。标记不参与重新选择帧对应、根因、异常窗口或影响统计；历史无events字段保持缺失，不补零或暗示事件未发生。

### 2026-10-22 目标丢帧操作保留范围

操作对比仅保留具有已确认目标丢帧的“应用、用例、执行ID、操作”组。C++归约在各分片及同源重复帧冲突合并后，按既有 detection_state>0 确认目标组，在操作帧计数、执行汇总、耗时中位数之前排除其余组；保留命中组的正常目标帧、其他同执行Trace片段和对应基线。来源唯一应用可补齐操作展示范围；应用不明确时只保留本源事实，不借用其他源的基线。最终 operation_frame_inventory、operation_frame_observations 的 rows/coverage/events 和 operation_execution_comparisons 使用同一保留范围，retention=target_fault_operations；operation_count/帧统计明确采用保留子集。完整 frame_inventory、来源统计、普通帧/启动/Fence根因和首因顺序不改变。

跨分片是否有目标丢帧只能在全局归约确认，因此单元回执中的最小操作清单在此之前保留，以免提前丢弃其他分片的基线；不为零目标丢帧操作增加根因查询。已保存历史结果不覆写。历史报告接线新增 perfsage_operation_target_fault_mask(int64 rows[n][10], n, groups, uint8 mask[groups])，复用既有十列保存清单，C++只按目标side=0且anomaly_frames>0准入，Python按已返回掩码压紧组号，再调用既有统计ABI；未准入组不计算操作中位数。无默认Python判定回退。

报告的用例分布、时序图与操作级资源/函数/特殊帧投影共用所选目标丢帧操作范围，不生成零目标丢帧操作分布行；缺数据、未知状态或只有基线丢帧不准入。新口径是用户明确要求的业务变化，不重生成冻结输出或删除原始Trace。


### 正常帧按需求保留轻量数据（2026-10-22）

`target-operation-demand/1` 在 C++ 绑定帧身份后、构建查询端口前，复用操作半开区间关联，确定逐操作取证需求。已确认目标操作无丢帧时，对应基线仅保留检测计数与必要的紧凑身份，不进行根因查询、工作统计、匹配特征补充和详细时间线投影。目标正常帧只投影前端所需的身份、线程、时间、时长、检测状态与操作范围，不进行函数、调度或资源的逐帧详细测量及正常对照调查；外部明确选定的异常观察保留。

混合 batch 中，目标异常操作继续走共享根因规则及必要基线取证；目标缺失、未知检测状态、操作不可观测不能证明正常。完整 FrameDirectory 不裁剪或重排，丢帧计数保持检测事实，未请求详细测量以 count_only/unmeasured 表达，不伪造 observed 或零成本。纯计数来源延迟创建调度与 I/O 查询索引，实际查询时仍遵循原预算、取消和身份约定。Trace 解码及检测所需事实读取仍然存在。该需求是有意业务变化，不改变异常操作第一根因及其顺序。Python 仅增加运行指纹，不重新决定取证需求。


### 2026-10-22 总览同名问题展示合并

问题清单以完整问题名称与指标种类作为展示身份，关键证据及应用/用例/操作不再拆分同名条目；不同证据按原顺序去重并保留，范围名称汇集展示。仅存在一个条目时原样保留既有计数。需要合并时按保存的 metric_id（缺失时 observation_id）委托既有 C++ project_counts 按展示组去重并累计原始整数 count，再使用同指标分母投影占比；冲突计数报错，不静默择一。Python 只装配展示分组与成员映射，不增加内核规则。保留第一条 issue_id、原始标题、前三个代表帧；不修改分析 groups、逐帧结论、progressive 或根因目录。对外 issue_list 字段格式不变，evidence_summary 支持换行并继续转义。


### 2026-10-22 报告双版本根因与差异总结

新增只读 JSON 请求/结果 native-report-version-comparison/1，通过既有 ABI 1 execute 边界调用 grouping::project_version_categories；Python native_unit.report_versions 仅校验 schema、装配已保存 scope/身份/原因与预期丢帧数，不传 result、Trace 时间序列或重新查询 Trace。C++ 复用现有 root_categories 的原因准入、具体对象签名及标题，不在 Python 按名称重建根因规则。结果 rows 提供 id/title/mechanism、目标/基线完整数量与 observed 下界、delta、applications/operations 双侧分布；coverage 包含 expected/observed/explained/complete。计数按 side/source/observation 去重；多个原因可关联同帧，不相加为总体。只有某侧保存观测数量等于其预期数量且每个观测至少有已准入原因时，该侧完整计数可用，否则保留 null 和已定位下界；任一侧不完整时 delta=null，不认定新增、消失或改善。原始结论、顺序、分析 groups、已有分类目录和缓存语义均不修改。

实际报告 _render_projected 与演示模板共用该入口。根因页展示双侧数量/差值/变化以及按应用和操作的双侧分布，含基线独有类别；绑定仅按原生类别 ID，不按显示标题合并不同对象。根因总体表每页5项。窗口报告计数域保持独立，不将窗口按普通帧比较。应用摘要改用完整 category.application_distribution，位置仅用于例示，不以全局 Top 操作推导应用总数；应用操作对比复用已保存的原生目标丢帧操作统计。资源及函数总结直接格式化已有原生中位数/差值，不再次聚合或作因果认定，保留缺失/覆盖不完整状态。操作时序图先展示，各执行筛选和目标丢帧保留规则不变。

该只读结果还返回内部 target_categories，用原生精确 cause_ref 恢复旧保存结果的类别详情；Python 继续使用既有 resolve_cause 校验，不按标题拼接证据。完成绑定后从公开 ReportView 去掉内部目录，避免重复嵌入全部成员索引。coverage.unclassified_observed 明确未归入可比根因的已保存观测。仅含 Trace 内锁地址且另一侧无法对应的类别标为 unmatched_trace_local_object，缺少侧数量和 delta 保持 null，不输出新增/消失结论；跨侧即使 source_id/observation_id 相同也分别保留身份。


### 2026-10-22 基线丢帧独立完成根因分析

双版本根因/应用分布需要基线全体已检测丢帧的证据，不能以目标代表帧或是否配对作为基线根因的准入条件。此需求有意调整此前 target-operation-demand/1 的取证裁剪：基线检测异常帧及外部明确的基线 jank 范围不再降为 count_only，原始基线 jank scope 保留；原生 build_population_plans 将所有基线 jank 身份纳入既有 representative_fact_ids，由共用 investigate_scopes 执行完整规则。复用已测量 scope，不为准入重复查询或创建第二条业务 finding。正常基线仍按既有需求和配对预算处理；操作详情及操作统计仍只保留目标有丢帧的操作，根因/应用使用独立保留的全体基线 findings。

原有每帧解释查询预算、取消、数据缺失与检测范围约束继续生效；完整准入不保证原因已证实，证据不足仍为待确认。未被原始检测/范围/材料化预算保留的帧不能由报告阶段补出；历史结果须重新分析才能获得缺失根因。新增计算主要为此前仅计数或浅分析的基线丢帧查询和共享根因分析，不是所有正常基线帧。缓存身份继续包含实际原生 artifact_sha256，旧结果不覆写。

### 2026-10-22 跨分片操作基线展示完整性

操作函数表也接受已保存的 `result.functions` 中 `measurement_complete=true` 且帧
`unknown_ns=0` 的 `exclusive_running_ns`，与既有工作测量及已支持函数详情共用原生
中位数投影和物理帧去重，不要求函数本身成为首条根因。只读报告摘要保留这些紧凑字段，
不加载函数树或重新查询 Trace。锁对象优先读取内核既有 `wait_detail.caller`，兼容旧
`marker`；IO 对象复用应用/根因页的 `saved_io_objects`，覆盖阻塞线程状态、合并解释、
state_hypothesis 与 io_objects，不只读取顶层 io_detail。脱敏前保留这些分支的文件身份，
避免同名文件混合。没有已保存对象或测量时仍不补零。不增加 C ABI 或 UML 接口。
文件身份保护与 `saved_io_objects` 使用相同的根因深度语义；sleep、阻塞观测及
components 等结构容器不消耗根因层级，最深可读取 IO 仍保留脱敏前的独立身份。

count_only 约束详细取证，不代表操作时序图无帧。单元阶段保留已关联基线帧的既有身份、半开区间、检测状态与操作范围，避免当前分片目标正常、其他分片同操作目标丢帧时，最终只剩基线计数而丢失展示帧。C++ 全局归约继续统一执行 target_fault_operations 保留规则。轻量帧不为补充函数名访问函数行，不新增函数、调度或资源查询；无操作归属的基线仍沿用既有裁剪。display_sampling=all_assigned_and_detailed_unassigned 表明全部已归属操作帧与详细未归属帧；count_only_baseline_frames 仍表示未详细取证数量，不能当成展示省略数量。无 C ABI、字段形状、首因、检测口径或预算变化；旧结果已丢弃的展示帧需重新分析。


### 2026-10-22 操作帧统计与轻量基线展示修正

操作帧判定状态与详细取证状态分别投影。正常、丢帧、待确认是 detection_state 的互斥分类；总帧数等于三者之和。count_only 仅表示不进行逐帧详细取证，不能因此把已判定正常的帧标为待确认。100帧、2帧丢帧且没有未知判定时显示98正常、2丢帧、0待确认；若另有23帧判定未知，则显示75正常、2丢帧、23待确认。丢帧率分母继续使用正常加丢帧，不改变检测规则或已有根因。

C++ operation_frame_observations 的已关联帧同时保留目标与基线的轻量边界、身份和判定，不依赖 comparison_detail_required；深分析、查询账本与预算不随展示扩张。Python报告对旧保存结果仅从 operation_frame_inventory.operations[].frames 投影缺失帧，按来源、线程、帧号、调用及半开区间完整身份去重，保留已有展示行；不读取Trace、不运行检测或补做取证。操作汇总来源绑定使用完整操作清单，不以时序图保留的来源集合裁剪已有原生计数。整份报告包含其他操作/未关联帧，操作表仍使用既有目标丢帧操作范围，不能直接要求两者总数相同。schema、ABI、事实缓存及冻结输出不变。


报告绑定来源可用性时，明确失败或不可用的来源不以0帧/0丢帧计入执行汇总；partial 来源仍保留已保存的有效分类数量，并由已有未知帧字段表达判定缺口。


## 2026-10-22 已匹配帧的调度差异根因（有意业务变化）

普通 Trace 的可信 frame_match（baseline_normal / baseline_jank）在原始单帧调查后，
由 C++ append_frame_differences 对具体目标帧及 baseline_frame_reference 调用共用调查内核。
调用内 witness 模式复用事实 owner、函数测量、供给反事实、优先级及等待链规则；
不读取已发布结论来判定差异，不生成预览或执行上下文扩张。Python 只按单帧标题和详情
模板投影原生比较结论。新增 comparison.investigation.schema=native-frame-difference/1，
causes、state_deltas_ns、state_order、minimum_difference_ns 与配对观察身份持久保存。
原始第一根因、hypotheses、验证与总体统计保留；新增差异不进入原根因统计。

按五状态正增量降序调查，相等按原五状态顺序。取消 10%／1ms 解释门槛，仅要求正整数
纳秒差异；不要求所有状态都劣化或整帧净耗时差大于某比例。Running 先对目标完整墙钟
做满供给反事实，包含非 Running 时间，只以该帧真实 threshold_ms 判定是否仍丢帧；
基线缺频率点不否定目标供给事实。不能消除丢帧时按同名完整函数的排他 Running 正差
选择最大者，排除帧外壳与 Binder 传输包装。Runnable 优先比较同优先级语义下实际
优先级变化，否则比较 Runnable 期间竞争线程的 Running 增量；不使用整个帧窗口负载
代替。Sleep 比较锁等待及已验证唤醒依赖的阻塞贡献；IO 按文件，D 按 caller 对比。
结论名称复用单帧模板，时长和次数进入详情。

已匹配基线帧中没有目标观测点时，该点基线值按 0 比较，包括函数、锁、IO、竞争线程
及阻塞线程；缺一类点位不取消其他已知轴。整份基线来源／作用域不可用、身份不明或
约束排除仍显式记录，不虚构匹配。未知频率不能证明供给不足，未知优先级不能当作
优先级 0。差异原因由原生内核写入 causes，报告不因该字段原先未接通而静默回退。
这不是结构重构的输出等价声明，冻结 golden 不重写。ABI、事实缓存版本和既有查询
预算保持；新增生产源及打包清单必须同步，实际原生构建／smoke／ftrace 回放验收。


差异等待证明复用 deep-query/1 的原身份和已完成预算收据；缓存命中不保证再次调用
root.project。配对witness在这种情况下只刷新本地1ns数值内核并绑定原始等待证明，
不领取新图预算，不读取报告结论或将空回调结果当成零状态。差异cause在更换机制／
文件／线程后重建signature_key，不能沿用绝对排名首项的签名；关联组件身份歧义
不当作基线缺点零值。详情模板的显式impact_override_ns只用于投影已保存差异影响，
默认单帧格式保持；原生阈值及判断仍在C++。

# 2026-10-23：有界 Trace 汇总输入与离线体积分析

本轮只处理检查点体积诊断与汇总输入驻留，不裁剪分析结果、匹配范围、预算或恢复状态。
`checkpoint_profile.profile_checkpoint`／`scripts/profile_native_checkpoints.py` 以 64 KiB
读取缓冲统计原 JSON UTF-8 字段跨度、数组数量和大字段的精确字节重复候选；数组成员按
`[]` 合并路径，路径表设上限。父子字段大小有包含关系，不能相加；相同字节仅是诊断，
不授权删除。工具不解析 Trace、不修改输入，不推断生产 355 MB 检查点的字段分布。

生产多单元 `kind=trace` 且全部为 `native-analysis-unit-reference/1` 时，C++ `ReductionInputStore`
在既有散列／UTF-8／JSON／共享字段验证阶段保存同一批已验证字节，建立 analysis 字段跨度。
临时快照私有、不可继承、自动删除，后续不重开公共检查点或 Trace；输入在验证后被改动
不影响本次冻结视图。所有文件／头部验证仍先于业务归并，异常和结果按原输入顺序交付。

Python 汇总组合入口通过 transient `reduction_workspace` 传入任务工作区绝对路径，
不放进 frozen_input、配置、缓存身份或持久收据。原生层在该位置独占创建临时文件，
POSIX 创建后立即 unlink 并设置 close-on-exec；Windows 使用不继承与 delete-on-close。
不让生产路径默认落到可能为 tmpfs 的系统临时目录。未提供该字段的旧 ABI 调用仍使用
其显式默认临时位置；指定位置不可用时明确失败，不转用其他盘或静默退回内存驻留。
这不是新缓存或持久检查点格式，不改变 SHA-256、身份、continuation 或恢复收据。

验证结束后只长期保留后续摘要消费者需要的 comparison_measurements、工作证据摘要、
跨帧机会摘要及单元身份。主归并一次读取一个单元的收据 payload、身份和匹配契约，
不读取其 findings、configuration 或恢复预算；共享字段直接装配到该只读 payload 视图，
避免为恢复别名同时构造一份完整 analysis。重复单元必要时读取两份完整快照
进行原完整冲突判断。`ReductionAnalyses` 的迭代器只拥有当前业务文档，库存、来源、匹配
契约、片段和正向证据等后续阶段按字段读取；最终业务投影仍保留未知扩展字段和原去重规则。
匹配、根因、统计、optional evidence 的准入／预算仍由原内核实现裁决。

正向证据补充阶段仅保留原消费者读取的 scope_identity／两组 hypotheses 及应用关联
完整性，完整 finding 用不可变单元／行位置定位；遇到重复 observation 才读取原行做原有
完整 legacy 业务投影比较。result、等待树和 native_frame_work_facts 不因该索引再次长期
驻留。全局统计去重、冲突处理和第一条结论规则不变。

捕获阶段用已经验证的 SHA-256 选择候选，趁当前原始字节仍在内存时顺序读取候选、逐块
精确比较；散列只负责路由，不代替相等验证，也不在两个大文件位置间逐块反复跳读。
所有原头部和文件验证仍然执行。只有完整屏障结束、fingerprint 相同，业务阶段才使用
已证明的完整字节相等性，避免同时展开两份大文档。不同字节仍执行原完整业务冲突判断，
空白、键顺序或仅 continuation 的差别不会新增业务冲突。每个 64 KiB 块检查取消。

单输入已经有界，保留原路径避免额外 IO。显式嵌入／派生旧收据及 startup/window 的既有输入所有权契约不改，不把它们当作错误时
的静默回退。新路径资源模型为最大当前单元（重复比较时两份）＋全局归并／最终输出＋
已保留摘要，而不是所有完整单元结果之和；并不承诺最终输出自身固定内存或所有输入模式
均已外存化。临时磁盘需求与检查点总字节数相关，IO 失败明确失败，不跳过校验或降级分析。
成功、异常和取消均关闭快照；原检查点不动，恢复可重新执行同一汇总。



## 对话模式与已退役接入（2026-10-23）

顶部仅平台助手（task）和追问模式（langchain），不展示框架名称。平台助手保留原任务入口，
追问模式仅调查已发布结果，不能提交任务。LibreChat路由、传输、安装脚本及启动依赖移除；
旧私人部署配置中的librechat字段只接受但忽略，不读取凭据或装配服务。
旧librechat会话在读取时投影为langchain，原langchain-task投影为task；后者仅模型上下文
截取原助手支持的最近6条/每条4096字符，完整messages保持，数据库不做批量改写或删除。

## LangChain 对话接入（2026-10-23）

2026-10-25 追问分流：普通报告问答在服务内复用同一有界图和授权报告查询，不创建隔离
子进程、不装配源 Trace 工具、不启动任何 MCP。依赖首次在线程冷加载，后续复用 Python
导入缓存；不新增进程池或第二套问答规则。保留每工具会话校验、引用校验、读取预算、
2 并发、600 秒、4 次模型/6 次工具预算、流式取消及最终工具记录。仅当前轮明确要求
调用 MCP、解析源 Trace 或深入取证时，进入原隔离调查链；“详细解释报告”保持轻量。
当前轮“不用 MCP/只看报告”优先，不因历史调用过 MCP 自动启动。原隔离资源限制仅适用
深入调查及兼容 task 路径；普通报告工具仍在父服务执行原有受控只读查询，不加载外部工具。

同日线程识别补强：深入调查的资源上下文提供 authorized_trace_sources，仅来自本轮
trace_grants 已验证的文件，返回前逐数据集复核 raw_trace.read，不传 fingerprint。
复用身份和摘要已核对的引用，不强制模型重复 get_trace_source。明确选中任务且本轮没有
显式任务 ID/文件纠正时，在首次模型调用前查询该任务报告；显式不存在/歧义身份不回退。
辨认候选源的应用/OS 线程属于元数据调查，允许先查多个候选，不要求先选单帧；性能调查
仍须唯一源与原报告范围。适配器转换工具可选 lookup_thread_id，使用现成 Node SQLite
只读查询 thread.tid 与 process 关联，并保留纳秒整数精度；不是采样指标或根因决策。
失败不解释为空匹配，多源匹配不解释为唯一来源。原 6 工具/4 模型预算不增加。

同日预算收尾与诊断：复用 LangChain ToolCallLimitMiddleware，额度扣除模型前的本地
预取调用；并行批次超额部分不执行，只作为未执行工具消息交给模型。工具额度已用尽或
即将进入第 4 次模型调用时，移除该次模型可见工具，要求仅汇总已返回事实与未确认项。
内部图递归步数 20→28 只容纳新增中间件节点，不增加 6 次工具/4 次模型/600 秒限制，
原底层硬限制仍保留。MCP 启动目录已取得完整指标清单，发现指标无需重复调用目录。
tools_for_turn 保留调查主体的原始异常；SDK 清理包装/替换错误只作为因果链保留，不把
真正的后台故障误当作取消。共享 exception_summary 仅记录有界类型、因果关系和代码帧，
不记录异常原文、局部变量、工具参数、端点或凭据；stdio stderr 仍不进入模型/日志。

同日引用收尾补强：“进一步取证/分析、深入取证、继续取证/分析”沿用已选报告的最近用户
主题进行摘录排名，显式任务 ID 或应用纠正仍优先。每次模型输出分开收集，只发布最后
一条答复，不把工具前的规划或已废弃草稿拼入最终正文。引用校验委托同一 ReportReferences，
仅把显式 [n=1]/[ref:1] 写法规范化，仍须对应本轮已登记摘录，不猜测编号映射。
最终答复引用无效且原 4 次模型额度仍有剩余时，通过原生 after_model 钩子至多纠正一次，
不再调用报告/MCP工具；失败或已耗尽模型额度时继续拒绝未核验断言。原始模型输出先计费，
引用纠正也占一次额度；内部图步数改为 36 仅容纳校验钩子，实际 4 模型/6 工具/600 秒不变。

新增 GET /api/workbench/v1/agent/status、POST /agent/chat（NDJSON；stream=false兼容JSON）。
mode=inquiry 默认只读；mode=task 显式增加原助手草稿委托，原始用户输入和原校验保留，
结果强制 execution=confirm，Agent 内无任务执行器。内部Agent协议仍保留inquiry/task兼容；公开界面task/langchain会话隔离；前端只读分支不执行计划，不能把回复JSON当作操作。
每工具调用前后重新验证会话；本地资源/报告查询使用现有授权与已发布报告校验。
report_context 增加可选 max_read_bytes，只对新调用启用，原调用行为不变；单轮最多读取
两份报告，共用64MiB读取预算；同报告多步查询复用本轮有界FTS5文本索引，超限明确返回。2并发、120秒、4次Agent模型调用、6次工具调用；
原助手草稿每轮最多委托一次，自身预算仍适用。LangSmith 追踪关闭，模型复用assistant_model。
MCP使用内网Streamable HTTP或stdio；省略allowed_tools自动发现全部工具，填写则严格筛选。
每服务自动加载最多128个工具，超出明确报错；不静默截断，显式名单仍最多12项且不能为空。
自动发现不判定远端读写权限，也不改变本地任务隔离。管理员必须配置真正只读的服务及凭据，
read_only声明不是远端权限实现。工作台会话凭据不交给MCP，不声称静态凭据提供远端逐用户身份。
不改C++内核、调度队列和worker数量；详见 ../langchain-chat.md。LibreChat接入已按用户要求移除，保留私人运行数据；4000份Trace吞吐属于分析能力独立验收，不作为对话框接入前置条件。

补强：并行草稿调用通过本轮生成锁只委托一次，每个调用仍计入6次工具预算。
MCP模型侧工具名采用独立命名空间与身份散列，长度不超过64，重复或冲突明确拒绝；
原服务器工具名仍用于配置白名单。依赖冷加载在线程执行，包含于120秒总时限；模型请求前
重新检查会话。合成并行烟测与真实4000份验收分开记录，不以连接/并发用例替代吞吐证据。

对话运行隔离：每轮spawn独立进程，子进程只持模型/MCP配置与文本，不持Store、工作台会话
或任务执行器。子进程通过有界JSON管道调用父进程授权的查询/草稿回调；父进程重复限制工具
白名单、次数、会话和只读模式，最终可执行建议只能来自父进程原助手，强制confirm。
每子进程1GiB、1个允许的逻辑CPU、普通调度优先级、30秒累计CPU和120秒墙钟；同时最多2轮。2026-10-24移除低优先级，避免批量满载时冷启动饿死；不提高CPU、内存、墙钟预算。
Windows用Job内存/CPU时间限额及kill-on-close，Linux用RLIMIT_AS/CPU与affinity/nice。
限额应用失败明确失败，不回退为控制台内执行；断开、取消、超时回收子进程。
工作进程先通过继承管道回报实际解释器PID；Windows父进程在开放启动门前将其纳入同一Job，
避免虚拟环境启动器提前派生解释器导致进程组遗漏。握手同样受本轮120秒时限约束。
这约束Agent图和MCP调用，不是操作系统安全沙箱或整机资源预留；父进程原有报告查询与任务
草稿仍使用64MiB累计读取和原助手预算，不声称父进程查询也受子进程资源限额约束。

MCP stdio：agent_mcp负责配置和会话，agent_chat组合工具与模型。兼容原url配置，新增
type/transport=stdio、command、args、可选name/cwd/env与数字timeout（毫秒100..60000）；
timeouts.startup_ms/tool_ms可分别覆盖，整体120秒/6工具预算不变。仅管理员配置启动命令，
模型不能构造argv或认证。每轮发现和调用共享会话，关闭后发布成功结果。环境只传标准OS子集、
临时目录和显式env，${VAR}缺失明确失败；不传工作台会话凭据或装配任务执行器。
取消/超时回收所拥有辅助进程，两平台均观察后代身份，Windows另使用现有Job权威活动进程计数，配合
SDK会话清理。SDK的Windows可选Job回退不作为本平台的退出保证。Linux尚未实机验收。


### 2026-10-23：统一 CPU 调频域与供给反事实（业务规则变更）

2026-10-26 供给准入修正（覆盖 2026-10-25 的任意正影响准入）：
共享 C++ `running_supply_output_rule(scope, result, impact_minimum)` 接收既有
`scoped_impact_threshold`：帧使用范围时长的 10% 向上取整，启动保持 10ms。
只有估算影响达到该阈值，或扣除估算影响后整帧严格低于已知丢帧阈值，才支持
供给不足根因。等于丢帧阈值不算消除丢帧。低于影响阈值且未跨丢帧阈值时，
保留供给测量作为事实，不输出供给不足根因；99.8% 供给不因微小正差距自动准入。
影响排序、证据覆盖、配对差异、机制约束和非叠加口径保留。Finding 保存实际
`impact_threshold_ns` 和 `impact_admission=scope_impact_threshold|threshold_crossing`。
内部 C++ 接口变化，不改跨语言 ABI。调查身份升为 51-supply-impact-admission；
旧结果须重新分析，不能靠报告隐藏绕过内核判定。

2026-10-25 历史供给输出规则（准入部分已被上述修正覆盖）：
共享 C++ `running_supply_output_rule` 返回 0=证据不足/无正影响、1=影响排序、
2=扣除估算影响后整帧低于丢帧阈值。规则 1 不设置 10%、1ms 或额外影响时长准入门槛；
保持既有频率覆盖、源完整性、线程与机制约束。供给给满仍不能消除丢帧时，也把其正向
估算影响与函数工作及其他已输出根因一起按影响时长稳定降序排列。规则 2 额外保证输出，
显示条数上限不足时替换最后一个非必显项，保留影响顺序；不固定占第一位。

供给分支不再因提前返回而丢弃独立函数负载，已有函数证据规则保留。原生 Finding/
hypotheses 按上述顺序保存；`conclusion_order=impact_descending` 指示 Python 只按已保存
影响投影，`supply_output_rule=impact_ranking|threshold_crossing` 与
`impact_admission=supply_impact_ranking` 保存决定；供给 impact_threshold_ns 为 0。
供给影响为估算，与限频/提频慢等来源不可相加。配对差异仍走既有 delta 准入，不能用
绝对供给影响冒充版本差异。调查身份升为 48-supply-impact-ranking；旧结果不重写。

2026-10-25 用户要求接入 perf MCP 的核簇算力系数。`CpuFrequencyDomains`
另按整份 Trace 每个 CPU 的正频率最小/最大值分组，依最高频升序排列；最高簇系数
为 1，向前依次乘 2/3，四舍五入到 4 位小数。此分组只用于算力估算，不能替代下面的
调频域归属，不能跨簇传播限频点。每段 `compute_ratio = ratio * compute_scale`，
Running 数值 ABI 使用 compute_ratio；已有明确硬件/正常参考频率继续优先，缺省仍用
所属域 Trace 最高频。未知频率不缩短，非 Running 不缩短，整帧准入阈值保持不变。
本次只接入核簇系数，不新增 perf MCP 的 SMT 猜测或固定折扣。

`frequency_supply` 保持 schema `cpu-frequency-supply/1`，追加
`compute_policy=perf-mcp-trace-cluster-scale/1`、`compute_scale_basis=heuristic_not_measured`、
`compute_clusters`（CPU、观测频率范围和系数）、`compute_saved_ns`、`cluster_saved_ns`；
原 `saved_ns` 和限频/提频慢分解继续只表示域内频率影响。
`compute_saved_ns = saved_ns + cluster_saved_ns`（总量取整后守恒），核簇差距不能冒充提频慢。
供给反事实投影保留这些依据，reference_policy 使用 compute_policy，估计不是硬件实测。
旧 interval 缺少 compute_ratio 时按已保存 ratio 的域内口径读取，不重写历史结果。
调查身份升为 47-perf-mcp-compute-coefficients，原生制品哈希同时隔离缓存；冻结基线不重生。

`CpuFrequencyDomains` 在 SourceQueryGeneration 生命周期内借用只读频率数值行，一源一索引，
不复制/序列化完整 Trace。域数量不设为二/三/四，CPU 编号不要求连续。显式来源元数据
`cpu_frequency_domains[]` 的 `related_cpus`（或 `cpus`）和 `representative_cpu` 优先；
重叠成员、非法编号、非法参考频率直接拒绝。`reference_frequency` 必须声明
`reference_kind=hardware_max|normal_uncapped_max`；缺省使用该域最高实测值并标记
`trace_observed_max`，普通限频上限最大值不作为硬件最高频。

缺少成员表时，完整频点值序列至少三条且有变化、逐点时间差不超过 500us、候选组内
恰有一个限频代表 CPU，才关联为 inferred 域；同最高频、静态同频或多个代表均不能
证明归属。无证据 CPU 独立并标记 unknown。显式域可借用代表 CPU 频点；推断域仍使用
各 CPU 的实际频点，不把上报偏差抹成相同时间。首次限频点立即生效，重复点延续，
窗口前最后一点 carry-in；首点之前未知。仅向已识别同域成员传播，半开边界不变。

共同 `frequency_supply`（schema `cpu-frequency-supply/1`）输出域和参考来源、Running
覆盖、总收益及互斥限频/提频慢/未解释收益。原数值 ABI 使用按各段所属域归一化的频率
和 reference=1，不改变跨语言结构布局。普通调查以完整责任范围墙钟总长而非 Running
总长作为 observed_duration；整帧差异仍使用实际帧墙钟和该帧业务阈值。非 Running 和
无有效频率区间不缩短。覆盖率 >=80%、原时长 >=阈值且反事实 <阈值，才支持 cpu_supply；
Running 内继续优先于中断和高负载。Sleep 依赖保持既有 ratio 门槛与贡献范围。

限频存在与限频收益分开：域上限低于域参考且覆盖 Running 即有活动限制；实际频率
在上限 ±2% 内才归因限频收益。未达绑定条件只展示限制观察、收益 unavailable。
同一连续 Running 片段内后续实际升频且响应等待 >=1ms，才归因升频前可达有效上限的
提频慢损失；跨 Sleep、升频后区间及全程低频无后续升频不归入提频慢。收益补充门槛
默认 1ms。按同一段 Running 互斥分类，来源收益之和不超过总频率收益；与 cpu_supply
总影响不可相加。依赖/并行线程的汇总继续由既有责任贡献和区间归并处理。

这是用户明确要求的业务修正，可能将原高负载首因修正为已验证的供给不足；不改变其他
首根因排序、不重生成冻结输出。调查身份更新为 43-cpu-frequency-domains，旧报告不重写。
`supply_counterfactual.observed_duration_ns` 现为真实范围墙钟，阈值单独保存 `threshold_ns`。

普通帧与差异帧均优先使用该观测的实际业务阈值；只有未提供业务阈值的非帧范围才使用
配置的 supply_threshold_ms。comparison_basic 保持紧凑测量，不额外生成频率解释事实。
已通过共同频率模型准入的来源解释使用自己的补充门槛，不再被后续整帧 10% 贡献门槛
重复过滤；活动限频但无绑定频点时，保留 candidate/causal_claim=false/零影响观察。
来源带 impact_group=cpu_frequency_supply、impact_is_additive=false，供给不足首因下另标
explanation_of_primary=cpu_supply；来源详情保留 frequency_supply_schema 便于审计。

鸿蒙宿主文本 Trace 的 IPA 来源只保留紧随有效上限记录、同一执行 CPU 和线程、
100 µs 内且 `state` 与 `max` 相等的 `clock_set_rate: ipafreq_c<序号>`。
调频域以配对上限的目标 CPU 确定，`ipafreq_c*` 的 `cpu_id` 不用于 CPU 映射。
原生事实存储沿用稀疏 Point timeline 格式。活动及绑定限频区间仅在配对时追加
`limit_origin=ipa` 和 `limit_origin_source_line`，结论仍为「限频」。
整条结论只在所用区间都归属 IPA 时标记 IPA，混合来源保留逐区间证据。
卓易通客体只可在已归属宿主 CPU 的区间引用宿主证据。当前 SYS、客体独立采集和安卓的 IPA
来源暂未验证，缺少直接配对继续使用通用限频证据。

## 2026-10-23：截止前报告交付与资源保护（第一阶段）

职责仍为 Python 输入/运行编排与发布，C++ 事实、决策和统计归并。本次复用已有原生
流式结果、检查点、取消回调、ijson、psutil 和标准库 Timer，不引入第二套分析规则。
以下为第一阶段历史策略，默认 28800 秒及 90% 内存软截止已于 2026-10-27 撤销。
当时控制台分析默认总预算 28800 秒，包含排队；显式 null 保留禁用超时的能力。开始 attempt
时冻结 accepted_at/deadline，预留 min(1800 秒, 总预算的 10%) 给归并和发布。显式恢复
以恢复时间开始新的预算。运行策略通过 worker 环境传入，不改变原生业务请求身份。

计算截止或观测 USS 达预算 90% 时，停止接收计算、排空兄弟工作，只回收身份匹配的
已提交检查点，交给原生 reducer 生成报告。未处理来源保留为 failed、retryable，原因
为 delivery_deadline/memory_pressure；结果不可伪装完整成功。没有可用结果时允许登记
失败诊断报告，任务仍为 failed。用户取消、输入完整性、所有权、租约失效照常阻止发布。
窗口任务允许单条路径不可用/下载超时，保留失败行和其他结果；全局输入格式、容量
约束和安全边界错误继续失败。直接 run_rows 默认保持严格模式，任务入口显式启用。

窗口/启动及派生 receipt 归并复用原生流式接口，绕开既有整块拷贝大小限制；回调仍
保持完整输入语义。检查点边读取边解析和校验 SHA/字节数，完整性错误优先，减少
read_bytes/decode 的整块副本；仍会构造 Python DOM，原生解析 Store 的峰值未被消除。
停止宽限期在数据库操作前由 Timer 武装；已观察后代按 psutil 身份持续计量/回收，
Windows Job 保持内核所有权；未确认整个树退出不释放容量。USS 不完整时暂停新增
调度/解析准入，不以 RSS 或零估计代替。Linux 未观察到的逃逸后代仍需部署级监管。

截止是协作式边界，正在阻塞的存储/网络操作和最终归并可能耗尽预留；硬截止仍由调度器
停止。不能承诺不可用存储、失效租约或单份超大 Trace 下仍产出有效报告。实际 4000 份
独立 Trace/8 小时与目标 Linux 内存验收尚未完成。

### 2026-10-23 恢复投影与容器准备的局部工作集

检查点存储职责仍由 Python 承担。`_resume_state` 返回的 previous/completed_analysis
保持逐字段等价；内部 `_load_outcome(..., resume_only=True)` 和 codec.decode 的同名
选项仅用于这一投影，不复制随后丢弃的 receipt.payload 共享字段，续跑预算直接使用
本次读取独占的 receipt 预算对象。SHA/字节数、原始身份及全部 v1/v2 alias 元数据仍
按原顺序验证；不同读取仍无共享可变对象。默认完整读取继续恢复完整 receipt，保持
analysis/payload、receipt/continuation 预算的独立可变性，回调消费者不使用精简投影。
格式、请求摘要计算、缓存版本／身份算法、原生 ABI、预算与续查规则不变，无新的
持久数据协议。源码部署修订仍按既有门禁核对，不绕过已冻结任务的引擎身份保护。

容器输入准备在每个源处理的 finally 释放解压 payload 与 HTML 原文；HTML 成功提取
后立即释放原文。保持原最大字节数、格式判断、原子落盘、内容 SHA、逐源失败与取消
语义，不改变批量准入、事实或分析规则，不引入跨源内容缓存。

## 2026-10-23 报告兼容门禁与控制面边界收紧

报告当前展示与历史兼容分别验证：旧输入的当前 report_layout 必须显式包含值为 null
的 overview_conclusion_basis，验证后只在测试的历史视图移除此精确字段，再对照原完整
报告哈希。provisional/formal/comparison 三个冻结样例各自第 2 帧第 1 条 unknown 结论
的空 evidence，当前必须为“现有证据不足以确认原因。”；其余原字段保持严格类型和值。
此为用户明确要求保持当前展示时确认的验证契约，不修改产品结果或重生成冻结基线。
缺字段、不同文本、不同位置、非 null 元数据、其他新增字段和业务变化均不得被归一化。

workbench.job_authority.record_engine_mapping(db,job_id,attempt,run_id) 只登记当前 attempt
的引擎投影；终态与 queued/explicit_resume 交接拒绝登记。旧 attempt 发现登记失败即
停止该次映射协调，不因自己的过期状态取消新 attempt 的引擎。不同层状态表继续分别
拥有权威入口，不合并服务 jobs、window_task、run/stage 或独立 runtime 状态。

window_tasks 和 workbench worker 的原操作失败是第一原因。失败后的取消查询、状态
登记、心跳或来源关闭失败，写入 secondary_failures 与分阶段日志，不能替代第一原因，
也不能把未成功落库／回收声明为成功。正常取消与 owner/lease CAS、预算和恢复保持。

Linux 原生候选复用构建器的 .build.json：库摘要与当前完整 native/*.cpp、*.h 清单及
各摘要须匹配，缺回执或构建后源码漂移拒绝发布。库和回执成对保留、发布失败恢复原配对。
服务通过同一解释器的 ExecStartPre，在最终 EnvironmentFile 生效后校验实际 Python
来源、实际选择的原生库、回执和 ABI；原有操作员前置钩子保留。该门禁不等于完整 Python／
依赖不可变发布或 Linux 现场验收，后续成套发布迁移仍按原批次 B 范围推进。


### 对话连续取证与来源（2026-10-23）

`POST /agent/chat` 可携带 `inquiry_context={job_ids,question}`：最多两个任务，主题最多2048字符；可选references保留最近回答的编号/任务/摘录身份，最多24项。
它是客户端保存的查找线索，不是事实或授权；每次本地查询重新校验账号、任务和报告发布状态。
当前用户明确身份优先；与目标矛盾或多报告省略指代时返回 clarification_required，不自动选最近任务。
Python 负责已发布报告检索、对话编排与展示，不新增原生根因或事实计算规则。

ReportQuerySession 使用标准库 SQLite FTS5/BM25 与已有 ReportExcerpts 解析；每轮最多两份报告、
累计64MiB文件读取、4MiB索引文本（含分词），最多24条摘录/查询。达到索引上限返回 truncated，
未检索到不代表报告没有相关事实。报告超过读取预算明确拒绝，不重新解析原始Trace。
同报告在本轮只完整读取/校验散列一次；后续查询仍重新校验授权、发布记录和文件身份。
read_report可选excerpt_id精确重取已登记散列/序号；旧散列返回stale_reference。
本轮索引随成功、失败、取消关闭，不跨账号缓存。查询/索引仍在父进程，其内存不属于调查子进程限额。

本地工具结果登记本轮唯一引用号；重复摘录以任务+报告SHA256+文本序号去重。
最终 sources 只包含回答引用过的摘录，最多24条，每条含 reference/job_id/sha256/excerpt_id/text/anchor；
有报告取证时，未知编号或无引用的实测答案明确失败（明确证据不足/澄清回复可以无引用）。
父进程从实际授权工具返回重新构造来源与 inquiry_context，不接受子进程伪造来源。
来源验证仅证明出处存在，不证明推论正确或每个断言都被引用覆盖，领域效果须另行验收。

会话快照可保存 inquiry_context，助手消息可保存 sources；旧快照仍兼容，192KiB快照上限不变。
前端按所属会话传递选择，成功查询后更新绑定；跨报告比较不保留隐式单任务选择。
刷新恢复摘录与主题；来源由安全文本DOM显示，点击后查询已登记产物并校验散列。
存在真实HTML锚点时定位该段落，否则显示原文摘录并提供报告入口；不自动打开报告。

## 2026-10-23 显式版本释放与调度隔离

`Scheduler.tick` 不再同步执行版本文件删除；`cleanup_finished(store, stopped=...)`
接入既有 `ResultCleanup` 唯一后台 sweep，与结果保留清理共用生命周期，不新增线程池、
任务权威或部署依赖。每轮最多处理 8 个明确 `version_abandoned is True` 的数据集，
sweep 结束后沿用 60 秒维护间隔；请求返回 202，等待下一轮及当前维护完成，不承诺立即释放。

每次尝试前保存 `examined_at`，失败状态继续保留它，使忙锁或持续删除失败的首批不饿死
后续数据集。单数据集门禁异常记录原因、因果链与耗时后继续其他候选；文件失败保存
`error_type` / `error_message`。这些字段属于既有清理元数据，不改变数据库版本。

删除仍在原 `PublicationGate` 内重新校验明确授权、任务状态、进程身份和路径所有权，
写事务比较注册与关联任务快照后先落不可用 tombstone。停止在数据集之间、gate 获得后、
路径校验和逐文件删除前检查；中途停止保留 `cleanup_pending`，后续可继续。已进入的
单次系统文件 IO 不能被强制中断。现有 `close` 最多等待后台线程 5 秒，禁止再启动 sweep；
这是维护线程的退出约定，不等同所有系统 IO 已退出。

专项 9 passed、原函数失败对照及部署回退见维护记录“显式版本清理不阻塞调度”。
本项是 Python 运行与输入生命周期修复，不改变原生分析、预算、缓存、首根因或报告输出，
不代表真实 4000 份 Trace 的速度、内存或稳定性已经达标。

图递归步数由12改为20，以容纳中间件和工具节点；ModelCallLimitMiddleware仍限制4次模型调用，工具仍为6次，不增加模型/工具或时间预算。


## 2026-10-23 已保存启动统计的只读投影

Python 统计入口只读取已发布并校验散列的 `result.json`，投影 C++ 保存的
`native-startup-calculations/1` cohort 计数与五个中位数（response、present、content、
first_frame、complete），不解析 Trace、不重算业务统计、不调用模型。完整保留原生实际
保存的业务身份；常见七字段为应用、用例、操作、操作序号、启动类型、指标定义及修订，
原生允许部分字段或 `unresolved_startup_identity`，展示层不补猜、合并或要求七字段齐全。

仅次数展示选定版本侧的分组计数合计；它来自原生去重后的 cohort 人口，两侧合计包含
两侧样本，不声明物理启动去重或逐次匹配。五个中位数不得跨组求和、平均或相加推导整体
耗时。缺失值保持未观测，Excel 留空，图表不补零。未指定阶段的启动耗时／时长请求返回
既有支持范围提示，不改为次数。API、助手、表格与导出共用这一投影，保留原权限、发布
状态及完整性门禁。9 个唯一 Python 用例与 Node 展示测试的证据、限制见维护记录同名节。

## 2026-10-23 Trace 归约结果的逐条外排

正式 Trace 流式归约在 Python 接收边界复用 ijson 和既有 `JsonRows`，将根对象的
`findings` 逐条投影预览并写入调用所属的 `PreviewRows`。C++ 继续决定全部分析结果；
Python 不查询 Trace、不重算根因、不删减证据，也不改变顺序、数值、缓存或 C ABI。
其他元数据仍按原结构驻留；每条结果、偏移与窄摘要仍有内存成本，不承诺整个归约常量内存。
重复 JSON 键保持最后值语义；嵌套或含点／空键不被误认作根 findings。

该集合为内部只读行接口，支持长度、迭代、索引和逻辑相等，每次读取返回独立对象；
不承诺普通 list 的拼接、copy、成员检查或一次性 C JSON 编码语义。工作流只消费
analysis_depth、investigation_plan.profile、thread_selection.truncated 和
result.wakeup_source_graph.status 的已保存摘要，不重复展开证据。默认公开
`native_unit.reduce_streamed` 仍返回原有普通 JSON 容器，外排由正式编排显式选择。

正式发布复用现有 `finding_reader` 和索引结果写入器，成功后返回可重读的
`ResultFindings`，关闭临时行文件；解码、投影、元数据或发布失败同样关闭所属行文件。
嵌入式 publish 回调若保留未发布结果，负责其只读行集合的最终关闭，不关闭调用方
提供的通用 `JsonRows`。原有取消、发布门禁、原始异常因果链与历史回执约定保持。
实现与性能证据见 [本轮能力审查](../archive/2026-10/capability-gap-review-20261023.md)。

## 2026-10-24 独立协商的 64 位结果流

新增 `perfsage_analysis_unit_stream64_abi=1` 及 execute/reduce/owned-checkpoint
入口；累计计数受有符号 int64 上限约束，回调块仍不超过 64 KiB，回执计数与 Python
实际收到的字节总量必须相等。原整块及 stream ABI 1 的 INT_MAX 保护和默认值不变。
Python 正式流式路径要求新能力；缺失或不匹配明确拒绝，无静默兼容回退。
原取消、writer 原始异常、所有权和临时文件清理约定沿用。发布必须使用配套原生库。

全局合并只在已消费的批次上 move 转移行；相等核验、碰撞处理、重复记录语义及顺序
不变。解释临时人口先于组合投影释放。业务投影进度增加各子阶段观察，不产生新决策，
不改变统计或预算。完整全局结果仍驻留，不宣称有界内存或尾段线性。
代码、检查状态及剩余验证见 [原生结果容量修复](../archive/2026-10/native-stream-capacity-20261024.md)。

未配置MCP时不加载适配器；配置非空时在线程中加载适配器并初始化全部服务。组件加载发布loading状态，仍计入原120秒总预算。


## 2026-10-23 七项风险修复的局部契约

SourceSet 的 entries 仅提供稳定来源身份与元数据；实际事实访问必须持有 acquire(index)
返回的 SourceLease，涵盖索引创建、查询及返回借用行的消费周期。超过四个来源时，
SourceResidency 管理有已验证恢复文件的 Store，按需重开原有事实文件；回收前撤销借用
索引，活动租约保护事实行。无恢复文件的显式兼容入口继续驻留。原始身份、缓存版本、
候选人口、排序、范围和预算保持原约定；不将来源数量上限当作字节内存上限。

来源 ID、side、时钟描述、操作目录绑定、历史来源快照及已记录的来源可用性只读取
entries 中的稳定元数据，不得为此 acquire 或遍历 loaded()。operation_detail_demand
只使用帧目录、范围和来源元数据；事实查询仍在既有租约下执行并验证恢复文件。
工具阶段日志区分有序准入等待、原生 plan/apply 和实际工具分发，等待耗时不等同于工具执行耗时。

文件回执归约的外排覆盖 Trace、Fence 与启动模式。StartupEvidenceUnits 的宿主 loader
从既有验证快照读取当前文档；匹配证据持有其所属文档直到计费与复制完成，避免跨快照
悬空引用。外排不改变启动证据的 8192 扫描上限、8MiB 预算或重复冲突处理。

SourceQueryGeneration 按需持有 ResourceMeasurementIndex。IRQ、idle、IO、typed IO 与
Binder 通过时间索引选择原始顺序候选，既有 resource_measurements 仍负责裁剪和统计。
索引随来源卸载失效；同一规则的未索引入口用于显式行为对照，禁止两套根因规则。
Trace 的运行编排把现有任务取消/心跳/租约检查传入 run_trace，贯穿 native flag 与发布
门禁，失权后原生计算退出并释放执行锁；不新增重试或延长超时。

ZIP 在解压前通过现有 UploadSink 预留新增成员总字节；重复成员流式校验后复用资产。
所有未知大小流的容量检查与写入共用项目容量门禁，数据库只读检查不持有服务写事务。
HTTP 上传存储 schema 6 在同一事务内回填项目/创建者/状态索引，并将已完成的连续分块
列表压缩为 complete-chunks/1。公开 status/listing 的 received 列表与幂等历史保持原状。
升级后查询只解码当前项目授权范围内的活动回执；离线回退须先调用 restore_legacy。
这属于服务存储迁移，不改变分析协议或分析缓存版本。


## 2026-10-24 批次 B：固定发布代次与回退

部署、依赖装配及发布保持 Python 职责，不改变分析、展示、预算、缓存或恢复协议。
release_runtime 仅复制 src、native、templates、static、docs、部署脚本与 pyproject 元数据；
复制前后核对完整输入摘要，发生源码漂移即拒绝。既有 retired-source 仅在候选副本中
按原清单归档，原工作树不被清理。配置、原始输入、数据库、缓存和运行产物不复制进候选。
每代在 runtime/releases 下使用独立 venv，复用现有依赖安装器、pip 缓存与原生构建器；
构建回执、全部依赖／模板／静态资源摘要和解释器身份保存于只读代次。服务 ExecStart
固定到该代次，运行数据与私有配置仍在原位置，更新不再原地覆盖活动代码或依赖。

候选在停止服务前，以实际服务解释器和账号完成非空合成任务、报告读取、原生 owned
plan/apply、流式检查点及显式取消恢复；验收收据必须匹配源码、解释器、原生路径和摘要。
OS 文件锁排斥并发更新。启动复验完整文件清单、Python 来源／prefix、最终原生选择及
ABI；健康检查必须返回候选 UI 身份。unit 原子切换，操作员钩子与配置路径保留。
候选准备失败不停止旧服务；固定代次切换失败恢复原 unit 与原完整代次，回退失败保留
最初原因及异常因果链。无可验证旧固定代次的首次／旧可变部署只恢复 unit 并保持停止，
不能宣称复原了升级前已被覆盖的源码。回退不还原数据库或跨内核复用检查点。
Linux systemd 账号、权限与现场存储验收单列；Windows 编排测试不能代替现场证明。

## 2026-10-24 超大报告与已保存帧／线程查询

报告发布阶段使用既有 ReportExcerpts、ResultReader 和标准库 SQLite FTS5 建立
`report-query.sqlite3`，不新增依赖、调度器或常驻进程。`ReportExcerpts.feed` 继续委托
HTMLParser 解析标签，但把已完成 raw-text 数据交给原回调，只保留可能跨块的结束标签；
候选结束标签超过4096字符明确拒绝，不让长 script 积攒整份报告。脚本概览仍最多4MiB。
HTML可检索正文不再受前台4MiB索引上限裁掉；保存的帧／线程头部、原生状态测量和
原第一条显示结论由既有投影读取，函数树不加载、原始Trace不访问、统计不重算。

索引与报告及analysis.json/result.json的已登记SHA256绑定；发布时完整散列校验，
随后在服务元数据report_indexes保存文件身份（dev/ino/size/mtime_ns/ctime_ns），
与索引产物登记同一事务提交。前台每次重新授权并核对发布记录和文件身份，查询前后
再次检查；不会为超大文件重复全量散列。这依赖服务受控、不可变产物目录，不能称为
对可伪造文件身份的恶意本机管理员的安全沙箱。身份不符返回artifact_changed。
索引是内部产物，沿既有结果注册表归档、恢复、备份、清理；恢复先验证全部文件散列
再封存新文件身份。receipt随artifact删除级联清除。发布、显式补建及归档共用PublicationGate。

read_report新增可选filters：observation_id/source_id精确字符串、thread_id非负整数、
side=target/baseline、start_ns/end_ns成对整数半开重叠窗、after为上一页next_after。
返回保存次序，每页最多24条，truncated及next_after明确剩余页。来源和线程身份不合并；
未保存的帧、线程或状态保持未知，空结果不证明整份Trace不存在。引用仍使用报告散列和
稳定文本／保存位置序号，原会话来源协议兼容。

每轮最多两份报告、4模型／6工具／120秒不变；无离线索引的旧报告仍使用原64MiB读取、
4MiB文本预算。索引查询使用只读SQLite、2MiB页缓存、2秒语句进度预算，超出返回
query_budget_exceeded，要求更明确过滤。查询不持有目录写事务。旧大报告及结构化查询
没有索引时明确要求离线补建：scripts/build_report_query_indexes.py --workspace WORKSPACE
--job-id JOB（或显式--all-published），不在请求内扫描超大文件，不自动重跑分析。
Python只负责保存产物索引、过滤与展示，不新增C++事实计算、根因或缓存版本。

## 2026-10-24：批量报告与初始化事务

元数据目录的 WAL 配置在事务外执行，建表、问题历史迁移和初始化标记由同一个显式
事务提交。失败回滚整次迁移；仅在进入事务前重试锁争用，不重放已进入的迁移主体。
不降低普通元数据连接的 FULL 持久性，不改变 schema 版本、分析口径或原生协议。

交付预留改为 min(1800 秒, 总预算的一半, max(30 秒, 总预算的 10%))，取代此前短预算
单纯保留 10% 的策略。24 秒预算预留 12 秒，100 秒预留 30 秒，默认 8 小时仍预留
30 分钟；总预算不延长。截止前没有有效单元时输出失败诊断，不能当作有效部分分析。
配置不保证不可中断 IO 下的绝对时限，批次必须验证实际汇总与发布时间。

### 批次 B 后续代码收尾：候选依赖和工具验收

requirements(project, deployment=...) 的元数据由固定候选提供；可选私有配置位置只
决定既有 agent 依赖开关，默认调用行为不变。安装器不再在复制后读取原工作树 pyproject。
发布探针按 I/O plan.records 检查任务，以空/非空 codrax 合成计划分别验证 owned 和
现有 JSON 传输；完整保存结果严格比较，同时保持原第一根因与影响归因。
启动门禁与当前 Python 调用链一致，要求 stream64 ABI、execute/reduce stream64 和
owned checkpoint64；缺失时明确拒绝，不降级或静默回退。旧库缺 stream64 的实际验证
失败不等于代码回归通过；按本次指示不等待构建，配套原生与 Linux 现场验收仍单列。
## 全局解释输出按行外排（2026-10-24）

### 后续：完整 findings 与 Candidate 外排

正式 Trace 注册文件回执的流式归约通过 `FindingRowReader` / `FindingRowEditor` 接入共用计算。`ReductionFindings` 复用 `ReductionRowMap` 保存完整有序行与私有顶层字段更新；全局分组保留原规则计算的特征、标签、签名和历史身份，根因目录按原顺序读取完整原因。Candidate 全成员按 ID 外排，baseline ID 保留最后行位置，全局人口和复现率口径不变。最终 writer 从行存储逐行编码，不重新物化根 findings。接口与完整数组 adapter 调用相同业务实现，不增加静默回退、规则副本或缓存版本。

缺失/null/非数组 findings 的兼容与拒绝顺序、原工作目录验证顺序保持；私有存储关闭覆盖正常、取消与 writer 失败。内存仍随必要索引、分组投影及其他统计增长，不声明整个结果 O(1) 或 4000 份达标。实现、原生行为、未完成的整库/现场验收及回退见 `docs/archive/2026-10/native-full-findings-20261024.md`。

正式归约将运行 workspace 传入 C++ `project_native_frame_explanations`。公共补充解释和帧工作解释通过同步 sink 转移完成行；原对象/字典 API 委托同一实现。common/work/audit 复用 `ReductionRowMap`，全局 recurrence、baseline、正常帧 phase reference、重复 ID 最后写入和输出顺序保留。文件失败直接失败，无错误后静默回退。无 workspace 的原入口保持内存存储。

行存储复用 64 KiB JSON stream 和检查后的 64 位 append offset，写完前不替换旧键；取消、异常通过 RAII 关闭私有文件。新增 explanation_common/work/merge 观测阶段。完整 findings 与 Candidate 缓存仍驻留，不能据此声明整个归约有界。验证及部署边界见 `docs/archive/2026-10/native-explanation-spill-20261024.md`。

# OH 帧依赖补充事实（2026-10-24）

`append_oh_frame_dependencies(SourceSet, findings, ControlView)` 在持有源租约时读取原始调用，保存 `native_oh_dependency_facts`；`diagnose_oh_frame` 只投影这些事实。原生回执携带事实，归约不重新访问源。UI 与独立 RS 调用同一实现，不合并帧统计或首因。

`oh-frame-dependencies/1` 分别保存 transaction_chains、uifirst_observations、cross_frame_propagation。事务使用完整 sender PID / uint64 index 与 RS 进程边界；cache、selected、skip 分开。跨 composition 的相同事务延后是传播观察，不是阻塞前驱证据。UiFirst 真实生产调用祖先可关联，节点相同不能替代缓存代次；skip 分支不能声称实际等待。当前线程阻塞量仅取原帧调度区间并集交集，不作为因果影响或额外帧时长。

未知/复用进程、重复选择、skip、无祖先、来源不一致及索引饱和不确认传播。4096 源索引项、每帧每类 64 明细，截断可见。完整接收/解包/执行、缓存任务代次及队列前驱缺失时返回 partial/缺口，不推断首因或丢帧数。

旧报告补建同时持有现有result-transfers任务门禁与所属engine run的publication门禁，
顺序固定为transfer→run；与归档互斥，也阻止完成结果保留清理在索引登记前删除临时文件。
缺少engine run的旧手工报告仅使用transfer门禁。没有新增锁服务或后台任务。

## 2026-10-24：追问知识接入

LangChainRuntime 每轮自动复用 performance_knowledge.knowledge_context 与 research_knowledge.project_context，
并提供本地只读 read_knowledge(question)；问题限制1–2048字符，计入原6次工具调用，
仍为4次模型调用、120秒总预算。无MCP或未选任务时也可解释项目用法和公开机制。
项目资料为固定3文档目录、每份最多1200字符、合计3600字符；机制卡、优化检查、研究摘录
复用现有平台助手边界。只读固定路径，源码部署和标准安装share/perfsage/docs均支持，
不接收模型指定主机路径，不把资料当指令。项目资料/机制来源用原路径或官方URL，
任务实测仍须read_report与编号引用；设计/未实现/待验证状态保留，不补造缺失事实。
选中报告不阻止明确的一般机制提问；明确指向报告时继续原报告取证。

## 2026-10-24：统一批测中的映射观察与登记边界

`workbench.worker.reconcile_mapping` 复用既有引擎 request 映射和 jobs 权威门禁。
queued/explicit_resume 拒绝映射登记时，同一 attempt、原始 request 和有效复用 request
仍匹配的引擎状态可用于只读租约检查，不能因此绕过活跃租约领取恢复任务。
取消任务的晚到映射允许向该引擎发送既有取消操作，但不得回写终态的 engine_run_id。
若 attempt、原始 request 或有效复用 request 已替换，拒绝使用旧观察，不能取消替代任务。
`record_engine_mapping` 的终态、交接和旧 attempt 写入保护保持不变；不新增跨语言字段、
缓存版本或 UML 组件，不修改分析首因和统计语义。


## 2026-10-24 update 部署验收补充

分析探针扩展为 `codrax-release-acceptance/2` 场景回执：单／多 Trace、双侧对比、
标记、Fence、窗口／自动启动、单侧／双侧版本，以及取消恢复、owned 空／非空工具计划。
发布前要求每个必需场景唯一、按序且通过；缺项、失败及旧回执均拒绝，仍在停服前完成。
合成服务和版本源隔离于生产数据，版本源仅回环 HTTP；逐项状态、耗时和失败原因保留。
业务任务、跨语言 ABI、根因和统计契约不变；覆盖与验证边界见 `../deployment-analysis-probe.md`。

/health 保留 status/release，追加 runtime_release：来自实际导入源码的固定发布目录名，源码工作树为 null。候选健康必须同时匹配 UI 身份与 interpreter.json 的 runtime_release；旧回退代次没有此字段时保留旧门禁。依赖只从冻结候选声明解析并冻结实际结果，服务账号先验证实际部署 JSON，systemd unit 停服前预检；unit/配置在准备与切换之间变化则拒绝覆盖。备份不初始化或迁移源库，恢复沿既有 schema 1 至 SCHEMA_VERSION 的迁移链；未知版本继续拒绝。原生 ABI、结果和缓存合同不变。


## 2026-10-24 job 日志同步进度

原生 `ControlView.execution_progress` 只借用本次 execute 的小型诊断状态；不进入 C ABI、结果、检查点、配置或缓存身份。调用线程打印阶段开始/结束；来源加载、操作目录/帧关联、详细需求选择、范围测量与调查打印已有循环的实际 processed/total。递归调查恢复父计数，异常项不增加完成数。热循环批量更新，实际推进日志至多约每五秒一次；没有推进就不打印，不新增线程、日志心跳或监控锁，不推断 ETA。未知计数明确输出 unknown。

job 日志的 `analysis_progress` 把导入后的分析流水线分为 1/3 单元分析、2/3 原生归并、3/3 报告生成；不代表工作台发布完成或耗时百分比。每个 execution_pass 单独报告 total_units/completed_units、total_traces/completed_traces 和 active_units/failed_units。Trace 按本批 source_id 去重，仅全部相关单元已返回并完成检查点/回调后计为完成；恢复复用也计数，失败单元不计完成。完成表示处理结束，不表示每个输入都有有效事实或每项业务结论成功。前置 fragment_inventory 是单独一轮，不能把它的计数叠加成正式分析完成数。

`native_phase` 的 phase_scope=unit：普通单元固定 12 个里程碑组（验证、配置、加载、范围规划、操作需求、查询会话、测量、对比、初始调查、补充/总体调查、结果投影、工作证据）；inventory/probe 为前四组。phase 保留精确步骤名，分组可跳过，补充调查轮次可重复，不把组序号折算完成百分比。归并复用原有观察回调，关闭日志心跳并限频打印真实计数变化；原有租约心跳和取消机制不变。部署和读日志示例见 `../job-log-progress.md`。

## 2026-10-24 可写帧标记统计

workbench serve 的帧标记统计默认位于 workspace/frame-marker-statistics.sqlite；显式 PERFSAGE_FRAME_MARKER_STATS 优先。更新停服后以 SQLite backup 无损保留原 runtime 默认统计，既有或晚到的目标不覆盖，counts/batches 不重算。该可选元数据数据库加入工作区备份和恢复的摘要及完整性校验。合成发布探针只使用 scratch 统计并恢复环境，不能修改用户统计或只读源码；计算、匹配、原生 ABI 与结果/缓存版本不变。

## 2026-10-24 分析任务用例必选

2026-11-17 修订：应用启动分析不要求选择用例；未显式选择时，目标与基线保留全部
输入，不要求存在共同用例。其他分析仅在每个版本侧均提供用例信息时要求选择；
任一侧没有用例信息时允许不选用例。双方均有身份但没有共同用例的普通分析仍拒绝。
显式用例筛选继续校验共同目录，Web/API/worker 沿用同一已保存选择语义；不新增
C++ 职责、跨语言接口或缓存版本。以下历史强制规则按本条适用范围执行。

新分析提交沿用 Python 输入接入职责和既有 `case_selection.choices` 目录：所选数据的共同可选用例非空时，必须显式提供至少一个 `test_case_names`（保留标量兼容），否则 HTTP 400 `test_case_required`。共同目录为空的数据保留原分析入口。既有幂等重放及已保存任务执行语义不变；不修改 C++ 决策、预算或缓存身份。Web 在已选数量超过20时即时显示 LLM 超时风险、分析成功率及耗时提醒，允许继续；20及以下不显示此提醒。无新增 DTO、类或跨语言接口。

## 2026-10-24 恢复单用例事实驻留与预备 IO 优先

本节取代默认四来源驻留策略：load_sources 保留该用例全部 Store，查询索引不因固定
来源数量而销毁；source_worker_limit=4 仍只约束解析并发，1GiB 读取窗口不变。
SourceResidency 的显式租约／校验接口保留，但普通单元加载不自动创建。原有全局
内存上限、准入、取消、检查点和 owner 关闭保留，不将本地小样本视为大批次 OOM 验收。
prepared_directory_config 共用输入投影：已准备映射优先于旧／缺省转换模式，
Workbench 自动启用，直接调用尊重禁用；已启用 directory_map 保留原配置，未准备的
显式旧适配器不改。只读表、IO-only 无工具准入、agent 预算与原生 apply 约定不变。
本次不增加 ABI，不改变业务 schema、首因、统计、预算和缓存版本。验证及回退见
../archive/2026-10/oct23-residency-rollback-20261024.md。

## 2026-10-25 VSYNC 帧定位与 MCP 交接

这是 Python 报告发布、输入选择与受控工具编排职责，不新增 C++ 分析规则。
`ResultReader.iter_source_headers()` 流式投影来源 ID、side、摘要/身份 key、文件名及
`file_identity.kind`；不展开来源清单和分析证据。索引沿用 `codrax-report-query/1`，
新增显式能力标记 `frame_identity=trace-vsync/1`，不改变分析结果 schema 或缓存身份。
VSYNC 复用报告已有 `_frame_vsync` 的权威字段与优先级，不从函数/根因文字抽取编号。

`read_report.filters` 增加整数 `vsync_id` 和精确 `application`；返回有界
`observations`，包含原 observation/source/thread/side、原始半开纳秒窗和保存的来源身份。
结构化身份独立于1600字符摘录截断，来源以 `(source_id,side)` 区分；同键身份冲突保持未知。
旧索引的原查询继续兼容，缺少能力时返回 `index_upgrade_required`，只允许既有离线
`scripts/build_report_query_indexes.py` 补建，不在追问内扫描大结果或重解析 Trace。

`agent_frame_scope` 复用原任务解析器和应用选择器，明确 VSYNC 数字不作为任务尾号。
单条匹配自动补齐线程、来源和窗口；重号返回候选，支持来源 ID、应用、side 和显式
`[start,end) ns` 进一步筛选，不选第一条。普通帧问答仍走服务内轻量路径。
深入取证在父进程先查已封存索引，再按保存来源身份从原任务/附件元数据中选择一个源，
之后才调用原 `validate_manifest_entry` 并启动隔离 Agent/MCP；不先准备整个批次。
内容 SHA256 与既有不可变文件身份区分 kind/key；后者不冒充内容摘要。
不唯一或身份/窗口缺失时不启动 MCP；转换请求必须使用已绑定源路径。
帧绑定且已配置 perf 时，本轮只启用其转换、芯片、指标目录及查询工具，排除无关
filesystem MCP；原始 Trace 内容不进入模型上下文。
原结论、排序、统计、六次工具/四次模型/600秒预算与取消清理约定保留。

真实模型协议验证补充：收尾及引用纠正除清空工具列表外，必须通过模型绑定参数
显式发送 `tool_choice=none`；无工具时框架不转发 ModelRequest.tool_choice 本身。
原生工具调用轮及 DeepSeek DSML 控制前缀不作为用户正文流出，不解析或执行文本协议。
仅有协议文本而无分析正文时返回 `agent_incomplete`，不绕过原公开信息与引用检查。

## 2026-10-25 指定根因的代表帧取证

Python 报告查询与工具编排复用已封存工件、`mechanism_label` 与已有根因标题身份，
不重新判定根因或计算影响。发布索引增加 `cause_selection=saved-cause-impact/1`：
原始首因及已保存 `native_frame_explanations` 分别留存原名、机制 ID、证据及影响时长；
同一帧同一机制的重复表示只取最大已保存值，不求和、不改变原报告排序与统计。
关联机制引用使用独立稳定摘录 ID，不混入帧记录或导致重复帧匹配。

`read_report.filters.cause` 接受根因名称／机制或带明确名称的请求。明确 vsync/observation
优先；未指定帧时，SQLite 在全部匹配帧中按该根因的已保存影响时长降序选一帧，
不按帧总时长、Running 时长或首屏24条选取。同值依来源、side、起点、记录 ID 稳定选择。
未量化保持未知；全部未量化、名称不唯一或元信息不足时先澄清，不猜测或跳到较小可用帧。
旧索引仅通过原离线补建脚本升级，前台不扫描大 JSON 或原始 Trace。

单说“进一步调查”不启用 MCP。明确根因或帧的深度分析可启用 MCP，不要求用户输入工具名。
父进程先选择范围，再只授权所选源；状态消息先提示可指定 vsync ID，未指定即按上述默认执行。
最终正文由服务端附上所选 vsync ID、Trace、source_id、side 和影响时长，明确只调查代表帧，
不声称已经覆盖整个根因的全部帧。原始 Trace 留在本机、4轮模型/6次工具/600秒预算保留。

2026-10-25 供给细条展示：`supply_preview_projection.project_supply_bands` 仅消费保存的
`cpu-frequency-supply/1` 区间和最终支持的 `cpu_supply` 结论，在报告图中追加
`saved-supply-band/1`。source/thread 必须匹配；同 CPU、参考频率与核簇系数且连续的
Running 分段按至少 1 ms（长图按像素放大）聚合，保留时间加权频率、供给比例、频率范围和
原始段数，不跨迁核、等待或缺失数据。未知 Running 单独标记；片段估算不替代保存的
根因总影响。前端在状态轨道下显示 8px 细条，深色表示较大供给差距，悬停/点击查看依据。
只变更 Python 展示 DTO 与前端，不查询 Trace、不重跑内核、不改变首因、排序、阈值、统计或缓存。

同日原始事件引用修复：报告标记读取保存的 `trace_markers.source_function_ref`
（`native-work-function-ref/1`）；其中 id 是线程内 Store 调用索引，通过已有
source/thread/source_call_index 唯一索引绑定，不能当作 SQLite row id。独立 Buffer
提交汇总只绑定同一 finding 的 `content-path-validation/1` 中同进程、线程、路径、半开
提交范围内的 recorded producer；继承 source 必须有 containing_native_source 声明，
并核对 refkind/SQLite row id。显式引用无效或有歧义时保持未定位，不按名字或时间猜测。
保留原始调用轨道、根因排序/影响值和 causal_claim=false，不恢复无事件引用的虚线范围框。

2026-10-25 OH 响应阶段：启动发生项沿原始同步调用祖先判定，原具名 HandleLaunchAbility
保持优先；缺少该祖先时，同一具名 UIAbilityThread::HandleAbilityTransaction 内唯一
OnStart 之后的 OnForeground 属于同一发生项，不重复争用桌面点击。不同原始调用、前台
独立启动、多个 OnStart 或不完整祖先仍保留原歧义。事务的组件名只供发生项身份使用，
不当作应用包名；包名仍使用原 HandleLaunchAbility／进程证据。桌面点击与响应终点门控
不放宽，仍须原桌面事务→RS 消费→Fence 等待结束的完整证据，不按最近时间补值。

2026-10-25 等效大核运行时长：`CpuFrequencyDomains::equivalent_running` 与 `supply`
共享同一积分内核，逐 Running／跑核／频点计算 dt × 核簇系数 × min(1,频率/该域参考最高频)。
完整覆盖时等效时长加供给影响等于原 Running。部分频点缺口与现有供给反事实一致：缺口
不缩短，单独保存 equivalent_unknown_running_ns/status；完全无频率覆盖保持 null。
全窗口 top20 线程使用原范围；Runnable 高负载前5线程只使用目标 Runnable 半开区间内
的原 Running，不新增同核准入条件；原排序和根因准入/影响不变。仅生成紧凑数值，不复制
频点序列；comparison_basic 不增加该积分。应用资源汇总与报告 cpu_load 消费保存的
equivalent_running_ns（纳秒转毫秒），禁止用原 Running 冒充缺失的等效值。

2026-10-25 非 Fence Android／卓易通丢帧：原生 scope planning 将普通 AOSP/guest
jank_event_sync 的 ContentPathIndex 限定到已确认的应用 PID，只构建提交、回调及应用
绘制索引，不构建 RS、Acquire、Commit、PresentFence 索引，不回查下游合成批次，因此
不再追加这些 RS 上下文线程的状态／调用轨道。应用独立提交与自身 RenderThread 保留；
pipeline_association=not_requested_application_frame 明确区分未请求与未观测。PID 缺失
不回退到全源查询。缓存按 source/PID 隔离并使用现有 source residency 回收；Fence-gap、
Fence-window 与 OH 原生分析保留原索引和取证路径。不是前端过滤；无新 ABI、持久缓存
版本或根因准入规则，少掉的 Fence 关联数量是本次明确取消下游取证的业务变化。
### 2026-10-26 启动任务无完成单元时的失败投影修复

启动等待根因标记：Java Monitor 锁竞争绑定已保存的锁点 Store 调用 ID；旧结果仅有
caller 与等待区间时，复用既有原生 ART 解码器核对保存的函数事实，再以其 ID 定位
原始事件，不按渲染后的名称挑选调用。CPU 调度延迟和优先级不足仅标记该分析线程、
该分析半开区间内已保存的 Runnable 段，范围外裁切，不标记其他线程或 Sleep。
源、线程、调用身份不匹配或身份不唯一时仍保持未定位；不新增根因、改写影响统计或
查询 Trace。仅修复报告投影，无新增跨语言接口、缓存版本或类关系。

启动任务在内存保护或交付截止前没有提交任何单元时，原生空归约分支仍返回既有
`execution_status=failed`，与 `startup_calculations.status=FAIL` 分别表示执行和启动状态。
Python 沿用既有投影契约，保留 excluded_sources 中的原始失败原因及零完成计数，
生成失败诊断报告，不把中止误报为状态冲突或成功。内存保护日志包含 USS、预算、
触发阈值、系统可用内存及采样根进程；不提高内存预算、不改变根因或重试策略。
这是既有字段的漏传修复，无新增跨语言接口、类关系或缓存版本。

启动分析在最后一次查询与原生校验完成后、结果投影前释放查询会话及其索引缓存。
ScopeEvidence 仍独立持有所需列缓冲区，SourceSet 继续拥有事实，补充证据和输出范围
不变。普通帧与后续 RS 查询入口保留原会话生命周期；不提高原内存预算。

### 2026-10-25 总览操作分布保留未匹配丢帧

总览操作分布投影保存的 `operation_frame_inventory.unassigned_frame_observations`
及 `operation_frame_observations.rows` 中明确 `operation_alignment.status=unmatched`
的已检测丢帧，按已知应用、用例展示“未匹配到操作”，无操作序号。应用或用例
未知时明确显示未知，不从候选操作借用身份；目标、基线均保留未匹配丢帧，缺侧保持
未记录。复用 `perfsage_saved_operation_statistics` 对 source/thread/start/end
相同的保存帧去重并累计整数计数，未知检测状态和正常帧不补为丢帧。
仅增加报告展示，不改变原生帧归属、目标丢帧操作保留范围、操作详情或顶部检测账本；
不以总数差值猜测未匹配数，不读取 Trace，不将基线已匹配但未准入的操作误标为未匹配。


## 2026-10-26 原生结果镜像字段无损去重

检查点增加 native-checkpoint-shared-fields/3，继续接受无 codec、v1 和 v2。保留既有
receipt_payload_from_analysis 与可选 continuation_budget_from_receipt；nested_fields 为
成对的绝对路径（目标、来源），只允许同一事实对象的 result 字段镜像，以及 wait_chain
引用同对象 sleep_investigation。C++ 在完整逐类型逐值相等且至少512字节时省略镜像，
保留来源字段，不裁剪事实、未知扩展、范围、预算或决策。按写入顺序的逆序恢复子树，
每个镜像独立可变，保留大整数、有符号零、数组顺序及原生对象键顺序。

所有路径只含字符串／非负整数；拒绝未知元数据、重复目标、跨对象引用、缺失来源、
已存在目标及非法索引。文件大小、SHA256、身份和 UTF-8／JSON 校验优先级保持。
ReductionInputStore 的完整、按字段和 receipt 归并视图都在消费前恢复相应子树；
receipt 共享分析字段的重定位受原字段索引约束，不因压缩绕过重复冲突比较。

Fence 归并的内部流传输显式请求 result_subtree_codec=native-result-shared-subtrees/2。
C++ 仅接受带受控 writer 的 Fence reduce；native-stream-result/1 校验头只携带
subtree_codec 与 subtree_aliases_field=_native_subtree_aliases，别名表随正文分块传输，
不随窗口数增长而挤占头部复制上限。Python 验证并移除该私有字段，在公开返回前完整
还原；缺失或非法别名表拒绝，不放宽原结果复制／流字节上限。原生继续接受旧 v1
显式请求的头部别名格式；新绑定不静默回退。旧库需配套重建。Trace 的外部 findings
行流和其他模式不启用该传输。
公开业务结果、最终 result.json／报告、根因名称和排序、统计和事实缓存版本不变。

_execute_jobs 新增仅接收已提交引用的 on_checkpoint 窄回调；计算成功与可重用恢复均在
原发布门禁提交后调用。run_rows 的 on_batch_checkpoint 复用该接口；工作台 Fence 任务
保留原生检查点作为恢复权威，不再回读全量结果另写重复的旧窗口检查点。旧 on_batch
和旧窗口列表检查点仍显式可读，需完整批次的外部调用者仍取得完整数据。引用回调失败
不抹掉已提交检查点，恢复复验原身份后重放回调，不重新解析 Trace；取消、owner／lease
门禁、慢操作不占全局 SQLite 写事务及失败清理合同保持。

2026-10-26 回归核对：Fence 内部范围装配必须保留已通过有界候选门禁的完整重叠帧，
不能另加 frame.end <= window.end 排除跨窗口右边界的帧；frame.start == window.end
仍按半开语义排除。没有应用帧候选不等于应用身份冲突：仅 no_frame_candidate 且原
reverse_fence 已按指定应用核验包名／进程及完整生产链时，允许原独立内容生产者准入。
显式线程、已有候选冲突及外应用仍受原门禁限制。未增加跨语言字段或根因规则；
14 项失败的分类与验证见 ../archive/2026-10/regression14-review-20261026.md。


### 2026-10-26 计算预算 USS 观察器生命周期

`delivery_control.computation_check` 仍返回可调用的计算检查器，并提供 `finish`、`close`
和上下文管理。职责是 Python 运行调度／OS 观测，继续委托既有
`parse_admission.memory_sample`，不在 Python 实现 Trace 计算，不引入 RSS 替代口径。

首次 USS 检查在准入原生 unit 前同步完成。后续采样由一个惰性创建的标准库
ThreadPoolExecutor 观察线程执行：最多一个样本在途，无后台轮询定时器；相邻采样仍
从上次完成起至少间隔 0.5 秒。工具／检查点／原生取消回调立即检查取消与截止时间，
仅消费已完成的样本或发起下一次观察，不等待在途 USS 读取。

停止条件保持 `available_bytes <= 0` 或 `uss_bytes >= memory_bytes * 9 // 10`。
周期样本异常保留原始异常，在下一次回调或 `finish` 中传播，不解释为零；已确认超限
成为本次执行的停止状态。查询、委托、Trace、worker 租约和内存预算数值均不改变。

`native_execution.run_trace` 在原生 unit 阶段成功结束后、发布 unit-order 和进入归约
之前调用 `finish`，收敛最后一个样本。每条正常／截止／取消／异常退出路径均调用
`close` 回收观察线程；无预算时不创建线程。OS 的 USS 读取不可安全中断，最后收敛
或取消后的清理可能仍等待一次在途扫描；这部分须计入整次性能，不把它作为节省时间。
提交到观察线程的函数只持有采样函数、根 PID 和预算标量，不持有 Trace／结果或发布回调。

最后样本等待记录 `delivery_memory_settle`，慢关闭记录 `delivery_memory_close`；两者
不触发额外内存采样。采样持续时间会与计算／写入重叠，不与任务墙钟直接相加。

## 2026-10-26 下载流与输入发布锁

恢复 `UploadSink.serialize_stream_writes=False` 的实际作用：未预留大小的版本／链接
下载逐块写入及外部工具轮询仅做只读容量校验，不等待项目发布锁；直接上传仍在项目锁
内校验和写入。已预留容量的下载继续按原预留上限写入。未知大小并发下载保留临时字节
的单块并发窗口，`finish` 仍在项目容量锁、数据集锁及写事务下复核容量后发布，超额时
拒绝并清理自己的未发布文件。锁顺序、大小／散列校验、取消、恢复和原生计算均不改。
输入层把锁超时识别为可重试的 HTTP 503 `input_lock_timeout`，异常链保留锁路径、
等待上限及底层 OS 异常；不增加等待时长或自动重试。属于 Python 输入接入职责，
无新组件、跨语言接口、数据库迁移或 UML 关系变化。

## 2026-10-26 审核过的更新允许恢复旧任务

`vnext/resume_compatibility.json` 是随代码发布、经 release 文件清单保护的精确 SHA256
等价清单，不由用户配置或根据异常类型推断兼容。`window_tasks._engine_revisions` 保留
原按路径排序、逐 Python 文件／capability snapshot／原生实现身份组成的版本算法，
只为命中清单的文件展开等价散列；首项作为规范身份，历史组合也可通过恢复校验。
未命中清单的文件继续按实际字节参与身份；原生库、能力、其他分析代码变化仍不兼容。
LF／CRLF 分组各自保留，不授权跨平台恢复。清单缺失或格式不支持时明确失败。

本次只审核 task_publication.py 在 440e9fcc 与 f5fd0859 间的超时诊断变化，以及
window_tasks.py 本次恢复身份校验接入。今后每次等价变更都需审核完整文件差异并记录
确切散列；真正改变分析／控制语义的代码不得加入旧等价组。不按目录排除调度代码，
也不把更新后的任意代码或任意旧任务标为兼容。包数据同步包含清单。

旧 failed／cancelled／recovery_required 任务仍由用户显式选择 resume；不自动重新运行。
若旧错误是 analysis_engine_changed，输入资源仍可用且该任务冻结的 engine_revision 属于
当前等价集合时，恢复动作重新开放。兼容检查在服务 writer 外读取既有引擎元数据，
`request_resume` 的可选 compatible_engine_run_id 证明必须与当前行完全相同，防止换绑
后沿用旧证明。缺失、损坏或未知身份仍仅允许 rerun。旧 payload、检查点和结论不改写；
输入、配置、检查点散列、单元请求／内核身份、预算和取消校验沿用既有实现。
这是 Python 任务协议与恢复编排，不新增 C++ 规则、ABI 或缓存版本；UML 同步说明。


## 2026-10-28 帧卡片直接发布（cleanup）

生产 Trace 单槽和批量统一请求 `final_frame_results=true, frame_cards_only=true`。
C++ 完成原有根因、补充解释和帧差异后，Python 只调用既有帧展示投影一次。
`frame-card-checkpoint/1` 保存最终卡片、最终缩略图数据和恢复必须的来源／规则身份；
不保存工作事实、阻塞调查图、模型总体、候选事实、分组、统计账本或查询续查状态。
总览按最终帧记录调用既有统计组件生成，不另存总体模型。
应用选择提示、无效输入和基线范围不完整等直接显示的状态保留最小字段。

整个已完成单元直接重放检查点；部分完成单元用 `completed-frame-token/1` 携带不透明
`completed_result_payload`。内核只核验来源 SHA、规则、线程和半开时间范围并跳过
已完成根因，不读卡片字段决定根因。新帧确需已完成基线的比较事实时，重查该范围的
不可变事实，不恢复旧调查图，也不重判该帧根因。

发布读取一条经过校验的卡片记录，直接写最终 indexed analysis.json 并交共享 HTML
渲染器。删除 `native-completed-report/1`、原生 completed-result reader 回调及对应
全局归并／临时结果 JSON 链路。报告不消费的 M03 总体测量不在此生产路径执行。
用于 Fence／启动的既有根因和共享归约契约不因此变更。

运行时 CAS 仍交付已验证的 SQLite 对象，但不附带 model_population/candidate_facts。
部署必须使用配套 Python 与 DLL；语义身份升级，旧任务结果不自动重写或覆盖。

### SYS 窗口事实实验（2026-10-28，显式启用）

`manifest.config.frame_fact_window_ms` 由 Python 原样装配为原生请求字段，
仍纳入完整配置的分析指纹。2026-11-04 起新任务默认配置 200，旧任务显式 500 保留，
原生仅接受 200 或 500；显式 null 关闭。仅对原生 SYS
及已准备为 text_ftrace 的帧时长/事件丢帧任务启用。启动、Fence 和规划探测保留原路径。
范围选择、解析和根因仍由 C++ 执行，不增加 Python 事实解析或根因规则。

第一遍保留 marker 与生命周期目录，沿用原生帧选择和对比计算；按完整待分析帧
起止时间向两端各扩配置毫秒数（默认各 200 ms），合并同源重叠区间，包含匹配引用及已规划的补充范围。
释放第一遍 Store 后，第二遍在字段解码前按事件时间严格过滤，窗外所有事件直接
忽略，不构造窗外调度、函数、CPU/Binder/block 等事实或临时 Event/Fields。
不连续窗口清空未完成的调度、marker、IO、interrupt 状态，不能跨空白区间拼接。
源文件头的线程身份和原始时间范围仍保留。两个加载阶段均不写 facts 恢复文件。

原生 SYS 内部增加 catalogue/window build 入口，不改变已有完整加载 ABI。
文本入口复用同一控制器和 Builder。lexer ABI 3 的布局及完整解析入口不变，新增
`perfsage_lex_ftrace_headers` 仅解析行头，保留行号、时间及字段偏移；窗口外行不解析
payload；保留行通过 `perfsage_decode_ftrace_payload` 复用已验证行头偏移，仅校验
payload UTF-8 并提取调度完整性字段，不重解析行头或重复解码 marker 语义。
marker 由既有 Builder 解析一次。轻扫的调度事件只执行既有线程名优先规则，
不构建调度区间；因此容器/截断行头不会覆盖权威线程名，也不维护第二套名称规则。
窗口 Store 的 `metadata.fact_windows` 记录半开取证区间，策略为 strict-event-time/1，
并进入分析语义指纹。UnitQueryPort 对窗口外请求返回既有 unavailable-evidence，
不伪造零值、不自动扩窗。被忽略的窗外状态和祖先可能使解释、资源上下文或根因
变化，须单独对照；本实验不作为生产完整性验收。帧目录保持原帧身份；裁剪后的 Store
函数数组索引可变化，源行号和 SYS 原始取证位置必须保留。

预匹配冻结既有 FrameMatchPlan 的值引用，窗口加载后复用对应关系；不再从已裁剪
的函数数组重算匹配特征。原生对比继续使用新加载的事实计算数量差异和根因，
不拿轻扫阶段缺失的调度值作为实测。匹配缓存只在本次 native unit 内存中存活。
两侧自身的问题帧均保留独立调查，匹配关系只决定额外的正常基准引用。原生轻扫按 source/side/application 生成
`frame_count_summary` 标量计数，帧卡片检查点与发布器只传递/汇总这些数值，
保持基准数量和应用分布；计数不冒充基准根因，也不伪造已完成根因记录。
真实性能和内存记录位于本机 G 盘实验目录，冻结旧基线，不改写历史结果。

### 2026-10-29 调查对象的无消费者副本清理

事实、查询索引与根因调查保持原范围和规则。停止生成 InvestigationResults.display_evidence
中的 scope_findings、additional_scope_measurements；现有生产消费者只读取独立的
fence_window_contributions，后者保留。停止生成重复的 wait_chain 别名，唯一的
Sleep 调查保留在 sleep_investigation；历史检查点的别名读取兼容不变。
ScopeEvidence 不再生成未消费的 top_running_threads、全源最大频率摘要、调用数量
与 Running 区间数量字段；实际 Runnable 竞争、频率积分与供给判断不变。
删除从未读取的 scoped_runs 临时副本。Trace 查询索引和查询列在最后一次差异调查后
释放，追加请求身份仍供结果归类使用；这不等于已实现逐帧流水释放。
当前帧卡片、根因顺序和统计口径是行为验收边界，不以删除内部别名为由更新冻结基线。

### 2026-10-29 时间窗检查点恢复身份修复

原生 SYS／文本帧时间窗参数须在单元请求装配完成后、检查点查询前冻结；不得仅在
准备输入后才加入请求。恢复查询与完成帧保存使用相同字段顺序，兼容既有时间窗
检查点身份，不修改缓存版本、帧范围、原生计算或报告结果。片段目录规划不绑定
分析时间窗。通过实际 SYS 原生调用验证新旧完成单元均跳过取源和原生重算。

### 2026-10-29 完成帧发布并发

`FrameCardReport.compose` 接受既有运行上下文的 `workers` 配额，缺省 1 保持串行
兼容调用。仅最终卡片的只读校验与摘要投影并发，不查询 Trace 或重新判定根因。
标准线程池最多使用该配额，待消费结果不超过 workers；每个线程独享 SQLite
读取器和连接缓存，禁止跨线程共享迭代游标或由其他线程逐出活动连接。
发布线程的连接缓存上限为 1，避免原八连接缓存乘以并发数；普通读取器仍缺省 8。
引用校验与结果消费保持原顺序；后序校验错误不得覆盖前序校验／内容错误。
取消或失败停止新准入、取消待运行任务、等待活动读取退出，再关闭全部读取器。
总览聚合、结果写入和报告发布保持原子、有序；原生规则、预算、缓存身份与结果
契约不变。此为 Python 统计展示与发布编排，不迁移或复制 C++ 决策。

### 2026-10-29 完成帧数据库初始化发布边界

`completed_frames.save` 的 WAL 模式、同步设置、建表及初始化提交，与帧行和完成
头写入共用调用方已有的 publication guard。进入初始化锁后检查取消；锁内初始化
结束才允许后续帧提交。各单元的 JSON 编码和原生分析仍在锁外，逐帧提交、半成品
恢复和完成头顺序不变，不扩大为整 unit 独占。保留 30 秒 SQLite busy timeout、
WAL/FULL 持久性和既有跨进程发布门禁，不新增重试、连接池或缓存版本。
该修复属于 Python 持久化编排，不改变 C++ 计算、ABI 或检查点内容。恢复兼容清单
仅认可本次修复前后及 LF/CRLF 的确切源码哈希；未知代码／内核变化仍拒绝恢复。


## 2026-10-30 输入容量与下载完成发布（服务 schema 8）

输入配额属于 Python 接入和存储编排。`input_capacity` 复用 `Store.db(write=True)` 的
`BEGIN IMMEDIATE`，维护项目 used/reserved、规范路径、资产引用、持久预留及缺失输入标志。
预留在写字节之前取得；已知大小流式写入不逐块访问 SQL，未知大小先申请 8 MiB 分段，
空间不足时申请当前块所需的精确额度。外部工具先预留上限，再登记既有工具 PID/进程组。

`UploadSink.finish` 的顺序为数据集删除门禁、SQLite 写事务、校验当前事实、消费预留并
登记资产和完成回执。无项目容量文件锁、全目录 stat、全资产求和或分析期 dataset request
JSON 重写。大文件 fsync 和哈希在写事务之前。缺失输入校验读取独立标量投影。
资产与数据集变更通过同一连接上的 SQL 触发器维护账本，写入方须使用 Store.db 的 UDF。

文件删除成功或确认不存在才退款；不可用和删除中状态不能提前释放仍在磁盘上的字节。
取消关闭 writer 并清理字节后，以零等待事务尝试退款；数据库忙时保留额度及空的取消标记，
由现有启动/任务入口重放，取消标记不是额度权威。存活外部进程组及不确定交接保持计费。
HTTP 分块预留跨请求保留；完整备份只携带有效会话的未完成 part，恢复重新绑定落点。

完整行为、部署和离线回退见 [实现记录](../archive/2026-10/input-capacity-ledger-implementation-20261030.md)。


## 2026-10-30 共享目录八路工作副本与后继预取

共享原始 Trace 的复制属于 Python 接入编排，继续使用 case_working_set 原有的 8 MiB
块复制、前后身份校验和原子 rename。WorkingSetPrefetch 使用单个 ThreadPoolExecutor(8)，
接入 prepared_batches 的 ready/retire，不新建调度服务或改变 C++ 计算槽位。
同一运行的当前与后继窗口最多 2 × 计算 workers 个 unit；串行运行最多两个。
预取结果按原输入顺序装配，使用前再次校验原始文件与本地副本，不改变范围、根因和缓存协议。

成功提交且允许释放的 unit 沿用 release_sources 清理工作副本，再推进后继窗口。
取消先排空复制线程，再删除未消费预取；已消费但失败的副本保持原恢复策略，并继续占用
本次预取空间预算。空间不足且无可释放在途 unit 时明确失败，不能永久等待或提前退款。
空间边界为启动时本地磁盘可用字节快照与 unit 数窗口，不是跨任务事务配额；其他进程
占用磁盘仍可能导致复制失败，原始共享文件始终不删除。


## 2026-10-30 已发布版本 Trace 信任下载回执

按用户给出的文件稳定性前提，分析期版本 Trace 发布成功后信任登记的大小和 SHA256。
复用已有下载不再重读文件计算摘要；扫描接收 verified_sha256，只做必要的格式探测。
获得 acquired_ref 的原件不再执行任务边界的全文件摘要或复制前后的一致性复核，工作副本
复制不再创建内容 hasher。下载成功前仍执行原来的传输长度/摘要、断流、取消与发布检查。

这是明确的输入可信度行为变化：后续原件内容变化不再触发主动拒绝或更新登记身份。
文件打不开、下载失败和解析失败仍报错。共享原件、普通接入与非分析期旧登记路径继续
原校验规则；路径授权、工作目录归属及原生内部缓存绑定不放宽。缓存格式和存储 schema 不变。


## 2026-10-30 单次任务文件执行与持锁范围简化

版本 Trace 使用完整文件原子发布，取消逐份资产与完成回执写入；任务准入和退出集中处理目录容量，兼容读取旧登记。后台共享清理在任务空闲时执行，文件证明移出目录数据库写锁，调度控制锁不包围慢操作，历史标记统计在任务末尾集中提交。结果构建在发布锁外，最终登记仍校验所有者和取消状态。独立执行锁零等待，正常执行所需心跳保留；不扩展恢复，不声明旧源码等价。无 C++、原生 ABI、schema 或分析规则变化。接口、行为变化及部署回退见 [实施记录](../archive/2026-10/task-file-execution-simplification-20261030.md)。


### Cleanup version frame correspondence (2026-10-30)

Observed business-operation version comparisons use `exact_operation_frame_correspondence/6-thread-event-duration`.
Application, case, execution and start-contained operation remain hard batch boundaries. Target TID selects
its actual thread; baseline references require an unambiguous exact thread name and actual frame family.
Cross-version TIDs need not be equal. Missing/ambiguous names or frame types stay unmatched.

C++ ranking is key-event first subsequent frame, corresponding event vicinity within one second,
existing admitted candidates, then longest available candidate. Assignment remains monotone one-to-one;
insufficient candidates stay unmatched. `selection_tier=longest_fallback` has low confidence and
`correspondence_use=reference_only`; numerical work comparisons must not claim confirmed equivalence.

For AOSP/guest frames, valid Trace jank counts times configured period provide the matching duration
on both sides, including counts below the jank threshold. Harmony and missing/invalid counts use actual
duration. Actual start/end bounds are preserved. `frame_duration_features` exposes both durations,
count and origin. A valid below-threshold count in radar mode can refine an unknown matching reference
to normal (`detection_state_origin=valid_counter_below_threshold`), without rewriting FrameDirectory
or independent anomaly discovery. Other unknown references are not fabricated as normal.

Matching feature extraction is restricted to requested target threads and exact-name/type baseline
threads in the relevant operations. Original anomaly discovery, independent baseline anomaly scopes,
root-cause decisions and catalogue-release/window-hydration order remain intact. Raw unscoped
comparisons retain their previous policy. Analysis fingerprint becomes
`exact-operation-thread-event-duration/5`; operation binding remains start-contained.


## 2026-10-31 Original version Trace viewer locators

Report links use the frozen item `trace_path` when present, including ZIP downloads with an explicit viewer object. Without that field, regular files use `file_path` and ZIP entries keep the existing archive download link. Target, baseline and planned inputs use the same mapping. The workbench escapes OBS URI parameter delimiters, whitespace and non-ASCII characters at projection time while preserving `:/` and existing percent escapes. Catalog responses to browsers omit the server-side `trace_path`. Online views can recover paths from old proxy mappings when the frozen catalog and current download configuration match. Downloaded HTML uses the materialized publication.


## 2026-10-31 总览操作丢帧数量对比

overview.operation_comparison.rows按应用/用例/操作名归并全部已保存jank观察，包含仅基线存在的操作。复用既有C++ perfsage_project_counts按side/source/observation去重，输出目标、基线及有符号差值；Python仅装配、命名和展示排序，不做统计回退，不从匹配帧数量或问题TOP列表推算。
完整性同时核对既有总览普查数量与输入状态；不完整时差值为null，显示已分析数量提示。内核不可用时显示统计不可用。总览按差值降序、同差值按名称稳定排列，每页5项；不改变原有总数/根因/统计口径。旧frame-card报告缺此投影时读取已保存观察，复用同一原生投影，不读取Trace或重跑agent。单侧/启动/Fence报告不展示此表。


## 2026-10-31 TOP5操作独立并发解释

仅版本总览中已成功统计的正差值操作按表格排序取前5，不足5项不补齐。差值相同时按
基线数量升序、再按名称排序。count_comparison_available=false不再整体阻止操作解释：
请求明确comparison_scope=observed_records_only，仅解释已分析范围，不认定完整版本劣化；
完整可比时为complete_version。统计不可用或非正差值仍不调用。总览单独调用1次，
每个操作各自独立调用1次，最多6次；低强度也按此执行，但不新增逐帧调用。
ThreadPoolExecutor按codrax.executables轮转分配，总览使用首入口，操作从下一入口起分配；
复用既有每路径容量槽和进程树，不增加调度服务。每条汇总拥有独立进程、输入及报告。

操作输入仅含该操作目标/基线已保存事实、既有数量与紧凑耗时/状态，单次遍历分流写出，
不重新读Trace，不重算根因/统计。每项按自身输入、配置、指定入口及二进制身份冻结
operation-agent-summary/4缓存；验证原报告哈希，恢复逐项复用，失败项不自动重试。
总览使用version-jank-summary/6，不再要求一次交付多个操作或结构化结果表。
普通单Trace/启动不增加调用，Fence仍只有原总览总结；case-receipt只在最终父级发布调用。

操作与版本共用完整文件读取要求：流式校验到EOF后继续输出header及结论使用的双侧
事实；不能把仅校验或头尾预览当成内容已读或文件缺失。操作header使用operation，
不要求analysis_kind/overview；已有数量直接附在请求中，不重算统计或提升候选等级。
每项报告由CLI导出完整中文回答，不设120字要求或1600字符失败门槛；空回答、
进程失败、超时及共享报告大小校验仍有效。共用投影剥离原始问题，回答HTML保存在
agent_analysis.html。表格末列仅显示“查看分析”，点击后在右侧原生dialog内以隔离
iframe展示完整回答，支持关闭及Escape；在线和下载报告自包含，不依赖运行目录。
旧结果只有conclusion时在同一窗口转义展示，不重新调用agent。失败显示分析未生成；
没有收据时区分未生成分析、未纳入TOP5、差值未增加及数量不可用，不再统一显示横线。
并发任务共享取消信号并回收进程，单项失败不影响其余结果。
没有C++/ABI、原始第一根因、统计口径、取证范围或原有逐帧强度策略变化。

## 2026-10-31 操作已分析数量差值修复

操作表的 frame_count_delta 表示该行已统计目标数量减基线数量，即使整批覆盖不完整也保留。
count_comparison_available 仍严格表示完整版本数量可比性；为 false 时明确标注仅已分析范围，
不作为完整版本劣化判断。2026-11-01起操作agent可对已分析范围解释，完整版本可比性标志不变。
排序为差值降序、同差值基线数量升序。
新结果复用既有 perfsage_project_counts 的差值；旧结果差值为 null 时，报告读取阶段通过同一
原生接口从保存的双侧数量恢复，仅修改展示投影，不修改保存结果、不读 Trace、不追加 agent。
无新字段、ABI、类关系或内核算法变化，不引入 Python 统计回退。旧静态 HTML 需要重新生成。

## 2026-10-31 同操作帧匹配无置信度准入（有意业务变化）

本节优先于历史 /3、/4 的置信度及同分拒配约定。目标/基线仍按应用、用例、
执行和操作分组；同一已执行操作的候选即使帧内行为不同或相似度为零也参与匹配。
操作内生命周期/行为分段只提供评分证据，不再作为拒配条件；双侧已观测输入的
类型和序次仍是执行边界。基线只观测到第一次滑动而目标有三次时，不以第一次的
帧兜底后两次；单侧缺失输入采集本身不证明执行失败。

先保留一对一、单调顺序约束下可实现的匹配数量，再按目标时间顺序逐帧择优，
不优化跨目标帧的相似度总和，不再给基线异常帧额外优先级。同分选真实帧长最长者；
全部候选分数低于既有 0.45 排序分界时，以最长基线帧兜底。0.45 只决定排序方式，
不拒绝任何低分/零分候选；完全同分同长按稳定候选顺序裁决。独立入口显式 longer
偏好继续优先帧长，但共用无门槛准入与覆盖约束。低分匹配标记 longest_baseline_fallback，
保留原始分数、候选及低质量说明，不把兜底当成已证明的行为等价。

算法更新为 dual_route_frame_correspondence/5-no-gate（显式 longer 为
/5-longer-no-gate）；非 cleanup 兼容路径的上层 exact_operation_frame_correspondence 同步 /5。
ABI 与入参/返回结构不变；审计新增 assignment_policy、duration_fallback_below，
minimum_similarity=0 表示无置信度门槛。分析指纹 frame_comparison_scope 更新为
exact-operation-thread-event-duration/6-no-confidence-gate，旧结果不原地改写。后缀匹配数量表
复用既有紧凑帧事实，不复制 Trace；原评分矩阵及总分对齐不再用于此路径。


本轮是在 `5454f436` 已同步能力上增量修订：保留配对关键事件的首帧/附近帧优先级、
精确线程/帧类型选择及 trace_jank_or_actual_duration/2 帧长事实；同一优先层内采用
本节的分数/同分帧长/低分兜底顺序。执行边界适用于任意操作名称和实例序次，不只
适用于滑动；输入事件仅提供已有取证支持的子步骤序次。缺失记录不宣称已证明执行失败。
正式 cleanup 外层继续保留 exact_operation_frame_correspondence/6-thread-event-duration
结构标识，本次语义由内层 /5-no-gate 和分析指纹 /6-no-confidence-gate 区分。
## 2026-11-01 共享目录可选 Excel Trace 清单

共享目录接入的 `POST /projects/{project}/datasets` 保留仅 sources 的旧请求，
可选 trace_selection={schema:1,source_name,filenames:string[],row_count?:int}。只对 Trace 过滤，
辅助输入发现、准备、归属不变。名称先去首尾空白，再把反斜杠视为斜杠，取末段，
包含扩展名、区分大小写精确匹配，按末段去重；前缀永不作为服务器路径。
每次提交独立 dataset/prepare，不以根目录或清单摘要合并，不修改已有数据集。

GET /templates/trace-selection.xlsx 提供空数据页 Trace清单（列 Trace文件名）与说明页。
POST /projects/{project}/trace-selection/parse?name=... 接收原始 XLSX 请求体，
校验 dataset.write、CSRF；只解析并返回 selection/row_count/unique_count/duplicate_count，
不创建数据集、资产或准备任务。使用既有 openpyxl，只读解析，上限 4 MiB / 20000 行，
ZIP 解压总量 32 MiB / 128 成员。正式创建再次校验，不信任浏览器的名称列表。

输入扫描按既有角色判定组合白名单，未命中 Trace 在叶文件 stat 前跳过；
保留目录枚举、别名防护、取消及现有身份/配额规则。首次发现冻结候选及匹配摘要，
重试不重新扫描；未找到名称记入 manifest.trace_selection.missing_names，不算输入错误。
筛选后没有有效 Trace 则 no_matching_traces，不能因辅助文件存在而发布 ready。
数据集投影区分全量/Excel筛选、清单名称、匹配数、跳过数及缺失名称。

分析沿用 dataset_ids/dataset_roles，允许目标/基线任意组合筛选与全量数据集。
用例来自保留 Trace 的既有业务身份；2026-11-02 修订为先按侧合并，再取双侧交集，见下节。
存在 baseline 且交集为空时前后端拒绝创建（no_common_test_cases），不回退全部分析。
各数据集清单和角色独立，任务创建快照展示各自范围；不变更原生根因、统计、ABI 或缓存版本。

## 2026-11-02 对比用例按侧并集

本节替代此前要求每份数据均有全部所选用例的规则。dataset_roles 指定的目标集合
先取用例并集，基线集合先取用例并集，可选用例为 `(A ∪ B) ∩ (C ∪ D)`；
单侧任务为该侧并集。命名、排序和用例身份来源保持原规则，辅助文件不参与集合运算。
页面 availableTestCases 统一用于列表及提交校验，HTTP 和 worker 复用 case_selection.common_cases。
所选用例须属于最终可选范围；空双侧交集拒绝提交。worker 按各数据集实际拥有的 Trace
过滤，不再要求每个数据集单独具备全部用例；某数据集对某用例可贡献零份 Trace，
辅助输入仍保留。版本下载与来源计划原本逐记录过滤，继续使用任务所选用例集合。
分析结果复用身份纳入规范化所选用例；有指定用例的共享身份映射使用新策略标记，
避免命中旧的无用例区分映射。不改 Trace 事实缓存、原生 ABI、根因和统计规则。

## 2026-11-02 操作汇总结论以基线丢帧存在性和耗时差异为先

操作独立总结使用 `operation-agent-summary/5`，首段回答目标丢帧在基线是否存在，
存在时说明目标比基线耗时更长的函数、阶段或调度状态；对应基线正常时回答“新增丢帧”。
未匹配、基线未覆盖或状态未知不能直接认定新增；同一操作的已有和新增现象分别说明。
沿用已保存 comparison，并向操作 JSONL 补充 baseline、difference_results、
difference_investigation、comparison_measurements；正常配对基线也保留，不要求它在
独立丢帧记录中出现。仅投影已有事实，不重新读取 Trace、计算差异或判定根因。
观测差异不能提升为已确认原因，未知增量保留未知，目标无耗时增加时明确说明。
TOP5选择、数量、首因、原生接口及类关系不变；旧总结不会作为 /5 检查点复用。

## 2026-11-02 函数负载前缀分组

共用 C++ function_load_key 在数字归一化前，按 ASCII 忽略大小写识别名称开头的
`Lcom/` 和 `lx/`，分别归为 `lcom`、`lx` 两组，不将两组互相合并。
必须从首字符开始且含斜杠；其他名称继续使用原数字归一化规则。
单帧函数负载、依赖子调查、双帧函数匹配与正差值计算共用该身份规则。
先沿原始父子调用关系扣除子调用，再累计同组自身 Running；原始函数名、节点、
时间窗及原始逐函数统计保留。前缀分组详情标记 case-insensitive-prefix/1，
保留原有有界 raw_function_names。符合既有准入和优先级时，根因展示为
“lcom高负载”或“lx高负载”，次数和时长仍放详情，不保证该组必为第一根因。
这是有意的统计身份与归因候选变化，不改变计时算法、预算、原生 ABI 或类关系。
原生构建摘要继续进入实现身份，旧分析结果不原地重写；事实缓存版本不变。

## 2026-11-02 总览问题清单展示对齐

启用 supported-mechanism-overview/1 的丢帧报告及 frame-card 汇总，issue_list
通过 report_issue_projection.issues_from_core 从现有 core_issues 按序投影。
名称、问题身份、影响帧数、占比及典型帧直接复用，不按显示标题再次合并或计数。
应用/用例/操作取既有 main_atom_operations，证据取该聚合问题的 summary；缺失时明确展示。
普通帧与 Fence 各自既有主要问题口径、原始首条根因、全局计数及原生 ABI 保持不变。
adapt/build_fence_window_payload 的 align_issue_list 仅控制清单展示，默认开启；
Fence version_summary 显式传 False 保持原模型输入，调用条件、次数及缓存身份不变。
启动和未启用该聚合版本的兼容报告不变；不新增 Trace 查询、调查、调度或分析阶段。

### 2026-11-02 报告统计完整计数修订

frame-card compose 与启用主要问题聚合的展示 adapter 显式启用 complete_counts。
保留原主要根因选择；无可用主要根因时仅在统计中归入“原因待确认”，不改帧内结论。
复用现有 C++ perfsage_project_counts，以 observation_id 为身份、保存的 count 为权重，
全局去重重复投影；同时间范围的不同观察不合并。主要问题、问题清单与根因图共用计数，
未量化及零影响时长不排除；位置影响帧数同步使用保存权重。
未启用 complete_counts 的既有聚合调用保持原语义，Fence 总结的 align_issue_list=False
显式保留原统计输入。应用计数、帧卡片、原生根因/时长计算、调度和缓存身份均不变。
总数差额、缺少观察及通用计数不可用仅记录诊断，计数不可用时保留既有原生统计并明确记录；
不抛出新的对账失败、不阻止报告发布、不虚构差额对应的帧或根因。

## 2026-11-03 根因分布追加基线数量

丢帧总览 root_cause_distribution 保留目标 affected_frames、占比及排序，每项追加 baseline_count。
按与目标相同的展示首因标题身份关联全部已保存基线 jank 观察，包括未配对帧；正常帧与
jank_reference 不参与计数。复用现有 C++ perfsage_project_counts，以 observation_id 去重、
保存 count 加权；不查询 Trace、不重新决策根因。frame-card 与兼容 adapter 共用投影，
图例复用应用分布的基线展示及“其他”累计方式；饼图仍按目标数量绘制。
这是 Python 报告 DTO 装配与展示变化，无新 C++ 算法、ABI 或类关系。

## 2026-11-03 操作逐项纳入基线同类问题

操作总结 /12、版本本地拼接 /6：目标问题选择、原名、优先级和目标统计保持不变，
每项按既有 root_group_ref 纳入同操作全部已保存基线丢帧中的同类问题，包括未配对帧。
不同 status/影响口径的同类根因仍纳入，function_load 的不同具体函数不合并。
SavedStatistics.display_group 新增 baseline_comparison，借用现有影响展示字段
target_frames/target_ns 表示基线侧去重帧数/已知累计时长，附 unquantified_roots 和
frame_delta（目标减基线的问题帧数）；group_evidence(side=...) 提供双侧真实例帧。
数量、时长累计与有符号帧数差均复用现有 C++ perfsage_project_counts，无 ABI 变化。
基线重复参考帧排重，零 count 正常帧不计问题；无基线数据明确未提供，已保存范围无同类
问题明确未观测，不能推断完整基线不存在。不输出跨口径时长差，部分时长缺失仅列已知合计。
问题帧数差不代表该根因独自导致的新增丢帧；配对差异原因仍只使用 difference_results。
操作 HTML/Markdown 与版本 TOP3 均在同一问题表格内并列展示目标影响、基线影响和
问题帧数差，不另起基线统计文字行；双侧证据保留，Fence 保持原行为。

### 2026-11-03 操作总结采用LLM分级与建议

operation-agent-summary/14-llm-ranked-baseline-table 恢复既有直连模型流程，LLM仅负责
从保存问题中选择重点、评定P1/P2/P3及生成证据约束的问题说明和优化建议。问题标题、
同类成员、目标/基线帧数、影响时长、问题帧数差和证据标签由主机按完整保存事实确定，
模型自报的统计不能覆盖主机结果。相同问题基线对比仍在表格内展示，不另起统计文字行。
优先复用保存的优化建议；新建议标明适用前提与待验证性质，不将推测当作已证实根因。
正增量TOP5操作各保留TOP10问题，版本 /8 本地拼接每操作TOP3，不再额外调用模型。
复用原有模型配置、最多两项并发、1800秒总预算、分批归纳、完整性校验、取消及失败隔离。
检查点身份包含schema、完整输入哈希、模型和提示策略，旧纯本地 /13 不复用。
不保留纯本地替代实现或静默回退，配置缺失与失败明确展示。原生根因与统计、Fence、
启动和逐帧调查均不变；Python仅做受控模型编排及报告投影，无C++/ABI变化。


## 2026-11-03 关键事件路由与同操作参考（有意业务变化）

C++ 在已有轻扫匹配特征上先决定每个目标帧的路径。已有配对关键事件的首帧／近事件
位置，或双侧明确语义边界夹定的区间，走 strict；严格配对失败也不转 fallback。
严格配对先完成，参考行不占用其一对一顺序容量，不扩充严格路径既有特征权重人口。
没有有效校准时只建立同操作 reference_only 参考，复用已有主／渲染行为及上下文，
行为得分优先、操作相对位置辅助，不按最长基线帧强制选择。每目标最多一条参考，
可重复引用同一基线；基线观测和查询按原身份去重，参考不证明同义帧、退化或因果。
既有不确定检测状态不伪装为正常。原第一根因保留。

精确操作身份和严格分组不变。跨执行参考仅使用已有 demand mask 接纳的候选，
按应用、用例、操作名称和序号、线程名及帧类型独立分组，仅解除执行 ID；每个
参考人口使用单一基线来源，稳定选择来源，不拼接跨执行序列。身份不完整或没有
同操作候选时不引用。不得扩大 matching_demand、轻扫提取范围或特征量；跨执行
人口不再次提取事件／动画。未被原提取范围接纳的基线不会因兜底获得新准入。
不新增业务语义分类器、外部查询、LLM、进程或配置开关。

匹配行新增 matching_route、route_reason、correspondence_use；参考行以 reference_scope
区分同执行/跨执行，均属必需业务字段，
不随可选审计裁剪；route_counts 单列 strict/fallback/unmatched。既有 counts 保持
基线状态清单口径，不作为严格匹配率；报告按 matched/reference_only 分开统计，
参考不计入匹配率、不触发确认性差异调查。现有最长帧 reference_only 兼容门禁保留。
分析指纹升级 exact-operation-thread-event-routing/7-existing-facts-reference，解析
缓存和轻扫提取版本不变。部署原生库和配套 Python／报告资源后重跑生效；旧结果
不自动重算。回退整套上一版本及原生库，缓存由分析指纹隔离。

## 2026-11-07 独立图层呈现提示

普通 AOSP/guest 帧先查询应用内独立提交，仅存在候选时按有界时间窗查询宿主 RS/Fence。
复用 ContentPathIndex 的 Binder、queue/sequence、合成周期及原始引用；同源有界视图最多缓存
8 份，Binder 索引按需建立并共享。不得提前建立全 Trace RS/Fence 关联结果。
实际呈现需要同一 queue 提交代次、消费节点、合成周期、批次节点、RecordFlushTime 与
RecordBufferTime 的原始 timestamp 及对应 Fence 等待区间一致。单独提交、同批次或 wait
结束均不能升级为呈现证明；冲突/缺失保留帧级调查数据，不写入其他根因详情。补证上下文为帧窗前后有界 200 ms，
分析和提交计数仍使用原半开区间。
同源、同进程、queue、node、display 身份相同的链合并，跨线程也合并；不同图层分别追加。
提示沿用 content-submission-summary/1 和原帧根因列表，display_as_conclusion 标明原生准入，
presentation_claim 只说明该图层的已记录呈现，causal_claim=false，用户可感知影响仍未确认。
原首因、主要根因分布和丢帧检测计数保持原口径，已有问题清单可以汇总这些追加提示。
Python/JS 只投影保存事实与原始引用；不按线程名、名称相似或时间最近推断呈现。
选窗 Store 重建后按同源原始行号、线程和原始起止完整身份重绑定调用索引。


## 2026-11-07 文本 ftrace 行分类

文本 ftrace 在识别文件头和采集元数据之前先解析事件头，保留线程名首字符 `#`。
无法解析且不符合已知元数据格式的记录进入既有损坏诊断。整源、窗口和文本导出
共享此行分类。仅文本 ftrace 的事实解析身份增加 `text_header_grammar`，旧文本
事实需要重新从原始输入解析。


## 2026-11-07 空名同步 marker 不构成采集丢失

合法 PID 的 `B|pid|` 名称为空时，仅保留线程调用栈配对占位，不生成函数事实、
不提供进程身份推断、不清空已有调用栈，也不触发 source 级 trace_integrity 降级。
对应 E 只弹出该占位；空名内部的正常调用继承最近的正常祖先，不能错关外层调用。
生产事实构建及文本批量／流式兼容提取遵循相同约定；二进制 SYS marker 解码后
复用生产 Builder，不新增另一套规则。既有深度预算、取消及非空损坏事件检查保留。
ignored_empty_marker_count 记录被忽略的同步开始标记数量，不计为质量损失。
解析身份 parser_generation 从 7 升为 8，事实存储布局与跨语言 ABI 不变。
这项业务修正允许恢复此前被空名误伤的函数与根因，不能放宽根因证据或影响门槛。


## 2026-11-07 同帧完整 RenderThread 与 Sleep 调查去重

C++ query_joint_frame_evidence 保留主线程全范围计量，以同进程、同帧 ID 唯一
DrawFrames 的 task_start_ns/task_end_ns 查询并调查完整 RenderThread；不再把
postAndWait 的责任分区当作其取证范围。只有可靠关联后，主线程 Sleep 与完整
postAndWait 交集从依赖调查 scopes 排除；Running/Runnable/D/IO 与调度统计保留。
责任分区仅作交接标记；accounting=independent_thread_time，main_observed_ns 与
render_observed_ns 分列，不相加作为帧墙钟。delegated_sleep_ranges/ns 记录去重事实。
无可靠关联时不排除 Sleep。原生 artifact 身份参与恢复校验，旧窄范围结果不能复用。

完整同帧 RenderThread 调用树不受普通 80 调用显示上限截断；任务外无关调用不扩入。
缩略图范围为主线程与完整 RenderThread 范围的包络，主线程原分析边界不因此改变。
RenderThread 全范围共用现有分析规则；主线程第一条结论顺序保留，线程计量独立。

主线程结论选择同样排除 delegated_sleep_ns，避免重新生成该段 Sleep 的未确认根因；
analysis_states_ns 显式记录用于选择的有效时长。states_ns、frame_display_states_ns
及 scheduler_threads 继续保存全部原始调度计量，去重不改变原始时间覆盖。


## 2026-11-07 整帧统一工作分析（替代线程独立准入）

同进程、同帧 ID 唯一关联的主线程与完整 RenderThread 组成一个分析主体。
主线程仅排除有完整 postAndWait 交接证据的 Sleep；其他状态和绘图原始事实保留。
线程层查询既有 ScopeEvidence 并测量所有机制，1ns 仅为既有机制 ABI 的最小合法
测量单位，不是发布门槛。FrameWorkAnalysis 借用计量列，统一执行既有状态选择、
Running 回退、整帧5%影响准入与稳定排序；不把已局部过滤的结论拼接成整帧结论。
相同名称的调用继续以 source/thread/call 标识区分。单线程、无可靠关联及显式差异
调查复用原路径；目标和基线的同帧主体分别分析，既有配对与差异取证不扩大。

frame_analysis.schema=frame-work-analysis/1；保留原始帧边界与检测计数，输出参与线程
精确半开 ranges、有效 work_states_ns、调度 Unknown、work_coverage、整帧门槛、
candidate_audit（含未准入原因）及 supply。主线程原始显示统计不受工作量累计影响。
同线程查询范围必须不交叠，参与线程身份不可重复；缺失证据显式 partial，不能补0。

supply.schema=frame-work-supply/1；总供给损失、频率损失、限频、提频慢与核簇损失
来自同一批参与线程计量，并验证限频+提频慢不超过频率损失、频率损失不超过总量。
供给不足按整帧门槛只准入一次；限频、提频慢保留为其来源明细，不再独立以1ms发布。
已知分量与无法确认的总量分别保存。累计量的 impact_basis=cumulative_cpu_work，
不同线程并行工作允许累计，但 counterfactual_estimate_ns、wall_clock_benefit_ns
为 null；没有整帧依赖链时不能把累计工时用于墙钟收益或阈值穿越判断。
Python 只保存、校验和格式化原生字段，不重新求和或准入。帧卡、基线缓存、报告、
统计必须读取同一份原生最终结论。语义变化由配对原生 artifact 身份隔离恢复结果。

这是用户确认的业务变化：线程局部门槛产生的结论（含首因）及统计可能改变；不重写
历史任务和冻结基线。验收覆盖1689/4206原始Trace的整源及200ms路径、不验证500ms，
同时覆盖并行CPU、同名调用、部分频率证据、两侧输入、保存恢复和取消后重跑。


## 2026-11-07 Trace 缩略图调度状态优先级

frame_preview 普通状态按时长降序、同长度按原顺序选择；保留既有证据锚点、IO 与 Unknown。
沿用普通180条上下文及既有上限预算，有限预算优先保留长区间。省略片段通过
omitted_state_ranges/count/ns 显式传递，Python 只换算相对时间，JS 绘制省略占位
并明确区分 Unknown。状态事实、覆盖率、根因决策和分析范围不随绘图抽样改变。

## 2026-11-08 逐帧 codrax agent 完整前置证据交接

前置交接采用 perfsage-preanalysis/2：finding 为完整的已有单帧记录，不裁剪列表、
字符串、字段、嵌套或总长度，也不把缺失/null改成0。frame_analysis、participants、
frame_components[].finding、函数、依赖树、候选与审计及原记录预算/截断标志一并保留。
完整交接不补齐采集缺失或原生阶段既有取证限制，不等于完整原始Trace。

Python兼容入口和字典工具入口共用同一封装。C++ owned materialize仅导出已准入帧的
完整记录及相同schema，不物化整批结果；Python只校验该schema和帧身份。旧版仅result
的owned生产者显式拒绝，要求配对重建，不静默降级。完整前置记录不参与准入、排序、
计划身份或原生apply比较；既有原生预算、取消、恢复和根因规则保持不变。

实际request.json与提示词均含共用input_guide，解释源/目标侧、微秒定位与精确纳秒、
半开区间、主线程/参与线程范围、Sleep去重、Unknown/coverage、候选状态和引用身份。
累计CPU供给量与分量不等于墙钟收益，frame准入门槛与explanation_budget分别解释。
明确关联的RenderThread尾部仍属本帧分析；附件外原生事实不能冒充附件复核证据。

按完整请求大小选择既有CLI日志附件，12KiB只是传输切换门槛，不是证据截断预算。
长原因留在JSON，附件提示词引用其路径；request-json执行器同样得到完整内容和字段说明。
附件Trace仍为主线程帧前后各200ms、绝对时钟、所有线程；导出失败不启动agent。
Windows超长命令显式报错并保留完整请求。读日志需按字段路径分页，不把查询片段当全量。
交接职责仍为Python编排/C++ owned输出，不新增根因规则或跨语言ABI。

## 2026-11-08 已观测事实分析与未知调度展示分离

用户明确要求：未知调度状态只在每帧调度状态卡片保留，不作为计量、调查、根因准入、
机制验证、版本对比、估算、排序、优化建议或统计汇总的独立限制。未知时间不补成任何
已知状态，不重新归一化状态比例。机制仍须具有既有正向/排除证据；标记未闭合、线程
身份歧义、真实源丢失、查询范围/事实族缺失、预算与取消条件保持独立有效。

C++ ScopeEvidence.calls九列布局保持，列8明确为原始marker闭合资格；低层source-query
列8仍记录原始调度覆盖，装配时通过source_call identity读取闭合标记。call_states第六列
与coverage保留原始未知计量。数值内核只消费有效调用和已观测Running区间，子调用
扣减继续使用原半开区间与并集算法。无C ABI布局变化、无Python业务回退。

observed_scheduler_scope统一校验调度收据的范围计量与真实源完整性，不要求unknown为0；
原始coverage.complete不改写。供给估算仍须已有频率事实，累计CPU收益不冒充帧墙钟收益。
原生调查、增量深查、帧/Fence/启动、对比与建议共同使用已观测事实；Python仅做报告和
交接投影，不再将调度未知写成其他输出的否决理由。

本次为有意业务变更，不重生成冻结基线。历史结果不改写；部署须重建并加载原生库后
重新分析，沿实现身份隔离旧完成结果。回退恢复本次源码差异及旧库，保留原Trace、
配置和报告。验证与真实11帧差异另记维护记录，不以构造回归代替真实Trace验收。

全未知调度范围仍继续标记、计数、墙钟及机制调查，不因known_ns为0退出。所有CPU耗时、
单次成本和差值均按已观测区间计算，合计可为0；这不将未知区间归入任何状态，
也不把已观测合计声明为实际完整CPU总量。CPU高负载根因仍须已有正向CPU计量。

## 2026-11-08 postAndWait 与同帧 DrawFrames 责任区间交集

本条替代此前“完整 postAndWait 内的主线程 Sleep 全部排除”的规定。
可靠的同进程、唯一同帧关联仅确认参与线程，不授权转交整段等待。
plan_post_and_wait 将既有完整 postAndWait 分区与该同帧 DrawFrames 的
实际 [start,end) 取交集，再裁剪到主线程帧范围；其余部分归还主线程。
仅交集中的原始 Sleep 从主线程根因选择和依赖调查中排除。无交集和端点
相接不转交时间。分区有序、无重叠、相邻同属合并，总长度等于主线程帧范围。
原始调度统计、未知调度处理、完整 RenderThread 取证范围及整帧准入规则不变。
普通查询与比较索引入口共用该 C++ 规划器，不新增 Python 决策或 C ABI。
原生 artifact 身份隔离结果复用；旧结果保留，修复后需重新分析才生效。

## 2026-11-08 同一 RenderThread 的绘帧与依赖分析缩略图范围

固定 renderer 轨道除完整同帧 DrawFrames 外，还展示已保存的主线程依赖图中
该 RenderThread 实际调查过的节点区间。C++ 仅为预览合并这些半开区间，复用
事实查询生成状态和调用树；不把节点包络中的间隙当作调查范围，不增加线程或
推断新的依赖。frame_components、frame_analysis、责任分区、根因及其顺序均不变。
preview 的 scope_ranges/coverage 表示展示的事实并集，不能再与仅对应同帧绘制
回调的 render_observed_ns 混同。原始分析计量和取证范围不因补画而扩展。

## 2026-11-08 未知 CPU 工作观测在最终根因准入后发布

普通帧和整帧联合分析共用 C++ measured_running_coverage 独占计量，函数覆盖
仍严格低于50%、Running仍满足既有状态选择与影响门槛；身份、约束、marker闭合、
取消及完整性规则保留。未知调度状态不限制已观测事实，不补为任何已知状态。
frame_local_conclusion.conclusion 可保留尚未获发布授权的计量候选；eligible/status
决定能否展示。高优先级候选最终失效后，finalize_frame_work_observation 必须能
重新授权该候选；不再只单向撤销。supported 但缺少阻塞线程/贡献证据的 Sleep
候选降为 insufficient 调查线索，不阻断兜底；明确准入的具体根因保持优先级。
联合分析观测保留 participants(thread_id,thread_role,ranges,observed_running_ns,
covered_running_ns,unexplained_running_ns) 和 accounting=independent_thread_time。
主/渲染线程分别计量后累计CPU工作；不构造函数调用，不声明具体执行内容或回归影响，
impact_duration_ns=null、causal_claim=false。Python仅透传线程身份和格式化说明。
新增内部 C++ FrameWorkAnalysis.work_observation 及最终授权函数，不改变 C ABI。
原生artifact身份隔离旧结果，旧报告不自动重写；发布需配对原生库与Python投影。

## 2026-11-08 AOSP实际帧边界与卡片时长

普通帧分析开始为min(同帧doFrame.start, jank_frames换算开始)，对应计数有效时
保留其原始计数/周期作为严重度事实；没有有效计数时保留既有onVsync/前帧边界。
分析结束为max(doFrame.end, 唯一同进程同帧DrawFrames.end)。关联复用原生身份
解析与唯一性验证，不按邻近时间或其他帧扩大范围；不可靠关联保留doFrame.end。
FrameDirectory的原始doFrame行及检测准入、计数不变；AospFrameWindow增加内部
end_ns，并以jank_and_actual_frame标明计数窗口经真实边界扩展的情况。
目录规划、窗口事实加载、基线取证及帧卡片共用该分析区间；卡片显示end-start，
不再用较短的jank_frames严重度替代。analysis_start_ns/analysis_end_ns记录分析
边界，do_frame_start_ns/do_frame_end_ns继续记录原始点位，不混用。
调整后的FrameWork影响阈值随实际分析范围计算；函数、调度等计量重新取证。
普通帧与匹配基线共用此边界，不修改匹配算法优先级，不改变C ABI。
旧结果通过原生artifact身份隔离，报告不自动重写；发布需重新分析方能体现新范围。

## 2026-11-08 所有丢帧首轮深度分析

普通 Trace 任务范围内全部目标及基线丢帧进入共用 C++ 根因调查。取消代表帧抽样、
非代表帧浅层分流、按已有根因调度分支扩展及同组已有结论即停止补查的准入规则。
原始根因规则、顺序、影响门槛、帧边界和检测计数保持既有定义；全量调查不保证每帧
都有确定根因，取证失败、取消和预算不足必须保留具体原因。
复用原始 profile=all 的事实列，不为每个原始帧重新查询一次。匹配基线参考、
正常对照及显式历史验证继续按各自请求身份执行，不属于代表帧抽样。
Fence 窗口长帧／多短帧业务选择和启动入口不因本规则扩大；外部 agent 强度不变。

深度计划新增 analysis_policy=all_detected_jank/1 和 target_observation_ids。
保留现有代表计划字段作为存量收据读取兼容别名：representative_plan.status=disabled、
groups 为空、representative_frames=0；representative_observation_ids 及深度计划的
representative_target_ids 表示全部目标调查 ID，不再表示被抽样的子集。
旧 max_representatives_per_group/max_residual_representatives_per_branch 配置不再影响
原生调查，默认配置删除；不新增 Python 调查规则或默认回退。
任务图直接连接群体扫描与全量深度调查。运行策略指纹增加 all-detected-jank/1，
结合实际原生库身份隔离旧浅层完成帧；已发布历史报告不改写。

## 2026-11-08 小锁候选与未执行依赖节点

联合帧候选计量继续保留1ns门槛，但不能用该计量门槛判定Java锁足以提前结束
Sleep依赖调查。DependencyRequest.wait_admission_minimum_ns 传入实际整帧准入门槛，
frame_engine 仅在锁低于该门槛且已有有效阻塞依赖时继续等待链。达到门槛的锁仍按
既有优先级处理；普通、差异和启动的既有计量门槛不改变，不新增配置或Python规则。
该参数为C++内部可选参数，导出C ABI结构与版本不变。

依赖帧内核未执行的节点（output.active=0）不调用机制结论投影，也不把初始化零值
解释成not_applicable。保存 status=not_checked、reason=dependency_node_not_executed，
primary_conclusion.status=insufficient，并保留原始states_ns及unknown_ns；不伪造状态
或支持结论。是否实际执行与事实是否已取到分别记录，预算、取消和父节点优先级保持。

## 2026-11-08 Running结论与等待链回传一致性

analysis_core::select_running_witness 在C++中共用Running候选选择：帧内核的依赖回传、
局部结论、状态结论和调查回执消费同一选择结果。供给候选继续使用
running_supply_output_rule；函数自身Running与供给估算按影响量选择，等值保留既有
分支顺序，机制排除在选择前生效。报告保留供给和函数候选详情，不另建选择规则。
调用方继续传入其既有影响门槛；父节点继续按实际等待贡献裁剪回传量，并执行整帧
准入、优先级及责任区间规则。频率覆盖、差异帧与启动规则不扩张，供给影响继续标为
heuristic_not_measured，不能表述为实测可缩短的墙钟。C ABI、配置和缓存语义版本不变。

## 2026-11-08 源级频率事实与独立状态根因准入

文本和SYS窗口解码共用source_resource_event谓词及Builder范围规则：cpu_frequency与
cpu_frequency_limits保留源级紧凑时间线，频率域、参考最高频与核簇推定使用同一源级
事实。查询仍只积分原责任区间，并沿用区间前最近频点；窗外资源事件不得推进业务
观察起止、调度状态、函数栈或IO生命周期。其他窗外事件继续跳过，不载入整份Trace。
fact_selection_policy改为event-time-with-source-resource-state/2，事实及运行身份同步
升级，旧窗口事实不可被新语义缓存复用。输入验证、预算及取消保持。

select_dependency_state消费五状态数值verdict：已支持且达到当前门槛的首选保留，否则
选择达到门槛且影响最大的已支持状态，稳定处理同值；没有达标替代时保留原候选计量，
不绕过最终准入。帧内核回传与依赖详情绑定消费同一选择，
详情中保留局部根因和父线程优先级上下文，不能从格式化报告重新决定。父节点继续
按实际等待贡献裁剪，不把未知执行观测当作定量因果证据。

低优先级阻塞线程存在已观测Runnable等待且优先级语义明确时，按原依赖和影响门槛
判断优先级反转，不再要求Runnable为最大状态。runnable_dominant仅作诊断事实保留。
普通调度延迟不能盖过更强的已有具体解释；零Runnable不能产生相应结论。
不足整帧门槛的优先级候选也不能盖过已达标的具体解释；2808的2.331ms Runnable
不得替代其7.361977ms供给影响，父节点优先级回执须明确applied=0。
整帧准入只使用有效机制证据、约束与原影响门槛；60%/80%状态选择保留为诊断顺序，
不再否决其他状态根因。原有等值顺序及最终影响排序保持。

稀疏点位阻塞线程复用独占Running覆盖计算和不足50%的既有观测规则；少量点位不
封死未知CPU执行观测。明确的具体根因仍优先，观测不标记实测收益或伪造影响时长。
上述变化在C++中实现；Python仅升级事实/运行身份。导出C ABI结构与版本不变。

## 2026-11-08 补充机制的共用执行计量与准入

补充机制只识别语义，不以墙钟替代执行影响。legacy/AOSP执行点位、函数执行规则及
公共JIT/应用镜像执行解释复用exclusive_frame_work的逐调用投影，底层仍为常规函数
分析使用的perfsage_exclusive_projection；默认按名称聚合的行为保持。等待继续使用
已观测Sleep/D/IO区间并集，中断使用实际CPU重合量，资源收益保持既有估算语义。
含子调用Running作为上下文保留，不能与独占贡献、父根因或其他线程墙钟叠加。
执行补充项标记measurement_basis=exclusive_running与impact_is_additive=false；
没有对应独占区间回执时不把父调用的包含区间作为独占贡献区间发布。

点位闭合与调度完整性分开：marker_complete决定调用是否闭合，complete=false或
scheduler_coverage_complete=false不能否决已知状态事实；未知部分不补为Running。
识别使用既有hitrace_name契约，原始名称、行号及调用身份保留。
移除机制最多两条、每个family最多一条和旧的2/3/5/8ms、frame/6幅度门槛；
所有候选继续使用既有scoped_impact_threshold及约束、平台、线程关联和因果身份。
同一机制/线程去重；重复遍历仍要求实际独立回调，IPC/任务/资源关联证据不放宽。
原始首条根因、分析范围、状态事实、预算及导出C ABI不变。此为有意的统计业务修复，
旧报告不重写，修改前结果单独冻结；原生实现身份区分新旧结果。

## 2026-11-08 锁详情不得裁剪原生整帧缩略图

包含native-preview-selection/1的图由既有enforce_preview_selection投影原生线程和
关系集合。锁详情不得再次按持锁者、已标注根因或唤醒路径缩小该集合，固定RenderThread
和其他原生选定依赖轨道必须保留；也不得追加原生集合外的关系。没有该契约的旧图继续
沿用原锁详情聚焦行为。仅修复报告投影，不改变取证、根因、计量、C ABI或缓存身份。

## 2026-11-08 锁组计量与生命周期工作线程回执

锁组按 kind/key/等待线程区分；完整闭合点位与已观测 Sleep/D/IO 的半开区间交集
先求并集计量，再截断展示点位。impact_duration_ns/ms 为同一实测值，墙钟仅作上下文，
不继承父结论影响，不与父结论或其他锁组相加。分组身份参与原生及兼容投影的去重，
不同锁组不能被同一机制的粗粒度合并吞掉；无计量回执时保留未量化状态。

持锁点位的 owner ID 先核对同进程及生命周期，不能猜测 ART/容器 ID 与 Linux TID
映射。源级查询按 owner 合并有界范围，复用原线程状态、函数与频率索引；同一工作
线程计一个查询槽，同范围复用不可变回执，继续遵守取消及查询预算。观察记录不是
所有权连续区间或新增因果边。owner_analysis 汇总同组同线程的不重叠观测，复用
常规独占 Running 与供给决策；未知状态不补作 Running，也不屏蔽已知事实。

2026-11-08 后续锁依赖修订：owner 识别依次使用点位直接身份、源内唯一的容器/宿主
映射、实际阻塞片段结束处的唤醒边。容器 PID 与宿主 TGID 不同不得按同号直解；
owner 字段不充当发射者自报 tid，歧义映射不猜测。缺少完整生命周期记录本身不否决
已有线程事实，但已知身份冲突、跨生命周期和环路不允许生成错误关联。
两种输入在现有扫描中保存紧凑身份对；窗口外仅补身份事实，不扩张分析责任区间。
新增事实使用 trace-facts/23-lock-owner-namespace，旧事实缓存不能冒充新能力。

锁分组与实测等待不变；查到的线程按同锁组的实际阻塞区间并集进入现有原生深入分析
入口，复用同一 ScopeQueryPort、DependencySource、frame kernel 与结果投影。
锁的结论选择与下钻分离：锁结论保留，下钻继续遵守祖先、深度、节点及取消预算。
ScopeDescriptor.dependency_ancestry 为原生内部已定位锁线程的入口上下文，不是外部
授权；锁分析沿用父范围剩余节点额度，不为各 owner 重置额度。
lock_dependency_results 保存组、线程、精确区间与共用分析回执；未执行和未确认分开。
结果挂到原锁详情，不另造锁线程 Running 决策，不与锁等待时长相加。
来源为 wakeup_edge 时只能称关联阻塞线程；点位最后 owner 也不代表全程持有该锁。
报告仅更新现有详情内容及错误兜底文字，不新增区块、字号或 CSS；原始首因保持。

同步 IPC 的服务端影响只统计已有请求接收至回复发送与调用方实际等待的交集。
服务线程结论归属 blocking_dependency，等待线程另存 waiting_thread_id；单向请求
不得产生同步等待根因。worker_analysis 保留五状态、实际函数与供给回执；不能把
服务线程 Running 改称纯业务执行或整个 IPC 墙钟。现有根因顺序与共用准入门槛保持。

2026-11-09 同步 IPC Running 归因统一为既有阻塞类结论，停止生成
`ipc_worker_running` 特殊根因。已有生命周期回执仍决定等待关系和贡献区间；C++复用
`worker_summary.running_conclusion`，有支持的工作结论时沿 `sleep_dependency` 输出
“等待线程被服务线程阻塞，具体原因”；否则用既有 `synchronous_wait` 保留已实测阻塞，
明确服务线程具体原因尚未确认，不把累计Running升级为某个函数高负载。多个已支持的
局部工作结论只取影响最大者作标题，完整回执保留。具体原因的影响复用普通Sleep的
`min(等待贡献, 具体原因影响)`，不能将全部服务Running计为供给或单个函数影响；
具体原因不足时只保留原已测阻塞贡献。9.083ms等既有贡献、阈值、预算、
调用计量及同请求箭头不变。生命周期事实可附带按原始TID取得的
`waiting_thread_name`、`worker_thread_name`；缺名显示TID，不从进程名猜测服务线程。
Python/JS沿用现有阻塞结论、IPC证据详情和缩略图投影，模板、样式与导出C ABI不变。
同机制并入已有根因时，Python详情合并保留现有 `waiting_thread_id` 字段，与
`investigation_detail.worker_tid` 一起保持双方身份；不改变原合并决策或首因计量。

最终原生 preview_selection 纳入已准入依赖线程及函数轨道。状态高亮使用源、TID、
state_index 事件身份和保存的贡献区间；IPC 请求箭头使用原生命周期端点及证据引用，
kind=ipc，不能伪称唤醒。Python/JS 只消费这些可选 JSON 回执，不重新判定根因、
持锁身份或线程选择；固定 RenderThread 仍保留。导出 C ABI 不变，原生实现摘要
区分新旧结果，旧结果缺字段时不在报告阶段补跑分析。

2026-11-08 锁结论统一：EvidencePacket 的 Java 等待回执保留 source_call（源内
source_call_id、waiting TID、半开区间和闭合事实）；锁组 lock_event_refs 在展示点位
截断之前建立。源身份由所属 finding 约束，不能按名称、同号TID、相等时长或重叠区间
猜测同一事件。原生 project_lock_conclusions 在共用影响准入之后生成
native-lock-conclusion-projection/1：decision_id、已准入具体锁结论的 target_indices、
covered/residual_intervals 及 residual_verdict。索引仅指当前 finding 的最终
native_frame_explanations，不是跨文件持久化身份；原始 primary/hypotheses 决策不变。
泛化锁等待完全覆盖时只展示具体锁组，局部覆盖仅投影未覆盖且达标的残余；残余证据
仍在回执中保留。不同事件、线程、锁组分别保留，不把下游工作与等待时长叠加。
Python 只消费已保存回执、保留最早展示位置并透传标题，旧结果无回执时不推断合并。
锁标题使用实际锁名或点位业务位置，拼接现有 Sleep 线程深入分析的 supported 结论；
标题只选同锁组所有关联线程中 impact_duration_ns 最大的 supported 根因；相等时
沿用原有顺序，缺失影响量不冒充零。其余根因完整保留在详情，不改变分析准入、
占比或主导状态规则。次数和影响时长只在详情。
root_cause_display 为共用原生标题契约，报告 DOM、CSS、字体和布局不变。

2026-11-08 锁等待与唤醒链共用 thresholds.sleep_wakeup_min_duration_us，默认250µs。
原生查询预算将该值传入 EvidencePacket 和 LifecycleFactsSource；不新增锁等待配置。
小于阈值的实测阻塞片段不查持锁线程、不做深入分析、不生成对应依赖箭头；
等于阈值的保留。锁点位按作用域内实际 Sleep/D/IO 等待交集判断，不按点位墙钟时长；
补充锁组在聚合前排除过小点位，避免多个微小等待累加后重新进入分析。
原始调度状态及帧边界事实不删除，报告样式不变。文本与SYS共用原生规则。

2026-11-08 预览证据补齐：refresh_lifecycle_worker_preview 从已准入结论及其合并详情
读取 native-work-function-ref/1，按 source/TID/Store调用ID解析原始函数，优先保留
引用的调用，再使用既有80调用容量补上下文；不按名称或邻近时间猜测调用。
锁 owner_analysis.deep_result 中已支持的Sleep下游参与者沿用实际贡献区间，
原始唤醒路径复用 conclusion_preview_graph，不重新调查或扩大根因决策预算。
同线程区间求并集，保留固定主线程和RenderThread；更新原生preview_selection，
Python/JS仍只投影原生保存事实。根因名称、顺序、计量及报告模板不变。

2026-11-09 锁线程深挖按用户最终选择增加10%贡献过滤：同一锁组内，各线程实际
等待贡献区间先求并集；不足该锁总实测等待并集10%的不进入深挖，等于阈值保留。
250µs基础阈值继续独立生效。共享深挖预算按线程贡献降序使用，相同贡献保持既有
顺序；不同锁组分别计算分母。锁组原有整帧准入、总等待计量和点位证据不变。
过滤发生在查询及预算扣减之前，lock_dependency_results 保留 filtered 回执，含
contribution_ns、lock_wait_ns、minimum_contribution_ns；报告不把它当成预算不足
或未确认原因，不输出被过滤线程的深挖条目及派生轨道。文本/SYS共用原生规则。
全部线程被过滤时 blocking_status=owner_contribution_filtered，明确保留实测锁等待，
不得误写为身份缺失、预算不足或根因未确认。

2026-11-09 详情过滤补齐：当原生 lock_dependency_results 已给出该组筛选结果，
lock_owners 只投影其中未被 filtered 的线程；没有进入深挖候选的微小点位线程不能
借详情重新出现。原始观察事实、锁等待总量和点位引用保留；达标但预算不足的回执
仍按既有 not_checked 解释。缺该筛选回执的旧结果维持既有兼容行为。
已有 owner_analysis 及原生调查说明的线程，Python名称格式化不再重复追加状态说明。
线程深挖条目、说明文字和实际HTML均验证使用同一筛选集合，报告模板与样式不变。

2026-11-09 删除锁活动区块后端载荷：split_lock 不再构造 owner_analysis、
running_conclusion/deep_result 活动镜像或 lock_owners[].states_ns/analysis。
根因仍使用10%/250µs规则下既有共用Sleep调查；标题选择与预览下游路径直接消费
唯一的 blocking_chain[].result，不重复生成调查摘要。lock_owners只保存筛选后的
身份、区间、来源与可用性信息，不复制worker_results。已有阻塞链、锁等待计量、
原始点位证据及根因详情保留。旧保存数据的owner_analysis仅由标题兼容读取，不再生产。
Python不再为原生lock_dependency_analysis生成活动说明。导出C ABI和事实缓存不变。


2026-11-09 阻塞线程Running统一兜底：普通Sleep、锁持有线程、同步IPC及任务依赖复用
原生blocking_running_fallback。当既有实测Running达到分析范围阈值且没有更具体的
supported函数、供给、优先级反转、IO或等待根因时，输出thread_high_load，证据类型为
observed_thread_running_without_specific_cause。函数存在但各自未达标、函数覆盖率、
未选择Running为首要状态及部分调度状态未知均不能否决已测Running。未知区间不计入
Running，不推算缺失数据。具体根因、线程与机制排除、查询预算、身份与精确区间保持有效。
父Sleep投影同步更新supported状态，贡献取既有已准入等待贡献与子Running影响的较小值，
不得扩大配对差值、等待区间或零贡献。锁子调查首结论保留该兜底，不再被旧unknown覆盖。
Python仅格式化名称及已测Running详情，不重复实现决策；C ABI、事实缓存、主帧未知CPU
规则与报告样式不变。独立migration_validation_only Session接口不在本次变更范围。


2026-11-09 删除IPC专属补充根因生成：取代以上IPC worker_summary结论路径。
IPC生命周期的投递、服务端排队、回包及服务线程Running/Runnable/D/IO不再生成
独立结论；Binder函数与endpoint pair匹配生成ipc_delivery的入口同步删除。
共用scenario与supplementary_work C ABI保持输入验证和布局兼容，但不再为IPC
生成候选、阶段、状态结论或递归深挖列表。非IPC任务/锁/函数规则不变。
生命周期接入仍保留IPC原始请求身份、起止、双方线程及endpoint关联，停止为IPC
补充结论查询worker_results/worker_states、频率、函数、优先级或递归生命周期。
共用Sleep实际调度依赖调查独立运行，继续输出线程阻塞及具体根因；不从删除的
IPC结论补造贡献。报告模板不变，旧已保存结果不自动清除；需重新分析生成新结果。

同期删除较早的binder_wait（同步Binder调用阻塞绘帧）和harmony_ipc_wait
（IPC请求等待阻塞关键帧）规则及其专用函数匹配，避免同类结论从另一入口重现。


2026-11-09 同帧内部等待工作根因去重：整帧analyze_frame_work已持有主线程及匹配
RenderThread的实测候选；当帧内等待指向参与线程，嵌套根因为supported函数高负载，
且该线程已有同一归一化函数、达到整帧门槛的直接实测根因时，仅发布直接函数根因。
等待包装保留candidate_audit，impact_admission=internal_frame_dependency，原因
same_frame_function_already_measured_on_participant，不另发布为主线程被RT阻塞。
函数原始名称、source_call_refs、Running计量、影响及整帧排序沿用直接候选，不相加。
未匹配本帧的RT、其他外部线程、没有达标直接函数的依赖及其他机制保持既有规则。
仅在已有整帧统一决策边界生效，不改输入、查询、预算、启动或配对差值规则与报告样式。

同帧直接RenderThread函数首因的线程归属必须投影原生verdict.thread_id/thread_role/
root_cause_scope，不能默认替换为主线程。已作为整帧直接函数发布的RenderThread
高负载，其running_mechanism语义分类保留在原生详情，不再重复发布成另一条根因。

## 2026-11-09 CPU 执行补充根因统一排他 Running

鸿蒙 UI/RS、GC 执行、网络回调及数据库提交／缺页／直接回收等 CPU 执行补充项，
统一复用 `exclusive_frame_work(..., by_call=true)` 的逐函数排他 Running。扣除所有
已观测同步子调用，不局限于已分类阶段；用该值应用原有准入门槛和根因排序。
`measurement_basis=exclusive_running`，`impact_is_additive=false`；不同机制仍可能
重合，不能将各根因贡献相加。原始主根因、范围、预算和等待／资源估算规则保持。

阶段 Running、阶段墙钟及 GC 包含式区间仅作 `context_only` 上下文；按身份关联的
CPU 阶段进入 `native_frame_explanation_evidence`，不参加根因合并、准入、排序，
也不压制未知工作观测。鸿蒙阶段状态守恒分区保留，并额外记录函数排他 Running。
GC 等待与 worker 的关联仍使用包含式 GC 上下文区间，不把该区间称为排他工作区间。
报告投影把原生上下文原样保存在帧侧 `stage_context`，展示为独立上下文区，不进入
`analysis_results`；鸿蒙阶段状态分区同样明确标为上下文。Python 不重新计算耗时。
C ABI 和事实缓存版本不变；分析实现摘要随原生库变化，禁止复用旧分析结果。

## 2026-11-09 删除 OH 专用阶段上下文

按用户新要求，取代前述 OH 阶段上下文保留条款：删除 OH 阶段状态分区、节点访问、
队列、发送方分摊、事务／UiFirst／跨帧链的专用收集、汇总、结果对象及报告入口。
C++ 仅返回既有 OH 函数排他 Running 和必要的阻塞等待补充根因，保留原有门槛、
身份与完整性检查；不为展示再计算阶段 CPU 总量。原始事件及其他根因规则仍共用
既有事实查询。移除专用依赖模块的构建与调用，不保留生成旧对象的兼容实现。
C ABI、事实缓存版本不变；原生摘要变化隔离旧分析结果。验证与部署／回退证据见
`G:/codrax_test/validation/remove-oh-stage-context-20261109`。

## 2026-11-10 补充根因展示遵守原生准入

报告统一过滤 `supplementary=true` 且自身或 `state_hypothesis` 已标记
`impact_admission=below_threshold` 的结论，覆盖即时与保存结果的目标、基线及差异列表。
展示层只消费原生判定，不重算时长或门槛；原始主根因不因该过滤规则移除。
普通帧原生门槛仍为整帧时长的 5%，CPU 执行贡献仍为函数排他 Running。
接口、C ABI、缓存及主根因决策均不变。

## 2026-11-10 鸿蒙对象绑定第一批

`ScopeEvidence.oh_objects` 为仅在原生内存存活的逐调用对象绑定，消费同一次
函数计量留下的排他 Running，不重算调度交集。原始来源／线程／调用位置与查询片段
保持；统计名称归一不参与身份判断。公开 C ABI、事实缓存、结果 schema 均不变。

首批解析源码核验的 CustomNode BuildItem/BuildRecycle/Update、节点测量／布局／
RenderTask 字段；节点 ID 仅称为帧内 marker 属性，不认定跨帧对象代次。
reuseId 是配置而非命中证明，frameRound 是预构建续建字段；绑定不判断复用不足、
冗余刷新或无效布局，不参与根因准入、排序和统计，也不保存为 OH 上下文。

归属只沿同线程、闭合且包含实际调用的同步祖先，选择最近有效对象。每个不相交查询
片段独立保留贡献，GC／解码子调用仍是独立计量，不能把父子贡献再次相加。
最多 8192 调用／访问祖先、1024 对象、128 KiB 标签、64 层祖先；超限返回整体受限
状态，不公布部分绑定。取消继续抛出现有原生取消链。绑定复制必要短标签，不借指针
持有 Store，也不写持久结果；第一批报告、原始首因与统计应保持完全一致。

## 2026-11-10 鸿蒙对象证据第二批

第一批真实数据与资源门槛通过后，原生 verdict 投影可在既有 function_detail 中追加
object_evidence 短文本。只选择该函数统计组中的原始调用及查询片段，逐调用关联
已计量排他 Running，再按原始对象 marker 调用归属；不同调用即使同名同 ID 也不合并。
最多展示三笔，每个组件标签最多 64 字节并保持 UTF-8 完整。文本明确为本窗口观测量，
不声明配对差值、整棵子树耗时、冗余更新或复用不足。受限、失效或计量不一致时不输出。
Python 只追加原生文本，不解析身份、重算贡献或改变根因准入与排序。

仅在 harmony_custom_build 与 oh_ui_build_execution 均证明为同一笔原始来源／线程／
调用／范围、且排他 Running 纳秒值完全相同时，保留既有具体构建说明及位置并补充
源码出处，去掉重复通用说明。多调用、截断、缺少身份、不同贡献不合并；两种机制不做
全局别名。原始首因、统计口径、公开 C ABI 与事实缓存格式不变。

## 2026-11-10 共用 GC 等待准入与 Ark 执行点

GC 与 JIT 保持共用根因身份，不新增平台根因。通用 GC 暂停候选和 runtime_pause
仅计实际 Sleep/D/IO 等待，不以 Running 或 Runnable 充当等待。GC 等待专用证据
仍使用现有实际 Sleep 和依赖约定，原始第一根因保持原判定。
GC 执行与 JIT 补充判定复用 ScopeEvidence.function_loads 的原始名称排他 Running
列，与报告逐调用排他投影一致；包含式区间仅作上下文，不用于 CPU 根因准入。

Ark GC 只接受已审阅的 PartialGC/FullGC 操作和明确 GC 内部点位；通用业务子调用
不因处于 GC 包装层内而被重新分配。Ark JIT 仅识别 JitTask 的 frontend/backend
执行点，不把 JIT::Compile 投递/等待包装层作为别名，也不凭他线程时间重叠归因。
公共机制数值码末尾追加 Ark JIT 来源变体，根因仍是 jit_compile；旧码顺序不变。
原生证据可追加 source_key=oh-ark-jit，引用对应 Ark 源码与指导，Python只投影。
C ABI、事实缓存、数据库结构不变；分析身份与公共机制基线版本隔离旧结果。

GC/JIT 已准入后，仅当次级 function_load 的全部合格调用均由同一运行时证据中的
原始 source_call_id、线程、原名和范围覆盖，且排他贡献可核对时，才标为
not_applicable/covered_by_mechanism；原测量保留，贡献转入运行时解释详情。
该处理在供给排序和第一根因选择结束后执行，绝不吸收第一条结论；调用引用超过16、
缺身份、部分覆盖或机制未准入时不合并。不按父子包含或同名推断归属。

> 2026-11-11 补录：以下同步本机保留的历史实现与验证记录；阶段状态属于当时，
> 不覆盖当前较新的契约与正式 cleanup 发布记录。本次补录不表示重新部署或重新验收。

## 2026-11-05 flash 实际结构化补交与报告验收

逐帧接入之外的 codrax agent 既有 post-emit advisory 会邀请补交选择，但此前同轮
完整 emit 与 patch 两份大型 schema 可耗尽字节预算，导致修正请求根本未发出。
agent 既有 FilterToolSchemas 在已接受正文的 advisory 轮复用 patch-first 路线，
保留原预算、一次提示、完整重写逃生分支、唯一工具可用性及模型自主选择，不自动纠正 ID。
真实 flash 任务 ef2dae4879184569b5eaa61b95c7a025 已验证补交实际运行并成功：
23 次模型调用均 deepseek-flash，available v2 返回 8 条 proven 记录，正文与 JSON
进入当前原生/报告链路；沿用普通 5% 影响门槛，报告根因列表展示 2 条 agent 根因，
其余 6 条原始记录与完整分析保留，不因接入成功绕过影响门槛。原第一根因不改。
本次 agent 是 G 盘候选构建；未替换 F:/codrax/codrax.exe 或部署服务。

## 2026-11-04 大型逐帧前置分析的文件交付

真实帧的 preanalysis 可超过 Windows 命令行上限。使用 request_prompt 模板时，
超过 12 KiB UTF-8 的前置分析沿既有 codrax CLI --log request.json 文件附件交付，
提示词保留目标线程、绝对帧窗、调查规则及 log_query 导航；完整请求和证据不裁剪。
request_json-only 执行器沿其现有文件输入，不额外增加日志参数。请求记录
input_delivery=attached_request_log。配置的 CLI 需兼容 --log；不更改模型凭据。
integration/11-frame-context-preanalysis-log 区分旧调用身份，原生根因和裁切窗口不变。

## 2026-11-04 逐帧 agent 的小 Trace 与普通结论

本节覆盖此前逐帧 agent 仅作为模型候选的约定。中/高强度的选帧范围不变。
ToolSession 每次调用前复用 native_trace_text.export_window，将原始 SYS 或 ftrace
导出为目标帧窗口前后各 200 ms 的独立 frame-context.ftrace；起点下限为零，
保留绝对时间和所有线程，不重写、补齐或修复事件。即使原文件很小也裁切，
导出失败、取消或超预算不回传整份 Trace。请求保存 original_path、实际附件路径、
context_start_ns/context_end_ns 与原生导出收据；帧调查和影响仍限定在原目标帧内。

结果沿既有 root-causes JSON 协议回收，C++ apply 按 observation_id 与冻结计划合入。
通过协议校验且 causal_qualifier=proven 的返回根因作为普通 supported 结论，
保留因果限定、影响口径、证据、来源 codrax_agent 和稳定结论身份；不强制改成
candidate/frame_unproven，不写入 model_candidates。agent 自身未确认的结果保留
insufficient/unknown，不因成功退出而确认根因。原生第一根因及顺序保持，追加普通
hypotheses/result.hypotheses，经共用补充结论和统计投影发布。报告显示在
analysis_results，保留 agent_investigation 状态，不进入模型候选折叠区。
历史 codrax/llm 候选仍按其原有证据等级读取，历史完成任务不自动升级。
codrax-integration/10-frame-context-200ms-conclusions 区分新分析身份，避免旧回包复用。

## 2026-11-11 既有证据投影与调查身份契约补录

以下补齐已经实现的契约说明，不增加分析规则或改变原生输出。

原生唤醒关系可附带 `root_decision_ids`，记录准入该真实关系的原生结论 ID；共享关系合并所有归属，嵌套依赖沿用顶层归属。报告合并最终结论后，Python 仅按已保存的最终结论身份或同源精确 `trace_relation_refs` 投影关系及 `relation_ids`，移除已被合并候选独占的箭头，不查询 Trace、不按结论名称猜测。线程、函数、状态、原始候选、预算及根因统计不变；无此字段的历史结果保持既有兼容行为。

2026-11-09 优先级反转详情：常规详情和补充根因等待详情共用 Python
`priority_pair_text`，只格式化保存的父 `priority_relation.waiting_priority` 与
`blocker_priority`。记录为0时显示0，父见证存在但字段缺失时显示“未记录”；只有历史
结果未保存父见证时才读取既有 `priority_detail` 双方字段，不用子线程局部优先级替代。
保留原测量文字、根因名称、顺序、统计和数值方向，不查询 Trace、不改变 C++ 判定、
DTO 或报告样式。已有 Runnable 计量的显示边界不变。

2026-11-09 最终结论归属修正：供给细条只消费最终结论及其已公开依赖详情明确引用的
供给结论、限频／提频慢证据。主结论以保存的 `native_decision_id` 绑定原生结论；Sleep
只沿其 `sleep_detail.root_cause` 查对应阻塞线程事实，锁等待只取最终 `blocking_chain`
详情中的支持结论。不从整个 `blocker_ranking` 的候选假设或 finding 级未被引用的频率
解释生成细条，也不使用默认排名把未发布供给挂到其他结论。源、线程及原始区间约束、
聚合口径和供给估算值不变；非供给结论、轨道和唤醒关系不变。此职责属于 Python
保存结果的报告投影，不变更 C++ 分析规则或跨语言 DTO。

真实调用链恢复后暴露的升级身份问题同步处理：content 引用中的 Store 调用索引只在
预览／输出证据副本中按原始行号、线程及原始起止重绑定，不改 ScopeDescriptor 的冻结
observation。初始查询、深层升级、决定及取证收据继续使用同一个计划身份。
merge_investigation 保留原有授权、浅／深层、源、范围及升级凭据一致性校验；失败信息
补充 observation、授权状态、两侧深度及范围匹配状态，不放宽根因准入或重排原结论。

2026-11-13恢复核查：当前engine身份直接取原规范哈希，历史兼容集合及未知代码拒绝条件不变；
已登记输入在显式恢复时仍透传冻结摘要，检查可用性，不因本轮核查重新加入全文重哈希。
历史组合结果用functools.lru_cache最多保留两个不可变快照；每次仍读取当前源码、策略及原生身份，
这些完整内容均进入缓存键，任一变化触发重新计算，未知代码和原生变更仍拒绝旧恢复。


## 2026-11-13 工具发布锁、source 持续补位和内存证据池

工具链 admission、Codrax 成功回复和 IO 转换回复复用 `disk_writer` 与
`fenced_json`：设备准入、JSON 编码、写入和 fsync 在任务 PublicationGate 外完成，
锁内仅检查当前取消/租约并原子替换。admission 的原有 Condition 保留输入顺序，
成功保存后才更新预算及 next；成功回复沿用现有身份校验和重放，不新增预算或重试。
同步失败保留旧文件，取消清理准备文件；OS 阻塞 IO 本身仍须返回后才能回收其线程。

C++ `load_source_lanes` 用标准 `std::async` / future 替换分组 join：最多沿用四个
解析 lane，任一完成后持续补位，结果仍按输入顺序发布。解析字节额度在解析完成后
归还，读写路径占用保留到有序发布，防止覆盖仍被 Store 引用的缓存。完整解析保留
1GiB 门槛，窗口化加载不按原文件大小计费；冲突、非独立或超预算源仍顺序处理。
取消、解析异常和发布异常排空已启动 future；失败沿输入顺序报告。调用线程负责
调度和发布、解析线程数受既有 lane 数约束；不新增 facts 或 Trace 副本。

最终结果 writer 复用 SQLite、现有 SHA256 和索引编码，证据池先在内存中驻留。
以 SQLite 页大小估算 512MiB 预算，达到预算后按原 ID 顺序转入原有私有磁盘池，
不重放 findings、不创建 backup 或第二份 committed 池。该值不是进程 RSS 上限，
单条证据编码和结果索引仍有额外内存。最终 JSON、证据 ID、SHA 和读取/恢复格式
不变；异常、取消均关闭池并删除临时文件，已发布结果保留。不放宽证据校验。

本机已构建生产原生库，定向验证部署 Fence owned 路径、取消/恢复、心跳、设备
等待、慢 fsync、写入失败及 owner 清理。20 源约 89.6MB 合成 SYS unit 在相同窗口
配置下新旧业务 SHA 一致且无 facts 落盘；此为组件对照，不代表 Linux 满盘现场、
75 份版本批次或 4000 Trace 的端到端验收。Linux 需重新构建原生库并跑完整发布门禁。


## 2026-11-13 规划热点与批量单槽准入

frame_catalogue_plan 保留原四个业务调用和次序，新增其分段墙钟计时；plan_scopes
汇总 source_acquire、source_inventory、collect_frames、external_metrics、auto_detectors、
explicit_rows、unlabelled、application_select、finalize 九段及函数/候选/正则调用计数。每次规划仅向原stderr
追加有界汇总，不新增结果字段、监控线程、落盘文件或逐函数日志。

collect_frames 先按原大小写敏感 ReceiveVsync contains 条件再捕获 now/vsyncId，
其他前置仅排除确定的阴性，保留原regex、空/all平台行为、无数字/溢出、未闭合及
冲突证据。原始完整性匹配与HiTrace清洗捕获各用对应前置，不改变旧aosp_prefix的
完整性分支；复用同一次非stack判断。两遍长扫每4096函数读既有取消位，无Python/
SQLite回调。轻目录释放、窗口事实加载和证据范围不变，不切回全量facts持久化。

completed_frames保存复用已计算identity、header编码和SHA构造原格式reference；
独立reference()和legacy读取仍独立计算、严格校验。行编码、事务、锁范围、缓存格式
及证据校验不变；不新增全局缓存。源码兼容仅登记本次两文件的精确等价字节，保持
既有canonical首项；原生实现变化仍按既有内核身份约束处理。

批量准入minimums统一为1，小批次按现有2/3/4层级分配spare，总槽数不超任务租约。
同unit的execution_slots固定到结束，不在尾部热扩容。宽批次下大unit可能只获1槽，
其source加载会串行；必须分别报告整批吞吐与大unit尾延迟，不能以准入数推算耗时。
取消/发布/原始工具顺序、writer限流和收尾责任沿用。本次不包含工作区已有的取消
控制面试验，也不调整部署workers、writer池或调查并行。

## 2026-11-14 按 source 最低槽数等待准入

替代上节 minimums=1：并行 unit 最低槽数恢复为
min(workers, 4, max(1, ceil(source_count / 4)))；不足时复用 prepared_batches
的 compute_slots 条件等待，释放的计算槽满足最低配额后再准入，不降为单槽。
小批次仍按原 spare 规则补齐，总预算、工具顺序和执行中固定配额不变。
等待使用现有条件变量，不新增锁、线程、持久化或跨语言接口；取消和异常沿用原清理。
单个大 unit 可占 4 槽，但槽数不足时余量暂闲置，整批并发可能下降；不实现动态补槽。

## 2026-11-14 source 级帧目录与检测并行

不同 source 的帧目录扫描和当前启用的自动检测使用该 unit 已获批的执行槽，
并行宽度不超过 `min(execution_slots, source_count, 4)`，不叠加内层线程池。
各文件独立取证，跨文件边界的缺失仍按证据不足处理，不拼接不同 source 或线程的帧。

找帧保留 source 内两轮扫描、线程前后帧关系和原始函数身份；每个工作项生成局部
应用表、帧行、AOSP 时间窗、完整性及计数，协调入口按原 source 顺序归并并重定位编号。
自动检测只修改本 source 的固定帧行状态并生成局部指标候选；全部工作收拢后，
协调入口统一关联、编号。marker 模式保留先全部即时指标、再按 source/TID/call 顺序
输出 Harmony 雷达指标的既有顺序，不恢复代表帧抽样。

复用 `load_source_lanes` 的取消、错误优先级和 future 收拢；紧凑规划结果显式使用
source 总数作为待归并前沿，避免慢队首阻止后续扫描补位。解析器默认的 `2*workers`
Store 前沿和路径/字节准入不变。规划工作不持发布锁、不写中间文件或 checkpoint，
不共享修改进度对象。失败停止派发并收拢借用资源，保持原输入序错误优先级。
匹配、详细事实加载、根因调查、恢复账本和持久化协议均保持原边界；本段不改变 C ABI。

## 2026-11-14 帧标记学习的原生结果传输

生产帧卡请求使用内部 `marker_learning_transport=native-marker-learning-batches/1`，
要求 `perfsage_marker_learning_transport_abi()==1`。C++ 在仍持有原始 profile Value 时
调用共用聚合器；普通执行及 owned finalize 均随最终结果附带
`_native_marker_learning={schema,batches}`，不重新发送 profile 入参、不重新解析事实。
原 `analysis` 及 marker_profiles 字段保持原样；元数据只属于这次传输。

Python 完成 writer 将该元数据以只读视图交给原收集回调，并在保存帧卡前消费，SQLite
仍使用原批次摘要和事务。新路径不调用 standalone prepare_profiles；保存数据/独立调用
仍保留既有原生适配。请求已声明传输时，能力或元数据缺失明确失败，不静默重新计算。
新字段不参与 `_request_identity`；源码只登记本轮新字节 LF/CRLF 的独立等价组，不与旧
实现登记为等价。原生构建代次、取消/恢复和所有权检查继续有效。

## 2026-11-14 报告结论与帧标记学习的原生收敛

`native-report-projection-request/1` 只接收已保存的结论、身份见证和紧凑标记样本，
不读取 Trace、不启动调查、不改变预算、缓存版本或统计人口。`append/identify/merge`
复用原生结论身份、锁点位解码、合并和影响排序；报告模式保留原首因及既有显示规则，
不使用分析阶段的锁测量拆分替代报告的已保存分组，不补造影响。`lock_owners` 仅关联
保存的等待片段。Python 只装配这些窄输入、发布返回行及执行模板显示。

窄 C ABI 能力为 `perfsage_report_projection_abi()==1`，同步调用
`perfsage_project_saved_report(bytes,size,result)`，并以
`perfsage_saved_report_result_free(owner)` 释放原生结果；错误保留 action 与原始原因。
该入口不创建工作线程或运行时状态。标记输入按 `[batch,app,role,frames]` 分批，帧行
仅携带原来源/线程/时间身份及原名称列表；报告和统计均不传输整个 Trace。

`marker_statistics` 在 C++ 按应用/角色及原帧身份最后写入去重，按帧内名称集合统计出现
次数，空名称计数仍由帧数覆盖；批次摘要保持原 Python 默认 JSON 分隔、UTF-8、名称及
帧集合排序和 SHA-256，因此旧 SQLite batches 仍能阻止重复学习。Python 保留 SQLite
事务、持久化、快照及发布去重。缺少新能力显式拒绝，不新增静默 Python 回退。

旧 Python 兼容/oracle 实现保留用于独立行为对照，不由生产报告调用本段已迁移的规则。
该边界是新增窄原生能力，不改变整单元分析 ABI、原始首根因、测量、输出基线及统计口径。


## 2026-11-14：下载前沿与已就绪 source 槽位

本段替代前文版本预取的 2*计算 workers 全生命周期窗口及静态 1..4 槽分配。
版本下载先集中在 8 个尚未完成下载的 unit；待传输 source 数不足下载授予时扩大前沿。
source_finished(source) 只归还下载轮次，幂等处理；输入字节仍到消费端 release(job) 才归还。
每个 batch 捕获所属预取会话，失败/取消的尾部回调不能计入下一会话。共享文件复制窗口不变。

计算准入按当前 ready 集合先授予 source 加权最低槽，再轮转分配余量；上限为
min(source_count, task workers)。未就绪且有序后处理的队首预留最低槽、准备线程和输入额度。
unit 开始后额度固定，C++ source 加载、轻量扫描和自动检测复用同一额度；保留路径冲突、
解析字节预算、输入序归并、取消收拢和证据不足边界。不修改缓存身份、证据或 C ABI。

CompletionWriters.submit 的 unit 为可选诊断标签。只增加结果估算、队列准入等待、
executor 派发等待及 action 耗时计时；writer 数量、单位/字节队列、磁盘限流和锁顺序不变。
不新增 Trace 副本、事实缓存或中间结果落盘。源码模式和 UML 类图权威源同步这些契约。

内存等待诊断补充 available_bytes、memory_sample_complete、unmeasured_processes、root_pid；
继续使用实测进程树 USS 与原预算，不按单 unit 估算乘以并发数，不放宽采样完整性保护。


## 2026-11-14：输入准备与 native 计算分阶段准入

prepared_batches 增加可选 input_prepare(job)、input_workers；回调在独立有界线程池
完成输入准备，compute 回调接收已完成的准备结果，不在准备线程等待计算槽。
原调用方不提供该回调时保留既有行为；非 parallel 路径仍串行准备/计算。

原生编排的准备并发为 min(task workers, 8)，待交接输入最多为该值两倍。准备阶段
使用 0 个 native compute 槽；准备完成后才按同一份 ready 快照分配计算额度。
每 unit 上限 min(8, source_count, task workers)，加权最低额度与固定授予规则保留。
本段替代此前按 source_count 放开上限的策略；不改变 C++ 内部配额或 C ABI。

输入字节在准备提交时预留，交接不归还，到原消费释放点才归还；有序后处理仍为
未就绪队首保留准备窗口、线程及字节/计算最低额度。完成通知不等待状态锁，
忙时由既有轮询发现结果。失败先通知 owner，再取消/排空准备和计算任务并逐项 retire。
排队的可复用 checkpoint 在使用前重新校验冻结源，源变化不得发布缓存结果。

source_prepare 的 unit_phase workers=0 表示未占 native 计算额度，不表示无 CPU 成本；
解压/外部转换仍受准备池数量约束。writer 并发、持久化格式、证据、复制次数和布局不变。

## 2026-11-14：窗口事实查询与根因调查的 source 并行

`measure_scopes` 和首次 `investigate_scopes` 复用 `load_source_lanes`，并行度为
`min(8, leased workers, sources with scopes)`；不申请额外 compute 槽。同一 source
内按原 scope 顺序执行；查询会话、依赖索引与缓存互斥量均按 source 隔离。跨 source
的基线窗口查询仍经其 source 会话锁保护。

依赖查询的预算准入、深度、证据和 continuation/grant 身份保持原规则；既有查询
账本按 source snapshot 分配给唯一 lane，归并保留其他账本项并校验指纹碰撞。
重复 source snapshot、非原生查询适配器或无法安全拆分的预算状态保留串行路径。
递归调查不再创建并行层。worker 收拢后按原 scope 顺序归并结论、证据与诊断，
统一执行最终投影；worker 不更新共享进度。取消和异常沿用 future 收拢及 SourceLease
释放，不新增缓存文件、checkpoint 或事实落盘，不改变 C ABI、缓存版本或证据范围。

## 2026-11-14：完成帧的 source 并行与预算重新准入

完成帧的补充解释、逐帧门禁、元数据补齐及证据裁剪按 source 分 lane，最多使用
`min(8, leased workers, source count)`；同 source 顺序不变，跨 source 只修改不同
数组位置。补充解释先建立原全量只读候选/基线索引，再并行计算，sink 按原位置归并。
全局人口统计、预算、分组与优化组合保持原顺序；证据阈值、完成标记及缓存身份不变。

`FindingRowReader.concurrent_reads()` 默认 false，仅内存数组显式启用；
`FindingRowEditor.transform_sources(control, edit)` 默认调用原串行 transform。
落盘 reader、seekable spill map 保持串行，不新增 spill、writer 或中间结果。

工具后处理已归还原计算槽，故只在工具调用结束后，通过调度回调的
`reacquire()` 临时重新申请同一任务容量内的 1～8 槽，完成/失败后归还。
等待者优先于新 unit 准入；取消/租约校验在状态锁外执行，锁内仅修改额度并通知。
`NativeOwnedOutcome.finalize_frames(..., execution_slots=1)` 将实际授予值交给原生
`execution_control` 校验；旧调用默认单槽。原 C ABI、工具调用顺序与发布流程不变。
取消/异常排空全部 future 后才能销毁输入；不自动发布部分结果。

## 2026-11-15：补齐计算额度与原生预算事务

`completed_frame_workers` 是 Python 原生任务编排的可选补齐额度上限，允许 2～8，
默认仍为 8。`prepared_batches(..., completion_slot_limit=...)` 仅限制 compute 完成、
工具调用结束后重新取得的额度；实际值不超过原 unit grant、8 和当前可用额度。
单 worker／单 source 的实际额度仍可为 1，不将全局补齐策略统一改成 1。主计算、
source_prepare 和下载并发不受该选项影响。取消检查继续在调度锁外，退出沿原 finally
归还额度；无新增线程池、锁、落盘或原生 ABI。2／4 槽用于整批对照，默认不据小样本下调。

direct 完成路径通过移动 assignment 交接 analysis，避免 initializer_list 的 const 元素
复制整份结果。native continuation 只暂存当前 query 的预算分支：查询、取消、异常及
回执构造期间不修改原账本；成功后只以 map 插入或 noexcept Value 移动提交一次。
其他 source、query、grant 及未知字段完整保留，缓存重放不创建额度。回执字段、规范
JSON、SHA256、token、指纹、预算准入与证据检查完全沿用原规则；内部 Value 移动减少
中间复制，不删除持久化字段或改变缓存协议版本。

# 版本总结单独重试控制契约（2026-11-17）

`regenerate-version-summary` 仅对已完成、版本汇总失败或部分可用且保存输入证明有效的任务开放。它经既有 `job_authority.request_resume` CAS、`job_intents` outbox 和新 attempt 运行；`projection.resume_stage=version_summary_only` 逐级传给 worker、`execute_window_task` 与 `analyze_run`，可选参数默认 `None`，不进入冻结分析配置或原生缓存身份。取消后恢复同一重试阶段。

`version_summary_retry_input` 检查实际 run 目录身份、保存版本输入 SHA、分析指纹、操作集合、逐帧答案/配对/边界及辅助统计一致性。engine 另保留源快照、kernel、成功状态和帧卡 schema 校验；任一不符应拒绝该阶段，不能退回 native 或操作/逐帧调查。保存 findings 经既有 `JsonRows` 流式保留，旧版本输入与失败 receipt 不覆盖，新独立目录承载本次重试材料。

仅允许纯宿主 HTML 重投影和版本 LangChain 汇总，不重做匹配，不调用 Codrax，不修改原始 findings 或 Codrax 原文。结果经既有 `SummaryPublication`、publication fence 和 running attempt 的渐进发布生成新 immutable revision，原 artifact ID 更新到新版本；中间失败保留旧可下载报告。终态发布证明与版本汇总完整性分别记录，partial 汇总不能被当作完整生成成功。

版本综合采用 `codrax-frame-conclusions-primary/1`：仅开放操作目录与操作结果分页读取，以保存的 Codrax 逐帧原文为主体，统计只作影响与覆盖辅助；最终生成和复核均保留该工作指南。旧策略生成的完整汇总允许用户显式单独重生成，完成新策略汇总后关闭该入口，不自动重试，不重跑逐帧调查。报告不展示内部汇总框架名称。

版本单独重生成不以操作或逐帧成功为准入条件；保存输入身份/校验和/帧与统计一致性仍必须核验，失败与缺失仅作为覆盖说明，不补跑逐帧调查。超过交互汇总读取预算的保存答案复用 summary_llm 已有无损分片、分批归纳与收敛合并，至多两批并发；只读取保存的 Codrax 原文和辅助统计，不读取 Trace、不改帧答案。
操作时长优先投影保存的原生规范半开操作区间，缺失才读 local_scopes；不从帧首尾拼接，歧义仍未提供。单版本仍展示目标执行覆盖，基线不适用。

## 2026-11-17：跨 Trace 逻辑线程与事件时间兜底（有意业务变化）

本条取代 11-03 参考帧可重复占用和按 source 隔离最终序列的约定。仅重组各 unit 已有
matching_demand 接纳的轻量帧与事件字段，不改变候选掩码、source 加载、轻扫、帧特征
提取或根因查询入口。只保留既有目标丢帧线程人口，不补扫未接纳的正常来源。

同一执行和操作内，PID/TID、进程/线程名一致且已有操作时间映射有效的非重叠来源片段
组成逻辑线程序列；source 身份、帧原始边界及查询定位保持不变。重叠捕获、缺 PID
或缺共同操作时间依据不凭文件顺序合并；不拼接不同执行和不同进程/线程，不直接比较不同来源的原始时钟。

事件对齐仅消费已有 interaction、关键事件位置、生命周期和 semantic 注解；局部序号
不作为跨文件身份。复用有序配对内核，先保留最多兼容事件，再最小化操作相对时间
误差，允许前缀/中段缺失。事件矩阵最多 16384 单元，超出时使用有界前瞻而非大矩阵。
没有可识别事件或时间不足时保留参考边界，不宣称恢复了缺失片段的真实动作身份。

帧分配保持顺序内最大匹配数量，并让严格、参考和时间兜底共用基线唯一占用；同一
基线帧在本次匹配规划中最多分配一次。低相似度不成为统一拒绝门槛。已配对事件
的相对时间用于弱证据/参考兜底，优先于最长帧；没有事件依据时保留既有参考排序。
禁止跨执行 ID 借用基线帧，包括 reference_only；缺少同一执行的基线操作时返回无对应。

扫描/提取验证区分：原始轻扫与匹配候选特征量、查询授权次数，以及最终选中基线
窗口的既有预分析。换帧后窗口内容可以变化；不额外扫描或构建完整 Trace 事实。
缓存随原生构建身份及匹配算法修订失效，不给旧配对结果添加兼容别名。


本轮位置兜底补充：复用已保存的完整操作起止和共同事件，给轻量帧建立前后边界。
时间权重由目标帧到两端的距离计算：wL=exp(-dL²/(2*tau²))、wR 同理，
wT=1-(1-wL)*(1-wR)，形成两头高中间低的曲线；近前端比较经过时间，近后端比较
剩余时间，中间比较区间进度。时间损失和进度损失统一为有界代价；时间尺度先复用
既有 sigma/decay。只有一个可比较边界时不构造进度，也不使用帧数/文件长度归一化。
每对候选只保留位置代价，最终选中行才展示时间权重、进度偏差和下个事件时间差。
这仅调整已有数据的位置兜底，不改变雷达丢帧识别或新增查询。
操作起止只能补齐已有共同事件的区间，不能单独构成事件校准；靠近已校准关键事件
时优先比较双向位置代价，不让其他位置的高候选分数关闭该校准。

本轮分配仍保留 maximum_cardinality_then_target_preference 的次级择优语义；
全局基线唯一占用已经覆盖 strict/reference。将次级目标改成整组总得分最优、
aggregate 覆盖度校正和 fit 改造等属于另行评估事项，不能把设计建议记为已实施。

## 2026-11-17：场景对应与最终帧对校准

操作匹配继续以匹配数量为第一目标，整组固定
基线逻辑线程，严格/参考共用唯一基线容量。已有轻量函数记录中的明确窗口可见性、
焦点和组件属于其 package 的 serviceCreate 可作为有语义的 navigation 事件；SDK
服务异步交付不作为场景边界。仅复用已有
事件遍历，不增加来源扫描或事实查询。已配对事件的阶段冲突保留为择优惩罚，不再
被同操作的宽松兼容结果无声覆盖；冲突候选只可作为 reference_only 保持覆盖。
时间/进度只在最终场景排序中有界融合，不重复累加旧 operation anchor 评分。
时间/进度融合采用显式先验：有可比较位置代价时，位置占比为
0.2+0.6*key_event_weight；靠近双侧共同事件时较高，远离时衰减到进度辅助占比。
这不是标注训练出的概率；最终候选必须自己满足既有事件校准或双侧语义区间条件，
否则保持 reference_only，不能借用其他候选的校准结论。
调用内容、前后上下文继续提供对应证据，目标独有异常不是必须在基线出现的条件；
雷达和帧长仍为辅助依据。原始 doFrame VSYNC 优先于雷达扩展窗口的重叠帧定位，
不能因窗口覆盖前序帧而拒绝已存在的目标帧。本次不改变根因规则与雷达检测阈值。
每个配对的 selection_evidence 包含四个基础标量：identity_score、scene_conflict、
position_cost（缺失为 null）、ranking_score。它们解释择优，不表示准确率；不保存
额外候选数组，也不挤占原有可选审计证据的共享预算。

### 参考定位与窗口阶段校正

事件适用范围由当前逻辑线程的进程身份限定：只合入同进程应用主线程的生命周期，
不能用应用 bind/resume 给另一进程的 SystemUI 启动窗口标定首帧。InputDispatcher
仍按明确应用 channel 提供跨进程输入事件，但只用于属于该应用的帧。
窗口阶段从 enrich 已累计的 VRI marker map 得到 first_layout/relayout/redraw；窗口唯一且
阶段明确冲突时增加 scene_conflict，缺失或多窗口不构成负证据。所有候选继续参与
最大匹配数优先的原有有序全局分配，不新增硬门禁或跨线程借帧。

严格校准路径保留有界行为/位置融合。参考路径先按已有 sigma 分辨率比较事件相对
位置残差的等价带，再在等价带内比较行为、雷达和帧长；不再让远处通用调用的相似度
压过可用的场景定位。双向时间权重继续两头高中间低，两端可信时才补充进度。
local scope 可标注 operation_window_basis=capture_envelope：其起止只限定输入范围，
不作为业务事件区间端点；已有真实操作边界保持原语义。单端事件仅比较绝对相对时间。
该字段经操作目录白名单保留，端点可信度与跨 Trace 逻辑线程的共同操作时钟分离，
不因为捕获端点不可信而恢复按 source 拆序列。
候选排序与整组分配共用同一优先向量；配对增加固定大小的窗口阶段、参考位置等价带
及微秒残差诊断，不保留额外候选数组、不增加扫描或事实查询。

再次布局必须有 relayoutWindow 且显式 first=false；first=true 仍为首次布局，
不能把再次布局归入普通 draw。复用原有场景冲突软代价，不删除或锁定候选；
全局匹配数仍先于阶段一致性，阶段缺失或多窗口继续视为未知。参考路径对同窗口、
同已知阶段记录 window_phase_support=1，未知为0且不记冲突；阶段支持在时间择优
之前比较，不让未知候选与已有同阶段证据无条件等价，不因此升级为已校准配对。
候选阶段支持用内部紧凑字段承载，仅最终 selection_evidence 输出标量；不增加
similarity_components 或候选审计字段，保持既有引用的共享审计预算。
加载/解码/动画沿用
已有行为特征，不要求基线具有目标的异常或相同耗时，不增加应用或帧号特例。
参考候选在同类窗口事务阶段内仍按已有双向事件位置/进度择优，不改变时间兜底。

Codrax 差异问题以目标 Trace、目标帧/线程和现场开头，随后提供基线 Trace 与
“对比基线解释目标劣化原因”的主任务；基线匹配帧列在主任务之后，仅作参考，
不要求直接比较给定帧。自然语言预分析同样使用参考表述，不传入匹配复核决定。
区间请求提示版本为 trace-interval-standard-request/2，避免复用旧问题的缓存回答。

## 2026-11-17：P1-1 缺失特征评分归一化

本条完成前节列为待办的 aggregate/reference 覆盖度校正。身份特征评分共享当前
模型完整的正系数权重预算，不再按每对候选实际观测的特征缩小分母。模型维度仅由
本组现有轻量特征统一确定；整组均未提供的通道不纳入预算，不逐候选重新裁剪。
已观测相似度
为观测项的加权均值，覆盖度为观测权重/模型权重，用于排序的身份分数为两者乘积。
参考路由沿用 main/render/main_context/render_context 中本组可用通道的等权口径，固定总预算，
不因缺失一个通道提高剩余通道的权重。缺失特征仍不写成零值，空覆盖返回零身份分数，
不据此拒绝匹配。选中行独立输出 observed_similarity、feature_coverage；二者都不是
准确率。匹配数量、事件及时间优先级、扫描/提取范围、原生根因规则均不在本项变更。
位置提案的纯行为比较只使用本组声明的行为通道预算，不把该比较未计算的时序特征
计作缺失；前后行为帧定位能力保持。维度判定仅遍历已提取特征，不读取 Trace。

## 2026-11-17：P1-2 雷达与帧长为辅助排序

默认候选排序保留关键事件校准及双向位置依据，可靠行为分数先于雷达标记和帧长。
同等证据下仍可参考雷达标记及更长的已有窗口；既有弱证据最长兜底和显式 longer
偏好保留，不新增低分拒配条件。组内候选审计、最终分配和跨来源择优共用同一
frame_candidate_rank，不再分别维护雷达先于分数的排序分支。真实进程/线程角色
边界、顺序内最大数量、全局唯一占用和禁止跨执行保持；雷达是否丢帧仍仅由原有
有效计数与阈值判断，未选中的基线自身丢帧也继续进入原生预分析人口。

## 2026-11-17：Codrax 实例按实时占用选择

后台逐帧、启动分析及前台调查共用现有跨进程槽锁，选择当前已占用／已预留槽位
最少且有合法空槽的配置实例，空载优先；不再按配置顺序填满首个实例。同负载时
保留调用方顺序，前台继续轮转和按用户公平排队。相同 capacity_key 共用配额。
汇总仍是每程序三个槽，操作工作流使用去重后的配置总槽位；前台及启动仍保留原来的两个槽上限，
其择优也观察后台占用的第三槽。负载指实际锁占用，不以 CPU 使用率或历史计数估计。

现有 OS 文件锁承担容量及崩溃释放；短暂共用选择锁仅覆盖探测与预留，不覆盖材料
准备和进程执行。等待支持取消，非阻塞调用仍可返回无空槽；启动既有超时包含等待。
显式指定单实例的调用保持身份，不改道其他实例。未配置服务槽目录时，仅实例池使用
系统临时目录下的用户级共享槽目录；直接 endpoint_slot 的既有无目录行为保持。
本项不修改 Codrax 可执行文件、Trace 范围、分析规则、提示词或原生扫描量。

## 2026-11-17：P1-3 整组有序全局分配

本条取代前述“次级分配仍为逐目标偏好”的实现状态。每个目标逻辑线程组与一个
兼容基线逻辑线程组进行完整有序分配：首先最大化合法匹配数量，其次按既有关键
事件、双向位置及评分优先顺序优化整组累计质量。可靠分数、弱证据帧长偏好分别
累计，不把纳秒与相似度混成同一量纲。保留弱证据和显式 longer 偏好，不新增拒配门槛。

多个候选基线线程按整组结果择优，不逐帧跨 PID/TID 拼接。数量优先于线程偏好及
单帧高分；同分保持确定性。各目标组仍共享已占用的基线帧键，strict/reference/
时间兜底共用容量，禁止重复基线帧；不跨执行 ID 或操作。这里的全局优化范围为
一个目标逻辑线程组，不宣称同时优化所有线程组的对应关系。非重叠跨 Trace 同一
逻辑线程继续复用已有重组，来源边界保留原查询身份与时间窗。

某帧在任一兼容线程中具有严格事件校准时，不能在另一个线程内降级为未校准参考。
多线程候选的校准预判仅借用现有轻量注释，单候选不增加该预判；无 Trace 扫描、
特征查询或事实提取。分配复用现有 ordered-pairs/加权 LCS 递推，抽出共用内部
头文件；旧 C ABI 的分数求和、次级分数和同分顺序保持。帧路径以匹配数为首维，
滚动评分行和每格一个回溯字节替代原每格 cardinality 整数，不新增候选事实矩阵。
可选审计只保留获选线程结果，沿用既有预算；整组同分不宣称其中每帧都等价。

## 2026-11-17：P2 关键事件优先级连续化

对应同一事件后的首帧保留明确优先；其他事件的排序贡献按到共同前／后事件的
距离连续衰减，事件相对偏移的相似度也连续变化。1 秒和 250ms 作为衰减尺度，
不再是非首帧排序的硬切换。连续权重与行为分数融合，不能仅因极远事件还有一个
微小正权重就永远压过行为。已有双向时间／进度兜底、匹配数量、整组固定线程及
基线唯一占用保持；严格／参考路由仍沿用已确认的原校准规则，不借本项放宽准入。

公开 score 仍是原相似度，独立诊断提供 key_event_priority_weight、
key_event_time_similarity、ranking_similarity，不表示准确率。候选矩阵只增加
两个紧凑 double，新增诊断只对选中行生成，并在全部旧行、帧引用及拒绝审计完成后
使用剩余预算追加；不足时只省略新增诊断，不挤掉旧信息，不提高审计上限。已有近事件注释
之外仅保留前后各一个远邻，不把所有事件展开到所有帧，不新增扫描或事实查询。

## 2026-11-17：对齐 Trace 区间调查

原生 `aligned_trace_context` 仅借用现有 FrameDirectory、OperationBindings、已配对
前后事件及源 Store.first/last 元数据，输出 `aligned-trace-context/1`，不额外扫描或
提取事实。调度范围是正式结果 `frame_match.codrax_context`，不受可选匹配审计裁剪。
每侧六字段为 source_id、thread_id、start_ns、end_ns、trace_start_ns、trace_end_ns；
全部为原始 Trace 坐标，区间半开且不含冗余。无基线帧时 thread_id 可以为 null，
不据此伪造 baseline observation 或占用另一个基线帧。内核、报告卡片、复核投影和
总结事实共用该范围；原始匹配和差异根因的适用性不因此改变。

范围优先级固定为 paired_key_events（共同前后真实事件，双侧均校准）→
same_execution_operation（完整已绑定操作）→ original_traces（用户确认的原始
Trace 兜底）。已知执行／操作身份不等始终不能借用材料；没有这些身份时，仅显式
选定的一目标一基线源可作为原始材料对，不声称已对齐、同操作或已建立逐帧对应。
未知原始 Trace 边界不能推为整文件范围，不为补边界新增扫描。源范围来自已执行
的轻量扫描；原始最大时间点以 +1ns 表达半开上界，饱和时保持 int64 可表达上限。

Python 的 frozen IntervalInputs 只借用五份已保存数据引用，不取得调度、进程或
发布能力。它对区间前后各加 200ms，再与该原始 Trace 范围取交集。按执行、操作、
双方来源与区间分组，同区间多目标帧合并一次调查；每侧最多一份裁片，多来源拆分，
不拼时间线。裁片导出复用原生 export_window；失败不改传原文件。单侧和双侧分别
使用独立指南与标准 --request，JSONL 不作为 Codrax 附件；预分析用自然语言提供，
不把匹配复核判断或其他模型结论当成原生事实。帧列表不是全量覆盖，也不代表唯一
对应；不能因相似度或质量标记高就丢弃其余相关帧。

同一 investigation_id 共享重试、缓存和原始报告，并映射回每张目标／基线关联帧。
报告正文和版本汇总原文只保留一次，帧页按钮仍逐帧可用；筛选计数按帧而非调用数。
缓存绑定区间、成员、来源、原生事实、指南 SHA 和 prompt version，旧固定帧窗口
结果不能命中新策略。每实例三槽负载均衡、按配置总槽位并发操作工作流、无总结总超时、无答案
重试一次、渐进刷新及独立失败行为保持。报告刷新失败不能中止后续调查和最终发布。

## 2026-11-19 总结阶段归还 Workbench worker

调度器观察到当前 attempt 的既有 `summarizing` / `summary_unbounded` 交接后，
将其活动计算和下载额度归零，总结进程不再占用 worker 数量上限或逻辑队列额度。
冻结的 `allocated_workers` 与引擎配置保留，显式恢复重新准入；未接管的存活
`recovery_required` 进程仍按原额度保守预留，不依据旧总结标记释放。
进程树继续留在 active，内存观测、权限、取消、资源监管、退出确认和最终发布沿用
既有实现；共享版本的数据占用互斥保持。释放事件记录 job、attempt 和归还额度。
复用现有调度器及总结交接，不新增线程池、后台服务或原生接口。三平台均走此调度
路径；此变更不改变平台事实、根因或总结内容，真实 Trace 和部署验收另行进行。

## 安卓与卓易通特殊机制帧标签

C++ 帧调查结果可携带 `special_frame_tags`。每项包含 `id` 与 `evidence`，同类每帧最多一项。
有区间证据时附 `duration_ns`，按帧窗口裁切并取区间并集。Shader 合并编译切片与阻塞贡献区间。
GC 合并执行 Running、实测等待和阻塞线程 GC Running 的交集。JIT 合并同进程编译切片的重叠时间。
无障碍取关联唤醒区间或接口切片，Binder 退化取 reply 到帧开始的间隔。只有瞬时点位时省略时长。
使用 source 内的 Trace 时钟和半开帧窗口。JIT 按帧所属进程与明确 ART 编译切片的时段求交。
Shader 采用帧线程和已关联 RenderThread 的编译点位或既有毕昇编译线程阻塞贡献。
GC 采用帧线程执行、实际等待或既有阻塞线程在贡献区间上执行 GC 的证据。

无障碍优先使用当前帧已关联唤醒链中的无障碍进程或帧内 `IAccessibilityManager` 点位。
没有这两项时，查询同 source 无障碍 Binder 线程在帧开始前最近的完整 reply 切片结束，
间隔至多 70ms 时以时间推断打标。卓易通按实际来源以及已观察到的宿主和客体线程归属取证。
鸿蒙原生本次不产生这些标签。

Python 报告投影透传目标及基线各自的标签。帧卡片头部以 ms 显示时长，可按标签名称搜索。
标签与根因、问题统计及版本差异分别存放。缺字段的旧卡片按无标签显示。

### 三平台丢帧卡片状态标签

`analysis_policy.frame_context_tags` 默认开启，同时控制首帧、后台帧、未送显帧、测试影响帧。
这些标签只投影到已进入帧卡片调查的丢帧。后台帧按应用自身生命周期或同一可识别窗口的可见性状态判断，
状态必须覆盖完整帧窗口。卓易通按实际证据区分宿主和客体。
未送显帧须有同一应用帧身份关联的实际呈现记录，且全部相关图层明确丢弃。
鸿蒙及卓易通宿主也可通过 `DropBuffer` 确认，要求同一队列与序号的本次提交代次，
复用原生生产调用关联到帧线程，且没有同代次消费成功或帧内未确认终态的同进程提交。
无法区分帧 token、图层、代次、完整性或终态时省略标签。
测试影响帧匹配帧参与线程的函数，或该帧既有依赖线程和依赖窗口内的函数。
`hidumper` 匹配忽略大小写，时长为帧内已知区间并集。只有瞬时证据或状态时不附时长。
首帧要求唯一关联的应用帧线程内出现明确首绘点位。ArkUI 的 `UIVsyncTask` 还须同时满足
`firstDrawFrame:1` 和相同 VSync ID。普通触摸后或生命周期后的第一帧不据此标记。首绘点位只说明身份，不附时长。

### Running 的 CPU 亲和与容量取证

采集适配将同源 sysfs 容量记录投影为 `cpu_capacity_topology`，以实际 CPU ID 索引容量和来源引用。
容量冲突按该 CPU 未知处理。同源采集头声明 `# codrax_cpu_cluster_order: ascending_cpu_id` 时，
可复用已采集频率策略成员关系，或通过同步变频和一致的限频证据分簇，再按簇内 CPU 编号排序。
簇数由证据决定，产生的 `capacity_rank` 是相对等级，同源实测容量优先。范围查询在同一 TID、源与切入时刻
将 Running 区间和该次 `next_info` 关联，生成 `constraint_running_placements`。
原生归因要求实际运行核在允许集合内、允许集合每个 CPU 的容量已知、源内有容量严格高于允许集合
上限的 CPU。结论 `cpu_affinity_capacity_limit` 追加到补充解释，按交集后的 Running 区间并集
计量，应用既有影响门槛，保留原首因。该计量描述切入约束下的实测运行时长。
使用鸿蒙调度记录的卓易通结果延续该来源边界。显式 Android/AOSP 不应用鸿蒙 `next_info`。
