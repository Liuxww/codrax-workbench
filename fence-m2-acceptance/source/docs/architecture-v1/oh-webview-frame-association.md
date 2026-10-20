# OH WebView／ArkWeb：页面内容、系统 Buffer 与 RS 的帧关联设计

状态：2026-10-17 固定公开源码核对；仅设计，未实现和设备验收。
从属于 [共用流水线](render-pipeline-analysis-design.md)，复用 OH 宿主角色与共同根因规则。
后续补核的聚合／输出身份与 RS 呈现边界见 [整体源码审查](render-pipeline-source-audit.md)。

## 1. 固定来源与覆盖边界

| 来源 | 固定提交 | 本轮核对范围 |
| --- | --- | --- |
| [OH web_webview](https://github.com/openharmony/web_webview/tree/ab5003e525708c593a37c9e60a7d17da27351671)，OpenHarmony-6.0-Release | `ab5003e525708c593a37c9e60a7d17da27351671` | HiTrace adapter、接口、Surface adapter；通用 Surface adapter 不作为网页主画面提交的证明 |
| [OH Chromium](https://gitcode.com/openharmony-tpc/chromium_src/tree/283607357123a4a8a9b83b6cd12f8b9d9238058a)，132_trunk | `283607357123a4a8a9b83b6cd12f8b9d9238058a` | OH Trace 宏、cc／Viz 帧身份、NWeb 初始化、NativeWindow 与 EGL 提交相关范围 |
| [OH chromium_third_party](https://gitcode.com/openharmony-tpc/chromium_third_party/tree/9479d8cd8a815d97f8cca91441b913ad84aa60f0)，132_trunk | `9479d8cd8a815d97f8cca91441b913ad84aa60f0` | 后续取得 Blink 的 Document／LocalFrameView／widget 生命周期、发射和 cc 接口；独立固定参考，不声称与上一行组成同一发布构建 |
| [OH ArkUI](https://github.com/openharmony/arkui_ace_engine/tree/36e564869291f147d2675c1098dae483eca47ba5) | `36e564869291f147d2675c1098dae483eca47ba5` | WebPattern、WebDelegate、RosenRenderSurface 的模式选择、Surface 创建和消费 |
| graphic_surface／graphic_2d | `173b05e1bd01657f1743e97bf24427a3855e7e15`／`0fa4396a14a9717472a45ca45f184338760f720a` | 复用已核对的 BufferQueue 与 RS 消费／提交，见 [Flutter 共享边界](oh-flutter-frame-association.md) |

它们是分别固定的公开参考，没有验证组成同一设备的兼容构建。
Chromium 内核与系统 Web 组件版本应独立识别，不能仅依据 OH 系统版本选择点位适配。
原始正文、摘要和失败记录在忽略目录 `outputs/oh-rn-web-source-review-20261017/`。
前轮从 chromium_src 未取得 LocalFrameView，后续从独立 chromium_third_party 固定提交取得，
已补核核心样式／布局／PrePaint／Paint 及到 cc 的接口，见 [续查](render-pipeline-source-continuation.md)。
并非所有脚本、探针、Vulkan、视频和嵌入扩展路径均已审查；续查原文另存 outputs/pipeline-continuation-20261017/。

## 2. 工作角色与 OH 接线

页面脚本／生命周期工作、合成、Raster、GPU 提交和宿主 ArkUI 是不同工作角色。
以实际进程树、线程生命周期、任务与实例归属为准，不固定要求 Chromium 通用线程名或 TID。
网页 renderer 可以多进程或共享，不能把宿主主线程当作网页脚本线程，
也不能把所有 GPU／Viz 工作算给当前 Web 实例。

```mermaid
flowchart LR
  P[页面更新或合成滚动] --> C[cc合成与内容任务]
  C --> V[Viz接收及聚合]
  V --> G[实际输出任务与NativeWindow]
  G --> B[目标队列成功Flush]
  B --> S[RS消费Surface Buffer]
  S --> R[系统渲染或实际硬件合成]
  R --> H[显示提交与呈现]
  B --> T[Texture消费与DrawSurfaceBuffer]
  T --> U[宿主ArkUI记录及事务]
  U --> R
```

这是源码支持的路线图，不保证每个中间交接都有 Trace ID。
页面可因合成滚动／动画直接走合成支路，不必每帧重新执行 JS、布局和 paint；
一帧也可合并多个内容 Surface。系统硬件合成与统一渲染按实际路径选择，不能强制经过同一线程。

### 已核对的宿主模式

1. **普通异步 Surface**：`frameworks/core/components_ng/pattern/web/web_pattern.cpp:3777–3818`
   的非增强分支设置非 Texture、独立 Surface RenderContext，并把子 RenderContext 加入宿主。
   `frameworks/core/components_ng/render/adapter/rosen_render_surface.cpp:150–174`
   从 RSSurfaceNode 取得 producer Surface。
2. **SYNC_RENDER／Texture**：WebPattern 同处设置 isTexture=true；RosenRenderSurface 创建
   IConsumerSurface 和 producer，注册 DrawBufferListener，而非直接复用 RSSurfaceNode 的 producer。
   `ConsumeWebBuffer():395–445` AcquireBuffer 后等待 acquire fence，通知 UI，并保留可用 Buffer；
   `Web DrawBuffer` 所在函数通过 RSRecordingCanvas 的 DrawSurfaceBuffer 记录内容。
   因此不能把这次应用侧 AcquireBuffer 误认为 RS 已消费，也不能省略后续宿主记录和提交。
3. **增强 Surface**：WebPattern:3765–3774 与 WebDelegate 的 isEnhanceSurface 分支使用另一套初始化信息；
   `NWebImpl::InitWebEngine` 从 GetEnhanceSurfaceInfo 取 window。
   后续完整队列／节点映射尚未在本轮核定，保留独立分支，不能套普通模式的身份。
4. popup、视频、原生嵌入可有独立 Surface；主画面、弹出层和嵌入层分别建实例关系。

普通路径的 `frameworks/core/components/web/resource/web_delegate.cpp:2074–2095、3403–3413`
传实际 producer Surface 给 NWeb。Chromium 的 `arkweb/ohos_nweb/src/nweb_impl.cc:1841–1904`
调用 GetNativeWindowFromSurface，并将 window 传入 NWebDelegate；
`nweb_output_handler.cc:301–303` 委托窗口适配。
`arkweb/chromium_ext/ui/gl/gl_surface_egl_ohos.cc:24–60、77–108`
通过 NWebNativeWindowTracker 取实际 window，包装 EGL Surface 并调用基类 SwapBuffers。
此处已经核对 OH NativeWindow 接入，不能用 Android WebView DrawFunctor 替代。

## 3. HiTrace 能保留哪些点位和 ID

Chromium `base/trace_event/common/trace_event_common.h` 在 IS_ARKWEB＋ARKWEB_DFX_TRACING 下
引入 `arkweb/chromium_ext/base/trace_event/common/trace_event_common_oh.h`。
该文件:23–64 将 TRACE_EVENT0／1／2 同时桥接到 HiTrace 和原 tracing；
:453–480 定义 OHOS_TRACE_EVENT0／1／2。
名称由 `arkweb/chromium_ext/base/trace_event/trace_event_oh.h:19–63` 组装为
`名称 | 参数名=值`，PROTO 参数不展开；字符串可能带引号，不能假设与整数参数字面格式一致。

普通适配检查 NWEB tag 并过滤 disabled 类别；OHOS 专用宏通过 IsOHOSBytraceEnable
允许 NWEB 或 ACE。`web_webview/ohos_adapter/hiviewdfx_adapter/src/hitrace_adapter_impl.cpp`
将普通／OHOS 请求分别发往系统 HiTrace，OHOS 分支按已启用 tag 选择 NWEB／ACE。
不能推论开启 ACE 就能采集所有普通 Chromium 点位，或浏览器 Perfetto 数据已经全部进入 sys。

| 源码点位 | 实际负载／位置 | 关联能力与限制 |
| --- | --- | --- |
| `Graphics.Pipeline`，step=`GenerateRenderPass` | cc/trees/layer_tree_host_impl.cc:1656–1660，trace_id 来自 CurrentBeginFrameArgs | 可连接该 begin-frame 流的已发出阶段；不等于系统 vsyncId |
| 同名，step=`GenerateCompositorFrame` | 同文件:2933–2934，同一来源 trace_id | 当前绘制工作；不是已被 RS 消费的证明 |
| `MainFrame.SubmitCompositorFrame` | 同文件:2848，无该宏参数 | 提交阶段范围，没有因此得到可跨进程的帧 ID |
| `Graphics.Pipeline`，step=`ReceiveCompositorFrame` | components/viz/service/frame_sinks/compositor_frame_sink_support.cc:802–817，frame.metadata.begin_frame_ack.trace_id | OHOS 宏保留 trace_id 与 step；旁边 Perfetto 结构另写 frame_sink_id，不代表 HiTrace 也携带它 |
| 同名，step=`SurfaceAggregation` | components/viz/service/display/surface_aggregator.cc:897、2277，内容 begin_frame_ack.trace_id | 普通 HiTrace 参数不含完整聚合输出映射；完整 Perfetto 另写 display_trace_id 与内容 ID 列表 |
| 同名，step=`SendBufferSwap`／`SwapBufferAck` | components/viz/service/display/display.cc:1223、1319，使用 swap_trace_id | 这是 Display 的交换流，不是前段内容帧 trace_id；即使数值相同也不能直接匹配 |
| 同名，step=`FinishBufferSwap` | components/viz/service/display_embedder/skia_output_surface_impl_on_gpu.cc:2441–2447，受 ARKWEB_SWAP_BUFFER_TRACE 控制 | 在 output_device_->Present 之前发出，不能据名称判断已经完成交换或显示 |
| `LayerTreeHostImpl::BeginCommit`、`...::FinishCommit` | cc/trees/layer_tree_host_impl.cc:690、709 | 内容树同步阶段，不能与 RS 或硬件 CommitLayers 混同 |
| `LayerTreeHost::DoUpdateLayers` | cc/trees/layer_tree_host.cc:975 | 更新内容阶段线索；具体参数和实际发射受宏及构建条件限制 |
| `NativeViewGLSurfaceEGL:RealSwapBuffers` | ui/gl/gl_surface_egl.cc:632–655，width、height | 包围实际 eglSwapBuffers；没有 frame_token／queueId／Buffer sequence，不足以独自连接目标系统 Buffer |
| `NativeViewGLSurfaceEGL::RealSwapBuffers SwapBuffersWithDamage` | 同文件:978–1003，额外受 ARKWEB_DFX_DUMP 条件限制 | 部分更新提交支路；不能因为普通 SwapBuffers 缺失就认定未提交 |
| `RosenRenderSurface::ConsumeWebBuffer, bufferWidth ...`、`Web DrawBuffer` | ArkUI rosen_render_surface.cpp:435、334 | Texture 内容消费后的局部处理／绘制；前者在 AcquireBuffer 和 fence wait 之后才开始，不能用它的时长代表此前等待 |

关键限制：trace_event_common_oh.h:66–116 以及 :483–521 的 FLOW 宏在 HiTrace 分支
显式忽略 bind_id／flow_flags，只把普通参数写进名称；原 Perfetto 分支仍保留 flow。
因此必须区分“明确写入参数的 trace_id”和“只存在于 Perfetto flow 的 ID”。
不能凭函数用了 WITH_FLOW 就在 sys 中造出一条流关系。
异步与计数按其事件类型保留，不作为主线程 B/E 调用栈绘制。

后续还核对 TRACE_EVENT_END1／2：HiTrace 分支只结束，不保留 END 参数；
Blink UpdateLayoutTree 的 elementCount 不能假定存在于文本 Trace。
核心生命周期点位包括 WebFrameWidgetImpl::BeginMainFrame／UpdateLifecycle、
UpdateLayoutTree、Document::updateStyle、LocalFrameView::layout／performLayout、
RunPrePaintLifecyclePhase／RunPaintLifecyclePhase 和 pushPaintArtifactToCompositor；
具体发射位置、控制流及实例限制见续查，不把这些名字当完整网页帧 ID 或业务栈。

## 4. 分段关联与终点定义

| 区间 | 所需身份／实际证据 | 缺失时的处理 |
| --- | --- | --- |
| 页面实例→内容任务 | Web 实例、renderer 生命周期、FrameSink／页面或嵌入映射；脚本／布局实际任务 | 只有进程或线程名不认定任务属于目标页面 |
| cc→Viz | 已发出的 Graphics.Pipeline trace_id、阶段及所在实例；必要时 BeginFrameId 的 source_id＋sequence、FrameSinkId、LocalSurfaceId | 不能将不同 ID 空间的同数字连接；元数据存在而未采集仍是缺证据 |
| Viz→输出与 NativeWindow | 实际聚合／输出任务和窗口／Surface 的对应；输出可能汇合多个内容帧 | 没有输出映射时停止确定链，不按最近 SwapBuffers 强配 |
| 输出→系统 Buffer | 同目标队列的 Request／Flush 成功提交、Buffer sequence 与提交代次，及窗口到队列映射 | 尺寸、线程、时间相邻只能提供候选；重用序号不能合并为同次提交 |
| Buffer→RS 或 Texture 宿主 | 实际消费者、Acquire 成功、fence 与后续内容使用；Texture 再追记录／事务 | 区分应用消费者与 RS 消费者；队列通知不是已成功消费 |
| RS→提交→显示 | 既有任务／事务、目标显示、提交和呈现证据 | CommitLayers、swap callback、release fence 或等待解除不能单独充当物理呈现终点 |

`layer_tree_host_impl.cc:2479` 生成 metadata.frame_token；Viz 保存该 token 对应的待呈现信息，
`compositor_frame_sink_support.cc:774–817` 同时涉及 BeginFrameAck、FrameSinkId、LocalSurfaceId。
这些代码内身份、Graphics.Pipeline trace_id、系统 Surface ID、RS nodeId 和 Buffer sequence 必须分别存储。
frame_token 需连同实例／FrameSink 生命周期与回绕语义处理；不可截断或当作全局唯一 ID。
单独的 Graphics.Pipeline trace_id 也不能替代缺失的页面／队列归属。

没有 damage、不产帧、拒收、丢弃、旧内容复用与不可见节流分别保留，不能统判为丢帧。
FCP、页面加载完成、网页 compositor feedback 和物理显示端点分开；
启动首帧与交互截止仍按现有定义，不能换成网页回调来改善统计数字。

## 5. 调查与优化建议的接线

页面工作归 application，实际内容合成／Raster／输出任务按职责归 application_render，
跨进程不自动变成系统角色；宿主 ArkUI 工作和 RS 工作继续按共同角色划分。
只有实际等待／任务／Buffer 依赖才扩展线程；CPU、IO、锁、图片、运行时等复用共同规则，
不创建 WebView 专用调度或 IO 根因。保持阶段裁切、未知、预算、取消与同帧结论去重。

| 已证实瓶颈 | 可落地建议的前提与方向 |
| --- | --- |
| 页面脚本／布局占关键路径 | 有网页调用栈、来源或失效节点后定位脚本、重复 DOM／样式更新；只有系统 slice 时不编造 JS 方法名或建议无差别删布局 |
| Raster／资源任务迟到 | 先确认具体 tile／图片／解码、任务队列与帧依赖，再调整关键资源尺寸、复用或加载时机；不凭 Raster 总时长认定 GPU 慢 |
| Texture 等 acquire fence 或宿主迟消费 | 检查已关联生产任务、等待和宿主工作，明确修改位置及内容一致性风险；不能把 ConsumeWebBuffer 尾段归咎于全部 fence 等待 |
| 内容及时而输出／RS／硬件阶段迟到 | 给该阶段的实际共同机制建议，保留网页内容到输出的证据；不要求每个系统帧都重新运行 JS |

建议必须指出具体工作、关键依赖、源码修改候选、适用条件和同口径验证；
证据仅到阶段时只给阶段级调查结论，不能宣称已找到业务代码修改点。

## 6. 后续实施与验收

优先固定设备内核与构建，核对 HiTrace 发射能力，再补 Web 实例／FrameSink／宿主 Surface 映射，
将已有 Graphics.Pipeline 参数接入原生关联，最后补输出帧→队列提交和 Texture 分支。
全部关联在 C++ 内完成，不从 Python 重建事实，不用默认回退掩盖缺失 ID。

本次后续审查已补核 Viz 聚合→显示交换→GL Present 的代码传递与上述点位，
明确内容 ID 与输出 ID 是不同身份；HiTrace 未完整保留聚合映射，仍不能确证到目标系统 Buffer。
未覆盖：设备构建对应关系、全部 Blink 探针和网页栈、完整 Viz 输出到目标 Buffer 的可采集身份、
增强 Surface、全部 Vulkan／软件输出、视频／原生嵌入、所有线程命名与重建分支。
已有代码路径证据不等于这些关联在目标 sys 内必然可用。

实施后集中验收：多 Web 实例与共享 renderer、合成滚动无 JS、无 damage／拒收／节流、
同尺寸多队列、Buffer 复用、FLOW 身份未落 HiTrace、不同 tag／构建宏、Surface／Texture／增强分支、
嵌套 RN／Flutter、仅应用／仅 RS 裁切、缺失端点与时钟映射。
本轮仅改设计，不修改 ABI／UML 类型，不构建或运行实现测试。
