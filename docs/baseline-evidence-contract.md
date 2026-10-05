# 已确认：匹配基线的关键证据

> 本文说明共享结构中的基线事实语义，不要求 vnext 用户从旧系统提交逐帧 baseline_context。vnext 的基线选择、指标和可信配对见 [vnext 使用说明](perfsage-vnext-usage.md)。

用户已确认在 `perfsage_context.comparison.baseline_context` 提供基线结构化事实，字段沿用目标侧：`frame_func_info`、`blocking_threads`、`io_file`，以及既有 `availability`。完整结构引用 `perfsage-context.schema.json` 的 causeContext；所有时长为 ms，次数为 count。

示例（结构说明，内网验收必须来自真实提取）：

```json
{
  "baseline_context": {
    "availability": {"frame_func_info":"available", "blocking_threads":"available", "io_file":"not_extracted"},
    "frame_func_info": [{"function_name":"awaitResource", "cnt":2, "running_time":0, "total_time":6}],
    "blocking_threads": [{"thread_name":"ResourceWorker", "cost":6, "running_time":2, "runnable_time":4}]
  }
}
```

必须提取 comparison.baseline_frame_key 指向的实际基线帧，不得复制目标数据、按比例缩放或从结论文本反推。baseline_metrics 继续提供基线调度时长。

前端比较函数名、IO完整路径、唯一线程名对应的统计项。线程同名仅表示同名统计对象，不推断同一线程实例或锁关系；同名多个记录不自动累加或配对，显示不可计算。缺少基线对象不等于次数/耗时为0。未匹配帧只显示目标事实。

对比数据由正式 report_service 生成，内部不重复计算前端差值。当前根因可能多条，目标数据分别取每条根因的 context，基线为该帧提供的 baseline_context，不按根因排名强行对应两版本原因。
