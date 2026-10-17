# 帧流水线源码与 Trace 完整性审查

2026-10-17 当前研究顺序调整：按用户要求最高优先级核对
[AOSP 16 完整绘制链](aosp16-drawing-source-study.md)，覆盖帧前／输入、View／Compose／列表、
HWUI／GPU、Buffer／SF／呈现与独立更新旁路。已发现真名与补充规则不匹配、RT 范围裁切等缺口；
不把源码阶段、生产支持和设备采集能力混为一谈，也不只补 draw-VRI 名称。本轮没有修改生产规则。

实施续补见 [NativeWindow／EGL 入口提案](../native-content-entry-proposals.md)：
共享原生关联器继续接通 OH 自绘提交和 AOSP 实际 EGL 交换子树，不改变下文未证实的呈现边界。
事务选择进一步接入 [共同选择语义与多事务详情](../native-rs-transaction-selection.md)，
cache／skip 不再被裸方括号误当普通消费身份；真实执行和图层呈现仍另需证据。

ArkUI 与 RS 内部的进一步研究见 [源码机制与应用贡献](arkui-rs-source-study.md)：
明确队列根节点、实际任务／节点访问、主窗口与子任务计数的不同口径；
核对 node 创建 PID 与 FrameNode 映射的可观测性、RS 交接／缓存／直接合成和排他 CPU 贡献。
同时列出现有启动／Fence 绘制点位分类与空格匹配的静态风险，仅记录，尚未修改生产代码。
该研究第 9 节继续细化点位字段、词法计时范围与业务责任，补核图片 DFX 的特定节点桥，
明确列表／文本／动画计数不能互换、waitForCache 不等于线程阻塞；未接入生产规则。

状态：2026-10-17，仅源码研究与设计修订，未修改生产实现、ABI 或统计口径，未做设备验收。
从属于 [流水线设计](render-pipeline-analysis-design.md)；不是新建一套关联／根因规则。
本轮优先补宿主共有链，随后补框架输出；启动端点作为同链复用项核对。

续查结果与独立的设备证据清单见 [VSync／启动／框架交接续查](render-pipeline-source-continuation.md)。
下表已吸收本次推进；“仍需补齐”不再把已取得的公开发射器或通知路径写成未研究。
DVSync 来源检索、Flutter 混合绘制／输出、缓存离线和 OH／AOSP 多显示的进一步核对见
[混合绘制与多显示续查](render-pipeline-mixed-display.md)。
此前 OH／卓易通专项已收敛到 [OH 原生与卓易通帧](oh-guest-native-frame-chain.md)：
先核应用生产与 RS 消费身份，再共用 RS／输出阶段调查；第三方框架全覆盖后置。
直接 Buffer 的 Flush queueId／sequence、Acquire 与 RS node／seq 是可用公开线索，
已在 donghu 的帧 641527 核实两跳 Binder 与 Queue／Flush／Acquire 的局部实例关系；
续查确认该消费在 RS 475885 内、目标 Surface 参与该批提交，批次 Repaint→350352 的调用与等待可配对；
相邻 475886→350353 是防止最近时间误配的实际反例。逐 Buffer 的硬件快照、精确 signal、其他拓扑和私有适配正文仍未证明。
独立 SurfaceView 不依赖每次新 doFrame 的生产／BLAST 提交路径已核对，见
[目标内容准入设计](content-target-jank-design.md)。当前操作关联、可见性／变换、内容需求和逐内容呈现仍需按实际证据建立，
“主线程没帧”与“应用整体未送显”、“视频有帧”与“操作无卡顿”均不能直接画等号。
AOSP 其他独立更新已补 [RT／原生输出／属性事务／特殊流设计](aosp-content-update-paths.md)，
尤其无 Buffer 的图层变化也可影响画面；媒体／相机服务和厂商每帧实现仍是公开研究／外部证据待办，未声称全审。
当前实施设计明确两项入口：guest Fence 反查 UI／独立生产任务，AOSP／guest 雷达新增目标正常呈现验证分类，
见 [双入口设计](content-target-jank-design.md)。前者不能漏真实生产者，后者不能把“其他线程提交”直接当“非卡顿”；
原始雷达 authority／指标、既有根因与新增验证状态的投影和统计还未接入生产。

## 1. 总体判断与优先顺序

当前是 AOSP、OH、guest 三种宿主模板，加 Flutter、RNOH、WebView 内容子图，
不是六套独立根因引擎。主要缺口是相邻阶段的身份交接、显示端点和采集能力，
而非缺少更多表示阶段名称的关键词。

区分四件事：源码有执行路径、源码实际发射字段、输入确实保留该字段、生产关联已验收。
本轮只推进前两项；前两项成立不能替代后两项。

| 编号／优先级 | 链路与风险 | 本轮推进结果 | 仍需补齐 |
| --- | --- | --- | --- |
| P0-01 | OH RS 主线程→UniRender，错认等待结束、线程与帧边界 | 已找到 RSDrawFrame 包装层的 Render vsyncId，以及同步／异步／单线程三分支 | 实际采集的任务边、参数代次与设备版本验证 |
| P0-02 | OH 渲染→硬件任务，direct composition 被当缺帧 | 已核对两路 RefreshRateParam 来源及捕获、投递、CommitLayers | 多输出、重建与完整图层／提交身份在设备中的可观测性 |
| P0-03 | OH CommitLayers→PresentFence，把监测等待结束当信号 | 已核对 Repaint、TrackFence、异步等待、已完成快路、超时及历史信号读取 | 设备 PresentFence_0 命名与序号来源、真实 fence／display／提交映射，不能凭公开参考宣布完成 |
| P0-04 | AOSP RenderThread→BLAST→SF→DisplayFrame，漏掉明确身份 | 已核对 frameNumber／vsyncId、BLAST 事务、SurfaceFrame 和 DisplayFrame token，以及 FrameTimeline 发射 | 各输入格式是否采集／导出专用数据源、完整图层身份与时钟映射 |
| P0-05 | 错过显示周期判定，固定时长／名义帧率造成误判 | 已补 HGM／连接／receiver／UI deadline 边界；续查官方 OH 6.0 清单、公开索引和候选扩展地址，记录访问失败与范围 | 对应 DVSync 正文仍未取得，不认定闭源；设备的目标内容／显示／提交／signal 身份和能力仍需验证 |
| P0-06 | guest／host 桥，凭同号或最近时间串错 | 保留应用、宿主两端独立身份及明确桥接边界 | 私有桥实现不在公开 OH／AOSP 中；需要设备适配证据或对应公开实现，不能用研究推断替代 |
| P1-01 | ArkWeb 内容帧→聚合→输出，所有 trace_id 被混用 | 已补 SurfaceAggregation、SendBufferSwap、FinishBufferSwap、SwapBufferAck 和 GL Present | HiTrace 未完整输出聚合映射；到系统队列仍缺可采集身份 |
| P1-02 | RNOH revision→ArkUI 消费→RS 事务 | 已核 listener 的独立开关、异步发射、哈希 cookie 与历史时间戳未使用；动画 tick 不传宿主帧 ID | 批次／节点映射及实际消费帧；不能把 marker 或 tick 当唯一宿主帧身份 |
| P1-03 | Flutter Raster→系统提交／混合绘制 | 已补 Texture Layer 的 BuilderNode 输入链、XComponent 类型／导出配置、Software Flush、Vulkan／Impeller swapchain 到 presentKHR；核实部分 Hybrid／Overlay 空接口 | 输出 Texture callback／draw→RS 终点、全部多 view／组件／资源释放与驱动身份；不能把外部输入纹理当输出模式 |
| P1-04 | 启动首内容→窗口／显示，误用首帧通知 | 已补 RS Prepare→异步 callback→SCB session→AbilityRecord／观察者；复读 AOSP 已可见取消和 fully drawn | 真实启动实例到内容提交／呈现、全部复用和多窗口分支、设备采集能力 |
| P1-05 | 多图层／多显示／旧内容复用，工作和丢帧重复归属 | 已补 UiFirst 消费／清除边界、离线任务失败回原层、OH 镜像／虚拟屏 skip／Flush／Fence 合并，AOSP 按 display 取 Fence 与虚拟 sink queue／cancel | 全部 GPU 清理／动态库正文、镜像优化／热插拔／layer stack、下游消费与设备身份；同 node 多任务不按 nodeId 强配 |
| P2-01 | 框架内部耗时→具体优化代码，建议无法落地 | 已从独立 OH 第三方仓补 Blink 样式／布局／PrePaint／Paint 发射和到 cc 的接口；核对 END 参数不保留到 HiTrace | 全部探针、业务栈、具体组件／资源因果与修改验证；核心阶段有点位不等于具备业务调用栈 |
| P2-02 | 帧问题→跨操作／用例／应用／版本优化 | 复用现有同操作身份和共同根因，保留工作实例与证据出处 | 共同可修改位置、共享服务影响与正确性／收益对照；统计相同不等于同一因果 |

P0 是后续实施的关联基础，不表示允许改变既有首条根因或丢帧统计。
尚待设备证据的项必须明确保留，不能将“公开源码已读”写成“完整链路已支持”。

## 2. OH：补齐 RS 内部实际帧交接

下述 G 路径均属 graphic_2d 固定提交
[0fa4396a14a9717472a45ca45f184338760f720a](https://github.com/openharmony/graphic_graphic_2d/tree/0fa4396a14a9717472a45ca45f184338760f720a)，
前缀 G 为 `rosen/modules/`。这些是公开参考，不等同商业 HarmonyOS 的同名实现。

### RS 主线程到渲染

- G/render_service/core/pipeline/main_thread/rs_main_thread.cpp:587 使用 EventRunner::Create(false)，
  Start():998–1003 在该 runner 上 Run；RenderService 是 watchdog 注册标签。
  不能把 RSMainThread 类名、watchdog 标签当成设备 pthread 名。
- 同文件:2652–2655 把 HgmCore 的 timestamp、actualTimestamp、vsyncId 写入 renderThreadParams；
  OnUniRenderDraw():2729–2743 在需要实际绘制时调用 drawFrame_.PostAndWait。
- G/render_service/core/pipeline/render_thread/rs_draw_frame.cpp:160–203 的
  `PostAndWait, parallel type <n>` 有三种执行：同步投递等待完整任务；主线程直接 RenderFrame；
  异步投递后等待条件变量。枚举数值不得凭名称猜测，应按对应版本声明适配。
- 同文件 RenderFrame():75–95 先 Sync，随后 UnblockMainThread，再 Render；
  Sync():247–280 把 stagingRenderThreadParams 移入 UniRender 参数管理器。
  `UnlockMainThread` 发射在:288，`Render vsyncId: <id>` 真正发射在 RSDrawFrame::Render():298。
  这是上一轮只读 RSUniRenderThread::Render 本体时漏看的包装发射器，现已补证。

设计修订：主线程等待只归入实际阻塞区间，其责任可指向相关渲染同步工作；
异步解锁后的渲染继续独立调查，不能将等待结束当作 GPU／整帧完成。
单线程模式允许 application 之外的 RS 多角色共用同一 TID，不构造不存在的跨线程边。
`RenderFrame`、`Sync`、`Render vsyncId` 分别保存，不能统作一段 Render。

### 渲染到硬件任务与直合成

G/render_service/core/feature/hyper_graphic_manager/hgm_hardware_utils.cpp:151–181
根据 directComposition 选择参数：直合成取 HgmCore，其他路径取已同步的 RSUniRenderThread 参数。
因此 CommitLayers 的 vsyncId 并非总能倒查到一段实际 UniRender；缺渲染 slice 不一定是缺帧。

G/render_service/core/pipeline/render_thread/rs_uni_render_composer_adapter.cpp:97–109
将 output 和 layers 交给 RSHardwareThread::CommitAndReleaseLayers。
G/render_service/core/pipeline/hardware_thread/rs_hardware_thread.cpp:246–286
先取得 RefreshRateParam，再按值捕获进硬件线程任务；CommitLayers 的 now 是其中的 frameTimestamp，
不是该 slice 的开始时刻或硬件 signal。硬件任务本身发射在实际执行时，两者必须分开。
同文件:125 创建名为 RSHardwareThread 的 runner；设备 CompThread 仍须适配证据，不能直接改名等同。

设计中的连接键须同时保留 source／RS 实例、任务代次、输出／图层与实际 vsyncId。
同号多个任务或多个输出时不强选一个；共享合成工作不独占算给单一应用。
直合成、nothing-to-update、掉脏帧／熄屏、设备无效、实际 Repaint 分支分别表示。

## 3. OH：补齐提交与 Fence 观测边界

G/composer/hdi_backend/src/hdi_backend.cpp:183–240 的 Repaint 会尝试提交，必要时验证后再次提交；
取回 fbFence 后，在 GRAPHIC_AGP tag 开启时交给静态 SyncFenceTracker("Present Fence")。
该上游名称不是设备 `PresentFence_0` 的发射证明；也不是将 fence FD、计数或 vsyncId 视为同一身份的依据。

Surface 固定提交为
[173b05e1bd01657f1743e97bf24427a3855e7e15](https://github.com/openharmony/graphic_graphic_surface/tree/173b05e1bd01657f1743e97bf24427a3855e7e15)：

| 发射／读取 | 实际语义 | 分析要求 |
| --- | --- | --- |
| sync_fence/src/sync_fence_tracker.cpp:144–187，`<name> <n>` | 若 pending，投任务到 tracker；n 来自 fencesQueued_ | 这是监测投递计数，不是显示 VSync、内核 fence ID 或 Buffer 提交序号 |
| 同处 `<name> <n> has signaled` | 调用时已经完成，直接增计数，不投等待任务 | 不要求每次提交都存在 Waiting slice；短路不是漏帧或未提交 |
| 同文件:235–264，`Waiting for <name> <n>` | 后台 Loop 进入等待，n 来自 fencesSignaled_，并非直接捕获传入的 queued 序号 | 必须核对该版本的序列和并发／快路，不仅按同一数字连接两个事件 |
| 同文件:267–276 与 include/sync_fence_tracker.h:37 | 调用 fence->Wait，所选版本超时为 3000 ms；错误后仍退出该 slice 并推进计数 | 等待结束不能无条件当成功信号；没有结果字段就保留未知 |
| sync_fence/src/sync_fence.cpp:65–90 | poll 等待，超时、错误／无效 FD 与成功分开 | 等待线程可因调度晚于 signal 才返回；等待墙钟不是 GPU CPU 工作 |
| 同文件:139–164，SyncFileReadTimestamp | 所有 sync point 已完成时取最大 timestampNs，否则返回 pending 哨兵 | 优先用可验证的真实 signal 时间；pending、读取失败和无身份不能补正常 |

G/composer/hdi_backend/src/hdi_output.cpp:608–655 读取 thirdFrameAheadPresentFence_ 的信号时间，
并维护历史 fence 环；该读取发生在后续提交处理，不能按读取 slice 的所在帧当作信号所属帧。
`HdiOutput::SyncFileReadTimestamp` 是读取范围；不是这个范围结束时硬件才完成。
fbFence 与各 layer 的 release fence 分开，后者由相应 release 路径管理，不互换。

因此设计同时保留提交、监测投递、监测等待、信号和被读取时间；等待结束只是观测端点之一。
存在 PresentFence 长间隔仍触发既有窗口调查，调查应用帧前工作、长帧及依赖；
但从观测间隔晋升为“该应用确实错过目标显示机会”需补目标身份和端点证据。
用户已约定的设备候选回溯范围及既有启发式不在本轮更改，也不因缺硬件证据丢弃应用侧已确认根因。

## 4. AOSP：补齐 RenderThread→BLAST→SurfaceFrame→DisplayFrame

B 为 frameworks/base 固定提交 99b01a65cc4c104933788b3143285ab6bae65827，
N 为 frameworks/native 固定提交
[2827a4a16b0340ecd07c2d5a6c89991799b362bb](https://android.googlesource.com/platform/frameworks/native/+/2827a4a16b0340ecd07c2d5a6c89991799b362bb/)。

1. B/libs/hwui/renderthread/CanvasContext.cpp:674–695：在有效 VSync ID 下，
   `frameTimelineInfo(frameNumber=..., vsyncId=..., inputEventId=...)` 写出当前 frameNumber 与帧信息，
   并调用 native_window_set_frame_timeline_info。该点在随后的 swapBuffers 前，不能当作成功送显。
2. N/libs/gui/BLASTBufferQueue.cpp:653 给指定 SurfaceControl 的 buffer、fence、frameNumber、producerId
   设置事务；:691–706 按实际 frameNumber 丢弃陈旧 timeline 信息，只有相同 frameNumber 才设置事务 FrameTimelineInfo。
   存在 `Transaction::setFrameTimelineInfo frameNumber: ... vsyncId: ...` 的 instant 发射，
   不是一段同步调用栈；setFrameTimelineInfo():1003–1008 的 scoped 点位只表示先入 pending 队列。
3. N/services/surfaceflinger/Layer.cpp:396–450 建立 buffer 或 bufferless SurfaceFrame；
   同 token 的无 buffer 事务可合并，随后可提升成 buffer frame。没有新 buffer 不自动代表没更新显示。
   :453–505 区分 dropped、presented、queue、acquire 与 layer 身份。
4. N/services/surfaceflinger/FrameTimeline/FrameTimeline.cpp:340–357 从 FrameTimelineInfo.vsyncId 取 SurfaceFrame token；
   :748–875 的实际／预期包分别发 cookie、token、display_frame_token、pid、layer_name，实际包另有 is_buffer、jank 等。
   一个显示帧可引用多个 SurfaceFrame，不按 token 数当成独立显示次数。
5. 同文件:1491–1547 处理对应 DisplayFrame 的 pending present fence，以 getSignalTime 取真正信号；
   pending 等后续处理，越过的未完成前序 fence 可按无效处理。无效 signal 时 SurfaceFrame 分类保留 Unknown，
   不能把未完成或错误端点改成正常。

N/services/surfaceflinger/DisplayHardware/HWComposer.cpp:611–670 区分 display 的 lastPresentFence 与各 layer 的 release fence；
presentAndGetReleaseFences 的返回并不表示 signal 已发生，也可能经过 validateWasSkipped 分支。

### 数据源与时钟限制

FrameTimeline.h:524 的数据源名是 `android.surfaceflinger.frametimeline`。
这些字段是 Perfetto frame_timeline_event 包，不是只凭 B/E 函数栈可完整重建的事实。
FrameTimeline.cpp:1324–1372、1506–1509 使用 BOOTTIME 包时间与显式 mono→boot 偏移策略；
与 ftrace 的时钟统一必须依据真实 trace clock／映射，不能对所有输入无条件再加一次偏移。
trace cookie 只配该数据源的 begin／end；不能把 cookie 当 VSync／Buffer／DisplayFrame token。

旧文本只有 doFrame、DrawFrames、queueBuffer、SF 调用时，仍保留已有可证实关联，
但不得声称具备完整 FrameTimeline。采集未开启、导出丢字段、解析尚不支持分别是能力缺口。
不能凭 data source 缺失断言设备没渲染，或擅自调整冻结的丢帧统计。

## 5. 显示周期判定：不能继续只细化固定时长

本轮补齐事实使用顺序，未改变现有算法：

1. 确认目标实例／内容、显示与相关提交；先处理不可见、复用、无更新和受控节流的适用性。
2. 有有效目标预测／deadline／真实显示机会时，使用该版本语义比较 ready、提交和呈现，
   区分应用迟交、消费迟到、系统执行迟到及显示晚；不能把别的应用的长帧归给当前目标。
3. AOSP FrameTimeline.cpp:568–625 使用 prediction、deadline、present 差和刷新／渲染周期，
   :1053–1183 还区分 SF 执行／GPU、调度、HAL 与预测误差；不是简单的 doFrame 长度阈值。
   这些官方分类是相关阶段证据，不直接等于 PerfSage 的具体可修改根因，不能覆盖既有第一条结论。
4. OH 的 CommitLayers rate／now、应用 VSync 回调、RS vsyncId、present signal 是不同事实；
   动态刷新／DVSync／目标应用节奏下不能用同一个名义周期或裸 ID 差计算确定丢帧数。
   卓易通以宿主 OH 的相关显示机会为依据，但先证明 guest 内容已经接到该宿主输出。
5. 只有长 Fence 观测间隔时保留其窗口调查入口及观测口径；只证明局部长工作时保留局部根因。
   不以证据不足抹掉 IO、调度或已确认的帧前工作，也不把候选帧全部判作已造成硬件丢帧。

应用 ready、GPU ready、硬件提交和显示 signal 分别保留，跨线程耗时取实际依赖与并集，
不简单相加。收益估计需证明关键路径和截止机会，减少某段 CPU 不保证等量缩短呈现延迟。

## 6. ArkWeb：继续补内容聚合到输出

固定 OH Chromium 283607357123a4a8a9b83b6cd12f8b9d9238058a，详见 [专项设计](oh-webview-frame-association.md)。
本轮新增核对 components/viz/service/display/{surface_aggregator,display}.cc 和
display_embedder/{skia_output_surface_impl_on_gpu,skia_output_device_gl}.cc。

| 点位／发射位置 | ID 的真实来源 | 修订后的判定 |
| --- | --- | --- |
| SurfaceAggregation，surface_aggregator.cc:897、2277 | 被解析内容的 begin_frame_ack.trace_id | 属内容流；HiTrace 此参数未同时列出聚合输出 ID 与全部子内容 |
| 聚合的完整 Perfetto 记录，同文件:2233–2269 | display_trace_id 与 aggregated_surface_frame_trace_ids 列表 | 明确是多内容到一显示输出的桥；只有实际采集该结构后才能使用，不从单个 HiTrace 参数补造 |
| SendBufferSwap，display.cc:1223 | swap_frame_data.swap_trace_id，来自 Display 内递增 swapped_trace_id_ | 属显示交换流，不能与内容 trace_id 因数值相同直接相连；需实例生命周期和聚合映射 |
| FinishBufferSwap，skia_output_surface_impl_on_gpu.cc:2441–2447 | frame.data.swap_trace_id，额外受 ARKWEB_SWAP_BUFFER_TRACE 控制 | 发射在 output_device_->Present 之前；名字里的 Finish 不表示交换／GPU／显示完成 |
| SwapBufferAck，display.cc:1319 | params.swap_trace_id | 交换完成回调处理，仍须区分后续呈现 feedback 和物理 signal |

SkiaOutputDeviceGL::Present():270–313 把 frame.data 传往 GL surface，
可走同步／异步 swap 或局部更新；部分 OH 支路委托 implUtils。
这些参数在 C++ 内传递，不代表 `RealSwapBuffers` 的 HiTrace 已输出完整身份。
内容→聚合→输出已有源码依据，输出→特定系统 Buffer 仍须窗口／队列和一次提交的真实映射。

## 7. 启动复用：首帧通知不能替代首内容呈现

G/render_service_base/src/gfx/first_frame_notifier/rs_first_frame_notifier.cpp:28–74：
回调以 PID 注册，但触发集合为 screenId；ExecIfFirstFrameCommit 消耗该 screenId 后投后台任务，
OnFirstFrameCommitCallback 执行时取当前 steady_clock 时间并通知注册回调。
`OnFirstFrameCommitCallback screenId:..., timestamp:...` 的 timestamp 是回调执行时间。

它在硬件任务 rs_hardware_thread.cpp:278 被触发，位置早于后面的 Repaint 和 Fence 处理。
因此这里的“FirstFrameCommit”不是某个 Ability 的首内容被物理显示的证明，
也不是硬件成功提交后的 signal 时间。回调延迟不能全部算应用启动绘制耗时。
启动流水线仍需实例／session／窗口／内容到实际呈现的映射；已确认端点沿用原定义，
没有映射就保留端点类别，不能拿 screen 首次事件当成包名首帧。

## 8. 下一阶段研究与实施门禁

研究优先顺序以最新用户选择为准：先 OH 原生 UI／事务和直接 Surface 到 RS 的实际消费，
再卓易通直接 Buffer 与 guest／host 实例映射，随后共用 RS／CompThread／输出调查与可修改位置。
各第三方框架全覆盖后置；目标显示机会和设备桥证据仍显式保留，不能用缺口阻断已有局部根因。
纯粹没有发射的身份应记录“需要补采集／点位”，不能写成“再研究一个名称即可获得”。
没有公开实现的商业桥列为外部证据需求，不按 AOSP／OH 源码推断其内部架构。

后续实现只在既有 C++ 关联与共用调查组合点接入，不新增 Python 事实投影；
裁切仍先关联最小身份再调查所选工作，索引一次构建，预算／取消／恢复及同帧根因 ID 去重不变。
本轮没有接口或类关系变更，未修改权威 UML 模型、冻结输出、设备配置或报告。

实施后集中验收要增加：RS 三种并行模式、direct composition、无更新、硬件任务排队、
Fence 已完成快路／超时／监测线程调度迟到／多输出、历史 signal、AOSP bufferless 与 buffer 提升、
专用 FrameTimeline 未采集／cookie 与 token 不同／时钟偏移、ArkWeb 两种 trace_id 同号、
FinishBufferSwap 在 Present 前、screen 通知与应用首内容不同，以及选中阶段的共同根因与统计保留。

本轮原始文件、固定提交、摘要和失败尝试在忽略目录 `outputs/pipeline-audit-20261017/`。
只核对列出的发射与控制流范围，不称所有文件／所有分支已审查，未运行构建或实现测试。
