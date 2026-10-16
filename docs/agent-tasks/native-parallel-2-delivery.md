# 原生任务 2 交付：调查、约束与完整 finding

## 文件清单

生产实现归属：

- `native/unit_investigation.cpp`：解析冻结的扁平策略和预算；普通、联合、绝对验证、增量范围调查；约束和递归依赖接线；完整 finding、决策/取证收据、优化候选及 Codrax 候选事实。
- `native/unit_investigation.h`：保留 `investigate_requested_scopes` 的冻结声明和窄调用边界。
- `native/unit_verdict_projection.cpp`、`native/unit_verdict_projection.h`：把逐机制和主结论按线程/机制约束、覆盖和检查事实投影为结论及收据。
- `native/unit_finding_projection.h`：把原生调查结果投影进 finding/result 信封，不重新查询或推导结论。
- `native/analysis_evidence.cpp`、`native/analysis_evidence.h`：从只读 Store 生成有界资源摘要与逐字段覆盖。

专属验证材料：

- `tests/native_parallel_2_investigation.cpp`
- `tests/test_native_parallel_2_resource_fixture.py`
- `tests/test_native_parallel_2_investigation_source.py`
- `tests/fixtures/native_parallel/2/resource_measurements_complete.json`
- `tests/fixtures/native_parallel/2/resource_measurements_unavailable.json`

交付文档：`docs/agent-tasks/native-parallel-2-delivery.md`。未改共享控制器、Python、公共内核、构建清单、冻结基线或其他任务文件；没有新增 `interface_requests`。

## 调查与冻结接口

`investigate_scopes` 接收解析后的 `analysis_policy`。它只读取 `_constraints`、`_query_budget`、`_native_execution` 和既有帧策略，不把完整配置当作策略，也不把帧阈值当查询预算。`_query_budget` 必须含精确的 `max_investigation_nodes`、`max_wakeup_depth`、`sleep_wakeup_min_duration_us`；只对完整显式旧 C++ 三字段调用者保留兼容解析，不隐式采用 256/8。

线程白名单和机制排除落实到根结论、逐机制决策、取证收据和递归 blocker frame。未检查的机制收据为 `status="not_checked"`，检查事实族为空，并带约束缺口。线程身份歧义、调度覆盖不完整或查询预算缺失不能生成充分支持。依赖图只经冻结的 `execute_dependency_investigation` 执行，query identity 包含 `source_snapshot`、`observation_id`、`thread_id`、精确有序半开 `scopes` 和 `semantic_version="deep-query/1"`；真实续查收据按 observation ID 放入 `InvestigationResults.continuation.dependency_queries`，真实 eligible IDs 单独返回。

普通帧及联合 postAndWait 调查保留确定性主结论的原顺序，并把每项机制的决策、签名和取证收据分开输出。RenderThread 工作按 frame responsibility 替换主线程等待归属；目标与 baseline cohort 的联合责任使用同一精确算法重新计算。绝对 `validation_hypotheses` 从非配对证据重新计算，不复制相对 `hypotheses`。Fence/启动范围复用逐范围规则和半开边界；本任务不生成启动或 Fence 的外层聚合报告对象。

`investigate_requested_scopes` 对新增根要求控制器已物化且身份/精确 ranges 一致；不重跑旧根，不在这里二次授予预算。若请求身份含精确 frame identity，沿普通联合调查规则查询该 frame 的责任线程证据；这只服务于同一新增范围的联合责任计算。profile/覆盖不足、来源/物化证据缺失时返回 `analysis_status="unassessed"`、未检查收据和显式诊断。请求身份冲突、未知 profile、非法/重叠范围、源 side 不匹配及缺失历史 revision 会抛出输入错误；取消继续按原生取消异常传播。normal control/history 不进入 target jank/确认影响，候选影响清零，且不会生成优化候选。

## Finding/result 字段

原始字段继续由原生 frame kernel 产生；任务 2 追加身份和上下文，不重命名或重排第一条根因：

- 身份与范围：`observation_id`、`source_id`、`trace_id`、`side`、`metric_id`、`metric_kind`、`count`、`scope`、`thread_id`、`start_ns`、`end_ns`、`selection`、`investigation_plan`、`analysis_purpose`、`analysis_depth`、`query_profile`。
- 计算证据：`functions`、`resource_context`、`frame_timeline`、`frame_trace_window`、`wait_chain`、`frame_responsibility`、`frame_components`、`validation_hypotheses`、`decision_ids`、`source_status`、`continuation`。
- 全局 `decisions` 保持独立记录，带稳定 ID、观察/源身份和 `decision_audit`（outcome、reason、实际检查事实族、coverage、budget、gaps、signature）。`explanation_receipts` 按 mechanism/thread 保留精确 `signature_key`、`checked_fact_families`、coverage、budget 和 gaps；不得由另一机制的支持推导当前机制支持。

`unit_finding_projection.h` 将这些已算数据放入 `finding.result`；hypotheses 顺序原样保留，且不会把 hypotheses 冒充全局 decisions。

## 资源测量交接

`ScopeEvidence.metadata.resource_measurements` 使用 `native-resource-measurements/1`，只有 `schema`、`summary`、`coverage`。summary 精确键为：

- `median_cpu_frequency`、`median_cpu_max_limit`：沿源 Trace CPU 频率事实的数值单位（通常为 kHz）；不换算单位。
- `competing_running_ns`、`interrupt_ns`、`cpu_idle_ns`、`io_duration_ns`：时长 ns；前三个映射的键分别是线程名/线程 ID、IRQ family+vector、CPU 标识。
- `blocked_callers`：调用者到阻塞事实条数的映射；`binder_pair_count`：Binder 对数。

`coverage` 对每个 summary 键分别给出 `status`（`complete`/`partial`/`unavailable`）、`requested_ns`、`known_ns`、`unknown_ns`、`complete`、`evidence_refs`。缺失数值用 null；摘要为空映射时也必须读取其 coverage，不能据此推断零。未覆盖的时长不能补零，也不复制原始事件行。完整性由相应 Store fact-family coverage 和实际范围共同决定；IO 仅使用一个完整来源族（IO intervals、file IO 或 BIO latency），不会叠加重复来源。

## Codrax 候选审计

`InvestigationResults.model_candidates` 产生 `codrax-candidate-facts/1`，包含 `status`、`policy_version="single-frame-delegation-eligibility/1"`、仅有 `max_deterministic_explained_ratio` 和 `min_residual_duration_ms` 的策略、`source_readiness="requires_source_validation"` 及 target-jank 记录。每条记录有 `observation_id`、`source_id`、`metric_id`、`count`、`start_ns`、`end_ns`、`thread_id` 和 `audit`。audit 保留 eligibility reason、所需解释 ns、去重后确定性影响 ns、6 位 ratio、剩余 ns，以及 `local_evidence_complete`/`local_coverage_gap`。覆盖缺口说明可以保留在 audit 中，但按现有 Python 语义不单独取消 specialist eligibility。

候选阈值校验沿 `codrax_runner.delegation_candidate_facts` 约定；候选 JSON compact UTF-8 超过 7 MiB 时变为 `status="unavailable"`、`records=null`、`reason="candidate_metadata_limit"`。`enabled=false` 不省略候选审计；此路径不调模型，也不修改确定性根因。

## 测试、边界与验收

合成资源 fixture 分别覆盖完整和不可用状态；C++ 行为源码覆盖资源 coverage、线程/机制约束、预算缺失、相对/绝对结果、多机制、Fence/启动范围、增量深浅查询及身份、联合 cohort responsibility、模型关闭时仍保留候选审计。Python fixture 测试核对 schema、summary 键、单位样例和 unknown 保留；source test 确认 C++ 行为场景仍在 harness 中。

建议集中验收命令：

```powershell
python -m pytest tests/test_native_parallel_2_resource_fixture.py tests/test_native_parallel_2_investigation_source.py
cmake --build <configured-build-dir> --config Release --target perfsage_intervals
```

集中验收结果：

- `python -m pytest tests/test_native_parallel_2_resource_fixture.py tests/test_native_parallel_2_investigation_source.py`：3 项通过。
- MSVC 19.51 按 `/std:c++17 /utf-8 /O2 /DNDEBUG /W4 /WX` 编译 `analysis_evidence.cpp`、`unit_investigation.cpp`、`unit_verdict_projection.cpp` 和 `tests/native_parallel_2_investigation.cpp`：均编译通过。
- 完整 native 库及行为 harness 尚未链接/运行。标准 CMake ABI 探测在 MSVC 上无进展；绕过探测后 CMake 配置成功，但 Release 库构建在产生首个目标文件后长时间没有后续进展，已停止。CMake 注册仍由主 Agent 所有，本任务未修改构建清单。

因此 Python/source 验收和任务源文件编译已通过；真实 native 调用路径的链接与 C++ 行为执行仍待在可完成原生构建的环境中验收。

已知边界：任务 2 提供逐范围调查、候选及计算证据，不生成 `startup-preview-1`、Fence/启动总体统计、HTML、task graph 或运行发布对象；这些属于冻结契约指定的主控制器/人口投影职责。资源摘要仅能证明 Store 标注为可用且覆盖完整的事实族，其他族保持 partial/unavailable。未改变 CMake 注册和共享 typed 扩展。
