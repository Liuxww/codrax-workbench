# 内部 Agent 当前适配入口

当前任务：接入操作级真实数据。只执行 O0 → O1 → O2 → O3；本轮不执行按需Trace Provider或跨层级整机数据适配。

## 本轮只执行

1. 完整阅读 [operation_context 内部适配提示词与验收](docs/internal-operation-pattern-mining-adaptation.md)。
2. 先完成 O0 真实数据提供函数；任一字段来源不确定时停止并询问用户。
3. O1 跑通仓库固定测试；不得修改测试、fixture、阈值或构造数据。
4. O2 使用内部无参桥接函数和真实内存 DataFrame 跑通 `run_live_operation_gate.py`，不得导出或读取 JSON 快照。
5. O3 只在现有正式入口增加 `operation_context=...`，由 `FrameReportService.from_config()` 管理其余配置；生成真实六页报告并完成计数对账。
6. 提交脱敏结果、真实函数位置、字段来源、测试退出码、数量对账、未覆盖项和待确认问题，然后停止。

PerfSage 与内部工程平级放置，模板和静态资源留在 PerfSage，不复制第二份。不修改 PerfSage 源码、契约、测试或生成 HTML 来掩盖接入错误。

模型/API Key、源码路径、SQLite索引、缓存、并发、知识平台、Trace补查预算、报告输出位置、标题和阈值全部配置在 PerfSage 自己的 `config/perfsage.local.json`。内部工程不得保存第二份、不得读取并转传这些配置，也不得使用环境变量覆盖；正式入口只调用 `FrameReportService.from_config(...)`。内部只提供真实业务数据，以及经确认存在的运行时取证 Provider。

字段名、参数、返回结构以当前适配文档和机器契约为准，不从架构、知识说明或旧提示词反推接口。无法确定真实来源时必须问用户；禁止以空数据、构造数据或自报 PASS 替代真实验收。

## 其他任务边界

R0、R1、R1-T、旧 I/D 任务及其他专项材料不是本轮执行指令。不得重跑既有阶段或自行进入跨层级适配。当前操作级阶段由用户确认通过后再切换唯一入口。
