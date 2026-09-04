# PerfSage v1 根因机制与优化建议倾向

本文是内部统一根因类别驱动PerfSage建议机制的首版约定。Codrax与PerfSage直接使用同一个`perfsage_category`，不再维护类别映射。

## 根因字段

```text
root_cause_id_N        数据库稳定根因ID
perfsage_category_N    Codrax与PerfSage统一类别
```

前端展示根因名称，不展示类别字段。PerfSage不得生成另一套问题类型ID或进行二次类别映射。

## 12类机制

| 分类 | 首版建议倾向 |
|---|---|
| `io_blocking` | 聚合文件次数并分析Top 1；源码→AOSP知识→内网LLM；一个主建议和最多两个条件式备选；删除只能作为候选 |
| `lock_contention` | 识别锁域，优先优化持锁方函数，把I/O、Binder和计算移出临界区 |
| `synchronous_binder` | 证据不足时仍给条件式帧级建议，不直接断言oneway、结果缓存或线程池调整 |
| `priority_inversion` | 使用阻塞线程统计识别主要贡献者；无唤醒边时不得虚构链路，调优先级需检查跷跷板传递风险 |
| `gc_long_pause` | 使用GC耗时和可选GC名称输出通用条件式建议，不编造分配函数和堆参数 |
| `jit_compilation` | 通用主建议；条件式考虑Baseline Profile、Startup Profile、DEX布局或产品AOT |
| `shader_compilation` | 优先建议随系统版本预置Shader编译产物，检查机型/GPU/驱动兼容和降级 |
| `sleep_blocking` | 从源码识别真实等待原语和唤醒方，不能仅凭sleep状态断言固定sleep |
| `cpu_scheduling_delay` | 使用当前帧Top 5高负载线程，按线程池/函数归并，优先治理竞争任务 |
| `compute_supply_shortage` | 比较Running期间目标与基线准确CPU供给，从当前值向基线做阶梯实验 |
| `phase_high_load` | 统一分类，以`phase_name`区分Measure、Layout、Draw、dequeueBuffer等绘制阶段 |
| `gpu_long_task` | 首版仅输出通用条件式建议，不判断应用、SurfaceFlinger、HWC或Fence责任 |

另保留`unmapped`兼容状态，它不是正式机制分类。

## 全局证据原则

所有正式根因都有归因影响时长。所有分类都可提供发生场景、主线程阻塞函数，以及阻塞主线程的线程累计调度信息。PerfSage默认执行：

```text
Trace点位 → 内部源码有限检索 → AOSP知识 → 内网LLM条件推理
```

不把“继续补充信息”作为默认主建议。源码不可访问时允许给带条件和置信度的建议；删除持久化数据、改变强一致语义、启用实时调度等高风险动作仍需人工确认。

## DataFrame上下文字段

每个根因槽位`N=1..3`可以提供：

```text
cause_context_json_N
cause_thread_name_N
cause_thread_role_N
cause_process_name_N
cause_resource_name_N
cause_phase_name_N
main_blocked_function_N
gc_name_N
target_supply_N
baseline_supply_N
io_files_json_N
blocking_threads_json_N
high_load_threads_json_N
wakeup_chain_json_N
```

`cause_context_json_N`优先，独立列用于兼容和调试。结构化示例：

```json
{
  "source_category_id": "CAUSE_001",
  "thread_name": "RenderThread",
  "thread_role": "render",
  "process_name": "system_server",
  "phase_name": "dequeueBuffer",
  "main_blocked_function": "android.view.ViewRootImpl.performTraversals",
  "io_file": [
    {"path": "/data/system/example.xml", "count": 12}
  ],
  "blocking_threads": [
    {
      "thread_name": "worker-1",
      "blocked_main_ms": 18.2,
      "priority": 10,
      "supply": 0.42,
      "running_ms": 5.1,
      "runnable_ms": 11.3,
      "sleep_ms": 1.8,
      "io_ms": 0,
      "d_ms": 0,
      "executing_function": "example::work"
    }
  ],
  "high_load_threads": [
    {
      "thread_name": "pool-1",
      "cpu_load": 4.94,
      "executing_function": "example::backgroundTask"
    }
  ],
  "target_supply": 0.42,
  "baseline_supply": 0.78
}
```

规则：

- `io_file`按`count`在当前帧内排序，只向模型提供Top 1和其余摘要。字段名为单数，但值是多个文件组成的数组。
- `blocking_threads`按`blocked_main_ms`聚合，只深入分析Top 1。
- `high_load_threads`按`cpu_load`排序，最多向模型提供Top 5。该字段表示当前帧范围内按算力折算的等效大核运行时长；内部原始微秒必须在Codax Engineering适配层转换为毫秒，不是0至1比例。
- 供给范围为`0.0..1.0`，只统计Running期间；`1.0`代表大核满频供给。
- `wakeup_chain_json_N`当前承载阻塞主线程的线程统计集合，可以用于分析各线程阻塞贡献、优先级、供给和调度状态；它没有“谁唤醒谁”的边，列表顺序不得解释为唤醒链路。
