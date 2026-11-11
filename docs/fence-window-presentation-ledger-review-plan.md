# Fence 窗口丢帧分析 v3：检视方案

本页是设计检视清单，不是当前部署的验收通过清单。部署与新报告的核对边界见
[设计首页](fence-window-presentation-ledger-plan.md)及[核对记录](deployed-service-doc-audit-20261111.md)；
未执行的模式、判定和场景不得仅因列在本清单中就登记为通过。

对象：`docs/fence-window-presentation-ledger-plan.md`
接口基准：`docs/fence-window-presentation-ledger-interface.md`（v3；M2 事实契约以该文件为准）
用途：把“看方案”变成“逐项可判的检视”，每项都有判据、证据来源、通过标准和不通过处置
建议时长：结构轮 1–2 小时，数据轮 1–2 小时（两轮分开）

## v3 修订摘要

1. M2 只看**只读事实**（observed/estimated/unresolved），不看 verdict；`presented_associated` 需“目标提交→实际显示事实”唯一关联；
2. 机会轴只由明确显示/RS/VSync tick 定义；wait-return 不定义物理相位；rate-only 只 estimated，不得判正常/丢帧；
3. 身份用观测实例（queue/node/surface/lifecycle），不强制 `(pid,surface_name)` 合并；不虚构 surface_id；
4. 不新增 ReleaseBuffer 解析，复用 `BufferDependencyIndex`；
5. 需求可合并；历史周期不能单独证明 demand/no_demand；不按提交次数相减判丢帧；
6. M2 默认 off，diagnose 只追加，on 在 M5 前拒绝；输出走既有 analysis-unit，不新增七列 ABI。

---

## 0. 怎么用这份检视方案

1. 先按 §2 的顺序走，**不要按文档章节顺序**（风险高的在前）。
2. 每项只看三件事：**命题是否成立、证据在哪、不成立时怎么改**。
3. 拿不准的项，标 `待数据`，用 §4 的三个实测数去定，不要在会上猜。
4. 全部走完再进 §5 决策清单；决策没拍板前不进入实现。

---

## 1. 检视目标与产出

### 目标

- 判定方案是否**消除了三类失效**：找不准帧、原因未明确、把静态 UI 误报为卡顿；
- 判定方案是否**没有破坏**：第一根因口径、统计口径、冻结基线约束；
- 找出方案在真实数据上**会出错但文档没覆盖**的情况。

### 产出（本次检视结束时应有的四件东西）

1. R1–R24 的逐项结论（通过 / 不通过 / 待数据）；
2. D1–D20 的拍板结果；
3. §6 红队问题的“已覆盖 / 未覆盖 + 补丁项”；
4. 一份“进入 M2 的前置条件”清单（若有未通过项）。

---

## 2. 检视顺序（风险优先）

| 轮次 | 步骤 | 看什么 | 为什么排这个顺序 |
|---|---|---|---|
| 结构轮 | V1 | 入口与判定单元（R1、R2） | 入口错了后面全错 |
| 结构轮 | V2 | 三维度与投影完备性（R3） | 决定“每个入口都能出结论”是否成立 |
| 结构轮 | V3 | 四层边界与“只查指名段”（R4、R5） | 决定会不会退化成“全窗口取最长” |
| 结构轮 | V4 | 口径不变性与阶段拆分（R6、R7） | 决定是否踩冻结基线 |
| 数据轮 | V5 | 机会级判定与去重（R8、R9、R22） | 需要实测数据才能定 |
| 数据轮 | V6 | 证据与缺失 id（R10–R12） | 需要看真实采集覆盖 |
| 数据轮 | V7 | 工程面：落点、契约、测试、性能、回滚、复用迁移、接口一致、证据准入、周期证据、切片交付、机会绑定、M2 事实（R13–R24） | 最后确认可实施性 |

---

## 3. 逐项检视表

### R1 入口不变

- **命题**：入口仍是 `fence_interval`（输入窗口的严格前驱 Fence 边界），没有引入窗口级或全局级新入口；输入窗口 / Fence 间隔 / 显示机会三者分离（方案 §6.10）。
- **判据**：方案 §4、§6.2、§1 中不出现“窗口级判定”；`presentation_verdict` 的粒度是入口 × 图层。
- **证据**：文本检索 `窗口级`、`代表帧`、`全局`。
- **通过标准**：判定单元与现入口一一对应；无新增入口参数。
- **不通过处置**：回到 §6.2 重写决策顺序。

### R2 帧不再搜索

- **命题**：不存在“在所有候选帧里挑一帧决定结论”的动作。
- **判据**：§6.9 表第一行（选代表帧）只能出现在“帧内证据”，不能出现在“结论来源”；§7.4 中每类判定的责任段是**指名**的，不是“最长者”。
- **反例检查**：若 L1 判 `healthy`，方案是否仍可能用某帧产出窗口结论？答案必须是“否”。
- **通过标准**：结论字段只有 `presentation_verdict`；`kind` 仅描述。

### R3 三维度与投影完备性（v2 修订：不再要求“唯一归类”）

- **命题**：每个间隔的每个显示机会都能记录 `delivery_outcome × demand_state × delay_stage` 三元组，并按 §6.6 优先级投影成展示类别；**允许并列与 `unknown`**。
- **判据**：用 §4.2 的机会级证据表逐行核对；每行必须能填出三个维度（或明确 `unknown` + `missing[]`）。
- **反例检查**：
  1. `1007.335 → 1018.398`（回调晚 16.6 ms、帧 0.4 ms）：`delay_stage=app_in_frame`，但需“目标回调时刻 + 实际启动时刻”两项证据才可判 `frame_start_late`；
  2. 同一帧既启动晚又执行长：必须能同时进主类别与 `secondary[]`，不得互相覆盖。
- **通过标准**：M3/M4 的 observed 机会能给出三元组；`unknown` 必须带 `missing[]`；M2 只给事实；**不以“唯一归类”作为通过条件**。

### R4 四层边界

- **命题**：L3 只在被 L1 指名的责任段上运行；不存在“全窗口跑一遍取最长”。
- **判据**：§7.4 表覆盖全部 9 类判定；`healthy` 明确“不进 L3”；核心 §4 三条硬边界与 §7.4 一致。
- **反例检查**：`short_frames` 场景（多个短帧）会不会仍被全量调查？答案必须是“只有在被指名时”。
- **通过标准**：§7.4 的“不进 L3 黑名单”包含：healthy 层、无 pending 静态层、系统层、显示帧缓冲、未指名帧。

### R5 `kind` 去留

- **命题**：`kind` 保留为描述字段，结论改由 `presentation_verdict`；测试影响面收窄。
- **判据**：§6.9、§10 表格、D9 一致；10 处 `kind` 断言确实不用改。
- **验证方法**：随机抽 3 处断言（如 `tests/test_native_pipeline_long_frame.py:90`）确认其只断言 `kind`，不断言结论来源。
- **通过标准**：`kind` 无删除；`window_report.py:58`（fallback）、`:42-43/150/193/205/237`（kind/long_frame 使用）、`unit_population.cpp:1891` 在清单内；`:91` 不是 kind 分支，实施前重新 grep。

### R6 第一根因与统计口径不变

- **命题**：第一根因“保持不变”的范围按阶段限定，且**排除 M1**。
- **判据**（v3 修订）：
  1. **M1**：只允许**明确列出**的数值与派生结果变化（`present_fence_gap` 起点、覆盖率/首因 diff 逐条验收）；不允许其它业务字段变化；
  2. **M2–M4**：以 **M1 验收后的版本**为基准，旧调查与旧业务字段逐字节不变；
  3. **M5**：另审调查对象、首因存在性与影响归属的变化，进变更表逐条签字。
- **证据**：`AGENTS.md` 的“原始第一条根因的名称、顺序和统计口径必须保留”——调查对象改变时它与新判定冲突，必须显式变更。
- **通过标准**：文档中不存在“M1–M4 逐字节不变”的表述（M1 必然改数值）；存在 M1 的允许变化清单与 M5 的变更表；D6 按阶段拆分。
- **不通过处置**：把 M5 的判定先降为诊断，结论仍取旧 `primary_conclusion`。

### R7 三种阈值基准

- **命题**：入口阈值、帧长基准、迟到基准三者分开，且帧长基准按层计算。
- **判据**：§6.9 第二张表；全文检索“2×周期”“refresh”看是否还有被用于判帧长的残留。
- **通过标准**：唯一保留的全局常数是入口阈值；帧长基准来自“该层当前活需求/显式 rate”，历史周期只作 hint（D2）。
- **风险**：若 D2 退化为历史周期，会在暂停/静态内容上误报，需保持 unknown。

### R8 欠帧定义（v3：M2 事实与 M3/M4 边界）

- **命题**：M2 只登记 Fence 间隔、观测实例、提交实例和机会轴事实；欠帧/呈现结论在 M3/M4 才生成。
- **判据**：
  1. 机会轴 `observed` 只来自明确 display/RS/VSync tick；必须保留 `clock_kind`/`role`/`time_domain`；RS/应用 tick 默认 `delivery_eligible=false`，只有与目标输出/显示时钟唯一关联后才可作交付机会；`estimated` 只能给候选计数，不得生成 `T_k`；`unresolved` 不产出机会；
  2. wait-return 只定义间隔端点，不定义物理 VSync 相位；`ceil(gap/P)` 只在可信周期+相位已证实时作枚举/核对，不得声称 1.4P 必然丢失机会；
  3. M3/M4 只在 `observed` 机会上绑定 `(T_k, required_state, submission_instance, evidence)`；需求可合并，旧 buffer 不能抵消新需求，无新需求允许复用；
  4. `acquired_ns <= T_k` 不是交付；`presented_associated` 必须有目标提交→实际显示事实的唯一关联；
  5. `demand_unknown`/`estimated`/`composed_only`/`acquired_only` 不得判 healthy。
- **反例检查**：只有 wait-return 的间隔不得生成物理 `T_k`；旧 buffer 已呈现后出现新需求，不得用旧提交抵消；暂停 30fps 视频 + UI pending 不得判视频 demand_proven。
- **通过标准**：M2 机会轴状态可解释；M3/M4 边界用例（旧提交、合并需求、无新需求复用、unknown）齐全；不以“每行唯一归类”通过。

### R9 去重与计数

- **命题**：一次停顿覆盖 N 个入口时，机制只报一次，入口各自计数。
- **判据**：§6.8；实测样例：`813.548 → 937.367` 覆盖约 7 个上屏间隔、其中 2 个超阈值入口。
- **通过标准**：C++ 生成稳定 `event_id`/`entry_id`，含 source、实际域、scope/layer/instance 锚点、start/end、incarnation；不使用跨 source/display/incarnation ordinal；报告不出现同一原因重复展开；M5 前只诊断。
- **风险**：入口计数口径是否仍等于“超阈值 Fence 对数”（D4）。

### R10 缺失证据必须可枚举

- **命题**：所有“判不了”的情况都输出 `missing:*` id，不存在自由文本兜底。
- **判据**：§6.7 列表；检索方案中是否还有“原因待确认/未明确”类表述。
- **通过标准**：M2 不判结论；M3/M4/M5 中唯一的“判不了”出口是 `unknown`（或 `presentation_unconfirmed`），且必须带非空 `missing[]`；不使用 `insufficient_evidence` 自由文本。

### R11 与 `presentation_validation` 的关系

- **命题**：有 FrameTimeline 时优先复用它，冲突并列不择一。
- **判据**：§7.3；检查是否会造成报告里同一层出现两个互相矛盾的呈现结论。
- **通过标准**：每层/提交有 `present_source`；无实际显示事实不得 `presented_associated`；冲突时两个都保留并标 `conflict`。

### R12 `queueId` / `sequence` 语义正确

- **命题**：`sequence` 是物理 buffer 身份，不是内容代次；不能只看 `produced_ns`，因为 `flush` 只是 submitted。
- **判据**：§5.2 规则；实测反例：视频队列 sequence 循环 679/681/682，若当“递增代次”会判错。
- **通过标准**：账本中不存在 `sequence` 大小比较；提交实例由 `(queue,sequence,submit_start)`+release 代次生成；`flush` 不冒充 produced。

### R13 落点与契约同步

- **命题**：C++ 内核优先，Python 只投影；M2 输出走既有 analysis-unit，不预造独立 ABI。
- **判据**：§8.1–§8.3；interface §2/§3；对照 `AGENTS.md` 的跨语言约束。`tmp/fence-m2-design-handoff.md` 只是本地收据，不作为字段契约。
- **通过标准**：没有独立外部消费者时不新增七列 C ABI/Python 枚举解码；`PresentationLedger` 借用 Store/既有索引；契约/类图/迁移文档在 M5 前按实际接口同步；无 Python 复算业务规则。

### R14 测试影响面

- **命题**：业务变更面 = 4 处边界断言 + 3 处结论来源分支。
- **判据**：§10 表；逐条打开被点名的测试文件确认断言内容（不要只信文档）。
- **通过标准**：清单外的测试不应受影响；若有遗漏，补入清单。

### R15 性能与预算

- **命题**：账本按 source 缓存、跨窗口复用，输出有上限。
- **判据**：§11；M2 必须给出实测（4000 份规模的增量内存/时间）；上限标实验值。
- **通过标准**：预算表有可测指标；超限有截断诊断，不是静默丢数据。

### R16 回滚与开关

- **命题**：关闭开关即回到现行为，无数据迁移。
- **判据**：§12、§16.3；确认开关同时覆盖内核与投影（不是只关一半）。
- **通过标准**：给出开关名、三态（`off/diagnose/on`）、默认值、关闭后的输出等价性验证方法。

### R17 复用与迁移路径（新增，重点）

- **命题**：新路径长在现有入口上，不重建解析器；旧路径先并行、后切换、最后删除。
- **判据**：§16.1 的 E1–E10 是否覆盖账本所需原始事实；§16.2 的 M2 门禁是否要求“`mode=off` 与 M1 候选逐字节一致”。
- **必查项**：
  1. `ContentPathIndex` 已解析 flush/acquire，但未解析 `ReleaseBuffer`；M2 复用 `BufferDependencyIndex` 既有释放/代次，不新增第二解析器；
  2. `auto_present_fence_scopes` 的信号/周期/配对逻辑是否被抽成公共 helper（E5）——不抽就是两套 fence 判定；
  3. 删除清单（§16.5）每项是否都有“零调用证明”，**且原生行为测试不再依赖它**；
  4. `perfsage_delivery_cycles` 当前无任何调用（native 与 tests 均为 0）——确认“复用做 observed 轴”还是删除；其注释禁止仅由 rate 合成机会，M2 沿用；
  5. 不能删清单（§16.6）是否被误列入删除清单。
- **通过标准**：E1–E10 每项写明复用方式与调用点；M2–M6 门禁齐全；删除项都有证明方法。

### R18 接口冻结一致性（v3）

- **命题**：M2 事实字段、状态、missing id、模式与 interface 一致；M3/M4/M5 边界不混入 M2。
- **判据**：逐项比对 interface §3/§4/§5/§6 与方案 §5/§6/§8/§16；重点比对 `observed/estimated/unresolved`、`delivery_outcome`（含 `composed_only`）、`demand_basis`、`present_source`、`signal_status`、`missing` 新增 id、`mode` 门禁。
- **通过标准**：
  1. M2 不输出 verdict/healthy/not_delivered/demand_state；
  2. `presented_associated` 准入是“目标提交→实际显示事实唯一关联”，不是 acquire+commit+wait；
  3. `S` 公式已移除；机会轴规则两处一致；`clock_kind`/`role`/`time_domain`/`delivery_eligible` 已入 interface；
  4. 字段类型/可空性/截断收据/排序/身份在 interface §3.3/§3.4/§7，不以 tmp 为权威；
  5. 不新增七列 ABI/Python 枚举解码；模式门禁两处一致。
- **不通过处置**：以 interface v3 为准回改方案；若发现 interface 自身矛盾，先改 interface 再同步方案。

---

### R19 证据准入（v3）

- **命题**：M2 只登记事实；M3/M4/M5 的确定结论只在证据充分时成立，未知被保留。
- **判据**：
  1. `composed_only`/`acquired_only` 是否可能被升级为 `presented_associated`？必须为“否”；
  2. `demand_unknown`/`estimated` 是否可能被升级为 `healthy`？必须为“否”；
  3. 阶段 `unknown` / source coverage partial / `marker_specific=false` 的局部覆盖是否被当成 `proven_absent`？必须为“否”；`functions=complete` 不能代替 acquire/commit/flush 的 marker-specific 覆盖；既有 API 不提供时必须标 unavailable/partial，不能伪造 complete；
  4. 预算截断/负证据不完整时，受影响结论是否 unknown？
- **通过标准**：上述四条在 interface/plan 都有字段与规则；`presented_associated` 有唯一显示事实；不靠自由文本兜底；tmp 仅本地收据。

### R20 周期与相位证据（v3）

- **命题**：周期不取端点中位数；wait-return 不定义物理 VSync 相位；rate-only 只作 estimated。
- **判据**：§6.3 优先级（明确显示/RS/VSync > CommitLayers rate/display clock > 配置 rate > 帧信号 rate > 短间隔子集 > unknown）；`short_interval_subset` 沿用现有选择法（最小 `max(2,n/3)` 个）；是否输出 `sample_count`/`period_confidence`；`opportunity_axis` 是否只由 observed tick 枚举。
- **反例**：本样本端点间隔中位数 22.158 ms（45.1 Hz）与 90 Hz 冲突；只有 rate 时不得生成 `T_k`；wait-return 不得当相位。
- **通过标准**：`period_source`/`opportunity_axis` 可复算；代码符号 `auto_present_fence_scopes` 的选择法以实际位置为准，不用旧行号；rate-only 结果标 estimated，不能判正常/丢帧。

### R21 增量切片可独立交付（v3 修订）

- **命题**：M1–M6 每个切片都能独立发布、独立验收、独立回滚，且顺序不掩盖错误。
- **判据**：
  1. M1 是否按来源分支修正并包含覆盖率/首因验收；
  2. M2 是否只读事实、默认 off、diagnose 只追加、`on` 在 M5 前拒绝；
  3. M3/M4 是否只诊断、依赖 M2；M5 是否依赖 M2+M3+M4；
  4. 旧路径保留期间（M2–M5）是否可用 `mode=off`，M6 实际删除后是否才版本回退；编号是否统一（T1–T11 / M1–M6）。
- **通过标准**：§21 六个切片各有验收/回滚；M2 没有 verdict；`on` 门禁有反例用例。

### R22 机会集合与呈现绑定（v3）

- **命题**：M2 机会轴不造 tick；M3/M4 的提交/需求绑定不产生空真或错误归属。
- **判据**：
  1. `observed` 是否只来自明确显示/RS/VSync tick；是否保留 `clock_kind`/`role`/`time_domain`；RS/应用 tick 是否在唯一输出/时钟关联前保持 `delivery_eligible=false`；`estimated` 是否只作候选、不生成 `T_k`；`unresolved` 是否不产出机会；
  2. `presented_associated` 是否有目标提交→实际显示事实的唯一关联（FrameTimeline token/层/输出/时间域或明确 signal）；
  3. 需求合并/复用是否记录 `required_state`、目标机会、`since_ns`、证据；旧 buffer 不抵消新需求；一提交可服务合并需求；
  4. 不得用提交次数相减判丢帧。
- **通过标准**：用例覆盖 wait-only、旧提交、合并需求、无新需求复用、FrameTimeline 匹配/不匹配、VRR/scanout unknown。

### R23 M1 的覆盖率影响（v2 新增，v3 修订）

- **命题**：M1 的覆盖率/首因变化在**发布前**被解释并验收，而不只是“记录下来”。
- **判据**：
  1. **`boundary.start_ns` 不得修改**（`native/unit_content_paths.cpp:482` 保留完整边界）；gap 改在装配点（行号随 M1 工作区移动，以 M1 实现为准），取 `first.end`；
  2. 反向路径 `native/fence_chain.cpp:476` 不动；
  3. `present_fence_gap` 的消费点 `native/unit_investigation.cpp:1660` 纳入影响分析；
  4. 五类边界用例齐全（相邻、多周期、`first==last`、缺失端点、覆盖率/首因 diff）；
  5. 每条 diff 有结论（接受 / 修正 / 保留未完成），**未解释的差异阻塞 M1 发布**；真实样本不足时保留“未完成验收项”，不得以“已记录差异”当作通过。
- **通过标准**：M1 发布前有完整的 diff 结论表；`fence_boundary` 与反向路径均未变；两个真实样本数值只作回放。

### R24 M2 只读事实契约（v3 新增）

- **命题**：M2 能用既有 facts 完整登记窗口层和独立生产者的可观测事实，且不提前判定。
- **判据**：
  1. 输入复用 `ContentPathIndex`/`BufferDependencyIndex`/`FramePresentationIndex`/`present_signals`/`fact_family_coverage`；acquire/commit/flush 只登记 coverage 来源与 `marker_specific=false` 的 unavailable/partial，不伪造 complete；无第二套解析；
  2. 输出 `presentation-ledger-facts/1`，每行 observed/estimated/unresolved，无 verdict；
  3. 身份用观测实例，不强制合并同名/重建/PID 复用；`flush`≠produced，`release`≠display end；`names_count_matches_size` 只是必要条件，不能证明无截断/重复/错误层身份；
  4. `observed` 机会只来自明确 tick；rate-only 只 estimated；wait-return 不定义相位；
  5. `mode=off` 与 M1 候选一致，`diagnose` 只追加，`on` 拒绝。
- **通过标准**：plan §18 的 M2-U1–U9 都有夹具/断言（tmp 只作本地参考）；不满足项阻塞 M3。

---

## 4. 可执行核对清单

### 4.1 必须实测的三个数（M2 的出口条件）

| # | 指标 | 怎么算 | 期望 |
|---|---|---|---|
| N1 | M2 机会轴覆盖 | 明确 display/RS/VSync tick 数；rate-only 只记 estimated 候选数；禁止 `round`/端点中位数造 tick | 与 interval/opportunity 事实一致；estimated 不参与判定 |
| N2 | 层/提交实例覆盖 | 观测实例数、submission_instance 数、release 代次；flush 记 submitted，不冒充 produced | 窗口层/独立生产者均可登记；不合并同名/重建 |
| N3 | 负证据/完整性 | coverage complete/partial/unavailable、`declared_size` vs 解析层数、Names 完整性 | 能区分 `proven_absent` 与采集缺失；不完整保持 unknown |

### 4.2 M2 事实表（不再手推 verdict）

窗口层/视频层只登记为独立观测实例；示例时刻只作事实回放，不作为“必然丢失”的证明。

| # | 事实 | M2 期望 | 不得输出 |
|---|---|---|---|
| 1 | 窗口层 807.659 有 acquire/commit | 独立 instance/submission；`present_source` 记录（无实际显示事实则无 presented） | `presented_associated`/healthy |
| 2 | 视频层 30 fps，UI 90 Hz 有 pending | 视频层独立实例；不得把 UI request 当视频 demand | 视频 `demand_proven` |
| 3 | 仅 wait-return 端点 | `opportunity_axis=estimated/unresolved`；只给候选计数 | `T_k`/漏 slot/healthy |
| 4 | 显式 display/RS/VSync tick | `observed` 机会按 tick 枚举 | 用 rate 补偿缺失 tick |
| 5 | 985.471 才换 654 | 旧 submission 不抵消新需求（M4 才判） | 用旧提交抵消新需求 |
| 6 | Names 完整但有层缺失 | 可 candidate `not_composited`（M3），须 coverage complete | 无 coverage 的确定负结论 |
| 7 | 多入口同因 | 同一 event id + 入口计数 | 每个入口重复机制 |

**检视动作**：

1. 是否把只有 wait-return 的间隔写成物理机会/漏帧；
2. 是否把 app request 套到视频层；
3. 是否用旧提交抵消新需求或用提交次数相减判丢帧；
4. 是否把 `estimated`/`composed_only`/`acquired_only` 升级为 healthy。

### 4.3 代码核对点（不要只信文档）

| 核对什么 | 打开哪个文件 |
|---|---|
| 现有 `kind` 决策分支 | `src/perfsage/vnext/window_report.py` 第 42–58、150、193、205、237 行附近（`:91` 不是 kind 分支；实施前重新 grep） |
| `short_observation` 分支 | `native/unit_population.cpp` 第 1891 行 |
| `present_fence_gap` 起点来源 | M1 装配点（行号随 M1 工作区移动；以符号为准） |
| 阈值常数 | `native/unit_scopes.cpp` 第 551–558 行（`threshold_from_rate`） |
| 代表帧选择 | `native/fence_chain.cpp` 第 723–761 行 |
| 引擎身份（缓存失效） | `src/perfsage/vnext/window_tasks.py` 第 32–41 行 |
| M2 复用点 | `ContentPathIndex`、`BufferDependencyIndex`、`FramePresentationIndex`、`auto_present_fence_scopes`、`fact_family_coverage`；见 interface §2 / plan §16.1（tmp 仅本地参考） |

---

## 5. 决策清单（检视结束必须拍板）

| # | 决策 | 推荐 | 若否决的后果 |
|---|---|---|---|
| D1 | 判定粒度 = 入口 × 观测实例 × observed 机会 | 采纳（v3 改） | 退回整屏粒度/estimated 误判 |
| D2 | 需求/目标帧率来源：当前活证据 > 历史 `content_period_hint` > unknown | 采纳（v3 改） | 历史周期不能单独证明 demand/no_demand |
| D3 | 帧外时长口径 = 墙钟（附 `running_ns`） | 采纳 | 与入口间隔口径不一致，影响不可比 |
| D4 | 跨多入口：机制 1 次 + 入口各自计数（event id） | 采纳 | 同一原因重复报，统计虚高 |
| D5 | FrameTimeline 与账本冲突 = 并列 + `conflict` | 采纳 | 择一必然错一方，且不可复查 |
| D6 | 第一根因保持的范围 | M2–M4 旧输出相对 M1 验收候选逐项不变（M1 已批准变化除外）；M5 只对调查对象未变的入口承诺 | 笼统承诺会与实际输出冲突 |
| D7 | 入口阈值不变；周期按证据优先级；wait-return 不定义相位；rate-only estimated | 采纳（v3 改） | 端点/相位误算 |
| D8 | `present_fence_gap` 起点改 `prev.end` | 采纳 | 报出的间隔偏大（36.355 vs 33.284） |
| D9 | `kind` 保留为描述字段 | 采纳 | 影响 10 处测试与报告形态 |
| D10 | 三种阈值基准分开；opportunity 只用 observed tick | 采纳（v3 改） | 30 fps 内容/estimated 被误判 |
| D11 | L1 判 healthy 但有超阈值帧 → 输出 `verdict_conflict` | 采纳 | 漏报无痕迹 |
| D12 | `frame_start_late` 的判定条件 | 保留该类别，但需“目标回调时刻 + 实际启动时刻”两项证据；可与 stall 并列 | 仅凭等待 16.6 ms 不足以判迟到 |
| D13 | 三维度模型 | 采纳，投影允许并列 | 单值互斥会压掉真实因果 |
| D14 | `acquired_only`/`composed_only` 能否判 `healthy` | 不可；无实际显示事实保留 `presentation_unconfirmed` | 把“消费/合批”当“呈现”是最大误判源 |
| D15 | 入口术语 | 入口 = `fence_interval`；窗口/间隔/observed 机会三者分离 | 混用会改变入口计数与统计 |
| D16 | 预算 | 不承诺 1MB/固定 32/8/128；截断写 `truncated_scopes`，受影响 unknown | 单层预算会静默丢证据 |
| D17 | 验收口径 | 事实状态正确 + 未知正确保留 | “唯一归类/归零”会鼓励猜结论 |
| D18 | M2 输出边界 | 内部 `PresentationLedger`，经既有 analysis-unit 返回；无外部消费者不新增七列 ABI | 预造 ABI 迫使 Python 复算 |
| D19 | `mode=on` 门禁 | M5 前明确拒绝；不静默当 diagnose | 未完成业务被误启用 |
| D20 | 身份/提交 | 观测实例 + queue/node/surface/lifecycle；不虚构 surface_id；不按 (pid,name) 合并 | 同名/重建/PID 复用串接 |

---

## 6. 红队问题（逐条问“设计覆不覆盖”）

| # | 刁难问题 | 设计是否覆盖 | 未覆盖的补丁 |
|---|---|---|---|
| Q1 | 层的 `queueId` 在窗口内变化（Surface 重建/销毁） | 部分（观测实例已保留） | 同名/重建/PID 复用保留独立实例；缺唯一绑定 unknown；不虚构 surface_id |
| Q2 | `CommitLayers` 缺失（采集过滤）→ 拿不到 Names | 部分（coverage/`names_complete`） | 只登记候选/unknown，不用 flush 推断层集合；标 `missing:commit_layers` |
| Q3 | 一次 300 ms 停顿跨 5 个入口，其中 2 个入口视频层也变了 | 部分（event id 去重） | 视频层变化不影响窗口层判负；入口计数独立 |
| Q4 | VRR 在窗口内切换（90→60） | 否（无分段事实） | 有分段才分段；否则 unresolved/unknown；禁止中位数/单 period 贯穿 |
| Q5 | `sharedBufferMode=1`（单缓冲共享） | 否 | 标 `unsupported:shared_buffer_mode` 作为诊断/missing，排除判负 |
| Q6 | 硬件叠加/direct scanout：层不经 RS 合成 | 否 | 无 HWC 绑定则 unknown + `missing:hwc_layer_binding`；不得按普通路径 |
| Q7 | 采集缺 binder → 误判 `ipc_submission_missing` | 部分（coverage） | coverage partial/unavailable → unknown；阈值待实测 |
| Q8 | 应用被系统限帧（30 fps 上限） | 部分（政策事实） | `idle`/`limited` 需目标层/有效期/完整性才可辅助 `no_demand`；否则 `demand_unknown`，不单独证明有/无需求 |
| Q9 | 首帧/启动阶段无历史周期 | 部分（D2） | 无显式 tick 不生成 observed 机会；rate 只 estimated；unknown |
| Q10 | 层名含空格/中文/截断 | 部分 | 固定解析；截断 `names_complete=false`；不据此判 not_composited |
| Q11 | `queueId` 为空或 0 | 否 | 拒收并标 `missing:buffer_queue` |
| Q12 | FrameTimeline 与账本都对但结论相反 | 是（`conflict`） | 并列 + 来源；不投票 |
| Q13 | trace 模式与窗口模式判据不同 | 部分（E5 helper） | 共用信号/周期事实，入口门槛各自保留；同一间隔事实一致，不共用 verdict |

**检视动作**：Q1–Q12 中凡“未覆盖”，要么进本期补丁，要么明确写“本期不判”，不能留空。

---

## 7. 门禁

| 门 | 条件 | 不满足时 |
|---|---|---|
| G0 设计门 | R1–R24 全通过或明确“待数据”；D1–D20 已拍板；M1–M6 路径已选定 | 不进 M2 |
| G1 事实门 | N1–N3 可解释；`mode=off` 与 M1 候选逐字节一致；重复 5 次一致；M2 无 verdict | 不进 M3 |
| G2 判定门 | M3/M4 只在 observed 机会判定；`presented_associated` 有唯一显示事实；`composed_only`/`acquired_only`/`demand_unknown`/estimated 未升级 healthy；需求合并/复用有证据 | 不进 M5 |
| G3 发布门 | 4000 份规模性能达标；`on` 门禁正确；断言更新清单无遗漏；M5 变更表完整 | 不发布 |

---

## 8. 检视记录模板

```
检视轮次：结构轮 / 数据轮        日期：
检视人：

R1  入口不变        结论：通过 / 不通过 / 待数据   证据：
R2  帧不搜索        结论：                             证据：
R3  类别完备        结论：                             行号：
...
R16 回滚开关        结论：                             证据：
R17 复用与迁移      结论：                             证据：
R18 接口冻结一致    结论：                             证据：
R19 证据准入        结论：                             证据：
R20 周期证据        结论：                             证据：
R21 切片独立交付    结论：                             证据：
R22 机会与呈现绑定  结论：                             证据：
R23 M1 覆盖率影响   结论：                             证据：
R24 M2 只读事实     结论：                             证据：

D1  … D20           结论：采纳 / 否决 / 改口径

红队 Q1–Q12         未覆盖项：Q_ … 处置：本期补 / 本期不判

进入 M2 前置条件：
```

---

## 9. 建议节奏

| 轮次 | 时长 | 只做这些 | 出口 |
|---|---|---|---|
| 结构轮 | 1–2 h | R1–R7、R24、D1–D20 | 设计门 G0 |
| 数据轮 | 1–2 h | R8–R23、§4 三个数、Q1–Q16 | 事实门 G1 的输入 |

结构轮不要在数字上纠缠，数据轮不要把结构再翻一遍——两轮混着走最容易漏项。
