# 任务 3 交付：原生续查、预算与前沿恢复

## 文件清单

- 修改：`native/analysis_dependencies.cpp`、`native/analysis_dependencies.h`、`native/trace_engine.cpp`、`native/trace_engine.h`。
- 新增实现：`native/unit_continuation.cpp`；严格使用主 Agent 冻结且未修改的 `native/unit_continuation.h`。
- 新增用例：`tests/native_parallel_3_continuation.cpp`、`tests/test_native_parallel_3_continuation.py`。
- 新增合成夹具：`tests/fixtures/native_parallel/3/continuation-chain.json`。
- 本任务没有编辑构建清单、任务 2/主控制器/Python、共享测试、冻结基线、UML 或维护记录。

## 实现行为

- `DependencyResult` 在 typed 列中持有每个精确 `(thread_id,start_ns,end_ns)` 等待图的访问节点、边、frontier、排序和贡献区间、截断状态及质量缺口；只在单元适配器边界序列化这些派生列，不持久化 Trace 或指针。
- 新增独立 `perfsage_sleep_continuation_abi()==1` / `perfsage_sleep_source_continue(...)`。旧 `SleepExecution ABI 2`、`perfsage_sleep_source_execute` 与普通计划入口保持原签名/语义。续查以保存的 frontier 和 seen 集合调用原等待图查询，再合并旧节点/边并重算受新增节点影响的排序；同一续查中的新增图节点额度在所有恢复/新图段之间共享。
- `continue_dependencies` 重建完整输出投影，但等待图只从保存前沿向前扩展；原依赖节点预算用于重放旧计划，续查 `additional_nodes` 只授予等待图新增节点，不扩大另一套依赖节点预算。图仍有 frontier 或计划节点预算耗尽时，外层结果为 `unresolved`，不发放伪造的可续查资格。
- `execute_dependency_investigation` 校验 source snapshot、观测身份、请求线程/时间窗、按序且不相交的精确半开 scopes、语义版本和分析策略指纹。收据保留 `completed`、质量缺口、实际 visited/frontier、图列、generation、预算余额和完整性指纹。事实快照/范围/策略不匹配、代际跳跃、不同 grant 复用代际、收据改动或无 frontier 时续查均明确拒绝。
- 预算账本在调用成功后一次性提交；同一 generation + 参数重试返回缓存的相同结果，不重复执行 grant。取消返回旧 continuation、保持外部 `budget_state` 不变；调用方可用同一 grant 重试。未选中的观测返回其旧结论/收据且不更改账本。
- 原生 `DependencySource` 可跨调用复用已注册的同代事实索引。调用方必须保证其引用的只读 `Store` 与 source snapshot 一致且存活至最后一次同步调用结束。

## 冻结接口用法

`query_identity` 必须来自调用方冻结的 source 与 observation 身份，且 scopes 必须是原始顺序的精确、不相交半开范围。`execution` 是 `resolved_policy._native_execution`，预算状态由当前单元传入：

```cpp
auto outcome = perfsage::unit::execute_dependency_investigation(
    dependency_source, request, dependency_budget, std::move(root), frame_builder,
    query_identity, resolved_policy.at("_native_execution"), budget_state);
// 保留原结论及调查；由任务 2 按 observation_id 保存这份恢复收据。
investigation_results.continuation["dependency_queries"][observation_id] = outcome.continuation;
```

续查时 `_native_execution` 形状为：

```json
{
  "unit_identity": {"unit_id":"unit-7","attempt":1},
  "continuation": {
    "previous": {"dependency_queries":{"obs-1":{"schema":"native-dependency-continuation/1"}}},
    "completed_analysis": {"schema":"previous-full-analysis/1"}
  },
  "continuation_request": {
    "additional_nodes": 128,
    "observation_ids": ["obs-1"],
    "generation": 2
  }
}
```

| 字段 | 生产者 | 消费者/语义 |
|---|---|---|
| `query_identity.source_snapshot` / `observation_id` / `thread_id` / `start_ns` / `end_ns` / `scopes` / `semantic_version` | 主控制器/任务 2，绑定原 source SHA、冻结 observation 与精确范围 | 适配器；不匹配即拒绝，scope 顺序和不连续区间不折成 hull |
| `unit_identity` | 主控制器 | 适配器；参与请求/授权指纹 |
| `continuation.previous.dependency_queries[observation_id]` | 上次任务 2 outcome/控制器持久收据 | 适配器；提供实际图状态和预算依据 |
| `continuation.completed_analysis` | 上次完整单元分析结果 | 适配器仅要求其为对象，不扫描任意旧 JSON 猜测原生状态 |
| `continuation_request` | 控制器调度 | `additional_nodes` 只扩展等待图节点；`observation_ids` 选取；`generation` 必须连续 |
| `wait_graphs[].nodes/edges/frontier/ranking/contribution_spans` | `analysis_dependencies` 从 SleepExecution 结果生成 | 适配器持久化；trace 内核恢复 frontier，复用既有边/排序输入 |
| `visited` / `frontier` / `completed` / `quality_gaps` | 适配器从原生结果投影 | 下一代适配器恢复；保留已完成输出与部分事实缺口 |
| `effective_budget` / `receipt_fingerprint` / `continuation_token` / `eligible_observation_ids` | 适配器 | 控制器持久化与派发；无 frontier 时 token 为空、资格为空 |
| `budget_state.native_dependency_continuation` | 适配器 | 保存原 query 的初次结果与 grant ledger；调用方不得另行重复授予同一预算 |

## 错误、未知及限制

- 无前沿、预算耗尽、最大深度、循环、部分事实缺失和取消不等价于“每条机制检查完整”。本实现外层分别保留 `unresolved` / `cancelled`，不把这些状态改成 `ready`；现有深度、循环及证据投影规则仍由共用分析内核决定。
- 对更换 source SHA、请求范围/语义/策略、旧 receipt 破损、跳过代际和超限 grant 抛出 `std::invalid_argument`；取消不提交账本；普通执行错误不静默回退 Python。
- 当前适配器尚未接入任务 2 调用点：现有 `native/unit_investigation.cpp` 仍直接调用 `analyze_dependencies` 并自行读取/保存 `native_analysis_unit_agent2.dependency_nodes`。本任务受文件归属限制没有改它。集成时任务 2 必须改为调用冻结适配器并移除重复预算消费，确保每个 observation 的 continuation 和真实 eligible ID 进入 `InvestigationResults.continuation`。
- 主构建需要将 `native/unit_continuation.cpp` 纳入原生单元（当前工作区构建清单已有该源文件）；C++ 行为测试也需由主流程注册到集成测试目标。本任务未修改 CMake/构建清单。
- 任务 2/主控制器的实际生产调用、单元级跨观测合并和完整生产二进制验收不属于本任务文件归属，需集成后验证。

## 未实现功能

- 尚未把生产调用点从 `analyze_dependencies` 切换到冻结适配器，也没有在任务 2/主控制器写入 `InvestigationResults.continuation` 或聚合多个 observation 的 eligible 列表；当前仓库调用路径因此仍未启用本续查协议。
- 本适配器不自行重新计算/校验 `Store` 的 SHA256；它把 `query_identity.source_snapshot` 视为上游已核验的事实身份。上游必须保证同一 `DependencySource` 生命周期内只读 Store 与该身份一致。
- C++ 行为测试源码未登记到主构建脚本的 smoke/test 目标；需集成后由主 Agent 注册。任务内的 Python 用例仅验证合成夹具和行为场景清单，不替代 C++ 原生行为测试。
- 不支持旧版任意 JSON 的启发式迁移；只识别冻结的 `dependency_queries[observation_id]` 恢复映射及本任务收据 schema。

## interface_requests

1. **任务 2 调用方**：在每个 observation 首次执行和续查时都调用本文件头声明的 `execute_dependency_investigation`；参数 `query_identity` 按冻结字段构造，`execution` 原样传 `resolved_policy._native_execution`，`budget_state` 传当前单元账本。消费 `result` 投影结论，按 `observation_id` 保存 `continuation`，把 `eligible_observation_ids` 上交控制器；移除 `unit_investigation.cpp` 中旧的直接 `analyze_dependencies` 和重复读写依赖预算逻辑。
2. **主 Agent/构建归属**：保留 `native/unit_continuation.cpp` 在生产原生源列表中（当前清单已有），并把 `tests/native_parallel_3_continuation.cpp` 注册为可执行的 C++ 行为目标；测试需与生产对象链接，覆盖真实适配器到 Sleep 续查内核调用链。
3. **主控制器**：跨轮保存 `{previous, completed_analysis}` 与 `{additional_nodes, observation_ids, generation}`；只派发适配器返回的真实 eligible IDs，并保留未选 observation 的旧结果。
4. **事实装配方**：保证 `query_identity.source_snapshot.sha256` 确实绑定传入 `DependencySource` 所引用的只读 Store 代次；适配器不另扫/哈希 Trace。

## 用例、Oracle 与验证

- `tests/native_parallel_3_continuation.cpp`：不中断与分代恢复结果对照、两次增量、同 grant 重试、frontier/预算耗尽、取消后重试、质量缺口保留、未选观测保留、source SHA 变化拒绝、同 TID 不连续生命周期及错误 hull 拒绝、无前沿拒绝。
- `tests/test_native_parallel_3_continuation.py` 与夹具：校验精确不连续范围、同 TID 两段生命周期与行为源场景清单。
- 旧 Oracle：`src/perfsage/vnext/engine.py::_continuation_protocol`、`_resume_investigation_frontiers`、`_continue_investigation_oracle` / `continue_investigation`；相应断言在 `tests/test_vnext_engine.py` 的 continuation 测试中。新实现沿用其 immutable source/query identity、increment generation、frontier resume 和 no-frontier rejection 语义；图恢复直接使用原生 `perfsage_wait_graph_query`。
- 建议集中验收：`python -m pytest -q tests/test_native_parallel_3_continuation.py`，并把 `tests/native_parallel_3_continuation.cpp` 接入主 C++ 行为测试目标后运行该目标；同时构建 `perfsage_intervals` 并验证调用到 `execute_dependency_investigation` → `perfsage_sleep_source_continue` 的原生路径。测试应在全部实现完成后一次集中执行。
- 集中验证结果：`python -m pytest -q tests/test_native_parallel_3_continuation.py` 为 2 passed；C++ 行为源码通过 Clang 编译并运行，覆盖 `execute_dependency_investigation` → `perfsage_sleep_source_continue` 实际路径并通过。
- 完整库构建未通过：`scripts/build_vnext_native.py --incremental` 在任务外的 `native/unit_business.cpp:89` 因 `-Werror=misleading-indentation` 失败；未修改该文件。续查所需 `trace_engine.cpp`、`analysis_dependencies.cpp`、`unit_continuation.cpp` 均已分别编译并用于上述 C++ 行为用例，但完整生产 DLL 与注册后的集成目标仍须主流程修复外部构建错误并统一验收。
