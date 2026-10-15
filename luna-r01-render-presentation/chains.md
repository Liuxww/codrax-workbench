# 源码链路与身份边界

图中 E-* 指向 mechanisms.json 的源码证据。实线表示固定源码支持的调用或数据传递；虚线表示仅凭公开源码/当前 Trace 字段尚不能确认的运行时身份桥。时间邻近不作为关联键。

## AOSP 16

```mermaid
flowchart LR
  C["Choreographer doFrame(vsyncId)<br/>E-A01"] --> V["ViewRootImpl scheduleTraversals / doTraversal<br/>E-A02"]
  V --> UI["ThreadedRenderer.syncAndDrawFrame<br/>E-A03"]
  UI --> RT["DrawFrameTask.run / DrawFrames(vsyncId)<br/>E-A04"]
  UI -. "postAndWait 条件变量可提前解除；不是 draw/GPU 完成" .-> RT
  RT --> D["CanvasContext.draw；可能走 skip 分支<br/>E-A05"]
  D --> SW["RenderPipeline.swapBuffers；附带 frameNumber/vsyncId 元数据调用<br/>E-A05"]
  SW -. "Surface::setFrameTimelineInfo 默认返回 BAD_VALUE；需设备路径/成功状态" .-> Q["Surface / BufferQueueProducer.queueBuffer<br/>队列局部 frameNumber E-A06"]
  Q --> AC["BufferQueueConsumer.acquireBuffer<br/>E-A07"]
  AC -. "需 layer、buffer 身份和 display 作用域的运行时边" .-> SF["SurfaceFlinger commit/composite(vsyncId)<br/>CompositionEngine.present E-A08"]
  SF -. "需同一个 Fence timeline/seq 或其他显式关联键" .-> F["Fence wait / signal time<br/>E-A09"]
```

### 关联和缺失处理

- doFrame ↔ DrawFrames：使用同一 Trace epoch、应用进程生命周期和完整 FrameTimeline vsyncId；UI/RenderThread TID 不同是预期情况。要求同一键唯一命中。ID 相同但多个候选、重复进程生命周期或 Trace 不完整时输出歧义/无法关联。不要对不同 ID 做最近时间匹配。
- ThreadedRenderer 到 RenderThread：同步任务进入 RT 队列。postAndWait 的 UI 区间是等待/同步阶段的实测跨度；canUnblockUiThread 为真时，在 context.draw() 前即可唤醒 UI。它不等于 RT 整段耗时、GPU wait 或 Fence signal。
- context.draw() 可能被跳过；DrawFrames 的名字及完整 span 不足以单独证明 draw 分支执行。swapBuffers 调用、成功 queueBuffer 和 SF acquire/composition 也必须各有正向事实。
- CanvasContext 的 frameNumber、BufferQueue 的 mFrameCounter、SurfaceControl generation、SF pacesetter VSyncId、Fence fd 都是不同身份域。固定源码中的 Surface setFrameTimelineInfo 默认实现返回 BAD_VALUE，不能用 API 调用点推定 ID 下游连续。
- BufferQueue 可重用 slot/GraphicBuffer；shared-buffer acquire 分支会用旧 Buffer 构造非新排队的 BufferItem。多个合成周期可消费/显示旧 Buffer，不得据此复制成多个新应用绘制帧。
- Fence fd 是进程本地描述符，不是可跨进程长期保存的标识。必须有 Fence timeline + sequence/内核稳定 token 以及 layer/display/frame 键；否则 Fence 端点只作为观测到的等待/时间，不反推某个应用帧。
- SF commit / composite 的 trace VSyncId 是 pacesetter FrameTarget 身份。没有公开源码或原始 Trace 明示映射时，不等同应用 FrameTimeline vsyncId。

## OpenHarmony 6.0

```mermaid
flowchart LR
  UI["ArkUI UITaskScheduler FlushTask<br/>FlushLayoutTask / FlushRenderTask E-O01"] --> SEND["RSUIDirector SendCommands / FlushImplicitTransaction<br/>记录 transaction index E-O02"]
  SEND -. "Trace/IPC 需保留发送进程生命周期与完整事务 tuple" .-> UN["RSUnmarshalThread::RecvParcel / ParseTransactionData<br/>FFRT 异步解析 E-O03"]
  UN --> DATA["RSTransactionData(pid,index)<br/>已解析命令对象 E-O04"]
  DATA --> CMD["RSMainThread::ProcessCommandUni<br/>transactionFlags 可含多组 [pid,index] E-O05"]
  VS["RSMainThread::OnVsync(frameCount)<br/>vsyncId 与 HGM 同步 E-O06"] --> RENDER["RSMainThread::Render / RS render params<br/>传 vsyncId E-O07"]
  CMD -. "仅同一主线程/同一消费周期的明确事实可连接；缓存、等待、跳号会延后" .-> RENDER
  RENDER --> UNI["RSUniRenderThread / ComposerAdapter::CommitLayers<br/>E-O08"]
  UNI --> HW["RSHardwareThread 延迟任务<br/>CommitLayers(rate,now,vsyncId,size,surfaces) E-O09"]
  HW --> REP["有效且未 drop 时 HDI Repaint；ReleaseLayers(releaseFence_)<br/>E-O09"]
  REP -. "缺少 Fence 完成事件的同一稳定 Fence 身份" .-> F["Fence / Present 完成：无法关联"]
  RECEIVE["ReceiveVsync Trace 发射点未在核验窄范围定位"] -. "需 trace emitter 源码和原始字段" .-> VS
```

### 关联和缺失处理

- ArkUI 的 FlushTask 在 UI 线程执行布局和渲染刷新，但该函数没有被核验为含唯一应用帧号的 Trace 点。其先后邻近 SendCommands 不足以证明同帧。
- 发送/接收事务至少以 Trace epoch + 发送进程生命周期 + PID + index 为键。源码按 PID 跟踪 lastIndex，选择下一个连续 index；输入可以等待、被缓存、跳过或按条件延到后续 VSync。ProcessCommandUni 的 flags 可有零组或多组 [pid,index]；不是一个全局 transactionId，也不是一帧一事务。
- RSTransactionData::UnmarshallingCommand 负责从 Parcel 读命令类型/对象和尾部 pid/index；RSUnmarshalThread::RecvParcel 在 FFRT 任务中 ParseTransactionData 并按 sending PID 缓存。ProcessCommandUni 位于主线程选择并消费已解析事务阶段，不能把它解释为反序列化耗时。
- RS 内部帧：固定源码从 OnVsync(frameCount) 设置 HGM 的 VSyncId，Render 构造渲染参数；硬件路径捕获刷新参数到任务 lambda，随后通过 PostDelayTask 调度。相同作用域内精确匹配 vsyncId 可关联 RS 阶段；CommitLayers 仍不是 Fence signal 或面板实际扫描完成。
- CommitLayers 有 shouldDropFrame / 输出设备有效性分支。Trace marker 出现不能证明 Repaint 执行。还要核对 Repaint/输出事实、Layer 与 buffer 代际、Fence 完成身份。
- 源码中的 MarshRSTransactionData 与 ReceiveVsync Trace 字面点未找到发射源；本图不把名称相似或时间相邻当作桥接。

## 卓易通边界

```mermaid
flowchart LR
  APP["真实目标应用：按 AOSP app draw / HWUI 机制研究"] -. "兼容层桥接键、Buffer/事务传递和身份映射均待真实数据验证" .-> HOST["卓易通桌面/宿主送显：按 OpenHarmony RS 机制研究"]
  HOST --> RS["RS Main / Render / CommitLayers / Fence"]
```

桌面、宿主或壳应用只作为宿主侧送显对象；不替代真实目标应用。公开 OpenHarmony 源码不证明商业兼容实现或卓易通桌面内部实现。
