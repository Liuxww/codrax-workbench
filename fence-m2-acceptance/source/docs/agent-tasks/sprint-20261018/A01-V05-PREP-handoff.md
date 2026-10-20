# A01-V05-PREP 交接：收据归并副本专项候选

任务书：`docs/agent-tasks/implementation-v2/external-dispatch/V05-PREP.md`
（父任务 V05；正式完成仍以 V01 基线与稳定源码上的实际原生验收为前置。）
交付根目录：`outputs/external-cooperation/V05-PREP/`（独占）。
密封清单：`outputs/external-cooperation/V05-PREP/delivery.json`。

状态：**候选补丁 + 独占测试 + 逐对象生存期证明完成；原生行为、旧新对照与规模曲线
`prepared_not_run`。** 本项未构建、未替换 DLL、未重启或部署、未改产品文件、
未重生成冻结基线、未写 ledger 或架构文件、未使用真实 Trace。

## 1. 实施设计（依据 → 落点）

依据：根 `AGENTS.md`；`implementation-v2/README.md`、`priority-and-depth.md`、
`design-addendum.md` D17、`work-items.md` V05；原 `ledger.json` 的
`V05` / `V05-PREP` 预约（`owned_staged_files` 限定为
`native/unit_population.cpp::operation_analysis::reduce_receipts` 通用所有权循环）；
`architecture-v1/README`/`contracts`/`migration` 的 Python/C++ 职责边界；
`external-dispatch/README` 的写入与验收约束。

实际落点（当前工作树内容，均非本次修改）：

| 位置 | 作用 |
| --- | --- |
| `native/unit_population.cpp:3715-5353` `operation_analysis::reduce_receipts` | 两段循环：解析/校验（3752-3836）与通用验证/消费（3886-4214），加输出投影（5289-5353） |
| `native/unit_population.cpp:3837-3838` | `resolved_value` 只构建一次，之后仅被读取 → 借用可存活到函数返回 |
| `native/unit_population.cpp:5323` | `global_comparison_measurements(*references,…)` 仍读收据的 `unit_identity`，是“不许提前释放”的硬约束 |
| `native/analysis_unit.cpp:786` | 真实调用点（C ABI `perfsage_reduce_analysis_units` → `boundary` → `reduce_receipts`） |
| `native/unit_json.cpp:268` `read_verified_receipt` | 同一份字节读取 + 校验 + 解析；文件路径收据的唯一来源 |
| `native/unit_population.cpp:1262-1308` `GlobalMatchingAuditCollector` | H02/M02 接缝，本次只保留其“借用 + 小行自有副本”语义，不改额度与投影 |

只改这一层的原因：V05 的范围是 `reduce_receipts` 对 `outcome/resolved/receipt/analysis/seen`
的全文多副本；候选人的 `population_discovery`、`operation_*`、历史人口、
比较测量都属于其它 owner 的接缝。设计的取舍标准是“删除中间副本，不改变任何判定”。

## 2. 候选内容（3 个概念区域 / 补丁 5 个 hunk）

1. **已验证结果不再复制两次**（前像 3779-3829）：`read_verified_receipt` 返回的
   `outcome` 改为可变，全部身份/lineage/source 校验仍在其上原地读取；最后
   `receipt`/`analysis` **移动**进 `resolved_references`。原来是把两者各深拷贝一份，
   同时 `outcome` 仍持有原件到迭代结束（单单元瞬时 2 份 → 1 份）。
2. **`seen` 去重表改为借用**（前像 3898-3914）：删除每单元都会执行的
   `receipt->json()` / `analysis->json()`；`SavedUnit` 改存 `const V*`；只有真正命中
   重复单元时才按需序列化比较。原来这套 JSON 文本对**全人口**常驻到函数结束。
   同时 `accepted.push_back(*receipt)` 改为 `accepted_receipts.push_back(receipt)`，
   去掉每个接受单元的整份收据深拷贝。
3. **输出期一次性物化 `receipt_index`**（前像 5289-5314）：从借用表按请求顺序复制一次，
   字段由 `V(std::move(accepted))` 改为 `V(std::move(receipt_index))`。

逐对象所有权/借用/复制次数、峰值对照、等价性与唯一差异见
`outputs/external-cooperation/V05-PREP/docs/00-lifetime-proof.md`。核心结论：

- 借用全部绑定在**校验通过的** `resolved_value` 文档上；该容器构建后不可变、
  在函数返回前不析构，`seen` 最后使用（5290 `seen.size()`）与
  `accepted_receipts` 最后使用（5312）都早于它。
- **没有**提前释放：5323 仍要从 `resolved_value` 读收据的 `unit_identity`，
  所以 `receipt_index` 只能复制、不能与内部借用共用存储；本候选也没有把
  内部聚合改成回读输出字段（不从裁剪后的 `receipt_index` 取业务数据）。
- 顺序、首次去重、`unit_count=seen.size()`、全人口统计、预算（含 8192 的
  `work_summary_refs` 上限）、取消点、异常文案全部未改。
- `json()` 文本比较保留（不改换结构化比较器）是为了不改变
  `IdentityInteger` 与 `int64` 的渲染相等语义。
- 峰值：整份 receipt 常驻份数 4 → 3，整份 analysis 2 → 1（不含投影副本），
  `seen` 常驻序列化文本 全人口 → 0。**最终结果自身仍与人口线性**，
  不把中间副本下降说成常量内存。
- 唯一可观察差异：`Value::json()` 只在非有限 `double` 时抛异常，该值无法由
  JSON 收据/legacy checkpoint 产生，故可生产输入的拒绝顺序不变；已单列在
  `docs/00-lifetime-proof.md` 第 4 节与 `delivery.json.known_deviations`。

## 3. 交付物（独占目录 + 本文件）

目录：`outputs/external-cooperation/V05-PREP/`

- `staged/native/unit_population.cpp.patch`：**唯一可应用产物**，5 hunk / 3 个概念区域，`git apply -p1`，
  前像 `8a3dedae…` → 后像 `6951395e…`（`+42/−13`，含注释）；
- `staged/fragments/01-…03-*.{before,after}.cpp`：按前像/后像行号切出的可读片段
  （不可直接 apply，仅供逐段核对）；
- `staged/tests/native_receipt_lifetime_v05_external.cpp`：独占原生用例
  （顺序/内容与输入逐字节一致、交错重复、冲突文案、analysis 缺失参与身份、
  生产包装形态下“同收据不同分析”必须冲突、“同一文档不同路径”仍去重、
  堆扰动后仍拥有副本、取消不发布、坏摘要、错 source、缺人口、规模线性），
  带 `--scale N` 隔离探针；
- `staged/tests/test_receipt_lifetime_v05_external.py`：独占 pytest（真实 C ABI），
  覆盖上述行为 + 旧新捕获比对 + 基线比对 + 候选构建身份绑定；
- `staged/tests/capture_receipt_lifetime_v05_external.py`：录制/比较旧新捕获
  （`--compare` 输出逐用例 equal/differ，`--out` 可封成 pytest 用的 old/new 对）；
- `staged/scripts/sample_receipt_merge_memory.py`：局部规模曲线采样驱动
  （独立进程 + `peak_wset`，中位数/最大值）；
- `docs/00-lifetime-proof.md`、`docs/01-output-equivalence.md`、
  `docs/02-scale-and-cost.md`、`docs/03-integration.md`；
- `verify/pre|post/unit_population.cpp`：前像/后像私有副本（对照与语法检查用，
  **不是**产品修改）；`verify/logs/staged-checks.log`；`verify/logs/seal-delivery.ps1`；
- `delivery.json`：逐文件 SHA、前像/后像、命令/日志、通过/失败/跳过/未运行、
  实际调用点、输出契约与版本、已知差异、剩余项。

公共接线改动：**零**。未改 `src/perfsage/vnext/build_native.py` 的 smoke 名单、
未改公共头、`pyproject.toml`、默认库或配置。签名与 C ABI 不变，因此没有接线补丁。

## 4. 实际执行（本机，仅语法/补丁类检查）

```powershell
git apply --check -p1 outputs/external-cooperation/V05-PREP/staged/native/unit_population.cpp.patch
# exit=0（对当前产品文件前像可直接应用；仅检查，未写入）

# 补丁应用到前像副本 → 逐字节等于后像
# exit=0  前像 8a3dedae552b2def6f8ddebcbd09f129b97995e00b382f734e8f812c60322962
#         后像 6951395e827fbf4fba9fac6fc8209f62e922c17d2322a41c7ae1c9407088933e
#         往返结果与后像 SHA 相同

& .toolchain\LLVM\bin\clang++.exe -std=c++17 -Wall -Wextra -Werror -UNDEBUG -fsyntax-only `
    -I native <前像 / 后像 / staged\tests\native_receipt_lifetime_v05_external.cpp>
# exit=0  三次（前像对照、后像候选、独占原生用例）均无告警

python -c "py_compile …（staged pytest / capture / sampler）"   # exit=0
python <metadata-only check>  # exit=0  metadata checks ok: 8 个 capture 用例名 / 19 个 test 函数
```

`verify/logs/staged-checks.log` 记录了上述命令的原始输出、前像/后像/补丁的 SHA
与往返校验结果。

本次**未执行**（统一由领航在稳定源码上执行）：
`scripts/build_vnext_native.py --incremental --smoke-tests`、既有 15 个原生烟测、
独占原生用例与其 ASAN 变体、原生 pytest 行为用例、旧新捕获比较、规模曲线采样、
真实 Trace 链路。任何未执行项都不算通过。

## 5. 验收口径与失败反例

完整用例矩阵、固定拒绝顺序与失败判据见
`outputs/external-cooperation/V05-PREP/docs/01-output-equivalence.md`。最低要求：

- 旧新完整输出（`json.dumps(..., sort_keys=True, separators=(",",":"))`）逐用例一致，
  含 `receipt_index` 顺序与内容、`unit_count`、全部聚合与覆盖字段；
- 冲突重复：`conflicting duplicate analysis unit receipt: <unit>`；
- 坏摘要：`native receipt integrity check failed`；截断：`native receipt size changed`；
- 错 source：`verified outcome source identity is outside frozen manifest`；
- 取消：`NativeUnitCancelled` 且**没有**部分结果；缺人口：
  `status=failed`/`failure_reason=no_valid_analysis_units`/`sources` 保留 excluded 行；
- 规模：`result_document_bytes` 随人口单调增长，出现平台即为结果被裁剪的回归；
- ASAN 无 `heap-use-after-free`（借用被释放的证据）。

命令与期望输出见 `docs/01-output-equivalence.md` 第 4 节、
`docs/02-scale-and-cost.md` 第 2 节。

## 6. 契约 / 版本 / 接缝

- 接口：签名、`perfsage_reduce_analysis_units`、`PerfsageAnalysisUnitResult`、
  Python `native_unit.reduce` 全部不变；输出 schema 仍为
  `native-analysis-unit-reduction/1`（有 manifest 时为 `perfsage-vnext-analysis/1` 信封）。
- 语义：顺序、首次去重、全人口统计、预算、取消、半开区间相关字段（本函数不涉及区间
  边界计算，全部未改）、缓存版本一律不变；不重生成任何冻结基线。
- 接缝保持不变：H02 `GlobalMatchingAuditCollector`、O04 机会候选聚合、
  R13 `EvidenceMemoryReservation`、H01/U02 历史人口、M03 比较测量、
  `compose_business_result` 与 `project_native_frame_explanations`。
  未接管的相邻副本在 `docs/00-lifetime-proof.md` 第 6 节逐项说明。

## 7. 剩余项

1. V01 基线 + 稳定源码仍是 V05 正式完成的前置；本项只是可提前的私有候选。
2. 领航构建候选并跑既有 15 个原生烟测（本项未执行）。
3. 领航运行 `tests/test_receipt_lifetime_v05_external.py`、独占原生用例与 ASAN 变体、
   旧新捕获比较（期望 `differing=0`）。
4. 领航按 `docs/02-scale-and-cost.md` 采样局部曲线；不得外推 4000 份或声称常量内存。
5. 有意不做的相邻副本：`business_analyses` 投影副本、`history_review_shards`
   payload 副本、per-source 身份 JSON 集合（均需改共享组合契约或属其它 owner）。
6. 可选加强（需单列顺序变化并另行验收）：在 5323 之后把 resolved 收据移动进
   `receipt_index`，可再去掉一份整份副本。

## 8. 停止声明

本会话只执行 V05-PREP：写完本文件与 `delivery.json` 后停止，不认领 V05 正式实现、
不改 ledger、不构建、不替换库、不自派后续任务。集成与独立验收由领航执行；
作者交付与自报完成不等于验收通过。
