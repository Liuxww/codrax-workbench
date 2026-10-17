# Codrax 当前实现架构

唯一产品入口是工作台控制台。`workbench/cli.py` 承担服务与运维入口，`workbench/app.py` 提供 HTTP 接口，`scheduler.py` 与 `worker.py` 执行任务。独立分析 CLI 和早期内部主控／Provider V2 分析路径已退役。

| 层次 | 实现 | 职责 |
| --- | --- | --- |
| 接入与托管 | `workbench/inputs.py`、版本与共享目录模块 | 上传、下载、身份登记、生命周期 |
| 业务编排 | `vnext/tasks.py`、`window_tasks.py`、`engine.py` | 请求、批次、预算、取消、恢复、发布 |
| 原生调用 | `vnext/native_execution.py`、`native_unit.py` | 装配单元输入、执行、收据与持久化 |
| C++ 内核 | `native/analysis_unit.cpp` 及 unit_* 模块 | 解析、事实、索引、范围、匹配、根因、统计比较 |
| 工具调用 | `vnext/native_tools.py`、Codrax 与 local_tools 适配 | 执行已校验工具请求，不在 Python 重写内核决策 |
| 报告 | `vnext/report.py`、`legacy_report_adapter.py`、启动与窗口报告 | 展示已有结论与事实，不重新分析 |
| 存储与清理 | Catalog、工作台 Store、result_store、result_cleanup | 元数据、结果、恢复所需状态与生命周期 |

路径相对 `src/perfsage/`。`legacy_report_adapter` 的名称表示复用报告结构，不表示保留旧分析引擎。`trace_streamer.py` 保留显式官方导出适配，默认原生解析不依赖旧 Python 事实流水线。

原始结论名称、顺序、统计口径、半开区间、证据完整性和缓存版本不因清理改变。缺失证据保持未知，模型候选不进入已确认影响统计。删除旧 API 的测试按接口退役处理，冻结输出文件不重新生成。

[架构契约](architecture-v1/contracts.md)与[迁移计划](architecture-v1/migration.md)区分当前实现和未来目标；最新架构的分布式编排、P5/P6 源码研究与知识自演进能力保留；尚未接线的目标能力不因此宣称已完成。当前控制台实际使用的集群监控接口仍保留。

本次清理的代码与测试快照、依赖清单及验收产物位于 `outputs/console-only-retirement-20261017/`。内核源码有其他在途开发，固定 DLL 回归只说明对应构建快照的行为，不代表最新源码已构建验收。
