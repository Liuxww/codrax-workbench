# Android 16 AOSP 源码证据层

`resources/aosp-android16-core/manifest.json` 已固定 Android 16
`android16-release` 的公开源码快照、来源 URL 与 SHA-256。它是 PerfSage
机制判断的第一层证据，不是完整 Android 构建树。

源码证据分为两种用途：`reference_materials`解释Android如何执行该机制，可用于所有相关建议；`code_changes`表示可审查的修改蓝图，只能在Trace真实符号证明责任属于Android系统实现后生成。专家分支命中、阶段名命中或AOSP种子文件命中不能自行证明代码归属。尤其是Measure/Layout/Draw高负载，若只有`UI_`/`RT_`/`RS_`映射叶子，应定位应用布局、数据绑定、无效刷新或绘制复杂度，不得把`ViewRootImpl`等AOSP文件冒充当前修改点。

| Trace 语义 | Android 16 源码主链 | 建议允许落点 | 证据边界 |
| --- | --- | --- | --- |
| measure / layout / draw | `Choreographer.doFrame` → `ViewRootImpl.scheduleTraversals` → `doTraversal` → `performTraversals` | 无效失效、重复测量、脏节点、非关键帧工作 | phase 名不能推断具体 View 或业务数据源 |
| syncAndDrawFrame | `ThreadedRenderer.syncAndDrawFrame` → `DrawFrameTask` → `CanvasContext.draw` | display-list、上传、中间层、生命周期 | 不能直接等同 GPU 执行 |
| buffer / fence | `BufferQueueProducer` → `BufferQueueConsumer` → `SurfaceFlinger` | producer 同步依赖、buffer 生命周期 | 需 fence/buffer/SF 事实区分等待方 |
| Runnable / 供给 | `PerformanceHintManager.Session`、`SetTaskProfiles` | 有界 hint/profile、并发错峰 | Runnable 不得用 `Running期间平均供给` 解释 |
| GC / JIT | `Heap::CollectGarbage`、`Jit::CompileMethod` | 降分配、关键路径外预热、profile | 线程名不足以确认 collector 或热函数 |

机器可读的调用边、控制点和限制在
`src/perfsage/knowledge/android16_aosp_mechanisms.json`。`expert_decision.aosp_source_evidence`
会随建议返回对应源码 URL、符号与限制。

当前核心镜像包含 13 个公开 AOSP 文件；同步脚本还可按需扩展 7 个机制包，共计
39 个候选文件。未包含内部代码、Trace、测试或构建产物。
