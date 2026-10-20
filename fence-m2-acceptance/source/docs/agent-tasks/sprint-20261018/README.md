# 2026-10-18 开发事务台账入口（A00）

本轮分工见 [任务包](../sprint-20261018-assignment.md)。本目录不是运行时数据库，
不控制生产调度，也不为未认领任务制造完成记录。具体任务沿 V2 依赖推进。

- [唯一状态台账](ledger.json)：A00–A17 的角色、认领、精确文件、现有证据、依赖、下一步；
  同时记录接口变更和逐项交付。任务包只描述职责，不再另存第二份进度表。
- [首轮接口冻结](io-freeze.md)：现有生产 IO、字段所有权、事务边界及 A12 新输入合同。
- [集成交付检查](integration-checklist.md)：开发、候选构建、独立验收和最终发布的证据要求。
- [G00 设计映射](g00-design-map.md)：D00–D18、五条核心主线的真实生产方/消费者、文件边界和未决接口。
- [旧引用核对](reference-review.md)：失效引用的替代入口；保留历史事实，不恢复退役接口。
- [A00 交接](A00-handoff.md)：本次实际修改、检查、限制和后续合入规则。

台账状态固定为 `implemented`（已实现）、`in_progress`（在途）、`design`（设计）、
`paused`（暂停）、`superseded`（被替代）。`claim=awaiting_handoff` 表示尚未收到本轮
精确文件认领，不能凭任务包假设另一会话已开工。`existing_evidence` 只是核对到的代码或
交付记录，不等于本周改动通过。`delivery_evidence` 才记录本任务本轮交付；合成验证不
等于用户真实业务效果验收。未收到模块 handoff 时，最终交付表必须保持未完成。

V2 在原 `tasks[]` 角色下追加 `subtasks[]`；执行前置只读子任务 `depends_on`。
原角色间关系保存在 `legacy_collaboration_dependencies`，不是执行依赖。
当前登记45项实施、32个初始RP及8个RG，均在原角色条目下；P4不作前置。
`deferred_dispatch` 保留移出当前范围的旧任务，原状态/证据不改为失败或删除。
RG独立核对只需R00，作者提案通过 `review_inputs` 绑定；不设全部研究完成门禁。
顶层 `ready_tasks` 是从子任务完成证据计算的可分派 ID 清单，不代表已开工或已实现。
`file_reservations` 记录单一文件合入负责人及在途保护，不能替代 `owned_files` 的交接确认。
接口核准、模块实现、最终验收分别记录；task:I01 与 interface:I01 使用不同命名空间。

更新方式：各主角色只写自己的 `<编号>-handoff.md`；V02–V05 使用各自 V 编号 handoff，
RP/RG 只写自己 `output_files` 的研究/审查产物，不能共写父角色交接。接口草稿需含 producer、consumer、
字段、缺失行为、版本与恢复影响、独占文件及验证命令；A00 合入台账与公共文档，A01
合入原生公共接线，A02/A07/A13 各合自己负责的生产组合点（P4 暂缓）。不能直接修改他人文件。

只读核对命令（不构建、不调用模型、不连接服务、不读取 Trace）：

```powershell
python scripts/audit_sprint_20261018_a00.py --output outputs/sprint-20261018-a00/audit.json
python -m pytest tests/test_sprint_20261018_a00.py -q
```

原审计覆盖角色认领、证据、越界路径与链接；本次扩展的85个子任务DAG、ready_tasks、研究产物、
RS2保护及模型增量另由G00只读核对，命令和收据见[A00交接G00](A00-handoff.md#g00五条核心主线核准)。
本次没有扩写公共审计或测试源码。台账只由 A00 修改；审计不自动将代码存在、测试文件存在或 Agent 自述
转换为验收通过。P5/P6 的候选、核验、批准和激活仍受原内容摘要及权限门禁约束。
