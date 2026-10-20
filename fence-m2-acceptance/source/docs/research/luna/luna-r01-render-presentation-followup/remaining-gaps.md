# R01 补充研究剩余缺口

## 可继续公开研究

- 为 OpenHarmony 6.0 的 ReceiveVsync、MarshRSTransactionData、PresentFence_ 发射点继续沿官方依赖仓库定向搜索。待选仓库包括 resourceschedule_ffrt、communication_ipc、window_window_manager、ability_ability_runtime、arkcompiler_ets_runtime。待选仓库必须先把 OpenHarmony-6.0-Release 解析成具体 commit，并记录 URL、commit、文件和 blob。
- 核对对应 OH Trace 宏的实现和参数编码，确认命名 slice/instant、数值单位、trace clock、跨进程时钟归一方式以及字符串截断限制。
- 沿 AOSP 16 同一固定提交补充 SurfaceControl transaction 回调/TransactionStats 与 FrameTimeline event 的公开 Trace 输出路径，确认哪些 producerId、frameNumber、layerId、vsyncId、fence timeline/point 能实际采集。源码对象字段不等于 Trace 中可观察字段。
- CanvasContext→RenderPipeline/EGL swap 到具体 ANativeWindow/Surface::queueBuffer 的调用由图形后端继续完成，本轮只核验了 CanvasContext 使用该 ANativeWindow 读取 nextFrameNumber、Surface 对同一 IGraphicBufferProducer 实现 queueBuffer、BufferQueue frame counter 与 BLAST exact-frame matching。若要把特定 DrawFrames 断言为已 enqueue，仍需同一队列的运行时 queue 成功与 frameNumber 事实，或进一步核验设备所用 EGL/backend 实现。
- 若进一步研究 AOSP 多窗口/多 display 行为，只沿 Choreographer display receiver、VRI 实例创建与 BLAST queue lifetime 做定向调用链，不以全仓搜索阴性结论外推。

## 必须依赖设备源码映射或运行事实

- 设备完整 build fingerprint/build ID 到 framework/native/RS/HDI 组件 commit、编译配置与厂商修改的映射。缺少映射时，code_guidance 仅作为固定上游位置，不得标注为设备准确源码。
- AOSP Trace 类别开关、event loss、完整 B/E 片段、FrameTimeline setter 返回状态、BLAST queue lifetime、queue frameNumber、producerId、Transaction、Layer 与 Fence endpoint 的同一捕获事实。当前源码链不能证明设备上成功执行或可观察；缺少稳定 queue/surface 生命周期键时，即使 frameNumber 与 vsyncId 相同也不能对多窗口作成员级配对。
- AOSP 共享缓冲模式的运行配置、mQueuedBuffer/auto-refresh 等实际事实，以及旧 Buffer 对应的稳定 generation。Slot、GraphicBuffer 名称或临近时间不能替代内容身份。
- OpenHarmony 设备上 ReceiveVsync/Render/CommitLayers 的 mode/screen/output 信息、PID 生命周期、transaction tuple 完整性与格式、worker enqueue/start/task ID。当前 PerfSage 可解析的事件文本不代表发射源语义已经核验。
- OH Fence trace 对象到 releaseFence_/PresentFence_ 的同一 timeline/point/方向映射，Signal 与实际 wait 的闭合 endpoint；还需确认 CompThread 标签与实际 handler 执行 TID 的映射。
- 卓易通兼容层把真实目标应用 AOSP Buffer/Transaction/帧身份接到宿主鸿蒙 layer/output/fence 的接口字段与版本。公开 OpenHarmony 源码无法证明该私有边界；需公开接口描述或合规的非敏感运行事实。不得把桌面或宿主壳进程映射成目标应用。
- 建议成为 RepairProposal 前所需的目标 app/system 栈、同一运行事实、CodeVersion 与 CodeEvidence。缺源码位置、配置、资源或版本映射时，指导只给调查方向；不造应用路径、不写通用补丁、不预估收益。

## 搜索范围和阴性结果边界

source-manifest.json 记录的固定源码范围为权威清单：

- AOSP frameworks/base (99b01a65cc4c104933788b3143285ab6bae65827)：只核查 manifest 列出的 Choreographer、ViewRootImpl、ThreadedRenderer/HardwareRenderer Java、HWUI JNI/RenderProxy、Java/JNI BLAST、DrawFrameTask、CanvasContext 文件及相邻调用上下文。
- AOSP frameworks/native (2827a4a16b0340ecd07c2d5a6c89991799b362bb)：只核查 manifest 列出的 native-window setter、Surface hook/dispatch、BLASTBufferQueue、SurfaceComposerClient、BufferQueue Producer/Consumer、SurfaceFlinger、Layer、Fence 文件及相邻调用上下文。
- OpenHarmony graphic_graphic_2d (0fa4396a14a9717472a45ca45f184338760f720a) 和 arkui_ace_engine (36e564869291f147d2675c1098dae483eca47ba5)：对固定仓库全部 tracked 路径执行大小写不敏感的目标字符串搜索；调用链摘录只使用 manifest 列出的文件。
- 对其它依赖仓库的带仓库名公开代码索引精确查询没有返回官方源文件；该检索不是源码快照，也不构成阴性证据。固定 OH 仓库中未命中目标字符串，只表示这两个仓库、该 commit 的 tracked 文本范围内未找到。其他仓库、宏生成内容、二进制、构建产物或厂商树未覆盖；不能表述为“OpenHarmony 全系统没有该点位”。
- resources/aosp-android16-core 是来源快照，没有核对其版本关系，本轮未用它替代固定 AOSP Git 缓存。

## 交付状态

本目录内向量均为 synthetic_only_not_executed。源码候选已准备定位和证据级别，但仍由 Codex 按 review_gate 核验并决定是否进入 C++ 机制。新上游版本或新设备映射应生成独立核验候选，不热更新正在运行的分析，也不改变已有首条根因及统计口径。





