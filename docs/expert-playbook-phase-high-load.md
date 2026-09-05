# phase_high_load 专家决策手册 1.0

`phase_name`来自Trace叶子阶段点位，是选择解决机制的主要事实。即使没有更细`frame_func_info`，PerfSage也必须输出阶段专用建议。

已固化分支：input、animation、traversal、measure、layout、draw/DisplayList record、RenderThread sync、dequeueBuffer、queueBuffer、GPU completion/Fence、SurfaceFlinger composition及未知阶段安全降级。

关键边界：

- measure/layout/draw属于UI流水线，不能直接搬到后台线程。
- measure处理MeasureSpec、内容版本、多遍测量和真实层级；layout处理requestLayout传播和最小子树。
- draw/record是UI线程记录DisplayList，不等同于GPU执行。
- dequeueBuffer表示拿不到可写缓冲，优先检查配置变化、消费者释放和Buffer Stuffing。
- queueBuffer是提交和Fence交接边界，不能直接归因复杂Shader。
- GPU completion必须先按Fence、Layer和FrameTimeline区分应用、SurfaceFlinger和DisplayHAL。
- SurfaceFlinger合成需要区分CPU、GPU/client composition和HWC，不能直接归责当前应用。

每个分支都定义了具体代码改法、禁止建议、生命周期/一致性/图形内存风险和源码检索信号。
