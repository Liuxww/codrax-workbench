# Fence 窗口丢帧分析 v3：呈现账本与判定方案

2026-11-11 部署核对：本文件保留 v3 设计与历史阶段门禁，不作为当前报告功能清单。
部署源码已包含 M2 的 `diagnose` 事实接线，故“冻结”不能理解为全部尚未接入；
`on` 在 M5 前仍被内核拒绝。M3/M4/M5 继续作为目标边界，不据此宣称已交付。
本轮实际 Fence 报告展示 1 个观测区间，未启用或验收 diagnose，也未证明物理呈现或需求判定；
证据见[部署核对记录](deployed-service-doc-audit-20261111.md)。

状态：**M2 只读事实账本冻结；M3/M4/M5 仅冻结边界（未实现）**。
适用入口：时间窗丢帧分析（`kind=fence-gap`），入口单元 = **fence_interval**（输入窗口的严格前驱 Fence 边界，可含多个显示机会）；三者定义见 §6.10。
依据：`docs/architecture-v1/contracts.md`、`docs/architecture-v1/migration.md`、`AGENTS.md`。
实测样本：`donghu.ftrace`（233 ms，90 Hz，12 根 PresentFence，窗口层 + 视频 SurfaceView）。

## v3 收敛（权威；后文冲突时以本节与 interface 为准）

1. **M2 只读事实**：`PresentationLedger` 是 C++ 内部窄模块，借用 Store 与既有索引；输出 observed/estimated/unresolved 事实，不输出 verdict/healthy/not_delivered/demand_state。不新增独立七列 C ABI；结果挂既有 analysis-unit 边界，由 C++ 生成完整诊断 Value，Python 只投影。
2. **模式**：M2 默认 `off`；`diagnose` 只追加 `presentation_ledger` 诊断，旧字段不变；`on` 在 M5 完成前明确拒绝，不得静默当 diagnose。`off` 以 **M1 验收候选**为对照，不以当前未提交工作区为基线。
3. **机会轴**：只有明确显示/RS/VSync 事实的 tick 才能枚举 `observed` 机会；wait-return 只定义间隔端点，不定义物理 VSync 相位；只有 rate/周期时最多输出 `estimated` 候选计数，不得生成 `T_k`、不得判正常/丢帧；`ceil(gap/P)` 只在可信周期且相位已证实时作枚举/核对，不得声称 1.4P 必然丢失机会，不得把名义重建 tick 计成观测机会。
4. **身份**：`(pid, surface_name)` 不是稳定层身份；M2 按来源中的实际 queue/node/surface/lifecycle 锚点保留独立观测实例，名称只作展示/候选匹配，缺唯一绑定保持 `unknown`；不强制合并 queue，不虚构 `surface_id`。
5. **提交实例**：`submission_instance` 由共享生命周期事实（queue/sequence/submit_start + release 代次）生成；`flush` 记提交、不冒充生产完成；`release` 记资源归还、不是显示结束；不新增 `ReleaseBuffer` 解析，复用 `BufferDependencyIndex` 的只读窄访问器/共享事实。
6. **呈现准入**：`presented_associated` 必须有“目标内容/提交 → 实际显示事实”的唯一关联；`acquire + commit + wait-return` 不足。FrameTimeline 按 token/层/输出/时间域匹配，不按 `app_window` 角色一刀切；未知保持未知；VRR/direct scanout 无分段/HWC 绑定时 `unknown`。
7. **需求**：需求可合并，一提交可服务合并需求；必须记录所需内容状态、目标机会与证据；旧 buffer 不能抵消新需求，无新需求时允许复用；不得按提交次数相减判丢帧。历史周期单独不能证明 demand，也不能证明 `no_demand`。
8. **预算/缓存/取消/恢复**：不承诺 1 MB 或固定 32/8/128 为正确性上限；M2 只做有界截断并写 `truncated_scopes`；受影响结论 M3/M4 必须 unknown；facts 按 `(source_identity, schema)` 复用，结果缓存沿用既有 identity + mode；ledger 派生、不持久化为权威；沿用 `ControlView` 取消，不写部分结果。
9. **M3/M4/M5 边界**：M3 只做呈现准入（含 `composed_only`/`unknown`）；M4 只做需求诊断（含合并需求/复用）；M5 才接责任 scope 与受控切换。三者都依赖 M2 事实；M5 前不消费 verdict。

配套文件：

| 文件 | 内容 |
|---|---|
| `docs/fence-window-presentation-ledger-interface.md` | M2 事实契约：内部模块、observed/estimated/unresolved、身份/提交、证据准入、模式、确定性 |
| `docs/fence-window-presentation-ledger-review-plan.md` | 检视方案：R1–R24、D1–D20、Q1–Q16、门禁 |
| `tmp/fence-m2-design-handoff.md` | 本地交接收据（非权威）：最小输入/输出、可复用符号、用例、待数据；字段契约在 interface |

---

## 0. 检视要点（先看这八条）

1. 入口**是 Fence 间隔（fence interval）**，不是“用户输入窗口”，也不是“一对相邻 Fence”——三者要在文档里始终分开（见 §6.10）。输入窗口内的严格前驱边界仍按现有实现选取。
2. M2 **只登记事实**：Fence 间隔、层观测实例、提交实例、commit、FrameTimeline、coverage；不在 M2 找帧/判丢帧。
3. 调度状态结论**继续复用**，但只作为“为什么慢”的解释，不再充当“这次丢帧”的定位。
4. M3/M4 才拆三个正交维度（交付结果 / 延迟阶段 / 需求状态），M5 才投影成展示类别；**允许 `unknown`**，不追求“每行塞进唯一类别”（见 §6.1–§6.6）。
5. 只有被 L1 指名的责任段进入帧分析（见 7.4，M5）；其余帧只登记事实。
6. `kind`（`long_frame`/`short_frames`）**保留为描述字段**，M5 才去掉决策权（见 §6.9、D9）。
7. `acquire` 只证明消费，**不能证明已呈现**；无“提交→实际显示事实”唯一关联时保留 `presentation_unconfirmed`，不得判 `healthy`。
8. M2 默认 off，diagnose 只追加事实；M3/M4 只诊断；M5 才是业务变更，需逐项列出保留/变更；M5 前 `on` 拒绝。

---

## 1. 问题陈述

### 1.1 现状

```
窗口输入 ─▶ 选应用线程 ─▶ 找帧（有界流水线 / 反向区间 / 固定回溯）
        ─▶ 选代表帧（时长 > 2×刷新周期）─▶ 调查该帧 ─▶ 取第一条 supported 当窗口结论
```

### 1.2 实测暴露的四类失效

| 失效 | 实测证据 |
|---|---|
| 帧外停顿不可见 | 窗口层 813.8–937.5 无新内容 123.7 ms，主线程 94 ms 帧外工作，现行模型无 scope |
| 图层维度缺失 | 窗口层 197 ms 只换代 1 次；视频层 33.3 ms 一代；三层队列节奏不同，模型按整屏判 |
| 丢帧判据错位 | 判据是“帧时长 > 2×周期”，不是“该 slot 该层有没有换代”；30 fps 的 33 ms 间隔被当异常 |
| 间隔语义错 | `present_fence_gap` 起点用 `first.start`，报 36.355 ms（真实端点差 33.284 ms），`basis` 写成 `observed_consecutive_fence_endpoints` |

### 1.3 典型不可判例（本 Trace 实测）

- 有 `queueBuffer`、无提交 IPC → host 侧无 `FlushBuffer` → RS 无 `acquire` → 无 Fence 关联 → 现模型输出“未找到应用帧”。
- 该帧客观存在、客观未送显，断点明确可证；结论不应是“未找到帧”。

---

## 2. 目标与非目标

### 目标

1. M5 后每个超阈值入口输出**确定类别或明确 unknown**：哪一层、缺哪个 observed 机会、断在哪一段；M2 只登记事实。
2. 证据窗口自适应：从“该层最后一次换代”起，而不是固定 `−3×周期`。
3. 复用现有帧/根因引擎解释“为什么慢”，保持第一根因名称、顺序、统计口径不变。
4. 缺证据时给出缺失 id，可追、可补。
5. 一个停顿被多个入口引用时，机制只报一次，入口各自计数。

### 非目标（本期不做）

- 判“跟手”（需输入事件证据）；
- 判视频画面是否真的变化（需解码帧号/内容指纹）；
- 判启动/普通帧入口的结论变化；
- 删除 `kind`（`long_frame`/`short_frames`）字段；本期只去掉它的决策权，字段保留；
- 改写冻结基线。

---

## 3. 与现有契约的关系（不新增第二套）

| 既有能力 | 本方案的关系 |
|---|---|
| `presentation_validation.frames[].layers[]`（FrameTimeline，可选） | 只作呈现证据：token/层/输出/时间域唯一匹配才可用；空/不匹配保持 unknown，不按角色一刀切 |
| `buffer_release_facts` / `buffer_backpressure` | 复用其 release/acquire 代次与拒绝原因；不新增 ReleaseBuffer 解析；release 不是显示结束 |
| `ContentPathIndex`（`cycle` / `link_wait` / `fence_stages`） | 复用 Fence→合成→buffer 的反向能力，不复制规则；`link_wait` 是消费关联，不是呈现证明 |
| 共用根因引擎（`function_load` / `cpu_scheduling_delay` / `synchronous_wait` / `lock_contention` / `io_blocking`） | 原样复用，只改“在哪个 scope 上跑” |
| `perfsage_select_application_window`（选最长帧） | 保留为帧内证据，不再决定入口结论 |
| `frame_decision.kind`（`long_frame` / `short_frames` / `no_frame` / `content_producer`） | **保留为描述字段**（本窗口的帧构成与时长），不再作为结论来源；决策改由 `presentation_verdict` 承担 |

---

## 4. 设计总览（四层）

```
L1 交付层  fence_interval ─▶ slot 轴 + 图层轴 ─▶ 三元组（outcome/demand/stage）─▶ 投影类别
L2 主体层  责任 scope：帧内 / 帧外 / RenderThread / 生产者 / RS / CompThread
L3 机制层  在责任 scope 上跑共用根因引擎（高负载/阻塞/等锁/等IO/调度延迟）
L4 投影层  第一根因 + 影响 + 覆盖率 + 入口计数（口径不变）
```

**三条硬边界**

1. L1 先定责任 scope，L3 只在该 scope 上跑；禁止“全窗口跑一遍取最长”。
2. 互相不改写：L3 不改 L1 的类别；L1 不改 L3 的第一根因。两者并列输出。
3. L1 判“无刷新需求”时，不进 L3（静态 UI 不得产出高负载结论）。

---

## 5. 数据模型（M2 只读事实）

M2 输出 `presentation-ledger-facts/1`（字段/类型/可空性/身份/截断以 interface §3/§7 为准；`tmp/fence-m2-design-handoff.md` 只是本地收据）。本节只列语义：

### 5.1 事实类别

| 类别 | 内容 | 状态 |
|---|---|---|
| `fence_intervals` | `from/to serial`、端点、gap、边界状态、时间语义 | observed/ambiguous/unresolved |
| `opportunity_axis` | 显示机会轴：observed tick / estimated 候选计数 / unresolved | 不判正常/丢帧 |
| `layer_observations` | 来源中的观测实例、queue/node/surface/lifecycle 锚点、事件 | 独立实例，不合并同名 |
| `submissions` | `submission_instance`、queue/sequence、submit、release、代次 | observed/ambiguous/unresolved |
| `commits` | batch、display/vsync/now、Names、`declared_size`/解析数/完整性 | observed/partial/unresolved |
| `display_signals` | 显式 signal/wait、display/serial、status、rate、idle/limited/virtual | observed/unresolved |
| `frame_timeline` | FrameTimeline actual/expected 行 | presented/dropped/unresolved |
| `presentation_evidence` | 提交实例→batch/signal/FrameTimeline 的候选/唯一关联 | unique/candidate/ambiguous/none |
| `coverage` | source family（binder/present_signals/frame_timeline/thread_lifecycle）complete/partial/unavailable；`acquire`/`commit`/`flush` 用同一索引的局部 `*_marker` 覆盖，带 `source_api`/`marker_specific` | 负证据准入；既有 API 无 marker-specific 时只能 unavailable/partial；`functions=complete` 不等于 marker 完整 |
| `requests` | M2 不产出；`status=unavailable`，M4 再补 | unavailable |

### 5.2 层观测与提交

- `queue_id` 用 uint64 十进制字符串；`sequence` 是 buffer 身份，不比较大小、不当内容代次。
- `instance_id` 按实际 queue/node/surface/lifecycle 锚点建立；`(pid, surface_name)` 只作展示/候选匹配，同名/重建/PID 复用不合并，`surface_id` 无来源不虚构。
- `produced` 只在实际生产 marker 时输出；`flush`→`submitted`；`release`→资源归还，不代表显示结束。
- `submission_instance` 由共享生命周期事实生成，附 release/reacquire 代次；不能用“acquire 前最近 flush”单独定义。
- 标识必须含 `source_id`/display/实际域锚点/incarnation：`interval_id` 不能是裸 `"10->11"`；`event_id` 不能只靠 ordinal；同一时间同 seq 的重复行用实际证据 id（source line/row id）确定性区分；无法区分保持 ambiguous。
- 跨窗口身份：`instance_id`/`submission_instance` 由 source 锚点与确定性 identity 生成，不掺窗口行号/序号；同一 source 同一事实在不同窗口复用同一 id；生命周期缺失只能 candidate/unresolved，不猜连续实例。

### 5.3 逐层判定（M3 起，M2 不输出）

`layer_verdicts` 仍在 M3/M4 边界内定义，字段为 `instance_id`、`submission_instance`、`delivery_outcome`、`demand_state`、`demand_basis`、`delay_stage`、`evidence_window`、`evidence`、`missing`。M2 只提供其输入事实，不提前生成。

### 5.4 交付完整性（M3 起）

`delivery_breaks` 的六段状态和 `first_break` 由 M3 在 M2 的 `events`/`commits`/`coverage` 上生成；M2 只登记阶段事实，不判 `proven_absent`。

### 5.5 帧作用域（M5）

`in_frame`/`out_frame` 是 M5 的责任 scope 类型；M2 不输出 `frame_scopes`，也不推断 `blocked_by`。`out_frame` 需要请求/帧事实，M4 后才可能稳定提供。

---

## 6. 判定规则（M3/M4/M5 边界）

### 6.1 三个维度（M3/M4 起）

M2 只输出事实；以下维度由 M3/M4 生成，M5 才进入结论：

- **交付** `delivery_outcome`：`presented_associated`、`composed_only`、`acquired_only`、`not_delivered`、`unknown`；
- **延迟阶段** `delay_stage`：现有枚举；
- **需求** `demand_state` + `demand_basis`：见 §6.5。

硬规则：`acquired_only`/`composed_only`/`demand_unknown`/`estimated` 不得升级为 `healthy`；`not_delivered` 只在需求已证且无提交时成立，不得由提交次数相减推出。

### 6.2 机会与提交映射（M2 只登记轴，M3/M4 才判）

```
M2: opportunity_axis.status = observed | estimated | unresolved
    observed   = 明确 display/RS/VSync 事实中的真实 tick
    estimated  = 只有可信周期、相位未证实 → 仅候选计数，不生成 T_k
    unresolved = 周期/相位不可信 → 不产出机会
    每个 tick 保留 clock_kind/role/time_domain（app_callback/render_service/display）；
    RS/应用 VSync 默认 role=rendering_tick、delivery_eligible=false，只登记事实

M3/M4: 只对 observed 且 delivery_eligible=true 的机会建立
    opportunity = (T_k, required_state, submission_instance, evidence)
    required_state = 该机会所需内容状态（可被多个机会合并）
    submission_instance = 满足该状态的提交实例
    证据 = 提交→实际显示事实的唯一关联（FrameTimeline display actual 或显示侧 explicit signal；
           合成完成/GPU 完成/wait-return 不算）；无唯一关联保持 unknown
```

- `clock_kind`/`role`/`time_domain` 不得被归一成“observed=可直接判”；应用/RS tick 只有在与目标输出/显示时钟唯一关联后才 `delivery_eligible=true`；否则只能作原始事实。
- 一提交可服务合并需求；不是“一提交只能服务一个机会”，也不是“提交次数减法判丢帧”。
- 旧 buffer 不能抵消新需求；无新需求时允许复用。
- `T_k` 不得由 wait-return 上界定义；只有显式显示/RS/VSync 相位或实际 tick 才能定义。`ceil(gap/P)` 只在可信周期且相位已证实时作枚举/核对，不能声称 1.4P 必然丢失机会。

### 6.3 周期与刷新率证据

- 优先级：明确显示/RS/VSync 信号 > `CommitLayers rate:`/显示时钟 > 配置 rate > 帧信号自带 rate > 短间隔子集 > unknown。
- 禁止端点间隔中位数；短间隔子集沿用现有选择法（`auto_present_fence_scopes`，最小 `max(2,n/3)` 个），但只作 `period_source` 证据。
- wait-return 是 signal 上界，不是 VSync 相位；rate-only 不得生成物理机会，不得判正常/丢帧。
- VRR：有分段事实才分段；无分段时 `opportunity_axis=unresolved` 或整窗 unknown，不用一个 period 贯穿。

### 6.4 阶段证据与负证据

- 四值：`observed`、`proven_absent`、`unknown`、`not_applicable`。
- `proven_absent` 准入：source family coverage=complete（仅限 API 实际提供的家族）；`marker_specific=true` 的 `acquire/commit/flush` 覆盖=complete。`functions=complete` 不证明这些 marker 家族；既有 API 不提供 marker-specific 覆盖时必须标 `unavailable`/`partial`，不能伪造 complete。线程/时间窗覆盖；路径不经过其它分支；`CommitLayers` 的 `names_count_matches_size` 仅是必要条件，还须 `names_truncated=false`、`layer_identity_complete=true` 才可 `names_complete=true`；无 timeout/错误信号被当“未发生”。
- 任一不满足 → `unknown`；不得把“没采到”写成 `proven_absent`。

### 6.5 需求（M4）

- `demand_proven`：该层有当前活证据（pending request、在飞/已提交未呈现帧、上一呈现后新到 producer 提交）。`idle`/`limited` 只是显示/政策事实，未 idle、未限帧或 flag 未知都不是“需要新内容”的正证据；
- `no_demand_proven`：无当前需求且 producer/Choreographer 覆盖完整；`idle`/`limited` 只有在目标层、有效期、完整性明确时才可辅助 `no_demand`，不能单独证明有/无需求；历史内容周期不能单独证明；
- `demand_unknown`：其余。
- 新提交只证明有供应；具体需要哪个 `observed` 且 `delivery_eligible=true` 的机会仍由 M4 的 `required_state`、目标机会集合和截止绑定决定。
- 需求可合并；记录 `required_state`、目标机会集合、`since_ns`、证据；旧 buffer 不能抵消新需求；无新需求允许复用。

### 6.6 展示类别（M5）

M5 才把 M3/M4 的维度投影为 `presentation_verdict`：`healthy`、`presentation_unconfirmed`、`delivery_break`、`stall_out_of_frame`、`long_frame`、`frame_start_late`、`late`、`pipeline_late`、`unknown`、`not_applicable`。`composed_only`/`acquired_only`/`demand_unknown`/`estimated` 不得投影为 `healthy`；允许 `secondary[]` 并列，不互相覆盖。

### 6.7 缺失证据

`missing:*` 枚举见 interface §4.11；新增 `missing:display_opportunity`、`missing:unique_association`、`missing:submission_identity`、`missing:event_coverage`、`missing:request_evidence`。不允许自由文本兜底。

### 6.8 多入口去重（M5）

同一 `out_frame` / `long_frame` scope 覆盖 N 个入口时：

- 机制结论只输出 1 次（挂在 C++ 生成的 `event_id` 上）；
- 每个入口保留计数（与现行统计口径一致）；
- 入口正文引用同一 event id，不重复展开；`event_id` 由 `(kind, scope, instance/layer, start, end)` 确定性生成。


### 6.9 长帧 / 短帧的处置（本次讨论后新增）

**结论：去掉“找长帧”的决策权，保留“长帧/短帧”的事实与描述。**

| 逻辑 | 现状 | 新方案 |
|---|---|---|
| 选代表帧（最长） | 决定窗口结论、决定深查哪个 scope | 只用于帧内责任 scope 的选择与时间分解 |
| 长帧阈值（> 2×刷新周期） | 决定 `kind` 与是否深查 | 作为分类依据，区分 `long_frame` / `stall_out_of_frame` / `late`；基准改为该层期望周期 |
| `short_frames` 队列 | 无长帧时的结论形态（抑制 fallback、选证据） | 保留 `kind` 描述；结论来自 L1，不再由 `kind` 决定 |
| 帧清单 | 隐含在代表帧选择里 | 显式登记（每帧时长 + 六段完整性），作为判据输入 |

**三种阈值基准必须分开（现在只有一个全局常数）：**

| 判什么 | 基准 | 说明 |
|---|---|---|
| 入口是否成立 | 用户阈值 / 刷新周期 | 保持现状，另输出 `margin_to_threshold` |
| 帧是否算长 | **该层期望周期**（优先当前活需求/显式 rate；历史内容周期只作 `content_period_hint`，不能单独证明当前需求） | 替掉全局 `2×周期`，避免 30 fps 内容被误判；无证据保持 unknown |
| 是否迟到 | 相对 slot 时刻 | 新增，用于 `late` / `pipeline_late` |

**必须去掉的三处决策作用（改按 `presentation_verdict` 决定）：**

1. `src/perfsage/vnext/window_report.py` 中按 `kind` 选择 hypothesis 来源；
2. 同文件 `fallback` 抑制规则（`kind in ('short_frames','fence_frame')` 时丢弃外部原因）；
3. `native/unit_population.cpp:1891` 的 `short_observation` 分支（`short_frames` + `window_submission`）。

**保留 `kind` 的理由**：`short_frames` 出现在 10 个测试文件与 3 处代码分支（`window_report.py:58`、`unit_population.cpp:1891`、`unit_scopes.cpp:1820`）。保留描述字段可把业务变更面收窄到“结论来源”，而不是推翻报告形态。

### 6.10 术语与入口边界（必须分清）

现有实现里“窗口”被用在三个不同含义上，混用会直接改变入口计数与统计口径：

| 术语 | 定义 | 现有实现中的位置 |
|---|---|---|
| **输入窗口 `input_window`** | 用户在 Excel/界面填的 `[start_ms, end_ms)` | `window_inputs.validate_window_rows` |
| **Fence 间隔 `fence_interval`** | 由输入窗口的**严格前驱** Fence 边界选出的 `first`→`last`，可包含多个合成周期 | `ContentPathIndex::match_fence_window` |
| **显示机会 `presentation_opportunity`** | 明确显示/RS/VSync 事实中的实际 tick；无该事实时只能 `estimated` 候选，不生成物理 `T_k` | 本方案新增 |

三条规则：

1. **入口 = `fence_interval`**，不是“一对相邻 Fence”，也不是输入窗口本身；
2. `fence_interval` 内部只在 `opportunity_axis=observed` 且 `delivery_eligible=true` 时逐机会判定（§6.2），**不得把整段当一个机会**；`estimated`/仅 rendering tick 不参与正常/丢帧判定；
3. 报告中“观测区间 / Fence 对齐范围 / 分析帧范围”三个展示口径必须分别标注对应术语，避免再次被理解成同一件事。

> 这条修正推翻了方案早期的“入口 = 一对相邻 Fence”表述；原表述与 `match_fence_window` 的实际语义不符。

---

## 7. 与帧分析引擎的配合

### 7.1 分工

| 层 | 回答 | 输出 |
|---|---|---|
| L1 交付（M3/M4） | 哪个 observed 机会、哪一层、断在哪段 | `delivery_outcome`/`demand_state`（不消费） |
| L2 主体（M5） | 责任线程与区间 | `responsibility` + `evidence_window` |
| L3 机制（M5） | 那段为什么慢 | 现有 `primary_conclusion`（不改名/不改序） |
| L4 投影（M5） | 入口计数与影响 | `presentation_verdict` + 现有统计字段 |

### 7.2 帧外 scope 的接入

- 触发：M4 的请求事实（`pending_requests`）满足等待条件且该区间无 doFrame；M2 不解析 `scheduleVsyncLocked`，请求缺失时保持 unknown；
- 区间：`[request_ns, on_vsync_ns)`；
- 归集：主线程状态（Running/Runnable/Sleep/D/IO）+ 函数（含 inflate/decode/binder）；
- 规则：复用 `function_load` / `synchronous_wait` / `io_blocking` / `cpu_scheduling_delay`，不新增机制 id；
- 影响时长口径：**墙钟**（与入口间隔口径一致），同时保留 `running_ns` 供对照。

### 7.3 与 `presentation_validation` 的优先级

```
有 FrameTimeline 且 token/层/输出/时间域唯一匹配 → 其 display actual 可作为该层呈现证据
只有 app frame token、无该层 token             → 不得借用；该层 unknown
无 FrameTimeline / 匹配不唯一                  → 不得推断 presented；保持 unknown
两者冲突                                       → 保留两者，标 conflict，不投票、不择一
```

FrameTimeline 只作呈现证据，不作为 slot 轴；空 FrameTimeline ≠ dropped。只有 acquire+commit+wait 时是 `composed_only`/`acquired_only`，不是 `presented_associated`。

### 7.4 哪些帧/段进入帧分析（L3 的责任 scope）

**只有被 L1 指名为责任段的那一段进入 L3**，其余只登记事实。

| L1 判定 | 责任段 | scope 类型 | 调查内容 |
|---|---|---|---|
| `long_frame` | 在飞/应上屏的那一帧 | `frame` + `pipeline_stage`（现有） | 现有完整帧分析 |
| `stall_out_of_frame` | `[request_ns, on_vsync_ns)` | `out_of_frame`（**新增**） | 同一套状态/函数归集，无帧时长维度 |
| `delivery_break: frame_not_submitted` | 该帧 | `frame` | 帧内工作 + 提交段（GPU/等 buffer/主动跳过） |
| `delivery_break: ipc_submission_missing` | 该帧的提交段 | `frame` + 提交段证据 | 为什么没发出（线程状态/binder 等待） |
| `delivery_break: host_receive_missing` | 代理线程 / 对端段 | `producer_task`（**新增**） | 跨进程接收侧 |
| `delivery_break: consumer_not_acquired` / `not_composited` | RS / CompThread 段 | `pipeline_stage`（现有） | 合成侧为什么不取/不合成 |
| `late` | 该帧的帧后工作 + 提交时刻 | `frame` + `out_of_frame` | 为什么 buffer 晚到 vsync |
| `pipeline_late` | RS 周期 / `ProcessComposerFrame` | `pipeline_stage` | 合成链路延迟 |
| `frame_start_late` | 该帧的启动段（回调前等待 + 帧尾） | `frame` + `out_of_frame` | 回调延迟与启动证据 |
| `presentation_unconfirmed` | 该层该代次 | 只登记事实 | **不进 L3**（呈现未确认，不能归因到帧内） |
| `healthy` | — | 不进 L3 | — |

**明确不进 L3 的对象**：`healthy` 的层、无 pending 的静态层、系统层（`ScreenNode`/`RCD*`）、显示帧缓冲（`FrameBuffer` 队列）、未被指名的其它帧（只登记时长与六段完整性）。

现状对照：`long_frame` 已经会剪枝到“代表帧 + 其 pipeline 父帧”，问题主要在 `short_frames` —— 它不剪枝、查窗口内全部候选帧、再取第一条 supported。新方案把两种情况统一为“L1 指名”。

### 7.5 防漏交叉检查

L1 判错会导致 L3 不跑，因此必须有冲突诊断：

```
if 该层有 pending 请求 且 窗口内存在时长 > 该层期望周期的帧
   but L1 判 healthy
→ 输出 diagnostic: verdict_conflict（不做完整调查、不产出根因）
```

验证期用 `presentation_ledger.mode=diagnose`：旧调查链完整保留；M2 只追加事实，M3/M4 只写诊断，不消费 verdict；M5 前 `on` 拒绝。

---

## 8. 落点清单

### 8.1 内部组合点（不新增外部 ABI）

`PresentationLedger` 作为 C++ 内部窄模块（文件位置由实现决定，建议 `native/presentation_ledger.{h,cpp}`），**不新增独立 C ABI**：

- 输入：借用 `facts::Store`、窗口、source/platform、阈值/rate、`ControlView`、`mode`；
- 输出：一个 `facts::Value`（`presentation-ledger-facts/1`），挂在既有 analysis-unit 结果；M2 只输出事实；
- 复用：`ContentPathIndex` 的 wait/cycle/link_wait/observe、`BufferDependencyIndex` 的 release/acquire 代次、`FramePresentationIndex`、`auto_present_fence_scopes`/`present_signals`、`fact_family_coverage`；
- 约束：只读、热路径紧凑、按预算生成小 JSON；M2 截断只标 unresolved/truncated_scopes，M3/M4 受影响结论 unknown；不复制 marker 分类，不新增 `ReleaseBuffer` 解析。

### 8.2 消费点

| 文件 | 改动 |
|---|---|
| `native/unit_scopes.cpp` | M5 才改 fence 分支消费；M2 只加只读事实，不改变找帧 |
| `native/unit_population.cpp` | M2 输出 `presentation_ledger` 事实；M5 才输出 `presentation_verdict`；`analysis_frame_range` M5 派生 |
| `native/unit_content_paths.cpp` | 只读访问器；观测实例的 queue/node/surface 锚点，不强制合并；复用既有解析 |
| `src/perfsage/vnext/window_report.py` | M2 只投影 facts；M5 才投影 verdict；保留现有卡片结构 |
| `src/perfsage/vnext/window_preview.py` | 时序图增加“图层代次”刻度；不再把封套当“实际分析帧范围”标签 |

### 8.3 契约与文档同步（AGENTS 要求）

- `docs/architecture-v1/contracts.md`：M5 前按实际接口同步字段/枚举/六段/missing；M2 不新增独立 ABI；
- `docs/architecture-v1/uml-model.json` + 对应 puml/svg：`PresentationLedger`、`LayerVerdict`、`DeliveryBreak`（M5 前同步）；
- `docs/architecture-v1/migration.md`：迁移条目与暂停任务边界；本轮不改这些文件，由后续实施在获授权时同步。

---

## 9. 分阶段与验收（与 §16 同一套阶段，不再另立 Phase 语义）

| 阶段 | `mode` | 输出约定 |
|---|---|---|
| **M2 只读事实** | `off` / `diagnose` | `off` 与 M1 候选逐字节一致；`diagnose` 只追加 `presentation_ledger` 事实，不产出 verdict |
| **M3 呈现准入** | `diagnose` | 只算 `delivery_outcome`，不消费；`presented_associated` 需唯一“提交→显示事实” |
| **M4 需求诊断** | `diagnose` | 只算 `demand_state`/合并需求，不切换 |
| **M5 受控切换** | `on` | 才消费 verdict；变更表逐条；M5 前 `on` 拒绝 |

### M2 验收（只读事实）

1. `mode=off` 与 **M1 验收候选**逐字节一致（同一批 Trace 逐字段 diff；不以当前未提交工作区为基线）；
2. 账本同输入重复 5 次逐字节一致；
3. 每个事实行标 `observed/estimated/unresolved`；无 verdict/healthy/not_delivered；
4. `opportunity_axis=estimated` 不得生成 `T_k`，不得参与正常/丢帧；
5. `coverage`/`missing`/`truncated_scopes` 可解释；不允许“全部 observed”而无 coverage；
6. 窗口层与独立生产者都能登记；同名/重建/PID 复用不合并。

### M3/M4 诊断验收

1. `diagnose` 下旧字段与 `off` 逐字节一致（账本不得反向影响旧结论）；
2. 逐入口 A/B：一致 / 已知业务变化 / **未解释**；
3. **未解释项为 0** 才允许进 M5；
4. 抽取的 `present_signals` 使 trace 模式输出逐字节不变；M3/M4 只读 M2 事实。

### M5 验收（切换）

1. 输出契约表三列齐全：**保留**（第一根因名称/顺序/统计口径、入口计数）、**变更**（`present_fence_gap` 起点等）、**新增**（`presentation_verdict` 等）；
2. 四处断言显式更新（见 §10）；
3. 全量回归通过；
4. **不得笼统承诺“第一根因不变”**：只在“调查对象未变的入口”上逐项验证；调查对象改变的入口必须列入变更表并单独批准；
5. `mode=on` 只在 M2+M3+M4 完成后启用。

### M6 验收（清理）

1. 删除项均有零调用证明（含**原生行为测试**也不再用它，不能只看生产调用点）；
2. 二次回归通过；
3. 开关收敛为 `off/on`，文档同步。

> 注意：验收**不是**“11 行都能塞进唯一类别”，也**不是**“原因未明确归零”——后者可以用 `unknown` 合法表达。正确口径是“每条结论有充分证据，未知被正确保留”。

---

## 10. 冻结输出与基线影响

必须显式更新的既有断言（业务变更，不重生成基线）：

| 位置 | 现状断言 | 变更 |
|---|---|---|
| `tests/test_native_fence_window_boundaries.py:59-78` | `fence_boundary=[1050,1153]`、`matching_method=fence_frame_pipeline`、pipeline 三角色 | 边界与匹配来源改为账本口径 |
| `tests/test_native_fence_time_fallback.py:54-55` | `analysis_frame_range=[1000,1100]`（完全在窗口外） | M5 改由调查帧派生；M2 不改 |
| `tests/g02_external_platform/suite.json:111` | `FENCE-HALF-OPEN-BOUNDARY` 的 candidate 关系 `[prior, overlap]` | M5 增加 `presentation_verdict`，关系语义保留 |
| `tests/test_native_fence_window_boundaries.py:89-124` | `candidate_frames==[]` 视为“未找到” | M3/M5 改为 `delivery_break` 或 `unknown`，不得无证据 `not_composited` |
| `tests/test_native_fence_time_fallback.py:91`、`tests/test_native_pipeline_long_frame.py:90-159`、`tests/test_native_fence_rs_pipeline.py:41,143`、`tests/test_native_content_paths.py:116`、`tests/test_native_request_vsync_pipeline.py:98,129`、`tests/test_fence_window_contract.py:53`、`tests/test_native_window_oracle_parity.py:371`、`tests/test_vnext_window_analysis.py:104-206`、`tests/test_window_saved_explanations.py:150` | `kind == 'short_frames'` 作为结论形态 | **`kind` 不变**（描述字段），M5 只新增 `presentation_verdict`；这些断言预期无需改动 |
| `src/perfsage/vnext/window_report.py:58`（fallback 抑制）、`:42-43/150/193/205/237`（kind/long_frame 使用） | 按 `kind` 抑制 fallback / 选择展示 | M5 改按 `presentation_verdict`；`kind` 仅用于展示；实施前重新 grep，勿只信旧行号 |

`kind` 的处置原则：**保留、不删除、不再作为结论来源**。这样 10 处测试断言中的绝大多数保持不变，业务变更面收敛到“结论来源”和 4 处边界断言。

缓存身份：`_engine_revision()` 已包含 Python 全量摘要与原生实现身份，C++/Python 改动会自动失效旧结果；M5 需评估 4000 份重算成本并写入发布说明。M2 facts 另按 `(source_identity, schema)` 复用。

---

## 11. 性能、预算与恢复

| 项 | 预算 |
|---|---|
| 账本构建 | 单次扫描 Store，按 source 缓存一份，跨窗口复用；facts 键 `(source_identity, schema)` |
| 每窗口 | O(窗口内 fence 数 + buffer 事件数)，二分查找，无全量拷贝 |
| 取消 | 循环内按现有 `ControlView` 检查；取消不写部分结果，保持恢复语义 |
| 恢复 | ledger 是派生只读事实，不作为权威持久资产；恢复时重新借用 Store 生成，不运输指针 |

**预算不做未实测承诺**：

| 项 | 约定 |
|---|---|
| 计算/输出 | 每窗口有界；上限由 4000 份规模实测分布定稿，不承诺固定 32 interval/8 layer/128 generation，也不承诺 1 MB |
| M2 截断 | 写 `truncated_scopes`；受影响 layer/interval/submission 标 `unresolved`，不输出 verdict |
| M3/M4 截断 | 受影响结论必须 `unknown`，不得 `healthy`/确定 `not_delivered` |
| 展示体积 | 可在投影阶段截断展示；判定完整性不变 |
| 内存 | 只保留 borrowed 视图/索引，不复制大列；超限按计算截断处理 |

上限是实验预算，不是正确性边界；M2 定稿前只做有界截断和可解释诊断。

---

## 12. 风险与回滚

| 风险 | 处置 |
|---|---|
| 账本与现有结论冲突 | 并列输出 + `conflict` 标记，不投票；报告标注来源 |
| 帧外 scope 改变影响统计 | M5 单独验收“调查对象未变入口的第一根因与统计口径不变”；M2–M4 只诊断 |
| 采集缺 binder 导致误判 `ipc_submission_missing` | 负证据必须有 `coverage=complete`；否则 `unknown`，不得用 `insufficient_evidence` 自由文本 |
| VRR 下周期算错 | 无分段事实就 `unresolved`/unknown；禁止端点中位数；`rate:` 只作 estimated 候选，不定义物理机会 |
| wait-return 被当相位 | 只定义间隔端点；`opportunity_axis=observed` 必须来自明确显示/RS/VSync tick |
| 身份串接 | 观测实例 + incarnation；同名/重建/PID 复用不合并 |
| 回滚 | 旧路径保留期间（M2–M5）`mode=off` 配置回滚；M6 实际删除旧路径后才版本回退。M2–M5 不改旧字段，但以 M1 验收候选为基线，不要求回到 M1 之前；M1 已批准的数值变化不在此约束内 |

---

## 13. 待确认决策（请逐条拍板）

| # | 决策 | 建议默认 |
|---|---|---|
| D1 | 判定粒度 | 入口 × 观测实例 × observed 机会；estimated 不作判定 |
| D2 | 目标帧率/需求来源 | 优先当前活证据（pending/在飞/新提交）；历史内容周期只作 `content_period_hint`；无证据 `demand_unknown` |
| D3 | 帧外 scope 影响时长口径 | 墙钟，同时给 `running_ns` |
| D4 | 同一停顿跨多入口 | 机制 1 次 + 入口各自计数（C++ event id） |
| D5 | FrameTimeline 与账本冲突 | 并列 + `conflict`，不择一 |
| D6 | 第一根因保持的范围 | **拆开**：M2–M4 旧输出相对 **M1 验收候选**逐项不变（M1 已批准变化除外）；M5 只对“调查对象未变”的入口承诺不变，调查对象改变的入口列入变更表并单独批准 |
| D7 | 阈值与周期口径 | 入口阈值不变；周期按 §6.3 证据优先级（**不用端点中位数**）；wait-return 不定义相位；rate-only 只 estimated |
| D8 | `present_fence_gap` 起点 | 改 `prev.end`（端点差），`basis` 写明来源 |
| D9 | `kind`（长帧/短帧）的去留 | **保留为描述字段**，M5 决策改由 `presentation_verdict`；M6 后再评估 |
| D10 | 三种阈值基准 | 入口=用户阈值/刷新周期；帧长=该层当前活需求/显式 rate；迟到=相对 observed 机会 `T_k` |
| D11 | 判 `healthy` 但存在超阈值帧 | 输出 `verdict_conflict` 诊断，不产出根因；不静默 |
| D12 | 帧很短但回调/启动晚 | 保留 `frame_start_late`，但判定需“目标回调时刻 + 实际启动时刻”两项证据；可与 `stall_out_of_frame` 并列进 `secondary[]` |
| D13 | 判定模型 | 采纳三维度（`delivery_outcome` × `delay_stage` × `demand_state`），投影允许并列，不再要求单值互斥 |
| D14 | `acquired_only`/`composed_only` 能否判 `healthy` | **不可**；无实际显示事实时保留 `presentation_unconfirmed` |
| D15 | 入口术语 | 入口 = `fence_interval`；输入窗口 / Fence 间隔 / observed 机会三者分离（§6.10） |
| D16 | 预算 | 不承诺 1 MB/固定 32/8/128；M2 有界截断，M3/M4 受影响 unknown；上限待实测 |
| D17 | 验收口径 | **事实状态正确 + 未知正确保留**；不以“每行唯一归类”或“原因未明确归零”为标准 |
| D18 | M2 输出边界 | 内部 `PresentationLedger`，复用 Store/既有索引，经既有 analysis-unit 结果返回；无独立外部消费者则不新增七列 C ABI |
| D19 | `mode=on` 前置条件 | 必须 M2+M3+M4 完成并进入 M5；之前明确拒绝，不静默当 diagnose |
| D20 | 层/提交身份 | 观测实例 + queue/node/surface/lifecycle 锚点；`(pid,surface_name)` 不单独证明稳定身份；不虚构 `surface_id` |

---

## 14. 验收用例矩阵

| 用例 | 构造 | 期望 |
|---|---|---|
| M2-U1 双实例 | 窗口层 + 独立视频层，Fence/flush/acquire/commit 完整 | 两个独立 `instance_id`，不合并；各自 events/submissions；身份状态明确 |
| M2-U2 身份复用 | 同名层/同 PID 复用、queue 重建 | 保留独立观测实例；跨实例不合并；`identity_status=ambiguous/unresolved` |
| M2-U3 只有 wait-return | 无显式 VSync/显示信号 | `opportunity_axis=unresolved` 或 `estimated` 候选计数；不得生成物理 `T_k`，不得判正常/丢帧 |
| M2-U4 显式 tick | 有明确 display/RS/VSync 信号 | 只按观测 tick 枚举机会；count 与 interval 一致 |
| M2-U5 Names 不完整 | `CommitLayers size:3` 但解析 2 个 | `names_count_matches_size=false`、`names_complete=false`；不得判 `not_composited` |
| M2-U6 release 后代 | release 后同 seq 重新提交 | `submission_instance` 分代；release 不当显示结束 |
| M2-U7 预算截断 | 第 9 层/超上限窗口 | `truncated_scopes`；该层/区间 unresolved；不得 healthy |
| M2-U8 模式 | `off`/`diagnose` 同一窗口 | off 与 M1 候选逐字节一致；diagnose 只追加 facts；`on` 拒绝 |
| U1 帧外停顿 | 窗口层 120 ms inflate/decode，视频 30 fps 正常 | `stall_out_of_frame`（M5），责任 = 帧外 scope |
| U2 长帧 | 窗口层单帧 40 ms，其后正常 | `long_frame`（M5），帧内分解 |
| U3 提交 IPC 缺失 | 有 `queueBuffer`、无提交 IPC | `ipc_submission_missing`（M3/M5） |
| U4 内容节奏 | 90 Hz 显示，30 fps 唯一内容源，无 pending | 该层 `demand_unknown`/`no_demand_proven` 按覆盖；不得因历史周期单独判 healthy |
| U5 层未参与合成 | `Names` 不含该层但 `names_complete=false` | `unknown + missing:commit_layer_identity`；完整 Names 才可 `not_composited` |
| U6 迟到 | 新代次在 observed 机会后 acquire | `late`/unknown；不得用 wait 上界证明迟到 |
| U7 VRR | 90→60 Hz 切换，无分段事实 | `opportunity_axis=unresolved` 或分段；禁止端点中位数/单 period 贯穿 |
| U8 证据缺失 | 删掉 binder 事件 | `unknown + missing:binder_transactions`（不再用 insufficient_evidence） |
| U9 多入口同因 | 一次 300 ms 停顿覆盖 5 个入口 | 机制 1 次，入口 5 条，同一 event id |
| U10 现状回归 | 现有 fence 用例 | 除已列断言外逐字段一致；M1 候选为对照 |
| U11 多短帧队列 | 窗口内 3 个短帧、全部 delivered | M3/M5 才可判；`kind` 仍为 `short_frames` |
| U12 多短帧 + 未送达 | 3 个短帧、全部停在提交段 | `delivery_break`；`kind` 仍为 `short_frames` |
| U13 冲突诊断 | L1 判 `healthy` 但有 pending + 超阈值帧 | 输出 `verdict_conflict`，不产根因 |
| U14 呈现未确认 | 层 acquire/commit 但无实际显示事实 | `composed_only`/`acquired_only`；`presentation_unconfirmed`，不得 healthy |
| U15 启动晚 | 回调晚但帧短；提供目标回调时刻 + 实际启动时刻 | `frame_start_late`，可与 `stall_out_of_frame` 并列 |
| U16 预算截断 | 超过实测预算的窗口 | `truncated_scopes`；受影响结论 unknown，不得确定 healthy |

---

## 15. 交付顺序建议

1. **M2**（复用 + 只读事实）→ 在本 Trace 与 2–3 份真实 Trace 上核对事实覆盖：fence 间隔、层/提交实例、commit/Names、FrameTimeline 可用性；不判 verdict；
2. 依据核对结果收敛 M2 字段与预算；
3. **M3**（呈现准入）→ 只算 outcome，逐入口对比旧结论；
4. **M4**（需求诊断）→ 只算 demand/合并需求；
5. **M5**（切换）→ 才消费 verdict、逐条更新断言与文档；M6 删除旧路径。

细节见 §16（复用入口与迁移路径）。

---

## 16. 复用入口与迁移路径（strangler 方式）

原则：**先在现有入口上长出新路径，与旧路径并行跑，对比通过后切换，最后删除旧路径。** 全程不重建解析器、不复制业务规则。

### 16.1 可复用入口（已核对调用点）

| # | 入口 | 位置 | 复用方式 | 现有调用点 |
|---|---|---|---|---|
| E1 | 缓冲标记解析：`FlushBuffer` / `DoFlushBuffer` / `acquire buffer sequence` / `ReleaseBuffer` | `native/unit_content_paths.cpp:310-330`；`native/unit_buffer_dependencies.cpp:31,137-159` | 直接复用 `data->flushes` / `data->acquired` / `acquisition_cycles`，加只读访问器；release 复用 `BufferDependencyIndex` 的既有索引/窄访问器，**不新增第二套 ReleaseBuffer 解析** | 索引构造期一次遍历 |
| E2 | Fence → 合成 → CommitLayers 的周期解析 | `ContentPathIndex::cycle` `:119-152` | 直接复用 | `reverse_fence` / `fence_stages` / 账本 |
| E3 | 队列+序列 → 生产者任务 → 应用帧 | `link_wait` `:598-686` | 直接复用 | `reverse_fence` |
| E4 | 严格前驱括号（`first` / `last`） | `match_fence_window:471-483` | 抽成 helper 供账本复用 | 窗口模式 |
| E5 | 信号分组 / 周期推导 / 刷新切换 / idle / 限帧 / 容差 | `auto_present_fence_scopes:2333-2412` | 抽成 `present_signals` helper，**trace 与 window 共用一份** | trace 模式（`unit_scopes:3935`） |
| E6 | scope / metric 装配 | `add_scope`、`interval_metric`、`add_external_metric`、`stable_identity` | 直接复用 | 全部分析 |
| E7 | 缓存生命周期 | `FenceApplicationCache`（`unit_scopes:232`）、`ContentPathIndexCache`（`:1351`） | 新增 `PresentationLedgerCache`，同模式、同生命周期 | 窗口模式 |
| E8 | FrameTimeline 呈现事实 | `FramePresentationIndex`（见 `docs/native-layer-presentation.md`） | 按 token/层/输出/时间域窄查询复用；只作呈现证据，不作 slot 轴 | 可选能力 |
| E9 | 选帧 kernel | `perfsage_select_application_window` | 保留为帧内证据，不作结论 | `unit_scopes:1632` |
| E10 | 窗口分组 | `unit_population` 的 `windows` / `observations` | 账本挂到同一分组投影 | 结果投影 |

**E5 是必须做的一步**：不抽公共 helper 就会出现“trace 模式和窗口模式两套 fence 判定”，违反 `AGENTS.md` 的“不维护两套独立演进的业务规则”。

### 16.2 四阶段与门禁

| 阶段 | 步骤 | 产物 | 门禁 |
|---|---|---|---|
| **M2 只读事实** | T1 抽 `present_signals` helper（纯重构）<br>T2 索引加只读访问器 + 复用 `BufferDependencyIndex` 释放事实<br>T3 `PresentationLedger` + Cache，只写事实<br>T4 只读 CLI（可选） | 事实账本 | **G1**：`mode=off` 与 M1 候选逐字节一致；重复 5 次一致；事实覆盖可解释 |
| **M3 呈现准入** | T5 只算 outcome（含 composed_only/unknown），不消费<br>T6 A/B harness | outcome 诊断 | **G2**：逐入口无未解释分歧；presented_associated 有唯一显示事实 |
| **M4 需求诊断** | T7 只算 demand/合并需求，不切换 | demand 诊断 | **G2**：需求/复用/unknown 可解释 |
| **M5 切换** | T8 消费 verdict；停用三处 `kind` 决策分支<br>T9 全量回归 + 4 处断言显式更新 + 契约/UML | 新结论 | **G3**：全量回归通过；调查对象未变入口首因不变 |
| **M6 删除** | T10 零调用证明后删旧路径<br>T11 去开关、升版本、归档文档 | 精简实现 | **G4**：删除后回归仍全绿 |

### 16.3 一键替换的开关设计

```
config: presentation_ledger.mode = "off" | "diagnose" | "on"
```

- 三态：`off`（现行为）→ `diagnose`（只追加事实/诊断，不消费）→ `on`（M5 后才消费 verdict）；
- M2 默认 `off`；`diagnose` 在 M2 只输出 facts，在 M3/M4 只写诊断；M5 前 `on` 明确报“尚不支持”，不得静默降级；
- 必须进入确定性配置（`window_tasks._submit` 的 `deterministic_configuration`），参与结果身份，避免不同模式复用同一缓存；
- **一键** = 改 `config/default_config.json` 一处默认值 + 删除旧分支，不改调用方。

### 16.4 A/B 对比方法

对同一 Trace、同一窗口，分别跑 `off` 与 `diagnose`：

| 对比项 | 期望 |
|---|---|
| `frame_decision` / `findings` / 统计字段 | **逐字节一致**（诊断模式不得影响旧结论） |
| 新增 `presentation_ledger` 字段 | 仅诊断模式存在；M2 只有 facts |
| 每个入口的 `delivery_outcome`/`demand_state`（M3/M4） | 与事实表一致；M2 不产出 verdict |

分歧分类：**一致 / 已知业务变化（进清单）/ 未解释（阻塞切换）**。未解释项不得以“看起来差不多”通过。

### 16.5 删除清单（必须先用零调用证明）

| 删除对象 | 位置 | 前置证明 |
|---|---|---|
| `match_fence_window` | `unit_scopes.cpp:1443`（唯一生产调用） | 切换后 grep 无生产调用，**且不再有原生行为测试依赖它**；测试覆盖改走账本 |
| `reverse_fence` | `unit_scopes.cpp:1537`（唯一调用） | 同上 |
| `fence_stages` | `unit_scopes.cpp:1600`（唯一调用） | 同上 |
| `selected_wait` | `unit_content_paths.cpp:708,723` | 随上两项一起失效 |
| 固定回溯分支 | `unit_scopes.cpp`（固定回溯） | 账本命中率达标，且保留为 `unknown`/missing 的显式诊断 |
| `short_observation` 分支 | `unit_population.cpp:1891` | verdict 覆盖该场景（M5） |
| `fallback` 抑制规则 | `window_report.py:58` | 同上 |
| 旧 `analysis_frame_range` 封套算法 | `unit_population.cpp:1876-1888` | 改由调查帧派生 |
| `perfsage_delivery_cycles` | `fence_chain.cpp:113` | **当前无调用（native 与 tests 均为 0）**；其注释禁止仅由 rate 合成机会，M2 沿用该语义；先决定“复用做 observed 轴”还是删除，不可留死符号 |

### 16.6 明确不能删

| 对象 | 原因 |
|---|---|
| `auto_present_fence_scopes` | trace 入口（`mode=present_fence`）仍在用；只抽取其信号/配对逻辑 |
| `cycle` / `link_wait` | 被 `observe` 与账本共用 |
| `perfsage_select_application_window` | 帧内证据仍需 |
| ContentPathIndex 其余能力（`observe` / `producers` / `acquisitions`） | 普通帧与 trace 入口使用 |

### 16.7 工作量初估（不含评审与真机验证）

| 步骤 | 估时 |
|---|---|
| T1 抽 `present_signals`（含 trace 模式回归） | 0.5 d |
| T2 访问器 + 复用 `BufferDependencyIndex` 释放事实 | 0.5 d |
| T3 账本 + Cache（事实） | 2 d |
| T4 CLI（可选） | 0.5 d |
| T5 M3/M4 outcome/demand 计算 | 1.5 d |
| T6 A/B harness | 1 d |
| T7 规则收敛（含 D6/D12） | 1 d |
| T8 切换 + 断言更新 | 1.5 d |
| T9 契约/UML/回归 | 2 d |
| T10–T11 删除与去开关 | 1 d |
| **合计** | **约 11.5 人日** |

---

## 17. 并行开发编排

前置：先完成 **接口冻结**（`docs/fence-window-presentation-ledger-interface.md`），字段/枚举/六段/missing id/开关/缓存键从冻结文档取，不允许各 Lane 自行命名。

### 17.1 文件所有权矩阵（硬约束）

| Lane | 独占文件 | 内容 |
|---|---|---|
| **A（主）** | `native/presentation_ledger.{h,cpp}`、`native/unit_scopes.cpp` | 账本内核、消费点、`present_signals` 抽取；**唯一构建发起者** |
| **B** | `native/unit_content_paths.{h,cpp}`、`native/unit_buffer_dependencies.{h,cpp}` | 只读访问器；复用既有 release/acquire 代次，不新增 ReleaseBuffer parser |
| **C** | `tests/`、`scripts/` | 合成夹具构造器、A/B harness、逐入口对比脚本 |
| **D** | `src/perfsage/vnext/window_*.py`、`docs/` | 投影骨架、契约/UML/迁移文档 |

规则：

1. 同一文件只允许一个 Lane 修改；
2. **原生构建只有一个 lane**：B/C/D 不触发 `build_native`，合并后由 A 统一构建；
3. 每份任务书必须包含：冻结文档路径、验收标准、“改了哪些文件/跑了哪些命令/结果如何”；
4. 合并与门禁只在 A 执行，子会话不自行验收。

### 17.2 四种并行工具的选择

| 工具 | 适用 |
|---|---|
| `subagent_fork`（继承本次对话） | A 的账本内核、判据实现——需要共享本次分析结论 |
| `subagent`（只给任务书） | B/C/D——文件域独立、任务可完全书面化 |
| `workflow` | 大规模扇出（如 4000 份 Trace 审计），本任务不使用 |

### 17.3 检查点与墙钟

| 检查点 | 内容 | 串行 | 并行（含协调） | 交付物 |
|---|---|---|---|---|
| C0 | 接口冻结 | 0.5–0.75 h | 同 | `…-interface.md` |
| **C1** | M2：抽取、访问器、事实账本 | 3–5 h | **2–3 h** | `off` 逐字节一致 + 事实覆盖报告 |
| **C2** | M3：outcome + A/B harness | 3–5 h | **2–3 h** | outcome 诊断 |
| **C3** | M4：demand + 合并需求 | 3–4 h | **2.5–3.5 h** | demand 诊断 |
| **C4** | M5：切换 + 断言/契约更新 | 3–4 h | **2.5–3.5 h** | 回归全绿 + 变化清单 |
| **C5** | M6：删除 + 去开关 | 1–2 h | **1 h** | 精简实现 + 二次回归 |
| 合计 | — | 10–16 h | **7–10 h** | — |

瓶颈不可并行：原生构建 50–80 min、全量回归 60–160 min（实测：增量构建 248 s，2713 个 Python 测试/435 文件，目标子集 19 个用 6.9 s）。

### 17.4 并行风险

| 风险 | 后果 | 处置 |
|---|---|---|
| 契约漂移 | 各 Lane 起不同字段名，合并返工 1–2 h | 接口冻结先行；字段只从冻结文档取 |
| 构建抖动 | B/C 拿到 A 正在改的 DLL | 构建 lane 独占；B/C 合并后验证 |
| `unit_scopes.cpp` 冲突 | 抽取与消费互相踩 | 该文件单 owner（A） |
| 夹具重复 | C 与 A 各造一套合成 trace | 夹具归 C，A 只消费 |

---

## 18. 测试夹具设计（C Lane）

所有夹具为**合成 ftrace 文本**（沿用 `tests/test_native_fence_window_boundaries.py::trace` 的写法），不提交真实 Trace。每个夹具必须同时声明“必须存在的 marker”与“必须缺失的 marker”。

| 用例 | 必须存在 | 必须缺失 | 关键断言 |
|---|---|---|---|
| M2-U1 双实例 | 窗口层 + 独立视频层；Fence/flush/acquire/commit 完整 | — | 两个独立 instance；不合并；身份状态明确 |
| M2-U2 身份复用 | 同名层/同 PID 复用、queue 重建 | — | 独立实例；`identity_status=ambiguous/unresolved` |
| M2-U3 只有 wait-return | 无显式 VSync/显示信号 | 显式 tick | `opportunity_axis=estimated/unresolved`；不生成 `T_k` |
| M2-U4 显式 tick | 明确 display/RS/VSync 信号 | — | 只按观测 tick 枚举机会 |
| M2-U5 Names 不完整 | `size:3` 但解析 2 个 | — | `names_count_matches_size=false`、`names_complete=false`；不判 `not_composited` |
| M2-U6 release 后代 | release 后同 seq 重新提交 | — | `submission_instance` 分代；release≠显示结束 |
| M2-U7 预算截断 | 第 9 层/超上限 | — | `truncated_scopes`；受影响 unresolved；不 healthy |
| M2-U8 模式 | `off`/`diagnose`/`on` | — | off 与 M1 候选一致；diagnose 只追加；on 在 M5 前拒绝 |
| U1 帧外停顿 | `Choreographer#scheduleVsyncLocked` → 120 ms 无 `doFrame` → `onVsync`；窗口层首尾 `FlushBuffer` | — | M5：`stall_out_of_frame`；责任=帧外 scope |
| U2 长帧 | 单个 `doFrame` 40 ms，内含 `layout`；窗口层该周期无新 flush | — | M5：`long_frame`；`frame_cause=duration` |
| U3 IPC 缺失 | `queueBuffer` + `ProducerSurfaceDelegator::QueueBuffer` | 提交 binder、host `FlushBuffer`、`acquire` | M3/M5：`ipc_submission_missing` |
| U4 内容节奏 | 单一 30 fps 内容源 + 90 Hz `PresentFence_0`；无 `scheduleVsyncLocked` | 应用帧请求 | 不得因历史周期单独判 healthy；按 M4 需求证据 |
| U5 层未合成 | `CommitLayers Names` 不含该层且 `names_complete=false` | 该层 acquire | `unknown + missing:commit_layer_identity`；完整 Names 才可 `not_composited` |
| U6 迟到 | 新代次在 observed 机会后 acquire | 实际显示事实 | `late`/unknown；不得用 wait 上界证明 |
| U7 VRR | 前段 `rate:90`、后段 `rate:60`，无分段事实 | — | `opportunity_axis=unresolved` 或分段；禁止端点中位数 |
| U8 证据缺失 | 其余完整 | 全部 binder | `unknown + missing:binder_transactions` |
| U9 多入口同因 | 300 ms 停顿跨 5 个入口 | — | 机制 1 次、入口 5 条、同一 event id |
| U11 多短帧全送达 | 3 个短 `doFrame`，每帧都有 flush+acquire | — | M3/M5 才判；`kind=short_frames` 不变 |
| U12 多短帧未送达 | 3 个短 `doFrame`，只有 `queueBuffer` 无 IPC | host flush / acquire | `delivery_break`；`kind` 不变 |
| U13 冲突诊断 | L1 将判 healthy，但 pending + 超阈值帧 | — | `verdict_conflict` 诊断，无根因 |
| U14 呈现未确认 | 有 acquire/commit，但无实际显示事实 | 实际显示事实 | `composed_only`/`acquired_only`；不得 healthy |
| U15 启动晚 | `scheduleVsyncLocked` → 16.6 ms → `onVsync`；帧 0.4 ms；给出目标回调时刻 | — | `frame_start_late`（+ secondary） |
| U16 预算截断 | 超过实测预算的窗口 | — | `truncated_scopes`；受影响 unknown |

夹具落点：`tests/fixtures/fence_ledger/`（构造函数放 `tests/fence_ledger_trace.py`），期望值以 JSON 存 `tests/fixtures/fence_ledger/expected/*.json`，由 C Lane 与 A Lane 共同评审后冻结。

---

## 19. 开放问题的建议答案（Q1–Q16）

| # | 问题 | 建议答案 |
|---|---|---|
| Q1 | 层 `queueId` 在窗口内变化（Surface 重建） | 保留来源中的独立观测实例（queue/node/surface/lifecycle）；`(pid, surface_name)` 只作候选匹配，不强制合并；缺唯一绑定 unknown |
| Q2 | `CommitLayers` 缺失 | 不得用 producer flush 推断“参与合成的层”；只能登记候选/unknown，标 `missing:commit_layers`；禁止判 `not_composited` |
| Q3 | 300 ms 停顿跨 5 个入口、其中视频层也变化 | 停顿事件 1 个、入口 5 条；层判定逐入口独立；视频层变化不影响窗口层判负 |
| Q4 | VRR 在窗口内切换 | 有分段事实才分段；无分段则 `opportunity_axis=unresolved`/整窗 unknown；**禁止端点中位数**；rate-only 只 estimated |
| Q5 | `sharedBufferMode=1` | 该层标 `unsupported:shared_buffer_mode`（作为 missing/诊断），排除应用丢帧判定；不新增配置框架 |
| Q6 | direct scanout / 硬件叠加 | 若层在 `Names` 但无 `acquire`，用 HWC/HdiOutput 证据；无证据则 `unknown + missing:hwc_layer_binding`，不得判正常/丢帧 |
| Q7 | binder 稀疏导致误判 | coverage=partial/unavailable → `unknown`；不用 `insufficient` 自由文本；阈值待实测 |
| Q8 | 系统/应用主动限帧 | `intentional_frame_limit`/`idle` 只是政策事实；目标层、有效期、完整性明确时才可辅助 `no_demand`，否则 `demand_unknown`；不单独证明有/无需求 |
| Q9 | 首帧/无历史周期 | 无显式 tick 则不生成 observed 机会；配置 rate 只作 estimated；缺证据 `missing:display_opportunity` |
| Q10 | 层名含空格/被截断 | 按 `,zorder:` 分隔解析；层名允许空格；截断时 `names_complete=false`，不据此判 not_composited |
| Q11 | `queueId` 为空或 0 | 拒收该 buffer 事件，标 `missing:buffer_queue`，不参与代次判定 |
| Q12 | FrameTimeline 与账本冲突 | 并列输出 + `conflict=true`，报告写明两个来源；不投票 |
| Q13 | trace 模式与窗口模式门槛不同 | 共用信号/周期逻辑，入口门槛各自保留；同一间隔进入共同分析后事实一致；不共用 verdict 结论 |
| Q14 | 入口到底是窗口、间隔还是机会 | 入口 = `fence_interval`；输入窗口 / Fence 间隔 / observed 机会三者分离（§6.10），报告三处展示口径分别标注 |
| Q15 | 无逐 buffer 呈现关联时怎么判 | `composed_only`/`acquired_only` + `presentation_unconfirmed`；不判 `healthy`；附 `missing:unique_association` |
| Q16 | 采集截断是否影响结论 | M2 写 `truncated_scopes`/unresolved；M3/M4 受影响 unknown，不能输出确定 `healthy`；展示体积截断另计 |

---

## 20. 外部审查意见处置（v2 历史 + 本轮 v3；§20.4 为当前）

审查结论：方向值得推进；原 v1 有三份文档不适合冻结，且有几条核心判据会产生系统性误判。以下逐条处置。

| # | 审查意见 | 结论 | 处置位置 |
|---|---|---|---|
| 1 | 决策树不完备；类别混合“交付结果”与“延迟阶段” | **采纳** | §6.1 三维度、§6.2 逐机会、§6.6 投影 + `secondary[]`；D13 |
| 2 | `acquire` 换代 → `healthy` 是最大误判源 | **采纳** | §6.1 维度 A 引入 `acquired_only`；接口 §5.1 呈现准入；D14 |
| 3 | “`prev.end` 无 pending → 整段不欠帧”会漏报 | **采纳（v3 细化）** | §6.2/§6.5 改为 observed 机会 + `demand_state`/`demand_basis`；接口 §5.4 |
| 4 | 端点间隔中位数会算出 22.158 ms（45.1 Hz） | **采纳** | §6.3 证据优先级（含短间隔子集选择法）；Q4；检视 R20 |
| 5 | 布尔五段混淆“没发生/没采到/不适用” | **采纳** | §6.4 四值状态 + `proven_absent` 准入；接口 §3.2/§4.5/§5.2 |
| 6 | “只查指名段”与“第一根因始终不变”冲突 | **采纳** | §9 拆 M2–M4/M5 输出契约；D6 改写为“分阶段、分入口” |
| 7 | 接口不足以表达方案；文档间不一致 | **采纳** | 接口升 v2：输入域补线程/进程/层身份、buffer 补生命周期与提交实例、输出补 interval 身份；统一 `mode` 三态；补 `missing:hwc_layer_binding` |
| 8 | 入口“一对相邻 Fence”与 `match_fence_window` 不符；预算算错 | **采纳** | §6.10 术语分离（输入窗口/Fence 间隔/机会）；§11 与接口 §8 预算分两层；D15/D16 |
| 9 | `reverse_fence` 有原生行为测试，单一生产调用点不足以证明可删 | **采纳** | §16.5 删除前置条件加“含原生行为测试”；M6 验收同步 |
| 10 | D12 不应按“晚几个周期”区分 | **采纳** | D12 改为“目标回调时刻 + 实际启动时刻”两项证据，可与 stall 并列 |
| 11 | Q13 应表达为“自动未选中 / 手动已调查” | **采纳** | Q13 改写；要求同一间隔进入共同分析后事实与判定一致 |
| 12 | 64/8/20 KB 只能作实验预算 | **采纳** | 接口 §8 拆“计算证据 / 展示体积”，并规定截断必须降级结论 |

### 仍待确认（不阻塞 M2，但阻塞 M5）

| 项 | 现状 | 需要 |
|---|---|---|
| `late` 与 `stall_out_of_frame` 的分界阈值 | 没有依据 | 需要真实 Trace 上“回调晚 N 个周期”的分布再定 |
| 预算上限 | 单窗口估算 | 需要 4000 份规模的实测分布；不承诺 1 MB/固定 32/8/128 |
| `frame_start_late` 的“目标回调时刻”来源 | 依赖 `scheduleVsyncLocked` 与 vsync 序号 | M4 补窄解析前保持 unknown |

### 20.4 第四轮审查（M2 契约收敛）处置

审查结论：M2–M5 尚未闭合，核心是呈现准入过宽、机会轴无相位、身份/提交实例不足、request 无来源、输出边界过重。本轮逐条处置：

| # | 审查意见 | 结论 | 处置位置 |
|---|---|---|---|
| 1 | `ceil(gap/P)` 不能由 wait-return 定义物理机会；rate-only 不得判正常/丢帧 | **采纳** | §6.2/§6.3、interface §3.1、handoff §3/§9 |
| 2 | `(pid,surface_name)` 不是稳定层身份；保留观测实例，不虚构 surface_id | **采纳** | §5.2、§19 Q1、interface §3.2、handoff §3 |
| 3 | 不新增 ReleaseBuffer 解析；复用 BufferDependencyIndex 窄访问器 | **采纳** | §16.1 E1、§17.1 B、handoff §2 |
| 4 | presented_associated 需目标提交→实际显示事实唯一关联；FrameTimeline 按 token/层/输出/时间域，不按角色一刀切 | **采纳** | §6.1/§6.4、§7.3、interface §5.1/§5.2 |
| 5 | 需求可合并；旧 buffer 不能抵消新需求；不得按提交次数相减判丢帧 | **采纳** | §6.2/§6.5、interface §5.4、handoff §4 |
| 6 | 输出走既有 analysis-unit；内部模块，不预造七列 ABI/Python 枚举解码 | **采纳** | §8.1、interface §2、handoff §3 |
| 7 | M2 默认 off；on 在 M5 前拒绝；diagnose 只追加 | **采纳** | §9/§16.3、interface §6、handoff §5 |
| 8 | 预算/取消/缓存/恢复/身份约定；不承诺 1 MB | **采纳** | §11、interface §8、handoff §8 |

---

## 21. 增量替换切片（MVS：先解决当前错，再做准确度，最后做扩展）

**命名约定（消除与 §16 的编号冲突）**：

- **开发步骤（实现动作）= T1–T11**，见 §16.2；
- **交付切片（可独立发布的里程碑）= M1–M6**，见本章；
- 接口签名在 **T3/M2** 定稿（不再是“S3”）。

### 21.1 切片与依赖（修正版）

| 切片 | 内容 | 依赖 | 交付 | 风险 |
|---|---|---|---|---|
| **M1** | 间隔数值修正：**边界不动**，在装配点取 `first.end` 生成端点间隔；覆盖率验收 | 无（不依赖 T1–T2） | `present_fence_gap` 起点、`basis`、`margin_to_threshold` | 中（影响覆盖率与首因） |
| **M2** | 只读事实账本：fence 间隔、观测实例、提交实例、commit/FrameTimeline/coverage；默认 off，diagnose 只追加 | 无 | `presentation-ledger-facts/1` | 低 |
| **M3** | 呈现准入：`presented_associated/composed_only/acquired_only/not_delivered/unknown`；FrameTimeline 按 token/层/输出/时间域 | M2 | 呈现证据/outcome（不消费） | 中 |
| **M4** | 需求诊断：`demand_state`/`demand_basis`/合并需求/复用；只诊断 | M2+M3 | demand 证据 | 中 |
| **M5** | 责任 scope + 受控切换：帧外 scope、消费 verdict；`on` 才可用 | **M2+M3+M4** | 新结论 + 变更表 | 高（业务变更） |
| **M6** | 稳定观察后删除旧路径 | M5 稳定期 | 精简实现 | 中 |

三条关键修正：

1. **M5 依赖 M2+M3+M4**——不能只有“换代事实”就切换判定，否则会绕过呈现准入与需求到期；
2. **30 fps 不误判**依赖 M4 的活需求/合并需求，不是历史周期或 M3+M5；
3. “消除原因未明确”改为**“输出具体事实与缺口”**——允许明确的 `unknown`，不追求归零。

### 21.2 与三类问题的对应

| 问题 | 切片 |
|---|---|
| 当前能直接看到的错之一：间隔数值错 | **M1** |
| 当前能直接看到的错之二：明明有帧却报“未找到应用帧” | **M2 + M3 + M4 + M5** |
| 结论准确度：消费当呈现、帧外停顿不可见、30 fps 误判 | **M3 + M4 + M5** |
| 扩展（新平台适配） | 后续 M7；但 **FrameTimeline 复用并入 M3**，VRR / direct scanout 的 `unknown` 识别并入 M3 |

### 21.3 M1 的真实范围（保留 boundary，改装配点）

**关键修正：M1 不修改 `boundary.start_ns`。** `native/unit_content_paths.cpp:482` 定义的就是需要保留的完整 `fence_boundary`（`[first.start, last.end]`），改它等于破坏“边界=完整等待范围”的既有语义。

正确的改法是在**装配 gap 的位置**单独取首个 Fence 的**结束时间**：

| 位置 | 现状 | M1 处理 |
|---|---|---|
| `native/unit_content_paths.cpp:482` | `boundary = [first.start, last.end]` | **不动**（`fence_boundary` 保留完整等待范围） |
| `native/unit_scopes.cpp` 的 gap 装配点（行号随 M1 工作区移动；以 M1 实现为准） | 把 `boundary.start_ns / end_ns` 抄成 `gap_start_ns / gap_end_ns` | M1：`gap_start = first.end`（首个 Fence 的 wait 结束），`gap_end = last.end`；不修改 `boundary.start_ns` |
| `native/fence_chain.cpp:476` | `output[9]/[10]` 已是 wait 端点 | **不动**（反向路径本来就是端点差） |

这样同时满足两个约束：`present_fence_gap` 变成真实端点差，`fence_boundary` 仍是完整等待范围。

`present_fence_gap` 被贡献收据消费（`native/unit_investigation.cpp:1660`），改动会影响覆盖区间、解释率、贡献裁切与影响归属——**这次 diff 与 M1 发布绑定**（见 §21.4）。

M1 验收：

| 用例 | 验证 |
|---|---|
| 相邻边界（`first`/`last` 相邻） | 端点差正确，且 `fence_boundary` 不变 |
| 多周期窗口（间隔内含 >1 个周期） | 不得把整段当一次间隔 |
| `first == last`（首尾同一 Fence） | 无间隔 → 不产出 gap（`not_applicable`） |
| 缺失端点（wait 缺失/截断） | `unknown + missing`，不得造数 |
| 覆盖率 / 首因 diff | **逐条解释并验收**后才可发布 |

两条附加约束：

1. **`fence_boundary` 保持完整等待范围不变**；
2. 两个真实样本（36.355→33.284、57.55→33.28）只能作**回放验收**，不能承诺“改完必然得到该数值”。

**M1 不依赖 T1–T2**：抽取 `present_signals`、复用 `BufferDependencyIndex` 的释放事实属于后续账本工作，放在 M1 之前会扩大这个独立修正的范围；M2 也不新增 `ReleaseBuffer` 解析。

### 21.4 每个切片的验收与回滚

| 切片 | 基准 | 验收 | 回滚 |
|---|---|---|---|
| **M1** | 改动前版本 | 上表五类用例 + **覆盖率/首因 diff 逐条验收**；`fence_boundary` 不变 | **回退修正提交与对应构建**（无开关） |
| **M2** | **M1 验收候选** | `mode=off` 与 M1 候选逐字节一致；事实行状态/coverage 可解释；重复 5 次一致；无 verdict | 配置回滚（`mode=off`） |
| **M3** | M1 验收候选 | 只算 outcome；`presented_associated` 有唯一“提交→显示事实”；`composed_only`/unknown 保留；VRR/scanout unknown | 配置回滚 |
| **M4** | M1 验收候选 | `demand_state`/`demand_basis` 可复算；合并需求/复用有证据；无 pending 不误判 no_demand | 配置回滚 |
| **M5** | M1 验收候选 | 变更表逐条（调查对象/首因/影响）；每入口有事实与缺口；`on` 才可用 | 配置回滚 |
| **M6** | 稳定观察后 | 行为承接证明（§21.6） | **版本回退**（§21.5） |

**“允许进入 diff 表”不等于“默认接受全部变化”**：每一条差异都要有解释与结论（接受 / 修正 / 保留未完成），未解释的差异阻塞发布。

### 21.5 回滚承诺的边界（按阶段区分）

| 阶段 | 回滚方式 | 说明 |
|---|---|---|
| **M1** | **回退修正提交 + 重建** | M1 **没有配置开关**，不能写成“关开关” |
| **M2–M5** | 配置回滚：`presentation_ledger.mode=off` | 旧路径仍在，可关 |
| **M6 实际删除旧路径后** | **版本回退**：回退完整版本与对应原生库 | `mode=off` 不再可用 |

“零调用”只是**必要条件**：还必须证明旧路径覆盖的行为已由新路径承接；通过删除行为测试来达成零调用，不算通过。
M2–M5 的“旧字段不变”以 **M1 验收候选**为基线；M1 已批准的数值/派生变化是基线的一部分，不要求回到 M1 之前。M6 删除旧路径后才切换到版本回退。

### 21.6 删除前必须证明的行为承接

| 旧行为 | 新承接 | 证明方式 |
|---|---|---|
| forward 选帧（`match_fence_window`） | 账本层代次 + 机会判定 | 同一批 Trace 逐入口对比 |
| 固定回溯（`fixed_lookback`） | `demand_unknown` 显式未知 | 无 pending 用例 |
| `short_observation` | 六段完整性 | U12 夹具 |
| 反向链 24 列 | 账本 generation 行 | 原生行为测试改写后仍通过 |

### 21.7 工作量

| 切片 | 估时 |
|---|---|
| M1（含来源分支与覆盖率验收） | 1 d |
| M2 | 1.5 d |
| M3（含 FrameTimeline 复用与未知识别） | 1.5 d |
| M4 | 1 d |
| M5 | 2 d |
| M6 | 0.5–1 d |
| **合计** | **7.5–8 人日**（完整方案 11.5 人日） |
### 20.A 第二轮审查（切片与语义）处置（历史；已被 20.B/§20.4 修正）

> 本节“S==1/0 → not_applicable”“presented_ns <= T_k”等表述已被 §6.2 与 §20.4 取代；保留仅作审查追溯。

审查结论：增量切片方向可行，但 R21 不能通过、M1（原 S1）不能按“一处纯数值”验收。逐条处置如下。

| # | 审查意见 | 结论 | 处置位置 |
|---|---|---|---|
| 1 | S4 缺 S3 依赖，会绕过程现准入；30 fps 误判依赖需求节奏 | **采纳** | §21.1 改为 **M5 依赖 M2+M3+M4**；30 fps 归 M4；“消除原因未明确”改为“输出具体事实与缺口，允许明确未知” |
| 2 | S1 影响覆盖率，有两条来源，不能只验两个数字 | **采纳** | §21.3 拆两条来源（`fence_chain.cpp:476` 不动；边界路径**改装配点**——第三轮修正：`unit_content_paths.cpp:482` 本身也不动）；补五类边界用例与覆盖率/首因 diff；`fence_boundary` 不变；真实样本仅作回放验收；R23 |
| 3 | 逐机会有空集合与错误归属风险 | **历史（已被 §6.2/§20.4 取代）** | 机会只来自 observed tick；`estimated` 只作候选；M3/M4 绑定 `(T_k, required_state, submission_instance, evidence)` |
| 4 | S4 已改调查对象，不能等 S5 才进 D6 | **采纳（见 20.B/§20.4）** | D6 与 R6 拆阶段：**M1 只允许列出的变化**；M2–M4 以 M1 验收后版本为基准；M5 必须提交变更表 |
| 5 | S6 删除后开关回滚不成立；“零调用”只是必要 | **采纳（第四轮再修正）** | §21.5 按阶段：**M1 回退提交+重建**、M2–M5 配置回滚、M6 实际删除后版本回退；§21.6 行为承接证明表 |
| 6 | S7 不能整体推迟 FrameTimeline；VRR/scanout 需在切换前识别 | **采纳** | 接口 §1 明确 **M3 接入既有 FrameTimeline 事实**；M3 即识别 VRR / direct scanout 为 `unknown`；M7 只剩新平台适配 |
| 7 | 文档相互冲突（R8、N1、R6、S 编号） | **采纳** | R8 改为逐机会模型；N1 改为 §6.3 证据优先级；R6 按阶段拆分；编号统一：**开发步骤 T1–T11 / 交付切片 M1–M6**；接口签名改为 **T3/M2 定稿** |

**采纳的路径**：M1 单独修正（先补来源分支与覆盖率验收）→ M2 事实账本 → M3 呈现准入（含 FrameTimeline 复用）→ M4 需求到期诊断 → M5 责任 scope 与受控切换 → 稳定观察 → M6 删除。

M1 由“0.5 人日、一处 C++”改为 **1 人日**，范围含来源分支、五类边界用例、覆盖率/首因 diff；两处真实样本数值不再作为承诺，只作回放。
### 20.B 第三轮审查（M1 边界）处置（历史；M1 以实际验收为准）

> 本节关于 `S = floor(gap/P + 0.5)`/空集规则的表述已被 §6.2 与 §20.4 取代；保留仅作审查追溯。

审查结论：路径基本收敛；M1 的实施边界可用，但文档有四处冲突需要修正。逐条处置如下。

| # | 审查意见 | 结论 | 处置位置 |
|---|---|---|---|
| 1 | M1 不能修改 `boundary.start_ns`（`unit_content_paths.cpp:482` 就是要保留的完整边界） | **采纳** | §21.3 改为“边界不动、在装配点 `unit_scopes.cpp:1193-1196` 取 `first.end` 生成端点间隔”；反向路径 `fence_chain.cpp:476` 不动；R23 |
| 2 | “M1–M4 旧输出逐项不变”与 M1 修数值冲突 | **采纳** | R6 与 D6 改为：**M1 只允许列出的变化**；**M2–M4 以 M1 验收后的版本为基准**；M5 另审调查对象/首因/影响 |
| 3 | M1 没有配置回滚，不能归入“M1–M5 关开关” | **采纳** | §21.5 拆三段：**M1 回退提交+重建**、M2–M5 配置回滚、M6 实际删除后版本回退；§21.4 回滚列同步 |
| 4 | 覆盖率/首因变化清单应阻塞 M1 发布，不是只阻塞 M5 | **采纳** | R23 改为“发布前解释并验收每条 diff”；**已记录差异 ≠ 通过**；真实样本不足时保留“未完成验收项” |
| 5 | M1 不必先做 T1–T2 | **采纳（历史，已被 §20.4 取代）** | §21.3 明确“M1 不依赖 T1–T2”；`present_signals` 抽取属 M2；release 复用既有 `BufferDependencyIndex`，不新增解析 |
| 6 | `not_applicable` 未入接口枚举；`S==0` 的计算未定义 | **历史（已被 §6.2/§20.4 取代）** | M2 用 `opportunity_axis=observed/estimated/unresolved`；不再用 `S` 公式定义机会 |

**下一步（按审查建议）**：只推进 M1 的候选实现与验证——保留原始边界、分别处理两条来源、提交五类边界结果与覆盖率/首因 diff；验收完成后再发布。
