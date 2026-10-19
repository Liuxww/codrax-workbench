# U01 三类问题覆盖与取证局部合同

修订 `u01-analysis-contract/1`，2026-10-18，A10 绘研。配套 [逐项矩阵](A10-U01-coverage.json) 与 [交接](A10-handoff.md#u01冻结三类问题分析的覆盖与取证合同)。本文件冻结 A10 提交的局部设计，公共接口须 A00/A01 与消费者核对后合入，不宣称 U02、R12、R13、R14 已实现。不新增产品任务、在线模型根因或用户配置。

## 1. 前置、输入和文件所有权

G00 实际交付在 A00-handoff/G00、g00-design-map，`outputs/sprint-20261018-a00/g00/core-check.json` 的 errors 为空；该历史收据只验协调。本次核到 K01 的 A17-handoff/K01、coverage_matrix.py、knowledge_coverage_matrix.json 及测试均存在，矩阵为 `knowledge-coverage-matrix/1`、`knowledge-coverage/1`。原 ledger 仍把 K01 记为 design/awaiting_handoff，需领航依据实际交付更新；A10 不改唯一台账。

首次 K01 validate 检出 research_pool_index.json 未登记；稍后上游并发更新后，本次再次 validate 为 0 问题、原22项矩阵测试通过。两次观察均保留，不由 A10 修补 K01。该研究池为 `research-pool-index/1`、`research-pool/1`，有 32 个专题和固定源码目录；首次读取时 research-deliveries 下没有 RP/RG 交付，不把研究题目或派发索引当 accepted 实现提案。K01 的 15 个 include 仅为已知合同对象，23 个 defer 仍登记事实/缺口；include 中阶段条目也不得升级成动作。jank → frame_jank 是设计目标词表映射，不能改写既有 metric_kind=jank。

只写 A10-U01-* 与 A10-handoff；其中 audit.py 仅静态审计本设计及源码锚点，不在业务路径使用。公共 contracts/UML/ledger 为 A00，analysis_unit_contract.h/analysis_unit.cpp/公共注册为 A01；native_execution/checkpoint/publication 为 A02；unit_investigation 的 SourceQueryGeneration/IO 索引属 RS2-4 → V02，unit_sources 属 RS2-4 → V03。RS2 专项与共享证据文件不编辑。新 unit_work_evidence.cpp 是 U02 预约落点，不是本次新增函数。

## 2. 实际入口与复用链

| 范围 | 当前实际入口／函数 | 已有事实与边界 |
| --- | --- | --- |
| 普通丢帧 | workbench TASK_KINDS 的 trace → native_execution._request/_execute_jobs → native_unit.execute → execute_unit → plan_scopes；collect_frames、auto_duration_scopes、auto_interval_scopes、auto_marker_scopes、add_external_metric | 普通帧目录、原生检测或外部异常、双侧人口；身份由 bind_observation_identities 绑定。正常基线是对照，不因 supplementary 的 target 准入被删除 |
| Fence 窗口 | fence-gap 或自动 present_fence → plan_scopes/add_explicit_row/auto_present_fence_scopes → investigate_scopes；ContentPathIndex::reverse_fence、WindowSubmissionIndex::project | 应用/UI/RT/RS 的部分已证实工作、提交和窗口端点；选到同一批次不等于确认目标实际呈现 |
| 启动慢 | startup → auto_startup_scopes/auto_guest_startup_scopes、aosp_first_completed_draw/aosp_first_frame_endpoint、harmony_first_application_presentation → 同一 measure/investigate | 启动请求、生命周期、绘制、提交及可用呈现端点分离；stage facts 不等于可删工作。范围缺口不以最后日志补结束 |
| 操作响应慢 | unit_operations 及 comparison.operation_bindings 已有操作范围；现有 TASK_KINDS 只有 trace/fence-gap/startup | analysis_objective=interaction_latency、response_scope_refs、interaction-latency/1 尚未生产接线；R14/C12/N02/P01 接增量。已有操作统计不能冒充触发→可见反馈延迟 |

ScopeQueryPort::query(ScopeRequest) → UnitQueryPort::execute → perfsage_query_session_execute，ScopeRequest 包含 source_index/tid/ranges/profile/identity。范围必须同线程、正长度、升序不交叠的半开 ns；source 越界、未知 profile、无效范围抛 invalid_argument；来源不可用返回空 shared_ptr，而不是零测量。当前局部 query 对任意非零状态统一抛 runtime_error，空结果也抛错，没有把数值2单独映射成取消。取消须沿既有 ControlView 检查、整单元及绑定边界实际状态处理，不能自行重解释底层数值，也不能转 supported/空成功；附加阶段的传播须由U02/N01验证真实调用。

当前 valid_span 同时保留 `end_ns<=kMaxExact` 的既有精确整数限制；本设计不因字段使用 int64 而擅自放宽到整个 int64 数值域。字段/引用映射与原 ns 单位、source-query 行宽共同版本化，不把显示毫秒传回查询。

ScopeEvidence 已有 calls(9)、call_states(6)、source_calls(2)、running(3)、function_loads(6)、names、states_ns(5)、unknown_ns、metadata，以及 shared_ptr<const void> lifetime；括号是每行 scalar 宽度，不是行数。调用列应经当前 source-query 布局读取，U02 不自行猜偏移或复刻布局。source_calls 的 query_index/original source-call identity 必须按范围配对，函数名不是 work 身份。

来源格式沿 `unit_sources.cpp::load_sources` 及 system_trace/fact_store/text_trace/trace_streamer_db：文本ftrace、OH SYS、native_facts/psfacts、已准备的TraceStreamer或Perfetto SQLite导出分别准入；原始二进制/容器是否经准备器转换须核对实际prepared asset，不凭后缀宣称全格式支持。frame_platform/analysis_platform 的 all/aosp/harmony/guest 与文件格式独立。`native-fact-family-coverage/1` 和查询 `fact_family_status` 是判断采集覆盖的依据；未准入来源的 row_count=0 且 complete=false，不能解释为采集完整下的零事件。精确版本以输入构建、解析语义、公共baseline和实际原生build身份联合绑定。

investigate_scopes/project_frame 产既有 primary_conclusion/hypotheses/decision_ids/explanation_receipts；unit_business::project_native_frame_explanations 调 supplementary_frame_explanations、frame_work_explanations、buffer_dependency_explanations 后按旧顺序归并。frame_explanation_target 只准 target 的 jank/startup 或 fence_* purpose；响应目标必须 R14 明确增量，不能靠改 metric_kind 绕过。既有内核和 src/perfsage/analysis 绑定仍是唯一规则链，不在 Python 重做判定。

## 3. 逐项覆盖的读法

矩阵把 kMechanisms 17 核心 ID、Rule 17、AOSP Definition 13、work_rules 13、公开 9 个阶段/工作 ID、额外发射、动态族、别名、提交/供给/未知出口逐行登记。每行引用实际文件/锚点、原结论映射的进入条件与反例、事实/身份/有向边合同及四类 scope；集合相交不重复统计一种机制。

`existing_producer_conditional` 只表示源码中有生产调用，仍须该 scope 实际取得所需事实；不是当前 DLL/设备通过。`stage_observation_only` 不宣称根因；`alias_or_dynamic` 保留原始 ID 和实际 payload；`unsupported_objective` 指响应端点链尚无产品入口。没有复跑的能力只引用已有测试/记录，不能写成本次通过。

每个 K01 gap 保留稳定 ID、missing/required_facts、实际代码或最近的已存在消费边界、研究 owner、唯一主实现 owner/协作 owner 和检查方式。设计边界没有新取证义务，required_facts 可为空并明确 not_applicable_design_boundary，不能捏造待实现能力；商业桥接另补 u01_required_facts。无实现符号时标出所缺能力，不能把相邻函数标为已实现。K01 的 X 类知识/助手等元数据缺口仅保留来源归属，不扩成 U01 外围工作。业务发生频次和收益未知；首批优先按可观测性、跨入口复用和已存在链路缺口排序，不宣称覆盖整个源码。

## 4. WorkEvidenceView：设计增量、只读列

建议由 U02 在 `perfsage::unit` 内生产 `WorkEvidenceView`，经 A01 合公共头；C++ 消费者借用、禁止进入 ABI/Python。其内部语义修订草案为 `work-evidence-view/1`，必要落盘摘要为 `work-evidence-summary/1`；它们仍待 U-WORK 消费确认，不是现有已注册 schema。最小签名草案：

```cpp
// Design only; no such callable is delivered by U01.
WorkEvidenceView collect_work_evidence(
    const ScopePlan&, const EvidenceSet&, const InvestigationResults&,
    const WorkIdentityView&, const WorkEvidenceLimits&, const ControlView&);
Value project_analysis_depth(
    const ScopePlan&, const InvestigationResults&, const WorkEvidenceView&,
    const Value& frozen_population_ref, const ControlView&);
```

collect 首轮只读取已取得的 evidence/receipts，不持有 QueryPort/SourceSet 作为无关服务容器；需要新窄查询动作时另由登记的原生取证适配点装配，不能在 summary/report 隐式取证。`WorkIdentityView` 同为待对齐的窄只读视图：由原生组合入口把 SourceEntry.descriptor、查询代际和冻结population的 source/side/physical_execution/clock/operation引用装配成按source_index索引的表及lifetime；不授权它查询/加载Trace，也不假定现有ScopeEvidence已经拥有跨单元generation ID。身份缺失保留有效性位未知。Limits 为宿主装配的冻结内部值；任何调用方不能自行扩大主调查。

| 列组 | 设计列／单位 | 现有来源及未知规则 |
| --- | --- | --- |
| 来源与轴 | source_ref、source_generation_ref、physical_execution_ref、side_code、clock_ref、process_ref、thread_incarnation_ref | SourceEntry descriptor/Store、ScopeDescriptor；source_index 只是单元本地索引，必须经表映射；内容摘要不等执行身份，TID/PID 无生命周期时身份未知 |
| 业务范围 | scope_ordinal、operation_ref、observation_ref、objective_code | scope_identity/operation_bindings/冻结人口；operation 缺失为有效性位 false，不造虚构操作；旧 scope 仍可分析 |
| 工作身份 | work_ref、source_call_ref、work_kind_code、parent_work_ref | source_calls + 来源代际 + 线程生命周期；parent 仅同步包含，异步必须独立边；同名不同调用不得合并 |
| 可复用条件 | object_ref、object_incarnation_ref、content_generation_ref、task_ref、queue_ref、buffer_ref、buffer_generation_ref | 仅用真实对象/事务/队列/Buffer 点位；缺一项保留 unknown，不能用名称/序号/时间邻近补齐 |
| 目标与消费 | target_ref、consumer_ref、output_ref、display_ref | 责任链已验证目标；多输出/guest 两域均需显式映射；消费/提交/呈现分别记录 |
| 度量 | axis_code、start_ns、end_ns、running_ns、runnable_ns、sleep_ns、d_ns、io_ns、unknown_ns、count、amount、amount_unit_code | 半开整数 ns；state 取当前互斥时间账本，不能把 io 标签再叠加 D。count 为实测调用数；amount 只有 bytes/items 等实际测量，不拿墙钟作工作量 |
| 质量与版本 | validity_bits、coverage_ref、fact_ref、rule_revision_ref、platform_build_ref、query_profile_code | metadata.coverage/fact_family_status、EvidenceRef/公开 baseline/构建；字段的 0 与缺失用 validity bit 区别 |

列使用 `ColumnView<I>` 或定宽枚举＋有效性位图，引用通过只读 intern 表解析；本文件不给未注册的二进制 layout 编号。复用列可切片借用，派生列受字节 cap。所有列行数一致，存在边 offset 时 offsets.size=rows+1、末尾等于边条数，溢出/越界拒绝。整数 nanosecond 不经浮点重建。

关系单独以 CSR 只读列保存：from_work_ref、to_work_ref、edge_kind、evidence_ref、wait_start_ns、wait_end_ns、coverage_ref、status、missing_relation_code。时间方向定义为“前置工作/信号 → 依赖它的消费者”；反查调查从消费者走 incoming，不能反转因果。同 CPU 共现、waker、父子包含分别是 candidate/wakeup/contains，不自动成为 dependency。关键贡献使用现有已证实 disjoint contribution intervals 与并集，非关键并行工作 key_path=false/unknown，不推算可省卡顿。

view 至少持有 ScopeEvidence shared_ptr/源代际寿命令牌直到所有 C++ 消费者完成；不得把 STL/pointer/owner 写进收据。未有原生 stable generation ID 的映射由 U02/A01 对齐，不能把地址当稳定身份。落盘只存 work/edge 的必要摘要和 EvidenceRef；报告/对话只读保存结果。

## 5. analysis-depth-summary/1 附加产物

拟放 `analysis.analysis_depth_summary`，必要 work 摘要放同次结果的 `analysis.work_evidence_summary`，均是**待 A00/A01/A02/A07 确认的位置**；不改 request/1、result/1 或旧字段解释。scope 明细按不可变分片存引用，避免生成一个全量逐事件 JSON。

```json
{
  "schema": "analysis-depth-summary/1",
  "contract_revision": "u01-analysis-contract/1",
  "population_ref": {"snapshot_id": "frozen-id", "revision": "fixed", "checksum": "fixed"},
  "analysis_objective": "frame_jank",
  "scope_records_ref": "immutable-summary-shard-ref",
  "counts": {"eligible": 1, "examined": 1, "supported": 0, "partial": 1, "unexplained": 0},
  "complete": false
}
```

scope 记录必有 observation/scope/source/physical_execution/side/clock、既有 diagnosis_ref（若当前没有独立 diagnosis ID，直接引用原 observation + decision_ids，不造假 ID）、responsibility_path_refs、status、required_obligations、examined_obligations、missing_facts、missing_relations、unsupported_rules、budget_limited、conflicting_evidence，以及 rule/core/knowledge/query 版本、stop_reason、continuation_ref。所有集合引用固定人口和同一次结果代际。

- supported：对**本次固定问题及其 required_obligations**存在完整可核查路径和支持事实，所需否定检查也已覆盖；不意味着所有机制都研究完成。正常样本不强塞 supported，另用 `assessment=normal_control`，不进入异常已解释计数。
- partial：已有局部实测/可解释片段，但该问题所需身份、边、端点或核查未完成；保留原 primary 的 supported，不用此状态降级或改名它。
- unexplained：尚无足以解释该问题的路径；可有待办/未执行原因，不等于已排除全部机制。
- failed/cancelled 属原任务/阶段执行状态，不吞进 unexplained。若宿主允许提交部分收据，摘要仍 complete=false 并写实际 stop_reason；取消不能被装饰成成功返回。

scope 去重键为 frozen_population + side + source/effective physical execution + observation + objective；重叠 scope 的时间不直接求和。counts 是互斥的**异常 scope**状态分区，normal_control、not_examined、unknown_identity 另外给计数/引用；eligible=examined+not_examined，仅在人口枚举完整时给精确值。缺人口不能填 0；完整性与已解释比例分开，不能把 accounting_complete 当责任链完整。

精确计数约定：eligible 为本次冻结选中的异常scope；examined=supported+partial+unexplained，三个数仅统计 examined=true 的记录。未执行记录可保留status=unexplained与stop_reason，但examined=false，计入not_examined而不重复计入counts.unexplained。正常基础人口单列normal_control.{eligible,examined,not_examined}，不得用异常调查覆盖率冒充正常反证覆盖率。unknown_identity是可与partial/unexplained重叠的质量标记，不作第四个互斥分区；缺physical execution时只引用已有冻结observation身份、禁止跨来源归并，不虚构执行ID。

不让“一个有支持原因”掩盖未完成必需链路；也不让无关事实缺失抹掉局部正证据。机会、proposal readiness、实际收益继续沿旧独立合同，不由这个摘要升级。

## 6. 查询动作及现有预算映射

下列 action_id 是 **U-WORK 宿主登记建议**，不是目前已存在的字符串路由。映射到真实窄接口；未知 action 只能进入待办。去重键含 source generation、执行/side/clock、tid incarnation、排序后的 disjoint ranges、profile、语义版本，不能仅按函数名或 query ordinal 去重。

| 设计动作 | 复用实际接口／字段 | 预算与适用边界 |
| --- | --- | --- |
| read_scope_measurement | 已有 ScopeEvidence 列与 metadata.coverage/fact_family_status | 0 新查询；不得重新 measure 原 scope |
| inspect_work_calls | ScopeQueryPort::query；profile=calls/function_load/running | 仅既有已准入范围；主测量已经有事实则复用。不是凭 profile 就获得新查询额度 |
| inspect_scheduler | 同 query；profile=scheduler/runnable/runnable_priority | 现有线程范围和策略；CPU 共现只能支持竞争线索 |
| inspect_dependency | 现有 DependencySource + UnitQueryPort::from_dependency、resolved_query_budget | 沿 `_query_budget.max_investigation_nodes/max_wakeup_depth` 和 sleep 最小时长；根调查已消耗部分不可重置 |
| inspect_lifecycle | LifecycleFactsSource::query、scenario_evidence | `max_explanation_queries` clamp[0,32]，缺省8；depth clamp[0,8]，缺省3。不是全局 query entitlement；启动装配值由原配置映射 |
| inspect_io_access | IoAccessIndex::requests/file_accesses，经 UnitQueryPort::io_access_context | 现有每类取257留256，显式 truncated；同线程/区间重叠不证明文件owner。RS2-2/4 生产接线与缓存修订由原 owner 决定 |
| inspect_buffer_release | BufferDependencyIndex::investigate/release_facts | 必须在已有真实等待/同queue代次和依赖范围内；无此边不得扩大到最近释放线程 |
| inspect_target_presentation | ContentPathIndex::reverse_fence、FramePresentationIndex::validate、已有 scope 端点 | 只复用现成查询结果；商业/跨域缺边先待办，不新增无限回溯或强连 |
| request_missing_adapter | 无事实执行器 | 0 执行；记录 required_facts、gap_id、owner、版本域，不自由 SQL/命令 |

已有 budgets 默认值仅是配置基线：max_investigation_nodes=256、max_wakeup_depth=8、max_threads_per_metric=32、max_unlabelled_observations=2000、max_group_candidates=10000；有效值以冻结 config/receipt 为准。`make_scope_queries`/UnitQueryPort 构造目前不消费 budget_state，故不能假定 query() 自带总调用限额。startup_analysis.max_wait_queries_per_startup 与 LifecycleFactsSource.max_explanation_queries 是不同名字/计量，U02/R13 必须核对真正装配路径，不能据数值相似互换。

LifecycleFactsSource::query 当前每次把 used 初始化为0，递归 query_bounded 共享该次 used；其局部 max_queries 不是跨scope共享的全单元额度。本设计不修改旧行为，但新增支线不得靠多次调用query重置额度；需要单元总额时由U-WORK显式装配/计费后启用。IO现有257/256是结果截断，不是256次查询授权。

### 无现成额度的新维度：内部容量草案

以下是设计资源限制，不是改主调查预算的授权；A00/A01/A06/A11 对齐前 **新增事实查询启用额度=0**。即使采用这些容量，也先运行原调查，再附加提取，不抢占原根因预算。

| 内部维度 | 上限 | 到达时的行为 |
| --- | --- | --- |
| 每scope附加 work/关系 | 256 work、512 edge | 稳定身份顺序保留；后续 omitted，不影响原 finding |
| 每原生单元附加 work/关系 | 8192 work、16384 edge | 工作/边共享总计费，不按子scope重新授额 |
| 派生列＋引用索引 | 总8MiB；新增字符串表≤256KiB | 按实际分配字节计，借用源数据不重复计成新分配；派生与源驻留分别记录 |
| 每单元候选条件比较 | 65536 次 | 先按有效身份分桶，不全量两两；停止后候选 incomplete |
| 摘要落盘分片 | 每片≤4096 scope且≤1MiB | 流式下一片；不是把后续人口省略，引用有 checksum/顺序/水位 |
| 无对应额度的新事实支线 | 0 次 | 产 needs_budget_alignment 待办；不能借现有256节点当自由查询数 |

examined/eligible/unknown/omitted 与 complete=false 必须落盘。若枚举在 cap 前未完成，eligible/omitted 总数为 null，保留 omitted_lower_bound 与 inventory_complete=false，不伪造精确覆盖率。借用列本身大于 cap 时先用范围切片，不能先全量复制再说截断。恢复引用旧事实、原预算收据、固定policy revision和游标；重复请求命中已计费事实不再扩人口/授额度。新的授权额度只能作为显式新修订。

## 7. 可实现机制包与逐边缺口

| 包／实现owner | 当前可复用 | U01锁定的下一实现条件／非目标 |
| --- | --- | --- |
| P-UWORK / A10 U02，公共注册A01 | shared ScopeEvidence、原依赖收据、source_calls、生命周期/coverage | 附加 WorkEvidence/深度摘要；不复制已实现核心根因；受U-WORK及RS2/V02合入约束 |
| P-DRAW-WORK / A10 R12 | AOSP 13 work、OH工作、公开阶段、已有buffer责任 | 补对象/内容代次与事件实例身份、前帧请求到工作关系；阶段实测保留原状；OH无配方是S01/K02动作缺口，不能以重写识别代替 |
| P-DEPENDENCY / A10 R12 + RS2 owner | Binder/FFRT/锁已支持子集、BufferDependencyIndex | 按真实事务/queue/任务代次接边；缺Driver completion、FFRT ready/terminal则保留各缺口，不重写通用锁handler |
| P-STARTUP / A11 R13 | 公开JIT/AppImage、启动milestones及首帧/呈现适配 | 冷/温/热、进程/Ability/session、fully-drawn与首次可见分别核对；不把阶段直接判动作 |
| P-RESPONSE / A11 R14 | 现有operation_bindings、作用域和共同状态查询 | 显式 trigger/request/task/result-ready/visible；缺可见端点只给已观测范围/下界，延迟null；A13/C12、A02/N02、A07/P01分别接入口保存报告 |
| P-RESOURCE / RS2-1/2/3/4，S01 A05 | 已有列表/IO/图片/Buffer与共用Evidence最终核验 | 本次只交所缺语义；不接管在途实现，不称IO索引存在即生产已接线 |

研究池只按现有缺口定向补充；每个专题必须绑定固定 repo/commit/blob/path/lines、发射条件、控制流和版本，不把仓库main或marker同名当适用性证明。四类制品分别进入 E04，R12/R13 新内核由真实源码构建交付；K01/研究 accepted 不替代实现、独立验证、批准、激活。

商业／跨框架桥必须分边登记，不以笼统 needs_context 结束整包：

| 缺边 | 现有锚点／实际诊断 | 必需身份和反例 | 研究→实现owner |
| --- | --- | --- | --- |
| guest应用Buffer→宿主队列 | ContentPathIndex::reverse_fence；guest-private-bridge缺口 | guest进程/queue incarnation/sequence→host queue/buffer；两域同号和时间近邻不成立 | RP08/RG1 → A10 R12，需设备适配资料 |
| 宿主queue→RS消费 | ContentPathIndex::reverse_fence；rs_acquisition_for_commit_cycle_unavailable | queue+sequence+生命周期+被消费node/事务；Acquire应用纹理不等RS输出消费 | RP04/RP07 → A10 R12；RS2 Buffer原owner接适配 |
| RS命令→合成/硬件任务 | public transaction identities；commit_layers_context_ambiguous | sender pid/index、事务批次、任务/cycle/output；同node多task不合并 | RP06 → A10 R12 |
| 硬件提交→成功Fence→目标可见 | FramePresentationIndex::validate、ContentPathIndex；present_fence_key_unavailable | display/output/layer/buffer/fence/result；等待退出或超时不证明呈现 | RP04/RP12 → A10 R12/A11 R13 |
| Flutter UI→Raster→输出Buffer | unit_content_paths/既有OH Flutter源码研究；无通用生产适配 | engine/view/frame_number/task flow→实际输出队列；输入texture不能当输出 | RP08 → A10 R12 |
| RNOH revision→挂载→ArkUI→RS | 既有RNOH源码研究、ContentPathIndex::observe | surfaceId/revision/拆分batch/node generation→消费事务；surfaceId不是BufferQueue | RP08 → A10 R12 |
| ArkWeb内容→聚合→输出→系统Buffer | 既有ArkWeb源码研究、ContentPathIndex::observe | frame/aggregation/swap trace域、view/queue/buffer映射；同trace_id数值跨域无效 | RP08 → A10 R12 |
| input/request→目标可见反馈 | aosp_work_candidates、operation_bindings、既有presentation边界 | 事件实例/任务/结果代次/目标显示；函数返回与窗口结束不代表响应完成 | RP01/RP32 → A11 R14、A10 R12输入取证 |

每边是否真的缺失取决于实际捕获和版本：本表不是断言所有设备都缺。现有明确诊断返回应原样保留并映射到该边；新机器错误码仅为设计增量，不覆盖旧reason。

## 8. 设计验收实例（不是执行通过记录）

| ID | 输入与独立预期 | 设计必须满足 |
| --- | --- | --- |
| U01-C01 完整链 | 同执行/clock，UI等待[10,30)，同一同步事务服务工作[12,25)，确认响应解除；目标同一帧/端点 | incoming依赖可追溯，贡献限等待与延长部分并集；summary对该问题supported，旧首根因名称顺序不动 |
| U01-C02 缺边 | 同样工作，但缺回复/服务映射 | 局部工作保留；missing_relations列出reply边，partial，不把waker当owner |
| U01-C03 错身份 | TID/queue号相同但incarnation或Buffer代次不同 | 不拼链、不合并work、不计可复用；identity_unknown/conflicting_evidence，旧观测仍保留 |
| U01-C04 时间相邻 | 两线程相邻运行且函数同名，没有事务/任务/对象证据 | 不创建dependency；只能candidate，不能支持因果 |
| U01-C05 非关键 | 同scope后台工作[10,40)，前台所需结果在20已完成，输出30完成，后台不是前置 | 工作实测仍可保存；critical_path=false，不把30ms当可消减延迟 |
| U01-C06 预算截断 | 原节点预算仅剩0，已有工作超过附加256行，仍有已知成员待扫描 | 不重置256、不发新查询；partial/budget_limited，examined/omitted或明确未知，原人口/统计不缩小 |
| U01-C07 取消恢复 | 原调查完成后附加阶段取消，沿同结果代际续查 | 停止传播，部分产物不发布为完整；恢复复用事实/原预算，首根因不重复计算、不重复追加work |
| U01-C08 响应缺端点 | 有操作触发和结果就绪，无目标可见证据 | ready边可测，interaction latency=null且明确下界；不能以last log/window end补终点 |
| U01-C09 版本不适用 | 公开AOSP/OH点位与设备构建/feature不匹配 | unsupported_rules记录规则和版本域，缺测不变0；不影响其他已准入机制 |
| U01-C10 多scope重复 | 同一真实工作被普通帧/Fence/启动引用 | scope记录分开，work按执行/代际身份复用；跨范围影响并集，不能累计三个相同时长 |
| U01-C11 缺正常人口 | 只取得异常样本，未扫描正常观测 | 不称全量验证或机会反证充分；normal population未检查可见，coverage未知 |

后续 U02/R12/R13/R14 必须把这些独立例子变成原始Trace/日志→实际原生链检查；U01 静态审计只查合同闭合、实际锚点和所有权，不把示例JSON当内核验收。

## 9. 提交领航的具体对齐项

U-WORK/A10 提案交 A00 统一记录，A01确认借用列与generation寿命/公共头/构建，A06确认work身份和跨范围消费，A11确认启动/响应scope，A02确认保存/恢复和追加结果位置，A07确认只读投影。需核准：本页两签名、nullable引用/CSR关系、内部cap及预算实际计费、summary字段位置与代际。未确认前新增动作执行额为0，已存在查询不受本设计扩容。

异常映射也需同步：既有 invalid_argument（source/profile/range/identity）、原生查询失败及取消继续沿原任务状态传播；新增 `needs_budget_alignment`、`work_evidence_capacity_limited`、`work_identity_unknown`、`responsibility_edge_missing` 仅拟用于附加摘要的 reason_code，不作为现有生产错误码已注册的证明。缺字段为未知而非0，schema不支持显式拒绝，旧结果缺 summary 显示未记录。`u01-analysis-contract/1` 与 `analysis-depth-summary/1` 不升级事实解析语义、ABI或原知识版本；后续实际跨模块落点由A00统一同步contracts/UML/行为测试。

待领航登记 K01实际交付、本次初查漂移及上游修正、以及本U01产物；A10不改原ledger/公共contract/UML，也不直接给其它会话发消息。后续实现均由用户另行分配，不自动启动。
