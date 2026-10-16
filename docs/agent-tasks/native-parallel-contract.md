# 四任务并行接口冻结

日期：2026-10-16。与 native-parallel-index.md 配套。以下是待交付接口，不表示实现完成。
如旧 native-final/native-completion 文档与本文件冲突，以本次四任务分工和本接口为准。
业务行为仍以 AGENTS.md 和未修改的旧实现/冻结输出为准。

## 公共接口及所有权

- 主 Agent 独占 native/analysis_unit_contract.h、unit_continuation.h、unit_json.*、
  unit_business.*、analysis_unit.cpp 以及构建/安装、Python 入口与架构图。
- 任务 1 可扩充 fact_store.h 的只读访问器；不得删除或改变现有签名、布局和含义。
- 任务 2 可扩充 unit_investigation.h；现有函数和本次已声明的新增入口保持兼容。
- 任务 3 可扩充 analysis_dependencies.h、trace_engine.h；保留旧调用签名/ABI，
  新续查调用优先走主 Agent 已冻结的 unit_continuation.h。
- 任务 4 可扩充 unit_operations.h；不得修改任何其他任务的头文件。
- 需要跨任务字段时先写自己 delivery 中的 interface_requests，注明生产者、消费者、
  精确形状、单位、未知值、所有权与理由；主 Agent 统一改共享头。不得私加平行共享类型。

## 1 → 2/4：同代事实与范围

复用 SourceSet/ScopePlan/FrameDirectory。Store 为只读 borrowed view，其 owner 覆盖
所有消费者；精确范围为半开 ns。ScopeDescriptor.observation 保留原指标/窗口/启动
里程碑。主控制器绑定指标 observation_id，任务 1 不再生成另一组观测身份。

source descriptor 的 source_id/sha256/side/clock_alignment 和业务 execution 身份保留。
正常/未测帧不可因问题操作或异常白名单被丢弃。采集事件族不可用、可用但测得零、
事件截断和解析失败必须可区分，下游不能仅凭 count=0 判定正常。

## 主 → 2：策略与预算

investigate_scopes 的 policy 是解析后的 analysis_policy。普通帧不把 thresholds
全部合入；窗口/启动沿旧策略合入非空 thresholds。补充冻结字段：

- `_constraints`：allowed_thread_ids / exclude_mechanisms 等原约束。
- `_query_budget`：原 budgets，含 max_investigation_nodes/max_wakeup_depth；
  sleep_wakeup_min_duration_us 取原 thresholds。查询预算和帧规则限制分开。
- `_native_execution`：unit_identity、continuation、continuation_request。

禁止直接把整个 config 当作扁平 policy，或通过默认 256/8 掩盖用户预算。

## 2 → 4：资源原始测量

使用现有 ScopeEvidence.metadata 的有界字段 resource_measurements，不改共享结构。
固定外形如下（示例值不是缺省值）：

```json
{
  "schema":"native-resource-measurements/1",
  "summary":{
    "median_cpu_frequency":null,"median_cpu_max_limit":null,
    "competing_running_ns":{},"interrupt_ns":{},"cpu_idle_ns":{},
    "io_duration_ns":null,"blocked_callers":{},"binder_pair_count":null
  },
  "coverage":{
    "median_cpu_frequency":{
      "status":"unavailable","requested_ns":100,"known_ns":0,
      "unknown_ns":100,"complete":false,"evidence_refs":[]
    }
  }
}
```

summary 键沿 analysis/paired_facts.py 的 _resource_summary，单位与旧接口一致。
coverage 必须为每个 summary 字段单独提供；无事件/没采集/部分覆盖不能混为零。
映射只放旧流程所需汇总，不复制事件全集；没有新的人为 Top N 截断。
任务 2 生产测量与覆盖；任务 4 计算资源差异及比较资格，不重新查询/计算这些摘要。

## 2 ↔ 3：依赖执行与续查

调用 native/unit_continuation.h 已声明的 execute_dependency_investigation。任务 3
只实现 native/unit_continuation.cpp 与其拥有的依赖/Sleep 模块；不得修改冻结头。

query_identity 固定为：

```json
{
  "source_snapshot":{"source_id":"...","sha256":"..."},
  "observation_id":"...","thread_id":10,"start_ns":100,"end_ns":200,
  "scopes":[{"thread_id":10,"start_ns":100,"end_ns":200}],
  "semantic_version":"deep-query/1"
}
```

exact scopes 的顺序/半开含义保留，不能换成包围区间。execution 为上述
`_native_execution`，continuation={previous:<上次 continuation>,completed_analysis:<旧结果>}，
continuation_request={additional_nodes,observation_ids,generation}。

任务 3 独占持久预算消费和 grant 幂等：首次执行及续查均经适配器；结果的
DependencyExecutionResult.result 是原结论/调查，continuation 是该 query_identity 的
恢复收据（schema/query_identity/generation/effective_budget/visited/frontier/completed
等真实状态）。任务 2 将它按 observation_id 放入 InvestigationResults.continuation
的 dependency_queries 映射，并输出真实 eligible_observation_ids；不得另授预算。
主 Agent 持久化、筛选单元、owner/attempt 栅栏和整任务恢复，不参与图遍历。

## 4 → 主 → 2：新证据调查

任务 4 用 PopulationOutput.next_requests 请求证据。ScopeRequest.identity 固定含
observation_id、purpose、side、metric_kind；purpose 为 normal_control、history_review
或原既有目的，历史另含 historical_revision_id。profile 必须真实反映需要的事实族。

主控制器先物化请求，再调用 unit_investigation.h 已声明的
investigate_requested_scopes；任务 2 复用共用规则，仅调查新范围。已有根、依赖预算
不重跑。返回 finding.scope_identity 与 receipt.scope 必须保留请求身份，便于任务 4
纳入验证；不能把新增反例/历史样本计入 target_jank_frames 或确认影响全集。
浅测量不足则返回未检查，不因为调用成功就生成完整机制检查。

## 计算与业务装配

任务 1/2/4 需要提供 Fence/启动的真实计算信息：模式选择、边界/里程碑、单长帧或
多短帧决策、各段根因、有效证据和解释覆盖、跨来源对比/统计。它们不负责生成
startup-preview-1 外层、HTML、task graph、文件路径或工作台状态对象。

主 Agent 在 Python 组装这些业务形状。计算字段缺失必须报缺口，不调用旧 Python
找帧/根因/统计函数补算。LLM 调用仍由受控 Python 编排，候选不覆盖确定性结果。

## 测试与交付文件隔离

每任务只新增自己的 tests/test_native_parallel_N_*.py、tests/native_parallel_N_*.cpp
及 tests/fixtures/native_parallel/N/ 合成数据，不改其他任务测试和冻结基线。
主 Agent 持有既有共享测试及构建注册。现在只编写，不运行构建/测试/基准。
交付文档仅写 docs/agent-tasks/native-parallel-N-delivery.md，不共同编辑维护记录。
完成后停止修改所属文件，交由主 Agent 锁定源码代际、集成与集中验收。

## 主控制器接线补充（2026-10-16，同一协议的具体落点）

主控制器已调用 investigate_requested_scopes：初始比较请求和各轮新增请求物化后
进入此函数，原始根只调查一次。新增 finding/decision/receipt 按身份去重，同一身份
返回不同内容会报冲突，不静默替换首结论。追加根应保留 scope_identity 的请求来源，
不能伪装成 original_plan 的另一个 ordinal。主控制器不再次对新增范围套原始帧信封。

主控制器为所有模式保存 sources/metrics/decisions/optimizations 和 execution_status。
普通 trace 的根在 findings；窗口/启动的逐范围根在 scope_findings，避免与启动
跨执行 findings 名称冲突。execution_status 表示来源与执行完成度，不是解释充分度。
外部 execution request 的 kind=trace/fence-gap/startup 不变。

Python native_result_projection 现在消费以下计算形状：

- 普通 trace：原 groups/coverage/validation/impact/ledgers、完整 findings 和真正的
  decisions records，主 Agent 添加 engine/report_contract 与 task_graph。
- Fence：window_calculations 数组（也接受已有 windows）；每项含 row 或原 window，
  以及原已计算 status/conclusion/frame_decision/details/findings/观测/覆盖等字段。
  所有冻结输入行都必须有结果，包括失败/未关联/区间外；Python 只恢复输入行和顺序。
- 启动：startup_calculations 对象，含 status=PASS/PARTIAL/FAIL、startups、applications、
  findings、errors、execution_summary={startup_count,finding_count,cache_hits}。
  有 Excel 时 windows 保留 row/window 与 matched/application_unresolved/skipped_invalid
  等原匹配结果；Python 不从列表长度补统计、不做启动发现。

### 历史复查持久化（任务 4 → 主 Agent）

显式历史快照由主 Agent 冻结在 native-history-input.json，单元和归并输入仍用
manifest.selected_history。续查复用这份快照，不查询最新修订。
history_reviews 在原 selected-history-review/1 外增加 persistence_requests 数组：

```json
{"request_id":"...","revision_id":"...","dataset_id":"本次 run_id",
 "context":{},"status":"insufficient","payload":{}}
```

每项完整包含上述六键；context/payload 仍满足原 review 契约。仅对本次显式选择的
revision_id 保存。Python Catalog 保留事务、幂等、旧修订/归并后的 stale 和完整性
防线，不运行 Trace 查询或机制判断；报告保留原生结论，并附 persistence_receipts。
取消/预算耗尽等按旧规则可重试的临时收据不要放入 persistence_requests。

### 模型候选与人口基数（任务 2 → 主 Agent）

共享 InvestigationResults 已增加 model_candidates（有界 Value，对象，空表示未提供）。
任务 2 对照 codrax_runner.delegation_candidate_facts/_delegation_eligibility 在 C++
产生 codrax-candidate-facts/1，包含原 audit/eligibility、coverage gap、解释残差和
policy version；不要调用模型，也不要把模型候选写入确定性根因。
解析策略中的 _model_candidate_policy 是冻结 codrax 配置，enabled=false 不代表可以
省略候选事实，因为外层模型调度另行进行。主控制器将此值存入 receipt.payload.candidate_facts。

主 Agent 的 unit_business.model_population 从真实 sources/metrics 计算旧
codrax-investigation-population/1，写 receipt.payload.model_population。任务 4 不再
独立产生第二套基数；如原人口字段已有生产者，值不同会明确冲突。

运行时只传输这些原生提供的有界摘要，独立对象 schema 为 codrax-native-population/1
和 codrax-native-candidates/1，均核对所属 outcome、源身份、指纹及摘要内容；不再
把原生 outcome 当 case-checkpoint 读取。缺少摘要保持 not_recorded，不推断为测得零。
