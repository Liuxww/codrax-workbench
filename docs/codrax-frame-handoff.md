# Codrax 单帧接力

Perfsage 仅在目标丢帧已经完成深度取证、确定性原因覆盖很小且残余时长达到门槛时接力 Codrax。跨帧规律和启动分析不触发此接力。

在 vNext 配置的 `codrax` 段中启用，并填入本机实际可执行文件路径；可以配置多个进程并发执行：

```json
{
  "codrax": {
    "enabled": true,
    "semantic_version": "codrax-root-causes-v2",
    "timeout_seconds": 1200,
    "executables": [
      {"id": "codrax-1", "path": "F:/codrax/codrax.exe"},
      {"id": "codrax-2", "path": "F:/codrax/codrax.exe"}
    ]
  }
}
```

默认命令参数是 `--request {request_prompt} --htrace {trace_path} --root-causes-out {output_json}`。每个请求固定目标线程 TID、目标帧在 Trace 时间轴上的微秒区间和待解释的单帧延迟。二进制 sys/htrace/pftrace/perfetto-trace 直接以原格式交给 Codrax 自动转换，不再由 PerfSage 预转换；文本 Trace 保持文本路径，大文本仍使用有界上下文。共享目录来源先复制到可写的运行工作区，不修改原文件。SQLite DB 不作为原始二进制采集文件推定支持。

委托上限固定为目标侧总丢帧数的 10%，向上取整；使用完整指标数量而非深度取证代表帧数量。历史 max_tasks_per_run 不再生效。单次调用最多 1200 秒；当前任务累计至少 3 次超时且超时占已结束调用至少一半时停止派发，已在运行的调用仍按超时/取消契约收尾，未派发项保留本地结论并计入 deferred。缓存复用计入委托配额，但不计入超时比例。旧 900 秒默认及绝对配额配置迁移为 1200 秒。

Codrax 子进程的工作目录默认设为**当前传入的文本 Trace 所在目录**，而不是 Perfsage 项目目录；若配置 `cwd`，只有该目录包含这份 Trace 时才采用它。Perfsage 的 `request.json` 和显式 `result.json` 始终使用绝对路径。Codrax 自身还可能在工作目录的 `.codrax` 下写日志、缓存和默认报告，因此该目录需要可写；若不能写，可把 Trace 硬链接或复制到一个可写的工作目录再分析。

读取 Codrax 落盘的 JSON 后校验 schema、连续排名、类别、影响时长、证据。直接落盘的 v2 结果必须含 Trace 文件名和查询时间窗，且必须对应当前请求；旧式外层交付结构有定位元数据时也会核对。`causal_qualifier=proven` 才是已确认原因；`frame_unproven` 或 `not_applicable` 只保留为候选，不能计入已定位，也不会覆盖已有的本地结论。任务失败、结果校验失败或 Codrax 返回 `unavailable` 均保留原有分析结果，不缓存不可用结果。本地事件覆盖不完整不会阻止接力，但会保留为审核缺口。

提供的 `F:/Pythonproject/trace/.codrax/output/20260929-021547.390-51152.root-causes.json` 是直接落盘的 v2 结构；`--root-causes-out` 还可能生成带外层交付状态的结构，两者都可读取。该现有文件来自独立查询，不能不经帧号、TID 和时间窗匹配就直接并入另一轮报告。

这里的校验是结构、Trace 身份、查询窗口和影响时长的一致性检查，不等于独立重建 Codrax 的因果证明。若 Codrax 不能提供具有帧级因果资格的结果，报告仍保持本地结论或“原因待确认”。
# 固定并发调用（2026-10-09）

每个配置的 Codrax 在单次分析运行内最多同时执行两个独立命令调用，常量位于
`src/perfsage/codrax_runtime.py` 的 `ENDPOINT_CONCURRENCY`，不新增部署配置。
每个 observation 仍使用独立请求、结果和进程遥测目录；速度计数由端点共享并加锁。
Agent 监控展示实际运行调用数和每任务并发数，不把 job_ids 数量当作调用数量。
该上限是单次分析内的调用上限，不是跨工作台、跨进程的全局信号量。
工作台任务数、workers、内存预算及版本下载互斥继续沿用原调度限制。
命令参数、根因判定、缓存版本和结果顺序不因并发数变化而修改。
