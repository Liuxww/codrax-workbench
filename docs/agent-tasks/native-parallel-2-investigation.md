# 任务 2：共用调查、约束与完整 finding

> 本次有效分工：必须同时遵守 [接口冻结](native-parallel-contract.md)。与旧任务文档冲突
> 时以本文件和接口冻结为准。只修改下列所属文件；共享头、控制器、Python、构建清单
> 与公共文档由主 Agent 维护。不要启动子 Agent、提交代码或运行构建/测试。


先读 [总分工](native-parallel-index.md)，本任务不启动子 Agent、不运行测试。

## 独占文件

native/unit_investigation.cpp/.h、unit_verdict_projection.cpp/.h、unit_finding_projection.h、
analysis_evidence.cpp/.h。不改 analysis_dependencies/trace_engine（任务 3）、
unit_scopes/fact_store（任务 1）、人口比较（任务 4）和共享控制器。

## 必须完成

- investigate_scopes 收到的是解析后的扁平调查策略，不再整个 config。
  `_constraints` 保留 allowed_thread_ids/exclude_mechanisms；`_query_budget` 为现有
  budgets（max_investigation_nodes/max_wakeup_depth）及 sleep_wakeup_min_duration_us。
  区分帧规则限制与原查询预算，不能两者全用硬编码 256/8。窗口/启动阈值解析由主控制器完成。
- 真正接入线程/机制约束，包含递归子调查的原语义。未知调度、生命周期歧义、部分
  覆盖不能产充分检查或假支持。print C/S/F 不作为栈工作；Binder transport 用父节点。
- 完成普通/联合/差异/启动分段共用规则及完整输出，保留第一条结论、名称、顺序、
  reason、候选影响、详细函数/锁/IO/等待/网络/GC/场景与调度切换。postAndWait
  使用责任替换，不把主线程 Sleep 和 RenderThread 工作相加；帧展示边界不变。
- 相对根因与绝对 validation_hypotheses 分别计算，不能直接复制相对结果。
  当前 joint 关联后取消 paired 的分支是待补实现，不是合法收尾。
- 完整 finding 与 result 的计算数据：观察身份、source/trace/side/metric/scope，
  selection/investigation_plan/depth，原生事实生成的 functions/resource_context/
  frame_timeline/frame_trace_window、等待链及递归明细，decision_ids、真正的决策
  审计决策事实、优化候选和来源状态。纯 JSON 包装、报告字段名称映射与任务图由主
  Agent 在 Python 装配；不要把 hypotheses 数组冒充全局 decisions。
- 查询提供有覆盖凭据的资源测量给任务 4（频率/限频/竞态线程/中断等原摘要）。
  必须使用接口冻结中 ScopeEvidence.metadata.resource_measurements 的精确结构交接，
  只含标量/有界汇总和 requested/known/unknown/complete；不放原始事件全集。交付
  列明准确键、单位、缺失值，任务 4 不得缺值补 0；共享 typed 扩展由主 Agent 接入。
- 机制取证收据必须含机制精确签名、覆盖、实际检查事实族、预算/缺口；不因另一机制
  成立反证当前机制。浅测量不等于机制检查，正常反例不得变成 jank 或确认影响。

## 新证据的共用入口

在 unit_investigation.h 实现窄函数：

```cpp
InvestigationResults investigate_requested_scopes(
    const SourceSet&, const ScopePlan& original_plan,
    const EvidenceSet&, const ComparisonPlan&, ScopeQueryPort&,
    const Value& resolved_policy, Value& budget_state,
    const std::vector<ScopeRequest>& new_requests, const ControlView&);
```

它只调查 new_requests，复用 investigate_scopes 及既有规则；与原计划同身份的已有
根不重复扣预算。追加的 normal_control/history 观测保留请求身份及原范围，查询
profile 不足时明确未检查，不能擅自扩大。主控制器负责合并/迭代，不修改控制器。
等待链首次执行和续查均调用已冻结 unit_continuation.h 的 execute_dependency_investigation；
不得编辑该头文件、analysis_dependencies.* 或 trace_engine.*，不得自己重新授予/清零预算。

## 交付

新增完整 finding、约束/预算、主渲责任、绝对/相对、多机制、深浅正常反例和增量
取证行为测试源码，不执行。写 native-parallel-2-delivery.md，逐项列明生产字段与
原规则映射、资源交接结构、任务 3 的调用点及真实未完成项，不以语法通过代替等价。


## 文件和交付隔离（本次有效约束）

只新增自己的 `tests/test_native_parallel_2_*.py`、`tests/native_parallel_2_*.cpp`
及 `tests/fixtures/native_parallel/2/` 合成样例；不要修改已有共享测试、真实 Trace、
私人配置、冻结 baseline、其他任务的 delivery 或维护记录。

交付仅写 `docs/agent-tasks/native-parallel-2-delivery.md`，必须包含：

- 修改/新增的精确文件清单、实现的行为、未实现功能（不能用“待验收”代替未实现）。
- 使用/实现的冻结接口、字段例子、错误/未知/预算/取消语义、interface_requests（如有）。
- 新测试和 fixture 清单、建议主 Agent 运行的命令；明确本阶段尚未构建或执行测试。
- 完成后停止修改所属文件，等待主 Agent 统一集成。不要擅自扩大文件归属。
