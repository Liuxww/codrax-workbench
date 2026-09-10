# 内部报告接入：从真实数据到 HTML

本文件补充 R1 的正式报告调用方式。契约门禁成功不代表报告已接通。

## 顺序与职责

内部拉取真实数据、匹配基线、完成根因后校验 → 边界适配 → R1 内存契约验收 → 创建工作流 → 创建报告服务 → 调用一次 generate() → 返回 HTML 路径。

导入 PerfSage 的 FrameReportService，不是内部同名类，不是 examples 下的演示服务。

```python
from perfsage.report_service import FrameReportService

service = FrameReportService.from_config()
html_path = service.generate(
    frame_df,
    operation_context_provider=operation_context_provider,
    trace_evidence=trace_evidence,
)
```

这是调用骨架，不会自动获取内部数据。变量必须对应真实生产对象：

| 变量 | 提供方与要求 |
|---|---|
| frame_df | 已验收的 DataFrame，每行 perfsage_context 遵守当前契约 |
| operation_context_provider | 先提供全量操作目录、再按应用/用例返回真实批次的Provider |
| trace_evidence | 按真实 frame_key 关联的已提取证据，不是原始 Trace 路径 |

模型 endpoint/API key、源码根路径、SQLite 索引、缓存、并发、知识平台、Trace补查预算、报告输出路径、标题和丢帧阈值统一维护在 PerfSage 的 `config/perfsage.local.json`。调用方不得读取后再转传，不得用环境变量、内部常量或第二份配置覆盖。配置文件不存在、字段非法或源码目录不可访问时，`from_config()` 必须直接失败；不得回退环境变量继续运行。需要按需 Trace Provider 时，只把已经实现并确认签名的运行时 Provider 传给 `from_config(trace_context_provider=...)`；它是能力接口，不是部署配置。

逐项列出实际提供函数、源数据位置和转换方法。不清楚如何获取字段必须询问用户，禁止空列表、空字典、固定值或复制目标数据代替。确实不启用的可选能力，经用户确认后省略参数并记录不覆盖的能力，不能用省略掩盖适配失败。

`operation_context_provider` 的唯一接口、字段、真实数据门禁和逐阶段提示词见 [操作数据分批接入提示词与验收](internal-operation-pattern-mining-adaptation.md)。它与 `frame_df` 并列传入，不得放进逐帧 `perfsage_context`。Provider先返回千级原子操作目录，PerfSage再按应用/用例拉取包含全部trial的数据；不得一次性装配百万帧。未传表示明确关闭操作分析，已经开始适配时不得用省略参数绕过契约失败。

所有批次由 PerfSage 内部用于测试质量门禁、应用/用例/操作/版本级差异视角和跨层级数据科学洞察。调用方不得构造 `operation_context` 或 `cross_scope_context`，不得在内部提前计算统计结论。

## 不要重复执行

generate() 自动执行 workflow.run() → build_report_data() → ReportRenderer().render()，写出 HTML，返回 pathlib.Path。不要在之前再运行 workflow.run() 或在之后另行加载模板。工作流内部多次模型批处理/重试是正常机制，不等于重复运行工作流。

只有原有工程必须保留独立编排、已经得到 portfolio 时，才采用 build_report_data(frame_df, portfolio=portfolio, ...) 再 ReportRenderer().render() 并保存返回字符串。两种模式二选一；从零接入默认使用 generate()。

## 模板部署

PerfSage 与内部工程可以平级放置。templates/ 和 static/ 保留在 PerfSage 根目录并随同版本同步。渲染器默认从 PerfSage 位置加载，与启动工作目录无关。不复制到内部工程，不指定旧模板路径。采用完整源码目录部署，不要只复制 src/。

## 入口能力边界与模型范围

`max_model_refined_frames` 默认 None，表示所有具备必要证据的帧按 `Settings.model_batch_size` 分批精炼。显式正整数才限制范围，0/负数不合法；是否启用由 `enable_model_refinement` 决定。不要恢复旧的12帧上限或“一版本只调用一次模型”限制。送模不等于通过校验，重试、部分失败及缺必要事实的情况必须从诊断中核对。

正式 generate() 不接收 `app_summary_df` 或 `perfsage_enabled`。不要照搬演示适配器的旧签名。内部应用汇总必须按已约定的真实输入语义适配，不盲传额外位置参数。仅有逐帧数据时，基线计数只覆盖实际匹配样本；版本全量对比需要对应操作/整机数据，不以匹配样本冒充全量基线。

操作/用例建议仅关联真实 frame_key 支撑的帧级建议，相同具体对象、根因、模式与步骤才合并；不同文件或改法不按 category 强行合并。抽样轨道不能声称覆盖未展示帧。没有关联建议时保留证据不足状态，不补通用方案。

## 合成回归与真实展示验收

以下在 PerfSage 目录运行，合成测试仅验证外部逻辑，不能替代 R1 真实来源验收：

```text
python -m pytest tests/test_full_refinement.py tests/test_report_service.py tests/test_frame_evidence_display.py tests/test_operation_timeline_origin.py -q
node tests/operation_evidence.test.cjs
python examples/run_service_generate_e2e_demo.py
```

演示脚本自行使用演示服务；不得将其中的 Mock、外网配置或合成输入搬进生产作为验收。

真实 HTML 需保留总览、根因、应用、用例、操作、帧六页。切换应用与同名用例不得混合；切换执行次数须刷新对应范围。目标/基线轨道各以自身操作开始为原点，首帧前等待保留，不能宣称所有帧逐帧对齐。累计线程/IO数据不得伪造成时序，缺失事件、送显状态或基线不补造。预计收益和显示的丢帧统计分开核对。

建议必须在实际页面可见，不能仅存在于内嵌 JSON；无建议显示真实原因，源码修改点须绑定真实命中。用例数量和命中内容以当前合成输入与真实数据分别核对，不要求“固定12类、固定若干帧”来凑验收。测试不得被修改以适应错误数据。

## 真实验收清单

1. 从真实生产调用位置运行正式服务，不使用 examples、mock 或演示数据。
2. 同次输入通过 R1 契约验收及适配前后来源对账。
3. 一次报告只进入一次工作流；从真实诊断记录核对模型关闭、成功、部分失败、保底状态。HTML 成功不等于模型成功。
4. 返回路径存在且 HTML 非空；内网打开抽查真实帧、匹配基线、证据及建议对应关系；已接入的操作/整机数据应有对应展示。
5. 确认实际模板资源来自同一份 PerfSage。不得编辑生成 HTML 来掩盖上游数据问题。
6. 未覆盖的真实分支记录待验收，不得构造生产数据、修改测试或填空来宣称通过。来源不能确认时询问用户。

提交脱敏的入口位置、变量来源映射、运行状态、数量对账、覆盖项与待确认项，不导出敏感数据。该清单补充 R1，不代替 R1 自动化测试，也不授权新增尚未约定的能力。
