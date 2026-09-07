# Operation Pattern Mining：内部适配提示词与验收

> 待重新发布的专项材料，当前不自动执行 S0–S8。旧模型次数、运行标识和数据导出要求必须在发布前按当前代码、R1 与用户约定核对；不得直接用于当前报告接入。正式入口见 internal-report-entry-adaptation.md。

将本文完整交给内部Agent。它只能按S0至S8顺序实施；一个阶段的代码、单元测试和真实数据验收全部通过前，不得开始下一阶段。

## 不可违反的规则

1. 外部PerfSage仓库的测试文件、测试构造数据、断言和既有数据契约是只读验收基线。**不得为了通过测试修改测试用例、Mock数据、阈值、断言、跳过条件或测试运行命令。**
2. 内部Agent只能修改Codax Engineering适配代码、数据查询、字段映射、OSS适配器和部署配置；若真实数据无法满足契约，必须报告缺失字段/单位/排序/关联事实，而不是伪造、补0或悄悄降级。
3. 真实数据测试必须使用一份目标/基线实际分析结果，在内部留存其`analysis_run_id`、运行时间、输入行数、丢帧表成员数、输出丢帧数和诊断摘要。不得外发任何Trace、代码、路径、证据正文或业务名称。
4. 丢帧唯一口径：同侧`jank_frames`中存在相同`trace_path_id + function_name`。不得用`function_cost`、帧间隔、模型结论或规则改写丢帧数。
5. 每个阶段结束必须提交：修改文件清单、命令、退出码、测试摘要、真实数据摘要、失败原因。不能只回复“已完成”。

## S0：构造单一输入容器

调用PerfSage时只传一个`operation_context` mapping。外层是JSON形状，但五张表保持DataFrame对象，不要把百万帧序列化为JSON字符串。

```python
operation_context = {
  "schema_version": "operation_context/0.1",
  "analysis": {"analysis_run_id": "<internal-id>", "pipeline_type": "android_app"},
  "target": {"operations": ..., "frames": ..., "jank_frames": ..., "events": ..., "trace_metadata": ...},
  "baseline": {"operations": ..., "frames": ..., "jank_frames": ..., "events": ..., "trace_metadata": ...},
}
```

必须传递`thread_id`。frames先由内部稳定排序：

```text
app_name, test_scene_name, test_scene_trial_id, operation_ordinal, kernel_time
```

验收：

```powershell
$env:PYTHONPATH='src'
python -m unittest discover -s tests -p 'test_operation_pattern_mining.py' -v
```

真实数据验收：打印每侧五张表行数、必需字段缺失数、排序检查结果；不得打印敏感字段值。

## S1：接通全量帧与丢帧表

按文档第28.2节传字段。`kernel_time`微秒，`function_cost`和所有线程状态时长毫秒；不添加单位猜测。`rt_io_cost`不传也不补0。

真实数据验收：对目标与基线分别比较：

```text
distinct(trace_path_id,function_name) in jank_frames
== PerfSage输出所有operation target/baseline jank_count之和
```

若不相等，停止并定位重复键或操作归属问题；不得改测试或通过耗时阈值“修正”数量。

## S2：事件和trial对齐

提供内部已经合并过的点击/滑动及生命周期事件，不要重新灌入原始input。事件字段为`timestamp/end_timestamp/thread_name/type`及公共操作映射字段。

真实数据验收：记录总事件数、可唯一匹配锚点数、歧义重复数、无锚点操作数。歧义必须保留为降级状态，不能强配。

## S3：进程上下文

操作表和帧表中的`thread_id`均为应用主线程ID。内部只提供真实值，不基于应用名、Trace路径或猜测补线程号。

真实数据验收：输出每应用的线程号变化次数和首操作数；Trace切换但`thread_id`未变不得计为重启。

## S4：OSS适配器（后续阶段）

实现`OssTraceAdapter(trace_path_id, thread_id, start_us, end_us, fact_pack)`。路径解析留在内网；PerfSage只获得结构化事实。严格执行12次查询、总区间6秒、双并发、单次30秒、总墙钟3分钟预算。

真实数据验收：选择一个已知高影响候选，记录脱敏查询数量、区间长度、耗时、缓存命中和结果状态。不能为返回“有结果”而扩大全量Trace读取范围。

## S5-S8：代码、模型、收益与前端

- 内部源码检索仅允许内部模型路径；AOSP命中只能作为上游参考，不能写成内部路径。
- 一份报告最多一次模型批量精炼；模型失败必须保留确定性结果和HTML报告。
- 仿真收益不得改写丢帧数。
- 报告目录必须可直接`file://`打开，不依赖服务器、fetch、CDN或外网资源。

真实数据最终验收必须跑：

```powershell
$env:PYTHONPATH='src'
python -m unittest discover -s tests -q
```

以及一次真实`operation_context`运行。报告只提交脱敏统计：输入行数、丢帧前后一致性、候选数、OSS查询数、模型调用数、生成文件数、失败阶段（若有）。

推荐使用仓库固定门禁脚本（真实导出文件不得提交或外发）：

```powershell
$env:PYTHONPATH='src'
python scripts/run_operation_pattern_gate.py `
  --real-context <internal-operation-context.json> `
  --result <internal-operation-result.json>
```

脚本会先执行仓库维护的操作级单元测试，再运行真实数据并生成待合并的操作级结果。测试失败时不得跳过、删改或替换测试数据；应先修复内部字段适配或报告实际数据缺陷。

将结果接入**既有的六页HTML报告模板**，不得改为单独的操作级页面：

```python
from perfsage.report_integration import attach_operation_mining
from perfsage.reporting import ReportRenderer

merged_report_data = attach_operation_mining(existing_report_data, operation_mining_result)
html = ReportRenderer().render(merged_report_data)
```

也可以使用现有CLI：

```powershell
python run.py render-report <existing-report-data.json> <report.html> `
  --operation-mining <internal-operation-result.json>
```

最终HTML必须保留并可切换：总览、根因分析、应用分析、用例分析、操作分析、帧分析。不得禁用或删除既有页面。

## 发生冲突时

内部已有字段优先；若字段语义与文档不一致，停止并列出“当前字段名、实际语义、单位、缺失影响、建议映射”，等待人工确认。不得创建第二套`root_cause_id`或类别体系；继续使用`perfsage_category`和已有最终根因载荷。
