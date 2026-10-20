# A00 失效引用与历史状态核对

核对范围：当前实现说明、架构 README/contracts/migration、本周任务包及本目录。
不把全仓历史日志当作当前实施指令，也不删除冻结材料或其它 Agent 文档。

首轮扫描发现 **12 处 Markdown 失效链接、6 个不同目标**（另有一个纯文本历史路径）。处理方式是把导航接回
仍存在的当前合同或源码，而不是新建同名空文档、恢复旧 Python 入口或重写历史记录。

| 退役／失效目标（相对 docs） | 当前入口与处理 |
| --- | --- |
| native-analysis-completion-plan.md | 当前实现见 [architecture-implementation](../../architecture-implementation.md)；本周分工见 [任务包](../sprint-20261018-assignment.md) |
| agent-tasks/native-completion-integration-io.md | [本轮 IO](io-freeze.md) I02 及正式 `native/analysis_unit_contract.h`；旧迁移段落明确标历史 |
| agent-tasks/native-parallel-index.md | [本周任务包](../sprint-20261018-assignment.md)，不沿用旧 Agent 编号 |
| agent-tasks/native-parallel-contract.md | [本轮冻结](io-freeze.md)，仍复用原生现有 ABI |
| native-rs-transaction-selection.md | [RS 关联审查](../../native-guest-rs-link-audit.md) 与契约中保留的事务语义；不声称丢失的旧记录仍可读 |
| native-content-entry-proposals.md | [内容检测设计](../../architecture-v1/content-target-jank-design.md)及既有契约；记录是历史实施说明，不表示目标呈现全实现 |
| native-parallel-main-delivery.md（历史纯文本路径） | 本周使用 [台账](ledger.json) 和实际模块 handoff；旧路径只作为历史记录标识，不再作为开发入口 |

状态优先级：根 AGENTS → 当前实现说明 → 本轮已冻结 IO／实际模块交付 → 架构目标与迁移
历史。历史“暂留 oracle”“CLI 两入口”“在线调查 LLM”和旧路径不能授权恢复已经退役
的功能。架构八视图仍是目标模型；仅有实现记录不表示生产控制台已切换 Temporal／PG。

本轮实查的边界：

- `workbench.app` 登记请求并调用 worker/tasks，jobs 为当前外部权威；runtime 是另一个
  已有实现域，控制台切换没有本轮交付证据。
- `vnext.engine` 是粗粒度业务控制器；native_execution 装配调用；native_checkpoints、
  history_snapshots、source_preparation、run_publication、report_publication 已有拆分
  代码，但本轮未对整条链做重新验收，不能凭文件存在宣称职责重构已通过。
- `unit_business.cpp` 实际调用 advisor 和 portfolio。portfolio 当前只形成机会引用组，
  不能写成已完成跨版本缺陷或收益归因。
- `evolution.packages` 已有质量／批准／激活接口；implementation.verify 仍要求 Linux
  非 root、只读 core 和冻结检查。Windows 文档校验不冒充隔离补丁执行通过。
- RS2 资源方案与证据接入已有在途代码及部分交付，尚无本周统一候选库／全量验收。

本范围以外的历史产物路径可能随 outputs 清理而失效；那是旧实验定位符，不是可重跑
开发命令。A01/A16 须重新给出当前候选构建和验收位置，不能把历史通过数复制成新结论。
