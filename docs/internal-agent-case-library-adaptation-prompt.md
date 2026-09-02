# PerfSage 初版优化案例库内部适配提示词

你是内部工程的代码实施 Agent。请把与内部工程平级放置的 PerfSage 初版优化案例库接入现有性能分析流程。必须先阅读真实代码并定位调用链，再做最小、可回退、可测试的修改；不要根据本文猜测内部类名、文件名或目录。

## 1. 项目关系与职责边界

目录关系预期如下，实际路径由当前环境确定：

```text
[PARENT_DIR]/
├── [INTERNAL_ENGINEERING_ROOT]/
└── PerfSage/
```

职责边界：

- 内部工程负责读取内部 DataFrame、调度 Codrax、执行根因后校验、调用内网 Qwen、生成 ReportData 和最终离线 HTML。
- PerfSage 负责公开/内部案例库、相关案例检索、优化建议生成、确定性校验和前端模板定义。
- PerfSage 是唯一模板和案例库源。不要把模板、公开案例或 Python 模块复制到内部工程形成第二份长期维护副本。
- 内部工程通过路径配置或 Python 包引用使用 PerfSage；发布产物可以复制静态资源，但源文件只维护在 PerfSage。

## 2. 开始前必须定位的真实代码

先只读检索并输出以下定位结果，得到结果后再修改：

1. 内部工程中 `FrameReportService` 的定义和 `generate` 调用位置。
2. 全量帧 DataFrame 完成 Codrax 后校验后的最终生成位置。
3. 当前 `SolutionMiningWorkflow` 或优化建议生成的调用位置。
4. 内网 Qwen 配置和 `ModelClient` 适配位置。
5. `ReportData` 生成、HTML 模板加载和最终 HTML 输出位置。
6. 内部工程已有的配置加载机制，以及适合增加案例库路径的位置。
7. 是否已经修改 `sys.path`、使用 editable install，或者通过其他方式引用平级 PerfSage。

搜索时优先使用 `rg`。无权限目录或不存在的源码只记录为限制，不要扩大扫描范围、尝试绕过权限或编造结果。

## 3. 必须阅读的 PerfSage 文件

实施前完整阅读：

```text
[PERFSAGE_ROOT]/docs/case-library.md
[PERFSAGE_ROOT]/src/perfsage/case_library.py
[PERFSAGE_ROOT]/src/perfsage/case_extraction.py
[PERFSAGE_ROOT]/src/perfsage/solution_mining.py
[PERFSAGE_ROOT]/scripts/extract_solution_cases.py
[PERFSAGE_ROOT]/contracts/solution-case.schema.json
[PERFSAGE_ROOT]/src/perfsage/knowledge/public_cases.json
```

不要修改 `public_cases.json` 中的官方来源、`historical_benefit` 或审核状态来迎合某次分析结果。

## 4. 第一阶段适配目标

实现以下闭环：

```text
公开案例库
    +
人工审核通过的内部案例库
    ↓
CaseLibrary.merge / CaseLibrary.from_file
    ↓
SolutionMiningWorkflow(case_library=...)
    ↓
按候选根因检索少量相近案例
    ↓
内网Qwen生成优化建议并返回case_refs
    ↓
PerfSage确定性校验
    ↓
现有ReportData和离线HTML
```

本阶段不需要开发案例管理前端、在线对话、向量数据库、Embedding 服务或自动发布流程。

## 5. 配置要求

在内部工程现有配置体系中增加一个可选案例库路径。字段名可服从现有风格，建议语义如下：

```json
{
  "perfsage": {
    "root": "[PERFSAGE_ROOT]",
    "case_library_path": "[INTERNAL_REVIEWED_OR_COMBINED_LIBRARY_PATH]"
  }
}
```

规则：

1. `case_library_path`未配置、为空或文件不存在时，使用`CaseLibrary.bundled_public()`，不得阻断报告。
2. 配置文件存在但JSON损坏、schema版本错误或案例字段非法时，记录明确警告并降级到公开库。
3. 配置的组合库可以包含`pending`，但默认检索必须过滤`pending`和`rejected`，只使用`curated`与`verified`。
4. 不要把案例库全文写入普通运行日志。
5. 路径配置不得硬编码某个开发者盘符；允许当前验证阶段在本机配置文件填写绝对路径。

## 6. 方案生成调用改造

在当前已经完成根因后校验、准备调用 PerfSage 的位置加载案例库。参考写法如下，但必须适配真实变量和错误处理：

```python
from perfsage.case_library import CaseLibrary, CaseLibraryError
from perfsage.solution_mining import SolutionMiningWorkflow


def load_case_library(config, logger):
    configured_path = config.get("perfsage", {}).get("case_library_path", "")
    if not configured_path:
        return CaseLibrary.bundled_public()
    try:
        return CaseLibrary.from_file(configured_path)
    except (CaseLibraryError, OSError, ValueError) as exc:
        logger.warning("PerfSage案例库加载失败，降级使用公开案例库: %s", exc)
        return CaseLibrary.bundled_public()


case_library = load_case_library(config, logger)
workflow = SolutionMiningWorkflow(
    model=internal_qwen_model,
    settings=perfsage_settings,
    case_library=case_library,
)
portfolio = workflow.run(
    frame_df_after_validation,
    jank_threshold_ms=configured_jank_threshold_ms,
    report_context=report_context,
    code_roots=accessible_android_source_roots,
)
```

约束：

- 输入必须是 Codrax/规则根因后校验完成后的 DataFrame。
- `rule_confirmed`和`codrax_validated`可以驱动正式建议；`oss_fallback`只用于前端补位。
- 案例库只增强建议，不改变根因、归因耗时、影响帧数和层级计算。
- 方案仍然按`affected_frames`降序，不增加人工评分。
- `case_refs`只能引用本次输入给模型的真实`case_id`；PerfSage已有校验不得绕过。
- 公开案例和历史案例的收益不能替代当前批次预计优化时长。
- 没有案例命中时继续使用当前证据和方案模式卡生成建议。

## 7. 内部历史长文提炼流程

内部历史方案只能在内网通过内网 Qwen 提炼。先准备独立内网配置文件，例如：

```json
{
  "model": {
    "endpoint": "[INTERNAL_QWEN_ENDPOINT]",
    "name": "[INTERNAL_QWEN_MODEL_NAME]",
    "api_key": "[INTERNAL_KEY_IF_REQUIRED]",
    "timeout_seconds": 180,
    "max_tokens": 8000,
    "external": false
  },
  "workflow": {
    "max_model_retries": 1,
    "category_aliases": {
      "[INTERNAL_CATEGORY]": "[PERFSAGE_CANONICAL_CATEGORY]"
    }
  }
}
```

禁止在源码、日志、示例文件或最终回复中输出真实密钥。

`category_aliases`用于把内部已有分类映射到PerfSage机制分类。只能根据内部分类定义显式配置，不能按中文名称猜测。当前规范分类包括`io_blocking`、`lock_contention`、`synchronous_binder`、`priority_inversion`、`gc_long_pause`、`cpu_scheduling_delay`、`phase_high_load`、`jit_compilation`、`shader_compilation`、`sleep_blocking`和`compute_supply_shortage`。未映射分类会使用恢复比例0.10至0.30的保守通用模式，并在结果`metadata.category_resolution`和`warnings`中标记，不再导致整批失败。

执行示例：

```powershell
cd [PERFSAGE_ROOT]
$env:PYTHONPATH='src'
python scripts\extract_solution_cases.py `
  --input [INTERNAL_CASE_DOCUMENT_OR_DIRECTORY] `
  --config [INTERNAL_QWEN_CONFIG] `
  --pending-output [PENDING_CASE_LIBRARY_PATH] `
  --output [COMBINED_CASE_LIBRARY_PATH]
```

支持`.txt`、`.md`、`.markdown`、`.html`、`.htm`、`.docx`和`.pdf`。PDF环境缺少依赖时，在内网安装`pypdf`或`python -m pip install -e ".[cases]"`；不能联网安装时先处理其他格式，并报告PDF未处理清单。

如果已有人工审核库，增量提炼时添加：

```powershell
--base [REVIEWED_INTERNAL_CASE_LIBRARY_PATH]
```

## 8. 人工审核门禁

自动提炼产生的案例全部是`pending`，不能直接启用。为人工提供独立的 pending JSON，审核至少检查：

1. 标题、根因类别和修改机制是否由原文明确支持。
2. `source_refs`中的文件、章节、行号和短摘录是否能定位原文。
3. 推荐动作是否是已经实施的做法，而不是背景、猜测或待办。
4. 适用条件、必要证据、风险、反例和验证方法是否准确。
5. 历史收益是否同时包含指标、数值、单位与测试条件；信息不全时必须标记`incomplete`或`not_reported`。
6. 可复用案例改为`verified`；错误或不可复用案例改为`rejected`。

不要让内部 Qwen 自己把`pending`升级为`verified`。审核状态只能由人工或明确的内部审核工具修改。

## 9. 数据安全要求

1. 禁止把内部方案文档、案例摘录、源码、Trace、DataFrame、应用名、URL或 Codrax 原始回答发送到公网模型。
2. `extract_solution_cases.py`必须使用`external=false`的内网配置；不要删除脚本中的公网端点拒绝逻辑。
3. 不要为了测试公网模型而脱敏内部历史案例；首版直接使用合成文档验证。
4. `source_path`可能包含内部目录信息，组合库和 pending 库均按内部数据管理，禁止进入公开仓库或外发报告。
5. 日志只记录案例数、耗时、状态和错误类型，不记录文档正文或完整案例内容。

## 10. 失败降级

- 案例库加载失败：降级到内置公开库并记录警告。
- 内部案例无命中：继续使用公开案例和模式卡。
- 所有案例无命中：继续原方案生成链路。
- Qwen提炼失败：保留已有审核库，不覆盖它；pending输出写入临时文件后再原子替换。
- 方案返回未知`case_refs`：让PerfSage确定性校验拒绝并按现有重试策略处理。
- PerfSage方案生成失败：继续生成原有HTML，显示建议不可用，不影响Codrax分析结论。

## 11. 必须增加的内部测试

至少覆盖：

1. 未配置案例库时成功加载13条内置公开案例。
2. 配置合法组合库时能够加载`verified`内部案例。
3. `pending`和`rejected`案例默认无法被检索到。
4. `curated`和`verified`案例能够按根因类别、机制和关键词命中。
5. 非法路径、损坏JSON、错误schema版本均降级到公开库且报告不中断。
6. Qwen输出未知`case_id`时方案校验失败。
7. 没有案例命中时原有方案生成仍成功。
8. 案例命中不会改变影响帧数、预计优化时长和方案层级。
9. 仅有`oss_fallback`时即使案例命中也不能生成正式建议。
10. 提炼脚本输出全部为`pending`，并保留有效source引用。
11. 外部模型配置或常见公网端点被提炼脚本拒绝。
12. 100至1500帧批次中，传入Qwen的历史案例最多6条，不发送整个案例库。
13. 案例库故障时最终离线HTML仍能生成且原分析结论完整。

执行 PerfSage 回归：

```powershell
cd [PERFSAGE_ROOT]
$env:PYTHONPATH='src'
python -m unittest discover -s tests -p "test_*.py"
```

同时运行内部工程原有单元测试、报告回归测试和一个完全合成的端到端批次。

## 12. 完成标准与回复格式

必须完成实际代码修改和测试，不能只给设计建议。最终回复包含：

1. 定位到的真实调用链和真实文件路径。
2. 案例库配置字段、默认值及示例配置路径。
3. 实际加载和降级逻辑。
4. `CaseLibrary`传入`SolutionMiningWorkflow`的真实代码位置。
5. 内部长文提炼、pending输出、人工审核和verified库合并流程。
6. `case_refs`如何进入模型输出和确定性校验。
7. 安全限制以及确认未调用公网模型的证据。
8. 修改文件清单。
9. 执行的测试命令、通过数量和失败项。
10. 一份完全合成的案例命中示例，以及一个案例库损坏后的降级示例。
11. 未完成项、风险和需要人工审核的事项。

禁止事项：禁止复制维护第二份PerfSage案例库；禁止自动批准内部案例；禁止使用历史收益替代当前收益；禁止让案例修改根因事实；禁止因案例库失败阻断现有报告；禁止编造内部代码位置、类名或接口。

现在开始：先输出第2节的代码定位结果和拟修改文件，再实施适配、运行测试并按第12节汇报。
