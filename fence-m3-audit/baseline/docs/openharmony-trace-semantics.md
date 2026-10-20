# OpenHarmony Trace 语义与 PerfSage 提取边界

本文记录官方文档能够确认的事件语义、关联方式，以及当前实现与目标之间的差距。Android 与 OpenHarmony 可共用调度状态模型，但不能仅凭名称把两平台的 IPC、绘帧或送显事件视为同一机制。

## 输入与采集

- `hitrace --text` 输出文本，`--raw` 输出二进制；二者是容器格式，不改变事件本身的因果证明标准。当前 `.sys` 可由 PerfSage 直接解码事件，不必先转换为文本；其他二进制容器仍按其配置的转换路径处理。
- 官方 tag 中，`binder` 是内核态 Binder 通信，`rpc` 是用户态 RPC/IPC 通信，`sched` 是内核调度，`ace`/`graphic` 分别覆盖 ArkUI/图形侧。采集缺少相应 tag 时，报告只能标记证据缺失，不能推断该机制不存在。
- 同一 Trace 的时间戳须采用同一时钟口径；不同 Trace 不以原始绝对时间直接拼接。

## 用户态 HiTraceMeter

| 记录 | 可证明的事实 | 配对规则 |
| --- | --- | --- |
| `B` / `E` | 同步区间开始/结束 | 按事件头线程 ID 的栈次序闭合；`B` 中的 PID 是进程号，不是调用栈线程 ID。 |
| `S` / `F` | 异步区间开始/结束 | 按进程号、名称、异步任务 ID 配对；允许跨线程结束。名称相同而并发的任务必须用不同 ID。 |
| `C` | 某时刻的整数值 | 单点事实，不生成耗时区间。 |

API 19 及以后，记录尾部可有级别及 Tag 集合、自定义类别和键值对，例如 `B|pid|H:name|M62|key=value`、`E|pid|M62`、`S|pid|H:name|taskId|M62|category|key=value`。后续字段采用竖线追加；中间空字段保留分隔符，尾部空字段可省略。`H:[ChainId,SpanId,ParentSpanId]#name` 中的链路 ID 与打点名称须分别保留。API 19 前的异步任务 ID 可与名称以空格分隔。用户态单条打点有长度上限，未闭合、截断或配对歧义只能输出质量问题，不能补造终点。

**当前边界：** 原生 `.sys` 读取路径已剥离 `B/E/S/F` 末尾的 `|M...`、`|I...` 元数据，不再把它们混入名称或异步 cookie。文本 Trace 与 C++ lexer 的各类新格式仍需独立验证；未配对的异步 marker 是质量信息，不得据此推断原 Trace 必然缺少成对打点。

## 渲染事实，而非固定因果链

官方列出的 ArkUI 侧关键标记包括 `OnVsyncEvent`、`FlushVsync`、`UITaskScheduler::FlushTask`、`FlushLayoutTask`、`FlushRenderTask`、`Layout`、`FrameNode::RenderTask`。RS 侧包括 `RSMainThread::ProcessCommand`、`DoComposition`、`CalcOcclusion`、`ProcessSurfaceNode`、`Repaint`/`Redraw`、`RenderFrame`、`SwapBuffers`、`Commit`。这些可作为阶段候选和跨帧统计特征；只有时间重叠、线程/进程身份及明确关联证据成立时，才能把应用帧与 RS/送显事件连成同一帧。名称相邻不等于帧身份或因果关系。

当前鸿蒙帧长和帧间隔口径以应用侧完整 `OnVsyncEvent now:...` 为帧候选；同进程 `ReceiveVsync` 的 `now` 可补出 `vsyncId`。`MarshRSTransactionData transactionFlag:[pid,seq]` 与 RS `ProcessCommandUni [pid,seq]` 完全一致时，建立应用提交到 RS 接收的关联；该命令落在完整 `DoComposition` 区间内时，再记录 RS 帧范围作为证据。RS 帧不额外计为第二条受影响应用帧，也不把后续 `CommitLayers`、`PresentFence` 自动归为同一应用帧。

页面加载和列表场景还可观察 `PageRouterManager::RunPage/LoadPage`、`LoadPageSource`、`Build`、`MeasureListItem`、`OnIdle`、`List predict`、`Builder:BuildLazyItem`。其中索引、节点数、URL 等参数可用作同类操作内的差异特征，但不是单独的异常结论。

## Binder / IPC 的三种不同事实

1. **内核事件** `binder_transaction` 记录事务 ID、目标进程/线程、reply、flags 等；`binder_transaction_received` 记录接收同一事务 ID。唯一且时序成立的配对只证明发送到接收两个端点，不等于请求完成，更不等于调用线程整个 Sleep 的原因。
2. **用户态 RPC/IPC marker** 位于 `tracing_mark_write` 的 `B/E/S/F` 内容中，记录 API 调用或业务区间。其名称、链路 ID、任务 ID 应按 HiTraceMeter 语法解析，不应冒充内核 Binder 事务 ID。
3. **调度与唤醒** `sched_switch`、`sched_wakeup` 等证明线程状态和唤醒事件；与前两者联合后，仍需时间窗、线程身份和方向一致，才可展示为候选依赖。缺少明确 reply/完成事件时，不计算“完整 Binder 往返耗时”。

目前 PerfSage 已解析前述两个内核 Binder 端点并在事务 ID 唯一时配对，但尚未还原完整 Binder 调用/回复链，也未把鸿蒙用户态 RPC marker 与内核事务做可靠连接。Perfetto/SmartPerf 中看到的 `binder transaction` 长块，不能简单由发送→接收端点扩展成“服务线程执行时间”。

本地 `donghu.ftrace` 实测：解析到 710 条内核 Binder 端点事件、355 对唯一发送→接收配对、0 条配对歧义。比如事务 `12145787` 在第 14 行发送、第 20 行接收，发送 TID `8638`、接收 TID `45174`；随后第 42/45 行的 `12145788` 是 reply 方向的新事务 ID。这个结果说明端点提取在该样本可用，**不说明**完整同步调用链或接收线程执行耗时已可用。该样本第 23 行的 `H:AttachBuffer` 是用户态 `print`/`tracing_mark_write` 打点，不属于内核 `binder_transaction` 事件。

## 实施优先级与验收

1. 以官方 API 19 前后样例测试文本和 `.sys` 转换后的 `B/E/S/F/C`：名称、任务 ID、Tag、链路 ID、空字段、跨线程异步闭合与截断质量信息须一致；Python 和 C++ 路径结果一致。
2. 在真实 Trace 上分别统计内核 `binder_transaction`/`received`、用户态 `rpc` marker、调度等待及可配对率；报告只展示确有证据的区间和关联。
3. 用真实鸿蒙 Trace 检验 ArkUI→RS→送显阶段能否关联；不满足身份条件时保留独立阶段，不补造完整帧链。

## 官方来源

- [常用 Trace 使用指导](https://github.com/openharmony/docs/blob/master/zh-cn/application-dev/performance/common-trace-using-instructions.md)
- [HiTraceMeter 用户态格式与样例](https://raw.githubusercontent.com/openharmony/docs/master/zh-cn/application-dev/dfx/hitracemeter-view.md)
- [hitrace 采集参数与 tag 说明](https://github.com/openharmony/docs/blob/master/zh-cn/application-dev/dfx/hitrace.md)
- [Android 内核 Binder tracepoint 定义](https://android.googlesource.com/kernel/common/+/refs/heads/android-mainline/drivers/android/binder_trace.h)
