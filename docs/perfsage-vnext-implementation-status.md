# PerfSage vNext 实现状态

> 记录边界：本页保留注明日期的实现与验证记录，历史测试数量不是当前全量回归结果。当前入口和配置见 [vnext 使用说明](perfsage-vnext-usage.md)，最新结构等价回归与现存失败见[维护记录](code-maintainability-review.md)。

更新时间：2026-09-28。本文是 `perfsage-vnext-design.md` 的实现对账，不替代设计，也不把合成测试等同于生产验收。

逐交付门的证据与未完成项见 `perfsage-vnext-acceptance-audit.md`。

## 当前可运行闭环

`scripts/run_trace_vnext.py` 已提供 `doctor / verify / probe / import / analyze / resume / continue / revise / render / status / cancel / run / compare / reconcile / benchmark / stress`。统一入口可显式使用 `perfsage vnext ...`，同时保留 `perfsage-vnext` 和脚本入口；没有 `vnext` 子命令时旧 `perfsage` 行为完全不变，因此开发期和回滚不需要替换生产旧流程。`doctor` 会在正式分析前检查核心依赖、配置、报告资源、工作区写权限和可选 C++ ABI，避免运行数小时后才发现部署错误；`verify` 可在安装后直接运行丢帧、启动、报告、缓存与计划修订的完整冒烟验证；`stress` 单独生成不同内容哈希的 100／1000／3000 份 Trace 压力样本，不依靠重复内容去重冒充吞吐。

已完成：

- 单文件或目录递归导入、内容哈希、目标/基线来源隔离、相同内容解析复用；
- 正式 vNext `import/run` 可选接入既有 provider 的 `list_operations/load_events`：只读取点击、滑动和生命周期元数据，不加载 provider 帧表；校验与操作归一化后固化到不可变导入清单，帧匹配按用例、执行和操作范围消费，同一运行恢复时不重复调用 provider；
- 启动分析已移除启动专属轻量 Trace 解析链，复用 vNext 的格式探测、事实版本、阶段缓存、C++ 紧凑索引和窗口化事实物化；provider 仍只提供启动里程碑、主线程与 Trace 定位；
- 文本、gzip 压缩文本、显式 `trace-data` systrace HTML，以及单一有效载荷受限 ZIP 的 ftrace 子集解析，包含调度状态、同步 marker 树、按 `(pid, name, cookie)` 精确配对的异步 marker、唤醒来源、优先级、CPU 频点、严格配对的 CPU idle 区间、blocked reason、允许非重叠 transaction ID 复用且拒绝并发歧义的 typed Binder 端点、block IO，以及按事件族/CPU/向量严格配对的 IRQ、softirq、IPI 区间；HTML/ZIP 证据行号明确标记为提取载荷行号；
- 可选的二进制 Trace 转换适配层：只接受配置白名单扩展名，调用显式版本化的外部成熟转换器并读取本次调用的落盘文本产物；空文件、超预算、非 UTF-8、仍为二进制或没有受支持事件的结果均拒绝，成功结果按源内容和转换器身份缓存，再进入同一事实模型；
- Python/NumPy/C++ 算子对照：状态时长使用前缀和批量查询，竞争线程按线程批量覆盖全部窗口，函数窗口相交使用受限 NumPy 分块或 C++ sweep-line；可选 C++ ftrace 层在一次扫描中提取物理行、标准头、时间戳、TID、CPU、事件名、严格字段列，并对连续且完整的输入直接重建状态区间、唤醒等待边和同步／异步 marker 函数树；损坏、身份歧义或连续性不足时对应语义分支回退 Python，Binder、IO、中断等状态机继续由 Python 实现；C++ 未构建时显式失败，不静默冒充；
- JSON/JSONL/CSV 外部丢帧与启动指标；既可导入适配器提供的 present fence 信号，也可从文本 Trace 中按显式事件/字段映射一次提取 present signal，按活动序列、display、layer 和物理/虚拟显示隔离，优先使用槽位差精确计数，缺槽位时才使用明确刷新周期估算；外部指标失败或为空不会触发静默换源；
- 丢帧计数账本、启动耗时中位数、可信样本 W/I/P/N、无逐次配对时的启动 cohort 中位特征比较；显式 ComparisonContext 支持不同目标/基线 sample ID 的一一配对、执行全集、排除项、暴露量和规范化资格，并真正驱动观测级 Trace 对比；机制证据账本记录每条证据所属 W/I/P/N/未匹配类别、时间区间和状态，W 恶化覆盖按样本并集计算；
- 状态优先的确定性调查、结构化 DecisionRecord、支持/候选/不足分级；
- 唯一精确源码符号核验、优化候选和可证伪验证步骤；未通过唯一源码核验的候选仅保留为证据，不在报告中冒充可执行处理建议；
- 决定性异常选择、机制分组、历史重复问题标记；
- 不可变约束修订：`revise` 创建带父任务身份的新运行，保留旧结果并复用解析／浅层／深层事实，只按新的线程或机制约束重算调查、分组、建议和报告；
- 全量浅层状态/函数扫描后，仅对选中目标异常及其可信配对或启动 cohort 基线补取唤醒链、竞争线程、频率、idle、Binder、IO 和中断事实；同一 Trace 的线程排名窗口、浅层查询和未命中的深查窗口均批量送入 NumPy/C++ 算子，不再逐窗口重建索引；报告产物保留深查与仅浅查观测数量；
- 解析、格式适配、事实查询、异常选择、调查、指标账本和 Codrax 协作均使用显式组件语义版本，不再把整个 Python 模块文件哈希塞入解析缓存键；浅层观测、深层区间事实和调查有独立版本化缓存，大载荷使用内容寻址 gzip 分片（SQLite 仅保存校验元数据）；失败不写成功缓存，并支持 BrokenProcessPool 顺序降级、进度与事件日志；`status` 按阶段汇总首次计算、校验命中、损坏重算、并发等待后复用及相同内容复用原因；任务恢复与调查续查已分开，预算耗尽的唤醒图保存 frontier，`continue` 只从未完成 frontier 增加节点预算并生成新的分析 generation；
- 导入后每次分析、恢复和调查续查都会校验外部 Trace 路径仍与导入时 SHA-256 一致；文件被覆盖或删除时不复用旧解析／分析结果。可续查结果携带查询身份、语义版本、来源和业务依赖指纹、请求与完成覆盖、局部原因、质量缺口、实际预算、generation、停止原因和续查令牌；来源变化会拒绝旧令牌；
- `cancel` 通过运行目录中的持久请求实现协作式停止，阶段／批次边界会检查请求，Codrax 子进程等待期间也会检查并终止；终态记录为 `cancelled`，已成功缓存的事实不被伪装成失败，显式 `resume` 清除请求后续跑；
- 浅层观测、同一 Trace 的深层窗口和确定性调查使用批量缓存查询／提交；单个业务指标修订只失效实际关联到该指标的 Trace，不再使同侧全部 Trace 的浅层缓存失效；重复质量缺口按 Trace／原因限频并输出汇总计数；
- 无标签目录先对全部帧样片段建立轻量 cohort 摘要和稳健阈值，再只把异常候选、正常反例、基线与来源代表展开为完整观测；候选总量、摘要保留量、预算遗漏、遗漏异常和来源覆盖写入 `fragment_inventory`、任务图、覆盖统计及对账包，不以静默丢帧换取速度；
- 通过既有模板生成自包含 HTML 报告，保留原有导航、卡片、筛选、表格和时间轴风格；页面按输入中实际存在的应用／用例／操作／帧维度自适应，维度完整时仍输出六页，缺失维度不生成空页；比较区明确展示比较资格、双方执行量、原始指标、单次中位数、四分位范围及合资格规范化结果，问题卡沿用同一比较血缘；vNext 仅提供新的分析数据适配层。
- 可选的 Codrax 单帧协作：仅对选中且确定性证据仍无法解释的目标丢帧委托；多个可执行配置提供有界并发，使用 Codrax `--root-causes-out` 落盘 JSON 信封，对 available/unavailable、schema v2、超时和失败分开处理；严格保留 `causal_qualifier`/`impact_caliber`，只有 proven 结论进入已支持根因，frame_unproven/not_applicable 保持候选，随后再由 PerfSage 进行版本级分组与影响聚合。
- 可选的块 IO 文件身份转换：Trace 内严格配对后的 `dev/sector/nr_sector` 按来源去重后一次批量交给独立转换适配器，结果通过版本化 JSON 文件交付并单独缓存；映射成功时调查结论和分组使用规范化文件身份，遗漏、歧义、失败和超时都保留原始 IO 事实并形成可见质量缺口。
- 每次完成分析或调查续查都会自动提交 `reconciliation.json` 对账包；整包递归移除本地来源路径，已知路径替换为稳定 source_id，未知绝对路径显式脱敏；导入反馈会生成不含原始载荷的最小复现记录。自适应分组记录特征选择、归一化、阈值、成员、缺失与离群，正常反例会降低分组结论并使依赖它的建议失效。

## 验证

- 当前命名为 vNext 的测试选择已通过；另有 `native_trace` 等公共事实层测试不在该名称选择中。既有强制 C++ 扫描／调度语义层和区间算子回归继续保留，本轮机器未配置原生库，因此未用缓存结果冒充重新验证。
- 全仓回归：1303 通过、18 跳过、0 失败（`tmp/full-regression-vnext-r28.xml`）。该回归除既有缓存、阶段识别、marker/调度完整性和无标签片段规划外，还覆盖显式 present 事件提取、精确槽位计数、活动序列隔离、物理/虚拟显示隔离、external 模式禁止静默回退、显式跨侧样本配对、暴露量规范化、多指标分别规范化、机制账本并集覆盖、语义版本缓存、缓存命中/修复原因、导入快照变更拒绝、协作式取消与恢复、续查协议、受限 ZIP Trace、资源事件-only Trace 识别、二进制 Trace 严格转换适配、官方 HiTrace 复合容器扩展名，以及转换前输入预算拦截；Codrax／IO 转换结果只能来自本次调用的落盘文件而不能来自 stdout 或历史残留文件。
- wheel `tmp/dist-r28-direct/perfsage-0.1.0-py3-none-any.whl` 已在带系统运行依赖的全新虚拟环境中安装；安装后的 `perfsage-vnext doctor` 通过 Python、NumPy、Jinja2、jsonschema、运行配置、报告资源和工作区检查，证明入口和非 Python 资源不是依赖源码目录偶然可见。
- 安装态端到端 `verify` 的 26 项检查全部通过。除 deployment、丢帧配对、报告、任务图、决策、自适应六页、自动对账包、启动比较、自适应页面和约束修订外，还强制核验 W/I/P/N 转移账、W 机制并集覆盖、状态优先查询计划、报告比较口径、缓存原因审计、协作式取消与恢复、受限 ZIP、二进制 Trace 落盘转换、对账包血缘、预算续查，以及通过真实子进程和落盘文件完成的 Codrax／IO 转换协作；本次独立安装态主报告为 `tmp/installed-verify-r28/20260925-160916-265ec963/report.html`，启动专项为 `tmp/installed-verify-r28/20260925-160925-ac25046b/report.html`，Codrax 落盘专项为 `tmp/installed-verify-r28/20260925-160926-8ba52e4c/report.html`，IO 转换专项为 `tmp/installed-verify-r28/20260925-160929-1688ff5c/report.html`。
- 100 份不同内容哈希、20 cycles、8 worker 的 NumPy 合成压力运行成功：100/100 来源完成；全量摘要覆盖 2000 个片段，展开 423 个完整观测并对 340 个异常候选深查，1577 个普通片段只保留在 cohort 摘要中；带 Python `tracemalloc` 的冷运行约 52.52 秒、Python 峰值约 63.5 MB。改造前同档为约 80.27 秒和 187.8 MB，观测数为 2000。该结果只证明当前合成批量路径，不代表真实格式、3000 份规模或业务准确性验收。
- 12 份文本启动 Trace 冷运行成功，12/12 解析，8 worker 约 7 秒生成报告；该样例没有导入启动指标，所以只证明格式/事实闭环，不证明启动业务准确性。

## 明确未达到生产验收的边界

- 尚未替具体厂商自动判定哪一种 DMA fence 是 display present；当前文本 Trace 直接提取要求平台适配器明确声明真实事件名和字段映射，防止把 acquire、release 或 GPU fence 猜成上屏。
- gzip 压缩文本 atrace、systrace HTML 与受限 ZIP 容器已可直接读取；Perfetto protobuf 和 HiTrace 二进制已具备严格的外部转换适配面，但仓库不内置厂商二进制解码器，必须配置并联合验收真实转换工具。ZIP 当前有意只接受一个受预算约束的文本或 HTML Trace，避免多 Trace 被错误拼成同一时间轴。
- 官方 FrameTimeline 身份不完整；轻量时间线的相邻边只表示时序，不表示因果。
- 锁 owner、Binder 等待 owner、IO 文件路径归属仍不支持；现有 typed 端点/请求证据不会升级成不存在的 owner 结论。
- 已记录 `sched_process_fork/task_newtask` 与 `sched_process_exit/free` 的 TID 生命周期，跨多个 incarnation 的查询会停止而不合并；缺少生命周期事件的真实 Trace 仍需验收，跨平台优先级语义也尚未统一。
- C++ 当前覆盖单次扫描的文本头、严格调度／marker 字段、UTF-8 输入校验、干净输入上的调度状态区间、唤醒等待边和同步／异步 marker 函数树重建，以及热点区间算子，使用显式分配／释放 C ABI；尚未覆盖 Binder、IO、中断等完整语义状态机，因此仍不是完整原生 Trace 引擎。现有实测中稀疏函数窗口相交约为 NumPy 的 3.25 倍，8 万事件的扫描、调度语义和函数树建会话约为纯 Python 的 1.37～1.60 倍；下一步应继续下沉批量资源语义热点，而不是增加逐事件 ABI 调用或外围流程。
- 生产切换仍处于关闭状态；D6 真实数据对账、格式覆盖和回滚验收尚未完成。

## Codrax 复用结论

Codrax 的 `internal/tracequery` 已作为语义和反例参考，采用了严格 typed 身份、局部完整性屏障、唤醒者不等于阻塞 owner、时序不等于因果等规则。Go `internal` 包仍不直接外链；对单帧深度分析改用 Codrax 已有的正式 CLI 交付面：`--request` + `--htrace` + `--root-causes-out`。PerfSage 读取落盘的 guaranteed-delivery JSON，不解析面向人的 Markdown/stdout，不绕过 Codrax 对 schema v2 根因和可用性状态的约束。
