# 未决证据与补充资料请求

以下事项不能由本次限定版本和已核验文件给出确定结论。缺失时实现应返回候选/无法关联，不用时间最近、名称相似或行业惯例补齐。

## OpenHarmony Trace 点位来源

1. 请提供 ReceiveVsync 对应的源码仓库、目标分支/标签、实际 commit，以及 Trace 宏所在文件和调用链。R01 核对了 arkui_ace_engine 的 pipeline_ng 子树和 graphic_graphic_2d 的 render_service、render_service_base、render_service_client 子树；未在这些范围找到该字面点。没有据此声称全 OpenHarmony 仓库不存在。
2. 请提供 MarshRSTransactionData Trace 事件的发射文件、宏展开/编译选项，以及事件原始名称和 args。RSUIDirector::SendMessages 中看到了 SendCommands、FlushImplicitTransaction 和 index_ 更新，但没有证明 MarshRSTransactionData 就是该事务或该 index。
3. 请提供 OpenHarmony PresentFence_ / Fence 完成点位的生产者源码、事件字段及 fence object 生命周期。固定核查的 RS 子树没有找到该 Trace 字面点；CommitLayers 传入 releaseFence_ 不代表此 Trace 的完成事件等于该对象。
4. 请提供当前 Trace 的完整性元数据：丢事件计数、丢弃策略、缓冲区边界、跟踪时钟域/校准、进程启动代际、TID/PID 重用处理。缺少完整性保证时，“事件不存在”不能作为未绘制、未提交或未送显的证据。
5. 请提供实际 CompThread trace 的 TID/线程名映射，以及该线程对应 RS hardware handler 的证据。固定源码确认任务提交到 RSHardwareThread handler，但没有在已核文件中把产品 Trace 线程名 CompThread 绑定到此 handler。

## AOSP app 到 SurfaceFlinger

1. 本次固定源码中的 CanvasContext 调用 native_window_set_frame_timeline_info 并传 frameNumber/vsyncId；同一固定版本的 Surface dispatch 将其转入 Surface::setFrameTimelineInfo，核验到的实现返回 BAD_VALUE，注释称该接口不再由 ISurfaceComposer 支持。请提供目标设备具体 native window/Surface 实现、返回码或实际交易字段，确定帧元数据是否有别的下游通路。
2. 请提供一次真实 Trace 中 producer Surface/BufferQueue 的稳定标识、queue generation、成功 queueBuffer frameNumber、slot/GraphicBuffer generation、SurfaceControl generation、SF Layer ID 和 acquired buffer 对应字段。slot 与 GraphicBuffer 存储可能重用，单个 slot/句柄不够。
3. 请提供 Fence 事件的同步对象稳定身份（例如同一 sync timeline 的对象名/上下文和 point sequence）、producer/consumer 方向、关联的 buffer/layer/display 与信号时间。fd 会在进程内复用，不能作持久身份。
4. 请提供 display pacesetter VSyncId 与 app FrameTimelineVsyncId 的可核验映射字段/源码。单独的两个 vsyncId 数值不证明相等或同帧。

## 卓易通 / 商业鸿蒙桥

1. 请提供真实目标应用到兼容层的边界事件：来源应用进程生命周期、AOSP FrameTimeline ID、Buffer 或 Transaction ID，以及宿主接收侧持有的 ID。
2. 请提供兼容层是否复制、转码、缓存、丢弃或复用旧应用 Buffer 的实测记录。公开 OpenHarmony 代码不能证明商业兼容实现。
3. 请提供宿主合成层 ID、屏幕 ID、RS vsyncId 和 Fence identity 的同一 Trace 关联事实。不能把宿主壳应用的绘制当成目标应用的绘制。

## 取证语义和结论边界

- 判定“应用未绘制”：需有覆盖该帧及 Trace 完整性的正向证据，例如完整调度/跳过原因或显式 draw 结果。只有 doFrame 且没有 DrawFrames，不能判未绘制。
- 判定“绘制但未提交”：需证明确实进入 draw 分支并完成它，同时提交观测覆盖同一 Surface / queue / frame 且完整。DrawFrames 名称、context.draw 源码分支或缺失 queue 事件单独都不充分。
- 判定“已提交但未送显”：需成功 queue、消费者 acquire/latch 或层提交事实，以及完整的目标 display/output/present 事实。commit/composite marker 或提交至 BufferQueue 不等于面板已呈现。
- postAndWait 是 UI 对 RenderThread 条件变量的同步边界。早唤醒分支在 context.draw 前返回；另一个分支在 draw 后返回。它不直接测量 GPU 或显示等待。CanvasContext::waitOnFences 使用的是 future.get()，源码函数名也不能独自证明这些是硬件 Fence。
- syncFrameState、ProcessCommandUni、CommitLayers、Fence wait 各自是可测阶段，不直接说明根因。若需判断调度、锁、IO、GPU 或下游阻塞，应有相应运行时等待/状态事实。
- 当前帧开始前以及上一帧之后的工作可以被收录为 [previous_end,current_start) 内的观测区间。只有任务父 ID、明确消息/队列、FrameTimeline/事务键等显式因果证据才能归因当前帧；同一 CPU、相邻时间或在 doFrame 前执行不充分。
- UI 与 RenderThread 构成一帧时，墙钟覆盖区间取并行阶段的区间并集或关键路径端点，不把 postAndWait 与 DrawFrames 重叠部分重复累加。外部阻塞仍可用明确 wait/fence/调度状态作为补充解释，但不得重复记账或覆盖原首条根因。

## 版本差异解释

AOSP 可在应用与 HWUI RenderThread 两端观察到相同 FrameTimeline vsyncId。OpenHarmony 固定源码把应用事务按发送 PID/index 管理，并在独立的 RS frameCount/vsyncId 时钟中做渲染与硬件提交。两边不是同一帧内算法或同一个身份空间；新增/异步 RS 阶段可以是待验证的差异因素，不能用“机制相似”抹平。现有提案不声称任一版本性能更好。
