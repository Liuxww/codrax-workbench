# PerfSage 架构迁移与团队开发计划 V1

## 窗口下载去除独立 16 并发上限（2026-10-14）

按用户配置控制窗口 Trace 获取，删除 `window_inputs.py` 中 1–16 的独立拒绝条件；下载编排保留 Python。函数签名、返回与跨语言接口不变，无新增类图类型。用 32 个相互等待的合成下载验证实际同时执行能力，并保留去重、预算和取消回归；不扩大为解析／计算并发策略变更。

## 当前整模块重写 源事实模块

按用户最新授权采用整模块实现和一次集中验收，不继续逐函数迁移。源事实模块使用 QuerySession ABI 1，一次接收全部可注册线程的窗口；C++ 内部完成状态、函数和竞争线程测量，Python 恢复来源与标签。原逐线程联合查询的生产分支删除；明确不支持的数据仍走既有独立参考域，原生能力不匹配报错要求重建。会话共享不可变线程索引，结果独立拥有数字列，跨进程恢复不运输句柄。FactIndex 的 open_query_session 与 query_source_batch 同步权威 UML；模块只是整个调查引擎的事实入口，不认定完整帧调查已结束。

实际构建 build/perfsage-source-session-20261014.dll；源事实、代际、等待链和上游查询集中组合 59 passed（7.24 s），包含禁止调用原逐线程查询、数字列对照、先释放适配器／会话及批量错误不发布部分结果。没有再次运行完整 Trace，也不宣称额外端到端提速。服务和默认库尚未替换。

## 当前修正：按版本操作缺失可诊断（2026-10-14）

原文件名传递、失败准备结果复用和延迟来源的工具目录修复落在工作台输入与任务装配；逐帧诊断附着现有 `local_tools.apply_scopes`，不扩充匹配业务规则，不把日志迁入计算内核。准备覆盖状态为新增可选字段，旧输入兼容成功覆盖；新输入保留失败事实，允许按已注册工具重新获取。修改契约与 MetadataPreparation 类图同步；现场定位步骤见 `docs/workbench-internal-version-adapter-guide.md` 的操作缺失诊断节。

## 当前局部迁移：主线程／渲染线程责任路径（2026-10-14）

本次按用户要求改变完整 postAndWait 的分析口径：把该段主线程调度替换为同帧 RenderThread 调度。点位识别、完整性与帧边界验证、并集、半开区间划分落在 `native/decision_projection.cpp::perfsage_frame_handoff`；`analysis/frame_handoff_kernel.py` 仅装配绑定，`analysis/frame_scope.py` 查询归属区间并组合共用根因输入。没有完整交接的既有行为不变，不恢复其他暂停中的内核迁移。

帧展示与根因取证使用独立字段，帧展示保留主线程原始状态；双侧覆盖、函数负载、等待和场景分析使用责任路径。内核为新增导出，更新时需要重新编译，旧 DLL/SO 不能运行新路径。已完成历史结果不自动重新分析。行为测试见 `tests/test_frame_handoff.py`，合成测试不能替代真实平台 Trace 验收。

## 当前修正：恢复系统扩展前的 Fence 与新版概览（2026-10-14）

用户反馈前两次链路改造效果下降，当前窗口入口恢复应用侧 PresentFence 等待／信号关联和长帧／多短帧分析，不再主动追加鸿蒙侧系统线程。相关决策按 AGENTS 约束迁入窄 C++ 旧 Fence 接口，保留原语义；不通过直接覆盖旧文件撤销其他修复。此前端点／扩展链说明仅保留历史及旧结果兼容用途。

概览试行 supported-mechanism-overview/1：新分析写入该报告标记，以全部已支持机制而非首条结论形成问题列表，按去重量化耗时排序；分布每观测仅选最大已量化机制。首条根因、旧统计、原文、事实和确认账本保留；旧数据没有新标记时仍输出旧报告契约，不更新冻结基线。新增原生统计只处理紧凑测量头部，Python 做来源准入、规范标签和发布。更新需重编译并创建新分析，已有报告不自动重写；真实数据效果仍需验收。

## 2026-10-14 后续修正：恢复应用侧主分析

用户撤销端点链路主导分析方案。当前入口由 Fence 倒序定位应用范围，之后恢复原长帧／多短帧分析。主线程＋RenderThread 联合事实与首根因保留；能匹配同一应用帧的其他线程作为附加证据合并到这一帧，未匹配则不关联、不降低状态。下节端点方案只保留已实现内核／旧结果兼容说明，不再描述当前主入口。新增窄 C++ 匹配接口，无 Python 近邻匹配决策；部署需重编译。已完成报告需新任务重新生成，冻结基线不更新。

## 2026-10-14 窗口 Fence 业务修正

Fence Chain ABI 由 2 升为 6（输出 22→24 列），部署必须重新编译原生库；旧库明确报告需重编译，不增加 Python 静默替代。新增原生窗口选择、间隔贡献排名和解释覆盖率入口，Python 仅装配事实、安排共用根因查询和投影报告。CompThread 改为结束时间落入半开窗口，报告改为每窗口一个条目；未关联帧及窗口外前序 Fence 端点仍保留。卓易通改为 CompThread 直接回溯 AOSP，不经 RS 两线程；前后关联点完整时，各线程按自身前后切片结束时间连续取证，不裁剪到观测窗口。典型长帧为重点代表，不能丢弃中间其他短帧、长帧及非绘制工作。原找帧兜底命中同样为 found，不降级。共用根因组合点不建立另一套规则。

这是用户指定的业务变化：边界盘点、窗口主结论、页面数量和解释统计会变化，不属于结构输出不变迁移。事实缓存 schema 和单阶段根因规则不变，已有已发布报告不自动重写，需重新提交分析；旧报告缺少覆盖字段保留证据不足，不为展示重新调查。冻结输出基线不重新生成。UML 权威源同步 ScopePlanner 和 StatisticsProjector 的真实职责；Python 输入、预算、取消、恢复和发布不迁入 C++。

优先解决 4000 Trace 的端到端处理效率。以现有行为契约为基线，逐步替换职责，不先重写整个工作台，也不将全部 Agent 与演进能力列为上线前置条件。

2026-10-14 增量实现：常见阶段的高负载解释复用 analysis/phase_work.py 的正常帧紧凑统计与单项选择。frame_mechanism_results 共用入口接入；持久报告准备在原 cohort 扫描中汇总并传入 phase_work_references，避免每个目标批重复遍历普通帧。首根因、查询范围、预算、缓存 schema 和暂停的内核迁移保持既有约定；新增补充结论属于明确业务能力变化，通过行为测试验证，不重生成冻结基线。

同日纠正新增策略的实现边界：低函数覆盖的阻塞线程退化及阶段子函数加权选择已进入 native/decision_projection.cpp；analysis/supplementary_decision.py 只提供原生绑定和显式旧库 oracle，sparse_blocker.py / phase_work.py 准备事实并投影选中结果。Python 仍有其他兼容规则与补充策略，不能将本次两个入口称为全部根因迁移完成。独立新库、默认库、Python 3.8／3.12 分别验证，原始首结论不变；没有恢复其他暂停的迁移阶段。

2026-10-14 下载写锁优化：VersionSourceLifecycle 的既有并发 acquire 通过 version_transfer 选择 UploadSink 的只读流容量检查；链接下载复用同一模式。逐块下载不再申请服务 SQLite 写事务，最终 publish 事务重新校验容量及 attempt。直接上传保留原串行约定；没有增加调度器或 C++ IO 编排，保持 Python 负责接入与运行、C++ 负责分析计算的边界。

## 现有代码到目标边界

2026-10-14 候选数值跨层收尾：合并双帧ABI 6在原调用输出五状态主机制来源，支持域直接使用原始候选贡献／上界，不再从投影重算等待或GC量、再拼NumPy表核对。删除_same_candidate_rows；来源或数量不对应时恢复记账并走原完整调查，不混用部分槽位。零贡献回退与上游优先级-only贡献由C++保持原口径，新库构建后六模块91 passed，现有5对帧完整结论全等。中位22.94／22.28 ms收益很小，不称明显提速。整帧10、测量绑定5、准入2与缓存版本不变，部署需重编译；默认库及服务未替换，源会话与整体门禁未完成。

2026-10-14 双帧头部计算收尾：Pair Admission ABI 2 以原始起止时间和状态量代替旧时长输入，在同次准入返回两侧时长、总差及五状态差。paired、paired_facts 与合并帧直接复用，不在准入之后再次计算；普通独立测量与未支持输入继续原完整参考约定。原18列输入／13列输出原生实现已替换，doctor和绑定需ABI 2。新库实际构建后六模块86 passed，现有5对帧与独立准入参考的完整输出全等。该对照中位23.97／19.66 ms，不是旧ABI逐项隔离测速，也不代表完整Trace任务吞吐。源会话和剩余门禁仍未完成，服务与默认库未替换。

2026-10-14 上游函数装配收尾：trace_pipeline_vnext 的 Running 阻塞线程无 Sleep 后继时，仅准备一次最终函数身份视图并交给事实合并；删除被覆盖中间树的构造，混合 Sleep／Running 继续保留调查身份和递归路径。数值合并仍交既有 C++，函数 ID／call_identity 等业务展示身份留在 Python。相关五模块 94 passed；现有 Trace 派生事实 15 个作用域、537 条函数完整装配全等，交替七轮中位 13.20→10.96 ms。此为局部准备验证，完整源会话和整体门禁未完成，服务及默认库不变。

2026-10-14 双帧投影收尾：paired 直接消费合并内核／独立整帧批次的首分支投影，不再重复进入相同根因入口；保留其他状态调查和完整依赖节点解释，以既有作用域身份防止变化约束的复用。删除无调用的 _leaf_function_load 旧别名及兼容导出，未删仍被实际入口使用的独占统计。相关七模块组合 84 passed，现有 5 对帧完整结论全等；投影次数从 3 降到 2，交替七轮中位耗时 20.07 ms 对 22.39 ms，未证明稳定性能收益。不改变 C++ ABI 或默认库／服务，完整源会话与剩余四文件迁移仍未完成。

2026-10-14 等待函数定位收尾：DependencyInvestigator.locate_blocked_calls 通过 perfsage_blocked_leaves_many 对一个作用域的全部已选等待区间一次定位；源列借用，上游合并的合法单线程函数只解码一次。节点树、包装穿透、子区间并集和 Binder 父节点由 C++ 复用，旧单区间原生符号删除，Python 单区间入口委托同一实现。递归事实交付也批量提交已选区间，短 Sleep 过滤、查询次序和预算保持。最终等待链与双帧相关组合 89 passed；现有事实 15 个作用域／116 个等待区间选择全等，批量定位中位耗时 27.08 ms，对照逐区间调用 269.94 ms。这是定位阶段收益，不是完整任务或 4000 份规模验收；四个主链路文件的剩余迁移清单保持，不增加新优化方向。

2026-10-14 中断差值收尾：测量绑定／合并双帧ABI 5通过三列资源身份连接直接绑定原Running调查，删除调用前的Python中断差值预计算。既有数值、键归一化与正增量判据保持，整帧ABI 10不变，部署须重编译。代码、契约及行为验证同步，不以此局部步骤代替完整源会话或规模验收。

2026-10-14 根因诊断统计收尾：整帧ABI 10在原调用内返回函数完整性计数和已知状态总量，等待链投影通过BlockerEvidence窄字段借用结果，不重复扫描；标记解码和文字恢复仍为Python职责。双帧绑定／合并ABI保持4，不改变取证、预算或输出，部署需重编译。

2026-10-14 上游事实数字合并：FactMaterializer.merge_disjoint_scope_numbers在既有_sleep_scope_facts事实交付后调用一次C++归约／排序，替代_merge_interval_results内状态、优先级及竞争贡献等Python算术。保留函数身份、证据装配、首次元数据、超界精确域及原查询预算，不把此准备步骤称为整源会话已完成。

2026-10-14 阻塞线程网络见证迁移：合并双帧ABI 4沿用测量绑定ABI 4，扩展17项机制排除轴，把同次网络输出接入等待链贡献与最终裁决。有效主结论优先、原网络输出顺序和身份／调度守卫保持；只删除该已支持域因网络见证回到Python再提交裁决的路径。没有改变查询、预算或持久版本，部署需重编译。

2026-10-14 资源差值同次交付：测量绑定ABI 4／合并双帧ABI 3直接读取已测量资源槽位并返回差值，替代返回后的数值拼列和第二次提交。函数与资源整数比较在原测量／调查调用内完成，Python只恢复身份和字段；无调查分支及不支持数值域保持独立完整测量。默认公开资源投影不变，部署需重编译；完整递归事实交付仍未迁完。

2026-10-14 合并双帧复用函数比较：测量绑定ABI 3／合并双帧ABI 2直接交付四轴、差值和排序，Python不再重新提交函数差值，最终函数见证也复用同一排序。完整资源投影仍单独有界，不称为全部一次调用。部署需重编译；缓存身份、输入顺序、预算和取消边界不变。

2026-10-14 进度与容量收敛：ProgressWriter 与 JobProgressSnapshot 对应 workbench/job_progress.py，运行进度以 attempt 隔离的 worker／monitor 文件快照接入 worker、Scheduler 和控制台投影；不再写服务数据库，最终快照合入状态事务。IO／编码失败是非致命遥测告警。02-runtime、01-application 同步该实际窄组合点，组件仅接收目录及任务身份。容量以 limits.workers 为唯一 worker 权威，prepare／analysis 共享额度，下载／扫描／解析／本地工具去除独立固定 8／16 上限；max_parse_workers 只保留兼容别名。解析去掉 Trace 大小预测预留和额外百分比上限，继续依据真实 USS 与配置预算。上述均属 Python runtime／输入 IO 编排，不涉及 C++ Trace 计算责任；输出规则、取证和缓存身份不变，运行策略有意变更单独验证。旧并行下载的 HTTP 到达顺序不属于返回顺序契约，恢复测试核对次数和最后补下载；acquire 返回源顺序仍保留。

2026-10-14 双帧测量投影收尾：paired_facts 的函数整数增量和影响排序、资源整数增量迁入 pair_admission.cpp 的批量投影。普通测量与合并帧均直接借用共用 measurement_columns，不先生成中间函数字典；异常数值保留既定精确参考。删除重复列提取包装和旧逐对投影回调参数。频率标量及帧头差值、候选组织和递归事实交付仍未全部迁完，不将该步称为四个主文件全部完成。

2026-10-14 进程树内存修复：按本节 workbench/scheduler.py 与 worker.py 的 runtime／infrastructure 归属，保留 Python OS 观测与运行策略，不迁入 Trace 的 C++ 计算内核。ProcessResourceSampler 对应 process_resources.sample_tree，ProcessTree 和 ParserAdmission 共用 USS 观测；Scheduler 的预算取消、新任务准入和解析准入同步切换，RSS 不再用于判定。旧 max_tree_rss_bytes 字段及 RSS 诊断保留兼容，新增 USS 峰值与采样完整性；Windows Job 保留所有权和进程数限制，提交内存硬限制退出，由 USS watchdog 共用口径。02-runtime 类图同步实际共享组合点，行为测试覆盖共享映射、真实 USS 超限、子进程数、读取权限和取消宽限期。

当前M04组合点为analysis.paired_frame_kernel：配对整帧ABI 1一次执行双侧测量、整帧、候选贡献及最终裁决，测量绑定沿用ABI 2资源轴。core和frame_kernel提供共用的准备／投影接口；Python恢复文字和证据位置，支持域不再提交一次最终裁决，也不保留过渡的测量整帧分支。原准入前移，排除配对不再复制函数列表或测量明细，混合批只编码通过准入的双侧事实。不修改版本级双侧基础统计。该步没有增加服务或公共配置；未支持调查域、递归源事实和完整KernelSession仍按原计划收敛。

| 现有实现 | 目标责任 | 迁移方式 |
| --- | --- | --- |
| workbench/app.py、operations.py、assistant.py | presentation／application | Web 与自然语言共用 AnalysisApplication，分离理解与副作用 |
| workbench/scheduler.py、worker_capacity.py、worker.py | runtime／infrastructure | 保留当前取消和进度行为，收敛全局资源与持久工作单元 |
| vnext/engine.py、run_pipeline.py、window_tasks.py | application／runtime | 提取 WorkPlanner 与阶段活动；现有入口委托同一协调实现 |
| importer、local_tools、version/shared providers | application／ingestion | 元数据前置，传 ManifestRef，按需获取 Trace |
| trace_pipeline_vnext.py、trace_streamer 适配 | ingestion／facts | 保留官方工具与原生兜底，统一质量、身份、时钟与紧凑事实 |
| analysis/*_kernel.py、native/frame_engine.* | KernelClientPort／native | 薄适配，统一会话与 batch，不重新翻译已验证机制规则 |
| rules.py、explanations.py、paired.py | native 规则／依赖／差异模块 | 行为对照逐分支迁移；旧 Python 仅显式 oracle／回退 |
| matching、marker history、sequence kernels | native MatchingEngine | 特征和推理高效执行，离线学习独立版本化 |
| codrax_runner、llm_runner、report_answers | investigation | 统一受控工具和状态；深化与独立审查不混用输入 |
| result_store、population_evidence、aggregation | history／publication | 紧凑资产与外存汇总，报告不重复调查 |
| report、legacy_report_adapter、archives | publication／infrastructure | 只读结果投影；发布与安全清理独立 |
| knowledge、官方代码映射、历史案例 | knowledge | 版本关联与访问域，逐步增加演进和修复建议 |

这些是职责映射，不是立即移动所有文件的指令。先按边界提取与验证，再调整目录。不能仅把大函数拆成很多包装类就声称完成架构。

## 实施顺序与阶段门禁

| 阶段 | 交付 | 验收后才进入下一阶段 |
| --- | --- | --- |
| P0 契约与测量 | 冻结范围／身份／结果及预算契约，建立端到端性能基线 | 基线异常目标完全改善样例；部署 profile、阶段剖析、固定输出与取消恢复可重复 |
| P1 统一工作单元 | 元数据前置、双侧基础测量、目标问题深查、有界流水线 | 改并发／完成顺序／重试保持调查计划；同单元预算幂等；按字节背压 |
| P2 内核会话 | 只读紧凑事实、索引复用、统一 batch、减少重复打包 | 结果一致；CPU 与驻留额度分开；native 取消与 watchdog 停止可用 |
| P3 外存产物 | 增量资产、修订、查询快照、发布状态与安全清理 | 不重复计数；晚到解释不改变旧快照；报告不分析；崩溃可恢复 |
| P4 持久集群 | Temporal／PostgreSQL 权威协调、节点亲和与故障重试 | 丢确认／取消发布竞态／失联隔离均正确；旧 owner 无法提交或虚假释放容量 |
| P5 智能与历史 | 深化／旁路、组件代码、历史轻量比较 | 可执行因果条件；盲审防派生结论泄漏；缺组件映射只限制相关解释 |
| P6 受控演进 | 独立验收集、冻结门槛、绑定批准、知识／策略／模型发布 | 兼容与正确性分别评估；批准不可挪用；可回退且不重写答案 |

单机 P1 至 P3 使用与 P4 相同的工作单元与引用契约；若 P4 适配先完成，可提前启用，仍不能用框架升级代替吞吐验收。上线门禁是主链路真实规模耗时与正确性，不是完成某个类或部署了集群。

## 团队开发规则

### 新增与修改的实现语言门禁

本节与根目录 `AGENTS.md` 的 Python / C++ 落点规则一致，适用于新增功能、缺陷修复和性能优化。
实施前依据架构契约、迁移计划与实际调用链确认职责归属，不能仅按当前文件语言选择修改位置。

| 所涉及职责的状态 | 本次变更必须完成的工作 |
| --- | --- |
| 已完成 C++ 改造 | 直接修改 C++ 实现；Python 只做必要的绑定、装配、编排与投影调整，不覆盖内核决策 |
| 尚未改造，但已规划进入 C++ 内核 | 同步迁移本次涉及的职责，在 C++ 实现新要求并接入实际调用链；不得仅扩充 Python 后推迟迁移 |
| 未规划进入 C++ 内核 | 保留 Python 实现，不把接入、业务与运行编排、受控 LLM 调用或报告发布强行迁入 C++ |

混合职责分别落到所属层，边界不明确时先澄清契约。局部迁移是当前需求实现的一部分，
不意味着自动恢复无关暂停阶段或启动全量重构。既有阶段门禁及预算、取消、恢复、缓存和冻结输出约束继续有效。

验收必须区分迁移的行为等价性与新需求的有意业务变化。涉及 C++ 时构建并验证真实原生调用路径、
行为对照及相关性能，不能用 Python 回退测试或未被调用的原生实现代替验收；无法验证时明确记录未完成项。
Python 兼容实现仅按既有显式 oracle／回退约定保留，不新增默认静默回退或两套独立演进的规则。
跨语言接口变化同步契约、UML 权威模型与行为测试。

### 通用开发与验收约束

- 每个领域指定负责人，负责边界、契约测试和兼容性；不限制其他成员提交修改。
- 变更前区分结构、性能、业务与安全变更。业务语义变更单独说明，不夹带在 C++ 搬迁里。
- 跨域变更更新 UML 权威模型、契约和 ADR，再更改实现；生成图由同一模型更新。
- 测试分为接口替换测试、内核行为测试、原始样本对照、分布式故障测试和规模性能测试。
- 控制面与内核可以按版本独立发布，能力与 ABI 明确握手，不因同名符号存在就认定兼容。
- 兼容实现有迁移范围、观测指标和退出条件；不得长期保留入口各自漂移的规则。
- composition root 装配基础设施，模块内禁止服务定位器、可变全局单例与反向导入。
- 不自动提交真实 Trace、私人配置、密钥或企业代码知识；文档例子只使用合成身份。

## 待冻结的运行决策

业务已指定单机 4000 份量级对比 <=8 小时为上线底线，理想为分布式 2–4 小时，越快越好。端到端计时包含排队与全部必需阶段，不能只统计计算时间。

指定硬件、数据字节与事件规模、冷热缓存、并发负载、磁盘／内存预算、集群共享存储、Python 运行时与离线依赖、模型数据出域政策仍需冻结。配置入口为 performance-profile.json。尚未完整的环境配置不影响先实现契约，但不能据此宣布性能验收完成。

acceptance-cases.json 将评审项映射为实现验收场景。仓库设计一致性测试只检查文档模型与样例，没有执行目标调度器或内核，不能替代将来的行为和真实规模测试。

用户已在设计评审后授权以控制台为主分模块执行效率重构。当前进度与每模块替代、验收、旧实现清理见 batch-efficiency-plan.md；不得把计划中的后续能力当作已经实施。

当前P2数值状态组合点为FactQueryIndex.state_source：规范五状态源在C++拥有不可变轴，Running、等待图及后续函数上下文共享同一代际。StateSource包装只装配输入、能力和生命周期，根因及统计仍在原共同模块；跨进程只传事实，不传源句柄。独立Running保留非规范状态声明用途，旧等待源重复状态登记已删除。此步骤消除登记复制，不代表Python事实展开、递归交付或完整KernelSession已迁移。

等待链组合点现为analysis.sleep_source：DependencyInvestigator.plan_sleep_chain通过Sleep源ABI 1在共享等待图上一次规划全链，替代旧递归交付回调。事实管线注入窄query能力，按原节点／区间次序一次交付辅助事实，再恢复标签；计划释放早于查询、共享预算只在成功后提交。此步没有接管辅助机制的所有计算，也没有合并三个双帧计算阶段，不能代替完整KernelSession或跨并发一致性验收。

窗口扩展组合点为fact_generation.reuse_generation及FactQueryIndex.fork_unchanged；仅同一不可变适配器的类型化事实可跨代际保留引用，不迁移调查决策。状态源ABI 2使用perfsage_state_source_update同步复用前代轴及登记变化轴，旧冷登记接口删除；初次也委托此入口。对象来源证明不进入事实字段或持久结果，Python装配和C++共享拥有者边界保持。

首次状态列组合点为prepared_states.StateColumnsBuilder：NumPy收集已装配数值，C++准备ABI 1验证并交付独立只读轴，PreparedStateTarget只提供存在性及原子安装。interval_ops的私有预备构造借用该轴，公开构造继续完整验证；state_buffer_kernel支持只读输入。只接管状态列准备，不表示字典事实装配、函数／事件编码或完整整帧调查已迁移。

### HTTP 直链接入的当前组合点

workbench/link_inputs.py 对应类图 LinkInputAcquisition，app.download-links 仅验证/登记，worker 的 prepare 分支执行下载后委托 common preparation；version_path_downloads.download_url 与 UploadSink.finish(dataset_context=...) 是共用传输和带 attempt 栅栏的发布接口。未将 HTTP 下载加入分析决策，也未改变普通 Trace、窗口或确定性规则。已有版本下载保留 version_context 兼容接口，普通上传和共享目录无需迁移；新增字段存于原 request，无新增数据库表。
### 当前结果保留实现

共享目录发现/准备继续位于 workbench.inputs，共用 source_identity 的 immutable_shared/1：新准备的已注册兼容根原始 Trace 也走现有元数据身份分支，不重新定义文件身份。InputProgress 只负责节流和进度投影，worker 的既有 save_projection/公开 execution_progress 对接控制台列表与详情；CIFS 返回的 OSError 归为可重试输入不可用，不发布不完整发现清单。旧已发布内容身份与取消/恢复约定保留；内核 D 状态不能由 Python 异常转换解除。

丢帧版本任务已将输入获取接入既有 case_scheduler/engine 用例执行组合点：window_tasks.submit_source_plan 冻结小型源计划，run_pipeline.AnalysisContext 注入 BatchSourceLifecycle，workbench.VersionSourceLifecycle 拥有下载与原始资产回收。调度器预留 worker/驻留字节，检查点提交并关闭查询后再释放原始资产；旧版本准备继续委托同一 version_transfer.acquire_item。只接通 Trace 丢帧入口，不代表启动、独立窗口或分布式资源租约改造已完成。

result_retention.working_targets/clean_completed_run 是各入口共用的独占文件规则；workbench/result_cleanup_plan.py 只提供所有权与完成证明，result_cleanup.py 负责重新验证、共享派生数据脱离和后台回收，Scheduler 只触发独立维护线程。类图 RetentionService 同步计划/执行边界。任务执行 facade 的可选 defer_retention 用于宿主最终状态，未引入配置系统或不同分析规则。迁移旧共享缓存采用证明后回收，未知/未完成消费者继续保留，不能直接把整个工作区当作可删除缓存。

对话控制台实现映射：ConsoleIntentRouter = workbench/assistant_intents.py，资源绑定与字段契约保持在 assistant_actions.py，assistant.py 组合 builtin / model 回答；ConsoleActionExecutor = web/app.js 的 applyAssistantPlan / assistantRunMutation / runAssistantAnalysis。自动执行只移除已明确指令的二次 UI 确认，继续委托原分析、输入、任务与账号 API。01-application 类图同步逻辑值与模块，未为图中的名称增加包装类。模型声明不得授权执行，根因规则、取证、预算与缓存版本无迁移；任务操作、来源解析、取消/会话与 API 权限行为测试是上线门禁。

### 服务写事务边界审计（2026-10-14）

UploadSink 的项目容量串行化改用独立文件锁，字节写入与目录扫描退出服务写事务。dataset_deletion 与 version_lifecycle 共享数据集文件锁，按快照复核、不可用标记、事务外清理和短事务结果登记执行。VersionInputRelease 模块共用于用例释放和 acquire_item 的中断释放恢复；类图 02-runtime 同步该真实组合点。共享缓存先取得引擎锁并验证文件，服务事务只复核登记快照和原子脱离；报告证据的编码移到事务外并批量发布。未接管分析决策或改变冻结输出，未新增表、部署参数、线程池或延长数据库等待时限。

并发行为验证通过主动暂停 unlink、flush、目录扫描与共享所有权证明，要求另一个服务写事务在暂停期间完成；同时覆盖不可用标记、中断释放后的重新获取、清理失败重试、共享别名以及恢复／新输入登记时放弃旧清理计划。清理未完成的展开资产继续计入容量是独立的可靠性修复，使用既有配额回归验证，不重生成冻结分析基线。

### Binder 包装层归属修正（2026-10-14）

后续高负载校验将调查版本升为 42-running-load-evidence：纯等待／零 Running 的函数在阈值为 0 时仍为证据不足，调用次数单独增加不支持高负载。普通非零 Running 判定及首根因顺序不变，墙钟详情仍保留。需重新编译原生库；已发布报告不自动改变。

更新需重新编译 C++ 内核；旧库缺少 perfsage_function_wrapper_abi 时，Binder 范围显式回退 Python 参考实现。调查决策版本从 40 升为 41-binder-caller-attribution，使新调查不复用旧事务根因。事实缓存及存储 schema 不变，已发布报告不自动重写。重新分析后，原 Binder transaction 叶子名称改为有效父调用，父调用的独占耗时包含事务包装层自身贡献，独立真实子调用仍分开计量；父调用缺失时该函数根因保留未明确状态。非 Binder 的规则优先级、名称及统计不变。此项属于明确的业务修正，不更新冻结基线来掩盖失败。
# 窗口找帧兼容补充（2026-10-14）

窗口合成链路没有可分析帧时接回原应用帧查找；两种命中同样为 found，不以兜底身份降低取证状态。原帧选择决策局部迁入 native/fence_chain.cpp，原 Python 选择保留为显式测试 oracle，不在运行路径静默替代内核。需重新编译原生库。已发布报告不自动重写，重新分析后才产生新找帧状态；本次没有更新冻结基线。

### 2026-10-14 多线程用例准备的 spawn 解析池

Python 运行编排在进入 prepared_batches 前创建一个显式 spawn 的 ProcessPoolExecutor，容量使用任务已经分配的 workers；AnalysisContext.parse_executor 只暴露 ParseExecution.submit。用例准备线程借用同一池，按原用例槽位预约提交，包含单 Trace 用例；不在这些线程内创建嵌套进程池，不依赖平台默认 fork 或 GIL 锁。池跨用例、解析分块和目标／基线复用，先排空准备线程及查询资源，再关闭解析池。未进入用例流水线的兼容入口也显式 spawn，单 worker 保持原进程内路径。共享池的 SYS 结果使用既有 store reference，避免在队列中序列化完整 Trace。

不增加并发阈值或启动方式配置；不改事实、取证范围、结果顺序、缓存身份、取消检查及既有 BrokenProcessPool 重试约定。故障涉及 Python 进程生命周期，不属于 C++ 根因计算迁移。

### 2026-10-14 非单一身份 batch 的剩余容量补位

prepared_batches 不再用 case_identities 数量判断是否独占全部 workers。使用独立运行缓存、parallel=True 的 batch 按 min(剩余容量, Trace 数量) 预约槽位，不拆开共享用例／未知身份 batch 的比较作用域；有空闲继续接纳后续 batch。按版本的 source plan 和共享目录的 run 缓存入口共用此实现。已就绪事实仍持有原驻留槽位，字节预算仍约束接纳；消费、预算推进、检查点和清理次序保留。旧共享缓存 parallel=False 保留串行隔离。

此为用户授权的运行准入策略变化，原先 ambiguous batch 独占／串行屏障断言更新为补位行为测试，未重生成冻结分析基线。只修改 Python 调度职责，不改变 C++ 根因、比较范围、缓存版本或取消／失败资源回收契约。本次解决身份数量造成的空闲容量不接纳，不宣称串行检测、分块屏障或按顺序调查已全部消除。

### 2026-10-14 批量入口持续补位与计算／驻留分离

当前实现 supersedes 前述“已就绪事实占用计算 worker 直至消费”的描述。prepared_batches 的单一 coordinator 在准备计算完成后归还计算槽位、继续接纳后续 batch；文件驻留字节仍到有序释放时才归还。接纳同时检查既有实际 USS 预算，不增加预估内存比例或固定 ready 数上限。未知大小的原字节准入约定保留。消费、外部预算推进、检查点与清理按输入顺序；取消等待周期检查，退出先停止接纳、排空生产者、释放未消费资源。

_prepare_case_execution 在取证后执行 _calculate_run_roots，借用运行所有者的 root executor；RootCalculations 只保存现有计算结果和缓存／策略身份，不复制整份 Trace。_investigate_run_evidence 消费该结果，外部 LLM／Codrax、决策登记及验证仍保留既有顺序和预算。C++ 根因与既有检测规则未修改，Python 只改变运行编排；不新增 Python 数值规则或默认静默回退。

解析按单个来源滚动获取、拷贝、提交共享 spawn 池与补位，删除整块等待；SYS 使用既有存储引用，不经队列复制完整事实。版本来源通过现有 acquire([source]) 逐份获取，已下载来源可立即进入解析；实际来源头部回填到 case manifest，释放仍受原身份／attempt 栅栏保护。独立 Trace 的既有 jank detector 并行调度，别名借用按事实身份排他，指标和来源结果仍按输入次序装配。bounded_results 按完成补位、按输入顺序交付，保留同源互斥、错误与取消；完成结果占用的是结果存储，不再占计算许可。

新任务选中后使用当前可用 worker 与实际需求分配，不再按队列长度提前平分并冻结。既有运行／恢复任务的冻结 worker 配置仍保留，全局容量始终 limits.workers。目录输入未知文件数不再被单个目录描述限制为一 worker；prepare_dataset 与 prepared_metadata 接受内部 workers 分配，候选身份检查、操作及独立目录 map 提取共用容量，输出和发布顺序保持。目录枚举仍保持授权及稳定遍历语义。

已知大小版本文件在下载前、项目容量锁下预约一次预期字节，私有 part.capacity.json 保存该文件承诺；_disk_usage 计实际文件及剩余承诺，不重复计费。下载块无 SQL、目录扫描或共享写锁，文件完成后原短事务重新校验并发布资产。未知大小下载和普通上传沿用原检查。发布／中止后清理承诺；已无 part 所有者的迟到承诺不计容量，清理失败只告警，不删除已发布资产。预约不是新持久数据库表或逐块进度写库。

OutputSizeSampler 将可选报告目录统计移出 dispatcher，按 attempt 隔离、同一任务仅一个扫描在途，使用最后有效值；首次／失败明确未测量，不因辅助 IO 卡住取消及其他任务调度。已配置输出配额在实际观测返回后继续执行。所有本次接口变化只涉及 Python runtime／输入 IO；事实／分析缓存版本、冻结输出及第一条根因口径不变。

补充准入约定：队列长度不再限制新分析任务的计算 grant；准备任务涉及慢目录／工具 IO，仍按独立待办公平共享空闲容量，防止一个目录阻塞其他路径。逐 Trace 拷贝只预检自己的 namespace 和已解析祖先，不递归枚举其他正在释放的 namespace，保持链接拒绝和外部输入保护。
