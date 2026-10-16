# 原生完整分析剩余任务分工（已替代）

> 请使用 [当前四任务分工](native-parallel-index.md)，不要再按本页旧编号分发。

2026-10-16。这是剩余开发的交付契约，不是已完成或验收通过的声明。

当前剩余工作超过单纯接线，计算部分拆为四个开发任务，用户自行分配 Agent；主 Agent 不启动
子 Agent。旧任务的“模块完成”不能代替完整生产结果、恢复和行为等价。


## 职责边界修正（用户复核后）

一次原生调用返回完整计算结论和所需的有界证据，不等于 C++ 必须生成工作台的整个
报告 JSON。此前将任务图、engine/report_contract 标记、报告字段重命名、窗口条目包装
一并列为原生完成门禁，扩大了计算内核职责，现取消该要求。

C++ 负责解析/事实/索引、找帧和范围/操作匹配、根因/机制证据验证、比较与数值统计、
计算预算/前沿恢复。Python 负责数据接入/下载、粗粒度调度/进程、配置与任务状态、
Catalog 持久化/用户历史选择、受控 LLM 调用、结果 schema 适配/任务审计图/报告发布。
Python 适配只能使用原生已返回的结论和证据；不能查询原始 Trace、重新找帧或运行旧规则。

独立 Agent 只需领取任务 1、2、3、5。原任务 4 的 C++ 报告投影方案停止采用，改为主
Agent 的 Python 业务装配；其中真正的窗口/启动分析计算仍归 1/2/5，不能借边界修正留在 Python。

## 分配方式

给每个 Agent 发送：`请读取并执行 docs/agent-tasks/native-final-N-....md，遵守该文件
及 AGENTS.md，不改其他任务所属文件。先完成开发和测试代码，最终统一构建验收。`

| 任务 | 文件 | 独占开发范围 |
| --- | --- | --- |
| 1 | [事实与范围](native-final-1-sources-scopes.md) | unit_sources、unit_scopes、fact_store、SYS/文本解析 |
| 2 | [查询和完整 finding](native-final-2-investigation.md) | unit_investigation、unit_verdict_projection、unit_finding_projection、analysis_evidence |
| 3 | [续查与预算恢复](native-final-3-continuation.md) | analysis_dependencies、unit_continuation；trace_engine 中 Sleep/等待图接口 |
| 主 Agent 的 Python 工作 | [窗口和启动装配](native-final-4-window-startup.md) | 结果信封、窗口/启动报告适配；不再分配为 C++ 开发任务 |
| 5 | [群体验证、历史和归并](native-final-5-population-history.md) | unit_comparison、unit_population、unit_operations；新增 unit_history |
| 主 Agent | 本文件及主任务 | analysis_unit、共享契约、unit_json、unit_business、Python task graph/报告装配与粗编排、构建/安装/架构、集中验收 |

当前 `unit_business.cpp/.h` 是主 Agent 新增的比较契约和账本迁移草稿，尚未构建；不要
覆盖或再实现另一份。任务 5 调用它，并完成自己拥有的匹配、验证和群体归并。
当前 `unit_finding_projection.h` 只是基本信封，由任务 2 继续完成真实明细，不能以
它存在为由认为旧 schema 已等价。既有候选 DLL 不包含这些最新源码。

## 共用硬边界

1. 先读 AGENTS.md、architecture-v1 的 README/contracts/migration、原生完整迁移设计，
   以及 native-completion-integration-io.md。只改责任内文件，不回滚共享工作区修改。
2. 不运行构建、pytest、smoke 或性能测量；可新增/完善测试源码，统一交主 Agent 最后运行。
   静态阅读与编写 fixture 不受此限制。交付明确写“尚未统一构建验收”。
3. 不调整冻结基线、缓存版本、优先级和业务阈值，不填空值伪造缺失的生产实现，不把
   production_ready 翻转当完成，不新增静默 Python 回退。
4. C++ 实际完成事实、范围、查询、调查、比较、验证；Python 只负责输入、调度、
   受控模型调用、存储与报告发布。新接口不传完整 raw Trace JSON、不调用 Python 回调。
5. 普通帧、Fence、启动、操作使用同一根因规则；首条名称和顺序不变，补充只能追加。
   另一机制成立不能反证当前机制，未知不能转正常、排除或充分检查。
6. 每个新增头文件/源文件在交付中列出，由主 Agent 一次更新构建/安装清单。

## 跨任务交接点

- 1 → 2/4/5：同代 Store、完整帧目录、scope.observation 原始范围与里程碑；source_id、
  execution、target/baseline 及 clock_alignment 保留，不自行发明另一组观测 ID。
- 主 → 2：调查收到已解析的 analysis_policy；窗口/启动按原约定合入非空 thresholds。
  `_constraints` 为冻结约束，`_query_budget` 为原 budgets 和睡眠最小取证阈值；
  `_native_execution` 携带原续查请求。不要把整个 config 当作扁平阈值字典。
- 2 → 5：机制签名、事实族、范围、覆盖、预算和未检查原因必须在调查收据中明确。
  新请求的调查继续使用同一 investigate_scopes，不能在群体模块自己实现根因规则。
- 3 → 2：在 unit_continuation.h 提供原生续查适配，明确旧图、已访问集合、frontier、
  generation/grant 身份和剩余预算。2 只调用，不另做预算重置；3 不修改 2 的文件。
- 2 → 主：提供 `investigate_requested_scopes` 适配（签名见任务 2），让控制器对新增
  正常反例/历史请求执行一次调查，并与原始根结果合并，不重跑原始根消耗预算。
- 窗口/启动：选帧、长帧/多短帧裁决、启动分段和跨来源统计由 1/2/5 的 C++ 计算；
  主 Agent 用 Python 组装原结果信封、任务图和报告字段，不在适配层重新计算结论。
- 5 → 主：历史复查输出可持久化原收据；历史选择和 Catalog 事务仍由 Python 管理。
  验证阶段可用 next_requests 明确请求历史/反例证据，不能仅深查成功就认定机制已检查。

共享 analysis_unit_contract.h、analysis_unit.cpp、unit_json、unit_business、Python 入口和
构建清单只由主 Agent 修改。需要新共享字段时在任务交付文档列明准确结构和消费者；
在自己的窄头文件中提供实现，不私改共享声明或做类型强转。

## 集中验收完成条件

全部交付后锁定源码代际，一次构建完整原生库及安装包；集中运行行为、冻结输出、
窗口/启动、正常反例/历史、预算/取消/恢复、收据传输/全局归并、控制台与 CLI 探针。
同一批 Trace 对比完整结果、端到端耗时和进程树峰值内存，区分冷暖缓存及运行顺序。
失败调用的耗时不能当加速结果；有失败必须修复并保留原证据。最后才删除无消费者的
旧 Python 计算实现。不得将局部 smoke 或旧 ABI 2 窗口结果说成整条生产链路已通过。
