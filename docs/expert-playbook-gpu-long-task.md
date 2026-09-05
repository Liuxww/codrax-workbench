# gpu_long_task 专家决策手册 1.0

GPU执行是异步、跨进程且通过Fence和BufferQueue传递依赖。GPU总耗时、机型和GPU型号不能独自证明代码责任。

## 决策分支

- Fence依赖：区分acquire、release、present fence，并使用FrameTimeline、Layer和进程确定生产者/消费者。
- BufferQueue背压：按VSync提交最新状态、稳定Surface配置、沿release fence定位消费者，禁止先扩缓冲。
- SurfaceFlinger/HWC合成：减少Layer变化和client composition回退，保持安全、色彩和裁剪语义。
- GPU资源上传：稳定尺寸/格式/usage，版本化脏区增量上传，缓存必须有容量、失效与上下文丢失恢复。
- 填充率/混合：治理overdraw、saveLayer、透明混合和效果覆盖范围，默认不降画质。
- Shader执行：减少采样、动态分支和覆盖面积；不得用Shader预编译冒充执行收益。
- 信息不足：只做责任分流，不提频、不扩队列、不降画质、不虚构Shader或Layer。

公开依据由`official_sources.json`维护，包括Android图形架构、BufferQueue、同步Fence、Hardware Composer和FrameTimeline资料。
