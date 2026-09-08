# 按需Trace取证回灌：接入契约草案

状态：PerfSage侧v0.1已实现，真实数据Provider仍需部署侧适配。产品设计见[按需Trace取证与事实回灌](trace-evidence-feedback-design-v0.1.md)。本文允许列出适配字段及接入边界。

## 1. 优先复用的接口

源码 `trace_context.py` 定义 `TraceContextProvider.capabilities()` 和 `TraceContextProvider.query_batch(queries)`，请求为 `TraceQuery`，结果为 `TraceQueryResult`。这是抽象协议，不代表部署侧已有同名实现。Provider通过 `SolutionMiningWorkflow(..., trace_context_provider=provider)` 注入，不放入业务JSON。

内部底层片段提取已确认能接受Trace路径、线程号、开始与结束时间；具体可调用函数、所属模块、同步/异步方式和返回结构尚需确认。适配方应把真实底层函数封装为上述两个方法，不得虚构其已存在。

Provider负责用 `trace_path_id + function_name` 解析当前帧的真实路径、应用线程号与窗口，目标与基线分别解析。无法解析必须明确失败，不用帧号当线程号，不用URL替代本地路径，不从累计时长构造起点。

## 2. 契约对齐要求

- 不重新引入 `analysis_id`、快照导出或 `wakeup_blocking_threads`；`trace-query.schema.json` 已删除 `analysis_id`。
- 唯一阻塞线程集合使用 `blocking_threads`；完整保留线程名、cost、调度状态、优先级、mean_supply、io_file、caller等已经提供的信息，不伪造 executing_function。
- 函数事实沿用 `frame_func_info`；IO沿用 `io_file`。基线证据沿用 `comparison.baseline_context`，其结构与目标侧一致。
- 累计阻塞线程事实允许使用；不据此构造有向唤醒链。caller按已约定内核函数语义处理。
- 五态沿用 `available/empty/unsupported/not_extracted/error`，回灌时同步更新相应availability，禁止空列表覆盖执行失败。
- `TraceQuery.side`明确目标或基线；精确窗口由Provider按 `frame_key` 解析后执行，并在结果 `coverage` 中返回实际覆盖。`TraceQueryResult.source`记录提取器来源与版本。
- 正式能力名为 `io_file/function_aggregate/blocking_threads/binder_calls/thread_scheduling/render_stage`。`io/lock/thread_state/binder/frame_func_info/function`仅作旧Provider兼容别名，不应成为第二套实现。
- `empty`只有在 `coverage.complete=true` 时才是确定性空结果，否则转为 `incomplete_empty_result`；超出行预算显式标记 `coverage.truncated=true` 和 `complete=false`。

## 3. 真实能力确认表

| 项目 | 已知情况 | 适配前必须确认 |
|---|---|---|
| 片段提取 | 能指定路径、线程和时间窗口 | 真实函数签名、路径解析、异常及取消方式 |
| 线程统计 | 可提供主线程、RenderThread、阻塞线程和高负载线程 | 返回结构、单位、是否完整、跨文件去重 |
| 函数统计 | 可提供函数与时长，部分数据包含次数 | 原始切片、父子关系、次数的实际可得性 |
| IO | 可提供多文件及次数 | 是否有读写操作、耗时、完整覆盖；没有则申报不支持 |
| 编译与图形事件 | 已有部分分析证据 | 原始Trace中具体表与点位是否存在，不能从结论反造事件 |
| 基线 | 可提供基线明细 | 如何解析基线帧窗口和线程，不能复用目标时间轴 |

能力未知时向用户确认实际获取方式；能力确定不存在时标记不支持，PerfSage仍可输出明确核查建议。两者都不得用构造空数据通过验收。

## 4. 正式调用和验收

`FrameReportService` 使用注入了Provider的 `SolutionMiningWorkflow`；工作流在候选筛选、源码检索和模型调用前完成一次取证、事实回灌与重新决策。回灌事实随portfolio的 `metadata.trace_fact_overlays` 进入报告，建议和关键证据消费同一事实版本。禁止部署侧另做一条独立建议生成路径，或仅把查询结果塞入HTML展示。

接口协议测试与真实验收分开。协议测试可用Fake Provider覆盖错帧、缺返回、超时和五态；真实验收必须用内部数据与实际提取函数运行设计文档T1—T15中适用的用例。确实不支持的能力应验证其“不支持”路径，并登记未覆盖项，不能伪造成功路径宣称全部通过。

验收记录留在内部，至少能追踪真实Provider实现、帧与版本侧、查询窗口、调用状态、返回规模、回灌前后分支、证据引用及HTML对应帧。原始数据和完整证据不外发；对外反馈可使用经允许的错误码、计数和合成复现。
