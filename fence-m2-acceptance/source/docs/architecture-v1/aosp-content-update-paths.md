# AOSP 内容更新路径与丢帧分析设计

状态：2026-10-17，仅源码研究与设计；未修改生产代码或运行实现测试。
扩展 [按操作、目标内容与呈现判断丢帧](content-target-jank-design.md)，共用
[流水线角色与根因](render-pipeline-analysis-design.md)，不按 API／框架新建根因引擎。
覆盖的是代表性机制与准入边界，不宣称所有 Android 版本、媒体服务、GPU／HWC 驱动已经审完。

## 1. 固定来源与核对范围

- B：[AOSP base 99b01a65cc4c104933788b3143285ab6bae65827](https://android.googlesource.com/platform/frameworks/base/+/99b01a65cc4c104933788b3143285ab6bae65827/)，Android 16 r1 参考。
- N：[AOSP native 2827a4a16b0340ecd07c2d5a6c89991799b362bb](https://android.googlesource.com/platform/frameworks/native/+/2827a4a16b0340ecd07c2d5a6c89991799b362bb/)，同前轮固定参考。

原文与逐文件摘要沿用 outputs/oh-guest-native-20261017/；下面是实际读取的选定函数／分支。
源码有函数不等于 Trace 一定含同名事件；列中没有确认的发射器，不因方法名自行生成点位。
公开 AOSP 语义不能证明卓易通每个移植接口等价；设备适配及跨域身份继续单独验证。

## 2. 两种缺失不能当作失败：无 doFrame、无新 Buffer

需要识别的是“目标内容或目标图层状态是否按需求更新”，不是只识别 UI 绘制帧。
除当前已核的 SurfaceView 生产线程外，下列路径都进入统一内容图：

| 机制 | 已核对的固定源码／真实工作 | 取证与关联要求 |
| --- | --- | --- |
| RenderThread 自驱动画 | B/libs/hwui/renderthread/CanvasContext.cpp:546–554 在不需 UI redraw 时自行 postFrameCallback；:954–998 经 doFrame→prepareAndDraw，MODE_RT_ONLY，FrameInfoFlags::RTAnimation，再 draw／waitOnFences；RenderThread.cpp:368 起派发 callback | 应用可以初始化一次后由 RT 继续帧循环；实际发射 prepareAndDraw 加 RT VSync ID，不强求每次同帧 UI DrawFrames／postAndWait 或主线程 doFrame；requiresUiRedraw 和开关分支不能忽略 |
| RenderThread 动态图像更新 | 同 CanvasContext.cpp:558–572 根据 animatedImageDelay 直接或延时投下一帧 callback，捕获 generation 防止旧任务继续 | 内容有自身节奏，等待定时任务不自动异常；区分等待下一幅内容与执行慢，不能把动画 GIF／图片的每次更新都要求经过主线程；不是所有动态图像实现都走该路径 |
| GLSurfaceView／应用 GL 渲染循环 | B/opengl/java/android/opengl/GLSurfaceView.java 的 GLThread；:1572–1579 在 onDrawFrame 的 VIEW Trace 中调用 Renderer，随后 swap；:1628–1631 由 requestRender 或 CONTINUOUSLY 决定是否可绘制 | GLThread 与 HWUI RenderThread 是不同生产者；按 Surface／EGL 关联队列，WHEN_DIRTY 不要求连续更新，onDrawFrame 与 eglSwapBuffers 成功、实际消费分开 |
| 自定义 Surface Canvas | B/core/java/android/view/Surface.java:570 起 unlockCanvasAndPost；:621 起 lockHardwareCanvas；:1448–1457 的 HwuiContext 在解锁后 createRenderRequest.setVsyncTime(System.nanoTime).syncAndDraw | 软件 Canvas 和硬件 Canvas 分开；后者仍可使用 HWUI，但入口不必是应用 Choreographer，不能只因有 RenderThread 就要求主线程帧号配对；锁持有／记录／提交是不同工作 |
| NDK／游戏等原生 Vulkan 输出 | N/vulkan/libvulkan/swapchain.cpp:2618 起 QueuePresentKHR；该实现的输出流程在 :2551 调 ANativeWindow queueBuffer，另有 swapchain／显示定时／shared 模式分支 | 生产线程由实际 Surface／swapchain／任务识别，不看线程名；只看 present 或 queue 调用不能证明成功送显；swapchain image index、Buffer／提交代次和应用 VSync 分域 |
| 解码器向 Surface 输出 | B/media/java/android/media/MediaCodec.java:751–779 描述 Surface 输出；:4323 起 releaseOutputBuffer(index, render)，:4376–4409 的时间戳重载传入 render／updatePts，再到 native；:2652 起可换 output Surface | 这是 producer 来源扩展，可由媒体线程／服务／硬件生产，复用已有 Surface 路线；render=true 与期望时间不是实际显示成功，Surface 切换必须分实例；媒体服务内部和厂商解码器正文尚未全审 |
| Camera 重复请求向目标 Surface 输出 | B/core/java/android/hardware/camera2/CaptureRequest.java:54–80 定义请求的目标 Surface 集合与重复请求，包含预览 SurfaceView／SurfaceTexture／ImageReader 的不同目标 | 不要求每个输出都由应用线程绘制；按 session／stream／目标 Surface 关联，不能把 ImageReader／编码输入等非显示输出直接当上屏图层；本轮核接口与数据目标，camera service／HAL 每帧生产细节仍待查 |
| SurfaceControl 直接 Buffer／属性事务 | B/core/java/android/view/SurfaceControl.java:4437 起 setBuffer；:3303 setPosition、:3475 setAlpha、:3538 setMatrix、:3839 reparent、:3864 setColor；:3180–3191 apply 调 nativeApplyTransaction | 显式 setBuffer 可直接产生内容提交；位置／矩阵／alpha／裁剪／颜色／父层变化可以没有新 Buffer 仍改变画面。按 transaction／layer／状态代次追消费，不能靠缺 queueBuffer 判未送显；apply 出现不是更新成功或可见性证明 |
| 系统／窗口动画控制图层 | B/services/core/java/com/android/server/wm/SurfaceAnimationRunner.java:95–107 在 SurfaceAnimationHandler 获取 Sf Choreographer；:250–252 把动画作用于 leash；:270–281 合并并提交带 FrameTimelineVsync 的事务 | 动画驱动者可能在 system_server，应用 UI／像素生产可以静止；沿 leash／子树／事务归属定位操作目标，不把 server 的 doFrame 当应用 doFrame。不是 SurfaceFlinger 自动生成所有动画 |
| Sideband／tunneled 内容 | N/libs/gui/Surface.cpp:184–185 设置 sideband stream；N/services/surfaceflinger/Layer.cpp:1085–1107 切换 sideband、清普通 Buffer 状态并请求 layer update；MediaCodec.java 有 tunnel ready 控制接口 | 普通逐帧 BufferQueue／CPU 事件可能不足；按 stream／layer／display 与硬件能力记录覆盖，不能要求每幅画面都有 queue／acquire。stream 已建立或 first-ready 回调都不证明连续内容正常；厂商硬件每帧路径尚未取得 |
| Shared Buffer／auto-refresh | N/libs/gui/Surface.cpp:2399–2425 配置 shared／autoRefresh，:1238、1363 起对已排队 shared slot 有快路；N/services/surfaceflinger/FrontEnd/LayerSnapshotBuilder.cpp:321–323 以 snapshot.autoRefresh 设置 contentDirty／hasReadyFrame | slot／Buffer 可复用，SF 有刷新需求不等于 producer 已写入新内容；不能用 queueBuffer 次数或固定 Buffer ID 判断画面是否停止。需要该模式真实启用、写入同步和消费证据；普通旧内容复用也不是 auto-refresh 的启用证明 |
| 跨进程嵌入内容 | B/core/java/android/view/SurfaceControlViewHost.java:48–55 的 SurfacePackage 可把其他进程的 View 层级嵌入；SurfaceView.java:2179 起 setChildSurfacePackage | 宿主应用没帧不代表嵌入内容无帧。内容进程可能仍有自己的 UI／RenderThread，按 package／child Surface／layer 映射，不只扫宿主 PID，也不扫描全系统任意线程充当目标 |

上表不是互斥类别。例如 Camera→SurfaceTexture→GL→显示 Surface，解码→SurfaceView→BLAST，
或远程 View→嵌入 Surface 都是多段组合；一段的输出可以是下一段的输入，不能每经过一个 API 就累计一次显示帧。
GLSurfaceView 本身属于独立 Surface 生产的具体机制，媒体／相机是生产来源，跨进程是拓扑，
Bufferless／sideband／auto-refresh 是更新或消费方式；组合这些维度而不创建排列组合的根因规则。

## 3. TextureView 必须按输入、宿主采样与输出拆分

B/core/java/android/view/TextureView.java:481、527、868 在相应路径设置 SurfaceTexture 的 listener 与
宿主 mAttachInfo.mHandler；:927–930 的 mUpdateListener 调 updateLayer／invalidate，
:428–434 的硬件 draw 路径调用 applyUpdate。它可以接收异步生产纹理，但不是
“看见生产者的新 Buffer，就证明像独立 SurfaceView 一样已经被系统显示”。

关联分段：外部 producer／输入队列→SurfaceTexture 更新／宿主采样→实际 HWUI 或对应输出提交→显示。
普通回调触发 View 更新；同一版本 CanvasContext 也有 solelyTextureViewUpdates／RT_ONLY 的处理，
因此既不能断言 TextureView 每幅都必有全新主线程 doFrame，也不能断言从不依赖 UI。
按真实分支、内容代次与输出身份判断，输入通知不是最终上屏或一条通用新帧。
帧被替换／合并、暂停、Surface 重建、不可见以及有新纹理但宿主未及时采样分别保留。

类似原则适用于离屏 EGL、ImageReader、编码输入、截图／虚拟显示：
它们证明某一内容生产／消费，不自动证明用户可见；必须继续找到显示输出或当前操作真正要求的端点。
前轮第三方框架设计继续作为内容子图，不能把普通 Android TextureView 直接套 OH ArkWeb 的移植层身份。

## 4. 统一设计中的证据对象与准入

沿用八个角色，application 表示实际目标内容任务，不局限宿主主线程；
application_render 可承载 HWUI／GL／原生输出的实际渲染任务；
跨进程内容的任务保留真实 owner 与宿主目标的映射。system_composition／composition／presentation
仍是实际系统消费、提交和呈现，CPU、调度、IO、锁等根因只使用共同规则。

设计中补三类不同更新证据，不在本轮定义新的外部 ABI／配置：

| 更新对象 | 关联所需身份 | 不允许作为充分证据 |
| --- | --- | --- |
| 像素／Buffer 内容 | 内容实例、queue／Surface／layer、Buffer、提交代次、输入到输出任务边、目标 display | 仅 doFrame、回调次数、裸 frameId、复用 slot、queue 方法进入或 unrelated swap |
| 图层状态／无 Buffer 事务 | layer／leash／子树、transaction／状态代次、实际变更、事务消费与目标输出 | 只有 apply 次数或动画标签；没有新 Buffer 不能作失败反证 |
| 特殊流／重复消费 | stream／shared 模式的确证、同步与目标内容、实际输出／硬件端点及覆盖能力 | stream 存在、autoRefresh=true、相同 Buffer 被多次显示都不能单独证明新内容及时 |

执行顺序不变：当前操作需求→必要目标集合→实际生产／状态更新→目标消费／提交→可见呈现。
操作如果是窗口位移，旧像素＋及时变换可以满足；如果是视频内容变化，旧像素重复显示不能满足；
如果是点击按钮且视频持续播放，两条目标各自判断。其他 PID 的无关帧不能补齐宿主当前目标。
目标内容 PTS／动画时间／请求需求与 panel VSync 分开，不能把 90Hz 面板上的 30fps 内容机械判为断供。

以下禁止项在普通帧、Fence、启动与操作分析中统一生效：

- 没有主线程 doFrame → 应用未绘制／未送显。
- 没有 DrawFrames 或没有新的 queueBuffer → 没有任何有效可视更新。
- 工作线程、媒体或系统线程有新帧 → 当前操作一定正常。
- sideband／shared／TextureView 有配置或输入通知 → 已经证明实际可见新内容。
- 固定名称、同 PID 或同帧号 → 自动确定所有支路的内容身份。

不满足准入时，只限制对应结论；不能把已有局部正向根因全部改为未知，也不能生成无依据的新“待确认”根因。
标题、ID 和去重继续共用；统计范围记录目标内容和实际责任者，不复制等待／工作，也不重算冻结丢帧总量。
新增状态／采集模式需要未来接口契约和行为验证，不靠 Python 或报告私自补判。

## 5. 实施优先级与尚未核对的来源

| 优先级 | 应接入的设计组合点 | 仍需补证／研究 |
| --- | --- | --- |
| P0 | UI／独立 Surface／RT 自驱统一枚举目标生产任务，Bufferless 事务作为并行目标更新 | 设备实际宏／发射与身份；不默认这些 AOSP 16 点位都在卓易通内核存在 |
| P0 | 按 operation→目标层级与多内容需求执行未送显准入，避免只依赖同帧 RenderThread | 真实操作映射、可见性／变换、跨域 queue／layer 与呈现能力；本轮文档不是生产支持 |
| P1 | TextureView 输入到输出、GL／原生／Canvas 生产、远程内容映射 | 具体应用／框架栈、业务内容与输出映射；Native EGL／厂商驱动全分支并未完成 |
| P1 | 媒体／相机生产和特殊流的覆盖状态；按实际外部责任线程调查 | MediaCodec／Camera service、codec／HAL／sideband 硬件实现的完整逐帧链；本轮仅核公开接口及 SF 边界，不伪称已全审 |
| P1 | shared／autoRefresh、重复内容／低频需求分代与跨输出复用 | 实际启用模式、生产同步与可见新鲜度，不能从一个属性推算全部显示帧 |

公开仍可查的媒体／相机服务实现继续作为研究待办，真实设备的对应库、映射、采集和硬件端点另列；
不把“服务源码未读完”转写为必须依赖设备，也不把厂商尚未取得正文猜成公开 AOSP 等价。
本轮补齐的是这些机制在统一设计中的接入与证据门槛，不代表全部服务／硬件细节或生产代码已完成。

## 6. 集中验收用例设计

未来实施后统一验证：RT_ONLY 无新主线程帧、RT 动态图像延时／取消代次、GL 按需／连续与暂停、
软件／硬件 Canvas 不经 Choreographer、Vulkan swapchain 重建与失败 present、
解码／相机切 Surface 与非显示输出、bufferless 位移／alpha／颜色／reparent、系统 leash 动画、
TextureView 输入正常但宿主输出迟到、跨进程嵌入内容、sideband 无普通 queue 证据、
shared 重复提交／缺写入证据、多内容共同响应、遮挡与低频目标。
必须检查误报未送显、错误宣告正常、跨目标抵消、重复计数和跨入口分支遗漏。
行为对照仍区分明确的准入纠错与其余首条／统计保持，冻结输出不自动重录。

全部设计修改后集中检查文档及来源摘要；不构建、不运行实现测试、不自动打开报告。
