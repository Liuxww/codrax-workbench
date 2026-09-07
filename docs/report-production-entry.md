# 正式报告入口与全量精炼

## 精炼范围

`SolutionMiningWorkflow` 的 `max_model_refined_frames` 默认 `None`，表示所有具备必要证据的帧进入精炼批次，批大小由 `Settings.model_batch_size` 决定。不是按根因类别只选一个代表帧，也不是一次提交全部帧。显式正整数才限制范围；0/负数拒绝，关闭精炼用已有 enable_model_refinement。

已有拒绝重试、失败保底和缺必需供给证据的拒绝建议机制保持不变。全量“送模”不等于全量“通过模型校验”。缓存键升级并纳入精炼开关及限额，避免复用旧12帧缓存。

## 正式入口（不依赖 examples）

```python
from perfsage.report_service import FrameReportService
from perfsage.solution_mining import SolutionMiningWorkflow

service = FrameReportService(
    output_path,
    workflow=SolutionMiningWorkflow(internal_model, settings),
    report_context=report_context,
    code_roots=code_roots,
)
html_path = service.generate(
    frame_df,
    operation_context=operation_context,
    cross_scope_context=cross_scope_context,
    trace_evidence=trace_evidence,
    jank_threshold_ms=16.6667,
)
```

`internal_model/settings/report_context/code_roots` 使用已配置的内部对象，不复制演示中的外网许可。`trace_evidence` 可选，按真实 frame_key 映射到已经提取的证据窗口；没有就不生成假Trace。该入口不实现内部下载/提取接口。

已有内部工程自己编排模型时，使用 `build_report_data(frame_data, *, portfolio, operation_context=None, cross_scope_context=None, trace_evidence=None, jank_threshold_ms=16.6667)`，随后调用唯一 ReportRenderer。不要重复调用模型。原 examples._report_data 保留兼容别名，但不再包含独立实现。

此入口当前消费逐帧、操作与整机契约，不接收未约定结构的 app_summary_df；内部已有应用汇总不应盲传进来。只有逐帧数据时，基线统计仅覆盖匹配到的基线样本；版本全量对比仍需提供操作/整机数据，不能把匹配样本基线数量当成完整版本基线总数。

## 处理建议与图中证据

正式组装器为操作配对结果附加 `handling_advice`，仅按目标时间轨道中真实 frame_key 关联已生成建议，相同具体对象/根因/模式/步骤合并并计关联样本数。不同文件或不同改法不按 category 强行合并。

操作图按高亮区间内帧标识选择对应建议；用例图按丢帧变化集中的操作引用该操作的归并建议。不推断未提供的因果关系，不把部分支撑样本代表整个区间。没有关联建议则显示证据不足，不输出通用重复绘制改法。现有应用/用例/操作“实际原因与处理办法”仍使用具体建议归并，而不是类别模板。

轨道若抽样，只关联已知帧，不能声称覆盖未展示的帧；这不是基于时序自动发现新根因的新算法。

## 回归

```text
python -m pytest tests/test_full_refinement.py tests/test_report_service.py tests/test_frame_evidence_display.py -q
node tests/operation_evidence.test.cjs
python examples/run_service_generate_e2e_demo.py
```

以上是外部合成逻辑验证，不能替代内网真实数据与真实模型验收。内网来源确认继续遵守 internal-live-adaptation.md。
