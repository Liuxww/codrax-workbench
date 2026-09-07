# PerfSage

PerfSage 是面向大型 Android 系统代码仓的性能解决方案专家。生产流程由Codax Engineering统一编排：OSS负责单帧确定性前置分析，Codrax负责OSS未知问题，Codax Engineering负责Codrax后校验、版本语义帧匹配、版本差异结论和最终数据装配；PerfSage只承接其最终问题结论，构建局部代码上下文并生成可审查的优化建议。

内网Agent接入时只需要读取仓库根目录的[INTERNAL_AGENT_START_HERE.md](INTERNAL_AGENT_START_HERE.md)，该文件会约束其逐任务实现、逐阶段测试和失败停止。

项目同时包含一套丢帧分析报告前端，用于把上游统计结果生成自包含、可离线打开的 HTML 报告。

## 项目结构

```text
src/perfsage/                     Agent、模型适配、校验、排序及报告渲染
contracts/                        IssueCard 和 OptimizationProposal 契约
templates/                        Jinja2 报告模板
templates/pages/                  总览页和帧分析页
static/                           报告 CSS 与 JavaScript
sample_report_data.json           前端 ReportData 示例
unified_preview.html              可直接打开的完整前端预览
docs/architecture-v0.1.md         Agent 架构
docs/frontend-report-contract.md  前端数据契约和演进约束
docs/debug-logging.md             关键节点日志、模型降级与报告渲染排障
docs/internal-agent-integration-prompt.md  可直接交给内部Agent的适配提示词
docs/internal-tasks/             内部弱Agent按顺序执行的单任务提示词
docs/internal-stage-acceptance.md 内部实现0至7阶段强制黑盒测试门禁
INTERNAL_AGENT_START_HERE.md      内部Agent唯一启动提示词
docs/delivery-v1.md              首版交付、验收与安全边界
src/perfsage/codrax_contract.py   Codrax 结构化根因兼容适配器
src/perfsage/frame_data.py        全量帧DataFrame标准化与分层聚合
tests/                            自动化测试
```

## Agent v0.1

- 支持启动/主线程阻塞、Binder、锁与线程池、重复计算、缓存和 I/O 场景。
- 输出性能因果链、最多三个候选方案、风险、待确认项和验证计划。
- 所有重要结论要求关联证据；证据不足时返回 `NEED_MORE_EVIDENCE`。
- 提供 OpenAI-compatible Qwen 接口和离线 Mock 模型。
- 默认围绕最多 5 个代码锚点构建上下文，避免直接读取大型系统仓库。

### 离线验证

```powershell
python run.py analyze examples\issue_card.json --mock --pretty
$env:PYTHONPATH='src'
# 默认快速验收：跳过代码索引和穷举降级等慢集成测试
python scripts/run_tests.py

# 阶段完成或提交前运行完整回归
python scripts/run_tests.py --full
```

### Linux正式运行环境

正式代码仓应使用系统安装的`ripgrep`，以支持有界检索和增量符号索引。执行：

```bash
bash scripts/setup_linux.sh
```

脚本会准备虚拟环境、检查/安装`rg`、安装项目依赖并运行检索与回归自检。内网离线源、既有系统依赖和无虚拟环境的用法见[Linux生产环境准备](docs/linux-environment-setup.md)。

### 接入内网 Qwen

生产优先使用配置文件；内网端点必须写入白名单。将`config/perfsage.example.json`复制为未提交的`config/perfsage.local.json`后填写实际值：

```json
{
  "runtime": {"mode": "internal", "internal_model_hosts": ["qwen.internal"]},
  "model": {"endpoint": "http://qwen.internal/v1/chat/completions", "name": "实际部署模型名", "external": false}
}
```

然后执行：

```powershell
python run.py analyze-frames internal_frames.json --config config\perfsage.local.json --pretty
```

旧版环境变量模式仍兼容，但不建议作为生产配置来源。

```powershell
$env:PERFSAGE_MODEL_ENDPOINT='http://qwen.internal/v1/chat/completions'
$env:PERFSAGE_MODEL_NAME='实际部署模型名'
$env:PERFSAGE_MODEL_API_KEY='optional-key'
python run.py analyze examples\issue_card.json --pretty
```

生产接入主要替换两个边界：

1. 实现 `perfsage.tools.ToolProvider`，连接内部代码搜索、调用图、配置和历史案例服务。
2. 如果内部模型不是 OpenAI-compatible 协议，实现 `perfsage.model.ModelClient`。

### 使用DeepSeek做外部效果验证

只允许使用合成数据，或经过组织审批且由PerfSage脱敏器生成的数据。不要上传真实Trace、代码、URL、应用/场景名称、Codrax原始回答或原始证据。

首先编辑本地配置文件 `config/perfsage.local.json`，填写：

```json
{
  "model": {
    "endpoint": "https://api.deepseek.com/chat/completions",
    "name": "deepseek-v4-flash",
    "api_key": "填写DeepSeek API Key",
    "timeout_seconds": 180,
    "max_tokens": 8000,
    "thinking": "disabled",
    "external": true
  },
  "external_validation": {
    "redaction_salt": "填写仅本机使用的随机字符串"
  }
}
```

该文件已加入 `.gitignore`。不要删除忽略规则，也不要把真实密钥复制到示例配置、README或日志中。

```powershell
python run.py sanitize-frames examples\frame_batch.json outputs\external_validation_frames.json
python run.py analyze-frames outputs\external_validation_frames.json --pretty --output outputs\deepseek_solution_portfolio.json
```

默认读取 `config/perfsage.local.json`；使用其他配置时，在命令末尾添加 `--config <文件路径>`。

`workflow.model_batch_size`默认是`2`：模型一次只为两个候选帧返回含代码修改的JSON，再由程序跨批合并。这是质量优先的默认值，给每条建议保留足够的输出预算以说明实际改动、风险和源码依据。只有吞吐量确实是首要约束且离线评测证明输出仍稳定时，才考虑提高到`4`；出现`finish_reason=length`时保持或进一步降低批大小，不要单纯增加重试次数。

当端点为DeepSeek公网或 `PERFSAGE_EXTERNAL_MODEL=true` 时，PerfSage会在请求发出前强制检查 `external_validation=true` 和脱敏字段；未通过时直接拒绝调用。脱敏器会删除原始证据并散列业务标识，因此它适合验证方案架构、类别推理和JSON稳定性，不适合评价基于真实代码细节的精确修改能力。脱敏工具不能替代公司的数据出网审批。

### 接收 Codrax 结构化根因

内部编排调用 Codrax 时应显式指定 `--root-causes-out <精确路径>`，再把生成的 JSON 交给 `load_codrax_root_causes`。PerfSage 同时支持必达 envelope 和旧的裸 v2 sidecar，但生产流程只应依赖前者：

```python
from perfsage.codrax_contract import load_codrax_root_causes

artifact = load_codrax_root_causes("root-causes.json")
frame_fields = artifact.to_frame_fields()
```

`frame_fields` 会保留完整动态数组到 `codrax_root_causes_json`，并派生现有的 `codrax_cause_1..3`、`evidence_1..3` 兼容列。超过三条的根因不会丢失，只是不进入旧展示列。`status=unavailable` 表示本轮没有可消费的结构化选择，不能解释为 Codrax 结论是“没有根因”。

### 接收全量帧DataFrame

```python
from perfsage.frame_data import FrameDataAdapter

analysis_input = FrameDataAdapter(jank_threshold_ms=16.67).build(frame_df)
model_input = analysis_input.to_dict()
```

`jank_threshold_ms` 是首版可替换变量，内部接入时传入真实统一阈值。正式根因通过 `cause_source_1..3` 标识为 `rule_confirmed` 或 `codrax_validated`；`oss_fallback` 只用于展示，不进入正式方案聚合。归因耗时优先读取 `codrax_impact_ms_1..3`，旧数据可兼容解析证据末尾的“影响时长/影响时差 xxxms”。

### 生成版本级优化方案

```python
from perfsage.solution_mining import SolutionMiningWorkflow

portfolio = SolutionMiningWorkflow(model).run(
    frame_df,
    jank_threshold_ms=16.67,
    report_context={"target_version": "", "baseline_version": ""},
    code_roots=[r"F:\android\workspace"],
)
```

`code_roots` 可以传一个Android源码根目录，也可以传多个仓库根目录。PerfSage从根因证据、`perfsage_context.root_causes[].context.call_stack_functions`和主线程阻塞函数提取锚点，先定位入口，再有界扩展一层被调用符号，并标注源码中的同步IO、等待、锁、Binder和同步持久化信号。检索预算由配置中的`max_code_anchors`、`max_source_queries`、`max_call_graph_queries`和`context_char_budget`控制；测试、benchmark、sample、demo、fuzz、mock、`out`、`.git`、`.repo`和`prebuilts`等目录默认排除。模型只有引用真实 `source_id` 和真实目标符号后，代码级建议才能通过校验；模型失败时，常见类别仍可生成`deterministic_code_pattern`代码级初稿。

未传入`code_roots`且使用`android16`知识平台时，PerfSage自动以`resources/aosp-android16-core`作为缺省代码仓。专家分支会直接定位对应AOSP文件、真实符号与行号并生成`code_changes`；其`location_basis`为`AOSP_UPSTREAM_REFERENCE`。这表示“按照Android 16上游实现给出的具体参考改法”，不表示内部派生代码仍位于同一行。传入内部`code_roots`后始终优先使用内部源码，`location_basis`恢复为`RETRIEVED_SOURCE`。

大型代码仓建议先运行`python run.py index-code --code-root <源码目录> --index <索引文件>`构建增量SQLite符号索引，再在`analyze-frames`中增加`--code-index <索引文件>`。索引只保存符号位置，源码正文仍按命中点即时读取，详见[大型Android代码仓索引](docs/code-index.md)。

公开合成的“Trace点位→入口源码→一层调用→阻塞API→代码修改初稿”验收方法见[代码级优化建议初版验收](docs/code-level-evaluation.md)。

内部单帧输入的完整结构样例见[perfsage_context_internal.json](examples/perfsage_context_internal.json)。一个帧使用一个`perfsage_context`，最多三个根因放在同一个`root_causes[]`中。

正式生产输入使用严格的`perfsage_context 2.1`：每帧最多三个最终根因，但PerfSage只围绕Top1根因输出一条建议；Top2/3仅用于约束和冲突检查。`oss_fallback`使用独立字段，只生成不聚合、不计收益的帧级参考建议。1.0和2.0仅作为只读兼容输入。

源码接入仅允许使用内网模型配置：

```powershell
python run.py analyze-frames internal_frames.json --config config\perfsage.internal.json --code-root F:\android\workspace --pretty --output outputs\internal_solution_portfolio.json
```

外部DeepSeek配置与 `--code-root` 同时出现时，PerfSage会在请求发出前拒绝执行。

也可以用JSON记录离线验证：

```powershell
python run.py analyze-frames examples\frame_batch.json --mock --pretty
```

模型只接收最多12个确定性聚合后的候选问题和对应模式卡。方案引用的根因、恢复比例范围和输出结构均经过程序校验；可优化时长区间、完全解决帧数、展示层级和优先级由程序计算。

### 优化案例库

PerfSage 内置了 17 条来自 Android Developers、AOSP、Perfetto与Chromium官方资料的可追溯工程模式。方案生成时只检索与当前候选根因相关的少量案例，案例用于约束适用条件、改法、风险和离线验证，不会把公开资料的描述当成当前设备上的已验证收益。

内部历史方案可以通过 `scripts/extract_solution_cases.py` 从长篇 `.txt`、`.md`、`.html`、`.docx` 或 `.pdf` 中提炼并与公开库合并。提炼结果默认是 `pending`，人工改为 `verified` 前不会进入方案生成。完整命令、审核规则和接入代码见 `docs/case-library.md`；结构契约见 `contracts/solution-case.schema.json`。

需要交给内部 Agent 单独适配案例库时，使用 `docs/internal-agent-case-library-adaptation-prompt.md`；该提示词可以直接复制执行，不依赖此前对话。

统一`perfsage_category`的12类全集、线程/文件/阶段上下文和已确认的建议倾向见`docs/recommendation-taxonomy-v1.md`。
Android 16与HarmonyOS公开机制知识的范围、来源和代码建议边界见[official-knowledge-sources.md](docs/official-knowledge-sources.md)。
20例外部公开评测集及Sleep/Shader重点用例运行方式见[external-evaluation.md](docs/external-evaluation.md)。
需要内部Agent接入`root_cause_id`、统一类别和上下文字段时，直接使用`docs/internal-agent-recommendation-taxonomy-prompt.md`。

内部工程适配时，不要将完整提示词一次交给内部Agent。请从 [内部微任务目录](docs/internal-tasks/README.md) 的`I0-1`开始，逐个验收后再执行下一个；完整交付说明见[delivery-v1.md](docs/delivery-v1.md)。

## 丢帧报告前端

当前前端采用 Jinja2 + 原生 HTML/CSS/JavaScript，不依赖 React 或 Vue。它包含：

- 总览：版本丢帧对比、核心问题、根因/应用分布、问题透视表和问题清单；
- 帧分析：目标帧与基线同义帧对比、基线状态、调度状态、最多三条分析结果、筛选和 Trace 跳转；
- 根因、应用、测试用例和原子操作页签目前为占位状态。

前端只展示上游结构化数据，不重新计算业务结论，也不为单帧再次调用 LLM。统一数据入口为：

```python
report_data = {
    "overview": {...},
    "frame": {...},
}
```

完整字段、匹配语义、劣化标记和页面约束见 `docs/frontend-report-contract.md`。

### 查看现有预览

直接使用浏览器打开 `unified_preview.html`。该文件包含示例数据、CSS和JavaScript，不需要启动服务。

### 重新生成离线报告

当前环境已安装 Jinja2 时可直接运行；新环境可安装报告依赖：

```powershell
python -m pip install -e ".[report]"
python run.py render-report sample_report_data.json outputs\report.html
```

将方案结果挂到报告中进行联调：

```powershell
python run.py analyze-frames examples\frame_batch.json --mock --pretty --output outputs\solution_portfolio.json
python run.py render-report sample_report_data.json outputs\report_with_solutions.html --solutions outputs\solution_portfolio.json
```

渲染器使用固定安全规则：内部 CSS/JS 通过 `safe` 内嵌，业务数据只通过 Jinja2 `tojson` 序列化，不对业务数据使用 `safe`。

## 设计边界

PerfSage 的模型层负责解释因果关系和生成候选方案；统计、基线匹配、指标劣化判断、DataFrame 聚合和证据引用应由确定性 Python 代码完成。前端只消费最终 `ReportData` 并提供展示、筛选、复制和跳转能力。
