# PerfSage

PerfSage 是一个用于分析 Android 系统性能异常问题的通用框架。它结合运行数据、Trace 事实、Android 机制知识与可选源码上下文，定位异常、核查证据、统计影响范围，并生成可审查的优化建议与分析报告。

框架不绑定特定组织、数据库、测试平台或上游分析工具。不同数据源通过 Provider 接入；查询、Trace 获取与事实提取由数据源实现，分析策略、任务调度、证据核查及报告由 PerfSage 处理。

## 能力与适用范围

- **异常发现**：以帧性能为当前主要落地点，从应用、用例、操作到单帧，分析数量、时序、调用、等待与调度等异常。
- **单组与对照分析**：单组数据寻找优化点，两组数据分析差异；时序按独立测试执行隔离，不拼接无连续关系的数据。
- **渐进式取证**：先分析已有事实，再按问题需要提取 Trace；区分观察到的现象、可验证的解释与证据不足。
- **历史问题回查**：保存可执行问题判据，支持选择历史档案，或精确匹配基线缓存，核查问题是否仍存在。
- **优化建议**：结合机制知识、案例与有界源码检索提出具体检查或修改建议；研究论文作为有适用边界的技术参考。
- **可审查报告**：提供离线 HTML、结构化结果与阶段日志，说明问题、证据、处理方向、影响范围和可估算的收益。

“通用”指数据接入和分析能力可扩展，不代表已经覆盖所有 Android 性能问题。当前重点是绘制、丢帧及相关 CPU、线程等待、I/O、编译等问题；源码知识以 Android 16 AOSP 为主要参考。未覆盖机制和无法确认的结论必须明确标注，预计收益不等同于设备实测收益。

## 两种使用方式

| 方式 | 输入与职责 | 入口 |
| --- | --- | --- |
| 框架主导分析 | Provider 提供运行数据与按需事实，PerfSage 组织跨帧分析、取证和报告 | `scripts/run_live_case_analysis.py` |
| 接入已有分析结果 | 调用方提供结构化事实与问题结论，PerfSage 生成建议及报告 | `FrameReportService.from_config().generate(...)` |

两种方式共享机制知识、证据与报告能力，但目前不是同一个执行流程或同一套报告布局。无需接入某个指定的上游分析项目才能使用 PerfSage。

框架主导入口使用导出 `create_provider()` 的 Python 模块：

```bash
python scripts/run_live_case_analysis.py --provider-root /path/to/adapter --module my_provider --stage first
```

`--stage first` 保留完整跨帧分析和按需 Trace 取证，生成应用、用例和操作层级的结果；`--stage all` 继续逐帧分析，且为默认值。当前每次启动创建独立运行目录，完整运行不是续接前一次一阶段的命令。

先了解[当前框架架构](docs/architecture.md)与[文档导航](docs/README.md)。具体接口见[Provider 契约](docs/provider-contract-v2-draft.md)，字段映射属于适配层，不属于框架定位。

## 项目结构

```text
src/perfsage/                     Agent、模型适配、校验、排序及报告渲染
contracts/                        IssueCard 和 OptimizationProposal 契约
templates/                        Jinja2 报告模板
templates/pages/                  总览页和帧分析页
static/                           报告 CSS 与 JavaScript
sample_report_data.json           前端 ReportData 示例
unified_preview.html              可直接打开的完整前端预览
docs/architecture.md              当前通用框架架构
docs/frontend-report-contract.md  前端数据契约和演进约束
docs/debug-logging.md             关键节点日志、模型降级与报告渲染排障
docs/README.md                   文档用途、当前入口与维护边界
src/perfsage/frame_data.py        全量帧DataFrame标准化与分层聚合
tests/                            自动化测试
```

## 已有结论接入与建议生成

以下命令和说明针对建议生成与报告服务，不代表框架主导分析必须预先获得完整根因。

- 支持启动/主线程阻塞、Binder、锁与线程池、重复计算、缓存和 I/O 场景。
- 输出性能因果链、最多三个候选方案、风险、待确认项和验证计划。
- 所有重要结论要求关联证据；证据不足时返回 `NEED_MORE_EVIDENCE`。
- 提供 OpenAI-compatible 模型接口和离线 Mock 模型。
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

脚本会准备虚拟环境、检查/安装`rg`、安装项目依赖并运行检索与回归自检。离线软件源、既有系统依赖和无虚拟环境的用法见[Linux生产环境准备](docs/linux-environment-setup.md)。

### 接入私有部署模型

生产优先使用配置文件；私有端点必须写入白名单。将`config/perfsage.example.json`复制为未提交的`config/perfsage.local.json`后填写实际值：

```json
{
  "runtime": {"mode": "internal", "internal_model_hosts": ["qwen.internal"]},
  "model": {"endpoint": "http://qwen.internal/v1/chat/completions", "name": "实际部署模型名", "external": false}
}
```

生产报告接入采用 PerfSage 自己的零参数配置入口：

```python
from perfsage.report_service import FrameReportService

service = FrameReportService.from_config()
html_path = service.generate(
    frame_df,
    operation_context=operation_context,
    trace_evidence=trace_evidence,
)
```

源码根路径、SQLite索引位置、模型API、并发、报告输出路径、标题和阈值都只在`config/perfsage.local.json`维护。调用工程只提供业务数据，不解析或转传这些配置。相对路径统一相对PerfSage仓库根目录解析，因此不受调用工程工作目录影响。

然后执行：

```powershell
python run.py analyze-frames examples\frame_batch.json --config config\perfsage.local.json --pretty
```

`Settings.from_env()`仅保留给显式调用它的低层开发工具兼容；所有默认加载入口和正式报告入口都只读取配置文件。生产配置只维护在 `config/perfsage.local.json`。

生产接入主要替换两个边界：

1. 实现 `perfsage.tools.ToolProvider`，连接私有代码搜索、调用图、配置和历史案例服务。
2. 如果部署模型不是 OpenAI-compatible 协议，实现 `perfsage.model.ModelClient`。

### 使用DeepSeek做外部效果验证

只允许使用合成数据，或经过组织审批且由PerfSage脱敏器生成的数据。不要上传真实Trace、代码、URL、应用/场景名称、上游分析原文或原始证据。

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

### 接收结构化根因

具体输入结构及调用样例见[适配入口](docs/internal-report-entry-adaptation.md)与[数据契约](docs/data-contract-v2.1.md)，本页只描述能力和算法。

输入会保留完整的根因动态数组；超过三条的根因不会丢失，只是不进入旧展示列。不可用状态表示本轮没有可消费的结构化结论，不能解释为“没有根因”。

### 接收全量帧DataFrame

具体输入结构及调用样例见[适配入口](docs/internal-report-entry-adaptation.md)与[数据契约](docs/data-contract-v2.1.md)，本页只描述能力和算法。

丢帧阈值由 PerfSage 配置文件统一维护，调用方不再传入。只有已确认根因进入正式方案聚合，展示补位内容不参与聚合或收益计算；旧数据可兼容解析证据末尾的“影响时长/影响时差 xxxms”。

### 生成版本级优化方案

具体输入结构及调用样例见[适配入口](docs/internal-report-entry-adaptation.md)与[数据契约](docs/data-contract-v2.1.md)，本页只描述能力和算法。

PerfSage配置可登记一个Android源码根目录或多个仓库根目录。PerfSage从根因证据、当前根因对应的帧内函数事实和主线程阻塞函数提取锚点，先定位入口，再有界扩展一层被调用符号，并标注源码中的同步IO、等待、锁、Binder和同步持久化信号。检索预算也由同一配置维护；测试、benchmark、sample、demo、fuzz、mock、`out`、`.git`、`.repo`和`prebuilts`等目录默认排除。模型只有引用真实 `source_id` 和真实目标符号后，代码级建议才能通过校验；模型失败时，常见类别仍可生成`deterministic_code_pattern`代码级初稿。

未配置私有源码且使用`android16`知识平台时，PerfSage自动以`resources/aosp-android16-core`作为缺省代码仓。专家分支会直接定位对应AOSP文件、真实符号与行号并生成`code_changes`；其`location_basis`为`AOSP_UPSTREAM_REFERENCE`。这表示“按照Android 16上游实现给出的具体参考改法”，不表示派生实现仍位于同一行。配置私有源码后始终优先使用该源码，`location_basis`恢复为`RETRIEVED_SOURCE`。

大型代码仓的源码目录和SQLite位置也只写入 PerfSage 配置。索引不存在时会在首次报告中自动构建并打印进度；后续运行直接命中缓存，不再扫描源码。维护人员可按[大型Android代码仓索引](docs/code-index.md)显式刷新，但部署工程不负责传递这些路径。索引只保存符号位置，源码正文仍按命中点即时读取。

方案精炼按小批次并发调用模型：`model.apis`配置几个API槽位，就最多同时处理几个批次；每个槽位可配置不同`endpoint`，且同一时刻只执行一个请求。旧版单API配置兼容为单并发。单个失败批次独立重试，全部完成后按原批次顺序确定性合并。当前保持非流式JSON调用，因为建议只有在完整响应通过结构与语义校验后才可使用。首次代码索引的符号解析默认`cpu_concurrency=8`。这些都是运行配置，不改变输入数据契约。

公开合成的“Trace点位→入口源码→一层调用→阻塞API→代码修改初稿”验收方法见[代码级优化建议初版验收](docs/code-level-evaluation.md)。

一个帧使用一个事实载荷，包含最多三个最终根因；具体结构见[适配数据契约](docs/data-contract-v2.1.md)。本页不定义部署方字段。

正式生产输入使用严格的单帧事实载荷 2.1：每帧最多三个最终根因，但PerfSage只围绕Top1根因输出一条建议；Top2/3仅用于约束和冲突检查。展示补位根因只生成不聚合、不计收益的帧级参考建议。1.0和2.0仅作为只读兼容输入。

源码接入仅允许使用受信任的私有模型配置。正式服务由 PerfSage 自行读取配置：

```python
from perfsage.report_service import FrameReportService

service = FrameReportService.from_config()
html_path = service.generate(frame_df)
```

外部DeepSeek配置与私有源码目录同时配置时，PerfSage会在请求发出前拒绝执行。

也可以用JSON记录离线验证：

```powershell
python run.py analyze-frames examples\frame_batch.json --mock --pretty
```

模型只接收最多12个确定性聚合后的候选问题和对应模式卡。方案引用的根因、恢复比例范围和输出结构均经过程序校验；可优化时长区间、完全解决帧数、展示层级和优先级由程序计算。

### 优化案例库

PerfSage 内置了 17 条来自 Android Developers、AOSP、Perfetto与Chromium官方资料的可追溯工程模式。方案生成时只检索与当前候选根因相关的少量案例，案例用于约束适用条件、改法、风险和离线验证，不会把公开资料的描述当成当前设备上的已验证收益。

私有历史方案可以通过 `scripts/extract_solution_cases.py` 从长篇 `.txt`、`.md`、`.html`、`.docx` 或 `.pdf` 中提炼并与公开库合并。提炼结果默认是 `pending`，人工改为 `verified` 前不会进入方案生成。完整命令、审核规则和接入代码见 `docs/case-library.md`；结构契约见 `contracts/solution-case.schema.json`。

根因类别、线程/文件/阶段上下文和建议倾向见`docs/recommendation-taxonomy-v1.md`。
Android 16与HarmonyOS公开机制知识的范围、来源和代码建议边界见[official-knowledge-sources.md](docs/official-knowledge-sources.md)。
机制知识如何从已确认事实选择具体改法、何时降为核查或排除，见[Android机制与干预知识包](docs/android-mechanism-intervention-knowledge.md)。
20例外部公开评测集及Sleep/Shader重点用例运行方式见[external-evaluation.md](docs/external-evaluation.md)。
文档用途见[文档导航](docs/README.md)。

## 丢帧报告前端

当前前端采用 Jinja2 + 原生 HTML/CSS/JavaScript，不依赖 React 或 Vue。它包含：

- 总览：版本丢帧对比、核心问题、根因/应用分布及优先排查方向；
- 帧分析：目标帧与基线同义帧对比、基线状态、调度状态、最多三条分析结果、筛选和 Trace 跳转；
- 根因、应用、测试用例和操作：按对应粒度展示问题、支撑数据与处理建议。

框架主导入口另有分阶段报告，随用例结果保存更新，不能将两种报告的页面结构视为完全相同。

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

渲染器使用固定安全规则：内置 CSS/JS 通过 `safe` 内嵌，业务数据只通过 Jinja2 `tojson` 序列化，不对业务数据使用 `safe`。

## 设计边界

PerfSage 优先使用确定性分析与可追溯证据。模型是可选的建议精炼或受限决策能力，不是事实来源，也不是所有分析的必经步骤；统计、匹配、影响范围和引用校验由程序完成。前端展示结果，不重新推断根因。具体部署的接口映射、工具选型和验收流程应放在适配资料中，不作为通用框架的固定职责边界。
