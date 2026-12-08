# 双路径契约旁路验收

`python -m perfsage.vnext.contract_evaluation <manifest.json>` 读取保存的 workbench 分析结果和 Codrax Agent 交付结果，向标准输出写 JSON。清单和输出放在运行数据目录。输入版本为 `perfsage-contract-evaluation/1`。

每个 `cases` 元素有 `case_id`、可选的 `execution_id` 和 `scenario_id`，以及 `workbench`、`agent` 两个运行记录。运行记录包含以下字段。

| 字段 | 值 |
|---|---|
| `scope` | `source_id`、源文件 SHA-256 `source_version`、`platform`、正整数 `thread_id`、半开整数纳秒区间 `start_ns/end_ns` |
| `coverage` | 该臂实际可访问的 `start_ns/end_ns` |
| `attachment`、`attachment_digest` | 实际输入文件路径及可选的运行时登记摘要。验收会重新计算文件摘要。条件不明时省略路径，样本仍保留在总体内。 |
| `observation_id`、`artifact` | workbench 找到唯一保存帧，Agent 用于判断限定条件是否属于这次单帧任务。产物分别是 `analysis.json` 和 `root-causes.json`。 |
| `assistance`、`run_status`、`producer` | 援助方式、运行终态及可选的构建/模型/harness 来源记录。只有 `blind` 进入盲测组，只有 `completed` 读取结果。 |
| `frame_request` | Agent 可选的原始 `workbench-frame/1` 请求文件。用于重新绑定保存的目标、窗口和基线回执。 |

配对入组检查来源、平台、线程、请求范围、覆盖、输入字节和援助方式。完成率使用全部请求作分母，因此超时和证据不足均可见。输入入组与输出证明分别判定。Agent 实际查询范围由已绑定的 `window_scope` 提供，已证明条目沿用 workbench 的单帧因果准入。

重新绑定双帧回执后，`measured_paired_deltas` 只纳入 `matched` 样本中的实测差值，实测为零的基线保留。缺测按零和参考帧仍可从原始回执查看。

可选 `reviews` 保存独立裁决，每条含 `case_id`、`arm`、`finding_index`、`status`、`category`、可选 `problem_id` 和 `evidence_refs`。`finding_index` 是对应臂 `result.roots` 中从零开始的索引。经复核的同一目标线程墙钟贡献可附 `attributed_intervals_ns`。汇总按类别与问题实例去重，分别计物理帧、执行和场景，按帧求贡献区间并集。缺少已复核量值的组呈现 null。这里的类别来自裁决，生产侧机制映射可单独演进。

可选 `comparison_context` 使用已有版本比较上下文定义。当前旁路保留暴露量和排除项，版本劣化排序仍使用现有生产口径。

## 实际回执及报告验收

指定帧调查通过现有回执绑定后自动附上 `contract_evaluation`。这类调查标记为 `workbench_handoff`，对应实测差分可单独查询。

清单可提供 `replay`，包含 Codrax Agent 可执行文件 `agent`、G 盘 `output_dir`、可选 `timeout_seconds` 和 `cases`。每个回放样本提供 `case_id`、`source_id`、`path`、`platform`、`frame` 和 `coverage`。其中 `frame` 使用 `frame_id/tid/start_ns/end_ns`。两端使用同一份 text ftrace 各自闭合回调并计算 Runnable，结果含 SHA-256、构建身份、两份原始回执和差异状态。样本采集应包含回调前后调度事件。此验收覆盖闭合回调 Runnable 指标。

清单可提供 `report_analysis` 和可选 `report_html`。验收逐操作重算帧账本、拒绝跨操作重复物理帧，并核对版本总数与实际 HTML 向前端交付的统计数据。
