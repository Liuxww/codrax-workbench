# 帧分析的机制补充根因

帧分析最多显示三条根因：第 1 条始终是原有确定性根因，后两条是可选的 Trace 机制根因。机制候选必须有帧内完整打点；单纯出现阶段名称或只有耗时不构成候选。按实测占用时长排序，嵌套/同一家族只保留一条；没有满足条件的证据就留空，不凑满三个槽位。补充根因不改变原有根因聚类、帧数和总览统计。

候选证据来自三条路径：所选帧的应用主线程、同进程且 `DrawFrames <vsync>` 与所选 `doFrame <vsync>` 精确一致的 RenderThread、主线程唤醒链上承担实际阻塞贡献的前四个线程。阻塞线程的函数只在它自身承担贡献的时间片内计算，函数耗时与对主线程的阻塞贡献分别展示。不把仅时间相近的系统服务、RenderService 或 GPU 任务当成这帧的原因。缺少 VSync 身份的 RenderThread 切片不会生成帧级补充根因。通信、锁、I/O、调度和供给继续由原有确定性分析分支优先解释；机制补充在可证明的因果链上进一步指出具体工作。

一帧的完整诊断顺序是：先确定帧身份、截止时间与调度状态；在 Running 上区分供给与实际函数负载，在 Runnable 上查优先级和同期 CPU 占用，在 D/IO 上查锁等待与文件事实，在 Sleep 上沿唤醒链递归寻找实际承担阻塞贡献的线程；之后才沿着主线程、VSync 关联的 RenderThread 和已证明的阻塞链查具体机制。每条补充根因必须有「机制专属打点 → 关联到这帧的线程/依赖边 → 帧内占用或等待时长」三项。CPU 负载、频点、Binder、锁、I/O 本身是证据维度，不能把“某阶段耗时较长”重命名为根因。

| 平台 | 机制根因 | 最低 Trace 证据 | 实现 |
| --- | --- | --- | --- |
| Android | 布局请求导致长时间/重复遍历 | `requestLayout`/`invalidate`/`scheduleTraversals` 与 `performTraversals`；或一帧多次遍历 | 已接入 |
| Android | 同步 Binder 阻塞 | 主线程 `BinderProxy.transact` 或 `IPCThreadState::transact` 切片内有等待 | 已接入；不猜对端线程 |
| Android | Java Monitor 锁等待 | `monitor contention`/`Lock contention`/`art::Monitor::Enter` 切片内有实际 Sleep/D/IO 等待 | 已接入；具体持锁线程仅在关联证据存在时指出 |
| Android | BufferQueue 等待 | `dequeueBuffer`/`queueBuffer`/`eglSwapBuffers` 切片内有等待 | 已接入；不据此断言 GPU 慢 |
| Android | Compose 重组 | 明确的 `recompose` Trace 切片 | 已接入 |
| Android | 类加载 | 明确的 `ClassLinker::FindClass`/`ClassLoader.loadClass` 切片 | 已接入 |
| Android | RecyclerView 列表项绑定、视图创建/布局膨胀 | `RV OnBindView`/`RV CreateView`/`LayoutInflater.inflate` 等完整切片位于当前关键帧内 | 已接入；普通 `Layout` 阶段不算 |
| Android/鸿蒙 | Shader 编译 | 明确的 `glCompileShader`、`Shader.CreateGPUProgram`、Vulkan 管线编译等切片 | 已接入；普通绘制不算编译 |
| Android/鸿蒙 | GC 停顿、JIT 编译 | 明确的 GC 等待/停顿、JIT 编译切片 | 已接入；普通 GC 后台事件不算主线程停顿 |
| Android/鸿蒙 | 图片解码、纹理上传 | 明确的解码或 GPU 资源上传切片 | 已接入 |
| Android/鸿蒙 | 内存回收/缺页 | 明确的 direct reclaim/major fault 切片 | 已接入 |
| Android/鸿蒙 | 中断占用关键线程所在 CPU | IRQ 时间片与当前线程 Running 所在 CPU 时间片确切重叠，累计 ≥3 ms | 已接入；不推断中断驱动来源 |
| 鸿蒙 | 脏节点刷新导致长布局 | `FlushDirtyNodeUpdate` 内有实际 `CustomNodeUpdate` 或明确 `AddDirty…`，随后同帧长时间 `FlushLayoutTask` | 已接入；空 `FlushDirtyNodeUpdate` 不算，跨帧重复仅统计已分析丢帧 |
| 鸿蒙 | 文本测量、自定义组件/列表项构建 | 对应 `MeasureContent`、`CustomNode:BuildItem`、`BuildLazyItem` 等切片 | 已接入；与脏节点布局同家族不重复列为两个根因 |
| 鸿蒙 | 动画计算、渲染指令打包 | 有动画任务的 `Animate`、`MarshRSTransferData`/`SendCommands` | 已接入 |
| 鸿蒙 | 页面路由/代码加载 | `PageRouterManager::LoadPage` 或 `JsiDeclarativeEngine::LoadPageSource` 在当前关键帧内有完整长切片 | 已接入；不把任意 JS 执行称为页面加载 |
| 鸿蒙 | RenderService Buffer/Fence 等待 | 当前分析帧本身是 RS 帧，且对应切片内有调度等待证据 | 已接入；普通 `DoComposition`/`Redraw` 耗时不是根因 |
| 鸿蒙 | FFRT 任务等待 | 当前关键线程的完整 `ffrt::wait`/`ffrt_wait` 切片内有调度等待 | 已接入；无任务 ID 时不猜具体依赖任务 |
| 鸿蒙 | IPC 请求等待 | 当前关键线程的完整 `IPCObjectProxy::SendRequest`/`BinderInvoker::SendRequest`/`DBinderBaseInvoker::SendOrWaitForCompletion` 切片内有调度等待；具体 `*Proxy::method` 还要求同 TID、同切片内的 typed Binder 发送/接收配对 | 已接入；无事务对端时不猜服务方 |

## 系统机制覆盖边界

这份清单按「机制类别」审视 Android 与 OpenHarmony，不把 Trace 类别本身当根因。各层现在的处理状态如下：

| 层 | 当前能核实的事实 | 当前仍不能直接归因的情形 |
| --- | --- | --- |
| 应用绘制 | Android UI/RenderThread 的 VSync 精确关联、布局触发、重组、图片解码、Shader 编译、纹理上传；鸿蒙 ArkUI 更新/布局/列表构建、RenderService 显式等待 | 单靠 `DrawFrame`、`DoComposition`、`Redraw`、`ExecuteJS` 等阶段名不能解释为什么慢；GPU 实际执行需 GPU/Fence 关联 |
| 性能调度 | Running/Runnable/Sleep/D/IO、优先级、频点与 CPU 驻留、同期竞争线程；同 CPU 的 IRQ 重叠 | 低频不等于限频，线程 Runnable 不等于优先级不足；热限制需要实际限制来源和反事实验证 |
| 锁与依赖 | D 状态阻塞原因、Java Monitor/Lock contention 等待、Sleep 多级唤醒链贡献；FFRT 显式等待 | 没有持锁者、任务 ID 或唤醒边时，不猜拥有者或任务队列原因 |
| Binder/IPC/RPC | Android typed binder 事件配对与同步等待；鸿蒙显式 IPC/DBinder 请求等待 | 仅有时间接近的服务线程或单个请求打点，不足以确认对端处理慢 |
| 存储与内核 | D/IO 分段、filemap 的 dev/ino、明确回收/缺页切片、同 CPU IRQ 重叠 | `mm_filemap_add_to_page_cache` 不能单独证明读盘时长；block I/O 完成事件没有文件身份，不据此指定文件；仅看到内存压力不等于直接回收 |

规则只会在帧主线程、精确 VSync 关联的 RenderThread 或已证明的唤醒链阻塞线程上触发。各类等待的影响时长按切片内的调度等待算，不再把外层 API 整段墙钟时间当等待。对 Excel 的 PresentFence 区间：确认为单个长帧时复用完整帧机制；多帧且提交缺口有线程事实时复用相同机制，但结果仍按「区间」计数，不虚构一帧。

要进一步覆盖 FFRT **具体任务队列/依赖**、IPC **对端执行**、GPU **实际执行**、锁 **持有者** 和内核 I/O **文件到块请求链**，必须先补对应的事件身份与时间关联；不能仅凭类别或相邻时间生成结论。官方 [OpenHarmony hitrace 类别](https://github.com/openharmony/docs/blob/master/en/application-dev/dfx/hitrace.md) 包括 `ffrt`、`rpc`、`sched`、`freq`、`memreclaim`、`disk`、`irq` 等，但不同设备和采集配置未必都有这些点位。

FFRT/IPC 规则当前只接受明确命名的完整同步切片，并要求切片内有调度等待；这是一种保守的规则入口，不等于已在所有 OpenHarmony 版本的真实 Trace 中验证这些切片都会出现。若真实数据只有异步任务打点或内核事件，需要先建立同一任务/事务的 ID 关联，再增加相应规则；不能用近邻线程代替。

CPU 供给、负载、D/IO 和调度优先级继续由原有确定性分支优先处理；Monitor、IPC、FFRT 等补充项仅给出与 Trace 打点和调度等待直接对应的更具体机制，不替换原根因。普通 `ExecuteJS`、`DoComposition`、`Redraw` 仅表示阶段，不直接输出为机制根因。事务对端、GPU 真正执行耗时、缓存未命中或具体脏节点来源，需要额外关联事实；缺少事实时不会猜测。这里记录的是可观测点位的已落地规则，不声称覆盖所有 Android/鸿蒙设备私有机制；新的机制必须补齐 Trace 点位、线程关联、帧内影响和反例测试后才能加入。

依据：[AOSP Systrace 帧管线和 Binder](https://source.android.com/docs/core/tests/debug/systrace)、[AOSP 调度抖动分析](https://source.android.com/docs/core/tests/debug/jank_jitter)、[Android RecyclerView 渲染分析](https://developer.android.com/topic/performance/vitals/render)、[OpenHarmony 常用 Trace 点位](https://github.com/openharmony/docs/blob/master/zh-cn/application-dev/performance/common-trace-using-instructions.md)、[OpenHarmony hitrace 类别](https://github.com/openharmony/docs/blob/master/en/application-dev/dfx/hitrace.md)、[OpenHarmony IPC 模型](https://github.com/openharmony/communication_ipc/blob/master/README.md)、[OpenHarmony ArkUI 脏节点刷新源码](https://gitee.com/openharmony/arkui_ace_engine/blob/d894d724f800e970f54073c13b20d0bd299854ee/frameworks/core/pipeline_ng/pipeline_context.cpp)、[Android Shader 编译性能资料](https://developer.android.com/games/engines/unity/unity-reduce-memory)。
