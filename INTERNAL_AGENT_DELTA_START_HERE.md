# Codax Engineering 增量适配唯一入口

> 当前用户已完成 R0：本轮只执行 `docs/internal-r1-adaptation.md`，不要执行下方旧 D0 指令。不要求 analysis_id、快照或历史存储；冲突以该 R1 文档为准。

> 真实接入验收先阅读 `docs/internal-live-adaptation.md`，执行 R0 来源确认。无法确定的字段获取方式先问用户，禁止用空数据掩盖。新增 R1 门禁实际调用内部接口，不能用自报 PASS 替代。

适用范围：Codax Engineering 已经完成旧版 PerfSage 基础接入，现在要同步 `PerfSage` 相对提交 `615dd65` 的能力增量。

如果旧版 I0–I7 从未完成，先按 `INTERNAL_AGENT_START_HERE.md` 完成基础接入；不要用本增量包替代首次接入。

## 强制执行方式

1. 两个工程保持平级：`<parent>/codax_engineering` 与 `<parent>/PerfSage`。PerfSage 模板、契约、知识和前端资源以 PerfSage 工程为唯一真源，内部工程只写适配器和真实数据交互代码。
2. 先阅读 `docs/internal-delta-tasks/README.md`，随后只阅读并执行 D0。
3. 一次只允许执行一个任务。不得预先修改后续任务代码，不得把多个任务合并成一次大改。
4. 每个任务的测试必须调用 Codax Engineering 的真实生产入口，不允许复制生产逻辑到测试中，也不允许手写伪造验收 JSON。
5. 合成数据只用于逻辑自测；接入验收必须使用内网真实生产数据，按 `docs/internal-live-adaptation.md` 执行。真实 Trace、源码、数据库内容、线程名、文件名、证据文本和模型回答仅留在内网受控目录，严禁提交到外部 PerfSage 仓库或发往公网。
6. 当前任务的内部测试和 PerfSage 门禁均通过后，才能读取下一份任务文档。任一失败立即停止，只修当前任务。
7. 每次提交只包含一个 D 任务，并记录门禁命令、退出码和验收 JSON 路径。

## 给内部 Agent 的第一条指令

```text
你正在执行 Codax Engineering 对 PerfSage 的增量适配。先完整阅读相邻 PerfSage 工程中的 INTERNAL_AGENT_DELTA_START_HERE.md 和 docs/internal-delta-tasks/README.md，然后只执行 D0-inventory.md。不要读取或实现 D1 及后续任务。D0 的内部测试必须调用真实生产入口并生成规定的合成验收 JSON；运行 D0 门禁成功后停止，向我报告改动、测试命令、退出码和验收文件路径，等待我明确允许后才能进入 D1。
```

增量能力总览见 `docs/changes-since-615dd65.md`，它只用于人工审阅，不是允许一次性实现全部能力的指令。
