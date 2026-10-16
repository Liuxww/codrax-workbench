# Agent 2：原生查询、联合线程与完整调查输出

你负责 PerfSage 完整原生迁移的查询、根因及结论投影。用户自行分配了此任务；不要
再启动其他 Agent。共享工作区有其他未提交工作，不覆盖、不回滚他人文件。

先读根目录 `AGENTS.md`、`docs/architecture-v1/{README,contracts,migration}.md`、
`docs/native-analysis-completion-plan.md`、`native/analysis_unit_contract.h` 和
`docs/native-analysis-integration-handoff.md`。已有显式窗口原型不是生产完成状态。

## 你的职责

主控制器实际 IO 补充见
[native-completion-integration-io.md](native-completion-integration-io.md)，包含冻结配置、
结果字段归属、eligible_observation_ids 和恢复预算/续查提交。应同时满足共享头与该协议。

实现共享头文件中的 `make_scope_queries`、`measure_scopes`、`investigate_scopes`，
建议落点 `native/unit_investigation.*`、`native/unit_verdict_projection.*`；你拥有
`analysis_evidence.*`、`analysis_dependencies.*`。不改 `analysis_session.*`。

- 查询 session 按 Trace 代际复用，返回带原生所有权的 ScopeEvidence 紧凑列；
  普通帧、Fence、启动、操作及差异调查共用既有规则与查询能力。
- 实际接入主线程／RenderThread 联合调查，按 postAndWait 转移工作责任，不叠加
  主线程 Sleep 和渲染工作。保留合法相关线程与平台差异，关联不上不伪造。
- 等待链使用精确多个贡献区间；保留递归、预算、循环、取消和未知，不查询包围
  区间。补齐子线程优先级、事实覆盖、GC／IO／网络／场景与现有规则所需证据。
- 比较前提供原始测量；比较后消费 Agent 3 的原始差异并计算根因。不得把绝对
  根因当差异根因，也不能让 Python 再次调查、补事实或覆盖结论。
- 完整迁移旧结论投影：原始首根因名称／顺序／详情／reason、候选影响字段、
  evidence refs、函数／锁／IO／等待链详情、逐状态及补充解释保持原格式和含义。
  不只是目前原型的 state/mechanism/status/function 五字段。
- 启动的各分段、依赖和补充归因也属于本模块；范围和里程碑输入来自 Agent 1，
  启动比较来自 Agent 3。不可只处理普通 doFrame。
- 给每个机制输出可验证的取证收据，区分支持、反证、未检查、证据不足、不适用。
  收据保留范围、事实族、覆盖、预算、缺口和作用域身份；格式沿用既有验证契约。
  收据缺失不能变充分检查，另一机制成立不能反证当前机制。

业务参考：`src/perfsage/analysis/` 的 pipeline、rules、verdict_projection、
explanations、mechanisms、state_mix、paired、startup_explanations，以及 startup
的 attribution／dependencies／segments／wait_analysis／observations／result。
复用 frame／mechanism／supplementary／scenario 等已迁移 numeric kernel，不复制规则。

## 边界和协作

Agent 1 提供事实与范围，Agent 3 提供操作、比较、深查和代表计划。Agent 3 的追加
取证通过 ScopeQueryPort 实现，查询／调查不经 Python。ScopeEvidence 生命周期必须
覆盖所有原生消费者，不向 durable receipt 输出指针，不转运大型 Trace JSON。

不要修改 Agent 1/3 的模块、共享头文件、Python engine／CLI／workbench 或构建清单。
`analysis_session.cpp` 中现有 ScopePacket 如需提取，由你提供准确迁移需求，主 Agent
统一移动／装配，避免双方重复维护两套调查 packet。
共享 numeric kernel 变更先交主 Agent 协调文件归属。规则、阈值、取证范围、预算、
缓存版本、原首根因及冻结输出不得随结构迁移改变。

LLM 仍只保留受控扩展口；不执行模型代码。候选不能覆盖确定性结果、重复追加或
进入已确认影响；不要把新增实际模型接入扩展成此次迁移的另一个项目。

## 交付和验收材料

先回报接口缺项，再实现。编写集中验收测试，覆盖旧根因全部分支、完整详情对照、
多贡献区间、联合线程、生命周期、缺证、预算、取消、Binder 父节点、Running
阈值、机制并存和真实反证、启动、差异根因及补充解释不覆盖首根因。
按用户要求，模块齐备前不自行开展全仓／真实数据行为验收；可做必要编译检查。

列明改动文件、实际原生入口和输出字段、测试、准确构建文件名及未完成项。
不能用 Python 回调、假 coverage=true、固定 supported、空收据或静默回退交付。
