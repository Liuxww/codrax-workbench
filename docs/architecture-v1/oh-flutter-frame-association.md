# OH Flutter：UI、Raster、Buffer 与 RS 的帧关联设计

状态：2026-10-17 源码核对与设计补充，未实现分析代码，未做设备 Trace 验收。
从属于 [平台流水线与共用角色设计](render-pipeline-analysis-design.md)。
本轮已直接通过 Git 读取 OH 移植层，不再只用上游 Flutter 的线程模型推断。

## 1. 来源、版本与核对范围

| 来源 | 固定提交 | 核对内容 |
| --- | --- | --- |
| [OH Flutter Engine](https://gitcode.com/openharmony-tpc/flutter_engine) 的 oh-3.22.0 分支 | `390e77283b80eb2708e0bb56d076fa9942727c29` | 线程创建、HiTrace 适配、VSync、帧 recorder、Animator、Rasterizer、GL／Vulkan 提交边界 |
| [维护者示例及文档](https://gitcode.com/CPF-Flutter/flutter_samples) | `dd737fc7b4a679d971ee81e474215153185035bf` | 线程排序、帧跟踪、Surface／Texture 模式说明；文档是另一提交，不代表与引擎处于同一版本 |
| [OH graphic_surface](https://github.com/openharmony/graphic_graphic_surface) 的 OpenHarmony-6.0-Release 分支 | `173b05e1bd01657f1743e97bf24427a3855e7e15` | NativeWindow、Request／Reuse／Flush／Acquire 的队列和 Buffer 序号 |
| [OH graphic_2d](https://github.com/openharmony/graphic_graphic_2d) 的既有固定参考 | `0fa4396a14a9717472a45ca45f184338760f720a` | RS 消费成功、统一渲染入口及既有硬件提交审查 |

以上是分别固定的公开参考，不是经验证可共同组成某台设备的构建，也不是最新所有 Flutter OH 版本的覆盖声明。
正式适配前须绑定设备的引擎、系统、渲染后端和嵌入模式；不能用公开提交号替代真实构建身份。
原始文件、SHA-256 和本轮来源清单保存在忽略目录 `outputs/oh-flutter-source-review-20261017/`，不提交大仓库或真实 Trace。

## 2. 线程归属：本次已经核对 OH 实现

`shell/platform/ohos/ohos_shell_holder.cpp:155–176` 用递增数字作 thread_label，
创建 kUi、kRaster、kIo；`shell/common/thread_host.cc:15–29` 拼接 `.ui`、`.raster`、`.io`。
因此普通创建路径确实对应 `1.ui`、`1.raster`、`1.io` 一类线程名。

`ohos_shell_holder.cpp:212–230` 使用创建引擎时的当前线程消息循环作为 Platform runner，
不在这条路径中另创建一个 `.platform` 线程。维护者线程指南将其描述为应用主线程；
分析时仍须核对实际创建／任务执行线程，不能仅凭线程名或 TID=PID 覆盖异步创建路径。
同文件的 Spawn 路径复用 thread_host，不能把相同数字前缀当作唯一引擎实例。
Rasterizer 还包含线程合并、yield、重新入队分支；角色可迁移，不能只绑定初次命名的固定 TID。

| 角色 | 本次核对的职责 | 根因入口 |
| --- | --- | --- |
| Platform | 平台事件、生命周期、平台交互与部分插件路径 | 只分析帧／输入／调用依赖所需工作，不能预设所有插件都执行在这里 |
| UI | Dart／框架任务，场景生产；Animator 控制帧开始、场景提交 | 复用 application 的状态、调用、IO、GC／JIT 与等待规则 |
| Raster | 消费 FrameItem，光栅化相关 CPU 工作、调用 GPU 与提交接口 | 复用 application_render；不是 GPU 硬件线程，也不把整个 slice 算成 GPU 时间 |
| IO／其他工作线程 | 按实际资源和等待关系参与 | 有依赖证据时纳入，不因名称默认给每帧追加线程 |
| RS／硬件侧 | 内容消费、系统渲染／合成、提交和呈现 | 复用 OH 宿主角色，不为 Flutter 重写 RS 根因规则 |

## 3. OH Trace 实际怎样发出

`fml/platform/ohos/ohos_trace_event.cc:26–81、86–146` 组装名称：

```text
category_group::name argument_name:argument_value ...
```

Begin 调用 `OH_HiTrace_StartTrace`，同步 End 由 `OHOSTraceEventEnd` 调用 FinishTrace；
Async／Flow Begin、End 分别映射到 OH HiTrace 的异步接口。
调用路径在 `fml/trace_event.cc:104–112、150、173、214` 等处有 OH 分支。

因此下列是源码支持的名称形态，而非把 C++ 函数名直接猜成设备点位：

| 角色／阶段 | 预期语义名称形态 | 发射位置 |
| --- | --- | --- |
| 请求 VSync | `flutter::VsyncWaiterOHOS::AwaitVSync` | `shell/platform/ohos/vsync_waiter_ohos.cpp:81` |
| OH 回调时间 | `flutter::OHOSVsync timestamp-period:<timestamp>-<period>-<target>` | 同文件 `:133` |
| VSync 任务转交 | `flutter::VsyncFireCallback`、`flutter::VsyncFlow`、`flutter::VsyncProcessCallback` | `shell/common/vsync_waiter.cc:17–19、122–143` |
| UI 帧开始 | `flutter::Animator::BeginFrame frame_number:<n>` | `shell/common/animator.cc:82–84` |
| UI 生成场景 | `flutter::Animator::Render frame_number:<n>` | 同文件 `:203–205` |
| 场景管线满 | `flutter::PipelineFull` | 同文件 `:106` |
| Raster 外层工作 | `flutter::GPURasterizer::Draw` | `shell/common/rasterizer.cc:246`，该点本身没有 frame_number |
| Raster 同帧工作 | `flutter::Rasterizer::DoDraw frame_number:<n>` | 同文件 `:447–449` |
| GL Skia 提交 GPU 命令 | `flutter::GrDirectContext::flushAndSubmit` | `shell/gpu/gpu_surface_gl_skia.cc:275` |
| OH EGL 交换 | `flutter::OhosContextGL::SwapBuffers` | `shell/platform/ohos/ohos_egl_surface.cpp:233` |
| Vulkan 提交参数 | `flutter::OHOSSurfaceVulkanImpeller::SetPresentInfo frame_damage:...` | `shell/platform/ohos/ohos_surface_vulkan_impeller.cpp:173、176` |

设备可在外面增加 H:、链头、标签等 HiTrace 封套；保留原始名，按既有共享语义视图识别。
本版本 `fml/trace_event.h:115–120` 的 Release 关闭条件明确排除了 OH，不能断言 OH Release 必然没有这些点位，
也不能要求用户照搬 Android 的 `--trace-systrace` 才有 OH 事件。实际记录仍受设备构建和 HiTrace 采集开关约束。

这条适配不是 Dart Timeline 的无损复制：部分事件类型不转发，PointerEvent 的非 Begin 分支被过滤，
SceneDisplayLag 的部分异步参数被删；flow_id 数组没有作为完整数组传入 OH 名称适配。
不能承诺 sys 中包含 Dart／DevTools 的全部参数、instant、counter、flow 或业务栈。
同步 slice、异步关联和 counter 分开解析；S／F／C 不放到 B／E 调用栈泳道。
异步 cookie 的有效宽度、截断、同名重复必须按实际 SDK 和端点事实验证，不能替代完整 frame_number。

## 4. UI→Raster：明确的同帧身份，不是时间最近

`flow/frame_timings.h:17–21` 的 TRACE_EVENT_WITH_FRAME_NUMBER 使用 recorder 的 frame_number。
`flow/frame_timings.cc:41–49` 由静态原子 uint64 生成编号；CloneUntil 在 `:237–242` 保留该编号。
这是该进程中相关运行时的帧编号，不是 OH RS 的 vsyncId、Android doFrame ID 或 Buffer 序号。

真实数据交接如下：

```mermaid
flowchart LR
  A[OH VSync回调] --> B[UI任务创建FrameTimingsRecorder]
  B --> C[Animator BeginFrame：frame_number]
  C --> D[Animator Render：场景与view_id]
  D --> E[EndFrame：FrameItem进入生产消费队列]
  E --> F[Rasterizer消费FrameItem]
  F --> G[DoDraw：相同frame_number]
  G --> H[目标Surface的提交尝试]
```

`Animator::EndFrame:131–155` 将 layer_tree_tasks 和同一个 recorder 移入 FrameItem；
`Shell::OnAnimatorDraw:1267–1288` 向 Raster runner 投递；`Rasterizer::Draw:257–265` 消费后移交 DoDraw。
不是每次 UI 产出都另投一次任务：队列已有内容时可由 Raster 继续消费。

关联键至少包含 source、进程生命周期、运行时／引擎上下文和完整 uint64 frame_number；
若引擎上下文无法独立区分，保留进程内身份及歧义，不能以线程前缀猜实例。
view_id／Surface 是更细的输出归属：一个 FrameItem 可包含多个 view，同帧可有多次 Raster 尝试。
重试、合并与重新提交保留 attempt 及原始事件引用，不把重复 frame_number 算成多个显示帧。
view_id 存在于已读代码中的 LayerTreeTask，但本次三个 frame_number 点位没有同时输出 view_id；
缺少其他输出身份时，只能确认 FrameItem／帧关联，不能声称精确关联到了多 view 中的某一个。
FrameTimingsRecorder 内有 BuildEnd／RasterEnd 时间，不代表这些字段完整进入 sys。
不能把 BeginFrame slice 等同完整 UI 帧，或用 Render 返回到 DoDraw 开始的空隙直接称为真实队列等待。

需保留的分支：

- BeginFrame 后未生成新场景；管线满后 RequestFrame 重试，不能称为正常完成。
- 场景预热可在没有普通 BeginFrame 的情况下 Render，并创建 recorder；不能因此判为坏数据或真实显示帧。
- Raster Draw 队列空、没有 surface、GPU unavailable、yield／resubmit；DoDraw 存在不保证成功提交。
- DrawLastLayerTrees 可以重新绘制旧场景；场景复用、帧身份和 Buffer 复用分别记录。
- 没看见 frame_number 可以是采集、版本、导出或非自绘路径缺口，不能直接断言“不是 Flutter 帧”。

## 5. Raster→RS：以 Buffer 生命周期为另一条关联边

对 Flutter 自绘制 Surface，不能要求应用 UI 必须先出现 MarshRSTransactionData，才能进入 RS 分析。
渲染事务边仍可用于窗口／节点更新，但像素内容可以通过 NativeWindow／Surface／BufferQueue 交接。

### 已核对的提交路径

- GL Skia：`gpu_surface_gl_skia.cc:266–286` flushAndSubmit→GLContextPresent；
  `ohos_surface_gl_skia.cpp:236–257` 最终调用 OhosEGLSurface::SwapBuffers；
  `ohos_egl_surface.cpp:124–135、232–234` 使用 eglSwapBuffers 或 damage 扩展。
  底层 EGL 到 NativeWindow 的全部厂商实现本轮未审查，不能只据交换调用证明目标 Buffer 成功提交。
- OH NativeWindow：`graphic_surface/surface/src/native_window.cpp:196–258` 中 RequestBuffer、FlushBuffer
  委托 Surface；`producer_surface.cpp:322` 用 buffer->GetSeqNum() 提交，队列身份与 Buffer 序号分别存在。
- Vulkan Impeller：`gpu_surface_vulkan_impeller.cc:96–129` 设置 PresentInfo 后委托 Surface::Present；
  OH SetPresentInfo 会设置期望时间，但没有直接携带 Flutter frame_number 或 Buffer 序号。
  本轮未完整审查 swapchain／驱动到系统队列的身份传递，不能套用 GL 的点位作为必经路径。
- `ohos_surface_gl_skia.cpp:149–172` 的 PaintOffscreenData 有单独 Attach／Flush 分支；
  不能将这条离屏恢复相关代码当作每帧常规提交的证明。

### 系统侧已核对的点位

以下行号均来自本轮固定的 graphic_surface 提交：

| 点位 | 原始字段和语义 | 来源 |
| --- | --- | --- |
| `RequestBuffer name:... queueId:...` | 请求哪条队列的 Buffer | `surface/src/buffer_queue.cpp:395` |
| `ReuseBuffer config ... id:...` | 当前取出的缓存 Buffer 序号；不是提交次数或唯一呈现 ID | 同文件 `:509–524` |
| `FlushBuffer name:... queueId:... sequence:...` | 提交路径的队列及 Buffer 序号，须结合成功／失败及实际入队分支 | 同文件 `:665` |
| `DoFlushBuffer name:... queueId:... seq:...` | 进一步入队处理线索，保留原始分支 | 同文件 `:839` |
| `AcquireBuffer name:... queueId:...` | 消费队列身份 | 同文件 `:906` |
| `acquire buffer sequence:...` | 标准 AcquireBufferLocked 在成功取得 Buffer 后发出 | 同文件 `:919` |
| `AcquireBuffer with PresentTimestamp name:... queueId:...` | 按期望呈现时间消费的分支，可能无可用 Buffer 或丢弃旧 Buffer | 同文件 `:933`；不能强求必有标准分支的 :919 子点 |
| `RsDebug surfaceHandler(id:...) AcquireBuffer success ... seq:...` | RS 消费成功后的节点、时间及 Buffer 序号 | `rs_base_render_util.cpp:995–1020`，受 graphic tag 采集条件约束 |

RS ConsumeAndUpdateBuffer 在失败或 buffer 为空时返回，在成功后保留 Buffer 和 acquireFence。
已有 hold buffer 的路径可不发生一次新的 Acquire；DropFrameProcess 也会 Acquire，因此不能将所有消费都当成呈现。
维护者帧跟踪文档中的 ReuseBuffer／acquire buffer 方法有源码支撑，但必须补上队列和提交实例限制。

### 确定性关联条件

1. 先通过同 frame_number 的 DoDraw 和目标 view／Surface 找提交尝试，不能用 GPURasterizer::Draw 外层的全部子任务强归某一帧。
2. 通过实际同步调用／Binder 请求回复或已记录的异步任务边，定位该尝试对应的 Request／Reuse／Flush。
   ReuseBuffer 可能发生在服务端线程，不能要求一定与 Raster 同 TID；异步边缺失就保留缺口。
3. 使用 queueId／Surface 实例、Buffer sequence 和一轮成功 Flush→Acquire 记录关联 RS。
   ReuseBuffer 是申请／复用，不是成功提交；裸 sequence 在不同队列、复用轮次下不能作为唯一键。
4. 同一 Buffer 多次 Flush 时，按已观测的所有权转移与提交轮次区分；缺少足够事件就标歧义，不能选择时间最近覆盖。
5. RS 消费引用落到实际消费调用及其节点／任务，再关联对应主线程／渲染／硬件阶段。
   多图层共享 RS 一帧时，不把整个 RS 工作独占归给一个 Flutter view。

期望呈现时间只是排序／消费策略输入；所查 GL／Vulkan 路径还会作时间偏移。
OHOSVsync 的 target 在启用帧缓存时也可调整，因此不得用相同 timestamp 数值直接代替提交身份、RS VSync 或物理呈现端点。

## 6. RS→显示及 Surface／Texture 模式

| 模式 | 设计中的内容链 | 应用主线程是否仍需调查 |
| --- | --- | --- |
| 自绘制 Surface | Flutter UI→Raster→目标 Buffer 队列→RS 目标内容消费→适用的渲染／合成提交→呈现 | Platform 的输入／插件／窗口依赖按证据纳入；不能强制串入一段 ArkUI UI 绘制 |
| 输出 Texture／混合内容（条件分支，未完成全部消费核对） | Flutter 输出→实际宿主纹理消费／绘制→宿主输出或 RS 内容更新→呈现 | 区分 XComponentType 与 NodeRenderType；不能认为 Raster 结束就具备上屏条件 |
| PlatformView Texture Layer 输入（已核固定版本） | 原生组件→BuilderNode／NodeContainer→注册 Surface 的输入纹理→Flutter Raster→引擎输出→RS | 这是 Flutter 输入；不要求输出再走一次宿主纹理绘制；按依赖调查原生组件 |

模式必须从创建、Surface／Texture 生命周期和设备适配事实识别；维护者指南只是研究依据，
本轮尚未覆盖所有 Texture、PlatformView 和多引擎实现。不能把 Surface 模式描述成永远不受主线程影响。

维护者指南对 RS 内后续阶段采用连续时序作人工观察约定；自动归因不能把该约定直接升级为确定边。
前轮只查 RSUniRenderThread::Render 本体没有找到 Render vsyncId；后续已在同固定提交的
RSDrawFrame::Render():298 找到包装发射器，并补核参数同步、提前解锁、单线程与直合成路径，
见 [共用 RS 链路审查](render-pipeline-source-audit.md)。
该补证不能替代具体设备版本、任务和输出身份验证。
后续阶段需使用真实任务／RS VSync、图层输出、Fence 及显示实例；缺失则只保留已确认的 RS 局部关联。
CommitLayers、RasterEnd、SetPresentInfo 和 SwapBuffers 都不能替代呈现完成。

## 7. 接入统一流水线的设计增补

1. `oh + Flutter` 使用 application 下的 Platform／UI 子角色，application_render 下的 Raster 子角色；
   以同 frame_number 交接和 Buffer 生命周期接入既有 rs_command／rs_render／composition／presentation。
2. 输出图允许跳过不适用的 ArkUI 事务路径、应用独立 RenderThread 或 RS 某些渲染阶段；
   缺失证据与明确不适用分别记录，不能因某段不存在阻断所有其他阶段调查。
3. “仅应用侧”调查 Platform／UI／Raster 的已选工作；“仅 RS 侧”仅读取必要 Flutter／Buffer 身份，
   不展开 Dart 根因。裁切、预算、取消和恢复仍按主设计执行。
4. 普通帧、Fence 窗口、启动首帧使用同一 Flutter 子图关联，不各自复制点位匹配与 Buffer 规则。
   普通 OH 框架帧入口不能强制把 Flutter 帧嵌套在 UIVsyncTask／WM ReceiveVsync 下。
5. 真实主根因和统计不变；新增角色发现复用共同状态／IO／锁／依赖机制及 root_cause_id。
   UI 与 Raster 可重叠、重试或跨显示周期，不能简单加两线程时长判定掉帧或推算收益。
6. PipelineFull 支持“场景队列当前满”的事实；只有进一步确认消费、调度或等待机制，才能给出相应根因，
   不据该名称直接建议增大队列，也不把队列容量当配置优化建议。

## 8. 完成程度与验收要求

本轮已完成：选定公开参考版本的线程、HiTrace 名称发射、frame_number 的 UI→Raster 传递，
系统 Buffer 队列身份与 RS 消费成功点位审查，以及流水线接入与缺证据策略设计。
后续已补 Surface 工厂、显示窗口选择、外部 NativeImage 输入、旧图复用／队列排空及预热首帧回调，
见 [流水线续查](render-pipeline-source-continuation.md)。外部纹理输入与引擎输出 Texture 模式是两回事，
不能用输入 Buffer 的 Acquire／Release 次数计算 Flutter 输出帧或送显。

进一步见 [混合绘制与多显示续查](render-pipeline-mixed-display.md#3-flutter将混合绘制拆成有源码支撑的子图)：
补核 PlatformView Texture Layer／BuilderNode、XComponent 两种类型及节点导出配置，
确认本固定版本部分 Hybrid／Overlay 空接口与 CreateExternalViewEmbedder 返回 nullptr，
并补 Software NativeWindow Flush、Vulkan／Impeller swapchain 到 presentKHR 的调用与发射边界。
这些不是生产接通声明；驱动队列映射、全部 Texture 消费终点与多 view 仍列为待研究。
未完成：真实设备构建映射、完整 EGL／Vulkan 驱动路径、所有 Texture／PlatformView 分支、
RS 全部任务身份、采集完整性验证与实际分析引擎接线。

后续集中验收至少覆盖：

- OH Debug／Profile／Release 的实际点位、标签、截断、缺 B／E、S／F 类型及异步 cookie 宽度。
- UI／Raster 同号、跨进程同号、运行时重建、共享线程、多 view、预热、无新场景、旧场景重绘和 Raster 重试。
- 不同队列同 sequence、同 Buffer 多轮 Flush、Request 失败／Cancel／Drop／无 Buffer／hold buffer，避免假送显。
- GL／Impeller／Vulkan、Surface／Texture／PlatformView；局部证据可调查，未知不变正常。
- 帧前工作、UI 调度延迟、Raster 高负载／IO／等待、RS 消费晚、硬件呈现晚，复用同一根因规则并避免重复统计。
- 各种阶段裁切不执行未选根调查；索引一次构建、紧凑事实引用、共享预算、取消恢复和原首条根因保持。

本轮仅修改设计与研究记录，不编译、不运行实现测试，不把源码核对当作功能验收。
