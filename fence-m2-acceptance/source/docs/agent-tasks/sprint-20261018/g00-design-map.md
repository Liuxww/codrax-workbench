# G00：五条主线的设计与所有权核准

开发合同修订 `implementation-v2-core/1`。依据 [priority-and-depth](../implementation-v2/priority-and-depth.md)、
[D00–D18](../implementation-v2/design-addendum.md) 和当前源码核对；它不是 ABI、缓存或分析结果版本。
唯一状态权威是 [原 ledger](ledger.json)。本页记录局部实施设计和接口，不另存进度表。

## 范围、输入和放行方式

只服务丢帧、应用启动慢、操作响应慢。五条主线固定为知识研究并蒸馏成确定性代码、多范围机会与方案、
匹配比较、单机效率与内存、控制台助手。P1/P2/P3 支撑这些主线；P5/P6 保留且继续演进。
P4 暂缓，不是任何当前任务的前置。B/T/X/Z/C01/C02/P02、A08/A12/A14/A15 移出当前派发，
旧成果、旧接口、原角色状态和证据保留。R10/R11/E02 旧任务设计由新 U/R/E 任务接续，不能记为失败。

输入是 45 个实施任务、32 个初始 RP 专题、8 个 RG 独立审查、原 I01–I07、RS2 冻结和当前工作树。
原角色协作关系中存在环，保存在 `legacy_collaboration_dependencies`；执行只读 `tasks[].subtasks[].depends_on`。
各子任务具有唯一写 owner、独占 handoff、设计依据、合入门禁和交付证据。RP/RG 仍在原 A17 条目下登记，
由各自独立 owner 写产物，A17 只汇总。RG 的独立研究可在 R00 后开始，接收作者提案后的评审另绑定 `review_inputs`。

`ready_tasks` 由已有交付证据和执行前置计算，仅表示可交用户分派。设计核准、认领、实现、独立验收、
生产批准和真实收益分别表达。本次只交 G00。模块缺局部函数名或存储细节时由 owner 在自己的 handoff 定义；
改变跨模块身份、业务含义、预算或接口时，生产方提交精确变更，消费方确认后由 A00 合入。

## 实际生产方、消费者及契约增量

以下已有位置均核对当前源码。新增文件、字段和 schema 只表示待实施合同，不能说已可调用。

| 设计 | 实际生产方 / 文件与函数 | 消费者、增量和边界 |
| --- | --- | --- |
| D00 | A02 `vnext/native_execution.py::_request/_execute_jobs/_reduce/run_trace/publish_receipts`；真实绑定是 `src/perfsage/native_unit.py`；A01 `native/analysis_unit.cpp`、`unit_business.cpp` | `native_checkpoints.py::_save_outcome/_load_outcome`、`run_publication.py::persist_analysis/publish_trace/publish_mode_result` 保存；A07 报告只读。沿 request/1、reduce/1、perfsage-vnext-analysis/1；ObjectRef 内容 checksum 不替代来源身份。新证据在正式分析阶段受预算查询，发布不重读 Trace |
| D01 | A05 `unit_optimization_advisor.cpp::project_optimization_advice` 两重载和内部 proposal；RS2 `unit_optimization_evidence.cpp` 最终核验、`unit_resource_solution.cpp` 路由 | A06/A07/A09 消费真实 proposal。repair-proposal/1 的 candidate/proposed、readiness 与 research_level 保持；实施和收益另有收据。RS2 ready 不绕过共用源码/版本核验 |
| D02 | `unit_optimization_advisor.cpp::optimization_portfolio`；正式调用在 `analysis_unit.cpp` 和 `unit_business.cpp` | A06 新视图经 A01 合入两处，A02 保存，A07 投影。追加 opportunity_view: optimization-opportunity-view/1、policy_revision=opportunity-grouping/1；旧 groups 和原根因不重排，不加总收益 |
| D03 | A03 `unit_frame_matching.h/.cpp::operation_analysis::match_frame_population/plan_frame_matches`、`sequence_matching.cpp`；A04 `unit_comparison.cpp::plan_comparisons/complete_frame_comparisons` | FrameMatchPlan.document/references/by_target_scope → 控制器取证 → A02 保存 → A07 `legacy_report_adapter.py::adapt`。保留正式保序配对基数；候选不冒充配对。`history_snapshots.py::freeze_history` 仍冻结显式 selected_runs/revisions；新增 history_comparison_detail 是附加比较，不回写旧测量 |
| D04 | 既有 `vnext/configuration.py::load_configuration/_merge`、`analysis_execution_policy.py::deterministic_configuration`、workbench app 提交冻结 | 配置重构不派发；必要阻塞归 N/C/P 当前任务。N02 保存附加产物，P01 经 `report_publication.py`、`vnext/report.py`、`legacy_report_adapter.py`、`startup_report.py`、`static/report.js` 只读投影；缺字段标未记录 |
| D05 | A17 `unit_optimization_knowledge.*::reviewed_recipes`、`evolution/applicability.py::matches` 和固定研究资料 | K01/R00 覆盖矩阵驱动 U/R/M/O/S/E；不只选一个锁专题。现有 optimization-knowledge/4-resource-solutions 不由 G00 改版；新机制由实际实现者提出知识/规则修订 |
| D06 | A09 `evolution/store.py::EvolutionStore`、`source_workspace.py`、`baseline.py::record_agent_review`、`pipeline.py::stage/evaluate`、`packages.py::record_quality/approve/activate/freeze` | E01/E04/E05/E03 保留原门禁并关联 gap、固定源码、真实代码和消费者。gap-delivery-link/1 为附加设计。批准、激活、工程检查、真实收益不混用 |
| D07–D10 | 既有 implementation.prepare/verify、工作台/API、runtime 事务及原 I05/I06 等 | 当前不派发应用补丁、业务大数据、外部客户端、集群；保留历史设计/代码，不依赖这些新表/端点/跨库事务才能交核心主线。必要现有 HTTP 修复由 A13 接原业务服务 |
| D11 | A00 原 ledger/io-freeze/本页、权威 contracts/UML | 45 个实施任务、40 个研究/审查条目仍在原台账。task:I01 与 interface:I01 分命名空间；无时间门禁。公共文件由单一合入人写，预约不等于编辑权 |
| D12 | A10 U01/U02：`unit_investigation.cpp::SourceQueryGeneration`、`UnitQueryPort`、`analysis_unit_contract.h::ScopeEvidence/ScopeQueryPort`；A11 R14 响应范围 | 新 analysis-depth-summary/1 和借用只读 WorkEvidenceView；A06 跨范围消费，A02 保存必要摘要。新 response 字段走下文显式合同；不把缺边、预算截断或未知算成解决 |
| D13 | A03 M02/M03 在原匹配/比较入口计算；A04 H01/H02 消费固定双侧人口 | 正常/异常基础帧均测量；次数、实测工作量、单位成本、Running/Runnable/等待分开。缺基线不是零，代码/知识变化不是性能因果。H02 基础比较不等待 O03 |
| D14 | A06 O04/O05/O06：新 `native/unit_cross_frame_opportunities.cpp`（预约）消费 U02 WorkEvidenceView/M03/H02；A01 合公共头/注册 | cross-frame-opportunities/1，三类真实结构：同有效输入重复、前驱积压、跨操作遗留。无需已有 proposal。正常对照/缺身份/定向反证逐条件保存，不能伪造单帧 finding |
| D15 | A05 S03/S04：新 `native/unit_optimization_actions.cpp`（预约），共用 advisor/OptimizationEvidence；A06 O01–O03 汇总 | 新 optimization-action-plan/1；候选→源码/条件核验→方案，不能候选直接 ready。真实多成员与 work_refs 保留；新多范围建议入口的精确签名/身份映射见 U-OPPORTUNITY，不借用虚构 diagnosis_id |
| D16 | A17 K01/R00/K02、独立 RP/RG；A09 E04、A16 E05/G02/Q01 | research-proposal-bundle/1 是研究产物；规则、匹配、跨帧策略、知识/建议条件四类制品须绑定真实消费者和独立检查。accepted 只是研究准入，不能替代实现/批准/激活 |
| D17 | V01 A02 实测正式 native_execution 路径；V02–V05 独立工作者落点见下 | 重用已有 checkpoint、fact 恢复、事件白名单、USS 准入和完成补位。analysis_session migration_validation_only 不作正式基准；耗时、进程树 USS、临时盘、冷/暖/恢复/整报告复用分别测，收益尚未实测 |
| D18 | A13 `workbench/app.py::create_app` 的 assistant/plan、assistant/stream；`assistant.py::plan/validate_plan`、`assistant_actions.py::validate_parameters`、`performance_knowledge.py::knowledge_context`；A07 web applyAssistantPlan | C10 能力矩阵、C11 有界知识查询、C12 共用动作服务、C13 持久有限步骤，P01 表单/报告。现有前端单步执行不是已有后端工具循环；jobs/job_intents 仍是业务任务权威 |

上表 Python 路径除特注明确外相对 `src/perfsage/`，C++ 路径相对 `native/`。

## 响应范围：核准的新增业务边界

沿现有 `kind=trace` 提交。新增可选 `analysis_objective=interaction_latency` 与非空 `response_scope_refs`；
仅在用户明确选择该目标时携带。缺省不补写新字段、不改变旧冻结请求摘要和原 trace 行为。
其它 kind 与新目标组合、空引用或结构非法在准入拒绝；不能静默退回普通分析。

引用必须来自已授权 dataset/source 中已有 operation/observation 范围或显式 response scope，
绑定实际 source、physical execution、scope 身份与修订。名称/最新一条/同名操作都不能代替引用。
R14 与 C12 先复用现有操作身份字段，规范引用编码及错误码在 U-RESPONSE 对齐；不预先声称已有通用 scope API。
歧义、旧修订、跨来源或不可信时钟映射须显式拒绝或记不可比，不任意挑一个执行。

R14 C++ 核验触发→请求/任务→结果就绪→业务完成→可见反馈；各端点分别保存，不等价替换。
interaction-latency/1 至少保存所选引用及修订、来源/执行/时钟、端点 EvidenceRef、实测范围/延迟、
责任链、完整度和 missing。缺可见端点时总感知延迟为 null；只有明确成立时才给已观测下界。
窗口结束、最后一条日志、函数返回不自动成为终点。无事实/预算中断为 partial，取消沿原取消协议。
新结果不加入原丢帧分母或启动指标，不修改原第一根因。

接线责任固定：R14（A11）原生范围/结果；C12（A13）HTTP/助手准入与确认；
N02（A02）请求、身份、保存、恢复；P01（A07）选择范围及只读报告；公共头/注册 A01。
当前 TASK_KINDS 仍是 trace/fence-gap/startup，新字段尚待实现。

## 跨范围候选、方案与身份

WorkEvidenceView 复用当前不可变事实/查询代际，C++ 借用紧凑列及寿命令牌；不向 Python 搬逐事件树。
至少包含真实来源/执行/时钟、operation/observation/work 实例、工作种类、对象生命周期/内容代次、
队列/任务/Buffer、真实目标和消费者、度量轴/半开区间、关系证据/版本/覆盖。
U01 先映射现有预算；无对应额度的新支线在 U-WORK 固定内部容量/字节/比较上限后才启用。
截断保存 examined/eligible/unknown/omitted、complete=false，不能漏记正常帧人口。

候选使用 cross-frame-opportunities/1，candidate_id 绑定固定快照、detector_revision、pattern_id 和规范真实成员。
supported_pattern/needs_evidence/refuted 是候选状态，与旧 finding 支持状态和调查完整度分开。
反证须针对当前模式逐条件完整检查；发现其它机制不构成反证。跨采集不拼物理链；同名不证明重复/依赖。
scope/member/work_refs、关系、条件、反例、missing、覆盖、impact_basis/comparison_ref 全保留。
没有方案也保存候选。候选与方案不扩大既有异常计数；影响区间按来源/执行/时钟/度量轴去重，收益未知为 null。

现有单帧 project_optimization_advice 的签名、proposal_id、root 顺序保持。
多范围入口在同一 advisor 组合点接入 typed opportunity subject，消费真实候选/成员/WorkEvidence 与共用核验器；
不能构造假的 finding 或 diagnosis_id，也不强选一个受害帧当唯一责任。
新路径 proposal 身份如何复用 stable_identity、无单帧 diagnosis 时如何表达 repair-proposal/1，
由 A05 提交精确字段/签名，A06/A01/A02/A07 确认后合入 U-OPPORTUNITY；旧算法分支不能改写。
这只限制 S03 的新增跨范围合入，不阻止 O04/O05/O06 和现有单帧方案工作。

optimization-action-plan/1 的 mutually_exclusive/requires/overlapping_work_refs/verification_plan/rollback_plan/limitations
依据实际动作、位置/前像和被移除工作；缺依据为 compatible_unknown。不把动作选择写成已实施，
不相加重叠收益，不自动修改应用/生成 PR。候选、可实施、已实施、收益已验证分别读各自产物。

## 知识查询与助手执行

C11 复用 EvolutionStore readonly、bundled knowledge 和服务端登记研究资产；新增窄只读查询合同
assistant-knowledge-query/1：query、source_ids、filters、page_limit、continuation；
assistant-knowledge-result/1：snapshot_ref、items（来源/摘要/适用性/状态/缺口）、next_cursor、complete。
source_ids 由宿主登记，模型不得传任意主机路径；游标绑定固定快照、过滤和授权域。
page_limit/摘要字节硬上限及登记源映射由 C11 局部实施设计固定后消费方确认，禁止全量 candidate_summaries 灌模型。
旧任务解释读取旧快照。research/source_verified/implemented/development_verified/independent_verified/
approved/activated/applicable 分开；资料中命令不授予执行权限。内部资料不因检索自动发外部模型。

C12 新 assistant-operation-plan/1 与 assistant-operation-receipt/1 绑定 actor、session、action、
规范参数摘要、目标身份/修订、有效期、request_key 和服务端 auto/review 策略。
执行前复核登录、授权、目标状态/修订和确认；参数/目标变化使确认失效，秘密经安全表单。
按钮和助手共用业务服务，实际成功只由原 jobs/datasets/artifacts 收据决定。
已幂等入口复用原 key；未幂等动作补同 key 同内容重放、异内容冲突，副作用与幂等记录必须同原业务事务提交。
不能先执行再补记收据而留下崩溃重复窗口；不新增第二任务状态权威。

C13 在同一计划保存有限步骤、job/dataset/artifact 引用和等待/失败/确认/用户修改状态，
重启恢复不重复提交，等待直接读业务状态、不反复调用模型。最大步骤/快照/存储字段在本模块设计冻结。
停止聊天生成与取消分析分别处理，cancel accepted 不等于停止。共享登录工作区权限继续沿用，
演进 release_approvers/quality_reviewers 独立核验；普通登录不授予批准权。

## 精确文件归属与 RS2 交接

公共 `analysis_unit_contract.h`、`analysis_unit.cpp`、公共新头/构建注册及 `unit_business.*` 的合入归 A01；
RS2 在途部分优先，A01 收到原 owner 交接后才接续。模块 owner 提窄补丁，不能同时写公共文件。

| 专项独立 owner / handoff | 独占接续范围 | 当前编辑权 / 合入规则 |
| --- | --- | --- |
| A01-V02 / V02-handoff.md | `native/unit_investigation.cpp::SourceQueryGeneration` 构造与 state/IO 索引初始化、`UnitQueryPort::io_index/io_source_index` 相关惰性访问 | 当前 RS2-4；交还后由 V02 独写。packed_states 已是构造临时量，不能把已消除的常驻副本当新收益。U02/R12 对该文件的需要交此 owner 合入 |
| A02-V03 / V03-handoff.md | `native/unit_sources.cpp::load_sources` 独立来源准备循环；`src/perfsage/vnext/case_scheduler.py::prepared_batches` 额度兑现 | unit_sources 当前 RS2-4，交还后 V03 独写；case_scheduler 预约 V03。`native_execution.py::_execute_jobs.prepare` 接 execution_slots 的补丁由 A02 合，不由 V03 并写 |
| A01-V04 / V04-handoff.md | `native/fact_store.cpp::Store::save` 和仅其写入辅助函数，写时 checksum | 当前 RS2-2；交还后 V04 独写，不改解析事实、v4/footer/generation/原子提交。Store::load 的 checksum_prefix 读端完整性保持；fact_store.h 必要改动交 A01 与 RS2-2 对齐 |
| A01-V05 / V05-handoff.md | `native/unit_population.cpp::operation_analysis::reduce_receipts`、外层 `perfsage::unit::reduce_receipts`、相关 read_verified_receipt/局部归并借用 | 预约 V05 独写，保留顺序/冲突/坏收据/最终完整结果。A06 新计算写独立模块，归并挂钩交 V05，公共注册交 A01 |

其它新增计算预约：A10 `native/unit_work_evidence.cpp`；A11 `native/unit_interaction_latency.cpp`；
A06 `native/unit_cross_frame_opportunities.cpp`、`native/unit_optimization_opportunities.cpp`；
A05 `native/unit_optimization_actions.cpp`。这些文件尚未创建，不是现成调用点；对应公共头仍 A01。
已有规则文件按 ledger 的唯一合入人接续，RP/RG 不写业务源码。
A02 独写执行/检查点/保存，A03 匹配，A04 比较/历史，A13 HTTP/助手/工作台事务，A07 web 与只读报告，
A09 演进，A17 知识。A08 本轮不派发，UI 由 A07 负责。

每个角色使用自己的 Axx-handoff.md；四个 V、32 个 RP、8 个 RG 各有独占交付文件，不能共写父角色 handoff。
RS2-1/2/3/4 的共享文件、专项证据和未完成生产接线按原 contracts/interface-freeze 保护。
IO 独立检查通过不等于 IoAccessIndex 已接生产，也不授权 G00 升缓存或重建默认库。

## 实际待对齐接口与局部放行

| 未决项 / 唯一协调 owner | 消费方 | 具体剩余内容 / 限制分支 |
| --- | --- | --- |
| U-WORK / A10 | A06/A11/A01 | 借用列/寿命、ScopeQueryPort 适配、现有预算映射及新维度内部上限；只限制未冻结的新查询支线 |
| U-RESPONSE / A11 | A13/A02/A07/A01 | 复用操作身份的 canonical scope ref 编码、端点适配/错误码/实际结果位置；限制 R14→C12→N02/P01 响应增量 |
| U-OPPORTUNITY / A05 | A06/A01/A02/A07 | 多范围 subject 的精确 advisor 签名、真实 proposal 身份和缺 diagnosis 表达；只限制 S03 新路径 |
| U-KNOWLEDGE / A13 | A17/A09/A07 | 登记资产ID、固定快照分页/字节上限、权限域和状态映射；不阻止先用现有 bundled 只读能力 |
| U-ASSISTANT / A13 | A02/A07 | 未幂等动作同事务绑定、确认/操作计划/步骤保存与恢复的实际表/服务签名；不阻止 C10 矩阵和已有动作核对 |
| U-RS2 / RS2-4（IO 变更原 owner RS2-2） | A01/A02/A05/A17、V02/V03/V04 | 文件交还、IO 生产接线/缓存裁决和集中证据；没有交接不得写在途文件 |

U02 先验证已有入口和响应共同事实，不等待 R14；H02 基础比较不等待 O03；
I01/P01/N02/C12/K02/E04 可对已交成熟子集先接线，未完成全部前置不能宣称整项完成。
R00 冻结/派发研究包后，研究→独立审查→相应实现滚动进行，不把全部 RP/RG 完成作为全局门禁。
实施方案须写实际函数、字段、异常、保存/恢复和检查；本页未决项不要求本次全部设计完。


### 后续并行业务包（只在原ledger记录进度）

- O05-NORMAL-HISTORY：A06独占新unit_opportunity_validation.cpp/.h，
  消费固定O04/U02/M03/H02引用，比较字段合同见architecture-v1/contracts；
  原机会/历史/控制器接线仅patch，A01合公共文件，不接管其在途预算代码。
- R12-IMAGE-IDENTITY：A10独占新unit_image_decode_identity.cpp/.h，
  RP29.F01严格身份/阶段证据接现有image_solution消费者；RS2旧文件仅精确hook提案。

两项交下一集成批次，现阶段仅固定输入的独立副本开发和最小局部原生测试；
不修改当前候选源码/构建输入，原根因/计数/冻结输出不变，未知/待实施分开。
