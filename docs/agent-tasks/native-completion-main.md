# 主 Agent：整单元控制器与生产接线

用户将 Agent 1/2/3 分别分配给事实范围、查询调查、比较统计；主 Agent 不自行启动
其他子 Agent。主 Agent 持续负责 `docs/native-analysis-completion-plan.md` 的总设计，
统一接口和最终交付，不能在接入一个模块后停止为部分集成。

## 文件所有权

主 Agent 独占维护 `native/analysis_unit_contract.h`、新增 `native/analysis_unit.*`、
`native/analysis_session.*`、Python 薄绑定与生产入口、构建和安装清单、doctor、
架构协议和 UML 权威模型。共享 numeric kernel 修改先分配文件归属，再由单人修改。

## 先于并行实现完成

- 共享头文件已提供声明和数据所有权；这是设计契约，不表示已实现可用。
- 为每个入口冻结真实现有请求、结果 schema 和业务输出 fixture，包括普通／Fence／
  Excel／启动／续查／对比；标明哪些字段是纯运行噪声，不能临时扩充忽略列表。
- 盘点每个 config 字段的原处理者与新处理者，尤其 constraints、analysis_policy、
  thresholds、iterative_analysis、startup_analysis、present_fence、预算和模式。
  未被迁移的新路径不能悄悄忽略仍被接收的配置。
- 给三个 Agent 提供必要的本地非私有合成样例、原生接口和 schema 字段说明。

## 原生控制器

校验冻结请求及来源身份，装配模块 1→2→3→2／3 迭代→完整结果。
所有中间调用只在 C++ 内部。预算扣减／恢复身份按现行约定，完成顺序不改变计划。
实际使用 Agent 2 的查询索引与 Agent 1 的同代事实，不再保留 ScopePacket 原型中的
重复独立装配路径。提取原型时协调 Agent 2，不能双向复制规则。

外部返回完整 analysis、派生 receipt、continuation 和诊断；结果所有权有独立释放器。
跨单元归并调用 Agent 3 的 `reduce_receipts`，不可在 Python 重新匹配、分组或验证。
外部 LLM／Codrax 只保留既有合法业务编排与追加修订，不作为 C++ 中间规则回调。

## 生产调用链

- 薄绑定只冻结／编码请求、传递取消和读取完整输出；无逐帧查询／规则回调。
- 控制台 `execute_window_task` 的 trace／fence／startup 入口，以及 CLI 的
  run／analyze／resume／run-windows 等支持路径委托共用执行器。
- 替换 `_prepare_case_execution` 和无 case 的单单元路径；保留 acquisition lifecycle、
  worker 槽位、working-set 释放和断点；不再先运行 Python 解析／范围选择。
- `publish_case_receipts`、`publish_derived_run`、续查与 startup/fence 特殊流水线均
  接受新派生协议；Python 只保存和发布，不能因旧数据类构造要求再次计算。
- 历史明确选择、存储和报告渲染保留；需要的匹配／数值计算交原生模块。
- 请求／结果／检查点身份验证、owner/attempt 栅栏、取消和迟到结果保留。缺 ABI
  明确报错；不新增默认静默回退，不用旧任务兼容为由回到旧求解。

## 最终统一交付

三个 Agent 的模块、字段、模式和配置覆盖矩阵全部核实后，统一更新 CMake、
build_native、wheel 原生源码资产和 doctor；构建后集中做完整行为、入口探针、
生命周期、安装态、报告、同批真实数据和规模性能验收。
源哈希、候选库、环境、完整命令、通过／失败／跳过／待真实环境验证分别留证。

集中验收通过后删除无消费者的旧 Python 计算职责，保持合法 Python 输入、调度、
存储和展示模块。删除后再核对调用链和必要回归；不得改冻结 baseline 消除失败。
完整迁移门禁由实际生产接口的行为证明解除，不由新符号存在或 coverage=true 解除。
