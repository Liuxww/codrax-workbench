# 数据 Provider 字段语义与 OSS 定位指南

> 本文仅维护旧生产链路的两个 Provider，不用于新入口适配。
> 新入口的字段、完整树结构与取证方法以 [Provider v2 契约](provider-contract-v2-draft.md) 为准，
> 接入步骤见 [Provider v2 分阶段接入](internal-provider-v2-onboarding.md)。不要混用两套接口。

> 本文专门给用户和适配 Agent 一起对照 OSS/数据库源码使用。机器是否接受数据，
> 仍以 `contracts/` 下的 Schema 为准。任何字段在真实工程中如何取得，都必须先由
> 用户确认来源；本文不会假定 OSS 中存在某个具体函数名。

## 一、先区分两类数据

PerfSage 需要两个 Provider，它们不是同一批数据，也不应一次性全部加载。

1. **OperationContextProvider：用例级轻事实。** 来自现有数据库和批量提取结果，
   包含操作目录、全量轻量帧、丢帧、事件和 Trace 元数据。PerfSage 每次只取一个
   应用下的一个用例及其全部 trial。
2. **TraceContextProvider：代表帧深度事实。** 只有 PerfSage 发现候选规律并选中
   代表帧后才调用。内部使用真实 OSS 能力，从对应 Trace 提取主线程/RenderThread
   调用树和阻塞依赖树。

轻事实用于“全局发现问题和准确计算影响范围”，深事实用于“检查少量代表帧，解释
为什么出现该规律”。不得给所有帧提前生成深度树。

## 二、OperationContextProvider

### 2.1 操作目录 `operations`

| 字段 | 含义 | 单位/类型 | 数据来源与注意事项 |
|---|---|---|---|
| `test_version` | 当前记录属于哪个测试版本 | 非空字符串 | 目标、基线使用各自真实版本标识 |
| `test_date` | 本次测试日期或批次日期 | 非空字符串 | 用于区分不同测试批次，不用于推导时序 |
| `app_name` | 被测应用 | 非空字符串 | 保留真实数据库值 |
| `test_scene_name` | 测试用例名称 | 非空字符串 | 一个用例可以执行多个 trial |
| `test_scene_trial_id` | 一次完整用例执行的 ID | 字符串或整数 | **时序隔离键**；不同 trial 的帧绝不能串联 |
| `operation_ordinal` | 该操作在用例中的第几步 | 从 0 开始的整数 | 由数据提供方从操作定义中提取；目标和基线用它对齐同一步 |
| `atom_scene_operation` | 原子操作名称 | 非空字符串 | 例如进入页面、点击入口；同一步两侧名称必须一致 |
| `atom_scene_operate_id` | 这一次操作记录的唯一 ID | 字符串或整数 | 目标与基线可以不同；用于把本侧帧/事件归属到操作 |
| `thread_id` | 该操作对应的应用主线程 ID | 字符串或整数 | 用于同一应用重启检测和事件归属 |
| `atom_scene_operate_begin_time` | 操作开始的 Trace 时间 | **微秒** | 必须是 Trace 时间轴上的时间，不是墙上时钟 |
| `atom_scene_duration` | 操作持续时间 | **秒** | 不要预先换算为毫秒 |
| `current_page` | 操作发生前/发生时页面 | 非空字符串 | 提取失败值包含 unknown/unmatched/待调整时，应视为真实提取失败，不能编造 |
| `operation_type` | PerfSage从修正后的操作名称推断 | 无需提供 | 适配端不做类型映射；名称无法确定时由PerfSage标记unknown |
| `next_page` | 操作完成后的页面 | 非空字符串 | 页面不切换时可与 `current_page` 相同 |

目标与基线操作通过以下语义键配对：

```text
app_name + test_scene_name + test_scene_trial_id + operation_ordinal
```

`atom_scene_operate_id`不是跨版本配对键。

### 2.2 全量轻量帧 `frames`

每一行是一帧。除上面的版本、应用、用例、trial、操作归属字段外，还需要：

| 字段 | 含义 | 单位/类型 | 数据来源与注意事项 |
|---|---|---|---|
| `trace_path_id` | Trace 的非路径标识 | 非空字符串 | 与 `function_name` 共同唯一定位一帧；不能传本地绝对路径 |
| `function_name` | 内部已有的帧标识 | 非空字符串 | 虽名为 function，但此处承担 frame ID 作用，不应改成函数语义名 |
| `thread_id` | 应用主线程 ID | 字符串或整数 | 用于试次内排序、重启和事件关联 |
| `kernel_time` | 帧起点在 Trace 时间轴上的时间 | **微秒** | 不是 CPU kernel 耗时；与 `function_cost` 共同确定查询窗口 |
| `function_cost` | 已有帧主链耗时 | **毫秒** | 沿用现有确定口径，不由适配端重新计算 |
| `running_time` | 主线程在该帧窗口内实际运行时间 | 毫秒 | 对应调度状态 running |
| `runnable_time` | 主线程可运行但未获得 CPU 的时间 | 毫秒 | 只表示等待调度，不用运行供给解释它 |
| `sleep_time` | 主线程可中断睡眠/等待时间 | 毫秒 | 对应 sleep |
| `interrupt_sleep_time` | 内部历史字段名，表示主线程 D 状态时间 | 毫秒 | 按既有语义使用，不按英文名重新解释 |
| `io_cost` | 主线程 IO 状态时间 | 毫秒 | 对应内部 io 状态 |
| `rt_running_time` | RenderThread 实际运行时间 | 毫秒 | 统计窗口使用 RenderThread 自己的渲染范围 |
| `rt_runnable_time` | RenderThread 等待调度时间 | 毫秒 | 对应 runnable |
| `rt_sleep_time` | RenderThread sleep 时间 | 毫秒 | 对应 sleep |
| `rt_interrupt_sleep_time` | RenderThread D 状态时间 | 毫秒 | RenderThread 当前不要求 `rt_io_cost` |
| `is_display` | 这一帧是否向 GPU 送数据 | 布尔值 | `false`就是未送显；不等价于“必然丢帧” |

**丢帧不能由 `function_cost > 16.67ms` 推测。** 是否丢帧只按同一侧
`trace_path_id + function_name`能否在`jank_frames`精确命中计算。

### 2.3 丢帧 `jank_frames`

| 字段 | 含义 | 注意事项 |
|---|---|---|
| 公共归属字段 | 指明版本、应用、用例、trial 和操作 | 必须与全量帧一致 |
| `trace_path_id + function_name` | 丢帧唯一键 | 必须能在同侧 `frames` 中精确命中且只能命中一次 |
| `perfsage_context` | 已完成后校验的逐帧问题结论和上下文 | 传真实对象或 JSON 字符串；完整格式沿用逐帧正式契约 |

真实没有丢帧时，返回带正确列定义的空 DataFrame。查询没做、查询失败不能伪装成空。

### 2.4 生命周期与输入事件 `events`

| 字段 | 含义 | 单位/类型 | 注意事项 |
|---|---|---|---|
| 公共归属字段 | 事件所属版本、应用、用例、trial、操作 | — | 数据库已经有归属时直接使用，不按时间二次猜测 |
| `timestamp` | 事件开始时间 | 微秒 | Trace 时间轴绝对时间 |
| `end_timestamp` | 事件结束时间 | 微秒 | 必须不早于开始时间 |
| `thread_name` | 发生事件的线程名 | 非空字符串 | 一个操作内与 `thread_id` 共同区分来源 |
| `thread_id` | 发生事件的线程 ID | 字符串或整数 | 不同线程的事件不能合并 |
| `status` | 事件大类 | input/start/resume/pause/stop | 生命周期直接使用四个状态；输入统一为 input |
| `type` | 输入事件的具体类型 | 非空字符串 | 仅 `status=input` 必填，例如 click、swipe |

### 2.5 Trace 元数据 `trace_metadata`

| 字段 | 含义 | 单位/类型 |
|---|---|---|
| `test_version`、`test_date` | Trace 所属测试批次 | 字符串 |
| `trace_path_id` | 与帧表关联的 Trace 标识 | 非空字符串 |
| `trace_begin_time` | Trace 起始时间 | 微秒 |
| `trace_duration` | Trace 持续时间 | 秒 |

本批所有帧引用的`trace_path_id`都必须在元数据中存在。真正的本地文件路径由内部
Provider自己解析，不能作为报告数据交给 PerfSage。

## 三、TraceContextProvider 的查询

PerfSage 传入的是 `TraceQuery`，内部 Agent 不生成查询，只消费它：

| 字段 | 含义 | 内部应该怎么用 |
|---|---|---|
| `query_id` | PerfSage 生成的不透明请求 ID | 原样放回结果，不能自己重建 |
| `frame_key.trace_path_id` | Trace 标识 | 调用内部真实映射找到 Trace 文件/对象 |
| `frame_key.function_name` | 帧标识 | 与 Trace 标识一起调用已有帧定位逻辑 |
| `side` | 查询目标侧还是基线侧 | `target`或`baseline`，必须进入正确数据源 |
| `fact_type` | 需要哪种事实 | `frame_call_tree`或`frame_wakeup_tree` |
| `operation` | 查询动作 | 第一版固定 `traverse`，即保留树结构 |
| `parameters.start_time_us` | PerfSage 已知的帧窗口起点 | 微秒；应与真实帧定位结果核对 |
| `parameters.end_time_us` | PerfSage 已知的帧窗口终点 | 微秒；冲突时返回 error，不静默换帧 |
| `parameters.thread_roles` | 需要哪些线程角色 | 第一版为 main、render_thread |
| `parameters.min_duration_us` | 允许过滤的最小时长 | 当前100微秒；只能过滤短叶节点，不能断开有效调用路径 |

## 四、调用树 `frame_call_tree`

这不是函数耗时统计表，而是 OSS 原始嵌套调用关系。

| 字段 | 含义 |
|---|---|
| `schema_version` | 固定 `frame_call_tree/0.1` |
| `threads[]` | 主线程和 RenderThread 各自的树，不能提前合并 |
| `thread_role` | `main`或`render_thread` |
| `thread_id`、`thread_name` | OSS 实际线程身份 |
| `roots[]` | 该线程在帧窗口内的顶层调用节点，可以有多个 |
| `node_id` | 本次查询内唯一的节点 ID；同名调用也必须不同 |
| `event_name` | Trace 中真实函数/打点名称，原样返回 |
| `start_time_us` | 节点的 Trace 绝对开始时间，微秒 |
| `duration_us` | 节点持续时间，微秒 |
| `children[]` | OSS 已确认的直接子调用；父节点必须覆盖子节点时间 |

不能使用`{"func_1":{"func_2":{}}}`，因为同名函数多次出现会相互覆盖，且无法
保存每次调用的时序和耗时。

## 五、唤醒/阻塞依赖树 `frame_wakeup_tree`

它表达“当前应用线程为什么在等待”，不是所有`sched_wakeup`事件列表，也不是旧
`blocking_threads`累计统计。

| 字段 | 含义 |
|---|---|
| `schema_version` | 固定 `frame_wakeup_tree/0.1` |
| `direction` | 固定 `blocked_thread_to_upstream_dependency` |
| `roots[]` | 当前被分析的应用主线程或 RenderThread |
| `node_id` | 本次查询内唯一依赖节点 ID；同一线程多次阻塞必须拆成多个节点 |
| `thread_id`、`thread_name` | 这个依赖节点对应的真实线程 |
| `dependency_start_time_us` | 本次依赖区间起点，Trace绝对微秒 |
| `dependency_end_time_us` | 本次依赖区间终点，Trace绝对微秒 |
| `scheduler_slices[]` | 该线程在本次依赖区间内的原始调度片段 |
| `scheduler_slices[].state` | running/runnable/sleep/d/io |
| `scheduler_slices[].start_time_us` | 调度片段开始时间，Trace绝对微秒 |
| `scheduler_slices[].duration_us` | 调度片段持续时间，微秒 |
| `children[]` | OSS 有证据确认的更上游依赖线程 |

方向举例：主线程等待工作线程，工作线程又等待 Binder 线程，则树为：

```text
main（被阻塞）
└─ worker（main依赖它）
   └─ binder（worker又依赖它）
```

这棵树必须来自 OSS 已有唤醒/等待关系证据。只有线程累计阻塞时长、没有关系时，
不能构造父子节点。

## 六、Trace 查询返回信封

每个查询必须且只能返回一个同 `query_id` 的 `TraceQueryResult`。

| 字段 | 含义 |
|---|---|
| `status` | 本次真实查询结果状态，见下表 |
| `facts` | `available`时恰好一棵所请求类型的树；其他状态为空 |
| `coverage` | 实际查询是否完整及真实查询窗口 |
| `source.mode` | `pre_extracted`已有结果、`on_demand_trace`临时读Trace、`cache`等价缓存 |
| `source.extractor` | 实际调用的 OSS 提取入口名称，不填虚构名称 |
| `source.extractor_version` | 实际 OSS 版本或可追踪修订标识 |
| `error_code` | `error`时必填的稳定错误码，不包含业务数据 |
| `message` | 可选脱敏说明，不能放 Trace 路径、调用栈或业务内容 |

状态必须这样选择：

| 状态 | 精确定义 |
|---|---|
| `available` | 已调用真实入口，得到一棵有效树 |
| `empty` | 已调用真实入口，确认该帧没有这种事实；`coverage.complete=true` |
| `not_extracted` | 本轮没执行、Trace没保留或缺少帧定位信息 |
| `unsupported` | 已确认当前 OSS 根本没有这种提取能力 |
| `error` | 调用了真实入口，但异常、超时、时间窗冲突或结构转换失败 |

## 七、你指导内部 Agent 的实际顺序

P0 阶段先不要让 Agent 写代码。让它在 OSS 和数据库工程中分别找到以下真实入口，
填写表格并交给你确认：

| 所需能力 | 真实文件/类/函数 | 输入参数 | 原始返回字段 | 原始单位 | 是否需要转换 |
|---|---|---|---|---|---|
| 操作目录查询 | 待内部填写 | | | | |
| 单用例全量轻帧查询 | 待内部填写 | | | | |
| 单用例丢帧查询 | 待内部填写 | | | | |
| 生命周期/输入事件查询 | 待内部填写 | | | | |
| Trace元数据查询 | 待内部填写 | | | | |
| `trace_path_id + function_name`定位帧 | 待内部填写 | | | | |
| 主线程调用树 | 待内部填写 | | | | |
| RenderThread识别与调用树 | 待内部填写 | | | | |
| 阻塞/唤醒依赖树 | 待内部填写 | | | | |
| 依赖线程调度片段 | 待内部填写 | | | | |

你只需要判断它找到的是否真是现有数据或 OSS 能力，以及字段语义是否与本文一致。
确认一项后再实现一项。找不到时记录为缺口并与你讨论，不能让 Agent 创建一个名字
相同但固定返回空数据的新函数。
