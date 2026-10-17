# AOSP 16 P1：资源、图形同步、组件与合成事实

2026-10-17，承接 [专项审查第 6 节](aosp16-drawing-source-study.md#6-实施顺序与集中验收)。
先读固定版本中的发射器和控制流，再修改共用 C++ 补充链。下表的源码行属于
base `99b01a65cc4c104933788b3143285ab6bae65827`、native
`2827a4a16b0340ecd07c2d5a6c89991799b362bb`，AndroidX 是独立版本
`edd8bafb328feda384a1048242a66d77f12b6699`；不是设备构建或 APK 版本证明。

## 核清的真实点位和实现

| 源码与点位 | 事实含义／本轮处理 | 不能据此推导 |
| --- | --- | --- |
| base `libs/hwui/jni/ImageDecoder.cpp:258,357`：ImageDecoder_nDecodeBitmap、Decoding 尺寸 bitmap | 同根因 `image_decode`，完整调度内 Running 并集；包含分配／后处理，给出尺寸、缓存、延后非关键解码方向 | 纯 codec 耗时、成功、图片路径、全部解码均被采集 |
| base `libs/hwui/HardwareBitmapUploader.cpp:188`：CPU → gralloc transfer 尺寸 | 复用 `texture_upload`，只计当前责任线程 CPU；作用域含 runSync 和 fence wait，不能取全部墙钟 | upload worker 的 CPU、实际 GPU 上传耗时；不能按时间重叠把后台上传归到主帧 |
| base `libs/hwui/Readback.cpp:58,93,282,308`、`renderthread/RenderProxy.cpp:209,476,488` | 图形读回 CPU、RenderProxy 同步阻塞分别输出；RT 的 copySurfaceInto 内 sync_wait 给源 Buffer 等待解释 | 读回成功、哪个可见 Surface、源 Fence 必然由 GPU 阻塞、完整输入到呈现关系 |
| base `renderthread/EglManager.cpp:621,648`、`VulkanManager.cpp:803`：Finishing GPU work | GLES 为 eglClientWaitSyncKHR，Vulkan 为设备 idle，均由 waitForGpuCompletion 控制；只计同任务 RT 阻塞，建议检查非必要调试同步 | GPU 执行时间、shader 慢；没有同一 Fence／队列执行证据不进一步猜根因 |
| base `pipeline/skia/ShaderCache.cpp:85,107,179,191`：初始化／load／store／saveToDiskLocked | 新 `shader_cache_cpu` 只计实测 CPU，区分缓存与编译，建议查缓存初始化、重建、数据规模 | load 已命中、store 证明本帧编译；锁／IO 仍交共用状态机制 |
| base `pipeline/skia/SkiaPipeline.cpp:303–345`：endCapture | 发射在 CaptureMode 非 None 之后；仅在已关联 RT 量当前 CPU，给出关闭非必要捕获／关键帧序列化的方向 | 后台保存耗时；仅有同名主线程函数不准入 |
| base `renderthread/EglManager.cpp:112`：Creating EGLContext | 已关联 RT 上测创建 CPU，核对首次初始化与反复重建 | 等待墙钟等于 CPU、所有初始化均可无成本预热 |
| base `core/java/android/text/StaticLayout.java:572,734` | 文本布局两个发射点 Running 并集，给布局复用与同内容／宽度验证方向 | 字体下载、字形栅格化、字体缓存 miss 或 IO 已确定 |
| X `GapWorker.java:284–353,384`：RV Prefetch／Nested／forced 变体 | 同线程预取 Running 并集，嵌套去重，核对创建绑定及下一帧需求 | forced 一律有害、预取失败、后续一定命中；该固定提交嵌套标签的分支也不同于直觉，保留原名不改写语义 |
| X `AndroidComposeView.android.kt:1523,1536,1615`：AndroidOwner 测量布局 | 与重组分开，`compose_layout` 量实际 CPU；含定位及互操作回调 | 一次阶段就是重复测量或某个状态触发；不是所有阶段都能从现有 Trace 分离 |
| X `Recomposer.kt:604–730`：Recomposer:recompose | 核对该包围范围含失效处理、重组、apply 和完成回调；沿用 P0 根因，不凭方法名额外制造 apply 根因 | 该段全部是 composable 重算；仅有 applyChanges 方法存在不代表它发了独立 Trace |
| base `ViewRootImpl.java:10495–10542`：deliverInputEvent src／eventTimeNano／id | 只接同步 B/E 的实际本地 CPU，复用 `input_input_handler` ID；原始事件身份留在点位，给回调优化方向 | eventTimeNano 到 dispatch 差就是排队耗时；异步 deliverInputEvent 不是主线程调用栈 |

`flush commands`、`Vulkan finish frame` 是提交／准备作用域，不当成 GPU 执行根因。
本轮没有给它们放宽兜底；已有 shader 编译、IO、锁、D、Runnable 等仍复用同机制。
新点位无完整端点／调度就不生成确定性工作结论，不能用未覆盖 Running 填满机制贡献。

## SF、Bufferless 和多输出

核对 native `Layer.cpp:1402–1415`：requiresClientComposition 的输出会设置 SurfaceFrame
的 gpu_composition，Buffer 和 Bufferless SurfaceFrame 都可能设置；这不提供应用贡献时长，
也不把某个 physical display 写进该 SurfaceFrame 标志。
`FrameTimeline.cpp:832–851,1053–1166,1353` 分开编码图层标志、显示 GPU Fence、上游 jank
分类；DisplayFrame 使用 CPU 完成与 GPU fence signal 的最大值作部分分类，不能用整个
actual slice duration 当 GPU 执行或将该时长均摊应用。

Perfetto 固定参考 `56ac7602392d59a8c858c4047b43d92c23493c4e` 的
`src/trace_processor/tables/slice_tables.py:213–241` 提供 gpu_composition。
该版本没有 is_buffer 列；本轮只在导出器明确提供该可选列时读取，不从缺列填 false。
原生 SQLite 适配保存 `gpu_composition`／`is_buffer`，缺失、非整数和非 0/1 值保持 null。
合成观测在既有 surface token→唯一 DisplayFrame 关联上追加，保留图层／上游 jank 类型、
Buffer／Bufferless、client／display GPU 标志、优化方向；不生成虚假的每应用 CPU/GPU 时间。

DisplayFrame token 是帧身份，绝不是物理 display ID；layer false 也不独立证明该目标
采用 device composition。目标可见性未解决时仍不输出“并非丢帧／正常呈现”。
RT 自驱、BLAST／独立 Surface 继续沿已有内容链选择事实，不能由任意其他内容提交判当前操作正常。

## 接线、计量与缓存

真实名称选择在 `native/aosp_markers.h`，取证与计量复用 `unit_supplementary_explanations.cpp`，
不增 Python 求解、第二套普通帧／Fence／启动规则。候选按机制和线程分别聚合实测区间，
嵌套取并集，不能把不同线程 CPU／墙钟混加；共用 10% 贡献门槛、同 ID 合并和既有追加排序。
建议附固定源码引用和验证条件，表示上游调查方向，不伪造应用私有源码位置或承诺收益。
启动和 Fence 在保存详情前使用 P0 已接通的共用生产器；首条、检测计数和责任分区保持。

新增可选合成元数据是事实能力变化：仅数据库输入的 parser identity 增加
`frame_timeline_fields=composition/1`，防止旧缓存隐藏新字段。文本／SYS 的缓存身份与
事实存储格式不变；历史明确输入的原生事实缺字段仍保持未知，不反向伪造采集。
本轮只从现有有界事实读取，不增加全 Trace 重扫、外部 IO 或后台线程取证，也不增预算／并发限制。

## 尚未接通的 P1

这些缺口不因新标签命中而宣告完成：

- InputDispatcher／InputTracer TrackEvent flow 的输入保留、队列端点到输出帧身份；本地输入 CPU 已补，
  完整排队和输入到呈现需真实 flow 适配，不使用相同名称或时间最近匹配。
- Skia／驱动 GPU job、实际队列和 Fence 执行，shader/pipeline 真正编译与命中／未命中证据；
  本轮只补实测缓存 CPU／已知强制同步，不从 flush 或 cache store 猜 GPU 执行。
- SF 每层执行与物理 display、client/device 合成的完整关联和共享成本分离；目前的 flags
  只提供上游观测，不能替代 per-layer 工作与目标可见性。
- Compose Snapshot／composable 独立发射和按版本细分 apply；文本字体的 Minikin／HarfBuzz
  深层，以及媒体／相机／WebView 每帧旁路。仍需继续固定源码审查与设备输入证明。

集中构建、真实 ABI 三入口回归、缓存与新旧行为对照完成后在下节记录；不更新冻结基线。

## 集中验证

待本轮所有修改完成后集中运行；源码材料及收据保存在 `outputs/aosp16-p1-20261017/`。
