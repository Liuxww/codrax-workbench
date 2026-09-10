# operation_context 内部适配提示词与验收

本文由仓库根目录 `INTERNAL_AGENT_START_HERE.md` 唯一入口引用，不要脱离入口单独发送旧副本。只允许按 O0 → O1 → O2 → O3 顺序实施；当前阶段的代码、仓库测试和真实数据验收未全部通过时必须停止，不得进入下一阶段。

## 目标与唯一接入方式

在真实报告入口构造一个独立的 `operation_context`，并通过正式服务一次传入：

```python
html_path = service.generate(
    frame_df,
    operation_context=operation_context,
)
```

`operation_context` 不放进逐帧 `perfsage_context`。前者包含目标/基线全量帧和操作数据，后者只描述一条丢帧；嵌套会复制海量数据，也无法表达未丢帧。

这是唯一的跨帧数据入口。同一份对象会在 PerfSage 内部完成操作规律挖掘、测试质量门禁、版本/应用/用例/操作差异分析和系统视角洞察；接入侧不得为这些能力重复查询、复制或构造另一份上下文。

完整可运行结构见 [operation_context_demo.json](../examples/operation_context_demo.json)。该文件只用于理解格式和外部回归，禁止复制其数据进入生产。

## 不可违反的规则

0. **原始事实优先。** 接入侧只负责查询真实数据、映射已确认的字段语义、统一契约单位和装配容器；不得预先排序、配对、聚合、计算差值、判断规律、生成统计量或优化建议。这些处理全部由 PerfSage 完成。
1. 只能接真实查询与真实转换函数。不得复制演示数据、构造生产数据、填固定值、补零、复制目标侧为基线侧，或用空 DataFrame 掩盖未接通。
2. 不得修改 PerfSage 测试、fixture、断言、阈值、跳过条件或门禁命令来通过验收。
3. 某个字段不知道从哪里获取时，停止并向用户提交：字段名、需要的语义/单位、当前候选来源、无法确认的原因。获得确认后再实现。
4. 内部已有字段优先，但进入 PerfSage 边界时必须转换为本契约的同名字段。禁止让 PerfSage 猜别名、拼写或单位。
5. 丢帧唯一口径是：同侧 `jank_frames` 中存在相同 `trace_path_id + function_name`。16.6667 ms 超时只用于洞察，不能改变丢帧计数。
6. 日志只能输出阶段、表名、字段名、计数、错误码、脱敏行号和修复建议；不能输出应用名、Trace 标识/路径、线程名或证据正文。

## 唯一容器结构

五张表在正式调用中保持 DataFrame，不要把百万行数据序列化成 JSON：

```python
operation_context = {
    "schema_version": "operation_context/0.1",
    "analysis": {"pipeline_type": "android_app"},
    "target": {
        "operations": target_operation_df,
        "frames": target_all_frame_df,
        "jank_frames": target_jank_frame_df,
        "events": target_event_df,
        "trace_metadata": target_trace_df,
    },
    "baseline": {
        "operations": baseline_operation_df,
        "frames": baseline_all_frame_df,
        "jank_frames": baseline_jank_frame_df,
        "events": baseline_event_df,
        "trace_metadata": baseline_trace_df,
    },
}
```

不传 `analysis_id`、`analysis_run_id` 或快照字段。

## 字段契约

以下公共字段必须同时存在于 `operations`、`frames`、`jank_frames`、`events`：

| 字段 | 语义 |
|---|---|
| `app_name` | 应用名称 |
| `test_scene_name` | 用例名称 |
| `test_scene_trial_id` | 基线与目标一致的本次用例执行标识 |
| `operation_ordinal` | 用例内第几步操作，由数据提供方解析 |
| `test_version` | 测试版本 |
| `test_date` | 测试日期 |
| `atom_scene_operation` | 原子操作名称 |
| `atom_scene_operate_id` | 本侧唯一操作实例标识；不参与跨版本配对 |

目标与基线操作配对键固定为：

```text
app_name + test_scene_name + test_scene_trial_id + operation_ordinal
```

`operations` 额外必需字段：

```text
thread_id
atom_scene_operate_begin_time   # 微秒
atom_scene_duration             # 秒
current_page
operation_type
next_page
```

`frames` 额外必需字段：

```text
trace_path_id
function_name
thread_id                       # 应用主线程号
kernel_time                     # 微秒
function_cost                   # 毫秒
running_time                    # 毫秒
runnable_time                   # 毫秒
sleep_time                      # 毫秒
interrupt_sleep_time            # 毫秒，D 状态
io_cost                         # 毫秒，IO 状态
rt_running_time                 # 毫秒
rt_runnable_time                # 毫秒
rt_sleep_time                   # 毫秒
rt_interrupt_sleep_time         # 毫秒
is_display                      # 推荐提供；bool，false 表示未送显
```

不要求 `rt_io_cost`。`frames` 可以保持数据库原始返回顺序；PerfSage 会在内存中按操作标识和 `kernel_time` 稳定排序。

`jank_frames` 额外必需字段：

```text
trace_path_id
function_name
perfsage_context                # 推荐保留已验收的最终丢帧事实载荷
```

`events` 额外必需字段：

```text
timestamp                       # 微秒
end_timestamp                   # 微秒
thread_name
status                          # input/start/resume/pause/stop
```

点击、滑动均传 `input`。不要继续新增 `type`；旧值仅为兼容读取。

`trace_metadata` 必需字段：

```text
test_version
test_date
trace_path_id
trace_begin_time                # 微秒
trace_duration                  # 秒
```

## 契约实际校验内容

`OperationPatternMiner.analyze()` 在任何扫描和结论生成前执行以下硬校验：

- 容器、schema 和 pipeline 类型正确；两侧五张表是 DataFrame 或 `list[dict]`。
- 每张非空表的必需列存在，且每行必需值不为 `None`。
- 两侧 `operations`、`frames`、`trace_metadata` 不允许为空；数值必须有限且非负，事件结束时间不得早于开始时间。
- 每侧操作配对键唯一；目标和基线配对键集合相同，配对后的操作名称相同。
- 每条帧、丢帧和事件都能关联本侧操作。
- 每条丢帧都能通过 `trace_path_id + function_name` 在本侧全量帧精确命中。
- `operations.thread_id` 与所属 `frames.thread_id` 一致，二者都是应用主线程号。
- 每条全量帧引用的 `trace_path_id` 都有本侧 `trace_metadata`。
- 输入顺序不参与业务语义；PerfSage 在校验真实关联关系后自行稳定排序。

失败时抛出 `OperationContractError` 并打印可操作诊断。例如：

```json
{
  "stage": "operation_contract_validation",
  "status": "failed",
  "reason_code": "JANK_FRAME_NOT_IN_FULL_FRAMES",
  "table": "target.jank_frames",
  "fields": ["trace_path_id", "function_name"],
  "invalid_count": 3,
  "row_indexes": [17, 28, 45],
  "remediation": "确保每条丢帧可用 trace_path_id + function_name 在同侧全量帧表精确命中"
}
```

错误行号只用于回查本次 DataFrame，不是业务标识。看到失败后必须修复真实来源或映射，不得删除错误行来过门禁。

## O0：实现真实数据提供函数

在正式工程中提供一个职责单一的函数，例如：

```python
def build_operation_context(target_source, baseline_source) -> dict:
    """只查询、字段映射、单位转换和装配真实数据，不生成派生结果。"""
```

逐表记录其真实查询函数、源字段到契约字段的映射及单位转换。任何来源不确定的字段先向用户确认。

验收：打印两侧五张表行数和列集合检查结果；不得打印字段值。确认代码中没有排序、聚合、跨版本配对、差值计算、规律判断，也没有引用 `examples/`、测试 fixture 或演示 JSON。

## O1：通过固定契约测试

在 PerfSage 仓库执行：

```powershell
$env:PYTHONPATH='src'
python -m pytest tests/test_operation_pattern_mining.py tests/test_live_operation_acceptance.py -q
```

必须全部通过。测试覆盖正式丢帧口径、连续超时、分布、跨 trial、排序失败、缺字段、丢帧关联失败和线程号冲突。失败时修复适配代码，禁止修改测试。

## O2：用真实内存数据通过门禁

在正式工程提供一个无参薄桥接函数。它必须执行本次真实生产查询与 O0 的装配代码，直接返回内存中的五张 DataFrame；不得读取 JSON、样例、fixture、缓存快照或测试数据：

```python
def fetch_operation_context() -> dict:
    return build_operation_context(current_real_target, current_real_baseline)
```

然后执行：

```text
python ../PerfSage/scripts/run_live_operation_gate.py --engineering-root . --module <真实桥接模块>
```

门禁会先执行完整契约校验和操作分析，再独立核对两侧丢帧键是否唯一，以及输入丢帧数与所有操作输出丢帧数是否一致。桥接函数必须位于内部工程目录、无参数、同步执行且只调用一次。

真实验收必须记录但不得外发原始值：两侧各表行数、错误码、操作对数、目标/基线丢帧数、洞察数。并独立执行以下对账：

```text
同侧 distinct(jank_frames.trace_path_id, jank_frames.function_name)
== jank_frames 行数
== 输出所有 operation 的同侧 jank_count 之和
```

不相等即停止，不能进入 O3。

## O3：接入正式报告并人工验收

在真实生产调用点传入 `operation_context=build_operation_context(...)`，不得调用演示服务。运行一次完整报告并验收：

1. 控制台出现 `operation_contract_validation completed` 及两侧五张表行数。
2. HTML 保留总览、根因、应用、用例、操作、帧六页，操作页不再显示“缺少操作级数据”。
3. 操作/用例中的目标与基线统计能与真实输入抽样对账；trial 切换不串数据。
4. 丢帧数严格按成员表计算；超 16.6667 ms 帧仅作为独立洞察。
5. 报告可直接 `file://` 打开；不得编辑生成后的 HTML 掩盖上游问题。

提交：修改文件清单、真实提供函数位置、字段来源映射、测试命令及退出码、脱敏计数对账、生成路径、未覆盖项。只回复“已完成”不算验收通过。
