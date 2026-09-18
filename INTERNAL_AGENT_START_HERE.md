# 内部 Agent 当前适配入口

> **最新约定：新Provider v2。** 本轮读取[新Provider分阶段接入](docs/internal-provider-v2-onboarding.md)，按V1→V4逐阶段实现并使用真实数据验收；字段以[接口契约](docs/provider-contract-v2-draft.md)为准。新入口是`scripts/run_live_case_analysis.py`，适配模块暴露`create_provider()`。不要为新入口实现下文旧工厂或重做`perfsage_context`。第一版不接Codrax。现有生产流程不变。
>
> 转换接口与指定线程区间提取已可测试调用，但尚未全部接入自动分析决策。不得将单元测试通过解释为所有建议能力已经完成或真实数据验收通过。

> **强制逐接口对齐：每次只处理一个接口。先只读查找真实实现，与用户确认调用方式、参数、字段映射和单位；确认后才编码。用真实数据核验并得到用户验收确认后，才能进入下一接口。V1～V4不是批量编码授权；不得用空数据、模拟数据或猜测的接口绕过确认。具体顺序及验收记录要求见上述接入文档。**

## 两种职责边界

- **PerfSage主导分析**：唯一正式入口为 `scripts/run_live_case_analysis.py`，通过 `create_provider()` 查询配置范围内的数据并组织分析。新适配只执行V1→V4。
- **内部工程主导的既有功能**：原有报告服务和生产调用保留，不要求迁移或重做既有数据契约。

不再按早期N0→N3或两个Provider工厂适配此分析入口。演示、算法调试和契约验收脚本不是额外正式入口；下文仅为维护原生产链路时保留的历史任务，不自动执行。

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
