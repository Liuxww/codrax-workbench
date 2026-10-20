# AOSP 16 绘制链、真实点位与归因缺口

实施续补：本轮已按第 6 节 P0 在共用 C++ 调查／补充生产链修改实际标签、Running 计量、
独立 traversal 判断和帧前／RT 尾部范围；startup 共用补充输出。研究内容保留为修改前证据，
实现契约见 contracts.md，集中验证结果另列于本文末尾，不把下文研究探针当上线验收。
后续 P1 资源、图形同步、组件与合成观测的源码核对、实际接线和剩余缺口见
[P1 实施记录](aosp16-p1-mechanisms.md)，不将该轮局部补充表述为 P1 全链完成。

研究阶段状态：2026-10-17，源码研究与现有实现审查；该阶段没有修改生产规则、接口、冻结基线或运行配置。
用户将 AOSP 16 提为当前研究最高优先级。覆盖完整执行链及旁路，不以用户提供的 draw-VRI 为边界。
“已核源码”只表示下列发射器／选定控制流读过，不代表文件所有分支、厂商设备或生产能力已验收。
与 [共用流水线](render-pipeline-analysis-design.md)、[内容更新路径](aosp-content-update-paths.md)、
[呈现实施边界](../native-layer-presentation.md) 共同使用，不新建 Android 专用根因引擎。

## 1. 版本、来源和研究边界

| 来源 | 固定版本 | 本轮范围 |
| --- | --- | --- |
| B：[frameworks/base](https://android.googlesource.com/platform/frameworks/base/+/99b01a65cc4c104933788b3143285ab6bae65827/) | android-16.0.0_r1，99b01a65cc4c104933788b3143285ab6bae65827 | Choreographer、ViewRoot／View、Looper／三种 MessageQueue、HWUI、Surface／TextureView／SurfaceView、动画与独立生产入口 |
| N：[frameworks/native](https://android.googlesource.com/platform/frameworks/native/+/2827a4a16b0340ecd07c2d5a6c89991799b362bb/) | 同标签，2827a4a16b0340ecd07c2d5a6c89991799b362bb | Surface／BufferQueue／BLAST、SF commit／composite、CompositionEngine、RenderEngine、HWC 与追踪宏 |
| X：[frameworks/support](https://android.googlesource.com/platform/frameworks/support/+/edd8bafb328feda384a1048242a66d77f12b6699/) | 独立提交 edd8bafb328feda384a1048242a66d77f12b6699 | Recomposer、AndroidComposeView、RecyclerView、GapWorker；不是 Android 16 随系统捆绑版本，也不据此认定实际 APK 版本 |
| ART | android-16.0.0_r1，ed6c006bd06ae060bd9698fd2cb25c4865512ec3 | 沿用 public-execution-source-map 和知识基线中 JIT／AppImage 的已核正文；本轮未全审 GC／分配／类加载内部 |

本轮材料位于 outputs/aosp16-drawing-audit-20261017：expanded-sources.json 和 androidx-sources.json
记录固定提交、路径、内容 SHA256／Git blob；前者取得并校验 67 份，后者 4 份。
早期请求 core/java/android/os/MessageQueue.java 返回 404；通过固定提交目录树定位到
CombinedMessageQueue、ConcurrentMessageQueue、LegacyMessageQueue 三个子目录并取得正文，未换版本掩盖。
Git partial clone 首次按需取对象超时后，复用同提交已校验材料并从官方 Gitiles 补齐。
内容取得与研究深度分开：只把实际读过的发射器和分支列为已核，其余列为待补。

## 2. 应分析的完整链与旁路

主链：内容更新需求／输入 → 帧前消息和业务 → VSync 交付／doFrame → 输入／动画／Insets 回调 →
View 或 Compose 更新 → 测量／布局 → display list 记录 → UI／RT 同步 → RT 场景准备／资源更新 →
Skia 记录与提交 → Surface／BufferQueue → BLAST 事务 → SF 图层消费与合成 → HWC／GPU → 呈现。

这不是强制每帧经过所有步骤。主线程、RenderThread、生产队列、图层和显示周期属于不同身份域。
跨帧看积压、缓存和延后工作，跨操作／用例／应用／版本看同质工作量和关键路径变化；
不把多个 CPU 线程墙钟相加作为一帧影响，也不把平均阶段耗时差直接当某个业务函数的责任。

| 必须覆盖的旁路 | 已核入口／需要保留的边界 |
| --- | --- |
| RT 自驱动画／动态图像 | CanvasContext::prepareTree、prepareAndDraw、RenderThread callback；允许没有新的主线程 doFrame |
| SurfaceView／GL／媒体／相机独立 Surface | SurfaceView、GLSurfaceView、BLAST；宿主 UI 不更新不等于目标没新内容，来源与目标图层仍须匹配 |
| TextureView | TextureView#draw()、applyUpdate、输入 listener 和 HWUI；输入纹理到达与宿主输出呈现是两段 |
| 软件 Canvas／硬件 Canvas／离屏 HardwareBuffer | Surface 与 HardwareRenderer；不强行要求普通 ViewRoot→UI doFrame 配对，离屏完成不等于可见输出 |
| 图层属性／窗口动画／远程嵌入 | SurfaceControl 与 SurfaceAnimationRunner；允许没有新像素 Buffer 的可视变化，仍需目标和事务消费 |
| Vulkan／游戏／shared buffer／sideband | 沿用内容更新路径中的公开入口，分模式调查；本轮没有全审驱动、编解码器或 Camera HAL |
| 多窗口、多 Surface、多显示、动态刷新率 | 不以 PID＋裸 VSync ID 当一对一，不以一条 present fence 证明所有目标内容正常，不固定使用 16.67ms |
| 启动首内容 | 复用内容链和实际呈现端点；首个 draw／queue／回调不自动等于用户看到首屏，fully-drawn 是另一个业务端点 |

## 3. 真实点位、范围和可推导信息

以下行号均属于上表固定提交；源码方法名不是默认 Trace 名称。B/E 与 S/F、counter、instant、
TrackEvent flow 各保留原类型；异步轨道和计数不能画成主线程调用栈，也不能作函数 CPU 叶子。

### 3.1 帧前、VSync、输入和动画

| 发射器 | 真实名称／字段 | 解释与约束 |
| --- | --- | --- |
| B/core/java/android/view/Choreographer.java::doFrame、doCallbacks | Choreographer#doFrame 后接 VSync ID；input、animation、insets_animation、traversal、commit | callback 分阶段，不表示每个阶段都有工作；doCallbacks 无到期回调可直接返回 |
| 同 doFrame 的重同步分支 | Choreographer#doFrame - resynced to … in …ms | 内嵌诊断段，原始和重同步时间线须分开；不能当第二个普通应用帧，也不能把显示出来的剩余 deadline 当帧长 |
| 同方法提前返回 | Frame time goes backward、Frame skipped due to FPSDivisor 等诊断 | 有节拍调整、FPS 限制与 buffer stuffing 恢复分支；不是每次没有新绘制都是性能故障 |
| B/core/java/android/os/Looper.java:196–261 | mq 类别 message_queue_receive，发送线程名、终止 flow；另有 Handler 动态 traceName | 先 next() 再 receive／dispatch；dispatch 区间不覆盖此前排队等待。mq 开关／类别和 Handler Trace 开关分别验证 |
| B/core/java/android/os/{Combined,Concurrent,Legacy}MessageQueue/MessageQueue.java | 不同 next／enqueue／同步屏障／idle 实现 | 三种源码并存，不据操作系统大版本猜实际构建路径；须另核设备选择和输入保留的 flow／参数 |
| B/core/java/android/view/View.java 的输入分支 | View#onTouchEvent 和受开关控制的动态 dispatch 点 | 输入分发 CPU、回调内锁／IO、帧前排队分别调查；ACTION_DOWN／MOVE 的顺序不是自动正常呈现证明 |

帧前取证以已确认帧、需求和前序边界定义范围；把范围内细碎 Running、IO、Sleep／D、Runnable
都交共用机制规则，不只查 doFrame 内部。正常等下一次 VSync 的空闲不能分配为业务工作。
需要发送／入队到执行的确切端点才给出排队根因；仅有 Handler 名称时只解释已观测执行。

### 3.2 View、布局、绘制记录和组件更新

| 发射器 | 真实名称／开关 | 业务含义与归因约束 |
| --- | --- | --- |
| B/ViewRootImpl.java:4996、5072 | measure、layout | 对应根测量和布局，不能用 performMeasure／performLayout 方法名代替实际发射名 |
| B/ViewRootImpl.java:5481、:1902 | draw- 加 mTag；窗口 tag 为 VRI[窗口标题最后一段] | draw 包围 VRI 的 draw 路径，包含同步和其他工作；VRI 是窗口根标签，不是独立线程，也不是 GPU 时长或全局唯一 layer ID |
| B/ThreadedRenderer.java:698– | Record View#draw() | 更新视图树和根 display list／绘制回调；记录命令不同于 RT 执行和 GPU 完成。缓存复用时不必重录整棵树 |
| B/View.java:28396–；ViewTraversalTracingStrings.java:56–72 | onMeasure 类名／View ID、onMeasureBeforeLayout、onLayout；仅 tracingEnabled 分支 | 实际 onMeasure 的 trace 可受测量缓存和 tracing 开关影响；缺点位不等于无测量；字符串会截到 MAX_SECTION_NAME_LEN |
| B/LayoutInflater.java:515 | inflate | XML 构建及相关回调；不等于图片解压，也不保证是磁盘 IO。当前对应组件补充规则未识别该裸名，但通用阶段负载已有 inflate |
| X/Recomposer.kt:594、604、952、962 | Recomposer:animation、Recomposer:recompose | 后者范围包含修改收集、重组及 applyChanges 等；不能全部算作单个 composable 或“重组次数过多” |
| X/AndroidComposeView.android.kt:1523、1536、1615 | AndroidOwner:measureAndLayout、AndroidOwner:onMeasure | Compose 自身测量布局，不等于 View 子树反复遍历；只有实际子点／工作量证据才能继续定位业务 |
| X/RecyclerView.java:330–375、7950、7993 | RV Scroll、RV OnLayout、RV FullInvalidate、RV PartialInvalidate；RV onCreateViewHolder type=0x…、RV onBindViewHolder type=0x… | 新旧依赖版本可能不同；viewType 是适配器类型，不能当业务位置或稳定条目 ID；全量更新与局部更新分开 |
| X/GapWorker.java:292、337、384 | RV Prefetch、RV Prefetch forced - needed next frame、两种 RV Nested Prefetch 名称 | UI 线程预取可处于 doFrame 之外；要查关键路径和剩余预算，不因出现 prefetch 就建议关闭。按实际三元表达式分支解释，不能凭 forced 字样猜 deadline 条件 |

“重复布局”需要同窗口／根、顺序独立的遍历或同对象重新测量及触发证据。
Choreographer 的 traversal 回调阶段包住 VRI 的遍历工作及 measure／layout 是正常嵌套；
这里不声称 VRI 另发一个同名 traversal 点。不能把这些标签
合并计数后判“多次遍历”；两个窗口在同 VSync 更新也不是同一窗口反复布局。
优化建议须落到可见对象／viewType／调用者：减少不必要全量刷新、合并更新、复用对象、缩小失效范围、
延后可延期预取。只有父阶段而无业务子证据时，明确定位边界，不指定应用源码行或承诺收益。

Compose 单个 composable 的系统 Trace 依赖 runtime tracing／采集设置与构建保留信息，
不能默认随 Android 16 完整提供，见 [官方说明](https://developer.android.com/develop/ui/compose/tooling/tracing)。

### 3.3 UI—RenderThread、资源、Skia 和 GPU

| 发射器 | 真实点位／实际分支 | 必须区分的事实 |
| --- | --- | --- |
| B/libs/hwui/renderthread/DrawFrameTask.cpp:82–166 | postAndWait、DrawFrames VSyncID、syncFrameState | UI 可在 context.draw 前解除等待；DrawFrames 仍继续，不能以 UI doFrame 结束裁掉同任务后半段，也不能把 UI 等待与 RT 工作重复相加 |
| 同 syncFrameState:169– | makeCurrent、DeferredLayerUpdater.apply、prepareTree 等实际调用 | 不是单一“纹理上传”阶段；prepareTextures 决定能否提前放行 UI，缺子调用时不能猜某资源占满 |
| B/CanvasContext.cpp:435–574、601–650 | reserveNext／AlreadyDrawn／NoBuffer／NoOutputTarget／NothingToDraw／DrawingOff 等控制分支 | 这些枚举不保证都发出同名 Trace。DrawFrames、回调和 flushAndSubmit 存在时仍可未产生 Buffer；无绘制需求与供给失败分开 |
| B/CanvasContext.cpp:660、681–704 | Drawing 加 dirty rect；frameTimelineInfo(frameNumber=…, vsyncId=…, inputEventId=…) | 前者是 draw 内部中后段的作用域；后者显式关联 Buffer frameNumber 与时间线 ID，但不含全局队列身份，不能跨 Surface 混号 |
| B/SkiaPipeline.cpp:76、111 | draw layers；drawLayer [节点名] 宽×高 | layer 重绘／缓存工作和尺寸；名称不是唯一业务对象，尺寸不是 GPU 成本；按实际 Running 和资源更新证据量化 |
| B/SkiaOpenGLPipeline.cpp:181；SkiaVulkanPipeline.cpp:117 | flush commands | CPU 提交范围，不是 GPU 执行完成时间；GL／Vulkan 分支保持各自端点 |
| B/HardwareBitmapUploader.cpp:171、188 | onUploadHardwareBitmap；CPU -> gralloc transfer (宽×高) | 同步任务和可能的后台 uploader、驱动延迟分开；方法内部还含资源创建和失败分支，调用不证明上传成功 |
| B/Readback.cpp:58、93 | copySurfaceInto、sync_wait | 读回前等源 Buffer Fence，500×timeoutMultiplier ms 超时可失败；不能误当正常窗口提交或物理 PresentFence |
| B/EglManager.cpp:112、623、676；VulkanManager.cpp:717、805 | Creating EGLContext；Finishing GPU work；waitForeverOnFence；Vulkan finish frame | Finishing GPU work 有 waitForGpuCompletion 条件，不能假定每帧必有；driver wait、源／目标 Fence 和 GPU 工作分开 |
| B/CanvasContext.cpp:432 | swap chain stuffed | stuffing 判断分支的点，不能以该 scope 墙钟推算积压持续时间或改归因所有前序帧 |

建议先确定资源冷创建、排他 CPU、调度等待、队列／Fence 等待分别贡献多少，再提出复用纹理／上下文、
异步预加载、避免关键路径读回、减少实际重复 layer 重绘等有条件建议。只有 flush 或 swap 很长时，
应沿等待依赖继续调查，不直接建议减少应用绘制复杂度或认定 GPU 过载。

### 3.4 Buffer、事务、SF、HWC 与呈现

| 来源／入口 | 可建立的关联 | 不能直接推出 |
| --- | --- | --- |
| N/libs/gui/Surface.cpp、BufferQueueProducer.cpp、BufferQueueConsumer.cpp | queue 实例／Buffer／frameNumber、入队消费、acquire／release 同步；调用、返回状态和事件类型分别保留 | queueBuffer 进入或返回本身不是目标可见；dequeue 慢不自动证明 GPU 慢，可能是消费、可用 slot 或分配路径 |
| N/libs/gui/BLASTBufferQueue.cpp::onFrameAvailable、gatherPendingTransactions、setFrameTimelineInfo | 同队列 Buffer 到 SurfaceControl 事务，pending frame timeline 配对；f/a 是队列可用／已 acquire 计数 | onFrameAvailable 是消费通知，不等于 SurfaceView 已呈现；不以线程名／相邻时刻替代 queue／layer／代次 |
| N/SurfaceFlinger.cpp:2497–、2691–、2839– | Transaction Handling、commit VSyncID、composite VSyncID、Post Composition 等；按实际 display／layer／事务追踪 | 整个 SF 周期不全属于目标应用，commit 与 composite 不能与 guest CommitLayers 混为同一种点位 |
| N/CompositionEngine/src/Output.cpp | prepare、present for 输出名、组合策略 cache hit／miss、client composition | 一个输出可以汇聚多个应用；缓存命中或设备合成不等于全帧无工作，输出选择改变须分代 |
| N/libs/renderengine/skia/SkiaRenderEngine.cpp:739、831、938、1058、1248 | drawLayersInternal for 显示名、DrawLayer: 图层名、BackgroundBlur／BlurRegion、DrawImage、flush surface | 图层重叠、模糊和 GPU 执行是不同量；SF 公共 CPU／GPU 成本不按应用平均分摊，layer 名也不足以单独证明提交方 |
| N/DisplayHardware/HWComposer.cpp:632– | presentAndGetReleaseFences；wait for earliest present time | 后者可为正常节拍等待；调用返回、release fence、present fence 和实际 signal 各有意义，不能互换 |
| N/FrameTimeline/FrameTimeline.cpp | SurfaceFrame／DisplayFrame token、应用 ready 与显示 Actual 端点 | 应用 actual 完成不是物理呈现；Expected end 是工作截止，不是物理显示截止；沿用已有时钟验证契约 |

SFTRACE_* 不是直接 ATRACE_* 别名：common/trace.h 委托 tracing_perfetto；
libs/tracing_perfetto/tracing_perfetto.cpp:33–83 根据 shouldPreferAtrace／类别启用选择 atrace 或 Perfetto
发射。不能断言“SF 全不在文本 Trace”，也不能只扫 print:B 就声称覆盖所有 SF 数据。
FOR_TRACK 使用独立异步轨道，普通 SFTRACE_NAME 从宏所在位置到词法作用域结束；不是完整函数天然边界。
Looper 的 PerfettoTrace 又受 SDK tracing flag 与 mq 类别控制；flow／参数需输入适配器确实保留。
原始 Perfetto protobuf 支持缺口仍按现有呈现实施记录列为未完成，SQLite 导出支持不等于原始流支持。

### 3.5 输入派发、文本布局、资源与图片内部

进一步读取下面的实际发射器，不把所有 CPU 工作都留在 measure／draw 包装层：

| 固定来源 | 实际点位与计时范围 | 可分析内容及证据边界 |
| --- | --- | --- |
| N/services/inputflinger/dispatcher/InputDispatcher.cpp:3343、3408 | prepareDispatchCycleLocked(inputChannel=…, id=0x…)；enqueueDispatchEntryAndStartDispatchCycleLocked(…) | channel／event ID 是输入链线索，函数可在连接异常时提前返回。继续核发送、接收和完成端点；prepare 不是已送达应用 |
| 同 :6925–6945 | iq、每连接 outbound／wait queue 的 counter | 队列长度不是等待时长，不能画成栈段；wait queue 不等于主线程阻塞状态；未采样到变化不作队列正常证明 |
| N/libs/gui/Choreographer.cpp:293–307 | AChoreographer_vsyncCallback VSyncID；AChoreographer_frameCallback64／frameCallback | NDK 入口，只有相应 callback 分支带 VSync ID。没有 Java doFrame 不自动表示没绘制，不能从裸 callback 时间猜 Surface |
| B/core/java/android/text/StaticLayout.java:572、734 | Generating StaticLayout For DynamicLayout；Constructing StaticLayout | 后者包住 generate；可定位文本排版 CPU，不能据父点断言字体下载、字形光栅化、图片或所有文本重建 |
| B/core/java/android/content/res/ResourcesImpl.java:443、984、1092、1286 | ResourcesImpl#updateConfiguration；另有直接使用 file 字符串的 RESOURCES Trace | 资源分支可能是 XML、drawable 或字体等处理；点位名看似文件路径不代表完成磁盘 IO，也不是 mm_file dev/ino 映射。根据函数上下文及状态区分 |
| B/libs/hwui/jni/ImageDecoder.cpp:258、357 | ImageDecoder_nDecodeBitmap；Decoding 宽×高 bitmap | 外层从 native 函数入口，后者在分配 Bitmap 之后开始，覆盖 decode 及后续剩余作用域；不能把两段相加或当纯 codec 时间。保留部分解码、分配失败、后处理和硬件 Bitmap 上传分支 |
| B/libs/hwui/jni/BitmapFactory.cpp、jni/text/MeasuredText.cpp | 本轮搜索未发现这两份文件直接发出的同名 ATRACE／Trace 包装 | 不因此认定没有解码或文本处理；可能由父层、下游库或其他追踪机制覆盖。方法存在不授权编造同名事件 |

文本／字体深层仍需沿 LineBreaker／Minikin／HarfBuzz／字形缓存实际发射器继续核；
资源的文件标签、实际 IO 文件和图片业务来源是不同身份。主线程内实际文件 IO 即使没 io_map
也保留 dev／ino；异步资源加载则要求请求→依赖／回调的真实桥，不能仅以重叠归因主帧。
InputReader 本轮取得正文、核选定入口与追踪调用检索，尚未完整审完各 mapper／设备事件和 InputTracer。

便于直接复核的主源码：
[Choreographer](https://android.googlesource.com/platform/frameworks/base/+/99b01a65cc4c104933788b3143285ab6bae65827/core/java/android/view/Choreographer.java#1006)、
[VRI draw](https://android.googlesource.com/platform/frameworks/base/+/99b01a65cc4c104933788b3143285ab6bae65827/core/java/android/view/ViewRootImpl.java#5481)、
[DrawFrameTask](https://android.googlesource.com/platform/frameworks/base/+/99b01a65cc4c104933788b3143285ab6bae65827/libs/hwui/renderthread/DrawFrameTask.cpp#82)、
[时间线提交字段](https://android.googlesource.com/platform/frameworks/base/+/99b01a65cc4c104933788b3143285ab6bae65827/libs/hwui/renderthread/CanvasContext.cpp#681)、
[图片 native 解码](https://android.googlesource.com/platform/frameworks/base/+/99b01a65cc4c104933788b3143285ab6bae65827/libs/hwui/jni/ImageDecoder.cpp#258)、
[文本布局](https://android.googlesource.com/platform/frameworks/base/+/99b01a65cc4c104933788b3143285ab6bae65827/core/java/android/text/StaticLayout.java#734)、
[追踪后端选择](https://android.googlesource.com/platform/frameworks/native/+/2827a4a16b0340ecd07c2d5a6c89991799b362bb/libs/tracing_perfetto/tracing_perfetto.cpp#33)。

## 4. 与现有 C++ 的差距：已确认与条件性风险

| 编号 | 代码位置／核对结果 | 影响和修改约束 |
| --- | --- | --- |
| G01 | unit_supplementary_explanations.cpp::ANDROID_TRAVERSAL 仅 performTraversals／performMeasure／performLayout 等 | 未匹配实际 measure／layout／traversal；但不能只添别名，须先分正常嵌套与真正重遍历 |
| G02 | 同 rules 中 compose_recomposition 使用无右边界、忽略大小写的 recompose 前缀 | 探针确认能匹配 Recomposer:recompose，但也把 Recomposer:animation 当重组。问题是误匹配与阶段混淆，不能记为漏识别；细分动画、修改收集／重组／apply 的真实范围 |
| G03 | 同 android_rv_bind／android_rv_create 匹配旧 RV OnBindView／RV CreateView 或 Java 方法名 | 不匹配所核新 RV onBindViewHolder type=／onCreateViewHolder type=；inflate 裸名仅已有通用负载，未被该补充组件规则接纳 |
| G04 | 同 slices(finding,true) 把 RT 切到 finding.start_ns/end_ns | 条件性漏证据：若 finding 是 UI 范围，而同任务 RT 超过 UI 结束，尾部被裁掉。需任务身份限定扩展取证，统计时间域仍分别保留 |
| G05 | analysis_dependencies.cpp::find_render_thread 按 PID／ID／重叠取候选，候选是任务记录而非唯一线程集合 | 同 ID 多窗口／多个任务会歧义；不应简单去掉歧义门禁或按最近挑一个，需要窗口／任务／输出身份 |
| G06 | unit_scopes.cpp 已有 frameTimelineInfo 两处解析，分别用于外部帧定位及提交间隔 | 并非完全没接该点；需把既有字段接到共同任务／Surface 关联，不能再维护第三套独立解析或把帧号当全局唯一 |
| G07 | unit_frame_explanations.cpp::common_phase 已含 measure／layout／draw／Record View# 等 | draw-VRI 并非完全无法识别，而是多处语义层级不一致；generic phase 识别不保证具体机制命中 |
| G08 | public_mechanisms.cpp 的 AOSP HWUI 已核规则为 postAndWait／syncFrameState | 已有共用阶段事实，但不能宣称已完整分析 View／Skia／SF；新增机制在既有组合点扩展，共享 root ID 与责任角色 |
| G09 | analysis_core.cpp::perfsage_running_mechanism 只聚合明确机制族，通用家族不成根因 | 这是保护边界；不可将小点位成本扩成全部未知 Running 来压低未知率。应补明确机制取证，不放宽为名称猜测 |
| G10 | 当前 BufferQueue 等待补充 regex 只列 dequeueBuffer／queueBuffer／eglSwapBuffers | 需审其上下文／等待状态、WithDamage／Vulkan／读回等路径与输入真实发射；不能把所有 swap 墙钟当等待根因 |
| G11 | 已有主线程→RT 调查和首条裁决，补充取证范围／角色另有筛选 | 新规则必须在真实生产查询链与普通帧／Fence／启动复用验证；单个 regex 成功或公共机制 ABI 返回不证明最终结论会展示 |

这些是源码／静态行为缺口，不代表已定位用户每条“原因未明确”的具体原因。
必须逐层区分：源事件缺失 → 输入未保存 → 范围／角色没选中 → 身份未关联 → 名称未命中 →
状态／贡献不足 → 责任去重／裁决 → 报告投影。已有正向 IO／锁等不能被无解释力的 Running 候选覆盖。
不新增一条笼统“证据不足”根因去重复已有正向根因；把未知范围和缺失条件放在对应详情。

## 5. 从现象到可实施建议的统一规则

每个候选必须带来源版本、真实事件引用、对象／线程角色、覆盖区间、实测排他 Running／等待贡献、
必要依赖和未知部分。只用候选自己的贡献计算优先级；父子 scope、UI 等待和 RT 工作去重。
原始第一条根因及冻结统计保持，后续机制解释按现有追加／同 ID 合并约定；有意改变原裁决另行说明验收。

| 问题线索 | 形成可行动建议的最低证据 | 建议落点与验证 |
| --- | --- | --- |
| UI 阶段长、细碎 Running | 完整调度＋已测机制叶子／聚合族；未覆盖 CPU 单列 | 明确热点对象或业务回调后优化；否则建议补采样定位，不能指定不存在的函数 |
| 测量布局／列表创建绑定 | 同对象／窗口阶段、重复关系、排他工作；viewType 和更新方式可辨 | 合并更新、缩小失效、复用；同操作验证执行 CPU 和最终内容，不能仅比较调用次数 |
| Compose 工作多 | 版本正确的 recompose／apply／measureLayout，必要时 composable tracing | 避免无效状态读取／跨阶段写回等须有触发证据；同内容验证重组和布局，不凭阶段名决定稳定性问题 |
| 图片／字体／资源冷工作 | 真实解码／文本处理／资源创建及关键线程依赖，IO 文件或 dev/ino | 缓存／预热／移出关键路径；没有资源身份不编造路径，后台活动重叠不等于阻塞关键帧 |
| postAndWait 长 | 同任务 RT、UI 交接端点、RT Running／Runnable／等待来源 | 优化实际 RT 工作或依赖；不建议直接删除同步，不重复累计主线程等待 |
| Buffer／GPU 等待 | 相同队列／Fence、成功与失败端点、消费／GPU signal | 沿消费者或驱动查真实瓶颈；不能由 swap 反推纯 GPU 慢或贸然增队列深度 |
| SF／模糊／多层合成 | 目标 layer／display、合成策略、实际每层执行与共享部分 | 改目标层的模糊／重绘／合成条件；公共成本保留共享，不按应用均摊 |
| 锁／Binder／GC／JIT／IO／D／调度 | 复用现有状态选择、owner／依赖链、GC 暂停或实际编译、文件证据 | 不因处于 draw 内另造一套规则；D 与 D-IO、内存回收／缺页、CPU 调度延迟分开，未知不转正常 |

跨帧必须保留资源创建→首次使用、预取→后续命中、生产→消费、目标变化→呈现的身份；
跨版本比较同操作和目标内容，拆成工作量增加、单位成本增加、依赖／排队变化、采集差异。
这些是后续实施准入，不是本轮已经上线的建议生成能力。

## 6. 实施顺序与集中验收

1. P0：建立共用 AOSP 点位语义视图，保留原名／引用；先补 G01–G03 的真名与版本变体，
   同时处理 traversal 嵌套、重复、重同步 doFrame 与 View tracing 开关负例。禁止只扩一个巨大 regex。
2. P0：确认实际分析范围，补主线程帧前工作和同任务 RT 尾部，利用已有 frameTimelineInfo／任务身份；
   多窗口歧义继续未知，不把时间邻近升级为确定关系。CPU 线程、等待依赖和呈现时间域分开。
3. P0：贯通状态贡献、共同机制、责任角色和结论 ID，已有 IO／锁等正向根因不能因 Running 不足而丢弃；
   为每层未知记录具体原因。普通帧、Fence、启动都走相同规则，保留首条原口径。
4. P1：资源更新／readback／Skia／实际 GPU 依赖；扩充列表预取、Compose 阶段细分及输入 flow，
   先证实输入能力，不能让没有采集到的 TrackEvent 冒充不存在。
5. P1：SF per-layer／display、client／device composition、Bufferless／RT 自驱／独立 Surface，
   复用已有内容路径及呈现索引；不能由任意其他内容持续提交判定当前操作正常。
6. P2：采样、驱动／HAL、应用业务源码映射与跨版本可比成本；没有源码／对象映射时不给伪精确修改行。

修改集中完成后一次构建／验证：点位正负样本、原生生产调用链、同 ID 去重、责任与时间并集、
普通帧／Fence／启动等价、取消预算、输入格式和性能；不更新冻结基线以迎合回归。
研究诊断探针仅验证当前源码 regex 对固定发射名的匹配，不等于端到端分析验收。

## 7. 尚未核清的专项与必须依赖设备的事实

| 类型 | 未完成内容 | 优先级／处理 |
| --- | --- | --- |
| 公开代码可继续核 | 文本整形／字体缓存／资源加载／图片解码 native 深层点、Skia shader／pipeline 缓存、内存分配／GC 全分支 | P1；已有名称族不能替代发射器和实际覆盖审查 |
| 公开代码可继续核 | InputDispatcher／InputReader 端到端 flow、Choreographer SDK／NDK 到具体输出的桥、MessageQueue 构建选择与完整发射字段 | P1；已核派发 channel／event、NDK callback 和 Looper／队列选定路径，未声明完整输入流已核 |
| 公开代码可继续核 | Compose 内部 LayoutNode／Snapshot／编译器 composable 发射、RecyclerView 新旧 release 对照 | P1；当前固定 support 提交只证明该版本，不宣称所有 AndroidX 版本适用 |
| 公开代码可继续核 | RenderEngine GL／Vulkan／Graphite 全分支、SF Scheduler／FrameTarget／刷新率选择及层快照字段到输入适配完整链 | P1；本轮只核所列 common／主路径，不将发射数量当覆盖率 |
| 公开代码可继续核 | MediaCodec／camera service 每帧生产与旁路、WebView Chromium／Flutter／RN 的 AOSP 宿主具体输出链 | P1/P2；沿用既有内容子图，不能用 OH 移植版本直接替代 Android 实现 |
| 设备证据 | 用户实际 Android 16／厂商分支、APK AndroidX 版本、采集类别／开关、TrackEvent／args／flow 保留状况 | 未取得；公开源码不能证实这些设备配置 |
| 设备证据 | 具体未知帧的 facts／scope／association／裁决详情、同进程多窗口、目标 layer 可见性、实际呈现链 | 未取得；不能把本轮静态缺口宣称为用户全部未知帧的已复现原因 |
| 设备／厂商证据 | GPU 工作与 driver／HAL、HWC／sideband 的每帧身份与物理输出、卓易通移植差异 | 逐项 capability／unknown，不能用 AOSP 标签自动补造 |

本轮交付的是完整调查范围、固定源码中的已核事实、当前实现差距和可执行实施顺序。
没有声称全面能力已经完成，也没有通过改成笼统“高负载”来降低未知率。

## 8. 研究阶段校验结果（实施前）

集中校验完成：71 份源码的 SHA256、Git blob 内容身份、UTF-8 通过；16 条精确源码行断言通过。
使用当前 native/unit_supplementary_explanations.cpp 中原始 C++ regex 声明生成独立探针，
Clang C++17 构建及 12 条匹配行为检查通过：六条真实标签不被对应规则识别；
Recomposer:recompose 已匹配，同时确认 Recomposer:animation 的误匹配。没有据此修改生产规则。
初次探针推翻了“Compose 重组标签漏匹配”的研究假设，现已纠正为宽前缀的误分类问题。
精确行号检查纠正 DrawFrames 发射位置为 DrawFrameTask.cpp:91。
本地文档链接和相关 diff 空白检查通过；输出为本轮目录的 verification.json。
未构建生产内核、未运行实际 AOSP16 帧／全链行为或性能回归，未验证未知率改善；
这些结果不能作为新增能力已经上线或用户问题已经修复的证据。

## 9. P0 实施与集中验收

2026-10-17，按第 6 节顺序落地共用原生链路：

- `native/aosp_markers.h` 提供真实名称阶段视图，组件规则复用同根因 ID。
  新 RV holder／inflate 标签按完整调度的 Running 并集计量；Compose 动画不再误当重组。
  实际 traversal 只在同一唯一应用帧内计独立回调，嵌套 measure/layout、跨正常帧不能累计。
- `analysis_dependencies` 暴露既有应用帧身份解析及原始 RT 任务边界，原交集边界不变。
  `unit_investigation` 从有界查询引用找帧，复用同查询、控制、预算和调查内核，补前帧结束至
  当前 doFrame 前的工作、唯一同进程同 ID 且有重叠的 RT 任务尾部；歧义保持未知。
  无前帧不外推，启动不向启动起点之前扩展；不把主线程等待和 RT 工作相加。
- `unit_supplementary_explanations`、`unit_business`、`analysis_unit` 共用结论生产与准入。
  Fence／启动原范围未带 metric_kind 时按明确调查目的接入，不改统计身份，复制报告详情前完成投影。
  `startup_native_report.py` 仅展示保存的补充结论，不在 Python 重判。
  证据不足的 Running 不屏蔽已有 IO；文件无映射仍保留 dev/ino。

集中验证使用 `outputs/aosp16-p0-20261017/perfsage.dll`，C++17／O3／Werror 构建通过，
10 组原生烟测通过；新 DLL 的 111 项专项和相关回归通过（20.61s）。覆盖实际标签正负例、
重同步诊断非帧、嵌套与跨帧遍历、低 CPU 高等待、RT 尾部／帧前、关联歧义、三入口、
IO dev/ino、同 ID 去重、原生输入／取消／预算／续查及保存结果报告。
源码摘要与产物 SHA256 核对通过；本次增量构建耗时 329.961s，不代表分析耗时。

与修改前 DLL 对照同一合成输入：检测指标、分组、调度状态与原始首条字段／原有证据一致。
首条对象只追加两项 thread_evidence，分别对应 RT 和帧前，不宣称整个对象逐字节相同。
同一合成输入端到端调用为修改前 0.151s、修改后 0.175s；样本过小，不能外推批量性能。
完整收据位于该输出目录的 verification.json、comparison.json、verified-tests.log，
构建日志位于 outputs/aosp16-p0-verified-build.log；冻结输出基线未更新。

未验证：真实设备 AOSP16 未知帧、实际未知率改善、批量吞吐，以及第 6 节 P1/P2 的
GPU／SF／display 和目标内容实际呈现。旧 Python oracle 随其他 Agent 退役，本轮未恢复或
依赖它；原生 ABI 测试通过不等于已经取得设备覆盖率或全链验收。
