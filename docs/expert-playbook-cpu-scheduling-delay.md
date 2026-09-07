# cpu_scheduling_delay 专家决策手册

## 冻结语义

`cpu_scheduling_delay`表示关键线程长时间处于Runnable等待CPU。它不是Running供给不足：`mean_supply`只基于Running计算，本类别的规则、模型输入和建议均不得使用该字段。

`high_load_threads[].cpu_load`表示当前帧范围内按算力折算的等效大核运行时长，单位为毫秒。它不是CPU利用率，Top5之和也不是可优化收益。帧级汇总只能证明同一帧窗口存在这些负载，不能证明其与关键线程每个Runnable片段精确重叠。

## 必要输入

- 根因类别：`cpu_scheduling_delay`。
- 当前帧该根因的`context.high_load_threads`，按`cpu_load`降序最多五项。
- 每项至少包含真实`thread_name`和已从微秒转换为毫秒的`cpu_load`。
- `impact_ms`继续作为收益估算上限，不使用Top5负载之和。

缺少Top5时输出契约补充动作，不生成提高优先级、限流、绑核等猜测性建议。

## 确定性分支

1. 内存回收/压缩线程：先从本操作的分配密集叶子函数治理分配突发和缓存压力，再把非必要维护移出交互窗口；禁止停止回收线程。
2. Shader编译线程：预热真实稳定变体并建立包含GPU、驱动、资源版本和编译选项的缓存失效键；后台编译必须有队列和并发上限。
3. JIT/dex2oat/Profile线程：使用Baseline/Startup Profile和场景准备降低运行时编译碰撞；禁止关闭JIT或无边界全量AOT。
4. Binder线程：线程名不代表业务语义，必须定位真实transaction处理函数；优先减少序列化、复制和重复计算，没有排队证据时不得扩大线程池。
5. 通用竞争：从Top1线程名定位Thread/Executor创建及任务提交入口，区分当前帧必需与非必需工作；非必需工作错峰、合并或进入有界队列，同一池的并发预算必须可恢复。

## 调度缓解边界

只有同步工作无法移除且优先级事实充分时，才允许使用现有task profile做单笔任务生命周期内的有界调度。完成、超时、取消或宿主销毁时必须恢复，并检查RenderThread、系统服务和下游依赖是否劣化。PerfSage不凭统计数据给出固定priority、uclamp、绑核或并发数。

实现来源为`src/perfsage/knowledge/expert_playbooks.json`中的`android16-cpu-scheduling-delay`，执行器会输出命中分支、决策事实、禁止项、源码检索策略和官方知识引用。
