# Codax Engineering → PerfSage 输入语义契约 2.1

> 本文保留共享单帧结构及兼容报告投影的字段语义。vnext 用户不需要实现旧逐帧报告服务或构造完整旧 Provider；输入以 [vnext 使用说明](perfsage-vnext-usage.md)和[本地工具契约](local-tools-contract.md)为准。本文对外部已确认类别的消费约束不替代 `src/perfsage/analysis` 的确定性根因规则。

本文件与`contracts/perfsage-context.schema.json`共同构成生产契约。Schema约束结构，本文件约束含义；二者冲突时停止接入并更新契约，内部Agent不得自行解释。

经过当前机器契约和实际消费链校验的完整三根因、目标/基线样例见 [`examples/perfsage_context_v21_complete.json`](../examples/perfsage_context_v21_complete.json)。适配时替换为真实数据，不得复制样例值作为生产结果。

## 唯一事实源

每个目标帧只传一个`perfsage_context`。它是PerfSage唯一事实源；旧DataFrame平铺列只允许服务旧报告，对PerfSage没有覆盖权。生产者新输出固定为2.1，1.0和2.0只读兼容。

## 身份与裁决

| 字段 | 语义 | 禁止解释 |
|---|---|---|
| `frame_key.trace_path_id` | 目标Trace文件唯一标识 | 不是URL |
| `frame_key.function_name` | 内部用于定位该帧的函数/帧标识 | 不再传`frame_id` |
| `root_cause_id` | 内部稳定根因ID，用于追溯 | 不参与建议类型匹配 |
| `perfsage_category` | 已统一的建议机制类别 | PerfSage不得二次映射 |
| `rank` | 当前帧内影响程度顺序 | 必须从1连续排列 |
| `source` | 最终裁决来源 | 正式值仅`rule_confirmed/codrax_validated` |
| `impact_ms` | 该根因对当前帧的归因影响时长 | 不是根因出现次数或完整阶段耗时 |

一个`root_cause_id`只能稳定映射到一个`perfsage_category`；多个不同`root_cause_id`允许共享同一类别。`oss_fallback`只能位于`fallback_root_cause`，不参与收益和向上聚合。

### `io_blocking`附加要求

`io_blocking`表示当前关键线程在`running/runnable/sleep/d/io`五种状态中`io`时长最长。对应根因的`context.availability.io_file`必须为`available`，且`context.io_file`至少包含一项；每项使用完整`path`和出现`count`。缺失文件属于契约错误，禁止交给LLM猜测。

PerfSage保留全部文件及次数，按次数选择Top1文件深入分析。次数只代表出现频率，不代表耗时；收益仍使用该根因`impact_ms`。

## Trace事实

所有时长字段均为毫秒。

| 字段 | 正式含义 | 明确不表示 |
|---|---|---|
| `frame_func_info[]` | 主线程和渲染线程在该帧内Trace可见函数及调用次数`cnt`、运行/总时长 | 不是阻塞线程执行函数；关键证据按`running_time`取TOP5 |
| `main_thread_blocked_function` | 主线程被阻塞时主线程正在执行的函数 | 不是阻塞者的函数 |
| `blocking_threads[].cost` | 该线程累计阻塞当前主线程的总时长 | 不是自身运行时长、次数或单次区间 |
| `blocking_threads[].caller` | 当该线程D状态最长时，持锁线程正在执行的内核函数 | 不是完整内核调用栈，也不能单独证明完整锁依赖链 |
| `blocking_threads[]` | 阻塞当前主线程的线程统计集合 | 不含谁唤醒谁的有向关系 |
| `high_load_threads[]` | 每项只包含必需字段`thread_name`和`cpu_load`；`cpu_load`是当前帧内按算力折算的等效大核运行时长，内部us÷1000后传入 | 不提供`running_time`，也不是0至1比例 |
| `mean_supply` | 线程在Running期间获得的平均算力供给比例 | 不是运行时长；不得用于解释Runnable、Sleep、D或IO |
| `io_file[]` | 当前帧涉及的多个IO文件；每项只传`path`和`count` | 不提供单个文件的`extensions`；次数Top1不等于耗时Top1 |
| `phase_name` | 由Trace可见叶子阶段点位转换出的标准阶段语义 | 不是第二份独立Trace证据；不新增`trace_point` |

当`blocking_threads[]`中某项`d_time`大于零且为该线程最长状态时，`caller`为强制字段。PerfSage用它推测持锁方正在进行的内存映射、缺页、页缓存、内存回收、文件系统或驱动类工作，再结合源码确认；缺失时在模型调用前报契约错误。

原始`measure`等叶子点位保留在真实`frame_func_info`中；`phase_name`用于选择Measure/Layout/Draw等机制知识。

## 可用状态

`context.availability`对重要事实使用五态：

- `available`：必须同时提供非空数据。
- `empty`：已执行提取并确认不存在，必须显式提供空字符串或空数组。
- `unsupported`：当前Trace或工具不支持，不得携带数据。
- `not_extracted`：本次没有执行提取，不得写0冒充结果。
- `error`：执行过但失败，不得携带猜测数据。

字段和状态都省略时按`not_extracted`处理。`0`只能表示真实测得为0，不能表示缺失。

## 版本对比不变量

- `single_version`固定使用`未匹配 + not_applicable + baseline_frame_key=null`。
- 已匹配版本对比固定使用`completed`，并提供`baseline_frame_key`和`baseline_cost_ms`。
- 未匹配版本对比固定使用`未匹配 + insufficient_data + baseline_frame_key=null`。
- `target_cost_ms`若提供，必须等于`frame_metrics.function_cost_ms`。
- 三个差值字段同时提供时，`delta_cost_ms = target_cost_ms - baseline_cost_ms`。

## 失败原则

结构、单位、来源、rank、身份映射、可用状态或版本对比关系不满足时，必须在调用LLM之前失败，并输出精确JSON路径。不得删除错误字段后继续运行，不得用确定性降级掩盖输入契约错误。

内部生产路径必须在调用PerfSage前执行等价校验；人工排障可直接运行：

```powershell
python run.py validate-context path/to/perfsage-context-or-frame-batch.json
```
