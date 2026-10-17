# DVSync 来源、混合绘制与多显示分支续查

状态：2026-10-17，仅公开源码核对与设计；没有接入生产、设备验收或修改代码。
承接 [上一轮第 7 节](render-pipeline-source-continuation.md#7-公开研究仍待完成不能伪装成设备才能验证)，
并补充 [共同流水线](render-pipeline-analysis-design.md)。以下行号均属于指定提交，不能套用到任意设备版本。

## 1. 来源与审查边界

| 简称 | 固定的公开源码 | 下文路径前缀 |
| --- | --- | --- |
| G | [OH graphic_2d 0fa4396a14a9717472a45ca45f184338760f720a](https://github.com/openharmony/graphic_graphic_2d/tree/0fa4396a14a9717472a45ca45f184338760f720a) | rosen/modules/render_service/core/ |
| F | [OH Flutter engine 390e77283b80eb2708e0bb56d076fa9942727c29](https://gitcode.com/openharmony-tpc/flutter_engine/tree/390e77283b80eb2708e0bb56d076fa9942727c29) | 仓库根；ETS 为 shell/platform/ohos/flutter_embedding/flutter/src/main/ets/ |
| A | [AOSP native Android 16 r1，2827a4a16b0340ecd07c2d5a6c89991799b362bb](https://android.googlesource.com/platform/frameworks/native/+/2827a4a16b0340ecd07c2d5a6c89991799b362bb/) | services/surfaceflinger/ |
| M | [OH 发布清单 4494876ebdc41e50d11d43f1c1f51d1081436948](https://github.com/openharmony/manifest/tree/4494876ebdc41e50d11d43f1c1f51d1081436948) | default.xml、ohos/ohos.xml、chipsets/ |
| K | [OH ArkUI 36e564869291f147d2675c1098dae483eca47ba5](https://github.com/openharmony/arkui_ace_engine/tree/36e564869291f147d2675c1098dae483eca47ba5) | frameworks/core/components_ng/pattern/ |

只审查列出的调用、发射与分支，没有声称完整仓库、全部框架版本或驱动已审完。
F 与 G 分别固定，不能据此证明它们就是同一设备的构建组合。
原文、逐文件摘要、错误路径和文档检查收据保存在 outputs/pipeline-mixed-display-20261017/；
这些研究材料不进入生产事实或版本缓存。

## 2. P0：DVSync 扩展检索结果

优先检索扩展正文，而不是继续用外围调用点猜内部策略。本轮仍未取得对应扩展实现。

| 检索面 | 实际取得／失败结果 | 能得出的结论 |
| --- | --- | --- |
| 固定 G 的构建入口 | 上轮已核 graphic_config.gni:154–177、composer/vsync/BUILD.gn:65–72、149–157 对 graphic_2d_ext/dvsync/dvsync_2 与 libdvsync 的引用 | 扩展是外部依赖；RS_ENABLE_DVSYNC 与 RS_ENABLE_DVSYNC_2 不能混用 |
| 官方 M 发布清单 | default.xml:2–7 指向官方 Gitee／GitCode 与 OH 6.0；ohos/ohos.xml:183 有 graphic_graphic_2d 项目；已读 default、ohos、chipsets/all 及其三个 chipset include，未发现 graphic_2d_ext／dvsync 项目声明 | 只说明该版本这组清单未直接列出扩展，不能证明其他产品清单或源码渠道不存在 |
| 公开网页索引 | 检索 graphic_2d_ext、dvsync_controller.cpp、DVSyncDelay／ToDelay、dvsync_2／dvsync.h 等组合；命中官方 graphic_config.gni 的引用，未命中可核对的扩展正文 | 记录为“对应实现来源未取得”，不能写成已证实闭源 |
| 候选仓库地址 | GitHub／GitCode／Gitee 的 openharmony/graphic_graphic_2d_ext 页面均未能通过网页工具取得；GitHub 搜索 API 也未取得有效结果 | 工具不可访问不是 HTTP 404，也不是仓库不存在的证据 |
| 官方 live master 构建入口 | [graphic_config.gni](https://github.com/openharmony/graphic_graphic_2d/blob/master/graphic_config.gni) 搜索结果有 path_exists 的扩展检查 | 仅作来源线索；master 与固定 OH 6.0 条件不同，不混合推导设备启用条件 |

本轮边界仍是：公共 distributor／generator／receiver 的预执行、跳过、改时间戳、延期调用可研究；
扩展内部如何选预测窗口、取消／合并交付、计算 deadline 与回退，尚未证实。
不给这些内部行为发明 Trace 名称、ID 或丢帧公式。

后续优先取得与构建匹配的扩展仓、发布包或明确的上游来源；设备构建宏与实际交付证据另列在
[D1／D2](render-pipeline-source-continuation.md#6-单独列出必须依赖真实设备或对应构建证据)。
没有扩展正文时，仍可分析已证明的 UI、渲染、提交、等待和 IO 根因，不能因此屏蔽局部正向证据。

## 3. Flutter：将混合绘制拆成有源码支撑的子图

### XComponent 输出与 PlatformView 输入必须分开

F/ETS/embedding/ohos/FlutterPage.ets:25 默认 XComponentType.SURFACE，:63–88、144 起创建
带 libraryname='flutter' 的 XComponent，并把 onLoad／onDestroy 转给 FlutterView 的 Surface 生命周期。
同一 Stack 中还绘制 DynamicView 子节点。这证明宿主节点可以与引擎输出共存；
XComponent 的 type 是输入属性，不是 Trace 中自动出现的输出模式或跨帧身份。

F/ETS/plugin/platform/PlatformViewsController.ets:304–310、356–395 的实际纹理分支：

```mermaid
flowchart LR
  P[PlatformView 原生组件] --> B[BuilderNode / NodeContainer]
  B --> T[RENDER_TYPE_TEXTURE + 注册的 surfaceId]
  T --> I[引擎注册的输入纹理]
  I --> R[Flutter Raster 内容采样]
  R --> X[Flutter 输出 XComponent / NativeWindow]
  X --> S[RS 消费目标内容]
```

configureForTextureLayerComposition 先 registerTexture 取 surfaceId，再用
EmbeddingNodeController.setRenderOption(..., RENDER_TYPE_TEXTURE, ...) 创建 NodeContainer。
F/ETS/embedding/ohos/EmbeddingNodeController.ets:36–45、119–127 将 surfaceId 与 type 传入
BuilderNode，build 原生组件并取 FrameNode。PlatformViewWrapper.ets:35–70 主要维护模型与尺寸／位置，
不是独立的硬件提交器。现有外部纹理 Acquire／Release、后台排空语义继续见
[Flutter 输入续查](render-pipeline-source-continuation.md)。

因此上图的纹理是 Flutter 的输入；不能把它误写成“Flutter 输出 Texture 后必经另一段 ArkUI 绘制”。
若输出本身选择 XComponent TEXTURE，另建宿主消费子图，必须再核对该版本 ArkUI 的实现和可观测身份。
本轮只核实输出 type 可传入，未完成该分支到 RS 的全部消费链。

补核 K/xcomponent/xcomponent_pattern.cpp:179–218：SURFACE 绑定专用 renderContext，
TEXTURE 使用节点 renderContext，SetIsTexture(true) 并注册 Buffer callback，二者都取得 surfaceId。
:713–716 另有“SURFACE 类型但 NodeRenderType 为 TEXTURE”的导出分支；:1556–1589
经 renderContext 的 DoTextureExport／StopTextureExport 切换树连接。
K/node_container/node_container_pattern.cpp:159–196 在需要导出时读取 export SurfaceId，
父 NodeContainer 已导出 Texture 时提前返回。因而必须区分 XComponentType、NodeRenderType
与引擎外部输入纹理，不能用一个 Texture 标签合并三种关系。
上述字段在控制流中存在，不证明已经发到 Trace；Buffer callback／draw／RS 消费终点仍待追查。

### 不把空接口画成已经实现的 Hybrid／Overlay 链

F/ETS/plugin/platform/PlatformViewsController.ets:101–108 进入 createForPlatformViewLayer，
但 :351–354 的 configureForHybridComposition 只有日志；:472–496 中 initializeRootImageViewIfNeeded、
onDisplayOverlaySurface、onEndFrame、finishFrame、destroyOverlaySurfaces 是空方法；
onBeginFrame 只清理集合，createOverlaySurface 返回包含内部序号的对象。
F/shell/platform/ohos/platform_view_ohos.cpp:474–477 的 CreateExternalViewEmbedder 返回 nullptr。

这些范围不能提供 Android 风格 Hybrid Composition 的逐帧 overlay 合成证据，
也不能将 overlay 内部序号当 Buffer 或 RS node 身份。
这只描述此固定提交的接口，不断言 OH 所有版本或所有 PlatformView 都不可用；
已有 Texture Layer 路径与独立原生组件仍按实际工作调查。
这里的 Log／模型操作不能凭函数名生成同名系统 Trace。

### Software 与 Vulkan／Impeller 输出边界

| 分支／实际工作 | 固定源码位置与已有点位 | 关联限制 |
| --- | --- | --- |
| Software | F/shell/platform/ohos/ohos_surface_software.cpp:100–119 创建／复用 Raster backing store；:128–237 请求 NativeWindow Buffer、映射／复制像素、FlushBuffer 并检查返回值 | 该函数体主要是日志，不存在据函数名就可假设的 PresentBackingStore Trace；Flush 成功不等于物理呈现 |
| Vulkan Surface | F/impeller/renderer/backend/vulkan/surface_context_vk.cc:152–174 通过 vkCreateSurfaceOHOS 把 OHNativeWindow 包装为 Vulkan Surface；:66–80 建立 KHR swapchain | NativeWindow 是跨向 OH 的接口；驱动如何转成系统队列身份尚未核对，不能强行要求 EGL swapbuffers |
| Acquire | 同文件:88–100 有 impeller 类别的 AcquireNextSurface；swapchain/khr/khr_swapchain_impl_vk.cc:388–436 等待复用同步 Fence、acquireNextImageKHR，区分失败／out-of-date | 同步 Fence、swapchain image index 与系统 present fence 分属不同身份；image index 随 swapchain 代次复用 |
| Submit／Present | 同 swapchain 文件:493–501 把 image/index 交给 Present；:569–617 带 present_ready semaphore 调 graphics queue；queue_vk.cc:26–28 加锁后调用 presentKHR | 函数返回 true 的分支也包含 suboptimal／out-of-date／surface-lost 等处理；不能只看返回或 CPU slice 结束认定显示成功 |
| 期望时间 | F/shell/platform/ohos/ohos_surface_vulkan_impeller.cpp:164–196 的 SetPresentInfo Trace 只给 damage，实际设置 DESIRED_PRESENT_TIMESTAMP 前减去 2ms | 不是 Flutter frame_number、系统 Buffer sequence、真实 signal 或硬件 deadline |
| Surface 生命周期 | 同文件:65–69 teardown 清 swapchain，:98 发 SetNativeWindow；:123–145 是预热准备 | 切换／重建要断开旧 image-index 身份；预热输出不自动归到新窗口首帧 |

本轮补的是这些调用与已有发射边界，未补造缺失的 frame_number→swapchain image→Buffer sequence。
GL 的现有源码核对继续有效；文件中有 GL Impeller 类不等于工厂实际选择它。
三种后端共享 Raster、队列回压、Fence／调度等根因，不各维护决策规则。

## 4. OH：物理屏、镜像、虚拟扩展屏是不同输出分支

G/pipeline/rs_processor_factory.cpp:28–46 按 CompositeType 选择实现：
SOFTWARE_COMPOSITE→RSVirtualScreenProcessor，HARDWARE_COMPOSITE→RSPhysicalScreenProcessor，
UNI_RENDER_COMPOSITE→RSUniRenderProcessor；GPU 条件下 MIRROR／EXPAND→RSUniRenderVirtualProcessor。
不能因文件名相似，把旧分离渲染的 RSVirtualScreenProcessor 和 UniRender 的虚拟屏路径串行相接。

G/drawable/rs_screen_render_node_drawable.cpp 的分支与点位：

| 路径 | 已核对位置／Trace | 设计意义 |
| --- | --- | --- |
| 输出身份 | :634–652 的 RSScreenRenderNodeDrawable::OnDraw[screenId][nodeId]，并带 dirty、screen、active、vsyncRefreshRate | screenId 与 RS nodeId 分开存；后者不能代替前者；Trace 中的 rate 不单独证明目标刷新机会 |
| 主动跳过 | :667–682 的 VirtualExpandScreenNode skip、SkipFrame, screenId:..., strategy:..., interval:..., refreshrate:... | 需区分 dirty 策略跳过、刷新率策略跳过、未执行、缺证据，不能统判供给不足 |
| 镜像／扩展 | :696 起从 MirrorSourceDrawable 进入不同分支；:727–798 可以 Flush 扩展 renderFrame 或绘制虚拟 canvas 后 PostProcess，随后返回 | 分支不必经过后面的物理屏 CommitLayer；同一源内容可服务多个输出 |
| 跨屏图像复用 | :780–786 的 DrawExpandScreen cacheImgForMultiScreenView 保存 snapshot | 建立源内容到派生输出的依赖，不新建一次应用产出，不重复统计应用耗时 |
| 物理输出主体 | :976–981 的 RSScreenRenderNodeDrawable Flush；:997–1032 的 CommitLayer 按 screenNodeId 筛选硬件图层并 PostProcess | 这些是局部工作，最终沿已核硬件任务和目标 output 的 Fence 继续查；名称不等于独立硬件 signal |

SkipFrameByInterval():1113–1127 按刷新周期与 skipFrameInterval 判断；
SkipFrameByRefreshRate():1130–1149 按该屏 expectedRefreshRate 和 RS VSync 时间推进 next refresh。
这是目标输出的策略状态，不可拿另一个屏的名义频率套入，也不等于已研究 DVSync 内部算法。

G/pipeline/render_thread/rs_uni_render_virtual_processor.cpp:54–58 对 PAUSE 返回失败；
:106–143 按 virtualScreenId 取 ProducerSurface，以 Surface uniqueId 缓存／重建 RSSurface，再 RequestFrame。
:469–481 设置 UI 时间戳并 Flush；随后 :426–465 把 renderFrame 的 acquireFence 合并到相关
hardware-enabled Drawable 的 Buffer，跳过 protected layer，避免 Buffer 过早释放。
已有点位包括 Init Make rssurface from producer Screen(id ...)、可选的 PostProcess FlushFrame succeed、
以及 fence merged id:... name:...；后一个 id 实参是 nodeId，不是 fence FD／present sequence。

该 Fence 合并是资源寿命依赖，不能画成“虚拟屏已经物理送显”的箭头；
ProducerSurface 的下游可能继续消费，源码到此尚不足以给编码／投屏端最后显示时间。
镜像源、目标虚拟屏、目标 queue 与重建代次都需保留，不把全局相同 vsyncId 当每个输出唯一提交键。

## 5. UiFirst 消费、缓存释放和离线合成

### UiFirst 的“完成”“消费”“清除”是三个节点

G/feature/uifirst/rs_sub_thread_cache.cpp:439–464 的 UpdateCompletedCacheSurface id:...
在缓存有效时交换当前／completed Surface、纹理和所属线程；无效直接返回。
:922–955 的 DrawUIFirstCache_NOSTARTING 无缓存时可能因 canSkipWait 直接返回，
否则 WaitNodeTask 后尝试更新；最终 DrawCacheSurface():229–285 取 completed image 并绘制。
DealWithUIFirstCache :1026 起发名称、nodeId、type、cacheState，:1067–1069 可发 reuse failed。
仅出现进入或 update 点位不足以证明本次新缓存被成功消费。

:109–133 的 ClearCacheSurfaceInThread／ClearCacheSurfaceOnly 带 nodeId，
通过清除回调移交 Surface 及线程索引；:469–496 区分仅清当前与清 completed，VK cleanup helper 也分别处理。
这证明资源生命周期分支，未证明异步销毁／GPU 释放的最终时刻。
G/feature/uifirst/rs_draw_window_cache.cpp:103–185 的 DealWithCachedWindow node[...] name
是另一条快照复用路径，检查已有子线程缓存、跨节点／镜像／HDR 条件后绘制 image；
:223–230 的 ClearCache 清 image 引用。不能把两个 cache 类的同 nodeId 当同一缓存代次。

设计保留“生产任务→有效 completed cache→实际 Draw→失效／清除”的局部链。
旧缓存复用可避免本次生产；若目标需要的新内容未进入消费，需先证明内容新鲜度与关联，
才进一步调查缓存任务、等待或失效源，不能仅凭少一次 SubDraw 命名丢帧根因。

### HPAE 离线合成是可失败并回到原图层的支路

G/drawable/rs_screen_render_node_drawable.cpp:1183–1202 为目标 screen 的硬件图层预投任务，
taskId 实参是 UniRender 的 vsyncId；:1008–1013 在建层处消费离线结果；
:1169–1180 处理失败则清 useDeviceOffline，允许继续用原图层。
G/pipeline/render_thread/rs_uni_render_processor.cpp:371–397 区分是否已异步投递，
等待成功且 taskSuccess 为真、CreateOfflineLayer 非空后才加入 layer。

G/feature/hwc/hpae_offline/rs_hpae_offline_processor.cpp:73–98 动态加载
libdss_enhance.z.so 的 ProcessOfflineSurface／GetOfflineConfig；本轮未取得该库实现。
:259–321 请求目标 Buffer，等待输入 acquire 与离线输出 release Fence，处理后 Flush／消费；
:323–378 标记结果并投递，:406–414 等待结果。
实际 Trace 包含 hpae_offline: ProcessOffline、hpae_offline: Wait for node offline process，
另有可选 Wait Offline Acquire & Release Fence.；后者一段包住两类等待，不能从总时长独断哪一个慢。

同目录 rs_hpae_offline_process_syncer.cpp:22–37 按 taskId 注册，重复拒绝；
:51–63 取 future 时从池移除；:65–94 区分缺 future、超时与完成结果。
Register task [...] 是可选点位；Wait for offline task. 的 Trace 名称不带 taskId。
不能根据代码内有 taskId 就宣称任意文本 Trace 已能无歧义关联全部离线任务或多图层。
超时后任务仍可能继续完成；等待超时、处理失败、回退原图层、最终成功送显分别保留。

离线支路复用共同线程／Fence／锁／IO 根因，必要时追处理线程；
不把 UniRender 等待加上离线线程工作再次算影响，不因进入 ProcessOffline 就断言 HPAE 内部瓶颈。

## 6. AOSP 多显示／虚拟输出对应分支

A/CompositionEngine/src/Display.cpp:405–441 通过 DisplayIdVariant 取得 HalDisplayId，
未连接或没有 HAL display 时返回已有的 Output fences；其他路径按该 display 调
presentAndGetReleaseFences、getPresentFence，并按该输出图层读取 release fence。
A/DisplayHardware/HWComposer.cpp:632–664 按 mDisplayData[displayId] 操作，
区分 validate 已跳过的命令执行快路、earliestPresentTime 等待和实际 present。
SFTRACE_CALL 的 presentAndGetReleaseFences 不自带 displayId 参数；
wait for earliest present time 是主动时间控制，不可仅凭睡眠状态命名异常阻塞。

A/DisplayHardware/VirtualDisplaySurface.cpp:184–224 的 advanceFrame 仅在 HAL 虚拟屏分支设置
outputBuffer，区分 HWC 与 GPU／Mixed，并检查输出／FB slot；
:238–283 的 onFrameCommitted 读取该 display 的 retire fence，Mixed 时释放 scratch，
需要更新才 queue 到 sink，否则 cancelBuffer 以避免重复合成循环。
:372–379、460–463 的非 HAL 虚拟输出则直接委托 sink dequeue／queue，不能强制套上述 HWC 支路。
这些方法中的 VDS_LOG 不是逐事件 Trace 发射；缺少相应可观测对象时保留未知。

设计要求输出实例带平台、source、物理／虚拟类型、display 与重建代次；
应用内容可一对多地连接输出，同一工作可被复用，但呈现端点与影响分别按输出证明。
虚拟输出完成不等于物理 panel signal，sink 再消费的端点另外建边。
本轮未穷尽 AOSP mirror layer、全部 layer stack／热插拔／多窗口和每个 HWC 驱动路径。
卓易通仍用 guest 与 host 各自输出身份，已研究的 AOSP／OH 分支不自动证明私有桥实现。

## 7. 更新后的缺口与实施验收设计

| 优先级 | 公开研究还需完成 | 与之不同的设备／构建证据 |
| --- | --- | --- |
| P0 | DVSync 对应扩展正文／版本与内部发射器，本轮检索未取得 | 实际启用宏、延期／跳过交付、目标 display 的机会与真实 signal |
| P1 | 输出 XComponent TEXTURE 到 ArkUI／RS 的完整消费；全部 Flutter 多 view、平台组件及后端资源释放 | 引擎／view／Surface／queue 的实例映射、构建组合、输入是否保留帧身份 |
| P1 | UiFirst 所有 GPU 清理回调终点、其他 cache 类型和 HPAE 动态库正文 | 本轮 cache 代次、离线任务及图层身份、成功／回退证据 |
| P1 | OH 全部镜像优化／跨屏权限／热插拔重建，AOSP mirror layer 与多 layer stack／驱动分支 | 实际源屏→目标输出、独立刷新／暂停策略、下游编码／投屏消费端点 |
| P1 | RN 全部架构／原生动画／节点事务与启动复用／热启动／多窗口分支，未在本轮扩展 | 业务栈、具体实例关联；未审代码仍归公开研究，不推给真机 |

后续实施仍止于设计中的原生公共组合点：子图给身份、证据与工作范围，共用根因规则。
仅应用侧／仅 RS 侧裁切时允许读取必要关联身份，不因此调查所有被引用线程。
缓存、软件、GPU、设备离线与虚拟输出都是条件分支，不新增固定串行屏障。
不增加 Python 中间事实，不改变原始首条根因、统计、半开区间、顺序、预算、取消和恢复。

待实施后的集中验收补充：Texture 输入与输出互不混配；空 Hybrid 接口不造提交；
swapchain 重建后不复用旧 image index；两个 display 同 vsync 不互串 Fence；
虚拟屏策略 skip／pause／无新内容 cancel 与真正迟交分开；cache invalid／复用／清除不冒充新帧；
离线重复 taskId、缺 future、超时后完成、处理失败后原图层回退都保留未知与真实成功边界。
同一生产工作多输出只引用一次共同证据，等待与责任线程不重复求和。

本轮集中检查文档链接、格式与研究收据；不运行实现测试，不以文档完成宣称生产能力已实现。
