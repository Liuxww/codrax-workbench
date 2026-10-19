# A01-N01-ALIGNMENT-REDUCE 交接（DeepSeek 独占作者 → A01 唯一正式写入）

2026-10-18。任务书 `docs/agent-tasks/implementation-v2/deepseek-dispatch/N01-ALIGNMENT-REDUCE.md`
（SHA256 `e5931186ca64e218822641c82ae6ac443f45855776ec6490b97b3169bfa8f5a6`，与 ledger
`N01-ALIGNMENT-REDUCE.dispatch_reservation.task_book_sha256` 核符）。

- 作者只写 `outputs/external-cooperation/N01-ALIGNMENT-REDUCE/` 和本文。
- 正式 `native/unit_population.cpp`、`native/unit_operations.cpp`、公共头、RS2、台账、冻结预期与
  原验收未修改：仓库 `native/unit_population.cpp` 仍为
  `e6ca08ac9a1056a7aa7cbd784fa20f41f65edf504775f691313f2cf2014685f3`。
- 交付形态是**独占 staged 后像 + 精确 patch + 前后 SHA**，由 A01 应用；本会话没有构建产品库、
  没有加载默认/旧 DLL、没有改服务或 ACL、没有提交或改台账。
- 本修复只关闭“全局操作对齐诊断丢失”这一个缺陷，不把其他版本/恢复/Fence 用例标通过；
  候选 3 保持冻结。

## 1. 固定输入与实际核对

| 输入 | 角色 | SHA256 | 结果 |
| --- | --- | --- | --- |
| `docs/.../deepseek-dispatch/N01-ALIGNMENT-REDUCE.md` | 任务书/ledger 绑定 | `e5931186…0f5a6` | 核符 |
| `native/unit_operations.cpp` | 对齐诊断生产者（约 502–522） | `8e6f07c7…f2479870`（35950 B） | 核符 |
| `native/unit_population.cpp` | 归并者 `reduce_receipts` | `e6ca08ac…014685f3`（390670 B） | 核符 |
| `outputs/sprint-20261018-a01/final-integration/delivery-attempt3.json` | 正式 source manifest（55 目标） | `6612914c…cf6315` | 核符，未改 |
| `outputs/sprint-20261018-a16/.../verification-rev2/r/final-delivery.json` | 候选 3 验收交付 | `b50fc0eb…3b1` | 核符 |
| `docs/agent-tasks/sprint-20261018/A16-CANDIDATE3-VERSION-TRIAGE-handoff.md` | 独立版本分类（只读） | `9bcd5e91b76f023eab658e39f4fc38240078649950e94cd2fe8ed8bf405e953f`（任务书未钉 SHA，按实际读取记录） | 已读 |

反例证据按路径读取，未从聊天重建：`version-failures/work/failed_cycle/workspace/
20261018-190833-7bbffb99/` 下 3 份 unit 收据（`case-batch-35f495c9145fe5aa`、
`case-batch-58c5d3a180ff8116`、`case-batch-d1c8d107cb30492f`）与同 run `analysis.json`。
实际读取 SHA 见 `work/input-shas.json`。

## 2. 缺陷与真实反例（逐字段）

生产方已把每个 source 的诊断写进 `operation-frame-observations/1.alignment[]`：`source_id`、
`side`、`observed/matched/unmatched`、`raw_available`、`catalog_records`、`bound_records`、
`eligible_records`、`clock_status`、`clock_origin`、`offset_ns`、`uncertainty_ns`、`reasons`。

归并者旧实现只保留三计数：`reduce_receipts` 原 3952 行存
`std::map<std::string,std::array<std::int64_t,3>>`，原 4269–4275 行只累加
`observed/matched/unmatched`，原 5285–5295 行重建全局行时只输出
`source_id/source_index/side/observed/matched/unmatched/raw_available`。

真实反例（`source-47c63ee0a5d468f4`，unit `case-batch-35f495c9145fe5aa`）：

```text
unit 保存：catalog_records=3 bound_records=0 eligible_records=0
           clock_status="wall_clock_anchor_missing" clock_origin=null
           offset_ns=null uncertainty_ns=null
           reasons={"operation_source_mismatch":1} side="target"
旧全局行：{"matched":0,"observed":1,"raw_available":true,"side":"target",
           "source_id":"source-47c63ee0a5d468f4","source_index":1,"unmatched":1}
```

即 8 个已保存字段（目录三计数、4 个 clock 标量与 `reasons`）在全局结果全部消失；A16 VT03
已判定这是 C++ 全局投影缺陷，且“只补 clock 仍会在后续 eligible/bound 断言失败”。

修复后同一来源的全局行（`work/real_fixture_projection.json`，本会话私有 harness 输出）：

```json
{"alignment_merge":{"clock":"complete","counts":"complete","duplicate_units":0,
  "reasons":"complete","receipts":1,"side":"unit_reported",
  "unit_identities":["case-batch-35f495c9145fe5aa"]},
 "bound_records":0,"catalog_records":3,"clock_origin":null,
 "clock_status":"wall_clock_anchor_missing","eligible_records":0,
 "matched":0,"observed":1,"offset_ns":null,"raw_available":true,
 "reasons":{"operation_source_mismatch":1},"side":"target",
 "source_id":"source-47c63ee0a5d468f4","source_index":1,
 "uncertainty_ns":null,"unmatched":1}
```

## 3. 实施设计（职责、字段、单位、粒度）

### 3.1 职责归属

生产者仍是 `native/unit_operations.cpp::build_operation_inventory`（未改）。本次只修
“归并/投影”这一职责：`native/unit_population.cpp::reduce_receipts` 内的对齐归并。
Python `native_execution.py` 只消费已保存字段，仍不在 Python 重建或推断时钟数据（未改）。

代码全部留在 `native/unit_population.cpp` 的匿名命名空间（ledger 预留
`public_sources: native/unit_population.cpp private exact patch only`），由四个具名单元承担
单一职责：

| 单元 | 职责 |
| --- | --- |
| `alignment_identical(left,right)` | 值同一性判定（含类型），供冲突判定与乱序对照 |
| `AlignmentScalar` + `observe()` | 单个 per-source clock 标量的出现/缺失/冲突状态 |
| `OperationAlignmentAggregate` | per-source 汇总状态（计数、理由计数、单位审计、4 个 clock 标量） |
| `merge_operation_alignment(aggregate,row,unit_identity)` | 收据行 → 汇总，按 unit 幂等 |
| `project_operation_alignment(aggregate,source_id,identity_side,source_index)` | 汇总 → 全局行 |

`reduce_receipts` 只改三处：存储类型（原 3952）、归并调用（原 4269–4275）、投影调用
（原 5285–5295）。没有新增查询、没有新增预算、没有改缓存身份或 ABI。

### 3.2 三类字段的粒度与合成规则（模块作者定义）

**目录计数（counts）** —— `catalog_records`/`bound_records`/`eligible_records`
- 粒度：unit 内、per-source 的目录记录数（生产方在同一次 unit 归并里算出的
  `operations->size()`、绑定记录数、该源可用记录数）。
- 合成：按 source 身份把各贡献 unit 的值**逐字段相加**，与旧 `observed/matched/unmatched`
  的口径完全一致。正常输入下一个 source 只属于一个 unit（`source_unit_owner` 已拒绝跨 unit
  共享 source），因此和值等于原值。
- 缺失：任一贡献收据**没有**该字段时，该字段输出 `null`（不是 0），
  `alignment_merge.counts="missing_fields"`；已完整报告的字段仍给真实和值。
- 溢出：求和用显式溢出检测（与本模块既有 `impact` 求和口径一致），溢出字段输出 `null`，
  `alignment_merge.counts="overflow"`。不产生有符号溢出。

**理由计数（reasons）** —— `reasons`
- 粒度：per-source 的帧级原因计数（每帧一个 reason 键，含 `matched`）。因此
  `sum(reasons values) == observed` 恒成立（已在真实反例与合成用例断言）。
- 合成：按 reason 键**各自独立**相加，不合并不同 reason，也不重命名。
- 缺失/异常：任一贡献缺 `reasons` 或其中出现非整数值 → 整个 `reasons` 输出 `null`，
  `alignment_merge.reasons="missing_fields"`（部分和会误述分布，故不给部分值）；键内溢出
  → `null` + `"overflow"`。

**时钟标量（clock）** —— `clock_status`/`clock_origin`/`offset_ns`/`uncertainty_ns`
- 粒度：per-source 的 `clock_alignment` 标量，由生产方从源描述符原样拷入。
- 合成：按 source 身份要求各贡献**逐值完全一致**（类型与 JSON token 都相同，`int64` 与
  `double` 不算相同）；一致才输出，否则该字段 `null` 且
  `alignment_merge.clock="conflicting_values"`。字段在部分收据中不存在 →
  `null` + `"missing_fields"`。状态优先级：`conflicting_values` > `missing_fields` >
  `complete`。
- 缺失语义：`clock_origin`/`offset_ns`/`uncertainty_ns` 的 `null` 是**真实观测值**
  （`wall_clock_anchor_missing` 时生产方就写 `null`），与“字段不存在”区分；
  `"complete"` 表示四个键都在且一致，不表示已对齐。
- 不改匹配结果：本组件不参与 `operation_alignment` 匹配、不合成物理 offset、不补北京时间锚点；
  trace-domain 已对齐（`clock_status="aligned"`、`offset_ns` 负值、`uncertainty_ns=0`）
  原样保留，`matched` 计数仍取原三计数的和值。

**side / raw_available / source_index（保持原口径）**
- `side`：贡献 unit 行报告了唯一 side → 采用并记 `side="unit_reported"`；相互矛盾 →
  `side=null` + `"conflicting_values"`（不再任选一条）；unit 行未报告 → 退回旧
  `source_identities` 查询并记 `"identity_fallback"`（旧行为）。
- `raw_available`：仍为 `observed>0`。
- `source_index`：仍由 `manifest_source_order` 给出，未改。

### 3.3 幂等、顺序、审计

- 幂等：`alignment_merge.receipts` 按 **unit 身份**去重；同一 unit 再次出现只
  `duplicate_units+=1` 并跳过，不重复计数。归并者原 4004–4014 行的重复收据跳过保持不变，
  本组件是第二道防线。
- 乱序无关：求和、集合比较、`unit_identities` 有序集合、状态标志全部与到达顺序无关；
  真实反例正/逆序投影逐字节相同（用例 `real_a16_order_invariance`）。
- 审计：`alignment_merge.unit_identities`（有界 8 条、按字典序）列出贡献 unit，
  `receipts` 给真实数量（截断时可反推）。逐来源审计路径：
  全局行 `source_id` → `receipt_index[]` 中该 unit 的
  `payload.operation_frame_observations.alignment[]` 同 `source_id` 行 → 逐字段对照。

### 3.4 有界性

新增状态只有：每 source 一个 aggregate（3+3 计数、`duplicate_units`/`receipts`、
2 个字符串集合、1 个 reason→计数 map、4 个 clock 标量）。不复制帧行、不复制 Trace、
不缓存收据文档；`unit_identities` 投影上限 8。新增代码无 `throw`（除既有分配失败），
不新增失败模式。

## 4. 精确接线（unit → reduce → 保存 → 消费）

1. **生产（未改）**：`unit_operations.cpp::build_operation_inventory` 生成
   `operation-frame-inventory/1.operation_frame_observations.alignment[]`（含
   `catalog_records`/`bound_records`/`eligible_records`/`clock_*`/`reasons`），随
   `native-analysis-unit-population-receipt/1.payload` 落盘。
2. **归并（本次修改）**：`unit_population.cpp::reduce_receipts`
   - 读取 `payload.operation_frame_observations`（缺则
     `payload.operation_frame_inventory.operation_frame_observations`，原逻辑不变）；
   - 逐行 `merge_operation_alignment(operation_observation_alignment[source], row, unit)`；
   - 投影时按 `(source_index, source_id)` 稳定排序（原逻辑不变），
     `project_operation_alignment(...)` 产出完整行；
   - 结果写入 `perfsage-vnext-analysis/1.operation_frame_observations.alignment`
     以及 `operation_frame_inventory.operation_frame_observations`（同一 V 值）。
3. **保存/读回**：`src/perfsage/vnext/native_execution.py::_reduce` →
   `native_result_projection.trace_result`（只加版本标签与审计图，不改
   `operation_frame_observations`）→ 运行结果 `analysis.json`。A16 反例里
   `/operation_frame_observations/alignment` 就是该保存面，本次字段在其中可见。
4. **消费**：`native_execution.py` 约 104–116 行日志消费者本来就打印这些字段（unit 级
   结果）；修复后同一批字段出现在全局保存结果，A16 VT03/V08 断言
   （`clock_status=="wall_clock_anchor_missing"`、无锚点时 `offset_ns is None`、
   `eligible_records`/`bound_records`）才有数据可读。`operation_report.py` 只用
   `rows`/`coverage`，不受影响；未改任何报告格式。

## 5. 改动清单

- patch：`outputs/external-cooperation/N01-ALIGNMENT-REDUCE/patches/unit_population.alignment-reduce.patch`
  （`a/native/unit_population.cpp` → `b/native/unit_population.cpp`，+196 / −10，
  SHA256 `b1a2ad3b0ed9c5e861bc2febc31f328a9ae73c6b97e945feb4a4427df4e39cec`）
- 前像（正式仓库文件）：`e6ca08ac9a1056a7aa7cbd784fa20f41f65edf504775f691313f2cf2014685f3`（390670 B）
- 后像（staged 镜像）：
  `outputs/external-cooperation/N01-ALIGNMENT-REDUCE/staged/native/unit_population.cpp`
  `f1d40bbb99d170cf821327fea778927552a0e7c479765e00d657ef0c52f1271c`（400780 B）
- 复现：在含 `native/unit_population.cpp` 前像的目录执行
  `git -c core.autocrlf=false apply -p1 <patch>`，结果 SHA 必须等于后像
  （`work/commands.json` 记录了 `--check`/`apply` 两条命令与结果）。

**环境注意（实际踩到）**：本机 `core.autocrlf=true`（`E:/Git/Git/etc/gitconfig`）。直接用
`git apply` 会把补丁上下文写成 CRLF，得到 5798 个 CRLF 的中间文件（406578 B），与后像不符；
必须加 `-c core.autocrlf=false`（或 `--keep-cr` 之外的等价设置）才能逐字节复现。这是环境
问题，不是补丁缺陷；补丁本身是纯 LF。

## 6. 新增公共字段与 schema 附加（交 A00／领航核准，未自行扩展契约）

schema 名称保持 `operation-frame-observations/1`，`operation-frame-inventory/1`、
receipt/ABI/缓存身份均未改（与 A16 VT03 “未更改接口、ABI 或缓存版本”一致）。全局
`alignment[]` 行是**附加字段**（旧键名、旧值、旧顺序全保留），新增内容：

| 字段 | 类型 | 生产方（真实来源） | 归并规则 | 消费者 | 缺失/冲突 |
| --- | --- | --- | --- | --- | --- |
| `catalog_records` | int64 \| null | `unit_operations.cpp::build_operation_inventory` | 逐字段求和 | 日志消费者、A16 V08 断言、`analysis.json` 审阅 | 缺→null+`counts`；溢出→null+`overflow` |
| `bound_records` | int64 \| null | 同上 | 同上 | 同上 | 同上 |
| `eligible_records` | int64 \| null | 同上 | 同上 | 同上 | 同上 |
| `clock_status` | string \| null | `unit_clock.cpp::source_clock_alignment` → 生产方拷入 | 全一致才输出 | 日志消费者、V08 断言 | 冲突/缺→null+`clock` |
| `clock_origin` | string \| null | 同上 | 同上 | 同上 | 同上 |
| `offset_ns` | int64 \| null | 同上 | 同上（逐字节无损，含负值/int64 边界/0/null） | 同上 | 同上 |
| `uncertainty_ns` | int64 \| null | 同上 | 同上 | 同上 | 同上 |
| `reasons` | object<string,int64> \| null | `unit_operations.cpp` | 按 reason 键各自求和 | 日志消费者、`analysis.json` 审阅 | 缺/非整数→null+`reasons`；溢出→null+`overflow` |
| `alignment_merge` | object（**唯一全新公共字段**） | 本次归并者 | 见下 | 审阅/审计/独立复验 | — |

`alignment_merge` 子字段（闭合词表，均为有界标量或 ≤8 元素数组）：

| 子字段 | 类型 | 取值 |
| --- | --- | --- |
| `receipts` | int64 | 贡献的 unique unit 收据数 |
| `duplicate_units` | int64 | 被按 unit 幂等忽略的重复贡献数 |
| `unit_identities` | array<string>（≤8，字典序） | 贡献 unit；截断时由 `receipts` 反推 |
| `counts` | string | `complete` \| `missing_fields` \| `overflow` |
| `reasons` | string | `complete` \| `missing_fields` \| `overflow` |
| `clock` | string | `complete` \| `missing_fields` \| `conflicting_values` |
| `side` | string | `unit_reported` \| `identity_fallback` \| `conflicting_values` |

`complete` 只表示“该粒度字段齐备且各贡献一致”，不表示对齐成功，也不表示匹配正确。

需要 A00／领航确认的三点：
1. 全局 `alignment[]` 允许附加上述 9 个字段（旧消费者忽略未知键；`operation-frame-observations/1`
   版本号不变）。
2. `alignment_merge` 作为唯一新增公共字段及其词表。
3. `unit_identities` 上限 8（按 `receipts` 反推截断）是否满足审计需要。

## 7. 实际检查（passed / failed / skipped / prepared_not_run）

全部命令、argv、退出码、耗时与输出尾部记录在
`outputs/external-cooperation/N01-ALIGNMENT-REDUCE/work/commands.json`
（12 条，最后一条为 `audit the patch boundaries`）。

### passed（本会话实际执行）

| 检查 | 命令/产物 | 结果 |
| --- | --- | --- |
| 固定输入 SHA（5 项） | `work/verify_inputs.py` → `work/input-shas.json` | 5/5 核符 |
| 前像 TU 编译 | `clang++ -std=c++17 -O3 -Wall -Wextra -Werror -c <前像>` | exit 0（123.4 s） |
| **后像 TU 编译** | 同上，`staged/native/unit_population.cpp` | exit 0（112.6 s），`work/obj/unit_population.after.obj` |
| 精确补丁可应用 | `git -c core.autocrlf=false apply --check -p1` | exit 0 |
| 补丁复现后像 | 同上 `apply` → SHA `f1d40bbb…` | 与 staged 后像一致 |
| 生产代码切片 | `work/extract_slice.py` → `work/alignment_diagnostics_slice.inc`（189 行，来自后像 `f1d40bbb…`） | 锚点唯一，未越界 |
| harness 构建 | `clang++ … -UNDEBUG test_alignment_diagnostics.cpp fact_store.obj` | exit 0 |
| harness 行为 | `work/test_alignment_diagnostics.exe` | 17/17 用例 passed，failures=0 |
| 真实反例逐字段审计 | `work/audit_real_fixture.py` → `work/real_fixture_audit.json` | failures=0（136 项：每个来源 26 项 × 5 来源 + 6 项全局覆盖核对） |
| patch 边界审计 | `work/audit_patch_boundaries.py` → `work/patch_boundary_audit.json` | failures=0（20 项） |

harness 用例覆盖任务书点名的全部维度：

| 维度 | 用例 |
| --- | --- |
| 单 source / 真实反例 | `real_a16_counterexample_single_receipt` |
| 多 source 隔离（目标/基线不串用） | `multi_source_isolation`、`trace_domain_alignment_retained` |
| 同源多 unit（一致） | `same_source_two_units_agreeing` |
| 重复收据按 unit 幂等 | `duplicate_receipt_is_idempotent`（只差 `duplicate_units`） |
| 乱序不变 | `real_a16_order_invariance`（正/逆序逐字节相同） |
| 旧收据缺字段 | `legacy_receipt_without_diagnostics`、`partially_reported_counts` |
| 冲突 | `conflicting_clock_values_stay_null`、`conflicting_side_and_anchor_state` |
| 缺锚 / 已对齐 / 不可比 | `real_a16…`（`wall_clock_anchor_missing`）、`trace_domain_alignment_retained`（`aligned`+`trace_event_clock_sync`）、`multi_source_isolation`（`conflicting_sync_points`） |
| 负 offset / int64 边界 / 零 / null | `int64_and_null_are_lossless`（`INT64_MIN`/`INT64_MAX`/0/null，类型仍是 int64）、`zero_is_not_missing` |
| reason / 目录计数粒度 | `reason_and_count_granularity`（`sum(reasons)==observed`、目录三计数各自求和）、`count_overflow_is_explicit`、`reason_overflow_is_explicit` |
| 审计有界 | `audit_units_are_bounded`（12 unit → 数组 8、`receipts=12`） |
| 旧计数口径保持 | `legacy_counter_fallback_is_preserved`（`value_or(0)`、`raw_available=false`、identity fallback） |

`work/patch_boundary_audit.json` 逐项证明：新增行无 query/budget/cache/version/Trace 复制/
Python/文件 IO/`throw` 字样；schema 字符串未变；`check_cancelled` 调用点未增未删；
投影行字段集合与 `alignment_merge` 子字段集合等于上表；aggregate 只含计数 map/set 与
4 个 clock 标量。

### failed（保留，不以后次成功覆盖）

1. 首次 `git apply --check` 用相对路径 `../../../patches/…` 解析错误（cwd 在
   `work/patch-check` 下），exit 128；改为绝对路径后通过。
2. 首次 `git apply` 在 Windows 全局 `core.autocrlf=true` 下写出 CRLF 文件
   （406578 B），与后像不符；加 `-c core.autocrlf=false` 后逐字节一致。环境问题，已记入 §5。
3. harness 首轮 28 项失败，全部是**作者测试缺陷**，已修正后重跑：
   `alignment_merge.unit_identities` 读取持有临时 `Value` 的悬垂指针（改为直接查
   `Object::find`）；`trace_domain_alignment_retained`/`int64_and_null_are_lossless`/
   `multi_source_isolation` 把不同 source 的行并进同一个 aggregate（改为 per-source
   `Projection`）；`duplicate_receipt_is_idempotent` 期望整行相等，但 `duplicate_units`
   本就应差 1（改为归一化后比较）。首轮失败清单保留在会话记录与本段。
4. 边界审计首轮 2 项失败（正则把 `alignment_merge` 子键算进行字段、以及把
   `AlignmentScalar` 成员误按 `V` 计数），已改为按块提取并对闭合集合相等，重跑通过。

### skipped

- Python 测试套件（`tests/…`）与任何需要产品 DLL 的入口：本任务禁止加载默认/旧 DLL。
- 冻结输出基线重生成：按 AGENTS 不重生；本次是有意的业务补充，见 §8。

### prepared_not_run（必须由 A01/A16 在正式候选上执行）

- 产品库构建、默认/安装 DLL 加载。
- C ABI `perfsage_reduce_analysis_units` 端到端执行（含 4000 份规模路径）。
- 完整原生保存/恢复与发布读回（`analysis.json` 实际落盘）。
- 真实 Trace 分析、性能/USS 测量与用户可见报告。
- A16 V08 版本用例在实际候选上的复验（本文不宣称该用例已通过）。

## 8. 兼容性、预算、取消、冻结输出

- **旧 schema 合同**：全局行的 7 个旧键名/值/口径未变；真实反例逐字段核符
  （`work/real_fixture_audit.json` 中每个来源 7 项 `legacy field … unchanged`）。
- **缓存身份/ABI**：未改实现摘要、parser revision、receipt schema、C ABI 版本；
  改动只在归并投影，不进入 unit 收据内容，故已保存收据仍可复用。
- **预算/取消**：未新增查询或预算记账；`reduce_receipts` 中既有的
  `check_cancelled(control)` 调用点（每 32 个 receipt）未增未删；本组件不访问
  store/查询接口（已由边界审计证明）。
- **半开区间/首根因/统计**：本组件不参与帧匹配、根因决策与统计投影；`observed/matched/
  unmatched` 求和口径与旧实现完全相同，`operation_frame_inventory` 的帧/操作/影响统计未改。
- **有意的输出变化（需在验收说明中列出）**：`operation_frame_observations.alignment[]`
  每行新增 9 个字段。任何把该数组整行做全等断言的冻结基线都需要按“新增键”更新，
  不得删改旧键的期望值。本会话没有重生成任何基线。

## 9. 剩余项与复验要求

1. A01 应用 patch → 构建候选 → 用 A16 V08（`failed_cycle`）实际复跑，确认全局
   `alignment[]` 带 `clock_status` 且无锚点时 `offset_ns` 为 null；V03 的 eligible/bound
   断言同时可用。
2. A16 独立复验应当在真实 `analysis.json` 上重复本文 `work/audit_real_fixture.py` 的
   逐字段比对（同一脚本可直接指向新 run 目录，只需改路径常量）。
3. 若 A00 认为 `alignment_merge` 词表或 `unit_identities` 上限需调整，改点只在
   `project_operation_alignment` 的一处 `O merge{…}`，不涉及归并状态。
4. 本次不关闭 VT01/VT02/VT04，也不把 Fence/恢复用例标通过。

## 10. 文件与 SHA

完整 `files` 字典见同目录 `delivery.json`。文本制品（本会话输出）：

| 文件 | SHA256 |
| --- | --- |
| `patches/unit_population.alignment-reduce.patch` | `b1a2ad3b0ed9c5e861bc2febc31f328a9ae73c6b97e945feb4a4427df4e39cec` |
| `staged/native/unit_population.cpp`（后像） | `f1d40bbb99d170cf821327fea778927552a0e7c479765e00d657ef0c52f1271c` |
| `work/commands.json` | `f4b6ce06637854ea8d8b998a3cea6dae0926053015ab179b890ea831f86fc665` |
| `work/input-shas.json` | `2d6969114476a644551b48680e91ebd1cd6549c8aacd3dd6f213ac4458e4740a` |
| `work/patch-shas.json` | `87e353da5552734cb4e0c11a983450e5b4ce2c52e1d91ccba9513333855e6377` |
| `work/slice-record.json` | `61706c99521f8189cf780fc478de507f12495b37b9f52d8c98d2e2a6960ad956` |
| `work/alignment_diagnostics_slice.inc` | `49808512f8b543a04db497e266bbd0812414dbc93663bb6e573b4a4228530c39` |
| `work/real_fixture_projection.json` | `59db8ba2b53c860b22216e94e2028b8859c951c86e6db533bce304bc40427ef0` |
| `work/real_fixture_audit.json` | `9ccb88ca31607b8267ef3f27118bc6a0368db84414a3e62c1df1ec6a414cf708` |
| `work/patch_boundary_audit.json` | `1b5ab5232fb5f6ed3a033a6c71f18ac4714311b7105ada62f07c9a40b99ded7f` |
| `work/test_alignment_diagnostics.cpp` | `fa5193f71bc8b7e17c8e421632fb66cac46acd7e24cb3f90dfc1116fa28f14cf` |
| `work/run_all_checks.py` | `268125730558988324c02cd8fc628006b02862c9dfd90a0d540353cf9cf62fbe` |
| `work/apply_patch.py` | `4613e8e5d885e8d0fbd435e16f9a52f7b7f13c8dd8fb8bcacd17c952b89315a6` |
| `work/extract_slice.py` | `d37f0cbd854d0031629e54a643bcb73b245381804007faedeefba742bdb24ebb` |
| `work/audit_real_fixture.py` | `6a454caeff41afa7962a168f8542d00c4b5a9071e5e6513d6f8062a237af7fe0` |
| `work/audit_patch_boundaries.py` | `396acdd09a637891fbd3e6f27346b99ae942a2c698e5880c913ffcb624cb06a7` |
| `work/verify_inputs.py` | `840e15991a5f725bc96761f87340398fae32325c2067a1a776ecb2ab36d05dd6` |
| `work/inspect_inputs.py` | `88a6e046a9aaff0fa55489eb5c2a3a7a2f115b7ef5f3a6cf842c9ef5d3318e11` |
| `work/inspect_structure.py` | `e2d0b0a3646d80604e5063ba6b768fa0a6570a8445f2798f8efa9ba12ad3e095` |
| `work/find_alignment.py` | `9213cfd595c0babf080888fb1fd7d3d020b49d9a45aa3849052abd032e284f7f` |
| `work/write_delivery.py` | `5c36ddf9da4137642ffa7b8812556c8ae51367206923f9888d606ff8b482a333` |

`staged/native/` 下其余 143 个文件是只读冻结副本，与仓库 `native/` 逐字节相同
（`work/commands.json.staged_frozen_copy.same_bytes_as_repository=true`），只用于本会话私有
编译，不作为交付制品。
