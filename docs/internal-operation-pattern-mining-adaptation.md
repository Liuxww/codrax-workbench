# 操作数据分批接入提示词与验收

> 本文是用例级原始数据Provider的唯一适配说明。Provider返回DataFrame；PerfSage
> 将单个用例批次与操作目录组装后，其机器结构必须通过
> `contracts/operation-context.schema.json`。不得从演示HTML或旧文档反推字段。

本文件是操作、用例、应用和版本级数据分析的唯一内部适配说明。目标是避免一次性传输百万级全量帧：先提供目标与基线的完整原子操作目录，再由 PerfSage 按“应用 + 用例”主动拉取批次。每个批次包含该用例的全部 `test_scene_trial_id`，所有排序、统计、规律挖掘和跨批合并由 PerfSage 完成。

编码前先与用户共同阅读并填写
[数据 Provider 字段语义与 OSS 定位指南](internal-provider-field-dictionary.md)，确认每个字段的真实来源、单位和无数据语义。

不得继续构造完整 `operation_context`，不得在逐帧 `perfsage_context` 中嵌入操作级数据，也不得增加机器标识。`test_scene_trial_id` 必须保真传递，不同 trial 不得混合。

## 最终生产调用

内部工程只创建 Provider，并把它传给正式服务：

```python
from perfsage.report_service import FrameReportService
from your_real_adapter import create_operation_context_provider

provider = create_operation_context_provider()
service = FrameReportService.from_config()
html_path = service.generate(
    frame_df,
    operation_context_provider=provider,
    trace_evidence=trace_evidence,
)
```

`operation_context_provider` 与旧 `operation_context` 互斥。新接入必须只传 Provider。模型、源码、索引、缓存、模板和输出路径仍由 PerfSage 自己管理，内部工程不得转传配置。

## 必须实现的同名接口

适配模块必须提供零参数工厂：

```python
def create_operation_context_provider():
    return InternalOperationContextProvider(...)
```

Provider必须同步实现以下两个方法，参数名和返回结构不得修改：

```python
class InternalOperationContextProvider:
    def load_operation_catalog(self):
        return {
            "target": target_operations_df,
            "baseline": baseline_operations_df,
        }

    def load_test_case_batch(
        self, *, app_name, test_scene_name,
        target_trial_ids, baseline_trial_ids,
    ):
        return {
            "target": {
                "frames": target_frames_df,
                "jank_frames": target_jank_frames_df,
                "events": target_events_df,
                "trace_metadata": target_trace_metadata_df,
            },
            "baseline": {
                "frames": baseline_frames_df,
                "jank_frames": baseline_jank_frames_df,
                "events": baseline_events_df,
                "trace_metadata": baseline_trace_metadata_df,
            },
        }
```

返回值优先使用真实 `pandas.DataFrame`。不得在内部把全量帧转换成 `list[dict]`，不得提前排序、聚合、抽样或计算结论。

## 原子操作目录

`load_operation_catalog()` 一次加载操作元数据，不加载全量帧。目标和基线必须按以下四字段一一配对：

```text
app_name + test_scene_name + test_scene_trial_id + operation_ordinal
```

每张操作表必须包含：

```text
test_version
test_date
app_name
test_scene_name
test_scene_trial_id
operation_ordinal
atom_scene_operation
atom_scene_operate_id
thread_id
atom_scene_operate_begin_time   # 微秒
atom_scene_duration             # 秒
current_page
operation_type
next_page
```

目标和基线操作键集合必须完全相同，同一键的 `atom_scene_operation` 必须相同。一个键只能出现一次。`test_scene_trial_id` 使用真实值，不得按查询顺序重新编号。

## 用例批次查询

PerfSage从操作目录提取应用、用例和双方 trial ID，然后调用 `load_test_case_batch()`。方法必须只返回请求的应用、用例以及对应侧 `trial_ids`。禁止按全局时间范围查询相邻用例，禁止混入另一个用例，禁止目标侧缺失时复制基线数据或反向复制。

### frames

目标和基线全量帧表必须包含：

```text
test_version, test_date, app_name, test_scene_name, test_scene_trial_id
operation_ordinal, atom_scene_operation, atom_scene_operate_id
trace_path_id, function_name, thread_id
kernel_time                       # 微秒
function_cost                     # 毫秒
running_time, runnable_time, sleep_time, interrupt_sleep_time, io_cost
rt_running_time, rt_runnable_time, rt_sleep_time, rt_interrupt_sleep_time
is_display                        # bool；是否向GPU送数据
```

不得根据 `function_cost > 16.6667` 自行生成丢帧。帧顺序可以保持数据库原始顺序，PerfSage会在用例批内按 trial、操作和 `kernel_time` 排序。

### jank_frames

丢帧表必须至少包含与帧表相同的业务归属字段，以及：

```text
trace_path_id
function_name
perfsage_context   # 有值时传真实逐帧上下文
```

这里是**现有生产载荷的透传列**，不是本阶段的新适配对象。内部查询拿到什么就原样
放入该列，不解析、不补字段、不改名，也不向用户重新核对其内部结构。本阶段只校验
它是对象或JSON字符串。调用树和唤醒树由另一个Provider返回，不能放进这里。

丢帧唯一口径仍是同侧 `trace_path_id + function_name` 能在全量帧表中精确命中。一个丢帧键只能出现一次。空丢帧表表示真实查询结果为零，不表示尚未接入。

### events

事件表包含业务归属字段及：

```text
timestamp, end_timestamp          # 微秒
thread_name
thread_id
status                            # input/start/resume/pause/stop
type                              # status=input时必填：click/swipe等真实事件类型
```

真实查询无事件时允许返回带正确列定义的空 DataFrame。不得从操作名称推造生命周期事件。
同一操作内使用`thread_name + thread_id`区分事件来源；生命周期事件不要求`type`。

### trace_metadata

只返回本批 `frames.trace_path_id` 引用的Trace：

```text
test_version
test_date
trace_path_id
trace_begin_time                  # 微秒
trace_duration                    # 秒
```

每个帧引用的Trace都必须存在；不得传本地路径冒充 `trace_path_id`。

## PerfSage内部处理保证

1. 先校验完整操作目录并生成用例计划。
2. 每次只加载一个应用/用例，批内保留全部 trial。
3. 目标和基线操作严格配对，时序和连续性分析不跨 trial。
4. 完成批内操作、用例规律分析后释放原始批次。
5. 应用和版本级数量及时长精确累加。
6. 运行供给按阻塞线程 `running_time` 加权合并，不累加均值。
7. 前端时序只保留异常点、全部丢帧和有限抽样，不写入百万帧原始表。
8. 日志只输出批序号和行数，不输出应用名、用例名或原始业务数据。

## 分阶段适配任务

内部Agent一次只执行一个阶段。任一阶段失败立即停止，不得执行下一阶段。

### O0：定位真实查询入口

只读检查并记录脱敏位置：原子操作表、全量帧表、丢帧表、事件表、Trace元数据表，以及目标/基线数据源。逐字段确认真实来源、单位和类型。不清楚的字段必须询问用户，不写生产代码。

验收：提交字段来源表；所有必需字段均有真实查询位置。不得用“后续补充”、空值或推测通过。

### O1：实现完整操作目录

只实现 `load_operation_catalog()` 和零参数工厂，不加载帧表。

验收：目标、基线行数分别等于数据库真实原子操作数；四字段键各自唯一且双方集合完全一致；相同键的操作名一致；trial ID与数据库抽查值一致，没有重新编号。

### O2：实现单用例批次

只实现 `load_test_case_batch()`。SQL或现有查询接口必须使用方法入参过滤真实数据。

验收：任选一个真实应用/用例运行，逐表与数据库对账；所有返回行都属于请求用例和trial；每条丢帧均命中全量帧；每条帧均命中Trace元数据。不得为了通过检查修改测试、fixture、阈值或构造数据。

### O3：跑PerfSage固定回归

```text
python -m pytest tests/test_operation_batching.py tests/test_quality_gate.py tests/test_operation_pattern_mining.py tests/test_difference_lens.py tests/test_report_service.py tests/test_live_operation_acceptance.py -q
```

验收：测试全部通过。禁止修改这些测试及演示数据来适应内部实现。

### O4：跑真实Provider门禁

```text
python scripts/run_live_operation_gate.py --module <适配模块> --engineering-root <内部工程根目录>
```

该命令会调用 `create_operation_context_provider()`，遍历完整操作目录中的每个应用/用例，并实际消费真实批次。验收输出必须为 `PASS`，并对账：

- `batch_count` 等于操作目录中不同 `app_name + test_scene_name` 数量。
- `operation_pair_count` 等于目标操作目录行数，也等于基线操作目录行数。
- `source_counts` 各表总数与使用相同过滤条件直接查询数据库的总数一致。
- `max_batch_counts` 是任一单批次的最大帧数与丢帧数，用于证明峰值输入被限制在
  单个应用/用例；除非真实数据只有一个用例，否则不得等于整个版本的百万级全量帧数。
- 控制台出现每批 `operation_batch_processing/running` 进度，最终出现 `completed`。

禁止在适配模块中识别验收脚本并返回演示数据，禁止读取 PerfSage examples/tests 构造生产返回值。

### O5：接入正式报告

把Provider传给 `FrameReportService.generate(operation_context_provider=provider)`，不再传 `operation_context`。使用一组真实目标/基线生成六页HTML。

验收：丢帧数量与数据库一致；用例、trial和操作数量一致；随机抽查至少三个用例的时间线、送显、生命周期、目标/基线差异及建议证据。HTML成功不等于验收成功，任何空页面都必须结合控制台阶段日志排查。

## 失败处理

契约错误会在控制台给出阶段、表、字段、错误码、行数和修正方向。不得捕获异常后传空数据继续生成报告。若字段无法从现有接口获取，停止并询问用户；只有用户明确决定取消某项能力后，才能修改契约或实现。
