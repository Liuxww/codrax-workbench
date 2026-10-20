# A01-N01-ALIGNMENT-REDUCE-R2 交接（原作者返修 → A01 唯一正式写入）

2026-10-18。任务书 `docs/agent-tasks/implementation-v2/deepseek-dispatch/N01-ALIGNMENT-REDUCE-R2.md`。
这是候选 3 已确认缺陷的**原作者返修**，只修 R1 独审的 9 项失败与 A00 的最小边界，不另开同模块开发者。

- 作者只写 `outputs/external-cooperation/N01-ALIGNMENT-REDUCE/rev2/` 和本文。
- **R1 sealed 全只读**：`outputs/external-cooperation/N01-ALIGNMENT-REDUCE/` 下 R1 的 `delivery.json`、
  `writer-status.json`、`work/`、`patches/`、`staged/`、`work/patch-check/` 均未修改
  （R1 delivery SHA 仍为 `8cf14ac0…db5`）。本文**不重写** R1 记录，只在其后追加 R2 更正。
- 正式 `native/unit_population.cpp` 仍为前像
  `e6ca08ac9a1056a7aa7cbd784fa20f41f65edf504775f691313f2cf2014685f3`（未改，唯一写入者为 A01）。
- 未构建产品库、未加载默认/旧 DLL、未改服务/ACL/台账/冻结基线、未提交。

## 1. 绑定输入与实际核对

| 输入 | 角色 | 实际 SHA256 | 结果 |
| --- | --- | --- | --- |
| `.../deepseek-dispatch/N01-ALIGNMENT-REDUCE-R2.md` | 本任务书（ledger 尚未钉 SHA） | `658aaf8a14a376e7d80d744de6548eebec0433e6ff45d968ae5754d9e7bb7a77` | 已读并记录 |
| `outputs/external-cooperation/N01-ALIGNMENT-REDUCE/delivery.json` | 作者 R1 交付 | `8cf14ac09fbda3292cdd93dde86dd5f36d11ce95a12fae125b0daeb60f466db5` | 核符 |
| `outputs/external-cooperation/G02-N01-ALIGNMENT-REDUCE-REVIEW/delivery.json` | 独审交付 | `fb562062cf8f269dbfe5cc7d942c20ce4b4164965f6e22d349f0225a8cc8dc06` | 核符 |
| `docs/.../A16-N01-ALIGNMENT-REDUCE-review-handoff.md` | 独审交接 | `2e25a13d7f91a0ce2e0200b00f556545df9a8891c2e7864bb8d55d7632f70b4d` | 核符 |
| `native/unit_population.cpp` | 正式归并者前像 | `e6ca08ac…014685f3`（390670 B） | 核符，未改 |
| `native/unit_operations.cpp` | 对齐诊断生产者（只读） | `8e6f07c7…f2479870` | 核符，未改 |
| `outputs/…/delivery-attempt3.json` | 正式 source manifest（55 目标） | `6612914c…cf6315` | 核符，未改 |
| `outputs/…/verification-rev2/r/final-delivery.json` | 候选 3 验收交付 | `b50fc0eb…3b1` | 核符，未改 |
| `outputs/…/G02-…-REVIEW/fixtures.json` | 独审 20 场景（只读） | `c6088fc8…55d7` | 复制为 `rev2/inputs/fixtures.json`，逐字节相同 |
| R1 后像（召回用，只读） | 上一交付 | `f1d40bbb…f1271c` | 复制为 `rev2/inputs/unit_population.r1.cpp` |

真实反例仍按路径读取（`failed_cycle` 3 份 unit 收据 + 同 run `analysis.json`），未从聊天重建。

## 2. 独审 9 项失败：本会话独立复现

在 `rev2/build/loops-r1.exe`（R1 后像的生产片段 + 真实 `Value`/`parse_json` 代码）上跑独审 20 场景，
按独审同一组判据（去掉 A00 已否决的 `alignment_merge` 断言后改写为等价的“字段必须为 null”判据）：

```
r1: 10 passed / 9 failed
  FAILED side_identity_disagreement_not_relabelled
  FAILED within_unit_conflict_not_first_row
  FAILED within_unit_conflict_order_invariant
  FAILED within_unit_duplicate_legacy_counters
  FAILED partial_row_order_not_complete
  FAILED typed_conflict_not_ignored
  FAILED negative_catalog_not_complete
  FAILED clock_scalar_type_not_container
  FAILED offgraph_diagnostic_not_authoritative
```

与独审 `independent-checks.json` 的 9 个失败用例名**完全一致**（本会话另加 5 项 R2 专项判据：
无额外公共字段、64KB scalar 不保留、reason 状态有界、无 unit 身份表、未绑定 source 保旧计数；
R1 上 1 通过 / 4 失败）。因此“不能合入原后像”的结论在本会话得到同向复现。

## 3. 局部设计（A00 最小边界内）

本节是编码前确定的局部设计（职责划分、字段/单位、冲突政策、有界性），交付前定稿为文字。
函数签名以 §5 patch 与 `rev2/src/fragments/r2_component.inc` 的实际字节为准。

### 3.1 职责与落点

代码仍在 `native/unit_population.cpp` 匿名命名空间（ledger 预留的**唯一**公共源），四处改动：

| 位置（前像行） | 改动 |
| --- | --- |
| 3952 | `std::map<std::string,std::array<std::int64_t,3>>` → `std::map<std::string,OperationAlignmentAggregate>` |
| 4269–4275 | 归并循环：`merge_operation_alignment(aggregate,row)`（**不再传 unit、不再提前 return**） |
| 5285–5295 | 投影循环：额外解析 `bound`（该 source 是否出现在已验证 `source_identities` 中）后调用 `project_operation_alignment(...)` |
| 3785 之前 | 插入组件：常量、`alignment_identical`、`AlignmentScalar`、`AlignmentCount`、`AlignmentReasons`、`OperationAlignmentAggregate`、`merge_operation_alignment`、`project_operation_alignment` |

**没有** `alignment_merge`、`receipts`、`duplicate_units`、`unit_identities` 或任何第二套身份表。

### 3.2 字段、单位与类型（按真实生产者）

| 字段 | 类型/单位 | 生产者实际取值 | 校验 |
| --- | --- | --- | --- |
| `catalog_records`/`bound_records`/`eligible_records` | 非负 int64（记录数） | `unit_operations.cpp` 计数 | 非 int64、负数、缺失 → 未知（null） |
| `clock_status` | 字符串（`aligned`/`wall_clock_anchor_missing`/`conflicting_sync_points`/…） | `unit_clock.cpp` | 非字符串或长度 >128 → 未知 |
| `clock_origin` | 字符串或观测 null（`trace_event_clock_sync`/`filename_and_capture_start`/…） | 同上 | 同上 |
| `offset_ns` | int64 纳秒，可为负（含 `INT64_MIN`） | 同上 | 非 int64 → 未知 |
| `uncertainty_ns` | 非负 int64 纳秒 | 同上 | 非 int64 或负数 → 未知 |
| `reasons` | object<原因串,int64 帧数>，键长 ≤64、键数 ≤16 | 生产者 6 类原因（最长 `frame_crosses_operation_boundary` 量级） | 非对象、非 int64、负数、超限 → 未知（null） |

保留状态上界（**有界**，非投影截断）：`kAlignmentScalarText=128`、`kAlignmentReasonKeys=16`、
`kAlignmentReasonText=64`。reason 键预算在**插入前**检查（`counts.size()>=kAlignmentReasonKeys`），
因此不一致载荷无法撑大驻留 map；非法/超长字符串在**拷贝前**被拒绝（64KB origin 不进入结果）。

### 3.3 冲突与缺失政策（唯一规则）

- **同行（IR01）**：每个 alignment 行都进入 `merge_operation_alignment`，三计数按旧表达式
  `int_at(row,"x").value_or(0)` 累加 —— 同一 unit 内两条同 source 行不再被任何 unit 级
  early return 吞掉（旧 `observed=2` 保持 2）。收据级重复仍由 reducer 既有 `seen`/fingerprint
  去重负责，本组件不另造去重。
- **标量（clock）**：某字段只有“每个贡献行都携带同一合法值”时输出该值；缺失、非法或相互不一致
  一律输出 `null`（未知）。不取首行、不取末行、不按到达顺序填空。
- **计数（catalog/bound/eligible）**：非负整数逐字段求和；任一贡献缺失/非法/溢出 → 该字段 `null`。
- **reasons**：按原因键独立求和；任一贡献缺失/非法/超限 → 整个 `reasons=null`（不给部分和）。
- **成员资格（IR02/IR03）**：8 个诊断只对“出现在已验证 `source_identities` 中”的 source 输出；
  未绑定 source 保留旧三计数，8 字段全部 `null`。`side`/`source_index` 只来自 identity 与
  `manifest_source_order`，行的 `side` 自述值**完全不再使用**。
- **失败模式**：组件不 `throw`、不新增取消点、不访问 store/查询；非法输入降级为 unknown。

## 4. 对 4 项独审请求的逐条落实

| 请求 | 落实 | 证据 |
| --- | --- | --- |
| **N01-IR01** 行级 first-wins 不是收据幂等 | 删除 unit 级提前 return；每行都计入旧计数；clock 冲突不再是首行 | `within_unit_conflict_not_first_row`、`_order_invariant`、`within_unit_duplicate_legacy_counters`、`partial_row_order_not_complete`、`typed_conflict_not_ignored` 全通过 |
| **N01-IR02** identity/side 权限被改 | `side` 只来自 `source_identities`；行的 `side` 不参与投影；未绑定 source 无 side/clock 权限 | `side_identity_disagreement_not_relabelled`、`legacy_side_fallback`、`offgraph_diagnostic_not_authoritative` |
| **N01-IR03** 类型/边界断言 | 非负计数、字符串/整数标量、长度与键数上界、插入前预算 | `negative_catalog_not_complete`、`clock_scalar_type_not_container`、`long_scalar_text_not_retained`、`reason_keys_bounded`、`no_unit_identity_table` |
| **N01-IR04** before 证据误标 | 新目录固定**不可变** e6ca 前像（`rev2/before/native/unit_population.cpp`）、独立 `rev2/staged/…` 后像、独立 `rev2/work/patch-replay/` 往返；前像在编译前后各核一次 SHA；R1 旧记录保留不改 | `rev2/work/commands.json.images`、前像 SHA `e6ca08ac…` 全程不变 |

**R1 错误更正（不改历史文件）**：R1 的 `work/patch-check/native/unit_population.cpp` 在生成后又被
`git apply` 打上补丁，随后被当作“前像”编译，因此 R1 的 before/after TU 对照实际是同一后像。
R2 用三个互不覆盖的路径修正：`before/`（只读、从不打补丁）、`staged/`（后像）、`work/patch-replay/`
（补丁往返验证）。R1 的 `delivery.json`/`writer-status.json`/`work/` 保持原样，本文不追溯改写。

## 5. 精确交付

- patch：`outputs/external-cooperation/N01-ALIGNMENT-REDUCE/rev2/patches/unit_population.alignment-reduce-r2.patch`
  （`a/native/unit_population.cpp` → `b/native/unit_population.cpp`，+172 / −12）
- 前像（不可变）：`rev2/before/native/unit_population.cpp`
  `e6ca08ac9a1056a7aa7cbd784fa20f41f65edf504775f691313f2cf2014685f3`（390670 B）
- 后像：`rev2/staged/native/unit_population.cpp`
  `e14b427bee12b04809afd7482634626abef69b8d3e2654f64cd5c6d3853d5e5c`（398450 B）
- 往返：`git -c core.autocrlf=false apply -p1` 于 `rev2/work/patch-replay/` 复现同后像 SHA。
  （本机 `core.autocrlf=true`，必须关闭，否则上下文写成 CRLF；这是环境事项，patch 本身纯 LF。）

## 6. 新增公共契约（A00 已核准的最小集合）

- schema/ABI/解析器/缓存版本**未变**：`operation-frame-observations/1` 名称不变。
- 全局 `alignment[]` 行只**附加** 8 个已由生产者保存的字段：
  `catalog_records`、`bound_records`、`eligible_records`、`clock_status`、`clock_origin`、
  `offset_ns`、`uncertainty_ns`、`reasons`；旧 7 键名/值/顺序/口径完全不变。
- **无** `alignment_merge`、`receipts`、`duplicate_units`、`unit_identities` 或其它新公共字段。
- 类型契约与 §3.2 一致；`null` 表示未知（缺失/非法/冲突/未绑定），**永不**表示 0 或正常。
- `complete` 语义不再由本组件声明（无状态字段）；“已对齐”只由 `clock_status="aligned"` 表达，
  `wall_clock_anchor_missing`/null 行不会被描述为已对齐或已完整调查。

## 7. 实际检查（passed / failed / skipped / prepared_not_run）

全部 17 条命令、argv、退出码、耗时与输出尾部记录在
`outputs/external-cooperation/N01-ALIGNMENT-REDUCE/rev2/work/commands.json`。

### passed

| 检查 | 结果 |
| --- | --- |
| 8 项外部输入 + 4 项本地固定输入 SHA | 全部核符（R2 任务书未钉 SHA，记录实际值） |
| 前像不可变核对（编译前后） | `e6ca08ac…` 全程不变 |
| 精确 patch `--check` + `apply` 往返 | 复现后像 `e14b427b…` |
| 前像 TU 编译 `-std=c++17 -O3 -Wall -Wextra -Werror` | exit 0（148.1 s，独立 `.obj`） |
| 后像 TU 编译 同上 | exit 0（198.7 s，独立 `.obj`） |
| 生产片段抽取（组件/collect/project/sort） | 均来自交付字节（`fragments.json` 记录 source SHA） |
| R1 片段交叉核对 | `r1_collect` SHA `188444b7…` 与独审 `tu-compiles.json` 记录一致 |
| 20 场景 × 3 次重复（R1、R2 各一可执行） | 退出 0，语义重复一致 |
| **19 项判据（r2）** | **19 passed / 0 failed**；另 5 项 R2 专项判据 5/5 |
| **19 项判据（r1 基线）** | **10 passed / 9 failed**，失败用例名与独审一致 |
| 真实 3 unit / 5 source 与旧 7 字段 | `rev2/verification/real-rows.json`：103 项、failures=0（逐来源 7 旧字段 + 8 恢复字段 + source_index + reason 合计） |
| patch 边界审计 | `rev2/verification/patch-boundaries.json`：28 项全通过 |

### cost（实测，片段级，不是整流程吞吐或峰值内存）

| 场景 | 前像请求字节 | R1 后像 | R2 后像 |
| --- | --- | --- | --- |
| 真实 5 source | 24,704 | 93,672 | **62,920** |
| 单 source 已知 | 3,312 | 11,520 | **7,824** |
| 128 行/128 reason 键 | 211,551 | 465,559 | **220,167**（reason 状态限 16） |
| 64KB clock_origin | 3,312 | 339,475 | **7,824**（超长被拒绝，不拷贝） |

R2 相对 R1 的增量收益来自删除身份表、拒绝超长标量、限制 reason 键数；R2 相对前像的增量是
必需的 8 字段投影（约 +8.6KB/128 行场景），不新增查询与 Trace 解析。

### failed（保留）

1. R1 的 before 证据误标（独审 IR04 指出）：`work/patch-check/` 被 `git apply` 后当作前像编译。
   R1 记录未改，R2 用不可变 `rev2/before/` 修正。
2. R2 首轮 TU 编译因 `-Wmissing-field-initializers`（`AlignmentScalar{form}` 聚合初始化）失败
   4 处，已改为显式构造函数后通过；失败原样记录。
3. R2 harness 首次输出用 PowerShell `>` 重定向，产出 UTF-16 BOM 的 `.jsonl`，`evaluate.py` 解码失败；
   已改为由 harness 直接写二进制文件参数，失败保留在会话记录中。
4. 边界审计问题：首轮 2 项正则失败（`rows`/schema 模式过宽），随后 `removed_text` 未定义导致脚本中断；
   修正后又发现行字面量正则不匹配（1 项）。均为作者脚本缺陷，已修正后 28 项全通过。

### skipped

- Python 测试套件与一切需要产品 DLL 的入口（本任务禁止加载默认/旧 DLL）。
- 冻结输出基线重生成。

### prepared_not_run（A01/A16 必须在正式候选上执行）

- 完整 `reduce_receipts` 编排：source-owner 拒绝、`seen`/fingerprint 收据去重、取消/watchdog、
  宿主预算预分配（本组件只跑片段级循环）。
- C ABI `perfsage_reduce_analysis_units` 端到端执行。
- 产品库构建、默认/安装 DLL 加载。
- 完整原生保存/恢复与 `analysis.json` 读回发布。
- 真实 Trace 分析、性能/USS 与用户可见报告。
- **A01 合入后原 `failed_cycle` 用例与实际保存/日志消费者必须通过**；本会话不宣称该用例已通过，
  也不修冻结预期。

## 8. 与 R1 的 delta（便于 A01 只应用 R2）

1. 删除 `alignment_merge` 公共字段与 `unit_identities`/`receipts`/`duplicate_units`/`counts`/
   `reasons`/`clock`/`side` 状态对象（A00 未核准）。
2. 删除 `merge_operation_alignment` 的 `unit_identity` 参数与 unit 级提前 return。
3. `side` 不再取行自述值；改为 identity + 新增 `bound` 成员资格开关。
4. 新增类型/长度/键数校验与插入前预算；新增 `AlignmentCount`/`AlignmentReasons` 有界累加器。
5. `-Wmissing-field-initializers` 修复：`AlignmentScalar` 用显式构造函数。

后像行字段集合由 16（R1）降为 15（7 旧 + 8 恢复），`files`/`artifacts` 见 `rev2/delivery.json`。

## 9. 文件与 SHA

完整 `files` 字典见 `outputs/external-cooperation/N01-ALIGNMENT-REDUCE/rev2/delivery.json`
（只列 rev2 自有制品与本文；只读冻结头文件副本、独审 fixtures、R1 后像召回副本作为 `inputs`
单列，不混入自有制品）。

`rev2/src/` 下 70 个 `.h` 与 `unit_json.cpp`/`fact_store.cpp` 是 `native/` 的逐字节只读副本，
仅用于私有编译；`rev2/delivery.json.inputs.frozen_sources_verified` 记录该等值性核验结果。
