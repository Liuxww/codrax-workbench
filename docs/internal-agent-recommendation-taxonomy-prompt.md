# PerfSage 12类根因与上下文内部适配提示词

> 专项参考，当前不单独执行。当前接入以 R1 和机器契约为准；本专项重新发布前需核对字段及真实数据可用性，不能因本文存在就重做已完成映射。

注意：12个值只是数据库兼容标签，不代表同级根因。已确认`priority_inversion`是`sleep_blocking`的特例；满足特例时传更具体的`priority_inversion`，不要在同一语义上再重复传一条`sleep_blocking`。若两者因历史逻辑同时出现，PerfSage按`most_specific_only`只选择和计量子类。

`synchronous_binder`同样是`sleep_blocking`特例。当直接或间接阻塞主线程的关键线程主要属于Binder类线程时使用该标签。内部原始`key_thread_info`必须逐项映射到该根因`context.blocking_threads`，不要只传Top1；线程名只作为身份，不得补写业务语义。根因`impact_ms`继续使用内部最终归因耗时，不能改成所有Binder线程`cost`之和。

锁相关类别必须由Codax Engineering明确传入，PerfSage不会按文本改类：规则输出的`xxx函数被阻塞，xxx线程锁阻塞`和`xxx线程被锁阻塞`统一传`sleep_blocking + rule_confirmed`；Codrax输出并通过后校验的`xxx锁阻塞`传`lock_contention + codrax_validated`。这些问题的关键线程均以`d`状态时长最长为规则事实，但不能仅凭`d`决定类别。

`io_blocking`表示当前关键线程五种状态中`io`时长最长。该根因必须传完整`context.io_file`数组，每项至少包含完整`path`和`count`，并把`availability.io_file`设为`available`；不得只传Top1，不得用文件名拼接字符串代替数组。缺失文件必须在内部适配测试中失败，不能调用LLM降级。

任何`blocking_threads[]`项只要`d_time > 0`且是该线程五种状态中的最长值，就必须传`caller`。这里`caller`专指持锁线程正在执行的内核函数，可用于判断其正在进行内存映射、缺页、页缓存、回收、文件系统或驱动类工作；它不是完整调用栈，也不能据此编造锁持有关系。缺失必须在内部适配测试中失败。

你是内部工程实施Agent。请把统一后的`root_cause_id`、`perfsage_category`和Trace上下文接入现有后校验DataFrame。先定位真实代码，再实施和测试；禁止猜测内部类名、数据库字段或调用位置。

## 必读文件

```text
[PERFSAGE_ROOT]/docs/recommendation-taxonomy-v1.md
[PERFSAGE_ROOT]/src/perfsage/frame_data.py
[PERFSAGE_ROOT]/src/perfsage/solution_mining.py
[PERFSAGE_ROOT]/src/perfsage/knowledge/solution_patterns.json
[PERFSAGE_ROOT]/src/perfsage/knowledge/file_semantics.json
```

## 实施目标

1. 定位数据库根因查询、Codrax根因选择、后校验、最终Top 3写回DataFrame和PerfSage调用位置。
2. 直接保留内部已有`root_cause_id_N`和统一后的`perfsage_category_N`，不创建第二套ID或类别。
3. 删除此前为PerfSage单独维护的类别映射逻辑。
4. 为每条正式根因生成`cause_context_json_N`；能稳定提供的独立字段也可以保留。
5. 把新增字段传入`SolutionMiningWorkflow`，不要在内部工程重复实现Top N聚合或建议策略。
6. 保持原ReportData和离线HTML兼容；英文机制分类不展示给用户。

## 统一类别

允许的正式PerfSage分类：

```text
io_blocking
lock_contention
synchronous_binder
priority_inversion
gc_long_pause
jit_compilation
shader_compilation
sleep_blocking
cpu_scheduling_delay
compute_supply_shortage
phase_high_load
gpu_long_task
```

每个槽位写入：

```text
root_cause_id_N
perfsage_category_N
```

## 上下文生成

以`docs/recommendation-taxonomy-v1.md`字段为准。至少接入当前已经能够提供的数据：

- 所有分类：发生场景、主线程阻塞函数、归因影响时长。
- IO：多个完整文件路径及各自出现次数。
- 锁：等待方/持锁方进程和执行函数、等待时长；Codrax有更多信息时一并写入。
- 优先级翻转和sleep：阻塞主线程的全部线程、累计阻塞主线程时长、running/runnable/sleep/io/d、优先级、准确CPU供给、IO文件、等待锁；`wakeup_chain_json_N`按无边的阻塞线程统计集合写入。`mean_supply`仅描述Running期间供给，Runnable分支只能依据Runnable时长、优先级和同窗口CPU竞争，严禁把Runnable长解释为供给低。
- CPU调度：该根因必须提供当前帧范围内Top5整机高负载线程，至少包含真实线程名和`cpu_load`。当前没有高负载线程的执行函数，不得伪造；PerfSage会用线程名尝试定位线程创建或任务提交入口。
- 算力供给：目标与基线匹配帧对应线程Running期间供给，范围0..1，1代表大核满频。
- 绘制阶段：`phase_name`，统一映射`phase_high_load`。
- GC：可选GC名称。
- Shader：编译线程、场景、机型和GPU型号。

结构字段必须输出合法JSON字符串；空值使用空字符串、空数组或不写键，不使用Python对象repr。

## 数据安全

- 上述上下文只允许送入内网模型。
- 禁止把文件路径、源码符号、线程、唤醒链或内部分类ID送到DeepSeek等公网模型。
- 外部验证必须先使用PerfSage脱敏器；PerfSage会拒绝含结构化内部上下文的外部请求。

## 失败隔离

- 单条上下文构建失败时保留根因和分类，`cause_context_json_N`置空并记录错误类型。
- Binder证据不足时生成条件式保守建议，不允许整帧没有建议。
- 源码找不到时交给PerfSage按AOSP知识和内网LLM生成条件式建议，不无限要求新增字段。
- 案例库、源码检索或单类建议失败不能阻断原HTML。

## 必测项

1. `root_cause_id_N`与`perfsage_category_N`直接透传，未生成任何新问题类型ID。
2. Codrax与PerfSage读取同一个`perfsage_category_N`，不存在二次映射。
3. IO多个文件按原始次数写入，PerfSage最终只向模型提供聚合Top 1。
4. 阻塞线程最终只深入Top 1；统计集合可以作为阻塞证据，但不得生成虚假的谁唤醒谁关系。
5. `cpu_scheduling_delay`的CPU高负载线程为非空Top5，统计窗口是当前帧；`cpu_load`已从us转换为ms，Runnable建议不读取`mean_supply`。
6. 目标/基线供给值含义一致且只统计Running期间。
7. Measure、Layout、dequeueBuffer等仍使用统一`phase_high_load`并保留`phase_name`。
8. Binder证据不足仍有条件式帧级建议。
9. 外部模型调用携带内部上下文时被拒绝。
10. 每条正式根因缺少`root_cause_id_N`或`perfsage_category_N`时明确报契约错误，不能静默生成另一套ID。

执行PerfSage回归：

```powershell
cd [PERFSAGE_ROOT]
$env:PYTHONPATH='src'
python scripts/run_tests.py

# 阶段完成或最终交付前
python scripts/run_tests.py --full
```

完成后回复真实修改文件、调用链、映射表位置、12类覆盖情况、上下文字段生成位置、失败降级、测试命令与结果。不得只给设计说明。
