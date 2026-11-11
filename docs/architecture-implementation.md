# codrax 当前部署架构

当前能力以正在运行的服务和该服务新生成的报告为准；工作树、历史台账、目标 UML 和旧 HTML 均不能单独证明现行行为。本页对应 2026-11-11 本机 `latest-workspace-20261111` 部署，证据、报告任务和验证边界见[部署核对记录](deployed-service-doc-audit-20261111.md)。

## 实际入口与职责

| 层次 | 部署模块（相对 src/perfsage） | 职责 |
| --- | --- | --- |
| 控制台与 API | `workbench/app.py`、`workbench/web/` | 对话、数据接入、任务、报告和管理 |
| 调度与任务 | `workbench/scheduler.py`、`worker.py` | 执行服务任务，注入运行配置，发布结果 |
| 业务编排 | `vnext/tasks.py`、`window_tasks.py`、`run_admission.py` | 范围、预算、取消、恢复及原生输入装配 |
| 计算内核 | `native/analysis_unit.cpp` 及 unit_* | 解析、事实、索引、范围、匹配、根因和比较 |
| 普通帧发布 | `vnext/native_execution.py`、`frame_card_report.py`、`completed_reports.py` | 消费完成帧记录，组织总览和帧报告 |
| 窗口与启动发布 | `vnext/window_report.py`、启动报告模块 | 展示相应入口已经保存的事实和结论 |
| 总结与追问 | `vnext/summary_agent.py`、`operation_agent_summary.py`、工作台对话模块 | 有界查证、文字归纳及授权范围内的调查 |

Python 负责输入、编排、受控模型调用、持久化和发布；C++ 负责计算决策。报告层不重做根因或匹配。独立分析 CLI、早期 Provider V2 主控和已退役 Python 分析流水线不作为产品入口。

## 分析强度与模型边界

部署中的 `analysis_execution_policy.py` 按入口和强度冻结策略：普通帧、启动的低强度使用原生路径；中强度为未解释部分配置 codrax agent 调查；高强度配置对应逐帧／启动调查。Fence 的策略仍为原生路径。原生阶段的旧 `llm/window_llm` 开关关闭，不等于报告总结或对话模型停用，也不能写成所有强度均关闭 codrax agent。

以上为部署策略核对。本轮新报告使用低强度，不能据此宣称中、高强度的实际模型调查已经验收。模型失败、缺证据或未生成的总结按报告中的实际状态保留。

## 报告与设计边界

普通帧和版本对比沿用总览与帧分析报告；旧应用页、独立操作页和独立根因页设计不作为现行页面合同。窗口、启动的结果分别按各自报告核对，不能从普通帧的页面结构推导。

本轮对比报告的版本总结已成功生成，transport 为 `evidence-summary-agent/1`，不能再描述为“不调用模型、纯本地拼接 TOP3”。Fence 总结本轮走 `direct_llm` 并失败，基础报告仍发布；两者的模型路径和成功状态不能互相代替。启动报告实际有总览、问题清单、启动详情三页。

原始根因顺序、名称、统计、时间范围和保存身份不因文档清理而改变。历史 HTML 也不因更新文档自动重写；是否生成新结论，以本次服务发布的报告为准。

[架构契约](architecture-v1/contracts.md)、[迁移记录](architecture-v1/migration.md)和[UML 模型](architecture-v1/uml-model.json)仍是开发依据，其中目标能力须与已部署能力区分。分布式调度、P5/P6 研究、呈现账本等设计不能仅凭类图、旧任务单或原型列为当前报告功能；保留设计不表示恢复实施。

2026-10-18 的任务分工、旧部署说明和当时验证状态见[历史架构快照](archive/2026-10/architecture-implementation-20261018.md)，不再作为本周任务或当前部署结论。

构建与部署操作见[原生构建](native-build.md)和[Linux 部署](../deploy/workbench-linux/README.md)。本机运行环境、库和产物使用 G 盘；服务启动脚本为 `G:\codrax_test\start-service.py`。
