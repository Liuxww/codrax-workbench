# 任务 3：原生续查、预算与前沿恢复

> 本次有效分工：必须同时遵守 [接口冻结](native-parallel-contract.md)。与旧任务文档冲突
> 时以本文件和接口冻结为准。只修改下列所属文件；共享头、控制器、Python、构建清单
> 与公共文档由主 Agent 维护。不要启动子 Agent、提交代码或运行构建/测试。


先读 [总分工](native-parallel-index.md)，用户自行安排 Agent；不启动子 Agent。

## 独占文件

native/analysis_dependencies.cpp/.h；实现 native/unit_continuation.cpp；unit_continuation.h 已由主 Agent 冻结，只读。
native/trace_engine.cpp/.h 仅修改等待图/SleepExecution 的续查接口和直接实现，不改
其他数值规则。不要改任务 2 的 unit_investigation、证据/结论投影或主控制器/Python。

## 必须完成

现有 perfsage_wait_graph_query 可消费 seen/frontier，但完整 SleepExecution 调查仍
会从头开始；仅保留 remaining_nodes 与 eligible_observation_ids 并未完成续查。

- 对照旧 deep-query/continuation 和 continue_investigation：持久化/恢复真正访问集合、
  frontier、节点/边、各贡献区间、已完成结果及质量缺口；精确恢复而不是重新遍历
  再从剩余预算扣费。不能用包围区间代替不连续 blocker 贡献区间。
- 续查输入来自 resolved_policy._native_execution，形状见 integration-io：
  continuation={previous:<上次 continuation>,completed_analysis:<旧完整结果>}，
  continuation_request={additional_nodes,observation_ids,generation}。预算收据由
  当前单元 budget_state 提供。实现 unit_continuation.h 已声明的适配器，明确
  参数和返回值；不要求它遍历任意旧 JSON 自己猜恢复状态。
- grant 必须绑定原请求/事实/范围/观测/代际，一次授权只消费一次；同参数崩溃重试
  不重复授予。未选观测与有效旧结论保留，新代际不串用；没有前沿不能伪造可续查。
- 重放、取消、晚到、耗尽、最大深度、循环、部分事实缺失与同 TID 生命周期语义
  保持；预算耗尽仍未知，不把整个调查 ready 当每条机制完整。
- 内部使用紧凑 typed 列，持久化只放恢复必需派生数据，不存指针、不把 Trace 全集
  序列化到续查收据。复用同代原生索引，取消不能发布半初始化来源。
- 不改旧 ABI 含义；需要新增 SleepExecution 字段时提供独立版本/接口或保持原
  调用兼容的 C++ 窄入口，准确列出主构建/绑定需要的声明。

## 交付

新增恢复与不中断执行等价、两次增量、相同 grant 重试、预算耗尽、取消恢复、
部分结果保留、事实变更拒绝、歧义生命周期行为测试源码；现在不运行测试/构建。
写 native-parallel-3-delivery.md，给任务 2 一段使用冻结接口的调用示例，注明每个恢复
字段的生产者/消费者及旧 oracle 对照位置；不能把从头重跑称作恢复。


## 文件和交付隔离（本次有效约束）

只新增自己的 `tests/test_native_parallel_3_*.py`、`tests/native_parallel_3_*.cpp`
及 `tests/fixtures/native_parallel/3/` 合成样例；不要修改已有共享测试、真实 Trace、
私人配置、冻结 baseline、其他任务的 delivery 或维护记录。

交付仅写 `docs/agent-tasks/native-parallel-3-delivery.md`，必须包含：

- 修改/新增的精确文件清单、实现的行为、未实现功能（不能用“待验收”代替未实现）。
- 使用/实现的冻结接口、字段例子、错误/未知/预算/取消语义、interface_requests（如有）。
- 新测试和 fixture 清单、建议主 Agent 运行的命令；明确本阶段尚未构建或执行测试。
- 完成后停止修改所属文件，等待主 Agent 统一集成。不要擅自扩大文件归属。
