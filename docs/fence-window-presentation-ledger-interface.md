# Fence 窗口呈现账本：接口冻结（v3，M2 契约收敛）

现行边界核对见[设计首页的部署说明](fence-window-presentation-ledger-plan.md)。
本文件定义接口和设计约束；部署中有 M2 diagnose 接线不等于 M3/M4/M5 已实施，
本轮默认配置生成的服务报告也不作为 diagnose 模式验收。

配套：`docs/fence-window-presentation-ledger-plan.md`、`docs/fence-window-presentation-ledger-review-plan.md`。`tmp/fence-m2-design-handoff.md` 只是本地交接收据，**不是字段契约**；删除它不影响本文件的字段/类型/身份/截断约定。
状态：**M2 只读事实账本冻结；M3/M4/M5 仅冻结边界**。
v2→v3 主要修正：取消独立七列 C ABI；`PresentationLedger` 改为 C++ 内部窄模块并随既有 analysis-unit 结果返回；M2 只输出 observed/estimated/unresolved 事实；机会轴只由明确显示/RS/VSync 事实定义；wait-return 上界不定义物理 VSync 相位；层身份改为观测实例；不新增 `ReleaseBuffer` 解析；`presented_associated` 准入加严；M5 前 `on` 明确拒绝。

---

## 1. 版本与身份

| 项 | 值 |
|---|---|
| JSON schema | `presentation-ledger-facts/1` |
| 原生 ABI | **不新增独立 ABI**；`presentation_ledger` 作为既有 analysis-unit 结果的一部分返回 |
| 缓存键 | facts：`(source_identity, schema)`；结果：既有 engine/analysis identity + `presentation_ledger.mode` |
| 确定性 | 同输入同模式逐字节一致；顺序见 §7 |
| 兼容 | `off` 不改旧字段；`diagnose` 只追加诊断；M5 前 `on` 明确不可用 |
| 既有证据 | FrameTimeline 只作呈现证据，不作为 slot 轴；VRR / direct scanout 无分段/HWC 绑定时保持 `unknown` |

---

## 2. 组合边界（不新增独立 C ABI）

`PresentationLedger` 是 C++ 内部窄模块，不是新的外部内核：

- 借用 `facts::Store` 和既有索引，不拥有 Trace、不复制大列、不跨进程传指针；
- 输入是一个窗口事实视图：`store`、`source_id`、`platform`、`window[start,end)`、入口阈值/可用 rate、`ControlView`、`mode`；
- 输出一个可序列化的 `facts::Value`，挂在既有 analysis-unit 结果（建议字段 `presentation_ledger`）；Python 只投影，不重算、不解码枚举；
- 当前没有独立外部调用者，因此**不冻结七列 C ABI**。若未来出现真实外部消费者，再单独评审 ABI，不在本轮预造。

复用顺序（本文件 §2 为权威；`tmp/fence-m2-design-handoff.md` 仅本地参考）：

1. `ContentPathIndex` 的 wait/fence 区间、`cycle`、`link_wait`、`observe`；只加只读窄访问器；
2. `BufferDependencyIndex` 的 release/acquire 代次与 incarnation；**不新增 `ReleaseBuffer` 解析**；
3. `FramePresentationIndex` 的 FrameTimeline 端点；只作呈现证据；
4. `auto_present_fence_scopes` / 共享 `present_signals` 的显式信号、rate、idle/limited、虚拟显示过滤；
5. `WindowSubmissionIndex`、`LifecycleFactsSource`、`fact_family_coverage` 的既有事实。

禁止：复制 marker 分类、用 `flush` 冒充生产完成、用 `release` 当显示结束、把 wait-return 当物理 VSync 相位、在 Python 恢复枚举/判定。

---

## 3. M2 事实 JSON 契约

M2 只输出事实与 `observed/estimated/unresolved` 状态，不输出 verdict、`healthy`、`not_delivered`、`demand_state`。本节冻结字段语义；§3.3 冻结类型/可空性/截断收据，§7 冻结排序/身份。`tmp/fence-m2-design-handoff.md` 只是本地收据，删除它不丢契约。

```
presentation_ledger: {
  schema: "presentation-ledger-facts/1",
  mode: "off" | "diagnose",
  status: "observed" | "partial" | "unavailable",
  truncated: false,
  window: {source_id, start_ns, end_ns, platform, entry_kind:"fence_interval"},
  sources: [{kind, status, row_count, coverage:[start,end], reason}],
  fence_intervals: [{
    interval_id, from_serial, to_serial, from_end_ns, to_end_ns, gap_ns,
    boundary_status, timestamp_semantics,
    opportunity_axis: {
      status: "observed"|"estimated"|"unresolved",
      basis, period_ns, phase_anchor_ns, phase_status,
      clock_kind: "app_callback|render_service|display|unknown",
      role: "rendering_tick|presentation_tick|unknown",
      time_domain: "app_callback|render_service|display|unknown",
      delivery_eligible: false,
      opportunities: [{opportunity_ns, clock_kind, role, time_domain,
                       delivery_eligible, basis, status, evidence_ref}]
    },
    evidence_state
  }],
  layer_observations: [{
    instance_id, queue_id, node_id, surface_name, pid, tid, thread_incarnation,
    role_candidate, identity_status,
    events: [{kind, time_ns, source, evidence_ref, status}],
    submissions: [{submission_instance, queue_id, sequence, submit_ns,
                   submit_kind, submit_association, submission_status,
                   release_ns, release_ambiguous, generation_status,
                   submit_evidence_ref}]
  }],
  commits: [{
    batch_id, display, vsync_id, now_ns, commit_start_ns, commit_end_ns,
    commit_tid, commit_incarnation, declared_size, parsed_layer_count,
    names_count_matches_size, names_truncated, layer_identity_complete, names_complete,
    layers: [{surface_name, zorder, queue_id, node_id, identity_status}], status, reason
  }],
  display_signals: [{
    display, serial, time_ns, semantics, signal_status, refresh_hz,
    active_known, idle, intentional_limit, virtual_display, thread_incarnation,
    source, clock_kind, role, role_basis, time_domain, timestamp_semantics,
    delivery_eligible, layer_id, sequence_id, slot_index, event_name, evidence_ref,
    signal_basis
  }],
  frame_timeline: [{
    actual, surface_token, display_token, upid, pid, layer_name, start_ns, end_ns,
    present_type, prediction_type, jank_type, presentation_status, timestamp_semantics,
    clock_kind, time_domain, source, delivery_eligible, presentation_claim,
    layer_association_status, frame_timeline_ref
  }],
  presentation_evidence: [{
    submission_instance, batch_id, display, signal_serial, frame_timeline_ref,
    association_status: "unique|candidate|ambiguous|none",
    present_source, timestamp_semantics, signal_status, present_ns,
    evidence_refs: []
  }],
  requests: {status, rows: []},
  scan: {frame_timeline: {strategy, index_rows, rows_examined},
         commit: {strategy, index_rows, rows_examined},
         present_signals: {strategy, family_rows, rows_examined}},
  coverage: [{family: "binder|present_signals|frame_timeline|thread_lifecycle|acquire_marker|commit_marker|flush_marker",
              source_api: "fact_family_coverage|fact_capabilities_frame_timeline|local_index_observation|unavailable",
              marker_specific: false, status, row_count, coverage, reason}],
  missing: [],
  truncated_scopes: [{kind, source_id, id, scope, affected_rows, limit, reason}]
}
```

### 3.1 机会轴（M2 只登记，不判正常/丢帧）

- `observed`：只有采集明确声明了 display 时钟/角色映射的真实 tick 才可枚举；本段 present_signals 只有 Trace 事件时间，因此一律不作为 observed display 机会（`clock_kind=trace`、`time_domain=unknown`），也不按 `ceil(gap/P)` 造 tick。渲染/RS tick 和 wait-return 上界不进入机会；VRR/direct scanout 无足够信号保持 unknown。
- `estimated`：只有可信周期但相位未证实时，允许给候选计数（`ceil(gap/P)` 仅作计数估计），不得生成 `T_k` 截止，不得用于 `healthy`/`not_delivered`；M2 的 estimated `opportunities` 为空。
- `unresolved`：周期或相位不可信；不产出机会。
- wait-return 上界只定义间隔端点，不定义物理 VSync 相位；不得把名义重建 tick 计成观测机会。
- `clock_kind`/`role`/`time_domain` 必须保留原始事实域：`app_callback`、`render_service`、`display`。应用/RS VSync 是已观测的调度/渲染 tick，`role=rendering_tick`，不自动等于物理显示机会。
- 只有明确输出域/时钟关联（display 侧 present fact 或与目标输出建立唯一关联）才置 `delivery_eligible=true`；RS tick 可登记为 `observed` 事实，但 `delivery_eligible=false` 时不能作为该输出的呈现 deadline 准入。`observed` 标签本身不等于呈现 deadline。

### 3.2 层观测与提交实例

- 层按**来源中的实际 queue/node/surface/lifecycle 锚点**保留独立 `instance_id`；`(pid, surface_name)` 不是稳定身份，同名/重建/PID 复用不得合并；`surface_id` 无来源时不虚构。
- `queue_id` 为 uint64 十进制字符串，作为实例属性，不参与稳定层身份。`node_id` 只在内容索引给出实际 node 时输出，否则 null。
- `submission_instance` 由共享生命周期事实生成（source + pid/queue/sequence + 观测 acquire 源行 + release 代次状态），不能用“acquire 前最近 flush”单独定义。
- `submission_status` 为 `generation|submitted_only`。`generation` 表示有观测 acquire 的代次；`submitted_only` 表示只有 flush 观测、没有 acquire 的提交事实：保留 `submit_ns`、`submit_kind=flush`、`generation_status=unresolved`，`submission_instance` 用 `submission-candidate/<source>/<queue>/<sequence>/<flush row>` 的观测身份，绝不伪造 acquire 或把它并入某个代次。
- `submit_association` 为 `same_queue_sequence_before_acquire|unresolved`。只有同一 source 的同一 queue+sequence，且 flush 严格位于**来源内**已证明的区间（上一代实际 release，或该资源此前没有任何观测 acquire/release 的来源起点）与 acquire 之间，并满足该区间在来源内只有一条观测 flush 时才绑定（`submit_evidence_ref` 指向该行）；窗口边界不是代次边界，窗口内唯一不是来源内唯一。acquire 之后的 flush、多条候选、前一代仍未归还/归还歧义、或缺少可信下界时保持 `unresolved`，flush 仍以 `submitted_only` 事实保留。
- 层只是**候选观察组**：`(pid,queue)` 锚点不证明 PID/queue 生命周期，不声明已解决复用；M3/M4 不得把 `candidate`/`ambiguous` 当作稳定层或据其判 delivered/healthy。
- 未被任何代次消费的 release 以 layer 事件 `released` 保留（无 acquire 时没有 submission 行）；`released` 只是资源归还，`release_ns` 非空不表示显示结束，也不产生 `presentation_evidence`。
- `identity_status` 只来自生命周期锚点的 candidate/ambiguous/unresolved 投影：区间相交数量为 1 不是完整生命周期覆盖证明，不得升级为稳定层连续性或 `unique`。缺 `thread_lifecycles` 时保持 `unresolved`，`thread_incarnation` 保留 null。
- `produced` 仅在有实际生产 marker 时输出；`flush` 记 `submitted`，不冒充生产完成；`release` 记资源归还，不是显示结束。

### 3.2.1 呈现与覆盖事实（本段已接）

- **FrameTimeline**：`frame_timeline[]` 直接投影已导入的真实行（actual 与 expected 都保留），
  含 token/upid/pid/layer/时间/present_type/prediction/jank。`clock_kind=trace`、
  `time_domain=unknown`、`delivery_eligible=false`、`presentation_claim=false`；
  `presentation_status` 只是该 FT 行声明的类型，不是本账本的呈现结论。
  `frame_timeline_ref` 含 Source 与 `actual|expected` 表域及行 id；同一行跨窗口稳定，
  不同 Source 或不同表域不共用；同一 token+layer 出现多行时
  `layer_association_status=ambiguous`，不按最近时间或单个 token 强配。
- **commit 层**：从已采集的 `CommitLayers` 标记读取 batch/vsync/now/size/Names/zorder；
  `names_complete` 只在 Names 解析数与声明 size 一致、无 malformed/空名时为真。
  `layer_identity_complete` 恒为 false：名称列表不是稳定层身份，`names_count==size`、
  截断或缺失都不能证明某层未换代；重复同名层的 `identity_status=ambiguous`，唯一名称只是
  `candidate`。
- **覆盖**：binder/present_signals/thread_lifecycle 直接复用 `fact_family_coverage` 收据的
  status/complete/coverage/row_count/reason（真实 complete 收据不被降级）。FrameTimeline
  优先使用同名事实族收据；没有收据时，`fact_capabilities.frame_timeline` 只是“导入成功”
  证据：有行也只给 `partial`，`coverage=null`，reason
  `frame_timeline_import_succeeded_family_coverage_not_recorded`；导入失败或空表
  （capability 为 unavailable）给 `unavailable`。整族 `complete` 不代表 marker-specific
  完整，acquire/commit/flush 三个标记族保持 `partial`。
- **时间域与信号角色**：`present_signals.signal_ns` 是 Trace 事件时间；display_id/slot 或
  adapter 的任意 event_names 都不证明独立 display 时钟。账本保留
  `clock_kind=trace`、`time_domain=unknown`、`timestamp_semantics=trace_event_time`，
  `role=presentation_tick` 仅是 `role_basis=configured_present_signal` 的候选；没有声明的
  时钟/角色映射时不产生 `observed` opportunity。渲染/RS 回调、rate-only 和 wait-return
  上界都不生成机会（rate-only 为 `estimated` 且 opportunities 为空），VRR/direct scanout
  保持 unknown；`delivery_eligible` 恒 false，M3 之前不建立呈现截止。
- **成本与截断**：FrameTimeline 索引按 Source 惰性建立一次（start 排序 + max-end 树），
  构建 O(R log R)；窗口查询最坏 O(log R + 命中行·log R) 的树节点访问，窗前开始的长跨/
  窗口前开始的行不会漏；`scan.rows_examined` 只统计实际检查的叶子行，不含树节点、排序/
  建树工作。commit 同样按 Source 惰性建立 start 排序 + max-end 树；present_signals 按
  Source 一次排序（O(S log S)），窗口用 `lower_bound` 取时间片（O(log S + 窗内信号)）。输出 cap 不掩盖扫描：实际检查行数写入
  `scan.frame_timeline.rows_examined`、`scan.commit.rows_examined`、
  `scan.present_signals.rows_examined`（附 `index_rows`/`family_rows`/strategy）。
  截断写入 `truncated_scopes`（kind 可含 `frame_timeline|commit|coverage`）并降为 partial；
  `affected_rows` 只在有精确遗漏数时填写，否则 null 且记录 `limit`。
  未做优化前的全扫描成本已移除；`off` 不建立这些派生索引或缓存。

### 3.3 字段类型与可空性（持久契约）

| 字段 | 类型 | 可空/约定 |
|---|---|---|
| `source_id` | string | 必填；所有 id 的组成部分 |
| `display` | string | 可空；缺失时不能参与跨 display 唯一性 |
| `serial`/`*_ns` | int64 | 时间用 ns；未知用 `null`，不用 `-1` 冒充；序号可空 |
| `interval_id`/`instance_id`/`submission_instance`/`event_id` | string | 必填；含 source/domain/实际锚点/incarnation；不得是裸 ordinal |
| `clock_kind`/`role`/`time_domain` | enum | 必填；未知用 `unknown` |
| `delivery_eligible` | bool | 必填；默认 false |
| `period_ns`/`phase_anchor_ns`/`present_ns` | int64 | 可空；未知 null |
| `status`/`evidence_state`/`identity_status`/`association_status` | enum | 必填；未知不得填 observed/unique |
| `submission_status` | enum | 必填 `generation|submitted_only`；无 acquire 的 flush 只能 `submitted_only` |
| `submit_association` | enum | 必填 `same_queue_sequence_before_acquire|unresolved`；证据不足必须 `unresolved` |
| `submit_evidence_ref` | string | 可空；关联成立时必须指向实际绑定的 flush 源行，`unresolved` 时为 null |
| `frame_timeline_ref` | string | 必填；含 Source、`actual|expected` 表域与行 id；跨窗口稳定，不同 Source/表域不共用 |
| `layer_association_status` | enum | 必填 `candidate|ambiguous|unresolved`；token/layer 多行必须 ambiguous |
| `display_signals.clock_kind`/`role`/`time_domain` | enum | 必填；仅 Trace 时间时 `trace`/`presentation_tick`+`role_basis=configured_present_signal`/`unknown`，不得填 display |
| `scan.*.rows_examined` | int | 实际检查的行数；输出 cap 不得掩盖扫描成本，保留 `index_rows`/`family_rows` 对照 |
| `coverage.source_api` | enum | `fact_family_coverage`/`fact_capabilities_frame_timeline`/`local_index_observation`/`unavailable` |
| `coverage.marker_specific` | bool | 必填；false 时不得标 complete |
| `commits.names_count_matches_size`/`names_truncated`/`layer_identity_complete`/`names_complete` | bool | 必填；`names_complete` 只表示列表完整（数量一致、无 malformed/空名），不是稳定层身份；仅名称时 `layer_identity_complete` 恒 false |
| `truncated_scopes[]` | array | 见 §3.4；空数组不是 null |

缺失/未知统一用 `null`/`unknown`/`unresolved`；不得用 0、空字符串或 `-1` 代替未知身份。数组为空输出 `[]`，不输出 null。

### 3.4 截断收据

`truncated` 为 bool；`truncated_scopes[]` 每项：

```
{kind: "layer|interval|submission|event|coverage",
 source_id, id, scope, affected_rows, limit, reason: "row_cap|byte_cap|output_cap|budget|unknown"}
```

- `affected_rows` 可空：只有 API 给出精确未输出数时才填该数；只知道 cap/截断标志时用 null，不得把 cap 伪装成遗漏数量；
- `limit` 是本次调用使用的行上限（如 interval 32、生命周期/flush 128）；
- 截断 scope 内的行必须标 `unresolved`/`truncated`，不得输出确定正常；
- `coverage` 被截断时显式标 `partial/unavailable`，不得伪造 complete；
- 收据按 `(source_id, kind, id)` 确定性排序；M3/M4 受影响结论必须 unknown，不得 healthy。

---

## 4. 枚举与状态

### 4.1 M2 事实状态

`observed`：事实直接可见；`estimated`：由可信周期推得的候选计数/候选轴，不得当物理机会；`unresolved`：证据不足。

### 4.2 `opportunity_axis.status`

`observed`、`estimated`、`unresolved`。只有 `observed` 且 `delivery_eligible=true` 可用于 M3/M4 的交付机会判定；`estimated`/仅 rendering tick 只用于诊断展示。

`clock_kind`：`app_callback`、`render_service`、`display`、`unknown`。
`role`：`rendering_tick`、`presentation_tick`、`unknown`。
`time_domain`：`app_callback`、`render_service`、`display`、`unknown`。
`delivery_eligible`：仅当 tick 与目标输出/显示事实有唯一关联时为 true；RS/应用 VSync 默认 false，只登记原始 tick。

### 4.3 `period_source`

`display_clock`、`configured_refresh_hz`、`explicit_signal_refresh_hz`、`short_interval_subset`、`unknown`。与现有 `auto_present_fence_scopes` 的“短间隔子集”选择法对齐；代码中的旧名 `observed_short_present_intervals` 只作别名，不形成第二套规则。

### 4.4 `delivery_outcome`（M3 起）

`presented_associated`、`composed_only`、`acquired_only`、`not_delivered`、`unknown`。

- `presented_associated`：目标内容/提交实例 → 实际显示事实的唯一关联；
- `composed_only`：有 acquire/commit 合批关联，但没有实际显示事实；
- `acquired_only`：有消费，无合批或显示事实；
- `not_delivered`：需求已证且无提交；不得由提交次数相减推出；
- `unknown`：证据不足/歧义。

### 4.5 `demand_state`（M4 起）

`demand_proven`、`no_demand_proven`、`demand_unknown`；必须伴随 `demand_basis`：

`pending_request`、`inflight_frame`、`producer_arrival`、`idle_signal`、`content_period_hint`、`none`、`unknown`。
`idle_signal` 只是政策事实，必须带目标层/有效期/完整性；它只能辅助 `no_demand`，不能单独证明有/无需求。`producer_arrival` 只证明供应，具体服务哪个机会仍需目标/截止绑定。

### 4.6 `delay_stage`

`none`、`app_in_frame`、`app_out_frame`、`submit_ipc`、`host_receive`、`consumer`、`compose`、`present`、`unknown`。

### 4.7 阶段状态（六段共用）

`observed`、`proven_absent`、`unknown`、`not_applicable`。

### 4.8 阶段名（固定顺序）

`queue_buffer` → `submit_ipc` → `host_flush` → `acquire` → `composed` → `presented`。

### 4.9 `present_source` / `timestamp_semantics`

`present_source`：`frame_timeline_display`、`explicit_fence_signal`（仅显示侧）、`commit_batch`、`wait_return_upper_bound`、`none`。
`timestamp_semantics`：`frame_timeline_display_actual`、`trace_event_time`、`wait_return_upper_bound`、`commit_now`、`unknown`；`display_signals.semantics` 取 `configured_present_signal`/`wait_return_upper_bound`。没有声明的 display 时钟映射时，Trace 事件时间不能被标成 display 时钟。
`signal_status`：`signaled`、`timeout`、`unknown`。

### 4.10 `identity_status`

`unique`、`candidate`、`ambiguous`、`unresolved`。`(pid, surface_name)` 不足以单独证明唯一身份。

### 4.11 `missing` id

沿用 `missing:binder_transactions`、`missing:commit_layers`、`missing:commit_layer_identity`、`missing:presentation_association`、`missing:buffer_queue`、`missing:choreographer`、`missing:input_events`、`missing:draw_frames`、`missing:content_period`、`missing:target_rate`、`missing:frame_timeline`、`missing:hwc_layer_binding`、`missing:trace_boundary`；新增 `missing:display_opportunity`、`missing:unique_association`、`missing:submission_identity`、`missing:event_coverage`、`missing:request_evidence`。

### 4.12 `verdict`（M5）

`healthy`、`presentation_unconfirmed`、`delivery_break`、`stall_out_of_frame`、`long_frame`、`frame_start_late`、`late`、`pipeline_late`、`unknown`、`not_applicable`。`composed_only`/`acquired_only`/`demand_unknown`/`estimated` 不得投影为 `healthy`；`unknown` 必须带 `missing[]`。

### 4.13 `delivery_breaks.verdict`（M3/M5）

`frame_not_submitted`、`ipc_submission_missing`、`host_receive_missing`、`consumer_not_acquired`、`not_composited`、`not_presented`。只有阶段 `proven_absent` 才能作为 `first_break`；其余 unknown。

---

## 5. 证据与准入

### 5.1 `presented_associated` 的准入（M3）

同时满足：

0. 机会必须是 `opportunity_axis=observed` 且 `delivery_eligible=true`；RS/应用 rendering tick 不能直接作为呈现 deadline；
1. 目标内容/提交实例唯一：`instance_id + queue_id + sequence + submit_ns` 与 release/reacquire 代次无歧义；
2. 到实际显示事实唯一：FrameTimeline display actual（token/层/输出/时间域匹配），或**显示侧** explicit fence signal（`signal_status=signaled`，时间语义非 wait-return 上界；合成完成/GPU 完成不算显示侧）；
3. 同一时间域，无冲突；冲突并列 + `conflict`，不投票。

只有 acquire + commit + wait-return → `composed_only` 或 `acquired_only`，**不得** `presented_associated`。缺少唯一关联 → `unknown + missing:presentation_association`。

### 5.2 FrameTimeline 准入

按 token/层/输出/时间域匹配，不按 `app_window` 角色一刀切：有确证 surface/display token、layer_name、输出和同源时钟的 Surface（含 SurfaceView）可用；只有 app frame token 不能证明视频层。空 FrameTimeline ≠ dropped；只能 `unknown + missing:frame_timeline`。

### 5.3 `proven_absent` 的准入

1. source family coverage=`complete`（仅限 API 实际提供收据的 binder/present_signals/thread_lifecycle；frame_timeline 只有导入能力时是 `partial`，不得当 complete）；`functions=complete` 不能证明 flush/acquire/commit 的 marker 家族完整；
2. 该 marker 的 `coverage.marker_specific=true` 且 coverage=`complete`（acquire_marker/commit_marker/flush_marker）。既有 API 不提供 marker-specific 覆盖时必须标 `unavailable`/`partial`，不得用 `local_index_observation` 伪造 complete；
3. 线程与时间窗在 Trace 覆盖内，非边界截断；
4. 路径不经过其它线程/进程分支；
5. `CommitLayers` 的 `names_count_matches_size=true` **仅是必要条件**；`names_complete` 在本段只表示列表完整，`layer_identity_complete` 恒 false，因此当前不能据名称列表准入 `proven_absent`，需未来层身份收敛；
6. 无 timeout/错误信号被当成“未发生”。

任一不满足 → `unknown`，进 `missing[]`；不得把“没采到”写成 `proven_absent`。

### 5.4 `demand_state` 判定（M4）

- `demand_proven`：该层有当前活证据（pending request、在飞/已提交未呈现帧、上一呈现后新到 producer 提交）。`idle`/`limited` 只是显示/政策事实，即使未 idle、未限帧或 flag 未知，也不构成“需要新内容”的正证据。
- `no_demand_proven`：该层无当前需求且 producer/Choreographer 证据覆盖完整；`idle`/`limited` 只有在目标层、有效期和完整性都明确时才可辅助 `no_demand`，不能单独证明有/无需求；历史内容周期不能单独证明。
- `demand_unknown`：其余。
- 新提交只证明有供应；具体需要哪个 observed 机会仍由 M4 的 `required_state`、目标机会集合和截止绑定决定，不能由“有新提交”直接推出所有机会已满足。
- 需求可合并；一提交可服务合并需求，但必须记录 `required_state`、目标机会集合、`since_ns` 和证据；目标机会必须是 `observed` 且 `delivery_eligible=true`，不能拿 rendering tick 当截止。旧 buffer 不能抵消新需求，无新需求时允许复用；不得按提交次数相减判丢帧。

---

## 6. 开关与配置

```json
"presentation_ledger": { "mode": "off" }   // off | diagnose | on
```

| 规则 | 说明 |
|---|---|
| 默认 | M2 默认 `off`；`diagnose` 只追加诊断；M5 前 `on` 明确拒绝 |
| `off` 等价 | 与 M1 验收候选逐字节一致（不以当前未提交工作区为基线） |
| `diagnose` | 旧 `frame_decision`/findings/统计不变；只追加 `presentation_ledger` 事实，不产出 verdict |
| `on` | 只有 M2+M3+M4 完成并进入 M5 后才可用；否则报“尚不支持”，不得静默降级为 `diagnose` |
| 参与身份 | 写入 `deterministic_configuration`，进结果缓存键；不改变 facts 内容 |
| 非法值 | 直接报错，不静默回退 |

回滚边界：旧路径保留期间（M2–M5）用 `mode=off` 配置回滚；M6 实际删除旧路径后才版本回退。M2–M5 的旧字段对照以 M1 验收候选为基线，不要求回到 M1 之前。

---

## 7. 确定性规则

1. `fence_intervals`：按 `(source_id, display, to_anchor)` 升序；`anchor = (display, serial, actual evidence id/source row)`；`interval_id = stable_id("interval", source_id, display, from_anchor, to_anchor, incarnation)`；不得使用裸 `"10->11"` 或跨 source/display/incarnation 的 ordinal。
2. `layer_observations`：`instance_id` 必须含 `source_id` + 实际 queue/node/surface/lifecycle 锚点 + incarnation；`submission_instance` 必须含 `source_id` + `instance_id` + queue/sequence/submit_start + release 代次；同一时间/seq 的重复行用实际证据 id（source line/row id）确定性区分，不能按到达顺序猜。
3. `commits`：`(source_id, display, now_ns, batch_id)` 升序；`display_signals`：`(source_id, display, time_ns, serial)` 升序。
4. `frame_timeline`：`(source_id, start_ns, actual, surface_token, layer_name)` 升序。
5. `event_id` 必须含 `source_id`、实际域（app_callback/render_service/display）、scope/layer/instance 锚点、start/end、incarnation；窗口只引用 source 稳定 id，不重建/不比较窗口序号。
6. `coverage`/`missing` 按枚举顺序；`truncated_scopes` 按 kind/id 升序。
7. 数值：int64 ns；不输出浮点（`refresh_hz` 除外）；枚举字符串由 C++/schema 提供，Python 不手写整数映射。
8. 跨窗口身份：`instance_id`/`submission_instance` 由 source 锚点与确定性 identity 生成，不掺窗口行号/序号；同一 source 同一事实在不同窗口复用同一 id。
9. 生命周期缺失或冲突时只能 `candidate`/`unresolved`，不得按“连续实例”猜测；重复同时间同 seq 若无法用证据 id 唯一区分，保持 ambiguous。

---

## 8. 预算、取消、缓存与恢复

| 项 | 约定 |
|---|---|
| 预算 | 不承诺 1 MB 或固定 32/8/128 为正确性上限；上限待 4000 份实测。M2 只做有界截断 |
| 截断 | 写入 `truncated_scopes`；受影响 layer/interval/submission 状态 `unresolved`；M3/M4 受影响结论必须 `unknown`，不得 `healthy` |
| 取消 | 沿用 `ControlView`，在索引构建、窗口循环、行输出检查；取消不写部分结果 |
| 缓存 | facts 按 `(source_identity, schema)` 复用；跨窗口共享只读索引；结果缓存沿用既有 engine/analysis identity + `mode` |
| 恢复 | ledger 是派生只读事实，不持久化为权威资产；恢复时重新借用 Store 生成，不运输指针 |
| 确定性 | 同输入同模式逐字节一致；重复 5 次一致 |

---

## 9. 与既有字段和既有能力的关系

| 既有 | 关系 |
|---|---|
| `frame_decision.kind` | 保留为描述；不参与判定 |
| `presentation_verdict` | M5 后才作为入口结论；M2 不输出 |
| `presentation_validation`（FrameTimeline） | 只作呈现证据；按 token/层/输出/时间域匹配，不投票 |
| `analysis_frame_range` | 后续由“被调查帧”派生，M2 不改 |
| `present_fence_gap` | M1 候选已修起点（以 M1 验收为准）；M2 只读其端点 |
| `auto_present_fence_scopes` | 共用信号/周期逻辑（抽 `present_signals`），入口门槛各自保留 |
| `buffer_release_facts` / `BufferDependencyIndex` | 复用 release/acquire 代次；不新增 ReleaseBuffer 解析 |

---

## 10. 检视时只看这六条

1. M2 是否只输出 observed/estimated/unresolved 事实，未提前判正常/丢帧；
2. `presented_associated` 是否有“目标提交 → 实际显示事实”的唯一关联，而不是 acquire+commit+wait；
3. `proven_absent` 是否有完整 coverage 与 Names 完整性，未知是否保留；
4. 机会轴是否只由可信显示/RS/VSync 事实定义，rate-only 只作 estimated，wait-return 不定义相位；
5. `mode=off` 是否与 M1 候选一致，`diagnose` 是否只追加，`on` 是否在 M5 前拒绝；
6. 身份/提交实例/预算/缓存/取消是否足以让 Python 只投影、不复算。
