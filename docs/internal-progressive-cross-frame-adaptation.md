# 跨帧诊断旁路内部适配与真实数据验收

> 本文件是当前跨帧数据接入的唯一人工说明。机器结构以
> `contracts/operation-context.schema.json`、`contracts/progressive-trace-query.schema.json`、
> `contracts/progressive-trace-result.schema.json`、
> `contracts/frame-call-tree.schema.json` 和
> `contracts/frame-wakeup-tree.schema.json` 为准。格式示例见
> `examples/trace_provider_contract_example.py`。其他旧 Trace Provider 文档
> 不得用于反推当前接口。

本文件只指导两个真实数据 Provider 的适配，不要求内部实现帧匹配、名称归一化、模式挖掘、历史比较、计数、评分或前端。以上逻辑全部由 PerfSage 提供。

字段含义和需要用户协助定位的 OSS 能力，先阅读并填写
[数据 Provider 字段语义与 OSS 定位指南](internal-provider-field-dictionary.md)。

必须先完成操作数据 O0～O5，再按 P0～P5 顺序执行。每次只执行一个任务；测试或真实数据对账失败立即停止，不得修改 PerfSage 测试、fixture、阈值或构造数据通过。

## 最终调用方式

```python
from perfsage.report_service import FrameReportService
from your_real_adapter import (
    create_operation_context_provider,
    create_trace_context_provider,
)

operation_provider = create_operation_context_provider()
trace_provider = create_trace_context_provider()

service = FrameReportService.from_config(
    trace_context_provider=trace_provider,
)
html_path = service.generate(
    frame_df,
    operation_context_provider=operation_provider,
)
```

配置文件 `config/perfsage.local.json` 中打开：

```json
{
  "progressive_analysis": {
    "enabled": true,
    "trace_query_batch_size": 64,
    "history": {
      "enabled": false,
      "database_path": "data/history/perfsage-history.sqlite3",
      "selected_dataset_ids": [],
      "minimum_comparable_datasets": 3
    }
  }
}
```

内部代码不读取、复制或转传这段配置。

## Provider 一：操作级全量轻事实

继续使用已经约定的零参数工厂：

```python
def create_operation_context_provider():
    return InternalOperationContextProvider(...)
```

以及两个同步方法：

```python
load_operation_catalog()
load_test_case_batch(
    *, app_name, test_scene_name,
    target_trial_ids, baseline_trial_ids,
)
```

完整字段、返回表和逐阶段验收只以 [操作数据分批接入提示词](internal-operation-pattern-mining-adaptation.md) 为准。本阶段不再新增操作表字段，也不允许把调用树或唤醒树塞入 DataFrame。

## Provider 二：单帧深度事实

内部适配模块增加零参数工厂：

```python
def create_trace_context_provider():
    return InternalTraceContextProvider(...)
```

Provider 沿用 PerfSage 已有接口：

```python
class InternalTraceContextProvider:
    def capabilities(self):
        return ["frame_call_tree", "frame_wakeup_tree"]

    def query_batch(self, queries):
        ...
```

`queries` 中每项都是 `perfsage.trace_context.TraceQuery`。内部必须使用：

- `query_id`：原样回传；
- `frame_key.trace_path_id + frame_key.function_name`：定位真实帧；
- `side`：区分目标与基线；
- `fact_type`：选择调用树或唤醒树；
- `parameters.start_time_us/end_time_us`：限定真实 Trace 区间。
- `parameters.thread_roles`：第一版固定请求 `main` 与 `render_thread`；
- `parameters.min_duration_us`：当前为100微秒。允许过滤低于该值且没有保留后代的
  叶节点，但不得删除通向保留后代的祖先节点。

查询的机器契约为
[progressive-trace-query.schema.json](../contracts/progressive-trace-query.schema.json)。
通用的`trace-query.schema.json`还服务旧的有限事实补查，不得用它放宽本接口。

不得识别测试脚本后返回演示树，不得把已有累计统计包装成树。

### OSS调用边界

Provider收到每个查询后必须执行以下顺序：

1. 用`side + trace_path_id + function_name`调用真实帧定位入口，得到该侧Trace、
   应用主线程ID和真实帧窗口；不得只相信查询参数而跳过定位。
2. 校验定位窗口与`parameters.start_time_us/end_time_us`指向同一帧；存在冲突时
   返回`error`，不得静默选择其中一个。
3. `frame_call_tree`调用OSS现有调用栈多叉树入口，只取应用主线程及其
   RenderThread；`frame_wakeup_tree`调用OSS现有原始唤醒关系入口，并为树中每个
   线程取得该依赖区间内的调度状态片段。
4. 只做字段改名、单位换算和结构转换。不得在Provider中聚合同名函数、合并同名
   线程、推断不存在的父子关系或生成结论。
5. 每个`query_id`必须且只能返回一个`TraceQueryResult`。某条失败不能取消同批
   其他查询。

适配Agent在P0必须先向用户报告以下真实函数签名：帧定位、主线程调用树、
RenderThread匹配/调用树、唤醒关系树、线程调度片段。任何一个找不到时停止，
禁止新增同名假接口、固定返回空列表或从测试样例复制数据。

### 调用树最小返回

只返回应用主线程和 RenderThread。函数名或点位名原样传递，不在内部去数字、映射或聚合：

```python
{
    "schema_version": "frame_call_tree/0.1",
    "threads": [
        {
            "thread_role": "main",       # 或 render_thread
            "thread_id": 1234,
            "thread_name": "main",
            "roots": [
                {
                    "node_id": "本次查询内唯一ID",
                    "event_name": "Choreographer#doFrame",
                    "start_time_us": 1000000,
                    "duration_us": 18000,
                    "children": []
                }
            ]
        }
    ]
}
```

机器契约：[frame-call-tree.schema.json](../contracts/frame-call-tree.schema.json)。同名函数重复调用必须是不同节点，不能用函数名作为字典 key。

调用树的时间均为Trace绝对时间，单位微秒。父节点必须覆盖子节点；兄弟节点可以
同名但`node_id`必须不同。OSS若分别返回主线程与RenderThread两棵树，应当放在
同一个`threads`数组中，不得提前合并耗时。未发现RenderThread时仍可只返回主线程，
但`source`中必须保留真实提取器信息，不能构造空RenderThread。

### 唤醒关系树最小返回

根节点是当前被分析的应用/渲染线程，子节点是直接或间接依赖的上游线程。同一线程多次参与阻塞必须保留为不同 `node_id`：

```python
{
    "schema_version": "frame_wakeup_tree/0.1",
    "direction": "blocked_thread_to_upstream_dependency",
    "roots": [
        {
            "node_id": "wake-1",
            "thread_id": 1234,
            "thread_name": "main",
            "dependency_start_time_us": 1000300,
            "dependency_end_time_us": 1004500,
            "scheduler_slices": [
                {
                    "state": "sleep",
                    "start_time_us": 1000300,
                    "duration_us": 4200
                }
            ],
            "children": []
        }
    ]
}
```

机器契约：[frame-wakeup-tree.schema.json](../contracts/frame-wakeup-tree.schema.json)。调度状态只允许 `running/runnable/sleep/d/io`。第一版不要求完整性、Trace 边界、裁剪统计或被过滤节点汇总字段。

唤醒树表达的是“被阻塞线程 → 上游依赖线程”，不是所有发生过`sched_wakeup`的
线程清单。根节点必须是当前帧中的应用主线程或RenderThread；子节点必须有OSS已有
依赖证据。同一线程在两个不同阻塞区间出现时保留两个节点。`scheduler_slices`是该
节点在当前依赖区间内的原始片段，不能用整帧累计`blocking_threads`拆分或伪造。

### 查询结果

每项返回 `TraceQueryResult`：

```python
TraceQueryResult(
    query_id=query.query_id,
    status="available",
    facts=[tree_payload],
    coverage={
        "complete": True,
        "start_time_us": real_start_time_us,
        "end_time_us": real_end_time_us,
    },
    source={
        "mode": "pre_extracted",
        "extractor": real_oss_function_name,
        "extractor_version": real_oss_version,
    },
)
```

返回信封的机器契约为
[progressive-trace-result.schema.json](../contracts/progressive-trace-result.schema.json)，
其中`facts[0]`还必须与当前查询的`fact_type`一致。

- 正式丢帧已有树：`source.mode=pre_extracted`；
- 匹配到的未丢帧临时读取 Trace：`source.mode=on_demand_trace`；
- 等价缓存：`source.mode=cache`；
- 已查询且确实无树：`empty`；
- 尚未提取：`not_extracted`；
- 数据源不支持：`unsupported`；
- 执行失败：`error`，并提供不含业务内容的 `error_code`。

状态硬约束：

- `available`：`facts`恰好一个，且通过对应树Schema；
- `empty`：真实查询已经执行、结果确实为零，`facts=[]`且
  `coverage.complete=true`；
- `not_extracted`：未保留Trace、帧定位信息缺失或本轮没有执行；
- `unsupported`：OSS明确没有该能力；
- `error`：调用过真实入口但异常、超时、单位错误或窗口冲突，必须带稳定
  `error_code`。

不得将`not_extracted/unsupported/error`转换成`empty`。不得在`message`、日志或
外部报告中打印Trace绝对路径；本地调试日志只输出`query_id`、事实类型、状态、
节点数、耗时和错误码。

## 分阶段任务与验收

### P0：只读定位真实来源

只定位已有 Trace 事实提取入口，不写生产代码：

1. 如何由 `trace_path_id + function_name + side` 定位帧和 Trace；
2. 如何取得应用主线程与 RenderThread 的原始调用树；
3. 如何取得从应用/渲染线程向上游展开的原始唤醒关系树；
4. 如何取得每个依赖节点的原始调度状态片段；
5. 未丢帧匹配帧如何按需读取 Trace。

验收：逐项提交真实函数位置、参数、单位和返回结构。不清楚时询问用户，不使用空值或推测进入 P1。

### P1：建立工厂和能力声明

只实现 `create_trace_context_provider()`、`capabilities()` 和空的查询路由；尚不返回成功数据。

验收：工厂同步、零参数、位于内部工程；capabilities 精确包含两个事实类型。运行：

```text
python -m pytest tests/test_trace_context.py tests/test_progressive_schemas.py -q
```

### P2：接入调用树

只实现 `frame_call_tree + traverse`。必须调用真实提取逻辑，返回主线程和 RenderThread 原始树。

验收：从真实数据选 3 个丢帧，人工用 Trace 抽查根线程、父子关系、开始时间和耗时；同名重复节点没有被覆盖。不得修改契约测试。

### P3：接入唤醒树

只实现 `frame_wakeup_tree + traverse`。必须保留直接/间接依赖和逐节点原始调度 Slice，不用旧 `blocking_threads` 累计值拼树。

验收：从真实数据选择 1 个直接阻塞和 2 个间接阻塞帧，人工核对线程链和调度状态片段；同一线程两次阻塞能得到两个节点。

### P4：运行真实双 Provider 门禁

```text
python scripts/run_progressive_live_gate.py \
  --module <真实适配模块> \
  --engineering-root <内部工程根目录>
```

门禁会调用两个真实工厂，读取真实操作目录，找到包含目标丢帧的真实用例批次，再通过正式跨帧分析消费调用树和唤醒树。最终必须输出：

```text
"status": "PASS"
"uses_real_provider_factories": true
trace_status_counts.available >= 2
target_jank_count > 0
```

只跑固定单元测试或手工构造树不能通过 P4。

### P5：打开旁路并生成报告

在 PerfSage 配置中设置 `progressive_analysis.enabled=true`，按本文“最终调用方式”接入。使用一组真实目标/基线生成报告。

验收：

1. 旧六页、旧根因和旧优化建议数量保持不变；
2. 报告出现“跨帧与历史问题”；
3. 至少一个问题完整展示“有什么问题、为什么这样判断、怎么处理”；
4. 随机抽查 3 个匹配帧顺序没有交叉；
5. 随机抽查 3 个调用路径/唤醒依赖与真实 Trace 一致；
6. 单 trial 问题显示“仅一次执行，复现性未验证”，但不会被强制删除；
7. 某个 Trace 查询故障时，只降低相关问题状态，不影响旧报告生成。

## 禁止事项

- 不复制 PerfSage 的模板、静态资源、配置、历史库或算法到内部工程；
- 不让内部代码计算 IssueCase、影响帧数、模式分数或帧匹配；
- 不从 tests/examples 读取数据作为生产返回；
- 不修改测试输入或断言来适应内部返回；
- 不捕获契约异常后传空表继续生成报告；
- 不打印原始业务名、调用栈或 Trace 内容到日志。
