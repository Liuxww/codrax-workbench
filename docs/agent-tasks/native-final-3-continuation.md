# 任务 3：原生续查、预算与前沿恢复

先读 [总分工](native-final-integration-index.md)，用户自行安排 Agent；不启动子 Agent。

## 独占文件

native/analysis_dependencies.cpp/.h；可新增 native/unit_continuation.cpp/.h。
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
  当前单元 budget_state 提供。给任务 2 提供 unit_continuation.h 中的适配器，明确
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
写 native-final-3-delivery.md，给任务 2 一段可直接采用的调用示例，注明每个恢复
字段的生产者/消费者及旧 oracle 对照位置；不能把从头重跑称作恢复。
