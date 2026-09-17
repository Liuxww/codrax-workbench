# 内部 Agent 当前适配入口

> **本轮新引擎单用例接入：只执行[单个真实用例适配说明](docs/internal-single-case-onboarding.md)的N0→N3。**
> 已完成的Provider复用，不重做逐帧契约；每阶段验收后等待用户确认。
> 下文O/P/S为旧链路接入任务，本轮不得自动执行其生产切换步骤。

新版已完成的独立底座与尚未接线的边界见
[统一分析底座说明](docs/internal-unified-analysis-core-v1.md)。可外部运行模拟验证，
但不要将其当作整套新工程已经上线，更不要替换现有生产调用。

> **统一分析升级已部分实现，尚未完整替代生产。** 已确认的目标和验收清单见
> [统一任务图设计](docs/unified-analysis-task-graph-design-v0.1.md) 与
> [验收清单](docs/unified-analysis-task-graph-acceptance-v0.1.md)。
> 不将设计当作已实现接口，不据此改造内部调度或新增数据字段。
> 内部继续只负责真实数据与既有两个 Provider；确定性分析、候选决策、范围收益和报告由 PerfSage 实现。
> 若发现接口无法提供必要事实，先向用户确认具体用途与最小增量，不用空数据代替。

> **本轮禁止重新适配 `perfsage_context`。** 现有逐帧契约已经进入生产，保持原样。
> 新增代码只实现 `create_operation_context_provider()` 和
> `create_trace_context_provider()`。操作批次中的 `jank_frames.perfsage_context`
> 仅从现有结果原样透传；不得重新询问其内部字段、复制字段、改结构，调用树和唤醒树
> 也不得塞入其中。若现有逐帧载荷本身报错，单独记录为旧链路问题并停止，不能借本轮
> Provider 适配重做 R1。

开始任何代码修改前，先与用户共同阅读并填写
[数据 Provider 字段语义与 OSS 定位指南](docs/internal-provider-field-dictionary.md)
第七节的真实来源表。用户未确认字段语义和真实函数来源前，不得进入 O1/P1。

当前任务分为两个串行阶段：先接入分批操作级真实数据 O0 → O5；由用户确认 O5 通过后，再接入跨帧诊断旁路 P0 → P5。不得并行实施两个阶段。当前五份机器契约固定为`operation-context.schema.json`、`progressive-trace-query.schema.json`、`progressive-trace-result.schema.json`、`frame-call-tree.schema.json`和`frame-wakeup-tree.schema.json`，不得由适配Agent自行增删或改名。

## 旧生产链路 O 阶段（本轮不自动执行）

1. 完整阅读 [operation_context 内部适配提示词与验收](docs/internal-operation-pattern-mining-adaptation.md)。
2. O0只定位五类真实查询来源，不写生产代码；任一字段来源不确定时停止并询问用户。
3. O1只实现完整原子操作目录，O2只实现按应用/用例加载真实批次；不得一次性加载全量帧。
4. O3跑仓库固定测试，O4使用零参数工厂和真实DataFrame跑通 `run_live_operation_gate.py`；不得导出快照、修改测试、fixture、阈值或构造数据。
5. O5只在正式入口传入 `operation_context_provider=provider`，由 `FrameReportService.from_config()` 管理其余配置；生成真实六页报告并完成数量对账。
6. 每阶段提交脱敏结果、真实函数位置、字段来源、测试退出码、数量对账、未覆盖项和待确认问题，等待用户确认后再进入下一阶段。

## 旧生产链路 P 阶段（本轮不自动执行）

1. 完整阅读 [跨帧诊断旁路内部适配与真实数据验收](docs/internal-progressive-cross-frame-adaptation.md)。
2. 严格按 P0 → P1 → P2 → P3 → P4 → P5 单步执行；P0 仍然只读定位，不写代码。
3. 内部只实现 `create_trace_context_provider()` 及两个树事实类型，不实现名称归一化、帧匹配、模式挖掘、历史比较或前端。
4. P4 必须运行真实双 Provider 门禁；构造树、fixture 或单元测试通过不能替代真实门禁。
5. P0必须先定位并报告OSS中真实存在的帧定位、主线程调用树、RenderThread调用树、唤醒关系树和线程调度片段函数签名；任一项不确定时询问用户，不得用空值继续。

PerfSage 与内部工程平级放置，模板和静态资源留在 PerfSage，不复制第二份。不修改 PerfSage 源码、契约、测试或生成 HTML 来掩盖接入错误。

模型/API Key、源码路径、SQLite索引、缓存、并发、知识平台、Trace补查预算、报告输出位置、标题和阈值全部配置在 PerfSage 自己的 `config/perfsage.local.json`。内部工程不得保存第二份、不得读取并转传这些配置，也不得使用环境变量覆盖；正式入口只调用 `FrameReportService.from_config(...)`。内部只提供真实业务数据，以及经确认存在的运行时取证 Provider。

字段名、参数、返回结构以当前适配文档和机器契约为准，不从架构、知识说明或旧提示词反推接口。无法确定真实来源时必须问用户；禁止以空数据、构造数据或自报 PASS 替代真实验收。

## 其他任务边界

将主动分析接入应用、用例、操作页，并前移报告生成时机，按
[分阶段报告接入与验收](docs/internal-staged-active-report-adaptation.md) 的 S1 → S4 执行。
沿用两个 Provider；首次 `generate([],... )` 先产生统计和取证报告，再用 `append_frames(...)`
串行补交真实完成帧。不能仍等全部逐帧分析完成后才首次调用报告。

报告校验失败导致重跑的问题，按 [报告恢复专项](docs/internal-report-recovery-adaptation.md) 单独处理。
该专项沿用现有数据契约，只核对报告调用入口、失败帧补交和真实续跑验收；不重做 R1。

单用例主动分析增量已提供 [主动分析接入与验收](docs/internal-active-diagnosis-adaptation.md)。
继续沿用上述两个 Provider，不增加接口、不重做逐帧契约。O/P 的真实来源和门禁通过后，
再执行该文档 A1 → A4；默认不替换既有生产分析引擎。

R0、R1、R1-T、旧 I/D 任务及其他专项材料不是本轮执行指令。尤其不得打开
`internal-r1-adaptation.md`重新逐字段核对`perfsage_context`。不得重跑既有阶段或
自行进入跨层级适配。当前操作级阶段由用户确认通过后再切换唯一入口。
