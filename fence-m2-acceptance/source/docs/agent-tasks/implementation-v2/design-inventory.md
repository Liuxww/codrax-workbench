# 已有设计与实现盘点

核对日期：2026-10-18。依据为当时工作树中的文档、函数和调用接线，未在本次盘点中构建产品或运行真实数据。工作树包含在途修改，源码存在不等于当前库或部署已具备能力。

范围以[当前五条主线](priority-and-depth.md)为准。下表原业务联动/API/配置/集群/补丁行保留作为历史实现盘点，不是当前实施授权；对应B/T/X/Z/C01/C02/P02不再派发。R10/R11专题设计由U01及R00并发研究包取代；E02锁包试点由E04多类别真实能力交付取代。

## 可复用依据

| 领域／负责人 | 已有设计与代码依据 | 本次确认的边界 | 本轮补齐及任务 |
| --- | --- | --- | --- |
| 总控 A00 | [io-freeze](../sprint-20261018/io-freeze.md)、[ledger](../sprint-20261018/ledger.json) | 已有 I01–I07、角色和共享文件所有权；部分旧协调文字含时间安排 | 沿用台账，细化子任务、取消时间门禁、校准接口；G00 |
| 原生集成 A01 | [当前架构](../../architecture-implementation.md)、[构建](../../native-build.md)、native/analysis_unit_contract.h、analysis_unit.cpp | 正式原生整单元和统一构建存在；不能假定当前脏工作树已通过 | 绑定实际源码构建、分批接线及必要新计算入口；G01、I01 |
| 运行 A02 | vnext/native_execution.py、native_checkpoints.py、run_store.py、run_publication.py | 正式请求、检查点、reduce 和报告交付已有路径；旧说明里的 vnext/native_unit.py 本次未找到 | 以真实函数为准，附加产物与证据传递、取消恢复；N01、N02 |
| 匹配 A03 | native/unit_frame_matching.h、unit_frame_matching.cpp、sequence_matching.cpp；contracts 操作目录／多 Trace 匹配章节 | 已有 match_frame_population、plan_frame_matches、complete_frame_comparisons；已有指标与引用 | 明确当前结果字段映射、歧义和未匹配行为，按例修复；M01、M02 |
| 历史 A04 | vnext/history_snapshots.py、native/unit_comparison.cpp、[07-history](../../architecture-v1/07-history.puml)、contracts 历史章节 | freeze_history 已生成 native-history-input/1；历史选择 UI 不等于通用 HistoryStorePort 已实现 | 在已有快照上比较，冻结可比人口、未知分母及报告读回；H01、H02 |
| 方案 A05 | [OA1/OA2](../../native-optimization-advice.md)、native/unit_optimization_advisor.*、unit_optimization_evidence.* | 两个 project_optimization_advice 重载；repair-proposal/1；candidate/proposed 及 research_level 已实现 | 补充条件表和来源角色一致性，接续在途方案；S01、S02 |
| 批量 A06 | native/unit_optimization_advisor.cpp::optimization_portfolio | 当前按 recipe_id/root_cause_id 分组，proposal_id 去重、source/observation 计数；不加总收益、不证明共同缺陷 | 在保留旧 groups 上增加有明确规则的机会视图、影响覆盖和排序；O01–O03 |
| 报告 A07 | [报告合同](../../frontend-report-contract.md)、static/report.js、vnext/legacy_report_adapter.py、startup_report.py | 只读投影及保存报告存在，建议展示仍有在途修改 | 各新产物统一投影、旧结果兼容、成员追溯；P01、P02 |
| 配置 A08 | workbench/contracts.py、vnext/configuration.py、run_admission.py、工作台配置 UI | 校验及冻结存在；没有完成全配置使用盘点的证据 | 来源优先级、有效值解释和最小表单；C01、C02 |
| 演进 A09 | evolution/pipeline.py、packages.py、runtime.py、[06-code-evolution](../../architecture-v1/06-code-evolution.puml) | stage/evaluate、批准／质量／通道／快照存在；锁机制试点不是通用任意 handler 自动实现 | 执行状态投影、未知 handler 开发交接、冻结快照及恢复；E01–E03 |
| 绘制及共同分析 A10 | [绘制研究](../../architecture-v1/aosp16-drawing-source-study.md)、[流水线设计](../../architecture-v1/render-pipeline-analysis-design.md)、OH/guest 专题 | 多份研究已有源码和缺口；研究覆盖与生产支持不同 | U01/U02覆盖与共同证据，R12实现机制包；不只选一个专题 |
| 启动与响应 A11 | [外部闭环](../../architecture-v1/external-optimization-loop.md)、[执行源码链](../../architecture-v1/public-execution-source-map.md)、native/public_mechanisms.cpp | JIT／AppImage 等部分阶段事实已实现，不能据此推断优化动作；操作范围不等于完整可见响应端点 | R13启动机制包、R14操作响应身份/终点与责任链 |
| 联动 A12 | A00 io-freeze I06 codrax-business-observations/1 | 已有输入设计，未核实导入／关联生产实现 | 保留输入合同，补确定性关联规则、输出、持久化、端点；B01–B03 |
| API A13 | workbench/app.py、contracts.py、A00 I01 | 已有任务创建、状态、动作、报告授权接口 | 薄客户端复用，关联读写路由和一种外部适配；T01、T02 |
| 集群 A14（暂缓） | runtime/contracts.py、work_planner.py、result_assembly.py、coordinator.py；contracts P4 | WorkUnit／ObjectRef／lease、case receipt 汇总存在；不宣称生产已切集群 | 保留已有代码/契约；Z01–Z03不派发，不做新后端绑定 |
| 补丁 A15 | 方案 code_changes；evolution/implementation.py、pipeline.py | implementation.prepare/verify 是私有扩展交接，核心只读且 SDK/loader 未实现；不能冒充应用补丁执行器 | 独立隔离样例补丁计划、验证和收据；X01–X03 |
| 验收 A16 | 现有原生／报告／runtime 测试；[A00 检查单](../sprint-20261018/integration-checklist.md) | 可复用工程用例；测试文件存在不是通过证明 | 以本版语义构造独立期望、候选集成验收；G02、Q01 |
| 知识 A17 | native/unit_optimization_knowledge.*、knowledge/public_mechanism_baseline.json、evolution/applicability.py | Recipe 与知识修订存在，精确版本适用性已有实现 | 固定知识清单、条件和版本映射，接研究增量；K01、K02 |

## 必须保持的已有接口

### 当前新增核对：效率与控制台

- 实际生产执行为 `vnext/native_execution.py → src/perfsage/native_unit.py → native/analysis_unit.cpp`，后者调用unit_sources/unit_investigation/unit_population。不要混淆缺失的 `vnext/native_unit.py` 与存在的根包绑定；analysis_session的migration_validation_only不是正式性能链。
- 已有checkpoint/fact恢复、事件登记过滤、完成补位和USS准入，不能重复标为新增。V01核workbench_benchmark的旧parse/RSS口径；V02核SourceQueryGeneration临时列/索引峰值；V03核execution_slots与逐source实际并发；V04核Store::save重复checksum读取；V05核reduce_receipts多副本。只是已发现候选，未测收益。
- 助手已有assistant/plan和assistant/stream、server auto/review及前端applyAssistantPlan，当前是单动作前端执行，不是持久后端多步骤。performance_knowledge为TOPICS/bundled，研究成果只读检索尚需C11统一。
- auth采用共享已登录工作区，不是旧角色RBAC。演进quality_reviewers/release_approvers独立；登录不等于批准。现有jobs等request_key可复用，但目录导入/创建项目不能宣称已有统一幂等。C10–C13补完整能力矩阵、检索、确认/幂等和步骤恢复，P01接UI，G02/Q01独立验收。

### 共同接口

- 原生建议：`project_optimization_advice(Value& findings, const ControlView&)` 及包含 `const Value& sources` 的重载；`optimization_portfolio(const Value& analysis, const ControlView&)`。新增算法仍通过原入口组合。
- 匹配：`match_frame_population(target, baseline, selected, marker_history, control)`；`FrameMatchPlan` 的 document、references、by_target_scope 保持当前所有权。比较引用由控制器测量后完成。
- RS2：`prepare_list_change/prepare_io_change/prepare_image_change(finding, tid, context, control)`，context 是完整外部证据对象。最终 ready 由共享证据与源码验证器决定，专项模块不能自行晋升。遵守 [冻结与所有权](../resource-solutions-rs2/interface-freeze.md)。
- 运行：`native-analysis-unit-request/1`、`native-analysis-unit-reduce/1`、`perfsage-vnext-analysis/1`；source 身份和 ObjectRef 内容 checksum 不混用。
- HTTP：沿用 `/api/workbench/v1`、project/creator 边界的 request_key、已有 allowed_actions 及 artifact 下载授权。新外部入口不另建任务权威。
- 演进：公开能力包、私有扩展任务、实际应用修复是三个不同的产物域；共享来源和验证原则，不混用它们的包 ID、权限或成功状态。

## 设计缺口的处理结论

1. 不是再写一套整体架构；[设计补充](design-addendum.md)规定尚缺的具体业务语义和数据约定。
2. 建议和批量分组已有实现，后续只做明确增量。根因字段与旧 groups 不重解释；新增视图作为独立附加投影，不进入丢帧统计。
3. 匹配和历史分别负责“建立对应”与“在冻结人口中比较”；报告不计算两者。
4. 新业务关联使用结构化身份和确定性场景规则。文本语义关联留作显式后续版本，不把差评自然语言直接当根因。
5. 公共能力演进不强依赖应用补丁执行器。已有 handler 可直接走包验证，未知 handler 交开发任务；应用补丁可以独立运行并把收据交给演进工作流作关联资料。
6. 当前源码、文档或在途接线发生变化时更新引用及映射，不推翻已明确的语义，也不复制第二份兼容实现。
