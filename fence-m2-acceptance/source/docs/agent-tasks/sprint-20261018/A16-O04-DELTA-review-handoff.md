# A16 — G02-O04-DELTA-REVIEW 外部 O04 新增差异独立审查

## 裁决与边界

**`accepted_delta_after_two_precise_revise_hunks`。** 只审两个固定实现之间的增量，不重做已通过的
R1/R2 独审（未复跑 810 置换），不改变 A01 所选实现，不接管 O04/O05/O06 或共同预算。本增量审查不阻断
当前已审 `3395…` 子集；合入取舍、公共接线、构建与真实原生验收归领航/A01。

作者（A06 内部 rev3 与外部封存）与本审查分离。未改任何作者实现/已审源码/产品源码/公共头/预算/契约/
台账/冻结基线；未编译、未链接、未加载 DLL、未执行原生或 pytest、未调用模型、未部署、未开报告。

## 固定输入（开始时重算，全部匹配）

- `outputs/sprint-20261018-a06/o04/rev3/override-manifest.json` = `2cc7690342a2f63d7fdae9de49557d9c5225e0d14f1d732bf748cac01de5535f`
- A 规则源码 `o04/rev3/staged/native/unit_cross_frame_opportunities.cpp` = `3395bbc20235f7d4b72b0fa43f2829246e7b27e08d36d574cc6d5b01963db9f3`
- `outputs/sprint-20261018-a16/o04-rev3-review/delivery.json` = `e911e1e72f16aa04ca8b7f3952e28ad7024c5d675064ef7ae5914dada4ca0a87`
- `outputs/sprint-20261018-a06/o04-external-final/delivery.json` = `4ffbecad64f6ad467c510c977266802a2557d2629614f07984611a78f9a61f6a`
- B 规则源码 `o04-external-final/snapshot/native/unit_cross_frame_opportunities.cpp` = `e7df9eb3476fe9aa1b801d84866ca35f8f4cff42697c4fb5d078a03587217c9a`
- 共同 rev2 前像 = `471d81635c6b6ba4af1d15dd930d0966766cd918f7909d6efbbed0966b43c243`

`o04/staged` 已漂移，不当固定版本，未回写。RG8 限定取自作者 `rg8-fact-gaps.md` 与 RP31（P01/P02
accepted、P03 revise、P06 needs_evidence）。

## 实际增量与裁决

`accepted-delta.patch`：13 hunk、+85/−63（净 +22 行），只落在 `semantics_ref`、`Discovery::emit`、
`stale_operation`、`predecessor_backlog` 尾部、`discover_bound_cross_frame_opportunities`、
`discover_cross_frame_opportunities`、`reduce_cross_frame_opportunities`；无函数增删、无新增 include。
本目录用自写严格应用器把 patch 重放到 A，结果逐字节等于 B。

accepted_delta 9 项：stale 语义把调用者代次/取消/消费者声明与“已验证”字段分开（D01）；检测器
revision `o04/1→o04/2` 单值且归并只认同版本（D02）；stale 分组按生命周期/新旧代次/两操作身份拆开
（D03）；5 条未证明原因使 `cross_operation_stale_work` 只到 `needs_evidence`、`impact` 更名（D04）；
注释（D05）；repeat/stale 分支与已审 rev3 同谓词（D06）；adapter 两趟合一（D08）；ready 守卫
`task_ready_transition_not_observed`（D09）；合成 parent 的 `execution_start_ns` 取已核验原生前驱起点（D10）。

revise 2 项（`revise-hunks.patch`，结果 `5ad926eb334b19a267855db5a8c4bbdc8b5afeee756fbdfbbddbb38527a8dd42`）：

1. **D07（中）** 统一 conflict 谓词把 `object_lifetime/target/input_generation` 比较扩到 predecessor 行，
   即扩到合成 parent。合成 parent 的这些字段借自后继行：两个共享同一物理前驱、target/对象生命周期不同的
   合法队列行会被判矛盾，父任务从 `tasks` 消失，`predecessor_backlog` 找不到前驱，**一个候选都不出**且
   `complete=false`。修复：按模式拆回，predecessor 只在双方都有真实 incoming edge 时比较边相关字段。
2. **D11（低）** 删除 `parent.required_work = Truth::unknown` 使合成 parent 继承后继行的“必要工作/必要收尾”
   声明。修复：补回该行。

两个 hunk 未编译、未链接、未执行；只动规则源码内两块，头文件/预算/schema/revision/根因/统计/人口均未变。

## 字段、单位、消费与边界（本次增量相关）

- 输入 `optimization-evidence/1` 的 `context.cross_frame_observations.schema = cross-frame-work-attestations/1`；
  三类数组 `repeated_inputs` / `queue_dependencies` / `stale_requests`，比例仍为每源每类 64 行、全 unit 128 行准入、
  128 紧凑绑定、候选 128、每候选 64 work refs、8MiB/256KiB 内部额度（增量逐字未改）。
- 输出 `cross-frame-opportunities/1`；检测器 revision 变 `o04/2`。候选新增
  `request_generation_attestation`、`current_request_generation_attestation`、`cancellation_attested_ns`、
  `cancellation_complete_attestation`、`consumer_present_attestation`；`request_generation`、
  `current_request_generation`、`cancelled_ns`、`cancellation_complete` 恒 null，`consumer_present` 仅
  attestation 为 `yes` 时为 true。时间单位仍 ns、半开区间。
- stale 候选恒带 5 条 missing：`request_target_lifecycle_emitter_unverified`、
  `content_generation_emitter_unverified`、`cancellation_effective_safe_point_unverified`、
  `consumer_set_completeness_unverified`、`necessary_cleanup_proof_unverified`；无 `replacement_ref`，
  `saving_ns`/`responsible_delay_ns` 恒 null。`impact_basis.kind` 由 `observed_stale_generation_work_union`
  改为 `observed_cross_operation_work_union`（不再声称“过期代次工作”）。
- 生产/消费：`native/analysis_unit.cpp::execute_unit` → `discover_cross_frame_opportunities` →
  analysis 与 `receipt.payload`；`native/unit_population.cpp::reduce_receipts` 只消费真实已核验
  `resolved_value`。公共 hook/预算头/注册/契约仍归 A00/A01。
- 异常/边界：取消与 `std::bad_alloc` 继续传播（`poll(control)` 数与抛出点逐字未变）；无效调用/类型/身份
  保持明确 missing/partial；`bind_call` 的原始 Function 闭合/非 async/精确区间/来源与 side 身份核对未变。
- 身份/顺序/去重：三检测器集合与顺序未变；stable 排序键与去重（同检测器重复主键拒绝）未变；
  跨操作仍要求三条 call 同一用例执行身份与两个不同原生操作。

## 实际检查（全部纯 IO/源码边界）

`runtime/venv/Scripts/python.exe -X utf8 outputs/external-cooperation/G02-O04-DELTA-REVIEW/check_delta.py`
→ exit 0，25 项全通过（`checks.json`）。覆盖：6 个固定输入与 rev2 前像 SHA、LF 往返、A→B 增量重放
等于 B（13 hunk）、改动符号白名单、冻结字面量（schema/检测器名/`caller_attested_native_call_bound`/
全部预算常量）逐字相等、`o04/1`=0 与 `o04/2`=6、增量未触及预算/根因/统计/人口、RG8 投影约束、
ready 守卫存在、增量行内无框架代次标识与状态晋升、revise 两 hunk 可构造且结构平衡、四个测试模块的 AST
用例数（31 / 44 / 31 / 8）、原始测试字节仍在、外部交付 169 项制品 SHA+大小全匹配、交付内无
DLL/EXE/PYD/SO、对象编译来源（依赖表把 `e7df9eb3…` 绑到对象 `57f4170d…`，`-O3 -Wall -Wextra -Werror`）、
链接仍失败（`exit_code=1`，日志含 undefined symbol）、8 个共享文件与当前 owner 的行差。
另对本目录两个脚本做了 `py_compile` 语法检查（不是原生通过）。

**移动中的 owner 文件按观测记录，不做硬固定**：A01 rev2 `unit_population.cpp` 在审查期间已由
`939271b5…` 变为 `55753230…`，故只记录不判失败；`o04/staged` 同样只作观测。

## passed / failed / skipped / prepared_not_run

- **passed**：上述 25 项静态检查；两个自写脚本语法检查。
- **failed**：无（本审查范围内）。**保留外部作者的失败证据**：整库链接失败（undefined 5 参数
  `reduce_work_evidence`，`logs/link-failed-*.log`，`exit_code=1`）、作者自述最终统一构建在
  `unit_population.cpp` 处停止（日志中也无该文件编译完成记录）、`whole_library_build_passed=false`、
  native execute/reduce=0、typed probe 未执行。
- **skipped**：不做 810 置换复跑、不重做 R1/R2 独审、不跑 44 项准备用例、不跑旧 5 项独立 IO。
- **prepared_not_run**：`prepared_raw_execute_save_reduce_cost_counterexample.py`（7 例：两 revise 反例 +
  ready 守卫 + stale 不晋升 + 区间不重复计量 + 只认一个 revision 的归并；缺候选即 skip，旧 DLL 拒绝）；
  以及 fresh build、链接、DLL 加载、raw→execute/save/readback/reduce/recovery、局部成本与内存、独立
  原生验收与真实业务效果。

## 需要证据/交还项

1. `needs_evidence` N01–N06（见 `delta-review.json`）：新候选原生链路；业务变更登记（stale 由
   `supported_pattern`→`needs_evidence` 翻转了一条冻结原始期望，rev3 的“原测试期望零变更”不再适用外部快照）；
   attestation 命名只做了 4 个字段；冻结原始测试模块被原地改写（建议拆出 revision 模块，只保留唯一意图变更）；
   快照共享文件不是 A01 当前工作超集（`unit_population.cpp` 少 184 行等，须由 A01 在自己文件上重接）；
   adapter 512KiB/32KiB 预留在真实宿主 token 上是否重复计量。
2. A00/A01：若采用本增量，请只取规则源码 + 本目录两个 revise hunk；不要把快照的
   `unit_population.cpp`/`analysis_unit.cpp`/`build_native.py`/`pyproject.toml` 覆盖到 owner 在途文件；
   `unit_work_evidence.cpp` 与 `unit_work_evidence_budget.h` 与当前 typed host 实质一致（前者仅 include
   顺序差 1 行，后者逐字节相同），无新预算系统、无 JSON 授额。
3. A16 独立复验与统一原生验收仍由领航安排；本审查不自派新实现、不改 root 台账。

## 产物

独占目录 `outputs/external-cooperation/G02-O04-DELTA-REVIEW/`，以 `delivery.json` 的物理哈希清单与
`writer-status.json` 为准：`review.md`、`delta-review.json`、`checks.json`、`check_delta.py`、
`accepted-delta.patch`、`revise-hunks.patch`、`revised/unit_cross_frame_opportunities.cpp`、
`prepared_raw_execute_save_reduce_cost_counterexample.py`。本文件为唯一 A16 O04-DELTA 交接。

写完本交接与 `delivery.json` 后由本人写 `writer-status.json` 即停写，不开展下一任务。
