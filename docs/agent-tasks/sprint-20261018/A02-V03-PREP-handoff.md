# A02-V03-PREP handoff：已租容量内的来源准备候选

任务：`V03-PREP`（父任务 `V03`，owner `A02-V03`）。任务书
`docs/agent-tasks/implementation-v2/external-dispatch/V03-PREP.md`。
私有产物：`outputs/external-cooperation/V03-PREP/`（`delivery.json` 已密封）。
状态：**私有候选，`prepared_not_run`。0 构建、0 原生调用、0 生产源码修改、台账未改。**

## 1. 结论

`case_scheduler` 为每个分析单元授予 `execution_slots`，`analysis_unit.cpp:360-364` 把它写进
`ControlView.workers`，而**原生侧没有任何地方读它**：`native/` 全树 `control.workers` 只有
一处、就是那次赋值（`logs/call-site-scan.txt`）；`load_sources` 前像是逐源 `for` 循环。
即"授予—记账—占住别人名额"都发生了，"兑现"没有。

本轮把兑现放在**已租额度内**：`load_sources` 只在 `width=min(来源数, 已租额度)` 内并行准备
互相独立的来源，不新增 worker 概念、不改 Python、不改公共头、不改预算/缓存/ABI。
单来源单元与没有 `execution_slots` 的调用方，走的仍是逐字相同的旧串行循环。

## 2. 实际执行链（未新增任何一跳）

```
workbench.worker.execute_job -> tasks.execute_task -> engine.analyze_run
 -> native_execution.run_trace -> _execute_jobs
 -> prepared_batches(jobs, workers, prepare, release, check, ...)        # case_scheduler.py:134
 -> prepare(job, slots)                                                  # native_execution.py:51
 -> request=dict(..., execution_slots=slots)                             # native_execution.py:78
 -> native_unit.execute(request, cancelled=stopped)                      # native_execution.py:83
 -> perfsage_execute_analysis_unit (ABI 1)                               # native_unit.py:108
 -> analysis_unit.cpp::execute_unit -> control.workers = slots           # analysis_unit.cpp:360-364
 -> unit_sources.cpp::load_sources(descriptors, input_assets, policy, control)
 -> analysis_unit.cpp:399-405 逐项复核 entries 数量与 source_id 顺序
```

来源内存准入仍在 `resident_batch_bytes`（`case_scheduler.py:8-15`，`native_execution.py:196-200`
与 `prepared_batches` 内各一次），失败释放仍在 `release_sources`（`source_preparation.py:90-97`，
要求 `committed and release_safe`），**两者一行未改**。详见
`outputs/external-cooperation/V03-PREP/analysis/access-map.md`。

## 3. 为什么选"额度内并行"而不是"归还闲置许可"

两种最小候选里选前者，依据是实际代码，不是偏好：

1. 归还许可必须改 `slots=min(capacity-reserved, n_i)` 这个算式，而它被既有测试按字面值钉住：
   `tests/test_case_scheduler.py::test_non_single_identity_batch_refills_spare_workers`
   断言 `allocations[0]==2`、`allocations[1]==2`；
   `::test_mixed_batches_fill_32_slots_without_changing_consumer_order` 断言
   `{0:13,1:11,2:8}`。改它等于改他人冻结的调度期望，超出"最小一种"。
2. 并行宽度可以从既有额度直接推导（`analysis_unit_contract.h:23` 的注释已写明
   `workers` 是"已经从共享 worker 容量租到的额度"），不需要新参数、新配置、新权威。

## 4. 产品改动（staged，未合入任何生产文件）

| 项 | 值 |
|---|---|
| 文件 | `native/unit_sources.cpp`（唯一产品改动） |
| 前像 | SHA-256 `88fece641acb2837d59516d75f3b7e69d44495954c2059661d7d5847fee7d93c`，127755 字节，1985 行 CRLF |
| 后像 | SHA-256 `3ff4b5cf55eda3ecdcbf7c2a03558dbc0d4276f716d8fe8f6d948e07c153fc74`，129954 字节，2036 行 CRLF |
| 落点 | `outputs/external-cooperation/V03-PREP/staged/native/unit_sources.cpp` |
| 精确补丁 | `outputs/external-cooperation/V03-PREP/patches/native-unit_sources-load_sources.patch`（对本树 `git apply --check` exit 0） |
| 差异范围 | `load_sources` 函数体 + `#include <exception>` / `#include <thread>` 两行；无公共头、无新符号、无新配置键 |
| 复现 | `tools/apply_load_sources_patch.py` 由前像严格生成后像；锚点缺失即拒绝执行 |

函数体只有三类机械变换：7 处 `result.entries.push_back(std::move(entry));continue;` →
`return entry;`；循环骨架变 `load_one` lambda + 宽度分支；尾部按原索引 `emplace` 后按序 move
进 `SourceSet`。没有改写任何规则、阈值、状态字符串、预算或缓存版本。

**刻意不改**（`patches/manifest.json` 列了各自的 SHA）：`case_scheduler.py`、
`source_preparation.py`、`worker_capacity.py`、`analysis_unit.cpp`、
`analysis_unit_contract.h`。理由分别是：租用算式被冻结；来源接入顺序是 `asset_for` 配对
前提、改成 Python 并发超出"Python 只额度与生命周期"；`worker_capacity` 产出的是任务级
worker 数（本项明令不变）；后两个本来就已经完成所需职责。

## 5. 输入、输出、异常

- 输入：`manifest.sources`（冻结描述符，业务顺序）、`request.input_assets`（按 `source_id`
  配对的已备资产）、`parser_policy`（含 `budgets.max_trace_bytes/max_events_per_trace/
  max_record_bytes`、`frame_platform(_by_side)`）、`ControlView{cancelled, workers}`。
- 输出：`SourceSet.entries`，条目数=描述符数、顺序=描述符顺序，失败也在其中
  （`analysis_unit_contract.h:36`、`analysis_unit.cpp:403-405` 两处消费点）。成功条目持有
  Store 与 `recovery_asset`；失败条目由 `set_failure` 立刻清空 `store`/`owner`。
- 逐源失败（不中断其它源）：`budget_exhausted`(+`parse_budget_exhausted`)、`unsupported`
  （空输入另加 `skipped_invalid`/`invalid_trace`、SQLite 不可用、未知格式）、`failed`。
- 上抛错误（整单元失败）：`invalid_argument`（非法应用平台、非法预算值）、`runtime_error`
  （描述符/资产校验、重复资产、恢复身份不匹配、Trace Streamer 准备身份变化、
  `source loading cancelled`）、`SqliteUnavailable`。取消时各 `catch` 一律 `throw;` 原异常。
- 新增错误路径只有一条不可达的不变量守卫（"stopped without a recorded failure"）。

## 6. 容量算式与实测高水位

```
slots_i      = min(capacity - reserved, max(1, n_i))          # 未改
native width = min(n_i, max(1, control.workers)) = slots_i    # 本项新增
Σ 在飞宽度   = Σ slots_i ≤ capacity                           # 任务 worker 总上限不变
额外线程峰值 = Σ (slots_i - 1) ≤ capacity - units_in_flight   # 只在租用额度内拆分
```

真实 `prepared_batches` 实测（`tools/measure_capacity_v03.py --repeat 3`，
`logs/measure-capacity.txt`、`logs/capacity-high-water.json`）：

| 单元形状 | capacity | 租用峰值 | 前像并发（占租用） | 候选并发（占租用） | 闲置额度 |
|---|---|---|---|---|---|
| 两来源 | 4 / 8 | 4 / 8 | 2 / 4（50%） | 4 / 8（100%） | 2 / 4 |
| 四来源 | 4 / 8 | 4 / 8 | 1 / 2（25%） | 4 / 8（100%） | 3 / 6 |
| 混合 1/2/4 | 4 / 8 | 4 / 8 | 3 / 4（75% / 50%） | 4 / 8（100%） | 1 / 4 |
| 单来源 | 4 / 8 | 4 / 8 | 100% | 100% | 0（行为不变） |
| 两来源 / 四来源 | 32 | 32 | 16 / 8 | 32 / 32 | 16 / 24 |

**这是租用记账兑现，不是提速或内存收益。** 耗时、USS、4000 份规模都不在本轮结论内。

## 7. 保持的不变量（逐条对应任务书）

序号对应 `analysis/evidence.md` 第 4 节：

1. 来源与错误保序：按索引写入、join 后按索引 move；差异复核由测试用 `difflib` 断言只落在
   `load_sources` 与 include 区。
2. 硬错误优先级：固定重抛**最小索引**，等价串行循环首次抛出的位置。
3. 取消排空：取消/硬错误后不再启动新来源；在飞来源通过同一 `ControlView` 观察取消
   （`load_poll`/`save_poll`/SQLite progress handler）；`join` 之后才返回或抛错。
4. 不提前启动：单原子索引票据保证"低索引未启动前不会启动高索引"。
5. 任务 worker 总上限：`Σ 在飞宽度 = Σ slots_i ≤ capacity`，池大小本身没变。
6. 内存准入与单源预算：`resident_batch_bytes`、`residency_limit`、三个 `max_*` 全部原样读取。
7. 失败释放：失败/取消单元仍保留恢复输入（`committed and release_safe` 门禁未动）。
8. 无额度即旧行为：没有 `execution_slots` 的调用方 `workers` 仍是 1，走逐字相同的串行分支。

并发安全审计（`analysis/evidence.md` 第 5 节）逐项核过：`Value` 深拷贝、`thread_local`
的 `sys_facts_error`/`fact_error`、纯函数词法器、栈上 `SqliteApi`、按 `source_id` 隔离的
`persist_recovery` 目标目录与原子序号临时名、只读局部 `static const`。关键事实：今天同一
进程里已经并发跑 `load_sources`（`native_unit._invoke` 每次调用起一个计算线程，调度池按
capacity 并发），本项只改变分组，不新增并发类别。

## 8. 独占测试与实跑结果

`tests/test_source_capacity_v03_external.py`（staged：`staged/tests/`），**15 passed / 0 failed
/ 0 skipped**，`logs/pytest-v03-external.txt`：

```
runtime/venv/Scripts/python.exe -m pytest tests/test_source_capacity_v03_external.py -q -p no:cacheprovider
...............                                                          [100%]
15 passed in 3.69s
```

覆盖：成功（额度按 `min(headroom, 来源数)` 授予、单来源只占 1 份）、失败（prepare 抛错后
排空并按单元各释放一次）、取消排空（取消后不再准入、无重复释放）、输出保序（慢头下仍按
FIFO 发布）、许可不泄漏（字节准入拒绝后不残留预留，后续批次仍可准入）；另有对 staged
候选的静态复核（CRLF/BOM、只改 `load_sources` 与两行 include、宽度夹紧、两处 join、
最小索引重抛、无 `std::async`、无新 `workers=` 配置）。

类型化对应物：`tests/native_source_capacity_v03_typed.cpp` +
`tests/fixtures/source_capacity_v03/typed-cases.json`（9 组 / 5 类不变量，其中
`success-two-sources-both-observed`、`cancel-drain-mid-run` 标注 `requires_real_trace`）。
本轮**只做语法检查**（`-std=c++17 -Wall -Wextra -Werror -I native -fsyntax-only`，0 诊断），
其余一律 `prepared_not_run`。

其他实跑：前像/后像语法检查（0 诊断，均为 exit 0）、`git apply --check`（exit 0）、
租用记账高水位（exit 0）。全部日志在 `outputs/external-cooperation/V03-PREP/logs/`。

## 9. 未运行 / 未完成（不得当作已通过）

1. 候选构建：任何构建都被本轮禁止。
2. 原生类型化用例执行（含 2 组需真实 Trace 的用例）。
3. mid-run 取消排空（真实 Trace + 监视线程）。
4. `load_sources` 阶段耗时与进程树 USS（按 V01 口径采样完整性）。
5. 并行来源准备对峰值瞬时解码内存的实际影响（推断不增加"驻留 Store"总量，因为单元内所有
   来源的 Store 本来就同时存活；必须由 USS 采样证实或推翻）。
6. 同一构建的前后等价全量比对（本轮只有准入闸口的类型化预言）。
7. 4000 份规模结论。

## 10. 合入顺序与门禁

1. 领航在**冻结的稳定快照**上按 `patches/manifest.json` 的 SHA 绑定，再用 patch（或
   `tools/apply_load_sources_patch.py` 复现后像并比对 SHA）合入；不要整文件覆盖
   `native/unit_sources.cpp`，该文件目前仍被其它会话修改。
2. 集中构建后先跑 `tests/native_source_capacity_v03_typed.cpp`，再跑 V01 同构建前后等价与
   USS 采样；本目录不提供等价性或收益结论。
3. `U-RS2` 门禁不变；本项未触碰任何恢复身份/RS2 接缝。
4. 父任务 `V03` 仍是 `design / awaiting_handoff`，前置 `V01`、`G01` 不变；台账、共享 handoff、
   架构文档、冻结输出、默认库、`pyproject.toml` 本轮一律未改。

## 11. 密封

`outputs/external-cooperation/V03-PREP/delivery.json` 已密封：22 个文件逐一记录 SHA-256
（写完后复算 0 处不匹配、0 处缺失路径），命令/日志/退出码、通过/失败/跳过/未运行、实际调用点、
输出契约版本与剩余项均在其中。`logs/sha256.txt` 是同一份清单的机器可读副本（不含自身与
`delivery.json`）。

按任务书要求，本 handoff 写完即停止，不领后续任务、不改领航台账、不派发子任务。
