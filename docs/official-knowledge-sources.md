# 内置官方知识来源

PerfSage的知识卡不是根因分析器：它只在Codax Engineering已经给出最终`perfsage_category`和事实后，约束建议方向、禁止项、风险检查和保守收益比例。

## Android 16

内置12类统一问题的机制卡，覆盖IO、锁、同步Binder、优先级翻转、调度竞争、供给不足、绘制阶段、GPU、GC、JIT、Shader与等待。每张卡运行时都会携带官方来源引用，主要来自：[Rendering](https://developer.android.com/topic/performance/rendering)、[Slow rendering and jank](https://developer.android.com/topic/performance/vitals/render)、[UI jank detection](https://developer.android.com/studio/profile/jank-detection)、[performance measurement](https://developer.android.com/topic/performance/measuring-performance)、[Baseline Profiles](https://developer.android.com/topic/performance/baselineprofiles/overview)和[Vulkan shader compilers](https://developer.android.com/ndk/guides/graphics/shader-compilers)。

这些卡可以给出Android代码级“修改蓝图”，但只有内部代码索引命中真实`source_id`、符号和行号后，才能给出代码位置；未命中或无权限必须降级为机制建议。

## HarmonyOS

新增加独立的公开HarmonyOS机制卡：主线程耗时任务、受限性能提示、渲染/布局范围优化。来源仅为华为公开开发文档：[耗时任务并发](https://developer.huawei.com/consumer/en/doc/harmonyos-guides-V14/time-consuming-task-overview-V14)、[系统性能优化](https://developer.huawei.com/consumer/cn/doc/harmonyos-guides/fast-introduction)、[Rendering Node](https://developer.huawei.com/consumer/en/doc/harmonyos-guides/ndk-embed-render-components)。

Harmony卡不会被默认Android 16工作流加载，也不会推测Harmony系统私有实现、卓易通桥接实现或无权限代码位置。若后续内部审核确认了私有机制，应通过`pending → verified`知识卡流程扩展，而不是修改公开卡的确定性结论。

如需在公开HarmonyOS机制建议模式下运行，可指定`python run.py analyze-frames <输入> --knowledge-platform harmony`。该模式拒绝`--code-root`，防止把Android源码检索和Harmony公开机制建议混在一起；默认仍是`android16`。
