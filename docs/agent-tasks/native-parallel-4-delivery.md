# Native 并行任务 4 交付

日期：2026-10-16

## 文件清单

- 修改：`native/unit_comparison.cpp`
- 修改：`native/unit_population.cpp`
- 修改：`native/unit_operations.cpp`
- 修改：`native/unit_operations.h`
- 修改：`native/unit_operations_detail.h`
- 新增：`tests/test_native_parallel_4_population_history.py`
- 新增：`tests/native_parallel_4_population_history.cpp`
- 新增：`tests/fixtures/native_parallel/4/population_history.json`
- 新增：`docs/agent-tasks/native-parallel-4-delivery.md`

没有修改共享头、控制器、Python、构建清单、冻结基线或维护记录。

## 实现

- 资源比较读取 `ScopeEvidence.metadata.resource_measurements` 的冻结 schema。按每个 summary 字段核对 coverage；字段缺失、不可用或部分覆盖时不生成差值。配对仍由显式 metric pair / 完整业务身份决定。
- 比较计划导出原始范围、代表样本、normal-control 与 deep 请求预算；normal control 使用实际正常帧并按机制收据验证。浅测量不会被标为完整机制验证。新增调查通过既有 `PopulationOutput` 请求路径消费，不重跑已完成的根因规则。
- 群体与模式归并根据完整原始成员和逐机制验证矩阵重建。机制签名含机制身份，重复支持按 observation 去重；候选、未验证、反例、未知影响和覆盖均保留。中位数仅使用完整样本，缺项给 `null` 和 coverage，而不是当成零。跨帧模式只在控制收据完整、没有未验证成员或控制反例时标记 confirmed。
- 操作 inventory 包括范围内全部正常、异常和未测帧，保留源顺序、操作观察、跨 execution 汇总与比较。`unit_operations_detail.h` 提供读取 `EvidenceSet` 的新入口，原入口继续委托共享实现。
- 显式历史严格使用冻结的 `selected_history`；校验修订身份和选择集合，按原问题身份与逐机制回执复查。输出 `selected-history-review/1` 和仅针对已选修订的 `persistence_requests`。跨单元 reducer 不猜结论、不因本轮未发现根因而判定修复。
- 生产 outcome 引用核对 fingerprint、kind、来源身份、manifest 顺序、run、实现和已提交 lineage。旧 `case-checkpoint/1` codec 只接受整数 tag/index、已知路径及完整池引用。相同单元完全相同则幂等，不同则拒绝；同一 source 被多个单元拥有会拒绝。零有效单元保留失败结果、来源错误及 Fence/启动行结果。
- 启动阶段统计从跨单元原始 startup 样本重算，输出目标/基线 median、差值、样本覆盖与非因果声明。Fence 覆盖使用已有 `perfsage_fence_explanation_coverage` 内核，并在全局合并后对原始贡献重算；不叠加各分片的已解释时长。
- 窗口与启动计算在 C++ 归并；窗口行按冻结 row 身份和输入顺序恢复。取消通过已有 `ControlView` 检查传播；核验失败使用明确错误或 `insufficient`，不会切回 Python 根因/统计实现。

## 冻结接口与交接示例

资源输入由任务 2 放在 `ScopeEvidence.metadata`：

```json
{
  "resource_measurements": {
    "schema": "native-resource-measurements/1",
    "summary": {"median_cpu_frequency": 1800.0, "io_duration_ns": 1200},
    "coverage": {
      "median_cpu_frequency": {"status":"complete","known_ns":100,"unknown_ns":0,"complete":true},
      "io_duration_ns": {"status":"partial","known_ns":40,"unknown_ns":60,"complete":false}
    }
  }
}
```

`median_cpu_frequency` 可比较；`io_duration_ns` 的差值为 unknown。实际 schema 仍须包含冻结接口规定的所有 summary 与 coverage 字段。

新取证请求继续使用冻结 identity，例如：

```json
{"observation_id":"frame-7","purpose":"normal_control","side":"target",
 "metric_kind":"jank_control","thread_id":17,"start_ns":100,"end_ns":200,
 "normal_control":true}
```

时间单位为 ns，范围是半开区间。`history_review` 请求含明确 `historical_revision_id`；只调查本次冻结选中的修订。预算不足、证据不足、请求未物化和未检查均保留各自状态，不补成零或反证。

Fence 统计消费既有 `InvestigationResults.display_evidence` Value 扩展点，不增加共享 C++ 类型。每个 row/source/observation 需要一份完整收据：

```json
{
  "row":7,"source_id":"trace-a","observation_id":"frame-7",
  "coverage_status":"complete","gap_duration_ns":7000000,
  "contributions":[{
    "frame_start_ns":100,"frame_end_ns":200,
    "gap_start_ns":120,"gap_end_ns":190,
    "unclipped_impact_ns":6000000,"supported":true,
    "participant_count":1,"endpoint_interval":false
  }]
}
```

所有时间为半开 ns；缺少任一窗口 observation 收据、coverage 不完整或 gap 预算冲突时，结果为 `explanation_coverage.status=insufficient`。贡献数组为空表示完整调查后没有被支持的解释，不表示缺少收据。原生内核错误会拒绝本次投影。

## 尚未实现 / 上游接口请求

以下内容依赖冻结接口的生产者扩展；任务 4 只消费，不私改共享头或 Python：

1. **Fence 精确解释覆盖输入（任务 2 → 任务 4）**：当前冻结的 `InvestigationResults` 没有逐窗口、逐 observation 的帧区间、gap 区间、未裁剪影响、参与者数和 endpoint 标记。请由任务 2 在 `display_evidence.fence_window_contributions` 提供上例收据；`coverage_status` 只能在当前窗口的所有机制取证收据完整时为 `complete`。在此字段接入前，统计器保留 unknown。
2. **Fence 行关联与帧展示数据（任务 1 → 主 Agent / 任务 4）**：`ScopePlan.fence_quality` 与 `external_frame_resolution` 目前没有稳定的冻结 window row 关联，也未保证逐行 `frame_decision` 和 `fence_markers`。请为每个记录增加原始 `row` 与完整 `window`，并在窗口范围/观察中提供已算出的 `frame_decision`、markers 及解析状态。任务 4 只保留现有字段；不从摘要猜帧选择。缺该数据时 frame decision / markers 不完整。
3. **启动阶段和 Excel 行（任务 1、主 Agent → 任务 4）**：统计消费 startup observation 的 `startup_flow` 数组，元素为 `{start_boundary,end_boundary,duration_ns}`。需为所有受支持平台提供同一里程碑定义，缺阶段不写零。每个 workbook 结果还需在 `external_frame_resolution` 带 `row`、原始 `window` 和精确 `matched` / `application_unresolved` / `skipped_invalid` / `failed` 状态；当前无 row 的 unresolved/invalid 行不能精确复原，缺失项无法声称完整。
4. **缓存计数（主 Agent → 任务 4）**：启动计算从 `ScopePlan.diagnostics.startup_cache_hits` 读取实际非负整数。当前输入未提供时，数值字段按结果投影器要求保留为 `0`，同时 `cache_hits_status` 标为 `unavailable`，不把它报告为实测零。

历史持久化请求的写入仍由主 Agent 的 Catalog 事务负责；任务 4 不写历史存储。报告 envelope、task graph、HTML 与启动 Excel 输入装配仍属 Python/主 Agent。

## 测试与命令

新增合成测试覆盖多机制重叠、normal control 反证与缺覆盖、未知时长/影响不补零、跨单元重算、显式历史复查和规则变化、多个 execution 的全帧保留、旧派生 codec、损坏 codec/越界来源、无有效来源及重复冲突；C++ 测试直接覆盖资源差值及覆盖、操作帧全集、目标/基线启动阶段统计、Fence 完整/不完整贡献和空归并的失败行保留。

```powershell
& runtime/venv/Scripts/python.exe src/perfsage/vnext/build_native.py --incremental --output <writable-dir>/native_parallel_4.dll
$env:PYTHONPATH = 'src'
$env:PERFSAGE_NATIVE_LIBRARY = '<writable-dir>/native_parallel_4.dll'
& runtime/venv/Scripts/python.exe -m pytest -p no:tmpdir tests/test_native_parallel_4_population_history.py
```

C++ 测试需用上述同一 native build 对应的 production objects 链接 `tests/native_parallel_4_population_history.cpp`，并以 `tests/fixtures/native_parallel/4/population_history.json` 作为唯一参数。只选取 `.dll.build.json` 中当前源哈希对应的对象；增量对象目录可能留有旧哈希对象。Windows Clang 示例：

```powershell
& .toolchain/LLVM/bin/clang++.exe -std=c++17 -O2 -Wall -Wextra -Werror -UNDEBUG -Inative tests/native_parallel_4_population_history.cpp <native-objects目录下本次构建的全部.obj> -o <writable-dir>/native_parallel_4_population_history.exe
& <writable-dir>/native_parallel_4_population_history.exe tests/fixtures/native_parallel/4/population_history.json
```

## 验证结果

- 原生构建：通过。运行 `build_native.py --incremental`，构建器最终源快照与当前 checkout 一致。
- Python 行为测试：通过，`13 passed`。运行时默认 pytest 临时目录在此受限环境不可访问，因此使用 `-p no:tmpdir`；本测试文件提供仅用于本测试的临时目录 fixture，并在结束时清理。
- C++ 行为测试：通过。使用该构建的 43 个精确 production object 编译并运行 `native_parallel_4_population_history.cpp`，传入唯一 fixture，退出码为 0。
