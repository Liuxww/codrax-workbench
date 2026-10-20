# 流水线续查：VSync 交付、启动首内容与框架交接

状态：2026-10-17，仅固定公开源码核对和设计更新，未实现、未构建、未做设备验证。
承接 [优先级审查](render-pipeline-source-audit.md)，不改变阶段选择、既有首条根因、统计或 ABI。
本轮按 P0 的显示机会，P1 的启动／框架交接，P2 的网页阶段发射顺序核对。

## 1. 来源与核对程度

| 来源 | 固定提交 | 新核对范围 |
| --- | --- | --- |
| OH graphic_2d | `0fa4396a14a9717472a45ca45f184338760f720a` | VSync generator／distributor／callback listener、HGM 周期策略、构建依赖、RS 首内容通知与 IPC |
| OH ArkUI | `36e564869291f147d2675c1098dae483eca47ba5` | RosenWindow、PipelineContext、SCB WindowScene／WindowPattern |
| OH window_manager | `3d609461bd21e7f3ca13128dc8ffc7e91e02699a` | WindowSceneSessionImpl、Session、SceneSessionManager 的通知路径 |
| OH ability_runtime | `cd6063a90b273f4364a97ade0e306596e7d2042b` | scene_board/UIAbilityLifecycleManager、首帧观察者 |
| RNOH | `c30634fcb16be57ea2045065bac4078f1119cf60` | OHReactMarkerListener、NAPI 初始化注册、UITicker／NativeVsyncHandle |
| OH Flutter Engine | `390e77283b80eb2708e0bb56d076fa9942727c29` | Surface 工厂、显示窗口、ExternalTexture 输入、预热与首帧回调 |
| [OH chromium_third_party](https://gitcode.com/openharmony-tpc/chromium_third_party/tree/9479d8cd8a815d97f8cca91441b913ad84aa60f0)，132_trunk | `9479d8cd8a815d97f8cca91441b913ad84aa60f0` | Blink 的 Document、LocalFrameView、WidgetBase、WebFrameWidgetImpl、LayerTreeView、Trace header |
| AOSP frameworks/base | `99b01a65cc4c104933788b3143285ab6bae65827` | 复读 ActivityMetricsLogger 的已可见取消、windows drawn、fully drawn 分支 |

其余公开来源链接沿用 [源码链](public-execution-source-map.md) 和各框架专项文档。
新 Blink 参考来自独立第三方仓库；与前轮 Chromium src 同为 132 分支，不等于已验证二者为同一发布构建。
引用均以提交固定，设备映射另记。选定原文、摘要、失败与修正尝试保存在
`outputs/pipeline-continuation-20261017/`，不提交上游大仓库或真实 Trace。
以下只指相关函数、发射与交接分支已核对，不表示所有软件路径已审查。

## 2. P0：OH 显示机会先拆成产生、交付与执行

### Generator 与 HGM：请求／策略不是物理显示

graphic_2d 下 `rosen/modules/composer/vsync/src/vsync_generator.cpp:159–165`
发出 `GenerateVsyncCount:<n>, period:<p>, currRefreshRate_:<r>, vsyncMode_:<m>`，
其中 n 是本次 listeners.size()，不是累计 VSync 帧号。随后逐 listener 调用 OnVSyncEvent。
同文件 UpdateMode():701 起更新 period、phase、referenceTime；ChangeGeneratorRefreshRateModel():833 起
接收 listener 的帧率和相位，不能把一份 Trace 全程按一个固定周期重建显示机会。

`rosen/modules/hyper_graphic_manager/core/frame_rate_manager/hgm_vsync_generator_controller.cpp:78–121`
在切换时发出 `HgmVSyncGeneratorController::ChangeGeneratorRate controllerRate: ..., appOffset: ..., nextVSyncTargetTime =...`，
并把 app listener 相位及帧率交给 generator；同函数还存在不改 controllerRate 但更新相位／模型的分支。
缺该命名点位不能证明相位或应用帧率未变化。
`hgm_frame_rate_manager.cpp:277–313` 的 pending rate 还受切换生效的 vsyncCount 条件控制。
`FrameRateReport: RS(...) = ..., APP(...) = ...` 是报告策略数据；APP 项可使用 UNI_APP_PID，
不能当作某个真实应用 PID 每次获准显示的完整列表。

### Distributor：连接可被分频、跳过或覆盖旧消息

`rosen/modules/composer/vsync/src/vsync_distributor.cpp` 已核对：

| 点位／位置 | 实际含义 | 准入限制 |
| --- | --- | --- |
| `SendVsyncTo conn: ..., now:..., refreshRate:...`，:200–216 | 向该连接发送三个 int64：timestamp、period、vsyncCount；发送 EAGAIN 时移除最早消息重发 | point 表示一次发送尝试；不保证接收、执行或对应物理呈现成功 |
| `CollectConnections name:..., proxyPid:..., highPriorityState_:..., highPriorityRate_:..., rate_:..., timestamp:..., vsyncCount:...`，:1038–1090 | LTPS 路径按请求／rate／计数余数筛连接；另有 LTPO 路径 | rate_ 等字段不能脱离当前模式或请求状态解释；未交付给该连接不一概算应用丢帧 |
| `conn name=..., do not post this vsync(curtime=...)`，:917–927 | DVSync 跳过检查后，仍按连接的可交付时间决定是否投递 | 未投递原因必须区分策略、请求条件和证据缺失 |
| `VSync-<name>`，:861 | CountTrace 发射的计数 | 不画同步栈，不以其值代替 vsyncId／图层帧号 |

ConnectionsPostEvent():899–929 会把 generator period 按连接 refreshRate 或 LTPS highPriorityRate
改成 actualPeriod；DVSyncCheckSkipAndUpdateTs 还可修改 timestamp／跳过该次交付。
因此 panel 周期、generator 周期、连接收到周期与应用期望节奏是不同事实。

### Receiver：ReceiveVsync 的 expectedEnd 不是硬件 deadline

`rosen/modules/composer/vsync/src/vsync_callback_listener.cpp:75–100` 循环读取直到无数据，
只保留最新一组消息；dataCount 是累计读取的字节数，不是当前这一个回调的帧数。
OnReadable():33–65 在 RS_ENABLE_DVSYNC_2 下还可经过 DVSyncDelay::ToDelay 才处理。

HandleVsyncCallbacks():103–146 发出：

```text
ReceiveVsync name:<connection> dataCount: <bytes>bytes now: <timestamp>
expectedEnd: <value> vsyncId: <id>, fd:<fd>
```

名称中的 now 是消息 timestamp，不是该 slice 的进入时间。
callbackWithId 接收同一 data[2]；无 ID 的 callback 只传 timestamp。
CalculateExpectedEndLocked():148–162 通常取 now＋period；name 为 rs 时再加一个 period 并减去所选实现的 5 ms。
非法输入可返回 0。这是接收层计算的值，不能改名当作硬件实际呈现或每个应用统一的截止时间。
`vsync_receiver.cpp:224–251` 的 `VSyncReceiver:period:... timeStamp:... isThreadShared:...`
来自一次 getter 调用，并区分共享／非共享数据；出现该点不代表正交付了新 VSync。

### ArkUI：实际 UI 工作、Idle 预算与恢复回调分开

ArkUI `frameworks/core/components_ng/render/adapter/rosen_window.cpp:48–90` 的回调可直接在 UI 线程执行，
也可投名为 ArkUIRosenWindowVsync 的任务；消息回调和 UI 执行不必同线程、同时开始。
PipelineContext::FlushVsync() 在 `frameworks/core/pipeline_ng/pipeline_context.cpp:738–778` 发出
`UIVsyncTask[timestamp:...][vsyncID:...][instanceID:...]`，然后执行动画、输入、build／任务和消息提交。
这些字段用于同来源和实例的交付关联，不直接等同 RS 的任意同号或物理显示周期。

RosenWindow:65–78 在 OnVsync 工作之后计算名为 deadline 的值，DVSync 分支可调整它，
随后传给 pipeline->OnIdle。其 `timeStampNanos is ..., ts is ..., refreshPeriod is: ..., frameBufferCount is ..., deadline is ...`
描述后续 Idle 预算，不能作为前述绘制已经错过显示的直接证明。

同文件:188–213 的 VSYNC_TIMEOUT_CHECK 恢复任务会以当前时间和 UINT64_MAX 模拟回调；
PipelineContext:766、6019–6046 对该值跳过部分正常分发并 RequestFrame。
故 UINT64_MAX 是恢复标记，不是一个很大的真实 VSync ID，不能作回绕、相邻帧或丢帧数计算。

### DVSync 的公开边界

所选 graphic_2d 的 graphic_config.gni:154–177 与 composer/vsync/BUILD.gn:65–72、149–157
分别设置特性／宏并引用 `$graphic_2d_ext_root/dvsync/dvsync_2` 和外部 libdvsync。
公开 distributor／generator 中已核对预执行、切换、跳过、延期和调用边界，
但本轮取得的固定仓库不含所引用扩展的完整实现。不能把 RS_ENABLE_DVSYNC 与 RS_ENABLE_DVSYNC_2 当同一开关。
这属于“对应扩展来源尚未取得”，不是已经证明所有公开站点都没有源码。
扩展内部的预测、延期和硬件截止策略仍需要对应版本源码或真实设备可观测证据。

## 3. P1：OH 启动首内容已追到 session 与 AbilityRecord

```mermaid
flowchart LR
  P[RS Prepare判定首帧可绘制] --> N[按RS node通知BufferAvailable]
  N --> I[异步IPC回调]
  I --> S[SCB按session更新BufferAvailable]
  S --> W[窗口管理按persistentId通知]
  W --> A[AbilityManager按session查AbilityRecord]
  A --> O[首帧状态观察者]
  S --> T[后续起始窗处理与SCB更新]
  T --> R[相关图层提交及真实呈现仍需关联]
```

实线为核对的控制路线，不代表每条 IPC 的完整身份都已发射到 Trace。

1. graphic_2d 的 `rosen/modules/render_service/core/pipeline/main_thread/rs_uni_render_visitor.cpp:1261–1263`
   在 Prepare 中收集 IsUIBufferAvailable 节点；:871、3579–3589 调用 NotifyUIBufferAvailable。
   `render_service_base/src/pipeline/rs_surface_render_node.cpp:87–113、644–648` 检查节点／子树首帧可绘制，
   不是等待目标显示 Fence。不能仅凭函数含 Buffer 就判为自绘像素 Buffer 的消费；ArkUI 节点内容也可满足该条件。
2. 同文件:1721–1734 发出 `RSSurfaceRenderNode::NotifyUIBufferAvailable id:... bufferAvailable:... waitUifirst:...`；
   已通知或等待 UiFirst 首帧可直接返回。实际发送前另有 `NotifyUIBufferAvailable done. id:...`。
   外层点位出现不等于此次必然发送了 callback。
3. `render_service_base/src/ipc_callbacks/buffer_available_callback_proxy.cpp:31–49` 用 TF_ASYNC 发 ON_BUFFER_AVAILABLE；
   stub 按 code 调用回调。该消息不自行附上 nodeId／Buffer sequence，跨进程需真实 Binder／注册对象关系。
4. `render_service_client/core/ui/rs_surface_node.cpp:435–462` 以 node ID 注册 listener，收到后标记 bufferAvailable 并调用实际 callback。
   ArkUI `frameworks/core/components_ng/pattern/window_scene/scene/window_scene.cpp:42–79`
   发出 `BufferAvailableCallback[id:<persistentId>]`；只在 session 尚未标记可用时更新并通知 SceneSessionManager。
   nodeId、SCB FrameNode ID 与 persistentId 是三种身份，需生命周期和真实注册映射。
5. window_manager 的 `window_scene/session_manager/src/scene_session_manager.cpp:9138–9182`
   按 persistentId 查 SceneSession／AbilityInfo，投任务调用 AbilityManagerClient::CompleteFirstFrameDrawing。
   这里的日志和 PostTask 标签不是本文件明确发出的同名 Trace，不能把函数／任务名直接当 B/E 点位。
6. ability_runtime 的 `services/abilitymgr/src/scene_board/ui_ability_lifecycle_manager.cpp:3635–3650`
   按 sessionId 找 AbilityRecord，置首帧状态并通知观察者；
   `services/abilitymgr/src/ability_first_frame_state_observer_manager.cpp:114–135`
   填 bundle、module、ability、appIndex、coldStart。观察者信息本身不是显示帧 ID 或物理 signal 时间。

另核对 WindowSceneSessionImpl::NotifyDrawingCompleted→Session::DrawingCompleted→生命周期 listener，
这条分支不能仅凭“DrawingCompleted”名称与前述 BufferAvailable 通知合并。
WindowScene::BufferAvailableCallback():386 起还可因窗口尺寸／Surface 状态退出或继续起始窗动画；
首次内容可绘制、开始移除起始窗、动画结束、相关应用内容呈现分别保留。

这次补清了此前笼统列为“SCB／首帧 IPC 缺口”的主要公开路径；
尚未证明某台设备 callback 对应哪个提交／呈现。session 可被复用，已有内容也可不再次触发首次通知，
不能以回调缺失判断启动失败，也不能用回调排队延迟替换应用绘制耗时。

### UiFirst：首内容可被子线程缓存完成阻挡

graphic_2d 的 `rosen/modules/render_service/core/feature/uifirst/rs_uifirst_manager.cpp:1323–1332`
发现起始窗时调用 NotifyUIStartingWindow；:311–329 将主窗口节点的 waitUifirstFirstFrame 置位，
这与 NotifyUIBufferAvailable 的早退条件直接相连。
PostSubTask():826–849 发出 `post UpdateCacheSurface <nodeId>`，交给 RSSubThreadManager；
不能只看到主线程无更多绘制就断言已具备首内容条件。

同目录 rs_sub_thread_manager.cpp:306–330 捕获 submittedFrameCount、复制该任务的渲染参数后投子线程。
rs_sub_thread.cpp:55–62 创建 `RSSubThread<index>` runner；DrawableCache():204–256 发出
`RSSubThread::DrawableCache [<name>] id:[<nodeId>]`。
有缓存且 taskFrameCount 与当前内部帧计数不同时可发 `subthread skip id:<nodeId>`，标 SKIPPED 并请求后续 VSync；
完成路径标 DONE、通知节点任务并请求 subthreadDone，再加入完成节点列表。
`rs_uifirst_manager.cpp:331–356` 的 `ProcessDoneNode num:<n>` 处理完成缓存并清除相关起始窗等待标志。

`RSSubThreadManager::WaitNodeTask for node <id>`（manager:118–135）为带超时的条件变量等待；
源码没有在该点输出 wait_for 的成功结果。slice 结束不等于缓存成功、更不等于 GPU／显示完成。
nodeId 是缓存对象键，submittedFrameCount 是内部任务代次，不是 OH VSync ID；
它们在日志／内存中存在，不代表全部写入上述 Trace 名称。
关联需补任务代次、实际 wait／notify 和缓存被使用的证据，不能只按 nodeId 把所有历史缓存当成本帧工作。

子线程属于同一个 rs_render 角色下的工作分支；复用共同调度、IO、锁和依赖规则，
不创建 UiFirst 根因引擎。保留新缓存执行、复用旧缓存、跳过任务和超时状态，
不把缓存复用或受控跳过本身直接称作丢帧原因。

### AOSP 的相应端点限制

复读 ActivityMetricsLogger.java:716–719：Activity 已报告 drawn 且可见时会取消该次 windows-drawn 测量。
不能据此要求所有热启动都重新出现相同冷启动绘制链，取消也不是启动失败。
:840–854 按 uptimeNanos 计算 windows drawn 并按过渡状态完成；不是读取硬件 Fence。
:1321–1364 的 fully drawn 可等 windows drawn 后再报告，`ActivityManager:ReportingFullyDrawn <package>`
刻意表示处理逻辑任务，不能把该 slice 长度当作 TTFD、初始化执行或显示耗时。
既有 TTID／TTFD／首内容呈现定义各自保持，不因为字段名字类似而切换统计端点。

## 4. P1：RNOH marker 和动画回调的可观测性

RNOH 路径前缀为 `tester/harmony/react_native_openharmony/src/main/cpp/`。
`RNOHAppNapiBridge.cpp:110–115` 仅在 WITH_HITRACE_REACT_MARKER 下注册 OHReactMarkerListener；
这是另一开关，不能与 WITH_HITRACE_SYSTRACE 混同。

`RNOH/Performance/OHReactMarkerListener.cpp:17–152、162–194` 已确认：

- FABRIC_COMMIT、DIFF、LAYOUT、BATCH_EXECUTION、FINISH_TRANSACTION 等可映射到
  `ReactMarker::<marker>`，有 tag 时追加 `::Tag::<tag>`。
- Begin／End 用 OH_HiTrace_StartAsyncTrace／FinishAsyncTrace，不是主线程同步函数栈。
  cookie 是 message 字符串哈希折为 int32；相同无 tag 的阶段反复使用同 cookie，且允许哈希碰撞。
  不能把它当 transaction／revision、跨构建稳定主键或并发唯一实例。
- listener 不使用传入的 double timestamp；发射时间是实际调用当时。
  SchedulerDelegate 事后补 logTransactionTelemetryMarkers 的 commit／layout 起止，
  不能根据这些 async marker 在 Trace 中的位置和长度重建原始历史工作时间。
- CONTENT_APPEARED 走相邻 start／finish 的 marker 表达，没有物理呈现保证。

`RNOH/UITicker.h:27–30` 忽略原始回调 timestamp，改用 steady_clock::now 传给 listeners；
NativeVsyncHandle.h 采用 OH_NativeVSync_RequestFrame 的无帧 ID 回调。
RNInstanceCAPI::onUITick 又不使用传入的 recentVSyncTimestamp。
这条动画分支已核对到 OH NativeVSync 调用，但现有这些点位不足以恢复完整宿主 vsyncId。
不能按 tick 序号或 marker cookie 虚构 RN revision→ArkUI 消费→RS 的确定映射。

### Flutter：ExternalTexture 输入不等于引擎输出 Texture 模式

固定引擎的 `shell/platform/ohos/platform_view_ohos.cpp:50–63` 工厂选择 Software、GL Skia 或 Impeller Vulkan，
NotifyCreate():149–195 把实际 native_window 交给对应 Surface。ohos_unified_surface.cpp 在所选实现只有构造函数；
不能只凭文件名就增加一条已接通的 RS 统一绘制路线。

CreateExternalTexture():572–611 创建 GL／Vulkan 外部纹理，注册接口返回生产 Surface 身份；
`ohos_external_texture.cpp:79–105` 创建 NativeImage、取得生产 NativeWindow 并注册 FrameAvailable listener。
外部生产者→该队列→NativeImage／Flutter 内容采样→Flutter 正式输出是两次不同的内容交接，
不能把外部输入队列当成 Flutter 输出到 RS 的队列。

OnNativeImageFrameAvailable():613–668 将事件交平台 runner，正常路径标记纹理可用；
frame gate 启用时可只向 Raster 投排空任务而不调度 UI 帧。
ExternalTexture::Paint():113 起可 freeze／复用旧图像，MarkNewFrameAvailable():189–245
可为避免生产者堵塞而 Acquire 并释放积压 Buffer。内部 avail／paint 序号主要写日志，
不能默认当作 Trace 中的 Buffer sequence 或已显示帧数。
实际关联应保留输入纹理、生产队列、被采样内容、Flutter frame_number 和最终输出提交，不按一次 callback 算一次呈现。

InstallFirstFrameCallback():544–565 转下一帧回调并再投 Platform，随后通知 FlutterViewOnFirstFrame；
NotifyCreate 的预热且无需新帧分支也可直接触发这项通知。
因此不能把此回调时间一律当成新绘制或物理首帧呈现。
本轮只补证外部纹理输入和工厂选择，不把它等同所有 PlatformView／宿主 Texture 输出或完整驱动路径已覆盖。

## 5. P2：补齐 OH Blink 的核心生命周期点位

此前缺失的 LocalFrameView 并非已证明“不公开”；本轮从独立 chromium_third_party 固定提交取得。
下表路径前缀为 `blink/renderer/`。

| 公开点位 | 发射位置与真实工作 | 使用限制 |
| --- | --- | --- |
| `WebFrameWidgetImpl::BeginMainFrame`，参数 frameTime | core/frame/web_frame_widget_impl.cc:2676–2704；页面 Animate，可发生 detach | frameTime 是任务时间参数，不是 frame_token／系统 vsyncId；不能据单个点位命名 JS 业务函数 |
| `WebFrameWidgetImpl::UpdateLifecycle` | 同文件:1774–1786；转 Page 生命周期更新 | UpdateLifecycle 与 BeginMainFrame 不应按相邻次序一一配对 |
| `UpdateLayoutTree`、`Document::updateStyle` | core/dom/document.cc:2404–2449、2466 起；样式与树更新 | beginData 是结构参数，END 的 elementCount 未必进入 HiTrace |
| `LocalFrameView::layout`、`LocalFrameView::performLayout` | core/frame/local_frame_view.cc:849–868、733–813；后者为实际布局主体 | 前后包含与子树／内部重入要区分；嵌套时不重复加耗时，不凭名字断言是 JS 强制布局 |
| `LocalFrameView::RunStyleAndLayoutLifecyclePhases` | 同文件:2544 起；更新样式布局，某些条件可再次更新 | 两次更新不是自动可删除的重复工作，需要真实失效源／节点证据 |
| `LocalFrameView::RunPrePaintLifecyclePhase` | 同文件:2647 起 | 不等于光栅／GPU 执行 |
| `LocalFrameView::RunPaintLifecyclePhase`、`LocalFrameView::pushPaintArtifactToCompositor` | 同文件:2715、2990 起；PaintTree、内容交给 compositor，可走 fast path | 不要求每个显示帧都完整重画，内容提交不是 RS 或硬件提交 |

WidgetBase::UpdateVisualState（platform/widget/widget_base.cc:1049–1059）转 UpdateLifecycle；
LayerTreeView（platform/widget/compositing/layer_tree_view.cc:112–121、272–277）装配 cc::LayerTreeHost，
BeginMainFrame 接收 BeginFrameArgs 并交 delegate 的 frame_time；该处没有把所有 args 字段发成同名 Trace。
这为 Blink→cc 的接口关系补证，后续仍接已核对的 cc→Viz→输出子图，不生成新的宿主流水线。

platform/instrumentation/tracing/trace_event.h:8–10 引入 base tracing。
与已核对 OH Chromium 宏组合时，普通 TRACE_EVENT0／1／2／BEGIN 可走 HiTrace；
但不能将 typed Perfetto／DevTools 结构包都当成已导出系统事实：PROTO 参数不展开，
TRACE_EVENT_END1／2 的 HiTrace 分支仅 FinishBytrace，END 参数没有写出。
例如 UpdateLayoutTree 的 elementCount 即不能仅因 C++ 传给 END1 就声称文本 Trace 可读。
构建、类别开关、宏版本和实际导出能力均需匹配，disabled 类别也不自动启用。

核心生命周期发射器与 Blink→cc 接口现已补核；仍未覆盖所有探针、JS／V8 调用栈、
资源／tile 责任、OOPIF 与每个内核后端，也未证明各网页任务已具备可跨入系统 Buffer 的实例身份。

### 从这些证据到修改建议

| 证据满足时才提出 | 可定位的源码／业务修改方向 | 不足以提出方案的现象 |
| --- | --- | --- |
| 连接数据积压且实际回调／UI 执行迟到 | 沿 callback、任务投递和真实线程状态定位慢处理或调度依赖 | dataCount 大本身不能证明硬件丢帧，不能直接建议提高优先级或扩大队列 |
| UiFirst 等待关联到目标 node 的本轮缓存任务 | 查该 DrawableCache 的实际资源／节点工作与共同根因，验证缓存完成到消费的关键路径 | 不因 WaitNodeTask 长就建议关闭 UiFirst，超时或旧缓存复用也需分别判断 |
| Blink 重复布局对应具体 DOM／ResizeObserver／失效源 | 修改可定位的更新源，减少不必要的布局反复，并检查视觉与回调正确性 | 生命周期内部二次更新、阶段名或总时长不足以命名业务函数 |
| Flutter 输入积压且确证影响目标内容的新鲜度 | 查具体纹理生产节奏、采样和阻塞链，区分后台排空、受控跳过与异常迟到 | Acquire／Release 计数不是输出帧数，不能据此建议增加 Buffer 数量 |

RN marker 只能提供回调时序时，优化建议先针对可验证的真实任务与节点，
不根据事后发射的 async 时长声称找到历史 Commit／布局瓶颈。

## 6. 单独列出：必须依赖真实设备或对应构建证据

下面不是继续检索函数名就能代替的项目；收集最小证据，不要求每项都重抓完整 Trace。

| 项目 | 最小证据 | 缺失时保持什么结论 |
| --- | --- | --- |
| D1 实际构建与能力 | OS／graphic／DVSync 扩展、ArkUI、框架内核的对应版本；编译宏、标签与采集／导出能力 | 公开参考只证明该提交的语义，不宣称设备走了该分支；缺点位不作未执行反证 |
| D2 真正显示机会 | 目标 display 的实际刷新／模式切换，目标内容实例及请求／交付身份，相关提交与实际 signal | 仍可调查 Fence 长间隔与已知局部根因；不凭名义 rate、idle deadline 或裸 ID 差确定丢帧数 |
| D3 设备 Fence 格式 | PresentFence_0／350xxx 等设备命名的实际发射器，序号域、display、提交映射及成功／超时／signal | 不把公开 tracker 的计数语义未经验证套到设备名称；观测结束与 signal 分开 |
| D4 队列／节点／实例映射 | 实际窗口或引擎实例→RS node／Surface／queue，Buffer sequence 与提交代次，重建／复用边界 | 保留已证实局部链，不按同名、同尺寸、同号或最近时间强配 |
| D5 跨域 guest 桥 | 卓易通 guest／host 的真实桥端点、共享对象／提交身份、时钟映射；对应实现或可验证事件 | 两端分别调查，桥接关系未知；公共 OH 与 AOSP 路线不能证明私有实现 |
| D6 框架到业务修改位置 | 具体 Dart／JS／原生栈、组件／DOM／资源、失效源及其与目标工作的关联 | 可给阶段或机制结论；不能编造业务函数、组件或可兑现的优化收益 |

设备 Trace 若本来就没发某个身份，单靠换解析器不能补回；需要额外可关联的数据或最小补点。
记录“未发射”“未采集”“未导出”“未解析”“关联歧义”分别归因，不一律称真机缺失。

## 7. 公开研究仍待完成，不能伪装成设备才能验证

本节已按 [DVSync／混合绘制／多显示续查](render-pipeline-mixed-display.md) 更新；
该文提供固定源码、发射位置、检索范围与未取得结果，不能把研究进展等同生产实现。
按最新优先级，先补 [OH 原生帧与卓易通帧](oh-guest-native-frame-chain.md)：
命令事务的多实例／分 parcel／缓存消费，直接 Surface 的 queueId／seq／node 关联，
然后补两者共用的 RS／CompThread／目标输出调查。框架的完整后端研究排在这两条主线之后。
donghu 的局部实例已进一步连到提交批次／Fence 观测：RS 475885→350352，475886→350353；
任务重叠说明不能按最近建层强配。待补的是逐 Buffer 硬件提交快照和精确 signal，不能继续笼统写成完全没有提交／Fence 关联。
SurfaceView 独立生产与 BLAST 提交通路已补代码证明，并新增 [目标操作／内容／呈现准入](content-target-jank-design.md)；
剩余是实际操作到目标集合、可见状态及呈现实例的证据与原生接入，不再将“能否独立于新 doFrame 更新”列为未核假设。
其他 AOSP 更新路径已补 [专项设计](aosp-content-update-paths.md)：RT 自驱／动态图像、GL／Canvas／Vulkan、
属性事务／系统动画、sideband／shared 与远程嵌入；TextureView 输入与宿主输出分开。
MediaCodec／Camera 本轮核到接口目标与 SF 边界，服务／HAL 的完整逐帧实现仍需公开源码研究，不能伪称已补齐所有底层分支。

- DVSync 扩展正文／版本仍未取得：已查官方发布清单与公开索引／候选地址；工具不可访问与该清单未列出均不能证明闭源或不存在。
- Flutter 已补 PlatformView Texture Layer→BuilderNode、XComponent Surface／Texture 配置与导出边界，
  Software NativeWindow Flush、Vulkan／Impeller Surface／swapchain Acquire／Present。
  部分 Hybrid／Overlay 接口为空，不能套 Android 完整合成链。
  仍待输出 Texture 的 callback／draw→RS 消费终点、所有多 view／组件／后端释放和驱动队列映射；
  已确认未发射的身份与尚未审查的代码分别保留。
- RN 全部架构／组件原生动画及正式节点／事务发射覆盖；现有 marker 的非唯一性已经由源码确认。
- UiFirst 已补 completed cache 交换／实际 Draw／清除回调、另一路快照复用；
  OH 镜像／虚拟扩展的 processor 分支、策略 skip、Surface Flush／Fence 合并，
  HPAE 离线投递／等待／失败回原图层，以及 AOSP display Fence／虚拟 sink 分支已补核。
  仍待全部 GPU 清理终点、动态库正文、镜像优化／热插拔／多 layer stack 和下游实际消费。
- AOSP／OH 的全部启动取消、复用、热启动和多窗口路径；已核对的端点定义不等于所有分支完成。

下一轮先继续 OH 原生和卓易通直接 Buffer 路径的剩余公开核对与关联缺口；
对应 DVSync 正文仍单列待取得，不阻断已知局部链。实际采集验收按第 6 节单独计划。
所有子图仍只提供身份和工作范围，CPU／调度／IO／锁／运行时根因共用内核；
不按框架另维护一套规则，不扩展 Python 中间事实，不改变原始首条结论和统计。
本轮仅文档与研究收据，不修改 UML 类型、生产 ABI、配置或冻结输出，不运行实现测试。
