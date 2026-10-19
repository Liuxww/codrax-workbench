# O05-NORMAL-HISTORY-R2：原作者定点返修任务说明

交给 O05-NORMAL-HISTORY 原作者，在原作者会话继续。本次只修独立裁决 R01–R07，不能以作者自测代替 A16 复验。七项涉及同一模块，由同一写入者统一修订，不另派七个会话并改同一文件。不设置时间规划。

## 固定依据与开工核对

先读根 `AGENTS.md`、`implementation-v2/README.md`、`priority-and-depth.md`、架构 README/contracts/migration、原 ledger 和原 O05 任务书。只服务丢帧和应用启动，操作响应慢仍暂停；RS2、公共文件及当前候选的所有权不转移。

必须先校验以下密封输入，完整核对各自 `files` 字典及 writer-status 对 delivery/handoff 的双 SHA。摘要不符时记录缺口，不能猜测或重建原交付：

| 固定输入 | SHA256 |
| --- | --- |
| `outputs/external-cooperation/O05-NORMAL-HISTORY/delivery.json` | `c98c9a2d2afeecdbce34fe908568e8ed0c336ceb256b31fb869aa8f076771f22` |
| `outputs/external-cooperation/G02-O05-NORMAL-HISTORY-REVIEW/delivery.json` | `3b986cc72f57c5639332b3ba7e2b6b9815b6c9fec5b8ade460951199894ad0a8` |

以固定独审中的 `decisions.json`、`review.md`、`checks.json`、`wiring-checks.json` 为裁决；真实复现见 `native-run-004/extended_probe-run.stdout`、`memory_probe-run.stdout`、`commands.json`、`bindings.json` 和对应独立探针源码。独审行为检查是 27 项中 21 通过、6 失败，分配观测失败另计；这些不是整库或真实收益结论。

## 修改范围与不变量

本次仅允许新增、写入：

- `outputs/external-cooperation/O05-NORMAL-HISTORY-R2/`，包含自己的输入快照、staged C++ 镜像、测试、补丁和实际收据。
- `docs/agent-tasks/sprint-20261018/A06-O05-NORMAL-HISTORY-R2-handoff.md`。

旧作者目录、旧独审目录、旧 handoff 和本任务说明均只读，不续写已 stopped 的交付。不修改产品源码、公共头、正式构建输入、架构/UML、原 ledger、冻结测试或基线。公共消费位置只交精确补丁；跨模块合同由 A00 核准，正式应用、构建和整库接线由 A01 负责。本任务不改变当前候选的冻结状态，也不阻塞它。

所有计算仍在 C++。Python 只可承担测试装配、输入输出和收据保存，不能新增对照/反证规则或回退实现。沿用 `OpportunityComparisonInputs`、两个现有 validator 入口、O04/U02/H02/M03 已有生产者；不得复制根因规则或自造正常人口。

保留原第一根因、排序、统计、身份、半开区间、范围、授权、缓存和运行预算。只修 `comparison_evidence` 的错误判定及其预算/投影；不得用修改原候选 `status`、删直接证据或改影响时间来让测试通过。接口、validator revision 或缓存兼容性若需变化，先在新 handoff 记录精确方案并交 A00，不自行变更公共版本。

开始修改前，先在新 handoff 写实际函数/字段/异常/版本映射与局部设计，明确哪些责任由已有实现复用、哪些需要跨模块对齐。以下位置行号均指固定作者的 staged 修订，不是授权修改正式文件。

## R01 / P1：全局补全先准入、后提交

**位置**：`unit_opportunity_validation.cpp::reduce_opportunity_validation`，原 976–995 行。

**复现**：`global_existing_annotations_budget_atomic`。已有注解的 `interpretation_changed=false`、`comparison_ref=null`；给定冻结历史解释变化，同时宿主字符串额度已满。当前先改字段再检查额度，audit 虽报 `annotated=0`、`capacity_limited=true`，文档已经改变。

**修复要求**：

- 将已有注解补全与新注解一样暂存，先为全部将新增/替换且同时存活的数据准入；成功后统一提交。
- 预算耗尽、输入校验失败或观察到取消时，原机会文档保持逐字节不变。不能只清除新注解队列而留下已有注解修改。
- `own_reservation` 必须真实反映本次贡献；不放大共享额度。明确暂存、提交前取消检查及异常安全边界，不通过额外无界副本实现原子性。

**验收条件**：已有注解/新注解混合、多候选在后段耗尽、开始前取消及提交前观察到取消均无部分写入；充足预算仅单向补齐允许字段，状态/覆盖/缺口不重判；重复恢复幂等。复现输入和失败收据保留。

## R02 / P1：正常对照必须有逐条件完成证明

**位置**：`index_view`、`decide`、coverage 投影，原 211–213、646–686、706–711 行。

**复现**：`unclassified_normal_work_is_not_exclusion`、`unexamined_controls_cannot_be_complete`。正常 scope 有物理调用但没有当前模式的语义排除证明，或只检查部分正常对照时，当前仍输出 `supported_pattern` 和 `coverage.complete=true`。

**修复要求**：

- 区分“存在调用数据”“已检查这个模式的必要条件”“检查覆盖完整”。`work_count>0` 不能替代有效输入、工作种类、对象生命周期、目标及模式条件已核对。
- 复用 O04 原绑定/扫描完整性及 U02 原对照覆盖证据；原候选覆盖不完整时，不能凭未命中物理调用推出模式在正常样本中不存在。不在 O05 重新实现 O04 发现规则。
- `eligible/examined/unknown/omitted/complete` 必须使用一致的来源、域和计数单位；完整枚举不等于完整检查。缺计数保留 null，不能填零。明确支持结论究竟覆盖哪个已冻结对照集合。
- 缺逐条件证明或所声明集合未完整检查时，保留 `needs_evidence` 和精确缺口，`complete=false`；不改原模式存在主张。
- 原始 omitted_work 反例曾漏设 `view.capacity_limited`，该缺陷指控已撤回；不得把这个错误装配重新当成生产缺陷。使用真实生产者的传播规则。

**验收条件**：分别覆盖缺语义、部分正常对照、完整且已排除、完整且命中同模式、未知与已知零、预算截断。三类模式不能互相替代；另一机制存在不构成本机制反证。对无法由现有生产者提供的证明，给出明确降级及最小待对齐合同，不能编造字段或宣布已闭环。

## R03 / P1：保留物理工作到多个观测的归属

**位置**：`NormalIndex::by_work` 构建及 `find_occurrence`，原 235–239、503–518 行。

**复现**：`overlapping_control_scope_order_stable`。一个正常观测含两次独立工作，另一个重叠观测只含其中一次；当前最后写入的 control 行覆盖旧归属，交换 scope 顺序后判定在 `supported_pattern` 与 `refuted` 间变化。

**修复要求**：

- 物理身份仍使用来源、侧、线程、source_call 与边界；以有界多归属索引或语义等价结构保存全部相关已准入观测。
- 不使用固定 first/last 覆盖来修表面顺序问题；不能丢掉原来完整的两工作正常见证。
- 单个物理调用不能因重复引用或多个别名算成两次工作；重复 scope/receipt 与不同观测归属分别处理。
- 新索引的成员容量、分配及取消轮询与 R05 联合设计；不引入候选之间或所有观测之间的无界两两扫描。

**验收条件**：scope/成员/收据乱序下按候选身份比较的规范结果一致；重叠完整/部分观测、重复引用、不同 source/执行不得串联。真实物理多归属与语义工作多实例均有独立断言。

## R04 / P1：可比性维度必须有证据，并约束判定

**位置**：`comparability`、`decide` 的域与版本判定，原 553–568、650–654 行。

**复现**：`execution_identity_does_not_prove_thermal_equality`。当前仅凭同 source/test-case execution，就将 workload、thermal_state、version、fact_capability 写成 equal，并给 complete/refuted。

**修复要求**：

- 区分来源/执行身份与负载、冷热状态、版本、事实能力的实际证明。缺证据为 unknown/partial，已证明不同为 not_comparable；不能默认 equal。
- 可比性必须进入 `supported_pattern/refuted` 的准入条件，不能只改变展示字段而继续给确定结论。
- 只消费可信且绑定到所比较对象的维度证据。当前 H02/M03 无逐候选 join，不得将全局任一比较的状态广播到全部候选；`analysis_fingerprint` 也不是软件版本证明。
- 如果已有正式生产者无法提供所需事实，先正确降级并交最小合同增量给 A00/原 owner；不得在 Python 补判断或自行发明已接通的上游字段。

**验收条件**：缺维度、同执行但冷热/负载不同、显式完整可比、跨执行、无可信 join 分别检查状态、维度、引用和缺口。只有相应证据充分的正例才能支持确定结论。

**与旧通过项的关系**：R04 会收紧比较前置；旧正例若只凭同执行而没有维度证据，不得为保留绿色结果继续沿用错误假设。保留旧输入和旧期望，在新修订逐条登记这是有意的业务纠正及前提差异，并新增带真实合同证据的正例。不得重写旧冻结样例/期望、隐藏旧结果，或把所有差异统称回归豁免。

## R05 / P1：分配前核算真实新增内存

**位置**：`NormalIndex`、成员/关系暂存及 Meter，原 183–239、422–435 行，并检查 R01/R03 新结构。

**复现**：独审 `memory_probe.cpp` / `native-run-004/memory_probe-run.stdout`。4 个 scope、1024 个调用，宿主 derived 额度仅余 16,384 B；新增同时存活 requested 峰值 123,424 B，但只申报 own derived 7,896 B、strings 1,276 B，audit 仍未受限。

**修复要求**：

- 对 map/set/vector 节点、容量、临时成员和提交期间同时存活数据，在分配前用真实有界数量预付；不能只预付 scope 行而漏掉逐调用索引节点。
- 区分借用输入与本模块拥有的数据；返回真实 own，不从保存 JSON 恢复授权额度。与 R01 的暂存及 R03 的多归属共同核算峰值，避免各阶段单独合规而同时存活超额。
- 保持现有 8 MiB derived / 256 KiB strings 上限；不能抬上限、挪用字符串额度掩盖节点分配，或只修改审计数字。资源不足可放弃可选 O05 判断并明确原因，不能减少原分析范围/人口来通过。

**验收条件**：零/近满/充足额度、索引增长、多归属及原 U02 有效容量边界；实际分配与 reservation 一致，不能先大额分配后报告受限。保留同输入的实际分配观察。该观测是 C++ 新增存活分配请求，不能称作 USS、进程树内存或吞吐提升；测试观测器不能迁入产品冒充预算机制。

## R06 / P2：保存未检查和受限原因，不丢 audit

**位置**：作者 staged `analysis_unit.cpp` 原 773–784 行、`unit_population.cpp` 原 5624–5629 行的消费补丁。

**复现依据**：`wiring-checks.json` 和两份精确 patch。当前仅用 `validation_audit` 判非空/合并 reservation，没有将省略、容量、未检查原因接入保存结果；全批不注解时，下游不能知道原因。

**修复要求**：

- 先交给 A00/A01 精确兼容投影方案：实际生产/消费字段、类型、可选性、未知值、unit/global 汇总边界、版本、保存/读回位置与旧结果语义。复用现有组合点，不自行添加未核准公共 ABI/架构字段。
- 在自己的 staged 镜像及精确补丁中保留预算不足、覆盖不足、未知、重复与省略原因。没有注解不等于已检查或没有问题；旧结果缺新增审计仍为未记录。
- unit/global 的 shared total 与 own 必须准确衔接，不能重复累计；报告只读已保存结果，Python/JavaScript 不重算反证和可比性。
- 已知 `unit_population.cpp` 前像相对作者旧补丁已漂移。固定本次获准输入的前像并交前后 SHA；不得模糊套用、覆盖其他 owner 改动或修改正式文件。交 A01 在相应批次集成。

**验收条件**：预算全拒、部分检查、缺输入、重复与完整结果均能从局部实际输出保存并读回对应状态；精确补丁往返与真实 C++ 消费有证据。私有最小 TU/序列化读回只算局部检查，不冒称正式 CABI、生产保存/报告已经通过。未获合同核准或正式路径未执行时明确待项，不能以语法检查代替。

## R07 / P3：设计与实际签名一致

**位置**：原 `design-mapping.md` 的 global 原型与 `unit_opportunity_validation.h`。

**问题**：设计多出实际不存在的 `global_depth_summary` 参数。

**修复要求**：仅在 R2 新设计/交接中修正，以实际头文件的 `OpportunityComparisonInputs` 为准说明 depth 输入；同步真实字段来源、单位、可选性、异常、所有权、validator revision 及调用顺序。不要为匹配错误文档而增加函数参数或包装层，不覆盖旧密封设计。

**验收条件**：R2 设计、头文件、定义、两个消费点及实际编译调用逐项一致；R01–R06 引起的有意语义变化和未对齐项均可定位。

## 联合检查与验收边界

七项不是七套独立规则。R01/R03/R05 共同核算原子提交与内存；R02/R04 共同确定比较前置和覆盖；R06/R07 保存、说明同一份实际判定。保留已通过且未受有意修正影响的原模式/首根因/统计、缺测与零、无新查询、必要条件反证、冻结解释变化、重复恢复和三类机会路径。

允许在 R2 独占目录编译并执行私有最小 TU，真实链接修复 C++ 模块，保持 `-O3 -Wall -Wextra -Werror`。可以只读复制独审输入/探针到自己的目录复现，标注来源及 SHA；构建时替换为 R2 实际模块并记录 include/链接对象，不能误测旧模块。不得改旧探针或原独审收据；作者复现仍是作者测试。

保留首失败、装配问题与复跑结果，分类 passed/failed/needs_evidence/prepared_not_run，不以之后成功覆盖失败。原 27 项和分配探针都须给对应结果与差异说明，不要求用错误比较假设维持旧正例；不得修改旧冻结期望凑全绿。

原裁决 N01–N04 继续单列：fingerprint 不一致探针的正式可达性、正式整库/保存报告、真实规模/收益及中途取消、全局覆盖/逐候选 join。R01/R04 涉及的边界必须处理或给精确前置证据；其余未获输入/权限的整链或收益事项保持待验，不能冒称本轮已完成，也不扩大到其他业务开发。

## 必交产物与停写

在 R2 独占范围交付：

1. 实际函数/字段设计及 `repair-results.json`：按 R01–R07 记录修复位置、输入/期望、真实调用、结果、语义变化、对应证据及剩余 owner/前置；不能只填“已修复”。
2. 修订 C++ 源/头 staged 镜像、必要的生产消费精确补丁、固定前后像及 SHA；保留旧交付不变。跨模块对齐方案单列，未核准不宣称接线完成。
3. 实际最小 TU 源码、可信 argv、编译/运行 stdout/stderr、退出码、编译器/源/头/对象/制品 SHA、预算和分配观察；未执行项如实列出。
4. 新独占 `A06-O05-NORMAL-HISTORY-R2-handoff.md`，记录上述修复与限制。
5. `delivery.json`：输入引用、版本、实际检查、未跑项，以及完整仓库相对路径到小写 SHA256 的 `files` 字典，仅列自己的输出和新 handoff，不列 delivery 自身。最后写 `writer-status.json`，绑定最终 delivery/handoff 双 SHA：

```json
{"task_id":"O05-NORMAL-HISTORY-R2","state":"stopped","delivery_sha256":"最终delivery的SHA256","handoff_sha256":"最终新handoff的SHA256"}
```

密封后立即停写，不自派下一任务，不修改产品、原交付、台账、冻结基线或实际业务应用，不构建产品整库、不加载旧/默认 DLL、不部署/打开报告。若 R2 路径已有任务交付，先核归属，不覆盖或重复启动。

原作者完成后，由 A16 重新核验新密封产物、七项结果及追加独立反例，检查是否产生新回归；作者不得替 A16 生成独立验收结论。A16 的复验仍不修改产品源码或冻结基线。正式整库接线/构建只在 A00/A01 另行获准批次验证。
