# 跨帧诊断旁路内部适配与真实数据验收

本文件只指导两个真实数据 Provider 的适配，不要求内部实现帧匹配、名称归一化、模式挖掘、历史比较、计数、评分或前端。以上逻辑全部由 PerfSage 提供。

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

不得识别测试脚本后返回演示树，不得把已有累计统计包装成树。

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

### 查询结果

每项返回 `TraceQueryResult`：

```python
TraceQueryResult(
    query_id=query.query_id,
    status="available",
    facts=[tree_payload],
    source={"mode": "pre_extracted"},
)
```

- 正式丢帧已有树：`source.mode=pre_extracted`；
- 匹配到的未丢帧临时读取 Trace：`source.mode=on_demand_trace`；
- 等价缓存：`source.mode=cache`；
- 已查询且确实无树：`empty`；
- 尚未提取：`not_extracted`；
- 数据源不支持：`unsupported`；
- 执行失败：`error`，并提供不含业务内容的 `error_code`。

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
