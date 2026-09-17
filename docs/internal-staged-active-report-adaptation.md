# 主动分析接入三级报告与分阶段发布

> 版本边界：本文描述已实现的“分层结果附加＋分批发布”接口，不代表后续统一任务图设计已完成。
> 新的目标以 [统一分析任务图设计](unified-analysis-task-graph-design-v0.1.md) 为准：
> 融合分析逻辑、两阶段报告、有限候选决策、节点续跑。不得将下面的128次统一取证预算当作新设计的全量核查上限。
> 新设计尚待实现和验收；现有生产接口保持可用，不据此自行增加字段或重构 Provider。

本任务沿用已确认的两个 Provider 和逐帧数据契约，不增加数据字段，不重做 R1。
前提：operation_context_provider 已通过真实数据验收，Trace Provider 已按原契约返回调用树、唤醒树。
缺少真实来源时先问用户，不得用空数组、模拟 Trace、固定返回值填充生产接口。

## S1：只调整 PerfSage 配置

在 PerfSage 的 `config/perfsage.local.json` 中合并（不要覆盖其他配置）：

```json
{
  "progressive_analysis": {
    "enabled": true,
    "engine": "active",
    "analysis_mode": "difference",
    "max_trace_queries": 128
  },
  "report": {
    "context_validation_mode": "continue",
    "recovery_batch_size": 32
  }
}
```

`difference` 对比目标和基线；单组寻找优化点可选 `optimization`。
128 是每个用例一次分析的取证请求预算，不是丢帧数量上限。超预算的范围保留为未验证，不能作为未发生或已确认范围。
现有显式关闭的配置不会被代码强制打开；必须检查启用状态。主动分析本身不调用 LLM，帧级优化建议仍按原配置调用模型。

验收：使用真实运行配置，确认 `service.progressive_analyzer` 为 `ActiveDiagnosisOrchestrator`。不得仅修改 example 文件就宣称已启用。

## S2：报告调用前移，不再等待全部逐帧分析完成

下面模块名 `your_adapter` 是占位符，请替换为已经真实存在、经用户确认的适配模块。两个工厂函数及返回对象接口保持原约定。

```python
from perfsage.report_service import FrameReportService
from your_adapter import create_operation_context_provider, create_trace_context_provider

service = FrameReportService.from_config(
    trace_context_provider=create_trace_context_provider()
)

# 在逐帧深入分析完成之前调用。允许 frame_df 为空，但不是用空数据冒充真实分析结果。
service.generate(
    [],
    operation_context_provider=create_operation_context_provider(),
)
```

实际发布顺序：

1. `base_frames`：先原子保存 HTML，此时没有完成的逐帧数据也可以保存。
2. Provider 加载操作目录，按应用＋用例加载轻量数据，每个用例统计后发布 `case_statistics`。
3. 同一用例的主动取证和范围核查后发布 `case_investigation`。
4. 全部用例完成后发布 `operation_complete`。
5. 已收到的帧级建议按批发布 `frame_advice`。

`generate` 是同步方法，但执行期间会多次落盘，不是等方法返回才有 HTML。离线浏览器需手动刷新查看最新落盘结果。
若仍在全部逐帧分析结束后才调用 `generate`，外部代码无法消除前面的等待，验收不通过。
如果要与既有逐帧任务并行运行，由工程独立调度报告任务；本版对同一报告 SQLite/HTML 采用单写入者，禁止多个线程或进程同时调用写报告方法。

验收：选一个真实用例，保留控制台日志；在逐帧任务尚未全部结束时，打开已保存 HTML，应用、用例、操作页有实际统计。日志中 `case_statistics` 必须早于对应的主动取证完成事件。

## S3：补交完成帧，不重新生成整个输入集合

```python
# completed_frame_df 为上游实际完成的一批结果，结构沿用现有 perfsage_context。
service.append_frames(completed_frame_df)

# 程序重启后，不重读已收取的上游数据：
service = FrameReportService.from_config(
    trace_context_provider=create_trace_context_provider()
)
service.resume()
```

首次 `generate` 返回后串行补交每批数据。相同帧身份且内容未变化时复用已完成结果；内容变化时仅重新处理相关帧。
每个报告使用独立的输出路径/状态库，不同版本比较任务不能混用。
不要用反复 `generate(本批数据)` 替代 `append_frames`，前者会重设本次报告的输入集合。
数据校验失败记到控制台并保留基础帧展示，其他帧继续；不会在 HTML 插入“部分建议尚未完成”等运行状态横幅。

验收：用真实批次 A、B 顺序提交，第二次仍能看到 A。重复提交 A 不新增 LLM 调用；输出中仍保留原应用/用例/操作主动分析。
续跑复用需要运行配置、代码、知识版本未改变。改变分析引擎版本后重新分析不属于去重失败。

## S4：范围与失败验收

运行仓库测试：

```bash
python -m pytest tests/test_staged_active_report.py tests/test_report_recovery.py tests/test_operation_batching.py tests/test_active_diagnosis.py tests/test_report_service.py -q
```

测试环境需先按项目说明安装可导入的 PerfSage。仓库中的模拟测试只验证实现机制，不能替代下面的内网真实验收。

- 应用页：同一应用共同特征，列出涉及用例；不同应用不能串数据。
- 用例页：该用例的特征、证据、影响范围与处理方向。
- 操作页：只计算当前操作实际归属帧，不能直接复制整个用例的影响数。
- 有命中特征但没有因果证据时不得宣称已证明丢帧根因。没有取证的帧必须记为未验证。
- 数据缺失/接口故障时，保留此前 HTML 与 SQLite；控制台明确失败。帧级 `resume()` 不会自动恢复尚未完成的操作 Provider 批次，这部分由工程重新调度，不能宣称全部用例已完成。
- 原始丢帧表数量不能因为帧级建议未完成而变少。

每阶段提交：真实命令、实际调用接口及其源码位置、日志路径、报告路径、数量核对结果。禁止修改测试断言、生成假业务数据或改 Provider 为固定返回以达到 PASS。

## 独立入口保留

`scripts/run_test_case_diagnosis.py` 仍用于单用例独立分析，`--help` 查看已有参数；不需要先生成六页报告。
外部效果演示：`python examples/run_staged_active_report_demo.py`。该脚本使用明确的模拟原始数据和 Trace 树，通过真实分析逻辑生成各阶段报告，不代表内部真实效果验收。
