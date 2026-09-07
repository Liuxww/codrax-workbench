# `FrameReportService.generate()` 端到端演示用例

使用 [service_generate_e2e_fixture.py](../examples/service_generate_e2e_fixture.py) 构造输入。它包含12类帧级最终根因（IO、睡眠阻塞、优先级反转、锁、Binder、CPU调度、算力供给、阶段高负载、GC、JIT、Shader、GPU）以及两次目标/基线操作级劣化原始表。

该fixture只构造以下输入，不构造任何报告、洞察、方案、前端卡片或模型输出：

```text
frame_df
app_summary_df
operation_context
```

## 内部接入方式

在Codax Engineering的真实端到端测试中，导入内部的真实`FrameReportService`，然后调用：

```python
from examples.service_generate_e2e_fixture import run_generate
from <internal_module> import FrameReportService

service = FrameReportService(...)  # 使用内部生产相同配置
html_path = run_generate(service)
assert html_path
```

`run_generate()`固定执行：

```python
service.generate(
    frame_df,
    app_summary_df,
    operation_context=operation_context,
    perfsage_enabled=True,
)
```

若真实服务的前两个位置参数或返回值名称不同，只允许在内部适配器层做同义参数映射；`frame_df`、`app_summary_df`、`operation_context`的语义、fixture内容和PerfSage测试断言均不得修改。

## 强制验收

1. 调用真实`FrameReportService.generate()`，不能绕过ReportData或直接调用模板。
2. 输出HTML包含六个可用页面：总览、根因分析、应用分析、用例分析、操作分析、帧分析。
3. 根因页能看到12类帧级输入的聚合或可下钻数据；操作页能看到目标/基线两次劣化、4帧丢帧和`io_blocking`建议。
4. 源码归属必须覆盖相反路径：`UI_Measure`/`UI_TextMeasure`和`RT_DrawFrame`属于应用或产品侧，只保留AOSP机制参考；独立的`android.view.ViewRootImpl.performTraversals`与`SurfaceFlinger::commit`系统责任样例分别命中真实`ViewRootImpl.java`、`SurfaceFlinger.cpp`并生成AOSP参考修改点。
5. 关闭模型、模型超时或OSS未接入时，HTML仍能生成，且明确显示降级/待补事实状态。
6. 在真实内部数据上重复运行同一验收；输出丢帧数必须等于丢帧表成员匹配数量。

不得为了“通过演示”删除某类、修改fixture根因、将基线耗时调高、把测试改为Mock服务，或手工写入ReportData。发现服务接口或真实数据不兼容时，报告适配缺口并修复生产适配代码。
