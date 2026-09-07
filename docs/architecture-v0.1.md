# PerfSage v0.1 架构

## 1. 目标

PerfSage v0.1 将 Codrax 结论、固定程序提取的系统性能事实、局部代码上下文和真机约束转化为可审查的候选优化方案。目标质量是普通系统性能工程师的方案初稿，不替代最终业务决策。

## 已冻结的首版设计

- Codax Engineering保存OSS原始结果、Codrax原始结果、后校验结果、版本差异结果和最终裁决；PerfSage只消费最终结论。
- 单版本最终来源为`rule_confirmed`或`codrax_validated`。版本对比直接以最多三个差异根因为最终结论，不与目标帧单帧根因混排。
- `oss_fallback`是展示补位，独立于正式根因；仅在无正式根因时生成`reference_only + diagnostic`帧级参考建议，不聚合、不计算收益。
- 一个帧最多一条建议：以Top1根因为主，第2、3根因只提供约束、冲突和同动作支撑。
- 同帧不同根因收益禁止相加；相同建议跨帧可逐帧累加。帧级始终保留Top1根因建议，根因级候选再做质量筛选。
- 相同建议由类别、方案模式、修改目标、动作类型、责任域和实际证据对象生成稳定指纹，不比较自然语言。IO文件、阻塞线程、caller、阶段/函数、Shader资源等对象不同，不得仅因类别相同而归并。
- 根因级建议使用确定性可解释评分，综合证据匹配、目标相对基线新增比例、影响帧数、证据特异性和代码锚点；未匹配数据与仅场景兜底扣分。默认门槛45分、最多5条、同类别最多2条；未入选候选保留原因供审计。
- 首版层级由帧分布确定。操作/用例/应用/版本原生分析属于后续Codax Engineering能力，不由PerfSage发现根因。
- 所有帧允许一次批量Trace事实补查；五态为`available/empty/unsupported/not_extracted/error`，只有`empty`是否定事实。
- 首版只输出Android 16范围内的代码修改建议；HarmonyOS/卓易通只作为外部影响域，不推测无权限实现。
- 每帧只围绕Top1根因进行有界源码检索；持久化SQLite索引首次全量、后续增量更新。
- 全量建议先确定性生成，每版本最多一次可选LLM精炼，最多12条；模型失败保留确定性建议。
- 建议可靠状态为`confirmed/conditional/reference_only/unavailable`，具体程度为`code/mechanism/diagnostic`。
- `cpu_load`沿用内部名称，语义为帧范围内等效大核运行时长，Codax Engineering从微秒转换成毫秒；`mean_supply`为0至1供给比例且只基于Running计算，不能用于解释Runnable等待。
- 恢复比例只能来自知识卡；无比例时归因耗时只是理论上限。完全解决使用预计收益保守下限和内部阈值判断。
- 首版不建设收益验证或仿真模块，不得声称结果已经实测或验证。
- 内外网默认隔离且失败关闭；内部数据不得通过输入标记绕过安全控制发送公网。

## 2. 核心原则

1. Codax Engineering负责流程编排、版本匹配、基线比较、最终结论裁决和Schema校验，模型不汇总原始批量数据。
2. 一次只处理一个 `IssueCard`，避免跨场景和跨时间窗口污染。
3. 代码按符号逐级查询，不向模型提供整个文件或模块。
4. 没有完整因果链和证据引用的建议不得进入正式方案。
5. 精确参数必须来自实验；模型只能提出参数搜索范围。
6. Agent最多重试一次，失败后返回明确的补证据要求。

## 3. 数据流

```text
单帧小Trace -> OSS前置分析与事实
        -> OSS未知时由Codax Engineering调度Codrax
        -> Codax Engineering执行Codrax后校验
        -> Codax Engineering执行版本语义帧匹配和差异分析
        -> Codax Engineering生成最终perfsage_context
        -> FrameDataAdapter
        -> IssueCard
        -> EvidenceChecker
        -> ContextBuilder
        -> PatternCatalog
        -> Qwen ModelClient
        -> ProposalValidator
        -> ImpactFrameOrdering
        -> OptimizationProposal
```

## 4. 模块

### CodraxContractAdapter

生产中的Codrax调用、结果解析和后校验属于Codax Engineering。PerfSage中的兼容适配器仅用于接收其最终投影或外部验证，不拥有最终根因裁决权。Codax Engineering必须严格区分`available`、`unavailable`和模型明确输出空根因，并分别保存Codrax原始结果与后校验结果。

### FrameDataAdapter

接收100至1500行的全量帧DataFrame，完成字段别名兼容、有效根因标准化、影响时长数值化和分层聚合。根因来源分为 `rule_confirmed`、`codrax_validated` 和 `oss_fallback`；OSS补位不参与正式方案挖掘。根因类别采用可扩展字符串，未知类别标记为 `unmapped`，不会阻断批次。

同一帧多个根因的归因区间可能重叠，因此禁止跨根因直接累加影响时长。`aggregate_causes`只在每帧内部运行，不允许先按根因名称跨帧聚合。

### SolutionMiningWorkflow

每帧先以`frame_key + root_cause_id`引用主根因并生成一条建议；`perfsage_category`负责匹配建议模式，`root_cause_id`只负责内部根因追溯与引用校验，不参与模式匹配或相同建议归并。不得生成`aggregate_id`或第二套问题类型ID。Qwen只精炼归因耗时最高的有限帧，遗漏、空输出或校验失败由确定性模式卡兜底。随后程序仅将修改机制和修改目标相同的帧级建议向原子操作、用例、应用和版本层归并。

程序根据模型选择计算收益：同帧多根因的归因耗时下界取最大单项、上界取求和后由帧耗时封顶，再乘模式卡约束内的恢复比例区间。由此计算预计可优化毫秒、完全解决帧数和页面层级。优化建议按可影响帧数从高到低排序，模型不拥有这些最终数值。

### LocalCodeWorkspace

调用方只提供一个或多个源码根路径。PerfSage从根因证据与调用栈文本提取路径、Java/Kotlin符号和C/C++符号，再用ripgrep按需检索源码。默认排除 `out`、`.git` 和 `prebuilts`，每个根因限制锚点数、命中数、片段行数和检索超时，不预先把Android全仓读入内存或发送给模型。

每个代码片段带稳定 `source_id`、相对路径和行号。存在代码上下文时，模型方案必须引用真实 `source_id`；找不到锚点时返回补充调用栈要求，不进行全仓语义猜测。公网模型配置禁止同时提供代码根路径。

### Schema

- `IssueCard`：单一问题、基线、关键路径、代码锚点、约束和证据引用。
- `OptimizationProposal`：状态、因果链、方案、风险、验证和证据缺口。

### EvidenceChecker

在模型调用前检查问题标识、场景、指标、关键路径、代码锚点和证据引用。缺少硬性字段时直接返回 `NEED_MORE_EVIDENCE`，节省模型调用并防止臆测。

### ContextBuilder

默认预算：

- 最多 5 个代码锚点；
- 最多 3 次源码查询；
- 最多 3 次调用关系查询；
- 最多 2 次配置查询；
- 1 次历史案例查询；
- 单段源码最多 200 行；
- 上下文字符预算默认 30,000。

超过预算时按锚点顺序和关键路径贡献度裁剪。工具返回内容必须带来源标识。

### PatternCatalog

首版使用少量 JSON 优化模式卡，不引入向量数据库。根据问题类型、关键路径和Codrax标签进行关键词召回，最多返回5张卡。

### ModelClient

接口只负责接收系统指令和结构化上下文并返回JSON。内置：

- `OpenAICompatibleClient`：适配常见Qwen服务；
- `MockModelClient`：离线端到端验证，不代表真实模型质量。

### ProposalValidator

检查：状态是否合法、因果链是否完整、方案是否包含机制/范围/证据/风险/验证、是否出现无依据精确参数、是否超过三个主方案。

### ImpactFrameOrdering

不生成或展示人工合成的“优先级分”。同一展示层级内直接按可影响帧数从高到低排序；影响帧数相同时保持模型原始顺序。

## 5. 状态

- `READY_FOR_REVIEW`：可供工程师评审。
- `NEED_MORE_EVIDENCE`：缺少关键证据，并列出具体查询。
- `NOT_ACTIONABLE`：问题存在，但没有明确可改变点。
- `LOW_VALUE`：收益不足，不建议作为重点课题。

## 6. 首版边界

包含：启动/主线程、Binder、锁/线程池、重复计算/缓存/I/O。

不包含：自动改代码、编译部署、精确调度参数、全仓知识图谱、多Agent、模型微调、GPU/Kernel/专有HAL深度分析。

## 7. 生产扩展点

实现 `ToolProvider` 接入：

- 内部源码和符号搜索；
- 调用图；
- 运行配置；
- 真机约束；
- 历史方案库。

后续增加执行闭环时，在 `OptimizationWorkflow` 后追加补丁生成、编译、真机回放和指标比较，不改变IssueCard与证据模型。

## 8. 验收

使用15至20个已解决历史案例盲测：根因方向正确率目标80%，有效方向Top-3召回率70%，证据引用正确率90%，泛泛方案低于20%，明显危险建议低于5%。
