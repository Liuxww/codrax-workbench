# R01 更新链路与身份边界

图中 E-* 引用 mechanisms-addendum.json。实线代表固定 commit 的源码调用/数据传递；虚线代表跨进程/Trace/设备关系尚未由源码和运行事实共同证明。源码关系不等于 Trace 中可观察的关联。

## AOSP 16

```mermaid
flowchart LR
  VS["VsyncEventData preferred timeline"] --> DF["Choreographer doFrame(vsyncId)<br/>E-A01, E-A01b, E-A01c"]
  DF --> CB["doCallbacks 执行全部到期 callback<br/>E-A02a"]
  CB --> VRI["ViewRootImpl traversal / ThreadedRenderer.draw<br/>E-A02, E-A02b, E-A03, E-A03b"]
  VRI --> RT["HardwareRenderer → JNI copies to DrawFrameTask FrameInfo → RenderProxy / DrawFrameTask.postAndWait / DrawFrames<br/>E-A03c, E-A03d, E-A03e, E-A03g, E-A03h, E-A03f, E-A04e, E-A04, E-A04b"]
  RT -. "postAndWait 可在 context.draw 前解除；不代表 draw/GPU 完成" .-> DC["CanvasContext draw / swapBuffers"]
  VRI --> BBQ["有效 SurfaceControl 下创建 BLAST 并 transferFrom Surface<br/>E-A11, E-A11b"]
  BBQ --> JAPI["BLASTBufferQueue.createSurface / createSurfaceWithHandle<br/>E-A11c"]
  JAPI --> JNI["nativeGetSurface → queue.getSurface → Java Surface wrapper<br/>E-A11d, E-A12c"]
  VRI --> THR["ThreadedRenderer.initializeIfNeeded / updateSurface<br/>E-A11g, E-A11h"]
  THR --> HRSURF["HardwareRenderer.setSurface → JNI fromSurface → RenderProxy.setSurface → CanvasContext.setSurface<br/>E-A11i, E-A11j, E-A11k, E-A11m"]
  DC --> FN["CanvasContext.getFrameNumber → ANativeWindow_getNextFrameId<br/>E-A05b, E-A06f"]
  FN --> SURFN["同一 native Surface 的 GET_NEXT_FRAME_ID → mNextFrameNumber<br/>E-A06g, E-A06h, E-A06i"]
  SURFN -. "Surface::connect / queueBuffer 更新自同一 producer 的 nextFrameNumber；仅在同一队列生命周期内成立" .-> BQID["BufferQueueProducer next/current frame number<br/>E-A06j, E-A06k, E-A06l, E-A07, E-A07c, E-A07d"]
  DC --> SET["CanvasContext frameTimelineInfo(frameNumber, vsyncId) marker 与 setter 调用<br/>E-A05c"]
  SET --> NATIVE["native_window_set_frame_timeline_info → window.perform<br/>E-A06c"]
  NATIVE --> SURFHOOK["Surface hook_perform → Surface::perform<br/>E-A06d, E-A06e"]
  SURFHOOK --> DISP["Surface::perform dispatch setter operation<br/>E-A06a"]
  JNI --> OV["getSurface 返回 BBQSurface；子类覆写 setFrameTimelineInfo<br/>E-A12, E-A12b, E-A12c"]
  DISP -. "Surface 基类默认实现 BAD_VALUE；不能外推覆写类" .-> BASE["Surface::setFrameTimelineInfo<br/>E-A06b"]
  DISP --> OV
  OV --> PENDING["BLAST trace 并暂存 (queue frameNumber, vsyncId)<br/>E-A13"]
  BQID --> BQC["BufferQueueConsumer.acquireBuffer；shared-buffer 可重交旧 GraphicBuffer<br/>E-A08"]
  BQC --> MATCH["BLAST 仅在 acquired BufferItem.frameNumber 精确命中时注入 timeline<br/>E-A14"]
  BQC --> MATCH["BLAST 仅在 acquired BufferItem.frameNumber 精确命中时注入 timeline<br/>E-A14"]
  PENDING --> MATCH
  MATCH --> TX["同一 Transaction 携带 buffer、frameNumber/producerId 和 timeline info<br/>E-A15, E-A16, E-A16b"]
  TX --> SF["SurfaceFlinger 将 transaction FrameTimelineInfo 传入 layer 更新<br/>E-A17"]
  BQC --> SF
  SF --> L["Layer 保存 frameNumber / latchedVsyncId 并建立 SurfaceFrame<br/>E-A18"]
  L -. "需 layer/producer/buffer 的 Trace 关联事实" .-> COMP["SurfaceFlinger composite(pacesetter VsyncId) / present<br/>E-A09, E-A09b"]
  COMP -. "缺稳定 fence timeline/point 和 display 关联时 unresolved" .-> F["Fence wait / signal observation<br/>E-A10"]
```

### AOSP 关联与缺失处理

- doFrame 的 preferred FrameTimeline vsyncId 写入 FrameInfo，VRI traversal 将 FrameInfo 交给 HWUI；DrawFrameTask 再从 FrameInfo 读取同 ID。`doCallbacks` 会执行抽取出的多条 callback；每个 VRI 持有自己的 surface/renderer，因此相同 ID 的多条绘制记录是合法 cohort 成员，不按唯一对唯一匹配。
- 最小帧 cohort 键为 `(trace_epoch, process_lifetime, numeric_vsyncId)`。按窗口/renderer 细分需真实的 surface/window/context 身份；缺少时保留 cohort，不猜配。相同采集记录只有在同一稳定 event_record_id 下才可确认为重复；无此 ID 时保留多条事实。
- BLAST 路径只在有效 SurfaceControl 下建立；相同 SC 更新已有 BLAST，替换时销毁再建。CanvasContext 仅在 native surface 存在且 vsyncId 有效时设置元数据，并从同一 bound Surface 读取 queue-local nextFrameNumber。该数由 Surface 从成功 connect/queue 的 QueueBufferOutput 初始化和推进；BufferQueueProducer 将当前数写入 BufferItem。Surface 替换或 swap 后 CanvasContext 清除缓存，因此匹配必须限定在同一 Surface/队列生命周期。普通 Surface 基方法返回 BAD_VALUE；BBQSurface override 在 queue 销毁后返回 DEAD_OBJECT，活跃路径将 tuple 暂存。setter 调用或返回 OK 仍不证明已被 SF 消费。
- BLAST 只在 BufferItem frameNumber 与 pending tuple frameNumber 完全相同时将 FrameTimelineInfo 放入 buffer transaction；较旧 tuple 可被丢弃。若 transaction 本次 apply 被延迟，BLAST 使用 buffer barrier。BufferQueue frame number 是 producer/queue 局部；slot/name/GraphicBuffer handle 单独不足以判断新内容或旧内容复用。
- SurfaceFlinger layer `setBuffer` 接受 transaction frameTimelineInfo、buffer producerId/frameNumber，保存 latchedVsyncId 并建立 SurfaceFrame。SF composite 使用 pacesetter VsyncId；没有明确帧映射字段时它不等于 app vsyncId。
- CanvasContext `frameTimelineInfo` 与 BLAST setter trace 可暴露 frameNumber/vsyncId；这证明元数据配对尝试，不证明 BufferQueue enqueue 成功。只有稳定 producer/queue 或同一 Surface 生命周期身份存在时，才可用 queue-local frameNumber 跨窗口区分；否则保留同 vsyncId cohort 并让成员分配 unresolved。queue、transaction、SF FrameTimeline 与 Fence 的运行时事件取决于采集类别及设备版本。Fence fd 会复用；没有同步对象 timeline/point、方向和 layer/display/frame 身份时不反向归因。
- 反向窗口查询先读取窗口前的上下文，沿精确 queue/layer/buffer/transaction bridge 回溯。窗口前的 app interval 可以被关联，但不能只因它是最近一个先前帧就认领。所有事件计算使用统一 Trace 时钟下的半开区间。

## OpenHarmony 6.0

```mermaid
flowchart LR
  APP["ArkUI FlushTask / layout & render refresh<br/>E-O01"] --> SEND["RSUIDirector SendMessages / FlushImplicitTransaction / index<br/>E-O02"]
  SEND -. "MarshRSTransactionData 发射宏和 Trace 参数未在固定源码定位" .-> M["device-format MarshRSTransactionData [pid,index]<br/>现有解析候选"]
  M -. "只有完整 PID/index + 进程生命周期可做候选桥" .-> UN["RSUnmarshalThread 异步 ParseTransactionData<br/>E-O03"]
  UN --> DATA["RSTransactionData command parse / pid / index<br/>E-O04"]
  DATA --> PICK["RSMainThread per-PID index select/cache/wait/skip<br/>E-O05"]
  PICK --> CMD["ProcessCommandUni marker after selection; selected commands processed next<br/>E-O06"]
  RV["ReceiveVsync Trace marker; emitter/args not located"] -. "candidate callback relation unverified" .-> ON["RSMainThread::OnVsync(frameCount) sets HGM VsyncId<br/>E-O07"]
  ON --> RENDER["RSMainThread::Render passes HGM vsyncId<br/>E-O08"]
  RENDER --> OUT["per-screen processor / adapter chooses Output<br/>E-O09, E-O10"]
  OUT --> POST["PostDelayTask → handler PostTask(delayTime, priority)<br/>E-O14"]
  POST -. "same async task identity/enqueue-start facts needed to measure queue wait" .-> HT["hardware-thread task emits CommitLayers(rate, now, vsyncId, size, names)<br/>E-O11, E-O12"]
  HT --> REP["valid output and !shouldDropFrame → Repaint; ReleaseLayers(releaseFence_)<br/>E-O13"]
  REP -. "PresentFence_ emitter / stable completion identity absent" .-> F["Fence completion unresolved"]
  HT -. "hardware handler is sourced; product CompThread label is not mapped" .-> CT["CompThread mapping unknown"]
```

### OpenHarmony 关联与缺失处理

- `FlushTask` 组织 UI 刷新；`SendMessages` 触发 FlushImplicitTransaction 并更新 index，但源码没有把它证明为 MarshRSTransactionData 事件的生产者。发送端 marker 到 RS 的桥仍依赖设备格式 [pid,index] 和运行时精确 tuple。
- RSUnmarshalThread 把 Parcel parse 放入 task；RSTransactionData 解析命令与 pid/index。ProcessCommandUni 在主线程检查每 PID lastIndex、缓存/等待/跳号后消费已解析对象；marker 里的 flags 可有零组或多组 tuple。线程 TID 可随异步投递变化，不是身份键。
- RS OnVsync 接收 `timestamp` 和 `frameCount`，设定 HGM vsyncId；Render 将 HGM ID 写入 render params。源码 callback 不是 H:ReceiveVsync trace emitter。Trace 的 now/expectedEnd 单位和时钟域未从 emitter 源码验证。
- Adapter 按 `screenInfo.id` 选择 Output；PhysicalScreenProcessor.PostProcess 调 CommitLayers；CommitLayers 进入 hardware thread task。源结构允许多个 output 在同 RS vsync cohort 中形成多个 CommitLayers。marker 没有 screenId 时不把不同事件折叠为唯一 commit。
- CommitLayers marker 位于异步 lambda 内；PostDelayTask 使用 handler PostTask。marker 的 `now` 是 param.frameTimestamp，但本轮没有核验 Trace 数值单位/时钟域。只测两阶段之间时间差，不称 hardware queue delay，除非 enqueue/start 共享稳定 task 身份。
- Repaint 受 output validity、screen state 和 shouldDropFrame 条件影响。ReleaseLayers 使用 releaseFence_ 不证明 Trace PresentFence_ 对应它或已 signal。RSHardwareThread 执行线程可从 Trace TID/进程轨道观察；名称 CompThread 的对应仍需产品运行时映射。

## 卓易通边界

```mermaid
flowchart LR
  APP["真实目标应用：AOSP app/HWUI"] -. "兼容层 buffer/transaction/vsync bridge 未知" .-> BRIDGE["卓易通兼容层"] -. "宿主 layer/output/fence bridge 未知" .-> HOST["鸿蒙桌面/宿主 OpenHarmony RS"]
  HOST --> RS["RS output / CommitLayers / Fence facts"]
```

真实目标应用只映射至 AOSP app/HWUI；桌面或宿主壳应用只映射宿主侧。公开 OpenHarmony 源码不证明商业鸿蒙或卓易通内部兼容层。

## 搜索范围

此处范围与 source-manifest.json、remaining-gaps.md 一致：AOSP 只对 manifest 列出的 frameworks/base 与 frameworks/native 文件做定向检索；OH 的 4 个点位拼写只在固定 arkui_ace_engine 与 graphic_graphic_2d 的全部 tracked 文件做大小写不敏感搜索。未核验的其他仓库不写成全系统不存在。


