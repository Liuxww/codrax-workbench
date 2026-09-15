# 已归档：旧按需 Trace Provider 说明

本文件中的`function_aggregate/io_file`接口属于旧的逐帧建议补查流程，不是当前
跨帧主动诊断的适配契约。为避免内部Agent同时实现两套冲突接口，本文件不再作为
执行入口。

当前唯一适配说明：
[跨帧诊断旁路内部适配与真实数据验收](internal-progressive-cross-frame-adaptation.md)。

当前首批事实类型只有：

- `frame_call_tree`
- `frame_wakeup_tree`

以下历史内容仅保留用于追溯，不得执行。

---

# R1-T：按需 Trace 取证 Provider 适配（历史）

你是部署工程的适配 Agent。只有 R1 的当前内存数据契约已经通过后，才执行本任务；本任务完成前不要进入下一阶段。

## 1. 唯一职责边界

PerfSage负责判断缺少什么事实、生成 `TraceQuery`、校验返回状态、回灌事实并重新选择优化建议。部署工程负责解析真实帧位置并调用已经存在的Trace提取能力。

不得把Trace解析规则复制到PerfSage；不得让模型读取Trace；不得在部署工程中复制PerfSage的建议决策；不得用构造的查询结果、固定返回值或空列表冒充真实接口已接通。

## 2. 必须实现的同名接口

在部署工程新增一个薄适配类，类名可以遵循工程规范，但必须实现以下两个公开方法及参数、返回类型：

```python
from typing import Sequence
from perfsage.trace_context import TraceQuery, TraceQueryResult

class InternalTraceContextProvider:
    def capabilities(self) -> Sequence[str]:
        """只返回当前部署真实支持的事实族。"""
        ...

    def query_batch(
        self, queries: Sequence[TraceQuery]
    ) -> Sequence[TraceQueryResult]:
        """执行同一逻辑轮次；每个query_id必须且只能返回一次。"""
        ...
```

首批正式能力名：

- `function_aggregate`：返回 `function_name/total_time/running_time/count` 中真实可得的字段；时间统一为ms。
- `io_file`：返回 `path/operation/count/duration_ms` 中真实可得的字段；不能识别读写时不伪造 `operation`。

后续只有真实提取接口存在并完成验收时，才声明 `blocking_threads`、`binder_calls`、`thread_scheduling`、`render_stage`。旧名称 `io/lock/thread_state/binder/frame_func_info/function`只用于兼容已有Provider，新的适配不要使用旧名。

## 3. 每个查询的处理顺序

1. 使用 `query.frame_key.trace_path_id + function_name` 调用部署工程现有映射，取得对应侧真实Trace路径、应用线程ID、帧开始时间和结束时间。
2. 使用 `query.side` 区分 `target` 与 `baseline`。基线必须独立解析，禁止复用目标时间轴。
3. 把 `query.operation` 和 `query.parameters` 转换成现有提取接口支持的过滤、投影或聚合参数。禁止执行任意表达式或把模型文本当SQL。
4. 调用真实Trace提取接口；不要在Provider中重新实现Trace解析引擎。
5. 把真实返回转换成 `TraceQueryResult`，保留 `query_id`、状态、覆盖范围和提取器来源。

当前无法从外部文档确定部署工程中“帧定位”和“Trace片段提取”的真实函数名、模块、异常类型及取消方式。适配 Agent 必须先在工程中定位真实实现并把函数签名报告给用户；找不到或存在多个候选时停止询问，禁止自造接口或临时返回空数据。

## 4. 返回状态不可混用

```python
TraceQueryResult(
    query_id=query.query_id,
    status="available",  # available/empty/unsupported/not_extracted/error
    facts=[...],
    error_code="",
    message="",
    coverage={
        "complete": True,
        "start_ts_us": real_start_ts_us,
        "end_ts_us": real_end_ts_us,
        "trace_segment_count": real_segment_count,
    },
    source={
        "kind": "trace",
        "extractor": real_extractor_name,
        "extractor_version": real_extractor_version,
    },
)
```

- `available`：查询真实执行成功且存在记录。
- `empty`：查询真实执行成功、覆盖完整且确认没有记录，必须 `coverage.complete=true`。
- `not_extracted`：本次没有执行或缺少必要前置数据。
- `unsupported`：当前提取器明确不支持该事实族或操作。
- `error`：执行过但失败；提供稳定错误码，不把敏感路径写入外部日志。

查询失败不能阻断其他query。未知或重复query_id、错侧、负时长或超过预算的结果必须被拒绝或降级，部署侧不得吞错后返回 `empty`。

## 5. 接入正式调用链

只创建一次Provider，并注入 PerfSage 的配置化服务入口；报告仍只调用一次 `generate()`：

```python
provider = InternalTraceContextProvider(
    frame_locator=existing_real_frame_locator,
    trace_extractor=existing_real_trace_extractor,
)

service = FrameReportService.from_config(trace_context_provider=provider)

html_path = service.generate(
    real_frame_df,
    operation_context_provider=real_operation_context_provider,
)
```

模型、源码根目录、SQLite索引、缓存、并发、报告输出位置和阈值均由 PerfSage 根目录的 `config/perfsage.local.json` 加载。部署工程不得创建 `Settings`、模型客户端或 `SolutionMiningWorkflow`，不得读取配置后把这些值转传给 PerfSage。不要在 `generate()` 前手工调用 `workflow.run()`，不要把Provider查询结果另传一份给前端。PerfSage会把回灌事实写入portfolio并让报告读取同一覆盖层。

## 6. 分步验收；失败立即停止

先运行PerfSage协议测试，不得修改测试或测试数据：

```text
python -m pytest tests/test_trace_context.py tests/test_trace_query_planner.py tests/test_trace_feedback.py -q
```

随后在部署工程新增“真实Provider验收”，必须调用生产映射和真实Trace提取函数：

| 编号 | 真实数据 | 必须证明 |
|---|---|---|
| R1-T1 | 一帧只有Measure叶子且确有更细函数事实 | 发生一次`function_aggregate`查询；回灌函数能在该帧关键证据中看到；若事实足以改变动作，诊断记录前后分支变化 |
| R1-T2 | 一帧IO文件已知但读写不明 | 发生`io_file`查询；真实读/写语义进入建议选择；无法识别时保持核查建议，不按扩展名伪造 |
| R1-T3 | 真实匹配基线帧 | target/baseline在同一批次、各自使用真实帧窗口；两侧事实分别进入对比表，不复制、不补零 |
| R1-T4 | 实际完整空结果 | 返回`empty + complete=true`；与`not_extracted/unsupported/error`在诊断中可区分 |
| R1-T5 | 实际失败样本或可控异常路径 | 当前query为error，其他query继续；报告仍生成且不把失败解释为“没有问题” |
| R1-T6 | 正式一次`service.generate()` | 日志包含`trace_fact_acquisition`的query数量、五态计数和决策变化数；HTML建议与关键证据引用同一回灌事实 |

真实验收不得把 `TraceQueryResult` 写死在测试中。测试必须先断言调用了部署工程真实帧定位函数和真实提取函数，并核对输入Trace标识、线程ID、开始/结束时间来自当前生产记录。没有合适真实样本时标记“未覆盖”，不能构造生产结论或修改输入使其命中。

## 7. 提交给用户的脱敏结果

只提交：Provider实现文件和类名、复用的真实帧定位/提取函数签名、声明的能力、每项测试命令与退出码、query数量和五态计数、目标/基线覆盖情况、未覆盖能力及待确认问题。不得提交Trace路径、函数明细、文件名、应用名或原始证据。

任何真实接口或字段的获取方式不确定时，停在当前编号向用户确认；不要修改PerfSage契约、决策逻辑或测试来绕过。
