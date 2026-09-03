# PerfSage 优化案例库

## 目标

案例库用于给方案生成提供可追溯的工程经验，不替代当前 Trace、帧数据、代码和真机实验。公开案例只描述官方建议的机制、适用条件、反例和验证方法；内部案例只有经过人工审核后才会参与检索。

## 已内置的公开案例

`src/perfsage/knowledge/public_cases.json` 当前收录 17 条 Android Developers、AOSP、Perfetto和Chromium官方工程模式，覆盖：

- 主线程长任务、同步 Binder、Runnable 调度等待；
- Measure/Layout、动画属性、RecyclerView 绑定、位图处理；
- 启动关键路径、主线程 I/O、初始化器整合和延迟初始化；
- Baseline Profile、Startup Profile/DEX 布局；
- FrameTimeline 对应用与 SurfaceFlinger 责任的区分。
- 启动动画CPU竞争、跨线程直达投递和Surface预旋转。

公开资料没有提供特定产品上的确定收益，因此 `historical_benefit.status` 固定为 `not_claimed`。PerfSage 仍根据当前批次的归因耗时计算预计优化时长。

## 内部长文提炼

支持递归读取 `.txt`、`.md`、`.html`、`.docx` 和 `.pdf`。PDF 需要安装可选依赖：

```powershell
python -m pip install -e ".[cases]"
```

提炼必须使用内网模型配置。脚本会拒绝 `external=true` 和常见公网模型端点，原始文档不应离开内网：

```powershell
cd F:\Pythonproject\PerfSage
$env:PYTHONPATH='src'
python scripts\extract_solution_cases.py `
  --input D:\internal-performance-cases `
  --config config\perfsage.internal.json `
  --pending-output outputs\internal_cases.pending.json `
  --output outputs\combined_case_library.json
```

一次可重复传入多个 `--input`。脚本按标题和字符预算切分长文，每个案例保留源文件、章节、行号和短摘录。

## 审核和启用

模型提炼结果全部标记为 `review_status: pending`，默认检索会忽略这些案例。人工审核至少确认：

1. 根因、修改机制和适用条件确实来自原文；
2. 改动对象、风险和验证方法足够明确；
3. 历史收益同时具有指标、数值、单位和测试条件，否则保持 `incomplete` 或 `not_reported`；
4. 删除无效条目，将可复用条目标记为 `verified`，不适用条目标记为 `rejected`。

把审核后的文件保存为独立库，例如 `knowledge/internal_cases.reviewed.json`。后续增量提炼时通过 `--base` 合并：

```powershell
python scripts\extract_solution_cases.py `
  --input D:\new-cases `
  --config config\perfsage.internal.json `
  --base knowledge\internal_cases.reviewed.json `
  --pending-output outputs\new_cases.pending.json `
  --output outputs\combined_case_library.json
```

生产中显式加载组合库：

```python
from perfsage.case_library import CaseLibrary
from perfsage.solution_mining import SolutionMiningWorkflow

case_library = CaseLibrary.from_file("outputs/combined_case_library.json")
portfolio = SolutionMiningWorkflow(model, case_library=case_library).run(
    frame_df,
    jank_threshold_ms=16.67,
    report_context={"target_version": "", "baseline_version": ""},
)
```

每个候选根因最多检索 2 条、每批最多注入 6 条案例。模型输出的 `case_refs` 必须引用真实 `case_id`，否则确定性校验会拒绝；历史收益不会覆盖当前数据计算结果。

结构契约见 `contracts/solution-case.schema.json`。
