# Codrax P5/P6 R01：绘制与送显机制离线研究

## 执行摘要

本目录是源码研究提案，供 Codex 复核后决定是否实现；提案未标记为已验证。只核查 R01 中与绘制、事务、合成和 Fence 有关的窄路径，没有修改生产代码或运行测试。

- AOSP 16 中，Choreographer 的 doFrame 与 HWUI RenderThread 的 DrawFrames 使用同一 FrameTimeline vsyncId，可用完整数值 ID 精确关联；不能按最近时间配对。postAndWait 是 UI 到 RenderThread 的条件变量同步，其中一条分支在 RenderThread 进入 context.draw 前就解除 UI 等待。
- DrawFrames、syncFrameState、postAndWait、swapBuffers、SurfaceFlinger 的 composite 或 Fence wait 各自只能证明对应点位和耗时。它们不能单独证明成功画出、Buffer 已排队、GPU 已完成或显示屏已送显。
- AOSP CanvasContext 会把 frameNumber 和 vsyncId 交给 native_window_set_frame_timeline_info；但本次固定源码中的 Surface 默认实现返回 BAD_VALUE。因此不能据此宣称该 ID 已到达 BufferQueue 或 SurfaceFlinger。BufferQueue frameNumber 是队列内身份；SurfaceFlinger pacesetter vsyncId 是合成时钟身份。没有运行时桥接键时保持无法关联。
- OpenHarmony 6.0 中，RSMainThread 收到 frameCount 后写入 HGM vsyncId；渲染参数和异步硬件 CommitLayers trace 沿此 ID 传递。CommitLayers 在硬件任务内记录 ID、层名称和层数，任务可延迟执行；它不证明 Repaint 一定发生，也没有给出可与 Fence 完成事件核对的稳定 Fence 身份。
- OpenHarmony 事务由发送方 PID 和 index 标识；ProcessCommandUni 的 transactionFlags 可包含多个 PID/index 项，也会表现等待、缓存和跳号。反序列化发生在 RSUnmarshalThread / RSTransactionData；ProcessCommandUni 是主线程消费已解析事务的阶段，不等于反序列化。MarshRSTransactionData 与 ReceiveVsync 这两个 Trace 字面点位在已核对的窄源码范围内未找到其确切发射处，故不建立猜测关系。

## 完成范围

固定版本分别记录为 AOSP frameworks/base 99b01a65cc4c104933788b3143285ab6bae65827、frameworks/native 2827a4a16b0340ecd07c2d5a6c89991799b362bb，OpenHarmony arkui_ace_engine 36e564869291f147d2675c1098dae483eca47ba5、graphic_graphic_2d 0fa4396a14a9717472a45ca45f184338760f720a。各仓库单独解析版本，逐文件核对 blob；清单只把实际检查的文件标为已核验。

研究覆盖 Choreographer / ViewRootImpl / HWUI、Surface 与 BufferQueue、SurfaceFlinger 合成、OH ArkUI UI 任务、RS 事务解析与主线程、统一渲染线程、硬件合成提交。引用、精确行号和摘录见 source-manifest.json 与 mechanisms.json。

## 关键实施边界

1. 先实现 AOSP 同一进程内 doFrame ↔ DrawFrames 的精确 ID 关联，以及 UI/RenderThread 重叠时间去重；独立保留 postAndWait 的阶段事实，不把它作为 GPU 等待或总渲染时间。
2. 再补 BufferQueue / Surface / layer / Fence 的稳定身份事实。只有明确队列代际、frameNumber、layer/Buffer 身份和 Fence 时间线身份时，才生成跨段关联。
3. OpenHarmony 先解析 transactionFlags 中的完整 PID/index 元组，并区分事务解析、排队、选取、消费；以进程生命周期限定 PID。
4. 通过同一 trace 中的 RS vsyncId 关联 RS Render 与 CommitLayers；只有存在可核对的 Buffer/Layer 和 Fence 身份时才向送显完成延伸。
5. 为目标窗口反向检索时读取窗口之前的 Trace，沿精确键回溯；键缺失、重复或矛盾时保留“无法关联”。

实现应作为补充解释进入分析，不改变已有首条根因、名称、顺序或统计口径。间隔内先于 doFrame 的工作可以作为观测事实保留；没有显式父子、消息或 ID 证据时，不把它判成当前帧原因。

## 未解决问题

需补齐 OpenHarmony ReceiveVsync 和 MarshRSTransactionData 的实际 Trace 发射源码/构建选项、目标设备原始 Trace 字段、AOSP 运行时 Surface 实现路径、合成输出与 Fence 的稳定身份，以及卓易通真实桥接数据。细项与补充资料请求见 gaps-and-questions.md。

test-vectors.json 是供后续行为测试转写的合成向量，不代表已经运行或通过测试。此批源码研究不宣告提案已验证。
